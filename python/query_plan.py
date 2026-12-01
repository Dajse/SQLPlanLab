"""Estimated and actual execution plans for SQL Server.

Uses ``SET SHOWPLAN_XML ON`` (estimated, the batch is not executed) and
``SET STATISTICS XML ON`` (actual, the batch is executed and runtime
counters are included). Parsing is strict: malformed XML, unknown roots
or oversized plans raise ``ValueError`` instead of rendering partial data.
"""
import time
import xml.etree.ElementTree as ET

SHOWPLAN_NS = "http://schemas.microsoft.com/sqlserver/2004/07/showplan"
PLAN_ROOT_TAG = "{%s}ShowPlanXML" % SHOWPLAN_NS

MAX_PLAN_NODES = 400
MAX_PLAN_XML_BYTES = 2 * 1024 * 1024
MAX_BATCHES = 20
MAX_PROBE_ROWS = 25
MAX_TEXT_CHARS = 2000


def _tag(name):
    return "{%s}%s" % (SHOWPLAN_NS, name)


def _short(value, limit=MAX_TEXT_CHARS):
    text = "" if value is None else str(value)
    if len(text) > limit:
        return text[:limit - 3] + "..."
    return text


def _inner_text(element, limit=MAX_TEXT_CHARS):
    """Concatenate text/tail of an element subtree as a one-line string."""
    parts = []
    for node in element.iter():
        if node.text and node.text.strip():
            parts.append(node.text.strip())
        if node.tail and node.tail.strip():
            parts.append(node.tail.strip())
    text = " ".join(parts)
    text = " ".join(text.split())
    return _short(text, limit)


def _number(attrs, name, default=0.0):
    try:
        return float(attrs.get(name, default))
    except (TypeError, ValueError):
        return default


def _warnings(relop):
    found = []
    warnings = relop.find(_tag("Warnings"))
    if warnings is None:
        return found
    for child in warnings:
        name = child.tag.replace(_tag(""), "")
        if name == "NoJoinPredicate":
            found.append("Sin predicado de join")
        elif name == "ColumnsWithNoStatistics":
            cols = [col.get("Column", "?") for col in child.findall(_tag("ColumnReference"))]
            found.append("Sin estadisticas: " + (", ".join(cols[:5]) or "?"))
        elif name == "SpillToTempDb":
            found.append("Spill a tempdb")
        elif name == "PlanAffectingConvert":
            found.append("Conversion que afecta el plan")
        elif name == "UnmatchedIndexes":
            found.append("Indices no aprovechados")
        else:
            found.append(_short(name, 80))
    return found


def _access(relop):
    """Physical data access of a RelOp: (operation, schema, table, index)."""
    for child in relop:
        if child.tag in (
            _tag("TableScan"), _tag("IndexScan"), _tag("IndexSeek"),
            _tag("ClusteredIndexScan"), _tag("ClusteredIndexSeek"),
            _tag("TableValuedFunction"), _tag("RemoteQuery"),
            _tag("ClusteredUpdate"), _tag("TableInsert"), _tag("IndexInsert"),
            _tag("TableDelete"), _tag("IndexDelete"), _tag("TableUpdate"),
        ):
            obj = child.find(_tag("Object"))
            kind = child.tag.replace(_tag(""), "")
            if obj is None:
                return {"access": kind, "schema": "", "table": "", "index": ""}
            return {
                "access": kind,
                "schema": _short(obj.get("Schema", ""), 128),
                "table": _short(obj.get("Table", ""), 128),
                "index": _short(obj.get("Index", ""), 128),
            }
    return None


def _predicate_text(relop):
    predicate = relop.find(_tag("Predicate"))
    if predicate is None:
        seek = relop.find(_tag("SeekPredicates"))
        if seek is None:
            return ""
        return _short("SEEK: " + _inner_text(seek, 400), 400)
    scalar = predicate.find(_tag("ScalarOperator"))
    if scalar is not None and scalar.get("ScalarString"):
        return _short(scalar.get("ScalarString"), 400)
    return _inner_text(predicate, 400)


def _output_columns(relop):
    output = relop.find(_tag("OutputList"))
    if output is None:
        return []
    return [_short(col.get("Column", "?"), 128)
            for col in output.findall(_tag("ColumnReference"))[:20]]


def _actual_counters(relop):
    counters = relop.findall(_tag("RunTimeCountersPerThread"))
    if not counters:
        return None
    total = {"rows": 0, "rows_read": 0, "executions": 0,
             "elapsed_ms": 0, "cpu_ms": 0, "scans": 0,
             "logical_reads": 0, "logical_writes": 0}
    threads = 0
    for node in counters:
        threads += 1
        attrs = node.attrib
        total["rows"] += int(_number(attrs, "ActualRows", 0))
        total["rows_read"] += int(_number(attrs, "ActualRowsRead", 0))
        total["executions"] += int(_number(attrs, "ActualExecutions", 0))
        total["elapsed_ms"] += int(_number(attrs, "ActualElapsedms", 0))
        total["cpu_ms"] += int(_number(attrs, "ActualCPUms", 0))
        total["scans"] += int(_number(attrs, "ActualScans", 0))
        total["logical_reads"] += int(_number(attrs, "ActualLogicalReads", 0))
        total["logical_writes"] += int(_number(attrs, "ActualLogicalWrites", 0))
    total["threads"] = threads
    return total


def _input_relops(element):
    """RelOps de entrada de un operador.

    En el XML real del servidor los hijos van dentro del elemento propio
    del operador (<ComputeScalar>, <NestedLoops>, <Sort>, <Filter>...),
    no como hijos directos del RelOp. Se aceptan ambas formas.
    """
    children = list(element.findall(_tag("RelOp")))
    for child in element:
        if child.tag != _tag("RelOp"):
            for nested in child.findall(_tag("RelOp")):
                if not any(nested is known for known in children):
                    children.append(nested)
    return children


def _parse_relop(element, depth, parent_id, nodes, counter):
    counter[0] += 1
    if counter[0] > MAX_PLAN_NODES:
        raise ValueError(
            "Plan demasiado grande: mas de %d operadores; acota la consulta." % MAX_PLAN_NODES)
    attrs = element.attrib
    try:
        node_id = int(attrs.get("NodeId", counter[0]))
    except (TypeError, ValueError):
        node_id = counter[0]
    node = {
        "id": node_id,
        "parent": parent_id,
        "depth": depth,
        "physical": _short(attrs.get("PhysicalOp", "?"), 64),
        "logical": _short(attrs.get("LogicalOp", ""), 64),
        "est_rows": _number(attrs, "EstimateRows"),
        "est_io": _number(attrs, "EstimateIO"),
        "est_cpu": _number(attrs, "EstimateCPU"),
        "subtree_cost": _number(attrs, "EstimatedTotalSubtreeCost"),
        "cost_pct": 0.0,
        "parallel": attrs.get("Parallel", "0") == "1",
        "est_rebinds": _number(attrs, "EstimateRebinds"),
        "est_rewinds": _number(attrs, "EstimateRewinds"),
        "access": _access(element),
        "predicate": _predicate_text(element),
        "output_columns": _output_columns(element),
        "warnings": _warnings(element),
        "actual": _actual_counters(element),
    }
    nodes.append(node)
    for child in _input_relops(element):
        _parse_relop(child, depth + 1, node_id, nodes, counter)
    return node


def _parse_statement(element):
    tag = element.tag.replace(_tag(""), "")
    text = _short(element.get("StatementText", ""), MAX_TEXT_CHARS)
    query_plan = element.find(_tag("QueryPlan"))
    statement = {
        "kind": tag,
        "text": text,
        "type": _short(element.get("StatementType", tag), 64),
        "subtree_cost": 0.0,
        "est_rows": 0.0,
        "parallel": False,
        "memory_grant_kb": None,
        "nodes": [],
        "note": "",
    }
    if query_plan is None:
        statement["note"] = "Sin plan (USE, SET, DECLARE...)."
        return statement
    statement["subtree_cost"] = _number(element.attrib, "StatementSubTreeCost")
    statement["est_rows"] = _number(element.attrib, "StatementEstRows")
    grant = query_plan.find(_tag("MemoryGrantInfo"))
    if grant is not None and grant.get("GrantedMemory"):
        try:
            statement["memory_grant_kb"] = int(float(grant.get("GrantedMemory")))
        except (TypeError, ValueError):
            statement["memory_grant_kb"] = None
    counter = [0]
    for relop in query_plan.findall(_tag("RelOp")):
        _parse_relop(relop, 0, None, statement["nodes"], counter)
    if query_plan.get("DegreeOfParallelism", "0") not in ("0", ""):
        statement["parallel"] = True
    if not statement["nodes"]:
        statement["note"] = "Plan vacio."
        return statement
    total = statement["subtree_cost"]
    for node in statement["nodes"]:
        if node["parallel"]:
            statement["parallel"] = True
        node["cost_pct"] = round(100.0 * node["subtree_cost"] / total, 2) if total > 0 else 0.0
    return statement


def parse_showplan_xml(xml_text):
    """Parse one SHOWPLAN_XML document into ``{"statements": [...]}``."""
    if isinstance(xml_text, bytes):
        try:
            xml_text = xml_text.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("XML de plan no valido: %s" % error)
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ValueError("XML de plan vacio.")
    if len(xml_text) > MAX_PLAN_XML_BYTES:
        raise ValueError("XML de plan demasiado grande (mas de %d KiB)." %
                         (MAX_PLAN_XML_BYTES // 1024))
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as error:
        raise ValueError("XML de plan no valido: %s" % error)
    if root.tag != PLAN_ROOT_TAG:
        raise ValueError("XML inesperado: raiz %s." % _short(root.tag, 120))
    statements = []
    for batch in root.findall("./%s/%s" % (_tag("BatchSequence"), _tag("Batch"))):
        for group in batch.findall(_tag("Statements")):
            for element in group:
                statements.append(_parse_statement(element))
    if not statements:
        raise ValueError("El XML no contiene statements con plan.")
    return {"statements": statements}


def _collect_showplan_sets(cursor):
    """Drain every result set of the current batch, returning XML strings."""
    plans = []
    while True:
        rows = cursor.fetchall()
        for row in rows:
            if row and row[0]:
                plans.append(str(row[0]))
        if not cursor.nextset():
            break
    return plans


def _sniff_plan_sets(cursor):
    """Bounded scan of result sets; returns (plan_xmls, data_rows_seen)."""
    plans = []
    data_rows = 0
    while True:
        first = cursor.fetchone()
        if first is not None and isinstance(first[0], str) \
                and first[0].lstrip().startswith("<ShowPlanXML"):
            plans.append(first[0])
            for row in cursor.fetchall()[:5]:
                if row and row[0]:
                    plans.append(str(row[0]))
        elif first is not None:
            data_rows += 1
            for _ in range(MAX_PROBE_ROWS - 1):
                if cursor.fetchone() is None:
                    break
                data_rows += 1
        if not cursor.nextset():
            break
    return plans, data_rows


def run_plan(cursor, batches, mode="estimated"):
    """Fetch and parse plans for GO batches. Returns the worker ``plan`` payload."""
    if mode not in ("estimated", "actual"):
        raise ValueError("Modo de plan no valido: %r." % (mode,))
    if not isinstance(batches, list) or not batches:
        raise ValueError("No hay SQL para obtener el plan.")
    if len(batches) > MAX_BATCHES:
        raise ValueError("Demasiados lotes GO (%d); maximo %d." % (len(batches), MAX_BATCHES))
    cleaned = []
    for batch in batches:
        if not isinstance(batch, str) or not batch.strip():
            raise ValueError("Lote SQL vacio.")
        cleaned.append(batch)
    statements = []
    batch_stats = []
    if mode == "estimated":
        cursor.execute("SET SHOWPLAN_XML ON")
    else:
        cursor.execute("SET STATISTICS XML ON")
    try:
        for index, batch in enumerate(cleaned):
            started = time.monotonic()
            cursor.execute(batch)
            if mode == "estimated":
                xmls = _collect_showplan_sets(cursor)
                batch_stats.append({"batch": index, "plans": len(xmls), "elapsed_ms": None,
                                    "xml": "\n".join(xmls)})
            else:
                xmls, data_rows = _sniff_plan_sets(cursor)
                elapsed_ms = round((time.monotonic() - started) * 1000, 1)
                batch_stats.append({"batch": index, "plans": len(xmls),
                                    "elapsed_ms": elapsed_ms, "data_rows_seen": data_rows,
                                    "xml": "\n".join(xmls)})
            for xml in xmls:
                for statement in parse_showplan_xml(xml)["statements"]:
                    statement["batch"] = index
                    if mode == "actual":
                        statement["elapsed_ms"] = batch_stats[-1]["elapsed_ms"]
                    statements.append(statement)
    finally:
        if mode == "estimated":
            cursor.execute("SET SHOWPLAN_XML OFF")
        else:
            cursor.execute("SET STATISTICS XML OFF")
    if not statements:
        raise ValueError("No se obtuvo plan: el script no contiene consultas planificables.")
    return {"mode": mode, "statements": statements, "batches": batch_stats}


SAMPLE_SHOWPLAN_XML = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan" Version="1.2" Build="16.0.1000.6"><BatchSequence><Batch><Statements><StmtSimple StatementCompId="1" StatementEstRows="100" StatementId="1" StatementOptmLevel="FULL" StatementSubTreeCost="0.032" StatementText="SELECT o.OrderId, c.Name FROM dbo.Orders AS o JOIN dbo.Customers AS c ON c.CustomerId = o.CustomerId WHERE o.Total &gt; 100" StatementType="SELECT"><QueryPlan DegreeOfParallelism="0" CachedPlanSize="24" CompileTime="2" CompileCPU="2" CompileMemory="256"><MemoryGrantInfo SerialRequiredMemory="0" SerialDesiredMemory="0" GrantedMemory="1024" /><RelOp AvgRowSize="30" EstimateCPU="0.00016" EstimateIO="0" EstimateRebinds="0" EstimateRewinds="0" EstimatedExecutionMode="Row" EstimateRows="100" LogicalOp="Gather Streams" NodeId="0" Parallel="0" PhysicalOp="Parallelism" EstimatedTotalSubtreeCost="0.032"><OutputList><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Orders]" Column="OrderId" /><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Customers]" Column="Name" /></OutputList><RelOp AvgRowSize="30" EstimateCPU="0.00418" EstimateIO="0" EstimateRebinds="0" EstimateRewinds="0" EstimatedExecutionMode="Row" EstimateRows="100" LogicalOp="Inner Join" NodeId="1" Parallel="0" PhysicalOp="Nested Loops" EstimatedTotalSubtreeCost="0.0318"><OutputList><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Orders]" Column="OrderId" /></OutputList><Predicate><ScalarOperator ScalarString="[demo].[dbo].[Orders].[Total] as [o].[Total]&gt;(100)"><Compare CompareOp="GT"><ScalarOperator><Identifier><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Orders]" Column="Total" /></Identifier></ScalarOperator></Compare></ScalarOperator></Predicate><RelOp AvgRowSize="20" EstimateCPU="0.0008" EstimateIO="0.01" EstimateRebinds="0" EstimateRewinds="0" EstimatedExecutionMode="Row" EstimateRows="100" LogicalOp="Clustered Index Scan" NodeId="2" Parallel="0" PhysicalOp="Clustered Index Scan" EstimatedTotalSubtreeCost="0.0108" TableCardinality="10000"><OutputList><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Orders]" Column="OrderId" /></OutputList><IndexScan Ordered="0" ForcedIndex="0" ForceSeek="0" ForceScan="0"><DefinedValues><DefinedValue><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Orders]" Column="OrderId" /></DefinedValue></DefinedValues><Object Database="[demo]" Schema="[dbo]" Table="[Orders]" Index="[PK_Orders]" /></IndexScan></RelOp><RelOp AvgRowSize="15" EstimateCPU="0.00016" EstimateIO="0.003" EstimateRebinds="0" EstimateRewinds="99" EstimatedExecutionMode="Row" EstimateRows="1" LogicalOp="Clustered Index Seek" NodeId="3" Parallel="0" PhysicalOp="Clustered Index Seek" EstimatedTotalSubtreeCost="0.0168" TableCardinality="500"><OutputList><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Customers]" Column="Name" /></OutputList><Warnings><ColumnsWithNoStatistics><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Customers]" Column="CustomerId" /></ColumnsWithNoStatistics></Warnings><SeekPredicates><SeekPredicateNew><SeekKeys><Prefix ScanType="EQ"><RangeColumns><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Customers]" Column="CustomerId" /></RangeColumns><RangeExpressions><ScalarOperator ScalarString="[demo].[dbo].[Orders].[CustomerId] as [o].[CustomerId]"><Identifier><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Orders]" Column="CustomerId" /></Identifier></ScalarOperator></RangeExpressions></Prefix></SeekKeys></SeekPredicateNew></SeekPredicates><IndexScan Lookup="1" Ordered="1" ForcedIndex="0" ForceSeek="0" ForceScan="0"><DefinedValues><DefinedValue><ColumnReference Database="[demo]" Schema="[dbo]" Table="[Customers]" Column="Name" /></DefinedValue></DefinedValues><Object Database="[demo]" Schema="[dbo]" Table="[Customers]" Index="[PK_Customers]" /></IndexScan></RelOp></RelOp></RelOp></QueryPlan></StmtSimple></Statements></Batch></BatchSequence></ShowPlanXML>"""


def sample_plan():
    """Parsed sample plan for LOCAL-Dev simulation and UI smoke tests."""
    plan = parse_showplan_xml(SAMPLE_SHOWPLAN_XML)
    plan["mode"] = "estimated"
    plan["batches"] = [{"batch": 0, "plans": 1, "elapsed_ms": None}]
    for statement in plan["statements"]:
        statement["batch"] = 0
    return plan
