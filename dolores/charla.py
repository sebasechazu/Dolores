"""Charla local: cuando lo que se dice no es trabajo, lo contesta un modelo chico en la máquina.

La idea es no gastar del cerebro: Dolores primero decide con es_charla() si el mensaje es charla
o trabajo. Si es charla y hay un modelo GGUF local, responde con llama.cpp, sin red y sin clave.
Si no hay modelo (o no está llama_cpp), el módulo degrada: available() da False y responder() no
dice nada, y la app sigue mandando el mensaje al cerebro como siempre.

    python -c "import dolores.charla as c; print(c.available())"

Para usarlo, bajá un GGUF chico y dejalo en ~/.dolores/modelos/charla.gguf, o apuntá
DOLORES_CHAT_MODEL a otro archivo. El import de llama_cpp está protegido: sin la librería
instalada, importar este módulo no falla.
"""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

MODEL_PATH = Path(os.getenv("DOLORES_CHAT_MODEL", Path.home() / ".dolores" / "modelos" / "charla.gguf"))
NOMBRE_MODELO = Path(MODEL_PATH).name or "charla.gguf"  # lo que hay que bajar, por si falta
URL_MODELO = ("https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/"
              "qwen2.5-1.5b-instruct-q4_k_m.gguf")  # 1,1 GB: el de 0.5B no sostiene dos oraciones en español
MIN_BYTES_MODELO = 200 * 1024 * 1024  # una descarga a medias o corrupta no sirve como modelo

ESTILO_SISTEMA = (
    "Sos Dolores, la voz de Sebastián. Respondés en español rioplatense, en un máximo de dos "
    "oraciones, sin markdown y sin código."
)

# Cualquier mención de trabajo manda el mensaje al cerebro: es el que sabe de proyectos.
PALABRAS_TRABAJO = (
    "proyecto", "codigo", "archivo", "funcion", "error", "compilar", "test", "commit", "script",
    "base de datos", "servidor", "api", "deploy", "variable", "endpoint", "repositorio",
    "interfaz", "orbe", "contrato", "ejecutor",
)
MAX_PALABRAS_FRASE = 5  # el pedido explícito se busca en las primeras palabras del turno
FRASES_ON = ("charla", "charlame", "charlá", "hablamos", "modo charla", "sin programar", "contame algo")
FRASES_OFF = ("trabaja", "trabajá", "trabajemos", "modo trabajo", "programemos", "volvamos al codigo")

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
    """True si el mensaje no es trabajo. Determinista: ni IA ni red."""
    if not texto or not texto.strip():
        return False
    if len(texto.split()) < 2:
        return False
    plano = _normalizar(texto)
    return not any(palabra in plano for palabra in PALABRAS_TRABAJO)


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


async def responder(texto: str, historial: list[tuple[str, str]]):
    """Genera la respuesta en streaming. Si no hay modelo local, no genera nada."""
    if not available():
        return
    modelo = cargar()
    if modelo is None:
        return
    mensajes = [{"role": "system", "content": ESTILO_SISTEMA}]
    for rol, dicho in list(historial or [])[-6:]:  # los últimos seis turnos, nada más
        mensajes.append({"role": "assistant" if rol == "dolores" else "user", "content": dicho})
    mensajes.append({"role": "user", "content": texto})
    flujo = modelo.create_chat_completion(messages=mensajes, stream=True, max_tokens=160)
    for trozo in flujo:
        delta = trozo["choices"][0].get("delta", {})
        if delta.get("content"):
            yield delta["content"]
