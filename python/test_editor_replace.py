import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from sql_editor import SqlEditor  # noqa: E402


class ReplaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def make_editor(self, text):
        editor = SqlEditor()
        editor.setPlainText(text)
        return editor

    def test_replace_current_replaces_exact_selection(self):
        editor = self.make_editor("SELECT a, a FROM t")
        self.assertTrue(editor.find_text("a"))
        self.assertTrue(editor.replace_current("a", "b"))
        self.assertEqual(editor.toPlainText(), "SELECT b, a FROM t")

    def test_replace_current_ignores_non_matching_selection(self):
        editor = self.make_editor("SELECT a FROM t")
        self.assertTrue(editor.find_text("SELECT"))
        self.assertFalse(editor.replace_current("a", "b"))
        self.assertEqual(editor.toPlainText(), "SELECT a FROM t")

    def test_replace_current_empty_find(self):
        editor = self.make_editor("SELECT a FROM t")
        editor.find_text("a")
        self.assertFalse(editor.replace_current("", "b"))
        self.assertEqual(editor.toPlainText(), "SELECT a FROM t")

    def test_replace_all_counts_and_replaces(self):
        editor = self.make_editor("aXaXa")
        self.assertEqual(editor.replace_all("a", "b"), 3)
        self.assertEqual(editor.toPlainText(), "bXbXb")

    def test_replace_uses_same_matching_as_find(self):
        # QTextDocument.find es case-insensitive por defecto; reemplazar lo respeta.
        editor = self.make_editor("Select select SELECT")
        self.assertTrue(editor.find_text("select"))
        self.assertEqual(editor.replace_all("select", "s"), 3)
        self.assertEqual(editor.toPlainText(), "s s s")

    def test_replace_all_is_single_undo_step(self):
        editor = self.make_editor("uno dos uno")
        self.assertEqual(editor.replace_all("uno", "tres"), 2)
        self.assertEqual(editor.toPlainText(), "tres dos tres")
        editor.document().undo()
        self.assertEqual(editor.toPlainText(), "uno dos uno")

    def test_replace_all_empty_find(self):
        editor = self.make_editor("abc")
        self.assertEqual(editor.replace_all("", "x"), 0)
        self.assertEqual(editor.toPlainText(), "abc")

    def test_replace_all_find_inside_replacement_terminates(self):
        editor = self.make_editor("a a")
        self.assertEqual(editor.replace_all("a", "aa"), 2)
        self.assertEqual(editor.toPlainText(), "aa aa")

    def test_replace_all_with_empty_replacement_deletes(self):
        editor = self.make_editor("a,b,a")
        self.assertEqual(editor.replace_all(",", ""), 2)
        self.assertEqual(editor.toPlainText(), "aba")

    def test_replace_all_no_match(self):
        editor = self.make_editor("SELECT 1")
        self.assertEqual(editor.replace_all("zzz", "y"), 0)
        self.assertEqual(editor.toPlainText(), "SELECT 1")

    def test_replace_current_then_find_next(self):
        editor = self.make_editor("a a a")
        self.assertTrue(editor.find_text("a"))
        self.assertTrue(editor.replace_current("a", "b"))
        self.assertTrue(editor.find_text("a"))
        self.assertEqual(editor.toPlainText(), "b a a")
        self.assertEqual(editor.textCursor().selectedText(), "a")


if __name__ == "__main__":
    unittest.main()
