import importlib
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"HOME": home}):
    app_module = importlib.import_module("app")

from PyQt6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication


class CopyResultsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        capture_folder = tempfile.TemporaryDirectory()
        self.addCleanup(capture_folder.cleanup)
        self.patches = [
            patch.object(app_module, "CAPTURES_DIRECTORY", Path(capture_folder.name) / "captures"),
            patch.object(app_module.CloudSqlOpsApp, "show_connection_dialog"),
            patch.object(app_module.ProjectTreeWidget, "load_projects"),
            patch.object(app_module, "ConfigManager"),
            patch.object(app_module, "CacheManager"),
            patch.object(app_module, "AuditLogger"),
        ]
        for replacement in self.patches:
            replacement.start()
            self.addCleanup(replacement.stop)
        app_module.ConfigManager.return_value.get.return_value = {}
        config_home = tempfile.TemporaryDirectory()
        self.addCleanup(config_home.cleanup)
        app_module.ConfigManager.return_value.config_file = os.path.join(
            config_home.name, "config.json")
        self.window = app_module.CloudSqlOpsApp()
        self.window.results_model.replace(
            ["id", "name", "city"],
            [["1", "ana", "lima"], ["2", "bob", "quito"], ["3", "cid", "bogota"]])
        self.addCleanup(self.window.close)

    def clipboard(self):
        return QApplication.clipboard().text().replace("\r\n", "\n")

    def select_block(self, top, left, bottom, right):
        model = self.window.results_model
        selection = QItemSelection(model.index(top, left), model.index(bottom, right))
        self.window.results_table.selectionModel().select(
            selection, QItemSelectionModel.SelectionFlag.Select)

    def test_no_selection_copies_all_with_header(self):
        self.window.results_table.selectionModel().clearSelection()
        self.window.copy_results()
        self.assertEqual(self.clipboard(),
                         "id\tname\tcity\n1\tana\tlima\n2\tbob\tquito\n3\tcid\tbogota\n")

    def test_row_selection_copies_only_that_row(self):
        self.window.results_table.selectRow(1)
        self.window.copy_results()
        self.assertEqual(self.clipboard(), "2\tbob\tquito\n")

    def test_column_selection_copies_only_that_column(self):
        self.window.results_table.selectColumn(2)
        self.window.copy_results()
        self.assertEqual(self.clipboard(), "lima\nquito\nbogota\n")

    def test_block_selection_keeps_table_shape(self):
        self.select_block(0, 1, 1, 2)
        self.window.copy_results()
        self.assertEqual(self.clipboard(), "ana\tlima\nbob\tquito\n")

    def test_header_mode_adds_column_headers_to_selection(self):
        self.select_block(0, 1, 1, 2)
        self.window.copy_results("header")
        self.assertEqual(self.clipboard(), "name\tcity\nana\tlima\nbob\tquito\n")

    def test_plain_mode_copies_all_without_header(self):
        self.window.results_table.selectionModel().clearSelection()
        self.window.copy_results("plain")
        self.assertEqual(self.clipboard(), "1\tana\tlima\n2\tbob\tquito\n3\tcid\tbogota\n")

    def test_ctrl_c_copies_selection_plain(self):
        self.window.resize(1600, 900)
        self.window.show()
        self.qt_app.processEvents()
        self.window.results_table.selectRow(2)
        self.qt_app.processEvents()
        self.window.results_table.setFocus()
        self.qt_app.processEvents()
        QTest.keyClick(self.window.results_table, Qt.Key.Key_C,
                       Qt.KeyboardModifier.ControlModifier)
        self.qt_app.processEvents()
        self.assertEqual(self.clipboard(), "3\tcid\tbogota\n")

    def test_all_mode_ignores_selection(self):
        self.window.results_table.selectRow(0)
        self.window.copy_results("all")
        self.assertEqual(self.clipboard(),
                         "id\tname\tcity\n1\tana\tlima\n2\tbob\tquito\n3\tcid\tbogota\n")


if __name__ == "__main__":
    unittest.main()
