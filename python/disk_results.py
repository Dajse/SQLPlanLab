"""Durable, bounded display-value capture. Pages never materialize the entire spool."""
import json
import contextlib
import os
from pathlib import Path
import shutil
import sqlite3
import time

from result_preview import MAX_BYTES, MAX_CELLS, MAX_COLUMNS, display_value

APPLICATION_ID = 1129533264
PAGE_ROWS = 500
MIN_FREE = 512 * 1024 * 1024


def capture_to_disk(cursor, path, max_bytes, max_rows, on_progress, ram_percent=0,
                    text_size=None):
    if type(max_bytes) is not int or (max_bytes != 0 and
            not 16 * 1024 * 1024 <= max_bytes <= 1_048_576 * 1024 * 1024):
        raise ValueError("Limite de disco fuera de rango (16-1048576 MiB, o 0 sin limite).")
    if type(max_rows) is not int or not 0 <= max_rows <= 2_000_000_000:
        raise ValueError("Limite de filas fuera de rango.")
    if type(ram_percent) is not int or (ram_percent != 0 and not 10 <= ram_percent <= 95):
        raise ValueError("Limite de RAM fuera de rango.")
    from memory_pressure import RamGuard
    ram = RamGuard(ram_percent)
    columns = [str(col[0])[:256] for col in cursor.description or ()]
    if not columns or len(columns) > MAX_COLUMNS:
        raise ValueError("Cargar a disco requiere un SELECT con 1-200 columnas.")
    connection = sqlite3.connect(path)
    rows = 0
    shortened = 0
    state = "partial"
    reason = ""
    try:
        connection.execute(f"PRAGMA application_id={APPLICATION_ID}")
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("PRAGMA synchronous=FULL")
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        connection.execute("PRAGMA cache_size=-2048")
        if max_bytes:
            connection.execute(f"PRAGMA max_page_count={max_bytes // page_size}")
        connection.execute("CREATE TABLE metadata (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("CREATE TABLE rows (n INTEGER PRIMARY KEY, value TEXT NOT NULL)")

        def commit_progress():
            metadata = {"columns": columns, "rows": rows, "shortened_cells": shortened,
                        "state": state, "reason": reason,
                        "text_size": text_size,
                        "warning": (
                            f"SQL: @@TEXTSIZE verificado = {text_size} bytes para LOB compatibles; "
                            if text_size is not None else
                            "TEXTSIZE SQL no verificado (simulacion/captura local); "
                        ) + "app: celdas hasta 4096 caracteres. No limita filas; no es copia integra."}
            connection.execute("INSERT OR REPLACE INTO metadata VALUES (1,?)",
                               (json.dumps(metadata, ensure_ascii=False),))
            connection.commit()
            on_progress({"disk": metadata})

        state = "running"
        commit_progress()
        last_commit = time.monotonic()
        accounted_bytes = os.path.getsize(path)
        while True:
            if max_rows and rows >= max_rows:
                reason = f"Limite de {max_rows} filas; no se comprobo si hay mas."
                break
            reason = ram.check()
            if reason:
                break
            if rows % 100 == 0 and shutil.disk_usage(Path(path).parent).free < MIN_FREE:
                reason = "Reserva de disco libre inferior a 512 MiB."
                break
            row = cursor.fetchone()
            if row is None:
                state = "complete"
                break
            values = [display_value(value) for value in row]
            encoded = json.dumps([value for value, _ in values], ensure_ascii=False)
            # Reserve room for B-tree pages and the bounded rollback journal.
            row_bytes = len(encoded.encode("utf-8")) + 4096
            if max_bytes and accounted_bytes + row_bytes + 2 * 1024 * 1024 > max_bytes:
                reason = "Limite de espacio del archivo."
                break
            connection.execute("INSERT INTO rows VALUES (?,?)", (rows + 1, encoded))
            accounted_bytes += row_bytes
            rows += 1
            shortened += sum(flag for _, flag in values)
            if rows == 1 or rows % 100 == 0 or time.monotonic() - last_commit >= 0.5:
                commit_progress()
                last_commit = time.monotonic()
        if state != "complete":
            state = "partial"
            cursor.cancel()
        commit_progress()
        return {"disk": {"rows": rows, "state": state, "reason": reason}, "path": path}
    finally:
        connection.close()


def read_page(path, start=0, page_size=PAGE_ROWS):
    if type(start) is not int or start < 0:
        raise ValueError("Pagina no valida.")
    if type(page_size) is not int or not 1 <= page_size <= 10000:
        raise ValueError("Registros por pagina fuera de rango (1-10000).")
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=0.1)) as connection:
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_BYTES + 1024 * 1024)
        if connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise ValueError("El archivo no es una captura SQLPlanLab.")
        metadata = json.loads(connection.execute("SELECT value FROM metadata WHERE id=1").fetchone()[0])
        if "text_size" not in metadata:
            metadata["warning"] = (
                "Captura anterior: TEXTSIZE efectivo no verificado. "
                "Valores guardados pueden estar abreviados a 4096 caracteres por la app; "
                "no es copia integra ni un limite de filas.")
        columns = metadata["columns"]
        if not 1 <= len(columns) <= MAX_COLUMNS:
            raise ValueError("Columnas de captura no validas.")
        page_rows = min(page_size, MAX_CELLS // len(columns))
        if start >= metadata["rows"] and start != 0:
            raise ValueError("La pagina solicitada aun no existe en las filas guardadas.")
        # A byte-limited continuation finishes its logical page before the next one.
        remaining = page_rows - start % page_rows
        rows = []
        bytes_used = 0
        cursor = connection.execute(
            "SELECT n,value FROM rows WHERE n>? ORDER BY n LIMIT ?", (start, remaining))
        for ordinal, encoded in cursor:
            size = len(encoded.encode("utf-8")) + 2
            if bytes_used + size > MAX_BYTES:
                break
            row = json.loads(encoded)
            if len(row) != len(columns):
                raise ValueError("Fila de captura no valida.")
            rows.append(row)
            bytes_used += size
        return {
            "result_sets": [{
                "columns": columns, "rows": rows, "truncated": metadata["state"] != "complete",
                "reason": metadata["reason"] or (
                    "" if metadata["state"] == "complete" else "captura parcial/en curso"),
                "total_rows": metadata["rows"] if metadata["state"] == "complete" else None,
                "shortened_cells": metadata["shortened_cells"],
            }],
            "messages": [metadata["warning"]], "affected_rows": 0, "stopped": "",
            "disk": metadata, "start": start, "end": start + len(rows),
            "page_size": page_rows, "page": start // page_rows + 1,
            "pages": max(1, (metadata["rows"] + page_rows - 1) // page_rows),
            "page_fragment": len(rows) < min(remaining, metadata["rows"] - start),
        }


def mark_interrupted(path, reason):
    with contextlib.closing(sqlite3.connect(path, timeout=0.1)) as connection:
        if connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise ValueError("El archivo no es una captura SQLPlanLab.")
        row = connection.execute("SELECT value FROM metadata WHERE id=1").fetchone()
        metadata = json.loads(row[0])
        if metadata["state"] == "running":
            metadata.update(state="partial", reason=reason[:2000])
            connection.execute("UPDATE metadata SET value=? WHERE id=1",
                               (json.dumps(metadata, ensure_ascii=False),))
            connection.commit()


def main():
    import sys
    import threading
    from query_preview_worker import watch_memory
    threading.Thread(target=watch_memory, args=("Pagina de disco",), daemon=True).start()
    try:
        request = json.load(sys.stdin)
        if request.get("interrupted"):
            mark_interrupted(request["path"], request["interrupted"])
        print(json.dumps(read_page(request["path"], request.get("start", 0),
                                   request.get("page_size", PAGE_ROWS)), ensure_ascii=False))
        return 0
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
