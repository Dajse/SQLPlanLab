"""Reintento de conexión ante fallos transitorios de login (p. ej. HYT00).

Cubre el caso real: el primer preview tras abrir la app falla con
"HYT00 Login timeout expired" y el segundo intento funciona porque la
ruta ya está caliente. La conexión debe reintentar esos fallos en vez
de devolver el error al primer intento.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pyodbc  # noqa: E402

import sql_executor  # noqa: E402


def _hyt00():
    return pyodbc.Error("HYT00", "[HYT00] [Microsoft][ODBC Driver 18 for SQL Server]"
                                "Login timeout expired (0) (SQLDriverConnect)")


def _auth_failed():
    return pyodbc.Error("28000", "[28000] [Microsoft][ODBC Driver 18 for SQL Server]"
                                 "Login failed for user (0) (SQLDriverConnect)")


def _db_unavailable():
    return pyodbc.Error(
        "HY000",
        "[HY000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]"
        "Database 'djserver-01' on server 'dj-server01.database.windows.net' "
        "is not currently available. Please retry the connection later. "
        "(40613) (SQLDriverConnect)")


def _invalid_object():
    return pyodbc.Error(
        "HY000",
        "[HY000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]"
        "Invalid object name 'dbo.NoExiste'. (208) (SQLExecDirectW)")


class ConnectRetryTests(unittest.TestCase):
    def _connect(self, *args, **kwargs):
        return sql_executor.create_connection("srv.database.windows.net", "db",
                                              ("tok", 0), attempts=3, retry_delay=0.01)

    def test_transient_login_timeout_retries_and_succeeds(self):
        fake_conn = mock.Mock()
        with mock.patch.object(sql_executor.pyodbc, "connect",
                               side_effect=[_hyt00(), fake_conn]) as connect, \
             mock.patch.object(sql_executor.time, "sleep") as sleep:
            conn = self._connect()
        self.assertIs(conn, fake_conn)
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

    def test_persistent_transient_error_raises_after_all_attempts(self):
        with mock.patch.object(sql_executor.pyodbc, "connect",
                               side_effect=_hyt00()) as connect, \
             mock.patch.object(sql_executor.time, "sleep"):
            with self.assertRaises(pyodbc.Error):
                self._connect()
        self.assertEqual(connect.call_count, 3)

    def test_azure_db_unavailable_retries_and_succeeds(self):
        fake_conn = mock.Mock()
        with mock.patch.object(sql_executor.pyodbc, "connect",
                               side_effect=[_db_unavailable(), fake_conn]) as connect, \
             mock.patch.object(sql_executor.time, "sleep") as sleep:
            conn = self._connect()
        self.assertIs(conn, fake_conn)
        self.assertEqual(connect.call_count, 2)
        self.assertEqual(sleep.call_count, 1)

    def test_other_hy000_does_not_retry(self):
        with mock.patch.object(sql_executor.pyodbc, "connect",
                               side_effect=_invalid_object()) as connect, \
             mock.patch.object(sql_executor.time, "sleep") as sleep:
            with self.assertRaises(pyodbc.Error):
                self._connect()
        self.assertEqual(connect.call_count, 1)
        self.assertEqual(sleep.call_count, 0)


if __name__ == "__main__":
    unittest.main()
