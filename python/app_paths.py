"""Rutas de datos de usuario de SQLPlanLab.

Todo lo que es DEL USUARIO (configuración, auditoría, caché, proyectos,
sesiones, respaldos, exportaciones) vive bajo el directorio de datos:

    $HOME/.config/sqlplanlab/        (override con SQLPLANLAB_DATA_DIR)

La ubicación anterior ``$HOME/.cloudsqlops/`` se considera legado: al
arrancar, su contenido se migra automáticamente si el nuevo directorio
aún no tiene esos archivos.

Lo que es DEL SISTEMA (código, config.sh de servidores, captures/ del
repo) no se toca.
"""
import os
import shutil
from pathlib import Path

DATA_DIR_ENV_VAR = "SQLPLANLAB_DATA_DIR"
DEFAULT_DATA_DIR = os.path.join("~", ".config", "sqlplanlab")
LEGACY_DATA_DIR = os.path.join("~", ".cloudsqlops")
POINTER_FILE_NAME = ".data_dir"

# Entradas conocidas de datos de usuario que se migran del legado.
MIGRATABLE_ENTRIES = (
    "config.json",
    "sessions.json",
    "audit.db",
    "config_backup.json",
    "audit_export.csv",
    "audit_export.json",
    "cache",
    "projects",
    "backups",
)


def _expand(path):
    return os.path.abspath(os.path.expanduser(path))


def default_data_dir():
    """Directorio de datos nuevo (sin resolver override)."""
    return _expand(DEFAULT_DATA_DIR)


def legacy_data_dir():
    """Directorio de datos legado."""
    return _expand(LEGACY_DATA_DIR)


def pointer_file():
    """Archivo que recuerda una carpeta de datos elegida por el usuario."""
    return os.path.join(default_data_dir(), POINTER_FILE_NAME)


def resolve_data_dir(explicit=None):
    """Resolver la carpeta de datos efectiva.

    Orden: ruta explícita > $SQLPLANLAB_DATA_DIR > archivo puntero >
    ~/.config/sqlplanlab.
    """
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    env = os.environ.get(DATA_DIR_ENV_VAR, "").strip()
    if env:
        return os.path.abspath(os.path.expanduser(env))
    try:
        with open(pointer_file(), "r", encoding="utf-8") as handle:
            pointed = handle.read().strip()
        if pointed:
            candidate = os.path.abspath(os.path.expanduser(pointed))
            if os.path.isdir(candidate):
                return candidate
    except OSError:
        pass
    return default_data_dir()


def remember_data_dir(path):
    """Guardar la carpeta elegida para que sobreviva reinicios."""
    target = os.path.abspath(os.path.expanduser(path))
    os.makedirs(default_data_dir(), exist_ok=True)
    with open(pointer_file(), "w", encoding="utf-8") as handle:
        handle.write(target)
    return target


def config_file(data_dir=None):
    return os.path.join(resolve_data_dir(data_dir), "config.json")


def sessions_file(data_dir=None):
    return os.path.join(resolve_data_dir(data_dir), "sessions.json")


def audit_db(data_dir=None):
    return os.path.join(resolve_data_dir(data_dir), "audit.db")


def cache_dir(data_dir=None):
    return os.path.join(resolve_data_dir(data_dir), "cache")


def projects_dir(data_dir=None):
    return os.path.join(resolve_data_dir(data_dir), "projects")


def config_backup_file(data_dir=None):
    return os.path.join(resolve_data_dir(data_dir), "config_backup.json")


def audit_export_file(name, data_dir=None):
    return os.path.join(resolve_data_dir(data_dir), name)


def display_path(path):
    """Ruta corta para mostrar: $HOME/... bajo home, absoluta si no.

    Nunca expone /Users/<usuario>; la parte del home se reemplaza por
    la variable $HOME.
    """
    text = str(path or "")
    if not text:
        return ""
    home = os.path.abspath(os.path.expanduser("~"))
    target = os.path.abspath(os.path.expanduser(text))
    if target == home:
        return "$HOME"
    if target.startswith(home + os.sep):
        return "$HOME" + target[len(home):]
    return target


def migrate_legacy_data(target=None):
    """Mover entradas conocidas de ~/.cloudsqlops al nuevo directorio.

    No sobrescribe: si el destino ya existe, esa entrada se omite.
    Devuelve {"moved": [...], "skipped": [...]}. Si el legado queda
    vacío, se elimina.
    """
    destination = resolve_data_dir(target)
    origin = legacy_data_dir()
    moved, skipped = [], []
    if os.path.abspath(origin) == os.path.abspath(destination):
        return {"moved": moved, "skipped": skipped}
    if not os.path.isdir(origin):
        return {"moved": moved, "skipped": skipped}
    os.makedirs(destination, exist_ok=True)
    for entry in MIGRATABLE_ENTRIES:
        src = os.path.join(origin, entry)
        dst = os.path.join(destination, entry)
        if not os.path.lexists(src) or os.path.lexists(dst):
            if os.path.lexists(src) and os.path.lexists(dst):
                skipped.append(entry)
            continue
        try:
            shutil.move(src, dst)
            moved.append(entry)
        except OSError:
            skipped.append(entry)
    try:
        if not os.listdir(origin):
            os.rmdir(origin)
    except OSError:
        pass
    return {"moved": moved, "skipped": skipped}
