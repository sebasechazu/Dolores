"""Historial de conversaciones: un resumen por proyecto, en memoria/historial/<project_id>.md.

Cada conversación que se cierra deja un resumen corto de lo que se decidió y quedó pendiente.
El archivo es de un solo proyecto y nunca se mezcla con el de otro: por eso el project_id se
valida antes de armar la ruta. Un error de disco no puede romper el cierre de la sesión, así que
las funciones devuelven "error" en vez de levantar.
"""
from __future__ import annotations

import os
import re
import threading
from datetime import datetime
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "memoria" / "historial"
DIR = Path(os.getenv("DOLORES_HISTORIAL", DEFAULT_DIR))
MAX_CHARS = 1200
ENTRY = re.compile(r"^## ")
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]+$")  # nada de separadores ni rutas
_lock = threading.Lock()


def _path(project_id: str) -> Path | None:
    """Ruta del archivo del proyecto, o None si el id no es confiable."""
    name = str(project_id or "").strip()
    if not name or not _VALID_ID.match(name) or name in (".", ".."):
        return None
    candidate = (DIR / f"{name}.md").resolve()
    try:  # cinturón: el id ya está filtrado, pero la ruta final se comprueba igual
        candidate.relative_to(DIR.resolve())
    except (ValueError, OSError):
        return None
    return candidate


def _entries(text: str) -> list[str]:
    """Bloques del archivo que empiezan con '## ' (uno por conversación cerrada)."""
    blocks, current = [], None
    for line in text.splitlines():
        if line.startswith("## "):
            if current:
                blocks.append(current)
            current = [line]
        elif current is not None:
            current.append(line)
    if current:
        blocks.append(current)
    return ["\n".join(b).strip("\n") for b in blocks if any(l.strip() for l in b[1:])]


def append(project_id: str, resumen: str) -> str:
    """Agrega el resumen de la conversación al historial del proyecto. 'vacío' si no hay nada."""
    text = " ".join(str(resumen or "").split())[:MAX_CHARS]
    if not text:
        return "vacío"
    path = _path(project_id)
    if path is None:
        return "error"
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    with _lock:
        try:
            DIR.mkdir(parents=True, exist_ok=True)
            if path.exists():
                current = path.read_text(encoding="utf-8").rstrip("\n")
            else:
                current = f"# Historial de {str(project_id).strip()}\n\n_Un resumen por conversación cerrada._"
            path.write_text(f"{current}\n\n## {stamp}\n\n> {text}\n", encoding="utf-8")
        except OSError:
            return "error"
    return "guardado"


def read(project_id: str, limit: int = 5) -> str:
    """Últimas `limit` entradas del proyecto, o "Sin historial."."""
    path = _path(project_id)
    if path is None:
        return "Sin historial."
    with _lock:
        try:
            if not path.exists():
                return "Sin historial."
            blocks = _entries(path.read_text(encoding="utf-8"))
        except OSError:
            return "Sin historial."
    if not blocks:
        return "Sin historial."
    if not isinstance(limit, int) or limit <= 0:
        limit = 5
    return "\n\n".join(blocks[-limit:])
