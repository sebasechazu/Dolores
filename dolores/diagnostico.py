"""Diagnóstico de Dolores sobre sí misma: qué pasó en los últimos turnos y qué puede hacer cada cerebro.

Cuando algo no sale ("¿por qué no pudiste borrar los mails?") la respuesta casi nunca está en el código del pedido sino en
el CAMINO que tomó: quién lo atendió (una frase fija, la charla barata de MiniMax, el cerebro barato o Claude), con qué
herramientas y por qué. Este módulo guarda ese camino de los últimos turnos (solo en memoria) y describe las capacidades
de cada cerebro, para que Dolores pueda explicarlo en una frase y proponer el arreglo en vez de decir "no puedo".
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque

MAX_TURNOS = 12
MAX_TEXTO = 90  # lo dicho se recorta: es para diagnosticar el camino, no para guardar la charla

_turnos: deque[dict] = deque(maxlen=MAX_TURNOS)
_lock = threading.Lock()

# Qué herramientas tiene cada cerebro. Es la política del sistema (strategist._google_tools y _google_permitidas): si
# cambia allá, cambia acá; el autotest comprueba que los nombres existan.
SOLO_CLAUDE = ("gmail_buscar", "gmail_leer", "gmail_enviar", "gmail_marcar")  # el contenido de los mails no va a MiniMax
CAPACIDADES = (
    "Claude (modo normal): todas las herramientas, incluido el correo (gmail_buscar, gmail_leer, gmail_enviar, gmail_marcar).",
    "MiniMax como cerebro (modo asistente barato o bajo consumo): lo mismo SIN las herramientas de correo "
    f"({', '.join(SOLO_CLAUDE)}) ni lectura de pantalla. Si el pedido las necesita, tiene que pasar el turno a Claude "
    "(herramienta necesita_claude).",
    "MiniMax en la charla (respuestas habladas cortas): sin ninguna herramienta; si el pedido es trabajo contesta ESCALAR.",
    "Frases fijas y comandos (hora, dólar, abrir un programa, recordatorios): ni Claude ni MiniMax; los resuelve el código.",
    "Actuar en la PC o en el correo pide tu \"sí\" por voz en modo asistente, para enviar/borrar/mover en cualquier modo, y "
    "tras haber leído texto de terceros.",
)


def abrir(texto: str, intent: str) -> None:
    """Empieza el registro de un turno (lo llama handle() apenas entiende qué es)."""
    with _lock:
        _turnos.append({"hora": time.strftime("%H:%M:%S"), "dijo": " ".join((texto or "").split())[:MAX_TEXTO],
                        "intent": intent})


def marcar(**datos) -> None:
    """Agrega datos al turno en curso: via, modo, razon, error…"""
    with _lock:
        if _turnos:
            _turnos[-1].update({k: v for k, v in datos.items() if v not in (None, "")})


def ultimos(n: int = 5) -> list[dict]:
    with _lock:
        return [dict(t) for t in list(_turnos)[-max(1, min(n, MAX_TURNOS)):]]


def informe(n: int = 5, estado: dict | None = None) -> str:
    """Todo junto, como texto para el cerebro: estado actual, capacidades y el camino de los últimos turnos."""
    return json.dumps({"estado": estado or {}, "capacidades": list(CAPACIDADES), "ultimos_turnos": ultimos(n)},
                      ensure_ascii=False, indent=1)
