import argparse
import os
import platform
import shutil
import time
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from . import __version__
from .core import MeshDrive
from .network import HTTP_PORT
from .storage import LocalStorage

console = Console()

def get_storage_info(path: str):
    total, used, free = shutil.disk_usage(path)
    gb = 1024 ** 3
    return total / gb, used / gb, free / gb

def cmd_init(args):
    storage = LocalStorage(args.dir)
    total, used, free = get_storage_info(str(storage.shared_dir))
    console.print(Panel.fit(
        f"[bold green]Nodo MeshDrive inicializado[/bold green]\n"
        f"[cyan]Carpeta compartida:[/cyan] {storage.shared_dir}\n"
        f"[cyan]Arquitectura:[/cyan] {platform.machine()} ({platform.system()})\n"
        f"[cyan]Espacio libre aportado:[/cyan] {free:.2f} GB / {total:.2f} GB",
        title=f"MeshDrive v{__version__}"
    ))

def cmd_status(args):
    total, used, free = get_storage_info(args.dir)
    table = Table(title="Estado de la Red MeshDrive (Local)")
    table.add_column("Nodo", style="cyan")
    table.add_column("Arquitectura", style="magenta")
    table.add_column("Espacio Libre", style="green")
    table.add_column("Estado", style="bold yellow")

    table.add_row(
        platform.node() or "Este dispositivo",
        platform.machine(),
        f"{free:.2f} GB",
        "Activo (Local)"
    )
    console.print(table)

def cmd_scan(args):
    storage = LocalStorage(args.dir)
    files = storage.scan()
    table = Table(title=f"Índice Local ({len(files)} archivos)")
    table.add_column("Archivo", style="cyan")
    table.add_column("Tamaño", style="green")
    table.add_column("SHA-256 (Corto)", style="yellow")

    for f in files:
        size_kb = f["size"] / 1024
        table.add_row(f["rel_path"], f"{size_kb:.1f} KB", f["sha256"][:12] + "...")
    console.print(table)

def cmd_serve(args):
    mesh = MeshDrive(shared_dir=args.dir, port=args.port)
    mesh.start()

    def build_dashboard():
        peers = mesh.network.get_active_peers()
        _, _, local_free = get_storage_info(str(mesh.storage.shared_dir))
        total_mesh_gb = local_free + sum(p["free_gb"] for p in peers.values())

        table = Table(title=f"MeshDrive P2P Activo (Puerto {args.port}) | Espacio Total Malla: {total_mesh_gb:.2f} GB")
        table.add_column("ID Nodo", style="cyan")
        table.add_column("IP Local", style="blue")
        table.add_column("Arquitectura", style="magenta")
        table.add_column("Espacio Libre", style="green")

        table.add_row(f"{mesh.network.node_id} (Tú)", "127.0.0.1", mesh.network.arch, f"{local_free:.2f} GB")
        for pid, info in peers.items():
            table.add_row(pid, info["ip"], info["arch"], f"{info['free_gb']:.2f} GB")
        return table

    console.print("[bold green]Buscando nodos en la red local... (Presiona Ctrl+C para salir)[/bold green]")
    try:
        with Live(build_dashboard(), refresh_per_second=1) as live:
            while True:
                time.sleep(1)
                live.update(build_dashboard())
    except KeyboardInterrupt:
        mesh.stop()
        console.print("\n[yellow]Nodo detenido.[/yellow]")

def cmd_get(args):
    mesh = MeshDrive(shared_dir=args.dir, port=args.port)
    mesh.start()
    console.print("[cyan]Escuchando nodos en la malla (3s)...[/cyan]")
    time.sleep(3)
    try:
        path = mesh.open_file(args.file)
        console.print(f"[bold green]Archivo listo en:[/bold green] {path}")
    except FileNotFoundError as e:
        console.print(f"[bold red]Error:[/bold red] {e}")
    finally:
        mesh.stop()

def main():
    default_dir = os.path.expanduser("~/mesh_shared")
    parser = argparse.ArgumentParser(
        prog="meshdrive",
        description="Almacenamiento distribuido P2P offline en red local."
    )
    parser.add_argument("-v", "--version", action="version", version=f"meshdrive {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_init = subparsers.add_parser("init", help="Inicializa una carpeta como nodo compartido")
    p_init.add_argument("--dir", default=default_dir, help="Ruta de la carpeta a compartir")
    p_init.set_defaults(func=cmd_init)

    p_status = subparsers.add_parser("status", help="Muestra el espacio local")
    p_status.add_argument("--dir", default=default_dir, help="Ruta de la carpeta")
    p_status.set_defaults(func=cmd_status)

    p_scan = subparsers.add_parser("scan", help="Escanea e indexa los archivos locales")
    p_scan.add_argument("--dir", default=default_dir, help="Carpeta a escanear")
    p_scan.set_defaults(func=cmd_scan)

    p_serve = subparsers.add_parser("serve", help="Enciende el nodo P2P y busca vecinos en LAN")
    p_serve.add_argument("--dir", default=default_dir, help="Carpeta compartida")
    p_serve.add_argument("--port", type=int, default=HTTP_PORT, help="Puerto HTTP local")
    p_serve.set_defaults(func=cmd_serve)

    p_get = subparsers.add_parser("get", help="Descarga un archivo desde cualquier nodo de la red")
    p_get.add_argument("file", help="Ruta relativa del archivo a traer (ej. prueba.txt)")
    p_get.add_argument("--dir", default=default_dir, help="Carpeta destino")
    p_get.add_argument("--port", type=int, default=HTTP_PORT, help="Puerto temporal")
    p_get.set_defaults(func=cmd_get)

    args = parser.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
