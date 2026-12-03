"""Bounded, display-only SQL results. Never materialize an entire result set."""
import json
import time

MAX_ROWS = 1000
MAX_COLUMNS = 200
MAX_CELLS = 50000
MAX_BYTES = 8 * 1024 * 1024
MAX_CELL_CHARS = 4096
TEXT_SIZE = 16 * 1024
MAX_PROCESS_BYTES = 256 * 1024 * 1024
MAX_OUTPUT_BYTES = MAX_BYTES + 1024 * 1024
MAX_RESULT_SETS = 20


def display_value(value) -> tuple[str, bool]:
    if value is None:
        return "", False
    if isinstance(value, bytes):
        shortened = len(value) > MAX_CELL_CHARS // 4
        text = str(value[:MAX_CELL_CHARS // 4])
    else:
        text = str(value)
        shortened = len(text) > MAX_CELL_CHARS
    if shortened or len(text) > MAX_CELL_CHARS:
        return text[:MAX_CELL_CHARS - 3] + "...", True
    return text, False


def fetch_preview(cursor, byte_limit: int = MAX_BYTES, cell_limit: int = MAX_CELLS,
                  on_progress=None, max_rows=MAX_ROWS) -> dict:
    description = cursor.description or []
    if len(description) > MAX_COLUMNS:
        raise ValueError(
            f"La consulta devuelve {len(description)} columnas; "
            f"el limite de vista previa es {MAX_COLUMNS}. Selecciona menos columnas."
        )
    columns = [str(column[0])[:256] for column in description]
    rows = []
    result = {
        "columns": columns,
        "rows": rows,
        "truncated": False,
        "reason": "",
        "shortened_cells": 0,
        "affected_rows": max(cursor.rowcount, 0),
        "bytes": len(json.dumps(columns, ensure_ascii=False).encode("utf-8")),
    }
    if not columns:
        return result

    if type(max_rows) is not int or not 1 <= max_rows <= MAX_ROWS:
        raise ValueError("Vista previa: limite de filas fuera de rango (1-1000).")
    row_limit = min(max_rows, cell_limit // len(columns))
    last_progress = time.monotonic()
    while True:
        try:
            row = cursor.fetchone()
        except Exception:
            if on_progress:
                on_progress(result)
            raise
        if row is None:
            break
        if len(rows) >= row_limit:
            result["truncated"] = True
            result["reason"] = f"limite de {row_limit} filas / {MAX_CELLS} celdas"
            break
        values = [display_value(value) for value in row]
        display_row = [text for text, _ in values]
        row_bytes = len(json.dumps(display_row, ensure_ascii=False).encode("utf-8")) + 2
        if result["bytes"] + row_bytes > byte_limit:
            result["truncated"] = True
            result["reason"] = "limite de 8 MiB de datos de vista previa"
            break
        rows.append(display_row)
        result["shortened_cells"] += sum(shortened for _, shortened in values)
        result["bytes"] += row_bytes
        if on_progress and (len(rows) == 1 or len(rows) % 100 == 0
                            or time.monotonic() - last_progress >= 0.5):
            on_progress(result)
            last_progress = time.monotonic()
    return result


def fetch_result_sets(cursor, initial_messages=(), on_progress=None, single_select=False,
                      max_rows=MAX_ROWS, byte_limit=MAX_BYTES, cell_limit=MAX_CELLS,
                      set_limit=MAX_RESULT_SETS, transitions_limit=100) -> dict:
    result_sets = []
    messages = [str(message)[:1024] for message in list(initial_messages)[:100]]
    affected_rows = 0
    total_bytes = 0
    total_cells = 0
    stopped = ""
    transitions = 0

    def capture_messages():
        for _, message in getattr(cursor, "messages", ()) or ():
            text = str(message)[:1024]
            if len(messages) < 100 and text not in messages:
                messages.append(text)

    while True:
        capture_messages()
        if cursor.description:
            if len(result_sets) >= set_limit or total_cells >= cell_limit or total_bytes >= byte_limit:
                stopped = "Limite global de conjuntos, celdas o memoria; hay resultados no cargados."
                cursor.cancel()
                break
            def progress(current):
                if on_progress:
                    on_progress({
                        "result_sets": result_sets + [dict(current, truncated=True,
                            total_rows=None, reason="lectura en curso; resultado parcial")],
                        "messages": messages, "affected_rows": affected_rows,
                        "stopped": "Lectura en curso; solo se muestran filas recibidas.",
                    })

            preview = fetch_preview(cursor, byte_limit - total_bytes, cell_limit - total_cells,
                                    progress if on_progress else None, max_rows)
            if preview["bytes"] > byte_limit - total_bytes:
                stopped = "Limite global de memoria; hay resultados no cargados."
                cursor.cancel()
                break
            total_bytes += preview["bytes"]
            total_cells += len(preview["rows"]) * len(preview["columns"])
            preview["total_rows"] = None if preview["truncated"] else len(preview["rows"])
            result_sets.append(preview)
            if on_progress:
                on_progress({"result_sets": result_sets, "messages": messages,
                             "affected_rows": affected_rows, "transitions": transitions,
                             "stopped": "Batch en curso."})
        else:
            affected_rows += max(cursor.rowcount, 0)
        capture_messages()
        if on_progress and not cursor.description:
            on_progress({"result_sets": result_sets, "messages": messages,
                         "affected_rows": affected_rows, "transitions": transitions,
                         "stopped": "Batch en curso."})
        if single_select and result_sets:
            if result_sets[-1]["truncated"]:
                cursor.cancel()
            break
        if not cursor.nextset():
            break
        transitions += 1
        if transitions > transitions_limit:
            stopped = (f"Limite de {transitions_limit} transiciones entre resultados; "
                       "batch interrumpido.")
            cursor.cancel()
            break
    return {
        "result_sets": result_sets, "messages": messages,
        "affected_rows": affected_rows, "stopped": stopped,
        "transitions": transitions,
    }
