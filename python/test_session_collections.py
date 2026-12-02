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

from PyQt6.QtCore import QProcess, Qt
from PyQt6.QtWidgets import QApplication

original = QProcess.setArguments

CONN_A = {"alias": "DEV-A", "host": "a.test", "database": "db", "env": "Dev"}
CONN_B = {"alias": "CERT-B", "host": "b.test", "database": "db", "env": "Cert"}


class SessionCollectionTests(unittest.TestCase):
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
        self.window = app_module.CloudSqlOpsApp()
        self.window.resize(1600, 900)
        self.window.show()
        self.qt_app.processEvents()
        self.addCleanup(self.close_window)

    def close_window(self):
        for tab in self.window.all_session_tabs():
            if tab.query_process is not None:
                tab.cancel_query()
        self.window.close()
        self.wait_until(lambda: all(
            tab.query_process is None for tab in self.window.all_session_tabs()))

    def wait_until(self, predicate, seconds=10):
        deadline = time.monotonic() + seconds
        while not predicate() and time.monotonic() < deadline:
            self.qt_app.processEvents()
            time.sleep(0.005)
        self.assertTrue(predicate(), "Qt operation did not finish within test deadline")

    def test_starts_with_default_collection_and_corner_box(self):
        self.assertEqual([c.name for c in self.window.session_collections()], ["Colección 1"])
        self.assertIs(self.window.active_collection, self.window.collections[0])
        self.assertEqual(len(self.window.session_tabs_list()), 1)
        corner = self.window.tabs.cornerWidget(Qt.Corner.TopLeftCorner)
        self.assertIs(self.window.connection_info_label.parentWidget(), corner)
        self.assertIn("Desconectado", self.window.connection_info_label.text())

    def test_new_collection_parks_and_restores_tabs(self):
        with tempfile.TemporaryDirectory() as root:
            first = Path(root) / "a.sql"
            first.write_text("SELECT 1;", encoding="utf-8")
            self.window.open_file_in_tab(str(first))
            self.window.new_collection()
            self.assertEqual(self.window.active_collection.name, "Colección 2")
            self.assertIsNone(self.window.current_file)
            self.assertEqual(len(self.window.session_tabs_list()), 1)
            self.window.collections_list.setCurrentRow(0)
            self.qt_app.processEvents()
            self.assertEqual(self.window.current_file, str(first))
            self.assertEqual(self.window.query_editor.toPlainText(), "SELECT 1;")

    def test_each_collection_keeps_its_connection(self):
        self.window.current_connection = dict(CONN_A)
        self.window.update_connection_info()
        self.window.new_collection()
        self.assertIsNone(self.window.current_connection)
        self.window.current_connection = dict(CONN_B)
        self.window.update_connection_info()
        self.assertEqual(self.window.active_tab().current_connection["alias"], "CERT-B")
        self.assertIn("CERT-B", self.window.connection_info_label.text())
        self.window.collections_list.setCurrentRow(0)
        self.qt_app.processEvents()
        self.assertEqual(self.window.current_connection["alias"], "DEV-A")
        self.assertIn("DEV-A", self.window.connection_info_label.text())
        self.assertIn("Colección 1", self.window.windowTitle())

    def test_tree_reloads_only_on_connection_change(self):
        with patch.object(self.window.database_tree, "load_database_objects") as load:
            self.window.current_connection = dict(CONN_A)
            self.window.new_collection()
            self.window.current_connection = dict(CONN_A)
            self.window.collections_list.setCurrentRow(0)
            self.qt_app.processEvents()
            self.assertEqual(load.call_count, 1)
            self.window.collections_list.setCurrentRow(1)
            self.qt_app.processEvents()
            self.assertEqual(load.call_count, 1)

    def test_collections_run_in_parallel(self):
        self.window.current_connection = dict(CONN_A)
        tab_a = self.window.active_tab()
        tab_a.query_editor.setPlainText("SELECT 1")
        self.window.new_collection()
        self.window.current_connection = dict(CONN_B)
        tab_b = self.window.active_tab()
        tab_b.query_editor.setPlainText("SELECT 2")
        self.assertIsNot(tab_a, tab_b)
        self.assertEqual(tab_a.current_connection["alias"], "DEV-A")
        self.assertEqual(tab_b.current_connection["alias"], "CERT-B")
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
            tab_a.execute_query()
            tab_b.execute_query()
            self.wait_until(lambda: tab_a.query_process is not None
                            and tab_b.query_process is not None)
            self.assertEqual(tab_a._query_context["host"], "a.test")
            self.assertEqual(tab_b._query_context["host"], "b.test")
            self.assertNotEqual(tab_a.query_process, tab_b.query_process)
        tab_a.cancel_query()
        tab_b.cancel_query()
        self.wait_until(lambda: tab_a.query_process is None
                        and tab_b.query_process is None)

    def test_close_tab_stays_inside_its_collection(self):
        with tempfile.TemporaryDirectory() as root:
            first = Path(root) / "a.sql"
            first.write_text("SELECT 1;", encoding="utf-8")
            self.window.open_file_in_tab(str(first))
            self.window.new_collection()
            self.assertEqual(len(self.window.collections[0].tabs), 1)
            self.window.collections_list.setCurrentRow(0)
            self.qt_app.processEvents()
            doomed = next(t for t in self.window.session_tabs_list() if t.current_file)
            with patch.object(app_module.QMessageBox, "question",
                              return_value=app_module.QMessageBox.StandardButton.Yes):
                self.window.close_session_tab(self.window.session_tabs.indexOf(doomed))
            remaining = self.window.collections[0].tabs
            self.assertEqual(len(remaining), 1)
            self.assertIsNone(remaining[0].current_file)
            self.assertEqual(len(self.window.collections[1].tabs), 1)


if __name__ == "__main__":
    unittest.main()
