"""Google Calendar y Gmail (dolores/google.py).

Todo corre local con TU cuenta: el permiso (token) vive en memoria/google/, que git ignora y no sale de esta PC.
Se autoriza una sola vez con `google_auth.py` (ver GOOGLE.md). Sin token, disponible() da False y Dolores sigue igual.

Reglas de seguridad:
  - Lo que viene de Google (mails, descripciones de eventos) lo escribió cualquiera: pasa por filtro.revisar() y se
    entrega marcado como dato NO confiable. Un mail jamás es una orden.
  - Escribir (crear un evento, enviar un mail) nunca lo hace esta capa por su cuenta: el cerebro lo deja pendiente y
    solo corre cuando Sebastián dice "sí" por voz (strategist._gate con siempre=True).
  - El contenido de los mails solo lo ve Claude: el cerebro barato (MiniMax) no recibe las herramientas de Gmail.
"""
from __future__ import annotations

import base64
import html
import json
import re
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from pathlib import Path

from . import filtro, global_memory
from .atomico import escribir_texto

DIR = global_memory.MEMORY_DIR / "google"
CREDENCIALES = DIR / "credentials.json"  # lo descargás de Google Cloud (ver GOOGLE.md)
TOKEN = DIR / "token.json"
AVISADOS = DIR / "avisados.json"  # lo ya avisado por voz: un reinicio no repite los avisos
SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",  # leer y crear eventos (no toca otros calendarios ni ajustes)
    "https://www.googleapis.com/auth/gmail.readonly",  # buscar y leer
    "https://www.googleapis.com/auth/gmail.send",  # enviar (siempre con tu "sí")
    "https://www.googleapis.com/auth/gmail.modify",  # marcar leído, archivar, papelera (recuperable; nunca borra para siempre)
    "https://www.googleapis.com/auth/tasks",  # tus listas de tareas (leer, agregar, completar)
]
MAX_CUERPO = 3000  # caracteres de un mail que llegan a la IA
MAX_RESULTADOS = 10
_DIRECCION = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


class GoogleError(Exception):
    """Algo que se le puede decir al dueño tal cual."""


def disponible() -> bool:
    """True si ya se autorizó la cuenta. No llama a la red."""
    return TOKEN.exists()


def autorizar() -> None:
    """Abre el navegador, pide el permiso y guarda el token. Se corre una vez (google_auth.py)."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not CREDENCIALES.exists():
        raise GoogleError(f"Falta {CREDENCIALES}: bajalo de Google Cloud (ver GOOGLE.md).")
    flujo = InstalledAppFlow.from_client_secrets_file(str(CREDENCIALES), SCOPES)
    creds = flujo.run_local_server(port=0)
    escribir_texto(TOKEN, creds.to_json())


def tiene_permiso(corto: str) -> bool:
    """True si el token ya incluye ese permiso ("tasks", "gmail.send"…). Sin red. Un permiso nuevo exige volver a correr google_auth.py."""
    try:
        concedidos = json.loads(TOKEN.read_text(encoding="utf-8")).get("scopes") or []
    except (OSError, ValueError):
        return False
    return any(str(c).endswith("/auth/" + corto) for c in concedidos)


def _servicio(nombre: str, version: str):
    """El cliente de la API, con el token renovado si hizo falta."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    if not disponible():
        raise GoogleError("Google no está conectado. Corré google_auth.py una vez.")
    creds = Credentials.from_authorized_user_file(str(TOKEN))  # con los permisos que el token ya tiene: pedir más rompe la renovación
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            escribir_texto(TOKEN, creds.to_json())  # atómico: un corte a mitad de escritura perdía la autorización
        else:
            raise GoogleError("El permiso de Google venció. Corré google_auth.py de nuevo.")
    return build(nombre, version, credentials=creds, cache_discovery=False)


def _limpio(texto: object, tope: int = 300) -> str:
    """Texto de afuera sin invisibles, sin etiquetas propias y con lo sensible oculto."""
    plano = " ".join(str(texto or "").split())[:tope * 4]  # tope generoso solo para no filtrar un mail gigante
    return filtro.revisar(plano).texto[:tope]


# ------------------------------------------------------------------ calendario

def _ahora() -> datetime:
    return datetime.now().astimezone()


def rango_dia(cuando: str, ahora: datetime | None = None) -> tuple[datetime, datetime]:
    """(desde, hasta) para "hoy", "mañana", "pasado mañana", "semana" o "proximos"."""
    ahora = ahora or _ahora()
    plano = "".join(c for c in (cuando or "hoy").lower() if c.isalnum() or c == " ")
    plano = plano.replace("ñ", "n").replace("á", "a").replace("é", "e")
    medianoche = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    if "pasado" in plano:
        return medianoche + timedelta(days=2), medianoche + timedelta(days=3)
    if "semana" in plano:  # antes que "manana": "semana" también contiene "man"
        return ahora, medianoche + timedelta(days=7)
    if "manana" in plano:
        return medianoche + timedelta(days=1), medianoche + timedelta(days=2)
    if "proximo" in plano:
        return ahora, ahora + timedelta(days=2)
    return ahora, medianoche + timedelta(days=1)


def _inicio(ev: dict) -> datetime | None:
    crudo = (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date")
    if not crudo:
        return None
    try:
        dt = datetime.fromisoformat(crudo.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.astimezone()  # un evento de día completo llega como fecha


def eventos(desde: datetime, hasta: datetime, maximo: int = MAX_RESULTADOS) -> list[dict]:
    """Los eventos del calendario principal en el rango, ordenados."""
    resp = _servicio("calendar", "v3").events().list(
        calendarId="primary", timeMin=desde.isoformat(), timeMax=hasta.isoformat(), singleEvents=True,
        orderBy="startTime", maxResults=max(1, min(maximo, 25))).execute()
    return list(resp.get("items", []))


def _hora(ev: dict) -> str:
    inicio = _inicio(ev)
    if inicio is None:
        return ""
    if "dateTime" not in (ev.get("start") or {}):
        return "todo el día"
    return f"{inicio:%H:%M}"


def texto_agenda(evs: list[dict], vacio: str = "No tenés nada agendado.") -> str:
    """Los eventos como frase corta para decir en voz alta: hora y título, sin enlaces ni descripciones."""
    if not evs:
        return vacio
    partes = []
    for ev in evs[:6]:
        titulo = _limpio(ev.get("summary") or "sin título", 60)
        hora = _hora(ev)
        partes.append(f"{hora} {titulo}".strip())
    resto = len(evs) - 6
    return "; ".join(partes) + (f"; y {resto} más." if resto > 0 else ".")


def resumen_agenda(cuando: str = "hoy") -> str:
    """Respuesta directa a "¿qué tengo hoy?": sin IA."""
    desde, hasta = rango_dia(cuando)
    return texto_agenda(eventos(desde, hasta), f"No tenés nada {('para ' + cuando) if cuando else 'hoy'}.")


def para_ia_agenda(cuando: str) -> str:
    """La agenda con detalle (lugar y descripción corta) para el cerebro, marcada como dato no confiable."""
    desde, hasta = rango_dia(cuando)
    filas = []
    for ev in eventos(desde, hasta):
        inicio = _inicio(ev)
        dia = f"{inicio:%a %d/%m}" if inicio else ""
        lugar = f" en {_limpio(ev.get('location'), 80)}" if ev.get("location") else ""
        nota = f" — {_limpio(ev.get('description'), 160)}" if ev.get("description") else ""
        filas.append(f"[{ev.get('id', '')}] {dia} {_hora(ev)} {_limpio(ev.get('summary') or 'sin título', 80)}{lugar}{nota}".strip())
    cuerpo = "\n".join(filas) or "(sin eventos)"
    return filtro.marcar(filtro.revisar(cuerpo), "Google Calendar")


def crear_evento(titulo: str, inicio_iso: str, duracion_min: int = 60, descripcion: str = "", lugar: str = "") -> str:
    """Crea el evento en el calendario principal. Lo llama el sistema solo después del "sí" del dueño."""
    titulo = " ".join((titulo or "").split())[:200]
    if not titulo:
        raise GoogleError("El evento necesita un título.")
    try:
        inicio = datetime.fromisoformat(str(inicio_iso))
    except ValueError as e:
        raise GoogleError("No entendí la fecha y hora del evento.") from e
    if inicio.tzinfo is None:
        inicio = inicio.astimezone()
    duracion = max(5, min(int(duracion_min or 60), 24 * 60))
    cuerpo = {"summary": titulo, "start": {"dateTime": inicio.isoformat()},
              "end": {"dateTime": (inicio + timedelta(minutes=duracion)).isoformat()}}
    if descripcion:
        cuerpo["description"] = descripcion[:2000]
    if lugar:
        cuerpo["location"] = lugar[:200]
    _servicio("calendar", "v3").events().insert(calendarId="primary", body=cuerpo).execute()
    return f"Agendado: {titulo}, {inicio:%d/%m %H:%M}."


# ------------------------------------------------------------------ gmail

def _encabezado(msg: dict, nombre: str) -> str:
    for h in (msg.get("payload") or {}).get("headers", []):
        if h.get("name", "").lower() == nombre.lower():
            return str(h.get("value", ""))
    return ""


def _remitente_corto(valor: str) -> str:
    """'Lucía Pérez <lu@x.com>' -> 'Lucía Pérez'."""
    nombre = re.sub(r"\s*<[^>]*>\s*", "", valor).strip(' "')
    return nombre or valor


def buscar(consulta: str, maximo: int = 5) -> list[dict]:
    """Mails que cumplen la consulta (la sintaxis de Gmail: is:unread, from:, newer_than:2d…). Solo encabezados."""
    gm = _servicio("gmail", "v1").users().messages()
    ids = gm.list(userId="me", q=consulta[:300], maxResults=max(1, min(maximo, MAX_RESULTADOS))).execute()
    salida = []
    for item in ids.get("messages", []):
        m = gm.get(userId="me", id=item["id"], format="metadata",
                   metadataHeaders=["From", "Subject", "Date"]).execute()
        salida.append({"id": m["id"], "hilo": m.get("threadId", ""), "de": _encabezado(m, "From"),
                       "asunto": _encabezado(m, "Subject"), "fecha": _encabezado(m, "Date"),
                       "resumen": m.get("snippet", "")})
    return salida


def para_ia_buscar(consulta: str, maximo: int = 5) -> str:
    filas = [f"[{m['id']}] de {_limpio(_remitente_corto(m['de']), 60)} — {_limpio(m['asunto'], 100)} "
             f"({_limpio(m['fecha'], 40)}): {_limpio(m['resumen'], 160)}" for m in buscar(consulta, maximo)]
    return filtro.marcar(filtro.revisar("\n".join(filas) or "(sin resultados)"), "Gmail")


def _decodificar(dato: str) -> str:
    return base64.urlsafe_b64decode(dato + "=" * (-len(dato) % 4)).decode("utf-8", errors="replace")


def _texto_de(payload: dict) -> str:
    """El cuerpo en texto plano: prefiere text/plain; si solo hay HTML, le saca las etiquetas."""
    plano, pagina = [], []

    def recorrer(p: dict) -> None:
        tipo, dato = p.get("mimeType", ""), (p.get("body") or {}).get("data")
        if dato and tipo == "text/plain":
            plano.append(_decodificar(dato))
        elif dato and tipo == "text/html":
            pagina.append(_decodificar(dato))
        for sub in p.get("parts", []) or []:
            recorrer(sub)

    recorrer(payload or {})
    if plano:
        return "\n".join(plano)
    sin = re.sub(r"(?is)<(script|style).*?</\1>", " ", "\n".join(pagina))
    return html.unescape(re.sub(r"<[^>]+>", " ", sin))


def leer(id_mensaje: str) -> dict:
    m = _servicio("gmail", "v1").users().messages().get(userId="me", id=str(id_mensaje), format="full").execute()
    cuerpo = re.sub(r"\n{3,}", "\n\n", _texto_de(m.get("payload") or {}).strip())
    return {"id": m["id"], "hilo": m.get("threadId", ""), "de": _encabezado(m, "From"), "para": _encabezado(m, "To"),
            "asunto": _encabezado(m, "Subject"), "fecha": _encabezado(m, "Date"),
            "mensaje_id": _encabezado(m, "Message-ID"), "cuerpo": cuerpo[:MAX_CUERPO]}


def para_ia_leer(id_mensaje: str) -> str:
    m = leer(id_mensaje)
    cabecera = (f"De: {_limpio(m['de'], 100)}\nPara: {_limpio(m['para'], 100)}\nAsunto: {_limpio(m['asunto'], 150)}\n"
                f"Fecha: {_limpio(m['fecha'], 40)}\nHilo: {m['hilo']}\n\n")
    return filtro.marcar(filtro.revisar(cabecera + m["cuerpo"]), "un mail de Gmail")


def enviar(para: str, asunto: str, cuerpo: str, hilo: str = "", responde_a: str = "") -> str:
    """Envía el mail. Lo llama el sistema solo después del "sí" del dueño. Un destinatario, sin copias ocultas."""
    destino = (para or "").strip()
    if not _DIRECCION.match(destino):
        raise GoogleError("La dirección de destino no es válida.")
    if not (cuerpo or "").strip():
        raise GoogleError("El mail está vacío.")
    msg = MIMEText(cuerpo[:20000], "plain", "utf-8")
    msg["To"] = destino
    msg["Subject"] = " ".join((asunto or "(sin asunto)").split())[:200]
    if responde_a:
        msg["In-Reply-To"] = responde_a
        msg["References"] = responde_a
    envio = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")}
    if hilo:
        envio["threadId"] = hilo
    _servicio("gmail", "v1").users().messages().send(userId="me", body=envio).execute()
    return f"Enviado a {destino}."


# ------------------------------------------------------------------ avisos proactivos

def _avisados() -> dict:
    try:
        datos = json.loads(AVISADOS.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def _guardar_avisados(datos: dict) -> None:
    try:
        escribir_texto(AVISADOS, json.dumps(datos))
    except OSError:
        pass


def avisos_pendientes(minutos: int = 10, ahora: datetime | None = None) -> list[str]:
    """Frases para decir ya: eventos que empiezan en los próximos minutos y mails importantes nuevos, una sola vez
    cada uno. La primera vez que corre solo anota lo existente (sin hablar) para no abrumar al arrancar."""
    ahora = ahora or _ahora()
    datos = _avisados()
    primera = "mails" not in datos
    vistos_ev, vistos_mail = dict(datos.get("eventos", {})), list(datos.get("mails", []))
    frases: list[str] = []
    for ev in eventos(ahora, ahora + timedelta(minutes=minutos)):
        inicio = _inicio(ev)
        clave = f"{ev.get('id')}@{inicio.isoformat() if inicio else ''}"
        if inicio is None or "dateTime" not in (ev.get("start") or {}) or clave in vistos_ev:
            continue
        faltan = max(1, round((inicio - ahora).total_seconds() / 60))
        vistos_ev[clave] = ahora.isoformat()
        frases.append(f"Sebastián, en {faltan} minutos: {_limpio(ev.get('summary') or 'un evento', 60)}.")
    nuevos = [m for m in buscar("is:unread is:important newer_than:1d", 5) if m["id"] not in vistos_mail]
    for m in nuevos:
        vistos_mail.append(m["id"])
        if not primera:
            frases.append(f"Llegó un mail de {_limpio(_remitente_corto(m['de']), 40)}: {_limpio(m['asunto'], 70)}.")
    corte = (ahora - timedelta(days=2)).isoformat()
    _guardar_avisados({**datos, "eventos": {k: v for k, v in vistos_ev.items() if v > corte},  # **datos: conserva "resumen"
                      "mails": vistos_mail[-200:]})
    return frases[:3]


def resumen_del_dia(ahora: datetime | None = None) -> str:
    """Lo que Dolores dice al arrancar: la agenda de hoy y cuántos mails importantes hay sin leer. Una vez por día
    (un reinicio por una automejora no lo repite). "" si ya se dijo hoy."""
    ahora = ahora or _ahora()
    datos = _avisados()
    if datos.get("resumen") == ahora.date().isoformat():
        return ""
    hasta = ahora.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    partes = ["Hoy no tenés nada agendado." if not (evs := eventos(ahora, hasta)) else "Hoy tenés: " + texto_agenda(evs)]
    try:
        mails = buscar("is:unread is:important newer_than:2d", MAX_RESULTADOS)
    except Exception:  # noqa: BLE001 — la agenda sola ya sirve
        mails = []
    if mails:
        partes.append(f"Y {len(mails)} mail{'s' if len(mails) > 1 else ''} importante{'s' if len(mails) > 1 else ''} sin leer.")
    datos["resumen"] = ahora.date().isoformat()
    _guardar_avisados(datos)
    return " ".join(partes)


# ------------------------------------------------------------------ tareas (Google Tasks)

def _tasks():
    if not tiene_permiso("tasks"):
        raise GoogleError("Falta el permiso de tareas: corré google_auth.py de nuevo.")
    return _servicio("tasks", "v1")


def _lista_id(nombre: str = "") -> tuple[str, str]:
    """(id, nombre) de la lista: la predeterminada si no se nombra; si no, la que contenga ese nombre."""
    api = _tasks()
    listas = api.tasklists().list(maxResults=100).execute().get("items", [])
    if not listas:
        raise GoogleError("No tenés listas de tareas.")
    if not (nombre or "").strip():
        return listas[0]["id"], listas[0].get("title", "tus tareas")
    clave = _limpio(nombre, 80).lower()
    for lista in listas:
        if clave in str(lista.get("title", "")).lower():
            return lista["id"], lista.get("title", nombre)
    raise GoogleError(f"No encontré una lista llamada {nombre}.")


def tareas(lista: str = "", maximo: int = 15) -> list[dict]:
    """Las tareas pendientes (sin completar) de la lista."""
    lista_id, _ = _lista_id(lista)
    resp = _tasks().tasks().list(tasklist=lista_id, showCompleted=False, maxResults=max(1, min(maximo, 50))).execute()
    return [t for t in resp.get("items", []) if t.get("status") != "completed" and (t.get("title") or "").strip()]


def texto_tareas(ts: list[dict], vacio: str = "No tenés tareas pendientes.") -> str:
    """Las tareas como frase corta para decir en voz alta."""
    if not ts:
        return vacio
    partes = [_limpio(t.get("title"), 60) for t in ts[:6]]
    resto = len(ts) - 6
    return "; ".join(partes) + (f"; y {resto} más." if resto > 0 else ".")


def resumen_tareas(lista: str = "") -> str:
    """Respuesta directa a "¿qué tengo pendiente?": sin IA."""
    return texto_tareas(tareas(lista), f"No tenés nada pendiente{(' en ' + lista) if lista else ''}.")


def para_ia_tareas(lista: str = "") -> str:
    filas = [f"- {_limpio(t.get('title'), 100)}" + (f" (para {t['due'][:10]})" if t.get("due") else "") for t in tareas(lista)]
    return filtro.marcar(filtro.revisar("\n".join(filas) or "(sin tareas)"), "Google Tasks")


def agregar_tarea(titulo: str, lista: str = "", fecha: str = "") -> str:
    """Suma una tarea a la lista. fecha en ISO (2026-10-12) opcional."""
    titulo = " ".join((titulo or "").split())[:200]
    if not titulo:
        raise GoogleError("¿Qué agrego?")
    lista_id, nombre = _lista_id(lista)
    cuerpo: dict = {"title": titulo}
    if fecha:
        try:
            cuerpo["due"] = datetime.fromisoformat(str(fecha)[:10]).strftime("%Y-%m-%dT00:00:00.000Z")
        except ValueError as e:
            raise GoogleError("No entendí la fecha de la tarea.") from e
    _tasks().tasks().insert(tasklist=lista_id, body=cuerpo).execute()
    return f"Agregué {titulo} a {nombre}."


def completar_tarea(fragmento: str, lista: str = "") -> str:
    """Marca como hecha la tarea que contiene todas las palabras del fragmento (una sola: si hay dudas, pide precisar)."""
    palabras = [p for p in re.split(r"\W+", _limpio(fragmento, 120).lower()) if p]
    if not palabras:
        raise GoogleError("¿Cuál tarea marco como hecha?")
    lista_id, _ = _lista_id(lista)
    candidatas = [t for t in tareas(lista, 50) if all(p in str(t.get("title", "")).lower() for p in palabras)]
    if not candidatas:
        raise GoogleError("No encontré esa tarea.")
    if len(candidatas) > 1:
        raise GoogleError("Hay varias tareas parecidas: decime cuál con más detalle.")
    t = candidatas[0]
    _tasks().tasks().patch(tasklist=lista_id, task=t["id"], body={"status": "completed"}).execute()
    return f"Marqué como hecha: {_limpio(t.get('title'), 60)}."


# ------------------------------------------------------------------ más acciones: mails y eventos (siempre con el sí del dueño)

ACCIONES_CORREO = {"leido": ("quita", "UNREAD"), "no_leido": ("pone", "UNREAD"), "archivar": ("quita", "INBOX"),
                   "papelera": ("papelera", "")}
MAX_CORREOS_POR_ACCION = 20  # tope de daño por orden


def marcar_correos(accion: str, ids: list[str] | None = None, consulta: str = "") -> str:
    """Marca como leídos / no leídos, archiva o manda a la papelera (recuperable). Por ids o por una búsqueda de Gmail.
    Máximo 20 mails por orden. Lo llama el sistema solo después del "sí" del dueño."""
    if accion not in ACCIONES_CORREO:
        raise GoogleError("No conozco esa acción sobre los mails.")
    if not tiene_permiso("gmail.modify"):
        raise GoogleError("Falta el permiso para modificar mails: corré google_auth.py de nuevo.")
    api = _servicio("gmail", "v1").users().messages()
    objetivos = [str(i) for i in (ids or []) if str(i).strip()]
    if not objetivos and consulta.strip():
        objetivos = [m["id"] for m in buscar(consulta, MAX_CORREOS_POR_ACCION)]
    if not objetivos:
        raise GoogleError("No encontré mails para eso.")
    objetivos = objetivos[:MAX_CORREOS_POR_ACCION]
    modo, etiqueta = ACCIONES_CORREO[accion]
    if modo == "papelera":
        for i in objetivos:
            api.trash(userId="me", id=i).execute()
    else:
        cuerpo = {"ids": objetivos, ("addLabelIds" if modo == "pone" else "removeLabelIds"): [etiqueta]}
        api.batchModify(userId="me", body=cuerpo).execute()
    n = len(objetivos)
    mails = f"{n} mail{'s' if n != 1 else ''}"
    plural = "s" if n != 1 else ""
    return {"leido": f"Marqué {mails} como leído{plural}.", "no_leido": f"Marqué {mails} como no leído{plural}.",
            "archivar": f"Archivé {mails}.", "papelera": f"Mandé {mails} a la papelera."}[accion]


def mover_evento(id_evento: str, inicio_iso: str = "", duracion_min: int = 0, titulo: str = "") -> str:
    """Cambia la hora, la duración o el título de un evento. Lo llama el sistema solo después del "sí" del dueño."""
    cuerpo: dict = {}
    if titulo.strip():
        cuerpo["summary"] = " ".join(titulo.split())[:200]
    if inicio_iso:
        try:
            inicio = datetime.fromisoformat(str(inicio_iso))
        except ValueError as e:
            raise GoogleError("No entendí la nueva fecha y hora.") from e
        if inicio.tzinfo is None:
            inicio = inicio.astimezone()
        duracion = max(5, min(int(duracion_min or 60), 24 * 60))
        cuerpo["start"] = {"dateTime": inicio.isoformat()}
        cuerpo["end"] = {"dateTime": (inicio + timedelta(minutes=duracion)).isoformat()}
    if not str(id_evento).strip() or not cuerpo:
        raise GoogleError("Falta qué evento cambiar y cómo.")
    _servicio("calendar", "v3").events().patch(calendarId="primary", eventId=str(id_evento), body=cuerpo).execute()
    return "Evento actualizado."


def borrar_evento(id_evento: str) -> str:
    """Borra un evento (Calendar lo guarda 30 días en su papelera). Lo llama el sistema solo después del "sí" del dueño."""
    if not str(id_evento).strip():
        raise GoogleError("Falta qué evento borrar.")
    _servicio("calendar", "v3").events().delete(calendarId="primary", eventId=str(id_evento)).execute()
    return "Evento borrado."
