import importlib
import json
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

from PyQt6.QtCore import QProcess
from PyQt6.QtWidgets import QApplication

original = QProcess.setArguments


class SessionTabTests(unittest.TestCase):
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
        self.window.current_connection = {
            "alias": "LOCAL-Dev", "host": "localhost", "database": "test", "env": "Dev"
        }
        self.addCleanup(self.close_window)

    def close_window(self):
        for tab in self.window.session_tabs_list():
            tab.query_process = None
        self.window.close()
        self.wait_until(lambda: all(
            tab.query_process is None and tab.page_process is None
            for tab in self.window.session_tabs_list()))

    def wait_until(self, predicate, seconds=10):
        deadline = time.monotonic() + seconds
        while not predicate() and time.monotonic() < deadline:
            self.qt_app.processEvents()
            time.sleep(0.005)
        self.assertTrue(predicate(), "Qt operation did not finish within test deadline")

    def test_starts_disconnected_without_connection_dialog(self):
        dialog_patcher = next(
            patcher for patcher in self.patches
            if getattr(patcher, "attribute", None) == "show_connection_dialog")
        dialog_patcher.stop()
        self.addCleanup(dialog_patcher.start)
        dialog_class = patch.object(app_module, "ServerConnectionDialog")
        dialog_mock = dialog_class.start()
        self.addCleanup(dialog_class.stop)
        window = app_module.CloudSqlOpsApp()
        self.addCleanup(window.close)
        dialog_mock.assert_not_called()
        self.assertIsNone(window.current_connection)
        self.assertIn("Desconectado", window.connection_info_label.text())
        self.assertEqual(len(window.session_tabs_list()), 1)
        self.assertIsNotNone(window.active_tab())

    def test_starts_with_single_script1_tab(self):
        tabs = self.window.session_tabs_list()
        self.assertEqual(len(tabs), 1)
        self.assertEqual(self.window.session_tabs.tabText(0), "script1")
        self.assertIsNone(tabs[0].current_file)
        plus = self.window.session_tabs.tabText(self.window.session_tabs.count() - 1)
        self.assertEqual(plus, "+")

    def test_plus_tab_creates_new_script_tab(self):
        self.window.session_tabs.setCurrentIndex(self.window.session_tabs.count() - 1)
        self.wait_until(lambda: len(self.window.session_tabs_list()) == 2)
        self.assertEqual(self.window.session_tabs.tabText(0), "script1")
        self.assertEqual(self.window.session_tabs.tabText(1), "script2")
        self.assertEqual(self.window.session_tabs.tabText(2), "+")
        self.assertEqual(self.window.active_tab().tab_name, "script2")

    def test_opening_file_twice_focuses_single_tab(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "q.sql"
            source.write_text("SELECT 7;", encoding="utf-8")
            first = self.window.open_file_in_tab(str(source))
            second = self.window.open_file_in_tab(str(source))
            self.assertIs(first, second)
            self.assertEqual(len(self.window.session_tabs_list()), 1)
            self.assertEqual(self.window.current_file, str(source))
            self.assertEqual(self.window.query_editor.toPlainText(), "SELECT 7;")

    def test_double_click_focuses_single_tab(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "q.sql"
            source.write_text("SELECT 7;", encoding="utf-8")

            class _Item:
                def data(self, *_args):
                    return ("file", str(source))

            item = _Item()
            initial_count = len(self.window.session_tabs_list())
            self.window.on_project_item_selected(item, 0)
            first = self.window.active_tab()
            self.window.on_project_item_selected(item, 0)
            second = self.window.active_tab()
            self.assertIs(first, second)
            self.assertEqual(len(self.window.session_tabs_list()), initial_count)
            self.assertEqual(second.query_editor.toPlainText(), "SELECT 7;")

    def test_menu_open_always_opens_new_tab(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "q.sql"
            source.write_text("SELECT 7;", encoding="utf-8")

            class _Item:
                def data(self, *_args):
                    return ("file", str(source))

            item = _Item()
            initial_count = len(self.window.session_tabs_list())
            self.window.open_project_file_new_tab(item)
            first = self.window.active_tab()
            self.assertEqual(first.query_editor.toPlainText(), "SELECT 7;")
            self.assertEqual(len(self.window.session_tabs_list()), initial_count + 1)
            self.window.open_project_file_new_tab(item)
            second = self.window.active_tab()
            self.assertIsNot(first, second)
            self.assertEqual(len(self.window.session_tabs_list()), initial_count + 2)
            self.assertEqual(first.current_file, str(source))
            self.assertEqual(second.current_file, str(source))
            self.assertEqual(second.query_editor.toPlainText(), "SELECT 7;")

    def test_opening_file_reuses_pristine_tab(self):
        with tempfile.TemporaryDirectory() as root:
            first = Path(root) / "a.sql"
            second = Path(root) / "b.sql"
            first.write_text("SELECT 1;", encoding="utf-8")
            second.write_text("SELECT 2;", encoding="utf-8")
            initial = self.window.active_tab()
            self.window.open_file_in_tab(str(first))
            self.assertIs(self.window.active_tab(), initial)
            self.assertEqual(len(self.window.session_tabs_list()), 1)
            self.assertEqual(self.window.session_tabs.tabText(0), "a.sql")
            self.window.open_file_in_tab(str(second))
            self.assertIs(self.window.active_tab(), initial)
            self.assertEqual(len(self.window.session_tabs_list()), 1)
            self.assertEqual(self.window.query_editor.toPlainText(), "SELECT 2;")
            self.assertEqual(self.window.session_tabs.tabText(0), "b.sql")

    def test_modified_tab_opens_new_tab_and_keeps_mark(self):
        with tempfile.TemporaryDirectory() as root:
            first = Path(root) / "a.sql"
            second = Path(root) / "b.sql"
            first.write_text("SELECT 1;", encoding="utf-8")
            second.write_text("SELECT 2;", encoding="utf-8")
            self.window.open_file_in_tab(str(first))
            dirty_tab = self.window.active_tab()
            self.window.query_editor.setPlainText("SELECT 1; -- tocado")
            self.assertTrue(dirty_tab.tab_name and
                            self.window.session_tabs.tabText(0).endswith("●"))
            self.window.open_file_in_tab(str(second))
            self.assertEqual(len(self.window.session_tabs_list()), 2)
            self.assertEqual(self.window.current_file, str(second))
            self.assertIn(dirty_tab, self.window.session_tabs_list())
            self.assertEqual(dirty_tab.query_editor.toPlainText(), "SELECT 1; -- tocado")

    def test_executing_tab_opens_new_tab_and_keeps_mark(self):
        tab = self.window.active_tab()
        tab.query_editor.setPlainText("SELECT 1")
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
            tab.execute_query()
        self.wait_until(lambda: tab.query_process is not None)
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "q.sql"
            source.write_text("SELECT 9;", encoding="utf-8")
            opened = self.window.open_file_in_tab(str(source))
        self.assertIsNot(opened, tab)
        self.assertEqual(len(self.window.session_tabs_list()), 2)
        self.assertTrue(self.window.session_tabs.tabText(0).endswith("▶"))
        tab.cancel_query()
        self.wait_until(lambda: tab.query_process is None)
        self.assertTrue(self.window.session_tabs.tabText(0).endswith("●"))

    def test_tabs_execute_concurrently(self):
        payload = {"result_sets": [
            {"columns": ["id"], "rows": [["1"]], "truncated": False,
             "reason": "", "shortened_cells": 0, "total_rows": None},
        ], "messages": [], "affected_rows": 1, "stopped": ""}
        code = ("import time; time.sleep(2); "
                f"print({json.dumps(json.dumps(payload))})")
        tab1 = self.window.active_tab()
        tab1.query_editor.setPlainText("SELECT 1")
        tab2 = self.window._new_session_tab(title="script2")
        tab2.query_editor.setPlainText("SELECT 2")
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", code])):
            tab1.execute_query()
            tab2.execute_query()
            self.assertIsNotNone(tab1.query_process)
            self.assertIsNotNone(tab2.query_process)
            self.assertNotEqual(tab1.query_process, tab2.query_process)
            self.wait_until(lambda: tab1.query_process is None
                            and tab2.query_process is None, seconds=15)
        self.assertEqual(len(tab1._result_sets), 1)
        self.assertEqual(len(tab2._result_sets), 1)
        self.assertEqual(tab1.executed_sql_view.toPlainText(), "SELECT 1")
        self.assertEqual(tab2.executed_sql_view.toPlainText(), "SELECT 2")

    def test_close_busy_tab_is_refused(self):
        tab = self.window.active_tab()
        tab.query_editor.setPlainText("SELECT 1")
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
            tab.execute_query()
        self.wait_until(lambda: tab.query_process is not None
                        and tab.query_process.state() == QProcess.ProcessState.Running)
        self.window.close_session_tab(self.window.session_tabs.indexOf(tab))
        self.assertIn(tab, self.window.session_tabs_list())
        tab.cancel_query()
        self.wait_until(lambda: tab.query_process is None)

    def test_close_unsaved_tab_asks_and_respects_answer(self):
        tab = self.window.active_tab()
        tab.query_editor.setPlainText("SELECT sin guardar;")
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.No):
            self.window.close_session_tab(self.window.session_tabs.indexOf(tab))
        self.assertIn(tab, self.window.session_tabs_list())
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes):
            self.window.close_session_tab(self.window.session_tabs.indexOf(tab))
        self.assertNotIn(tab, self.window.session_tabs_list())
        self.assertEqual(len(self.window.session_tabs_list()), 1)


if __name__ == "__main__":
    unittest.main()
