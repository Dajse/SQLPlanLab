#!/usr/bin/env python3
"""
SQLPlanLab — src/python/sql_executor.py
Ejecutor SQL standalone para Azure SQL Server.

Basado en PlanExecutor2/src/GenertateCSVv1_PRD.py
Adaptado como script CLI puro (sin dependencia de Plan.yml/YAML).

Uso:
    python3 sql_executor.py \
        --server  "srv.database.windows.net" \
        --database "MyDB" \
        --sql_file "Querys/mi_query.sql" \
        --tipo_query_select "auto" \
        --result_dir "Results/001_20260427_201523_mi_query" \
        [--split_semicolon] \
        [--extension csv] \
        [--test-only]

Códigos de salida:
    0 = éxito total
    1 = éxito parcial (algunos queries fallaron)
    2 = error total
"""

import argparse
import csv
import logging
import os
import re
import struct
import sys
import time
import traceback
from datetime import datetime

import pyodbc
from azure.identity import AzureCliCredential

try:
    import chardet
    HAS_CHARDET = True
except ImportError:
    HAS_CHARDET = False

try:
    from colorama import init as colorama_init, Fore, Style
    colorama_init(autoreset=True)
    HAS_COLORAMA = True
except ImportError:
    HAS_COLORAMA = False
    class Fore:
        RED = GREEN = YELLOW = CYAN = BLUE = MAGENTA = WHITE = ''
    class Style:
        RESET_ALL = BRIGHT = ''

# ── Constantes ────────────────────────────────────────────────────────────────
DATE_FORMAT = '%Y%m%d_%H%M%S'
DEBUG_MODE = False


# =============================================================================
# ENCODING
# =============================================================================

def detect_file_encoding(filepath: str) -> str:
    with open(filepath, 'rb') as f:
        raw = f.read()
    if filepath.lower().endswith('.sql'):
        try:
            raw.decode('utf-8')
            return 'utf-8'
        except UnicodeDecodeError:
            pass
    if HAS_CHARDET:
        result = chardet.detect(raw)
        enc = result.get('encoding') or 'utf-8'
        conf = result.get('confidence', 0)
        if conf < 0.8 or enc.lower() in ['iso-8859-1', 'windows-1252']:
            for e in ['utf-8', 'utf-8-sig', 'iso-8859-1', 'windows-1252', 'cp1252']:
                try:
                    raw.decode(e)
                    return e
                except UnicodeDecodeError:
                    continue
        return enc
    for e in ['utf-8', 'utf-8-sig', 'latin-1']:
        try:
            raw.decode(e)
            return e
        except UnicodeDecodeError:
            continue
    return 'utf-8'


def read_file_with_encoding(filepath: str) -> str:
    enc = detect_file_encoding(filepath)
    with open(filepath, 'r', encoding=enc, errors='replace') as f:
        return f.read()


# =============================================================================
# UTILIDADES DE ARCHIVO
# =============================================================================

def generate_unique_filename(result_dir: str, base_name: str, extension: str) -> tuple:
    ts = datetime.now().strftime(DATE_FORMAT)
    filename = f"{base_name}-{ts}.{extension}"
    full_path = os.path.join(result_dir, filename)
    if not os.path.exists(full_path):
        return filename, full_path
    counter = 1
    while True:
        fn = f"{base_name}-{ts}-{counter:02d}.{extension}"
        fp = os.path.join(result_dir, fn)
        if not os.path.exists(fp):
            return fn, fp
        counter += 1
        if counter > 99:
            ts_micro = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            fn = f"{base_name}-{ts_micro}.{extension}"
            return fn, os.path.join(result_dir, fn)


def create_result_directory(result_dir: str):
    os.makedirs(result_dir, exist_ok=True)


def format_db_value(value) -> str:
    if value is None:
        return ''
    return str(value)


def write_csv_rows(fpath: str, cols: list, rows: list):
    with open(fpath, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(cols)
        for row in rows:
            writer.writerow([format_db_value(value) for value in row])


def write_sql_rows(fpath: str, rows: list):
    with open(fpath, 'w', encoding='utf-8') as f:
        for row in rows:
            vals = ['NULL' if value is None else format_db_value(value) for value in row]
            f.write('\t'.join(vals) + '\n')


def setup_logging(sql_file: str, result_dir: str):
    log_name = os.path.join(result_dir, os.path.splitext(os.path.basename(sql_file))[0] + '.log')
    logger = logging.getLogger()
    for h in logger.handlers[:]:
        logger.removeHandler(h)
    fh = logging.FileHandler(log_name, encoding='utf-8')
    fh.setLevel(logging.INFO)
    fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    logger.addHandler(fh)
    logger.setLevel(logging.INFO)
    logging.info(f"Archivo SQL: {sql_file}")


# =============================================================================
# LECTURA DE SQL
# =============================================================================

def read_sql_file(sql_file: str, split_for_semicolon: bool = True) -> list:
    enc = detect_file_encoding(sql_file)
    with open(sql_file, 'r', encoding=enc, errors='replace') as f:
        content = f.read()

    go_pattern = re.compile(r'(?mi)^\s*GO\s*$')
    if go_pattern.search(content):
        batches = go_pattern.split(content)
        return [b.strip() for b in batches if b.strip()]
    else:
        if split_for_semicolon:
            return content.split(';')
        return [content]


def convert_print_to_temp_table(query: str) -> str:
    """
    NO HACER NADA - Los scripts pueden usar PRINT directamente.
    Las tablas temporales #PrintLogs pueden crearse manualmente en el SQL si se necesita.
    """
    return query


# =============================================================================
# DETECCIÓN DE TIPO DE QUERY
# =============================================================================

def auto_detect_query_type(query: str) -> str:
    """Detecta automáticamente el tipo de consulta. Portado de PlanExecutor2."""
    clean = re.sub(r'/\*.*?\*/', '', query, flags=re.DOTALL)
    clean = re.sub(r'--.*$', '', clean, flags=re.MULTILINE)
    clean = clean.strip()

    statements = [s.strip() for s in re.split(r';\s*', clean) if s.strip()]

    if len(statements) == 1:
        potential = [s.strip() for s in re.split(r'\n\s*\n', clean) if s.strip()]
        if len(potential) > 1:
            statements = potential
        else:
            lines = [l.strip() for l in clean.split('\n') if l.strip()]
            new_stmts: list = []
            current: list = []
            for line in lines:
                if re.match(
                    r'^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|EXEC|'
                    r'EXECUTE|DECLARE|IF|WHILE|BEGIN|TRUNCATE|MERGE|BULK|GRANT|'
                    r'REVOKE|DENY|BACKUP|RESTORE|USE|SET|sp_\w+)\b',
                    line, re.IGNORECASE
                ):
                    if current:
                        new_stmts.append('\n'.join(current))
                        current = []
                    current.append(line)
                else:
                    if current:
                        current.append(line)
            if current:
                new_stmts.append('\n'.join(current))
            # Si el parseo línea a línea no encontró nada, mantener el statement original
            if new_stmts:
                statements = new_stmts

    if not statements:
        return 'non_select'

    select_count = non_select_count = definition_count = 0
    has_sp_multi_result = False
    non_select_kw = [
        'INSERT', 'UPDATE', 'DELETE', 'CREATE', 'DROP', 'ALTER',
        'TRUNCATE', 'EXEC', 'EXECUTE', 'MERGE', 'BULK', 'GRANT', 'REVOKE',
        'DENY', 'BACKUP', 'RESTORE', 'USE ', 'SET ', 'DECLARE',
        'IF ', 'WHILE ', 'BEGIN', 'COMMIT', 'ROLLBACK'
    ]
    definition_patterns = [
        r'\bsys\.sql_modules\b',
        r'\bOBJECT_DEFINITION\s*\(',
        r'\bsp_helptext\b',
        r'\bROUTINE_DEFINITION\b.*\bINFORMATION_SCHEMA\.ROUTINES\b',
        r'\bINFORMATION_SCHEMA\.ROUTINES\b.*\bROUTINE_DEFINITION\b',
    ]
    # SPs del sistema que retornan múltiples result sets
    sp_multi_result_patterns = [
        r'^\s*sp_help\b',
        r'^\s*sp_columns\b',
        r'^\s*sp_indexes\b',
        r'^\s*sp_stored_procedures\b',
        r'^\s*sp_tables\b',
        r'^\s*sp_pkeys\b',
        r'^\s*sp_fkeys\b',
    ]

    for stmt in statements:
        upper = stmt.upper().strip()
        if not upper:
            continue
        # SPs que retornan múltiples result sets: tratar como multiselect
        if any(re.match(pat, stmt, re.IGNORECASE) for pat in sp_multi_result_patterns):
            has_sp_multi_result = True
            select_count += 1
            continue
        is_def = any(re.search(p, stmt, re.IGNORECASE | re.DOTALL) for p in definition_patterns)
        if is_def:
            definition_count += 1
            continue
        first_word = upper.split()[0] if upper.split() else ''
        if first_word == 'SELECT':
            select_count += 1
        elif any(upper.startswith(kw.strip()) for kw in non_select_kw):
            non_select_count += 1
        else:
            if re.match(r'\bSELECT\b', upper):
                select_count += 1
            else:
                non_select_count += 1

    # sp_help y similares siempre producen múltiples result sets
    if has_sp_multi_result:
        return 'mix' if non_select_count > 0 else 'multiselect'

    if definition_count > 0 and select_count == 0 and non_select_count == 0:
        return 'definition'
    if select_count > 1 and non_select_count == 0:
        return 'multiselect'
    if select_count > 0 and non_select_count > 0:
        return 'mix'
    if select_count == 1 and non_select_count == 0:
        return 'select'
    return 'non_select'


def select_query(tipo_query_select: str, query: str) -> str:
    if tipo_query_select and tipo_query_select not in ('auto', 'none', 'null'):
        return 'select' if tipo_query_select == 'true' else tipo_query_select
    return auto_detect_query_type(query)


# =============================================================================
# CONEXIÓN AZURE SQL
# =============================================================================

def get_database_token():
    cred = AzureCliCredential()
    return cred.get_token('https://database.windows.net/')


def build_connection_string(server: str, database: str, token) -> tuple:
    tokenb = bytes(token[0], "UTF-8")
    exptoken = b''.join(bytes({i}) + bytes(1) for i in tokenb)
    tokenstruct = struct.pack("=i", len(exptoken)) + exptoken
    conn_str = (
        f"Driver={{ODBC Driver 18 for SQL Server}};"
        f"SERVER={server};DATABASE={database};"
        f"TrustServerCertificate=Yes;"
    )
    return conn_str, {1256: tokenstruct}


# SQLSTATEs transitorios de login/conexión: el primer intento en frío puede
# fallar (p. ej. HYT00 tras ~15 s) y el siguiente funcionar con la ruta ya
# caliente. Estos se reintentan; cualquier otro error (p. ej. 28000 de
# autenticación) se propaga de inmediato sin reintentar.
TRANSIENT_CONNECT_STATES = frozenset({"HYT00", "HYT01", "08001", "08S01"})

# Códigos nativos de Azure SQL que piden reintentar (van con SQLSTATE HY000):
# 40613 base no disponible, 40197 servicio ocupado, 40501 throttling.
TRANSIENT_NATIVE_CODES = frozenset({40613, 40197, 40501})


def is_transient_connect_error(exc: Exception) -> bool:
    """True si el error ODBC es un fallo transitorio de login/conexión."""
    args = getattr(exc, "args", ())
    state = args[0] if args else ""
    if isinstance(state, str) and state.strip().upper() in TRANSIENT_CONNECT_STATES:
        return True
    for part in args[1:]:
        if isinstance(part, str):
            codes = re.findall(r"\((\d{4,5})\)", part)
            if any(int(code) in TRANSIENT_NATIVE_CODES for code in codes):
                return True
    return False


def _open_connection(conn_str: str, attrs: dict, attempts: int,
                     retry_delay: float, login_timeout: int):
    """Un intento de pyodbc.connect con reintento solo ante fallos transitorios."""
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            return pyodbc.connect(conn_str, attrs_before=attrs, timeout=login_timeout)
        except Exception as exc:
            last_error = exc
            if attempt >= attempts or not is_transient_connect_error(exc):
                raise
            time.sleep(retry_delay * attempt)
    raise last_error  # pragma: no cover - el loop siempre retorna o raise


def create_connection(server: str, database: str, token, strategy: str = 'utf-8',
                      attempts: int = 3, retry_delay: float = 2.0,
                      login_timeout: int = 30):
    try:
        from ssl_preload import ensure_driver_ssl
    except ImportError:  # importado como paquete python.*
        from python.ssl_preload import ensure_driver_ssl
    ensure_driver_ssl()
    conn_str, attrs = build_connection_string(server, database, token)
    conn = _open_connection(conn_str, attrs, attempts, retry_delay, login_timeout)
    if strategy == 'utf-8':
        conn.setdecoding(pyodbc.SQL_CHAR, encoding='latin-1')
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding='utf-8')
        try:
            def fix_latin1(v):
                if isinstance(v, str):
                    try:
                        return v.encode('latin-1').decode('utf-8')
                    except Exception:
                        return v
                elif isinstance(v, bytes):
                    try:
                        return v.decode('utf-8')
                    except Exception:
                        return v.decode('latin-1', errors='replace')
                return v
            conn.add_output_converter(pyodbc.SQL_CHAR, fix_latin1)
            conn.add_output_converter(pyodbc.SQL_VARCHAR, fix_latin1)
        except Exception:
            pass
    elif strategy == 'latin-1':
        conn.setdecoding(pyodbc.SQL_CHAR, encoding='latin-1')
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding='latin-1')
    conn.autocommit = True
    return conn


def build_connection_string_sql(server: str, database: str,
                                  username: str, password: str) -> str:
    """Connection string con usuario/contraseña de SQL Server (sin token)."""
    user = (username or "").strip()
    secret = password or ""
    if not user or not secret:
        raise ValueError("Usuario y contraseña de SQL son obligatorios.")
    return (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server=tcp:{server},1433;"
        f"Database={database};"
        f"UID={user};"
        f"PWD={secret};"
        "Encrypt=yes;TrustServerCertificate=no;"
        "Connection Timeout=30;"
    )


def create_sql_auth_connection(server: str, database: str, username: str,
                               password: str, strategy: str = 'utf-8',
                               attempts: int = 3, retry_delay: float = 2.0,
                               login_timeout: int = 30):
    """Conexión con usuario/contraseña; mismo reintento transitorio que token."""
    try:
        from ssl_preload import ensure_driver_ssl
    except ImportError:  # importado como paquete python.*
        from python.ssl_preload import ensure_driver_ssl
    ensure_driver_ssl()
    conn_str = build_connection_string_sql(server, database, username, password)
    conn = _open_connection(conn_str, {}, attempts, retry_delay, login_timeout)
    if strategy == 'utf-8':
        conn.setdecoding(pyodbc.SQL_CHAR, encoding='latin-1')
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding='utf-8')
        try:
            def fix_latin1(v):
                if isinstance(v, str):
                    try:
                        return v.encode('latin-1').decode('utf-8')
                    except Exception:
                        return v
                elif isinstance(v, bytes):
                    try:
                        return v.decode('utf-8')
                    except Exception:
                        return v.decode('latin-1', errors='replace')
                return v
            conn.add_output_converter(pyodbc.SQL_CHAR, fix_latin1)
            conn.add_output_converter(pyodbc.SQL_VARCHAR, fix_latin1)
        except Exception:
            pass
    elif strategy == 'latin-1':
        conn.setdecoding(pyodbc.SQL_CHAR, encoding='latin-1')
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding='latin-1')
    conn.autocommit = True
    return conn


def test_connection(server: str, database: str) -> bool:
    """Prueba la conexión sin ejecutar queries. Retorna True si conecta."""
    try:
        token = get_database_token()
        conn = create_connection(server, database, token)
        conn.close()
        return True
    except Exception as e:
        print(f"{Fore.RED}✖ No se pudo conectar: {e}{Style.RESET_ALL}")
        return False


# =============================================================================
# UNICODE
# =============================================================================

def ensure_unicode_query(query: str) -> tuple:
    """
    Asegura que strings con caracteres Unicode usen NCHAR().
    Retorna (query_modificado, fue_modificado, num_transformaciones).
    """
    comments_map: dict = {}
    counter = [0]

    def preserve_comment(m):
        ph = f"__COMMENT_{counter[0]}__"
        comments_map[ph] = m.group(0)
        counter[0] += 1
        return ph

    q = re.sub(r'/\*.*?\*/', preserve_comment, query, flags=re.DOTALL)
    q = re.sub(r'--[^\r\n]*', preserve_comment, q)

    pattern = r"(?<!N)'([^']*)'(?!\s*=)"
    transformations = [0]

    def convert(m):
        content = m.group(1)
        full = m.group(0)
        try:
            content.encode('ascii')
            return full
        except UnicodeEncodeError:
            transformations[0] += 1
            parts = []
            for char in content:
                try:
                    char.encode('ascii')
                    parts.append("''" if char == "'" else char)
                except UnicodeEncodeError:
                    parts.append(f"NCHAR({ord(char)})")
            grouped = []
            cur_ascii = ''
            for p in parts:
                if p.startswith('NCHAR('):
                    if cur_ascii:
                        grouped.append(f"'{cur_ascii}'")
                        cur_ascii = ''
                    grouped.append(p)
                else:
                    cur_ascii += p
            if cur_ascii:
                grouped.append(f"'{cur_ascii}'")
            return ' + '.join(grouped)

    result = re.sub(pattern, convert, q)
    for ph, orig in comments_map.items():
        result = result.replace(ph, orig)

    return result, transformations[0] > 0, transformations[0]


# =============================================================================
# CAPTURA DE MENSAJES SQL SERVER (PRINT, etc.)
# =============================================================================

def capture_sql_messages(conn, cursor=None, messages_log_path: str = None) -> str:
    """
    Captura RAISERROR statements y otros mensajes de SQL Server desde connection.messages.
    Los RAISERROR con severity 0 se capturan a nivel de conexión, no cursor.
    """
    messages = []
    
    # Capturar desde conn.messages (nivel de conexión)
    if hasattr(conn, 'messages') and conn.messages:
        for msg in conn.messages:
            # msg es una tupla: (code, message, state, severity)
            if msg:
                msg_text = msg[1] if len(msg) > 1 else str(msg[-1])
                if msg_text and msg_text.strip():
                    messages.append(msg_text)
                    logging.debug(f"Mensaje capturado: {msg_text}")
    
    # Capturar también desde cursor.messages si existe
    if cursor and hasattr(cursor, 'messages') and cursor.messages:
        for msg in cursor.messages:
            if msg:
                msg_text = msg[1] if len(msg) > 1 else str(msg[-1])
                if msg_text and msg_text.strip() and msg_text not in messages:
                    messages.append(msg_text)
                    logging.debug(f"Mensaje del cursor capturado: {msg_text}")
    
    combined = '\n'.join(messages) if messages else ""
    
    # Registrar en log para debugging
    logging.debug(f"conn.messages total: {len(conn.messages) if hasattr(conn, 'messages') and conn.messages else 0}")
    if cursor:
        logging.debug(f"cursor.messages total: {len(cursor.messages) if hasattr(cursor, 'messages') and cursor.messages else 0}")
    
    # Guardar en archivo de log si se proporciona ruta y hay mensajes
    if messages_log_path and combined:
        try:
            with open(messages_log_path, 'a', encoding='utf-8') as f:
                if f.tell() > 0:  # Si el archivo no está vacío, agregar separador
                    f.write('\n' + '='*60 + '\n')
                f.write(combined)
                f.write('\n')
            logging.info(f"Mensajes guardados en: {messages_log_path}")
        except Exception as e:
            logging.warning(f"No se pudo guardar mensajes en {messages_log_path}: {e}")
    else:
        if messages_log_path:
            logging.debug(f"Sin mensajes para guardar en {messages_log_path}")
    
    return combined


# =============================================================================
# EJECUCIÓN DE QUERIES
# =============================================================================

def execute_query(cursor, query: str, file_encoding: str = 'utf-8') -> tuple:
    """Ejecuta query y captura mensajes (PRINT statements)"""
    # Validar que el query no esté vacío después de limpiar comentarios
    clean_query = re.sub(r'/\*.*?\*/', '', query, flags=re.DOTALL)
    clean_query = re.sub(r'--[^\r\n]*', '', clean_query)
    clean_query = clean_query.strip()
    if not clean_query:
        raise ValueError("Query vacío o contiene solo comentarios")
    
    start = time.time()
    logging.info(f"Encoding: {file_encoding} — modo Unicode nativo SQLExecDirectW")
    cursor.execute(query)
    elapsed = time.time() - start
    rows_affected = cursor.rowcount
    if rows_affected > 0:
        print(f"{Fore.CYAN}{rows_affected} filas{Style.RESET_ALL} ", end='', flush=True)
    logging.info(f"({rows_affected} row(s) affected)")
    
    # Capturar mensajes de SQL Server (PRINT statements, etc.) - DEBE hacerse ANTES de nextset()
    all_messages = []
    
    def _capture_messages_from_cursor():
        """Helper para extraer todos los mensajes del cursor"""
        msgs = []
        if hasattr(cursor, 'messages') and cursor.messages:
            for msg in cursor.messages:
                if msg and len(msg) >= 2:
                    msg_text = msg[1] if len(msg) > 1 else str(msg[-1])
                    if msg_text and str(msg_text).strip():
                        clean_msg = str(msg_text).strip()
                        # Evitar duplicados
                        if clean_msg not in msgs:
                            msgs.append(clean_msg)
                            logging.debug(f"SQL Server Message: {clean_msg}")
        return msgs
    
    # Capturar mensajes AHORA (antes de nextset)
    all_messages = _capture_messages_from_cursor()
    
    return elapsed, all_messages


def safe_fetchall(cursor, server: str, database: str, token, query: str) -> tuple:
    """Intenta fetchall con fallback de encoding."""
    try:
        rows = cursor.fetchall()
        cols = [c[0] for c in cursor.description] if cursor.description else []
        return rows, cols
    except UnicodeDecodeError as e:
        logging.warning(f"Error UTF-8 en datos: {e} — reintentando con Latin-1")
        try:
            new_conn = create_connection(server, database, token, 'latin-1')
            new_cur = new_conn.cursor()
            uq, _, _ = ensure_unicode_query(query)
            new_cur.execute(uq)
            rows = new_cur.fetchall()
            cols = [c[0] for c in new_cur.description] if new_cur.description else []
            clean_rows = []
            for row in rows:
                cr = []
                for v in row:
                    if isinstance(v, str):
                        try:
                            cr.append(v.encode('latin-1').decode('windows-1252', errors='replace'))
                        except Exception:
                            cr.append(v)
                    else:
                        cr.append(v)
                clean_rows.append(tuple(cr))
            new_cur.close()
            new_conn.close()
            return clean_rows, cols
        except Exception as re_err:
            raise ValueError(f"No se pudo recuperar datos: {e} | {re_err}")


# =============================================================================
# HANDLERS POR TIPO
# =============================================================================

def handle_select(cursor, sql_file: str, query: str, file_out_name: str,
                  result_dir: str, extension: str = None,
                  server: str = '', database: str = '', token=None) -> str:
    if not cursor.description:
        raise ValueError(
            "SELECT sin columnas en cursor.description. "
            "Posibles causas: query vacío, comentarios, o tipo incorrecto detectado. "
            f"Query enviado: {query[:100] if query else '(vacío)'}..."
        )

    rows, cols = safe_fetchall(cursor, server, database, token, query)

    ext = extension or 'csv'
    if not file_out_name:
        if 'FROM' in query.upper():
            parts = query.upper().split('FROM')
            if len(parts) > 1 and parts[1].split():
                file_out_name = os.path.splitext(os.path.basename(sql_file))[0] + '-' + parts[1].split()[0]
            else:
                file_out_name = os.path.splitext(os.path.basename(sql_file))[0] + '-query'
        else:
            file_out_name = os.path.splitext(os.path.basename(sql_file))[0] + '-result'

    fname, fpath = generate_unique_filename(result_dir, file_out_name, ext)

    if ext.lower() == 'sql':
        if len(cols) == 1 and len(rows) == 1:
            with open(fpath, 'w', encoding='utf-8') as f:
                f.write(format_db_value(rows[0][0]))
        else:
            write_sql_rows(fpath, rows)
    else:
        write_csv_rows(fpath, cols, rows)

    # Capturar PRINT statements y otros mensajes SQL
    messages_fname = fname.replace(f'.{ext}', '.messages.txt')
    messages_fpath = os.path.join(result_dir, messages_fname)
    sql_messages = capture_sql_messages(None, cursor, messages_fpath)
    
    print(f"{len(rows)} registros → {Fore.GREEN}{fname}{Style.RESET_ALL}")
    if sql_messages:
        print(f"          Mensajes → {Fore.BLUE}{messages_fname}{Style.RESET_ALL}")
    
    logging.info(f"Exportado: {fpath} ({len(rows)} filas)")
    if sql_messages:
        logging.info(f"Mensajes capturados en: {messages_fpath}")
    return file_out_name


def handle_definition(cursor, sql_file: str, query: str, file_out_name: str,
                      result_dir: str, extension: str = None,
                      server: str = '', database: str = '', token=None) -> str:
    rows, cols = safe_fetchall(cursor, server, database, token, query)
    if not rows:
        raise ValueError("No se encontraron definiciones")
    ext = extension or 'sql'
    if not file_out_name:
        sp_match = re.search(r"OBJECT_ID\s*\(\s*'([^']+)'\s*\)", query, re.IGNORECASE)
        sp_name = sp_match.group(1).split('.')[-1].strip('[]') if sp_match else 'definition'
        file_out_name = os.path.splitext(os.path.basename(sql_file))[0] + '-' + sp_name
    fname, fpath = generate_unique_filename(result_dir, file_out_name, ext)
    with open(fpath, 'w', encoding='utf-8') as f:
        f.write(str(rows[0][0]) if rows[0][0] else '')
    
    # Capturar PRINT statements
    messages_fname = fname.replace(f'.{ext}', '.messages.txt')
    messages_fpath = os.path.join(result_dir, messages_fname)
    sql_messages = capture_sql_messages(None, cursor, messages_fpath)
    
    print(f"Definición → {Fore.BLUE}{fname}{Style.RESET_ALL}")
    if sql_messages:
        print(f"    Mensajes → {Fore.BLUE}{messages_fname}{Style.RESET_ALL}")
    
    logging.info(f"Exportado: {fpath}")
    if sql_messages:
        logging.info(f"Mensajes capturados en: {messages_fpath}")
    return file_out_name


def handle_multiselect(cursor, sql_file: str, query: str, file_out_name: str,
                       result_dir: str, extension: str = None,
                       server: str = '', database: str = '', token=None, messages: list = None) -> list:
    ext = extension or 'csv'
    base = file_out_name or os.path.splitext(os.path.basename(sql_file))[0]
    exported = []
    sel_n = 1
    op_n = 1
    
    # Acumular TODOS los mensajes (iniciales + nuevos durante el procesamiento)
    all_accumulated_messages = list(messages) if messages else []
    
    def _capture_cursor_messages():
        """Helper para capturar nuevos mensajes del cursor"""
        new_msgs = []
        if hasattr(cursor, 'messages') and cursor.messages:
            for msg in cursor.messages:
                if msg and len(msg) >= 2:
                    msg_text = msg[1] if len(msg) > 1 else str(msg[-1])
                    if msg_text and str(msg_text).strip():
                        clean_msg = str(msg_text).strip()
                        # Solo agregar si no está ya acumulado
                        if clean_msg not in all_accumulated_messages:
                            new_msgs.append(clean_msg)
                            all_accumulated_messages.append(clean_msg)
        return new_msgs
    
    # Capturar mensajes iniciales (antes de nextset)
    _capture_cursor_messages()

    while True:
        try:
            # Capturar mensajes después de cada nextset (IMPORTANTE: antes de fetchall)
            _capture_cursor_messages()
            
            if cursor.description:
                rows, cols = safe_fetchall(cursor, server, database, token, query)
                
                # ✅ NUEVA: Capturar mensajes DESPUÉS de fetchall (pueden haberse generado durante el SELECT)
                _capture_cursor_messages()
                
                print(f"    SELECT #{sel_n}: {len(cols)} cols, {len(rows)} filas")
                logging.info(f"SELECT #{sel_n}: {len(rows)} filas")
                if cols:
                    # Detectar si este SELECT contiene logs (columna "=== LOGS ===")
                    is_logs = len(cols) == 1 and cols[0] == '=== LOGS ==='
                    
                    if is_logs:
                        # Guardar como archivo .messages.txt
                        bname = f"{base}-output.messages"
                        fname, fpath = generate_unique_filename(result_dir, bname, 'txt')
                        with open(fpath, 'w', encoding='utf-8') as f:
                            for row in rows:
                                if row[0]:
                                    f.write(str(row[0]) + '\n')
                        exported.append(fpath)
                        print(f"        → {Fore.BLUE}{fname}{Style.RESET_ALL} (logs)")
                        logging.info(f"Logs exportados: {fpath}")
                    else:
                        # Procesamiento normal para SELECT data
                        bname = f"{base}-result{sel_n:02d}"
                        fname, fpath = generate_unique_filename(result_dir, bname, ext)
                        if ext.lower() == 'sql':
                            write_sql_rows(fpath, rows)
                        else:
                            write_csv_rows(fpath, cols, rows)
                        exported.append(fpath)
                        print(f"        → {Fore.GREEN}{fname}{Style.RESET_ALL}")
                        logging.info(f"Exportado: {fpath}")
                    sel_n += 1
            else:
                rows_aff = cursor.rowcount
                print(f"    DML #{op_n}: {rows_aff if rows_aff >= 0 else 'OK'} filas")
                logging.info(f"DML #{op_n}: {rows_aff} rows affected")
                op_n += 1

            # Capturar mensajes ANTES de nextset (importante para no perderlos)
            _capture_cursor_messages()
            
            if not cursor.nextset():
                break
        except Exception:
            break

    # ✅ Captura final: después de terminar todos los resultsets, capturar cualquier mensaje restante
    _capture_cursor_messages()

    # Capturar TODOS los mensajes finales acumulados
    if all_accumulated_messages:
        bname = f"{base}-output.messages"
        fname, fpath = generate_unique_filename(result_dir, bname, 'txt')
        with open(fpath, 'w', encoding='utf-8') as f:
            for msg in all_accumulated_messages:
                f.write(str(msg) + '\n')
        exported.append(fpath)
        print(f"        → {Fore.BLUE}{fname}{Style.RESET_ALL} (mensajes PRINT: {len(all_accumulated_messages)})")
        logging.info(f"Total mensajes guardados: {len(all_accumulated_messages)} en {fpath}")

    return exported


def extract_sp_object_name(batch: str) -> str:
    """Extrae el nombre del objeto de una llamada sp_help (u otros SPs similares).
    Ej: "sp_help 'Schema.MyTable'" -> "MyTable"
         "sp_help MyTable"         -> "MyTable"
    Retorna cadena vacía si no aplica.
    """
    m = re.match(
        r"^\s*sp_\w+\s+['\[]?(?:[^\.\s'\]]+\.)?([^\.\s'\]]+)['\]]?",
        batch.strip(), re.IGNORECASE
    )
    if m:
        name = m.group(1).strip("'[]").strip()
        # Sanitizar para nombre de archivo
        name = re.sub(r'[^A-Za-z0-9_\-]', '_', name)
        return name[:60]  # límite de longitud
    return ''


def handle_non_select(cursor, sql_file: str, file_out_name: str,
                      execution_time: float, result_dir: str, query: str = ''):
    rows_aff = cursor.rowcount
    first_word = query.strip().split()[0].upper() if query.strip() else 'CMD'
    op_map = {
        'UPDATE': 'UPDATE', 'INSERT': 'INSERT', 'DELETE': 'DELETE',
        'MERGE': 'MERGE', 'CREATE': 'DDL CREATE', 'DROP': 'DDL DROP',
        'ALTER': 'DDL ALTER', 'EXEC': 'SP', 'EXECUTE': 'SP',
    }
    op_type = op_map.get(first_word, 'Comando')
    if rows_aff == -1:
        msg = f"{op_type} OK ({execution_time:.2f}s)"
        print(f"{Fore.GREEN}✓{Style.RESET_ALL} ", end='', flush=True)
    else:
        msg = f"{op_type}: {rows_aff} filas ({execution_time:.2f}s)"
        print(f"{rows_aff} filas → ", end='', flush=True)
    print(f"{Fore.GREEN}OK{Style.RESET_ALL}")
    logging.info(msg)


# =============================================================================
# FUNCIÓN PRINCIPAL DE EJECUCIÓN
# =============================================================================

def sql_execute(server: str, database: str, sql_file: str,
                split_semicolon: bool, tipo_query_select: str,
                result_dir: str = 'Result', extension: str = None) -> int:
    """
    Ejecuta un archivo SQL contra Azure SQL Server.
    Retorna: 0=éxito total, 1=parcial, 2=error total.
    """
    print(f"{Fore.CYAN}🔄{Style.RESET_ALL} ", end='', flush=True)

    # Detección del tipo para el script completo
    if tipo_query_select in ('auto', 'none', None, ''):
        full_content = read_file_with_encoding(sql_file)
        detected = auto_detect_query_type(full_content)
        if detected in ('mix', 'multiselect'):
            tipo_query_select = detected
        else:
            tipo_query_select = 'auto'

    file_encoding = detect_file_encoding(sql_file)
    logging.info(f"Encoding: {file_encoding}")
    queries = read_sql_file(sql_file, split_semicolon)
    
    # Convertir PRINT a INSERT INTO #PrintLogs para capturar mensajes
    queries = [convert_print_to_temp_table(q) for q in queries]

    token = get_database_token()
    try:
        conn = create_connection(server, database, token, 'utf-8')
    except Exception as e:
        print(f"{Fore.RED}✖ Conexión fallida: {e}{Style.RESET_ALL}")
        logging.error(f"Conexión fallida: {e}")
        return 2

    cursor = conn.cursor()

    # Configurar SET options como SSMS
    for opt in [
        "SET ANSI_NULLS ON", "SET QUOTED_IDENTIFIER ON",
        "SET ARITHABORT ON", "SET CONCAT_NULL_YIELDS_NULL ON",
        "SET NUMERIC_ROUNDABORT OFF", "SET ANSI_PADDING ON",
        "SET ANSI_WARNINGS ON",
    ]:
        try:
            cursor.execute(opt)
        except Exception:
            pass
    try:
        cursor.execute("SET LANGUAGE 'us_english'")
    except Exception:
        pass

    cursor.fast_executemany = False
    create_result_directory(result_dir)
    setup_logging(sql_file, result_dir)
    logging.info(f"Servidor: {server}, BD: {database}, SQL: {sql_file}")

    total_queries = len([q for q in queries if q.strip()])
    successful = 0
    failed = 0

    print(f"{Fore.GREEN}✅{Style.RESET_ALL} ", end='', flush=True)

    # Ejecutar scripts mix/multiselect
    if tipo_query_select in ('mix', 'multiselect'):
        active_batches = [q for q in queries if q.strip()]
        base_name = os.path.splitext(os.path.basename(sql_file))[0]
        all_exported: list = []
        print(f"\n{Fore.CYAN}🔄 Procesando {tipo_query_select} ({len(active_batches)} batch(es))...{Style.RESET_ALL}")

        for batch_i, batch in enumerate(active_batches, 1):
            try:
                execution_time, batch_messages = execute_query(cursor, batch, file_encoding)
            except Exception as e:
                print(f"\n{Fore.RED}✖ Error batch #{batch_i}: {e}{Style.RESET_ALL}")
                logging.error(f"Error batch #{batch_i}: {e}\n{traceback.format_exc()}")
                conn.close()
                return 2
            try:
                obj_name = extract_sp_object_name(batch)
                if obj_name:
                    batch_name = f"{base_name}-{obj_name}"
                else:
                    batch_name = f"{base_name}-b{batch_i:02d}"
                exported = handle_multiselect(cursor, sql_file, batch, batch_name,
                                              result_dir, extension, server, database, token, batch_messages)
                all_exported.extend(exported)
            except Exception as e:
                print(f"\n{Fore.RED}✖ Error procesando resultado batch #{batch_i}: {e}{Style.RESET_ALL}")
                logging.error(str(e))

        if all_exported:
            print(f"{Fore.GREEN}✓{Style.RESET_ALL} {len(all_exported)} archivos exportados")
        else:
            print(f"{Fore.GREEN}✓{Style.RESET_ALL} Operaciones ejecutadas")
        conn.close()
        return 0

    # Ejecutar query por query
    search_value = "Nombre:"
    for query in queries:
        if not query.strip():
            continue

        execution_time = 0.0
        query_ok = True
        query_messages = []
        try:
            execution_time, query_messages = execute_query(cursor, query, file_encoding)
        except Exception as e:
            tb = traceback.format_exc()
            print(f"\n{Fore.RED}✖ Error: {e}{Style.RESET_ALL}")
            logging.error(f"Error ejecutando query: {e}\n{tb}")
            failed += 1
            continue

        file_out_name = ''
        if search_value in query:
            try:
                parts = query.split(search_value)
                if len(parts) > 1 and parts[1].split():
                    file_out_name = (os.path.splitext(os.path.basename(sql_file))[0]
                                     + '-' + parts[1].split()[0].replace(':', ''))
            except Exception:
                pass

        query_type = select_query(tipo_query_select, query)
        logging.info(f"Tipo detectado: {query_type}")

        try:
            if query_type == 'select':
                handle_select(cursor, sql_file, query, file_out_name,
                              result_dir, extension, server, database, token)
            elif query_type == 'multiselect':
                handle_multiselect(cursor, sql_file, query, file_out_name,
                                   result_dir, extension, server, database, token)
            elif query_type == 'mix':
                handle_multiselect(cursor, sql_file, query, file_out_name,
                                   result_dir, extension, server, database, token)
            elif query_type == 'definition':
                handle_definition(cursor, sql_file, query, file_out_name,
                                  result_dir, extension, server, database, token)
            else:
                handle_non_select(cursor, sql_file, file_out_name,
                                  execution_time, result_dir, query)
            logging.info("Sql Result: Ok")
        except Exception as e:
            print(f"\n{Fore.RED}✖ Error procesando resultado: {e}{Style.RESET_ALL}")
            logging.error(f"Error resultado: {e}")
            query_ok = False

        if query_ok:
            successful += 1
        else:
            failed += 1

    # Commit final
    try:
        cursor.commit()
    except Exception:
        pass

    conn.close()
    print()

    if failed > 0 and successful == 0:
        return 2
    if failed > 0:
        print(f"    {Fore.YELLOW}⚠  Parcial ({successful}/{total_queries} exitosas){Style.RESET_ALL}")
        return 1
    return 0


# =============================================================================
# CLI
# =============================================================================

def parse_args():
    p = argparse.ArgumentParser(description='Ejecuta queries SQL en Azure SQL Server.')
    p.add_argument('--server',             required=True,  help='FQDN del servidor SQL')
    p.add_argument('--database',           required=True,  help='Nombre de la base de datos')
    p.add_argument('--sql_file',           required=True,  help='Ruta al archivo .sql')
    p.add_argument('--tipo_query_select',  default='auto',
                   choices=['auto', 'true', 'false', 'select', 'non_select',
                             'definition', 'multiselect', 'mix'],
                   help='Tipo de query (default: auto)')
    p.add_argument('--result_dir',         default='Result', help='Directorio de resultados')
    p.add_argument('--extension',          default=None,   help='Extensión del archivo de salida (csv, sql, txt)')
    p.add_argument('--split_semicolon',    action='store_true', help='Dividir queries por ;')
    p.add_argument('--test-only',          action='store_true', help='Solo probar conexión, no ejecutar')
    p.add_argument('--debug',              action='store_true', help='Modo verbose')
    return p.parse_args()


def main():
    args = parse_args()

    global DEBUG_MODE
    DEBUG_MODE = args.debug

    if args.test_only:
        print(f"Probando conexión a {args.server}/{args.database}...")
        ok = test_connection(args.server, args.database)
        sys.exit(0 if ok else 2)

    exit_code = sql_execute(
        server=args.server,
        database=args.database,
        sql_file=args.sql_file,
        split_semicolon=args.split_semicolon,
        tipo_query_select=args.tipo_query_select,
        result_dir=args.result_dir,
        extension=args.extension,
    )
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
