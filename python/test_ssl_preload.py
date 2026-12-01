import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ssl_preload  # noqa: E402
from ssl_preload import ensure_driver_ssl  # noqa: E402

IS_DARWIN = sys.platform == "darwin"


class SslPreloadTests(unittest.TestCase):
    def setUp(self):
        self._saved = ssl_preload._RESULT
        ssl_preload._RESULT = None

    def tearDown(self):
        ssl_preload._RESULT = self._saved

    def test_empty_candidates_never_raise(self):
        self.assertFalse(ensure_driver_ssl(candidates=[]))

    def test_non_darwin_returns_false_without_touching_loader(self):
        with patch.object(sys, "platform", "win32"):
            self.assertFalse(ensure_driver_ssl())

    @unittest.skipUnless(IS_DARWIN, "solo macOS")
    def test_preload_makes_versioned_lookup_reuse_image(self):
        self.assertTrue(ensure_driver_ssl())
        mode = getattr(ctypes, "RTLD_GLOBAL", 8)
        first = ctypes.CDLL("libssl.3.dylib", mode=mode)
        second = ctypes.CDLL("libssl.dylib", mode=mode)
        self.assertEqual(first._handle, second._handle)

    @unittest.skipUnless(IS_DARWIN, "solo macOS")
    def test_result_is_cached_per_process(self):
        self.assertTrue(ensure_driver_ssl())
        self.assertTrue(ensure_driver_ssl(candidates=[]))

    def test_connector_modules_import_with_preload(self):
        import azure_sql_connector  # noqa: F401
        import sql_executor  # noqa: F401


if __name__ == "__main__":
    unittest.main()
