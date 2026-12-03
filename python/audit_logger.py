"""
Audit Logger - Registra todas las operaciones para auditoría
"""
import sqlite3
import os
import sys
from datetime import datetime
from typing import List, Dict, Any, Optional
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from app_paths import audit_db as _default_audit_db
    from app_paths import audit_export_file as _default_export_file
except ImportError:
    def _default_audit_db(data_dir=None):
        return os.path.expanduser(
            os.path.join("~", ".config", "sqlplanlab", "audit.db"))
    def _default_export_file(name, data_dir=None):
        return os.path.expanduser(
            os.path.join("~", ".config", "sqlplanlab", name))

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class AuditLogger:
    """Registra auditoría en SQLite"""
    
    def __init__(self, db_path: str = None):
        self.db_path = (os.path.expanduser(db_path)
                        if db_path else _default_audit_db())
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._initialize_db()
        logger.info(f"Audit logger initialized at {self.db_path}")
    
    def _initialize_db(self):
        """Crear tabla de auditoría si no existe"""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    user TEXT NOT NULL,
                    server TEXT NOT NULL,
                    database TEXT NOT NULL,
                    query TEXT,
                    status TEXT NOT NULL,
                    duration REAL,
                    affected_rows INTEGER,
                    error_message TEXT,
                    environment TEXT
                )
            """)
            
            # Crear índices para mejor performance
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_timestamp ON audit_log(timestamp)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_user ON audit_log(user)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_server ON audit_log(server)
            """)
            
            conn.commit()
    
    def log_query_execution(self, user: str, server: str, database: str,
                           query: str, status: str, duration: float,
                           affected_rows: int = 0, error_msg: str = None,
                           environment: str = "Dev"):
        """Registrar ejecución de query"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    INSERT INTO audit_log 
                    (timestamp, user, server, database, query, status, duration, 
                     affected_rows, error_message, environment)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    datetime.now().isoformat(),
                    user, server, database,
                    query[:1000],  # Limitar a 1000 caracteres
                    status,
                    duration,
                    affected_rows,
                    error_msg[:500] if error_msg else None,
                    environment
                ))
                conn.commit()
            
            logger.info(f"Query execution logged: {user} on {server}.{database} - {status}")
        except Exception as e:
            logger.error(f"Error logging query: {str(e)}")
    
    def log_configuration_change(self, user: str, change_details: str):
        """Registrar cambio de configuración"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    INSERT INTO audit_log 
                    (timestamp, user, server, database, query, status, environment)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    datetime.now().isoformat(),
                    user,
                    "SYSTEM",
                    "CONFIGURATION",
                    change_details,
                    "CONFIG_CHANGE",
                    "ADMIN"
                ))
                conn.commit()
            
            logger.info(f"Configuration change logged by {user}")
        except Exception as e:
            logger.error(f"Error logging config change: {str(e)}")
    
    def get_audit_log(self, user: str = None, server: str = None,
                      limit: int = 100) -> List[Dict[str, Any]]:
        """Obtener registro de auditoría"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                
                query = "SELECT * FROM audit_log WHERE 1=1"
                params = []
                
                if user:
                    query += " AND user = ?"
                    params.append(user)
                
                if server:
                    query += " AND server = ?"
                    params.append(server)
                
                query += " ORDER BY timestamp DESC LIMIT ?"
                params.append(limit)
                
                cursor = conn.execute(query, params)
                return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error(f"Error retrieving audit log: {str(e)}")
            return []
    
    def export_audit_log(self, format: str = "csv", filepath: str = None) -> bool:
        """Exportar registro de auditoría"""
        try:
            logs = self.get_audit_log(limit=10000)
            
            if format == "csv":
                import csv
                if not filepath:
                    filepath = _default_export_file("audit_export.csv")
                
                with open(filepath, 'w', newline='') as f:
                    if logs:
                        writer = csv.DictWriter(f, fieldnames=logs[0].keys())
                        writer.writeheader()
                        writer.writerows(logs)
                
                logger.info(f"Audit log exported to {filepath}")
                return True
            elif format == "json":
                import json
                if not filepath:
                    filepath = _default_export_file("audit_export.json")
                
                with open(filepath, 'w') as f:
                    json.dump(logs, f, indent=2)
                
                logger.info(f"Audit log exported to {filepath}")
                return True
            
            return False
        except Exception as e:
            logger.error(f"Error exporting audit log: {str(e)}")
            return False
    
    def get_statistics(self) -> Dict[str, Any]:
        """Obtener estadísticas de auditoría"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute("SELECT COUNT(*) FROM audit_log")
                total = cursor.fetchone()[0]
                
                cursor = conn.execute("SELECT COUNT(*) FROM audit_log WHERE status = 'SUCCESS'")
                successful = cursor.fetchone()[0]
                
                cursor = conn.execute("SELECT COUNT(*) FROM audit_log WHERE status = 'ERROR'")
                errors = cursor.fetchone()[0]
                
                cursor = conn.execute("SELECT AVG(duration) FROM audit_log WHERE status = 'SUCCESS'")
                avg_duration = cursor.fetchone()[0] or 0
                
                return {
                    "total_queries": total,
                    "successful_queries": successful,
                    "failed_queries": errors,
                    "average_duration": avg_duration,
                    "success_rate": (successful / total * 100) if total > 0 else 0
                }
        except Exception as e:
            logger.error(f"Error getting statistics: {str(e)}")
            return {}


# Instancia global
_audit_logger = AuditLogger()


def log_query_execution(user: str, server: str, database: str, query: str,
                        status: str, duration: float, affected_rows: int = 0,
                        error_msg: str = None, environment: str = "Dev"):
    """Interfaz para Swift"""
    _audit_logger.log_query_execution(user, server, database, query, status,
                                     duration, affected_rows, error_msg, environment)


def get_audit_log(user: str = None, server: str = None, limit: int = 100):
    """Interfaz para Swift"""
    return _audit_logger.get_audit_log(user, server, limit)


if __name__ == "__main__":
    # Test
    logger = AuditLogger()
    logger.log_query_execution(
        "testuser", "server1", "db1",
        "SELECT * FROM users", "SUCCESS", 0.245, 125
    )
    logs = logger.get_audit_log(limit=10)
    print(f"Audit logs: {logs}")
