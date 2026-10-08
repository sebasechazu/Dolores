"""Vigilancia de errores (dolores/vigilancia.py): Dolores mira su propio registro y anota lo que se repite.

dolores/registro.py deja todo lo que se imprime en ~/.dolores/dolores.log. Si el mismo fallo ("[google] avisos: …",
"Traceback…") aparece varias veces en pocas horas, no es mala suerte: es un problema. Se anota en los pendientes
(dolores/pendientes.py) con origen "vigilancia" y se avisa una sola vez; Sebastián decide cuándo arreglarlo.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import pendientes, registro
from .atomico import escribir_texto
from .project_manager import DOLORES_HOME

ESTADO = DOLORES_HOME / "vigilancia.json"
MINIMO_REPETICIONES = 3
VENTANA_HORAS = 6
MAX_LINEAS = 4000  # lo último del registro: no hace falta leerlo entero
# Etiquetas que fallan seguido sin ser un problema (sin red, ruido de micrófono) o que no son de Dolores
IGNORAR_ETIQUETAS = {"voz", "intent", "documento", "imagen", "web", "pagina", "vivo"}
_LINEA = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \w+ (.*)$")
_ETIQUETA = re.compile(r"^\[([\w ñáéíóú]+)\]\s*(.*)$", re.I)
_FALLO = re.compile(r"no pude|fall[óo]|falla|error|traceback|exception", re.I)  # sin límite de palabra: "GoogleError" cuenta


def _firma(mensaje: str) -> str:
    """El mensaje sin lo que cambia entre repeticiones (números, comillas, rutas): para contar el mismo fallo."""
    limpio = re.sub(r"'[^']*'|\"[^\"]*\"", "…", mensaje)
    limpio = re.sub(r"[A-Za-z]:[\\/][^\s]*|/[\w./-]+", "<ruta>", limpio)
    return re.sub(r"\d+", "#", limpio)[:100].strip()


def _ofrecidas() -> dict:
    try:
        datos = json.loads(ESTADO.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def hallazgos(ruta: Path | None = None, ahora: datetime | None = None) -> list[tuple[str, int, str]]:
    """[(firma, cuántas veces, ejemplo)] de los fallos repetidos en la ventana, del más repetido al menos."""
    ruta, ahora = ruta or registro.LOG, ahora or datetime.now()
    try:
        lineas = ruta.read_text(encoding="utf-8", errors="replace").splitlines()[-MAX_LINEAS:]
    except OSError:
        return []
    desde = ahora - timedelta(hours=VENTANA_HORAS)
    cuentas: dict[str, list] = {}
    for linea in lineas:
        m = _LINEA.match(linea)
        if not m:
            continue
        try:
            if datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") < desde:
                continue
        except ValueError:
            continue
        mensaje = m.group(2)
        e = _ETIQUETA.match(mensaje)
        if not e or e.group(1).strip().lower() in IGNORAR_ETIQUETAS or not _FALLO.search(e.group(2)):
            continue
        firma = _firma(mensaje)
        entrada = cuentas.setdefault(firma, [0, mensaje])
        entrada[0] += 1
    return sorted(((f, n, ej) for f, (n, ej) in cuentas.items() if n >= MINIMO_REPETICIONES), key=lambda x: -x[1])


def revisar(ruta: Path | None = None, ahora: datetime | None = None) -> list[str]:
    """Anota en los pendientes los fallos repetidos que todavía no se ofrecieron y devuelve las frases para decir."""
    ofrecidas = _ofrecidas()
    frases = []
    for firma, veces, ejemplo in hallazgos(ruta, ahora):
        if firma in ofrecidas:
            continue
        try:
            pid = pendientes.agregar(f"El registro muestra {veces} veces: {ejemplo[:200]}", None, "vigilancia")
        except ValueError:
            continue
        ofrecidas[firma] = {"id": pid, "cuando": time.strftime("%Y-%m-%d %H:%M")}
        hablado = " ".join(re.sub(r"[\[\]]", "", ejemplo).split()[:12])
        frases.append(f"Sebastián, vi que esto falló {veces} veces: {hablado}. Lo anoté como {pid}.")
    if frases:
        try:
            escribir_texto(ESTADO, json.dumps(ofrecidas, ensure_ascii=False))
        except OSError:
            pass
    return frases[:2]
