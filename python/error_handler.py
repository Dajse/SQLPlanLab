"""
Error Handler - Manejo centralizado de errores
"""
import logging
from typing import Dict, Any, Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class CloudSqlOpsException(Exception):
    """Excepción base para SQLPlanLab"""
    
    def __init__(self, code: str, message: str, line: int = None, suggestion: str = None):
        self.code = code
        self.message = message
        self.line = line
        self.suggestion = suggestion
        super().__init__(message)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "line": self.line,
            "suggestion": self.suggestion
        }


class ErrorHandler:
    """Maneja y formatea errores"""
    
    ERROR_MAP = {
        "CONNECTION_FAILED": "No se pudo conectar al servidor",
        "DATABASE_NOT_FOUND": "Base de datos no encontrada",
        "QUERY_TIMEOUT": "La query excedió el tiempo límite",
        "INVALID_SYNTAX": "Error en la sintaxis SQL",
        "PERMISSION_DENIED": "Permiso denegado",
        "PRODUCTION_CONFIRMATION": "Confirmación requerida para operación en Producción",
        "DANGEROUS_OPERATION": "Operación peligrosa detectada",
        "ROW_LIMIT_EXCEEDED": "Límite de filas excedido",
        "NETWORK_ERROR": "Error de conexión de red",
        "AUTHENTICATION_ERROR": "Error de autenticación"
    }
    
    SUGGESTIONS = {
        "CONNECTION_FAILED": "Verifica la conexión de red y los parámetros del servidor",
        "DATABASE_NOT_FOUND": "Verifica el nombre de la base de datos",
        "QUERY_TIMEOUT": "Intenta reducir el alcance de la query o aumentar el timeout",
        "INVALID_SYNTAX": "Revisa la sintaxis SQL de tu query",
        "PERMISSION_DENIED": "Solicita permisos de acceso al administrador",
        "DANGEROUS_OPERATION": "Verifica que realmente quieras ejecutar esta operación",
        "ROW_LIMIT_EXCEEDED": "Usa LIMIT o WHERE para reducir el número de filas",
    }
    
    @staticmethod
    def handle_connection_error(error: Exception) -> CloudSqlOpsException:
        """Procesar error de conexión"""
        error_str = str(error).lower()
        
        if "timeout" in error_str:
            return CloudSqlOpsException(
                "QUERY_TIMEOUT",
                "Tiempo de conexión agotado",
                suggestion=ErrorHandler.SUGGESTIONS["QUERY_TIMEOUT"]
            )
        elif "authentication" in error_str or "login" in error_str:
            return CloudSqlOpsException(
                "AUTHENTICATION_ERROR",
                "Error de autenticación",
                suggestion=ErrorHandler.SUGGESTIONS["AUTHENTICATION_ERROR"]
            )
        else:
            return CloudSqlOpsException(
                "CONNECTION_FAILED",
                str(error),
                suggestion=ErrorHandler.SUGGESTIONS["CONNECTION_FAILED"]
            )
    
    @staticmethod
    def handle_query_error(error: Exception, query: str = None) -> CloudSqlOpsException:
        """Procesar error de query"""
        error_str = str(error).lower()
        
        if "syntax" in error_str:
            return CloudSqlOpsException(
                "INVALID_SYNTAX",
                "Error en la sintaxis SQL",
                suggestion=ErrorHandler.SUGGESTIONS["INVALID_SYNTAX"]
            )
        elif "permission" in error_str:
            return CloudSqlOpsException(
                "PERMISSION_DENIED",
                "Permiso denegado para esta operación",
                suggestion=ErrorHandler.SUGGESTIONS["PERMISSION_DENIED"]
            )
        else:
            return CloudSqlOpsException(
                "QUERY_FAILED",
                str(error)
            )
    
    @staticmethod
    def format_error(exc: CloudSqlOpsException) -> Dict[str, Any]:
        """Formatear error para mostrar"""
        return {
            "error": {
                "code": exc.code,
                "message": exc.message,
                "line": exc.line,
                "suggestion": exc.suggestion or ErrorHandler.SUGGESTIONS.get(exc.code)
            }
        }


def handle_error(error: Exception, error_type: str = "general") -> Dict[str, Any]:
    """Interfaz para Swift"""
    if error_type == "connection":
        exc = ErrorHandler.handle_connection_error(error)
    elif error_type == "query":
        exc = ErrorHandler.handle_query_error(error)
    else:
        exc = CloudSqlOpsException("GENERAL_ERROR", str(error))
    
    return ErrorHandler.format_error(exc)


if __name__ == "__main__":
    # Test
    try:
        raise Exception("Connection timeout")
    except Exception as e:
        result = handle_error(e, "connection")
        print(f"Error formatted: {result}")
