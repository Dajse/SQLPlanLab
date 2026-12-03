"""
Cache Manager - Gestiona caché de resultados con TTL
"""
import pickle
import time
import os
import sys
from typing import Any, Optional, Dict
import json
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from app_paths import cache_dir as _default_cache_dir
except ImportError:
    _default_cache_dir = lambda data_dir=None: os.path.expanduser(
        os.path.join("~", ".config", "sqlplanlab", "cache"))

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class CacheManager:
    """Gestiona caché de resultados con tiempo de expiración"""
    
    def __init__(self, cache_dir: str = None):
        self.cache_dir = (os.path.expanduser(cache_dir)
                          if cache_dir else _default_cache_dir())
        os.makedirs(self.cache_dir, exist_ok=True)
        self.memory_cache: Dict[str, Dict[str, Any]] = {}
        logger.info(f"Cache manager initialized at {self.cache_dir}")
    
    def _get_cache_key(self, query: str, server: str, database: str) -> str:
        """Generar key de caché"""
        import hashlib
        key_str = f"{server}:{database}:{query}"
        return hashlib.md5(key_str.encode()).hexdigest()
    
    def store_result(self, query: str, server: str, database: str, 
                     data: Any, ttl: int = 300):
        """Guardar resultado en caché"""
        key = self._get_cache_key(query, server, database)
        cache_data = {
            "data": data,
            "timestamp": time.time(),
            "ttl": ttl
        }
        
        # Guardar en memoria
        self.memory_cache[key] = cache_data
        
        # Guardar en disco
        try:
            cache_file = os.path.join(self.cache_dir, f"{key}.pkl")
            with open(cache_file, 'wb') as f:
                pickle.dump(cache_data, f)
            logger.debug(f"Result cached for key {key}")
        except Exception as e:
            logger.error(f"Error saving cache: {str(e)}")
    
    def get_result(self, query: str, server: str, database: str) -> Optional[Any]:
        """Obtener resultado del caché"""
        key = self._get_cache_key(query, server, database)
        
        # Intentar obtener de memoria primero
        if key in self.memory_cache:
            cache_data = self.memory_cache[key]
            age = time.time() - cache_data["timestamp"]
            
            if age <= cache_data["ttl"]:
                logger.debug(f"Cache hit for key {key} (age: {age:.1f}s)")
                return cache_data["data"]
            else:
                del self.memory_cache[key]
        
        # Intentar obtener de disco
        cache_file = os.path.join(self.cache_dir, f"{key}.pkl")
        if os.path.exists(cache_file):
            try:
                with open(cache_file, 'rb') as f:
                    cache_data = pickle.load(f)
                
                age = time.time() - cache_data["timestamp"]
                if age <= cache_data["ttl"]:
                    self.memory_cache[key] = cache_data
                    logger.debug(f"Cache hit from disk for key {key}")
                    return cache_data["data"]
                else:
                    os.remove(cache_file)
                    logger.debug(f"Cache expired for key {key}")
            except Exception as e:
                logger.error(f"Error loading cache: {str(e)}")
        
        logger.debug(f"Cache miss for key {key}")
        return None
    
    def invalidate_cache(self, query: str = None, server: str = None, database: str = None):
        """Invalidar caché"""
        if query and server and database:
            key = self._get_cache_key(query, server, database)
            if key in self.memory_cache:
                del self.memory_cache[key]
            
            cache_file = os.path.join(self.cache_dir, f"{key}.pkl")
            if os.path.exists(cache_file):
                os.remove(cache_file)
            
            logger.info(f"Cache invalidated for key {key}")
        else:
            # Limpiar todo
            self.memory_cache.clear()
            for file in os.listdir(self.cache_dir):
                if file.endswith('.pkl'):
                    os.remove(os.path.join(self.cache_dir, file))
            logger.info("All cache cleared")
    
    def clear_expired(self) -> int:
        """Limpiar caché expirada"""
        expired_count = 0
        
        # Limpiar memoria
        keys_to_delete = []
        for key, cache_data in self.memory_cache.items():
            age = time.time() - cache_data["timestamp"]
            if age > cache_data["ttl"]:
                keys_to_delete.append(key)
        
        for key in keys_to_delete:
            del self.memory_cache[key]
            expired_count += 1
        
        # Limpiar disco
        for file in os.listdir(self.cache_dir):
            if file.endswith('.pkl'):
                file_path = os.path.join(self.cache_dir, file)
                try:
                    with open(file_path, 'rb') as f:
                        cache_data = pickle.load(f)
                    
                    age = time.time() - cache_data["timestamp"]
                    if age > cache_data["ttl"]:
                        os.remove(file_path)
                        expired_count += 1
                except:
                    pass
        
        logger.info(f"Cleared {expired_count} expired cache entries")
        return expired_count
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Obtener estadísticas de caché"""
        return {
            "memory_entries": len(self.memory_cache),
            "disk_entries": len([f for f in os.listdir(self.cache_dir) if f.endswith('.pkl')]),
            "cache_dir": self.cache_dir
        }


# Instancia global
_cache_manager = CacheManager()


def store_result(query: str, server: str, database: str, data: Any, ttl: int = 300):
    """Interfaz para Swift"""
    _cache_manager.store_result(query, server, database, data, ttl)


def get_result(query: str, server: str, database: str) -> Optional[Any]:
    """Interfaz para Swift"""
    return _cache_manager.get_result(query, server, database)


def invalidate_cache(query: str = None, server: str = None, database: str = None):
    """Interfaz para Swift"""
    _cache_manager.invalidate_cache(query, server, database)


if __name__ == "__main__":
    # Test
    manager = CacheManager()
    manager.store_result("SELECT * FROM users", "server1", "db1", {"test": "data"}, ttl=60)
    result = manager.get_result("SELECT * FROM users", "server1", "db1")
    print(f"Cached result: {result}")
