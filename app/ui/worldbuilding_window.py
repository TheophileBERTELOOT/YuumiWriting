from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QDir, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFileSystemModel, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox,
    QPushButton, QSplitter, QStackedWidget, QTreeView,
    QTextBrowser, QVBoxLayout, QWidget,
)
from PySide6.QtGui import QTextDocument

from app.core.worldbuilding import NODE_TYPES, WorldbuildingStore
from app.core.worldbuilding_report import WorldbuildingReport
from app.ui.worldbuilding_tree import WorldbuildingTree, walk
from app.ui.worldbuilding_references import ReferenceEditor
from app.ui.worldbuilding_tools import ObjectWindow
from app.ui.graph_window import GraphWindow


class WorldbuildingWindow(QMainWindow):
    def __init__(self, project_root: Path, stylesheet: str = "") -> None:
        super().__init__()
        self.project_root = project_root.resolve()
        self.store = WorldbuildingStore(self.project_root)
        self.store.initialize()
        self.current_path: Path | None = None
        self.graph_windows: list[GraphWindow] = []
        self.object_windows: dict[tuple[str, str], ObjectWindow] = {}
        self.node_graphs: dict[str, GraphWindow] = {}
        self.setWindowTitle(f"Univers et planification — {self.project_root.name}")
        self.resize(1200, 800)
        self.setStyleSheet(stylesheet)

        central = QWidget()
        central.setObjectName("worldbuildingRoot")
        layout = QHBoxLayout(central)
        splitter = QSplitter()
        layout.addWidget(splitter)
        self.setCentralWidget(central)

        sidebar = QWidget()
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.addWidget(QLabel("<b>Univers et planification</b>"))
        home = QPushButton("Carte de l'univers")
        home.clicked.connect(self.show_checklist)
        sidebar_layout.addWidget(home)
        sidebar_layout.addWidget(QLabel("Fichiers de planification"))
        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot)
        self.model.setNameFilters(["*.md", "*.txt"])
        self.model.setNameFilterDisables(False)
        self.model.setRootPath(str(self.store.root))
        self.files = QTreeView()
        self.files.setModel(self.model)
        self.files.setRootIndex(self.model.index(str(self.store.root)))
        self.files.setHeaderHidden(True)
        for column in range(1, 4):
            self.files.hideColumn(column)
        self.files.clicked.connect(self._file_clicked)
        sidebar_layout.addWidget(self.files, 1)
        buttons = QHBoxLayout()
        new_note = QPushButton("Nouvelle note")
        new_note.clicked.connect(self.create_note)
        new_folder = QPushButton("Nouveau dossier")
        new_folder.clicked.connect(self.create_folder)
        buttons.addWidget(new_note)
        buttons.addWidget(new_folder)
        sidebar_layout.addLayout(buttons)
        graph = QPushButton("Ouvrir un graphe")
        graph.clicked.connect(self.open_graph)
        sidebar_layout.addWidget(graph)
        report = QPushButton("Exporter le rapport PDF")
        report.clicked.connect(self.export_report)
        sidebar_layout.addWidget(report)
        splitter.addWidget(sidebar)

        self.pages = QStackedWidget()
        splitter.addWidget(self.pages)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([280, 900])
        self.tree_page = WorldbuildingTree(self.store)
        self.tree_page.open_node.connect(self.open_node)
        self.pages.addWidget(self.tree_page)

        note_page = QWidget()
        note_layout = QVBoxLayout(note_page)
        note_header = QHBoxLayout()
        self.note_title = QLabel()
        self.note_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        note_header.addWidget(self.note_title, 1)
        self.markdown_preview_button = QPushButton("Aperçu Markdown")
        self.markdown_preview_button.setCheckable(True)
        self.markdown_preview_button.toggled.connect(self._toggle_markdown_preview)
        note_header.addWidget(self.markdown_preview_button)
        save = QPushButton("Enregistrer")
        save.clicked.connect(self.save_note)
        note_header.addWidget(save)
        note_layout.addLayout(note_header)
        self.note_editor = ReferenceEditor(self.reference_nodes)
        self.note_editor.referenceActivated.connect(self.open_reference)
        self.note_editor.setPlaceholderText("Écrivez en Markdown… Tapez # pour référencer un élément de la carte.")
        self.note_preview = QTextBrowser()
        self.note_preview.setOpenLinks(False)
        self.note_preview.anchorClicked.connect(self._open_preview_link)
        self.note_views = QStackedWidget()
        self.note_views.addWidget(self.note_editor)
        self.note_views.addWidget(self.note_preview)
        note_layout.addWidget(self.note_views, 1)
        self.pages.addWidget(note_page)
        self.save_shortcut = QShortcut(QKeySequence.StandardKey.Save, self)
        self.save_shortcut.activated.connect(self.save_note)

    def _toggle_markdown_preview(self, enabled: bool) -> None:
        if enabled:
            self._refresh_markdown_preview()
        self.note_views.setCurrentIndex(1 if enabled else 0)
        self.markdown_preview_button.setText("Modifier le texte" if enabled else "Aperçu Markdown")
        if not enabled:
            self.note_editor.setFocus()

    def _refresh_markdown_preview(self) -> None:
        if self.current_path is not None:
            self.note_preview.document().setBaseUrl(QUrl.fromLocalFile(str(self.current_path.parent) + "/"))
        self.note_preview.setMarkdown(self.note_editor.toPlainText())
        dark = self.note_preview.palette().color(QPalette.ColorRole.Base).lightness() < 128
        link_color = "#8bc9ff" if dark else "#205c99"
        self.note_preview.setHtml(self.note_preview.toHtml().replace("color:#0000ff", f"color:{link_color}"))

    def _open_preview_link(self, url: QUrl) -> None:
        if url.scheme() == "yuumi":
            self.open_reference(url.path())
        elif url.isRelative() and url.fragment() and not url.path():
            self.note_preview.scrollToAnchor(url.fragment())
        else:
            QDesktopServices.openUrl(self.note_preview.document().baseUrl().resolved(url))

    def reference_nodes(self):
        return list(walk(self.tree_page.tree)) if self.tree_page.tree else []

    def open_reference(self, key: str) -> None:
        node = self.tree_page.node(key)
        if node is None:
            QMessageBox.information(self, "Référence introuvable", "Cet élément n'existe plus dans la carte.")
        elif QApplication.activeModalWidget() is not None:
            self._preview_reference(node, QApplication.activeModalWidget())
        elif node["type"] == "rubrique":
            if self._confirm_leave_note():
                self.pages.setCurrentIndex(0)
                self.current_path = None
                self.tree_page.reveal_node(key)
        else:
            self.open_node(node)

    def _preview_reference(self, node: dict, parent) -> None:
        report = WorldbuildingReport(self.store, self.tree_page.tree)
        try:
            content = report.content(node)
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.warning(parent, "Référence illisible", str(exc))
            return
        if node["children"]:
            content += "<h3>Éléments associés</h3><ul>" + "".join(
                f'<li><a href="#node-{child["id"]}">{html.escape(child["name"])}</a></li>'
                for child in node["children"]) + "</ul>"
        dialog = QDialog(parent)
        dialog.setWindowTitle(node["name"])
        dialog.resize(650, 500)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenLinks(False)
        for url, image in report.images.items():
            browser.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(url), image)
        browser.setHtml(f"<h2>{html.escape(node['name'])}</h2>{content}")
        browser.anchorClicked.connect(lambda url: self.open_reference(url.fragment()[5:]) if url.fragment().startswith("node-") else None)
        layout.addWidget(browser)
        dialog.exec()

    def open_node(self, node: dict) -> None:
        kind = node["type"]
        if kind == "graphe":
            self.open_node_graph(node)
        elif kind in {"frise", "hierarchie", "tableau", "image"}:
            key = (node["id"], kind)
            window = self.object_windows.get(key)
            if window is None:
                window = ObjectWindow(self.store.root, node, self.reference_nodes, self.open_reference, self.styleSheet())
                window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                self.object_windows[key] = window
                window.destroyed.connect(lambda: self.object_windows.pop(key, None))
            window.show()
            window.raise_()
            window.activateWindow()
        else:
            self.open_node_note(node)

    def open_node_graph(self, node: dict) -> None:
        key = node["id"]
        window = self.node_graphs.get(key)
        if window is None:
            try:
                folder = self.store.root / "Objets"
                folder.mkdir(exist_ok=True)
                path = folder / f"{key}.graphe.json"
                window = GraphWindow(self.project_root, self.styleSheet(), reference_nodes=self.reference_nodes,
                                     reference_callback=self.open_reference, bound_path=path)
                if path.exists() and not window.load_graph(str(path)):
                    window.bound_path = None
                    window.close()
                    return
                window.current_path = path
                window.setWindowTitle(f"Graphe — {node['name']}")
            except OSError as exc:
                QMessageBox.critical(self, "Ouverture impossible", str(exc))
                return
            window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.node_graphs[key] = window
            window.destroyed.connect(lambda: self.node_graphs.pop(key, None))
        window.show()
        window.raise_()
        window.activateWindow()

    def open_node_note(self, node: dict) -> None:
        template = NODE_TYPES[node["type"]][1]
        if template is None or not self._confirm_leave_note():
            return
        try:
            folder = self.store.root / "Fiches"
            folder.mkdir(exist_ok=True)
            path = folder / f"{node['id']}.md"
            if not path.exists():
                with path.open("x", encoding="utf-8") as handle:
                    handle.write(f"# {node['name']}\n\n{template}")
        except OSError as exc:
            QMessageBox.warning(self, "Ouverture impossible", str(exc))
            return
        self._open_note(path, confirm=False)

    def export_report(self) -> None:
        if not self.tree_page.tree:
            return
        dirty_note = self.pages.currentIndex() == 1 and self.note_editor.document().isModified()
        dirty_objects = [window for window in self.object_windows.values() if window.dirty]
        dirty_graphs = [window for window in self.node_graphs.values() if window._serialize() != window._saved_snapshot]
        if dirty_note or dirty_objects or dirty_graphs:
            choice = QMessageBox.question(self, "Modifications non enregistrées",
                "Enregistrer les modifications ouvertes avant de générer le rapport ? Choisir Non utilise les versions enregistrées.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
            if choice == QMessageBox.StandardButton.Cancel:
                return
            if choice == QMessageBox.StandardButton.Yes:
                if dirty_note and not self.save_note():
                    return
                if any(not window.save() for window in dirty_objects):
                    return
                if any(not window.save_graph() for window in dirty_graphs):
                    return
        filename, _ = QFileDialog.getSaveFileName(self, "Exporter le rapport de worldbuilding",
                                                   str(self.project_root / "rapport_worldbuilding.pdf"), "Document PDF (*.pdf)")
        if not filename:
            return
        path = Path(filename)
        if path.suffix.lower() != ".pdf":
            path = path.with_suffix(".pdf")
        try:
            WorldbuildingReport(self.store, self.tree_page.tree).export_pdf(path)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            QMessageBox.critical(self, "Export impossible", str(exc))
            return
        QMessageBox.information(self, "Rapport exporté", f"Rapport enregistré dans :\n{path}")

    def _selected_directory(self) -> Path:
        index = self.files.currentIndex()
        path = Path(self.model.filePath(index)) if index.isValid() else self.store.root
        if path.is_file():
            path = path.parent
        path = path.resolve()
        return path if path.is_relative_to(self.store.root) and path.is_dir() else self.store.root

    def _new_path(self, title: str, suffix: str = "") -> Path | None:
        name, ok = QInputDialog.getText(self, title, "Nom :")
        name = name.strip()
        if not ok or not name:
            return None
        if name in (".", "..") or name.startswith(".") or "/" in name or "\\" in name:
            QMessageBox.warning(self, title, "Choisissez un nom de fichier simple et visible.")
            return None
        if suffix and not name.lower().endswith((".md", ".txt")):
            name += suffix
        path = self._selected_directory() / name
        if path.exists():
            QMessageBox.warning(self, title, "Un élément portant ce nom existe déjà.")
            return None
        return path

    def create_folder(self) -> None:
        path = self._new_path("Nouveau dossier")
        if path is not None:
            try:
                path.mkdir()
            except OSError as exc:
                QMessageBox.warning(self, "Création impossible", str(exc))

    def create_note(self) -> None:
        path = self._new_path("Nouvelle note", ".md")
        if path is not None and self._confirm_leave_note():
            try:
                with path.open("x", encoding="utf-8"):
                    pass
            except OSError as exc:
                QMessageBox.warning(self, "Création impossible", str(exc))
                return
            self._open_note(path, confirm=False)

    def _file_clicked(self, index) -> None:
        path = Path(self.model.filePath(index))
        if path.is_file() and path.suffix.lower() in (".md", ".txt"):
            self._open_note(path)

    def _open_note(self, path: Path, *, confirm: bool = True) -> None:
        if path == self.current_path and self.pages.currentIndex() == 1:
            return
        if confirm and not self._confirm_leave_note():
            return
        try:
            resolved = path.resolve()
            if not resolved.is_relative_to(self.store.root):
                raise ValueError("Le fichier est hors du dossier de planification.")
            text = resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.warning(self, "Ouverture impossible", str(exc))
            return
        self.current_path = resolved
        self.note_editor.setPlainText(text)
        self.note_editor.document().setModified(False)
        self.note_title.setText(resolved.relative_to(self.store.root).as_posix())
        if self.markdown_preview_button.isChecked():
            self._refresh_markdown_preview()
        self.pages.setCurrentIndex(1)

    def save_note(self) -> bool:
        if self.pages.currentIndex() != 1 or self.current_path is None:
            return True
        try:
            self.current_path.write_text(self.note_editor.toPlainText(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Enregistrement impossible", str(exc))
            return False
        self.note_editor.document().setModified(False)
        return True

    def _confirm_leave_note(self) -> bool:
        if self.pages.currentIndex() != 1 or not self.note_editor.document().isModified():
            return True
        choice = QMessageBox.question(self, "Note modifiée", "Enregistrer les modifications de cette note ?",
                                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        if choice == QMessageBox.StandardButton.Save:
            return self.save_note()
        return choice == QMessageBox.StandardButton.Discard

    def show_checklist(self) -> None:
        if self._confirm_leave_note():
            self.pages.setCurrentIndex(0)
            self.current_path = None

    def open_graph(self) -> None:
        graph = GraphWindow(self.project_root, self.styleSheet(), reference_nodes=self.reference_nodes,
                            reference_callback=self.open_reference)
        graph.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.graph_windows.append(graph)
        graph.destroyed.connect(lambda: self.graph_windows.remove(graph))
        graph.show()
        graph.raise_()
        graph.activateWindow()

    def closeEvent(self, event) -> None:
        if not self._confirm_leave_note():
            event.ignore()
            return
        for window in list(self.object_windows.values()):
            if not window.close():
                event.ignore()
                return
        for window in [*self.node_graphs.values(), *self.graph_windows]:
            if not window.close():
                event.ignore()
                return
        event.accept()
