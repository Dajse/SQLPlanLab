import importlib
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"HOME": home}):
    app_module = importlib.import_module("app")

from PyQt6.QtWidgets import QApplication, QTreeWidgetItem  # noqa: E402


def item_texts(window):
    return [window.app_messages_list.item(i).text()
            for i in range(window.app_messages_list.count())]


class AppMessageColorTests(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(app_module.CloudSqlOpsApp.app_message_color("❌ boom").name(),
                         "#c62828")
        self.assertEqual(app_module.CloudSqlOpsApp.app_message_color("⚠️ cuidado").name(),
                         "#b26a00")
        self.assertEqual(app_module.CloudSqlOpsApp.app_message_color("✅ listo").name(),
                         "#2e7d32")
        self.assertEqual(app_module.CloudSqlOpsApp.app_message_color("🛡️ aviso").name(),
                         "#1565c0")
        self.assertIsNone(app_module.CloudSqlOpsApp.app_message_color("texto plano"))
        self.assertIsNone(app_module.CloudSqlOpsApp.app_message_color(""))
        self.assertIsNone(app_module.CloudSqlOpsApp.app_message_color(None))


class AppMessagesPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])
        cls.patches = [
            patch.object(app_module.CloudSqlOpsApp, "show_connection_dialog"),
            patch.object(app_module.ProjectTreeWidget, "load_projects"),
            patch.object(app_module, "ConfigManager"),
            patch.object(app_module, "CacheManager"),
            patch.object(app_module, "AuditLogger"),
        ]
        for replacement in cls.patches:
            replacement.start()
            cls.addClassCleanup(replacement.stop)
        app_module.ConfigManager.return_value.get.return_value = {}
        cls.config_home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.config_home.cleanup)
        app_module.ConfigManager.return_value.config_file = os.path.join(
            cls.config_home.name, "config.json")
        cls.window = app_module.CloudSqlOpsApp()
        cls.window.current_connection = {
            "alias": "LOCAL-Dev", "host": "localhost", "database": "test", "env": "Dev"
        }
        cls.addClassCleanup(cls.window.close)

    def setUp(self):
        self.window.app_messages_list.clear()

    def test_log_message_feeds_panel_in_order(self):
        self.window.log_message("primero")
        self.window.log_message("✅ segundo")
        self.window.log_message("❌ tercero")
        texts = item_texts(self.window)
        self.assertEqual(len(texts), 3)
        for text, body in zip(texts, ("primero", "✅ segundo", "❌ tercero")):
            self.assertRegex(text, r"^\[\d{2}:\d{2}:\d{2}\] ")
            self.assertTrue(text.endswith(body))
        error_item = self.window.app_messages_list.item(2)
        self.assertEqual(error_item.foreground().color().name(), "#c62828")
        self.assertEqual(error_item.toolTip(), "❌ tercero")

    def test_cap_and_clear(self):
        for index in range(app_module.MAX_APP_MESSAGES + 5):
            self.window.append_app_message(f"m{index}")
        self.assertEqual(self.window.app_messages_list.count(),
                         app_module.MAX_APP_MESSAGES)
        self.assertTrue(item_texts(self.window)[0].endswith("m5"))
        self.window.clear_app_messages()
        self.assertEqual(self.window.app_messages_list.count(), 1)
        self.assertTrue(item_texts(self.window)[0].endswith("Mensajes limpiados"))

    def test_protected_notice_published_as_info(self):
        self.window.query_editor.setPlainText("DELETE FROM t")
        self.window.current_file = None
        self.assertFalse(self.window.confirm_protected_script())
        texts = item_texts(self.window)
        info = [text for text in texts if "🛡️" in text]
        self.assertEqual(len(info), 4)
        self.assertTrue(any("no es compatible con captura a disco" in text for text in info))
        self.assertTrue(any("Run detenido" in text for text in info))
        self.assertTrue(any("icono" in text and "autoriz" in text.lower() for text in info))
        self.assertTrue(any("ATENCIÓN" in text for text in info))
        for row, text in enumerate(texts):
            if "🛡️" in text:
                color = self.window.app_messages_list.item(row).foreground().color().name()
                self.assertEqual(color, "#1565c0")

    def test_remembered_authorization_proceeds_silently(self):
        import hashlib
        self.window.query_editor.setPlainText("DELETE FROM t")
        self.window.current_file = None
        source_key = hashlib.sha256(b"<unsaved>").hexdigest()
        sql_hash = hashlib.sha256("DELETE FROM t".encode("utf-8")).hexdigest()
        app_module.ConfigManager.return_value.get.return_value = {
            source_key: sql_hash}
        self.assertTrue(self.window.confirm_protected_script())
        texts = item_texts(self.window)
        self.assertTrue(any("Autorización recordada" in text for text in texts))

    def test_icon_authorizes_without_dialog(self):
        self.window.query_editor.setPlainText("DELETE FROM t")
        self.window.current_file = None
        self.window.authorize_protected_script()
        save = app_module.ConfigManager.return_value.save_protected_script_confirmation
        self.assertTrue(save.called)
        self.assertEqual(save.call_args[0][2], True)
        self.assertTrue(item_texts(self.window)[-1].endswith(
            "Modo protegido autorizado para este archivo y contenido. Vuelve a pulsar Run."))


class ProjectFileCreationTests(AppMessagesPanelTests):
    def test_button_bool_with_selected_file_creates_inside_project(self):
        import tempfile as tmp_module
        base = tmp_module.mkdtemp()
        real_dir = self.window.projects_tree.projects_dir
        self.window.projects_tree.projects_dir = base
        try:
            project = self.window.projects_tree._insert_project_item(
                "P", os.path.join(base, "P"))
            os.makedirs(os.path.join(base, "P"), exist_ok=True)
            existing = os.path.join(base, "P", "a.sql")
            with open(existing, "w", encoding="utf-8") as handle:
                handle.write("SELECT 1")
            child = self.window.projects_tree._insert_file_item(project, "a.sql", existing)
            self.window.projects_tree.setCurrentItem(child)
            with patch.object(app_module.QInputDialog, "getText",
                               return_value=("nuevo", True)):
                self.window.create_new_sql_file(False)
            created = os.path.join(base, "P", "nuevo.sql")
            self.assertTrue(os.path.isfile(created))
            self.assertTrue(item_texts(self.window)[-1].endswith(
                f"Archivo SQL creado: {os.path.join('P', 'nuevo.sql')}"))
        finally:
            self.window.projects_tree.projects_dir = real_dir
            import shutil as shutil_module
            shutil_module.rmtree(base, ignore_errors=True)


class EditorReplacePanelTests(AppMessagesPanelTests):
    def test_toggle_and_replace_flow(self):
        self.assertTrue(self.window.editor_replace_row.isHidden())
        self.window.toggle_replace_row()
        self.assertFalse(self.window.editor_replace_row.isHidden())
        self.assertEqual(self.window.replace_toggle_btn.text(), "∨")
        self.window.query_editor.setPlainText("a a a")
        self.window.editor_find_input.setText("a")
        self.window.editor_replace_input.setText("b")
        self.window.replace_all_in_editor()
        self.assertEqual(self.window.query_editor.toPlainText(), "b b b")
        self.assertIn("3 reemplazo", self.window.editor_find_status.text())
        self.window.toggle_replace_row()
        self.assertTrue(self.window.editor_replace_row.isHidden())
        self.assertEqual(self.window.replace_toggle_btn.text(), ">")

    def test_replace_current_advances_to_next(self):
        self.window.query_editor.setPlainText("x y x")
        self.window.editor_find_input.setText("x")
        self.window.editor_replace_input.setText("z")
        self.window.find_in_editor()
        self.assertEqual(self.window.query_editor.textCursor().selectedText(), "x")
        self.window.replace_current_in_editor()
        self.assertEqual(self.window.query_editor.toPlainText(), "z y x")
        self.assertEqual(self.window.query_editor.textCursor().selectedText(), "x")


class ExportWiringTests(AppMessagesPanelTests):
    def test_export_full_builds_sql_task(self):
        self.window.query_editor.setPlainText("SELECT 1")
        captured = {}

        def fake_task(context):
            captured.update(context)

        with patch.object(self.window.active_tab(), "export_save_path",
                           return_value=("/tmp/todo_test.csv", "CSV (*.csv)")), \
             patch.object(self.window.active_tab(), "start_sql_task", side_effect=fake_task):
            try:
                self.window.export_full("csv")
            finally:
                if os.path.exists("/tmp/todo_test.csv"):
                    os.remove("/tmp/todo_test.csv")
                temp = captured.get("temporary")
                if temp and os.path.exists(temp):
                    os.remove(temp)
        self.assertEqual(captured["operation"], "full_export")
        self.assertEqual(captured["kind"], "csv")
        self.assertEqual(captured["timeout"], 600)
        self.assertEqual(captured["query"], "SELECT 1")

    def test_export_full_needs_connection(self):
        saved = self.window.current_connection
        self.window.current_connection = None
        try:
            self.window.export_full("csv")
        finally:
            self.window.current_connection = saved
        self.assertTrue(item_texts(self.window)[-1].endswith(
            "No hay conexión activa. Haz clic en 'Conectar' primero."))

    def test_export_bundle_payload(self):
        self.window._result_sets = [
            {"columns": ["a"], "rows": [["1"]], "truncated": False}]
        captured = {}

        def fake_document(attribute, script, request, on_success, timeout_ms):
            captured.update(request)

        with patch.object(self.window.active_tab(), "export_save_path",
                           return_value=("/tmp/b_test.zip", "ZIP (*.zip)")), \
             patch.object(self.window.active_tab(), "start_document_worker", side_effect=fake_document):
            try:
                self.window.export_bundle()
            finally:
                if os.path.exists("/tmp/b_test.zip"):
                    os.remove("/tmp/b_test.zip")
                temp = captured.get("temporary")
                if temp and os.path.exists(temp):
                    os.remove(temp)
        self.assertEqual(captured["mode"], "bundle")
        for key in ("query", "connection", "previews", "plan", "messages", "notice"):
            self.assertIn(key, captured["bundle"])
        self.assertEqual(len(captured["bundle"]["previews"]), 1)


class RevealInFileManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def test_darwin_reveals_with_open_dash_r(self):
        import tempfile as tmp_module
        with tmp_module.NamedTemporaryFile(suffix=".sql", delete=False) as handle:
            path = handle.name
        try:
            with patch.object(app_module.sys, "platform", "darwin"), \
                    patch.object(app_module.QProcess, "startDetached",
                                 return_value=True) as launched:
                self.assertTrue(app_module.reveal_in_file_manager(path))
            launched.assert_called_once_with(
                "open", ["-R", os.path.abspath(path)])
        finally:
            os.remove(path)

    def test_missing_file_never_launches(self):
        with patch.object(app_module.QProcess, "startDetached") as launched, \
                patch.object(app_module.QDesktopServices, "openUrl") as opened:
            self.assertFalse(app_module.reveal_in_file_manager("/no/existe.sql"))
            self.assertFalse(app_module.reveal_in_file_manager(""))
            self.assertFalse(app_module.reveal_in_file_manager(None))
        launched.assert_not_called()
        opened.assert_not_called()

    def test_other_platforms_open_containing_folder(self):
        import tempfile as tmp_module
        with tmp_module.NamedTemporaryFile(suffix=".sql", delete=False) as handle:
            path = handle.name
        try:
            with patch.object(app_module.sys, "platform", "linux"), \
                    patch.object(app_module.QDesktopServices, "openUrl",
                                 return_value=True) as opened:
                self.assertTrue(app_module.reveal_in_file_manager(path))
            opened.assert_called_once()
            self.assertEqual(opened.call_args[0][0].toLocalFile(),
                             os.path.dirname(os.path.abspath(path)))
        finally:
            os.remove(path)


class OpenInFinderSlotTests(AppMessagesPanelTests):
    def test_slot_logs_success_and_failure(self):
        import tempfile as tmp_module
        with tmp_module.NamedTemporaryFile(suffix=".sql", delete=False) as handle:
            path = handle.name
        try:
            item = QTreeWidgetItem()
            item.setData(0, app_module.Qt.ItemDataRole.UserRole, ("file", path))
            with patch.object(app_module.QProcess, "startDetached",
                               return_value=True):
                self.window.open_in_finder(item)
            self.assertTrue(item_texts(self.window)[-1].endswith(f"Mostrado en Finder: {path}"))
            folder = QTreeWidgetItem()
            folder.setData(0, app_module.Qt.ItemDataRole.UserRole, ("project", "/tmp/x"))
            self.window.open_in_finder(folder)
            self.assertTrue(item_texts(self.window)[-1].endswith(
                "No se pudo mostrar en Finder: /tmp/x"))
            self.window.open_in_finder(None)
            self.assertTrue(item_texts(self.window)[-1].endswith(
                "Selecciona un archivo o carpeta para mostrar en Finder."))
            ghost = QTreeWidgetItem()
            ghost.setData(0, app_module.Qt.ItemDataRole.UserRole, ("file", "/no/existe.sql"))
            self.window.open_in_finder(ghost)
            self.assertTrue(item_texts(self.window)[-1].endswith(
                "No se pudo mostrar en Finder: /no/existe.sql"))
            with tmp_module.TemporaryDirectory() as folder_ok:
                real_folder = QTreeWidgetItem()
                real_folder.setData(0, app_module.Qt.ItemDataRole.UserRole,
                                    ("project", folder_ok))
                with patch.object(app_module.QDesktopServices, "openUrl",
                                  return_value=True):
                    self.window.open_in_finder(real_folder)
                self.assertTrue(item_texts(self.window)[-1].endswith(
                    f"Carpeta mostrada en Finder: {folder_ok}"))
        finally:
            os.remove(path)


class ExecutionSummaryTests(AppMessagesPanelTests):
    def _prime_execution(self, operation="preview", row_count=3):
        from datetime import datetime
        tab = self.window.active_tab()
        tab.results_text.clear()
        tab._result_sets = (
            [{"columns": ["a"], "rows": [["1"]] * row_count,
              "truncated": False, "shortened_cells": 0}]
            if operation == "preview" and row_count else [])
        context = {"operation": operation, "alias": "LOCAL-Dev",
                   "host": "localhost", "database": "test", "env": "Dev"}
        tab._query_context = dict(context)
        tab._query_started_wall = datetime(2026, 12, 2, 10, 0, 0, 123000)
        tab._query_ended_wall = datetime(2026, 12, 2, 10, 0, 1, 456000)
        tab._last_duration = 1.333
        return tab, context

    def test_success_summary_shows_status_and_times(self):
        tab, context = self._prime_execution("preview", 3)
        lines = tab.publish_execution_summary("success", context, 3)
        text = tab.results_text.toPlainText()
        self.assertIn("completado(s) correctamente", text)
        self.assertIn("Inicio: 2026-12-02 10:00:00.123", text)
        self.assertIn("Fin: 2026-12-02 10:00:01.456", text)
        self.assertIn("Duración: 00:00:01.333", text)
        self.assertIn("Servidor: LOCAL-Dev (localhost)", text)
        self.assertIn("Base de datos: test", text)
        log = self.window.messages_log.toPlainText()
        self.assertIn("completado(s) correctamente", log)
        self.assertIn("Duración: 00:00:01.333", log)
        self.assertEqual(lines, text.splitlines()[-len(lines):])

    def test_error_summary_shows_failure_and_detail(self):
        tab, context = self._prime_execution("preview", 0)
        tab.publish_execution_summary("error", context, 0, "Login failed for user")
        text = tab.results_text.toPlainText()
        self.assertIn("no se completó", text)
        self.assertIn("Detalle: Login failed for user", text)
        self.assertIn("Inicio:", text)
        self.assertIn("Duración:", text)

    def test_timeout_cancelled_partial_headlines(self):
        for status, headline in (("timeout", "timeout"),
                                 ("cancelled", "cancelado"),
                                 ("partial", "advertencias")):
            tab, context = self._prime_execution("disk", 10)
            tab.publish_execution_summary(status, context, 10, "motivo")
            text = tab.results_text.toPlainText()
            self.assertIn(headline, text)
            self.assertIn("Inicio:", text)
            self.assertIn("Fin:", text)

    def test_missing_times_render_placeholder(self):
        tab, context = self._prime_execution("count", 7)
        tab._query_started_wall = None
        tab._query_ended_wall = None
        tab._last_duration = None
        lines = tab.execution_summary_lines("success", context, 7)
        self.assertIn("Inicio: —", lines)
        self.assertIn("Duración: —", lines)


class FooterNoticeTests(AppMessagesPanelTests):
    def _context(self):
        return {"operation": "preview", "alias": "SRV1", "host": "srv1.db.net",
                "database": "ventas", "env": "DEV", "auth_method": "sql",
                "sql_user": "reporte"}

    def test_footer_orders_status_server_account_and_detail(self):
        tab = self.window.active_tab()
        tab._last_duration = 3.547
        tab.set_results_footer("success", "Resultado 1: 9 filas visibles | Total: 9.", self._context())
        text = tab.results_notice.text()
        lines = text.splitlines()
        self.assertEqual(len(lines), 2)
        head, detail = lines
        self.assertIn("✅", head)
        self.assertIn("SRV1", head)
        self.assertIn("ventas", head)
        self.assertIn("reporte", head)
        self.assertIn("00:00:03.547", head)
        self.assertLess(head.index("✅"), head.index("SRV1"))
        self.assertLess(head.index("SRV1"), head.index("reporte"))
        self.assertLess(head.index("reporte"), head.index("00:00:03.547"))
        self.assertIn("Resultado 1: 9 filas visibles | Total: 9.", detail)
        self.assertEqual(tab.results_notice.toolTip(), text)

    def test_footer_error_keeps_detail_on_second_line(self):
        tab = self.window.active_tab()
        tab._last_duration = 0.2
        tab.set_results_footer("error", "Login failed.", self._context())
        lines = tab.results_notice.text().splitlines()
        self.assertIn("❌", lines[0])
        self.assertIn("Login failed.", lines[1])

    def test_footer_expand_button_exists(self):
        tab = self.window.active_tab()
        self.assertTrue(hasattr(tab, "footer_expand_btn"))
        self.assertEqual(tab.footer_full_text(), tab.results_notice.text())


class StageInfoTests(AppMessagesPanelTests):
    def test_chips_explain_each_stage_and_where_it_runs(self):
        tab = self.window.active_tab()
        tips = {app_module.QuerySessionTab.STAGE_DEFS[index]["key"]: tab.stage_chips[index].toolTip()
                for index in range(len(tab.stage_chips))}
        self.assertEqual(set(tips), {"connect", "execute", "receive", "present"})
        for tip in tips.values():
            self.assertIn("Clic para ver el detalle", tip)
        self.assertIn("servidor", tips["connect"].lower())
        self.assertIn("servidor", tips["execute"].lower())
        self.assertIn("cliente", tips["receive"].lower())
        self.assertIn("cliente", tips["present"].lower())

    def test_clicking_stage_shows_its_log_in_messages_panel(self):
        tab = self.window.active_tab()
        tab.show_stage_detail("receive")
        self.assertEqual(tab.messages_mode, "stage")
        texts = [tab.app_messages_list.item(row).text()
                 for row in range(tab.app_messages_list.count())]
        self.assertTrue(any("Respuesta" in text for text in texts))
        tab.clear_app_messages()
        self.assertEqual(tab.messages_mode, "live")

    def test_messages_title_button_returns_to_live(self):
        tab = self.window.active_tab()
        tab.show_stage_detail("execute")
        tab.messages_title_btn.click()
        self.assertEqual(tab.messages_mode, "live")

    def test_follow_mode_tracks_stages_and_returns_on_finish(self):
        tab = self.window.active_tab()
        tab.set_stages_follow(True)
        self.assertTrue(tab.stages_follow())
        tab._stages_begin()
        self.assertEqual(tab.messages_mode, "stage")
        tab._stage_activate(2)
        texts = [tab.app_messages_list.item(row).text()
                 for row in range(tab.app_messages_list.count())]
        self.assertTrue(any("Respuesta" in text for text in texts))
        tab._stages_finish("success")
        self.assertEqual(tab.messages_mode, "live")
        self.assertFalse(tab.stages_follow())

    def test_chip_click_takes_over_follow_mode(self):
        tab = self.window.active_tab()
        tab.set_stages_follow(True)
        tab._on_stage_chip_clicked(1)
        self.assertFalse(tab.stages_follow())
        self.assertEqual(tab.messages_mode, "stage")
        self.assertEqual(tab.messages_stage, "execute")

    def test_receive_stage_shows_live_transitions(self):
        from datetime import datetime
        tab = self.window.active_tab()
        tab._query_started_wall = datetime.now()
        tab._query_context = {"operation": "preview", "alias": "SRV1", "host": "h",
                             "database": "db", "env": "DEV", "max_transitions": 500}
        tab._partial_result = {"result_sets": [], "transitions": 12}
        lines = tab.stage_detail_lines("receive")
        self.assertTrue(any("Transiciones: 12/500" in line for line in lines))

    def test_receive_stage_shows_final_transitions(self):
        from datetime import datetime
        tab = self.window.active_tab()
        tab._query_started_wall = datetime.now()
        tab._query_context = {"operation": "preview", "alias": "SRV1", "host": "h",
                             "database": "db", "env": "DEV", "max_transitions": 500}
        tab._partial_result = None
        tab._last_transitions = 137
        lines = tab.stage_detail_lines("receive")
        self.assertTrue(any("Transiciones: 137/500" in line for line in lines))

    def test_preview_log_includes_transitions(self):
        tab = self.window.active_tab()
        tab._last_duration = 1.5
        tab._result_sets = [{"columns": ["a"], "rows": [["1"], ["2"]]}]
        tab._query_context = {"operation": "preview", "max_transitions": 500}
        text = tab.preview_result_log({"transitions": 42}, "success", 2)
        self.assertIn("1 conjuntos, 2 filas visibles", text)
        self.assertIn("Transiciones: 42/500", text)
        plain = tab.preview_result_log({}, "success", 0)
        self.assertNotIn("Transiciones", plain)

    def test_live_messages_resume_after_stage_detail(self):
        tab = self.window.active_tab()
        tab.log_message("antes del detalle")
        tab.show_stage_detail("connect")
        tab.log_message("durante el detalle")
        tab.show_live_messages()
        texts = [tab.app_messages_list.item(row).text()
                 for row in range(tab.app_messages_list.count())]
        self.assertTrue(any("antes del detalle" in text for text in texts))
        self.assertTrue(any("durante el detalle" in text for text in texts))


class ExplainErrorTests(AppMessagesPanelTests):
    HY000 = ("ERROR bloque 1 (líneas 1-403 del script). Detalle del controlador/servidor: "
             "('HY000', '[HY000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]"
             "Unspecified error occurred on SQL Server. "
             "Connection may have been terminated by the server. (0) (SQLGetData)')")

    def test_hy000_points_to_server_termination_and_retry(self):
        causa, accion = app_module.QuerySessionTab.explain_error(self.HY000)
        self.assertIn("servidor", causa.lower())
        self.assertTrue(accion.strip())

    def test_summary_includes_cause_and_action(self):
        tab = self.window.active_tab()
        context = {"operation": "preview", "alias": "SRV1", "host": "h",
                   "database": "db", "env": "DEV"}
        stopped = ("Se presentaron inconvenientes en 1 bloque(s). "
                   "Consulte Messages para el detalle. " + self.HY000)
        tab.publish_execution_summary("partial", context, 5, stopped)
        text = tab.results_text.toPlainText()
        self.assertIn("Causa probable:", text)
        self.assertIn("Acción sugerida:", text)


class ExportNamingTests(AppMessagesPanelTests):
    def test_default_name_uses_server_and_timestamp(self):
        tab = self.window.active_tab()
        tab._result_context = {"alias": "SRV 1/PROD", "host": "srv1.db.net",
                               "database": "ventas", "env": "DEV"}
        name = tab.default_export_filename("csv")
        self.assertRegex(name, r"^SRV 1_PROD-\d{8}_\d{6}\.csv$")

    def test_default_name_without_connection(self):
        tab = self.window.active_tab()
        tab._result_context = None
        tab._query_context = {}
        with patch.object(type(tab), "current_connection",
                          new_callable=lambda: property(lambda self: None)):
            name = tab.default_export_filename("xlsx")
        self.assertRegex(name, r"^servidor-\d{8}_\d{6}\.xlsx$")

    def test_export_dialog_is_wide_and_filename_editable(self):
        tab = self.window.active_tab()
        dialog = tab.build_export_dialog("Exportar", "/tmp/SRV1-20250101_010101.csv",
                                         "CSV (*.csv)")
        try:
            self.assertTrue(dialog.testOption(app_module.QFileDialog.Option.DontUseNativeDialog))
            self.assertGreaterEqual(dialog.minimumWidth(), 700)
            edits = dialog.findChildren(app_module.QLineEdit)
            self.assertTrue(edits)
            self.assertTrue(all(not edit.isReadOnly() for edit in edits))
        finally:
            dialog.close()

    def test_export_save_path_returns_dialog_selection(self):
        tab = self.window.active_tab()
        stub = MagicMock()
        stub.exec.return_value = int(app_module.QDialog.DialogCode.Accepted)
        stub.selectedFiles.return_value = ["/tmp/SRV1-20250101_010101.csv"]
        stub.selectedNameFilter.return_value = "CSV (*.csv)"
        with patch.object(tab, "build_export_dialog", return_value=stub):
            self.assertEqual(tab.export_save_path("Exportar", "/tmp/f.csv", "CSV (*.csv)"),
                             ("/tmp/SRV1-20250101_010101.csv", "CSV (*.csv)"))


if __name__ == "__main__":
    unittest.main()
