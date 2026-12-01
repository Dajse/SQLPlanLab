from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
from capture_history import register_capture, update_capture, list_captures, clean_captures


class CaptureHistoryTests(unittest.TestCase):
    def test_listing_reads_committed_metadata_if_catalog_did_not_receive_final_update(self):
        from disk_results import capture_to_disk

        class Cursor:
            description = [("id",)]

            def __init__(self):
                self.rows = iter([(1,), (2,), (3,)])

            def fetchone(self):
                return next(self.rows, None)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "one.cloudsql"
            register_capture(folder, path, "one.sql")
            capture_to_disk(Cursor(), str(path), 0, 0, lambda event: None)
            record = list_captures(folder, "one.sql")["executions"][0]
            self.assertEqual(record["rows"], 3)
            self.assertEqual(record["state"], "complete")

    def test_association_survives_reload_and_is_scoped_by_full_file_path(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "captures"
            source = Path(root) / "project1/query.sql"
            other = Path(root) / "project2/query.sql"
            path = folder / "one.cloudsql"
            register_capture(folder, path, source)
            update_capture(folder, path, 1234567, "partial", "timeout")
            record = list_captures(folder, source)["executions"][0]
            self.assertEqual(record["rows"], 1234567)
            self.assertEqual(record["state"], "partial")
            self.assertEqual(record["reason"], "timeout")
            self.assertEqual(list_captures(folder, other)["executions"], [])
            self.assertEqual(list_captures(folder, None)["executions"], [])

    def test_newest_first_and_bounded_history(self):
        with tempfile.TemporaryDirectory() as folder:
            for index in range(502):
                register_capture(folder, Path(folder) / f"{index}.cloudsql", "one.sql")
            result = list_captures(folder, "one.sql")
            self.assertEqual(len(result["executions"]), 500)
            self.assertTrue(result["has_more"])
            self.assertTrue(result["executions"][0]["path"].endswith("/501.cloudsql"))

    def test_cleanup_removes_only_capture_files_and_their_history(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "captures"
            folder.mkdir()
            capture = folder / "one.cloudsql"
            external = Path(root) / "manual.cloudsql"
            capture.write_bytes(b"data")
            external.write_bytes(b"keep")
            (folder / "query.sql").write_text("SELECT 1")
            (folder / "directory.cloudsql").mkdir()
            (folder / "link.cloudsql").symlink_to(external)
            register_capture(folder, capture, "one.sql")
            register_capture(folder, external, "one.sql")
            result = clean_captures(folder)
            self.assertEqual(result, {"removed": 1, "errors": []})
            self.assertFalse(capture.exists())
            self.assertTrue(external.exists())
            self.assertTrue((folder / "link.cloudsql").is_symlink())
            self.assertTrue((folder / "query.sql").exists())
            self.assertTrue((folder / "directory.cloudsql").is_dir())
            self.assertEqual(len(list_captures(folder, "one.sql")["executions"]), 1)

    def test_cleanup_failure_is_reported_and_keeps_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "one.cloudsql"
            path.touch()
            register_capture(folder, path, "one.sql")
            with patch("capture_history.os.unlink", side_effect=PermissionError("denied")):
                result = clean_captures(folder)
            self.assertEqual(result["removed"], 0)
            self.assertIn("denied", result["errors"][0])
            self.assertEqual(len(list_captures(folder, "one.sql")["executions"]), 1)

    def test_missing_folder_is_not_created_by_listing_or_cleanup(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "missing"
            self.assertEqual(list_captures(folder, None)["executions"], [])
            self.assertEqual(clean_captures(folder)["removed"], 0)
            self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
