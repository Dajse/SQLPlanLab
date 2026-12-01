"""Read catalog statistics for statically identifiable SQL sources; never run user SQL."""
import re
import sqlparse
from sqlparse import tokens as T
from sqlparse.sql import Identifier, IdentifierList, Parenthesis, TokenList, Function


def referenced_tables(sql):
    if len(sql) > 200_000:
        raise ValueError("Analisis limitado a 200.000 caracteres SQL.")
    names, warnings = [], []
    ctes = set()

    def source(token):
        if isinstance(token, IdentifierList):
            for identifier in token.get_identifiers():
                source(identifier)
            return
        if isinstance(token, Parenthesis):
            return
        if isinstance(token, Function) or any(isinstance(child, Function)
                                              for child in getattr(token, "tokens", ())):
            warnings.append(f"Funcion/origen no resuelto: {str(token)[:100]}")
            return
        if isinstance(token, Identifier) and any(isinstance(child, Parenthesis)
                                                for child in token.tokens):
            return
        value = str(token)
        part = r'(?:\[(?:[^\]]|\]\])+\]|"(?:[^"]|"")+"|[A-Za-z_#][\w$#]*)'
        match = re.match(rf"^\s*({part}(?:\s*\.\s*{part})*)", value)
        if not match:
            warnings.append(f"Origen no resuelto: {value[:100]}")
            return
        name = match.group(1)
        components = re.findall(part, name)
        if len(components) > 2 or name.startswith("#"):
            warnings.append(f"Origen remoto/temporal no analizado: {name}")
            return
        if len(components) == 1 and components[0].strip('[]"').casefold() in ctes:
            return
        if name.casefold() not in {item.casefold() for item in names}:
            names.append(name)
        if len(names) > 50:
            raise ValueError("Analisis limitado a 50 objetos por consulta.")

    def walk(group):
        pending = False
        for token in group.tokens:
            if token.is_whitespace or token.ttype in T.Comment:
                continue
            if pending:
                source(token)
                pending = False
            if token.ttype in T.Keyword and (
                    token.normalized in {"FROM", "UPDATE", "INTO", "USING"}
                    or token.normalized.endswith("JOIN")
                    or token.normalized.endswith("APPLY")):
                pending = True
            if isinstance(token, TokenList):
                walk(token)

    statements = sqlparse.parse(sql)
    for statement in statements:
        ctes.clear()
        significant = [t for t in statement.tokens if not t.is_whitespace
                       and t.ttype not in T.Comment]
        if significant and significant[0].ttype == T.Keyword.CTE:
            definitions = significant[1]
            identifiers = (definitions.get_identifiers() if isinstance(definitions, IdentifierList)
                           else [definitions])
            for identifier in identifiers:
                if isinstance(identifier, Identifier):
                    ctes.add((identifier.get_real_name() or "").casefold())
        if statement.get_type() not in {"SELECT", "UPDATE", "INSERT", "DELETE", "MERGE"}:
            warnings.append("Sentencia no analizada completamente (DDL, EXEC o SQL dinamico).")
        walk(statement)
    return names, list(dict.fromkeys(warnings))


def analyze_query(cursor, sql):
    names, warnings = referenced_tables(sql)
    lines = [
        "ANALISIS DE CATALOGO (no ejecuta la sentencia ni hace COUNT sobre datos).",
        "Filas aproximadas del objeto completo; NO son el total filtrado ni de los JOIN.",
        "Las estimaciones pueden estar desactualizadas; objetos invisibles requieren permisos.",
    ]
    if not names:
        lines.append("No se identificaron tablas estaticas.")
    for name in names:
        cursor.execute("""
            SELECT o.object_id, s.name, o.name, o.type_desc,
                   (SELECT SUM(p.rows) FROM sys.partitions p
                    WHERE p.object_id=o.object_id AND p.index_id IN (0,1)),
                   (SELECT SUM(1) FROM sys.columns c WHERE c.object_id=o.object_id),
                   (SELECT SUM(1) FROM sys.indexes i
                    WHERE i.object_id=o.object_id AND i.index_id>0 AND i.is_hypothetical=0),
                   (SELECT MAX(STATS_DATE(st.object_id, st.stats_id)) FROM sys.stats st
                    WHERE st.object_id=o.object_id),
                   (SELECT SUM(au.total_pages) / 128.0 FROM sys.partitions p
                    JOIN sys.allocation_units au ON
                         (au.type IN (1,3) AND au.container_id=p.hobt_id) OR
                         (au.type=2 AND au.container_id=p.partition_id)
                    WHERE p.object_id=o.object_id)
            FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id
            WHERE o.object_id=OBJECT_ID(?)
        """, name)
        row = cursor.fetchone()
        if row is None:
            lines.append(f"\n{name}: no encontrado/no visible en esta base de datos.")
            continue
        object_id, schema, table, kind, rows, fields, indexes, updated, space_mb = row
        lines.append(f"\n{schema}.{table} | {kind} | filas aprox.: {rows if rows is not None else 'no disponible'}"
                     f" | campos: {fields or 0} | indices: {indexes or 0}"
                     f" | espacio reservado (datos e indices) MiB: {space_mb if space_mb is not None else 'no disponible'}"
                     f" | ultima actualizacion de alguna estadistica: {updated or 'no disponible'}")
        cursor.execute("""
            SELECT TOP (201) c.name, t.name, c.max_length, c.is_nullable
            FROM sys.columns c JOIN sys.types t ON t.user_type_id=c.user_type_id
            WHERE c.object_id=? ORDER BY c.column_id
        """, object_id)
        columns = cursor.fetchmany(201)
        lines.append("Campos (longitud en bytes): " + ", ".join(
            f"{col[0]} {col[1]}({col[2]}) {'NULL' if col[3] else 'NOT NULL'}"
            for col in columns[:200]))
        if len(columns) > 200:
            lines.append("Listado de campos recortado a 200.")
        if kind != "USER_TABLE":
            lines.append("Vista/sinonimo: no se expanden sus dependencias; filas pueden no estar disponibles.")
    lines.extend(f"ADVERTENCIA: {warning}" for warning in warnings)
    lines.append("No estima duracion/plan, bloqueos ni cardinalidad final. Analisis estatico, no exhaustivo.")
    return {"analysis": "\n".join(lines)}
