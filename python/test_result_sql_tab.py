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


class ResultSqlTabTests(unittest.TestCase):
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
        self.window.close()
        self.wait_until(lambda: all(getattr(self.window, name) is None for name in (
            "history_process", "cleanup_process", "query_process", "page_process",
            "editor_process", "export_process")))

    def wait_until(self, predicate, seconds=5):
        deadline = time.monotonic() + seconds
        while not predicate() and time.monotonic() < deadline:
            self.qt_app.processEvents()
            time.sleep(0.005)
        self.assertTrue(predicate(), "Qt operation did not finish within test deadline")

    def run_preview(self, payload):
        code = f"print({json.dumps(json.dumps(payload))})"
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", code])):
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)

    def preview_payload(self):
        return {"result_sets": [
            {"columns": ["id"], "rows": [["1"]], "truncated": False,
             "reason": "", "shortened_cells": 0, "total_rows": None},
            {"columns": ["name"], "rows": [["second"], ["third"]], "truncated": False,
             "reason": "", "shortened_cells": 0, "total_rows": 2},
        ], "messages": [], "affected_rows": 3, "stopped": ""}

    def test_sql_tab_sits_after_copy_and_is_readonly(self):
        self.assertEqual(self.window.result_tabs.count(), 5)
        self.assertEqual(self.window.result_tabs.tabText(4), "SQL")
        self.assertIs(self.window.result_tabs.widget(4), self.window.executed_sql_tab)
        self.assertTrue(self.window.executed_sql_view.isReadOnly())
        flag = app_module.Qt.TextInteractionFlag.TextSelectableByMouse
        self.assertTrue(self.window.executed_sql_info.textInteractionFlags() & flag)
        copy_buttons = [button for button in
                        self.window.results_toolbar.findChildren(app_module.QToolButton)
                        if button.text() == "Copy"]
        self.assertEqual(len(copy_buttons), 1)
        self.assertEqual([action.text() for action in copy_buttons[0].menu().actions()],
                         ["Copiar con cabecera", "Copiar sin cabecera", "Copiar todo"])
        sql_actions = [action for action in self.window.results_toolbar.actions()
                       if action.text() == "SQL"]
        self.assertEqual(len(sql_actions), 1)
        view_texts = [action.text() for action in self.window.result_view_actions.actions()]
        self.assertEqual(view_texts, ["Results", "Messages", "Log", "Plan", "SQL"])
        self.window.result_view_actions.actions()[4].trigger()
        self.assertEqual(self.window.result_tabs.currentIndex(), 4)
        self.assertTrue(self.window.result_view_actions.actions()[4].isChecked())

    def test_run_shows_full_file_sql_with_footer(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "project" / "query.sql"
            source.parent.mkdir(parents=True)
            sql = "SELECT 1;\n-- comentario total\nSELECT 2;"
            source.write_text(sql, encoding="utf-8")
            self.window.current_file = str(source)
            self.window.query_editor.setPlainText(sql)
            self.run_preview(self.preview_payload())
            self.assertEqual(self.window.executed_sql_view.toPlainText(), sql)
            info = self.window.executed_sql_info.text()
            self.assertIn("Líneas: 3", info)
            self.assertIn("línea(s) --", info)
            self.assertIn("Filas resultado: 3", info)
            self.assertIn("project/query.sql", info)

    def test_run_with_selection_shows_only_section(self):
        selected = "SELECT 2;\nSELECT 3;"
        script = f"SELECT 1;\n{selected}\nSELECT 4;"
        self.window.current_file = None
        self.window.query_editor.setPlainText(script)
        cursor = self.window.query_editor.textCursor()
        cursor.setPosition(script.index(selected))
        cursor.setPosition(script.index(selected) + len(selected),
                           cursor.MoveMode.KeepAnchor)
        self.window.query_editor.setTextCursor(cursor)
        self.run_preview(self.preview_payload())
        self.assertEqual(self.window.executed_sql_view.toPlainText(), selected)
        self.assertIn("sin archivo", self.window.executed_sql_info.text())

    def test_clear_results_empties_sql_tab(self):
        self.window.set_executed_sql("SELECT 1", None)
        self.window.clear_results()
        self.assertEqual(self.window.executed_sql_view.toPlainText(), "")
        self.assertEqual(self.window.executed_sql_info.text(), "Sin SQL ejecutado.")

    def test_copy_sql_tab_and_goto_origin(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "project" / "origin.sql"
            source.parent.mkdir(parents=True)
            source.write_text("SELECT 42;", encoding="utf-8")
            self.window.set_executed_sql("SELECT 42;", str(source))
            self.window.copy_executed_sql()
            self.assertEqual(QApplication.clipboard().text(), "SELECT 42;")
            project_item = self.window.projects_tree._insert_project_item(
                "project", str(source.parent))
            file_item = self.window.projects_tree._insert_file_item(
                project_item, "origin.sql", str(source))
            self.window.query_editor.setPlainText("SELECT modificado;")
            self.window.goto_origin_btn.click()
            self.assertEqual(self.window.query_editor.toPlainText(), "SELECT 42;")
            self.assertEqual(self.window.current_file, str(source))
            self.assertIs(self.window.projects_tree.currentItem(), file_item)
            self.assertTrue(project_item.isExpanded())

    def test_sql_info_shows_file_on_second_line(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "project" / "query.sql"
            source.parent.mkdir(parents=True)
            sql = "SELECT 1;\n-- comentario total\nSELECT 2;"
            source.write_text(sql, encoding="utf-8")
            self.window.current_file = str(source)
            self.window.query_editor.setPlainText(sql)
            self.run_preview(self.preview_payload())
            lines = self.window.executed_sql_info.text().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn("Filas resultado: 3", lines[0])
            self.assertTrue(lines[1].startswith("Archivo: "))
            self.assertIn("project/query.sql", lines[1])

    def test_goto_origin_missing_file_reports_error(self):
        with tempfile.TemporaryDirectory() as root:
            missing = str(Path(root) / "gone.sql")
            self.window.set_executed_sql("SELECT 1;", missing)
            self.window.query_editor.setPlainText("SELECT otro;")
            with patch.object(self.window.active_tab(), "log_message") as logged:
                self.window.goto_origin_btn.click()
            self.assertEqual(self.window.query_editor.toPlainText(), "SELECT otro;")
            self.assertTrue(any("No existe el archivo de origen" in call.args[0]
                                for call in logged.call_args_list))


if __name__ == "__main__":
    unittest.main()
