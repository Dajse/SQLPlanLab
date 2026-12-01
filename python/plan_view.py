"""Plan widgets: operator table plus node-link graph for SHOWPLAN data."""
import math

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPen, QTransform
from PyQt6.QtWidgets import (QComboBox, QFileDialog, QGraphicsLineItem,
                             QGraphicsRectItem, QGraphicsScene,
                             QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout,
                             QLabel, QPinchGesture, QPlainTextEdit, QPushButton,
                             QStackedWidget, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

NODE_W, NODE_H = 236, 72
GAP_X, GAP_Y = 90, 26
MAX_GRAPH_NODES = 400

TABLE_COLUMNS = ["#", "Operación", "Objeto", "Filas est.", "Filas reales",
                 "Costo", "% lote", "E/S", "CPU", "Avisos"]


def fmt_rows(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    return str(int(number)) if number.is_integer() else "%.2f" % number


def fmt_cost(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    return "%.4f" % number if abs(number) < 1 else "%.2f" % number


def fmt_ms(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    return "%d ms" % int(number) if number >= 10 else "%.1f ms" % number


def object_label(node):
    access = node.get("access") or {}
    table = access.get("table", "")
    if not table:
        return "—"
    schema = access.get("schema", "")
    index = access.get("index", "")
    name = ("%s.%s" % (schema, table)) if schema else table
    return "%s (%s)" % (name, index) if index else name


def layout_positions(nodes):
    """Tidy tree layout. Pure function: {id: (x, y)} plus [(parent, child)]."""
    by_id = {node["id"]: node for node in nodes}
    children = {node["id"]: [] for node in nodes}
    roots = []
    for node in nodes:
        parent = node.get("parent")
        if parent in children:
            children[parent].append(node["id"])
        else:
            roots.append(node["id"])
    for kids in children.values():
        kids.sort()
    order = []

    def visit(node_id):
        if not children[node_id]:
            order.append(node_id)
        for kid in children[node_id]:
            visit(kid)

    for root in sorted(roots):
        visit(root)
    leaf_y = {node_id: index for index, node_id in enumerate(order)}
    pos_y = {}

    def place(node_id):
        if node_id in pos_y:
            return pos_y[node_id]
        kids = children[node_id]
        if not kids:
            pos_y[node_id] = leaf_y[node_id]
        else:
            pos_y[node_id] = sum(place(kid) for kid in kids) / len(kids)
        return pos_y[node_id]

    depth = {node["id"]: node.get("depth", 0) for node in nodes}
    positions = {}
    for node_id in by_id:
        place(node_id)
        positions[node_id] = (depth[node_id] * (NODE_W + GAP_X),
                              pos_y[node_id] * (NODE_H + GAP_Y))
    edges = [(node["parent"], node["id"]) for node in nodes if node.get("parent") in children]
    return positions, edges


def cost_color(cost_pct):
    if cost_pct >= 50:
        return QColor("#f8d7da"), QColor("#c0392b")
    if cost_pct >= 10:
        return QColor("#fff3cd"), QColor("#b7950b")
    return QColor("#d4edda"), QColor("#1e7e34")


class PlanNodeItem(QGraphicsRectItem):
    def __init__(self, node):
        super().__init__(0, 0, NODE_W, NODE_H)
        self.node = node
        fill, border = cost_color(node.get("cost_pct", 0.0))
        self.setBrush(QBrush(fill))
        self.setPen(QPen(border, 2))
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsSelectable)
        lines = [
            ("⟨%s⟩ %s" % ("∥" if node.get("parallel") else node["id"],
                           node.get("physical", "?")), True),
            (object_label(node), False),
            ("%s%% · %s filas%s" % (node.get("cost_pct", 0.0),
                                    fmt_rows(node.get("est_rows", 0)),
                                    " · ⚠" if node.get("warnings") else ""), False),
        ]
        font = QFont("Monaco", 9)
        bold = QFont("Monaco", 9)
        bold.setBold(True)
        y = 6
        for text, is_bold in lines:
            item = QGraphicsSimpleTextItem(text, self)
            item.setFont(bold if is_bold else font)
            item.setBrush(QBrush(QColor("#212529")))
            item.setPos(8, y)
            y += 20
        self.setToolTip(node_details_text(node))


def node_details_text(node):
    actual = node.get("actual") or {}
    lines = [
        "Operador #%s: %s (%s)" % (node.get("id"), node.get("physical"),
                                   node.get("logical") or "—"),
        "Objeto: %s" % object_label(node),
        "Filas estimadas: %s   Costo: %s (%s%% del lote)" % (
            fmt_rows(node.get("est_rows")), fmt_cost(node.get("subtree_cost")),
            node.get("cost_pct", 0.0)),
        "E/S estimada: %s   CPU estimada: %s" % (fmt_cost(node.get("est_io")),
                                                 fmt_cost(node.get("est_cpu"))),
    ]
    if actual:
        lines.append("Real: %s filas (%s leidas) x %s ejec. · %s CPU %s en %d hilo(s)" % (
            fmt_rows(actual.get("rows")), fmt_rows(actual.get("rows_read")),
            fmt_rows(actual.get("executions")), fmt_ms(actual.get("cpu_ms")),
            fmt_ms(actual.get("elapsed_ms")), actual.get("threads", 1)))
        lines.append("Lecturas logicas: %s   Scans: %s" % (
            fmt_rows(actual.get("logical_reads")), fmt_rows(actual.get("scans"))))
    if node.get("predicate"):
        lines.append("Predicado: %s" % node["predicate"])
    if node.get("output_columns"):
        lines.append("Salida: %s" % ", ".join(node["output_columns"][:12]))
    for warning in node.get("warnings", []):
        lines.append("⚠️ %s" % warning)
    return "\n".join(lines)


class PlanTableWidget(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(len(TABLE_COLUMNS))
        self.setHorizontalHeaderLabels(TABLE_COLUMNS)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.verticalHeader().setVisible(False)
        self._nodes = []

    def load(self, statement):
        nodes = statement.get("nodes", [])
        has_actual = any(node.get("actual") for node in nodes)
        self._nodes = nodes
        self.setRowCount(len(nodes))
        for row, node in enumerate(nodes):
            actual = node.get("actual") or {}
            values = [
                str(node.get("id")),
                ("⇄ " if node.get("parallel") else "") + str(node.get("physical", "?")),
                object_label(node),
                fmt_rows(node.get("est_rows")),
                fmt_rows(actual.get("rows")) if has_actual and actual else "—",
                fmt_cost(node.get("subtree_cost")),
                "%.1f%%" % node.get("cost_pct", 0.0),
                fmt_cost(node.get("est_io")),
                fmt_cost(node.get("est_cpu")),
                "; ".join(node.get("warnings", [])),
            ]
            for col, value in enumerate(values):
                self.setItem(row, col, QTableWidgetItem(value))
        self.resizeColumnsToContents()

    def node_at_row(self, row):
        if 0 <= row < len(self._nodes):
            return self._nodes[row]
        return None


MIN_ZOOM = 0.1
MAX_ZOOM = 5.0
ZOOM_STEP = 1.25


class PlanGraphView(QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._nodes = []
        self._details_callback = None
        self._scene.selectionChanged.connect(self._on_selection)
        # Sin grabGesture(PinchGesture): en macOS el trackpad emite gestos
        # nativos y el gesture-manager los devora si hay un grab activo
        # (tembleque sin zoom). El pellizco se atiende en viewportEvent.

    def set_details_callback(self, callback):
        self._details_callback = callback

    def load(self, statement):
        nodes = statement.get("nodes", [])
        self._nodes = nodes
        self._scene.clear()
        if not nodes:
            return
        if len(nodes) > MAX_GRAPH_NODES:
            raise ValueError("Demasiados operadores para graficar (%d)." % len(nodes))
        by_id = {node["id"]: node for node in nodes}
        positions, edges = layout_positions(nodes)
        max_rows = max([float(n.get("est_rows") or 0) for n in nodes] + [1.0])
        for parent_id, child_id in edges:
            x1, y1 = positions[parent_id]
            x2, y2 = positions[child_id]
            child = by_id[child_id]
            rows = float(child.get("est_rows") or 0)
            width = 1 + 4 * math.log10(rows + 1) / math.log10(max_rows + 1)
            line = QGraphicsLineItem(x1 + NODE_W, y1 + NODE_H / 2, x2, y2 + NODE_H / 2)
            line.setPen(QPen(QColor("#6c757d"), width))
            line.setToolTip("%s filas estimadas" % fmt_rows(rows))
            self._scene.addItem(line)
            label = QGraphicsSimpleTextItem(fmt_rows(rows))
            label.setFont(QFont("Monaco", 8))
            label.setBrush(QBrush(QColor("#495057")))
            label.setPos((x1 + NODE_W + x2) / 2 - 10, (y1 + y2) / 2 + NODE_H / 4 - 16)
            self._scene.addItem(label)
        for node in nodes:
            item = PlanNodeItem(node)
            x, y = positions[node["id"]]
            item.setPos(x, y)
            self._scene.addItem(item)
        self.fitInView(self._scene.itemsBoundingRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _on_selection(self):
        if self._details_callback is None:
            return
        for item in self._scene.selectedItems():
            if isinstance(item, PlanNodeItem):
                self._details_callback(item.node)
                return

    def zoom_by(self, factor):
        """Acercar (>1) o alejar (<1) con límites para no perder el gráfico."""
        try:
            factor = float(factor)
        except (TypeError, ValueError):
            return
        if factor <= 0:
            return
        current = self.transform().m11() or 1.0
        clamped = min(MAX_ZOOM, max(MIN_ZOOM, current * factor))
        self.setTransform(QTransform.fromScale(clamped, clamped))

    def zoom_in(self):
        self.zoom_by(ZOOM_STEP)

    def zoom_out(self):
        self.zoom_by(1.0 / ZOOM_STEP)

    def event(self, event):
        if event.type() == QEvent.Type.Gesture:
            pinch = event.gesture(Qt.GestureType.PinchGesture)
            if isinstance(pinch, QPinchGesture):
                last = pinch.lastScaleFactor() or 1.0
                if last:
                    self.zoom_by(pinch.scaleFactor() / last)
                event.accept()
                return True
        return super().event(event)

    def viewportEvent(self, event):
        # En macOS el trackpad no emite QPinchGesture sino gestos nativos;
        # value() ya es el factor incremental de este paso.
        if event.type() == QEvent.Type.NativeGesture:
            if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                self.zoom_by(event.value())
                event.accept()
                return True
        return super().viewportEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom_by(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
        else:
            super().wheelEvent(event)


class PlanWidget(QWidget):
    """Container: statement selector, table/graph toggle, details."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._plan = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        self.stmt_combo = QComboBox()
        self.stmt_combo.setToolTip("Statement del lote")
        self.stmt_combo.currentIndexChanged.connect(self._on_statement_changed)
        bar.addWidget(QLabel("Statement:"))
        bar.addWidget(self.stmt_combo, 1)
        self.table_btn = QPushButton("Tabla")
        self.table_btn.setCheckable(True)
        self.table_btn.setChecked(True)
        self.graph_btn = QPushButton("Gráfico")
        self.graph_btn.setCheckable(True)
        self.xml_btn = QPushButton("XML")
        self.xml_btn.setCheckable(True)
        self.xml_btn.setToolTip("Ver el XML crudo devuelto por el servidor")
        self.table_btn.clicked.connect(lambda: self._set_view(0))
        self.graph_btn.clicked.connect(lambda: self._set_view(1))
        self.xml_btn.clicked.connect(lambda: self._set_view(2))
        bar.addWidget(self.table_btn)
        bar.addWidget(self.graph_btn)
        bar.addWidget(self.xml_btn)
        self.fit_btn = QPushButton("Ajustar")
        self.fit_btn.setToolTip("Ajustar gráfico a la vista")
        self.fit_btn.clicked.connect(self._fit_graph)
        self.fit_btn.setVisible(False)
        bar.addWidget(self.fit_btn)
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setToolTip("Acercar (también: Ctrl+rueda o pellizcar)")
        self.zoom_in_btn.clicked.connect(lambda: self.graph.zoom_in())
        self.zoom_in_btn.setVisible(False)
        bar.addWidget(self.zoom_in_btn)
        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setToolTip("Alejar (también: Ctrl+rueda o pellizcar)")
        self.zoom_out_btn.clicked.connect(lambda: self.graph.zoom_out())
        self.zoom_out_btn.setVisible(False)
        bar.addWidget(self.zoom_out_btn)
        self.xml_download_btn = QPushButton("Descargar XML")
        self.xml_download_btn.setToolTip("Guardar el XML del lote actual (.sqlplan)")
        self.xml_download_btn.clicked.connect(self._download_xml)
        self.xml_download_btn.setVisible(False)
        bar.addWidget(self.xml_download_btn)
        layout.addLayout(bar)
        self.summary = QLabel("Sin plan. Usa 📋 PLAN para obtener el plan estimado.")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse |
            Qt.TextInteractionFlag.TextSelectableByKeyboard)
        layout.addWidget(self.summary)
        self.stack = QStackedWidget()
        self.table = PlanTableWidget()
        self.graph = PlanGraphView()
        self.graph.set_details_callback(self.show_details)
        self.xml_view = QPlainTextEdit()
        self.xml_view.setReadOnly(True)
        self.xml_view.setFont(QFont("Monaco", 10))
        self.xml_view.setPlaceholderText("Sin XML cargado.")
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.graph)
        self.stack.addWidget(self.xml_view)
        layout.addWidget(self.stack, 1)
        self.details = QLabel("Selecciona un operador para ver el detalle.")
        self.details.setWordWrap(True)
        self.details.setMinimumHeight(64)
        self.details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse |
            Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.details.setStyleSheet("QLabel { font-family: Monaco; font-size: 10px; }")
        layout.addWidget(self.details)
        self.table.itemClicked.connect(
            lambda item: self.show_details(self.table.node_at_row(item.row() or 0) or {}))

    def reset(self):
        self._plan = None
        self.stmt_combo.blockSignals(True)
        self.stmt_combo.clear()
        self.stmt_combo.blockSignals(False)
        self.table.setRowCount(0)
        self.graph._scene.clear()
        self.xml_view.setPlainText("")
        self._set_view(0)
        self.summary.setText("Sin plan. Usa 📋 PLAN para obtener el plan estimado.")
        self.details.setText("Selecciona un operador para ver el detalle.")

    def show_plan(self, plan):
        if not isinstance(plan, dict) or not isinstance(plan.get("statements"), list):
            raise ValueError("Plan no valido.")
        statements = plan["statements"]
        if not statements:
            raise ValueError("El plan no contiene statements.")
        self._plan = plan
        self.stmt_combo.blockSignals(True)
        self.stmt_combo.clear()
        for index, statement in enumerate(statements):
            label = "%d: %s · costo %s" % (index + 1, statement.get("type", "?"),
                                           fmt_cost(statement.get("subtree_cost", 0)))
            if not statement.get("nodes"):
                label += " · sin plan"
            self.stmt_combo.addItem(label, index)
        # Por defecto, el primer statement con plan (DECLARE/USE/SET no tienen).
        first_with_plan = next((i for i, s in enumerate(statements) if s.get("nodes")), 0)
        self.stmt_combo.setCurrentIndex(first_with_plan)
        self.stmt_combo.blockSignals(False)
        self._load_statement(first_with_plan)
        if len(statements) > 1:
            self.summary.setText(self.summary.text() +
                                 "  (%d statements; cambia con el selector.)" % len(statements))

    def _on_statement_changed(self, combo_index):
        index = self.stmt_combo.itemData(combo_index)
        if isinstance(index, int):
            self._load_statement(index)

    def _set_view(self, index):
        self.stack.setCurrentIndex(index)
        self.table_btn.setChecked(index == 0)
        self.graph_btn.setChecked(index == 1)
        self.xml_btn.setChecked(index == 2)
        self.fit_btn.setVisible(index == 1)
        self.zoom_in_btn.setVisible(index == 1)
        self.zoom_out_btn.setVisible(index == 1)
        self.xml_download_btn.setVisible(index == 2)
        if index == 1:
            self._fit_graph()

    def _batch_xml(self, batch_index):
        if not isinstance(self._plan, dict):
            return ""
        for entry in self._plan.get("batches", []) or []:
            if isinstance(entry, dict) and entry.get("batch") == batch_index:
                xml = entry.get("xml", "")
                return xml if isinstance(xml, str) else ""
        return ""

    def _download_xml(self):
        index = self.stmt_combo.currentData()
        if not isinstance(index, int):
            return
        statement = self._plan["statements"][index]
        xml = self._batch_xml(statement.get("batch", 0))
        if not xml:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar plan XML",
            "plan_lote%d.sqlplan" % (statement.get("batch", 0) + 1),
            "SQL Plan (*.sqlplan);;XML (*.xml)")
        if path:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(xml)

    def _fit_graph(self):
        rect = self.graph._scene.itemsBoundingRect()
        if rect.isValid():
            self.graph.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def _load_statement(self, index):
        statement = self._plan["statements"][index]
        nodes = statement.get("nodes", [])
        self.table.load(statement)
        self.graph.load(statement)
        xml = self._batch_xml(statement.get("batch", 0))
        if xml:
            self.xml_view.setPlainText(xml)
        else:
            self.xml_view.setPlainText("XML no disponible en este plan "
                                        "(planes obtenidos antes de esta versión).")
        warnings = sum(len(n.get("warnings", [])) for n in nodes)
        root_actual = next((n.get("actual") for n in nodes if n.get("parent") is None), None)
        parts = ["%s · costo %s · %s filas est. · %d operadores" % (
            statement.get("type", "?"), fmt_cost(statement.get("subtree_cost", 0)),
            fmt_rows(statement.get("est_rows", 0)), len(nodes))]
        if root_actual:
            parts.append("real: %s filas en %s" % (
                fmt_rows(root_actual.get("rows")), fmt_ms(root_actual.get("elapsed_ms"))))
        if statement.get("elapsed_ms") is not None:
            parts.append("lote: %s" % fmt_ms(statement["elapsed_ms"]))
        if statement.get("memory_grant_kb"):
            parts.append("memoria: %d KB" % statement["memory_grant_kb"])
        if warnings:
            parts.append("⚠️ %d avisos" % warnings)
        if statement.get("parallel"):
            parts.append("paralelo")
        if statement.get("note"):
            parts.append(statement["note"])
        self.summary.setText("  ·  ".join(parts))
        self.details.setText("Selecciona un operador para ver el detalle.")

    def show_details(self, node):
        if not node:
            return
        self.details.setText(node_details_text(node))
