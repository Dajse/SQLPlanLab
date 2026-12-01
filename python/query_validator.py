"""
Query Validator - Valida sintaxis SQL y detecta operaciones peligrosas
"""
import sqlparse
import re
from typing import Dict, List, Any
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class QueryValidator:
    """Valida queries SQL"""
    
    DANGEROUS_KEYWORDS = [
        ("DROP DATABASE", "Eliminar base de datos"),
        ("DROP TABLE", "Eliminar tabla"),
        ("TRUNCATE", "Limpiar tabla"),
        ("DELETE", "Borrar registros"),
        ("UPDATE", "Actualizar registros"),
    ]
    
    @staticmethod
    def validate_syntax(sql: str) -> Dict[str, Any]:
        """Realizar comprobaciones estáticas; no sustituye al parser de SQL Server."""
        try:
            if not sql.strip():
                return {"valid": False, "error": "Query vacía"}

            syntax_issue = QueryValidator._find_syntax_issue(sql)
            if syntax_issue:
                return {"valid": False, "error": syntax_issue}

            parsed = sqlparse.parse(sql)
            if not parsed:
                return {"valid": False, "error": "Query vacía o inválida"}

            query_type = QueryValidator._detect_query_type(
                QueryValidator._strip_comments_and_literals(sql)
            )
            warnings = QueryValidator.detect_dangerous_operations(sql)

            return {
                "valid": True,
                "type": query_type,
                "warnings": warnings,
                "statement_count": len(parsed),
                "scope": "Comprobación estática de estructura; no valida objetos ni gramática del servidor"
            }
        except Exception as e:
            logger.error(f"Validation error: {str(e)}")
            return {"valid": False, "error": str(e)}

    @staticmethod
    def _find_syntax_issue(sql: str) -> str:
        """Detectar delimitadores desbalanceados y literales/comentarios sin cerrar."""
        stack = []
        index = 0
        block_comment_depth = 0
        quote = None

        while index < len(sql):
            if block_comment_depth:
                if sql.startswith("/*", index):
                    block_comment_depth += 1
                    index += 2
                elif sql.startswith("*/", index):
                    block_comment_depth -= 1
                    index += 2
                else:
                    index += 1
                continue

            if quote:
                if quote == "]" and sql.startswith("]]", index):
                    index += 2
                elif sql[index] == quote:
                    if quote in ("'", '"') and index + 1 < len(sql) and sql[index + 1] == quote:
                        index += 2
                    else:
                        quote = None
                        index += 1
                else:
                    index += 1
                continue

            if sql.startswith("--", index):
                newline = sql.find("\n", index + 2)
                index = len(sql) if newline == -1 else newline + 1
            elif sql.startswith("/*", index):
                block_comment_depth = 1
                index += 2
            elif sql[index] in ("'", '"'):
                quote = sql[index]
                index += 1
            elif sql[index] == "[":
                quote = "]"
                index += 1
            elif sql[index] == "(":
                stack.append(index)
                index += 1
            elif sql[index] == ")":
                if not stack:
                    return "Paréntesis de cierre sin apertura"
                stack.pop()
                index += 1
            else:
                index += 1

        if block_comment_depth:
            return "Comentario de bloque sin cerrar"
        if quote:
            return "Identificador entre corchetes sin cerrar" if quote == "]" else "Literal sin cerrar"
        if stack:
            return "Paréntesis de apertura sin cierre"
        return ""

    @staticmethod
    def _strip_comments_and_literals(sql: str) -> str:
        """Ocultar comentarios/literales para que no se interpreten como SQL ejecutable."""
        pattern = r"/\*[\s\S]*?\*/|--[^\r\n]*|'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|\[(?:\]\]|[^\]])*\]"
        return re.sub(pattern, lambda match: re.sub(r"[^\r\n]", " ", match.group()), sql)
    
    @staticmethod
    def _detect_query_type(sql: str) -> str:
        """Detectar tipo de query"""
        sql_upper = sql.strip().upper()
        
        if sql_upper.startswith("SELECT"):
            return "SELECT"
        elif sql_upper.startswith("INSERT"):
            return "INSERT"
        elif sql_upper.startswith("UPDATE"):
            return "UPDATE"
        elif sql_upper.startswith("DELETE"):
            return "DELETE"
        elif sql_upper.startswith("CREATE"):
            return "CREATE"
        elif sql_upper.startswith("DROP"):
            return "DROP"
        else:
            return "OTHER"
    
    @staticmethod
    def detect_dangerous_operations(sql: str) -> List[str]:
        """Detectar operaciones peligrosas"""
        warnings = []
        executable_sql = QueryValidator._strip_comments_and_literals(sql).upper()
        statements = sqlparse.split(executable_sql)

        for statement in statements:
            if re.search(r"\bDROP\s+DATABASE\b", statement):
                warnings.append("⚠️ CRÍTICO: Intenta eliminar una base de datos")
            if re.search(r"\bDROP\s+TABLE\b", statement):
                warnings.append("⚠️ CRÍTICO: Intenta eliminar una tabla")
            if re.search(r"\bTRUNCATE(?:\s+TABLE)?\b", statement):
                warnings.append("⚠️ CRÍTICO: TRUNCATE eliminará todos los datos")
            if re.search(r"\bDELETE\b", statement) and not re.search(r"\bWHERE\b", statement):
                warnings.append("⚠️ CRÍTICO: DELETE sin WHERE afectará TODAS las filas")
            if re.search(r"\bUPDATE\b", statement) and not re.search(r"\bWHERE\b", statement):
                warnings.append("⚠️ CRÍTICO: UPDATE sin WHERE afectará TODAS las filas")

        return warnings
    
    @staticmethod
    def get_affected_rows_estimate(sql: str) -> int:
        """Estimar filas afectadas (requiere ejecución)"""
        # Esto se implementaría con lógica más compleja
        return -1  # -1 = desconocido
    
    @staticmethod
    def format_sql(sql: str) -> str:
        """Formatear SQL para mejor legibilidad"""
        if not sql.strip():
            return sql
        return sqlparse.format(
            sql,
            reindent=True,
            keyword_case='upper'
        )


def validate_syntax(sql: str) -> Dict[str, Any]:
    """Interfaz para Swift"""
    return QueryValidator.validate_syntax(sql)


def detect_dangerous_operations(sql: str) -> List[str]:
    """Interfaz para Swift"""
    return QueryValidator.detect_dangerous_operations(sql)


def format_sql(sql: str) -> str:
    """Interfaz para Swift"""
    return QueryValidator.format_sql(sql)


if __name__ == "__main__":
    # Test
    test_sql = "SELECT * FROM users"
    result = validate_syntax(test_sql)
    print(f"Validation result: {result}")
