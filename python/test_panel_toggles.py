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
from PyQt6.QtWidgets import QApplication, QToolButton


class PanelToggleTests(unittest.TestCase):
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

    def widths(self):
        return self.window.workspace_splitter.sizes()

    def test_toggles_live_beside_query_editor_tab(self):
        corner = self.window.tabs.cornerWidget(Qt.Corner.TopLeftCorner)
        self.assertIsNotNone(corner)
        self.assertEqual(
            [button.text() for button in corner.findChildren(QToolButton)],
            ["S1", "S2", "S9", "⛶"])
        toolbar_buttons = [button.text()
                           for button in self.window.editor_toolbar.findChildren(QToolButton)]
        self.assertNotIn("S1", toolbar_buttons)
        self.assertNotIn("S2", toolbar_buttons)
        self.assertNotIn("S9", toolbar_buttons)

    def test_s9_toggle_hides_and_restores_history(self):
        self.window.panel_s9_toggle.click()
        self.qt_app.processEvents()
        self.assertTrue(self.window.history_panel.isHidden())
        self.assertFalse(self.window.history_toggle.isChecked())
        self.assertFalse(self.window.panel_s9_toggle.isChecked())
        self.window.panel_s9_toggle.click()
        self.qt_app.processEvents()
        self.assertFalse(self.window.history_panel.isHidden())
        self.assertTrue(self.window.history_toggle.isChecked())

    def test_hide_buttons_conceal_s1_and_s2(self):
        self.window.hide_projects_btn.click()
        self.qt_app.processEvents()
        self.assertTrue(self.window._projects_panel.isHidden())
        self.assertFalse(self.window.panel_s1_toggle.isChecked())
        self.assertGreater(self.widths()[2], 0)
        self.window.hide_database_btn.click()
        self.qt_app.processEvents()
        self.assertTrue(self.window._database_panel.isHidden())
        self.assertFalse(self.window.panel_s2_toggle.isChecked())

    def test_toolbar_toggles_restore_panels(self):
        self.window.hide_projects_btn.click()
        self.window.panel_s1_toggle.click()
        self.qt_app.processEvents()
        self.assertFalse(self.window._projects_panel.isHidden())
        self.assertTrue(self.window.panel_s1_toggle.isChecked())
        self.assertGreater(self.widths()[0], 0)
        self.window.hide_database_btn.click()
        self.window.panel_s2_toggle.click()
        self.qt_app.processEvents()
        self.assertFalse(self.window._database_panel.isHidden())
        self.assertTrue(self.window.panel_s2_toggle.isChecked())

    def test_maximize_hides_all_and_restores_memory(self):
        self.window.set_database_visible(False)
        self.qt_app.processEvents()
        self.window.editor_maximize_btn.click()
        self.qt_app.processEvents()
        self.assertTrue(self.window._editor_maximized)
        self.assertTrue(self.window._projects_panel.isHidden())
        self.assertTrue(self.window._database_panel.isHidden())
        self.assertTrue(self.window.history_panel.isHidden())
        self.assertFalse(self.window.panel_s1_toggle.isEnabled())
        self.assertFalse(self.window.panel_s2_toggle.isEnabled())
        self.window.editor_maximize_btn.click()
        self.qt_app.processEvents()
        self.assertFalse(self.window._editor_maximized)
        self.assertFalse(self.window._projects_panel.isHidden())
        self.assertTrue(self.window._database_panel.isHidden())
        self.assertFalse(self.window.history_panel.isHidden())
        self.assertTrue(self.window.panel_s1_toggle.isChecked())
        self.assertFalse(self.window.panel_s2_toggle.isChecked())

    def test_maximize_keeps_hidden_history_hidden(self):
        self.window.history_toggle.setChecked(False)
        self.qt_app.processEvents()
        self.window.editor_maximize_btn.click()
        self.qt_app.processEvents()
        self.assertTrue(self.window.history_panel.isHidden())
        self.window.editor_maximize_btn.click()
        self.qt_app.processEvents()
        self.assertTrue(self.window.history_panel.isHidden())
        self.assertFalse(self.window.history_toggle.isChecked())

    def test_goto_origin_reveals_projects_panel(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "project" / "origin.sql"
            source.parent.mkdir(parents=True)
            source.write_text("SELECT 42;", encoding="utf-8")
            project_item = self.window.projects_tree._insert_project_item(
                "project", str(source.parent))
            file_item = self.window.projects_tree._insert_file_item(
                project_item, "origin.sql", str(source))
            self.window.editor_maximize_btn.click()
            self.qt_app.processEvents()
            self.assertTrue(self.window._projects_panel.isHidden())
            self.window.set_executed_sql("SELECT 42;", str(source))
            self.window.goto_origin_btn.click()
            self.qt_app.processEvents()
            self.assertFalse(self.window._editor_maximized)
            self.assertFalse(self.window._projects_panel.isHidden())
            self.assertIs(self.window.projects_tree.currentItem(), file_item)


if __name__ == "__main__":
    unittest.main()
