"""Escritura atómica de archivos: un corte de luz o un cierre a mitad de escritura no deja un archivo a medias.

Se escribe en un archivo temporal de la misma carpeta y se reemplaza con os.replace (atómico en Windows y en POSIX).
Sirve para lo que, si queda truncado, rompe el arranque o hace perder datos: el registro de proyectos, la memoria, el
token de Google, los recordatorios y el agents.md de cada proyecto.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def escribir_texto(ruta: Path | str, texto: str, encoding: str = "utf-8") -> None:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=ruta.name + ".", suffix=".tmp", dir=str(ruta.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:  # newline por defecto: igual que Path.write_text
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, ruta)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
