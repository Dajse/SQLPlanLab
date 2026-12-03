import importlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"HOME": home}):
    app_module = importlib.import_module("app")

from PyQt6.QtWidgets import QApplication


VALID_PLAN = {"statements": [{"type": "SELECT", "subtree_cost": 1.0,
                              "nodes": [{"id": 1, "physical": "Clustered Index Scan",
                                         "est_rows": 10, "subtree_cost": 1.0,
                                         "cost_pct": 100.0}]}]}


def seed_result(tab, rows=(("a1", 1), ("a2", 2)), sql="SELECT * FROM T",
                plan=None, log_text="LOG-1", messages="2 conjuntos; 2 filas afectadas."):
    tab._result_sets = [{"columns": ["c1", "c2"],
                         "rows": [list(row) for row in rows],
                         "truncated": False, "shortened_cells": 0, "reason": ""}]
    tab._executed_sql = sql
    tab.results_text.setPlainText(messages)
    tab.messages_log.setPlainText(log_text)
    tab.plan_widget._plan = plan
    tab._result_context = {"alias": "LOCAL-Dev", "database": "test", "env": "Dev",
                           "query": sql}


class SavedExecutionsTests(unittest.TestCase):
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
        self.qt_app.processEvents()
        self.tab = self.window.active_tab()
        self.addCleanup(self.window.close)

    def test_save_requires_content(self):
        self.assertFalse(self.tab.save_current_result())
        self.assertEqual(self.tab.execution_list.count(), 0)
        self.assertIn("Nada que guardar", self.tab.messages_log.toPlainText())

    def test_save_blocked_while_busy(self):
        seed_result(self.tab)
        with patch.object(self.tab, "is_busy", return_value=True):
            self.assertFalse(self.tab.save_current_result())
        self.assertEqual(self.tab.execution_list.count(), 0)

    def test_save_lists_item_with_file_association(self):
        self.tab.current_file = os.path.join(tempfile.gettempdir(), "q.sql")
        seed_result(self.tab)
        self.assertTrue(self.tab.save_current_result())
        self.assertEqual(self.tab.execution_list.count(), 1)
        item = self.tab.execution_list.item(0)
        self.assertIn("(rows:2)", item.text())
        self.assertIn("Archivo:", self.window.execution_metadata.text())
        self.assertTrue(self.tab.delete_saved_btn.isEnabled())

    def test_save_free_session_association(self):
        seed_result(self.tab)
        self.assertTrue(self.tab.save_current_result())
        self.assertIn("Sesión:", self.window.execution_metadata.text())
        self.assertIn("LOCAL-Dev | test (Dev)", self.window.execution_metadata.text())
        self.assertIn("SELECT * FROM T", self.window.execution_metadata.text())

    def test_open_loads_views_without_touching_editor(self):
        seed_result(self.tab, plan=dict(VALID_PLAN))
        self.tab.query_editor.setPlainText("SELECT * FROM T")
        self.assertTrue(self.tab.save_current_result())
        self.tab.query_editor.setPlainText("TRABAJO NUEVO")
        self.tab.clear_results()
        self.tab.open_saved_execution(self.tab.execution_list.item(0))
        self.assertEqual(self.tab.results_model.rowCount(), 2)
        self.assertEqual(self.tab.query_editor.toPlainText(), "TRABAJO NUEVO")
        self.assertIn("2 conjuntos", self.tab.results_text.toPlainText())
        self.assertIn("LOG-1", self.tab.messages_log.toPlainText())
        self.assertEqual(self.tab.executed_sql_view.toPlainText(), "SELECT * FROM T")
        self.assertIsNotNone(self.tab.plan_widget._plan)

    def test_open_without_plan_resets_plan(self):
        seed_result(self.tab, plan=None)
        self.assertTrue(self.tab.save_current_result())
        self.tab.plan_widget._plan = dict(VALID_PLAN)
        self.tab.open_saved_execution(self.tab.execution_list.item(0))
        self.assertIsNone(self.tab.plan_widget._plan)

    def test_saved_snapshot_is_frozen(self):
        seed_result(self.tab)
        self.assertTrue(self.tab.save_current_result())
        self.tab._result_sets[0]["rows"].append(["x", 9])
        self.tab.open_saved_execution(self.tab.execution_list.item(0))
        self.assertEqual(self.tab.results_model.rowCount(), 2)

    def test_delete_removes_selected(self):
        seed_result(self.tab, rows=(("solo", 1),))
        self.assertTrue(self.tab.save_current_result())
        seed_result(self.tab, rows=(("a", 1), ("b", 2), ("c", 3)))
        self.assertTrue(self.tab.save_current_result())
        self.assertEqual(self.tab.execution_list.count(), 2)
        self.tab.execution_list.setCurrentRow(0)
        self.assertTrue(self.tab.delete_saved_execution())
        self.assertEqual(self.tab.execution_list.count(), 1)
        self.assertIn("(rows:3)", self.tab.execution_list.item(0).text())

    def test_delete_without_selection_is_noop(self):
        seed_result(self.tab)
        self.tab.save_current_result()
        self.tab.execution_list.clearSelection()
        self.tab.execution_list.setCurrentRow(-1)
        self.assertFalse(self.tab.delete_saved_execution())
        self.assertEqual(self.tab.execution_list.count(), 1)

    def test_close_tab_warns_with_saved(self):
        seed_result(self.tab)
        self.tab.save_current_result()
        index = self.window.session_tabs.indexOf(self.tab)
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.No):
            self.window.close_session_tab(index)
        self.assertIn(self.tab, self.window.session_tabs_list())
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes):
            self.window.close_session_tab(index)
        self.assertNotIn(self.tab, self.window.session_tabs_list())

    def test_close_tab_without_saved_asks_nothing(self):
        index = self.window.session_tabs.indexOf(self.tab)
        with patch.object(app_module.QMessageBox, "question") as ask:
            self.window.close_session_tab(index)
        ask.assert_not_called()

    def test_saved_survive_session_snapshot(self):
        seed_result(self.tab)
        self.tab.save_current_result()
        snapshot = self.window.sessions_snapshot()
        tabdata = snapshot["collections"][0]["tabs"][0]
        self.assertEqual(len(tabdata["saved_executions"]), 1)
        fresh = self.window._new_session_tab()
        fresh.restore_state(tabdata, {})
        self.assertEqual(fresh.execution_list.count(), 1)
        self.assertIn("(rows:2)", fresh.execution_list.item(0).text())
        self.assertEqual(fresh._saved_seq, 1)

    def test_delete_collection_warns_with_saved(self):
        seed_result(self.tab)
        self.tab.save_current_result()
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.No):
            self.window.delete_collection()
        self.assertIn(self.tab, self.window.session_tabs_list())
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes):
            self.window.delete_collection()
        self.assertNotIn(self.tab, self.window.session_tabs_list())


if __name__ == "__main__":
    unittest.main()
