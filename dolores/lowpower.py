"""Modo bajo consumo: Dolores piensa con MiniMax (M Plan) en vez de Claude (suscripción Pro).

Es un estado de proceso, no una sesión: se activa y se apaga por voz. El flag en memoria/
sobrevive a los reinicios, así que un reinicio no lo apaga solo. El orbe se pinta de azul.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

# El flag vive con la memoria de Dolores: existe = modo activo. DOLORES_LOWPOWER lo mueve (autotest).
FLAG = Path(os.getenv(
    "DOLORES_LOWPOWER", Path(__file__).resolve().parent.parent / "memoria" / "lowpower.flag"))

_lock = threading.Lock()


def is_on() -> bool:
    with _lock:
        return FLAG.exists()


def set(on: bool) -> bool:
    """Enciende o apaga el modo y devuelve cómo quedó (el disco manda: si no se pudo escribir, no cambia)."""
    with _lock:
        try:
            if on:
                FLAG.parent.mkdir(parents=True, exist_ok=True)
                FLAG.write_text("1\n", encoding="utf-8")
            elif FLAG.exists():
                FLAG.unlink()
        except OSError:
            pass
    return is_on()
