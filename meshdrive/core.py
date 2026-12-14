import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Dict, List, Optional
from .network import MeshNetwork
from .storage import LocalStorage

class MeshDrive:
    def __init__(self, shared_dir: str = "~/mesh_shared", port: int = 8765, min_free_gb: float = 1.0):
        self.storage = LocalStorage(os.path.expanduser(shared_dir))
        self.network = MeshNetwork(self.storage, http_port=port)
        self.min_free_bytes = int(min_free_gb * (1024 ** 3))

    def start(self):
        self.storage.scan()
        self.network.start()

    def stop(self):
        self.network.stop()

    def get_global_index(self) -> List[Dict]:
        """Combina los archivos locales con los de todos los nodos activos en la red."""
        catalog: Dict[str, Dict] = {}

        # 1. Archivos que ya están físicamente aquí
        for f in self.storage.scan():
            catalog[f["rel_path"]] = {
                **f,
                "location": "LOCAL",
                "peer_ip": "127.0.0.1",
                "peer_port": self.network.http_port
            }

        # 2. Consultar índice de cada vecino conectado
        for pid, peer in self.network.get_active_peers().items():
            try:
                data = self.network.fetch_peer_index(peer["ip"], peer["port"])
                for f in data.get("files", []):
                    rel = f["rel_path"]
                    if rel not in catalog:
                        catalog[rel] = {
                            **f,
                            "is_local": 0,
                            "location": pid,
                            "peer_ip": peer["ip"],
                            "peer_port": peer["port"]
                        }
            except Exception:
                continue

        return list(catalog.values())

    def _evict_cache_if_needed(self, required_bytes: int):
        """Borra archivos descargados (cacheados) más antiguos si falta espacio libre."""
        _, _, free = shutil.disk_usage(self.storage.shared_dir)
        if free - required_bytes >= self.min_free_bytes:
            return

        with sqlite3.connect(self.storage.db_path) as conn:
            # Solo borramos archivos que fueron traídos de otro nodo (is_cached = 1)
            rows = conn.execute(
                "SELECT rel_path, size FROM files WHERE is_local = 1 ORDER BY last_accessed ASC"
            ).fetchall()

            for rel_path, size in rows:
                target = self.storage.shared_dir / rel_path
                if target.exists():
                    target.unlink()
                    conn.execute("DELETE FROM files WHERE rel_path = ?", (rel_path,))
                    free += size
                    if free - required_bytes >= self.min_free_bytes:
                        break
            conn.commit()

    def open_file(self, rel_path: str) -> Path:
        """Abre un archivo: si es local lo entrega; si es remoto, lo descarga bajo demanda."""
        local_target = (self.storage.shared_dir / rel_path).resolve()
        if local_target.is_file():
            self._touch_access(rel_path)
            return local_target

        # Buscar en qué nodo de la malla está el archivo
        for item in self.get_global_index():
            if item["rel_path"] == rel_path and item["location"] != "LOCAL":
                self._evict_cache_if_needed(item["size"])
                downloaded = self.network.download_file(
                    ip=item["peer_ip"],
                    rel_path=rel_path,
                    port=item["peer_port"]
                )
                self._touch_access(rel_path)
                return downloaded

        raise FileNotFoundError(f"'{rel_path}' no existe en ningún nodo activo de la malla.")

    def _touch_access(self, rel_path: str):
        with sqlite3.connect(self.storage.db_path) as conn:
            conn.execute(
                "UPDATE files SET last_accessed = ? WHERE rel_path = ?",
                (time.time(), rel_path)
            )
            conn.commit()
