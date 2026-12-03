"""Isolated SQL execution for the desktop preview; stdout is a bounded JSON reply."""
import contextlib
import json
import logging
import os
import re
import resource
import subprocess
import sys
import threading
import time

from result_preview import (MAX_BYTES, MAX_CELLS, MAX_PROCESS_BYTES, MAX_RESULT_SETS,
                            TEXT_SIZE, fetch_result_sets)
from database_metadata import fetch_metadata
from query_count import validate_count_query, select_statement
from query_analysis import analyze_query, referenced_tables
from query_plan import run_plan, sample_plan
from disk_results import capture_to_disk


def split_go_batches(sql):
    """Split only standalone GO lines outside SQL strings, identifiers and comments."""
    import sqlparse

    batches = []
    lines = sql.splitlines(keepends=True)
    start = 0
    state = None
    comment_depth = 0
    for index, line in enumerate(lines):
        if state is None and re.fullmatch(r"\s*GO\s*(?:--[^\r\n]*)?\s*", line, re.I):
            batch = "".join(lines[start:index])
            if sqlparse.format(batch, strip_comments=True).strip():
                batches.append((start + 1, index, batch))
            start = index + 1
            continue
        pos = 0
        while pos < len(line):
            pair = line[pos:pos + 2]
            char = line[pos]
            if state == "comment":
                if pair == "/*":
                    comment_depth += 1
                    pos += 2
                    continue
                if pair == "*/":
                    comment_depth -= 1
                    if not comment_depth:
                        state = None
                    pos += 2
                    continue
            elif state in ("'", '"', "]"):
                if char == state:
                    if pos + 1 < len(line) and line[pos + 1] == state:
                        pos += 2
                        continue
                    state = None
            elif pair == "--":
                break
            elif pair == "/*":
                state = "comment"
                comment_depth = 1
                pos += 2
                continue
            elif char in ("'", '"', "["):
                state = "]" if char == "[" else char
            pos += 1
    batch = "".join(lines[start:])
    if sqlparse.format(batch, strip_comments=True).strip():
        batches.append((start + 1, len(lines), batch))
    return batches


def split_batch_statements(batch, base_line):
    """Dividir un bloque en sentencias con sus líneas (1-based absolutas).

    Devuelve [] si no se puede mapear con seguridad.
    """
    import sqlparse

    if batch.count(";") > 5000:
        return []
    try:
        parts = [part for part in sqlparse.split(batch) if part.strip()]
    except Exception:
        return []
    located = []
    cursor = 0
    for part in parts:
        at = batch.find(part, cursor)
        if at < 0:
            return []
        cursor = at + len(part)
        start_line = base_line + batch[:at].count("\n")
        end_line = start_line + part.rstrip().count("\n")
        located.append((start_line, end_line, part.strip()))
    return located


def _looks_like_query(statement):
    """Sentencias que normalmente devuelven un conjunto (SELECT/WITH/EXEC)."""
    text = statement.lstrip()
    while text.startswith("--"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.lstrip()
    while text.startswith("/*"):
        end = text.find("*/")
        if end < 0:
            break
        text = text[end + 2:].lstrip()
    first = re.match(r"\(?\s*([A-Za-z]+)", text)
    return bool(first and first.group(1).upper() in ("SELECT", "WITH", "EXEC", "EXECUTE"))


def tag_block_result_sets(result_sets, number, total, batch, base_start):
    """Marcar cada conjunto con su origen para mostrarlo en S7.

    Si cada conjunto corresponde a una sentencia que devuelve filas
    (mismo conteo y orden), se etiqueta por sentencia con sus líneas
    exactas; si no, se conserva el bloque GO completo. Nunca altera
    la ejecución: solo anota los diccionarios ya producidos.
    """
    tagged = list(result_sets or [])
    if not tagged:
        return result_sets
    statements = split_batch_statements(batch, base_start)
    queries = [item for item in statements if _looks_like_query(item[2])]
    if len(queries) == len(tagged):
        for pos, (preview, (start, end, text)) in enumerate(zip(tagged, queries), 1):
            preview.setdefault("block", {
                "number": number, "of": total,
                "lines": [start, end],
                "label": f"Bloque {number} (líneas {start}-{end})",
                "snippet": " ".join(text.split())[:200],
                "pos": pos, "of_block": len(tagged),
            })
        return result_sets
    body = batch.strip()
    if not body:
        return result_sets
    end = base_start + body.count("\n")
    snippet = " ".join(body.split())[:200]
    for pos, preview in enumerate(tagged, 1):
        preview.setdefault("block", {
            "number": number, "of": total,
            "lines": [base_start, end],
            "label": f"Bloque {number} (líneas {base_start}-{end})",
            "snippet": snippet,
            "pos": pos, "of_block": len(tagged),
        })
    return result_sets


def execute_preview_batches(cursor, query, max_rows, on_progress, transitions_limit=100):
    import pyodbc
    import sql_executor

    batches = split_go_batches(query)
    if not batches:
        raise ValueError("Query vacío o contiene solo comentarios")
    combined = {"result_sets": [], "messages": [], "affected_rows": 0, "stopped": "",
                "transitions": 0}
    sql_messages = []
    errors = 0
    total_bytes = 0
    total_cells = 0
    total_transitions = 0

    for number, (start, end, batch) in enumerate(batches, 1):
        if number > 100:
            combined["stopped"] = "Limite de 100 bloques; quedan bloques sin ejecutar."
            break
        if (len(combined["result_sets"]) >= MAX_RESULT_SETS or total_bytes >= MAX_BYTES
                or total_cells >= MAX_CELLS):
            combined["stopped"] = "Limite global de resultados; quedan bloques sin ejecutar."
            break
        latest = None

        def progress(current):
            nonlocal latest
            latest = current
            if on_progress:
                on_progress({
                    "result_sets": combined["result_sets"] + current["result_sets"],
                    "messages": combined["messages"] + (sql_messages + current["messages"])[:100],
                    "affected_rows": combined["affected_rows"] + current["affected_rows"],
                    "transitions": total_transitions + current.get("transitions", 0),
                    "stopped": f"Bloque {number}/{len(batches)} en curso.",
                })

        try:
            with contextlib.redirect_stdout(sys.stderr):
                _, messages = sql_executor.execute_query(cursor, batch)
            try:
                select_statement(batch)
                single_select = True
            except ValueError:
                single_select = False
            current = fetch_result_sets(
                cursor, messages[:100], progress, single_select, max_rows,
                byte_limit=MAX_BYTES - total_bytes, cell_limit=MAX_CELLS - total_cells,
                set_limit=MAX_RESULT_SETS - len(combined["result_sets"]),
                transitions_limit=transitions_limit)
        except pyodbc.Error as error:
            errors += 1
            current = latest or {"result_sets": [], "messages": [], "affected_rows": 0}
            current = dict(current, stopped="")
            for preview in current["result_sets"]:
                if preview.get("reason") == "lectura en curso; resultado parcial":
                    preview["reason"] = "lectura interrumpida por error SQL"
            detail = str(error)
            if len(detail) > 4000:
                detail = detail[:4000] + " [detalle recortado a 4000 caracteres]"
            combined["messages"].append(
                f"ERROR bloque {number} (líneas {start}-{end} del script). "
                f"Detalle del controlador/servidor: {detail}. "
                "La línea exacta solo está disponible si el servidor la incluye en el detalle.")
        else:
            combined["messages"].append(
                f"Bloque {number} (líneas {start}-{end}): ejecutado; "
                f"{len(current['result_sets'])} conjuntos, {current['affected_rows']} filas afectadas.")
        tag_block_result_sets(current["result_sets"], number, len(batches),
                              batch, start)
        combined["result_sets"].extend(current["result_sets"])
        sql_messages.extend(current["messages"][:max(0, 100 - len(sql_messages))])
        combined["affected_rows"] += current["affected_rows"]
        total_transitions += current.get("transitions", 0)
        combined["transitions"] = total_transitions
        total_bytes += sum(item.get("bytes", 0) for item in current["result_sets"])
        total_cells += sum(len(item["rows"]) * len(item["columns"])
                           for item in current["result_sets"])
        if current.get("stopped"):
            combined["stopped"] = current["stopped"]
            break
        if on_progress:
            on_progress({**combined, "messages": combined["messages"] + sql_messages,
                         "stopped": f"Bloque {number}/{len(batches)} finalizado; ejecución en curso."})
    if errors:
        combined["stopped"] = (f"Se presentaron inconvenientes en {errors} bloque(s). "
                               "Consulte Messages para el detalle. " + combined["stopped"]).strip()
    combined["messages"].extend(sql_messages)
    combined["error_count"] = errors
    combined["transitions"] = total_transitions
    return combined


def emit_progress(result):
    print(json.dumps({"progress": result}, ensure_ascii=False), flush=True)


def emit_stage(stage):
    print(json.dumps({"stage": stage}, ensure_ascii=False), flush=True)


def watch_memory(operation="Consulta SQL", ram_percent=0):
    from memory_pressure import RamGuard
    ram = RamGuard(ram_percent)
    while True:
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_bytes = rss if sys.platform == "darwin" else rss * 1024
        if rss_bytes > MAX_PROCESS_BYTES:
            print(f"{operation}: proceso detenido por exceder 256 MiB de memoria.",
                  file=sys.stderr, flush=True)
            os._exit(3)
        try:
            reason = ram.check()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            reason = f"No se pudo verificar el limite de RAM: {error}"
        if reason:
            print(f"{operation}: {reason}", file=sys.stderr, flush=True)
            os._exit(4)
        time.sleep(0.1)


def run_full_export(cursor, request: dict) -> dict:
    """Capturar el SELECT completo a disco y volcarlo al formato pedido."""
    import tempfile
    from result_export import export_full_from_capture
    kind = request.get("kind", "csv")
    if kind not in ("csv", "json", "xlsx"):
        raise ValueError(f"Formato no soportado: {kind}.")
    path = request.get("path")
    temporary = request.get("temporary")
    if not isinstance(path, str) or not path:
        raise ValueError("Ruta de exportación no válida.")
    query = request.get("query", "")
    if not isinstance(query, str) or not query.strip():
        raise ValueError("No hay SQL para exportar.")
    select_statement(query)
    descriptor, capture_path = tempfile.mkstemp(
        dir=os.path.dirname(os.path.abspath(path)), suffix=".cloudsql")
    os.close(descriptor)
    try:
        captured = capture_to_disk(cursor, capture_path, 0, 0,
                                   lambda event: None,
                                   request.get("ram_percent", 0),
                                   text_size=TEXT_SIZE)["disk"]
        exported = export_full_from_capture(capture_path, path, kind, temporary)
    finally:
        try:
            os.remove(capture_path)
        except OSError:
            pass
    exported["capture_state"] = captured["state"]
    if captured["reason"]:
        exported["reason"] = (exported["reason"] + " | captura: " + captured["reason"]
                              if exported["reason"] else "captura: " + captured["reason"])
    return {"full_export": exported,
            "messages": ["Exportación completa: sin límite de filas."],
            "stopped": ""}


def execute_preview(request: dict, on_progress=None, on_stage=None) -> dict:
    import sql_executor

    preview_rows = request.get("preview_rows", 1000)
    if type(preview_rows) is not int or not 1 <= preview_rows <= 1000:
        raise ValueError("Limite de vista previa no valido.")
    transitions_limit = request.get("max_transitions", 100)
    if type(transitions_limit) is not int or not 10 <= transitions_limit <= 2000:
        raise ValueError("Limite de transiciones no valido.")
    if request["alias"] == "LOCAL-Dev":
        if request.get("operation") == "analysis":
            names, warnings = referenced_tables(request["query"])
            return {"analysis": "SIMULACION LOCAL-Dev: no hay estadisticas reales.\nObjetos: "
                    + ", ".join(names) + "\n" + "\n".join(warnings)}
        if request.get("operation") == "disk":
            select_statement(request["query"])
            class DemoCursor:
                description = [("ID",), ("Nombre",)]

                def __init__(self):
                    self.rows = iter([(1, "Demo"), (2, "Demo 2")])

                def fetchone(self):
                    return next(self.rows, None)

                def cancel(self):
                    pass
            return capture_to_disk(DemoCursor(), request["path"], request["disk_bytes"],
                                   request["disk_rows"], on_progress or (lambda event: None),
                                   request.get("ram_percent", 0))
        if request.get("operation") == "count":
            validate_count_query(request["query"])
            return {"total_rows": 2}
        if request.get("operation") == "metadata":
            if request["category"] == "columns":
                items = [[1, "ID", "int", 4, False], [2, "Nombre", "nvarchar", 100, True]]
            else:
                items = [[1, "dbo", "Demo", "U"]]
            return {"items": items, "has_more": False, "after": 0}
        if request.get("operation") == "plan":
            plan = sample_plan()
            plan["simulated"] = True
            return {"plan": plan,
                    "messages": ["Simulacion LOCAL-Dev; no es un plan real del servidor."],
                    "stopped": ""}
        if request.get("operation") == "full_export":
            return {"full_export": {"rows": 2, "bytes": 0, "path": "",
                                    "state": "complete",
                                    "reason": "Simulacion LOCAL-Dev"},
                    "messages": ["Simulacion LOCAL-Dev; no es una exportacion real."],
                    "stopped": ""}
        result = {
            "result_sets": [{
                "columns": ["ID", "Nombre", "Valor"],
                "rows": [["1", "Test1", "Valor de prueba"],
                         ["2", "Test2", "Otro valor"]],
                "truncated": False, "reason": "", "shortened_cells": 0,
                "affected_rows": 0, "bytes": 0, "total_rows": 2,
            }],
            "messages": ["Simulacion LOCAL-Dev; no es una conexion SQL real."],
            "affected_rows": 0, "stopped": "",
        }
        preview = result["result_sets"][0]
        if preview_rows < len(preview["rows"]):
            preview.update(rows=preview["rows"][:preview_rows], truncated=True, total_rows=None,
                           reason=f"limite de {preview_rows} filas")
        return result

    if request.get("auth_method") == "sql":
        sql_user = (request.get("sql_user") or "").strip()
        sql_password = request.get("sql_password") or ""
        if not sql_user or not sql_password:
            raise ValueError("Autenticación SQL requiere usuario y contraseña.")
        connect = lambda: sql_executor.create_sql_auth_connection(  # noqa: E731
            request["host"], request["database"], sql_user, sql_password)
    else:
        token = sql_executor.get_database_token()
        connect = lambda: sql_executor.create_connection(  # noqa: E731
            request["host"], request["database"], token)
    with contextlib.ExitStack() as resources:
        conn = connect()
        if on_stage is not None:
            on_stage("connected")
        resources.callback(conn.close)
        conn.timeout = request["timeout"]
        cursor = conn.cursor()
        resources.callback(cursor.close)
        if request.get("operation") == "analysis":
            return analyze_query(cursor, request["query"])
        if request.get("operation") == "metadata":
            return fetch_metadata(cursor, request)
        if request.get("operation") == "count":
            sql = validate_count_query(request["query"])
            cursor.execute(sql)
            row = cursor.fetchone()
            if row is None or len(row) != 1 or not isinstance(row[0], int) or row[0] < 0:
                raise ValueError("La consulta de conteo no devolvio un entero no negativo.")
            if cursor.fetchone() is not None or cursor.nextset():
                raise ValueError("El conteo debe devolver una sola fila y un solo conjunto.")
            return {"total_rows": row[0]}
        if request.get("operation") == "plan":
            batches = [batch for _, _, batch in split_go_batches(request["query"])]
            return {"plan": run_plan(cursor, batches, request.get("plan_mode", "estimated")),
                    "messages": [], "stopped": ""}
        if request.get("operation") == "full_export":
            select_statement(request.get("query", ""))
            cursor.execute(f"SET TEXTSIZE {TEXT_SIZE}")
            cursor.execute("SELECT @@TEXTSIZE")
            size_row = cursor.fetchone()
            if size_row is None or type(size_row[0]) is not int or size_row[0] != TEXT_SIZE:
                raise ValueError("SQL Server no confirmo SET TEXTSIZE 16384; exportacion detenida.")
            if cursor.fetchone() is not None:
                raise ValueError("Respuesta inesperada al verificar @@TEXTSIZE.")
            cursor.execute(request["query"])
            return run_full_export(cursor, request)
        # Bound large text/binary values before the ODBC driver allocates them.
        cursor.execute(f"SET TEXTSIZE {TEXT_SIZE}")
        if request.get("operation") == "disk":
            select_statement(request["query"])
            cursor.execute("SELECT @@TEXTSIZE")
            size_row = cursor.fetchone()
            if size_row is None or type(size_row[0]) is not int or size_row[0] != TEXT_SIZE:
                raise ValueError("SQL Server no confirmo SET TEXTSIZE 16384; captura detenida.")
            if cursor.fetchone() is not None:
                raise ValueError("Respuesta inesperada al verificar @@TEXTSIZE.")
            cursor.execute(request["query"])
            return capture_to_disk(cursor, request["path"], request["disk_bytes"],
                                   request["disk_rows"], on_progress or (lambda event: None),
                                   request.get("ram_percent", 0), text_size=size_row[0])
        return execute_preview_batches(cursor, request["query"],
                                       request.get("preview_rows", 1000), on_progress,
                                       transitions_limit)


def clean_worker_stderr(text):
    """Ruido fuera, señal dentro: quita logs Azure y deja el error real."""
    lines = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^(INFO|DEBUG|WARNING)\s*:", stripped):
            continue
        lines.append(stripped)
    cleaned = "\n".join(lines[-8:])
    return cleaned if cleaned else "El worker fallo sin detalle en stderr."


def main() -> int:
    # Los logs INFO de Azure SDK salen por stderr y contaminaban los errores.
    logging.getLogger("azure").setLevel(logging.WARNING)
    try:
        request = json.load(sys.stdin)
        percent = request.get("ram_percent", 0)
        if type(percent) is not int or (percent != 0 and not 10 <= percent <= 95):
            raise ValueError("Limite porcentual de RAM no valido.")
        threading.Thread(target=watch_memory,
                         kwargs={"ram_percent": percent},
                         daemon=True).start()
        result = execute_preview(request, emit_progress, emit_stage)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    except Exception as error:
        print(json.dumps({"error": str(error)[:2000]}, ensure_ascii=False), flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
