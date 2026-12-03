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

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication


class SaveScriptTests(unittest.TestCase):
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
        self.addCleanup(self.window.close)

    def test_save_existing_file_updates_disk_and_clears_mark(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "q.sql"
            source.write_text("SELECT 1;", encoding="utf-8")
            self.window.open_file_in_tab(str(source))
            self.window.query_editor.setPlainText("SELECT 2;")
            self.assertTrue(self.window.session_tabs.tabText(0).endswith("●"))
            self.window.save_btn.click()
            self.assertEqual(source.read_text(), "SELECT 2;")
            self.assertEqual(self.window.session_tabs.tabText(0), "q.sql")

    def test_save_new_script_to_selected_project(self):
        with tempfile.TemporaryDirectory() as root:
            self.window.projects_tree.projects_dir = root
            proj_path, _ = self.window.projects_tree.create_project("P")
            project_item = self.window.projects_tree.find_project_item(proj_path)
            self.window.projects_tree.setCurrentItem(project_item)
            self.window.query_editor.setPlainText("SELECT 9;")
            with patch.object(app_module.QInputDialog, "getItem",
                              return_value=("Guardar en proyecto...", True)), \
                 patch.object(app_module.QInputDialog, "getText",
                              return_value=("nuevo", True)):
                self.window.save_btn.click()
            created = Path(root) / "P" / "nuevo.sql"
            self.assertTrue(created.is_file())
            self.assertEqual(created.read_text(), "SELECT 9;")
            self.assertEqual(self.window.current_file, str(created))
            self.assertEqual(self.window.session_tabs.tabText(0), "nuevo.sql")

    def test_save_new_script_to_disk_adds_extension(self):
        with tempfile.TemporaryDirectory() as root:
            target = str(Path(root) / "fuera")
            self.window.query_editor.setPlainText("SELECT 8;")
            with patch.object(app_module.QInputDialog, "getItem",
                              return_value=("Exportar a disco (.sql)...", True)), \
                 patch.object(app_module.QFileDialog, "getSaveFileName",
                              return_value=(target, "SQL (*.sql)")):
                self.window.save_btn.click()
            self.assertTrue(Path(target + ".sql").is_file())
            self.assertEqual(Path(target + ".sql").read_text(), "SELECT 8;")
            self.assertEqual(self.window.current_file, target + ".sql")
            self.assertEqual(self.window.session_tabs.tabText(0), "fuera.sql")

    def test_autosave_only_runs_when_enabled(self):
        with tempfile.TemporaryDirectory() as root:
            self.window.projects_tree.projects_dir = root
            project = Path(root) / "P"
            project.mkdir()
            source = project / "q.sql"
            source.write_text("SELECT 1;", encoding="utf-8")
            self.window.open_file_in_tab(str(source))
            self.assertTrue(self.window.autosave_toggle.isChecked())
            self.window.query_editor.setPlainText("SELECT 2;")
            self.window._autosave_all()
            self.assertEqual(source.read_text(), "SELECT 2;")
            self.assertEqual(self.window.session_tabs.tabText(0), "q.sql")

    def test_autosave_skips_disk_files_until_enabled(self):
        with tempfile.TemporaryDirectory() as root:
            target = str(Path(root) / "fuera.sql")
            Path(target).write_text("SELECT 1;", encoding="utf-8")
            self.window.open_file_in_tab(target)
            self.assertFalse(self.window.autosave_toggle.isChecked())
            self.window.query_editor.setPlainText("SELECT 2;")
            self.window._autosave_all()
            self.assertEqual(Path(target).read_text(), "SELECT 1;")
            self.assertTrue(self.window.session_tabs.tabText(0).endswith("●"))
            self.window.autosave_toggle.click()
            self.assertTrue(self.window.autosave_toggle.isChecked())
            self.window._autosave_all()
            self.assertEqual(Path(target).read_text(), "SELECT 2;")
            self.assertEqual(self.window.session_tabs.tabText(0), "fuera.sql")

    def test_close_dirty_disk_file_asks_before_discarding(self):
        with tempfile.TemporaryDirectory() as root:
            target = str(Path(root) / "fuera.sql")
            Path(target).write_text("SELECT 1;", encoding="utf-8")
            tab = self.window.open_file_in_tab(target)
            self.window.query_editor.setPlainText("SELECT 2;")
            index = self.window.session_tabs.indexOf(tab)
            with patch.object(app_module.QMessageBox, "question",
                              return_value=app_module.QMessageBox.StandardButton.No):
                self.window.close_session_tab(index)
            self.assertIn(tab, self.window.session_tabs_list())
            self.assertEqual(Path(target).read_text(), "SELECT 1;")
            with patch.object(app_module.QMessageBox, "question",
                              return_value=app_module.QMessageBox.StandardButton.Yes):
                self.window.close_session_tab(index)
            self.assertNotIn(tab, self.window.session_tabs_list())

    def test_dropdown_buttons_have_arrow_room_and_tint(self):
        download = [button for button in self.window.results_toolbar.findChildren(app_module.QToolButton)
                    if button.text() == "Download"]
        self.assertEqual(len(download), 1)
        for button in (self.window.copy_button, self.window.plan_btn, download[0]):
            style = button.styleSheet()
            self.assertIn("padding-right: 22px", style)
            self.assertIn("#eef3f8", style)

    def test_save_and_auto_share_green_group_style(self):
        save_style = self.window.save_btn.styleSheet()
        auto_style = self.window.autosave_toggle.styleSheet()
        for style in (save_style, auto_style):
            self.assertIn("#2e7d32", style)
            self.assertIn("#e8f5e9", style)
        self.assertIn("QToolButton:checked", auto_style)

    def test_save_empty_script_reports_nothing_to_do(self):
        with patch.object(app_module.QInputDialog, "getItem") as get_item:
            self.window.save_btn.click()
        get_item.assert_not_called()
        self.assertIn("Sin contenido", self.window.active_tab().messages_log.toPlainText())

    def test_shortcut_saves_dirty_file_tab(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "q.sql"
            source.write_text("SELECT 1;", encoding="utf-8")
            self.window.open_file_in_tab(str(source))
            self.window.query_editor.setPlainText("SELECT 5;")
            self.window.query_editor.setFocus()
            self.qt_app.processEvents()
            QTest.keyClick(self.window.query_editor, Qt.Key.Key_S,
                           Qt.KeyboardModifier.ControlModifier)
            self.qt_app.processEvents()
            self.assertEqual(source.read_text(), "SELECT 5;")


if __name__ == "__main__":
    unittest.main()
