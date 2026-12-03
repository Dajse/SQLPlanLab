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


class ScratchNotesTests(unittest.TestCase):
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

    def test_starts_collapsed_as_button(self):
        self.assertFalse(self.window.notes_edit.isVisible())
        self.assertFalse(self.window.notes_clear_btn.isVisible())
        self.assertFalse(self.window.notes_search_bar.isVisible())
        self.assertEqual(self.window.notes_toggle_btn.text(), "📝 Notas ▲")

    def test_toggle_expands_and_collapses(self):
        self.window.notes_toggle_btn.click()
        self.qt_app.processEvents()
        self.assertTrue(self.window.notes_edit.isVisible())
        self.assertTrue(self.window.notes_clear_btn.isVisible())
        # Igual que el editor SQL: la búsqueda arranca oculta hasta Ctrl+F.
        self.assertFalse(self.window.notes_search_bar.isVisible())
        self.assertEqual(self.window.notes_toggle_btn.text(), "📝 Notas ▼")
        self.window.notes_toggle_btn.click()
        self.qt_app.processEvents()
        self.assertFalse(self.window.notes_edit.isVisible())
        self.assertFalse(self.window.notes_search_bar.isVisible())
        self.assertEqual(self.window.notes_toggle_btn.text(), "📝 Notas ▲")

    def test_search_bar_hidden_until_ctrl_f(self):
        self.window.notes_toggle_btn.click()
        self.qt_app.processEvents()
        self.assertFalse(self.window.notes_search_bar.isVisible())
        self.assertTrue(self.window.notes_replace_row.isHidden())
        self.window.open_notes_search()
        self.qt_app.processEvents()
        self.assertTrue(self.window.notes_search_bar.isVisible())
        self.assertTrue(self.window.notes_replace_row.isHidden())
        self.assertEqual(self.window.notes_replace_toggle_btn.text(), ">")
        self.window.close_notes_search()
        self.qt_app.processEvents()
        self.assertFalse(self.window.notes_search_bar.isVisible())

    def test_replace_toggle_expands_second_row(self):
        self.window.notes_toggle_btn.click()
        self.window.open_notes_search()
        self.window.notes_replace_toggle_btn.click()
        self.assertFalse(self.window.notes_replace_row.isHidden())
        self.assertEqual(self.window.notes_replace_toggle_btn.text(), "∨")
        self.window.notes_replace_toggle_btn.click()
        self.assertTrue(self.window.notes_replace_row.isHidden())
        self.assertEqual(self.window.notes_replace_toggle_btn.text(), ">")

    def test_holds_huge_sql_verbatim(self):
        big_sql = "".join(f"SELECT * FROM T{i:05d}; -- relleno {i}\n" for i in range(3000))
        self.assertGreater(len(big_sql), 100_000)
        self.window.notes_toggle_btn.click()
        self.window.notes_edit.setPlainText(big_sql)
        self.assertEqual(self.window.notes_edit.toPlainText(), big_sql)

    def test_copy_from_notes(self):
        self.window.notes_toggle_btn.click()
        self.window.notes_edit.setPlainText("SELECT 1;\nSELECT 2;")
        self.window.notes_edit.selectAll()
        self.window.notes_edit.copy()
        self.assertEqual(QApplication.clipboard().text().replace("\r\n", "\n"),
                         "SELECT 1;\nSELECT 2;")

    def test_clear_empties_notes(self):
        self.window.notes_toggle_btn.click()
        self.window.notes_edit.setPlainText("temporal")
        self.window.notes_clear_btn.click()
        self.assertEqual(self.window.notes_edit.toPlainText(), "")

    def test_notes_do_not_touch_editor_state(self):
        tab = self.window.active_tab()
        self.window.notes_toggle_btn.click()
        self.window.notes_edit.setPlainText("borrador")
        self.assertEqual(tab.query_editor.toPlainText(), "")
        self.assertEqual(tab._dirty_files, [])

    def test_find_in_notes_selects_match(self):
        self.window.notes_toggle_btn.click()
        self.window.notes_edit.setPlainText("alpha beta alpha")
        self.window.notes_find_input.setText("beta")
        self.assertTrue(self.window.find_in_notes())
        self.assertEqual(self.window.notes_edit.textCursor().selectedText(), "beta")
        self.assertEqual(self.window.notes_find_status.text(), "Coincidencia")

    def test_find_in_notes_no_match(self):
        self.window.notes_toggle_btn.click()
        self.window.notes_edit.setPlainText("alpha beta")
        self.window.notes_find_input.setText("zzz")
        self.assertFalse(self.window.find_in_notes())
        self.assertEqual(self.window.notes_find_status.text(), "Sin coincidencias")

    def test_replace_all_in_notes(self):
        self.window.notes_toggle_btn.click()
        self.window.notes_edit.setPlainText("foo foo foo")
        self.window.notes_find_input.setText("foo")
        self.window.notes_replace_input.setText("bar")
        self.window.replace_all_in_notes()
        self.assertEqual(self.window.notes_edit.toPlainText(), "bar bar bar")
        self.assertEqual(self.window.notes_find_status.text(), "3 reemplazo(s)")


if __name__ == "__main__":
    unittest.main()
