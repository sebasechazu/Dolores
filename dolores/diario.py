"""El diario del modo asistente (dolores/diario.py): lo personal de Sebastián, en archivos legibles.

Dos archivos por día, en memoria/ (que git ignora: es privado y no sale de la PC):
  memoria/charlas/AAAA-MM-DD.txt  la charla tal cual, turno por turno (se agrega, nunca se reescribe);
  memoria/diario/AAAA-MM-DD.md    el resumen del día: estado de ánimo, temas de los que hablaron y lo que pidió guardar.
Dolores lee lo reciente del diario al charlar ("¿cómo estuviste ayer?") sin recitarlo.
"""
from __future__ import annotations

import re
import threading
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

from . import global_memory

CHARLAS_DIR = global_memory.MEMORY_DIR / "charlas"
DIARIO_DIR = global_memory.MEMORY_DIR / "diario"
SECCIONES = {"animo": "Estado de ánimo", "tema": "Temas", "guardar": "Me pidió guardar"}
MAX_POR_SECCION = 30
MAX_CHARS = 220
_lock = threading.Lock()


def _dia(dia: date | None = None) -> str:
    return (dia or date.today()).isoformat()


def registrar_turno(rol: str, texto: str, ahora: datetime | None = None) -> None:
    """Agrega un turno a la transcripción del día. Nunca lanza: perder una línea no puede romper la charla."""
    texto = " ".join((texto or "").split())
    if not texto:
        return
    ahora = ahora or datetime.now()
    quien = "Dolores" if rol == "dolores" else "Sebastián"
    try:
        with _lock:
            CHARLAS_DIR.mkdir(parents=True, exist_ok=True)
            with (CHARLAS_DIR / f"{ahora.date().isoformat()}.txt").open("a", encoding="utf-8") as f:
                f.write(f"{ahora:%H:%M} {quien}: {texto}\n")
    except OSError:
        pass


def _leer(ruta: Path) -> dict[str, list[str]]:
    datos: dict[str, list[str]] = {k: [] for k in SECCIONES}
    try:
        texto = ruta.read_text(encoding="utf-8")
    except OSError:
        return datos
    clave = None
    titulos = {v: k for k, v in SECCIONES.items()}
    for linea in texto.splitlines():
        if linea.startswith("## "):
            clave = titulos.get(linea[3:].strip())
        elif clave and linea.startswith("- "):
            datos[clave].append(linea[2:].strip())
    return datos


def _norm(texto: str) -> str:
    plano = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))
    return re.sub(r"\W+", " ", re.sub(r"^\d{2}:\d{2} · ", "", plano)).strip()


def anotar(seccion: str, texto: str, ahora: datetime | None = None) -> bool:
    """Suma una línea a la sección del día. False si ya estaba o es inválida. Los temas no llevan hora."""
    if seccion not in SECCIONES:
        return False
    texto = " ".join((texto or "").split())[:MAX_CHARS]
    if not texto:
        return False
    ahora = ahora or datetime.now()
    ruta = DIARIO_DIR / f"{ahora.date().isoformat()}.md"
    linea = texto if seccion == "tema" else f"{ahora:%H:%M} · {texto}"
    try:
        with _lock:
            datos = _leer(ruta)
            if any(_norm(linea) == _norm(previa) for previa in datos[seccion]):
                return False
            datos[seccion] = (datos[seccion] + [linea])[-MAX_POR_SECCION:]
            DIARIO_DIR.mkdir(parents=True, exist_ok=True)
            salida = [f"# Diario — {ahora.date().isoformat()}", ""]
            for clave, titulo in SECCIONES.items():
                salida += [f"## {titulo}", *[f"- {x}" for x in datos[clave]], ""]
            ruta.write_text("\n".join(salida), encoding="utf-8")
        return True
    except OSError:
        return False


def resumen_reciente(dias: int = 2, tope: int = 700) -> str:
    """Lo anotado hoy y ayer (ánimo y temas), corto, para el contexto de la charla. '' si no hay nada."""
    partes: list[str] = []
    hoy = date.today()
    for atras in range(dias):
        d = hoy - timedelta(days=atras)
        datos = _leer(DIARIO_DIR / f"{d.isoformat()}.md")
        etiqueta = "Hoy" if atras == 0 else ("Ayer" if atras == 1 else d.isoformat())
        animo = "; ".join(x.split(" · ", 1)[-1] for x in datos["animo"][-3:])
        temas = ", ".join(datos["tema"][-6:])
        if animo or temas:
            partes.append(f"{etiqueta}: " + (f"ánimo: {animo}. " if animo else "") + (f"temas: {temas}." if temas else ""))
    if not partes:
        return ""
    return ("Diario reciente de Sebastián:\n" + "\n".join(partes))[:tope]


def ultimos_turnos(n: int = 12, dia: date | None = None) -> list[tuple[str, str]]:
    """Los últimos n turnos de la transcripción del día como (rol, texto): al recargar la página o reiniciar,
    la charla sigue donde quedó en vez de empezar sin memoria. [] si no hay nada."""
    try:
        lineas = (CHARLAS_DIR / f"{_dia(dia)}.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    turnos: list[tuple[str, str]] = []
    for linea in lineas[-n:]:
        m = re.match(r"^\d{2}:\d{2} (Dolores|Sebastián): (.+)$", linea)
        if m:
            turnos.append(("dolores" if m.group(1) == "Dolores" else "sebas", m.group(2)))
    return turnos
