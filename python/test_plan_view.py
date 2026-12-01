import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from plan_view import PlanWidget, layout_positions  # noqa: E402
from query_plan import sample_plan  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402


def declare_statement():
    return {"kind": "StmtSimple", "text": "DECLARE @X INT",
            "type": "DECLARE", "subtree_cost": 0.0, "est_rows": 0.0,
            "parallel": False, "memory_grant_kb": None, "nodes": [],
            "note": "Sin plan (USE, SET, DECLARE...)."}


def mixed_plan():
    plan = sample_plan()
    plan["statements"] = [declare_statement()] + plan["statements"]
    return plan


class LayoutTests(unittest.TestCase):
    def test_root_left_of_children(self):
        plan = sample_plan()
        positions, edges = layout_positions(plan["statements"][0]["nodes"])
        self.assertEqual(len(edges), 3)
        by_id = {n["id"]: n for n in plan["statements"][0]["nodes"]}
        for parent, child in edges:
            self.assertLess(positions[parent][0], positions[child][0])
            self.assertEqual(by_id[child]["parent"], parent)


class PlanWidgetSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widget = PlanWidget()

    def test_defaults_to_first_statement_with_plan(self):
        self.widget.show_plan(mixed_plan())
        self.assertEqual(self.widget.stmt_combo.currentIndex(), 1)
        self.assertEqual(self.widget.table.rowCount(), 4)
        self.assertIn("sin plan", self.widget.stmt_combo.itemText(0))
        self.assertNotIn("sin plan", self.widget.stmt_combo.itemText(1))

    def test_explicit_empty_statement_shows_note(self):
        self.widget.show_plan(mixed_plan())
        self.widget._load_statement(0)
        self.assertEqual(self.widget.table.rowCount(), 0)
        self.assertIn("Sin plan", self.widget.summary.text())

    def test_all_empty_defaults_to_first_without_crash(self):
        plan = {"mode": "estimated", "statements": [declare_statement()]}
        self.widget.show_plan(plan)
        self.assertEqual(self.widget.stmt_combo.currentIndex(), 0)
        self.assertEqual(self.widget.table.rowCount(), 0)

    def test_rejects_plan_without_statements(self):
        with self.assertRaises(ValueError):
            self.widget.show_plan({"mode": "estimated", "statements": []})
        with self.assertRaises(ValueError):
            self.widget.show_plan({})

    def test_xml_view_shows_batch_xml(self):
        plan = mixed_plan()
        plan["batches"] = [{"batch": 0, "plans": 1, "elapsed_ms": None,
                            "xml": "<ShowPlanXML>demo</ShowPlanXML>"}]
        self.widget.show_plan(plan)
        self.widget._load_statement(1)
        self.assertIn("<ShowPlanXML>demo</ShowPlanXML>",
                      self.widget.xml_view.toPlainText())

    def test_xml_view_without_xml_shows_placeholder(self):
        self.widget.show_plan(mixed_plan())
        self.assertIn("no disponible", self.widget.xml_view.toPlainText())

    def test_graph_zoom_stays_within_bounds(self):
        self.widget.show_plan(mixed_plan())
        self.widget._set_view(1)
        view = self.widget.graph
        start = view.transform().m11()
        view.zoom_by(1.25)
        self.assertGreater(view.transform().m11(), start)
        for _ in range(30):
            view.zoom_by(0.5)
        self.assertGreaterEqual(view.transform().m11(), 0.1)
        for _ in range(30):
            view.zoom_by(2.0)
        self.assertLessEqual(view.transform().m11(), 5.0)

    def test_trackpad_zoom_native_gesture(self):
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QNativeGestureEvent, QPointingDevice
        self.widget.show_plan(mixed_plan())
        self.widget._set_view(1)
        view = self.widget.graph
        base = view.transform().m11()
        event = QNativeGestureEvent(
            Qt.NativeGestureType.ZoomNativeGesture,
            QPointingDevice.primaryPointingDevice(),
            QPointF(10, 10), QPointF(10, 10), QPointF(10, 10), 1.5, 0, 0)
        QApplication.sendEvent(view.viewport(), event)
        self.assertGreater(view.transform().m11(), base)

    def test_graph_zoom_buttons_follow_view(self):
        self.widget.show_plan(mixed_plan())
        self.widget._set_view(1)
        self.assertFalse(self.widget.zoom_in_btn.isHidden())
        self.assertFalse(self.widget.zoom_out_btn.isHidden())
        self.widget._set_view(0)
        self.assertTrue(self.widget.zoom_in_btn.isHidden())
        self.assertTrue(self.widget.zoom_out_btn.isHidden())


if __name__ == "__main__":
    unittest.main()
