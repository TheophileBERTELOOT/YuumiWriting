import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.graph_html_exporter import render_graph_html


def embedded_graph(document: str) -> dict:
    match = re.search(r'<script id="graph-data" type="application/json">(.*?)</script>', document, re.S)
    return json.loads(match.group(1))


class GraphHtmlExporterTest(unittest.TestCase):
    def test_preserves_unicode_notes_and_escapes_embedded_html(self) -> None:
        graph = {
            "nodes": [{"id": "n1", "name": "Éléonore", "text": '</script><script>alert("x")</script>\n& __TITLE__'}],
            "edges": [],
        }
        document = render_graph_html(graph, '<Roman> & "__GRAPH_DATA__"')

        self.assertEqual(graph, embedded_graph(document))
        self.assertIn('<title>&lt;Roman&gt; &amp; &quot;__GRAPH_DATA__&quot;</title>', document)
        self.assertNotIn('<script>alert("x")</script>', document)
        self.assertNotRegex(document, r'<script[^>]+src=|<link[^>]+href=')

    def test_exports_an_empty_graph(self) -> None:
        graph = {"nodes": [], "edges": []}
        self.assertEqual(graph, embedded_graph(render_graph_html(graph)))

    def test_rejects_non_finite_positions(self) -> None:
        with self.assertRaises(ValueError):
            render_graph_html({"nodes": [{"x": float("nan")}], "edges": []})


class GraphWindowHtmlExportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from app.ui.graph_window import EdgeData, EdgeItem, GraphWindow, NodeData, NodeItem

        cls.application = QApplication.instance() or QApplication([])
        cls.GraphWindow = GraphWindow
        cls.NodeData, cls.NodeItem = NodeData, NodeItem
        cls.EdgeData, cls.EdgeItem = EdgeData, EdgeItem

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.window = self.GraphWindow(self.root)
        for node_id, name, x, y in [("n1", "Éléonore", -130.5, 25), ("n2", "Paris", 200, -80)]:
            node = self.NodeItem(self.NodeData(node_id, name, name, "Notes\nsur deux lignes"), self.window.edit_node, self.window._node_color)
            node.setPos(x, y)
            self.window.nodes[node_id] = node
            self.window.scene.addItem(node)
        self.window._refresh_node_colors()
        edge = self.EdgeItem(self.EdgeData("e3", "n1", "n2", "Visite", "Description du lien"), self.window.nodes["n1"], self.window.nodes["n2"], self.window.edit_edge)
        self.window.edges["e3"] = edge
        self.window.scene.addItem(edge)
        self.window.current_path = self.root / "roman.json"

    def tearDown(self) -> None:
        self.window.close()
        self.directory.cleanup()

    def test_export_captures_current_positions_colors_and_notes_without_mutating_graph(self) -> None:
        path = self.root / "export.html"
        self.window.nodes["n1"].setPos(-250.25, 100.75)
        before = json.dumps(self.window._serialize(), ensure_ascii=False)
        with patch("app.ui.graph_window.QFileDialog.getSaveFileName", return_value=(str(path), "")), patch("app.ui.graph_window.QMessageBox.information") as information:
            self.window.export_html()

        graph = embedded_graph(path.read_text(encoding="utf-8"))
        self.assertEqual((-250.25, 100.75), (graph["nodes"][0]["x"], graph["nodes"][0]["y"]))
        self.assertEqual(self.window.nodes["n1"].brush().color().name(), graph["nodes"][0]["color"])
        self.assertEqual(self.window.nodes["n1"].label.brush().color().name(), graph["nodes"][0]["textColor"])
        self.assertEqual(self.window.edges["e3"].pen().color().name(), graph["edges"][0]["color"])
        self.assertEqual("Notes\nsur deux lignes", graph["nodes"][0]["text"])
        self.assertEqual("Description du lien", graph["edges"][0]["text"])
        self.assertEqual(before, json.dumps(self.window._serialize(), ensure_ascii=False))
        self.assertEqual(self.root / "roman.json", self.window.current_path)
        information.assert_called_once()

    def test_cancel_does_not_write_or_show_success(self) -> None:
        with patch("app.ui.graph_window.QFileDialog.getSaveFileName", return_value=("", "")), patch("app.ui.graph_window.QMessageBox.information") as information:
            self.window.export_html()
        information.assert_not_called()
        self.assertEqual([], list(self.root.glob("*.html")))

    def test_adds_html_extension(self) -> None:
        with patch("app.ui.graph_window.QFileDialog.getSaveFileName", return_value=(str(self.root / "export"), "")), patch("app.ui.graph_window.QMessageBox.information"):
            self.window.export_html()
        self.assertTrue((self.root / "export.html").is_file())

    def test_write_error_is_reported(self) -> None:
        path = self.root / "missing" / "export.html"
        with patch("app.ui.graph_window.QFileDialog.getSaveFileName", return_value=(str(path), "")), patch("app.ui.graph_window.QMessageBox.critical") as error, patch("app.ui.graph_window.QMessageBox.information") as information:
            self.window.export_html()
        error.assert_called_once()
        information.assert_not_called()


if __name__ == "__main__":
    unittest.main()
