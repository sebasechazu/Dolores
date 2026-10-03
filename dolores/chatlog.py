"""Registro de la conversación en disco: logs/conversations.log.

Una línea por turno, con tabs como separador: timestamp ISO, proyecto, quién habló y el texto.
El texto se aplana a una sola línea para que el archivo se pueda parsear con un simple split.

El archivo se poda solo: cuando pasa MAX_BYTES se conserva solo la mitad más reciente, siempre
por líneas completas.
"""
from __future__ import annotations

import time
from pathlib import Path

MAX_BYTES = 5 * 1024 * 1024  # 5 MB
KEEP_RATIO = 0.5  # al podar queda la mitad más reciente
LOG_PATH = Path(__file__).resolve().parent.parent / "logs" / "conversations.log"


def _una_linea(text: str) -> str:
    """El texto en una sola línea: sin tabs ni saltos, que son los separadores del formato."""
    return " ".join(text.replace("\t", " ").replace("\r", " ").replace("\n", " ").split())


def _prune(path: Path = LOG_PATH) -> None:
    """Si el log pasó MAX_BYTES, truncarlo dejando el último KEEP_RATIO por líneas completas."""
    try:
        size = path.stat().st_size
        if size <= MAX_BYTES:
            return
        with path.open("rb") as fh:  # binario: el corte es por bytes, no por caracteres
            fh.seek(size - int(size * KEEP_RATIO))
            cola = fh.read()
        corte = cola.find(b"\n")  # lo que quedó arriba del primer salto es media línea: se descarta
        if corte == -1:
            contenido = b""
        else:
            contenido = cola[corte + 1:]
        path.write_bytes(contenido)
    except OSError:  # podar es mantenimiento: no puede romper el chat
        pass


def log_turn(project_id: str, who: str, text: str) -> None:
    """Appendea un turno al log y poda si hace falta. Loguear nunca puede romper el chat."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(f"{stamp}\t{project_id}\t{who}\t{_una_linea(text)}\n")
        _prune()
    except OSError:
        pass
