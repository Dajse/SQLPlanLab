import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from disk_results import capture_to_disk, read_page, mark_interrupted
from query_analysis import analyze_query, referenced_tables
from result_preview import fetch_result_sets, MAX_ROWS
from query_settings import DEFAULTS, validate_settings
from config_manager import ConfigManager
from memory_pressure import RamGuard, system_ram_percent


class GeneratedCursor:
    description = [("id",), ("text",)]
    rowcount = -1
    messages = []

    def __init__(self, count):
        self.count = count
        self.current = 0
        self.cancelled = False

    def fetchone(self):
        if self.current >= self.count:
            return None
        self.current += 1
        return self.current, "data"

    def cancel(self):
        self.cancelled = True

    def nextset(self):
        raise AssertionError("A standalone SELECT must not drain unread rows via nextset")


class LargeQueryTests(unittest.TestCase):
    def test_direct_pages_sizes_and_bounds(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            capture_to_disk(GeneratedCursor(1200), path, 0, 0, lambda event: None)
            page = read_page(path, 900, 300)
            self.assertEqual(page["page"], 4)
            self.assertEqual(page["pages"], 4)
            self.assertEqual(page["result_sets"][0]["rows"][0][0], "901")
            self.assertEqual(page["end"], 1200)
            self.assertFalse(page["page_fragment"])
            self.assertIn("no verificado", page["disk"]["warning"])
            for size in (0, -1, 10001, True):
                with self.assertRaises(ValueError):
                    read_page(path, 0, size)
            with self.assertRaisesRegex(ValueError, "no existe"):
                read_page(path, 1200, 300)

    def test_byte_limited_page_continuation_never_skips_rows(self):
        cursor = GeneratedCursor(60)
        cursor.description = [(f"c{i}",) for i in range(100)]
        def fetch():
            if cursor.current == 60:
                return None
            cursor.current += 1
            return [str(cursor.current)] + ["x" * 4000] * 99
        cursor.fetchone = fetch
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            capture_to_disk(cursor, path, 0, 0, lambda event: None, text_size=16384)
            start, ids = 0, []
            while start < 60:
                page = read_page(path, start, 30)
                ids.extend(int(row[0]) for row in page["result_sets"][0]["rows"])
                self.assertGreater(page["end"], start)
                start = page["end"]
            self.assertEqual(ids, list(range(1, 61)))
            self.assertIn("verificado = 16384", page["disk"]["warning"])

    def test_settings_round_trip_preserves_other_sections(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "config.json")
            config = ConfigManager(path)
            config.config["servers"] = [{"alias": "keep"}]
            values = dict(DEFAULTS, limit_rows=False, rows=2_000_000,
                          ram_enabled=True, ram_percent=90, limit_disk=False)
            self.assertTrue(config.save_query_settings(values))
            restored = ConfigManager(path)
            self.assertEqual(restored.get("settings.query"), values)
            self.assertEqual(restored.get("servers"), [{"alias": "keep"}])
            with patch("config_manager.os.replace", side_effect=OSError("full")):
                self.assertFalse(config.save_query_settings(dict(values, rows=5)))
            self.assertEqual(config.get("settings.query"), values)
            self.assertEqual(ConfigManager(path).get("settings.query"), values)

    def test_invalid_settings_are_rejected(self):
        for key, value in (("rows", 0), ("rows", True), ("ram_percent", 100),
                           ("ram_percent", 9), ("limit_rows", "no"),
                           ("timeout", -1), ("disk_mib", 0),
                           ("max_transitions", 9), ("max_transitions", 2001),
                           ("max_transitions", "cien")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_settings(dict(DEFAULTS, **{key: value}))

    def test_transition_limit_defaults_to_500(self):
        self.assertEqual(DEFAULTS["max_transitions"], 500)
        self.assertEqual(validate_settings({})["max_transitions"], 500)
        self.assertEqual(validate_settings({"max_transitions": 100})["max_transitions"], 100)

    def test_mac_ram_measurement_and_pressure_sampling(self):
        stats = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                 "Pages active: 100.\nPages wired down: 50.\n"
                 "Pages occupied by compressor: 25.\n")
        with patch("memory_pressure.sys.platform", "darwin"), \
             patch("memory_pressure.subprocess.check_output", side_effect=[stats, str(350 * 16384)]):
            self.assertEqual(system_ram_percent(), 50)
        with patch("memory_pressure.system_ram_percent", return_value=91) as measurement, \
             patch("time.monotonic", side_effect=[0, 0.1, 1]):
            guard = RamGuard(90)
            self.assertIn("91.0%", guard.check())
            self.assertEqual(guard.check(), "")
            self.assertIn("90%", guard.check())
            self.assertEqual(measurement.call_count, 2)

    def test_ram_pressure_stops_disk_capture_preserving_confirmed_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            with patch("memory_pressure.RamGuard.check", side_effect=["", "RAM supera 90%"]):
                cursor = GeneratedCursor(10**9)
                capture_to_disk(cursor, path, 0, 0, lambda event: None, 90)
            page = read_page(path)
            self.assertEqual(page["disk"]["rows"], 1)
            self.assertEqual(page["disk"]["state"], "partial")
            self.assertIn("90%", page["disk"]["reason"])
            self.assertTrue(cursor.cancelled)

    def test_ram_watchdog_stops_even_without_database_rows(self):
        import query_preview_worker
        with patch("memory_pressure.RamGuard.check", return_value="RAM >= 90%"), \
             patch.object(query_preview_worker.resource, "getrusage") as usage, \
             patch.object(query_preview_worker.os, "_exit", side_effect=SystemExit) as stop:
            usage.return_value.ru_maxrss = 1
            with self.assertRaises(SystemExit):
                query_preview_worker.watch_memory(ram_percent=90)
            stop.assert_called_once_with(4)

    def test_unlimited_capture_has_no_row_or_configured_byte_cap(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            capture_to_disk(GeneratedCursor(12001), path, 0, 0, lambda event: None)
            page = read_page(path, 12000)
            self.assertEqual(page["disk"]["state"], "complete")
            self.assertEqual(page["result_sets"][0]["rows"][0][0], "12001")

    def test_configured_small_preview_row_limit_is_honored(self):
        result = fetch_result_sets(GeneratedCursor(100), single_select=True, max_rows=7)
        self.assertEqual(len(result["result_sets"][0]["rows"]), 7)
        self.assertTrue(result["result_sets"][0]["truncated"])

    def test_single_select_keeps_preview_without_draining_huge_table(self):
        cursor = GeneratedCursor(10**9)
        progress = []
        result = fetch_result_sets(cursor, on_progress=lambda data: progress.append(
            json.loads(json.dumps(data))), single_select=True)
        self.assertEqual(len(result["result_sets"][0]["rows"]), MAX_ROWS)
        self.assertEqual(cursor.current, MAX_ROWS + 1)
        self.assertTrue(cursor.cancelled)
        self.assertEqual(len(progress[0]["result_sets"][0]["rows"]), 1)

    def test_rows_are_published_before_a_later_fetch_failure(self):
        cursor = GeneratedCursor(10000)
        fetch = cursor.fetchone
        def interrupted():
            if cursor.current == 1000:
                raise RuntimeError("Lectura interrumpida")
            return fetch()
        cursor.fetchone = interrupted
        progress = []
        with self.assertRaisesRegex(RuntimeError, "interrumpida"):
            fetch_result_sets(cursor, on_progress=lambda result: progress.append(
                len(result["result_sets"][0]["rows"])))
        self.assertEqual(progress[-1], 1000)

    def test_cte_names_do_not_hide_tables_in_later_statements(self):
        names, warnings = referenced_tables(
            "WITH polizas AS (SELECT * FROM dbo.Origen) SELECT * FROM polizas;"
            "SELECT * FROM dbo.polizas")
        self.assertEqual(names, ["dbo.Origen", "dbo.polizas"])
        self.assertEqual(warnings, [])

    def test_tables_include_joins_nested_ctes_and_exclude_literals_and_cte_aliases(self):
        sql = """WITH cte AS (SELECT * FROM [Final].[PolizaCobertura])
                 SELECT 'FROM bogus' FROM cte c JOIN dbo.Other o ON c.id=o.id
                 WHERE EXISTS (SELECT 1 FROM dbo.Third)"""
        names, warnings = referenced_tables(sql)
        self.assertEqual(names, ["[Final].[PolizaCobertura]", "dbo.Other", "dbo.Third"])
        self.assertFalse(warnings)
        names, warnings = referenced_tables("SELECT * FROM dbo.A, dbo.B; SELECT * FROM server.db.dbo.T")
        self.assertEqual(names, ["dbo.A", "dbo.B"])
        self.assertIn("remoto", warnings[0])

    def test_analysis_only_parameterizes_system_queries_without_count_data(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = (42, "Final", "PolizaCobertura", "USER_TABLE",
                                        90000000, 2, 3, None, 1000)
        cursor.fetchmany.return_value = [("id", "bigint", 8, False)]
        result = analyze_query(cursor, "SELECT * FROM Final.PolizaCobertura")
        self.assertIn("90000000", result["analysis"])
        self.assertIn("campos: 2", result["analysis"])
        self.assertIn("NO son el total filtrado", result["analysis"])
        for call in cursor.execute.call_args_list:
            self.assertNotIn("COUNT(", call.args[0].upper())
            self.assertNotIn("FROM Final.PolizaCobertura", call.args[0])
        self.assertEqual(cursor.execute.call_args_list[0].args[1], "Final.PolizaCobertura")

    def test_disk_capture_pagination_complete_and_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture.cloudsql")
            events = []
            result = capture_to_disk(GeneratedCursor(1200), path, 16 * 1024**2,
                                     10000, events.append)
            self.assertEqual(result["disk"]["state"], "complete")
            self.assertEqual(events[1]["disk"]["rows"], 1)
            first, second, third = (read_page(path, start) for start in (0, 500, 1000))
            self.assertEqual(len(first["result_sets"][0]["rows"]), 500)
            self.assertEqual(second["result_sets"][0]["rows"][0][0], "501")
            self.assertEqual(third["end"], 1200)
            self.assertEqual(third["result_sets"][0]["total_rows"], 1200)

    def test_disk_row_limit_and_cancel_remain_explicitly_partial(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            cursor = GeneratedCursor(10**9)
            capture_to_disk(cursor, path, 16 * 1024**2, 10, lambda event: None)
            page = read_page(path)
            self.assertEqual(page["disk"]["rows"], 10)
            self.assertEqual(page["disk"]["state"], "partial")
            self.assertTrue(cursor.cancelled)
            self.assertIsNone(page["result_sets"][0]["total_rows"])

    def test_interrupted_capture_retains_committed_rows(self):
        cursor = GeneratedCursor(1000)
        fetchone = cursor.fetchone
        def failing_fetch():
            if cursor.current == 101:
                raise RuntimeError("connection lost")
            return fetchone()
        cursor.fetchone = failing_fetch
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            with self.assertRaisesRegex(RuntimeError, "connection lost"):
                capture_to_disk(cursor, path, 16 * 1024**2, 1000, lambda event: None)
            page = read_page(path)
            self.assertEqual(page["disk"]["rows"], 100)
            self.assertEqual(len(page["result_sets"][0]["rows"]), 100)
            self.assertEqual(page["disk"]["state"], "running")
            mark_interrupted(path, "Timeout de prueba")
            page = read_page(path)
            self.assertEqual(page["disk"]["state"], "partial")
            self.assertEqual(page["disk"]["reason"], "Timeout de prueba")

    def test_disk_space_reserve_stops_without_success_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            with patch("disk_results.shutil.disk_usage") as usage:
                usage.return_value.free = 1
                capture_to_disk(GeneratedCursor(1000), path, 16 * 1024**2, 1000,
                                lambda event: None)
            page = read_page(path)
            self.assertIn("512 MiB", page["disk"]["reason"])
            self.assertEqual(page["disk"]["rows"], 0)

    def test_non_capture_file_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "other")
            sqlite3.connect(path).close()
            with self.assertRaisesRegex(ValueError, "no es una captura"):
                read_page(path)

    def test_disk_byte_limit_preserves_rows_and_never_exceeds_file_limit(self):
        cursor = GeneratedCursor(10**9)
        cursor.description = [(f"c{i}",) for i in range(100)]
        def fetch():
            cursor.current += 1
            return ["x" * 4000] * 100
        cursor.fetchone = fetch
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            limit = 16 * 1024**2
            capture_to_disk(cursor, path, limit, 10000, lambda event: None)
            page = read_page(path)
            self.assertEqual(page["disk"]["state"], "partial")
            self.assertIn("espacio", page["disk"]["reason"])
            self.assertGreater(page["disk"]["rows"], 10)
            self.assertLess(Path(path).stat().st_size, limit)
            self.assertLessEqual(len(json.dumps(page["result_sets"][0]["rows"]).encode()), 8 * 1024**2)
            next_page = read_page(path, page["end"])
            self.assertTrue(next_page["result_sets"][0]["rows"])

    def test_process_kill_keeps_committed_capture_reopenable(self):
        code = """
import json, sys, time
from disk_results import capture_to_disk
class Cursor:
    description = [("id",)]
    def fetchone(self):
        return [42]
    def cancel(self):
        pass
def committed(event):
    if event["disk"]["rows"]:
        print(json.dumps(event), flush=True)
        time.sleep(60)
capture_to_disk(Cursor(), sys.argv[1], 16*1024**2, 10000, committed)
"""
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "capture")
            process = subprocess.Popen(
                [sys.executable, "-u", "-c", code, path],
                cwd=Path(__file__).parent, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)
            try:
                import selectors
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=5), "No se confirmo una fila")
                self.assertEqual(json.loads(process.stdout.readline())["disk"]["rows"], 1)
            finally:
                process.kill()
                process.communicate(timeout=5)
            mark_interrupted(path, "Proceso detenido")
            page = read_page(path)
            self.assertEqual(page["result_sets"][0]["rows"], [["42"]])
            self.assertEqual(page["disk"]["state"], "partial")
