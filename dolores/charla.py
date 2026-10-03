"""Charla local: cuando lo que se dice no es trabajo, lo contesta un modelo chico en la máquina.

La idea es no gastar del cerebro: es_charla() decide si el turno es charla social o ayuda de la
interfaz. Si lo es y hay un modelo GGUF local, responde con llama.cpp, sin red y sin clave.
Cualquier otra cosa —aunque no hable de trabajo— la piensa el cerebro, que sí sabe del proyecto.
Si no hay modelo (o no está llama_cpp), el módulo degrada: available() da False y responder() no
dice nada, y la app sigue mandando el mensaje al cerebro como siempre.

    python -c "import dolores.charla as c; print(c.available())"

Para usarlo, bajá un GGUF chico y dejalo en ~/.dolores/modelos/charla.gguf, o apuntá
DOLORES_CHAT_MODEL a otro archivo. El import de llama_cpp está protegido: sin la librería
instalada, importar este módulo no falla.
"""
from __future__ import annotations

import asyncio
import os
import re
import threading
import unicodedata
from pathlib import Path

MODEL_PATH = Path(os.getenv("DOLORES_CHAT_MODEL", Path.home() / ".dolores" / "modelos" / "charla.gguf"))
NOMBRE_MODELO = Path(MODEL_PATH).name or "charla.gguf"  # lo que hay que bajar, por si falta
URL_MODELO = ("https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/"
              "qwen2.5-1.5b-instruct-q4_k_m.gguf")  # 1,1 GB: el de 0.5B no sostiene dos oraciones en español
MIN_BYTES_MODELO = 200 * 1024 * 1024  # una descarga a medias o corrupta no sirve como modelo

ESTILO_SISTEMA = (
    "Sos la voz chica de Dolores, la interfaz de voz de Sebastián. Solo hacés charla liviana: "
    "saludás, contás cómo estás y decís algo corto y común. Respondés en español rioplatense, "
    "en un máximo de dos oraciones, sin markdown y sin código. No tenés proyectos, archivos ni "
    "código: si te preguntan algo de eso, no lo inventes."
)

# La IA local es la voz chica de la interfaz: saluda, contesta cómo está y ayuda a usarla.
# TODO lo demás sube al cerebro, aunque no diga ninguna palabra de trabajo: un modelo chico no
# tiene el proyecto, ni la memoria, ni por qué inventar una respuesta. La lista es blanca a
# propósito, y corta: en negro, "no menciona trabajo" convertía al modelo local en el que
# atendía por defecto y ahí era donde inventaba cosas.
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

# Un 1.5B cuantizado sin esto se cae en "oh oh oh oh" y repite hasta llenar el presupuesto.
MAX_TOKENS = 90  # el prompt pide dos oraciones: 160 lo dejaba de largo
TEMPERATURA = 0.7
TOP_P = 0.9
PENALIZACION_REPETICION = 1.15
REPETICIONES_SEGUIDAS = 8  # el mismo token seguido tantas veces: se corta ahí

_FIN = object()  # centinela para cerrar el flujo del hilo

_modelo = None  # caché a nivel de módulo: el modelo se carga una sola vez por proceso


def _normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, para comparar como habla la transcripción."""
    plano = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^\w\s]", " ", plano)


def modelo_valido() -> bool:
    """True si el GGUF está entero: existe y pesa lo que tiene que pesar. No lo carga."""
    try:
        return MODEL_PATH.is_file() and MODEL_PATH.stat().st_size > MIN_BYTES_MODELO
    except OSError:
        return False


def available() -> bool:
    """True solo si hay modelo en disco y llama_cpp importable. No carga nada."""
    try:
        import llama_cpp  # noqa: F401
    except Exception:
        return False
    return modelo_valido()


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
    """"on", "off" o "" según si el humano pidió hablar en local o volver al trabajo."""
    plano = _normalizar(texto or "")
    if not plano:
        return ""
    frase = " ".join(plano.split()[:MAX_PALABRAS_FRASE])
    if any(f in frase for f in FRASES_ON):
        return "on"
    if any(f in frase for f in FRASES_OFF):
        return "off"
    return ""


def cargar():
    """Devuelve el objeto Llama, o None si no se pudo cargar (una sola vez por proceso)."""
    global _modelo
    if _modelo is not None:
        return _modelo
    try:
        from llama_cpp import Llama
    except Exception as exc:
        print(f"[charla] llama_cpp no está disponible: {exc}")
        return None
    try:
        _modelo = Llama(model_path=str(MODEL_PATH), n_ctx=2048,
                        n_threads=max(1, (os.cpu_count() or 2) // 2), verbose=False)
    except Exception as exc:
        print(f"[charla] no pude cargar {MODEL_PATH.name}: {exc}")
        return None
    return _modelo


def warmup() -> None:
    """Precargar el GGUF en un hilo de fondo: si no, el primer turno tarda 4 s solo en cargarlo."""
    if not available():
        return
    cargar()


async def responder(texto: str, historial: list[tuple[str, str]]):
    """Genera la respuesta en streaming. Si no hay modelo local, no genera nada."""
    if not available():
        return
    # Cargar el GGUF y generar son trabajo de CPU. En el hilo de eventos traban el micrófono:
    # por eso la primera respuesta tardaba 4 s y se acumulaba el audio del usuario. Va en un hilo.
    modelo = await asyncio.to_thread(cargar)
    if modelo is None:
        return
    mensajes = [{"role": "system", "content": ESTILO_SISTEMA}]
    for rol, dicho in list(historial or [])[-6:]:  # los últimos seis turnos, nada más
        mensajes.append({"role": "assistant" if rol == "dolores" else "user", "content": dicho})
    mensajes.append({"role": "user", "content": texto})

    loop = asyncio.get_running_loop()
    cola: asyncio.Queue = asyncio.Queue()
    corte = threading.Event()

    def _generar() -> None:
        ultimo, repetido = "", 0
        try:
            flujo = modelo.create_chat_completion(
                messages=mensajes, stream=True, max_tokens=MAX_TOKENS,
                temperature=TEMPERATURA, top_p=TOP_P, repeat_penalty=PENALIZACION_REPETICION,
            )
            for trozo in flujo:
                if corte.is_set():
                    break
                contenido = trozo["choices"][0].get("delta", {}).get("content")
                if not contenido:
                    continue
                repetido = repetido + 1 if contenido == ultimo else 0
                ultimo = contenido
                if repetido >= REPETICIONES_SEGUIDAS:  # se trabó repitiendo: no gastes más
                    break
                loop.call_soon_threadsafe(cola.put_nowait, contenido)
        finally:
            loop.call_soon_threadsafe(cola.put_nowait, _FIN)

    tarea = asyncio.create_task(asyncio.to_thread(_generar))
    try:
        while (pedazo := await cola.get()) is not _FIN:
            yield pedazo
    finally:
        corte.set()  # si el consumidor cortó antes, el hilo se entera en el próximo token
        await tarea
