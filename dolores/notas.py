"""Notas rápidas por voz (dolores/notas.py): "anotá…" las guarda con fecha y hora, sin IA.

Viven en memoria/notas/AAAA-MM.md (un archivo por mes, legible y editable a mano). memoria/ es privado: git lo ignora
y no sale de esta PC. Leerlas o buscarlas también es local; ninguna nota llega a un modelo salvo que se lo pidas.
"""
from __future__ import annotations

import re
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

from . import global_memory

DIR = global_memory.MEMORY_DIR / "notas"
MAX_CHARS = 2000
_lock = threading.Lock()
_LINEA = re.compile(r"^- (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) (.+)$")


def _norm(texto: str) -> str:
    plano = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))
    return re.sub(r"\W+", " ", plano).strip()


def anotar(texto: str, ahora: datetime | None = None) -> str:
    """Agrega la nota al archivo del mes. Lanza ValueError si viene vacía."""
    texto = " ".join((texto or "").split())[:MAX_CHARS]
    if not texto:
        raise ValueError("¿Qué anoto?")
    ahora = ahora or datetime.now()
    ruta = DIR / f"{ahora:%Y-%m}.md"
    with _lock:
        DIR.mkdir(parents=True, exist_ok=True)
        nuevo = not ruta.exists()
        with ruta.open("a", encoding="utf-8") as f:
            if nuevo:
                f.write(f"# Notas de {ahora:%Y-%m}\n\n")
            f.write(f"- {ahora:%Y-%m-%d %H:%M} {texto}\n")
    return "Anotado."


def _todas() -> list[tuple[str, str, str]]:
    """(fecha, hora, texto) de todas las notas, de la más vieja a la más nueva."""
    salida: list[tuple[str, str, str]] = []
    for ruta in sorted(Path(DIR).glob("*.md")) if DIR.exists() else []:
        try:
            for linea in ruta.read_text(encoding="utf-8").splitlines():
                if m := _LINEA.match(linea):
                    salida.append(m.groups())
        except OSError:
            continue
    return salida


def _hablada(nota: tuple[str, str, str], ahora: datetime | None = None) -> str:
    fecha, hora, texto = nota
    hoy = (ahora or datetime.now()).date().isoformat()
    cuando = "hoy" if fecha == hoy else f"el {fecha[8:]}/{fecha[5:7]}"
    return f"{cuando} a las {hora}: {texto}"


def ultimas(n: int = 3) -> str:
    """Las últimas n notas en una frase para decir."""
    notas = _todas()[-n:]
    if not notas:
        return "No tenés notas todavía."
    return " ".join(_hablada(x) + "." for x in reversed(notas))


def buscar(fragmento: str, maximo: int = 3) -> str:
    """Las notas más recientes que contienen todas las palabras del fragmento."""
    palabras = _norm(fragmento).split()
    if not palabras:
        return "¿Qué busco en tus notas?"
    halladas = [x for x in _todas() if all(p in _norm(x[2]) for p in palabras)][-maximo:]
    if not halladas:
        return "No encontré nada en tus notas."
    return " ".join(_hablada(x) + "." for x in reversed(halladas))
