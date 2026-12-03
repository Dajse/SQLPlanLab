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

from query_preview_worker import split_batch_statements, tag_block_result_sets

original = QProcess.setArguments


class TagBlockTests(unittest.TestCase):
    def test_tags_sets_with_block_info(self):
        previews = [{"columns": ["id"], "rows": [["1"]]}]
        tag_block_result_sets(previews, 2, 5, "SELECT *\nFROM t", 10)
        block = previews[0]["block"]
        self.assertEqual(block["number"], 2)
        self.assertEqual(block["of"], 5)
        self.assertEqual(block["lines"], [10, 11])
        self.assertIn("Bloque 2", block["label"])
        self.assertIn("SELECT", block["snippet"])
        self.assertEqual((block["pos"], block["of_block"]), (1, 1))

    def test_position_within_block_orders_same_batch_sets(self):
        previews = [{"columns": ["a"], "rows": []}, {"columns": ["b"], "rows": []}]
        tag_block_result_sets(previews, 1, 1, "SELECT 1;\nSELECT 2;", 1)
        self.assertEqual((previews[0]["block"]["pos"], previews[0]["block"]["of_block"]), (1, 2))
        self.assertEqual((previews[1]["block"]["pos"], previews[1]["block"]["of_block"]), (2, 2))

    def test_snippet_is_collapsed_and_capped(self):
        previews = [{"columns": ["id"], "rows": []}]
        tag_block_result_sets(previews, 1, 1, "SELECT 1;\nSELECT 2;\n" + "x" * 500, 1)
        self.assertLessEqual(len(previews[0]["block"]["snippet"]), 200)
        self.assertNotIn("\n", previews[0]["block"]["snippet"])

    def test_each_select_gets_its_own_lines(self):
        script = "\n".join(f"Select * from T{i};" for i in range(1, 6))
        previews = [{"columns": [f"c{i}"], "rows": [[str(i)]]} for i in range(1, 6)]
        tag_block_result_sets(previews, 1, 1, script, 1)
        for index, preview in enumerate(previews, 1):
            block = preview["block"]
            self.assertEqual(block["lines"], [index, index])
            self.assertIn(f"T{index}", block["snippet"])
            self.assertEqual((block["pos"], block["of_block"]), (index, 5))
        self.assertIn("líneas 5-5", previews[4]["block"]["label"])

    def test_mixed_batch_falls_back_to_whole_block(self):
        previews = [{"columns": ["id"], "rows": [["1"]]}]
        tag_block_result_sets(previews, 3, 4, "PRINT 'hola';\nSELECT 1;\nSELECT 2;", 7)
        block = previews[0]["block"]
        self.assertEqual(block["lines"], [7, 9])
        self.assertIn("Bloque 3", block["label"])

    def test_split_batch_statements_counts_absolute_lines(self):
        located = split_batch_statements("SELECT 1;\n\nSelect * from T2;", 4)
        self.assertEqual([(start, end) for start, end, _ in located], [(4, 4), (6, 6)])
        self.assertEqual(split_batch_statements("   \n  ", 1), [])

    def test_existing_block_is_kept_and_empty_is_safe(self):
        previews = [{"columns": ["id"], "rows": [], "block": {"number": 9}}]
        tag_block_result_sets(previews, 1, 1, "SELECT 1", 1)
        self.assertEqual(previews[0]["block"]["number"], 9)
        self.assertEqual(tag_block_result_sets([], 1, 1, "x", 1), [])
        self.assertIsNone(tag_block_result_sets(None, 1, 1, "x", 1))


class ResultBlockTests(unittest.TestCase):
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

    def payload_with_blocks(self):
        def preview(columns, rows, number, start, end, pos, of_block):
            return {"columns": columns, "rows": rows, "truncated": False,
                    "reason": "", "shortened_cells": 0, "total_rows": None,
                    "block": {"number": number, "of": 2, "lines": [start, end],
                              "label": f"Bloque {number} (líneas {start}-{end})",
                              "snippet": "SELECT * FROM T", "pos": pos,
                              "of_block": of_block}}
        return {"result_sets": [
            preview(["id"], [["1"]], 1, 1, 1, 1, 1),
            preview(["name"], [["a"]], 2, 3, 3, 1, 1),
        ], "messages": [], "affected_rows": 2, "stopped": ""}

    def payload_same_block(self):
        def preview(columns, rows, pos):
            return {"columns": columns, "rows": rows, "truncated": False,
                    "reason": "", "shortened_cells": 0, "total_rows": None,
                    "block": {"number": 1, "of": 1, "lines": [1, 5],
                              "label": "Bloque 1 (líneas 1-5)",
                              "snippet": "SELECT * FROM PAGOS", "pos": pos,
                              "of_block": 5}}
        return {"result_sets": [preview([f"c{i}"], [[str(i)]], i) for i in range(1, 6)],
                "messages": [], "affected_rows": 5, "stopped": ""}

    def test_grid_titles_stay_short_with_detail_on_hover(self):
        self.window.query_editor.setPlainText("SELECT 1;\nGO\nSELECT 2;")
        self.run_preview(self.payload_with_blocks())
        self.assertEqual(self.window.result_grids.tabText(0), "R1 (1)")
        self.assertEqual(self.window.result_grids.tabText(1), "R2 (1)")
        tip = self.window.result_grids.tabToolTip(1)
        self.assertIn("Bloque 2 (líneas 3-3)", tip)
        self.assertIn("SELECT * FROM T", tip)
        self.window.result_grids.setCurrentIndex(1)
        self.assertIn("Bloque 2 (líneas 3-3)", self.window.results_notice.text())
        self.assertIn("Doble clic", self.window.results_notice.text())

    def test_same_block_sets_show_position(self):
        script = "\n".join(f"Select * from T{i};" for i in range(1, 6))
        self.window.query_editor.setPlainText(script)
        self.run_preview(self.payload_same_block())
        self.assertEqual(self.window.result_grids.tabText(4), "R5 (1)")
        self.assertIn("conjunto 5 de 5",
                      self.window.result_grids.tabToolTip(4).replace("\n", " "))
        self.window.result_grids.setCurrentIndex(3)
        self.assertIn("Conjunto 4 de 5", self.window.results_notice.text())

    def test_double_click_selects_block_in_sql_tab(self):
        self.window.query_editor.setPlainText("SELECT 1;\nGO\nSELECT 2;")
        self.run_preview(self.payload_with_blocks())
        table = self.window.result_grids.widget(1)
        table.doubleClicked.emit(table.model().index(0, 0))
        self.assertEqual(self.window.result_tabs.currentIndex(), 4)
        selected = self.window.executed_sql_view.textCursor().selectedText().replace("\u2029", "\n")
        self.assertEqual(selected, "SELECT 2;")
        self.assertEqual(self.window.result_grids.currentIndex(), 1)

    def test_double_click_on_tab_and_headers_selects_block(self):
        self.window.query_editor.setPlainText("SELECT 1;\nGO\nSELECT 2;")
        self.run_preview(self.payload_with_blocks())
        table = self.window.result_grids.widget(1)
        self.window.result_grids.setCurrentIndex(1)
        table.verticalHeader().sectionDoubleClicked.emit(0)
        self.assertEqual(self.window.result_tabs.currentIndex(), 4)
        self.window.result_tabs.setCurrentIndex(0)
        table.horizontalHeader().sectionDoubleClicked.emit(0)
        self.assertEqual(self.window.result_tabs.currentIndex(), 4)
        self.window.result_tabs.setCurrentIndex(0)
        self.window.result_grids.tabBar().tabBarDoubleClicked.emit(1)
        self.assertEqual(self.window.result_tabs.currentIndex(), 4)
        selected = self.window.executed_sql_view.textCursor().selectedText().replace("\u2029", "\n")
        self.assertEqual(selected, "SELECT 2;")

    def test_missing_block_falls_back_gracefully(self):
        payload = {"result_sets": [
            {"columns": ["id"], "rows": [["1"]], "truncated": False,
             "reason": "", "shortened_cells": 0, "total_rows": None},
        ], "messages": [], "affected_rows": 1, "stopped": ""}
        self.window.query_editor.setPlainText("SELECT 1")
        self.run_preview(payload)
        self.assertEqual(self.window.result_grids.tabText(0), "R1 (1)")
        self.assertNotIn("Bloque", self.window.results_notice.text())
        with patch.object(self.window.active_tab(), "log_message") as logged:
            self.window.show_result_origin()
        self.assertTrue(any("bloque" in call.args[0] for call in logged.call_args_list))
        self.assertEqual(self.window.result_tabs.currentIndex(), 0)


if __name__ == "__main__":
    unittest.main()
