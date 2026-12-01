"""Isolated, time-bounded formatting worker. Reads one JSON request from stdin."""
import json
import sys
import threading

import sqlparse

from sql_editor import MAX_FORMAT_CHARS
from query_preview_worker import watch_memory


def main():
    threading.Thread(target=watch_memory, args=("Formateo SQL",), daemon=True).start()
    try:
        request = json.loads(sys.stdin.buffer.read(MAX_FORMAT_CHARS * 12 + 1024))
        query = request["query"]
        if not isinstance(query, str) or len(query) > MAX_FORMAT_CHARS:
            raise ValueError("SQL demasiado grande para formatear (maximo 200.000 caracteres).")
        formatted = sqlparse.format(query, reindent=True, keyword_case="upper")
        if len(formatted) > MAX_FORMAT_CHARS * 4:
            raise ValueError("El SQL formateado supera el limite permitido.")
        print(json.dumps({"sql": formatted}))
    except (ValueError, KeyError, TypeError, sqlparse.exceptions.SQLParseError) as error:
        print(json.dumps({"error": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
