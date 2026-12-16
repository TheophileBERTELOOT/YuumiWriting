from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QMarginsF, QObject, QRunnable, QSettings, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QPageLayout, QPageSize, QPdfWriter, QTextDocument
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QToolButton,
    QWidget,
)

from app.analysis.registry import AnalyzerRegistry
from app.analysis.analyzer_base import Indicator
from app.analysis.basic_stats import BasicStatsAnalyzer
from app.core.document_manager import DocumentManager
from app.core.docx_exporter import DocxExportError, DocxProjectExporter
from app.core.editing_progress import EditingProgressTracker
from app.core.latex_exporter import (
    LatexExportError,
    LatexProjectExporter,
    ensure_project_latex_defaults,
)
from app.core.progression import ProgressTracker
from app.core.phases import BookPhase
from app.core.settings import AppSettings
from app.core.text_corpus import TEXTS_DIRNAME
from app.llm.registry import LLMAnalysisRegistry
from app.llm.storage import LLMAnalysisStorage
from app.llm.worker import LLMAnalysisWorker
from app.ui.editor import TextEditor
from app.ui.editing_window import EditingWindow
from app.ui.file_tree import FileTree
from app.ui.folder_report import FolderReportWindow
from app.ui.worldbuilding_window import WorldbuildingWindow
from app.ui.indicators_panel import IndicatorsPanel
from app.ui.pdf_preview_window import PdfPreviewWindow
from app.ui.progression_window import ProgressionWindow


PDF_WORDS_PER_PAGE = 260


class NatureAnalysisSignals(QObject):
    finished = Signal(int, str, object)


class NatureAnalysisWorker(QRunnable):
    def __init__(
        self,
        generation: int,
        text: str,
        analyzers: AnalyzerRegistry,
    ) -> None:
        super().__init__()
        self.generation = generation
        self.text = text
        self.analyzers = analyzers
        self.signals = NatureAnalysisSignals()

    def run(self) -> None:
        try:
            indicators = self.analyzers.analyze_selected(self.text, {"Nature"})
        except Exception as exc:
            indicators = [
                Indicator(
                    "Nature",
                    "Erreur d'analyse",
                    str(exc),
                    "danger",
                )
            ]
        self.signals.finished.emit(self.generation, self.text, indicators)


class SynonymSearchSignals(QObject):
    finished = Signal(str, object, bool, str)


class SynonymSearchWorker(QRunnable):
    def __init__(self, word: str, masked_context: str) -> None:
        super().__init__()
        self.word = word
        self.masked_context = masked_context
        self.signals = SynonymSearchSignals()

    def run(self) -> None:
        from app.utils.synonyms import find_api_synonyms

        synonyms, error_message = find_api_synonyms(self.word)
        self.signals.finished.emit(self.word, synonyms, True, error_message)


class ReformulationSignals(QObject):
    finished = Signal(str, object, str)


class ReformulationWorker(QRunnable):
    def __init__(self, sentence: str, project_root: Path) -> None:
        super().__init__()
        self.sentence = sentence
        self.project_root = project_root
        self.signals = ReformulationSignals()

    def run(self) -> None:
        from app.utils.reformulation import generate_reformulations

        suggestions, error_message = generate_reformulations(
            self.sentence,
            limit=3,
            project_root=self.project_root,
        )
        self.signals.finished.emit(self.sentence, suggestions, error_message)


class MainWindow(QMainWindow):
    def __init__(self, project_root: Path) -> None:
        super().__init__()
        self.settings = AppSettings(default_project_root=project_root)
        self.user_settings = QSettings("YuumiWriting", "YuumiWriting")
        self.dark_mode = self.user_settings.value("appearance/dark_mode", False, type=bool)
        self.document_manager = DocumentManager()
        self.analyzers = AnalyzerRegistry()
        self.llm_registry = LLMAnalysisRegistry()
        self.llm_storage = LLMAnalysisStorage(project_root)
        self.progress_tracker = ProgressTracker(
            project_root,
            self.settings.accepted_extensions,
        )

        # Indicateurs visibles dans la barre de droite.
        # Au départ tout est désactivé : l'utilisateur coche ce qu'il veut voir.
        self.enabled_indicator_names: set[str] = set()
        self.indicator_actions: dict[str, QAction] = {}
        self.enabled_llm_indicator_names: set[str] = set()
        self.llm_indicator_actions: dict[str, QAction] = {}
        self.analysis_group_actions: dict[str, list[QAction]] = {}
        self.analysis_group_selectors: dict[str, QAction] = {}
        self.analysis_pool = QThreadPool.globalInstance()
        self.llm_pool = QThreadPool(self)
        self.llm_pool.setMaxThreadCount(1)
        self._nature_generation = 0
        self._nature_worker_running = False
        self._pending_nature_request: tuple[int, str] | None = None
        self._nature_cache: tuple[str, list[Indicator]] | None = None
        self._synonym_worker: SynonymSearchWorker | None = None
        self._synonym_indicator: Indicator | None = None
        self._synonym_word = ""
        self._reformulation_worker: ReformulationWorker | None = None
        self._reformulation_indicator: Indicator | None = None
        self._reformulation_sentence = ""
        self._llm_worker_running = False
        self._active_llm_worker: LLMAnalysisWorker | None = None
        self._active_llm_source_path: Path | None = None
        self._active_llm_fingerprint: tuple[str, str, int] | None = None
        self._pending_llm_request: tuple[LLMAnalysisStorage, Path, str] | None = None
        self.folder_report_window: FolderReportWindow | None = None
        self.worldbuilding_windows: list[WorldbuildingWindow] = []
        self.progression_window: ProgressionWindow | None = None
        self.editing_window: EditingWindow | None = None
        self.pdf_preview_window: PdfPreviewWindow | None = None

        self.setWindowTitle("YuumiWriting")
        self._ensure_project_defaults(project_root)

        self.file_tree = FileTree(project_root, self.settings.accepted_extensions)
        self.editor = TextEditor()
        self.indicators_panel = IndicatorsPanel()
        self.status_label = QLabel("Prêt")

        self._build_menus()
        self._build_layout()
        self._connect_signals()
        self._apply_styles()

        self.analysis_timer = QTimer(self)
        self.analysis_timer.setSingleShot(True)
        self.analysis_timer.setInterval(350)
        self.analysis_timer.timeout.connect(self.refresh_indicators)

        self.statusBar().addPermanentWidget(self.status_label)
        self.refresh_indicators()

    def _build_menus(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("Fichier")

        self.new_action = QAction("Nouveau", self)
        self.new_action.setShortcut(QKeySequence.New)

        self.open_action = QAction("Ouvrir un fichier...", self)
        self.open_action.setShortcut(QKeySequence.Open)

        self.open_folder_action = QAction("Ouvrir un dossier...", self)
        self.open_folder_action.setShortcut("Ctrl+Shift+O")

        self.save_action = QAction("Sauvegarder", self)
        self.save_action.setShortcut(QKeySequence.Save)

        self.save_as_action = QAction("Sauvegarder sous...", self)
        self.save_as_action.setShortcut(QKeySequence.SaveAs)

        self.quit_action = QAction("Quitter", self)
        self.quit_action.setShortcut(QKeySequence.Quit)

        file_menu.addAction(self.new_action)
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.open_folder_action)
        file_menu.addSeparator()
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        self.worldbuilding_action = QAction(BookPhase.WORLD_BUILDING.value, self)
        menu_bar.addAction(self.worldbuilding_action)
        self.phase_menus = {phase: menu_bar.addMenu(phase.value) for phase in BookPhase if phase != BookPhase.WORLD_BUILDING}
        writing_menu = self.phase_menus[BookPhase.WRITING]
        editing_menu = self.phase_menus[BookPhase.EDITING]
        sales_menu = self.phase_menus[BookPhase.SALES]

        self.writing_progression_action = QAction("Statistiques d'écriture", self)
        writing_menu.addAction(self.writing_progression_action)
        self.folder_report_action = QAction("Rapport du dossier", self)
        writing_menu.addAction(self.folder_report_action)
        stats_menu = writing_menu.addMenu("Statistiques du texte")
        self._add_group_selector(stats_menu, "stats")

        self.editing_action = QAction("Édition des chapitres", self)
        editing_menu.addAction(self.editing_action)
        self.editing_progression_action = QAction("Statistiques d'édition", self)
        editing_menu.addAction(self.editing_progression_action)
        editing_menu.addSeparator()
        self.find_replace_action = QAction("Rechercher et remplacer...", self)
        self.find_replace_action.setShortcut(QKeySequence.Find)
        editing_menu.addAction(self.find_replace_action)
        self.find_synonyms_action = QAction("Trouver synonyme", self)
        self.find_synonyms_action.setShortcut("Ctrl+L")
        editing_menu.addAction(self.find_synonyms_action)
        self.reformulate_action = QAction("Reformuler la sélection", self)
        self.reformulate_action.setShortcut("Ctrl+R")
        editing_menu.addAction(self.reformulate_action)
        editing_menu.addSeparator()
        syntax_menu = editing_menu.addMenu("Syntaxe")

        self.analyze_action = QAction("Rafraîchir l'analyse", self)
        self.analyze_action.setShortcut("Ctrl+Shift+R")
        syntax_menu.addAction(self.analyze_action)
        syntax_menu.addSeparator()
        self._add_group_selector(syntax_menu, "syntax")

        repetition_menu = editing_menu.addMenu("Répétition")
        self._add_group_selector(repetition_menu, "repetition")
        repetition_indicators = {
            "Répétition de phrases",
            "Répétition de mots",
        }
        grammar_menu = editing_menu.addMenu("Grammaire")
        self._add_group_selector(grammar_menu, "grammar")
        grammar_indicators = {"Nature"}

        for indicator_name in self.analyzers.available_indicator_names():
            if indicator_name in BasicStatsAnalyzer.INDICATOR_NAMES:
                target_menu = stats_menu
                group_name = "stats"
            elif indicator_name in repetition_indicators:
                target_menu = repetition_menu
                group_name = "repetition"
            elif indicator_name in grammar_indicators:
                target_menu = grammar_menu
                group_name = "grammar"
            else:
                target_menu = syntax_menu
                group_name = "syntax"
            action = QAction(indicator_name, self)
            action.setCheckable(True)
            action.setChecked(False)
            action.toggled.connect(
                lambda checked, name=indicator_name, group=group_name: self._toggle_indicator(
                    name,
                    checked,
                    group,
                )
            )
            self.indicator_actions[indicator_name] = action
            self.analysis_group_actions[group_name].append(action)
            target_menu.addAction(action)

        llm_menu = editing_menu.addMenu("Analyses IA")
        self._add_group_selector(llm_menu, "llm")
        if not self.llm_registry.definitions:
            empty_llm_action = QAction("Aucune analyse configurée", self)
            empty_llm_action.setEnabled(False)
            llm_menu.addAction(empty_llm_action)
        for definition in self.llm_registry.definitions:
            action = QAction(definition.name, self)
            action.setCheckable(True)
            action.toggled.connect(
                lambda checked, name=definition.name: self._toggle_llm_indicator(
                    name,
                    checked,
                    "llm",
                )
            )
            self.llm_indicator_actions[definition.name] = action
            self.analysis_group_actions["llm"].append(action)
            llm_menu.addAction(action)

        empty_sales = QAction("Aucun outil de vente disponible", self)
        empty_sales.setEnabled(False)
        sales_menu.addAction(empty_sales)
        view_menu = menu_bar.addMenu("Affichage")
        self.dark_mode_action = QAction("Mode sombre", self)
        self.dark_mode_action.setCheckable(True)
        self.dark_mode_action.setChecked(self.dark_mode)
        view_menu.addAction(self.dark_mode_action)
        self._build_export_pdf_corner(menu_bar)
        export_menu = writing_menu.addMenu("Exporter le manuscrit")
        export_menu.addAction(self.export_pdf_action)
        export_menu.addAction(self.export_docx_action)
        export_menu.addAction(self.preview_pdf_action)

    def _build_export_pdf_corner(self, menu_bar) -> None:
        corner = QWidget(self)
        corner.setObjectName("topBarExportGroup")
        layout = QHBoxLayout(corner)
        layout.setContentsMargins(6, 0, 10, 0)
        layout.setSpacing(8)

        separator = QFrame(corner)
        separator.setObjectName("topBarExportSeparator")
        separator.setFrameShape(QFrame.Shape.VLine)
        separator.setFrameShadow(QFrame.Shadow.Plain)

        self.export_pdf_button = QToolButton(corner)
        self.export_pdf_button.setObjectName("exportPdfButton")
        self.export_pdf_button.setText("Exporter")
        self.export_pdf_button.setToolTip("Exporter le manuscrit en PDF ou Word")
        self.export_pdf_button.setAutoRaise(True)
        self.export_pdf_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.export_pdf_action = QAction("Exporter en PDF", self)
        self.export_docx_action = QAction("Exporter en Word (.docx)", self)
        self.preview_pdf_action = QAction("Preview du PDF", self)
        self.export_pdf_button.setDefaultAction(self.export_pdf_action)
        self.export_pdf_button.setText("Exporter")
        export_menu = self.export_pdf_button.menu()
        if export_menu is None:
            export_menu = QMenu(self.export_pdf_button)
            self.export_pdf_button.setMenu(export_menu)
        export_menu.addAction(self.export_pdf_action)
        export_menu.addAction(self.export_docx_action)
        export_menu.addAction(self.preview_pdf_action)

        layout.addWidget(separator)
        layout.addWidget(self.export_pdf_button)
        menu_bar.setCornerWidget(corner, Qt.Corner.TopRightCorner)

    def _add_group_selector(self, menu, group_name: str) -> None:
        selector = QAction("Tout sélectionner", self)
        selector.setCheckable(True)
        selector.toggled.connect(
            lambda checked, group=group_name: self._toggle_analysis_group(
                group,
                checked,
            )
        )
        self.analysis_group_selectors[group_name] = selector
        self.analysis_group_actions[group_name] = []
        menu.addAction(selector)
        menu.addSeparator()

    def _build_layout(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.file_tree)
        splitter.addWidget(self.editor)
        splitter.addWidget(self.indicators_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 4)
        splitter.setStretchFactor(2, 1)
        splitter.setSizes([260, 850, 290])

        self.setCentralWidget(splitter)

    def _connect_signals(self) -> None:
        self.file_tree.file_selected.connect(self.open_path)
        self.file_tree.file_renamed.connect(self._on_file_renamed)
        self.file_tree.files_reordered.connect(self._on_files_reordered)
        self.editor.textChanged.connect(self._on_text_changed)

        self.new_action.triggered.connect(self.new_document)
        self.open_action.triggered.connect(self.open_file_dialog)
        self.open_folder_action.triggered.connect(self.open_folder_dialog)
        self.save_action.triggered.connect(self.save_document)
        self.save_as_action.triggered.connect(self.save_as_dialog)
        self.quit_action.triggered.connect(self.close)
        self.find_replace_action.triggered.connect(self.editor.open_find_replace)
        self.find_synonyms_action.triggered.connect(self.find_selected_word_synonyms)
        self.reformulate_action.triggered.connect(self.reformulate_selected_sentence)
        self.analyze_action.triggered.connect(self.refresh_indicators)
        self.folder_report_action.triggered.connect(self.open_folder_report)
        self.worldbuilding_action.triggered.connect(self.open_worldbuilding)
        self.writing_progression_action.triggered.connect(
            lambda: self.open_progression(BookPhase.WRITING)
        )
        self.editing_progression_action.triggered.connect(
            lambda: self.open_progression(BookPhase.EDITING)
        )
        self.editing_action.triggered.connect(self.open_editing)
        self.export_pdf_action.triggered.connect(self.export_project_pdf)
        self.export_docx_action.triggered.connect(self.export_project_docx)
        self.preview_pdf_action.triggered.connect(self.preview_project_pdf)
        self.dark_mode_action.toggled.connect(self._set_dark_mode)

    def _apply_styles(self) -> None:
        dark_style = """
            QMainWindow {
                background: #202124;
            }
            QWidget#worldbuildingRoot QLabel, QWidget#objectRoot QLabel {
                color: #eeeeee;
            }
            QDialog#worldbuildingNodeDialog { background: #26272d; color: #eeeeee; }
            QDialog#worldbuildingNodeDialog QLabel { color: #eeeeee; }
            QDialog#worldbuildingNodeDialog QComboBox { background: #33343a; color: #eeeeee; border: 1px solid #555862; padding: 5px; }
            QDialog#worldbuildingNodeDialog QAbstractItemView { background: #33343a; color: #eeeeee; selection-background-color: #526b8e; }
            QMenuBar {
                background: #2d2e33;
                color: white;
                padding: 3px;
            }
            QMenuBar::item {
                background: transparent;
                padding: 6px 12px;
            }
            QMenuBar::item:selected {
                background: #44464d;
                border-radius: 4px;
            }
            QMenuBar::separator {
                width: 1px;
                background: #5b5d66;
                margin: 5px 7px;
            }
            QWidget#topBarExportGroup {
                background: #2d2e33;
            }
            QFrame#topBarExportSeparator {
                color: #5b5d66;
                background: #5b5d66;
                margin: 5px 0;
                max-width: 1px;
            }
            QToolButton#exportPdfButton {
                background: transparent;
                color: white;
                border: none;
                padding: 6px 12px;
                font-weight: 600;
            }
            QToolButton#exportPdfButton:hover {
                background: #44464d;
                border-radius: 4px;
            }
            QMenu {
                background: #2d2e33;
                color: white;
                border: 1px solid #44464d;
            }
            QMenu::item {
                padding: 7px 28px 7px 24px;
            }
            QMenu::item:selected {
                background: #555862;
            }
            QTextEdit {
                background: #1e1f22;
                color: #e8e6e3;
                padding: 22px;
                border: none;
                selection-background-color: #d9c7a3;
            }
            QPlainTextEdit, QTableWidget {
                background: #1e1f22;
                color: #e8e6e3;
                selection-background-color: #405674;
            }
            QTreeView {
                background: #26272b;
                color: #eeeeee;
                border: none;
                padding: 4px;
            }
            QScrollArea {
                background: #26272b;
                border: none;
            }
            QScrollArea#indicatorsPanel,
            QScrollArea#indicatorsPanel > QWidget > QWidget,
            QWidget#indicatorsContainer {
                background: #26272b;
            }
            QWidget#indicatorCard {
                background: #33343a;
                border-radius: 8px;
                color: #eeeeee;
            }
            QWidget#indicatorCard QLabel,
            QWidget#indicatorCard QToolButton {
                color: #eeeeee;
            }
            QWidget#indicatorCard[severity="success"] {
                border-left: 5px solid #76b37a;
            }
            QWidget#indicatorCard[severity="warning"] {
                border-left: 5px solid #d6aa4c;
            }
            QWidget#indicatorCard[severity="danger"] {
                border-left: 5px solid #d46a6a;
            }
            QWidget#indicatorCard[severity="info"] {
                border-left: 5px solid #7ca6d9;
            }
            QStatusBar {
                background: #2d2e33;
                color: white;
            }
            QLineEdit, QPushButton {
                background: #33343a;
                color: #eeeeee;
                border: 1px solid #555862;
                padding: 5px;
            }
            """
        light_style = """
            QMainWindow { background: #f3f3f3; }
            QWidget#worldbuildingRoot QLabel, QWidget#objectRoot QLabel { color: #202124; }
            QMenuBar, QWidget#topBarExportGroup, QStatusBar {
                background: #f7f7f7; color: #202124;
            }
            QMenuBar { padding: 3px; }
            QMenuBar::item { background: transparent; padding: 6px 12px; }
            QMenuBar::item:selected { background: #e1e3e6; border-radius: 4px; }
            QFrame#topBarExportSeparator { color: #c5c7ca; background: #c5c7ca; margin: 5px 0; max-width: 1px; }
            QToolButton#exportPdfButton { background: transparent; color: #202124; border: none; padding: 6px 12px; font-weight: 600; }
            QToolButton#exportPdfButton:hover { background: #e1e3e6; border-radius: 4px; }
            QMenu { background: white; color: #202124; border: 1px solid #c9cbd0; }
            QMenu::item { padding: 7px 28px 7px 24px; }
            QMenu::item:selected { background: #e7edf7; }
            QTextEdit { background: #fbf7ef; color: #000000; padding: 22px; border: none; selection-background-color: #d9c7a3; }
            QTreeView, QScrollArea, QScrollArea > QWidget > QWidget { background: #f1f2f4; color: #202124; border: none; }
            QScrollArea#indicatorsPanel,
            QScrollArea#indicatorsPanel > QWidget > QWidget,
            QWidget#indicatorsContainer { background: #f1f2f4; }
            QTreeView { padding: 4px; }
            QWidget#indicatorCard { background: white; border-radius: 8px; color: #202124; }
            QWidget#indicatorCard QLabel, QWidget#indicatorCard QToolButton { color: #202124; }
            QWidget#indicatorCard[severity="success"] { border-left: 5px solid #4d8c52; }
            QWidget#indicatorCard[severity="warning"] { border-left: 5px solid #b38322; }
            QWidget#indicatorCard[severity="danger"] { border-left: 5px solid #bd4f4f; }
            QWidget#indicatorCard[severity="info"] { border-left: 5px solid #5685bd; }
            QStatusBar { border-top: 1px solid #d4d5d8; }
            """
        self.setStyleSheet(dark_style if self.dark_mode else light_style)
        self.editor.set_dark_mode(self.dark_mode)

    def _set_dark_mode(self, enabled: bool) -> None:
        self.dark_mode = enabled
        self.user_settings.setValue("appearance/dark_mode", enabled)
        self._apply_styles()
        for window in (
            self.folder_report_window,
            *self.worldbuilding_windows,
            self.progression_window,
            self.editing_window,
            self.pdf_preview_window,
        ):
            if window is not None:
                window.setStyleSheet(self.styleSheet())
        for world in self.worldbuilding_windows:
            if world.markdown_preview_button.isChecked():
                world._refresh_markdown_preview()
            for window in (*world.object_windows.values(), *world.node_graphs.values(), *world.graph_windows):
                window.setStyleSheet(self.styleSheet())

    def _toggle_indicator(
        self,
        indicator_name: str,
        checked: bool,
        group_name: str,
    ) -> None:
        if checked:
            self.enabled_indicator_names.add(indicator_name)
        else:
            self.enabled_indicator_names.discard(indicator_name)
        self._sync_group_selector(group_name)
        self.refresh_indicators()

    def _toggle_analysis_group(self, group_name: str, checked: bool) -> None:
        actions = self.analysis_group_actions.get(group_name, [])
        for action in actions:
            action.blockSignals(True)
            action.setChecked(checked)
            action.blockSignals(False)
            if group_name == "llm":
                if checked:
                    self.enabled_llm_indicator_names.add(action.text())
                else:
                    self.enabled_llm_indicator_names.discard(action.text())
            elif checked:
                self.enabled_indicator_names.add(action.text())
            else:
                self.enabled_indicator_names.discard(action.text())
        self.refresh_indicators()

    def _sync_group_selector(self, group_name: str) -> None:
        selector = self.analysis_group_selectors.get(group_name)
        actions = self.analysis_group_actions.get(group_name, [])
        if selector is None:
            return
        all_checked = bool(actions) and all(action.isChecked() for action in actions)
        selector.blockSignals(True)
        selector.setChecked(all_checked)
        selector.blockSignals(False)

    def _on_text_changed(self) -> None:
        self.document_manager.mark_dirty()
        self._update_window_title()
        self.analysis_timer.start()

    def _maybe_discard_changes(self) -> bool:
        if not self.document_manager.is_dirty:
            return True

        answer = QMessageBox.question(
            self,
            "Modifications non sauvegardées",
            "Le document courant a des modifications non sauvegardées. Continuer ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def new_document(self) -> None:
        if not self._maybe_discard_changes():
            return
        self.document_manager.new_document()
        self.editor.set_text("")
        self.document_manager.is_dirty = False
        self._update_window_title()
        self.refresh_indicators()

    def open_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Ouvrir un dossier de roman",
            str(self.settings.default_project_root),
        )
        if not folder:
            return

        project_root = Path(folder)
        self._ensure_project_defaults(project_root)
        self.settings.default_project_root = project_root
        self.file_tree.set_project_root(project_root)
        self.progress_tracker = ProgressTracker(
            project_root,
            self.settings.accepted_extensions,
        )
        self.llm_storage = LLMAnalysisStorage(project_root)
        self.status_label.setText(f"Dossier ouvert : {project_root.name}")

    def open_file_dialog(self) -> None:
        if not self._maybe_discard_changes():
            return

        filter_text = "Textes LaTeX (*.tex *.txt *.md);;Tous les fichiers (*)"
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Ouvrir un fichier",
            str(self.settings.default_project_root),
            filter_text,
        )
        if filename:
            self.open_path(Path(filename))

    def open_path(self, path: Path) -> None:
        if not self._maybe_discard_changes():
            return
        try:
            content = self.document_manager.open_file(path)
        except Exception as exc:
            QMessageBox.critical(self, "Erreur d'ouverture", str(exc))
            return

        self.editor.blockSignals(True)
        self.editor.set_text(content)
        self.editor.blockSignals(False)
        self.document_manager.is_dirty = False
        self._update_window_title()
        self.refresh_indicators()
        self.status_label.setText(f"Ouvert : {path.name}")

    def save_document(self) -> None:
        if self.document_manager.current_path is None:
            self.save_as_dialog()
            return
        try:
            path = self.document_manager.save(self.editor.text())
        except Exception as exc:
            QMessageBox.critical(self, "Erreur de sauvegarde", str(exc))
            return
        self._update_window_title()
        self._record_progress()
        self.status_label.setText(f"Sauvegardé : {path.name}")
        self._request_llm_analysis(path, self.editor.text())

    def save_as_dialog(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Sauvegarder sous",
            str(self.settings.default_project_root / TEXTS_DIRNAME / "nouveau_chapitre.tex"),
            "Textes LaTeX (*.tex *.txt *.md);;Tous les fichiers (*)",
        )
        if not filename:
            return
        try:
            path = self.document_manager.save_as(Path(filename), self.editor.text())
        except Exception as exc:
            QMessageBox.critical(self, "Erreur de sauvegarde", str(exc))
            return
        self._update_window_title()
        self._record_progress()
        self.status_label.setText(f"Sauvegardé : {path.name}")
        self._request_llm_analysis(path, self.editor.text())

    def open_folder_report(self) -> None:
        self.folder_report_window = FolderReportWindow(
            self.file_tree.project_root,
            self.settings.accepted_extensions,
            self.analyzers,
            self.styleSheet(),
        )
        self.folder_report_window.show()
        self.folder_report_window.raise_()
        self.folder_report_window.activateWindow()

    def open_worldbuilding(self) -> None:
        project_root = self.file_tree.project_root.resolve()
        window = next((w for w in self.worldbuilding_windows if w.project_root == project_root), None)
        if window is None:
            try:
                window = WorldbuildingWindow(project_root, self.styleSheet())
            except OSError as exc:
                QMessageBox.critical(self, "Univers et planification", f"Impossible d'ouvrir cet espace : {exc}")
                return
            window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.worldbuilding_windows.append(window)
            window.destroyed.connect(lambda: self.worldbuilding_windows.remove(window))
        window.show()
        window.raise_()
        window.activateWindow()

    def open_progression(self, phase: BookPhase = BookPhase.WRITING) -> None:
        self.progression_window = ProgressionWindow(
            self.file_tree.project_root,
            self.settings.accepted_extensions,
            self.styleSheet(),
            phase=phase,
        )
        self.progression_window.show()
        self.progression_window.raise_()
        self.progression_window.activateWindow()

    def open_editing(self) -> None:
        self.editing_window = EditingWindow(
            self.file_tree.project_root,
            self.settings.accepted_extensions,
            self.styleSheet(),
        )
        self.editing_window.show()
        self.editing_window.raise_()
        self.editing_window.activateWindow()

    def _on_files_reordered(self, path_mapping: dict[Path, Path]) -> None:
        self._remap_project_paths(path_mapping, "Réordonner les chapitres")
        self.status_label.setText("Chapitres réordonnés et renumérotés")

    def _on_file_renamed(self, old_path: Path, new_path: Path) -> None:
        self._remap_project_paths({old_path: new_path}, "Renommer le fichier")
        self.status_label.setText(f"Renommé : {old_path.name} → {new_path.name}")
        self.refresh_indicators()

    def _remap_project_paths(self, path_mapping: dict[Path, Path], warning_title: str) -> None:
        resolved_mapping = {old.resolve(): new.resolve() for old, new in path_mapping.items()}
        current_path = self.document_manager.current_path
        if current_path is not None:
            new_current = resolved_mapping.get(current_path.resolve())
            if new_current is not None:
                self.document_manager.current_path = new_current
                self._update_window_title()

        try:
            self.progress_tracker.remap_paths(resolved_mapping)
            EditingProgressTracker(
                self.file_tree.project_root,
                self.settings.accepted_extensions,
            ).remap_chapter_paths(resolved_mapping)
        except Exception as exc:
            QMessageBox.warning(
                self,
                warning_title,
                f"Les fichiers ont été renommés, mais un suivi n'a pas pu être mis à jour : {exc}",
            )

    def export_project_pdf(self) -> None:
        root = self.file_tree.project_root
        exporter = self._project_latex_exporter(root)
        paths = exporter.source_paths()
        if not paths:
            QMessageBox.information(
                self,
                "Export PDF",
                f"Aucun fichier numerote trouve dans le dossier {TEXTS_DIRNAME}. Renomme les chapitres avec un chiffre, "
                "par exemple chapitre 1.tex, chapitre 2.tex.",
            )
            return

        default_path = root / f"{root.name}.pdf"
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Sauvegarder le PDF",
            str(default_path),
            "PDF (*.pdf)",
        )
        if not filename:
            return

        output_path = Path(filename)
        if output_path.suffix.lower() != ".pdf":
            output_path = output_path.with_suffix(".pdf")

        try:
            result = exporter.export_pdf(output_path)
        except LatexExportError as exc:
            QMessageBox.critical(self, "Export PDF impossible", str(exc))
            return
        except Exception as exc:
            QMessageBox.critical(self, "Export PDF impossible", str(exc))
            return

        self.status_label.setText(
            f"PDF sauvegardé : {result.pdf_path.name} ({result.source_count} fichier"
            f"{'s' if result.source_count != 1 else ''})"
        )

    def preview_project_pdf(self) -> None:
        root = self.file_tree.project_root
        preview_path = root / ".yuumi_latex" / "preview.pdf"
        try:
            result = self._project_latex_exporter(root).export_pdf(preview_path)
        except LatexExportError as exc:
            QMessageBox.critical(self, "Preview PDF impossible", str(exc))
            return
        except Exception as exc:
            QMessageBox.critical(self, "Preview PDF impossible", str(exc))
            return

        self.pdf_preview_window = PdfPreviewWindow(result.pdf_path, self.styleSheet())
        self.pdf_preview_window.show()
        self.pdf_preview_window.raise_()
        self.pdf_preview_window.activateWindow()
        self.status_label.setText(f"Preview PDF : {result.source_count} fichier(s)")

    def export_project_docx(self) -> None:
        root = self.file_tree.project_root
        exporter = DocxProjectExporter(root, self.settings.accepted_extensions)
        if not exporter.source_paths():
            QMessageBox.information(
                self,
                "Export Word",
                f"Aucun fichier numerote trouve dans le dossier {TEXTS_DIRNAME}.",
            )
            return

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Sauvegarder le document Word",
            str(root / f"{root.name}.docx"),
            "Document Word (*.docx)",
        )
        if not filename:
            return

        try:
            result = exporter.export_docx(Path(filename))
        except DocxExportError as exc:
            QMessageBox.critical(self, "Export Word impossible", str(exc))
            return
        except Exception as exc:
            QMessageBox.critical(self, "Export Word impossible", str(exc))
            return

        self.status_label.setText(
            f"Word sauvegarde : {result.docx_path.name} ({result.source_count} fichier"
            f"{'s' if result.source_count != 1 else ''})"
        )

    def _ensure_project_defaults(self, project_root: Path) -> None:
        try:
            ensure_project_latex_defaults(project_root)
        except Exception as exc:
            QMessageBox.warning(
                self,
                "Initialisation LaTeX",
                "Le dossier notes ou le fichier de commandes LaTeX n'a pas pu "
                f"etre cree : {exc}",
            )

    def _project_latex_exporter(self, root: Path) -> LatexProjectExporter:
        return LatexProjectExporter(root, self.settings.accepted_extensions)

    def _write_project_pdf(self, root: Path, paths: list[Path], output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        writer = QPdfWriter(str(output_path))
        writer.setTitle(f"{root.name} - manuscrit")
        writer.setCreator("YuumiWriting")
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A5))
        writer.setPageMargins(
            QMarginsF(6, 7, 6, 7),
            QPageLayout.Unit.Millimeter,
        )

        blocks = []
        for path in paths:
            content = path.read_text(encoding="utf-8", errors="replace")
            blocks.extend(self._pdf_blocks_from_text(content))

        pages = self._paginate_pdf_blocks(blocks, PDF_WORDS_PER_PAGE)
        page_html = "\n".join(
            self._pdf_page_html(page, index)
            for index, page in enumerate(pages)
        )

        document = QTextDocument()
        document.setDocumentMargin(0)
        document.setHtml(
            """
            <html>
            <head>
            <style>
                body {
                    color: #15110f;
                    font-family: Georgia, "DejaVu Serif", "Times New Roman", serif;
                    font-size: 10.2pt;
                    line-height: 1.25;
                    text-align: justify;
                }
                h2.chapter {
                    color: #15110f;
                    font-size: 16pt;
                    font-weight: 600;
                    margin: 18px 0 14px 0;
                    text-align: center;
                }
                h3.subchapter {
                    color: #2c2520;
                    font-size: 12pt;
                    font-style: italic;
                    font-weight: 400;
                    margin: 14px 0 10px 0;
                    text-align: center;
                }
                .page {
                    min-height: 100%;
                }
                .page + .page {
                    page-break-before: always;
                }
                .title-page {
                    text-align: center;
                }
                .title-page h1 {
                    font-size: 22pt;
                    font-weight: 500;
                    margin-top: 110px;
                }
                p.scenechange {
                    margin: 14px 0;
                    text-align: center;
                    text-indent: 0;
                }
                p {
                    margin: 0 0 4px 0;
                    text-indent: 13px;
                }
                p.dialogue {
                    margin-left: 13px;
                    text-indent: 0;
                }
            </style>
            </head>
            <body>
            """
            + f'<section class="page title-page"><h1>{html.escape(root.name)}</h1></section>'
            + page_html
            + """
            </body>
            </html>
            """
        )
        document.print_(writer)

    def _pdf_blocks_from_text(self, content: str) -> list[tuple[str, str]]:
        blocks: list[tuple[str, str]] = []
        buffer: list[str] = []
        index = 0
        tags = {
            "rep": "dialogue",
            "chapter": "chapter",
            "chaptersubtitle": "subchapter",
            "subchapter": "subchapter",
        }

        def flush_buffer() -> None:
            text = "".join(buffer)
            buffer.clear()
            for paragraph in self._split_pdf_paragraphs(text):
                blocks.append(("paragraph", paragraph))

        while index < len(content):
            matched = False
            if content.startswith("\\scenechange", index):
                next_index = index + len("\\scenechange")
                if next_index >= len(content) or not content[next_index].isalpha():
                    flush_buffer()
                    blocks.append(("scenechange", "* * *"))
                    index = next_index
                    continue
            for tag, kind in tags.items():
                opening = f"\\{tag}" + "{"
                if not content.startswith(opening, index):
                    continue
                inner, end_index = self._read_braced_text(content, index + len(opening))
                if inner is None:
                    continue
                flush_buffer()
                clean_inner = " ".join(inner.split())
                if clean_inner:
                    blocks.append((kind, clean_inner))
                index = end_index
                matched = True
                break
            if matched:
                continue
            buffer.append(content[index])
            index += 1

        flush_buffer()
        return blocks

    def _read_braced_text(self, content: str, start: int) -> tuple[str | None, int]:
        depth = 1
        index = start
        while index < len(content):
            char = content[index]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return content[start:index], index + 1
            elif char == "]" and depth == 1:
                return content[start:index], index + 1
            index += 1
        return None, start

    def _split_pdf_paragraphs(self, text: str) -> list[str]:
        paragraphs = []
        current = []
        for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            stripped = line.strip()
            if not stripped:
                if current:
                    paragraphs.append(" ".join(current))
                    current = []
                continue
            current.append(stripped)
        if current:
            paragraphs.append(" ".join(current))
        return paragraphs

    def _paginate_pdf_blocks(
        self,
        blocks: list[tuple[str, str]],
        words_per_page: int,
    ) -> list[list[tuple[str, str]]]:
        pages: list[list[tuple[str, str]]] = []
        current: list[tuple[str, str]] = []
        current_words = 0

        def finish_page() -> None:
            nonlocal current, current_words
            if current:
                pages.append(current)
            current = []
            current_words = 0

        for kind, text in blocks:
            if kind == "chapter" and current:
                finish_page()

            words = text.split()
            if kind not in {"paragraph", "dialogue"}:
                current.append((kind, text))
                continue

            while words:
                available = words_per_page - current_words
                if available <= 0:
                    finish_page()
                    continue
                if current_words and len(words) > available:
                    current.append((kind, " ".join(words[:available])))
                    words = words[available:]
                    finish_page()
                    continue
                if not current_words and len(words) > words_per_page:
                    current.append((kind, " ".join(words[:words_per_page])))
                    words = words[words_per_page:]
                    finish_page()
                    continue
                if current_words + len(words) > words_per_page:
                    finish_page()
                    continue
                current.append((kind, " ".join(words)))
                current_words += len(words)
                words = []
                if current_words >= words_per_page:
                    finish_page()

        finish_page()
        return pages or [[]]

    def _pdf_page_html(self, page: list[tuple[str, str]], index: int) -> str:
        parts = [f'<section class="page" data-page="{index + 1}">']
        for kind, text in page:
            escaped = html.escape(text)
            if kind == "chapter":
                parts.append(f'<h2 class="chapter">{escaped}</h2>')
            elif kind == "subchapter":
                parts.append(f'<h3 class="subchapter">{escaped}</h3>')
            elif kind == "scenechange":
                parts.append(f'<p class="scenechange">{escaped}</p>')
            elif kind == "dialogue":
                parts.append(f'<p class="dialogue">&mdash; {escaped}</p>')
            else:
                parts.append(f"<p>{escaped}</p>")
        parts.append("</section>")
        return "\n".join(parts)

    def _record_progress(self) -> None:
        try:
            self.progress_tracker.record_save()
        except Exception as exc:
            QMessageBox.warning(
                self,
                "Suivi de progression",
                "Le document a été sauvegardé, mais le journal de progression "
                f"n’a pas pu être mis à jour : {exc}",
            )

    def _toggle_llm_indicator(
        self,
        indicator_name: str,
        checked: bool,
        group_name: str,
    ) -> None:
        if checked:
            self.enabled_llm_indicator_names.add(indicator_name)
        else:
            self.enabled_llm_indicator_names.discard(indicator_name)
        self._sync_group_selector(group_name)
        self.refresh_indicators()

    def _cached_llm_indicators(self) -> list[Indicator]:
        selected_names = self._selected_llm_indicator_names()
        if not selected_names:
            return []
        source_path = self.document_manager.current_path
        if source_path is None:
            return []
        indicators: list[Indicator] = []
        if (
            self._llm_worker_running
            and self._active_llm_source_path is not None
            and self._active_llm_source_path.resolve() == source_path.resolve()
        ):
            indicators.append(
                Indicator(
                    "Analyses IA",
                    "Analyse en cours…",
                    "Une seule requête OpenAI traite toutes les analyses IA.",
                    "info",
                )
            )
        try:
            cached = self.llm_storage.load(source_path)
        except Exception as exc:
            indicators.append(
                Indicator(
                    "Analyses IA",
                    "Cache illisible",
                    str(exc),
                    "danger",
                )
            )
            return indicators

        for name in selected_names:
            definition = self.llm_registry.by_name(name)
            if definition is None:
                continue
            result = cached["analyses"].get(definition.key) if cached else None
            if not isinstance(result, dict):
                indicators.append(
                    Indicator(
                        name,
                        "En attente d’une sauvegarde",
                        "Utilisez Ctrl+S pour lancer la prochaine analyse IA.",
                        "info",
                    )
                )
                continue
            if "score" in result:
                try:
                    score = min(max(float(result["score"]), 0.0), 1.0)
                except (TypeError, ValueError):
                    score = 0.0
                analysis = str(result.get("analysis", ""))
                examples = result.get("examples", [])
                if isinstance(examples, list) and examples:
                    example_text = "\n".join(
                        f"• « {example} »" for example in examples
                    )
                    detail = f"{analysis}\n\nExemples :\n{example_text}"
                else:
                    detail = analysis
                severity = (
                    "success"
                    if score >= 0.8
                    else "info"
                    if score >= 0.55
                    else "warning"
                    if score >= 0.3
                    else "danger"
                )
                indicators.append(
                    Indicator(
                        name,
                        f"Score : {score:.2f} / 1",
                        detail,
                        severity,
                    )
                )
                continue
            indicators.append(
                Indicator(
                    name,
                    str(result.get("value", "")),
                    str(result.get("detail", "")),
                    str(result.get("severity", "info")),
                )
            )
        return indicators

    def _selected_llm_indicator_names(self) -> set[str]:
        """Prend les cases visibles comme source de vérité pour l'affichage."""
        return {
            name
            for name, action in self.llm_indicator_actions.items()
            if action.isChecked()
        }

    def _request_llm_analysis(self, source_path: Path, text: str) -> None:
        definitions = self.llm_registry.definitions
        if not self._selected_llm_indicator_names() or not definitions:
            return
        from app.llm.service import LLMAnalysisService

        prompt_version = LLMAnalysisService.PROMPT_VERSION
        expected_keys = {definition.key for definition in definitions}
        fingerprint = (
            str(self.llm_storage.cache_path(source_path)),
            self.llm_storage.content_hash(text),
            prompt_version,
        )
        if fingerprint == self._active_llm_fingerprint:
            return
        try:
            if self.llm_storage.is_current(
                source_path,
                text,
                expected_keys,
                prompt_version,
            ):
                self.refresh_indicators()
                return
        except Exception:
            pass
        request = (self.llm_storage, source_path, text)
        if self._llm_worker_running:
            self._pending_llm_request = request
            return
        self._start_llm_analysis(*request)

    def _start_llm_analysis(
        self,
        storage: LLMAnalysisStorage,
        source_path: Path,
        text: str,
    ) -> None:
        self._llm_worker_running = True
        self._active_llm_source_path = source_path
        from app.llm.service import LLMAnalysisService

        self._active_llm_fingerprint = (
            str(storage.cache_path(source_path)),
            storage.content_hash(text),
            LLMAnalysisService.PROMPT_VERSION,
        )
        self.status_label.setText(f"Analyse IA en cours : {source_path.name}…")
        worker = LLMAnalysisWorker(
            storage,
            source_path,
            text,
            self.llm_registry.definitions,
        )
        worker.signals.finished.connect(self._on_llm_analysis_finished)
        worker.signals.failed.connect(self._on_llm_analysis_failed)
        self._active_llm_worker = worker
        self.refresh_indicators()
        self.llm_pool.start(worker)

    def _on_llm_analysis_finished(self, source_path: object, analyses: object) -> None:
        self._llm_worker_running = False
        self._active_llm_worker = None
        self._active_llm_source_path = None
        self._active_llm_fingerprint = None
        try:
            path = Path(source_path) if source_path is not None else None
        except TypeError:
            path = None
        if path is not None:
            self.status_label.setText(f"Analyse IA sauvegardée : {path.name}")
        # Recharge toujours le cache du document actuellement affiché. Cela
        # reste correct même si l'utilisateur a changé d'onglet entre-temps.
        self.refresh_indicators()
        self._start_pending_llm_request()

    def _on_llm_analysis_failed(self, source_path: object, message: str) -> None:
        self._llm_worker_running = False
        self._active_llm_worker = None
        self._active_llm_source_path = None
        self._active_llm_fingerprint = None
        try:
            name = Path(source_path).name if source_path is not None else "le document"
        except TypeError:
            name = "le document"
        QMessageBox.warning(
            self,
            "Analyse IA impossible",
            f"L’analyse de {name} a échoué : {message}",
        )
        self._start_pending_llm_request()

    def _start_pending_llm_request(self) -> None:
        if self._pending_llm_request is None:
            return
        pending = self._pending_llm_request
        self._pending_llm_request = None
        self._start_llm_analysis(*pending)

    def refresh_indicators(self) -> None:
        text = self.editor.text()
        regular_names = self.enabled_indicator_names - {"Nature"}
        visible_indicators = self.analyzers.analyze_selected(
            text,
            regular_names,
        )
        visible_indicators.extend(self._cached_llm_indicators())
        if self._synonym_indicator is not None:
            visible_indicators.append(self._synonym_indicator)
        if self._reformulation_indicator is not None:
            visible_indicators.append(self._reformulation_indicator)

        if "Nature" not in self.enabled_indicator_names:
            self._nature_generation += 1
            self._pending_nature_request = None
            self.indicators_panel.set_indicators(visible_indicators)
            return

        if self._nature_cache is not None and self._nature_cache[0] == text:
            visible_indicators.extend(self._nature_cache[1])
            self.indicators_panel.set_indicators(visible_indicators)
            return

        visible_indicators.append(
            Indicator(
                "Nature",
                "Analyse en cours…",
                "Chargement et analyse avec qanastek/pos-french-camembert.",
                "info",
            )
        )
        self.indicators_panel.set_indicators(visible_indicators)

        self._nature_generation += 1
        request = (self._nature_generation, text)
        if self._nature_worker_running:
            self._pending_nature_request = request
        else:
            self._start_nature_analysis(*request)

    def find_selected_word_synonyms(self) -> None:
        cursor = self.editor.textCursor()
        word = cursor.selectedText().replace("\u2029", " ").strip()
        if not word or not all(character.isalpha() or character in "'-’" for character in word):
            self._synonym_indicator = Indicator(
                "Synonymes",
                "Sélectionnez un seul mot",
                "Sélectionnez le mot à remplacer dans l’éditeur, puis relancez Ctrl+L.",
                "warning",
            )
            self.refresh_indicators()
            return

        block = cursor.block()
        block_text = block.text()
        start = cursor.selectionStart() - block.position()
        end = cursor.selectionEnd() - block.position()
        masked_context = f"{block_text[:start]}<mask>{block_text[end:]}".strip()
        if not masked_context or masked_context == "<mask>":
            masked_context = "Le mot <mask> est employé dans ce texte."

        self._synonym_indicator = Indicator(
            "Synonymes",
            f"Recherche pour « {word} »…",
            "Interrogation du Wiktionnaire français…",
            "info",
        )
        self.status_label.setText(f"Recherche de synonymes pour « {word} »…")
        self.refresh_indicators()

        self._synonym_word = word
        worker = SynonymSearchWorker(word, masked_context)
        worker.signals.finished.connect(self._on_synonyms_found)
        self._synonym_worker = worker
        self.analysis_pool.start(worker)

    def _on_synonyms_found(
        self,
        word: str,
        synonyms: object,
        used_model: bool,
        error_message: str,
    ) -> None:
        if word != self._synonym_word:
            return
        suggestions = [str(item) for item in synonyms] if isinstance(synonyms, list) else []
        if suggestions:
            detail = (
                "Synonymes répertoriés par le Wiktionnaire français."
                if used_model
                else "Suggestions du lexique local (modèle Hugging Face indisponible)."
            )
            self._synonym_indicator = Indicator(
                f"Synonymes de « {word} »",
                " · ".join(suggestions),
                detail,
                "success" if used_model else "info",
            )
        else:
            self._synonym_indicator = Indicator(
                f"Synonymes de « {word} »",
                "Aucune suggestion",
                error_message
                or "Le modèle n’a trouvé aucun synonyme pertinent dans ce contexte.",
                "warning",
            )
        self._synonym_worker = None
        self.status_label.setText(f"Synonymes prêts pour « {word} »")
        self.refresh_indicators()

    def reformulate_selected_sentence(self) -> None:
        cursor = self.editor.textCursor()
        sentence = cursor.selectedText().replace("\u2029", " ").strip()
        if not sentence:
            self._reformulation_indicator = Indicator(
                "Reformulation",
                "Sélectionnez une phrase",
                "Sélectionnez la phrase à reformuler dans l’éditeur, puis relancez Ctrl+R.",
                "warning",
            )
            self.refresh_indicators()
            return

        self._reformulation_sentence = sentence
        self._reformulation_indicator = Indicator(
            "Reformulation",
            "Génération en cours…",
            "Génération de 3 propositions de réécriture littéraire.",
            "info",
        )
        self.status_label.setText("Reformulation en cours…")
        self.refresh_indicators()

        worker = ReformulationWorker(sentence, self.file_tree.project_root)
        worker.signals.finished.connect(self._on_reformulations_found)
        self._reformulation_worker = worker
        self.analysis_pool.start(worker)

    def _on_reformulations_found(
        self,
        sentence: str,
        suggestions: object,
        error_message: str,
    ) -> None:
        if sentence != self._reformulation_sentence:
            return

        reformulations = [
            str(item).strip()
            for item in suggestions
            if str(item).strip()
        ] if isinstance(suggestions, list) else []
        if reformulations:
            detail = "\n\n".join(
                f"{index}. {suggestion}"
                for index, suggestion in enumerate(reformulations[:3], 1)
            )
            self._reformulation_indicator = Indicator(
                "Reformulations",
                f"Phrase sélectionnée : « {sentence} »",
                detail,
                "success",
            )
            self.status_label.setText("Reformulations prêtes")
        else:
            self._reformulation_indicator = Indicator(
                "Reformulation",
                "Aucune proposition",
                error_message or "Le modèle n’a pas produit de proposition exploitable.",
                "warning",
            )
            self.status_label.setText("Reformulation sans résultat")

        self._reformulation_worker = None
        self.refresh_indicators()

    def _start_nature_analysis(self, generation: int, text: str) -> None:
        self._nature_worker_running = True
        worker = NatureAnalysisWorker(
            generation,
            text,
            self.analyzers,
        )
        worker.signals.finished.connect(self._on_nature_analysis_finished)
        self.analysis_pool.start(worker)

    def _on_nature_analysis_finished(
        self,
        generation: int,
        text: str,
        indicators: object,
    ) -> None:
        self._nature_worker_running = False
        result = indicators if isinstance(indicators, list) else []

        if generation == self._nature_generation and "Nature" in self.enabled_indicator_names:
            self._nature_cache = (text, result)
            self.refresh_indicators()

        if self._pending_nature_request is not None:
            pending = self._pending_nature_request
            self._pending_nature_request = None
            if "Nature" in self.enabled_indicator_names:
                self._start_nature_analysis(*pending)

    def _update_window_title(self) -> None:
        path = self.document_manager.current_path
        dirty = "*" if self.document_manager.is_dirty else ""
        name = path.name if path else "Sans titre"
        self.setWindowTitle(f"{dirty}{name} — AuthorTool")
