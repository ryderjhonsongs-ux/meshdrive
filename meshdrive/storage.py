import hashlib
import os
import sqlite3
import time
from pathlib import Path
from typing import Dict, List

class LocalStorage:
    def __init__(self, shared_dir: str = "./mesh_shared"):
        self.shared_dir = Path(shared_dir).resolve()
        self.shared_dir.mkdir(parents=True, exist_ok=True)
        self.meta_dir = self.shared_dir / ".meshdrive"
        self.meta_dir.mkdir(exist_ok=True)
        self.db_path = self.meta_dir / "index.db"
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS files (
                    rel_path TEXT PRIMARY KEY,
                    size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    mtime REAL NOT NULL,
                    is_local INTEGER DEFAULT 1,
                    last_accessed REAL NOT NULL
                )
            """)
            conn.commit()

    def _compute_sha256(self, file_path: Path) -> str:
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    def scan(self) -> List[Dict]:
        """Escanea la carpeta compartida y actualiza el índice SQLite."""
        found_paths = set()
        now = time.time()

        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()

            for root, dirs, files in os.walk(self.shared_dir):
                # Ignorar la carpeta interna .meshdrive
                if ".meshdrive" in dirs:
                    dirs.remove(".meshdrive")

                for filename in files:
                    full_path = Path(root) / filename
                    rel_path = full_path.relative_to(self.shared_dir).as_posix()
                    found_paths.add(rel_path)

                    stat = full_path.stat()
                    size = stat.st_size
                    mtime = stat.st_mtime

                    # Revisar si el archivo ya existe y no ha cambiado
                    cursor.execute("SELECT size, mtime, sha256 FROM files WHERE rel_path = ?", (rel_path,))
                    row = cursor.fetchone()

                    if row and row[0] == size and row[1] == mtime:
                        sha256 = row[2]
                    else:
                        sha256 = self._compute_sha256(full_path)

                    cursor.execute("""
                        INSERT INTO files (rel_path, size, sha256, mtime, is_local, last_accessed)
                        VALUES (?, ?, ?, ?, 1, ?)
                        ON CONFLICT(rel_path) DO UPDATE SET
                            size=excluded.size,
                            sha256=excluded.sha256,
                            mtime=excluded.mtime,
                            is_local=1,
                            last_accessed=excluded.last_accessed
                    """, (rel_path, size, sha256, mtime, now))

            # Eliminar del índice los archivos locales que fueron borrados del disco
            cursor.execute("SELECT rel_path FROM files WHERE is_local = 1")
            indexed_paths = {r[0] for r in cursor.fetchall()}
            for deleted in indexed_paths - found_paths:
                cursor.execute("DELETE FROM files WHERE rel_path = ?", (deleted,))

            conn.commit()
        return self.list_files()

    def list_files(self) -> List[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT rel_path, size, sha256, is_local FROM files").fetchall()
            return [dict(r) for r in rows]
