"""Export bounded previews without interpreting database values as formulas."""
import csv
import html as html_module
import io
import json
import os
from pathlib import Path
import tempfile
import zipfile

MAX_BUNDLE_MESSAGES = 500
MAX_BUNDLE_QUERY_CHARS = 200_000


def _cell_text(value):
    return "" if value is None else str(value)


def export_previews(path, kind, previews, temporary=None):
    target = Path(path)
    if temporary is None:
        descriptor, temporary = tempfile.mkstemp(dir=target.parent, suffix="." + kind)
        os.close(descriptor)
    try:
        if kind == "xlsx":
            from openpyxl import Workbook
            from openpyxl.cell import WriteOnlyCell
            workbook = Workbook(write_only=True)
            for index, preview in enumerate(previews, 1):
                sheet = workbook.create_sheet(f"Result {index}")
                for row in [preview["columns"], *preview["rows"]]:
                    cells = []
                    for value in row:
                        cell = WriteOnlyCell(sheet, value=str(value))
                        cell.data_type = "s"
                        cells.append(cell)
                    sheet.append(cells)
            workbook.save(temporary)
        else:
            with open(temporary, "w", encoding="utf-8", newline="") as output:
                if kind == "json":
                    json.dump({"result_sets": previews}, output, ensure_ascii=False)
                elif kind == "csv":
                    writer = csv.writer(output)
                    for index, preview in enumerate(previews):
                        if len(previews) > 1:
                            if index:
                                writer.writerow([])
                            writer.writerow([f"Result {index + 1} (vista previa)"])
                        writer.writerow(preview["columns"])
                        writer.writerows(preview["rows"])
                else:
                    raise ValueError(f"Formato no soportado: {kind}")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def export_sets_separate(directory, kind, previews, prefix="result"):
    """Un archivo por result set: <prefix>_1.<kind>, <prefix>_2.<kind>, ..."""
    if kind not in ("csv", "json", "xlsx"):
        raise ValueError(f"Formato no soportado: {kind}")
    if not isinstance(previews, list) or not previews:
        raise ValueError("Sin result sets para exportar.")
    target_dir = Path(directory)
    target_dir.mkdir(parents=True, exist_ok=True)
    written = []
    try:
        for index, preview in enumerate(previews, 1):
            columns = [str(c) for c in preview["columns"]]
            rows = [[_cell_text(v) for v in row] for row in preview["rows"]]
            single = {"columns": columns, "rows": rows}
            out = target_dir / f"{prefix}_{index}.{kind}"
            descriptor, temporary = tempfile.mkstemp(dir=target_dir, suffix="." + kind)
            os.close(descriptor)
            try:
                if kind == "xlsx":
                    from openpyxl import Workbook
                    from openpyxl.cell import WriteOnlyCell
                    workbook = Workbook(write_only=True)
                    sheet = workbook.create_sheet("Result 1")
                    for row in [columns, *rows]:
                        sheet.append([_string_cell(sheet, v) for v in row])
                    workbook.save(temporary)
                elif kind == "json":
                    with open(temporary, "w", encoding="utf-8") as output:
                        json.dump(single, output, ensure_ascii=False)
                else:
                    with open(temporary, "w", encoding="utf-8", newline="") as output:
                        writer = csv.writer(output)
                        writer.writerow(columns)
                        writer.writerows(rows)
                os.replace(temporary, out)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            written.append(str(out))
    except Exception:
        for path in written:
            try:
                os.unlink(path)
            except OSError:
                pass
        raise
    return written


def _string_cell(sheet, value):
    from openpyxl.cell import WriteOnlyCell
    cell = WriteOnlyCell(sheet, value=value)
    cell.data_type = "s"
    return cell


def _plan_operators_csv(plan):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["statement", "id", "operacion", "objeto", "filas_est",
                     "filas_reales", "costo", "pct_lote", "avisos"])
    for number, statement in enumerate(plan.get("statements", []), 1):
        for node in statement.get("nodes", []):
            access = node.get("access") or {}
            table = access.get("table", "")
            actual = node.get("actual") or {}
            writer.writerow([
                statement.get("type", "?"), node.get("id"),
                node.get("physical", "?"), table,
                node.get("est_rows", ""), actual.get("rows", ""),
                node.get("subtree_cost", ""), node.get("cost_pct", ""),
                "; ".join(node.get("warnings", [])),
            ])
    return output.getvalue()


def export_bundle_zip(zip_path, bundle, temporary=None):
    """Paquete completo: query + resultados + plan + mensajes + meta."""
    target = Path(zip_path)
    previews = bundle.get("previews") or []
    if not isinstance(previews, list):
        raise ValueError("Paquete sin result sets.")
    plan = bundle.get("plan") or {}
    messages = list(bundle.get("messages") or [])[-MAX_BUNDLE_MESSAGES:]
    query = str(bundle.get("query") or "")[:MAX_BUNDLE_QUERY_CHARS]
    connection = bundle.get("connection") or {}
    meta = {
        "app": "SQLPlanLab",
        "exported_at": bundle.get("exported_at", ""),
        "server": {key: connection.get(key, "") for key in
                   ("alias", "host", "database", "env")},
        "duration_s": bundle.get("duration_s"),
        "notice": bundle.get("notice", ""),
        "result_sets": len(previews),
        "preview_rows": [len(p.get("rows", [])) for p in previews],
        "truncated": [bool(p.get("truncated")) for p in previews],
        "has_plan": bool(plan.get("statements")),
        "messages": len(messages),
    }
    if temporary is None:
        descriptor, temporary = tempfile.mkstemp(dir=target.parent, suffix=".zip")
        os.close(descriptor)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as bundle_zip:
            bundle_zip.writestr("query.sql", query)
            bundle_zip.writestr("meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
            bundle_zip.writestr("messages.txt", "\n".join(messages) + "\n")
            for index, preview in enumerate(previews, 1):
                output = io.StringIO()
                writer = csv.writer(output)
                writer.writerow([str(c) for c in preview.get("columns", [])])
                for row in preview.get("rows", []):
                    writer.writerow([_cell_text(v) for v in row])
                bundle_zip.writestr(f"results/result_{index}.csv", output.getvalue())
            if plan.get("statements"):
                bundle_zip.writestr("plan/plan.json",
                                    json.dumps(plan, ensure_ascii=False, indent=2))
                bundle_zip.writestr("plan/operators.csv", _plan_operators_csv(plan))
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return str(target)


def _html_table(columns, rows, title):
    esc = html_module.escape
    head = "".join(f"<th>{esc(str(c))}</th>" for c in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{esc(str(v))}</td>" for v in row) + "</tr>"
        for row in rows)
    return f"<h2>{esc(title)}</h2><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def export_html_report(path, report, temporary=None):
    """Reporte autocontenido: resumen + grillas + plan + mensajes."""
    target = Path(path)
    esc = html_module.escape
    previews = report.get("previews") or []
    plan = report.get("plan") or {}
    messages = list(report.get("messages") or [])[-MAX_BUNDLE_MESSAGES:]
    query = str(report.get("query") or "")[:MAX_BUNDLE_QUERY_CHARS]
    connection = report.get("connection") or {}
    parts = ["<!DOCTYPE html><html lang=\"es\"><head><meta charset=\"utf-8\">",
             "<title>SQLPlanLab - Reporte</title>",
             "<style>body{font-family:monospace;margin:2em}table{border-collapse:collapse;"
             "margin:1em 0}th,td{border:1px solid #999;padding:4px 8px;text-align:left}"
             "th{background:#eee}pre{background:#f4f4f4;padding:1em;overflow:auto}</style>",
             "</head><body><h1>SQLPlanLab - Reporte de ejecución</h1>"]
    parts.append("<ul><li>Servidor: %s (%s)</li><li>Exportado: %s</li><li>Nota: %s</li></ul>" % (
        esc(str(connection.get("alias", ""))), esc(str(connection.get("database", ""))),
        esc(str(report.get("exported_at", ""))), esc(str(report.get("notice", "")))))
    parts.append("<h2>Query</h2><pre>%s</pre>" % esc(query))
    for index, preview in enumerate(previews, 1):
        parts.append(_html_table(preview.get("columns", []), preview.get("rows", []),
                                 f"Resultado {index} (vista previa)"))
    if plan.get("statements"):
        rows = []
        for number, statement in enumerate(plan["statements"], 1):
            for node in statement.get("nodes", []):
                access = node.get("access") or {}
                actual = node.get("actual") or {}
                rows.append([statement.get("type", "?"), node.get("id"),
                             node.get("physical", "?"), access.get("table", ""),
                             node.get("est_rows", ""), actual.get("rows", ""),
                             node.get("cost_pct", ""),
                             "; ".join(node.get("warnings", []))])
        parts.append(_html_table(
            ["statement", "id", "operación", "objeto", "filas est.", "filas reales",
             "% lote", "avisos"], rows, "Plan de ejecución"))
    tab_messages = str(report.get("messages_tab") or "")
    if tab_messages.strip():
        parts.append("<h2>Messages</h2><pre>%s</pre>" % esc(tab_messages))
    parts.append("<h2>Log</h2><pre>%s</pre>" % esc("\n".join(messages)))
    parts.append("</body></html>")
    if temporary is None:
        descriptor, temporary = tempfile.mkstemp(dir=target.parent, suffix=".html")
        os.close(descriptor)
    try:
        with open(temporary, "w", encoding="utf-8") as output:
            output.write("".join(parts))
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return str(target)


def export_full_from_capture(capture_path, out_path, kind, temporary=None):
    """Exportar captura completa a csv/json/xlsx con streaming por páginas."""
    from disk_results import read_page
    if kind not in ("csv", "json", "xlsx"):
        raise ValueError(f"Formato no soportado: {kind}")
    target = Path(out_path)
    first = read_page(capture_path, 0, 1)
    columns = first["result_sets"][0]["columns"]
    total = first["disk"]["rows"]
    state = first["disk"]["state"]
    reason = first["disk"]["reason"]
    if temporary is None:
        descriptor, temporary = tempfile.mkstemp(dir=target.parent, suffix="." + kind)
        os.close(descriptor)
    written = 0
    try:
        if kind == "xlsx":
            from openpyxl import Workbook
            workbook = Workbook(write_only=True)
            sheet = workbook.create_sheet("Result 1")
            sheet.append([_string_cell(sheet, c) for c in columns])
            start = 0
            while True:
                page = read_page(capture_path, start, 10000)
                rows = page["result_sets"][0]["rows"]
                if not rows:
                    break
                for row in rows:
                    sheet.append([_string_cell(sheet, v) for v in row])
                written += len(rows)
                start = page["end"]
                if start >= total:
                    break
            workbook.save(temporary)
        elif kind == "json":
            with open(temporary, "w", encoding="utf-8") as output:
                output.write('{"result_sets": [{"columns": ')
                json.dump(columns, output, ensure_ascii=False)
                output.write(', "rows": [')
                start = 0
                first_row = True
                while True:
                    page = read_page(capture_path, start, 10000)
                    rows = page["result_sets"][0]["rows"]
                    if not rows:
                        break
                    for row in rows:
                        if not first_row:
                            output.write(",")
                        json.dump([_cell_text(v) for v in row], output,
                                  ensure_ascii=False)
                        first_row = False
                    written += len(rows)
                    start = page["end"]
                    if start >= total:
                        break
                output.write('], "complete": %s, "reason": ' % (
                    "true" if state == "complete" else "false"))
                json.dump(reason, output, ensure_ascii=False)
                output.write("}]}")
        else:
            with open(temporary, "w", encoding="utf-8", newline="") as output:
                writer = csv.writer(output)
                writer.writerow(columns)
                start = 0
                while True:
                    page = read_page(capture_path, start, 10000)
                    rows = page["result_sets"][0]["rows"]
                    if not rows:
                        break
                    writer.writerows([[_cell_text(v) for v in row] for row in rows])
                    written += len(rows)
                    start = page["end"]
                    if start >= total:
                        break
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"path": str(target), "rows": written, "bytes": target.stat().st_size,
            "state": state, "reason": reason}


def main():
    import sys
    import threading
    from query_preview_worker import watch_memory
    threading.Thread(target=watch_memory, args=("Exportacion",), daemon=True).start()
    try:
        from result_preview import MAX_OUTPUT_BYTES
        request = json.loads(sys.stdin.buffer.read(MAX_OUTPUT_BYTES * 6))
        mode = request.get("mode", "single")
        if mode == "sets":
            files = export_sets_separate(request["dir"], request["kind"],
                                         request["previews"],
                                         request.get("prefix", "result"))
            print(json.dumps({"ok": True, "files": files, "kind": request["kind"]}))
        elif mode == "bundle":
            path = export_bundle_zip(request["path"], request.get("bundle", {}),
                                     request.get("temporary"))
            print(json.dumps({"ok": True, "path": path}))
        elif mode == "html":
            path = export_html_report(request["path"], request.get("report", {}),
                                      request.get("temporary"))
            print(json.dumps({"ok": True, "path": path}))
        else:
            export_previews(request["path"], request["kind"], request["previews"],
                            request["temporary"])
            print(json.dumps({"ok": True}))
        return 0
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        print(json.dumps({"error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
