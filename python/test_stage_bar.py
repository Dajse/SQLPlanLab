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
from PyQt6.QtWidgets import QApplication, QPushButton

original = QProcess.setArguments


class StageBarTests(unittest.TestCase):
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
        self.window.query_editor.setPlainText("SELECT 1")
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

    def run_code(self, code):
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", code])):
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)

    def preview_payload(self):
        return {"result_sets": [
            {"columns": ["id"], "rows": [["1"]], "truncated": False,
             "reason": "", "shortened_cells": 0, "total_rows": None},
        ], "messages": [], "affected_rows": 1, "stopped": ""}

    def test_ocultar_removed_but_toggle_kept(self):
        ocultar = [button for button in self.window.history_panel.findChildren(QPushButton)
                   if button.text() == "Ocultar"]
        self.assertEqual(ocultar, [])
        self.assertTrue(self.window.history_toggle.isCheckable())
        self.assertTrue(self.window.history_toggle.isChecked())

    def test_stages_section_sits_above_system_messages(self):
        layout = self.window.history_panel.layout()
        order = []

        def collect(item):
            widget = item.widget()
            if isinstance(widget, (app_module.QLabel, app_module.QPushButton)):
                text = widget.text().lstrip("●◀ ").strip()
                if text in ("ETAPAS", "MENSAJES SISTEMA", "EJECUCIONES"):
                    order.append(text)
            nested = item.layout()
            if nested is not None:
                for row in range(nested.count()):
                    collect(nested.itemAt(row))

        for row in range(layout.count()):
            collect(layout.itemAt(row))
        self.assertLess(order.index("ETAPAS"), order.index("MENSAJES SISTEMA"))
        self.assertLess(order.index("MENSAJES SISTEMA"), order.index("EJECUCIONES"))
        self.assertEqual(self.window.stages_row.spacing(), 0)
        self.assertIn("font-size: 10px", self.window.stage_chips[0].styleSheet())

    def test_stages_start_idle(self):
        labels = [chip.text().splitlines()[0] for chip in self.window.stage_chips]
        self.assertEqual(len(self.window.stage_chips), 4)
        self.assertTrue(all(line.startswith("○") for line in labels))
        self.assertIn("Conectar", labels[0])
        self.assertIn("Presentar", labels[3])
        self.assertEqual(self.window.stages_total.text(), "Sin ejecución.")
        self.assertIsNone(self.window._stage_outcome)

    def test_success_run_closes_all_stages_done(self):
        payload = self.preview_payload()
        self.run_code(f"print({json.dumps(json.dumps(payload))})")
        self.assertEqual(self.window._stage_status, ["done"] * 4)
        self.assertEqual(self.window._stage_outcome, "ok")
        self.assertTrue(self.window.stages_total.text().startswith("✔ Lista"))

    def test_stage_and_progress_lines_drive_transitions(self):
        payload = self.preview_payload()
        lines = [json.dumps({"stage": "connected"}),
                 json.dumps({"progress": payload}),
                 json.dumps(payload)]
        code = "; ".join(f"print({json.dumps(line)})" for line in lines)
        self.run_code(code)
        self.assertEqual(self.window._stage_status, ["done"] * 4)
        self.assertEqual(self.window._stage_outcome, "ok")
        self.assertIsNotNone(self.window._stage_start[1])

    def test_cancel_fails_active_stage_and_always_closes(self):
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process.state() == QProcess.ProcessState.Running)
        self.assertEqual(self.window._stage_status[0], "active")
        self.window.cancel_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertEqual(self.window._stage_outcome, "cancelled")
        self.assertNotIn("active", self.window._stage_status)
        self.assertEqual(self.window._stage_status[0], "failed")
        self.assertTrue(self.window.stages_total.text().startswith("⛔ Cancelada"))

    def test_error_run_fails_and_closes(self):
        self.run_code(f"print({json.dumps(json.dumps({'error': 'boom'}))})")
        self.assertEqual(self.window._stage_outcome, "error")
        self.assertNotIn("active", self.window._stage_status)
        self.assertIn("✖", self.window.stage_chips[self.window._stage_status.index("failed")].text())
        self.assertTrue(self.window.stages_total.text().startswith("❌ Error"))

    def test_new_run_resets_closed_bar(self):
        self.run_code(f"print({json.dumps(json.dumps({'error': 'boom'}))})")
        self.assertEqual(self.window._stage_outcome, "error")
        self.run_code(f"print({json.dumps(json.dumps(self.preview_payload()))})")
        self.assertEqual(self.window._stage_outcome, "ok")
        self.assertEqual(self.window._stage_status, ["done"] * 4)

    def test_timeout_and_partial_outcomes_close_without_hanging(self):
        self.window._stages_begin()
        self.window._stages_finish("timeout")
        self.assertEqual(self.window._stage_outcome, "timeout")
        self.assertNotIn("active", self.window._stage_status)
        self.assertTrue(self.window.stages_total.text().startswith("⏱ Timeout"))
        self.window._stages_begin()
        self.window._stages_finish("partial")
        self.assertEqual(self.window._stage_status[3], "warn")
        self.assertTrue(self.window.stages_total.text().startswith("⚠ Parcial"))

    def test_clear_results_resets_to_idle(self):
        payload = self.preview_payload()
        self.run_code(f"print({json.dumps(json.dumps(payload))})")
        self.window.clear_results()
        self.assertEqual(self.window._stage_status, ["idle"] * 4)
        self.assertIsNone(self.window._stage_outcome)
        self.assertEqual(self.window.stages_total.text(), "Sin ejecución.")


if __name__ == "__main__":
    unittest.main()
