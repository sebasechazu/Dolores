"""Uso local acumulado de la sesión: tokens por fuente ('claude', 'minimax').

Contadores en memoria (se pierden al reiniciar). Sirven para el medidor chico del orbe:
cuánto se consumió localmente en lo que lleva de sesión, no facturación ni límites.
"""
from __future__ import annotations

import threading

SOURCES = ("claude", "minimax")

_lock = threading.Lock()
_tokens: dict[str, int] = {s: 0 for s in SOURCES}


def add(source: str, tokens: int | None) -> None:
    """Suma tokens a una fuente. Tokens ausentes o no numéricos se ignoran."""
    try:
        n = int(tokens or 0)
    except (TypeError, ValueError):
        return
    with _lock:
        _tokens[source] = _tokens.get(source, 0) + n


def tokens_de(u) -> int:
    """Tokens que el modelo procesó en una respuesta: entrada, salida y caché (escritura y lectura).

    Antes se contaban solo entrada y salida, y la caché —que es casi todo el contexto de cada turno—
    quedaba afuera: el medidor decía "2K" cuando el modelo había leído muchos más. `usage` llega del SDK
    como dict; acepta también un objeto."""
    def campo(nombre: str) -> int:
        valor = u.get(nombre) if isinstance(u, dict) else getattr(u, nombre, 0)
        return valor if isinstance(valor, int) else 0
    return (campo("input_tokens") + campo("output_tokens")
            + campo("cache_creation_input_tokens") + campo("cache_read_input_tokens"))


def hablado(n: int) -> str:
    """Un conteo de fichas dicho en voz alta: 850 -> "850", 2300 -> "2,3 mil", 12000 -> "12 mil"."""
    if n < 1000:
        return str(max(0, n))
    miles = n / 1000
    return f"{miles:.0f} mil" if miles >= 10 else f"{miles:.1f}".replace(".", ",").replace(",0", "") + " mil"


def snapshot() -> dict[str, int]:
    """Copia de los contadores: {'claude': n, 'minimax': n}."""
    with _lock:
        return {s: _tokens.get(s, 0) for s in SOURCES}


def reset() -> None:
    with _lock:
        for s in SOURCES:
            _tokens[s] = 0
