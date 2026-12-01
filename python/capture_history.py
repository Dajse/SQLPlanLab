"""Small persistent execution catalog; result rows remain in their capture files."""
import contextlib
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3


def connect_catalog(folder):
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "history.sqlite", timeout=0.2)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS executions ("
        "path TEXT PRIMARY KEY, source TEXT NOT NULL, started TEXT NOT NULL, "
        "rows INTEGER NOT NULL, state TEXT NOT NULL, reason TEXT NOT NULL)")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS executions_source ON executions(source, started DESC)")
    return connection


def register_capture(folder, path, source):
    with contextlib.closing(connect_catalog(folder)) as connection, connection:
        connection.execute("INSERT INTO executions VALUES (?,?,?,0,'running','')",
                           (str(Path(path).resolve()),
                            str(Path(source).resolve()) if source else "",
                            datetime.now().isoformat(timespec="microseconds")))


def update_capture(folder, path, rows, state, reason=""):
    with contextlib.closing(connect_catalog(folder)) as connection, connection:
        connection.execute("UPDATE executions SET rows=?,state=?,reason=? WHERE path=?",
                           (rows, state, reason[:2000], str(Path(path).resolve())))


def list_captures(folder, source):
    catalog = Path(folder) / "history.sqlite"
    if not catalog.exists():
        return {"executions": []}
    uri = catalog.resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as connection:
        cursor = connection.execute(
            "SELECT path,started,rows,state,reason FROM executions WHERE source=? "
            "ORDER BY started DESC,path DESC LIMIT 501",
            (str(Path(source).resolve()) if source else "",))
        records = [dict(zip(("path", "started", "rows", "state", "reason"), row))
                   for row in cursor]
    for record in records[:500]:
        path = Path(record["path"])
        if not path.exists() or path.stat().st_size == 0:
            continue
        try:
            from disk_results import APPLICATION_ID
            with contextlib.closing(sqlite3.connect(
                    path.as_uri() + "?mode=ro", uri=True, timeout=0)) as capture:
                capture.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
                if capture.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                    raise ValueError("El archivo no es una captura SQLPlanLab.")
                row = capture.execute("SELECT value FROM metadata WHERE id=1").fetchone()
                if row is None:
                    raise ValueError("Captura sin metadata confirmada.")
                metadata = json.loads(row[0])
                if type(metadata["rows"]) is not int or metadata["rows"] < 0:
                    raise ValueError("Filas guardadas no validas.")
                if metadata["state"] not in ("running", "complete", "partial"):
                    raise ValueError("Estado de captura no valido.")
                record.update(rows=metadata["rows"], state=metadata["state"],
                              reason=str(metadata["reason"])[:2000])
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as error:
            record["reason"] = (
                f"{record['reason']} No se pudo releer metadata; se muestra el ultimo estado "
                f"registrado: {error}")[:2000]
    return {"executions": records[:500], "has_more": len(records) > 500}


def clean_captures(folder):
    """Delete only regular .cloudsql children, never links or external manual saves."""
    folder = Path(folder)
    removed = 0
    errors = []
    catalog = connect_catalog(folder) if (folder / "history.sqlite").exists() else None
    try:
        if not folder.exists():
            return {"removed": 0, "errors": []}
        with os.scandir(folder) as entries:
            for entry in entries:
                if not entry.name.endswith(".cloudsql") or not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    canonical_path = str(Path(entry.path).resolve())
                    os.unlink(entry.path)
                    removed += 1
                    if catalog is not None:
                        catalog.execute("DELETE FROM executions WHERE path=?",
                                        (canonical_path,))
                        catalog.commit()
                except OSError as error:
                    if len(errors) < 100:
                        errors.append(f"{entry.name}: {error}")
    finally:
        if catalog is not None:
            catalog.close()
    return {"removed": removed, "errors": errors}


def main():
    import sys
    import threading
    from query_preview_worker import watch_memory
    threading.Thread(target=watch_memory, args=("Historial de capturas",), daemon=True).start()
    try:
        request = json.load(sys.stdin)
        if request["operation"] == "clean":
            result = clean_captures(request["folder"])
        elif request["operation"] == "list":
            result = list_captures(request["folder"], request["source"])
        else:
            raise ValueError("Operacion de historial no valida.")
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
