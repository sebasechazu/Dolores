"""Memoria global: lo que Dolores aprende y vale en TODOS los proyectos.

Vive dentro de Dolores (memoria/global.md), versionada con git: es parte de quién es. Revertir o
deshacer una automejora NO la toca (selfmod la preserva). La memoria de cada proyecto sigue en su
agents.md; acá solo va lo transferible. Para no mezclar contextos, el código rechaza entradas con
rutas o con nombres de proyectos registrados.
"""
from __future__ import annotations

import os
import re
import shutil
import threading
import unicodedata
from datetime import date
from pathlib import Path

from .project_manager import DOLORES_HOME

MEMORY_DIR = Path(__file__).resolve().parent.parent / "memoria"
PATH = Path(os.getenv("DOLORES_MEMORY", MEMORY_DIR / "global.md"))
_LEGACY = DOLORES_HOME / "global_memory.md"  # ubicación anterior: se migra una sola vez
if not PATH.exists() and _LEGACY.exists() and not os.getenv("DOLORES_MEMORY"):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(_LEGACY), PATH)
SECTIONS = {
    "dueño": "Sobre el dueño",
    "preferencias": "Preferencias del usuario",
    "gente": "Gente cercana al dueño",
    "metas": "Metas y planes del dueño",
    "lecciones": "Lecciones técnicas",
    "ejecutor": "Cómo trabajar con MiniMax",
}
MAX_PER_SECTION = 120  # el modo asistente aprende del dueño con el tiempo: lugar de sobra para lo suyo
MAX_CHARS = 200
_PATHLIKE = re.compile(r"(?:[A-Za-z]:[\\/]|(?:^|\s)[.~]?/[\w.-]+/|\\\\)")
_lock = threading.Lock()


class GlobalMemoryError(ValueError):
    pass


def _load() -> dict[str, list[str]]:
    data: dict[str, list[str]] = {key: [] for key in SECTIONS}
    if not PATH.exists():
        return data
    current = None
    titles = {title: key for key, title in SECTIONS.items()}
    for line in PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            current = titles.get(line[3:].strip())
        elif current and line.startswith("- "):
            data[current].append(line[2:].strip())
    return data


def _save(data: dict[str, list[str]]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    out = ["# Memoria global de Dolores", "", "_Vale para todos los proyectos. Una línea por recuerdo._", ""]
    for key, title in SECTIONS.items():
        out += [f"## {title}", *[f"- {item}" for item in data[key]], ""]
    PATH.write_text("\n".join(out), encoding="utf-8")


def _norm(text: str) -> str:
    """Minúsculas, sin tildes ni puntuación: "olvidate de términos" encuentra "terminos" y al revés. La
    transcripción de voz pone las tildes a su criterio; la ñ se conserva (no es "n" con tilde)."""
    text = text.lower().replace("ñ", "\0")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return re.sub(r"\W+", " ", text.replace("\0", "ñ")).strip()


def _tokens(text: str) -> set[str]:
    return {w for w in _norm(text).split() if len(w) >= 4}


def _parecido(a: str, b: str) -> bool:
    """Casi el mismo recuerdo con otras palabras ("tiene un perro, Tango" / "su perro se llama Tango")."""
    ta, tb = _tokens(a), _tokens(b)
    return len(ta) >= 3 and len(tb) >= 3 and len(ta & tb) / len(ta | tb) >= 0.8


def remember(section: str, text: str, project_names: list[str] | None = None) -> str:
    if section not in SECTIONS:
        raise GlobalMemoryError(f"Sección inválida: {section}. Opciones: {', '.join(SECTIONS)}")
    text = " ".join(text.split())
    if not text:
        raise GlobalMemoryError("Recuerdo vacío.")
    if len(text) > MAX_CHARS:
        raise GlobalMemoryError(f"Demasiado largo ({len(text)} caracteres). Máximo {MAX_CHARS}: resumilo.")
    if _PATHLIKE.search(text):
        raise GlobalMemoryError("Tiene una ruta: eso es de un proyecto, va en su agents.md.")
    for name in project_names or []:
        if len(name) > 2 and re.search(rf"\b{re.escape(name)}\b", text, re.I):
            raise GlobalMemoryError(f"Menciona el proyecto '{name}': va en su agents.md, no en la memoria global.")
    with _lock:
        data = _load()
        if any(_norm(text) == _norm(item.split(" · ", 1)[-1]) or _parecido(text, item.split(" · ", 1)[-1])
               for item in data[section]):
            return "ya lo sabía"
        data[section].append(f"{date.today().isoformat()} · {text}")
        data[section] = data[section][-MAX_PER_SECTION:]  # los más viejos salen
        _save(data)
    return "guardado"


def forget(fragment: str) -> int:
    """Borra los recuerdos que contienen el fragmento. Devuelve cuántos borró."""
    needle = _norm(fragment)
    if not needle:
        return 0
    with _lock:
        data = _load()
        removed = 0
        for key in data:
            kept = [item for item in data[key] if needle not in _norm(item)]
            removed += len(data[key]) - len(kept)
            data[key] = kept
        if removed:
            _save(data)
    return removed


def search(fragment: str, limit: int = 8) -> str:
    """Recuerdos que contienen el fragmento, con el título de su sección delante.

    La comparación va sobre _norm: no distingue mayúsculas, tildes ni puntuación. Un fragmento
    vacío devuelve toda la memoria (render), que es lo que ya entra en el contexto.
    """
    needle = _norm(fragment)
    if not needle:
        return render()
    data = _load()
    hits = [f"{SECTIONS[key]}: {item}" for key, items in data.items() for item in items if needle in _norm(item)]
    return "\n".join(hits[:limit]) if hits else "No encontré nada."


def render() -> str:
    """Bloque para el contexto de Dolores (vacío si no hay recuerdos)."""
    data = _load()
    if not any(data.values()):
        return ""
    parts = [f"{SECTIONS[key]}:\n" + "\n".join(f"- {item}" for item in items)
             for key, items in data.items() if items]
    return "<global_memory>\n" + "\n\n".join(parts) + "\n</global_memory>"


DEL_DUENIO = ("dueño", "preferencias", "gente", "metas")  # lo personal; las lecciones técnicas van aparte


def contar(fragment: str) -> int:
    """Cuántos recuerdos contienen el fragmento (para no corregir ni borrar a ciegas)."""
    needle = _norm(fragment)
    if not needle:
        return 0
    return sum(needle in _norm(item) for items in _load().values() for item in items)


def relevante(consulta: str, tope: int = 2000) -> str:
    """Lo que Dolores sabe del dueño, ordenado para que entre lo que importa ahora: primero lo que comparte palabras
    con lo que se está hablando, después lo más reciente. Cortar la memoria entera por largo dejaba afuera justo lo
    último aprendido. '' si no hay nada."""
    data = _load()
    q = _tokens(consulta or "")
    filas = []
    for orden, (key, item) in enumerate((k, i) for k in DEL_DUENIO for i in data.get(k, [])):
        fecha, _, texto = item.partition(" · ") if " · " in item else ("", "", item)
        filas.append((-len(q & _tokens(texto)), fecha, -orden, key, texto))
    # menos coincidencias = peor; dentro del mismo puntaje, lo más reciente primero
    filas.sort(key=lambda f: (f[0], _invertir(f[1]), f[2]))
    salida, usado = [], 0
    for _p, _f, _o, key, texto in filas:
        linea = f"- ({SECTIONS[key]}) {texto}"
        if usado + len(linea) + 1 > tope:
            break
        salida.append(linea)
        usado += len(linea) + 1
    return "\n".join(salida)


def _invertir(fecha: str) -> tuple:
    """Para ordenar fechas de más nueva a más vieja con sort ascendente."""
    return tuple(-ord(c) for c in fecha)


def forget_parecidos(fragment: str, maximo: int = 2) -> int:
    """Borra el recuerdo que contiene TODAS las palabras del fragmento (aunque no seguidas): la voz y el modelo no
    citan exacto. Si coincide con más de `maximo` no toca nada: nunca un borrado masivo. Devuelve cuántos borró."""
    palabras = set(_norm(fragment).split())
    if len(palabras) < 2:
        return 0
    with _lock:
        data = _load()
        halladas = [(k, i) for k, items in data.items() for i in items if palabras <= set(_norm(i).split())]
        if not 1 <= len(halladas) <= maximo:
            return 0
        for k, i in halladas:
            data[k].remove(i)
        _save(data)
    return len(halladas)
