"""Datos en vivo sin IA: dólar, clima, hora y fecha, y el estado de GitHub.

Cada consulta va derecho a su fuente y la respuesta la arma el código: no hay búsqueda, ni modelo, ni fichas. Se dice una
frase corta y el detalle queda escrito en el historial. Por eso es instantáneo y gratis, y no puede alucinar un precio.

Fuentes (todas públicas y sin clave):
  - dólar: dolarapi.com (/v1/dolares: oficial, blue, bolsa/MEP, contado con liquidación, tarjeta, cripto, mayorista)
  - clima: Open-Meteo (geocodificación + pronóstico). Solo recibe el nombre de la ciudad que se pidió
  - GitHub: la herramienta `gh` ya instalada, SOLO lectura (run/pr/issue list) y con argumentos fijos: nada de lo que se
    dicta llega a la línea de comandos
Lo que devuelven estas fuentes (títulos de un pull request, por ejemplo) lo escribió cualquiera: se muestra en el
historial pero NO se le pasa a ninguna IA.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from . import filtro

TIMEOUT_S = 10
GH_TIMEOUT_S = 25
USER_AGENT = "Dolores/1.0 (asistente local)"
TTL = {"dolar": 60, "clima": 300}  # segundos que se reutiliza una respuesta: no se golpean las APIs en cada pregunta

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]

# variante dicha por voz -> "casa" de dolarapi
CASAS = {"oficial": "oficial", "blue": "blue", "mep": "bolsa", "bolsa": "bolsa", "ccl": "contadoconliqui",
         "contado": "contadoconliqui", "liqui": "contadoconliqui", "tarjeta": "tarjeta", "turista": "tarjeta",
         "cripto": "cripto", "mayorista": "mayorista"}
NOMBRE_CASA = {"oficial": "oficial", "blue": "blue", "bolsa": "MEP", "contadoconliqui": "contado con liquidación",
               "tarjeta": "tarjeta", "cripto": "cripto", "mayorista": "mayorista"}

# Códigos de tiempo de la OMM que devuelve Open-Meteo
CLIMA = {0: "despejado", 1: "mayormente despejado", 2: "parcialmente nublado", 3: "nublado", 45: "con niebla",
         48: "con niebla", 51: "con llovizna leve", 53: "con llovizna", 55: "con llovizna fuerte",
         56: "con llovizna helada", 57: "con llovizna helada", 61: "con lluvia leve", 63: "con lluvia",
         65: "con lluvia fuerte", 66: "con lluvia helada", 67: "con lluvia helada", 71: "con nieve leve",
         73: "con nieve", 75: "con nieve fuerte", 77: "con granizo fino", 80: "con chubascos leves",
         81: "con chubascos", 82: "con chubascos fuertes", 85: "con chubascos de nieve",
         86: "con chubascos de nieve fuertes", 95: "con tormenta", 96: "con tormenta y granizo",
         99: "con tormenta y granizo fuerte"}

# gh: argumentos fijos y de solo lectura
_GH = {
    "ci": ["run", "list", "--limit", "5", "--json", "workflowName,status,conclusion,headBranch,createdAt"],
    "prs": ["pr", "list", "--state", "open", "--limit", "10", "--json", "number,title,author"],
    "issues": ["issue", "list", "--state", "open", "--limit", "10", "--json", "number,title"],
}
_RESULTADO_CI = {"success": "pasó", "failure": "falló", "cancelled": "se canceló", "skipped": "se salteó",
                 "neutral": "terminó sin resultado", "timed_out": "se pasó de tiempo", "startup_failure": "no pudo arrancar",
                 "action_required": "espera una acción tuya"}


@dataclass
class Dato:
    ok: bool
    hablado: str  # lo que se dice: una frase corta
    detalle: str = ""  # lo que se escribe en el historial


_cache: dict[str, tuple[float, Dato]] = {}


def _con_cache(clave: str, ttl: int, obtener) -> Dato:
    ahora = time.monotonic()
    if (hit := _cache.get(clave)) and ahora < hit[0]:
        return hit[1]
    dato = obtener()
    if dato.ok:  # un fallo no se guarda: el próximo intento vuelve a consultar
        _cache[clave] = (ahora + ttl, dato)
    return dato


def _json(url: str, params: dict | None = None):
    r = requests.get(url, params=params, timeout=TIMEOUT_S, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return r.json()


def _numero(valor) -> float | None:
    return float(valor) if isinstance(valor, (int, float)) and not isinstance(valor, bool) else None


def _miles(n: float) -> str:
    """1540 -> "1.540" (para leer); a la voz va sin separador, que suena mejor."""
    return f"{n:,.0f}".replace(",", ".")


# ------------------------------------------------------------------------------------------------ dólar

def dolar(variante: str = "") -> Dato:
    datos = _json("https://dolarapi.com/v1/dolares")
    por_casa = {d.get("casa"): d for d in datos if isinstance(d, dict)} if isinstance(datos, list) else {}
    pedida = CASAS.get(variante.lower().strip()) if variante else None
    casas = [pedida] if pedida else ["oficial", "blue"]
    frases = []
    for casa in casas:
        d = por_casa.get(casa)
        compra, venta = (_numero(d.get("compra")), _numero(d.get("venta"))) if d else (None, None)
        if venta is None:
            continue
        nombre = NOMBRE_CASA.get(casa, casa)
        frases.append(f"dólar {nombre}, compra {compra:.0f} y venta {venta:.0f}" if compra else f"dólar {nombre}, venta {venta:.0f}")
    if not frases:
        return Dato(False, "No encontré esa cotización del dólar.")
    filas = ["| Dólar | Compra | Venta | Actualizado |", "|---|---|---|---|"]
    for casa, d in por_casa.items():
        compra, venta = _numero(d.get("compra")), _numero(d.get("venta"))
        if venta is None:
            continue
        try:
            fecha = dt.datetime.fromisoformat(str(d.get("fechaActualizacion", "")).replace("Z", "+00:00")).astimezone()
            cuando = f"{fecha.day}/{fecha.month} {fecha:%H:%M}"
        except ValueError:
            cuando = "—"
        filas.append(f"| {NOMBRE_CASA.get(casa, d.get('nombre', casa))} | {_miles(compra) if compra else '—'} | {_miles(venta)} | {cuando} |")
    hablado = ". ".join(f[0].upper() + f[1:] for f in frases) + "."  # solo la inicial: capitalize() bajaba "MEP" a "mep"
    return Dato(True, hablado, "Cotización en pesos argentinos (dolarapi.com):\n\n" + "\n".join(filas))


# ------------------------------------------------------------------------------------------------ clima

def clima(ciudad: str = "") -> Dato:
    ciudad = (ciudad or os.getenv("DOLORES_CIUDAD", "")).strip()
    if not ciudad:
        return Dato(False, "¿De qué ciudad querés el clima?")
    busqueda = _json("https://geocoding-api.open-meteo.com/v1/search",
                     {"name": ciudad, "count": 5, "language": "es", "format": "json"})
    lugares = busqueda.get("results") or [] if isinstance(busqueda, dict) else []
    if not lugares:
        return Dato(False, f"No encontré una ciudad que se llame {ciudad}.")
    pais = os.getenv("DOLORES_PAIS", "AR").upper()  # entre varias homónimas se prefiere la del país del dueño
    lugar = next((l for l in lugares if str(l.get("country_code", "")).upper() == pais), lugares[0])
    p = _json("https://api.open-meteo.com/v1/forecast", {
        "latitude": lugar["latitude"], "longitude": lugar["longitude"], "timezone": "auto", "forecast_days": 1,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,precipitation,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
    ahora, dia = p.get("current") or {}, p.get("daily") or {}
    temp = _numero(ahora.get("temperature_2m"))
    if temp is None:
        return Dato(False, "El servicio del clima no me dio la temperatura.")
    nombre = lugar.get("name", ciudad)
    estado = CLIMA.get(int(ahora.get("weather_code", -1)), "")
    minima = _numero((dia.get("temperature_2m_min") or [None])[0])
    maxima = _numero((dia.get("temperature_2m_max") or [None])[0])
    lluvia = _numero((dia.get("precipitation_probability_max") or [None])[0])
    hablado = f"En {nombre} hay {temp:.0f} grados" + (f" y está {estado}" if estado else "") + "."
    if minima is not None and maxima is not None:
        hablado += f" Hoy entre {minima:.0f} y {maxima:.0f}"
        hablado += f", con {lluvia:.0f}% de probabilidad de lluvia." if lluvia and lluvia >= 30 else "."
    sensacion, humedad, viento = (_numero(ahora.get(k)) for k in ("apparent_temperature", "relative_humidity_2m", "wind_speed_10m"))
    detalle = [f"**{nombre}**, {lugar.get('admin1', '')}, {lugar.get('country', '')} (Open-Meteo):".replace(", ,", ",")]
    detalle.append(f"- Ahora: {temp:.1f} °C" + (f", sensación {sensacion:.0f} °C" if sensacion is not None else "")
                   + (f", {estado}" if estado else ""))
    extras = ([f"humedad {humedad:.0f}%"] if humedad is not None else []) + ([f"viento {viento:.0f} km/h"] if viento is not None else [])
    if extras:
        detalle.append("- " + " · ".join(extras).capitalize())
    if minima is not None and maxima is not None:
        detalle.append(f"- Hoy: mínima {minima:.0f} °C, máxima {maxima:.0f} °C" + (f", lluvia {lluvia:.0f}%" if lluvia is not None else ""))
    return Dato(True, hablado, "\n".join(detalle))


# ------------------------------------------------------------------------------------------------ hora y fecha

def hora() -> Dato:
    ahora = dt.datetime.now()
    return Dato(True, f"{'Es la' if ahora.hour == 1 else 'Son las'} {ahora.hour}:{ahora.minute:02d}.")


def fecha() -> Dato:
    hoy = dt.date.today()
    return Dato(True, f"Hoy es {DIAS[hoy.weekday()]} {hoy.day} de {MESES[hoy.month - 1]} de {hoy.year}.")


# ------------------------------------------------------------------------------------------------ GitHub (gh, solo lectura)

def github(tipo: str, raiz: Path | None) -> Dato:
    if tipo not in _GH:
        return Dato(False, "No sé consultar eso en GitHub.")
    if raiz is None:
        return Dato(False, "No hay un proyecto activo para consultar en GitHub.")
    exe = shutil.which("gh")
    if not exe:
        return Dato(False, "No encuentro la herramienta de GitHub, gh, instalada.")
    try:
        r = subprocess.run([exe, *_GH[tipo]], cwd=str(raiz), capture_output=True, text=True, encoding="utf-8",
                           timeout=GH_TIMEOUT_S, env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})
    except subprocess.TimeoutExpired:
        return Dato(False, "GitHub tardó demasiado en responder.")
    except OSError:
        return Dato(False, "No pude ejecutar la herramienta de GitHub.")
    if r.returncode != 0:
        error = (r.stderr or "").lower()
        if "auth" in error or "log in" in error or "login" in error:
            return Dato(False, "GitHub no tiene tu sesión iniciada: corré gh auth login en una terminal.")
        if "git repository" in error or "no git remotes" in error or "resolve" in error or "not found" in error:
            return Dato(False, "Este proyecto no tiene un repositorio de GitHub.")
        return Dato(False, "GitHub no respondió bien.")
    try:
        datos = json.loads(r.stdout or "[]")
    except ValueError:
        return Dato(False, "GitHub respondió algo que no entendí.")
    limpio = lambda t: filtro.revisar(str(t)).texto.strip()[:120]  # lo escribió cualquiera: sin invisibles ni etiquetas
    if tipo == "ci":
        if not datos:
            return Dato(True, "No hay ejecuciones de integración continua en este repositorio.")
        ultima = datos[0]
        resultado = _RESULTADO_CI.get(ultima.get("conclusion") or "", "está en curso" if ultima.get("status") != "queued" else "está en cola")
        falladas = sum(1 for d in datos if d.get("conclusion") == "failure")
        hablado = f"La última integración continua, {limpio(ultima.get('workflowName', ''))}, en la rama {limpio(ultima.get('headBranch', ''))}, {resultado}."
        hablado += f" De las últimas {len(datos)}, {falladas} fallaron." if falladas else ""
        detalle = "\n".join(f"- {limpio(d.get('workflowName', ''))} · {limpio(d.get('headBranch', ''))} · "
                            f"{_RESULTADO_CI.get(d.get('conclusion') or '', d.get('status', ''))}" for d in datos)
        return Dato(True, hablado, "Últimas ejecuciones:\n" + detalle)
    nombre = "solicitudes de cambio" if tipo == "prs" else "temas"
    if not datos:
        return Dato(True, f"No hay {nombre} abiertos." if tipo == "issues" else "No hay solicitudes de cambio abiertas.")
    n = len(datos)
    plural = "" if n == 1 else "s"
    hablado = (f"Hay {n} solicitud{'es' if n != 1 else ''} de cambio abierta{plural}." if tipo == "prs"
               else f"Hay {n} tema{plural} abierto{plural}.")
    filas = []
    for d in datos:
        autor = (d.get("author") or {}).get("login", "") if tipo == "prs" else ""
        filas.append(f"- #{d.get('number')} {limpio(d.get('title', ''))}" + (f" — {limpio(autor)}" if autor else ""))
    return Dato(True, hablado, "\n".join(filas))


# ------------------------------------------------------------------------------------------------ entrada

def _obtener_sync(tipo: str, extra: str, raiz: Path | None) -> Dato:
    try:
        if tipo == "dolar":
            return _con_cache(f"dolar:{extra}", TTL["dolar"], lambda: dolar(extra))
        if tipo == "clima":
            return _con_cache(f"clima:{extra.lower()}", TTL["clima"], lambda: clima(extra))
        if tipo == "hora":
            return hora()
        if tipo == "fecha":
            return fecha()
        if tipo in _GH:
            return github(tipo, raiz)
    except requests.exceptions.RequestException as exc:
        print(f"[vivo] {tipo}: {type(exc).__name__}: {exc}", flush=True)
        return Dato(False, "No pude consultar eso ahora: no hay conexión o el servicio no respondió.")
    except Exception as exc:  # noqa: BLE001 — la respuesta de una API cambió de forma: nunca un error técnico al dueño
        print(f"[vivo] {tipo}: {type(exc).__name__}: {exc}", flush=True)
        return Dato(False, "No pude armar esa respuesta.")
    return Dato(False, "No sé consultar eso.")


async def obtener(tipo: str, extra: str = "", raiz: Path | None = None) -> Dato:
    """Una consulta en vivo, sin trabar el micrófono (la red va en un hilo). Nunca lanza."""
    return await asyncio.to_thread(_obtener_sync, tipo, extra, raiz)
