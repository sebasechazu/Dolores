"""El resumen del día (dolores/briefing.py): "resumen del día" y Dolores junta lo que ya sabe, sin IA.

Fecha, clima, agenda de Google, mails importantes, tareas pendientes, recordatorios y dólar. Cada parte es opcional: la que
no está disponible (sin Google, sin ciudad configurada, sin red) se salta y el resto sale igual. Devuelve frases cortas,
una por parte, para decirlas una tras otra sin pasar el tope de palabras de la voz.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable

from . import google, recordatorios, vivo


def _seguro(nombre: str, hacer: Callable[[], str]) -> str:
    try:
        return (hacer() or "").strip()
    except Exception as exc:  # noqa: BLE001 — una parte caída no tira el resumen
        print(f"[resumen] {nombre}: {type(exc).__name__}: {exc}", flush=True)
        return ""


def _dato(funcion, *args) -> str:
    d = funcion(*args)
    return d.hablado if getattr(d, "ok", False) else ""


def _mails() -> str:
    n = len(google.buscar("is:unread is:important newer_than:2d", google.MAX_RESULTADOS))
    return f"Tenés {n} mail{'s' if n != 1 else ''} importante{'s' if n != 1 else ''} sin leer." if n else ""


def _tareas() -> str:
    if not google.tiene_permiso("tasks"):
        return ""
    ts = google.tareas()
    return "Tareas pendientes: " + google.texto_tareas(ts) if ts else ""


def _agenda() -> str:
    desde, hasta = google.rango_dia("hoy")
    evs = google.eventos(desde, hasta)
    return "Hoy: " + google.texto_agenda(evs) if evs else "No tenés nada agendado hoy."


def _recordatorios() -> str:
    return recordatorios.resumen_para_voz() if recordatorios.pendientes() else ""


def armar_sync() -> list[str]:
    """Las frases del resumen, en orden. Bloquea (red): llamar con to_thread."""
    partes = [("fecha", lambda: _dato(vivo.fecha)), ("clima", lambda: _dato(vivo.clima))]
    if google.disponible():
        partes += [("agenda", _agenda), ("mails", _mails), ("tareas", _tareas)]
    partes += [("recordatorios", _recordatorios), ("dolar", lambda: _dato(vivo.dolar))]
    return [t for t in (_seguro(n, f) for n, f in partes) if t]


async def armar() -> list[str]:
    return await asyncio.to_thread(armar_sync)
