#!/usr/bin/env python3
"""
Script para inicializar configuración - Lee config.sh y genera config.json
"""
import json
import os
import re
import sys
from pathlib import Path
from typing import List, Dict, Any
import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class ConfigInitializer:
    """Inicializa la configuración leyendo config.sh"""
    
    def __init__(self):
        self.base_path = Path(__file__).parent.parent
        self.config_sh_path = self.base_path / "config" / "config.sh"
        try:
            from app_paths import resolve_data_dir
            self.config_dir = Path(resolve_data_dir())
        except ImportError:
            self.config_dir = Path.home() / ".config" / "sqlplanlab"
        self.config_json_path = self.config_dir / "config.json"
        
    def parse_config_sh(self) -> List[Dict[str, str]]:
        """Parsea config.sh y extrae los servidores"""
        servers = []
        
        if not self.config_sh_path.exists():
            logger.error(f"No se encontró config.sh en {self.config_sh_path}")
            return servers
        
        try:
            with open(self.config_sh_path, 'r') as f:
                content = f.read()
            
            # Buscar la sección SQL_SERVERS
            pattern = r'SQL_SERVERS=\((.*?)\)'
            match = re.search(pattern, content, re.DOTALL)
            
            if match:
                servers_block = match.group(1)
                # Buscar cada línea de servidor (comienza con ")
                server_lines = re.findall(r'"([^"]+)"', servers_block)
                
                for line in server_lines:
                    parts = line.split('|')
                    if len(parts) >= 6:
                        server = {
                            "environment": parts[0].strip(),
                            "name": parts[1].strip(),
                            "host": parts[2].strip(),
                            "defaultDatabase": parts[3].strip(),
                            "subscriptionId": parts[4].strip(),
                            "resourceGroup": parts[5].strip()
                        }
                        servers.append(server)
                        logger.info(f"✓ Servidor parseado: {server['environment']}|{server['name']}")
                    else:
                        logger.warning(f"⚠ Línea con formato incorrecto: {line}")
            
            logger.info(f"Total de servidores parseados: {len(servers)}")
            return servers
            
        except Exception as e:
            logger.error(f"Error al parsear config.sh: {str(e)}")
            return servers
    
    def create_config_json(self, servers: List[Dict[str, str]]) -> Dict[str, Any]:
        """Crea la estructura de config.json"""
        
        # Agrupar servidores por proyecto/grupo
        projects = {}
        
        for server in servers:
            # Usar el prefix como nombre de proyecto (ej: SFSC, CPGA)
            prefix = server['name'].split('-')[0]
            
            if prefix not in projects:
                projects[prefix] = {
                    "id": prefix,
                    "name": f"{prefix} Project",
                    "description": f"Proyecto {prefix}",
                    "created": "2026-01-01",
                    "servers": []
                }
            
            server_obj = {
                "id": server['name'],
                "name": server['name'],
                "environment": server['environment'],
                "host": server['host'],
                "databases": [server['defaultDatabase']],
                "subscriptionId": server['subscriptionId'],
                "resourceGroup": server['resourceGroup'],
                "requiresConfirmation": server['environment'] == 'PROD',
                "timeout": 30,
                "isFavorite": False,
                "isConnected": False
            }
            
            projects[prefix]['servers'].append(server_obj)
        
        config = {
            "version": "1.0",
            "defaultProject": "SFSC",
            "projects": list(projects.values())
        }
        
        return config
    
    def save_config(self, config: Dict[str, Any]) -> bool:
        """Guarda la configuración en JSON"""
        try:
            # Crear directorio si no existe
            self.config_dir.mkdir(parents=True, exist_ok=True)
            
            # Guardar con formato legible
            with open(self.config_json_path, 'w') as f:
                json.dump(config, f, indent=2, ensure_ascii=False)
            
            logger.info(f"✓ Configuración guardada en: {self.config_json_path}")
            return True
            
        except Exception as e:
            logger.error(f"Error guardando config.json: {str(e)}")
            return False
    
    def initialize(self) -> bool:
        """Ejecuta el flujo completo de inicialización"""
        logger.info("=" * 60)
        logger.info("Inicializando SQLPlanLab Configuration")
        logger.info("=" * 60)
        
        # Parsear config.sh
        servers = self.parse_config_sh()
        if not servers:
            logger.error("No se pudieron parsear servidores de config.sh")
            return False
        
        # Crear estructura JSON
        config = self.create_config_json(servers)
        
        # Guardar configuración
        if self.save_config(config):
            logger.info("=" * 60)
            logger.info("✓ Inicialización completada exitosamente")
            logger.info(f"Servidores cargados: {len(servers)}")
            logger.info(f"Proyectos creados: {len(config['projects'])}")
            logger.info("=" * 60)
            return True
        
        return False


def main():
    """Punto de entrada"""
    initializer = ConfigInitializer()
    success = initializer.initialize()
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
