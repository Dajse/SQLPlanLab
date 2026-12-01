"""Autenticación SQL Server (usuario/contraseña) además de Azure CLI.

Contrato:
- sql_executor construye conexión UID/PWD con el mismo reintento
  transitorio que el login con token; 28000 no se reintenta.
- El worker usa la conexión SQL cuando el request trae
  auth_method="sql"; si no, sigue con el token de Azure CLI.
- El diálogo de conexión ofrece ambos métodos; la contraseña vive solo
  en memoria (current_connection) y jamás se muestra ni se copia.
"""
import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pyodbc  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sql_executor  # noqa: E402


def _hyt00():
    return pyodbc.Error("HYT00", "[HYT00] [Microsoft][ODBC Driver 18 for SQL Server]"
                                 "Login timeout expired (0) (SQLDriverConnect)")


def _auth_failed():
    return pyodbc.Error("28000", "[28000] [Microsoft][ODBC Driver 18 for SQL Server]"
                                 "Login failed for user (0) (SQLDriverConnect)")


class BuildConnectionStringTests(unittest.TestCase):
    def test_sql_auth_string_uses_uid_pwd_without_token(self):
        conn_str = sql_executor.build_connection_string_sql(
            "srv.database.windows.net", "db", "mi_usuario", "s3cr3t")
        self.assertIn("UID=mi_usuario;", conn_str)
        self.assertIn("PWD=s3cr3t;", conn_str)
        self.assertIn("Server=tcp:srv.database.windows.net,1433;", conn_str)
        self.assertNotIn("1256", conn_str)

    def test_blank_user_or_password_is_rejected(self):
        with self.assertRaises(ValueError):
            sql_executor.build_connection_string_sql("srv", "db", "", "x")
        with self.assertRaises(ValueError):
            sql_executor.build_connection_string_sql("srv", "db", "u", "")


class SqlAuthRetryTests(unittest.TestCase):
    def _connect(self, *args, **kwargs):
        kwargs.setdefault("attempts", 3)
        kwargs.setdefault("retry_delay", 0.01)
        return sql_executor.create_sql_auth_connection(
            "srv.database.windows.net", "db", "u", "p", *args, **kwargs)

    def test_transient_login_timeout_retries_and_succeeds(self):
        fake_conn = mock.Mock()
        with mock.patch.object(sql_executor.pyodbc, "connect",
                               side_effect=[_hyt00(), fake_conn]) as connect, \
             mock.patch.object(sql_executor.time, "sleep") as sleep:
            self.assertIs(self._connect(), fake_conn)
        self.assertEqual(connect.call_count, 2)
        self.assertEqual(sleep.call_count, 1)

    def test_auth_error_does_not_retry(self):
        with mock.patch.object(sql_executor.pyodbc, "connect",
                               side_effect=_auth_failed()) as connect, \
             mock.patch.object(sql_executor.time, "sleep") as sleep:
            with self.assertRaises(pyodbc.Error):
                self._connect()
        self.assertEqual(connect.call_count, 1)
        self.assertEqual(sleep.call_count, 0)


class WorkerSqlAuthTests(unittest.TestCase):
    def _request(self, **overrides):
        request = {"alias": "dj", "host": "srv.database.windows.net",
                   "database": "db", "timeout": 5,
                   "query": "SELECT COUNT_BIG(*) AS total FROM t",
                   "operation": "count"}
        request.update(overrides)
        return request

    def test_sql_auth_uses_password_connection_without_token(self):
        import query_preview_worker
        fake_cursor = mock.Mock()
        fake_cursor.fetchone.side_effect = [(5,), None]
        fake_cursor.nextset.return_value = False
        fake_conn = mock.Mock()
        fake_conn.cursor.return_value = fake_cursor
        with mock.patch.object(sql_executor, "create_sql_auth_connection",
                               return_value=fake_conn) as sql_connect, \
             mock.patch.object(sql_executor, "get_database_token") as token:
            result = query_preview_worker.execute_preview(self._request(
                auth_method="sql", sql_user="u", sql_password="p"))
        self.assertEqual(result, {"total_rows": 5})
        sql_connect.assert_called_once_with("srv.database.windows.net", "db", "u", "p")
        token.assert_not_called()

    def test_sql_auth_requires_user(self):
        import query_preview_worker
        with self.assertRaises(ValueError):
            query_preview_worker.execute_preview(self._request(
                auth_method="sql", sql_user="", sql_password="p"))

    def test_default_still_uses_azure_cli_token(self):
        import query_preview_worker
        fake_cursor = mock.Mock()
        fake_cursor.fetchone.side_effect = [(5,), None]
        fake_cursor.nextset.return_value = False
        fake_conn = mock.Mock()
        fake_conn.cursor.return_value = fake_cursor
        with mock.patch.object(sql_executor, "create_connection",
                               return_value=fake_conn), \
             mock.patch.object(sql_executor, "get_database_token",
                               return_value=("tok", 0)) as token, \
             mock.patch.object(sql_executor, "create_sql_auth_connection") as sql_connect:
            result = query_preview_worker.execute_preview(self._request())
        self.assertEqual(result, {"total_rows": 5})
        token.assert_called_once_with()
        sql_connect.assert_not_called()


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as home, \
        mock.patch.dict(os.environ, {"HOME": home}):
    app_module = importlib.import_module("app")

from PyQt6.QtWidgets import QApplication  # noqa: E402


class DialogSqlAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])
        cls.app_module = app_module

    def _dialog(self):
        config = mock.Mock()
        config.load_servers_from_config_sh.return_value = {
            "servers": [{"alias": "dj", "host": "srv.database.windows.net",
                         "database": "db", "env": "DEV", "subscription": "s",
                         "resource_group": "r"}],
            "default_alias": "dj", "default_database": "db",
        }
        return self.app_module.ServerConnectionDialog(config)

    def test_defaults_to_azure_cli_without_password_fields(self):
        dialog = self._dialog()
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.auth_combo.currentData(), "azure")
        self.assertTrue(dialog.sql_user_input.isHidden())
        self.assertTrue(dialog.sql_password_input.isHidden())
        dialog.on_connect()
        self.assertIsNotNone(dialog.result_data)
        self.assertEqual(dialog.result_data.get("auth_method"), "azure")
        self.assertNotIn("sql_password", dialog.result_data)

    def test_sql_auth_collects_user_and_password_in_memory_only(self):
        dialog = self._dialog()
        self.addCleanup(dialog.close)
        dialog.auth_combo.setCurrentIndex(
            dialog.auth_combo.findData("sql"))
        self.assertFalse(dialog.sql_user_input.isHidden())
        self.assertFalse(dialog.sql_password_input.isHidden())
        dialog.sql_user_input.setText("mi_usuario")
        dialog.sql_password_input.setText("s3cr3t")
        dialog.on_connect()
        self.assertEqual(dialog.result_data.get("auth_method"), "sql")
        self.assertEqual(dialog.result_data.get("sql_user"), "mi_usuario")
        self.assertEqual(dialog.result_data.get("sql_password"), "s3cr3t")

    def test_details_never_show_password_but_show_method_and_user(self):
        app = self.app_module
        rows = dict(app.CloudSqlOpsApp.connection_detail_rows(SimpleNamespace(
            current_connection={"alias": "dj", "host": "h", "database": "d",
                                "env": "DEV", "auth_method": "sql",
                                "sql_user": "mi_usuario",
                                "sql_password": "s3cr3t"})))
        values = " ".join(rows.values())
        self.assertNotIn("s3cr3t", values)
        self.assertIn("sql", values)
        self.assertIn("mi_usuario", values)


if __name__ == "__main__":
    unittest.main()
