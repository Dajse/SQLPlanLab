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
        config_home = tempfile.TemporaryDirectory()
        self.addCleanup(config_home.cleanup)
        app_module.ConfigManager.return_value.config_file = os.path.join(
            config_home.name, "config.json")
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


class SessionAdminTests(SessionCollectionTests):
    def test_collection_toolbar_is_compact_like_vscode(self):
        def by_name(name):
            return self.window.findChild(
                app_module.QToolButton, name,
                options=app_module.Qt.FindChildOption.FindChildrenRecursively)
        buttons = {name: by_name(name) for name in (
            "new_collection_btn", "delete_collection_btn",
            "connection_btn", "save_sessions_btn")}
        for name, button in buttons.items():
            self.assertIsNotNone(button, name)
            self.assertLessEqual(button.maximumWidth(), 34, name)
        self.assertLessEqual(self.window.collections_toolbar.spacing(), 2)
        self.assertTrue(buttons["new_collection_btn"].toolTip())
        self.assertTrue(buttons["delete_collection_btn"].toolTip())
        self.assertTrue(buttons["connection_btn"].toolTip())
        self.assertTrue(buttons["save_sessions_btn"].toolTip())

    def test_delete_collection_keeps_one(self):
        self.window.new_collection()
        self.assertEqual(len(self.window.collections), 2)
        self.window.delete_collection()
        self.assertEqual(len(self.window.collections), 1)
        self.window.delete_collection()
        self.assertEqual(len(self.window.collections), 1)
        fresh = self.window.collections[0]
        self.assertEqual(fresh.name, "Colección 3")
        self.assertIsNone(fresh.connection)
        self.assertEqual(len(self.window.session_tabs_list()), 1)

    def test_startup_without_sessions_starts_clean(self):
        texts = [self.window.app_messages_list.item(row).text()
                 for row in range(self.window.app_messages_list.count())]
        self.assertTrue(any("inicio desde cero" in text for text in texts))
        self.assertEqual(len(self.window.collections), 1)
        self.assertEqual(len(self.window.session_tabs_list()), 1)

    def test_corrupt_sessions_backed_up_on_restore(self):
        path = self.window.sessions_file_path()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{corrupto")
        self.assertFalse(self.window.restore_sessions())
        backup_dir = os.path.join(os.path.dirname(path), "backups")
        backups = os.listdir(backup_dir)
        self.assertTrue(any(name.endswith(".corrupto") for name in backups))
        self.assertFalse(os.path.exists(path))


class SessionMaintenanceTests(SessionCollectionTests):
    def _maintenance_buttons(self):
        found = {}
        for button in self.window.findChildren(
                app_module.QPushButton,
                options=app_module.Qt.FindChildOption.FindChildrenRecursively):
            if button.objectName() in ("reset_collections_btn", "clear_history_btn",
                                       "clear_temp_btn", "delete_projects_btn"):
                found[button.objectName()] = button
        return found

    def test_maintenance_section_has_four_confirmed_actions(self):
        buttons = self._maintenance_buttons()
        self.assertEqual(set(buttons), {"reset_collections_btn", "clear_history_btn",
                                       "clear_temp_btn", "delete_projects_btn"})

    def test_reset_collections_starts_fresh(self):
        self.window.collections[0].connection = dict(CONN_A)
        self.window.active_tab().query_editor.setPlainText("hola")
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes):
            self.assertTrue(self.window.reset_collections())
        self.assertEqual(len(self.window.collections), 1)
        self.assertIsNone(self.window.collections[0].connection)
        self.assertEqual(len(self.window.session_tabs_list()), 1)
        self.assertEqual(self.window.active_tab().query_editor.toPlainText(), "")

    def test_reset_collections_refuses_when_busy(self):
        tab = self.window.active_tab()
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
            tab.start_document_worker("history_process", "capture_history.py",
                                      {"operation": "list", "folder": "/tmp", "source": ""},
                                      lambda result: None, 30000)
        self.wait_until(lambda: tab.history_process is not None)
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes):
            self.assertFalse(self.window.reset_collections())
        self.assertEqual(len(self.window.collections), 1)

    def test_clear_history_removes_catalog(self):
        catalog = Path(app_module.CAPTURES_DIRECTORY) / "history.sqlite"
        catalog.parent.mkdir(parents=True, exist_ok=True)
        catalog.write_bytes(b"fake")
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes):
            removed = self.window.clear_execution_history()
        self.assertTrue(removed)
        self.assertFalse(catalog.exists())

    def test_clear_temp_data_empties_cache(self):
        cache_dir = os.path.join(os.path.dirname(self.window.sessions_file_path()), "cache")
        os.makedirs(cache_dir, exist_ok=True)
        junk = os.path.join(cache_dir, "tmp123.tmp")
        Path(junk).write_text("x", encoding="utf-8")
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes):
            removed = self.window.clear_temp_data()
        self.assertGreaterEqual(removed, 1)
        self.assertFalse(os.path.exists(junk))

    def test_delete_all_projects_needs_double_validation(self):
        import shutil as shutil_module
        base = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil_module.rmtree(base, ignore_errors=True))
        projects = os.path.join(base, "projects")
        os.makedirs(os.path.join(projects, "Demo"))
        Path(os.path.join(projects, "Demo", "a.sql")).write_text("SELECT 1", encoding="utf-8")
        self.window.projects_tree.projects_dir = projects
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes), \
             patch.object(app_module.QInputDialog, "getText",
                          return_value=("no", True)):
            self.assertFalse(self.window.delete_all_projects())
        self.assertTrue(os.path.exists(os.path.join(projects, "Demo", "a.sql")))
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes), \
             patch.object(app_module.QInputDialog, "getText",
                          return_value=("ELIMINAR", True)):
            self.assertTrue(self.window.delete_all_projects())
        self.assertEqual(os.listdir(projects), [])

    def test_startup_with_corrupt_sessions_starts_clean(self):
        path = self.window.sessions_file_path()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{corrupto")
        self.assertFalse(self.window.restore_sessions())
        self.assertEqual(len(self.window.collections), 1)
        self.assertEqual(len(self.window.session_tabs_list()), 1)

    def test_collection_items_colored_by_env(self):
        from PyQt6.QtGui import QColor
        self.window.collections[0].connection = dict(CONN_A, env="PROD")
        self.window.collections.append(app_module.SessionCollection("Otra"))
        self.window.collections[1].connection = dict(CONN_B, env="CERT")
        self.window._refresh_collections_list()
        prod_bg = self.window.collections_list.item(0).background().color().name()
        cert_bg = self.window.collections_list.item(1).background().color().name()
        self.assertEqual(prod_bg, QColor("#ffcdd2").name())
        self.assertEqual(cert_bg, QColor("#fff9c4").name())

    def test_dead_process_slots_do_not_raise(self):
        from PyQt6.QtCore import QProcess
        tab = self.window.active_tab()
        process = QProcess(tab)
        tab.query_process = process
        tab._query_context = {"query": "SELECT 1"}
        process.deleteLater()
        self.qt_app.processEvents()
        tab.send_query_request()
        tab.query_process = None

    def test_shutdown_workers_stops_live_worker(self):
        tab = self.window.active_tab()
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
            tab.start_document_worker("history_process", "capture_history.py",
                                      {"operation": "list", "folder": "/tmp", "source": ""},
                                      lambda result: None, 30000)
        self.wait_until(lambda: tab.history_process is not None
                        and tab.history_process.state() == QProcess.ProcessState.Running)
        tab.shutdown_workers()
        self.assertIsNone(tab.history_process)
        self.qt_app.processEvents()
        self.wait_until(lambda: tab.history_process is None)

    def test_restore_with_live_worker_completes(self):
        import shutil
        base = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        self.window.config.config_file = os.path.join(base, "config.json")
        tab = self.window.active_tab()
        tab.query_editor.setPlainText("SELECT 2")
        self.assertTrue(self.window.save_sessions())
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
            tab.start_document_worker("history_process", "capture_history.py",
                                      {"operation": "list", "folder": "/tmp", "source": ""},
                                      lambda result: None, 30000)
        self.wait_until(lambda: tab.history_process is not None
                        and tab.history_process.state() == QProcess.ProcessState.Running)
        self.assertTrue(self.window.restore_sessions())
        self.qt_app.processEvents()
        self.assertEqual(self.window.active_tab().query_editor.toPlainText(), "SELECT 2")

    def test_save_and_restore_roundtrip(self):
        import json
        base = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(base, ignore_errors=True))
        self.window.config.config_file = os.path.join(base, "config.json")
        tab = self.window.active_tab()
        tab.query_editor.setPlainText("SELECT 1")
        tab._result_sets = [{"columns": ["id"], "rows": [["1"]], "truncated": False,
                            "shortened_cells": 0, "total_rows": 1, "reason": ""}]
        tab.results_text.setPlainText("1 conjuntos; 1 filas afectadas.")
        self.window.collections[0].connection = dict(CONN_A, sql_password="secreto")
        self.assertTrue(self.window.save_sessions())
        raw = Path(self.window.sessions_file_path()).read_text(encoding="utf-8")
        self.assertNotIn("secreto", raw)
        snapshot = json.loads(raw)
        self.assertEqual(snapshot["collections"][0]["tabs"][0]["sql"], "SELECT 1")
        tab.query_editor.clear()
        tab._result_sets = []
        self.assertTrue(self.window.restore_sessions())
        restored = self.window.active_tab()
        self.assertEqual(restored.query_editor.toPlainText(), "SELECT 1")
        self.assertEqual(len(restored._result_sets), 1)
        self.assertEqual(self.window.collections[0].connection.get("alias"), "DEV-A")
        self.assertNotIn("sql_password", self.window.collections[0].connection)


if __name__ == "__main__":
    unittest.main()
