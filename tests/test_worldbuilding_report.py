import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.worldbuilding import WorldbuildingStore
from app.core.worldbuilding_report import WorldbuildingReport
from app.ui.worldbuilding_references import ReferenceEditor
from app.ui.worldbuilding_tools import ObjectWindow


class WorldbuildingReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_report_includes_contents_and_clickable_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = WorldbuildingStore(root)
            store.initialize()
            tree = {"id": "root", "name": "Univers", "type": "rubrique", "done": False, "children": [
                {"id": "hero", "name": "Héroïne", "type": "note", "done": True, "children": []},
                {"id": "plot", "name": "Intrigue", "type": "frise", "done": False, "children": []},
                {"id": "graph", "name": "Relations", "type": "graphe", "done": False, "children": []},
                {"id": "h", "name": "Ordre", "type": "hierarchie", "done": False, "children": []},
                {"id": "tab", "name": "Noms", "type": "tableau", "done": False, "children": []},
                {"id": "img", "name": "Carte", "type": "image", "done": False, "children": []},
            ]}
            fiches = store.root / "Fiches"
            fiches.mkdir()
            (fiches / "hero.md").write_text("# Portrait\n\n**Courageuse**\n\n- Rencontre #[Ancien nom](yuumi:plot)\n\n![Carte](carte.png)", encoding="utf-8")
            objects = store.root / "Objets"
            objects.mkdir()
            (objects / "plot.frise.json").write_text(json.dumps({"events": [{"date": "An 2", "name": "Départ", "detail": "Voyage"}]}), encoding="utf-8")
            (objects / "graph.graphe.json").write_text(json.dumps({"nodes": [{"id": "n1", "name": "A", "type": "Personne", "text": "Secret"}, {"id": "n2", "name": "B"}], "edges": [{"source": "n1", "target": "n2", "type": "allié"}]}), encoding="utf-8")
            (objects / "h.hierarchie.json").write_text(json.dumps({"items": [{"name": "Roi", "children": [{"name": "Conseil", "children": []}]}]}), encoding="utf-8")
            (objects / "tab.tableau.json").write_text(json.dumps({"columns": ["Lieux"], "rows": [["Paris"]]}), encoding="utf-8")
            image = QImage(20, 20, QImage.Format.Format_RGB32)
            image.fill(QColor("red"))
            self.assertTrue(image.save(str(objects / "img.image"), "PNG"))
            self.assertTrue(image.save(str(fiches / "carte.png"), "PNG"))
            (objects / "img.image.json").write_text(json.dumps({"has_image": True}), encoding="utf-8")
            (store.root / "Lieux" / "extra.md").write_text("Note indépendante", encoding="utf-8")
            report = WorldbuildingReport(store, tree)
            source = report.html()
            for text in ("Départ", "Voyage", "Secret", "allié", "Conseil", "Paris", "Note indépendante"):
                self.assertIn(text, source)
            self.assertIn('href="#node-plot">Intrigue</a>', source)
            self.assertIn('name="node-plot"', source)
            self.assertIn("font-weight:700", source)
            self.assertIn("<ul", source)
            self.assertIn("yuumi-note-image:", source)
            self.assertIn('src="yuumi-image:img"', source)
            self.assertFalse(report.images["yuumi-image:img"].isNull())
            output = root / "rapport.pdf"
            report.export_pdf(output)
            self.assertTrue(output.read_bytes().startswith(b"%PDF-"))

    def test_corrupt_content_does_not_replace_existing_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = WorldbuildingStore(root)
            store.initialize()
            tree = {"id": "x", "name": "Événements", "type": "frise", "done": False, "children": []}
            path = store.root / "Objets"
            path.mkdir()
            (path / "x.frise.json").write_text("{broken", encoding="utf-8")
            output = root / "rapport.pdf"
            output.write_bytes(b"original")
            with self.assertRaises(ValueError):
                WorldbuildingReport(store, tree).export_pdf(output)
            self.assertEqual(output.read_bytes(), b"original")

    def test_single_click_opens_reference(self):
        editor = ReferenceEditor(lambda: [])
        editor.setPlainText("#[Destination](yuumi:cible)")
        editor.show()
        cursor = editor.textCursor()
        cursor.setPosition(5)
        editor.setTextCursor(cursor)
        activated = []
        editor.referenceActivated.connect(activated.append)
        QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton, pos=editor.cursorRect(cursor).center())
        self.assertEqual(activated, ["cible"])
        editor.close()

    def test_old_hierarchy_is_loaded_as_graphical_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "Objets"
            path.mkdir()
            (path / "x.hierarchie.json").write_text(json.dumps({"items": [{"name": "Reine", "children": [{"name": "Conseil", "children": []}]}]}), encoding="utf-8")
            window = ObjectWindow(root, {"id": "x", "type": "hierarchie", "name": "Pouvoir"}, lambda: [], lambda _: None)
            self.assertEqual(window.hierarchy.tree["children"][0]["children"][0]["name"], "Conseil")
            self.assertGreater(len(window.hierarchy.scene.items()), 1)
            window.close()
