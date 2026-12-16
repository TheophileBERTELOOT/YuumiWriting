from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGraphicsItem, QGraphicsObject,
    QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from app.core.worldbuilding import NODE_TYPES, WorldbuildingStore


def walk(node):
    yield node
    for child in node["children"]:
        yield from walk(child)


def is_done(node):
    return all(is_done(child) for child in node["children"]) if node["children"] else node["done"]


class NodeDialog(QDialog):
    def __init__(self, parent=None, node=None):
        super().__init__(parent)
        self.setObjectName("worldbuildingNodeDialog")
        self.setWindowTitle("Modifier le nom et le type" if node else "Ajouter un élément")
        layout = QFormLayout(self)
        self.name = QLineEdit(node["name"] if node else "")
        self.name.setPlaceholderText("Ex. : La cité engloutie")
        self.kind = QComboBox()
        for key, (label, _) in NODE_TYPES.items():
            self.kind.addItem(label, key)
        if node:
            self.kind.setCurrentIndex(self.kind.findData(node["type"]))
        layout.addRow("Nom", self.name)
        layout.addRow("Type", self.kind)
        hint = QLabel("Chaque élément peut utiliser un outil, même s'il possède des branches. Une rubrique sert à organiser l'arbre.")
        hint.setWordWrap(True)
        layout.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def accept(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Nom requis", "Donnez un nom à cet élément.")
            return
        super().accept()


class TreeNodeItem(QGraphicsObject):
    WIDTH = 218
    HEIGHT = 74

    def __init__(self, node, expanded):
        super().__init__()
        self.node = node
        self.expanded = expanded
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Cliquez pour sélectionner · double-cliquez pour ouvrir l'outil ou déplier la rubrique")

    def boundingRect(self):
        return QRectF(-3, -3, self.WIDTH + 6, self.HEIGHT + 6)

    def paint(self, painter, option, widget=None):
        done = is_done(self.node)
        selected = self.isSelected()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#71c598" if done else "#a4b5d6" if selected else "#40506a"), 2 if selected or done else 1))
        painter.setBrush(QColor("#173e35" if done else "#26344a" if selected else "#202c3e"))
        painter.drawRoundedRect(QRectF(0, 0, self.WIDTH, self.HEIGHT), 12, 12)
        painter.setPen(QColor("#eaf4f1" if done else "#eef2fa"))
        font = QFont(painter.font())
        font.setPointSize(10)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QRectF(14, 9, self.WIDTH - 27, 36), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, self.node["name"])
        font.setBold(False)
        font.setPointSize(8)
        painter.setFont(font)
        painter.setPen(QColor("#9bdab4" if done else "#aabbd2"))
        label = "Élément" if self.node.get("hierarchy") else NODE_TYPES[self.node["type"]][0]
        marker = "" if self.node.get("hierarchy") else ("  •  Validé" if done else "  •  À explorer")
        children = self.node["children"]
        if children:
            marker += f"  ·  {'−' if self.expanded else '+'} {len(children)}"
        painter.drawText(QRectF(14, 49, self.WIDTH - 25, 17), Qt.AlignmentFlag.AlignLeft, label + marker)


class TreeView(QGraphicsView):
    nodeDoubleClicked = Signal(object)
    referencesClicked = Signal(object)

    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#111b2b"))
        self.setStyleSheet("border: 1px solid #32435c; border-radius: 10px;")
        self._pan_position = None

    def wheelEvent(self, event):
        self._extend_navigation_area()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            if 0.15 < self.transform().m11() * factor < 3:
                self.scale(factor, factor)
            event.accept()
        else:
            super().wheelEvent(event)

    def mouseDoubleClickEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if isinstance(item, TreeNodeItem):
            self.nodeDoubleClicked.emit(item.node)
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        self._extend_navigation_area()
        from app.ui.worldbuilding_references import REFERENCE
        item = self.itemAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and not isinstance(item, TreeNodeItem):
            self._pan_position = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and isinstance(item, TreeNodeItem) and item.node.get("hierarchy"):
            matches = list(REFERENCE.finditer(item.node["name"]))
            local = item.mapFromScene(self.mapToScene(event.position().toPoint()))
            if matches and 9 <= local.y() <= 45:
                item.setSelected(True)
                self.referencesClicked.emit([(match.group(1), match.group(2)) for match in matches])
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan_position is not None:
            self._extend_navigation_area()
            position = event.position().toPoint()
            delta = position - self._pan_position
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            self._pan_position = position
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._pan_position is not None and event.button() == Qt.MouseButton.LeftButton:
            self._pan_position = None
            self.viewport().unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _extend_navigation_area(self):
        """Agrandit l'espace navigable autour de la vue sans déplacer son centre."""
        visible = self.mapToScene(self.viewport().rect()).boundingRect()
        margin = max(visible.width(), visible.height(), 500)
        required = visible.adjusted(-margin, -margin, margin, margin)
        current = self.scene().sceneRect()
        if not current.contains(required):
            center = self.mapToScene(self.viewport().rect().center())
            self.scene().setSceneRect(current.united(required))
            self.centerOn(center)


class WorldbuildingTree(QWidget):
    open_node = Signal(object)

    def __init__(self, store: WorldbuildingStore, *, hierarchy: bool = False):
        super().__init__()
        self.store = store
        self.hierarchy = hierarchy
        self.expanded = {"root"}
        self.selected_id = "root"
        self.tree = None
        self._initial_fit_done = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        title = QLabel("<h1>Hiérarchie</h1>" if hierarchy else "<h1>La carte de votre univers</h1>")
        layout.addWidget(title)
        subtitle = QLabel(
            "Sélectionnez une carte pour la modifier ou développer sa branche. Glissez le fond pour naviguer · Ctrl + molette pour zoomer."
            if hierarchy else
            "Sélectionnez une carte pour modifier son type, ouvrir son outil ou développer sa branche. Glissez le fond pour naviguer · Ctrl + molette pour zoomer."
        )
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        toolbar = QHBoxLayout()
        self.add_button = QPushButton("+ Ajouter un élément")
        self.edit_button = QPushButton("Modifier" if hierarchy else "Modifier nom / type")
        self.delete_button = QPushButton("Supprimer")
        self.expand_button = QPushButton("Déplier")
        self.done_button = QPushButton("Valider")
        self.open_button = QPushButton("Ouvrir l'outil")
        self.fit_button = QPushButton("Tout afficher")
        for button in (self.add_button, self.edit_button, self.delete_button, self.expand_button, self.done_button, self.open_button, self.fit_button):
            toolbar.addWidget(button)
        if hierarchy:
            self.done_button.hide()
            self.open_button.hide()
        toolbar.addStretch(1)
        layout.addLayout(toolbar)
        self.scene = QGraphicsScene(self)
        self.view = TreeView(self.scene)
        layout.addWidget(self.view, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.add_button.clicked.connect(self.add_node)
        self.edit_button.clicked.connect(self.edit_node)
        self.delete_button.clicked.connect(self.delete_node)
        self.expand_button.clicked.connect(self.toggle_expanded)
        self.done_button.clicked.connect(self.toggle_done)
        self.open_button.clicked.connect(self._open_selected)
        self.fit_button.clicked.connect(self.fit_tree)
        self.scene.selectionChanged.connect(self._selection_changed)
        self.view.nodeDoubleClicked.connect(self._double_click)
        if hierarchy:
            self.view.referencesClicked.connect(self._hierarchy_reference_clicked)
        try:
            self.tree = self.store.load_tree()
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            QMessageBox.critical(self, "Arbre illisible", f"Impossible de charger l'arbre : {exc}")
            self.setEnabled(False)
            return
        self.redraw()

    def node(self, key=None):
        return next((item for item in walk(self.tree) if item["id"] == (key or self.selected_id)), None)

    def _commit(self, candidate, selected=None):
        try:
            self.store.save_tree(candidate)
        except OSError as exc:
            QMessageBox.critical(self, "Enregistrement impossible", f"La modification n'a pas été enregistrée : {exc}")
            return False
        self.tree = candidate
        if selected:
            self.selected_id = selected
        self.redraw()
        return True

    def add_node(self):
        parent = self.node()
        if not parent:
            return
        if self.hierarchy:
            self._edit_hierarchy_node(parent, adding=True)
            return
        dialog = NodeDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        tree = deepcopy(self.tree)
        target = next(item for item in walk(tree) if item["id"] == parent["id"])
        key = uuid4().hex
        target["children"].append(dict(id=key, name=dialog.name.text().strip(), type=dialog.kind.currentData(), done=False, children=[]))
        self.expanded.add(parent["id"])
        self._commit(tree, key)

    def edit_node(self):
        node = self.node()
        if not node:
            return
        if self.hierarchy:
            self._edit_hierarchy_node(node, adding=False)
            return
        dialog = NodeDialog(self, node)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        tree = deepcopy(self.tree)
        target = next(item for item in walk(tree) if item["id"] == node["id"])
        target.update(name=dialog.name.text().strip(), type=dialog.kind.currentData())
        self._commit(tree)

    def _edit_hierarchy_node(self, node, *, adding):
        from app.ui.worldbuilding_references import ReferenceEditor
        dialog = QDialog(self)
        dialog.setObjectName("worldbuildingNodeDialog")
        dialog.setWindowTitle("Ajouter un élément" if adding else "Modifier l'élément")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Nom de l'élément · tapez # pour insérer une référence"))
        editor = ReferenceEditor(self.store.nodes)
        editor.referenceActivated.connect(self.store.reference_callback)
        editor.setPlainText("" if adding else node["name"])
        editor.setMaximumHeight(75)
        layout.addWidget(editor)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = editor.toPlainText().strip().replace("\n", " ")
        if not name:
            QMessageBox.warning(self, "Nom requis", "Donnez un nom à cet élément.")
            return
        tree = deepcopy(self.tree)
        target = next(item for item in walk(tree) if item["id"] == node["id"])
        if adding:
            key = uuid4().hex
            target["children"].append(dict(id=key, name=name, type="rubrique", done=False, hierarchy=True, children=[]))
            self.expanded.add(node["id"])
            self._commit(tree, key)
        else:
            target["name"] = name
            self._commit(tree)

    def delete_node(self):
        node = self.node()
        if not node or node["id"] == self.tree["id"]:
            return
        suffix = "" if self.hierarchy else " Les fiches enregistrées seront conservées."
        answer = QMessageBox.question(self, "Supprimer la branche", f"Supprimer « {node['name']} » et ses descendants de l'arbre ?{suffix}")
        if answer != QMessageBox.StandardButton.Yes:
            return
        tree = deepcopy(self.tree)
        for parent in walk(tree):
            if any(child["id"] == node["id"] for child in parent["children"]):
                parent["children"] = [child for child in parent["children"] if child["id"] != node["id"]]
                self._commit(tree, parent["id"])
                return

    def toggle_done(self):
        node = self.node()
        if not node:
            return
        tree = deepcopy(self.tree)
        target = next(item for item in walk(tree) if item["id"] == node["id"])
        value = not is_done(node)
        for item in walk(target):
            item["done"] = value
        self._commit(tree)

    def toggle_expanded(self):
        node = self.node()
        if not node or not node["children"]:
            return
        if node["id"] in self.expanded:
            self.expanded.remove(node["id"])
        else:
            self.expanded.add(node["id"])
        self.redraw()

    def _open_selected(self):
        node = self.node()
        if node and not self.hierarchy:
            if NODE_TYPES[node["type"]][1] is None:
                self.edit_node()
            else:
                self.open_node.emit(node)

    def _double_click(self, node):
        self.selected_id = node["id"]
        if not self.hierarchy and NODE_TYPES[node["type"]][1] is not None:
            self._open_selected()
        elif node["children"]:
            self.toggle_expanded()
        elif not self.hierarchy:
            self.edit_node()

    def _hierarchy_reference_clicked(self, references):
        if len(references) == 1:
            self.store.reference_callback(references[0][1])
            return
        from PySide6.QtWidgets import QInputDialog
        labels = [f"{label} ({key})" for label, key in references]
        selected, ok = QInputDialog.getItem(self, "Ouvrir une référence", "Élément :", labels, editable=False)
        if ok and selected in labels:
            self.store.reference_callback(references[labels.index(selected)][1])

    def _selection_changed(self):
        selected = self.scene.selectedItems()
        if selected:
            self.selected_id = selected[0].node["id"]
        self._update_buttons()

    def _update_buttons(self):
        node = self.node() if self.tree else None
        for button in (self.add_button, self.edit_button, self.done_button):
            button.setEnabled(node is not None)
        self.delete_button.setEnabled(bool(node and node["id"] != self.tree["id"]))
        self.expand_button.setEnabled(bool(node and node["children"]))
        self.expand_button.setText("Replier" if node and node["id"] in self.expanded else "Déplier")
        self.done_button.setText("Annuler la validation" if node and is_done(node) else "Valider la branche")
        self.open_button.setEnabled(bool(node and not self.hierarchy))
        self.open_button.setText("Choisir un outil" if node and NODE_TYPES[node["type"]][1] is None else "Ouvrir l'outil")
        if node:
            leaves = [item for item in walk(self.tree) if not item["children"]]
            if self.hierarchy:
                self.status.setText(f"{len(list(walk(self.tree))) - 1} élément(s)  ·  Sélection : {node['name']}")
            else:
                self.status.setText(f"{sum(is_done(item) for item in leaves)} / {len(leaves)} éléments validés  ·  Sélection : {node['name']} — {NODE_TYPES[node['type']][0]}")

    def redraw(self):
        self.scene.blockSignals(True)
        self.scene.clear()
        positions = {}
        next_y = 0
        def place(node, depth):
            nonlocal next_y
            children = node["children"] if node["id"] in self.expanded else []
            if children:
                ys = [place(child, depth + 1) for child in children]
                y = (ys[0] + ys[-1]) / 2
            else:
                y = next_y
                next_y += 104
            positions[node["id"]] = (node, depth * 300, y)
            return y
        place(self.tree, 0)
        for node, x, y in positions.values():
            for child in node["children"]:
                if child["id"] not in positions:
                    continue
                _, cx, cy = positions[child["id"]]
                path = QPainterPath(QPointF(x + TreeNodeItem.WIDTH, y + 37))
                path.cubicTo(x + 260, y + 37, cx - 40, cy + 37, cx, cy + 37)
                self.scene.addPath(path, QPen(QColor("#5fbb83" if is_done(child) else "#526782"), 3))
        selected_item = None
        for node, x, y in positions.values():
            item = TreeNodeItem(node, node["id"] in self.expanded)
            item.setPos(x, y)
            self.scene.addItem(item)
            if node["id"] == self.selected_id:
                selected_item = item
        if selected_item is None:
            self.selected_id = self.tree["id"]
            selected_item = next(item for item in self.scene.items() if isinstance(item, TreeNodeItem) and item.node["id"] == self.selected_id)
        selected_item.setSelected(True)
        content_bounds = self.scene.itemsBoundingRect().adjusted(-1500, -1500, 1500, 1500)
        self.scene.setSceneRect(self.scene.sceneRect().united(content_bounds))
        self.scene.blockSignals(False)
        self._update_buttons()

    def fit_tree(self):
        self.view.fitInView(self.scene.itemsBoundingRect().adjusted(-30, -30, 30, 30), Qt.AspectRatioMode.KeepAspectRatio)

    def reveal_node(self, key):
        def find_path(node):
            if node["id"] == key:
                return [key]
            for child in node["children"]:
                path = find_path(child)
                if path:
                    return [node["id"], *path]
            return []
        path = find_path(self.tree)
        if path:
            self.expanded.update(path[:-1])
            self.selected_id = key
            self.redraw()
            selected = self.scene.selectedItems()
            if selected:
                self.view.centerOn(selected[0])

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_fit_done and self.tree:
            self._initial_fit_done = True
            QTimer.singleShot(0, self.fit_tree)
