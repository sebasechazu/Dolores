"""Registro unificado: todo lo que Dolores imprime con `[etiqueta] mensaje` queda también en ~/.dolores/dolores.log.

El código reporta sus fallos con print("[modulo] ...", flush=True) (más de sesenta lugares). En vez de tocar cada uno,
`instalar()` duplica stdout y stderr hacia un archivo con rotación: la terminal se pierde al hacer scroll y el archivo
no. No cambia lo que se ve en la consola.
"""
from __future__ import annotations

import io
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .project_manager import DOLORES_HOME

LOG = DOLORES_HOME / "dolores.log"
MAX_BYTES = 2_000_000
COPIAS = 3
_instalado = False


class _Duplicador(io.TextIOBase):
    """Escribe en el flujo original y, línea completa por línea completa, en el logger."""

    def __init__(self, original, logger: logging.Logger, nivel: int):
        self._original, self._logger, self._nivel, self._resto = original, logger, nivel, ""

    def write(self, texto: str) -> int:
        try:
            self._original.write(texto)
        except Exception:  # noqa: BLE001 — una consola cerrada o con otra codificación no puede tumbar a Dolores
            pass
        self._resto += texto
        *lineas, self._resto = self._resto.split("\n")
        for linea in lineas:
            if linea.strip():
                try:
                    self._logger.log(self._nivel, linea.rstrip())
                except Exception:  # noqa: BLE001
                    pass
        return len(texto)

    def flush(self) -> None:
        try:
            self._original.flush()
        except Exception:  # noqa: BLE001
            pass

    def __getattr__(self, nombre):  # encoding, isatty, fileno…: lo que no es nuestro lo contesta el flujo original
        return getattr(self._original, nombre)


def instalar(ruta: Path | None = None) -> bool:
    """Empieza a duplicar stdout/stderr al archivo. Idempotente; devuelve False si no pudo (el registro es un extra)."""
    global _instalado
    if _instalado:
        return True
    try:
        ruta = ruta or LOG
        ruta.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(ruta, maxBytes=MAX_BYTES, backupCount=COPIAS, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        logger = logging.getLogger("dolores.registro")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        logger.addHandler(handler)
        sys.stdout = _Duplicador(sys.stdout, logger, logging.INFO)
        sys.stderr = _Duplicador(sys.stderr, logger, logging.ERROR)
        _instalado = True
        return True
    except Exception:  # noqa: BLE001
        return False
