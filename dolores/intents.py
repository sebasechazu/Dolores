"""Intents deterministas: el cambio de proyecto NUNCA pasa por el LLM (más rápido y más seguro).

La transcripción puede devolver voseo ("abrí"), tuteo ("abre"), infinitivo ("abrir") o subjuntivo
("que abras"): MiniMax tiende a normalizar el voseo. Por eso los verbos aceptan todas las formas.
"""
from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass

from dolores import intents_utiles, launcher, recordatorios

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
    r"^(?:(?:dolores|dolor\s+es|dolo\s+res|hola|holis|hey|buenas(?:\s+(?:tardes|noches))?|buen\s+dia|buenos\s+dias|"
    r"bueno|no(?= *,)|ok(?:ey)?|eh+|ah+|mm+|che|a\s+ver|por\s+favor|porfa)[\s,]+)+", re.I)
_REQUEST = r"(?:(?:quiero|necesito)\s+que\s+|pod[eé]s\s+|puedes\s+|vas\s+a\s+)?(?:te\s+)?"

# Crear un proyecto o adoptar una carpeta como proyecto (dolores/nuevo_proyecto.py). Dos formas:
#   "creá un proyecto (nuevo) llamado X" / "nuevo proyecto X" / "inicializá el proyecto X"
#   "agregá la carpeta X como proyecto" / "usá la carpeta X como proyecto" / "convertí X en proyecto"
_NUEVO_A = re.compile(
    rf"^{_REQUEST}(?:cre[aá]r?|crea|cre[eé]s?|nuev[oa]|inicializ[aá]r?|arm[aá]r?|gener[aá]r?|empez[aá]r?|empieces|"
    r"hac[eé]r?|hagas)\s+(?:un\s+|el\s+|otro\s+)?(?:nuevo\s+)?proyecto(?:\s+nuevo)?"
    r"(?:\s+(?:que\s+se\s+llame|llamado|de\s+nombre|se\s+llama|con\s+el\s+nombre(?:\s+de)?|para))?\s*(?P<n>\S.*)?$", re.I)
_NUEVO_B = re.compile(
    rf"^{_REQUEST}(?:agreg[aá]r?|agregues|sum[aá]r?|registr[aá]r?|anot[aá]r?|tom[aá]r?|us[aá]r?|usemos|convert[ií]r?|"
    r"pon[eé]r?|ten[eé]r?|inicializ[aá]r?|hac[eé]r?)(?:le|lo|la)?\s+(?:a\s+)?(?:la\s+|el\s+|esa\s+|esta\s+)?"
    r"(?:carpeta\s+|directorio\s+|repo(?:sitorio)?\s+)?(?P<n>.+?)\s+(?:como\s+(?:un\s+)?proyecto|en\s+(?:un\s+)?proyecto|"
    r"como\s+repo(?:sitorio)?)$", re.I)
_NUEVO_B2 = re.compile(
    rf"^{_REQUEST}(?:agreg[aá]r?|sum[aá]r?|registr[aá]r?|anot[aá]r?|inicializ[aá]r?)\s+(?:la\s+|el\s+)?"
    r"(?:carpeta|repo(?:sitorio)?)\s+(?P<n>\S.*)$", re.I)

# Recordatorios (dolores/recordatorios.py): "recordame mañana a las nueve que llame al médico", "avisame en dos horas…".
# "Recordá que…" (sin "me") es otra cosa: guardar en la memoria. La fecha y la hora las entiende recordatorios.parsear.
_RECORDAR = re.compile(
    rf"^{_REQUEST}(?:record[aá]r?me|avis[aá]r?me|recuerd[aá]me|(?:hac[eé]r?|cre[aá]r?|pon[eé]r?|agend[aá]r?|anot[aá]r?|program[aá]r?)"
    r"(?:me|le)?\s+(?:un\s+)?recordatorio(?:\s+(?:para|de|que))?)\s*(?P<r>.*)$", re.I)
# Las formas con cortesía: "me puedes recordar a las seis que…", "podés avisarme…", "quiero que me recuerdes…", "me avisás…".
# Sin "me" ("podés recordar que me gusta el mate") puede ser memoria: ahí solo vale si la frase trae una fecha u hora.
_RECORDAR_CORTES = re.compile(
    r"^(?:(?P<m1>me\s+)?(?:pod[eé]s|puedes|podr[ií]as|podr[eé]s)\s+(?:record[aá]r|avis[aá]r|recordar|avisar)(?P<m2>me)?"
    r"|(?:quiero|necesito)\s+que\s+(?P<m3>me)\s+(?:recuerdes|avises|record[eé]s)"
    r"|(?P<m4>me)\s+(?:record[aá]s|avis[aá]s|recuerdas|avisas))\s+(?P<r>.+)$", re.I)
_RECORDATORIOS_LISTA = re.compile(
    r"^(?:/recordatorios|.*\b(?:que|cuales)\s+(?:son\s+)?(?:mis\s+)?recordatorios\s+(?:tengo|hay|tenes|tenemos)\b.*"
    r"|(?:lista(?:me|r)?|decime|mostrame|leeme)\s+(?:mis\s+|los\s+)?recordatorios.*)$", re.I)
_RECORDATORIOS_BORRAR = re.compile(
    r"^(?:borra|elimina|cancela|quita|saca)r?(?:me)?\s+(?:todos?\s+)?(?:el\s+|los\s+|mis\s+)?recordatorios?"
    r"(?:\s+(?:de|del|sobre|que)\s+(?P<f>.+))?$", re.I)

# Borrar un proyecto: "borrá el proyecto X" lo saca del registro (la carpeta queda); si además dice "y sus archivos",
# "con todo" o "del disco", la carpeta va a la Papelera de Windows (se puede recuperar).
_BORRAR = re.compile(
    rf"^{_REQUEST}(?:borr[aá]r?|borres|elimin[aá]r?|elimines|quit[aá]r?|quites|sac[aá]r?|saques|descart[aá]r?)"
    r"(?:le|lo|la)?\s+(?:a\s+)?(?:el\s+|la\s+)?(?:proyecto|carpeta|repo(?:sitorio)?)\s+(?P<n>\S.*?)"
    r"(?P<todo>\s+(?:y\s+(?:sus\s+archivos|todo|la\s+carpeta|los\s+archivos)|con\s+(?:todo|sus\s+archivos|archivos)|"
    r"del\s+disco|de\s+la\s+(?:pc|compu|computadora)|de\s+verdad|definitivamente|para\s+siempre))?$", re.I)

_SWITCH_EXPLICIT = re.compile(rf"^(?:/project\s+(?P<a>.+)|{_REQUEST}{_GO}\b.*?\bproyecto\s+(?P<b>.+))$", re.I)
_SWITCH_PATH = re.compile(rf"^{_REQUEST}{_GO}\s+(?:a|al|en|el)?\s*(?P<c>[A-Za-z]:[\\/].+|/.+)$", re.I)
_SWITCH_MAYBE = re.compile(rf"^{_REQUEST}{_GO}\s+(?:a\s+la|a|al|en|el|la)\s+(?P<d>.+)$", re.I)

# "¿Qué tengo hoy?" / "mi agenda de mañana": la agenda de Google Calendar, sin IA (dolores/google.py).
_AGENDA = re.compile(
    r"^(?:que\s+(?:reuniones\s+|eventos\s+|citas\s+|compromisos\s+|cosas\s+)?(?:tengo|hay)(?:\s+en\s+(?:la\s+)?agenda)?"
    r"|(?:cual\s+es\s+)?mi\s+agenda|agenda)\s+(?:para\s+|de\s+|en\s+)?"
    r"(?P<c>hoy|ma[nñ]ana|pasado\s+ma[nñ]ana|(?:esta|la)\s+semana)\s*$", re.I)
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
    r"^(?:/restart|(?:(?:quiero|necesito|tenes|tienes)\s+que\s+te\s+|(?:podes|puedes)\s+)?"
    r"(?:reinici(?:a(?:te|r(?:te)?)?|es)|reniegate)|iniciate|reinicio|"
    r"aplica(?:r)?\s+(?:los\s+)?cambios|recarga(?:te|r)?)\b", re.I)
_UNDO = re.compile(r"^(?:/undo|deshac[eé]|deshaz|revert[ií]|revierte)\s+(?:el\s+)?[uú]ltimo\s+cambio\b", re.I)
# Abrir un programa, carpeta o sitio ("abrí Spotify"): solo si dolores/launcher.py lo encuentra en esta PC.
# El texto ya viene sin tildes, así que "abrí" y "abri" son lo mismo.
_OPEN_APP = re.compile(rf"^(?:{_REQUEST})abr(?:[ie]r?|as)(?:me)?\s+(?:el\s+|la\s+|los\s+|las\s+)?(?P<a>\S.*)$", re.I)
# Modo bajo consumo: el cerebro pasa de Claude a MiniMax. Verbos en todas las formas (fold_accents).
_LOWPOWER_OFF = re.compile(
    r"^(?:/normal|modo\s+(?:de\s+)?(?:consumo\s+)?normal"
    r"|(?:volv[eé]|vuelve|volver|volvamos|regres[aá]|regresa|regresar|pas[aá]|pasa|pasar|"
    r"pon[eé]te|ponete|pon[eé]|poner)\s+(?:al?\s+|el\s+)?modo\s+(?:de\s+)?(?:consumo\s+)?normal"
    r"|(?:us[aá]|usa|usar|usemos)\s+(?:a\s+)?claude(?=\s*$)"  # solo si es la frase entera: no "usá Claude para X"
    r"|(?:desactiv[aá]|desactiva|desactivar|desactives|quitale|quitar|sac[aá]|saca|sacar|salis|"
    r"sal[ií]|sali|salir)\s+(?:de[l]?\s+|el\s+|la\s+|los\s+)?(?:modo\s+)?(?:de\s+)?bajo\s+consumo)\b", re.I)
# Modo debug: desde cualquier proyecto, "detené las funciones motoras" apunta a Dolores misma (para automejorarse)
# sin perder el proyecto de origen; "reanudá las funciones motoras" vuelve.
_DEBUG_ON = re.compile(
    r"^(?:/debug"
    r"|(?:deten\w*|par[ae]\w*|paus[ae]\w*|fren[ae]\w*|suspend\w*)\s+(?:las\s+|mis\s+|tus\s+)?funciones\s+motoras"
    r"|(?:activ\w*|entr\w*|pon\w*|pas\w*|cambi\w*|vamos|ir)\s+(?:a\s+|en\s+|el\s+|al\s+)*(?:modo\s+)?(?:debug|debag|debajo|depuracion)"  # "debajo": así transcribe a veces "debug"
    r"|modo\s+(?:debug|depuracion))\b", re.I)
_DEBUG_OFF = re.compile(
    r"^(?:/nodebug"
    r"|(?:reanud\w*|retom\w*|reactiv\w*|activ\w*|inici\w*|volv\w*)\s+(?:las\s+|mis\s+|tus\s+)?funciones\s+motoras"
    r"|(?:sal\w*|termin\w*|cerr\w*|desactiv\w*|apag\w*)\s+(?:de[l]?\s+|el\s+)?(?:modo\s+)?(?:debug|depuracion)"
    r"|fin\s+(?:de[l]?\s+)?(?:modo\s+)?(?:debug|depuracion))\b", re.I)
# La voz oye "detén" como "de tienen" o "de tem": lo que identifica la orden es "funciones motoras" en una frase corta.
_FUNC_MOTORAS = re.compile(r"\bfunciones?\s+motor\w*\b", re.I)
_DEBUG_VUELTA = re.compile(r"\b(?:reanud|retom|reactiv|activ|inici|volv|encend|prend)\w*", re.I)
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
_LEELO = re.compile(r"^(?:leelo|leemelo|leeme\s+(?:todo|completo|el\s+(?:mensaje|comando|texto))|decime\s+todo|repetilo(?:\s+completo)?|completo)\b", re.I)
_NO = re.compile(r"^(?:no|cancel[aá]|abort[aá]|par[aá]|rechazado)\b", re.I)
# Una aprobación es corta y sin peros: "sí, pero cambiá el asunto" o "sí, no lo mandes" NO aprueban lo pendiente.
_APROBACION_CON_PEROS = re.compile(r"\b(?:no|nunca|pero|aunque|excepto|menos|salvo|antes|primero|cambi\w*|mejor)\b", re.I)
APROBACION_MAX_PALABRAS = 6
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
    # | new_project | delete_project | reminder | reminders_list | reminders_clear | restart | undo | open_app | system | lowpower_on | lowpower_off | debug_on | debug_off | agenda | timer | timer_cancel | pomodoro | note | notes_read | notes_search | tasks_list | task_add | task_done | briefing | pantalla | usage | web_search | live
    # | approve | reject | read_pending | enroll_voice | chat
    kind: str
    arg: str = ""
    motor: str = ""  # solo web_search: "minimax" | "claude"
    extra: str = ""  # live: la variante del dólar ("blue") o la ciudad del clima ("Córdoba"); open_app: lo que resolvió launcher.resolver; system: la acción de launcher.ACCIONES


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


# Buscar en internet. Exige nombrar internet/la web/google: "buscá el error en el código" o "investigá a fondo el
# fallo" son trabajo sobre el proyecto y los atiende el cerebro. Va a MiniMax salvo "a fondo", "con Claude" o una
# URL (las páginas las baja y limpia el código; MiniMax solo las resume).
_BUSCAR = (r"(?:(?:(?:lo|la|me)\s+)?(?:busques|investigues|averigues|googlees)|busca(?:me|lo|la|selo)?|buscar(?:lo|la)?|"
           r"investiga(?:me|lo|la)?|investigar|averigua(?:me|lo|la)?|averiguar|"
           r"averigues|googlea(?:me)?|googlear|googlees)")
# "Podés buscar en internet…", "quiero que lo busques en internet…": cortesía antes del verbo
_PEDIDO = (r"(?:(?:(?:quiero|necesito|te\s+pido|me\s+gustaria)\s+que(?:\s+te)?|podes|puedes|podrias|vas\s+a|"
           r"por\s+favor|porfa|entonces|y|ahora)\s+)*")
_LO = r"(?:\s+(?:lo|la|los|las|eso|esto|todo\s+eso))?"
_SOLO_SOBRA = re.compile(r"\b(?:a\s+fondo|con\s+(?:claude|cloud|minimax)|en\s+profundidad|por\s+favor|porfa|ahora)\b", re.I)
_WEB = r"(?:internet|la\s+web|google|la\s+red|linea|online)"
_WEB_SOLO = re.compile(rf"^{_PEDIDO}{_BUSCAR}{_LO}\s+(?:en|por|a\s+traves\s+de)\s+{_WEB}(?P<r>(?:\s+\S+){{0,3}})$", re.I)
_WEB_ANTES = re.compile(rf"^{_PEDIDO}{_BUSCAR}{_LO}\s+(?:\S+\s+){{0,4}}?(?:en|por|a\s+traves\s+de)\s+{_WEB}\b[\s,:.;?!¿¡]*"
                        rf"(?:(?:sobre|acerca\s+de)\s+)?(?P<q>.+)$", re.I)
_WEB_DESPUES = re.compile(rf"^{_PEDIDO}{_BUSCAR}\s+(?P<q>.+?)\s+(?:en|por)\s+{_WEB}(?P<r>(?:\s+\S+){{0,4}})$", re.I)
_WEB_DICE = re.compile(rf"^(?:que\s+dice|que\s+hay\s+en|que\s+se\s+sabe\s+en)\s+{_WEB}\s+(?:sobre|de|acerca\s+de)\s+(?P<q>.+)$", re.I)
_WEB_URL = re.compile(r"^(?:lee|leer|abri|abre|resumi|resume|mira)\w*\s+(?:(?:esta|este|la|el)\s+)?"
                      r"(?:pagina|web|link|enlace|url|nota|articulo|sitio|noticia)?\s*(?P<q>https?://\S+.*)$", re.I)
_MOTOR_CLAUDE = re.compile(r"\b(?:a\s+fondo|con\s+(?:claude|cloud)|en\s+profundidad)\b", re.I)
_MOTOR_MINIMAX = re.compile(r"\bcon\s+minimax\b", re.I)


def _alineado(text: str, t: str) -> str:
    """`t` (sin tildes) tal como lo dijo el dueño, con sus tildes: fold_accents conserva el largo de cada letra."""
    base = text.strip().rstrip(".!?¿¡ ").lstrip("¿¡ ")
    folded = fold_accents(base)
    i = folded.rfind(t) if len(folded) == len(base) else -1
    return base[i:i + len(t)] if i >= 0 else t


def _web(t: str, text: str) -> tuple[str, str] | None:
    """(consulta, motor) si la frase pide buscar en internet; None si no.

    El pedido puede venir después de un preámbulo: "Perfecto. Dolores, ¿puedes buscar información en internet? Sobre…".
    Los patrones están anclados al principio, así que si la frase entera no encaja se prueba desde cada oración."""
    if (r := _web_desde(t, text)) is not None:
        return r
    for corte in re.finditer(r"[.!?]+\s+", t):
        resto = _LEADING.sub("", t[corte.end():]).lstrip("¿¡ ").strip()
        if resto and (r := _web_desde(resto, text)) is not None:
            return r
    return None


def _web_desde(t: str, text: str) -> tuple[str, str] | None:
    original = _alineado(text, t)
    if m := _WEB_SOLO.match(t):  # "buscalo en internet": sin tema propio, es el de la charla (lo completa app.py)
        motor = "minimax" if _MOTOR_MINIMAX.search(t) else "claude" if _MOTOR_CLAUDE.search(t) else "minimax"
        referencia = re.search(r"\b(?:lo|la|los|las|eso|esto)\b|\b(?:busca|investiga|averigua|buscar|investigar)(?:lo|la|selo)\b",
                               t[:m.start("r")], re.I)
        if referencia and not _SOLO_SOBRA.sub("", m.group("r")).strip():  # "buscá en internet" a secas no dice qué
            return "", motor
    for patron in (_WEB_DICE, _WEB_URL, _WEB_ANTES, _WEB_DESPUES):
        if m := patron.match(t):
            consulta = original[m.start("q"):m.end("q")]
            if patron is _WEB_DESPUES:  # "buscá X en internet a fondo": lo que sigue a "internet" también es del pedido
                consulta = f"{consulta} {original[m.start('r'):m.end('r')]}"
            break
    else:
        return None
    # Una URL también va a MiniMax: la página se baja y se limpia en esta PC (dolores/pagina.py) y MiniMax solo la
    # resume. Claude queda para "a fondo" o "con Claude".
    motor = "minimax" if _MOTOR_MINIMAX.search(t) else "claude" if _MOTOR_CLAUDE.search(t) else "minimax"
    consulta = _MOTOR_MINIMAX.sub(" ", _MOTOR_CLAUDE.sub(" ", consulta))
    consulta = re.sub(r"\s+", " ", consulta).strip(" ,.;:¿?¡!")
    return (consulta, motor) if consulta else None


# Datos en vivo (dolores/vivo.py): dólar, clima, hora, fecha y GitHub. Se contestan sin ninguna IA. Frase corta, con una
# palabra de pregunta, y sin palabras de trabajo: "la temperatura del modelo" o "el estado del servidor" no son esto.
_VIVO_PREGUNTA = re.compile(
    r"\b(?:cuanto|cuanta|cuantos|cuantas|cual|cuales|que|como|donde|hay|esta|estan|hace|va|vale|sale|cotiza\w*|"
    r"precio|valor|dime|decime|contame|mostrame|dame|estado|salio|paso|fallo)\b", re.I)
_VIVO_TRABAJO = re.compile(
    r"\b(?:codigo|archivo|funcion|clase|modulo|error|bug|commit|implement\w*|agrega\w*|cambia\w*|modelo|cpu|gpu|"
    r"procesador|servidor|temperature)\b", re.I)
VIVO_MAX_PALABRAS = 10
_DOLAR = re.compile(r"\bdolar(?:es)?\b", re.I)
_VARIANTE_DOLAR = re.compile(r"\b(blue|oficial|mep|bolsa|ccl|contado\s+con\s+liquidacion|liqui|tarjeta|turista|cripto|"
                             r"mayorista)\b", re.I)
_CLIMA = re.compile(r"\b(?:clima|pronostico|temperatura|llover|llovera|llueve|lluvia|hace\s+(?:calor|frio))\b", re.I)
_CIUDAD = re.compile(r"\ben\s+(?P<c>[a-z][a-z ]{2,30}?)(?:\s+(?:hoy|ahora|manana|esta\s+\w+|este\s+\w+))?$", re.I)
_HORA = re.compile(r"\bque\s+hora\s+(?:es|tenes|tienes)\b|\bme\s+(?:decis|dices|das)\s+la\s+hora\b", re.I)
_FECHA = re.compile(r"\bque\s+(?:dia|fecha)\s+(?:es|estamos|tenemos)\b|\ba\s+que\s+fecha\s+estamos\b", re.I)
_GH_CI = re.compile(r"\b(?:integracion\s+continua|checks?|pipelines?|workflows?|github\s+actions)\b", re.I)
_GH_PRS = re.compile(r"\b(?:pull\s*requests?|pul\s*requests?|solicitudes?\s+de\s+(?:cambio|integracion)|prs?)\b", re.I)
_GH_ISSUES = re.compile(r"\b(?:issues?|temas\s+abiertos|incidencias|tickets)\b", re.I)
_GH_ESTADO = re.compile(r"\b(?:como\s+esta\w*|estado|fallo|paso|verde|rojo|salio|anda)\b", re.I)
_GH_ABIERTO = re.compile(r"\b(?:abiert\w+|hay|pendient\w+|cuantos|cuantas)\b", re.I)


def _vivo(t: str, text: str) -> tuple[str, str] | None:
    """(tipo, extra) si la frase pide un dato en vivo; None si no."""
    if len(t.split()) > VIVO_MAX_PALABRAS or _VIVO_TRABAJO.search(t):
        return None
    if _HORA.search(t):
        return "hora", ""
    if _FECHA.search(t):
        return "fecha", ""
    if not _VIVO_PREGUNTA.search(t) and not (_DOLAR.search(t) and len(t.split()) <= 3):  # "dólar tarjeta" a secas
        return None
    if _DOLAR.search(t):
        variante = _VARIANTE_DOLAR.search(t)
        return "dolar", (variante.group(1).lower().split()[0] if variante else "")
    if _CLIMA.search(t):
        if m := _CIUDAD.search(t):
            ciudad = _alineado(text, t)[m.start("c"):m.end("c")]  # con las tildes que dijo el dueño
            return "clima", ciudad.strip()
        return "clima", ""
    if _GH_CI.search(t) and _GH_ESTADO.search(t):
        return "ci", ""
    if _GH_PRS.search(t) and _GH_ABIERTO.search(t):
        return "prs", ""
    if _GH_ISSUES.search(t) and _GH_ABIERTO.search(t):
        return "issues", ""
    return None


def _app_de(texto: str) -> str:
    """Lo que se pidió abrir resuelto (dolores/launcher.py: app, menú Inicio, carpeta o sitio); '' si no existe."""
    if re.search(r"\bproyecto\b", texto, re.I):
        return ""  # "abrí el proyecto FTN Tasks" es cambiar de proyecto, no abrir un programa
    pedido = re.split(r"[.,;:!?¿¡]|\s+(?:por\s+favor|porfa|dale|ahora|ya)\b", texto.strip(), maxsplit=1, flags=re.I)[0]
    return launcher.resolver(pedido) if pedido.strip() else ""


# Acciones del sistema: lista fija (launcher.ACCIONES). Frases cortas: "pausá un momento mientras explico" es charla.
SISTEMA_MAX_PALABRAS = 8
_SISTEMA = (
    ("play", r"(?:paus[ae]r?|reanud[ae]r?|continu[ae]r?|segu[ie]r?|reproduc[ie]r?|play|pone(?:r)?\s+play)"
             r"(?:\s+(?:la\s+|el\s+)?(?:musica|cancion|tema|spotify|reproductor))?"),
    ("play", r"(?:pone(?:r)?|toca(?:r)?)\s+(?:la\s+)?musica"),
    ("siguiente", r"(?:(?:pasa(?:r)?|salta(?:r)?|cambia(?:r)?)\s+(?:a\s+)?(?:la\s+)?(?:siguiente|proxima|otra)(?:\s+(?:cancion|tema))?"
                  r"|(?:cancion|tema)\s+(?:siguiente|proxim[ao])|siguiente(?:\s+(?:cancion|tema))?|proxim[ao](?:\s+(?:cancion|tema))?|next)"),
    ("anterior", r"(?:(?:volv[eé]|volve|volver)\s+(?:a\s+)?(?:la\s+)?anterior(?:\s+(?:cancion|tema))?"
                 r"|(?:cancion|tema)\s+anterior|anterior(?:\s+(?:cancion|tema))?)"),
    ("vol_subir", r"(?:(?:sub[ie]r?(?:le)?|subas|aument[ae]r?|aumentes|levant[ae]r?)\s+(?:un\s+poco\s+)?(?:el\s+)?(?:volumen|sonido)"
                  r"|(?:sub[ie]|aument[ae])(?:le)?(?:\s+(?:un\s+poco|mas))?|mas\s+(?:fuerte|alto|volumen))"),
    ("vol_bajar", r"(?:(?:baj[ae]r?(?:le)?|bajes|reduc[ie]r?)\s+(?:un\s+poco\s+)?(?:el\s+)?(?:volumen|sonido)"
                  r"|(?:baj[ae]|reduc[ie])(?:le)?(?:\s+(?:un\s+poco|mas))?|mas\s+(?:bajo|suave|despacio)|menos\s+volumen)"),
    ("mute", r"(?:silenci[ae]r?(?:lo)?|mute[ae]r?(?:lo)?|mute|(?:sac[ae]r?|quit[ae]r?)\s+(?:el\s+)?sonido|(?:el\s+)?sonido\s+(?:off|apagado))"),
    ("cancelar_apagado", r"(?:cancel[ae]r?|par[ae]r?|frena(?:r)?|deten[eé]r?)\s+(?:el\s+)?(?:apagado|apagar)(?:\s+(?:de\s+)?(?:la\s+)?(?:pc|compu|computadora))?"),
    ("bloquear", r"(?:bloque[ae]r?(?:\s+(?:la\s+)?(?:pc|compu|computadora|computador|pantalla|sesion|equipo))?)"),
    ("captura", r"(?:(?:sac[ae]r?|hac[ae]r?|tom[ae]r?|haz|saca)\s+(?:una\s+)?(?:captura|screenshot|foto\s+de\s+(?:la\s+)?pantalla)(?:\s+de\s+(?:la\s+)?pantalla)?"
                r"|captura\s+de\s+pantalla|screenshot)"),
)
# Apagar y suspender: acción directa. Exigen nombrar la máquina para no apagar por una frase suelta.
_PC = r"(?:la\s+|el\s+|mi\s+|esta\s+)*(?:pc|compu|computadora|computador|equipo|maquina|ordenador|sistema)"
_CONFIRMADAS = (
    ("apagar", rf"(?:apag[aeo]r?(?:te)?|apagues|shutdown)\s+{_PC}"),
    ("suspender", rf"(?:(?:suspend[eo]r?|suspendas|dorm[ií]r?|durmamos)\s+{_PC}|(?:pon[eé]r?|ponga[sm]?)\s+{_PC}\s+en\s+(?:suspension|reposo|modo\s+suspension))"),
)
_CONFIRMADAS_RE = [(a, re.compile(rf"^(?:{_REQUEST})(?:{p})$", re.I)) for a, p in _CONFIRMADAS]
_SISTEMA_RE = [(a, re.compile(rf"^(?:{_REQUEST})(?:{p})$", re.I)) for a, p in _SISTEMA]


def parse(text: str, pending_approval: bool) -> Intent:
    t = strip_leading(text)
    if pending_approval:
        if _YES.match(t) and len(t.split()) <= APROBACION_MAX_PALABRAS and not _APROBACION_CON_PEROS.search(t):
            return Intent("approve")
        if _NO.match(t):
            return Intent("reject")
        if _LEELO.match(t):
            return Intent("read_pending")  # oír completo lo que se va a ejecutar, antes de aprobar
    if (r := intents_utiles.reconocer(t, text)):  # temporizadores, notas, tareas, resumen del día, pantalla
        return Intent(r[0], r[1], extra=r[2])
    if m := _AGENDA.match(t):
        return Intent("agenda", re.sub(r"\s+", " ", m.group("c").lower()).replace("ñ", "n"))
    if len(t.split()) <= 7 and _FUNC_MOTORAS.search(t):
        return Intent("debug_off" if _DEBUG_VUELTA.search(t) else "debug_on")
    if _DEBUG_OFF.match(t):
        return Intent("debug_off")
    if _DEBUG_ON.match(t):
        return Intent("debug_on")
    if (m := _ENROLL.search(t)) and len(t[:m.start()].split()) <= ENROLL_MAX_ANTES and not re.match(r"no\b", t, re.I):
        return Intent("enroll_voice")  # lo que sigue al comando puede ser largo: es la muestra de la voz
    if m := _RECORDATORIOS_BORRAR.match(t):
        return Intent("reminders_clear", (m.group("f") or "").strip())
    if _RECORDATORIOS_LISTA.match(t):
        return Intent("reminders_list")
    if (m := _RECORDAR_CORTES.match(t)) and (any(m.group(g) for g in ("m1", "m2", "m3", "m4"))
                                              or recordatorios.parsear(m.group("r"))):
        base = text.strip().rstrip(".!?¿¡ ")
        return Intent("reminder", base[len(base) - len(m.group("r")):])
    if m := _RECORDAR.match(t):
        resto = m.group("r")
        base = text.strip().rstrip(".!?¿¡ ")
        # el resto con sus tildes: fold_accents conserva el largo de cada letra, así que el final de `t` y el de `text` coinciden
        return Intent("reminder", base[len(base) - len(resto):] if resto else "")
    if m := _BORRAR.match(t):
        return Intent("delete_project", _clean_name(m.group("n")), extra="disco" if m.group("todo") else "")
    if m := _NUEVO_B.match(t) or _NUEVO_B2.match(t):
        return Intent("new_project", _clean_name(m.group("n")))
    if m := _NUEVO_A.match(t):
        return Intent("new_project", _clean_name(m.group("n") or ""))
    if m := _SWITCH_EXPLICIT.match(t) or _SWITCH_PATH.match(t):
        return Intent("switch", _clean_name(next(g for g in m.groups() if g)))
    if _RESTART.match(t):
        return Intent("restart")
    if _UNDO.match(t):
        return Intent("undo")
    # abrir un programa, carpeta o sitio que existe (la apertura la hace app.py, no el parser)
    if (m := _OPEN_APP.match(t)) and (destino := _app_de(m.group("a"))):
        return Intent("open_app", destino)
    if len(t.split()) <= SISTEMA_MAX_PALABRAS and not _NEGADO.search(t):
        for accion, rx in _CONFIRMADAS_RE:
            if rx.match(t):
                return Intent("system", accion)
        for accion, rx in _SISTEMA_RE:
            if rx.match(t):
                return Intent("system", accion)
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
    # Primero la búsqueda: si pide buscar "en internet/la web/google" eso gana, aunque nombre el dólar o el clima
    if web := _web(t, text):
        return Intent("web_search", web[0], web[1])
    if vivo := _vivo(t, text):
        return Intent("live", vivo[0], extra=vivo[1])
    if m := _SWITCH_MAYBE.match(t):
        return Intent("switch_maybe", _clean_name(m.group("d")))
    return Intent("chat", text)
