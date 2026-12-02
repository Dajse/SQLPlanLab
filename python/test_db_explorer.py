"""Explorador de objetos: orden alfabetico en servidor, filtro y agrupacion."""
import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as _home, \
        mock.patch.dict(os.environ, {"HOME": _home}):
    app_module = importlib.import_module("app")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QTreeWidgetItem  # noqa: E402

from database_metadata import (  # noqa: E402
    CATEGORIES,
    fetch_metadata,
)
from query_preview_worker import clean_worker_stderr  # noqa: E402


def objects(rows):
    return [(i, "dbo", f"obj{i:03d}", "U") for i in rows]


class ObjectOrderingTests(unittest.TestCase):
    def test_default_orders_by_name_with_keyset(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = objects(range(1, 202))
        result = fetch_metadata(cursor, {"category": "tables", "after": ["", "", 0]})
        sql = cursor.execute.call_args.args[0]
        self.assertIn("ORDER BY o.name, s.name, o.object_id", sql)
        params = cursor.execute.call_args.args[1]
        self.assertEqual(params[0], "U")
        self.assertEqual(params[1:], ("", "", "", "", "", 0))
        self.assertEqual(len(result["items"]), 200)
        self.assertTrue(result["has_more"])
        self.assertEqual(result["after"], ["obj200", "dbo", 200])

    def test_schema_order_changes_keyset(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = objects(range(1, 3))
        fetch_metadata(cursor, {"category": "tables", "after": ["", "", 0],
                                "order": "schema"})
        sql = cursor.execute.call_args.args[0]
        self.assertIn("ORDER BY s.name, o.name, o.object_id", sql)

    def test_schema_filter_adds_predicate(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = []
        fetch_metadata(cursor, {"category": "views", "after": ["", "", 0],
                                "schema": "ventas"})
        sql = cursor.execute.call_args.args[0]
        self.assertIn("AND s.name = ?", sql)
        self.assertIn("ventas", cursor.execute.call_args.args[1])


class ClientSideFilterContractTests(unittest.TestCase):
    """El filtro es local sobre la caché: el servidor nunca recibe name_filter."""

    def test_objects_ignore_name_filter(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = []
        fetch_metadata(cursor, {"category": "tables", "after": ["", "", 0],
                                "name_filter": "pag"})
        self.assertNotIn("LIKE", cursor.execute.call_args.args[0])

    def test_columns_ignore_name_filter(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = [(1, "ID", "int", 4, False)]
        result = fetch_metadata(cursor, {"category": "columns", "object_id": 55,
                                         "after": 0, "name_filter": "id"})
        self.assertNotIn("LIKE", cursor.execute.call_args.args[0])
        self.assertFalse(result["has_more"])


class SchemasCategoryTests(unittest.TestCase):
    def test_schemas_list_ordered_by_name(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = [(i, "s%03d" % i) for i in range(1, 202)]
        result = fetch_metadata(cursor, {"category": "schemas", "after": [""]})
        sql = cursor.execute.call_args.args[0]
        self.assertIn("sys.schemas", sql)
        self.assertIn("ORDER BY s.name", sql)
        self.assertNotIn("sys.objects", sql)
        self.assertEqual(result["after"], ["s200"])
        self.assertTrue(result["has_more"])

    def test_schemas_ignore_filter(self):
        cursor = MagicMock()
        cursor.fetchmany.return_value = []
        fetch_metadata(cursor, {"category": "schemas", "after": [""],
                                "name_filter": "ven"})
        self.assertNotIn("LIKE", cursor.execute.call_args.args[0])


class CategoriesContractTests(unittest.TestCase):
    def test_known_type_categories(self):
        self.assertEqual(set(CATEGORIES), {"tables", "views", "procedures", "functions"})


FAKE_CONN = {"alias": "dj", "host": "h", "database": "d", "env": "DEV"}


class DbTreeWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tree = app_module.DatabaseTreeWidget()

    def test_tipo_roots_carry_order_without_filter(self):
        self.tree.load_database_objects(dict(FAKE_CONN))
        self.assertEqual(self.tree.topLevelItemCount(), 4)
        first = self.tree.topLevelItem(0).data(0, Qt.ItemDataRole.UserRole)
        self.assertEqual(first["category"], "tables")
        self.assertEqual(first["order"], "name")
        self.assertNotIn("name_filter", first)
        self.assertEqual(first["after"], ["", "", 0])

    def test_schema_group_builds_esquemas_root_and_loads(self):
        self.tree.load_database_objects(dict(FAKE_CONN))
        with mock.patch.object(self.tree, "request_page") as request_page:
            self.tree.set_group("schema")
        self.assertEqual(self.tree.topLevelItemCount(), 1)
        root = self.tree.topLevelItem(0)
        self.assertEqual(root.text(0), "Esquemas")
        request = root.data(0, Qt.ItemDataRole.UserRole)
        self.assertEqual(request["category"], "schemas")
        request_page.assert_called_once()

    def test_schema_node_expands_types_locally(self):
        item = QTreeWidgetItem(["ventas"])
        item.setData(0, Qt.ItemDataRole.UserRole,
                     {"category": "schema_types", "schema": "ventas",
                      "order": "schema"})
        self.tree.addTopLevelItem(item)
        with mock.patch.object(self.tree, "request_page") as request_page:
            self.tree.load_expanded_item(item)
        request_page.assert_not_called()
        self.assertEqual(item.childCount(), 4)
        child = item.child(0).data(0, Qt.ItemDataRole.UserRole)
        self.assertEqual(child["schema"], "ventas")
        self.assertEqual(child["order"], "schema")
        self.assertEqual(child["after"], ["", "", 0])

    def test_filter_applies_locally_without_server(self):
        self.tree.load_database_objects(dict(FAKE_CONN))
        parent = self.tree.topLevelItem(0)
        request = parent.data(0, Qt.ItemDataRole.UserRole)
        self.tree._finish_page(parent, request, self.tree.generation,
                               b'{"items": [[1, "dbo", "PAGOS", "U"], '
                               b'[2, "dbo", "CITAS", "U"]], "has_more": false, '
                               b'"after": ["", "", 0]}',
                               b"", [], 0)
        self.assertEqual(parent.childCount(), 2)
        with mock.patch.object(self.tree, "request_page") as request_page, \
             mock.patch.object(self.tree, "start_next_page") as start_next:
            self.tree.set_filter("cita")
        request_page.assert_not_called()
        start_next.assert_not_called()
        self.assertEqual(parent.childCount(), 1)
        self.assertEqual(parent.child(0).text(0), "dbo.CITAS")
        with mock.patch.object(self.tree, "request_page") as request_page:
            self.tree.set_filter("")
        request_page.assert_not_called()
        self.assertEqual(parent.childCount(), 2)

    def test_finish_page_ignores_protocol_lines(self):
        """stage/progress del worker no rompen el parseo (regresión Extra data)."""
        self.tree.load_database_objects(dict(FAKE_CONN))
        parent = self.tree.topLevelItem(0)
        request = parent.data(0, Qt.ItemDataRole.UserRole)
        messages = []
        self.tree.message.connect(messages.append)
        output = (b'{"stage": "connected"}\n'
                  b'{"progress": {"stage": "connected"}}\n'
                  b'\n'
                  b'{"items": [[1, "dbo", "PAGOS", "U"]], '
                  b'"has_more": false, "after": ["", "", 0]}\n')
        self.tree._finish_page(parent, request, self.tree.generation,
                               output, b"", [], 0)
        self.assertEqual(parent.childCount(), 1)
        self.assertEqual(parent.child(0).text(0), "dbo.PAGOS")
        self.assertFalse(any("Extra data" in message for message in messages))

    def test_finish_page_without_final_document_reports_retry(self):
        self.tree.load_database_objects(dict(FAKE_CONN))
        parent = self.tree.topLevelItem(0)
        request = parent.data(0, Qt.ItemDataRole.UserRole)
        messages = []
        self.tree.message.connect(messages.append)
        self.tree._finish_page(parent, request, self.tree.generation,
                               b'{"stage": "connected"}\n', b"", [], 0)
        self.assertEqual(parent.childCount(), 1)
        self.assertIn("Reintentar", parent.child(0).text(0))
        self.assertTrue(any("sin documento final" in message for message in messages))

    def test_cache_hit_serves_without_process(self):
        self.tree.load_database_objects(dict(FAKE_CONN))
        parent = self.tree.topLevelItem(0)
        request = parent.data(0, Qt.ItemDataRole.UserRole)
        self.tree._finish_page(parent, request, self.tree.generation,
                               b'{"items": [[1, "dbo", "PAGOS", "U"]], '
                               b'"has_more": false, "after": ["", "", 0]}',
                               b"", [], 0)
        self.assertEqual(parent.childCount(), 1)
        parent.takeChildren()
        with mock.patch.object(self.tree, "start_next_page") as start_next:
            self.tree.request_page(parent, dict(request))
        start_next.assert_not_called()
        self.assertIsNone(self.tree.process)
        self.assertEqual(parent.childCount(), 1)
        self.assertEqual(parent.child(0).text(0), "dbo.PAGOS")

    def test_error_shows_retry_node(self):
        self.tree.load_database_objects(dict(FAKE_CONN))
        parent = self.tree.topLevelItem(0)
        request = parent.data(0, Qt.ItemDataRole.UserRole)
        messages = []
        self.tree.message.connect(messages.append)
        self.tree._finish_page(parent, request, self.tree.generation,
                               b"", b"boom", [], 1)
        self.assertEqual(parent.childCount(), 1)
        retry = parent.child(0)
        self.assertIn("Reintentar", retry.text(0))
        self.assertTrue(any("boom" in message for message in messages))
        with mock.patch.object(self.tree, "request_page") as request_page:
            self.tree.load_more(retry, 0)
        request_page.assert_called_once()
        self.assertEqual(parent.childCount(), 0)

    def test_timeout_reports_seconds_not_stderr_noise(self):
        self.tree.load_database_objects(dict(FAKE_CONN))
        parent = self.tree.topLevelItem(0)
        request = parent.data(0, Qt.ItemDataRole.UserRole)
        messages = []
        self.tree.message.connect(messages.append)
        self.tree._on_metadata_timeout()
        self.tree._finish_page(parent, request, self.tree.generation,
                               b"", b"INFO:azure.identity:token ok", [], -1)
        self.assertTrue(any("30 s" in message for message in messages))
        self.assertFalse(any("azure.identity" in message for message in messages))
        self.assertIn("Reintentar", parent.child(0).text(0))

    def test_request_marks_loading_placeholder(self):
        self.tree.load_database_objects(dict(FAKE_CONN))
        parent = self.tree.topLevelItem(0)
        request = parent.data(0, Qt.ItemDataRole.UserRole)
        with mock.patch.object(self.tree, "start_next_page"):
            self.tree.request_page(parent, request)
        placeholders = [parent.child(i).text(0) for i in range(parent.childCount())]
        self.assertTrue(any("Cargando" in text for text in placeholders))

    def test_append_page_builds_schema_children(self):
        parent = QTreeWidgetItem(["Esquemas"])
        self.tree.addTopLevelItem(parent)
        self.tree.append_page(
            parent, {"category": "schemas", "order": "name"},
            {"items": [[7, "ventas"]], "has_more": False, "after": ["ventas"]})
        child = parent.child(0)
        self.assertEqual(child.text(0), "ventas")
        self.assertEqual(child.data(0, Qt.ItemDataRole.UserRole),
                         {"category": "schema_types", "schema": "ventas",
                          "order": "name"})


class CleanStderrTests(unittest.TestCase):
    def test_drops_azure_info_noise(self):
        text = ("INFO:azure.identity._internal.decorators:"
                "AzureCliCredential.get_token succeeded\n"
                "Traceback (most recent call last):\n"
                '  File "x.py", line 1, in <module>\n'
                "pyodbc.Error: boom\n")
        cleaned = clean_worker_stderr(text)
        self.assertNotIn("azure.identity", cleaned)
        self.assertIn("pyodbc.Error: boom", cleaned)

    def test_empty_becomes_generic(self):
        self.assertTrue(clean_worker_stderr(""))
        self.assertTrue(clean_worker_stderr("INFO:azure.identity: ok\n"))


if __name__ == "__main__":
    unittest.main()
