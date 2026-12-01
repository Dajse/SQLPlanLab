import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config_manager import ConfigManager  # noqa: E402

SAMPLE_SH = """#!/usr/bin/env bash
# Comentario de cabecera: no tocar
QUERYS_DIR="Querys"

SQL_SERVERS=(
  "DEV|LOCAL-Dev|localhost|master|00000000-0000-0000-0000-000000000000|rsg-local-dev",
  "CERT|Mi-Cert|srv-cert.database.windows.net|mydb|11111111-1111-1111-1111-111111111111|rg-cert",
)

DEFAULT_SERVER_ALIAS="LOCAL-Dev"
DEFAULT_DATABASE="master"
RESULTS_DIR="Results"
"""

VALID = {"env": "PROD", "alias": "Nuevo-Srv",
         "host": "srv-prod.database.windows.net", "database": "ventas",
         "subscription": "22222222-2222-2222-2222-222222222222",
         "resource_group": "rg-prod"}


def read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def fixture(extra=""):
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "config.sh")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(SAMPLE_SH + extra)
    return tmp, path


class ServerConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.sh = fixture()
        self.cm = ConfigManager()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_servers_and_defaults(self):
        data = self.cm.load_servers_from_config_sh(self.sh)
        self.assertEqual([s["alias"] for s in data["servers"]], ["LOCAL-Dev", "Mi-Cert"])
        self.assertEqual(data["default_alias"], "LOCAL-Dev")
        self.assertEqual(data["default_database"], "master")

    def test_add_preserves_rest_of_file(self):
        before = read_text(self.sh)
        saved = self.cm.add_server_to_config_sh(dict(VALID), self.sh)
        self.assertEqual(saved["env"], "PROD")
        after = read_text(self.sh)
        for line in ('# Comentario de cabecera: no tocar', 'QUERYS_DIR="Querys"',
                     'RESULTS_DIR="Results"', 'DEFAULT_SERVER_ALIAS="LOCAL-Dev"'):
            self.assertIn(line, after)
        self.assertEqual(after.count("SQL_SERVERS=("), 1)
        aliases = [s["alias"] for s in self.cm.current_config_sh_servers(self.sh)]
        self.assertEqual(aliases, ["LOCAL-Dev", "Mi-Cert", "Nuevo-Srv"])
        self.assertNotEqual(before, after)

    def test_add_rejects_duplicates_case_insensitive(self):
        before = read_text(self.sh)
        entry = dict(VALID, alias="mi-cert")
        with self.assertRaises(ValueError):
            self.cm.add_server_to_config_sh(entry, self.sh)
        self.assertEqual(read_text(self.sh), before)

    def test_add_rejects_invalid_and_injection(self):
        bad_entries = [
            dict(VALID, env="QA"),
            dict(VALID, alias=""),
            dict(VALID, alias='x"; echo pwn; echo "'),
            dict(VALID, alias="a`b"),
            dict(VALID, alias="a$b"),
            dict(VALID, alias="a|b"),
            dict(VALID, host="h; rm -rf /"),
            dict(VALID, host="con espacios"),
            dict(VALID, host=""),
            dict(VALID, database="db;USE otro"),
            dict(VALID, database="[brackets]"),
            dict(VALID, resource_group="rg."),
            dict(VALID, alias="x" * 65),
        ]
        for entry in bad_entries:
            with self.assertRaises(ValueError, msg=str(entry)):
                self.cm.add_server_to_config_sh(entry, self.sh)
        aliases = [s["alias"] for s in self.cm.current_config_sh_servers(self.sh)]
        self.assertEqual(aliases, ["LOCAL-Dev", "Mi-Cert"])

    def test_update_rename_and_fields(self):
        saved = self.cm.update_server_in_config_sh(
            "local-dev", dict(VALID, alias="Local2", host="otro.database.windows.net"),
            self.sh)
        self.assertEqual(saved["alias"], "Local2")
        aliases = [s["alias"] for s in self.cm.current_config_sh_servers(self.sh)]
        self.assertEqual(aliases, ["Local2", "Mi-Cert"])
        with self.assertRaises(ValueError):
            self.cm.update_server_in_config_sh("Local2", dict(VALID, alias="MI-CERT"), self.sh)
        with self.assertRaises(ValueError):
            self.cm.update_server_in_config_sh("NoExiste", dict(VALID), self.sh)

    def test_remove_and_missing(self):
        removed = self.cm.remove_server_from_config_sh("MI-CERT", self.sh)
        self.assertEqual(removed["alias"], "Mi-Cert")
        self.assertEqual([s["alias"] for s in self.cm.current_config_sh_servers(self.sh)],
                         ["LOCAL-Dev"])
        with self.assertRaises(ValueError):
            self.cm.remove_server_from_config_sh("Mi-Cert", self.sh)

    def test_set_default(self):
        default = self.cm.set_default_server_in_config_sh("mi-cert", None, self.sh)
        self.assertEqual(default, {"alias": "Mi-Cert", "database": "mydb"})
        content = read_text(self.sh)
        self.assertIn('DEFAULT_SERVER_ALIAS="Mi-Cert"', content)
        self.assertIn('DEFAULT_DATABASE="mydb"', content)
        with self.assertRaises(ValueError):
            self.cm.set_default_server_in_config_sh("Falta", None, self.sh)

    def test_missing_defaults_are_appended(self):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "config.sh")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('SQL_SERVERS=(\n  "DEV|A|localhost|master|||"\n)\n')
            default = self.cm.set_default_server_in_config_sh("a", "master", path)
            self.assertEqual(default, {"alias": "A", "database": "master"})
            content = read_text(path)
            self.assertIn('DEFAULT_SERVER_ALIAS="A"', content)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_missing_block_or_file(self):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "config.sh")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('DEFAULT_SERVER_ALIAS="X"\n')
            with self.assertRaises(ValueError):
                self.cm.add_server_to_config_sh(dict(VALID), path)
            with self.assertRaises(ValueError):
                self.cm.add_server_to_config_sh(dict(VALID), os.path.join(tmp, "nope.sh"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
