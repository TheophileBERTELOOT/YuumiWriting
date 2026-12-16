import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from app.core.text_corpus import iter_text_files
from app.core.worldbuilding import WorldbuildingStore
from app.ui.worldbuilding_tree import is_done, walk
from app.ui.worldbuilding_window import WorldbuildingWindow


class WorldbuildingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_legacy_checklist_and_branch_validation_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = WorldbuildingStore(root)
            store.save_completed({"premisse", "future"})
            window = WorldbuildingWindow(root)
            tree = window.tree_page
            self.assertTrue(is_done(tree.node("premisse")))
            tree.selected_id = "intrigue"
            tree.toggle_done()
            self.assertTrue(is_done(tree.node("intrigue")))
            window.close()
            window = WorldbuildingWindow(root)
            tree = window.tree_page
            self.assertTrue(is_done(tree.node("intrigue")))
            tree.selected_id = "premisse"
            tree.toggle_done()
            self.assertFalse(is_done(tree.node("intrigue")))
            window.close()
            window = WorldbuildingWindow(root)
            self.assertFalse(is_done(window.tree_page.node("premisse")))
            self.assertTrue(is_done(window.tree_page.node("conflit")))
            self.assertIn("future", json.loads(store.checklist_path.read_text(encoding="utf-8"))["completed"])
            window.close()

    def test_add_typed_node_and_open_its_persistent_template(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            window = WorldbuildingWindow(root)
            tree = window.tree_page
            with patch("app.ui.worldbuilding_tree.NodeDialog") as dialog:
                dialog.return_value.exec.return_value = QDialog.DialogCode.Accepted
                dialog.return_value.name.text.return_value = "Éléonore"
                dialog.return_value.kind.currentData.return_value = "personnage"
                tree.add_node()
            node = tree.node()
            key = node["id"]
            self.assertEqual(node["type"], "personnage")
            window.open_node_note(node)
            self.assertIn("## Motivations", window.note_editor.toPlainText())
            window.note_editor.setPlainText("Fiche personnelle")
            self.assertTrue(window.save_note())
            window.show_checklist()
            window.open_node_note(node)
            self.assertEqual(window.note_editor.toPlainText(), "Fiche personnelle")
            window.close()
            window = WorldbuildingWindow(root)
            self.assertEqual(window.tree_page.node(key)["name"], "Éléonore")
            tree = window.tree_page
            tree.selected_id = key
            with patch("app.ui.worldbuilding_tree.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
                tree.delete_node()
            self.assertIsNone(tree.node(key))
            self.assertTrue((window.store.root / "Fiches" / f"{key}.md").exists())
            window.close()

    def test_notes_are_separate_from_manuscript_and_saved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Textes").mkdir()
            (root / "Textes" / "chapitre.txt").write_text("roman", encoding="utf-8")
            window = WorldbuildingWindow(root)
            note = window.store.root / "Lieux" / "ville.md"
            note.write_text("Avant", encoding="utf-8")
            window._open_note(note)
            window.note_editor.setPlainText("Après")
            self.assertTrue(window.save_note())
            window.close()
            self.assertEqual(note.read_text(encoding="utf-8"), "Après")
            self.assertEqual([p.name for p in iter_text_files(root, (".txt", ".md"))], ["chapitre.txt"])

    def test_failed_save_does_not_change_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            window = WorldbuildingWindow(Path(directory))
            tree = window.tree_page
            before = tree.tree.copy()
            with patch.object(tree.store, "save_tree", side_effect=OSError("erreur")), patch("app.ui.worldbuilding_tree.QMessageBox.critical"):
                tree.toggle_done()
            self.assertEqual(tree.tree, before)
            window.close()


if __name__ == "__main__":
    unittest.main()
