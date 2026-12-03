import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app_paths import (
    display_path,
    migrate_legacy_data,
    resolve_data_dir,
)


class AppPathsTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.env_patch = patch.dict(os.environ, {"HOME": self.home.name},
                                    clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        os.environ.pop("SQLPLANLAB_DATA_DIR", None)

    def test_resolve_defaults_to_xdg_style_dir(self):
        self.assertEqual(resolve_data_dir(),
                         os.path.join(self.home.name, ".config", "sqlplanlab"))

    def test_resolve_honours_env_override(self):
        with patch.dict(os.environ, {"SQLPLANLAB_DATA_DIR": "/tmp/otro-lado"}):
            self.assertEqual(resolve_data_dir(), "/tmp/otro-lado")

    def test_display_path_hides_home(self):
        target = os.path.join(
            self.home.name, "Tools", "SQLPlanLab", "captures", "results_x.cloudsql")
        self.assertEqual(
            display_path(target),
            "$HOME/Tools/SQLPlanLab/captures/results_x.cloudsql")
        self.assertNotIn("Users", display_path(target))

    def test_display_path_outside_home_untouched(self):
        self.assertEqual(display_path("/tmp/fuera.txt"), "/tmp/fuera.txt")
        self.assertEqual(display_path(""), "")

    def test_migrate_moves_legacy_without_overwriting(self):
        legacy = Path(self.home.name) / ".cloudsqlops"
        (legacy / "cache").mkdir(parents=True)
        (legacy / "config.json").write_text('{"version": "1.0"}', encoding="utf-8")
        (legacy / "audit.db").write_text("db", encoding="utf-8")
        target = Path(self.home.name) / ".config" / "sqlplanlab"
        target.mkdir(parents=True)
        (target / "config.json").write_text('{"version": "nuevo"}', encoding="utf-8")
        report = migrate_legacy_data(str(target))
        self.assertIn("audit.db", report["moved"])
        self.assertIn("cache", report["moved"])
        self.assertIn("config.json", report["skipped"])
        # El existente no se sobrescribe.
        self.assertEqual((target / "config.json").read_text(encoding="utf-8"),
                         '{"version": "nuevo"}')

    def test_migrate_removes_empty_legacy(self):
        legacy = Path(self.home.name) / ".cloudsqlops"
        legacy.mkdir(parents=True)
        (legacy / "sessions.json").write_text("{}", encoding="utf-8")
        target = os.path.join(self.home.name, ".config", "sqlplanlab")
        report = migrate_legacy_data(target)
        self.assertIn("sessions.json", report["moved"])
        self.assertFalse(legacy.exists())


class ExecutionPathDisplayTests(unittest.TestCase):
    """La sección EJECUCIONES muestra $HOME/... en vez de /Users/..."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        import importlib
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as home, patch.dict(
                os.environ, {"HOME": home}):
            app_module = importlib.import_module("app")
        capture_folder = tempfile.TemporaryDirectory()
        self.addCleanup(capture_folder.cleanup)
        self.patches = [
            patch.object(app_module, "CAPTURES_DIRECTORY",
                         Path(capture_folder.name) / "captures"),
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
        self.addCleanup(self.window.close)

    def test_execution_metadata_hides_home(self):
        home = os.path.abspath(os.path.expanduser("~"))
        full = os.path.join(home, "Tools", "SQLPlanLab", "captures",
                            "results_ix1_ahia.cloudsql")

        class StubItem:
            def data(self, _role):
                return {"rows": 5, "state": "complete", "reason": "ok",
                        "path": full}

        self.window.show_history_metadata(StubItem())
        text = self.window.execution_metadata.text()
        self.assertIn("$HOME/Tools/SQLPlanLab/captures/results_ix1_ahia.cloudsql",
                      text)
        self.assertNotIn("/Users/", text)


if __name__ == "__main__":
    unittest.main()
