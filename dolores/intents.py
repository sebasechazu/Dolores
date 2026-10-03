"""Intents deterministas: el cambio de proyecto NUNCA pasa por el LLM (más rápido y más seguro)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_SWITCH = re.compile(
    r"^(?:/project\s+(?P<a>.+)"
    r"|(?:abr[ií]|activ[aá]|carg[aá]|cambi[aá]\s+(?:al?|de)|pas[aá](?:te)?\s+al?|trabajemos\s+en)\s+"
    r"(?:el\s+)?proyecto\s+(?P<b>.+)"
    r"|trabajemos\s+en\s+(?P<c>[A-Za-z]:[\\/].+|/.+))$",
    re.I,
)
_WHERE = re.compile(r"^(?:/where|.*\b(?:en\s+qu[eé]\s+proyecto|d[oó]nde)\s+(?:estoy|estamos)\b.*)$", re.I)
_LIST = re.compile(r"^(?:/projects|.*\blist[aá](?:me)?\s+(?:los\s+)?proyectos\b.*)$", re.I)
_RESTART = re.compile(r"^(?:/restart|reinici[aá]te|reinicia(?:r)?(?:te)?|aplic[aá]\s+los\s+cambios)\b", re.I)
_UNDO = re.compile(r"^(?:/undo|deshac[eé]|revert[ií])\s+(?:el\s+)?[uú]ltimo\s+cambio\b", re.I)
_YES = re.compile(r"^(?:s[ií]|dale|confirm[oa]|adelante|hacelo|ejecutalo|aprobado)\b", re.I)
_NO = re.compile(r"^(?:no|cancel[aá]|abort[aá]|par[aá]|rechazado)\b", re.I)


@dataclass
class Intent:
    kind: str  # switch | where | list | restart | undo | approve | reject | chat
    arg: str = ""


def parse(text: str, pending_approval: bool) -> Intent:
    t = text.strip().rstrip(".!?¿¡ ").lstrip("¿¡ ")
    if pending_approval:
        if _YES.match(t):
            return Intent("approve")
        if _NO.match(t):
            return Intent("reject")
    if m := _SWITCH.match(t):
        arg = next(g for g in m.groups() if g)
        if re.match(r"^([A-Za-z]:)?[\\/]", arg):  # ruta: solo quitar la cola hablada
            arg = re.split(r",\s*", arg, maxsplit=1)[0]
        else:  # nombre hablado: sin muletillas
            arg = re.split(r",|\s+(?:por\s+favor|porfa|dale|ahora|ya)\b", arg, maxsplit=1, flags=re.I)[0]
        return Intent("switch", arg.strip())
    if _RESTART.match(t):
        return Intent("restart")
    if _UNDO.match(t):
        return Intent("undo")
    if _WHERE.match(t):
        return Intent("where")
    if _LIST.match(t):
        return Intent("list")
    return Intent("chat", text)
