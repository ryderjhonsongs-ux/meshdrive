# MeshDrive

Motor ligero de almacenamiento distribuido P2P en red local para Python. Permite unir el espacio libre de múltiples dispositivos cercanos sin internet ni servidores externos.

## Instalación
```bash
pip install dist/meshdrive-1.0-py3-none-any.whl
```

## Uso rápido
- `meshdrive init`: Inicializa la carpeta compartida.
- `meshdrive scan`: Indexa los archivos locales con SHA-256 y SQLite.
- `meshdrive serve`: Enciende el nodo P2P y descubre vecinos en la red local.
- `meshdrive get <archivo>`: Descarga bajo demanda un archivo desde cualquier nodo activo.
