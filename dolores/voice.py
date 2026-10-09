"""Voz: escucha continua (VAD), STT (MiniMax, respaldo Whisper local) y TTS por oración (MiniMax, respaldo Edge).

Modo conversación: el micrófono queda abierto; cada frase se detecta por silencio y se procesa
sola. Mientras Dolores habla, la entrada se descarta (half-duplex) para que no se escuche a sí misma.
"""
from __future__ import annotations

import asyncio
import io
import os
import re
import time
import unicodedata
import uuid
import wave
from collections import deque
from pathlib import Path
from typing import Awaitable, Callable

import av
import edge_tts
import numpy as np
import requests
from faster_whisper import WhisperModel

TTS_ENGINE = os.getenv("DOLORES_TTS", "minimax")  # minimax | edge
MINIMAX_VOICE = os.getenv("DOLORES_MINIMAX_VOICE", "Spanish_SereneWoman")  # elegida por el usuario
MINIMAX_TTS_MODEL = os.getenv("DOLORES_MINIMAX_TTS_MODEL", "speech-2.8-turbo")
TTS_VOICE = os.getenv("DOLORES_VOICE", "es-AR-ElenaNeural")  # respaldo (Edge) si MiniMax falla
STT_ENGINE = os.getenv("DOLORES_STT", "minimax")  # minimax | whisper
STT_MODEL = os.getenv("DOLORES_STT_MODEL", "small")  # Whisper (respaldo local). Con GPU NVIDIA: large-v3-turbo
SAMPLE_RATE = int(os.getenv("DOLORES_SAMPLE_RATE", "24000"))  # = [features.audio].sample_rate
END_SILENCE_MS = int(os.getenv("DOLORES_END_SILENCE_MS", "350"))  # silencio que cierra un fragmento
# Cuánto esperar a que el usuario siga antes de responder (el turno se arma con varios fragmentos)
TURN_GRACE_S = float(os.getenv("DOLORES_TURN_GRACE_S", "0.25"))  # el fragmento parece completo
TURN_GRACE_INCOMPLETE_S = float(os.getenv("DOLORES_TURN_GRACE_INCOMPLETE_S", "1.1"))  # quedó a medias
ECHO_GUARD_S = 0.5  # margen tras terminar de hablar antes de volver a escuchar
MAX_SPOKEN_WORDS = int(os.getenv("DOLORES_MAX_WORDS", "40"))  # tope duro de la voz

_whisper: WhisperModel | None = None
_HALLUCINATIONS = re.compile(
    r"amara\.org|subt[ií]tulos|gracias por ver|suscr[ií]bete|^\W*$|^(gracias|m+|eh+|ah+)\W*$", re.I
)


# Anotaciones de sonido que el reconocedor mete entre corchetes o paréntesis: "[coughing]", "(música)", "[Aplausos]"
_ANOTACION = re.compile(r"\[[^\]]*\]|\([^)]*\)")
# Alfabetos que no son el de un hablante de español: con ruido de fondo el reconocedor "oye" chino, hindi, ruso...
_OTRO_ALFABETO = ("CJK", "HIRAGANA", "KATAKANA", "HANGUL", "DEVANAGARI", "CYRILLIC", "ARABIC", "HEBREW", "THAI",
                  "BENGALI", "TAMIL", "GREEK", "ARMENIAN", "GEORGIAN")


def limpiar_transcripcion(texto: str) -> str:
    """Saca de lo transcripto lo que no lo dijo una persona hablando español: anotaciones de sonido y texto en
    otros alfabetos. "Pasa al modo bajo consumo. 原告说。 哎哟" queda "Pasa al modo bajo consumo."; un fragmento que
    era solo ruido ("रनीस याते", "[coughing]") queda vacío y se descarta. Lo que sí es latino no se toca."""
    texto = _ANOTACION.sub(" ", texto or "")
    limpio = "".join(c for c in texto
                     if not (c.isalpha() and any(n in unicodedata.name(c, "") for n in _OTRO_ALFABETO))
                     and not unicodedata.name(c, "").startswith(("IDEOGRAPHIC", "FULLWIDTH", "CJK")))
    limpio = re.sub(r"\s+", " ", limpio).strip(" 	")
    return limpio if re.search(r"[A-Za-zÀ-ÿ0-9]", limpio) else ""


def _model() -> WhisperModel:
    global _whisper
    if _whisper is None:
        _whisper = WhisperModel(STT_MODEL, device="auto", compute_type="int8", cpu_threads=min(8, os.cpu_count() or 4))
    return _whisper


def warmup() -> None:
    try:
        _model()
    except Exception as e:  # noqa: BLE001 — sin red o sin modelo: se reintenta al primer uso del respaldo
        print(f"[voz] no pude precargar Whisper: {e}", flush=True)


# ------------------------------------------------------------------ entrada: detección de frases

class UtteranceDetector:
    """VAD por energía con piso de ruido adaptativo. Entra PCM16 continuo, salen frases completas."""

    FRAME_MS = 30

    def __init__(self, sample_rate: int = SAMPLE_RATE):
        self.frame_bytes = int(sample_rate * self.FRAME_MS / 1000) * 2
        self.max_bytes = sample_rate * 2 * 30  # 30 s máximo por frase
        self.floor = 150.0
        self.reset()

    def reset(self) -> None:
        self.buf = b""
        self.pre = deque(maxlen=10)  # 300 ms de pre-roll: no cortar la primera sílaba
        self.speech = bytearray()
        self.in_speech = False
        self.onset_ms = self.voiced_ms = self.silence_ms = 0

    def feed(self, pcm: bytes) -> list[bytes]:
        self.buf += pcm
        done: list[bytes] = []
        while len(self.buf) >= self.frame_bytes:
            frame, self.buf = self.buf[: self.frame_bytes], self.buf[self.frame_bytes:]
            samples = np.frombuffer(frame, dtype=np.int16).astype(np.float32)
            rms = float(np.sqrt(np.mean(samples * samples)))
            voiced = rms > max(self.floor * 3.0, 400.0)

            if not self.in_speech:
                self.pre.append(frame)
                if voiced:
                    self.onset_ms += self.FRAME_MS
                    if self.onset_ms >= 90:  # 90 ms seguidos de voz = empieza una frase
                        self.in_speech = True
                        self.speech = bytearray(b"".join(self.pre))
                        self.voiced_ms, self.silence_ms = self.onset_ms, 0
                else:
                    self.onset_ms = 0
                    self.floor = 0.95 * self.floor + 0.05 * rms
                continue

            self.speech += frame
            if voiced:
                self.voiced_ms += self.FRAME_MS
                self.silence_ms = 0
            else:
                self.silence_ms += self.FRAME_MS
            if self.silence_ms >= END_SILENCE_MS or len(self.speech) >= self.max_bytes:
                if self.voiced_ms >= 300:
                    done.append(bytes(self.speech))
                self.reset()
        return done


def _to_16k(pcm: bytes, sample_rate: int) -> np.ndarray:
    audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if sample_rate != 16000:  # ambos motores rinden igual a 16 kHz y el envío pesa menos
        n = int(len(audio) * 16000 / sample_rate)
        audio = np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def _minimax_stt(audio16k: np.ndarray) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:  # la API no acepta PCM crudo: necesita contenedor
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((np.clip(audio16k, -1, 1) * 32767).astype(np.int16).tobytes())
    r = requests.post(
        "https://api.minimax.io/v1/speech_to_text",
        headers={"Authorization": f"Bearer {os.environ['MINIMAX_API_KEY']}", "language": "es"},
        files={"file": ("frase.wav", buf.getvalue(), "audio/wav")},
        data={"model": "asr-1.0", "response_format": "json", "stream": "false"},
        timeout=20,
    )
    r.raise_for_status()
    data = r.json()
    if "text" not in data:
        raise RuntimeError(data.get("base_resp") or data)
    return data["text"].strip()


def _whisper_stt(audio16k: np.ndarray) -> str:
    segments, _ = _model().transcribe(
        audio16k, language="es", beam_size=1, without_timestamps=True, condition_on_previous_text=False,
        vad_filter=False,  # UtteranceDetector ya recortó la frase
        initial_prompt="Dolores, proyecto, MiniMax, agents.md, build, deploy, commit.",
    )
    return " ".join(s.text.strip() for s in segments).strip()


async def transcribe_pcm(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> str:
    """MiniMax (entiende mejor el voseo); si falla la red o la cuota, Whisper local."""
    audio = _to_16k(pcm, sample_rate)
    text = None
    if STT_ENGINE == "minimax" and os.getenv("MINIMAX_API_KEY"):
        try:
            text = await asyncio.to_thread(_minimax_stt, audio)
        except Exception as e:  # noqa: BLE001 — cualquier falla del proveedor activa el respaldo
            print(f"[voz] MiniMax STT falló ({e}); uso Whisper.", flush=True)
    if text is None:
        text = await asyncio.to_thread(_whisper_stt, audio)
    _debug_voz(audio, text)
    return "" if _HALLUCINATIONS.search(text) else limpiar_transcripcion(text)


_DEBUG_DIR = Path.home() / ".dolores"


def _debug_voz(audio: np.ndarray, text: str) -> None:
    """Dejar en archivo el audio que hears al ASR y lo que devuelve, para diagnosticar la voz.

    Son las dos cosas que hacen falta cuando el transcript llega raro: el wav permite reproducirlo
    fuera de la app y la línea del log muestra el texto crudo, sin el filtrado de hallucinations.
    """
    try:
        _DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        with wave.open(str(_DEBUG_DIR / "ultima_frase.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        rms = float(np.sqrt((audio ** 2).mean()))
        pico = float(np.abs(audio).max())
        log = _DEBUG_DIR / "voz.log"
        if log.exists() and log.stat().st_size > 1_000_000:  # transcripciones literales: no se guardan para siempre
            log.replace(log.with_suffix(".log.1"))
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {len(audio)/16000:.1f}s rms={rms:.5f} pico={pico:.5f} {text!r}\n")
    except OSError:  # diagnosticar la voz nunca puede romper la conversación
        pass


# Palabras con las que una frase hablada queda colgada: "hay un…", "y…", "como…", "eh…"
_DANGLING = re.compile(
    r"(?:\b(?:y|e|o|u|ni|que|de|del|la|el|lo|los|las|un|una|unos|unas|en|con|por|para|a|al|sin|sobre|"
    r"pero|como|cuando|porque|entonces|tipo|osea|o\s+sea|digamos|este|esta|bueno|hay|es|sea|"
    r"eh+|em+|mm+|ah+)|[,;:…-])$",
    re.I,
)


# Solo un saludo o un llamado ("Hola Dolores", "che", "bueno"): la persona está por decir el pedido
_ONLY_GREETING = re.compile(
    r"^(?:(?:hola|buen(?:as|os)?(?:\s+(?:dias|tardes|noches))?|che|oye|oi|escucha(?:me)?|mira|bueno|"
    r"dolores|a\s+ver)[\s,.!¡?¿]*)+$",
    re.I,
)


def ends_incomplete(text: str) -> bool:
    """True si lo transcrito parece cortado a mitad de idea (la transcripción le agrega punto igual)."""
    # La transcripción "corrige" el final colgado: "en el" -> "en él.", "como" -> "¿cómo?"
    t = unicodedata.normalize("NFD", text.strip())
    t = "".join(c for c in t if not unicodedata.combining(c))
    if _ONLY_GREETING.match(t.strip()):
        return True
    t = t.rstrip(".!?¿¡ ").strip()
    # "si" condicional (colgado) vs "sí" afirmativo (completo): se mira el original, con tilde
    if_dangling = re.search(r"\bsi$", text.strip().rstrip(".!?¿¡ "), re.I)
    return not t or bool(_DANGLING.search(t)) or bool(if_dangling) or text.strip().endswith("...")


def chime_pcm(sample_rate: int = SAMPLE_RATE) -> bytes:
    """Aviso corto y suave de 'te escucho' (dos notas, ~0,25 s) en lugar de una frase hablada."""
    out = []
    for freq, dur in ((660.0, 0.11), (990.0, 0.14)):
        t = np.arange(int(sample_rate * dur)) / sample_rate
        envelope = np.minimum(1, t / 0.01) * np.exp(-t * 18)  # ataque corto, cola que se apaga
        out.append(np.sin(2 * np.pi * freq * t) * envelope * 0.25)
    return (np.concatenate(out) * 32767).astype(np.int16).tobytes()


# ------------------------------------------------------------------ salida: TTS en streaming

def speakable(text: str) -> str:
    """Quita lo que no se debe leer en voz alta (código, rutas, markdown)."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"[*_#>|]", "", text)
    text = re.sub(r"(?:[A-Za-z]:)?(?:[\w.-]*[\\/])+(?=[\w.-]*\.\w)([\w.-]+)", r"\1", text)  # ruta -> nombre corto
    text = re.sub(r"\b([\w-]+(?:\.[\w-]+)*)\.(?:tsx?|jsx?|py|md|json|astro|vue|css|html|ya?ml|toml)\b",
                  lambda m: m.group(1).replace(".", " ").replace("-", " "), text)  # task.service.ts -> task service
    return re.sub(r"\s+", " ", text).strip()


async def synthesize_pcm(text: str, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Voz de Dolores: MiniMax (M Plan). Si falla (red, cuota), cae a Edge para no quedar muda."""
    if TTS_ENGINE == "minimax" and os.getenv("MINIMAX_API_KEY"):
        try:
            return await asyncio.to_thread(_minimax_tts, text, sample_rate)
        except Exception as e:  # noqa: BLE001 — cualquier falla del proveedor activa el respaldo
            print(f"[voz] MiniMax TTS falló ({e}); uso Edge.", flush=True)
    return await _edge_tts(text, sample_rate)


def _minimax_tts(text: str, sample_rate: int) -> bytes:
    r = requests.post(
        "https://api.minimax.io/v1/t2a_v2",
        headers={"Authorization": f"Bearer {os.environ['MINIMAX_API_KEY']}"},
        json={
            "model": MINIMAX_TTS_MODEL, "text": text, "stream": False,
            "language_boost": "Spanish", "output_format": "hex",
            "voice_setting": {"voice_id": MINIMAX_VOICE, "speed": 1.05, "vol": 1, "pitch": 0},
            "audio_setting": {"sample_rate": sample_rate, "format": "pcm", "channel": 1},  # PCM crudo: va directo al orbe
        },
        timeout=20,
    )
    r.raise_for_status()
    data = r.json()
    if data.get("base_resp", {}).get("status_code") != 0 or not (data.get("data") or {}).get("audio"):
        raise RuntimeError(data.get("base_resp"))
    return bytes.fromhex(data["data"]["audio"])


async def _edge_tts(text: str, sample_rate: int) -> bytes:
    mp3 = bytearray()
    async for chunk in edge_tts.Communicate(text, TTS_VOICE, rate="+8%").stream():
        if chunk["type"] == "audio":
            mp3.extend(chunk["data"])

    def _decode() -> bytes:
        out = bytearray()
        resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
        with av.open(io.BytesIO(bytes(mp3))) as container:
            for frame in container.decode(audio=0):
                for f in resampler.resample(frame):
                    out += f.to_ndarray().tobytes()
        for f in resampler.resample(None):
            out += f.to_ndarray().tobytes()
        return bytes(out)

    return await asyncio.to_thread(_decode) if mp3 else b""


_SENTENCE_END = re.compile(r"(?<=[.!?…:;])\s+|\n+")


LONG_SENTENCE_WORDS = 12  # más que esto se corta en comas: la voz arranca antes


def _split_long(sentence: str) -> list[str]:
    """Corta una oración larga en las comas (tramos de 4+ palabras): el TTS tarda según el largo,
    así que el primer tramo empieza a sonar mientras se genera el resto."""
    if len(sentence.split()) <= LONG_SENTENCE_WORDS:
        return [sentence]
    chunks: list[str] = []
    for piece in re.split(r"(?<=,)\s+", sentence):
        if chunks and len(chunks[-1].split()) < 4:
            chunks[-1] += " " + piece  # no dejar tramos de 1-3 palabras: suenan entrecortados
        else:
            chunks.append(piece)
    if len(chunks) > 1 and len(chunks[-1].split()) < 4:
        chunks[-2] += " " + chunks.pop()
    return chunks


class Speaker:
    """Recibe texto en streaming y lo habla oración por oración, sin esperar la respuesta completa.

    Tope duro de palabras: si el modelo se explaya, la voz se corta y ofrece el detalle.
    """

    def __init__(self, send_pcm: Callable[[bytes, str], Awaitable[None]], voice_clock: "VoiceClock",
                 on_speak: Callable[[float, str], Awaitable[None]] | None = None, max_words: int = MAX_SPOKEN_WORDS):
        self.send_pcm, self.clock, self.on_speak = send_pcm, voice_clock, on_speak
        self.track = uuid.uuid4().hex  # pista nueva por respuesta (las interrumpidas quedan bloqueadas)
        self.pending = ""
        self.words = 0
        self.max_words = max_words
        self.truncated = False
        self.spoken: list[str] = []
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._listas: asyncio.Queue[tuple[str, asyncio.Task] | None] = asyncio.Queue()
        self._adelanto = asyncio.create_task(self._sintetizar_antes())
        self.worker = asyncio.create_task(self._run())

    def feed(self, delta: str) -> None:
        self.pending += delta
        parts = _SENTENCE_END.split(self.pending)
        for sentence in parts[:-1]:
            self._enqueue(sentence)
        self.pending = parts[-1]

    async def finish(self) -> None:
        self._enqueue(self.pending)
        self.pending = ""
        if self.truncated:
            self.queue.put_nowait("¿Querés el detalle?")
        await self.queue.put(None)
        await self.worker

    @property
    def text(self) -> str:
        return " ".join(self.spoken)

    def _enqueue(self, sentence: str) -> None:
        clean = speakable(sentence)
        if not clean or self.truncated:
            return
        n = len(clean.split())
        if self.words and self.words + n > self.max_words:
            self.truncated = True
            return
        if n > self.max_words:  # una sola oración interminable: se recorta
            clean, self.truncated = " ".join(clean.split()[: self.max_words]) + ".", True
        self.words += n
        for chunk in _split_long(clean):
            self.queue.put_nowait(chunk)

    async def _sintetizar_antes(self) -> None:
        """Arranca la síntesis de cada frase apenas llega, sin esperar a que la anterior termine de sonar:
        así no queda un silencio entre frases mientras se sintetiza la siguiente."""
        while (sentence := await self.queue.get()) is not None:
            self._listas.put_nowait((sentence, asyncio.create_task(synthesize_pcm(sentence))))
        self._listas.put_nowait(None)

    async def _run(self) -> None:
        while (item := await self._listas.get()) is not None:
            sentence, sintesis = item
            try:
                pcm = await sintesis
            except Exception:  # sin red / TTS caído
                continue
            seconds = len(pcm) / (SAMPLE_RATE * 2)
            self.clock.add(seconds)
            self.spoken.append(sentence)
            if self.on_speak:
                await self.on_speak(seconds, sentence)
            step = SAMPLE_RATE  # bloques de 0,5 s
            for i in range(0, len(pcm), step):
                await self.send_pcm(pcm[i:i + step], self.track)


class VoiceClock:
    """Estima hasta cuándo suena Dolores en el navegador, para no transcribir su propio eco."""

    def __init__(self):
        self.until = 0.0

    def add(self, seconds: float) -> None:
        self.until = max(self.until, time.monotonic()) + seconds

    @property
    def speaking(self) -> bool:
        return time.monotonic() < self.until + ECHO_GUARD_S
