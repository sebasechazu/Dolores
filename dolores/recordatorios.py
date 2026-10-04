"""Recordatorios (dolores/recordatorios.py): Dolores te avisa sola cuando llega la hora.

"Recordame mañana a las nueve que llame al médico", "avisame en dos horas que saque la ropa". Se guardan en
memoria/recordatorios.json (privado, fuera de git) y sobreviven a los reinicios: si Dolores estaba apagada cuando
llegó la hora, avisa al volver. La fecha y la hora se entienden con reglas fijas en español, sin gastar ninguna IA.
"""
from __future__ import annotations

import json
import re
import threading
import unicodedata
import uuid
from datetime import datetime, timedelta

from . import global_memory

PATH = global_memory.MEMORY_DIR / "recordatorios.json"
_lock = threading.Lock()
MAX_PENDIENTES = 100
MAX_CHARS = 200

_NUMEROS = {"un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
            "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
            "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiuna": 21,
            "veintiuno": 21, "veintidos": 22, "veintitres": 23, "treinta": 30,
            "cuarenta": 40, "cuarenta y cinco": 45, "sesenta": 60}
_DIAS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}
_NOMBRE_DIA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_PARTE = {"manana": 9, "tarde": 16, "noche": 21}  # hora por defecto de "a la tarde", "a la noche"...
_N = r"(?:\d{1,3}|" + "|".join(sorted((re.escape(k) for k in _NUMEROS), key=len, reverse=True)) + r")"


def _fold(texto: str) -> str:
    """Minúsculas y sin tildes, letra por letra: el largo no cambia y los índices valen para el texto original."""
    return "".join(unicodedata.normalize("NFD", c)[0] for c in texto.lower())  # también ñ -> n: "mañana" == "manana"


def _num(token: str) -> int:
    return int(token) if token.isdigit() else _NUMEROS.get(token, 0)


_REL = re.compile(rf"\b(?:en|dentro\s+de)\s+(?P<n>{_N})\s+(?P<u>minutos?|horas?|dias?|semanas?)\b")
_MEDIA_HORA = re.compile(r"\b(?:en|dentro\s+de)\s+media\s+hora\b")
_HORA_Y_MEDIA = re.compile(r"\b(?:en|dentro\s+de)\s+(?P<n>una|un|dos|tres)\s+horas?\s+y\s+media\b")
_PASADO = re.compile(r"\bpasado\s+manana\b")
_MANANA = re.compile(r"(?<![a-z])(?<!la )(?<!esta )manana(?![a-z])")
_HOY = re.compile(r"\bhoy\b")
_DIA_SEMANA = re.compile(r"\b(?:el\s+(?:proximo\s+)?|este\s+|proximo\s+)?(?P<d>lunes|martes|miercoles|jueves|viernes|sabado|domingo)\b")
_PARTE_DIA = re.compile(r"\b(?:esta|a\s+la|por\s+la|en\s+la)\s+(?P<p>manana|tarde|noche)\b")
_MEDIODIA = re.compile(r"\b(?:al\s+)?mediodia\b")
_HORA = re.compile(
    rf"\ba\s+la(?:s)?\s+(?P<h>{_N})(?:\s*(?::|\.|h\b)\s*(?P<m>\d{{2}})|\s+y\s+(?P<ym>media|cuarto|{_N})|\s+(?P<m2>\d{{2}}))?"
    r"(?:\s*(?:hs|h|horas)\b)?(?:\s+de\s+la\s+(?P<pd>manana|tarde|noche))?")
_SOBRAN = re.compile(r"^(?:\s|[,.;:])*(?:que|de|para|a|el|la|y)\b\s*", re.I)


def parsear(texto: str, ahora: datetime | None = None) -> tuple[datetime, str] | None:
    """(cuándo, qué) de "mañana a las nueve que llame al médico"; None si no hay ninguna referencia de tiempo."""
    ahora = (ahora or datetime.now()).replace(second=0, microsecond=0)
    t = _fold(texto)
    spans: list[tuple[int, int]] = []
    cuando = None

    def tomar(m: re.Match) -> None:
        spans.append(m.span())

    if (m := _HORA_Y_MEDIA.search(t)):
        cuando = ahora + timedelta(hours=_num(m.group("n")), minutes=30)
        tomar(m)
    elif (m := _MEDIA_HORA.search(t)):
        cuando = ahora + timedelta(minutes=30)
        tomar(m)
    elif (m := _REL.search(t)):
        n, u = _num(m.group("n")), m.group("u")
        paso = (timedelta(minutes=n) if u.startswith("min") else timedelta(hours=n) if u.startswith("hora")
                else timedelta(days=n) if u.startswith("dia") else timedelta(weeks=n))
        cuando = ahora + paso
        tomar(m)
    if cuando is not None:
        return cuando, _limpiar(texto, spans)

    dia = None
    if (m := _PASADO.search(t)):
        dia, _ = ahora.date() + timedelta(days=2), tomar(m)
    elif (m := _MANANA.search(t)):
        dia, _ = ahora.date() + timedelta(days=1), tomar(m)
    elif (m := _HOY.search(t)):
        dia, _ = ahora.date(), tomar(m)
    elif (m := _DIA_SEMANA.search(t)):
        faltan = (_DIAS[m.group("d")] - ahora.weekday()) % 7
        dia, _ = ahora.date() + timedelta(days=faltan or 7), tomar(m)

    hora = minuto = None
    pd = None
    if (m := _HORA.search(t)):
        h = _num(m.group("h"))
        mi = m.group("m") or m.group("m2")
        if mi is None and (ym := m.group("ym")):
            mi = {"media": "30", "cuarto": "15"}.get(ym, str(_num(ym)))
        minuto = int(mi) if mi else 0
        pd = m.group("pd")
        if pd in ("tarde", "noche") and h < 12:
            h += 12
        elif pd == "manana" and h == 12:
            h = 0
        elif pd is None and 1 <= h <= 6:
            h += 12  # "a las 3" sin más: nadie se pone un recordatorio a las 3 de la madrugada
        if not 0 <= h <= 23 or not 0 <= minuto <= 59:
            return None
        hora = h
        tomar(m)
    elif (m := _MEDIODIA.search(t)):
        hora, minuto = 12, 0
        tomar(m)
    elif (m := _PARTE_DIA.search(t)):
        hora, minuto = _PARTE[m.group("p")], 0
        tomar(m)

    if dia is None and hora is None:
        return None
    if hora is None:
        hora, minuto = 9, 0  # solo un día: a la mañana
    cuando = datetime.combine(dia or ahora.date(), datetime.min.time()).replace(hour=hora, minute=minuto or 0)
    if dia is None and cuando <= ahora:
        cuando += timedelta(days=1)  # "a las 8" cuando ya pasaron las 8: mañana
    if cuando <= ahora:
        return None
    return cuando, _limpiar(texto, spans)


def _limpiar(texto: str, spans: list[tuple[int, int]]) -> str:
    """El texto sin las frases de tiempo y sin el 'que'/'de' que quedó colgando."""
    salida, previo = [], 0
    for ini, fin in sorted(spans):
        salida.append(texto[previo:ini])
        previo = fin
    salida.append(texto[previo:])
    resto = " ".join("".join(salida).split())
    for _ in range(3):
        resto = _SOBRAN.sub("", resto).strip(" ,.;:")
    return resto[:MAX_CHARS]


# ---------------------------------------------------------------- almacenamiento

def _cargar() -> list[dict]:
    try:
        datos = json.loads(PATH.read_text(encoding="utf-8"))
        return [d for d in datos if isinstance(d, dict) and "cuando" in d and "texto" in d]
    except (OSError, ValueError):
        return []


def _guardar(datos: list[dict]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")


def crear(cuando: datetime, texto: str) -> str:
    """Guarda un recordatorio y devuelve su id. Lanza ValueError si no tiene texto."""
    texto = " ".join((texto or "").split())[:MAX_CHARS]
    if not texto:
        raise ValueError("Falta qué recordarte.")
    with _lock:
        datos = [d for d in _cargar() if not d.get("hecho")][-(MAX_PENDIENTES - 1):]
        iso = cuando.replace(second=0, microsecond=0).isoformat()
        for previo in datos:  # el mismo aviso a la misma hora no se duplica (el comando y el aprendizaje pueden coincidir)
            if previo["cuando"] == iso and _fold(previo["texto"]) == _fold(texto):
                return previo["id"]
        rid = uuid.uuid4().hex[:8]
        datos.append({"id": rid, "cuando": cuando.replace(second=0, microsecond=0).isoformat(), "texto": texto})
        _guardar(datos)
    return rid


def pendientes() -> list[dict]:
    """Los que faltan, del más próximo al más lejano."""
    return sorted((d for d in _cargar() if not d.get("hecho")), key=lambda d: d["cuando"])


def reclamar_vencidos(ahora: datetime | None = None) -> list[dict]:
    """Los que ya llegaron a su hora: se marcan como hechos al devolverlos, así dos ventanas no avisan el mismo."""
    ahora = ahora or datetime.now()
    with _lock:
        datos = _cargar()
        vencidos = [d for d in datos if not d.get("hecho") and d["cuando"] <= ahora.isoformat()]
        if vencidos:
            for d in vencidos:
                d["hecho"] = True
            _guardar([d for d in datos if not d.get("hecho")])
    return sorted(vencidos, key=lambda d: d["cuando"])


def borrar(fragmento: str = "") -> int:
    """Borra los pendientes que contienen el fragmento (todos si viene vacío). Devuelve cuántos."""
    aguja = _fold(fragmento or "").strip()
    with _lock:
        datos = [d for d in _cargar() if not d.get("hecho")]
        quedan = [d for d in datos if aguja and aguja not in _fold(d["texto"])]
        _guardar(quedan)
    return len(datos) - len(quedan)


def hablado(cuando: datetime, ahora: datetime | None = None) -> str:
    """'hoy a las 18:30', 'mañana a las 9', 'el viernes a las 9', 'el 12/10 a las 9'."""
    ahora = ahora or datetime.now()
    hora = f"{cuando.hour}" if cuando.minute == 0 else f"{cuando.hour}:{cuando.minute:02d}"
    dias = (cuando.date() - ahora.date()).days
    if dias == 0:
        dia = "hoy"
    elif dias == 1:
        dia = "mañana"
    elif 1 < dias < 7:
        dia = f"el {_NOMBRE_DIA[cuando.weekday()]}"
    else:
        dia = f"el {cuando.day}/{cuando.month}"
    return f"{dia} a las {hora}"


def resumen_para_voz(ahora: datetime | None = None, max_items: int = 4) -> str:
    """Los próximos recordatorios en una frase corta para decir."""
    lista = pendientes()
    if not lista:
        return "No tenés recordatorios pendientes."
    ahora = ahora or datetime.now()
    partes = [f"{hablado(datetime.fromisoformat(d['cuando']), ahora)}: {d['texto']}" for d in lista[:max_items]]
    mas = f" Y {len(lista) - max_items} más." if len(lista) > max_items else ""
    return f"Tenés {len(lista)}. " + ". ".join(partes) + "." + mas
