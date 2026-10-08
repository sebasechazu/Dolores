"""Temporizadores y pomodoro (dolores/temporizadores.py), sobre los recordatorios.

Un temporizador no necesita IA ni reloj propio: es un recordatorio que vence dentro de N minutos. El vigía de app.py
ya los dice a la hora (también si Dolores se reinició en el medio, porque viven en memoria/recordatorios.json).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import recordatorios

_DURACION = re.compile(
    rf"\b(?P<n>{recordatorios._N})\s*(?P<u>minutos?|min|mins|horas?|hs?|segundos?|seg|segs)\b|\b(?P<media>media\s+hora)\b")
MAX_MINUTOS = 12 * 60


def duracion(texto: str) -> int | None:
    """Los minutos de "25 minutos", "una hora", "media hora", "dos horas" (segundos suben a 1 minuto); None si no hay."""
    t = recordatorios._fold(texto)
    m = _DURACION.search(t)
    if not m:
        return None
    if m.group("media"):
        return 30
    n, u = recordatorios._num(m.group("n")), m.group("u")
    if n <= 0:
        return None
    minutos = n * 60 if u.startswith(("hora", "h")) else (1 if u.startswith("seg") else n)
    return max(1, min(minutos, MAX_MINUTOS))


# Los textos con los que se guardan sus avisos: cancelar borra solo estos, no un recordatorio tuyo que diga "Terminó el…"
PREFIJOS_AVISO = ("Terminó el temporizador de", "Terminó el pomodoro:", "Terminó el descanso:")


def cancelar() -> int:
    """Borra los temporizadores y pomodoros pendientes. Devuelve cuántos."""
    return sum(recordatorios.borrar(prefijo) for prefijo in PREFIJOS_AVISO)


def _hablada(minutos: int) -> str:
    if minutos % 60 == 0:
        h = minutos // 60
        return f"{h} hora{'s' if h != 1 else ''}"
    if minutos > 60:
        return f"{minutos // 60} h {minutos % 60} min"
    return f"{minutos} minuto{'s' if minutos != 1 else ''}"


def crear(minutos: int, etiqueta: str = "", ahora: datetime | None = None) -> str:
    """Programa el aviso y devuelve la frase para decir. `etiqueta` es para qué es ("la pasta")."""
    ahora = ahora or datetime.now()
    etiqueta = " ".join((etiqueta or "").split())
    texto = f"Terminó el temporizador de {_hablada(minutos)}" + (f": {etiqueta}" if etiqueta else "")
    recordatorios.crear(ahora + timedelta(minutes=minutos), texto)
    return f"Listo, {_hablada(minutos)}" + (f" para {etiqueta}." if etiqueta else ".")


def pomodoro(trabajo: int = 25, descanso: int = 5, ahora: datetime | None = None) -> str:
    """Un bloque de trabajo y su descanso: dos avisos."""
    ahora = ahora or datetime.now()
    recordatorios.crear(ahora + timedelta(minutes=trabajo), f"Terminó el pomodoro: descansá {descanso} minutos")
    recordatorios.crear(ahora + timedelta(minutes=trabajo + descanso), "Terminó el descanso: a trabajar")
    return f"Pomodoro: {trabajo} minutos de trabajo y {descanso} de descanso."
