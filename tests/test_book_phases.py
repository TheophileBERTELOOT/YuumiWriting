import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.core.phases import BookPhase
from app.ui.main_window import MainWindow
from app.ui.progression_window import ProgressionWindow


class BookPhasesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_menus_group_existing_tools_by_phase(self):
        with tempfile.TemporaryDirectory() as directory:
            window = MainWindow(Path(directory))
            try:
                menus = window.phase_menus
                self.assertIn(window.worldbuilding_action, window.menuBar().actions())
                self.assertIn(window.writing_progression_action, menus[BookPhase.WRITING].actions())
                self.assertIn(window.editing_progression_action, menus[BookPhase.EDITING].actions())
                self.assertIn(window.editing_action, menus[BookPhase.EDITING].actions())
                self.assertFalse(menus[BookPhase.SALES].actions()[0].isEnabled())
                export_action = menus[BookPhase.WRITING].actions()[-1]
                export_menu = export_action.menu()
                self.assertIn(window.export_pdf_action, export_menu.actions())
            finally:
                window.close()

    def test_progression_loads_only_the_requested_phase(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("app.ui.progression_window.ProgressTracker.load_records", return_value=[]) as writing, \
                 patch("app.ui.progression_window.EditingProgressTracker.summary") as editing:
                window = ProgressionWindow(root, (".tex",), phase=BookPhase.WRITING)
                writing.assert_called_once()
                editing.assert_not_called()
                window.close()
            with patch("app.ui.progression_window.ProgressTracker.load_records") as writing, \
                 patch.object(ProgressionWindow, "_populate_editing_section") as editing:
                window = ProgressionWindow(root, (".tex",), phase=BookPhase.EDITING)
                writing.assert_not_called()
                editing.assert_called_once()
                window.close()


if __name__ == "__main__":
    unittest.main()
