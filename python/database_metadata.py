"""Paged metadata SQL; identifiers are obtained from SQL Server, not interpolated."""
PAGE_SIZE = 200
CATEGORIES = {
    "tables": ("Tablas", ("U",)),
    "views": ("Vistas", ("V",)),
    "procedures": ("Procedimientos", ("P",)),
    "functions": ("Funciones", ("FN", "IF", "TF")),
}

ORDERS = ("name", "schema")


def _coerce_key(after, size: int, fill):
    if isinstance(after, (list, tuple)) and len(after) == size:
        return list(after)
    return [fill] * size


def fetch_metadata(cursor, request: dict) -> dict:
    category = request["category"]
    if category == "columns":
        return _fetch_columns(cursor, request)
    if category == "schemas":
        return _fetch_schemas(cursor, request)
    return _fetch_objects(cursor, request)


def _fetch_columns(cursor, request: dict) -> dict:
    after = request.get("after", 0)
    try:
        after = int(after)
    except (TypeError, ValueError):
        after = 0
    params: list = [int(request["object_id"]), after]
    sql = """
            SELECT TOP (201) c.column_id, c.name, t.name,
                   c.max_length, c.is_nullable
            FROM sys.columns c JOIN sys.types t ON c.user_type_id = t.user_type_id
            WHERE c.object_id = ? AND c.column_id > ?
            ORDER BY c.column_id
        """
    cursor.execute(sql, tuple(params))
    rows = cursor.fetchmany(PAGE_SIZE + 1)
    return {
        "items": [list(row) for row in rows[:PAGE_SIZE]],
        "has_more": len(rows) > PAGE_SIZE,
        "after": rows[PAGE_SIZE - 1][0] if len(rows) >= PAGE_SIZE else after,
    }


def _fetch_schemas(cursor, request: dict) -> dict:
    after = _coerce_key(request.get("after"), 1, "")[0]
    params: list = [after]
    sql = """
            SELECT TOP (201) s.schema_id, s.name
            FROM sys.schemas s
            WHERE s.name NOT IN ('sys', 'INFORMATION_SCHEMA')
                  AND s.name > ?
            ORDER BY s.name
        """
    cursor.execute(sql, tuple(params))
    rows = cursor.fetchmany(PAGE_SIZE + 1)
    return {
        "items": [list(row) for row in rows[:PAGE_SIZE]],
        "has_more": len(rows) > PAGE_SIZE,
        "after": [rows[PAGE_SIZE - 1][1]] if len(rows) >= PAGE_SIZE else [after],
    }


def _fetch_objects(cursor, request: dict) -> dict:
    category = request["category"]
    types = CATEGORIES[category][1]
    order = request.get("order", "name")
    if order not in ORDERS:
        order = "name"
    after = _coerce_key(request.get("after"), 3, "")
    try:
        after[2] = int(after[2])
    except (TypeError, ValueError):
        after[2] = 0
    params: list = list(types)
    clauses = ["o.is_ms_shipped = 0",
               "o.type IN (%s)" % ", ".join("?" for _ in types)]
    schema = (request.get("schema") or "").strip()
    if schema:
        clauses.append("s.name = ?")
        params.append(schema)
    if order == "schema":
        clauses.append("(s.name > ? OR (s.name = ? AND o.name > ?) OR "
                       "(s.name = ? AND o.name = ? AND o.object_id > ?))")
        params.extend([after[0], after[0], after[1], after[0], after[1], after[2]])
        ordering = "s.name, o.name, o.object_id"
        last = lambda row: [row[1], row[2], row[0]]  # noqa: E731
    else:
        clauses.append("(o.name > ? OR (o.name = ? AND s.name > ?) OR "
                       "(o.name = ? AND s.name = ? AND o.object_id > ?))")
        params.extend([after[0], after[0], after[1], after[0], after[1], after[2]])
        ordering = "o.name, s.name, o.object_id"
        last = lambda row: [row[2], row[1], row[0]]  # noqa: E731
    sql = """
            SELECT TOP (201) o.object_id, s.name, o.name, o.type
            FROM sys.objects o JOIN sys.schemas s ON o.schema_id = s.schema_id
            WHERE %s
            ORDER BY %s
        """ % (" AND ".join(clauses), ordering)
    cursor.execute(sql, tuple(params))
    rows = cursor.fetchmany(PAGE_SIZE + 1)
    return {
        "items": [list(row) for row in rows[:PAGE_SIZE]],
        "has_more": len(rows) > PAGE_SIZE,
        "after": last(rows[PAGE_SIZE - 1]) if len(rows) >= PAGE_SIZE else after,
    }
