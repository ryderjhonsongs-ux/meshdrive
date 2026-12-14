import json
import os
import platform
import shutil
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict
import httpx
from .storage import LocalStorage

UDP_PORT = 45678
HTTP_PORT = 8765

class MeshNetwork:
    def __init__(self, storage: LocalStorage, http_port: int = HTTP_PORT):
        self.storage = storage
        self.http_port = http_port
        self.node_id = f"{platform.node() or 'android'}-{os.getpid()}"
        self.arch = platform.machine()
        self.peers: Dict[str, dict] = {}
        self._running = False
        self._lock = threading.Lock()

    def _get_free_gb(self) -> float:
        _, _, free = shutil.disk_usage(self.storage.shared_dir)
        return round(free / (1024 ** 3), 2)

    def _udp_broadcaster(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        while self._running:
            payload = json.dumps({
                "magic": "MESHDRIVE_V1",
                "node_id": self.node_id,
                "arch": self.arch,
                "port": self.http_port,
                "free_gb": self._get_free_gb()
            }).encode("utf-8")
            try:
                sock.sendto(payload, ("255.255.255.255", UDP_PORT))
            except OSError:
                pass
            time.sleep(2)
        sock.close()

    def _udp_listener(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", UDP_PORT))
        sock.settimeout(1.0)
        while self._running:
            try:
                data, addr = sock.recvfrom(4096)
                msg = json.loads(data.decode("utf-8"))
                if msg.get("magic") == "MESHDRIVE_V1" and msg.get("node_id") != self.node_id:
                    ip = addr[0]
                    with self._lock:
                        self.peers[msg["node_id"]] = {
                            "ip": ip,
                            "port": msg["port"],
                            "arch": msg["arch"],
                            "free_gb": msg["free_gb"],
                            "last_seen": time.time()
                        }
            except socket.timeout:
                continue
            except Exception:
                pass
        sock.close()

    def _start_http_server(self):
        storage_ref = self.storage
        net_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass  # Silenciar logs HTTP para no ensuciar la consola

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/index":
                    files = storage_ref.scan()
                    body = json.dumps({
                        "node_id": net_ref.node_id,
                        "arch": net_ref.arch,
                        "free_gb": net_ref._get_free_gb(),
                        "files": files
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)

                elif parsed.path == "/file":
                    qs = urllib.parse.parse_qs(parsed.query)
                    rel_path = qs.get("path", [None])[0]
                    if not rel_path:
                        self.send_error(400, "Falta parametro path")
                        return
                    target = (storage_ref.shared_dir / rel_path).resolve()
                    # Seguridad: evitar path traversal fuera de mesh_shared
                    if not str(target).startswith(str(storage_ref.shared_dir)) or not target.is_file():
                        self.send_error(404, "Archivo no encontrado")
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(target.stat().st_size))
                    self.end_headers()
                    with open(target, "rb") as f:
                        while chunk := f.read(65536):
                            self.wfile.write(chunk)
                else:
                    self.send_error(404)

        server = ThreadingHTTPServer(("0.0.0.0", self.http_port), Handler)
        server.timeout = 1.0
        while self._running:
            server.handle_request()
        server.server_close()

    def start(self):
        self._running = True
        threading.Thread(target=self._udp_broadcaster, daemon=True).start()
        threading.Thread(target=self._udp_listener, daemon=True).start()
        threading.Thread(target=self._start_http_server, daemon=True).start()

    def stop(self):
        self._running = False

    def get_active_peers(self) -> Dict[str, dict]:
        now = time.time()
        with self._lock:
            self.peers = {k: v for k, v in self.peers.items() if now - v["last_seen"] < 8}
            return dict(self.peers)

    def fetch_peer_index(self, ip: str, port: int = HTTP_PORT) -> dict:
        r = httpx.get(f"http://{ip}:{port}/index", timeout=3.0)
        r.raise_for_status()
        return r.json()

    def download_file(self, ip: str, rel_path: str, port: int = HTTP_PORT) -> Path:
        dest = (self.storage.shared_dir / rel_path).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        url = f"http://{ip}:{port}/file"
        with httpx.stream("GET", url, params={"path": rel_path}, timeout=10.0) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_bytes(chunk_size=65536):
                    f.write(chunk)
        self.storage.scan()
        return dest
