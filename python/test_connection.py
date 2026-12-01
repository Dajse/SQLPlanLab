#!/usr/bin/env python3
"""
SQLPlanLab — src/python/test_connection.py
Prueba de conexión a Azure SQL con soporte para SQL Auth (user/pwd) y MFA.
"""

import argparse
import json
import struct
import sys
import traceback

import pyodbc
from azure.identity import AzureCliCredential
from azure.core.exceptions import AzureError


def build_connection_string_mfa(server: str, database: str, token: str) -> tuple[str, dict]:
    """Construye connection string con token MFA."""
    token_bytes = token.encode("utf-16-le")
    token_struct = struct.pack("=i", len(token_bytes)) + token_bytes
    conn_str = (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server=tcp:{server},1433;"
        f"Database={database};"
        "Encrypt=yes;TrustServerCertificate=no;"
        "Connection Timeout=30;"
    )
    attrs = {1256: token_struct}
    return conn_str, attrs


def build_connection_string_sql(server: str, database: str, username: str, password: str) -> tuple[str, dict]:
    """Construye connection string con usuario/contraseña."""
    conn_str = (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server=tcp:{server},1433;"
        f"Database={database};"
        f"UID={username};"
        f"PWD={password};"
        "Encrypt=yes;TrustServerCertificate=no;"
        "Connection Timeout=30;"
    )
    return conn_str, {}


def test_connection_mfa(server: str, database: str) -> dict:
    """Prueba conexión con MFA (Azure CLI credential)."""
    try:
        credential = AzureCliCredential()
        token = credential.get_token("https://database.windows.net/.default").token
        conn_str, attrs = build_connection_string_mfa(server, database, token)
        
        conn = pyodbc.connect(conn_str, attrs_before=attrs)
        cursor = conn.cursor()
        cursor.execute("SELECT @@VERSION")
        row = cursor.fetchone()
        version = row[0] if row else "Desconocida"
        conn.close()
        
        return {
            "success": True,
            "message": f"Conexión exitosa (MFA) a {server}/{database}",
            "version": version,
            "error_detail": "",
        }
    except AzureError as e:
        return {
            "success": False,
            "message": "Error de autenticación MFA",
            "error_detail": f"AzureError: {str(e)}\n\nAsegúrate de tener Azure CLI configurado y sesión activa.",
            "version": "",
        }
    except Exception as e:
        tb = traceback.format_exc()
        return {
            "success": False,
            "message": "Error en conexión MFA",
            "error_detail": f"{str(e)}\n\n{tb}",
            "version": "",
        }


def test_connection_sql(server: str, database: str, username: str, password: str) -> dict:
    """Prueba conexión con usuario/contraseña."""
    try:
        conn_str, attrs = build_connection_string_sql(server, database, username, password)
        conn = pyodbc.connect(conn_str)
        cursor = conn.cursor()
        cursor.execute("SELECT @@VERSION")
        row = cursor.fetchone()
        version = row[0] if row else "Desconocida"
        conn.close()
        
        return {
            "success": True,
            "message": f"Conexión exitosa (SQL Auth) a {server}/{database}",
            "version": version,
            "error_detail": "",
        }
    except pyodbc.DatabaseError as e:
        error_msg = str(e)
        if "Login failed" in error_msg or "18456" in error_msg:
            detail = "Credenciales inválidas: usuario/contraseña incorrectos"
        elif "Cannot open database" in error_msg:
            detail = f"Base de datos no existe o no hay permiso de acceso: {database}"
        elif "Connection timeout" in error_msg or "timeout" in error_msg.lower():
            detail = f"Timeout de conexión. Verifica que el servidor sea accesible: {server}"
        else:
            detail = error_msg
        
        return {
            "success": False,
            "message": "Error en conexión SQL Auth",
            "error_detail": detail,
            "version": "",
        }
    except Exception as e:
        tb = traceback.format_exc()
        return {
            "success": False,
            "message": "Error en conexión SQL Auth",
            "error_detail": f"{str(e)}\n\n{tb}",
            "version": "",
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Prueba de conexión a Azure SQL.")
    parser.add_argument("--server", required=True, help="Nombre del servidor (FQDN)")
    parser.add_argument("--database", required=True, help="Base de datos")
    parser.add_argument("--type", required=True, choices=["sql", "mfa"], help="Tipo de autenticación")
    parser.add_argument("--username", help="Usuario (requerido para tipo=sql)")
    parser.add_argument("--password", help="Contraseña (requerido para tipo=sql)")
    args = parser.parse_args()

    if args.type == "sql":
        if not args.username or not args.password:
            result = {
                "success": False,
                "message": "Parámetros incompletos",
                "error_detail": "Para SQL Auth se requieren --username y --password",
                "version": "",
            }
        else:
            result = test_connection_sql(args.server, args.database, args.username, args.password)
    elif args.type == "mfa":
        result = test_connection_mfa(args.server, args.database)
    else:
        result = {
            "success": False,
            "message": "Tipo de autenticación no soportado",
            "error_detail": f"Tipo: {args.type}",
            "version": "",
        }

    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
