import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QTableWidgetItem
from PySide6.QtTest import QTest

from app.ui.graph_window import NodeData, NodeItem
from app.ui.worldbuilding_references import ReferenceEditor
from app.ui.worldbuilding_tools import ObjectWindow
from app.ui.worldbuilding_window import WorldbuildingWindow


class WorldbuildingToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_tool(self, root, kind):
        return ObjectWindow(root, {"id": "test", "type": kind, "name": "Test"}, lambda: [], lambda _: None)

    def test_frise_hierarchy_and_table_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frise = self.make_tool(root, "frise")
            frise.events = [{"date": "An 3", "name": "Rencontre", "detail": "À la tour"}, {"date": "An 1", "name": "Départ", "detail": ""}]
            frise.changed()
            self.assertTrue(frise.save())
            frise.close()
            frise = self.make_tool(root, "frise")
            self.assertEqual([event["name"] for event in frise.events], ["Rencontre", "Départ"])
            frise.close()

            hierarchy = self.make_tool(root, "hierarchie")
            with patch("PySide6.QtWidgets.QDialog.exec", return_value=QDialog.DialogCode.Accepted), \
                 patch("app.ui.worldbuilding_references.ReferenceEditor.toPlainText", side_effect=["Roi", "Conseil"]):
                hierarchy.hierarchy.add_node()
                hierarchy.hierarchy.add_node()
            self.assertTrue(hierarchy.save())
            hierarchy.close()
            hierarchy = self.make_tool(root, "hierarchie")
            self.assertEqual(hierarchy.hierarchy.tree["children"][0]["children"][0]["name"], "Conseil")
            hierarchy.close()

            table = self.make_tool(root, "tableau")
            table.table.setItem(0, 0, QTableWidgetItem("Alchimie"))
            table.add_column()
            self.assertTrue(table.save())
            table.close()
            table = self.make_tool(root, "tableau")
            self.assertEqual(table.table.item(0, 0).text(), "Alchimie")
            self.assertEqual(table.table.columnCount(), 3)
            table.close()

    def test_image_round_trip_and_cancel_close(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            window = self.make_tool(root, "image")
            image = QImage(8, 8, QImage.Format.Format_RGB32)
            image.fill(QColor("red"))
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buffer, "PNG")
            window.image_data = bytes(data)
            window.changed()
            with patch("app.ui.worldbuilding_tools.QMessageBox.question", return_value=QMessageBox.StandardButton.Cancel):
                self.assertFalse(window.close())
            self.assertTrue(window.save())
            window.close()
            reopened = self.make_tool(root, "image")
            self.assertEqual(reopened.image_data, bytes(data))
            reopened.close()

    def test_hash_inserts_reference_with_stable_id(self):
        nodes = [{"id": "abc123", "name": "Éléonore"}]
        editor = ReferenceEditor(lambda: nodes)
        editor.show()
        editor.setFocus()
        QTest.keyClicks(editor, "#El")
        self.assertEqual(len(editor._suggestions), 1)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(editor.toPlainText(), "#[Éléonore](yuumi:abc123) ")
        editor.close()

    def test_graph_is_bound_to_its_node_and_reopens(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            world = WorldbuildingWindow(root)
            node = {"id": "graph123", "name": "Relations", "type": "graphe"}
            world.open_node_graph(node)
            graph = world.node_graphs["graph123"]
            data = NodeData("n1", "Héroïne", "Personnage", "")
            item = NodeItem(data, graph.edit_node, graph._node_color)
            graph.nodes[data.id] = item
            graph.scene.addItem(item)
            graph.save_graph()
            graph.close()
            self.app.processEvents()
            other = WorldbuildingWindow(root)
            other.open_node_graph(node)
            self.assertEqual(other.node_graphs["graph123"].nodes["n1"].data.name, "Héroïne")
            other.node_graphs["graph123"].close()
            other.close()
            world.close()


if __name__ == "__main__":
    unittest.main()
