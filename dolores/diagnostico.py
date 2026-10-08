"""Diagnóstico de Dolores sobre sí misma: qué pasó en los últimos turnos y qué puede hacer cada cerebro.

Cuando algo no sale ("¿por qué no pudiste borrar los mails?") la respuesta casi nunca está en el código del pedido sino en
el CAMINO que tomó: quién lo atendió (una frase fija, la charla barata de MiniMax, el cerebro barato o Claude), con qué
herramientas y por qué. Este módulo guarda ese camino de los últimos turnos y deja en `~/.dolores/diagnostico.json` una
copia (con las frases recortadas), así sobrevive al reinicio que sigue a una automejora y Dolores puede explicar qué pasó
justo antes de reiniciarse. Las capacidades de cada cerebro las arma strategist con las herramientas reales.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque

from .atomico import escribir_texto
from .project_manager import DOLORES_HOME

MAX_TURNOS = 12
MAX_TEXTO = 90  # lo dicho se recorta: es para diagnosticar el camino, no para guardar la charla
ARCHIVO = DOLORES_HOME / "diagnostico.json"

_lock = threading.Lock()

# Lo que no depende de las herramientas de cada cerebro
POLITICAS = (
    "MiniMax en la charla (respuestas habladas cortas): sin ninguna herramienta; si el pedido es trabajo contesta ESCALAR.",
    "Frases fijas y comandos (hora, dólar, abrir un programa, recordatorios): ni Claude ni MiniMax; los resuelve el código.",
    "Actuar en la PC o en el correo pide tu \"sí\" por voz en modo asistente, para enviar/borrar/mover en cualquier modo, y "
    "tras haber leído texto de terceros.",
    "Los mails y la pantalla solo los ve Claude: su contenido no se le manda a MiniMax.",
)


def _cargar() -> deque:
    try:
        datos = json.loads(ARCHIVO.read_text(encoding="utf-8"))
        if isinstance(datos, list):
            return deque((d for d in datos if isinstance(d, dict)), maxlen=MAX_TURNOS)
    except (OSError, ValueError):
        pass
    return deque(maxlen=MAX_TURNOS)


_turnos: deque[dict] = _cargar()


def _guardar() -> None:
    try:
        escribir_texto(ARCHIVO, json.dumps(list(_turnos), ensure_ascii=False))
    except OSError:  # diagnosticar es un extra: nunca rompe un turno
        pass


def abrir(texto: str, intent: str) -> None:
    """Empieza el registro de un turno (lo llama handle() apenas entiende qué es)."""
    with _lock:
        _turnos.append({"hora": time.strftime("%H:%M:%S"), "dijo": " ".join((texto or "").split())[:MAX_TEXTO],
                        "intent": intent})
        _guardar()


def marcar(**datos) -> None:
    """Agrega datos al turno en curso: via, modo, razon, error…"""
    with _lock:
        if _turnos:
            _turnos[-1].update({k: v for k, v in datos.items() if v not in (None, "")})
            _guardar()


def previo() -> dict | None:
    """El turno anterior al que está en curso (el que Sebastián quiere reportar con "eso estuvo mal")."""
    with _lock:
        return dict(_turnos[-2]) if len(_turnos) >= 2 else None


def ultimos(n: int = 5) -> list[dict]:
    with _lock:
        return [dict(t) for t in list(_turnos)[-max(1, min(n, MAX_TURNOS)):]]


def informe(n: int = 5, estado: dict | None = None, capacidades: list[str] | None = None) -> str:
    """Todo junto, como texto para el cerebro: estado actual, capacidades y el camino de los últimos turnos."""
    return json.dumps({"estado": estado or {}, "capacidades": [*(capacidades or []), *POLITICAS],
                       "ultimos_turnos": ultimos(n)}, ensure_ascii=False, indent=1)
