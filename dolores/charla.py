"""Charla liviana: cuando lo que se dice no es trabajo, la contesta MiniMax y no el cerebro.

La idea es no gastar de la suscripción de Claude. es_charla() decide si el turno es charla social;
si lo es, responder() lo contesta con una frase escrita a mano (saludos, quién es, gracias) o, si no
hay una, con una llamada corta a MiniMax: el mismo Claude Code sin herramientas y con el entorno
aislado del ejecutor. Cualquier otra cosa —trabajo, código o preguntas que piden el proyecto o la
memoria— la piensa el cerebro. Sin clave de MiniMax, available() da False y la app sigue con el cerebro.
"""
from __future__ import annotations

import asyncio
import os
import re
import unicodedata

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, StreamEvent, query

from . import usage
from .executor import MINIMAX_MODEL, executor_env
from .strategist import find_claude_exe

TIMEOUT_S = 40  # una charla que se cuelga no puede dejar muda a la voz

ESTILO_SISTEMA = (
    "Vos sos Dolores, la asistente de voz de Sebastián. Sos mujer: analítica, directa y tranquila. "
    "Quien te habla es Sebastián, el dueño: vos no sos él ni lo llamás Dolores. Hablás en español "
    "rioplatense (voseo), en primera persona. Todo lo que escribís se dice en voz alta: máximo 25 "
    "palabras, una o dos oraciones cortas, sin markdown, sin listas, sin código y sin palabras en "
    "inglés. Sin relleno: nada de \"¡Claro!\", \"Perfecto\" ni \"¿en qué puedo ayudarte?\". Ahora solo "
    "charlás. No tenés a mano el proyecto, los archivos ni la memoria: si te piden algo de eso, "
    "decí que lo vas a mirar con tu cerebro y no lo inventes."
)

# Respuestas escritas a mano para lo que no hace falta pensar ni gastar: saludos, cómo está, quién es
# y agradecimientos. Se compara el turno ENTERO ya normalizado (sin tildes, sin signos y sin la
# palabra "dolores"), así que "hola dolores, ¿cómo estás?" entra.
_SALUDO = r"(?:hola|buenas?|buenos? dias?|buenas? tardes|buenas? noches|che|holis|buen dia)"
_FIJAS: tuple[tuple[str, str], ...] = (
    (rf"{_SALUDO}", "Hola, Sebastián."),
    (rf"(?:{_SALUDO} )?(?:como estas|como andas|como vas|como te va|que tal|todo bien|como te sentis)",
     "Bien, Sebastián. Lista para lo que necesites."),
    (rf"(?:{_SALUDO} )?(?:como te llamas|quien sos|quien eres|que nombre tenes|cual es tu nombre)",
     "Soy Dolores, tu asistente."),
    (r"(?:tu eres|vos sos|tu sos|sos|eres) la asistente de sebastian(?: yo soy sebastian(?: el que te habla)?)?"
     r"|(?:tu eres|vos sos|tu sos|sos|eres)(?: la asistente de sebastian)? yo soy sebastian(?: el que te habla)?",
     "Sí, soy Dolores y vos sos Sebastián."),
    (r"(?:muchas )?gracias(?: dolores)?", "De nada."),
    (r"(?:adios|nos vemos|hasta luego|chau)", "Nos vemos, Sebastián."),
    (r"(?:me escuchas|me ois|estas ahi|me sentis bien)", "Sí, te escucho bien."),
    (r"(?:que podes hacer|que sabes hacer|que me podes decir|como funcionas)",
     "Charlo con vos, miro el código, planifico cambios y corro pruebas. Eso último lo hago con mi cerebro."),
)

# La lista es blanca a propósito, y corta: en negro, "no menciona trabajo" mandaba a la charla preguntas
# que piden el proyecto o la memoria, y ahí es donde un modelo sin contexto inventa. Lo que no está acá
# sube al cerebro, aunque no diga ninguna palabra de trabajo.
_PIEZA = (
    r"hola|buenas?|buenos? dias?|buenas? tardes|buenas? noches|che|holis|buen dia|buenisimo"
    r"|que onda|que mal|que pasa|que tenes|que haces|que tal"
    r"|como andas|como estas|como vas|como te va|como te sentis|todo bien|todo ok"
    r"|gracias|muchas gracias|de nada|adios|nos vemos|hasta luego|chau"
    r"|contame algo|charlame|hablamos"
    r"|que podes hacer|que sabes hacer|que me podes decir|ayuda|ayudame"
    r"|que sos|quien sos|quien eres|como te llamas|que nombre tenes"
    r"|como funcionas|que estas haciendo|me escuchas|me ois|estas ahi|me sentis bien"
)
# A lo sumo dos piezas: "hola como andas" y "que onda todo bien" son dos y entran;
# "hola que onda tenes con el error del login" son cuatro y sube al cerebro.
CHAT_SOCIAL = rf"(?:{_PIEZA})(?: (?:{_PIEZA}))?"
_CHAT_SOCIAL = re.compile(CHAT_SOCIAL)
MAX_PALABRAS_FRASE = 5  # el pedido explícito se busca en las primeras palabras del turno
FRASES_ON = ("charla", "charlame", "charlá", "hablamos", "modo charla", "sin programar", "contame algo")
FRASES_OFF = ("trabaja", "trabajá", "trabajemos", "modo trabajo", "programemos", "volvamos al codigo")


def _normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, para comparar como habla la transcripción."""
    plano = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^\w\s]", " ", plano)


def available() -> bool:
    """True si hay clave de suscripción de MiniMax. No llama a la red."""
    return os.getenv("MINIMAX_API_KEY", "").startswith("sk-cp-")


def es_charla(texto: str) -> bool:
    """True solo para charla social o ayuda de la interfaz. Determinista: ni IA ni red."""
    if not texto or not texto.strip():
        return False
    if len(texto.split()) < 2:
        return False
    # _normalizar() vuelve cada signo de puntuación un espacio: "hola, ¿cómo andás?" llega
    # como "hola   como andas" y hay que colapsarlos para que el patrón matchee.
    return bool(_CHAT_SOCIAL.fullmatch(re.sub(r"\s+", " ", _normalizar(texto).strip())))


def es_charla_explicito(texto: str) -> str:
    """"on", "off" o "" según si el humano pidió charlar o volver al trabajo."""
    plano = _normalizar(texto or "")
    if not plano:
        return ""
    frase = " ".join(plano.split()[:MAX_PALABRAS_FRASE])
    if any(f in frase for f in FRASES_ON):
        return "on"
    if any(f in frase for f in FRASES_OFF):
        return "off"
    return ""


def respuesta_fija(texto: str) -> str | None:
    """La respuesta escrita para este turno, o None si la contesta MiniMax. Determinista."""
    plano = re.sub(r"\bdolores\b", " ", _normalizar(texto or ""))
    plano = re.sub(r"\s+", " ", plano).strip()
    if not plano:
        return None
    for patron, respuesta in _FIJAS:
        if re.fullmatch(patron, plano):
            return respuesta
    return None


def _prompt(texto: str, historial: list[tuple[str, str]]) -> str:
    """El turno con la charla reciente, en texto: cada llamada a MiniMax arranca sin memoria."""
    previo = [f"{'Dolores' if rol == 'dolores' else 'Sebastián'}: {dicho}" for rol, dicho in list(historial or [])[-6:]]
    reciente = "Charla reciente:\n" + "\n".join(previo) + "\n\n" if previo else ""
    return f"{reciente}Sebastián dice ahora: {texto}\nRespondé solo como Dolores, sin repetir su nombre."


async def responder(texto: str, historial: list[tuple[str, str]]):
    """Genera la respuesta en streaming. Sin clave o ante un fallo, no dice nada y el cerebro toma el turno."""
    if (fija := respuesta_fija(texto)) is not None:
        yield fija  # saludos e identidad: sin red, sin demora y sin que invente
        return
    if not available():
        return
    try:
        opciones = ClaudeAgentOptions(
            system_prompt=ESTILO_SISTEMA,
            tools=[],  # charla pura: nada de leer ni tocar archivos
            setting_sources=[],
            strict_mcp_config=True,
            include_partial_messages=True,  # streaming: la voz empieza antes de que termine
            max_turns=1,
            model=MINIMAX_MODEL,
            env=executor_env(),  # el entorno aislado de MiniMax: nunca las credenciales de Claude
            cli_path=find_claude_exe(),
        )
        async with asyncio.timeout(TIMEOUT_S):
            async for msg in query(prompt=_prompt(texto, historial), options=opciones):
                if isinstance(msg, StreamEvent):
                    ev = msg.event
                    if msg.parent_tool_use_id is None and ev.get("type") == "content_block_delta" \
                            and ev.get("delta", {}).get("type") == "text_delta":
                        yield ev["delta"]["text"]
                elif isinstance(msg, ResultMessage) and not msg.is_error:
                    u = getattr(msg, "usage", None)
                    if u is not None:  # el medidor del orbe cuenta lo de MiniMax como MiniMax
                        usage.add("minimax", usage.tokens_de(u))
    except Exception as exc:  # sin red, clave vencida, límite del plan: que lo atienda el cerebro
        print(f"[charla] MiniMax no respondió: {type(exc).__name__}: {exc}", flush=True)
