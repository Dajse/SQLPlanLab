import contextlib
import io
import json
import sys
import tracemalloc
import unittest
from unittest.mock import MagicMock, patch

import query_preview_worker
from result_preview import (
    MAX_BYTES, MAX_CELL_CHARS, MAX_CELLS, MAX_COLUMNS, MAX_ROWS,
    TEXT_SIZE, display_value, fetch_preview, fetch_result_sets,
)


class GeneratedCursor:
    def __init__(self, count, columns=1, value=None):
        self.count = count
        self.calls = 0
        self.description = [(f"column_{index}",) for index in range(columns)]
        self.rowcount = -1
        self.value = value

    def fetchone(self):
        self.calls += 1
        if self.calls > self.count:
            return None
        return tuple(self.value(self.calls) if callable(self.value)
                     else self.value if self.value is not None else self.calls
                     for _ in self.description)

    def fetchall(self):
        raise AssertionError("Unbounded fetchall is forbidden")


class PreviewTests(unittest.TestCase):
    def test_million_rows_only_fetches_1001(self):
        cursor = GeneratedCursor(1_000_000)
        result = fetch_preview(cursor)
        self.assertEqual(len(result["rows"]), MAX_ROWS)
        self.assertEqual(cursor.calls, MAX_ROWS + 1)
        self.assertTrue(result["truncated"])

    def test_exact_limit_and_empty_results_are_not_truncated(self):
        for count in (0, 3, MAX_ROWS):
            result = fetch_preview(GeneratedCursor(count))
            self.assertEqual(len(result["rows"]), count)
            self.assertFalse(result["truncated"])

    def test_byte_budget_is_measured_in_utf8(self):
        result = fetch_preview(GeneratedCursor(1_000_000, 200, "\U0001f600" * 4096))
        self.assertLessEqual(result["bytes"], MAX_BYTES)
        self.assertLess(len(result["rows"]), MAX_ROWS)
        self.assertTrue(result["truncated"])
        self.assertIn("8 MiB", result["reason"])
        self.assertLess(len(json.dumps(result, ensure_ascii=False).encode("utf-8")),
                        MAX_BYTES + 1024 * 1024)

    def test_cell_budget_for_wide_results(self):
        result = fetch_preview(GeneratedCursor(1_000_000, 100))
        self.assertEqual(len(result["rows"]) * 100, MAX_CELLS)
        self.assertTrue(result["truncated"])

    def test_too_many_columns_rejected_before_fetch(self):
        cursor = GeneratedCursor(1_000_000, MAX_COLUMNS + 1)
        with self.assertRaisesRegex(ValueError, "columnas"):
            fetch_preview(cursor)
        self.assertEqual(cursor.calls, 0)

    def test_null_binary_and_long_text(self):
        self.assertEqual(display_value(None), ("", False))
        self.assertEqual(display_value(123), ("123", False))
        for value in ("x" * 100_000, b"\x00" * 100_000):
            text, shortened = display_value(value)
            self.assertTrue(shortened)
            self.assertLessEqual(len(text), MAX_CELL_CHARS)
            self.assertTrue(text.endswith("..."))

    def test_no_result_set_does_not_fetch(self):
        cursor = GeneratedCursor(1_000_000, 0)
        cursor.rowcount = 25
        result = fetch_preview(cursor)
        self.assertEqual(result["affected_rows"], 25)
        self.assertEqual(cursor.calls, 0)

    def test_memory_does_not_scale_with_source_row_count(self):
        peaks = []
        for count in (10_000, 10_000_000):
            tracemalloc.start()
            result = fetch_preview(GeneratedCursor(
                count, 10, lambda index: f"{index:010d}" + "x" * 4086
            ))
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            peaks.append(peak)
            self.assertTrue(result["truncated"])
            self.assertLessEqual(result["bytes"], MAX_BYTES)
            self.assertLess(peak, 32 * 1024 * 1024)
        self.assertLess(abs(peaks[1] - peaks[0]), 2 * 1024 * 1024)
        print(f"\nPreview allocation peaks: {peaks} bytes")


class WorkerTests(unittest.TestCase):
    request = {"alias": "Azure", "host": "test-host", "database": "test-db",
               "query": "SELECT * FROM enormous_table", "timeout": 30}

    def test_go_split_respects_strings_identifiers_and_nested_comments(self):
        sql = ("SELECT 'hello\nGO\nworld', [name\nGO\npart];\n"
               "/* outer\n/* inner */\nGO\n*/\nGO -- separator\n"
               "SELECT 2;\n")
        batches = query_preview_worker.split_go_batches(sql)
        self.assertEqual([(start, end) for start, end, _ in batches], [(1, 9), (11, 11)])
        self.assertIn("GO\nworld", batches[0][2])
        self.assertEqual(batches[1][2], "SELECT 2;\n")

    def test_go_error_preserves_results_and_continues_without_reexecution(self):
        import pyodbc
        cursor = MagicMock()
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.side_effect = [(1,), None, (2,), None]
        cursor.nextset.return_value = False
        calls = []

        def execute(cur, sql):
            calls.append(sql)
            if "bad" in sql:
                raise pyodbc.Error("42000", "Syntax error, Line 2")
            return 0, []

        sql = "SELECT 1;\nGO\nSELECT bad;\nGO\nSELECT 2;"
        with patch("sql_executor.execute_query", side_effect=execute):
            result = query_preview_worker.execute_preview_batches(cursor, sql, 1000, None)
        self.assertEqual(calls, ["SELECT 1;\n", "SELECT bad;\n", "SELECT 2;"])
        self.assertEqual([item["rows"] for item in result["result_sets"]], [[["1"]], [["2"]]])
        self.assertEqual(result["error_count"], 1)
        self.assertIn("bloque 2 (líneas 3-3", "\n".join(result["messages"]))
        self.assertIn("Syntax error, Line 2", "\n".join(result["messages"]))

    def test_fetch_error_preserves_unpublished_rows_and_continues(self):
        import pyodbc
        cursor = MagicMock()
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.side_effect = [(1,), (2,), pyodbc.Error("failure"), (3,), None]
        with patch("sql_executor.execute_query", return_value=(0, [])):
            result = query_preview_worker.execute_preview_batches(
                cursor, "SELECT 1;\nGO\nSELECT 2;", 1000, None)
        self.assertEqual([item["rows"] for item in result["result_sets"]],
                         [[["1"], ["2"]], [["3"]]])
        self.assertTrue(result["result_sets"][0]["truncated"])
        self.assertFalse(result["result_sets"][1]["truncated"])

    def test_single_invalid_batch_is_not_replayed_or_split(self):
        import pyodbc
        cursor = MagicMock()
        sql = "SELECT 1;\nsp_helpindex 't';"
        with patch("sql_executor.execute_query", side_effect=pyodbc.Error("syntax")) as execute:
            result = query_preview_worker.execute_preview_batches(cursor, sql, 1000, None)
        execute.assert_called_once_with(cursor, sql)
        self.assertEqual(result["error_count"], 1)
        self.assertEqual(result["result_sets"], [])

    def test_nextset_error_keeps_completed_result_and_driver_detail(self):
        import pyodbc
        cursor = MagicMock()
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.side_effect = [(1,), None]
        cursor.nextset.side_effect = pyodbc.Error("late failure")
        with patch("sql_executor.execute_query", return_value=(0, [])):
            result = query_preview_worker.execute_preview_batches(
                cursor, "SELECT 1; SELECT 2;", 1000, None)
        self.assertEqual(result["result_sets"][0]["rows"], [["1"]])
        self.assertFalse(result["result_sets"][0]["truncated"])
        self.assertIn("late failure", "\n".join(result["messages"]))

    def test_transition_limit_stops_long_batches(self):
        cursor = MagicMock()
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.return_value = None
        cursor.messages = []
        cursor.nextset.side_effect = [True] * 150 + [False]
        result = fetch_result_sets(cursor, set_limit=1000)
        self.assertIn("100 transiciones", result["stopped"])
        cursor.cancel.assert_called_once_with()

    def test_fetch_reports_transition_count(self):
        cursor = MagicMock()
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.return_value = None
        cursor.messages = []
        cursor.nextset.side_effect = [True] * 5 + [False]
        seen = []
        result = fetch_result_sets(cursor, set_limit=1000,
                                   on_progress=lambda payload: seen.append(payload["transitions"]))
        self.assertEqual(result["transitions"], 5)
        self.assertEqual(result["stopped"], "")
        self.assertEqual(len(result["result_sets"]), 6)
        self.assertTrue(seen)
        self.assertEqual(seen[-1], 5)

    def test_execute_batches_accumulates_transitions(self):
        cursor = MagicMock()
        cursor.description = None
        cursor.rowcount = 5
        cursor.messages = []
        cursor.nextset.side_effect = [True] * 3 + [False]
        with patch("sql_executor.execute_query", return_value=(0, [])):
            result = query_preview_worker.execute_preview_batches(
                cursor, "SELECT 1", 1000, None, transitions_limit=200)
        self.assertEqual(result["transitions"], 3)
        self.assertEqual(result["stopped"], "")

    def test_custom_transition_limit_allows_more_sets(self):
        cursor = MagicMock()
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.return_value = None
        cursor.messages = []
        cursor.nextset.side_effect = [True] * 150 + [False]
        result = fetch_result_sets(cursor, set_limit=1000, transitions_limit=200)
        self.assertEqual(result["stopped"], "")
        self.assertEqual(len(result["result_sets"]), 151)

    def test_global_result_limit_stops_before_next_block(self):
        cursor = MagicMock()
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.side_effect = [(1,), None, (2,), None]
        with patch("sql_executor.execute_query", return_value=(0, [])) as execute, \
             patch.object(query_preview_worker, "MAX_RESULT_SETS", 1):
            result = query_preview_worker.execute_preview_batches(
                cursor, "SELECT 1;\nGO\nSELECT 2;", 1000, None)
        execute.assert_called_once()
        self.assertEqual(len(result["result_sets"]), 1)
        self.assertIn("quedan bloques sin ejecutar", result["stopped"])

    def test_disk_verifies_textsize_before_executing_user_select(self):
        for size in (16384, 2147483647):
            connection = MagicMock()
            cursor = connection.cursor.return_value
            cursor.fetchone.side_effect = [(size,), None]
            request = dict(self.request, operation="disk", path="unused",
                           disk_bytes=0, disk_rows=0)
            with patch("sql_executor.get_database_token"), \
                 patch("sql_executor.create_connection", return_value=connection), \
                 patch.object(query_preview_worker, "capture_to_disk") as capture:
                if size == 16384:
                    query_preview_worker.execute_preview(request)
                    self.assertEqual(capture.call_args.kwargs["text_size"], 16384)
                    self.assertEqual(cursor.execute.call_args.args[0], request["query"])
                else:
                    with self.assertRaisesRegex(ValueError, "no confirmo"):
                        query_preview_worker.execute_preview(request)
                    capture.assert_not_called()
                    self.assertEqual(cursor.execute.call_args.args[0], "SELECT @@TEXTSIZE")

    def run_worker(self, cursor):
        connection = MagicMock()
        connection.cursor.return_value = cursor
        with patch("sql_executor.get_database_token"), \
                patch("sql_executor.create_connection", return_value=connection), \
                patch("sql_executor.execute_query", return_value=(0, [])) as execute:
            result = query_preview_worker.execute_preview(self.request)
        execute.assert_called_once_with(cursor, self.request["query"])
        cursor.execute.assert_called_once_with(f"SET TEXTSIZE {TEXT_SIZE}")
        self.assertEqual(connection.timeout, 30)
        connection.close.assert_called_once()
        cursor.close.assert_called_once()
        return result

    def test_large_standalone_preview_cancels_without_draining_and_closes(self):
        generated = GeneratedCursor(1_000_000)
        cursor = MagicMock()
        cursor.description = generated.description
        cursor.rowcount = -1
        cursor.fetchone.side_effect = generated.fetchone
        cursor.nextset.return_value = False
        result = self.run_worker(cursor)
        self.assertEqual(len(result["result_sets"][0]["rows"]), MAX_ROWS)
        cursor.nextset.assert_not_called()
        cursor.cancel.assert_called_once()
        cursor.fetchall.assert_not_called()

    def test_small_preview_does_not_cancel(self):
        cursor = MagicMock()
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.side_effect = [(1,), None]
        cursor.nextset.return_value = False
        self.run_worker(cursor)
        cursor.cancel.assert_not_called()

    def test_dml_before_select_and_dml_without_rows(self):
        for has_select in (True, False):
            cursor = MagicMock()
            cursor.description = None
            cursor.rowcount = 7

            def nextset():
                if cursor.description:
                    return False
                cursor.description = [("id",)] if has_select else None
                cursor.rowcount = -1
                return has_select

            cursor.nextset.side_effect = nextset
            cursor.fetchone.side_effect = [(1,), None]
            result = self.run_worker(cursor)
            self.assertEqual(result["result_sets"][0]["rows"] if has_select else [],
                             [["1"]] if has_select else [])
            if not has_select:
                self.assertEqual(result["affected_rows"], 7)

    def test_error_closes_cursor_and_connection_without_reexecution(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value
        cursor.description = [("id",)]
        cursor.rowcount = -1
        cursor.fetchone.side_effect = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")
        with patch("sql_executor.get_database_token"), \
                patch("sql_executor.create_connection", return_value=connection), \
                patch("sql_executor.execute_query", return_value=(0, [])) as execute:
            with self.assertRaises(UnicodeDecodeError):
                query_preview_worker.execute_preview(self.request)
        execute.assert_called_once()
        cursor.close.assert_called_once()
        connection.close.assert_called_once()

    def test_memory_watchdog_stops_process_with_explicit_error(self):
        usage = MagicMock()
        usage.ru_maxrss = 300 * 1024 * 1024 if sys.platform == "darwin" else 300 * 1024
        with patch.object(query_preview_worker.resource, "getrusage", return_value=usage), \
                patch.object(query_preview_worker.os, "_exit", side_effect=SystemExit(3)), \
                contextlib.redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit):
                query_preview_worker.watch_memory()
        self.assertIn("256 MiB", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
