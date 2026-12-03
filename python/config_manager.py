"""
Config Manager - Gestiona configuración del proyecto
"""
import json
import os
import re
import sys
import tempfile
import copy
from typing import Dict, Any, Optional
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from app_paths import config_file as _default_config_file
    from app_paths import config_backup_file as _default_backup_file
    from app_paths import migrate_legacy_data as _migrate_legacy_data
except ImportError:  # uso standalone sin el paquete
    _default_config_file = lambda data_dir=None: os.path.expanduser(
        os.path.join("~", ".config", "sqlplanlab", "config.json"))
    _default_backup_file = lambda data_dir=None: os.path.expanduser(
        os.path.join("~", ".config", "sqlplanlab", "config_backup.json"))
    _migrate_legacy_data = lambda target=None: {"moved": [], "skipped": []}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ConfigManager:
    """Gestiona configuración persistente"""
    
    def __init__(self, config_file: str = None):
        # Migrar ~/.cloudsqlops -> ~/.config/sqlplanlab solo cuando se usa la
        # ubicación por defecto (rutas explícitas de tests no tocan el home real).
        if not config_file:
            try:
                migrated = _migrate_legacy_data()
                if migrated.get("moved"):
                    logger.info(f"Datos de usuario migrados: {', '.join(migrated['moved'])}")
                if migrated.get("skipped"):
                    logger.warning(
                        "Datos no migrados (ya existen en destino, revisar a mano): "
                        + ", ".join(migrated["skipped"]))
            except OSError as error:
                logger.warning(f"No se pudo migrar ~/.cloudsqlops: {error}")
        self.config_file = (os.path.expanduser(config_file)
                            if config_file else _default_config_file())
        os.makedirs(os.path.dirname(self.config_file), exist_ok=True)
        self.config = self._load_config()
        logger.info(f"Config manager initialized at {self.config_file}")
    
    def _load_config(self) -> Dict[str, Any]:
        """Cargar configuración desde archivo"""
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, 'r') as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Error loading config: {str(e)}")
                return self._get_default_config()
        else:
            return self._get_default_config()
    
    def _get_default_config(self) -> Dict[str, Any]:
        """Retornar configuración por defecto"""
        return {
            "version": "1.0",
            "settings": {
                "security": {
                    "require_prod_confirmation": True,
                    "show_preview": True,
                    "audit_logging": True,
                    "timeout": 30,
                    "row_limit": 10000
                },
                "performance": {
                    "enable_cache": True,
                    "cache_ttl": 300,
                    "connection_pool_size": 5
                },
                "ui": {
                    "theme": "auto",
                    "show_query_history": True,
                    "enable_shortcuts": True
                }
            },
            "projects": [],
            "servers": [],
            "queries": []
        }
    
    def get(self, key: str, default: Any = None) -> Any:
        """Obtener valor de configuración"""
        keys = key.split(".")
        value = self.config
        
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return default
        
        return value if value is not None else default
    
    def set(self, key: str, value: Any) -> bool:
        """Establecer valor de configuración"""
        try:
            keys = key.split(".")
            config = self.config
            
            # Navegar hasta el penúltimo nivel
            for k in keys[:-1]:
                if k not in config:
                    config[k] = {}
                config = config[k]
            
            # Establecer el valor
            config[keys[-1]] = value
            
            # Guardar en archivo
            if not self.save():
                return False
            logger.info(f"Config updated: {key} = {value}")
            return True
        except Exception as e:
            logger.error(f"Error setting config: {str(e)}")
            return False
    
    def add_project(self, name: str, description: str, servers: list = None) -> bool:
        """Agregar nuevo proyecto"""
        try:
            project = {
                "name": name,
                "description": description,
                "created": datetime.now().isoformat(),
                "servers": servers or [],
                "favorite": False
            }
            
            if "projects" not in self.config:
                self.config["projects"] = []
            
            self.config["projects"].append(project)
            self.save()
            logger.info(f"Project added: {name}")
            return True
        except Exception as e:
            logger.error(f"Error adding project: {str(e)}")
            return False
    
    def add_server(self, project_name: str, server_name: str, host: str,
                   environment: str = "Dev", databases: list = None) -> bool:
        """Agregar servidor a un proyecto"""
        try:
            server = {
                "name": server_name,
                "host": host,
                "environment": environment,
                "databases": databases or [],
                "favorite": False,
                "timeout": 30
            }
            
            # Encontrar proyecto y agregar servidor
            for project in self.config.get("projects", []):
                if project["name"] == project_name:
                    if "servers" not in project:
                        project["servers"] = []
                    project["servers"].append(server)
                    self.save()
                    logger.info(f"Server {server_name} added to {project_name}")
                    return True
            
            logger.error(f"Project {project_name} not found")
            return False
        except Exception as e:
            logger.error(f"Error adding server: {str(e)}")
            return False
    
    def save(self) -> bool:
        """Guardar configuración en archivo"""
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                             dir=os.path.dirname(self.config_file),
                                             delete=False) as f:
                temporary = f.name
                json.dump(self.config, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, self.config_file)
            logger.info("Configuration saved")
            return True
        except Exception as e:
            logger.error(f"Error saving config: {str(e)}")
            return False
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)

    def save_query_settings(self, values):
        from query_settings import validate_settings
        validated = validate_settings(values)
        previous = copy.deepcopy(self.config)
        self.config.setdefault("settings", {})["query"] = validated
        if not self.save():
            self.config = previous
            return False
        return True

    def save_protected_script_confirmation(self, source_key, sql_hash, accepted):
        previous = copy.deepcopy(self.config)
        confirmations = self.get("settings.protected_scripts", {})
        if not isinstance(confirmations, dict):
            logger.error("Invalid protected-script confirmations; refusing to overwrite.")
            return False
        confirmations = dict(confirmations)
        if accepted:
            confirmations[source_key] = sql_hash
        else:
            confirmations.pop(source_key, None)
        self.config.setdefault("settings", {})["protected_scripts"] = confirmations
        if not self.save():
            self.config = previous
            return False
        return True
    
    def export_config(self, filepath: str = None) -> bool:
        """Exportar configuración"""
        try:
            if not filepath:
                filepath = _default_backup_file()
            
            with open(filepath, 'w') as f:
                json.dump(self.config, f, indent=2)
            
            logger.info(f"Configuration exported to {filepath}")
            return True
        except Exception as e:
            logger.error(f"Error exporting config: {str(e)}")
            return False
    
    def import_config(self, filepath: str) -> bool:
        """Importar configuración"""
        try:
            with open(filepath, 'r') as f:
                new_config = json.load(f)
            
            self.config = new_config
            self.save()
            logger.info(f"Configuration imported from {filepath}")
            return True
        except Exception as e:
            logger.error(f"Error importing config: {str(e)}")
            return False
    
    def load_servers_from_config_sh(self, config_sh_path: str = None) -> list:
        """Leer servidores desde config.sh"""
        if not config_sh_path:
            # Buscar en el directorio del proyecto
            # config_manager.py está en: CloudSqlOpsMac/python/config_manager.py
            # Necesitamos: CloudSqlOpsMac/config/config.sh
            python_dir = os.path.dirname(__file__)
            project_root = os.path.dirname(python_dir)
            config_sh_path = os.path.join(project_root, "config", "config.sh")
        
        servers = []
        default_alias = None
        default_database = None
        
        try:
            with open(config_sh_path, 'r') as f:
                content = f.read()
            
            # Parsear SQL_SERVERS array
            servers_match = re.search(r'SQL_SERVERS=\((.*?)\)', content, re.DOTALL)
            if servers_match:
                servers_content = servers_match.group(1)
                # Buscar todas las líneas que comienzan con "
                for line in servers_content.split('\n'):
                    line = line.strip()
                    if line.startswith('"') and not line.startswith('#'):
                        # Remover comillas y dividir por |
                        line = line.strip('"').rstrip()
                        parts = line.split('|')
                        if len(parts) >= 4:
                            env, alias, host, database = parts[0:4]
                            subscription = parts[4] if len(parts) > 4 else ""
                            resource_group = parts[5] if len(parts) > 5 else ""
                            
                            server = {
                                "env": env,
                                "alias": alias,
                                "host": host,
                                "database": database,
                                "subscription": subscription,
                                "resource_group": resource_group
                            }
                            servers.append(server)
            
            # Parsear DEFAULT_SERVER_ALIAS
            default_match = re.search(r'DEFAULT_SERVER_ALIAS="([^"]+)"', content)
            if default_match:
                default_alias = default_match.group(1)
            
            # Parsear DEFAULT_DATABASE
            db_match = re.search(r'DEFAULT_DATABASE="([^"]+)"', content)
            if db_match:
                default_database = db_match.group(1)
            
            logger.info(f"Loaded {len(servers)} servers from {config_sh_path}")
            
            # Retornar con defaults
            return {
                "servers": servers,
                "default_alias": default_alias,
                "default_database": default_database
            }
        
        except Exception as e:
            logger.error(f"Error loading servers from config.sh: {str(e)}")
            return {
                "servers": [],
                "default_alias": None,
                "default_database": None
            }


    # =========================================================================
    # ADMINISTRACIÓN DE SERVIDORES EN config.sh
    # =========================================================================

    VALID_SERVER_ENVS = ("PROD", "CERT", "DEV")
    _SHELL_FORBIDDEN = frozenset('|"`$\\\n\r')

    @staticmethod
    def _check_shell_safe(value: str, field: str) -> str:
        text = (value or "").strip()
        forbidden = ConfigManager._SHELL_FORBIDDEN
        bad = sorted({char for char in text if char in forbidden})
        if bad:
            raise ValueError(f"{field} contiene caracteres no permitidos: {' '.join(bad)}")
        return text

    def validate_server_fields(self, env: str, alias: str, host: str,
                               database: str, subscription: str = "",
                               resource_group: str = "",
                               taken_aliases=(), current_alias: str = None) -> Dict[str, str]:
        """Validar campos de un servidor. Retorna dict limpio o lanza ValueError."""
        clean_env = (env or "").strip().upper()
        if clean_env not in self.VALID_SERVER_ENVS:
            raise ValueError(f"Ambiente no válido: {env!r}. Usa PROD, CERT o DEV.")
        clean_alias = self._check_shell_safe(alias, "Alias")
        if not clean_alias:
            raise ValueError("Alias vacío.")
        if len(clean_alias) > 64:
            raise ValueError("Alias demasiado largo (máximo 64 caracteres).")
        taken = {str(a).casefold() for a in (taken_aliases or [])}
        if current_alias is not None:
            taken.discard(str(current_alias).casefold())
        if clean_alias.casefold() in taken:
            raise ValueError(f"Ya existe un servidor con alias '{clean_alias}'.")
        clean_host = self._check_shell_safe(host, "Host").lower()
        if not clean_host or len(clean_host) > 253:
            raise ValueError("Host vacío o demasiado largo.")
        if not re.fullmatch(r"[a-z0-9]([a-z0-9.\-]{0,251}[a-z0-9])?", clean_host):
            raise ValueError(f"Host no válido: {host!r}. Usa FQDN, IP o localhost.")
        clean_db = self._check_shell_safe(database, "Base de datos")
        if not clean_db or len(clean_db) > 128:
            raise ValueError("Base de datos vacía o demasiado larga.")
        if not re.fullmatch(r"[A-Za-z0-9 _.\-]{1,128}", clean_db):
            raise ValueError("Base de datos con caracteres no permitidos (usa letras, "
                             "números, espacio, _ . -).")
        clean_sub = self._check_shell_safe(subscription or "", "Suscripción")
        if len(clean_sub) > 64:
            raise ValueError("Suscripción demasiado larga.")
        clean_rg = self._check_shell_safe(resource_group or "", "Resource group")
        if len(clean_rg) > 90 or clean_rg.endswith("."):
            raise ValueError("Resource group no válido.")
        return {"env": clean_env, "alias": clean_alias, "host": clean_host,
                "database": clean_db, "subscription": clean_sub,
                "resource_group": clean_rg}

    @staticmethod
    def _resolve_config_sh_path(config_sh_path: str = None) -> str:
        if config_sh_path:
            return config_sh_path
        python_dir = os.path.dirname(__file__)
        project_root = os.path.dirname(python_dir)
        return os.path.join(project_root, "config", "config.sh")

    @staticmethod
    def _read_config_sh_text(config_sh_path: str) -> str:
        try:
            with open(config_sh_path, "r", encoding="utf-8") as handle:
                return handle.read()
        except OSError as error:
            raise ValueError(f"No se pudo leer config.sh: {error}")

    @staticmethod
    def _replace_servers_block(content: str, servers: list) -> str:
        lines = []
        for server in servers:
            for key in ("env", "alias", "host", "database", "subscription", "resource_group"):
                if key not in server:
                    raise ValueError(f"Servidor sin campo '{key}'.")
            lines.append('  "%s|%s|%s|%s|%s|%s"' % (
                server["env"], server["alias"], server["host"],
                server["database"], server["subscription"], server["resource_group"]))
        replacement = "SQL_SERVERS=(\n" + "\n".join(lines) + "\n)"
        updated, count = re.subn(r"SQL_SERVERS=\((.*?)\)", replacement, content, flags=re.DOTALL)
        if count != 1:
            raise ValueError("Bloque SQL_SERVERS no encontrado en config.sh.")
        return updated

    @staticmethod
    def _replace_default(content: str, variable: str, value: str) -> str:
        updated, count = re.subn(r'^%s="[^"]*"' % re.escape(variable),
                                 '%s="%s"' % (variable, value), content, flags=re.MULTILINE)
        if count == 0:
            if not updated.endswith("\n"):
                updated += "\n"
            updated += '%s="%s"\n' % (variable, value)
        return updated

    def _write_config_sh_text(self, config_sh_path: str, content: str) -> None:
        directory = os.path.dirname(os.path.abspath(config_sh_path))
        descriptor, tmp_path = tempfile.mkstemp(dir=directory, prefix=".config_sh_")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.replace(tmp_path, config_sh_path)
        except OSError as error:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise ValueError(f"No se pudo escribir config.sh: {error}")

    def _rewrite_servers(self, servers: list, config_sh_path: str = None) -> list:
        path = self._resolve_config_sh_path(config_sh_path)
        content = self._read_config_sh_text(path)
        self._write_config_sh_text(path, self._replace_servers_block(content, servers))
        logger.info(f"Servidores actualizados en {path}: {len(servers)}")
        return servers

    def current_config_sh_servers(self, config_sh_path: str = None) -> list:
        """Lista actual de servidores parseada desde config.sh."""
        path = self._resolve_config_sh_path(config_sh_path)
        return self.load_servers_from_config_sh(path)["servers"]

    def add_server_to_config_sh(self, entry: Dict[str, str], config_sh_path: str = None) -> Dict[str, str]:
        """Agregar un servidor a config.sh. Lanza ValueError si no es válido o duplica alias."""
        servers = self.current_config_sh_servers(config_sh_path)
        clean = self.validate_server_fields(
            entry.get("env", ""), entry.get("alias", ""), entry.get("host", ""),
            entry.get("database", ""), entry.get("subscription", ""),
            entry.get("resource_group", ""),
            taken_aliases=[s["alias"] for s in servers])
        servers.append(clean)
        self._rewrite_servers(servers, config_sh_path)
        return clean

    def update_server_in_config_sh(self, old_alias: str, entry: Dict[str, str],
                                   config_sh_path: str = None) -> Dict[str, str]:
        """Actualizar un servidor existente (permite renombrar)."""
        servers = self.current_config_sh_servers(config_sh_path)
        index = next((i for i, s in enumerate(servers)
                      if s["alias"].casefold() == str(old_alias).casefold()), None)
        if index is None:
            raise ValueError(f"Servidor no encontrado: {old_alias!r}.")
        clean = self.validate_server_fields(
            entry.get("env", ""), entry.get("alias", ""), entry.get("host", ""),
            entry.get("database", ""), entry.get("subscription", ""),
            entry.get("resource_group", ""),
            taken_aliases=[s["alias"] for s in servers],
            current_alias=servers[index]["alias"])
        servers[index] = clean
        self._rewrite_servers(servers, config_sh_path)
        return clean

    def remove_server_from_config_sh(self, alias: str, config_sh_path: str = None) -> Dict[str, str]:
        """Eliminar un servidor de config.sh. Retorna el eliminado."""
        servers = self.current_config_sh_servers(config_sh_path)
        index = next((i for i, s in enumerate(servers)
                      if s["alias"].casefold() == str(alias).casefold()), None)
        if index is None:
            raise ValueError(f"Servidor no encontrado: {alias!r}.")
        removed = servers.pop(index)
        self._rewrite_servers(servers, config_sh_path)
        return removed

    def set_default_server_in_config_sh(self, alias: str, database: str = None,
                                        config_sh_path: str = None) -> Dict[str, str]:
        """Marcar un servidor como predeterminado en config.sh."""
        servers = self.current_config_sh_servers(config_sh_path)
        match = next((s for s in servers
                      if s["alias"].casefold() == str(alias).casefold()), None)
        if match is None:
            raise ValueError(f"Servidor no encontrado: {alias!r}.")
        clean_db = self._check_shell_safe(
            match["database"] if database is None else database, "Base de datos")
        if not clean_db:
            raise ValueError("Base de datos vacía.")
        path = self._resolve_config_sh_path(config_sh_path)
        content = self._read_config_sh_text(path)
        content = self._replace_default(content, "DEFAULT_SERVER_ALIAS", match["alias"])
        content = self._replace_default(content, "DEFAULT_DATABASE", clean_db)
        self._write_config_sh_text(path, content)
        logger.info(f"Predeterminado en {path}: {match['alias']}")
        return {"alias": match["alias"], "database": clean_db}


# Instancia global perezosa: no toca el disco al importar (los tests y el
# arranque con rutas explícitas no deben crear la carpeta de datos real).
from datetime import datetime
_config_manager = None


def _get_manager() -> "ConfigManager":
    global _config_manager
    if _config_manager is None:
        _config_manager = ConfigManager()
    return _config_manager


def get(key: str, default: Any = None) -> Any:
    """Interfaz para Swift"""
    return _get_manager().get(key, default)


def set(key: str, value: Any) -> bool:
    """Interfaz para Swift"""
    return _get_manager().set(key, value)


def add_project(name: str, description: str, servers: list = None) -> bool:
    """Interfaz para Swift"""
    return _get_manager().add_project(name, description, servers)


if __name__ == "__main__":
    # Test
    config = ConfigManager()
    print(f"Config: {config.config}")
