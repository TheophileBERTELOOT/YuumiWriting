from __future__ import annotations

import json
import hashlib
import os
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from app.ui.worldbuilding_references import REFERENCE, ReferenceEditor
from app.ui.worldbuilding_tree import WorldbuildingTree


class HierarchyStore:
    def __init__(self, owner, items):
        self.owner = owner
        self.nodes = owner.nodes
        self.reference_callback = owner.reference_callback
        def convert(item):
            return {"id": item.get("id", uuid4().hex), "name": item["name"], "type": "rubrique",
                    "done": False, "hierarchy": True, "children": [convert(c) for c in item["children"]]}
        self.tree = {"id": "root", "name": owner.node["name"], "type": "rubrique", "done": False,
                     "hierarchy": True, "children": [convert(item) for item in items]}

    def load_tree(self):
        return self.tree

    def save_tree(self, tree):
        self.tree = tree
        self.owner.changed()


class ReferenceDelegate(QStyledItemDelegate):
    def __init__(self, nodes, callback, parent=None):
        super().__init__(parent)
        self.nodes = nodes
        self.callback = callback

    def createEditor(self, parent, option, index):
        editor = ReferenceEditor(self.nodes, parent)
        editor.referenceActivated.connect(self.callback)
        return editor

    def setEditorData(self, editor, index):
        editor.setPlainText(index.data(Qt.ItemDataRole.EditRole) or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.toPlainText(), Qt.ItemDataRole.EditRole)


class ReferenceTable(QTableWidget):
    def __init__(self, rows, columns, callback):
        super().__init__(rows, columns)
        self.reference_callback = callback

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and index.isValid():
            text = index.data(Qt.ItemDataRole.DisplayRole) or ""
            offset = event.position().x() - self.visualRect(index).left() - 4
            metrics = self.fontMetrics()
            for match in REFERENCE.finditer(text):
                left = metrics.horizontalAdvance(text[:match.start()])
                right = metrics.horizontalAdvance(text[:match.end()])
                if left <= offset <= right:
                    self.setCurrentIndex(index)
                    self.reference_callback(match.group(2))
                    event.accept()
                    return
        super().mousePressEvent(event)


class TimelineDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(400, 96)

    def paint(self, painter, option, index):
        event = index.data(Qt.ItemDataRole.UserRole)
        if not event:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(option.rect)
        axis = bounds.left() + 146
        center = bounds.center().y()
        painter.setPen(QPen(QColor("#4a6a83"), 3))
        painter.drawLine(int(axis), int(bounds.top()), int(axis), int(bounds.bottom()))
        painter.setPen(QPen(QColor("#a1e2bf"), 2))
        painter.setBrush(QColor("#5bbf8a"))
        painter.drawEllipse(QRectF(axis - 6, center - 6, 12, 12))
        painter.setPen(QColor("#acd7c4"))
        font = QFont(painter.font())
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QRectF(bounds.left() + 8, center - 20, 120, 40),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
                         event["date"] or "Date à préciser")
        selected = bool(option.state & option.state.State_Selected)
        painter.setPen(QPen(QColor("#5c7894" if selected else "#3b506b"), 1))
        painter.setBrush(QColor("#385675" if selected else "#24374e"))
        card = QRectF(axis + 25, bounds.top() + 7, max(40, bounds.right() - axis - 33), bounds.height() - 14)
        painter.drawRoundedRect(card, 8, 8)
        painter.setPen(QColor("#f0f5ff"))
        painter.drawText(card.adjusted(14, 8, -12, -44), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(event["name"], Qt.TextElideMode.ElideRight, int(card.width() - 26)))
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor("#b8c9d9"))
        painter.drawText(card.adjusted(14, 39, -12, -8), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                         event["detail"].replace("\n", " ")[:160])
        painter.restore()


class ReferenceTimeline(QListWidget):
    def __init__(self, callback):
        super().__init__()
        self.reference_callback = callback

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and index.isValid():
            data = index.data(Qt.ItemDataRole.UserRole)
            rect = self.visualRect(index)
            x = event.position().x() - rect.left() - 185
            y = event.position().y() - rect.top()
            if data and 46 <= y <= 70:
                detail = data["detail"].replace("\n", " ")[:160]
                for match in REFERENCE.finditer(detail):
                    if self.fontMetrics().horizontalAdvance(detail[:match.start()]) <= x <= self.fontMetrics().horizontalAdvance(detail[:match.end()]):
                        self.setCurrentIndex(index)
                        self.reference_callback(match.group(2))
                        event.accept()
                        return
        super().mousePressEvent(event)


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(data)
        os.replace(temp_path, path)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


class EventDialog(QDialog):
    def __init__(self, nodes, reference_callback, event=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Événement")
        layout = QFormLayout(self)
        from PySide6.QtWidgets import QLineEdit
        self.date = QLineEdit((event or {}).get("date", ""))
        self.date.setPlaceholderText("Ex. : An 48, hiver ou 12/03/1520")
        self.name = QLineEdit((event or {}).get("name", ""))
        self.detail = ReferenceEditor(nodes)
        self.detail.setPlaceholderText("Détails… Tapez # pour référencer un élément de la carte.")
        self.detail.setPlainText((event or {}).get("detail", ""))
        self.detail.referenceActivated.connect(reference_callback)
        layout.addRow("Date ou période", self.date)
        layout.addRow("Événement", self.name)
        layout.addRow("Notes", self.detail)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self.resize(500, 360)

    def accept(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Nom requis", "Donnez un nom à l'événement.")
            return
        super().accept()

    def value(self):
        return {"date": self.date.text().strip(), "name": self.name.text().strip(), "detail": self.detail.toPlainText()}


class ObjectWindow(QMainWindow):
    def __init__(self, root: Path, node: dict, nodes, reference_callback, stylesheet=""):
        super().__init__()
        self.node = node
        self.nodes = nodes
        self.reference_callback = reference_callback
        self.kind = node["type"]
        self.path = root / "Objets" / f"{node['id']}.{self.kind}.json"
        self.image_path = root / "Objets" / f"{node['id']}.image"
        self.dirty = False
        self.loading = True
        self.setWindowTitle(f"{node['name']} — {self.label()}")
        self.resize(900, 650)
        self.setStyleSheet(stylesheet)
        central = QWidget()
        central.setObjectName("objectRoot")
        self.setCentralWidget(central)
        self.layout = QVBoxLayout(central)
        heading = QLabel(f"<h2>{self.label()}</h2>")
        self.layout.addWidget(heading)
        subtitle = QLabel(node["name"])
        subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.layout.addWidget(subtitle)
        self.toolbar = QHBoxLayout()
        self.layout.addLayout(self.toolbar)
        self.save_button = QPushButton("Enregistrer")
        self.save_button.clicked.connect(self.save)
        self.toolbar.addWidget(self.save_button)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else self.default_data()
            self.validate(data)
            getattr(self, f"build_{self.kind}")(data)
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            QMessageBox.critical(self, "Ouverture impossible", f"Ce document n'a pas pu être chargé : {exc}")
            self.save_button.setEnabled(False)
            self.setEnabled(False)
        self.loading = False

    def label(self):
        return {"frise": "Frise chronologique", "hierarchie": "Hiérarchie", "tableau": "Tableau", "image": "Image"}[self.kind]

    def default_data(self):
        return {"frise": {"events": []}, "hierarchie": {"items": []}, "tableau": {"columns": ["Colonne 1", "Colonne 2"], "rows": [["", ""]]}, "image": {"has_image": False}}[self.kind]

    def validate(self, data):
        if not isinstance(data, dict):
            raise ValueError("Format invalide")
        if self.kind == "frise":
            if not isinstance(data.get("events"), list) or not all(isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("date", "name", "detail")) for e in data["events"]):
                raise ValueError("Événements invalides")
        elif self.kind == "hierarchie":
            seen = {"root"}
            def check(items):
                if not isinstance(items, list):
                    raise ValueError("Hiérarchie invalide")
                for item in items:
                    if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                        raise ValueError("Élément invalide")
                    if "id" in item:
                        key = item["id"]
                        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", key) or key in seen:
                            raise ValueError("Identifiant de hiérarchie invalide")
                        seen.add(key)
                    check(item.get("children"))
            check(data.get("items"))
        elif self.kind == "tableau":
            cols, rows = data.get("columns"), data.get("rows")
            if not isinstance(cols, list) or not cols or not all(isinstance(c, str) for c in cols) or not isinstance(rows, list) or not all(isinstance(row, list) and len(row) == len(cols) and all(isinstance(cell, str) for cell in row) for row in rows):
                raise ValueError("Tableau invalide")
        elif not isinstance(data.get("has_image"), bool):
            raise ValueError("Image invalide")

    def changed(self, *_):
        if not self.loading:
            self.dirty = True
            self.setWindowModified(True)

    def button(self, label, callback):
        button = QPushButton(label)
        button.clicked.connect(callback)
        self.toolbar.addWidget(button)
        return button

    def build_frise(self, data):
        self.events = data["events"]
        hint = QLabel("Ordonnez les événements avec les flèches : les dates restent libres pour s'adapter à votre calendrier.")
        hint.setWordWrap(True)
        self.layout.addWidget(hint)
        self.event_list = ReferenceTimeline(self.reference_callback)
        self.event_list.setItemDelegate(TimelineDelegate(self.event_list))
        self.event_list.setStyleSheet("QListWidget { background:#172335; color:#eef4ff; padding:16px; border:0; }")
        self.layout.addWidget(self.event_list, 1)
        self.button("+ Événement", self.add_event)
        self.button("Modifier", self.edit_event)
        self.button("Supprimer", self.delete_event)
        self.button("↑", lambda: self.move_event(-1))
        self.button("↓", lambda: self.move_event(1))
        self.event_list.itemDoubleClicked.connect(lambda _: self.edit_event())
        self.refresh_events()

    def refresh_events(self, select=0):
        self.event_list.clear()
        for event in self.events:
            item = QListWidgetItem(event["name"])
            item.setData(Qt.ItemDataRole.UserRole, event)
            self.event_list.addItem(item)
        if self.events:
            self.event_list.setCurrentRow(max(0, min(select, len(self.events) - 1)))

    def add_event(self):
        dialog = EventDialog(self.nodes, self.reference_callback, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.events.append(dialog.value())
            self.refresh_events(len(self.events) - 1)
            self.changed()

    def edit_event(self):
        index = self.event_list.currentRow()
        if index < 0:
            return
        dialog = EventDialog(self.nodes, self.reference_callback, self.events[index], self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.events[index] = dialog.value()
            self.refresh_events(index)
            self.changed()

    def delete_event(self):
        index = self.event_list.currentRow()
        if index >= 0 and QMessageBox.question(self, "Supprimer", "Supprimer cet événement ?") == QMessageBox.StandardButton.Yes:
            self.events.pop(index)
            self.refresh_events(index)
            self.changed()

    def move_event(self, delta):
        index = self.event_list.currentRow()
        target = index + delta
        if index >= 0 and 0 <= target < len(self.events):
            self.events[index], self.events[target] = self.events[target], self.events[index]
            self.refresh_events(target)
            self.changed()

    def build_hierarchie(self, data):
        self.hierarchy = WorldbuildingTree(HierarchyStore(self, data["items"]), hierarchy=True)
        self.layout.addWidget(self.hierarchy, 1)

    def build_tableau(self, data):
        self.table = ReferenceTable(len(data["rows"]), len(data["columns"]), self.reference_callback)
        self.table.setItemDelegate(ReferenceDelegate(self.nodes, self.reference_callback, self.table))
        self.table.setHorizontalHeaderLabels(data["columns"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row, values in enumerate(data["rows"]):
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(value))
        self.table.itemChanged.connect(self.changed)
        self.table.horizontalHeader().sectionDoubleClicked.connect(self.rename_column)
        self.layout.addWidget(self.table, 1)
        self.button("+ Ligne", self.add_row)
        self.button("− Ligne", self.remove_row)
        self.button("+ Colonne", self.add_column)
        self.button("− Colonne", self.remove_column)
        self.layout.addWidget(QLabel("Double-cliquez sur un en-tête pour renommer sa colonne."))

    def add_row(self):
        self.table.insertRow(self.table.rowCount())
        self.changed()

    def remove_row(self):
        row = self.table.currentRow()
        if row >= 0 and QMessageBox.question(self, "Supprimer", "Supprimer cette ligne ?") == QMessageBox.StandardButton.Yes:
            self.table.removeRow(row)
            self.changed()

    def add_column(self):
        count = self.table.columnCount()
        self.table.insertColumn(count)
        self.table.setHorizontalHeaderItem(count, QTableWidgetItem(f"Colonne {count + 1}"))
        self.changed()

    def remove_column(self):
        col = self.table.currentColumn()
        if col >= 0 and self.table.columnCount() > 1 and QMessageBox.question(self, "Supprimer", "Supprimer cette colonne et son contenu ?") == QMessageBox.StandardButton.Yes:
            self.table.removeColumn(col)
            self.changed()

    def rename_column(self, col):
        item = self.table.horizontalHeaderItem(col)
        text, ok = QInputDialog.getText(self, "Renommer la colonne", "Nom :", text=item.text() if item else "")
        if ok and text.strip():
            self.table.setHorizontalHeaderItem(col, QTableWidgetItem(text.strip()))
            self.changed()

    def build_image(self, data):
        self.image_data = None
        if data["has_image"]:
            image_file = data.get("file")
            if image_file is not None:
                if not isinstance(image_file, str) or Path(image_file).name != image_file or not image_file.startswith(f"{self.node['id']}.image."):
                    raise ValueError("Chemin d'image invalide")
                self.image_path = self.image_path.parent / image_file
            self.image_data = self.image_path.read_bytes()
            if QImage.fromData(self.image_data).isNull():
                raise ValueError("Fichier image illisible")
        self.image_label = QLabel("Choisissez une image pour cet élément.")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setMinimumSize(300, 250)
        self.layout.addWidget(self.image_label, 1)
        self.button("Choisir une image…", self.choose_image)
        self.show_image()

    def choose_image(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Choisir une image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if not filename:
            return
        try:
            data = Path(filename).read_bytes()
            if QImage.fromData(data).isNull():
                raise ValueError("Format d'image non reconnu")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Image illisible", str(exc))
            return
        self.image_data = data
        self.show_image()
        self.changed()

    def show_image(self):
        if self.image_data:
            pixmap = QPixmap.fromImage(QImage.fromData(self.image_data))
            self.image_label.setPixmap(pixmap.scaled(self.image_label.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "image_label"):
            self.show_image()

    def data(self):
        if self.kind == "frise":
            return {"events": self.events}
        if self.kind == "hierarchie":
            def serialize(item):
                return {"id": item["id"], "name": item["name"], "children": [serialize(child) for child in item["children"]]}
            return {"items": [serialize(item) for item in self.hierarchy.tree["children"]]}
        if self.kind == "tableau":
            columns = [self.table.horizontalHeaderItem(c).text() if self.table.horizontalHeaderItem(c) else "" for c in range(self.table.columnCount())]
            rows = [[self.table.item(r, c).text() if self.table.item(r, c) else "" for c in range(self.table.columnCount())] for r in range(self.table.rowCount())]
            return {"columns": columns, "rows": rows}
        return {"has_image": self.image_data is not None}

    def save(self):
        try:
            data = self.data()
            if self.kind == "image" and self.image_data is not None:
                filename = f"{self.node['id']}.image.{hashlib.sha256(self.image_data).hexdigest()}"
                atomic_write(self.path.parent / filename, self.image_data)
                data["file"] = filename
            atomic_write(self.path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Enregistrement impossible", str(exc))
            return False
        self.dirty = False
        self.setWindowModified(False)
        return True

    def closeEvent(self, event):
        if not self.dirty:
            event.accept()
            return
        choice = QMessageBox.question(self, "Modifications", "Enregistrer les modifications ?", QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        if choice == QMessageBox.StandardButton.Discard or (choice == QMessageBox.StandardButton.Save and self.save()):
            event.accept()
        else:
            event.ignore()
