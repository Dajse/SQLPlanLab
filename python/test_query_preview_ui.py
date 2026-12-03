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

PROGRAM_CAPTURE_DIRECTORY = app_module.CAPTURES_DIRECTORY
from PyQt6.QtCore import QProcess, QTimer
from PyQt6.QtWidgets import QApplication


class QueryUITests(unittest.TestCase):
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

    def test_capture_history_tracks_sql_file_and_double_click_reopens(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "project/query.sql"
            self.window.current_file = str(source)
            self.window.capture_query_to_disk(automatic=True)
            self.wait_until(lambda: self.window.query_process is None
                            and self.window.page_process is None
                            and self.window.history_process is None
                            and self.window.execution_list.count() == 1
                            and "(rows:2)" in self.window.execution_list.item(0).text())
            item = self.window.execution_list.item(0)
            self.assertIn("(rows:2)", item.text())
            self.assertEqual(item.data(app_module.Qt.ItemDataRole.UserRole)["state"], "complete")
            path = self.window._disk_path
            self.window.clear_results()
            self.window.open_history_capture(item)
            self.wait_until(lambda: self.window.page_process is None
                            and self.window.history_process is None)
            self.assertEqual(Path(self.window._disk_path).resolve(), Path(path).resolve())
            self.assertEqual(self.window.results_model.rowCount(), 2)
            self.assertIn("guardadas: 2", self.window.execution_metadata.text())
            self.window.current_file = str(Path(root) / "different/query.sql")
            self.window.refresh_capture_history()
            self.wait_until(lambda: self.window.history_process is None)
            self.assertEqual(self.window.execution_list.count(), 0)
            self.window.current_file = str(source)
            self.window.refresh_capture_history()
            self.wait_until(lambda: self.window.history_process is None
                            and self.window.execution_list.count() == 1)
            self.assertEqual(self.window.execution_list.count(), 1)

    def tab_splitter(self):
        return self.window.active_tab().content_splitter

    def test_history_panel_can_hide_and_restore(self):
        self.window.show()
        self.assertFalse(self.window.history_panel.isHidden())
        self.window.history_toggle.setChecked(False)
        self.assertTrue(self.window.history_panel.isHidden())
        self.window.history_toggle.setChecked(True)
        self.assertFalse(self.window.history_panel.isHidden())
        self.assertEqual(self.window.workspace_splitter.count(), 3)

    def test_history_edge_button_restores_panel_after_hiding_and_collapsing(self):
        self.window.resize(1600, 900)
        self.window.show()
        self.qt_app.processEvents()
        self.window.history_toggle.setChecked(False)
        self.qt_app.processEvents()
        self.assertTrue(self.window.history_panel.isHidden())
        self.assertTrue(self.window.history_show_button.isVisible())
        self.window.history_show_button.click()
        self.qt_app.processEvents()
        self.assertFalse(self.window.history_panel.isHidden())
        self.assertGreater(self.tab_splitter().sizes()[1], 0)
        sizes = self.tab_splitter().sizes()
        sizes[0] += sizes[1]
        sizes[1] = 0
        self.tab_splitter().setSizes(sizes)
        self.window.sync_history_visibility(0, 1)
        self.assertFalse(self.window.history_toggle.isChecked())
        self.window.history_show_button.click()
        self.qt_app.processEvents()
        self.assertGreater(self.tab_splitter().sizes()[1], 0)

    def test_history_splitter_can_shrink_and_grow(self):
        self.window.resize(1600, 900)
        self.window.show()
        self.qt_app.processEvents()
        sizes = self.tab_splitter().sizes()
        sizes[0] += sizes[1] - 130
        sizes[1] = 130
        self.tab_splitter().setSizes(sizes)
        self.qt_app.processEvents()
        small = self.tab_splitter().sizes()[1]
        self.assertLess(small, 200)
        sizes = self.tab_splitter().sizes()
        sizes[0] -= 220
        sizes[1] += 220
        self.tab_splitter().setSizes(sizes)
        self.qt_app.processEvents()
        self.assertGreater(self.tab_splitter().sizes()[1], small + 150)

    def test_opening_sql_file_keeps_dirty_tab_and_opens_new(self):
        with tempfile.TemporaryDirectory() as root:
            first = Path(root) / "first.sql"
            second = Path(root) / "second.sql"
            first.write_text("SELECT 0")
            second.write_text("SELECT 2")
            self.window.current_file = str(first)
            self.window.query_editor.setPlainText("SELECT 1")
            self.window.mark_file_dirty()
            item = app_module.QTreeWidgetItem()
            item.setData(0, app_module.Qt.ItemDataRole.UserRole, ("file", str(second)))
            self.window.on_project_item_selected(item, 0)
            self.assertEqual(first.read_text(), "SELECT 0")
            self.assertEqual(len(self.window.session_tabs_list()), 2)
            self.assertEqual(self.window.current_file, str(second))
            self.assertEqual(self.window.query_editor.toPlainText(), "SELECT 2")
            self.assertEqual(self.window.session_tabs_list()[0].current_file, str(first))
            self.assertEqual(self.window.session_tabs_list()[0].query_editor.toPlainText(),
                             "SELECT 1")

    def test_cleanup_confirmation_active_guard_and_selected_capture_reset(self):
        self.window.capture_query_to_disk(automatic=True)
        self.wait_until(lambda: self.window.query_process is None
                        and self.window.page_process is None
                        and self.window.history_process is None)
        path = Path(self.window._disk_path)
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.No):
            self.window.clean_capture_files()
        self.assertTrue(path.exists())
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes):
            self.window.clean_capture_files()
        self.wait_until(lambda: self.window.cleanup_process is None
                        and self.window.history_process is None)
        self.assertFalse(path.exists())
        self.assertIsNone(self.window._disk_path)
        self.assertEqual(self.window.execution_list.count(), 0)
        self.assertTrue(self.window.clean_captures_btn.isEnabled())
        self.assertIn("eliminadas: 1", self.window.settings_status.text())

    def test_cleanup_is_blocked_while_query_is_running(self):
        self.start_sleeping_query()
        with patch.object(app_module.QMessageBox, "question") as confirm:
            self.window.clean_capture_files()
        confirm.assert_not_called()
        self.window.cancel_query()
        self.wait_until(lambda: self.window.query_process is None)

    def test_switching_file_while_capture_runs_does_not_reassign_history(self):
        from capture_history import list_captures
        with tempfile.TemporaryDirectory() as root, \
             patch.object(self.window.active_tab(), "start_sql_task") as start:
            original_source = str(Path(root) / "project/first.sql")
            self.window.current_file = original_source
            self.window.capture_query_to_disk(automatic=True)
            path = self.window._disk_path
            self.window.current_file = str(Path(root) / "project/second.sql")
            self.window.record_capture_state(path, {"rows": 42, "state": "partial", "reason": "timeout"})
            original = list_captures(app_module.CAPTURES_DIRECTORY, original_source)["executions"]
            self.assertEqual(original[0]["rows"], 42)
            self.assertEqual(list_captures(app_module.CAPTURES_DIRECTORY,
                                          self.window.current_file)["executions"], [])
            self.assertEqual(start.call_count, 1)

    def test_history_reappears_in_new_window_without_sql_connection(self):
        from capture_history import register_capture, update_capture
        source = str(app_module.CAPTURES_DIRECTORY.parent / "project/test.sql")
        path = app_module.CAPTURES_DIRECTORY / "saved.cloudsql"
        register_capture(app_module.CAPTURES_DIRECTORY, path, source)
        update_capture(app_module.CAPTURES_DIRECTORY, path, 999, "partial", "timeout")
        restored = app_module.CloudSqlOpsApp()
        try:
            restored.current_file = source
            restored.refresh_capture_history()
            self.wait_until(lambda: restored.history_process is None
                            and restored.execution_list.count() == 1)
            self.assertIsNone(restored.current_connection)
            self.assertIn("(rows:999)", restored.execution_list.item(0).text())
            self.assertIn("partial", restored.execution_metadata.text())
            self.assertIn("timeout", restored.execution_metadata.text())
        finally:
            restored.close()
            self.wait_until(lambda: restored.history_process is None)

    def wait_until(self, predicate, seconds=5):
        deadline = time.monotonic() + seconds
        while not predicate() and time.monotonic() < deadline:
            self.qt_app.processEvents()
            time.sleep(0.005)
        self.assertTrue(predicate(), "Qt operation did not finish within test deadline")

    def start_sleeping_query(self):
        # Keep the real Qt process lifecycle; substitute a blocked database operation.
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process.state() == QProcess.ProcessState.Running)
        return self.window.query_process

    def test_local_results_and_control_reset(self):
        self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertEqual(self.window.results_model.rowCount(), 2)
        self.assertTrue(self.window.execute_btn.isEnabled())
        self.assertFalse(self.window.cancel_btn.isEnabled())
        self.assertTrue(self.window.connection_btn.isEnabled())
        self.window.clear_results()
        self.assertEqual(self.window.results_model.rowCount(), 0)

    def test_settings_tab_groups_sections_professionally(self):
        groups = {group.title() for group in self.window.findChildren(app_module.QGroupBox)}
        self.assertEqual(groups, {"Vista previa y ejecución", "Captura a disco y recursos",
                                 "Datos de usuario", "Archivos y mantenimiento"})
        for name in ("limit_rows_check", "limit_disk_check", "ram_limit_check",
                     "disk_rows_spin", "disk_size_spin", "ram_percent_spin",
                     "disk_timeout_spin", "transitions_spin", "timeout_spin",
                     "timeout_unit", "clean_captures_btn", "data_dir_edit",
                     "data_dir_label",
                     "settings_status"):
            self.assertTrue(hasattr(self.window, name), name)
        for name in ("reset_collections_btn", "clear_history_btn",
                     "clear_temp_btn", "delete_projects_btn"):
            self.assertIsNotNone(self.window.findChild(app_module.QPushButton, name), name)

    def test_saved_settings_drive_run_and_unsaved_values_do_not(self):
        self.window.disk_rows_spin.setValue(7)
        with patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.execute_query()
            self.assertEqual(start.call_args.args[0]["preview_rows"], 1000)
            self.window.save_settings()
            self.window.execute_query()
            self.assertEqual(start.call_args.args[0]["preview_rows"], 7)
        self.window.config.save_query_settings.assert_called_once()
        self.assertIn("guardada", self.window.settings_status.text())

    def test_run_label_and_executed_sql_follow_editor_selection(self):
        selected = "SELECT 2;\nSELECT 3;"
        script = f"SELECT 1;\n{selected}\nSELECT 4;"
        self.window.query_editor.setPlainText(script)
        self.assertEqual(self.window.execute_btn.text(), "▶ RUN")
        cursor = self.window.query_editor.textCursor()
        cursor.setPosition(script.index(selected))
        cursor.setPosition(script.index(selected) + len(selected), cursor.MoveMode.KeepAnchor)
        self.window.query_editor.setTextCursor(cursor)
        self.assertEqual(self.window.execute_btn.text(), "▶ RUN (section)")
        self.assertIn("solo la selección", self.window.execute_btn.toolTip())
        with patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.execute_btn.click()
            self.assertEqual(start.call_args.args[0]["query"], selected)
            cursor.clearSelection()
            self.window.query_editor.setTextCursor(cursor)
            self.assertEqual(self.window.execute_btn.text(), "▶ RUN")
            self.window.execute_btn.click()
            self.assertEqual(start.call_args.args[0]["query"], script)

    def test_run_selection_is_used_for_automatic_disk_capture(self):
        self.window.query_editor.setPlainText("SELECT 1;\nSELECT 2;")
        cursor = self.window.query_editor.textCursor()
        cursor.setPosition(10)
        cursor.movePosition(cursor.MoveOperation.End, cursor.MoveMode.KeepAnchor)
        self.window.query_editor.setTextCursor(cursor)
        self.window.limit_rows_check.setChecked(False)
        self.window.save_settings()
        with patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.execute_query()
        request = start.call_args.args[0]
        self.assertEqual(request["operation"], "disk")
        self.assertEqual(request["query"], "SELECT 2;")

    def test_protected_run_halts_with_info_and_no_popup(self):
        self.window.query_editor.setPlainText("SELECT 1;\nEXEC dbo.Report;")
        cursor = self.window.query_editor.textCursor()
        cursor.setPosition(10)
        cursor.movePosition(cursor.MoveOperation.End, cursor.MoveMode.KeepAnchor)
        self.window.query_editor.setTextCursor(cursor)
        self.window.limit_rows_check.setChecked(False)
        self.window.save_settings()
        with patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.Yes) as confirm, \
             patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.execute_query()
        confirm.assert_not_called()
        start.assert_not_called()
        log = self.window.messages_log.toPlainText()
        self.assertIn("ejecutar solo la selección", log)
        self.assertIn("no es compatible con captura a disco", log)
        self.assertIs(self.window.result_tabs.currentWidget(), self.window.messages_log)

    def test_protected_toggle_defaults_on_and_persists(self):
        self.assertTrue(self.window.protected_enabled)
        self.assertTrue(self.window.protected_toggle.isChecked())
        self.window.set_protected_enabled(False)
        self.assertFalse(self.window.protected_enabled)
        self.assertFalse(self.window.protected_toggle.isChecked())
        app_module.ConfigManager.return_value.set.assert_called_with(
            "settings.protected_mode", False)

    def test_protected_toggle_off_runs_without_authorization(self):
        self.window.query_editor.setPlainText("SELECT 1;\nEXEC dbo.Report;")
        self.window.limit_rows_check.setChecked(False)
        self.window.save_settings()
        self.window.set_protected_enabled(False)
        with patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.execute_query()
        start.assert_called_once()
        self.assertEqual(start.call_args.args[0]["operation"], "preview")
        log = self.window.messages_log.toPlainText()
        self.assertNotIn("modo protegido sin autorización", log)
        self.assertIn("sin pedir autorización", log)

    def test_protected_toggle_on_blocks_again(self):
        self.window.query_editor.setPlainText("SELECT 1;\nEXEC dbo.Report;")
        self.window.limit_rows_check.setChecked(False)
        self.window.save_settings()
        self.window.set_protected_enabled(False)
        self.window.set_protected_enabled(True)
        with patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.execute_query()
        start.assert_not_called()

    def test_blocked_run_states_reason_on_button(self):
        self.window.query_editor.setPlainText("SELECT 1;\nEXEC dbo.Report;")
        self.window.limit_rows_check.setChecked(False)
        self.window.save_settings()
        with patch.object(self.window.active_tab(), "start_sql_task"):
            self.window.execute_query()
        tooltip = self.window.protected_warning_button.toolTip()
        self.assertIn("SELECT independiente", tooltip)
        self.assertIn("SELECT independiente", self.window.results_notice.text())

    def test_expand_collapse_buttons_call_tree(self):
        self.assertEqual(self.window.expand_all_btn.toolTip(), "Expandir todo")
        self.assertEqual(self.window.collapse_all_btn.toolTip(), "Contraer todo")
        with patch.object(self.window.projects_tree, "expandAll") as expand, \
             patch.object(self.window.projects_tree, "collapseAll") as collapse:
            self.window.expand_all_btn.click()
            self.window.collapse_all_btn.click()
        expand.assert_called_once_with()
        collapse.assert_called_once_with()

    def test_projects_panel_width_and_wide_toggle(self):
        self.assertEqual(app_module.PROJECTS_BASE_WIDTH, 216)
        self.assertEqual(round(216 * app_module.PROJECTS_WIDE_FACTOR), 281)
        self.window.workspace_splitter.setSizes([216, 220, 1050, 300])
        with patch.object(self.window.workspace_splitter, "setSizes") as set_sizes:
            self.window.set_projects_wide(True)
        self.assertEqual(set_sizes.call_args.args[0][0], 281)
        with patch.object(self.window.workspace_splitter, "setSizes") as set_sizes:
            self.window.set_projects_wide(False)
        self.assertEqual(set_sizes.call_args.args[0][0], 216)
        self.assertFalse(self.window.projects_wide_btn.isChecked())
        self.window.projects_wide_btn.click()
        self.assertTrue(self.window.projects_wide_btn.isChecked())

    def test_rename_file_updates_open_file(self):
        from app import ProjectTreeWidget
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            (base / "proj").mkdir()
            (base / "proj" / "a.sql").write_text("SELECT 1", encoding="utf-8")
            old_tree = self.window.projects_tree
            self.window.projects_tree = ProjectTreeWidget(projects_dir=root)
            try:
                proj_item = self.window.projects_tree._insert_project_item(
                    "proj", str(base / "proj"))
                child = self.window.projects_tree._insert_file_item(
                    proj_item, "a.sql", str(base / "proj" / "a.sql"))
                self.window.current_file = str(base / "proj" / "a.sql")
                self.window._dirty_files = [self.window.current_file]
                with patch.object(app_module.QInputDialog, "getText",
                                  return_value=("b", True)):
                    self.window.rename_project_item(child)
                self.assertEqual(self.window.current_file, str(base / "proj" / "b.sql"))
                self.assertEqual(self.window._dirty_files, [str(base / "proj" / "b.sql")])
                self.assertTrue(os.path.isfile(base / "proj" / "b.sql"))
                log = self.window.messages_log.toPlainText()
                self.assertIn("Renombrado (file)", log)
                self.assertIn(os.path.join("proj", "a.sql"), log)
                self.assertNotIn(str(base), log)
            finally:
                self.window.projects_tree = old_tree

    def test_timeout_unit_converts_and_caps_at_24h(self):
        self.window._set_timeout_controls(90)
        self.assertEqual(self.window.timeout_unit.currentText(), "Segundos")
        self.assertEqual(self.window.timeout_spin.value(), 90)
        self.window._set_timeout_controls(5400)
        self.assertEqual(self.window.timeout_unit.currentText(), "Minutos")
        self.assertEqual(self.window.timeout_spin.value(), 90)
        self.window._set_timeout_controls(86400)
        self.assertEqual(self.window.timeout_unit.currentText(), "Horas")
        self.assertEqual(self.window.timeout_spin.value(), 24)
        self.window.timeout_unit.setCurrentIndex(0)
        self.assertEqual(self.window.timeout_seconds(), 86400)
        self.window.timeout_unit.setCurrentIndex(2)
        self.window.timeout_spin.setValue(99)
        self.assertEqual(self.window.timeout_spin.value(), 24)
        self.window.timeout_spin.setValue(2)
        self.window.save_settings()
        saved = self.window.config.save_query_settings.call_args[0][0]
        self.assertEqual(saved["timeout"], 7200)

    def test_settings_restore_after_new_window(self):
        from config_manager import ConfigManager
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "config.json")
            self.window.config = ConfigManager(path)
            self.window.limit_rows_check.setChecked(False)
            self.window.ram_limit_check.setChecked(True)
            self.window.ram_percent_spin.setValue(90)
            self.window.save_settings()
            with patch.object(app_module, "ConfigManager", return_value=ConfigManager(path)):
                restored = app_module.CloudSqlOpsApp()
            try:
                self.assertFalse(restored.limit_rows_check.isChecked())
                self.assertTrue(restored.ram_limit_check.isChecked())
                self.assertEqual(restored.ram_percent_spin.value(), 90)
                self.assertIn("Sin limite", restored.policy_label.text())
                self.assertIn("90%", restored.policy_label.text())
            finally:
                restored.close()

    def test_local_preview_respects_one_row_setting(self):
        self.window.disk_rows_spin.setValue(1)
        self.window.save_settings()
        self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertEqual(self.window.results_model.rowCount(), 1)
        self.assertTrue(self.window._result_sets[0]["truncated"])

    def test_failed_settings_save_keeps_active_policy(self):
        previous = dict(self.window._saved_query_settings)
        self.window.config.save_query_settings.return_value = False
        self.window.limit_rows_check.setChecked(False)
        self.window.save_settings()
        self.assertEqual(self.window._saved_query_settings, previous)
        self.assertIn("Error", self.window.settings_status.text())
        self.assertFalse(self.window.disk_rows_spin.isEnabled())

    def test_unlimited_run_automatically_captures_and_passes_ram_policy(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(app_module, "CAPTURES_DIRECTORY", Path(folder) / "captures"), \
             patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.limit_rows_check.setChecked(False)
            self.window.limit_disk_check.setChecked(False)
            self.window.ram_limit_check.setChecked(True)
            self.window.ram_percent_spin.setValue(90)
            self.window.save_settings()
            self.window.execute_query()
            request = start.call_args.args[0]
            self.assertEqual(request["operation"], "disk")
            self.assertEqual(request["disk_rows"], 0)
            self.assertEqual(request["disk_bytes"], 0)
            self.assertEqual(request["ram_percent"], 90)
            self.assertTrue(Path(request["path"]).exists())
            self.assertEqual(Path(request["path"]).parent, Path(folder) / "captures")
            self.assertEqual(Path(request["path"]).stat().st_mode & 0o777, 0o600)

    def test_capture_location_is_relative_to_program_not_working_directory(self):
        self.assertEqual(PROGRAM_CAPTURE_DIRECTORY,
                         Path(app_module.__file__).resolve().parent / "captures")

    def test_automatic_capture_directory_failure_does_not_start_query(self):
        with patch.object(app_module.os, "makedirs", side_effect=PermissionError("read only")), \
             patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.capture_query_to_disk(automatic=True)
            start.assert_not_called()
        self.assertIn("read only", self.window.messages_log.toPlainText())

    def test_large_limit_routes_to_disk_and_rejects_batches_without_execution(self):
        self.window.disk_rows_spin.setValue(2_000_000)
        self.window.save_settings()
        with patch.object(self.window.active_tab(), "capture_query_to_disk") as capture:
            self.window.execute_query()
            capture.assert_called_once_with(automatic=True)
        self.window.query_editor.setPlainText("SELECT 1; DELETE FROM dbo.Test")
        with patch.object(self.window.active_tab(), "start_sql_task") as start, \
             patch.object(app_module.QMessageBox, "question",
                          return_value=app_module.QMessageBox.StandardButton.No):
            self.window.execute_query()
            start.assert_not_called()
        self.assertIn("SELECT independiente", self.window.messages_log.toPlainText())
        self.assertIs(self.window.result_tabs.currentWidget(), self.window.messages_log)

    def test_batch_with_exec_halts_then_icon_authorizes_run(self):
        from config_manager import ConfigManager
        script = ("SELECT TOP 500 * FROM dbo.FirstTable\n"
                  "SELECT TOP 10 * FROM dbo.SecondTable\n"
                  "EXEC dbo.Report @id = 12\n"
                  "SELECT name FROM sys.tables;")
        with tempfile.TemporaryDirectory() as folder:
            self.window.config = ConfigManager(str(Path(folder) / "config.json"))
            self.window.query_editor.setPlainText(script)
            self.window.limit_rows_check.setChecked(False)
            self.window.ram_limit_check.setChecked(True)
            self.window.ram_percent_spin.setValue(90)
            self.window.save_settings()
            previous = dict(self.window._saved_query_settings)
            with patch.object(app_module.QMessageBox, "question",
                              return_value=app_module.QMessageBox.StandardButton.Yes) as confirm, \
                 patch.object(self.window.active_tab(), "start_sql_task") as start, \
                 patch.object(self.window.active_tab(), "capture_query_to_disk") as capture:
                self.window.execute_query()
                start.assert_not_called()
                capture.assert_not_called()
                self.window.authorize_protected_script()
                self.window.execute_query()
            confirm.assert_not_called()
            start.assert_called_once()
            request = start.call_args.args[0]
            self.assertEqual(request["query"], script)
            self.assertEqual(request["operation"], "preview")
            self.assertEqual(request["preview_rows"], 1000)
            self.assertEqual(request["ram_percent"], 90)
            self.assertEqual(self.window._saved_query_settings, previous)
            self.assertIsNone(self.window._disk_path)

    def test_authorized_protected_fallback_launches_worker_and_restores_run(self):
        from config_manager import ConfigManager
        with tempfile.TemporaryDirectory() as folder:
            self.window.config = ConfigManager(str(Path(folder) / "config.json"))
            self.window.query_editor.setPlainText("SELECT 1; SELECT 2;")
            self.window.disk_rows_spin.setValue(2_000_000)
            self.window.save_settings()
            self.window.execute_query()
            self.assertIsNone(self.window.query_process)
            self.window.authorize_protected_script()
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertEqual(self.window.results_model.rowCount(), 2)
        self.assertTrue(self.window.execute_btn.isEnabled())
        self.assertIsNone(self.window._disk_path)
        self.assertIn("sin captura ni historial", self.window.messages_log.toPlainText())

    def test_protected_authorization_persists_and_changes_require_info_again(self):
        from config_manager import ConfigManager
        with tempfile.TemporaryDirectory() as folder:
            config_path = str(Path(folder) / "config.json")
            self.window.config = ConfigManager(config_path)
            self.window.current_file = str(Path(folder) / "A/test.sql")
            self.window.query_editor.setPlainText("SELECT 1; EXEC dbo.Report;")
            self.window.limit_rows_check.setChecked(False)
            self.window.save_settings()
            with patch.object(app_module.QMessageBox, "question",
                              return_value=app_module.QMessageBox.StandardButton.Yes) as confirm, \
                 patch.object(self.window.active_tab(), "start_sql_task") as start:
                self.window.authorize_protected_script()
                self.window.execute_query()
                self.window.execute_query()
                confirm.assert_not_called()
                self.assertEqual(start.call_count, 2)
                self.assertTrue(self.window.protected_warning_action.isVisible())
                self.window.config = ConfigManager(config_path)
                self.window.execute_query()
                confirm.assert_not_called()
                self.assertEqual(start.call_count, 3)
                self.window.query_editor.setPlainText("SELECT 2; EXEC dbo.Report;")
                self.assertFalse(self.window.protected_warning_action.isVisible())
                self.window.execute_query()
                confirm.assert_not_called()
                self.assertEqual(start.call_count, 3)
                self.assertIn("Run detenido", self.window.messages_log.toPlainText())
                self.window.current_file = str(Path(folder) / "B/test.sql")
                self.window.execute_query()
                self.assertEqual(start.call_count, 3)
            saved = Path(config_path).read_text()
            self.assertNotIn("EXEC dbo.Report", saved)
            self.assertNotIn("A/test.sql", saved)

    def test_warning_icon_authorizes_without_dialog_or_running_sql(self):
        from config_manager import ConfigManager
        with tempfile.TemporaryDirectory() as folder:
            self.window.config = ConfigManager(str(Path(folder) / "config.json"))
            self.window.query_editor.setPlainText("SELECT 1; SELECT 2;")
            self.window.limit_rows_check.setChecked(False)
            self.window.save_settings()
            with patch.object(app_module.QMessageBox, "question",
                              return_value=app_module.QMessageBox.StandardButton.Yes) as confirm, \
                 patch.object(self.window.active_tab(), "start_sql_task") as start:
                self.window.execute_query()
                self.assertEqual(start.call_count, 0)
                self.window.protected_warning_button.click()
                confirm.assert_not_called()
                self.assertEqual(start.call_count, 0)
                self.window.execute_query()
                self.assertEqual(start.call_count, 1)

    def test_failed_authorization_save_rolls_back_and_next_run_halts(self):
        from config_manager import ConfigManager
        with tempfile.TemporaryDirectory() as folder:
            config = ConfigManager(str(Path(folder) / "config.json"))
            self.window.config = config
            self.window.query_editor.setPlainText("SELECT 1; SELECT 2;")
            self.window.limit_rows_check.setChecked(False)
            self.window.save_settings()
            with patch.object(config, "save", return_value=False), \
                 patch.object(app_module.QMessageBox, "question",
                              return_value=app_module.QMessageBox.StandardButton.Yes) as confirm, \
                 patch.object(self.window.active_tab(), "start_sql_task") as start:
                self.window.authorize_protected_script()
                self.window.execute_query()
                self.window.execute_query()
                confirm.assert_not_called()
                start.assert_not_called()
            self.assertEqual(config.get("settings.protected_scripts", {}), {})
            self.assertIn("No se pudo guardar la autorización", self.window.messages_log.toPlainText())

    def test_ui_remains_responsive_and_cancel_releases_process(self):
        self.start_sleeping_query()
        ticks = []
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start(10)
        self.wait_until(lambda: len(ticks) >= 5)
        timer.stop()
        process = self.window.query_process
        self.window.execute_query()
        self.assertIs(self.window.query_process, process)
        self.window.cancel_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertIn("cancelada", self.window.results_notice.text())
        self.assertTrue(self.window.execute_btn.isEnabled())
        self.assertEqual(self.window.audit.log_query_execution.call_args.kwargs["status"],
                         "cancelled")

    def test_timeout_and_close_cleanup(self):
        self.start_sleeping_query()
        self.window.query_timer.start(50)
        self.wait_until(lambda: self.window.query_process is None)
        self.assertIn("timeout", self.window.results_notice.text())
        self.start_sleeping_query()
        self.window.close()
        self.wait_until(lambda: self.window.query_process is None)

    def test_partial_result_warning_and_model(self):
        payload = {"columns": ["id"], "rows": [["1"]], "truncated": True,
                   "reason": "limite de memoria", "shortened_cells": 1, "affected_rows": 0}
        payload = {"result_sets": [payload], "messages": [], "affected_rows": 0, "stopped": ""}
        code = f"print({json.dumps(json.dumps(payload))})"
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", code])):
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertIn("RESULTADO RECORTADO", self.window.results_notice.text())
        self.assertEqual(self.window.results_model.rowCount(), 1)
        self.assertEqual(self.window.audit.log_query_execution.call_args.kwargs["status"],
                         "partial")

    def test_batch_errors_remain_visible_with_or_without_results(self):
        for has_results in (True, False):
            preview = {"columns": ["id"], "rows": [["1"]], "truncated": False,
                       "reason": "", "shortened_cells": 0, "total_rows": 1}
            payload = {"result_sets": [preview] if has_results else [],
                       "messages": ["ERROR bloque 2 (líneas 4-5): syntax error"],
                       "affected_rows": 0, "error_count": 1,
                       "stopped": "Se presentaron inconvenientes. Consulte Messages."}
            code = f"print({json.dumps(json.dumps(payload))})"
            with patch.object(QProcess, "setArguments",
                              lambda obj, args: original(obj, ["-c", code])):
                self.window.execute_query()
                self.wait_until(lambda: self.window.query_process is None)
            self.assertIn("ERROR bloque 2", self.window.results_text.toPlainText())
            self.assertIn("inconvenientes", self.window.results_notice.text())
            self.assertEqual(self.window.audit.log_query_execution.call_args.kwargs["status"],
                             "partial" if has_results else "error")
            if has_results:
                self.assertEqual(self.window.results_model.rowCount(), 1)

    def test_worker_failure_invalid_json_and_memory_exit(self):
        cases = [
            ("import sys; print('{\"error\":\"ODBC failed\"}'); sys.exit(1)", "ODBC failed"),
            ("print('invalid json')", "Expecting value"),
            ("import sys; sys.exit(3)", "256 MiB"),
        ]
        for code, message in cases:
            with patch.object(QProcess, "setArguments",
                              lambda obj, args: original(obj, ["-c", code])):
                self.window.execute_query()
            self.wait_until(lambda: self.window.query_process is None)
            self.assertIn(message, self.window.results_notice.text())
            self.assertEqual(self.window.results_model.rowCount(), 0)
            self.assertTrue(self.window.execute_btn.isEnabled())
            self.assertEqual(self.window.audit.log_query_execution.call_args.kwargs["status"],
                             "error")

    def test_process_cannot_start(self):
        original_program = QProcess.setProgram
        with patch.object(QProcess, "setProgram", lambda obj, program:
                          original_program(obj, "/nonexistent/cloudsqlops-test-python")):
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertTrue(self.window.execute_btn.isEnabled())
        self.assertEqual(self.window.audit.log_query_execution.call_args.kwargs["status"], "error")

    def test_oversized_process_output_is_stopped(self):
        code = f"import sys; sys.stdout.write('x' * {app_module.MAX_OUTPUT_BYTES + 1024})"
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", code])):
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertIn("demasiado grande", self.window.results_notice.text())
        self.assertFalse(self.window._query_output)
        self.assertEqual(self.window.results_model.rowCount(), 0)

    def test_copy_and_export_only_current_preview(self):
        payload = [["1", "test,value"]]
        self.window.results_model.replace(["id", "text"], payload)
        self.window.copy_results()
        self.assertIn("test,value", QApplication.clipboard().text())
        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "preview.csv")
            with patch.object(self.window.active_tab(), "export_save_path",
                              return_value=(filename, "CSV")):
                self.window.export_results()
            self.wait_until(lambda: self.window.export_process is None)
            self.assertEqual(Path(filename).read_text(), 'id,text\n1,"test,value"\n')

    def preview_payload(self):
        return {"result_sets": [
            {"columns": ["id"], "rows": [["1"]], "truncated": True,
             "reason": "limite de filas", "shortened_cells": 0, "total_rows": None},
            {"columns": ["name"], "rows": [["second"], ["third"]], "truncated": False,
             "reason": "", "shortened_cells": 0, "total_rows": 2},
        ], "messages": ["PRINT hello"], "affected_rows": 7, "stopped": ""}

    def load_two_results(self):
        payload = self.preview_payload()
        code = f"print({json.dumps(json.dumps(payload))})"
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", code])):
            self.window.execute_query()
        self.wait_until(lambda: self.window.query_process is None)

    def test_footer_shows_execution_time_and_texts_are_selectable(self):
        self.assertEqual(app_module.CloudSqlOpsApp.format_duration(3723.456), "01:02:03.456")
        self.window._last_duration = 1.5
        self.load_two_results()
        self.window._last_duration = 1.5
        self.window.activate_result(0)
        self.assertIn("Tiempo: 00:00:01.500", self.window.results_notice.text())
        flag = app_module.Qt.TextInteractionFlag.TextSelectableByMouse
        for name in ("policy_label", "results_notice", "execution_metadata", "settings_status"):
            self.assertTrue(getattr(self.window, name).textInteractionFlags() & flag, name)

    def test_connection_label_click_shows_copyable_details(self):
        self.window.current_connection["password"] = "secret"
        self.window.connection_info_label.clicked.emit()
        dialog = self.window.connection_details_dialog
        self.addCleanup(dialog.close)
        fields = {field.objectName(): field.text()
                  for field in dialog.findChildren(app_module.QLineEdit)}
        self.assertEqual(fields["connection_field_Servidor"], "localhost")
        self.assertEqual(fields["connection_field_Base de datos"], "test")
        self.assertNotIn("secret", fields.values())
        buttons = {button.text(): button for button in dialog.findChildren(app_module.QPushButton)}
        buttons["Copiar todo"].click()
        copied = QApplication.clipboard().text()
        self.assertIn("Servidor: localhost", copied)
        self.assertIn("Base de datos: test", copied)
        self.assertNotIn("secret", copied)

    def test_connection_details_without_connection(self):
        self.window.current_connection = None
        with patch.object(app_module.QMessageBox, "information") as info:
            self.window.show_connection_details()
        info.assert_called_once()

    def test_multiple_grids_messages_and_totals(self):
        self.load_two_results()
        self.assertEqual(self.window.result_grids.count(), 2)
        self.assertIn("Total: desconocido", self.window.results_notice.text())
        self.assertIn("PRINT hello", self.window.results_text.toPlainText())
        self.window.result_grids.setCurrentIndex(1)
        self.assertEqual(self.window.results_model.rows, [["second"], ["third"]])
        self.assertIn("Total: 2", self.window.results_notice.text())
        self.assertIn("#0078d4", self.window.results_table.styleSheet())
        self.window.clear_results()
        self.assertEqual(self.window.result_grids.count(), 1)
        self.assertFalse(self.window._result_sets)

    def test_explicit_count_keeps_grids_and_targets_selected_result(self):
        self.load_two_results()
        self.window.result_grids.setCurrentIndex(0)
        self.window.query_editor.setPlainText("DELETE FROM table_to_never_run")
        count_sql = "SELECT COUNT_BIG(*) FROM dbo.Items"
        with patch.object(app_module.QInputDialog, "getMultiLineText",
                          return_value=(count_sql, True)), \
                patch.object(QProcess, "setArguments", lambda obj, args:
                             original(obj, ["-c", "print('{\"total_rows\": 12345678}')"])):
            self.window.count_results()
        self.window.result_grids.setCurrentIndex(1)
        self.wait_until(lambda: self.window.query_process is None)
        self.assertEqual(self.window._result_sets[0]["total_rows"], 12345678)
        self.assertEqual(self.window._result_sets[1]["total_rows"], 2)
        self.assertEqual(self.window.results_model.rows, [["1"]])
        self.assertIn("12345678", self.window.results_notice.text())
        self.assertEqual(self.window.audit.log_query_execution.call_args.kwargs["query"], count_sql)

    def test_run_passes_transition_limit_to_worker(self):
        self.window._saved_query_settings["max_transitions"] = 500
        with patch.object(self.window.active_tab(), "start_sql_task") as start:
            self.window.execute_query()
        self.assertEqual(start.call_args.args[0]["max_transitions"], 500)

    def test_invalid_count_does_not_start_process(self):
        self.load_two_results()
        with patch.object(app_module.QInputDialog, "getMultiLineText",
                          return_value=("DELETE FROM t", True)):
            self.window.count_results()
        self.assertIsNone(self.window.query_process)
        self.assertEqual(self.window.result_grids.count(), 2)

    def test_counter_updates_and_stops_on_cancel(self):
        self.start_sleeping_query()
        self.window._query_started -= 3661
        self.window.update_elapsed_time()
        self.assertEqual(self.window.elapsed_label.text(), "01:01:01")
        self.assertTrue(self.window.elapsed_timer.isActive())
        self.window.cancel_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertFalse(self.window.elapsed_timer.isActive())

    def test_lazy_tree_loads_objects_and_columns(self):
        tree = self.window.database_tree
        tree.load_database_objects(self.window.current_connection)
        self.assertEqual(tree.topLevelItemCount(), 4)
        category = tree.topLevelItem(0)
        self.assertEqual(category.childCount(), 0)
        category.setExpanded(True)
        self.wait_until(lambda: tree.process is None)
        self.assertEqual(category.child(0).text(0), "dbo.Demo")
        object_item = category.child(0)
        object_item.setExpanded(True)
        self.wait_until(lambda: tree.process is None)
        self.assertIn("ID (int", object_item.child(0).text(0))
        self.assertFalse(self.window.metadata_label.isVisible())

    def test_metadata_switch_ignores_stale_results(self):
        tree = self.window.database_tree
        tree.load_database_objects(self.window.current_connection)
        with patch.object(QProcess, "setArguments", lambda obj, args:
                          original(obj, ["-c", "import time; time.sleep(30)"])):
            tree.topLevelItem(0).setExpanded(True)
        self.wait_until(lambda: tree.process.state() == QProcess.ProcessState.Running)
        tree.load_database_objects(dict(self.window.current_connection, database="other"))
        tree.topLevelItem(1).setExpanded(True)
        self.wait_until(lambda: tree.process is None and not tree.pending)
        self.assertEqual(tree.topLevelItem(0).childCount(), 0)
        self.assertEqual(tree.topLevelItem(1).child(0).text(0), "dbo.Demo")

    def test_export_csv_and_json_include_all_preview_sets(self):
        self.load_two_results()
        with tempfile.TemporaryDirectory() as folder:
            for extension in ("csv", "json"):
                filename = str(Path(folder) / f"preview.{extension}")
                with patch.object(self.window.active_tab(), "export_save_path",
                                  return_value=(filename, extension)):
                    self.window.export_results()
                self.wait_until(lambda: self.window.export_process is None)
                content = Path(filename).read_text()
                if extension == "json":
                    self.assertEqual(len(json.loads(content)["result_sets"]), 2)
                else:
                    self.assertIn("Result 1", content)
                    self.assertIn("Result 2", content)
                    self.assertIn("third", content)

    def test_log_is_a_tab_not_a_bottom_panel(self):
        self.assertEqual(self.window.result_tabs.tabText(2), "Log")
        self.assertIs(self.window.result_tabs.widget(2), self.window.messages_log)
        self.window.log_message("activity only")
        self.assertIn("activity only", self.window.messages_log.toPlainText())
        self.assertNotIn("activity only", self.window.results_text.toPlainText())

    def test_format_runs_outside_ui_preserves_literals_and_undo(self):
        sql = "select 'select lower', [MixedName] from dbo.t where id=1; select 2;"
        self.window.query_editor.setPlainText(sql)
        self.window.format_query()
        self.wait_until(lambda: self.window.editor_process is None)
        formatted = self.window.query_editor.toPlainText()
        self.assertIn("SELECT 'select lower'", formatted)
        self.assertIn("[MixedName]", formatted)
        self.assertIn("\n", formatted)
        self.assertIn("SELECT 2", formatted)
        self.window.query_editor.undo()
        self.assertEqual(self.window.query_editor.toPlainText(), sql)

    def test_stale_format_never_overwrites_new_edits(self):
        self.window.format_query()
        self.window.query_editor.insertPlainText(" -- newer")
        edited = self.window.query_editor.toPlainText()
        self.wait_until(lambda: self.window.editor_process is None)
        self.assertEqual(self.window.query_editor.toPlainText(), edited)
        self.assertIn("descarto", self.window.messages_log.toPlainText())

    def test_formatter_timeout_and_ui_heartbeat(self):
        ticks = []
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start(10)
        with patch.object(QProcess, "setArguments", lambda obj, args:
                          original(obj, ["-c", "import time; time.sleep(30)"])):
            self.window.start_document_worker(
                "editor_process", "editor_worker.py", {"query": "SELECT 1"},
                lambda result: self.fail("Timeout cannot report success"), 150)
        self.wait_until(lambda: self.window.editor_process is None)
        timer.stop()
        self.assertGreaterEqual(len(ticks), 5)
        self.assertIn("Timeout", self.window.messages_log.toPlainText())

    def test_export_xlsx_has_sheets_and_literal_cells(self):
        from openpyxl import load_workbook
        self.load_two_results()
        self.window._result_sets[0]["rows"][0][0] = "=1+1"
        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "preview.xlsx")
            with patch.object(self.window.active_tab(), "export_save_path",
                              return_value=(filename, "XLSX (*.xlsx)")):
                self.window.export_results("xlsx")
            self.window.clear_results()
            self.wait_until(lambda: self.window.export_process is None)
            workbook = load_workbook(filename)
            self.assertEqual(workbook.sheetnames, ["Result 1", "Result 2"])
            self.assertEqual(workbook["Result 1"]["A2"].value, "=1+1")
            self.assertEqual(workbook["Result 1"]["A2"].data_type, "s")
            workbook.close()
            self.assertEqual(list(Path(folder).iterdir()), [Path(filename)])

    def test_export_timeout_cleans_temporary_file_and_keeps_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "preview.xlsx"
            filename.write_text("previous content")
            temporary = Path(folder) / "incomplete.xlsx"
            temporary.touch()
            with patch.object(QProcess, "setArguments", lambda obj, args:
                              original(obj, ["-c", "import time; time.sleep(30)"])):
                self.window.start_document_worker(
                    "export_process", "result_export.py",
                    {"temporary": str(temporary)},
                    lambda result: self.fail("Timeout cannot succeed"), 50)
            self.wait_until(lambda: self.window.export_process is None)
            self.assertFalse(temporary.exists())
            self.assertEqual(filename.read_text(), "previous content")

    def test_autoindent_and_incremental_highlighting_performance(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QTextCursor
        from PyQt6.QtTest import QTest
        editor = self.window.query_editor
        editor.setPlainText("    SELECT 1")
        editor.moveCursor(QTextCursor.MoveOperation.End)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(editor.toPlainText(), "    SELECT 1\n    ")
        editor.undo()
        self.assertEqual(editor.toPlainText(), "    SELECT 1")
        editor.setPlainText("SELECT 1;\n" * 5000)
        self.qt_app.processEvents()
        editor.moveCursor(QTextCursor.MoveOperation.End)
        started = time.monotonic()
        for _ in range(100):
            editor.insertPlainText("a")
            self.qt_app.processEvents()
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.0, f"100 incremental edits took {elapsed:.3f}s")
        print(f"\nSQL editor: 100 edits / 5000 lines = {elapsed:.3f}s")

    def test_highlight_multiline_nested_comments_strings_and_unicode(self):
        editor = self.window.query_editor
        sql = "/* outer /* nested\n*/ still comment\n*/ SELECT '😀select' -- comment\n[SELECT]"
        editor.setPlainText(sql)
        editor.highlighter.rehighlight()
        block = editor.document().firstBlock()
        self.assertEqual(block.userState(), 11)
        block = block.next()
        self.assertEqual(block.userState(), 10)
        block = block.next()
        colors = [item.format.foreground().color().name() for item in block.layout().formats()]
        self.assertIn("#569cd6", colors)
        self.assertIn("#ce9178", colors)
        self.assertEqual(editor.toPlainText(), sql)

    def test_format_limit_and_very_long_line_leave_sql_intact(self):
        sql = "select " + "x" * 200_001
        self.window.query_editor.setPlainText(sql)
        started = time.monotonic()
        self.window.query_editor.highlighter.rehighlight()
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertFalse(self.window.query_editor.document().firstBlock().layout().formats())
        self.window.format_query()
        self.assertIsNone(self.window.editor_process)
        self.assertEqual(self.window.query_editor.toPlainText(), sql)
        self.assertIn("demasiado grande", self.window.messages_log.toPlainText())

    def test_line_numbers_live_outside_text_and_follow_font_and_scroll(self):
        from PyQt6.QtGui import QFont, QTextCursor
        editor = self.window.query_editor
        self.window.show()
        editor.setPlainText("SELECT 1")
        self.qt_app.processEvents()
        single_width = editor.line_numbers.width()
        sql = "\n".join(f"SELECT {i};" for i in range(150))
        editor.setPlainText(sql)
        self.qt_app.processEvents()
        self.assertGreater(editor.line_numbers.width(), single_width)
        self.assertEqual(editor.viewportMargins().left(), editor.line_number_width())
        editor.setFont(QFont("Monaco", 18))
        self.qt_app.processEvents()
        self.assertGreater(editor.line_numbers.width(), single_width)
        editor.moveCursor(QTextCursor.MoveOperation.End)
        editor.ensureCursorVisible()
        self.qt_app.processEvents()
        self.assertGreater(editor.firstVisibleBlock().blockNumber(), 0)
        self.assertFalse(editor.line_numbers.grab().isNull())
        self.assertEqual(editor.toPlainText(), sql)

    def test_editor_find_literal_case_insensitive_wrap_backwards_and_miss(self):
        from PyQt6.QtGui import QTextCursor
        editor = self.window.query_editor
        sql = "SELECT '😀';\nselect id FROM dbo.t;\nSELECT [literal.*];"
        editor.setPlainText(sql)
        editor.moveCursor(QTextCursor.MoveOperation.Start)
        self.assertTrue(editor.find_text("select"))
        self.assertEqual(editor.textCursor().selectedText(), "SELECT")
        self.assertTrue(editor.find_text("select"))
        self.assertEqual(editor.textCursor().blockNumber(), 1)
        self.assertTrue(editor.find_text("select", True))
        self.assertEqual(editor.textCursor().blockNumber(), 0)
        self.assertTrue(editor.find_text("select", True))
        self.assertEqual(editor.textCursor().blockNumber(), 2)
        self.assertTrue(editor.find_text("literal.*"))
        position = editor.textCursor().position()
        self.assertFalse(editor.find_text("missing"))
        self.assertEqual(editor.textCursor().position(), position)
        self.assertEqual(editor.toPlainText(), sql)

    def test_editor_search_shortcuts_debounce_and_close(self):
        from PyQt6.QtGui import QKeySequence
        from PyQt6.QtTest import QTest
        from PyQt6.QtCore import Qt
        self.window.show()
        self.window.query_editor.setFocus()
        self.qt_app.processEvents()
        QTest.keySequence(self.window.query_editor, QKeySequence(QKeySequence.StandardKey.Find))
        self.qt_app.processEvents()
        self.assertFalse(self.window.editor_find_panel.isHidden())
        self.window.editor_find_input.setText("select")
        self.assertTrue(self.window.editor_find_timer.isActive())
        self.wait_until(lambda: not self.window.editor_find_timer.isActive())
        self.assertEqual(self.window.query_editor.textCursor().selectedText(), "SELECT")
        QTest.keyClick(self.window.editor_find_input, Qt.Key.Key_Escape)
        self.assertTrue(self.window.editor_find_panel.isHidden())

    def test_typing_with_find_open_does_not_move_cursor(self):
        from PyQt6.QtTest import QTest
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QTextCursor
        self.window.show()
        self.window.query_editor.setPlainText("SELECT 1;\nSELECT 2;\nSELECT 3;\n")
        self.window.open_editor_search()
        self.window.editor_find_input.setText("SELECT 2")
        self.wait_until(lambda: not self.window.editor_find_timer.isActive())
        self.window.query_editor.setFocus()
        cursor = self.window.query_editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.window.query_editor.setTextCursor(cursor)
        end = self.window.query_editor.textCursor().position()
        self.window.query_editor.insertPlainText("-- x")
        self.qt_app.processEvents()
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            self.qt_app.processEvents()
            time.sleep(0.01)
        self.assertEqual(self.window.query_editor.toPlainText(),
                         "SELECT 1;\nSELECT 2;\nSELECT 3;\n-- x")
        self.assertEqual(self.window.query_editor.textCursor().position(), end + 4)
        self.assertEqual(self.window.editor_find_status.text(), "Coincidencia")

    def test_result_search_next_previous_wrap_and_tab_change(self):
        self.load_two_results()
        self.window.result_grids.setCurrentIndex(1)
        self.window.results_find_input.setText("TH")
        self.wait_until(lambda: self.window._result_search is None
                        and not self.window.results_find_timer.isActive())
        self.assertEqual(self.window.results_table.currentIndex().row(), 1)
        self.window.search_results()
        self.wait_until(lambda: self.window._result_search is None)
        self.assertEqual(self.window.results_table.currentIndex().row(), 1)
        self.window.results_find_input.setText("second")
        self.window.search_results(True)
        self.wait_until(lambda: self.window._result_search is None)
        self.assertEqual(self.window.results_table.currentIndex().row(), 0)
        self.window.result_grids.setCurrentIndex(0)
        self.wait_until(lambda: not self.window.results_find_timer.isActive()
                        and self.window._result_search is None)
        self.assertEqual(self.window.results_find_status.text(), "Sin coincidencias")
        self.window.result_tabs.setCurrentIndex(1)
        self.assertFalse(self.window.results_find_input.isEnabled())
        self.assertTrue(self.window.result_view_actions.actions()[1].isChecked())
        self.window.result_view_actions.actions()[2].trigger()
        self.assertEqual(self.window.result_tabs.currentIndex(), 2)

    def test_result_search_yields_and_clear_cancels_pending_scan(self):
        rows = [["x" * 100] * 50 for _ in range(1000)]
        self.window.results_model.replace([f"c{i}" for i in range(50)], rows)
        self.window.results_find_input.setText("not present")
        self.window.search_results(reset=True)
        self.window.scan_result_search()
        self.assertIsNotNone(self.window._result_search)
        self.assertGreaterEqual(self.window._result_search["remaining"], 49750)
        self.assertTrue(self.window.results_scan_timer.isActive())
        ticks = []
        QTimer.singleShot(0, lambda: ticks.append(1))
        self.wait_until(lambda: bool(ticks))
        self.window.clear_results()
        self.assertIsNone(self.window._result_search)
        self.assertFalse(self.window.results_scan_timer.isActive())
        self.wait_until(lambda: not self.window.results_find_timer.isActive())
        self.assertEqual(self.window.results_find_status.text(), "Sin coincidencias")

    def test_compact_bars_keep_features_and_hide_single_result_tabs(self):
        self.assertTrue(self.window.result_tabs.tabBar().isHidden())
        self.assertTrue(self.window.result_grids.tabBar().isHidden())
        self.load_two_results()
        self.assertFalse(self.window.result_grids.tabBar().isHidden())
        self.window.clear_results()
        self.assertTrue(self.window.result_grids.tabBar().isHidden())
        from PyQt6.QtWidgets import QToolButton
        download = next(button for button in self.window.results_toolbar.findChildren(QToolButton)
                        if button.text() == "Download")
        with patch.object(self.window.active_tab(), "export_results") as export:
            for kind, action in zip(("csv", "json", "xlsx"), download.menu().actions()):
                action.trigger()
                export.assert_called_with(kind)

    def test_search_full_preview_no_match_is_bounded_and_preserves_data(self):
        rows = [["x" * 150] * 50 for _ in range(1000)]
        model = self.window.results_model
        model.replace([f"c{i}" for i in range(50)], rows)
        self.window.results_find_input.setText("not present")
        self.window.search_results(reset=True)
        started = time.monotonic()
        ticks = []
        QTimer.singleShot(0, lambda: ticks.append(1))
        self.wait_until(lambda: self.window._result_search is None)
        elapsed = time.monotonic() - started
        self.assertTrue(ticks)
        self.assertEqual(self.window.results_find_status.text(), "Sin coincidencias")
        self.assertIs(self.window.results_model, model)
        self.assertIs(model.rows, rows)
        self.assertEqual(model.rowCount(), 1000)
        self.assertLess(elapsed, 2.0)
        print(f"\nSearch: 50,000 loaded cells, no match in {elapsed:.3f}s; event loop responsive")

    def test_timeout_keeps_progress_rows_and_logs_timeout_only_once(self):
        event = json.dumps({"progress": self.preview_payload()})
        code = f"import time; print({event!r}, flush=True); time.sleep(30)"
        with patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", code])):
            self.window.execute_query()
        self.wait_until(lambda: bool(self.window._result_sets))
        self.assertIsNotNone(self.window.query_process)
        self.window.on_query_timeout()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertEqual(len(self.window._result_sets), 2)
        self.assertEqual(self.window._result_sets[0]["rows"], [["1"]])
        self.assertIn("timeout", self.window.results_notice.text())
        self.assertIn("Se conservan", self.window.results_notice.text())
        self.assertEqual(self.window.messages_log.toPlainText().count("detenida por timeout"), 1)
        self.assertEqual(self.window.audit.log_query_execution.call_args.kwargs["status"], "timeout")

    def test_catalog_analysis_goes_to_messages_without_clearing_grids(self):
        self.load_two_results()
        self.window.analyze_current_query()
        self.wait_until(lambda: self.window.query_process is None)
        self.assertIn("SIMULACION", self.window.results_text.toPlainText())
        self.assertEqual(self.window.result_tabs.currentIndex(), 1)
        self.assertEqual(self.window.result_grids.count(), 2)

    def test_progress_protocol_accepts_split_and_combined_bounded_records(self):
        payload = self.preview_payload()
        progress = json.dumps({"progress": payload}) + "\n"
        final = json.dumps(payload) + "\n"
        wire = (progress * 4 + final).encode()
        code = (f"import os,time; os.write(1,{wire[:40]!r}); time.sleep(.05);"
                f"os.write(1,{wire[40:]!r})")
        with patch.object(app_module, "MAX_OUTPUT_BYTES", len(progress.encode()) + 32), \
             patch.object(QProcess, "setArguments",
                          lambda obj, args: original(obj, ["-c", code])):
            self.window.execute_query()
            self.wait_until(lambda: self.window.query_process is None)
        self.assertEqual(self.window.result_grids.count(), 2)
        self.assertEqual(self.window.audit.log_query_execution.call_args.kwargs["status"], "partial")
        self.assertNotIn("demasiado grande", self.window.messages_log.toPlainText())

    def test_disk_timeout_persists_partial_status_and_committed_rows(self):
        from disk_results import capture_to_disk, read_page
        from test_large_query_preview import GeneratedCursor
        cursor = GeneratedCursor(1000)
        fetch = cursor.fetchone
        def interrupted():
            if cursor.current == 101:
                raise RuntimeError("blocked")
            return fetch()
        cursor.fetchone = interrupted
        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "preview.cloudsql")
            with self.assertRaises(RuntimeError):
                capture_to_disk(cursor, filename, 16 * 1024**2, 1000, lambda event: None)
            self.window._disk_path = filename
            self.window._disk_rows = 100
            with patch.object(QProcess, "setArguments",
                              lambda obj, args: original(obj, ["-c", "import time; time.sleep(30)"])):
                self.window.start_sql_task(dict(self.window.current_connection, query="SELECT 1",
                                                operation="disk", timeout=30))
            self.wait_until(lambda: self.window.query_process.state() == QProcess.ProcessState.Running)
            self.window.on_query_timeout()
            self.wait_until(lambda: self.window.query_process is None and self.window.page_process is None)
            page = read_page(filename)
            self.assertEqual(page["disk"]["state"], "partial")
            self.assertEqual(page["disk"]["rows"], 100)
            self.assertIn("timeout", page["disk"]["reason"])

    def test_disk_local_capture_shows_page_and_survives_clear_and_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "preview.cloudsql")
            with patch.object(app_module.QFileDialog, "getSaveFileName",
                              return_value=(filename, "SQLPlanLab (*.cloudsql)")):
                self.window.capture_query_to_disk()
            self.wait_until(lambda: self.window.query_process is None
                            and self.window.page_process is None and bool(self.window._result_sets))
            self.window.refresh_disk_page()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rows, [["1", "Demo"], ["2", "Demo 2"]])
            self.assertIn("complete", self.window.results_notice.text())
            self.assertEqual(Path(filename).stat().st_mode & 0o777, 0o600)
            self.window.clear_results()
            self.assertTrue(Path(filename).is_file())
            with patch.object(app_module.QFileDialog, "getOpenFileName",
                              return_value=(filename, "")):
                self.window.open_disk_capture()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rowCount(), 2)
            self.assertFalse(self.window.count_btn.isEnabled())

    def test_disk_pages_next_previous_and_clear_stale_page_reply(self):
        from disk_results import capture_to_disk
        from test_large_query_preview import GeneratedCursor
        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "preview.cloudsql")
            capture_to_disk(GeneratedCursor(1200), filename, 16 * 1024**2, 10000, lambda event: None)
            self.window._disk_path = filename
            self.window.refresh_disk_page()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertTrue(self.window.disk_next.isEnabled())
            moved = Path(filename).with_suffix(".moved")
            Path(filename).rename(moved)
            self.window.next_disk_page()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window._disk_history, [])
            self.assertEqual(self.window.results_model.rows[0][0], "1")
            moved.rename(filename)
            self.window.next_disk_page()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rows[0][0], "501")
            self.window.disk_refresh.trigger()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rows[0][0], "501")
            self.window.previous_disk_page()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rows[0][0], "1")
            self.window.next_disk_page()
            self.window.clear_results()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertIsNone(self.window._disk_path)
            self.assertEqual(self.window.results_model.rowCount(), 0)

    def test_direct_page_entry_and_change_rows_per_page(self):
        from disk_results import capture_to_disk
        from test_large_query_preview import GeneratedCursor
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture.cloudsql")
            capture_to_disk(GeneratedCursor(2400), path, 0, 0, lambda event: None)
            self.window._disk_path = path
            self.window.refresh_disk_page()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.disk_page_spin.maximum(), 5)
            self.window.disk_page_spin.setValue(4)
            self.window.disk_page_spin.editingFinished.emit()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rows[0][0], "1501")
            self.assertEqual(self.window.disk_page_spin.value(), 4)
            self.window.previous_disk_page()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rows[0][0], "1001")
            self.window.disk_page_size.setValue(200)
            self.window.disk_page_size.editingFinished.emit()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rowCount(), 200)
            self.assertEqual(self.window.disk_page_spin.maximum(), 12)
            self.assertEqual(self.window.disk_page_spin.value(), 1)
            self.window.disk_page_spin.setValue(12)
            self.window.go_to_disk_page()
            self.wait_until(lambda: self.window.page_process is None)
            self.assertEqual(self.window.results_model.rows[0][0], "2201")
            self.assertFalse(self.window.disk_next.isEnabled())

    def test_large_xlsx_export_keeps_event_loop_responsive(self):
        ticks = []
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start(10)
        self.window._result_sets = [{
            "columns": [f"col{i}" for i in range(50)],
            "rows": [["x" * 150] * 50 for _ in range(1000)],
            "truncated": True,
        }]
        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "preview.xlsx")
            with patch.object(self.window.active_tab(), "export_save_path",
                              return_value=(filename, "XLSX (*.xlsx)")):
                started = time.monotonic()
                self.window.export_results("xlsx")
                launch_elapsed = time.monotonic() - started
            self.assertLess(launch_elapsed, 0.5)
            self.wait_until(lambda: self.window.export_process is None, seconds=10)
            timer.stop()
            self.assertGreaterEqual(len(ticks), 5)
            self.assertTrue(Path(filename).is_file())
            self.assertIn("Vista previa exportada", self.window.messages_log.toPlainText())
            print(f"\nXLSX: 50,000 cells, launch {launch_elapsed:.3f}s; UI ticks {len(ticks)}")


original = QProcess.setArguments

if __name__ == "__main__":
    unittest.main()
