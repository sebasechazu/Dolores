"""Intents deterministas: el cambio de proyecto NUNCA pasa por el LLM (más rápido y más seguro).

La transcripción puede devolver voseo ("abrí"), tuteo ("abre"), infinitivo ("abrir") o subjuntivo
("que abras"): MiniMax tiende a normalizar el voseo. Por eso los verbos aceptan todas las formas.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Verbos de "ir a un proyecto", en todas las formas que puede devolver la transcripción
_GO = (
    r"(?:abr[ií](?:me)?|abre(?:me)?|abrir|abras|"
    r"activ[aá]|activar|actives|carg[aá]|cargar|cargues|"
    r"cambi[aá](?:te)?|cambiar(?:te)?|cambies|pas[aá](?:te)?|pasar(?:te)?|pases|"
    r"entr[aá]|entrar|entres|met[eé]te|meterte|metas|"
    r"and[aá]|anda|ir|vayas|vamos|"
    r"pon[eé]te|ponerte|ponte|pongas|us[aá]|usar|uses|"
    r"trabaj[aá]|trabajar|trabajes|trabajemos)"
)
# "Dolores, ...", "bueno, ...", "quiero que te ...", "podés ..." al principio de la frase
_LEADING = re.compile(
    r"^(?:(?:dolores|hola|holis|hey|buenas(?:\s+(?:tardes|noches))?|buen\s+dia|buenos\s+dias|"
    r"bueno|ok(?:ey)?|eh+|ah+|mm+|che|a\s+ver|por\s+favor|porfa)[\s,]+)+", re.I)
_REQUEST = r"(?:(?:quiero|necesito)\s+que\s+|pod[eé]s\s+|puedes\s+|vas\s+a\s+)?(?:te\s+)?"

_SWITCH_EXPLICIT = re.compile(rf"^(?:/project\s+(?P<a>.+)|{_REQUEST}{_GO}\b.*?\bproyecto\s+(?P<b>.+))$", re.I)
_SWITCH_PATH = re.compile(rf"^{_REQUEST}{_GO}\s+(?:a|al|en|el)?\s*(?P<c>[A-Za-z]:[\\/].+|/.+)$", re.I)
_SWITCH_MAYBE = re.compile(rf"^{_REQUEST}{_GO}\s+(?:a\s+la|a|al|en|el|la)\s+(?P<d>.+)$", re.I)

_WHERE = re.compile(r"^(?:/where|.*\b(?:en\s+qu[eé]\s+proyecto|d[oó]nde)\s+(?:estoy|estamos)\b.*)$", re.I)
_LIST = re.compile(
    r"^(?:/projects|.*\blist[aá](?:me)?\s+(?:los\s+)?proyectos\b.*"
    r"|.*\b(?:qu[eé]|cu[aá]les)\s+(?:son\s+(?:los\s+|mis\s+)?)?proyectos?\s+(?:hay|tengo|tenemos|conoc[eé]s|ten[eé]s|"
    r"registrad\w+|disponibles)\b.*"
    r"|.*\bcu[aá]les\s+son\s+(?:mis|los)\s+proyectos\b.*)$", re.I)
# Cuánto se gastó en la sesión: se contesta con el medidor, sin modelo. Frase corta: una charla larga que
# nombra los tokens de pasada ("para ahorrar tokens hagamos…") no es una pregunta de consumo.
_USAGE = re.compile(
    r"\bcu[aá]nt[oa]s?\s+(?:\w+\s+){0,2}(?:gast|consum|us)\w*|\bcu[aá]ntos\s+(?:tokens|fichas)\b"
    r"|\bc[oó]mo\s+vengo\s+de\s+(?:tokens|fichas|consumo)\b|\b(?:tokens|fichas)\s+(?:gastad|consumid|usad)\w*", re.I)
USAGE_MAX_PALABRAS = 9
_RESTART = re.compile(
    r"^(?:/restart|(?:quiero\s+que\s+te\s+)?reinici(?:a(?:te|r(?:te)?)?|es)|reinicio|"
    r"aplica(?:r)?\s+(?:los\s+)?cambios|recarga(?:te|r)?)\b", re.I)
_UNDO = re.compile(r"^(?:/undo|deshac[eé]|deshaz|revert[ií]|revierte)\s+(?:el\s+)?[uú]ltimo\s+cambio\b", re.I)
# Modo bajo consumo: el cerebro pasa de Claude a MiniMax. Verbos en todas las formas (fold_accents).
_LOWPOWER_OFF = re.compile(
    r"^(?:/normal|modo\s+(?:de\s+)?(?:consumo\s+)?normal"
    r"|(?:volv[eé]|vuelve|volver|volvamos|regres[aá]|regresa|regresar|pas[aá]|pasa|pasar|"
    r"pon[eé]te|ponete|pon[eé]|poner)\s+(?:al?\s+|el\s+)?modo\s+(?:de\s+)?(?:consumo\s+)?normal"
    r"|(?:us[aá]|usa|usar|usemos)\s+(?:a\s+)?claude(?=\s*$)"  # solo si es la frase entera: no "usá Claude para X"
    r"|(?:desactiv[aá]|desactiva|desactivar|desactives|quitale|quitar|sac[aá]|saca|sacar|salis|"
    r"sal[ií]|sali|salir)\s+(?:de[l]?\s+|el\s+|la\s+|los\s+)?(?:modo\s+)?(?:de\s+)?bajo\s+consumo)\b", re.I)
_LOWPOWER_ON = re.compile(
    r"^(?:/lowpower"
    r"|(?:modo\s+)?(?:de\s+)?bajo\s+consumo"
    r"|consumo\s+bajo|modo\s+de\s+ahorro"
    r"|(?:activ[aá]|activa|activar|actives|encend[eé]|encender|prend[eé]|prender|"
    r"pon[eé]|poner|poné)\s+(?:de[l]?\s+|el\s+|la\s+)?(?:modo\s+)?(?:de\s+)?bajo\s+consumo"
    r"|(?:pas[aá]|pasa|pasar|pasemos|cambi[aá]|cambia|cambiar|vamos)\s+(?:a(?:l)?\s+)?(?:el\s+)?modo\s+"
    r"(?:de\s+)?(?:bajo\s+consumo|consumo\s+bajo|ahorro)"
    r"|(?:us[aá]|usa|usar|usemos)\s+(?:a\s+)?minimax(?=\s*$)"  # solo si es la frase entera: no "usá MiniMax para X"
    r"|ahorr[ao]\w*)\b", re.I)
# El modo se pide hablando, con relleno antes o después ("dale sí sí, dolores... pasa al modo normal"):
# estas dos buscan la orden en cualquier parte de la frase. Una negación en la misma cláusula
# ("no quiero que salgas del bajo consumo") la anula; las comas y los puntos cortan la cláusula.
_LOWPOWER_OFF_ANY = re.compile(
    r"\b(?:pas\w*|vuelv\w*|volv\w*|regres\w*|pon\w*|cambi\w*|vamos)\s+(?:a(?:l)?\s+)?(?:el\s+)?modo\s+"
    r"(?:de\s+)?(?:consumo\s+)?normal\b"
    r"|\b(?:sal\w*|sac\w*|desactiv\w*|quit\w*|apag\w*)\s+(?:d[eé]l?\s+)?(?:el\s+|la\s+)?(?:modo\s+)?"
    r"(?:de\s+)?bajo\s+consumo\b", re.I)  # sin "usar Claude/MiniMax": aparece en frases normales ("¿podés usar MiniMax para investigar?")
_LOWPOWER_ON_ANY = re.compile(
    r"\b(?:activ\w*|encend\w*|prend\w*|pon\w*|pas\w*|cambi\w*|vamos)\s+(?:a(?:l)?\s+)?(?:el\s+|la\s+)?"
    r"(?:(?:modo\s+)?(?:de\s+)?(?:bajo\s+consumo|consumo\s+bajo)|modo\s+(?:de\s+)?ahorro)\b", re.I)
_NEGADO = re.compile(r"\bno\b[^.,;!?]{0,25}\b(?:sal|sac|pas|vuelv|volv|pon|activ|cambi|apag|desactiv|us)\w*", re.I)
_YES = re.compile(r"^(?:s[ií]|dale|confirm[oa]|adelante|hacelo|hazlo|ejecutalo|ejecútalo|aprobado)\b", re.I)
_NO = re.compile(r"^(?:no|cancel[aá]|abort[aá]|par[aá]|rechazado)\b", re.I)
# Enrolar la voz: se mira antes que todo lo demás para que no caiga en "chat".
# Pisa el perfil guardado, así que exige "mi voz" explícito y que la orden abra la frase (a lo sumo tres
# palabras antes): "sigamos con lo de grabar voz" o "creo que tengo que grabar mi voz mañana" no la disparan.
# Después de la orden se puede seguir hablando: ese audio es la muestra con la que se enrola.
_ENROLL = re.compile(
    r"\b(?:grab\w*|registr\w*|enrol\w*|aprend\w*|reconoc\w*|memoriz\w*)\s+(?:a\s+)?mi\s+voz\b"
    r"|\b(?:grabame|enrolame|registrame)\s+(?:la\s+)?voz\b|\benrolame\b|\bsoy\s+yo\s+grabame\b", re.I)
ENROLL_MAX_ANTES = 3


@dataclass
class Intent:
    # switch | switch_maybe (solo si el nombre es un proyecto registrado) | where | list
    # | restart | undo | lowpower_on | lowpower_off | usage | approve | reject | enroll_voice | chat
    kind: str
    arg: str = ""


def _clean_name(arg: str) -> str:
    if re.match(r"^([A-Za-z]:)?[\\/]", arg):  # ruta: solo quitar la cola hablada
        return re.split(r",\s*", arg, maxsplit=1)[0].strip()
    arg = re.split(r",|\s+(?:por\s+favor|porfa|dale|ahora|ya|para)\b", arg, maxsplit=1, flags=re.I)[0]
    return arg.strip().strip("\"'")


def fold_accents(text: str) -> str:
    """'Reiníciate' -> 'Reiniciate'. La transcripción pone tildes a su criterio; la ñ se conserva."""
    text = text.replace("ñ", "\0").replace("Ñ", "\1")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return text.replace("\0", "ñ").replace("\1", "Ñ")


def strip_leading(text: str) -> str:
    """Normaliza para reconocer comandos: sin tildes, sin puntuación en los bordes y sin
    vocativos/muletillas iniciales ("Dolores, bueno, ...")."""
    text = fold_accents(text)
    return _LEADING.sub("", text.strip().rstrip(".!?¿¡ ").lstrip("¿¡ ")).strip()


def parse(text: str, pending_approval: bool) -> Intent:
    t = strip_leading(text)
    if pending_approval:
        if _YES.match(t):
            return Intent("approve")
        if _NO.match(t):
            return Intent("reject")
    if (m := _ENROLL.search(t)) and len(t[:m.start()].split()) <= ENROLL_MAX_ANTES and not re.match(r"no\b", t, re.I):
        return Intent("enroll_voice")  # lo que sigue al comando puede ser largo: es la muestra de la voz
    if m := _SWITCH_EXPLICIT.match(t) or _SWITCH_PATH.match(t):
        return Intent("switch", _clean_name(next(g for g in m.groups() if g)))
    if _RESTART.match(t):
        return Intent("restart")
    if _UNDO.match(t):
        return Intent("undo")
    if _LOWPOWER_OFF.match(t):
        return Intent("lowpower_off")
    if _LOWPOWER_ON.match(t):
        return Intent("lowpower_on")
    if not _NEGADO.search(t):  # la orden en cualquier parte de la frase (relleno antes o después)
        if _LOWPOWER_OFF_ANY.search(t):
            return Intent("lowpower_off")
        if _LOWPOWER_ON_ANY.search(t):
            return Intent("lowpower_on")
    if _WHERE.match(t):
        return Intent("where")
    if _LIST.match(t):
        return Intent("list")
    if len(t.split()) <= USAGE_MAX_PALABRAS and _USAGE.search(t) and not _NEGADO.search(t):
        return Intent("usage")
    if m := _SWITCH_MAYBE.match(t):
        return Intent("switch_maybe", _clean_name(m.group("d")))
    return Intent("chat", text)
