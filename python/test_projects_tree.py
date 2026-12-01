import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QTreeWidgetItem  # noqa: E402

from app import (ProjectTreeWidget, clean_entry_name, project_display_path,  # noqa: E402
                   safe_child_path)


def visible_texts(tree):
    seen = []
    for index in range(tree.topLevelItemCount()):
        project = tree.topLevelItem(index)
        if not project.isHidden():
            seen.append(project.text(0))
            for row in range(project.childCount()):
                child = project.child(row)
                if not child.isHidden():
                    seen.append("  " + child.text(0))
    return seen


class NameValidationTests(unittest.TestCase):
    def test_valid_names(self):
        self.assertEqual(clean_entry_name("  Mi proyecto  "), "Mi proyecto")
        self.assertEqual(clean_entry_name("a.sql"), "a.sql")

    def test_rejects_empty_long_and_paths(self):
        for bad in ("", "   ", ".", "..", "a/b", "a\\b", "../x", "x" * 101):
            with self.assertRaises(ValueError, msg=bad[:20]):
                clean_entry_name(bad)

    def test_safe_child_stays_inside_base(self):
        with tempfile.TemporaryDirectory() as base:
            path = safe_child_path(base, "proj")
            self.assertTrue(path.startswith(os.path.abspath(base) + os.sep))
            with self.assertRaises(ValueError):
                safe_child_path(base, "..")
            with self.assertRaises(ValueError):
                safe_child_path(base, "sub/dir")


class ProjectTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        (base / "projB").mkdir()
        proj_a = base / "projA"
        proj_a.mkdir()
        (proj_a / "uno.sql").write_text("SELECT 1", encoding="utf-8")
        (proj_a / "dos.sql").write_text("SELECT 2", encoding="utf-8")
        (proj_a / "notas.txt").write_text("ignorado", encoding="utf-8")
        self.tree = ProjectTreeWidget(projects_dir=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_loads_sorted_and_only_sql(self):
        self.assertEqual(self.tree.topLevelItemCount(), 2)
        self.assertEqual(self.tree.topLevelItem(0).text(0), "📁 projA")
        self.assertEqual(self.tree.topLevelItem(1).text(0), "📁 projB")
        children = [self.tree.topLevelItem(0).child(i).text(0) for i in range(2)]
        self.assertEqual(children, ["📄 dos.sql", "📄 uno.sql"])

    def test_create_project_inserts_and_selects(self):
        path, created = self.tree.create_project("  projC  ")
        self.assertTrue(created)
        self.assertTrue(os.path.isdir(path))
        self.assertEqual(self.tree.topLevelItemCount(), 3)
        self.assertEqual(self.tree.currentItem().text(0), "📁 projC")
        _, created_again = self.tree.create_project("projC")
        self.assertFalse(created_again)
        self.assertEqual(self.tree.topLevelItemCount(), 3)

    def test_create_project_rejects_escape(self):
        with self.assertRaises(ValueError):
            self.tree.create_project("../evil")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil")))

    def test_create_sql_file_never_overwrites(self):
        project = self.tree.find_project_item(os.path.join(self.tmp.name, "projB"))
        path, created = self.tree.create_sql_file(project, "nuevo")
        self.assertTrue(created)
        self.assertTrue(path.endswith(".sql"))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("SENTINEL")
        path2, created2 = self.tree.create_sql_file(project, "nuevo.sql")
        self.assertFalse(created2)
        self.assertEqual(path, path2)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "SENTINEL")

    def test_delete_file_and_project(self):
        child = self.tree.find_file_item(os.path.join(self.tmp.name, "projA", "uno.sql"))
        kind, path = self.tree.delete_item(child)
        self.assertEqual(kind, "file")
        self.assertFalse(os.path.exists(path))
        self.assertIsNone(self.tree.find_file_item(path))
        project = self.tree.find_project_item(os.path.join(self.tmp.name, "projB"))
        kind, _ = self.tree.delete_item(project)
        self.assertEqual(kind, "project")
        self.assertEqual(self.tree.topLevelItemCount(), 1)

    def test_delete_refuses_outside_and_root(self):
        outside = QTreeWidgetItem()
        outside.setData(0, Qt.ItemDataRole.UserRole, ("file", "/tmp/fuera.sql"))
        with self.assertRaises(ValueError):
            self.tree.delete_item(outside)
        root = QTreeWidgetItem()
        root.setData(0, Qt.ItemDataRole.UserRole, ("project", self.tmp.name))
        with self.assertRaises(ValueError):
            self.tree.delete_item(root)
        with self.assertRaises(ValueError):
            self.tree.delete_item(QTreeWidgetItem())

    def test_filter_and_clear(self):
        self.tree.apply_filter("uno")
        self.assertEqual(visible_texts(self.tree), ["📁 projA", "  📄 uno.sql"])
        self.tree.apply_filter("PROJB")
        self.assertEqual(visible_texts(self.tree), ["📁 projB"])
        self.tree.apply_filter("")
        self.assertEqual(len(visible_texts(self.tree)), 4)

    def test_project_item_of(self):
        child = self.tree.find_file_item(os.path.join(self.tmp.name, "projA", "dos.sql"))
        project = self.tree.find_project_item(os.path.join(self.tmp.name, "projA"))
        self.assertIs(self.tree.project_item_of(child), project)
        self.assertIs(self.tree.project_item_of(project), project)
        self.assertIsNone(self.tree.project_item_of(None))

    def test_rename_file_updates_disk_and_tree(self):
        child = self.tree.find_file_item(os.path.join(self.tmp.name, "projA", "uno.sql"))
        kind, old, new = self.tree.rename_item(child, "  consultas  ")
        self.assertEqual(kind, "file")
        self.assertTrue(new.endswith("consultas.sql"))
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.isfile(new))
        self.assertEqual(child.text(0), "📄 consultas.sql")
        self.assertIsNotNone(self.tree.find_file_item(new))
        self.assertIsNone(self.tree.find_file_item(old))

    def test_rename_refuses_existing_escape_and_root(self):
        child = self.tree.find_file_item(os.path.join(self.tmp.name, "projA", "uno.sql"))
        with self.assertRaises(ValueError):
            self.tree.rename_item(child, "dos.sql")
        with self.assertRaises(ValueError):
            self.tree.rename_item(child, "../evil")
        self.assertTrue(os.path.isfile(os.path.join(self.tmp.name, "projA", "uno.sql")))
        project = self.tree.find_project_item(os.path.join(self.tmp.name, "projA"))
        root = QTreeWidgetItem()
        root.setData(0, Qt.ItemDataRole.UserRole, ("project", self.tmp.name))
        with self.assertRaises(ValueError):
            self.tree.rename_item(root, "otro")
        with self.assertRaises(ValueError):
            self.tree.rename_item(QTreeWidgetItem(), "x")

    def test_rename_project_updates_children_paths(self):
        project = self.tree.find_project_item(os.path.join(self.tmp.name, "projA"))
        kind, old, new = self.tree.rename_item(project, "projZ")
        self.assertEqual(kind, "project")
        self.assertTrue(os.path.isdir(new))
        self.assertEqual(project.text(0), "📁 projZ")
        child = project.child(0)
        data = child.data(0, Qt.ItemDataRole.UserRole)
        self.assertTrue(data[1].startswith(new + os.sep))
        self.assertTrue(os.path.isfile(data[1]))


class DisplayPathTests(unittest.TestCase):
    def test_inside_projects_shows_relative(self):
        base = os.path.join("Users", "alguien", "proyectos")
        self.assertEqual(
            project_display_path(os.path.join(base, "P", "q.sql"), base),
            os.path.join("P", "q.sql"))

    def test_home_outside_shows_tilde(self):
        home = os.path.expanduser("~")
        other = os.path.join(home, "otros", "q.sql")
        shown = project_display_path(other, os.path.join(home, "proyectos"))
        self.assertTrue(shown.startswith("~" + os.sep))
        self.assertNotIn(os.path.basename(home), shown.split(os.sep)[1:])

    def test_elsewhere_shows_absolute(self):
        self.assertEqual(project_display_path("/tmp/q.sql", "/proyectos"),
                         os.path.abspath("/tmp/q.sql"))


if __name__ == "__main__":
    unittest.main()
