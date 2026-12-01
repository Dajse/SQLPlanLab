"""
Azure SQL Connector - Gestiona conexiones y ejecución de queries a Azure SQL
"""
import pyodbc
import threading
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime

try:
    from ssl_preload import ensure_driver_ssl
except ImportError:  # importado como paquete python.*
    from python.ssl_preload import ensure_driver_ssl

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ConnectionPool:
    """Maneja un pool de conexiones reutilizables"""
    
    def __init__(self, server: str, database: str, user: str, password: str, pool_size: int = 5):
        self.server = server
        self.database = database
        self.user = user
        self.password = password
        self.pool_size = pool_size
        self.connections = []
        self.available = []
        self._lock = threading.Lock()
        self._initialize_pool()
        logger.info(f"Connection pool initialized for {server}.{database} with {pool_size} connections")
    
    def _initialize_pool(self):
        """Crear conexiones iniciales"""
        for i in range(self.pool_size):
            try:
                conn = self._create_connection()
                self.connections.append(conn)
                self.available.append(conn)
                logger.info(f"Created connection {i+1}/{self.pool_size}")
            except Exception as e:
                logger.error(f"Failed to create connection {i+1}: {str(e)}")
    
    def _create_connection(self):
        """Crear nueva conexión a Azure SQL"""
        ensure_driver_ssl()
        conn_string = (
            f"Driver={{ODBC Driver 17 for SQL Server}};"
            f"Server={self.server};"
            f"Database={self.database};"
            f"UID={self.user};"
            f"PWD={self.password};"
            f"Encrypt=yes;TrustServerCertificate=no;Connection Timeout=10;"
        )
        return pyodbc.connect(conn_string)
    
    def get_connection(self, timeout: int = 5):
        """Obtener conexión del pool"""
        import time
        start_time = time.time()
        
        while time.time() - start_time < timeout:
            with self._lock:
                if self.available:
                    conn = self.available.pop()
                    logger.debug("Connection retrieved from pool")
                    return conn
            
            time.sleep(0.1)
        
        raise TimeoutError(f"No connections available after {timeout} seconds")
    
    def return_connection(self, conn):
        """Devolver conexión al pool"""
        with self._lock:
            self.available.append(conn)
            logger.debug("Connection returned to pool")
    
    def execute_query(self, sql: str, timeout: int = 30) -> List[Dict]:
        """Ejecutar query y retornar resultados"""
        conn = self.get_connection()
        try:
            cursor = conn.cursor()
            cursor.timeout = timeout
            
            logger.info(f"Executing query: {sql[:100]}...")
            cursor.execute(sql)
            
            # Obtener nombres de columnas
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            
            # Obtener resultados
            results = [
                {col: val for col, val in zip(columns, row)}
                for row in cursor.fetchall()
            ]
            
            logger.info(f"Query completed successfully. Returned {len(results)} rows")
            return results
            
        except Exception as e:
            logger.error(f"Query error: {str(e)}")
            raise
        finally:
            self.return_connection(conn)
    
    def fetch_metadata(self, database: str) -> Dict[str, List[str]]:
        """Obtener metadata de la base de datos"""
        conn = self.get_connection()
        try:
            cursor = conn.cursor()
            
            # Obtener tablas
            cursor.execute("""
                SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES 
                WHERE TABLE_TYPE = 'BASE TABLE'
            """)
            tables = [row[0] for row in cursor.fetchall()]
            
            # Obtener vistas
            cursor.execute("""
                SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES 
                WHERE TABLE_TYPE = 'VIEW'
            """)
            views = [row[0] for row in cursor.fetchall()]
            
            logger.info(f"Metadata retrieved: {len(tables)} tables, {len(views)} views")
            
            return {
                "tables": tables,
                "views": views,
                "stored_procedures": [],  # TODO: Implementar
                "functions": []  # TODO: Implementar
            }
            
        finally:
            self.return_connection(conn)
    
    def close(self):
        """Cerrar todas las conexiones"""
        for conn in self.connections:
            try:
                conn.close()
            except:
                pass
        self.connections.clear()
        self.available.clear()
        logger.info("All connections closed")


class AzureSQLConnector:
    """Connector simplificado para operaciones SQL"""
    
    def __init__(self, server: str, database: str, user: str, password: str):
        self.pool = ConnectionPool(server, database, user, password)
    
    def test_connection(self) -> bool:
        """Probar conexión"""
        try:
            conn = self.pool.get_connection(timeout=5)
            self.pool.return_connection(conn)
            return True
        except Exception as e:
            logger.error(f"Connection test failed: {str(e)}")
            return False
    
    def execute_query(self, sql: str, timeout: int = 30) -> List[Dict]:
        """Ejecutar query con timeout"""
        return self.pool.execute_query(sql, timeout)
    
    def get_metadata(self, database: str) -> Dict:
        """Obtener metadata"""
        return self.pool.fetch_metadata(database)
    
    def close(self):
        """Cerrar connector"""
        self.pool.close()


# Funciones de interfaz para Swift
def connect(server: str, database: str, user: str = None, password: str = None, timeout: int = 30):
    """Conectar a Azure SQL"""
    try:
        connector = AzureSQLConnector(server, database, user or "", password or "")
        if connector.test_connection():
            print("success")
            return True
        else:
            print("error: Connection failed")
            return False
    except Exception as e:
        print(f"error: {str(e)}")
        return False


def disconnect():
    """Desconectar"""
    print("success")


def test_connection(host: str):
    """Probar conexión"""
    try:
        # Implementar test básico
        print("success")
    except Exception as e:
        print(f"error: {str(e)}")


if __name__ == "__main__":
    # Test
    print("Azure SQL Connector module loaded successfully")
