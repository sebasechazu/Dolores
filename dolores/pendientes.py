"""Problemas anotados (dolores/pendientes.py): lo que salió mal y hay que arreglar, sin tener que contarlo de nuevo.

"Eso estuvo mal" por voz (o la vigilancia de errores, o el propio cerebro) deja acá el turno con su camino —quién lo
atendió y por qué, de dolores/diagnostico.py—. Después Dolores los lee, los diagnostica y manda un contrato de automejora
por cada uno. Viven en memoria/pendientes.json (privado, fuera de git).
"""
from __future__ import annotations

import json
import threading
import time

from . import global_memory
from .atomico import escribir_texto

PATH = global_memory.MEMORY_DIR / "pendientes.json"
MAX_ABIERTOS = 50
MAX_TEXTO = 300
_lock = threading.Lock()


def _cargar() -> list[dict]:
    try:
        datos = json.loads(PATH.read_text(encoding="utf-8"))
        return [d for d in datos if isinstance(d, dict) and "id" in d]
    except (OSError, ValueError):
        return []


def _guardar(datos: list[dict]) -> None:
    escribir_texto(PATH, json.dumps(datos, ensure_ascii=False, indent=1))


def _numero(d: dict) -> int:
    ultimo = str(d.get("id", "")).split("-")[-1]
    return int(ultimo) if ultimo.isdigit() else 0


def agregar(texto: str, turno: dict | None = None, origen: str = "voz") -> str:
    """Anota un problema y devuelve su id (P-001…). El turno (si hay) lleva el camino que tomó."""
    texto = " ".join((texto or "").split())[:MAX_TEXTO]
    camino = {k: v for k, v in (turno or {}).items() if k in ("hora", "dijo", "intent", "via", "razon", "error", "modo")}
    if not texto and not camino:
        raise ValueError("¿Qué problema anoto?")
    with _lock:
        datos = _cargar()
        abiertos = [d for d in datos if d.get("estado") == "abierto"]
        for previo in abiertos:  # el mismo problema dos veces no se duplica
            if texto and previo.get("texto") == texto and previo.get("origen") == origen:
                return previo["id"]
        if len(abiertos) >= MAX_ABIERTOS:
            raise ValueError("Ya hay demasiados problemas abiertos: resolvé o borrá alguno.")
        pid = f"P-{1 + max((_numero(d) for d in datos), default=0):03d}"
        datos.append({"id": pid, "creado": time.strftime("%Y-%m-%d %H:%M"), "origen": origen, "texto": texto,
                      "turno": camino, "estado": "abierto", "nota": ""})
        _guardar(datos)
    return pid


def listar(solo_abiertos: bool = True) -> list[dict]:
    with _lock:
        return [d for d in _cargar() if not solo_abiertos or d.get("estado") == "abierto"]


def resolver(pid: str, nota: str = "") -> bool:
    """Marca un problema como resuelto, con una nota de lo que se hizo. False si no existe o ya estaba resuelto."""
    with _lock:
        datos = _cargar()
        for d in datos:
            if str(d.get("id")).lower() == str(pid).strip().lower() and d.get("estado") == "abierto":
                d["estado"], d["nota"] = "resuelto", " ".join((nota or "").split())[:MAX_TEXTO]
                d["resuelto"] = time.strftime("%Y-%m-%d %H:%M")
                _guardar(datos)
                return True
    return False


def resumen_para_voz(maximo: int = 3) -> str:
    abiertos = listar()
    if not abiertos:
        return "No hay problemas anotados."
    partes = []
    for d in abiertos[:maximo]:
        que = d.get("texto") or (d.get("turno") or {}).get("dijo") or "sin detalle"
        partes.append(f"{d['id']}: {' '.join(que.split()[:10])}")
    plural = "s" if len(abiertos) != 1 else ""
    mas = f" Y {len(abiertos) - maximo} más." if len(abiertos) > maximo else ""
    return f"Hay {len(abiertos)} problema{plural} anotado{plural}. " + ". ".join(partes) + "." + mas


def para_cerebro() -> str:
    """Los abiertos completos (con su camino) como texto para planificar el arreglo."""
    abiertos = listar()
    return json.dumps(abiertos, ensure_ascii=False, indent=1) if abiertos else "No hay problemas anotados."
