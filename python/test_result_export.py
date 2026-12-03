import csv
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from result_export import (MAX_BUNDLE_MESSAGES, export_bundle_zip,  # noqa: E402
                           export_full_from_capture, export_html_report,
                           export_previews, export_sets_separate)
from disk_results import capture_to_disk  # noqa: E402


def previews_two():
    return [
        {"columns": ["id", "name"], "rows": [["1", "a"], ["2", "=1+1"]]},
        {"columns": ["x"], "rows": [["9"]]},
    ]


class RowsCursor:
    def __init__(self, columns, rows):
        self.description = [(column,) for column in columns]
        self._rows = [tuple(row) for row in rows]

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def cancel(self):
        pass


class SingleFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_csv_multi_set_separators(self):
        out = self.path("r.csv")
        export_previews(out, "csv", previews_two(), None)
        content = Path(out).read_text(encoding="utf-8")
        self.assertIn("Result 1 (vista previa)", content)
        self.assertIn("Result 2 (vista previa)", content)
        self.assertIn("=1+1", content)

    def test_json_shape(self):
        out = self.path("r.json")
        export_previews(out, "json", previews_two(), None)
        data = json.loads(Path(out).read_text(encoding="utf-8"))
        self.assertEqual(len(data["result_sets"]), 2)
        self.assertEqual(data["result_sets"][0]["columns"], ["id", "name"])

    def test_xlsx_sheets_and_no_formulas(self):
        out = self.path("r.xlsx")
        export_previews(out, "xlsx", previews_two(), None)
        from openpyxl import load_workbook
        book = load_workbook(out)
        self.assertEqual(book.sheetnames, ["Result 1", "Result 2"])
        cell = book["Result 1"]["B3"]
        self.assertEqual(cell.value, "=1+1")
        self.assertEqual(cell.data_type, "s")

    def test_rejects_bad_kind(self):
        with self.assertRaises(ValueError):
            export_previews(self.path("r.txt"), "txt", previews_two(), None)


class SetsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_csv_one_file_per_set(self):
        files = export_sets_separate(self.tmp.name, "csv", previews_two())
        self.assertEqual(len(files), 2)
        self.assertTrue(files[0].endswith("result_1.csv"))
        with open(files[0], encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], ["id", "name"])
        self.assertEqual(rows[2], ["2", "=1+1"])

    def test_json_sets_shape(self):
        files = export_sets_separate(self.tmp.name, "json", previews_two())
        data = json.loads(Path(files[1]).read_text(encoding="utf-8"))
        self.assertEqual(data["columns"], ["x"])
        self.assertEqual(data["rows"], [["9"]])

    def test_xlsx_sets_single_sheet(self):
        from openpyxl import load_workbook
        files = export_sets_separate(self.tmp.name, "xlsx", previews_two())
        book = load_workbook(files[0])
        self.assertEqual(book.sheetnames, ["Result 1"])
        self.assertEqual(book["Result 1"].max_row, 3)

    def test_rejects_empty_and_bad_kind(self):
        with self.assertRaises(ValueError):
            export_sets_separate(self.tmp.name, "csv", [])
        with self.assertRaises(ValueError):
            export_sets_separate(self.tmp.name, "txt", previews_two())


def bundle_payload(**overrides):
    payload = {
        "query": "SELECT 1",
        "connection": {"alias": "A", "host": "h", "database": "d", "env": "Dev"},
        "exported_at": "2026-01-01T00:00:00",
        "duration_s": 1.5,
        "notice": "ok",
        "previews": previews_two(),
        "plan": {"mode": "estimated", "statements": []},
        "messages": ["m%d" % i for i in range(600)],
    }
    payload.update(overrides)
    return payload


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_zip_layout_and_caps(self):
        out = os.path.join(self.tmp.name, "b.zip")
        export_bundle_zip(out, bundle_payload(query="SELECT " + "1" * 300000), None)
        with zipfile.ZipFile(out) as bundle_zip:
            names = set(bundle_zip.namelist())
        self.assertIn("query.sql", names)
        self.assertIn("meta.json", names)
        self.assertIn("messages.txt", names)
        self.assertIn("results/result_1.csv", names)
        self.assertIn("results/result_2.csv", names)
        with zipfile.ZipFile(out) as bundle_zip:
            meta = json.loads(bundle_zip.read("meta.json"))
            messages = bundle_zip.read("messages.txt").decode("utf-8").splitlines()
            query = bundle_zip.read("query.sql").decode("utf-8")
        self.assertEqual(meta["result_sets"], 2)
        self.assertEqual(meta["messages"], MAX_BUNDLE_MESSAGES)
        self.assertEqual(len(messages), MAX_BUNDLE_MESSAGES)
        self.assertLessEqual(len(query), 200000)
        self.assertFalse(meta["has_plan"])

    def test_plan_files_only_when_plan(self):
        out = os.path.join(self.tmp.name, "b.zip")
        plan = {"mode": "estimated", "statements": [
            {"type": "SELECT", "nodes": [
                {"id": 0, "physical": "Scan", "access": {"table": "T"},
                 "est_rows": 1.0, "subtree_cost": 0.1, "cost_pct": 100.0,
                 "warnings": [], "actual": None}]}]}
        export_bundle_zip(out, bundle_payload(plan=plan), None)
        with zipfile.ZipFile(out) as bundle_zip:
            names = set(bundle_zip.namelist())
        self.assertIn("plan/plan.json", names)
        self.assertIn("plan/operators.csv", names)


class HtmlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_includes_messages_tab_and_log_sections(self):
        out = os.path.join(self.tmp.name, "r.html")
        payload = bundle_payload(messages=["linea de log"],
                                 messages_tab="Comando completado\nDetalle bloque 1")
        export_html_report(out, payload, None)
        content = Path(out).read_text(encoding="utf-8")
        self.assertIn("<h2>Messages</h2>", content)
        self.assertIn("Comando completado", content)
        self.assertIn("<h2>Log</h2>", content)
        self.assertIn("linea de log", content)
        messages_pos = content.index("<h2>Messages</h2>")
        log_pos = content.index("<h2>Log</h2>")
        self.assertLess(messages_pos, log_pos)
        self.assertLess(content.index("Comando completado"), log_pos)

    def test_escapes_injection_and_includes_sections(self):
        out = os.path.join(self.tmp.name, "r.html")
        payload = bundle_payload(
            previews=[{"columns": ["c"], "rows": [["<script>alert(1)</script>"]]}],
            plan={"mode": "estimated", "statements": [
                {"type": "SELECT", "nodes": [
                    {"id": 0, "physical": "Scan", "access": {"table": "T"},
                     "est_rows": 1.0, "actual": None, "cost_pct": 100.0,
                     "warnings": []}]}]},
            messages=["hola"])
        export_html_report(out, payload, None)
        content = Path(out).read_text(encoding="utf-8")
        self.assertNotIn("<script>alert(1)", content)
        self.assertIn("&lt;script&gt;", content)
        self.assertIn("Plan de ejecución", content)
        self.assertIn("hola", content)


class FullFromCaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def capture(self, count):
        path = os.path.join(self.tmp.name, "c.cloudsql")
        rows = [[str(i), "v%d" % i] for i in range(count)]
        capture_to_disk(RowsCursor(["id", "v"], rows), path, 0, 0,
                        lambda event: None, 0)
        return path

    def test_csv_exports_beyond_preview_limits(self):
        out = os.path.join(self.tmp.name, "todo.csv")
        result = export_full_from_capture(self.capture(1500), out, "csv", None)
        self.assertEqual(result["rows"], 1500)
        with open(out, encoding="utf-8") as handle:
            self.assertEqual(sum(1 for _ in handle), 1501)

    def test_json_streams_valid_document(self):
        out = os.path.join(self.tmp.name, "todo.json")
        result = export_full_from_capture(self.capture(1500), out, "json", None)
        self.assertEqual(result["rows"], 1500)
        data = json.loads(Path(out).read_text(encoding="utf-8"))
        self.assertEqual(len(data["result_sets"][0]["rows"]), 1500)
        self.assertTrue(data["result_sets"][0]["complete"])

    def test_xlsx_row_count(self):
        from openpyxl import load_workbook
        out = os.path.join(self.tmp.name, "todo.xlsx")
        result = export_full_from_capture(self.capture(100), out, "xlsx", None)
        self.assertEqual(result["rows"], 100)
        book = load_workbook(out)
        self.assertEqual(book["Result 1"].max_row, 101)

    def test_rejects_bad_kind(self):
        with self.assertRaises(ValueError):
            export_full_from_capture(self.capture(1),
                                     os.path.join(self.tmp.name, "x.txt"), "txt", None)


class WorkerFullExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def request(self, **overrides):
        payload = {"kind": "csv",
                   "path": os.path.join(self.tmp.name, "todo.csv"),
                   "temporary": None, "query": "SELECT id FROM t",
                   "ram_percent": 0}
        payload.update(overrides)
        return payload

    def test_full_export_end_to_end_and_cleans_capture(self):
        from query_preview_worker import run_full_export
        rows = [[str(i)] for i in range(7)]
        result = run_full_export(RowsCursor(["id"], rows), self.request())
        self.assertEqual(result["full_export"]["rows"], 7)
        with open(result["full_export"]["path"], encoding="utf-8") as handle:
            self.assertEqual(sum(1 for _ in handle), 8)
        leftovers = [n for n in os.listdir(self.tmp.name) if n.endswith(".cloudsql")]
        self.assertEqual(leftovers, [])

    def test_rejects_bad_kind_empty_and_non_select(self):
        from query_preview_worker import run_full_export
        cursor = RowsCursor(["id"], [["1"]])
        with self.assertRaises(ValueError):
            run_full_export(cursor, self.request(kind="txt"))
        with self.assertRaises(ValueError):
            run_full_export(cursor, self.request(query="   "))
        with self.assertRaises(ValueError):
            run_full_export(cursor, self.request(query="DELETE FROM t"))


if __name__ == "__main__":
    unittest.main()
