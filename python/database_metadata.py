"""Paged metadata SQL; identifiers are obtained from SQL Server, not interpolated."""
PAGE_SIZE = 200
CATEGORIES = {
    "tables": ("Tablas", ("U",)),
    "views": ("Vistas", ("V",)),
    "procedures": ("Procedimientos", ("P",)),
    "functions": ("Funciones", ("FN", "IF", "TF")),
}


def fetch_metadata(cursor, request: dict) -> dict:
    category = request["category"]
    after = int(request.get("after", 0))
    if category == "columns":
        sql = """
            SELECT TOP (201) c.column_id, c.name, t.name,
                   c.max_length, c.is_nullable
            FROM sys.columns c JOIN sys.types t ON c.user_type_id = t.user_type_id
            WHERE c.object_id = ? AND c.column_id > ?
            ORDER BY c.column_id
        """
        params = (int(request["object_id"]), after)
    else:
        types = CATEGORIES[category][1]
        placeholders = ", ".join("?" for _ in types)
        sql = f"""
            SELECT TOP (201) o.object_id, s.name, o.name, o.type
            FROM sys.objects o JOIN sys.schemas s ON o.schema_id = s.schema_id
            WHERE o.is_ms_shipped = 0 AND o.type IN ({placeholders})
                  AND o.object_id > ?
            ORDER BY o.object_id
        """
        params = (*types, after)
    cursor.execute(sql, params)
    rows = cursor.fetchmany(PAGE_SIZE + 1)
    return {
        "items": [list(row) for row in rows[:PAGE_SIZE]],
        "has_more": len(rows) > PAGE_SIZE,
        "after": rows[PAGE_SIZE - 1][0] if len(rows) >= PAGE_SIZE else after,
    }
