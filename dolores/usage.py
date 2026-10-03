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


def snapshot() -> dict[str, int]:
    """Copia de los contadores: {'claude': n, 'minimax': n}."""
    with _lock:
        return {s: _tokens.get(s, 0) for s in SOURCES}


def reset() -> None:
    with _lock:
        for s in SOURCES:
            _tokens[s] = 0
