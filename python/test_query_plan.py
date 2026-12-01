import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import query_plan
from query_plan import (MAX_PLAN_NODES, MAX_PLAN_XML_BYTES, parse_showplan_xml,
                        run_plan, sample_plan)


ACTUAL_XML = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan" Version="1.2" Build="16.0.1000.6"><BatchSequence><Batch><Statements><StmtSimple StatementEstRows="50" StatementId="1" StatementOptmLevel="FULL" StatementSubTreeCost="0.02" StatementText="SELECT * FROM dbo.T" StatementType="SELECT"><QueryPlan DegreeOfParallelism="1" CachedPlanSize="16"><RelOp AvgRowSize="20" EstimateCPU="0.0008" EstimateIO="0.01" EstimateRebinds="0" EstimateRewinds="0" EstimatedExecutionMode="Row" EstimateRows="50" LogicalOp="Clustered Index Scan" NodeId="0" Parallel="0" PhysicalOp="Clustered Index Scan" EstimatedTotalSubtreeCost="0.02" TableCardinality="5000"><RunTimeCountersPerThread Thread="0" ActualRows="30" ActualRowsRead="30" ActualExecutions="1" ActualElapsedms="7" ActualCPUms="5" ActualScans="1" ActualLogicalReads="40" ActualLogicalWrites="0" /><RunTimeCountersPerThread Thread="1" ActualRows="18" ActualRowsRead="20" ActualExecutions="1" ActualElapsedms="5" ActualCPUms="4" ActualScans="1" ActualLogicalReads="10" ActualLogicalWrites="0" /><OutputList><ColumnReference Database="[d]" Schema="[dbo]" Table="[T]" Column="Id" /></OutputList><TableScan><Object Database="[d]" Schema="[dbo]" Table="[T]" Index="[PK_T]" /></TableScan></RelOp></QueryPlan></StmtSimple></Statements></Batch></BatchSequence></ShowPlanXML>"""


class FakeEstimatedCursor:
    """Mimics pyodbc for SET SHOWPLAN_XML ON/OFF plus one plan batch."""

    def __init__(self, xmls):
        self.xmls = xmls
        self.commands = []
        self._pending = []

    def execute(self, sql):
        self.commands.append(sql)
        if sql.startswith("SET SHOWPLAN_XML"):
            self._pending = []
        else:
            self._pending = [(xml,) for xml in self.xmls]

    def fetchall(self):
        rows, self._pending = self._pending, []
        return rows

    def nextset(self):
        return False


class FakeActualCursor:
    """Mimics pyodbc for SET STATISTICS XML ON with one plan + data sets."""

    def __init__(self, xml):
        self.xml = xml
        self.commands = []
        self.description = None
        self._first = True

    def execute(self, sql):
        self.commands.append(sql)
        self._first = True
        if sql.startswith("SET STATISTICS"):
            self.description = None
        elif "SELECT" in sql.upper():
            self.description = [("id",)]
        else:
            self.description = [("Microsoft SQL Server 2005 XML Showplan",)]

    def fetchone(self):
        if self.description and "Showplan" in str(self.description[0][0]):
            if self._first:
                self._first = False
                return (self.xml,)
            return None
        if self._first:
            self._first = False
            return (1,)
        return None

    def fetchall(self):
        return []

    def nextset(self):
        if self.description and "Showplan" not in str(self.description[0][0]):
            self.description = [("Microsoft SQL Server 2005 XML Showplan",)]
            self._first = True
            return True
        return False


def nested_plan_xml(depth):
    open_tags = "".join(
        '<RelOp NodeId="%d" PhysicalOp="Filter" EstimateRows="1" '
        'EstimatedTotalSubtreeCost="0.001">' % i for i in range(depth))
    close_tags = "</RelOp>" * depth
    return (
        '<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">'
        "<BatchSequence><Batch><Statements>"
        '<StmtSimple StatementSubTreeCost="0.5" StatementText="SELECT 1" StatementType="SELECT">'
        "<QueryPlan>" + open_tags + close_tags + "</QueryPlan></StmtSimple>"
        "</Statements></Batch></BatchSequence></ShowPlanXML>")


NESTED_OPERATOR_XML = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan"><BatchSequence><Batch><Statements><StmtSimple StatementType="SELECT" StatementSubTreeCost="0.03" StatementEstRows="6" StatementText="SELECT 1"><QueryPlan><RelOp NodeId="0" PhysicalOp="Compute Scalar" LogicalOp="Compute Scalar" EstimateRows="6" EstimateIO="0" EstimateCPU="0" EstimatedTotalSubtreeCost="0.03" Parallel="0" EstimateRebinds="0" EstimateRewinds="0"><OutputList><ColumnReference Column="a" /></OutputList><ComputeScalar><DefinedValues><DefinedValue><ColumnReference Column="a" /><ScalarOperator><Const ConstValue="(1)" /></ScalarOperator></DefinedValue></DefinedValues><RelOp NodeId="1" PhysicalOp="Nested Loops" LogicalOp="Inner Join" EstimateRows="6" EstimateIO="0" EstimateCPU="0" EstimatedTotalSubtreeCost="0.02" Parallel="0" EstimateRebinds="0" EstimateRewinds="0"><OutputList><ColumnReference Column="a" /></OutputList><NestedLoops Optimized="0"><RelOp NodeId="2" PhysicalOp="Clustered Index Scan" LogicalOp="Clustered Index Scan" EstimateRows="6" EstimateIO="0" EstimateCPU="0" EstimatedTotalSubtreeCost="0.01" Parallel="0" EstimateRebinds="0" EstimateRewinds="0"><OutputList><ColumnReference Column="a" /></OutputList></RelOp><RelOp NodeId="3" PhysicalOp="Clustered Index Seek" LogicalOp="Clustered Index Seek" EstimateRows="1" EstimateIO="0" EstimateCPU="0" EstimatedTotalSubtreeCost="0.01" Parallel="0" EstimateRebinds="0" EstimateRewinds="0"><OutputList><ColumnReference Column="a" /></OutputList></RelOp></NestedLoops></RelOp></ComputeScalar></RelOp></QueryPlan></StmtSimple></Statements></Batch></BatchSequence></ShowPlanXML>"""


class ParseTests(unittest.TestCase):
    def test_nested_operator_children_are_collected(self):
        statements = parse_showplan_xml(NESTED_OPERATOR_XML)["statements"]
        self.assertEqual(len(statements), 1)
        nodes = statements[0]["nodes"]
        self.assertEqual(len(nodes), 4)
        by_id = {node["id"]: node for node in nodes}
        self.assertEqual(by_id[0]["parent"], None)
        self.assertEqual(by_id[1]["parent"], 0)
        self.assertEqual(by_id[2]["parent"], 1)
        self.assertEqual(by_id[3]["parent"], 1)

    def test_sample_parses_with_expected_operators(self):
        plan = sample_plan()
        self.assertEqual(plan["mode"], "estimated")
        self.assertEqual(len(plan["statements"]), 1)
        statement = plan["statements"][0]
        self.assertEqual(statement["type"], "SELECT")
        self.assertAlmostEqual(statement["subtree_cost"], 0.032)
        self.assertEqual(len(statement["nodes"]), 4)
        by_id = {node["id"]: node for node in statement["nodes"]}
        self.assertEqual(by_id[0]["physical"], "Parallelism")
        self.assertEqual(by_id[1]["physical"], "Nested Loops")
        self.assertEqual(by_id[2]["access"]["table"], "[Orders]")
        self.assertIn("CustomerId", by_id[3]["warnings"][0])
        self.assertIn("SEEK", by_id[3]["predicate"])
        self.assertAlmostEqual(by_id[0]["cost_pct"], 100.0)
        self.assertIsNone(by_id[1]["actual"])

    def test_actual_counters_sum_threads(self):
        statement = parse_showplan_xml(ACTUAL_XML)["statements"][0]
        actual = statement["nodes"][0]["actual"]
        self.assertEqual(actual["rows"], 48)
        self.assertEqual(actual["rows_read"], 50)
        self.assertEqual(actual["executions"], 2)
        self.assertEqual(actual["elapsed_ms"], 12)
        self.assertEqual(actual["threads"], 2)

    def test_bytes_input_accepted(self):
        plan = parse_showplan_xml(query_plan.SAMPLE_SHOWPLAN_XML.encode("utf-8"))
        self.assertEqual(len(plan["statements"]), 1)

    def test_rejects_empty_garbage_and_wrong_root(self):
        for bad in ("", "   ", "<html/>", "<Plan/>",
                    "<ShowPlanXML xmlns=\"http://example.com\"/>"):
            with self.assertRaises(ValueError, msg=bad[:20]):
                parse_showplan_xml(bad)

    def test_rejects_oversized_and_node_flood(self):
        with self.assertRaises(ValueError):
            parse_showplan_xml(" " * (MAX_PLAN_XML_BYTES + 1))
        with self.assertRaises(ValueError):
            parse_showplan_xml(nested_plan_xml(MAX_PLAN_NODES + 50))

    def test_use_statement_has_no_nodes_but_survives(self):
        xml = ('<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">'
               "<BatchSequence><Batch><Statements>"
               '<StmtUseDb Database="master" StatementText="USE master" StatementType="USE DB" />'
               "</Statements></Batch></BatchSequence></ShowPlanXML>")
        statements = parse_showplan_xml(xml)["statements"]
        self.assertEqual(len(statements), 1)
        self.assertEqual(statements[0]["nodes"], [])
        self.assertTrue(statements[0]["note"])


class RunPlanTests(unittest.TestCase):
    def test_estimated_collects_and_parses(self):
        cursor = FakeEstimatedCursor([query_plan.SAMPLE_SHOWPLAN_XML])
        payload = run_plan(cursor, ["SELECT 1"], "estimated")
        self.assertEqual(payload["mode"], "estimated")
        self.assertEqual(len(payload["statements"]), 1)
        self.assertEqual(payload["statements"][0]["batch"], 0)
        self.assertEqual(cursor.commands[0], "SET SHOWPLAN_XML ON")
        self.assertEqual(cursor.commands[-1], "SET SHOWPLAN_XML OFF")

    def test_estimated_payload_keeps_raw_xml_per_batch(self):
        cursor = FakeEstimatedCursor([query_plan.SAMPLE_SHOWPLAN_XML])
        payload = run_plan(cursor, ["SELECT 1"], "estimated")
        self.assertIn("<ShowPlanXML", payload["batches"][0]["xml"])
        self.assertIn("SELECT o.OrderId", payload["batches"][0]["xml"])

    def test_actual_skips_data_sets_and_times_batch(self):
        cursor = FakeActualCursor(query_plan.SAMPLE_SHOWPLAN_XML)
        payload = run_plan(cursor, ["SELECT * FROM dbo.T"], "actual")
        self.assertEqual(payload["mode"], "actual")
        self.assertEqual(len(payload["statements"]), 1)
        self.assertIsNotNone(payload["batches"][0]["elapsed_ms"])
        self.assertEqual(cursor.commands[0], "SET STATISTICS XML ON")
        self.assertEqual(cursor.commands[-1], "SET STATISTICS XML OFF")

    def test_rejects_bad_mode_empty_and_too_many_batches(self):
        cursor = FakeEstimatedCursor([])
        with self.assertRaises(ValueError):
            run_plan(cursor, ["SELECT 1"], "magico")
        with self.assertRaises(ValueError):
            run_plan(cursor, [], "estimated")
        with self.assertRaises(ValueError):
            run_plan(cursor, ["   "], "estimated")
        with self.assertRaises(ValueError):
            run_plan(cursor, ["SELECT 1"] * 25, "estimated")

    def test_no_plans_is_an_error(self):
        cursor = FakeEstimatedCursor([])
        with self.assertRaises(ValueError):
            run_plan(cursor, ["USE master"], "estimated")

    def test_local_dev_simulation_contract(self):
        import query_preview_worker
        result = query_preview_worker.execute_preview(
            {"alias": "LOCAL-Dev", "operation": "plan",
             "plan_mode": "estimated", "query": "SELECT 1"})
        self.assertIn("plan", result)
        self.assertTrue(result["plan"]["statements"])
        self.assertTrue(result["messages"])


if __name__ == "__main__":
    unittest.main()
