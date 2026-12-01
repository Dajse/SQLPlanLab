import json
import unittest
from unittest.mock import MagicMock, patch

from database_metadata import fetch_metadata, PAGE_SIZE
from query_count import suggest_count_query, validate_count_query
from query_preview_worker import execute_preview
from result_preview import MAX_BYTES, MAX_CELLS, MAX_ROWS, fetch_result_sets


class MultiCursor:
    def __init__(self, sets):
        self.sets = sets
        self.index = 0
        self.position = 0
        self.messages = []
        self.cancelled = False
        self.calls = 0

    @property
    def description(self):
        columns, count, _ = self.sets[self.index]
        return [(f"col{i}",) for i in range(columns)] if columns else None

    @property
    def rowcount(self):
        return 7 if self.description is None else -1

    def fetchone(self):
        self.calls += 1
        columns, count, size = self.sets[self.index]
        if self.position >= count:
            return None
        self.position += 1
        return tuple(f"{self.position:06d}" + "x" * size for _ in range(columns))

    def nextset(self):
        if self.index + 1 >= len(self.sets):
            return False
        self.index += 1
        self.position = 0
        return True

    def cancel(self):
        self.cancelled = True


class MultiPreviewTests(unittest.TestCase):
    def test_truncated_first_set_does_not_hide_second(self):
        cursor = MultiCursor([(1, 10_000_000, 0), (0, 0, 0), (2, 3, 0)])
        result = fetch_result_sets(cursor, ["PRINT message"])
        first, second = result["result_sets"]
        self.assertEqual(len(first["rows"]), MAX_ROWS)
        self.assertIsNone(first["total_rows"])
        self.assertEqual(second["total_rows"], 3)
        self.assertEqual(result["affected_rows"], 7)
        self.assertEqual(result["messages"], ["PRINT message"])
        self.assertLess(cursor.calls, 1010)
        self.assertFalse(cursor.cancelled)

    def test_global_cell_budget_not_multiplied_by_results(self):
        cursor = MultiCursor([(100, 1_000_000, 0)] * 10)
        result = fetch_result_sets(cursor)
        cells = sum(len(preview["rows"]) * len(preview["columns"])
                    for preview in result["result_sets"])
        self.assertLessEqual(cells, MAX_CELLS)
        self.assertTrue(result["stopped"])
        self.assertTrue(cursor.cancelled)

    def test_global_byte_budget_not_multiplied_by_results(self):
        cursor = MultiCursor([(20, 1_000_000, 4090)] * 10)
        result = fetch_result_sets(cursor)
        self.assertLessEqual(sum(preview["bytes"] for preview in result["result_sets"]),
                             MAX_BYTES)
        self.assertLess(len(json.dumps(result).encode()), MAX_BYTES + 1024 * 1024)

    def test_empty_sets_and_result_count_limit(self):
        cursor = MultiCursor([(1, 0, 0)] * 30)
        result = fetch_result_sets(cursor)
        self.assertEqual(len(result["result_sets"]), 20)
        self.assertTrue(result["stopped"])
        self.assertEqual(result["result_sets"][0]["total_rows"], 0)

    def test_messages_are_bounded_even_with_large_unicode_values(self):
        result = fetch_result_sets(MultiCursor([(1, 0, 0)]),
                                   ["\U0001f600" * 100_000] * 1000)
        self.assertEqual(len(result["messages"]), 100)
        self.assertTrue(all(len(message) <= 1024 for message in result["messages"]))
        self.assertLess(len(json.dumps(result, ensure_ascii=False).encode("utf-8")),
                        1024 * 1024)


class CountTests(unittest.TestCase):
    def test_suggest_preserves_filters_and_removes_top_level_order(self):
        sql = "SELECT * FROM dbo.Items WHERE status = 'ORDER BY' ORDER BY id;"
        count = suggest_count_query(sql)
        self.assertEqual(count, "SELECT COUNT_BIG(*) AS total\nFROM dbo.Items WHERE status = 'ORDER BY'")
        self.assertEqual(validate_count_query(count), count)

    def test_never_reexecute_writes_batches_or_ambiguous_counts(self):
        sqls = [
            "DELETE FROM t; SELECT * FROM t",
            "EXEC dbo.Report",
            "SELECT * INTO backup FROM t",
            "SELECT DISTINCT id FROM t",
            "SELECT TOP 5 * FROM t",
            "SELECT COUNT(*) FROM t",
            "SELECT id FROM t GROUP BY id",
            "SELECT * FROM t UNION SELECT * FROM x",
            "WITH c AS (SELECT * FROM t) SELECT * FROM c",
            "SELECT 1",
        ]
        for sql in sqls:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                suggest_count_query(sql)

    def test_validate_count_rejects_extra_sql_and_literals(self):
        for sql in (
            "SELECT COUNT_BIG(*) FROM t; DELETE FROM t",
            "SELECT 'COUNT_BIG(*)' FROM t",
            "SELECT COUNT_BIG(*) INTO backup FROM t",
            "SELECT COUNT_BIG(*) FROM t GROUP BY id",
            "SELECT COUNT_BIG(*) FROM t UNION SELECT 1",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                validate_count_query(sql)
        self.assertEqual(validate_count_query("SELECT COUNT_BIG(*) FROM t WHERE x='DELETE'"),
                         "SELECT COUNT_BIG(*) FROM t WHERE x='DELETE'")

    def test_count_worker_fetches_scalar_without_fetchall(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value
        cursor.fetchone.side_effect = [(12_000_000,), None]
        cursor.nextset.return_value = False
        request = {"alias": "Azure", "host": "host", "database": "db", "timeout": 30,
                   "operation": "count", "query": "SELECT COUNT_BIG(*) FROM dbo.Items"}
        with patch("sql_executor.get_database_token"), \
                patch("sql_executor.create_connection", return_value=connection):
            result = execute_preview(request)
        self.assertEqual(result["total_rows"], 12_000_000)
        cursor.fetchall.assert_not_called()
        cursor.execute.assert_called_once_with(request["query"])
        connection.close.assert_called_once()


class MetadataTests(unittest.TestCase):
    def test_metadata_is_paged_and_parameterized(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = [(i, "dbo", f"table{i}", "U") for i in range(1, 202)]
        result = fetch_metadata(cursor, {"category": "tables", "after": ["", "", 0]})
        self.assertEqual(len(result["items"]), PAGE_SIZE)
        self.assertTrue(result["has_more"])
        self.assertEqual(result["after"], ["table200", "dbo", 200])
        cursor.fetchmany.assert_called_once_with(201)
        self.assertEqual(cursor.execute.call_args.args[1], ("U", "", "", "", "", "", 0))
        self.assertIn("ORDER BY o.name", cursor.execute.call_args.args[0])

    def test_columns_use_object_id_and_page_key(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = [(1, "ID", "int", 4, False)]
        result = fetch_metadata(cursor, {"category": "columns", "object_id": 55, "after": 0})
        self.assertEqual(cursor.execute.call_args.args[1], (55, 0))
        self.assertFalse(result["has_more"])


if __name__ == "__main__":
    unittest.main()
