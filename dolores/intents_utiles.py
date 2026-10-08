"""Comandos de uso diario sin IA (dolores/intents_utiles.py): temporizadores, notas, tareas, resumen del día y pantalla.

intents.parse() lo consulta con la frase ya normalizada (sin tildes, sin vocativos). Devuelve (tipo, arg, extra) o None.
Todo con reglas fijas: nada de esto gasta Claude ni MiniMax, y una frase que no encaja cae a la charla o al cerebro.
"""
from __future__ import annotations

import re

from . import temporizadores

MAX_PALABRAS_TIMER = 10

_TIMER_PALABRA = re.compile(r"\b(?:temporizador(?:es)?|timer|cronometro|alarma|cuenta\s+regresiva)\b")
_AVISAME_EN = re.compile(r"^(?:avisame|avisa|avisenme)\s+en\s+(?P<d>.+)$")
_PARA = re.compile(r"\bpara\s+(?P<e>.+)$")
_CANCELAR_TIMER = re.compile(
    r"^(?:cancela|borra|apaga|para|deten|anula)\w*\s+(?:el\s+|los\s+|la\s+|las\s+|todos\s+los\s+)?"
    r"(?:temporizador(?:es)?|timer|alarma|pomodoro)$")
_POMODORO = re.compile(r"\bpomodoro\b")

_NOTA = re.compile(
    r"^(?:anota|anotame|apunta|apuntame|guarda\s+(?:la\s+)?(?:nota|idea))(?:\s+(?:esto|eso|que|lo\s+siguiente))?\s*[:,]?\s+(?P<t>.+)$")
_NOTA_PREFIJO = re.compile(r"^nota\s*:\s*(?P<t>.+)$")
_NOTAS_LEER = re.compile(
    r"^(?:mis\s+notas|(?:leeme|decime|cuales\s+son)\s+(?:mis|las)\s+(?:ultimas\s+)?notas|ultimas\s+notas|que\s+(?:anote|anotamos))$")
_NOTAS_BUSCAR = re.compile(r"^(?:busca|buscame|encontra)\w*\s+en\s+(?:mis\s+)?notas\s+(?P<q>.+)$")

_TAREAS_LISTA = re.compile(
    r"^(?:que\s+tengo\s+pendiente|mis\s+(?:tareas|pendientes)|(?:cuales\s+son\s+)?mis\s+tareas\s+pendientes|"
    r"que\s+(?:me\s+)?(?:falta|queda)\s+(?:por\s+)?hacer)$")
_LISTA_DE = re.compile(r"^(?:que\s+hay\s+en|leeme|decime|mostrame)\s+(?:mi\s+|la\s+)?lista\s+(?:de\s+)?(?P<l>.+)$")
_TAREA_AGREGAR = re.compile(
    r"^(?:agrega|agregame|suma|sumale|anade|anadi|pone|poneme)\w*\s+(?P<t>.+?)\s+(?:a|en)\s+(?:mi\s+|la\s+|mis\s+)?"
    r"(?:lista(?:\s+de\s+(?P<l>.+))?|tareas|pendientes)$")
_TAREA_HECHA_A = re.compile(
    r"^(?:tacha|completa|marca)\w*\s+(?P<t>.+?)\s+(?:de|en)\s+(?:mi\s+|la\s+|mis\s+)?"
    r"(?:lista(?:\s+de\s+(?P<l>.+))?|tareas|pendientes)$")
_TAREA_HECHA_B = re.compile(r"^marca\w*\s+(?P<t>.+?)\s+como\s+(?:hecha|hecho|completada|completado|lista|listo)$")

_BRIEFING = re.compile(
    r"^(?:(?:dame|decime|haceme|armame|leeme|pasame)\s+(?:el|mi|un)\s+)?(?:resumen|briefing)"
    r"(?:\s+(?:del\s+dia|de\s+hoy|matutino|diario))?$|^(?:que\s+hay\s+para\s+hoy|(?:arranquemos|arranca|empecemos|empeza)\s+(?:el\s+)?dia)$")

# Problemas anotados (dolores/pendientes.py): "eso estuvo mal" reporta el turno anterior; el resto de la frase es la nota
_PROBLEMA = re.compile(
    r"^(?:(?:eso|esto|lo\s+que\s+hiciste)\s+(?:estuvo|esta|salio|fue)\s+mal|(?:eso|esto)\s+no\s+(?:funciono|anduvo|sirvio|era)"
    r"|(?:anota|anotame|anotalo|reporta|reportame|guarda|registra)\w*\s+(?:este|ese|el|un)\s+(?:problema|error|fallo|bug)"
    r"|esto\s+es\s+un\s+(?:problema|error|fallo|bug))\s*(?:que\s+)?[:,.]?\s*(?P<n>.*)$")
_PROBLEMAS_LISTA = re.compile(
    r"^(?:que\s+problemas\s+(?:tenemos|anotamos|hay|tengo)(?:\s+anotados)?|(?:mis\s+|los\s+)?problemas\s+anotados|"
    r"lista(?:me)?\s+(?:los\s+)?problemas(?:\s+anotados)?)$")

_PANTALLA = re.compile(
    r"^(?:que\s+(?:dice|hay|veo|ves|estoy\s+viendo|estas\s+viendo)|leeme|lee|mira|mirame|fijate\s+en)\s+(?:en\s+)?"
    r"(?:mi\s+|la\s+|esta\s+)?pantalla\b|^que\s+dice\s+(?:el|ese|este)\s+error\b|^(?:mira|mirame|lee|leeme)\s+(?:el|ese|este)\s+error\b")


def _original(texto: str, t: str) -> str:
    """El texto con sus tildes alineado con `t` (la frase normalizada): fold_accents conserva el largo de cada letra."""
    base = texto.strip().rstrip(".!?¿¡ ")
    return base[len(base) - len(t):] if len(t) <= len(base) else t


def _tomar(texto: str, t: str, m: re.Match, grupo: str) -> str:
    """Lo capturado en `grupo`, pero tomado del texto original (con tildes y mayúsculas)."""
    if m.group(grupo) is None:
        return ""
    return _original(texto, t)[m.start(grupo):m.end(grupo)].strip(" ,.;:")


def reconocer(t: str, texto: str) -> tuple[str, str, str] | None:
    """(tipo, arg, extra) si la frase es uno de estos comandos; None si no."""
    # La transcripción capitaliza ("Anotá que…", "Resumen del día"): los patrones están en minúsculas y sin re.I, y sin
    # esto ninguno de estos comandos se reconocía hablando. lower() no cambia el largo: _tomar sigue alineando con `texto`.
    t = t.lower()
    palabras = len(t.split())
    if _CANCELAR_TIMER.match(t):
        return "timer_cancel", "", ""
    if palabras <= MAX_PALABRAS_TIMER and _POMODORO.search(t):
        return "pomodoro", "", ""
    if palabras <= MAX_PALABRAS_TIMER and _TIMER_PALABRA.search(t) and (minutos := temporizadores.duracion(t)):
        e = _PARA.search(t)
        return "timer", str(minutos), _tomar(texto, t, e, "e") if e else ""
    if (m := _AVISAME_EN.match(t)) and len(m.group("d").split()) <= 3 and (minutos := temporizadores.duracion(m.group("d"))):
        return "timer", str(minutos), ""
    if _PROBLEMAS_LISTA.match(t):
        return "issue_list", "", ""
    if m := _PROBLEMA.match(t):
        return "issue_add", _tomar(texto, t, m, "n"), ""
    if m := _NOTAS_BUSCAR.match(t):
        return "notes_search", _tomar(texto, t, m, "q"), ""
    if _NOTAS_LEER.match(t):
        return "notes_read", "", ""
    if m := _NOTA.match(t) or _NOTA_PREFIJO.match(t):
        return "note", _tomar(texto, t, m, "t"), ""
    if _TAREAS_LISTA.match(t):
        return "tasks_list", "", ""
    if m := _LISTA_DE.match(t):
        return "tasks_list", _tomar(texto, t, m, "l"), ""
    if m := _TAREA_AGREGAR.match(t):
        return "task_add", _tomar(texto, t, m, "t"), _tomar(texto, t, m, "l")
    if m := _TAREA_HECHA_A.match(t):
        return "task_done", _tomar(texto, t, m, "t"), _tomar(texto, t, m, "l")
    if m := _TAREA_HECHA_B.match(t):
        return "task_done", _tomar(texto, t, m, "t"), ""
    if _BRIEFING.match(t):
        return "briefing", "", ""
    if _PANTALLA.match(t):
        return "pantalla", _original(texto, t), ""
    return None
