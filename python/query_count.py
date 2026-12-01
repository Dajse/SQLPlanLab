"""Conservative count-query preparation; never rerun a batch to obtain a total."""
import re

import sqlparse
from sqlparse import tokens as T
from query_validator import QueryValidator


def select_statement(sql: str):
    if QueryValidator._find_syntax_issue(sql):
        raise ValueError("La consulta contiene delimitadores sin cerrar.")
    statements = sqlparse.parse(sql)
    if len(statements) != 1 or statements[0].get_type() != "SELECT":
        raise ValueError("El conteo requiere un SELECT independiente, no un batch ni un procedimiento.")
    statement = statements[0]
    for token in statement.flatten():
        if token.ttype in T.Keyword and token.normalized in {
            "INSERT", "UPDATE", "DELETE", "MERGE", "INTO", "EXEC", "EXECUTE",
            "CREATE", "DROP", "ALTER", "TRUNCATE", "SET", "DECLARE", "USE",
        }:
            raise ValueError("No se permiten operaciones de escritura en el conteo.")
        if token.ttype in T.Name and token.value.startswith("@"):
            raise ValueError("El conteo no puede depender de variables de otro batch.")
    return statement


def suggest_count_query(sql: str) -> str:
    statement = select_statement(sql)
    tokens = [token for token in statement.tokens if not token.is_whitespace
              and token.ttype not in T.Comment]
    if not tokens or tokens[0].normalized != "SELECT":
        raise ValueError("Para CTE u otras consultas complejas, proporciona un COUNT_BIG independiente.")
    forbidden = {"DISTINCT", "TOP", "GROUP BY", "HAVING", "UNION", "UNION ALL",
                 "EXCEPT", "INTERSECT", "OFFSET", "FETCH", "FOR", "OPTION"}
    if any(token.normalized in forbidden or
           (token.ttype in T.Name and token.normalized == "TOP")
           for token in statement.flatten()):
        raise ValueError("Para TOP, DISTINCT, agrupaciones o paginacion, proporciona un COUNT_BIG independiente.")
    from_index = next((index for index, token in enumerate(statement.tokens)
                       if token.ttype in T.Keyword and token.normalized == "FROM"), None)
    if from_index is None:
        raise ValueError("Proporciona un COUNT_BIG con FROM y los mismos filtros del resultado.")
    projection = "".join(str(token) for token in statement.tokens[1:from_index]).strip()
    identifier = r"(?:\[[^\]]+\]|[A-Za-z_][\w$]*)(?:\.(?:\[[^\]]+\]|[A-Za-z_][\w$]*))*"
    if not re.fullmatch(rf"(?:\*|{identifier}(?:\s+AS\s+{identifier})?)(?:\s*,\s*{identifier}(?:\s+AS\s+{identifier})?)*",
                        projection, flags=re.IGNORECASE):
        raise ValueError("La proyeccion no es simple; proporciona una consulta COUNT_BIG equivalente.")
    tail = []
    for token in statement.tokens[from_index:]:
        if token.ttype in T.Keyword and token.normalized == "ORDER BY":
            break
        tail.append(str(token))
    return "SELECT COUNT_BIG(*) AS total\n" + "".join(tail).strip().rstrip(";")


def validate_count_query(sql: str) -> str:
    statement = select_statement(sql)
    significant = [token for token in statement.tokens if not token.is_whitespace
                   and token.ttype not in T.Comment]
    if not significant or significant[0].normalized != "SELECT":
        raise ValueError("Usa SELECT COUNT_BIG(*) FROM ... como consulta independiente.")
    from_index = next((index for index, token in enumerate(significant)
                       if token.ttype in T.Keyword and token.normalized == "FROM"), None)
    if from_index is None:
        raise ValueError("El conteo debe incluir FROM.")
    projection = "".join(str(token) for token in significant[1:from_index])
    if not re.fullmatch(r"COUNT_BIG\s*\(\s*\*\s*\)(?:\s+AS\s+(?:\[[^\]]+\]|\w+))?",
                        projection, re.IGNORECASE):
        raise ValueError("Usa una sola columna: SELECT COUNT_BIG(*) AS total FROM ...")
    if any(token.ttype in T.Keyword and token.normalized in {
        "GROUP BY", "HAVING", "UNION", "UNION ALL", "EXCEPT", "INTERSECT", "OFFSET",
    } for token in statement.tokens):
        raise ValueError("El conteo debe devolver un unico total, sin GROUP BY ni UNION.")
    return sql.strip()
