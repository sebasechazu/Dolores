"""Ver la pantalla (dolores/pantalla.py): captura el monitor principal y lee su texto con el OCR local.

Todo es local hasta el último paso: la captura no se guarda en disco y el OCR corre en esta PC (dolores/vision.py). Lo que
sale al modelo es solo el TEXTO leído, ya pasado por el filtro (claves y datos sensibles tapados) y marcado como dato no
confiable. Lo ve únicamente Claude: lo que hay en tu pantalla puede ser cualquier cosa (mails, chats, bancos).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from . import filtro, vision

MAX_CARACTERES = 6000


@dataclass
class Pantalla:
    ok: bool
    texto: str = ""  # listo para la IA: filtrado y marcado como dato no confiable
    error: str = ""  # una frase hablable


def capturar():
    """La imagen del monitor principal (Pillow). Lanza OSError si no hay pantalla que capturar."""
    from PIL import ImageGrab

    return ImageGrab.grab()


def leer_sync() -> Pantalla:
    """Captura y lee. Nunca lanza: un fallo vuelve como frase."""
    try:
        img = capturar()
    except Exception as exc:  # noqa: BLE001 — sin sesión gráfica, permisos, etc.
        print(f"[pantalla] no pude capturar: {type(exc).__name__}: {exc}", flush=True)
        return Pantalla(False, error="No pude capturar la pantalla.")
    lectura = vision.leer_imagen_sync(img)
    if not lectura.ok:
        return Pantalla(False, error=lectura.error or "No pude leer la pantalla.")
    if not lectura.texto.strip():
        return Pantalla(False, error="No encontré texto en la pantalla.")
    revision = filtro.revisar(lectura.texto[:MAX_CARACTERES])
    return Pantalla(True, filtro.marcar(revision, "la pantalla del dueño (leída con OCR)"))


async def leer() -> Pantalla:
    return await asyncio.to_thread(leer_sync)
