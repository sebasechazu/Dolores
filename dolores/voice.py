"""Voz: escucha continua (VAD), STT local (faster-whisper) y TTS en streaming (edge-tts).

Modo conversación: el micrófono queda abierto; cada frase se detecta por silencio y se procesa
sola. Mientras Dolores habla, la entrada se descarta (half-duplex) para que no se escuche a sí misma.
"""
from __future__ import annotations

import asyncio
import io
import os
import re
import time
import uuid
from collections import deque
from typing import Awaitable, Callable

import av
import edge_tts
import numpy as np
from faster_whisper import WhisperModel

TTS_VOICE = os.getenv("DOLORES_VOICE", "es-AR-ElenaNeural")
STT_MODEL = os.getenv("DOLORES_STT_MODEL", "small")  # CPU: small; con GPU NVIDIA: large-v3-turbo
SAMPLE_RATE = int(os.getenv("DOLORES_SAMPLE_RATE", "24000"))  # = [features.audio].sample_rate
END_SILENCE_MS = int(os.getenv("DOLORES_END_SILENCE_MS", "800"))  # silencio que cierra una frase
ECHO_GUARD_S = 0.5  # margen tras terminar de hablar antes de volver a escuchar
MAX_SPOKEN_WORDS = int(os.getenv("DOLORES_MAX_WORDS", "40"))  # tope duro de la voz

_whisper: WhisperModel | None = None
_HALLUCINATIONS = re.compile(
    r"amara\.org|subt[ií]tulos|gracias por ver|suscr[ií]bete|^\W*$|^(gracias|m+|eh+|ah+)\W*$", re.I
)


def _model() -> WhisperModel:
    global _whisper
    if _whisper is None:
        _whisper = WhisperModel(STT_MODEL, device="auto", compute_type="int8", cpu_threads=min(8, os.cpu_count() or 4))
    return _whisper


def warmup() -> None:
    _model()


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


async def transcribe_pcm(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> str:
    def _run() -> str:
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        if sample_rate != 16000:  # whisper espera 16 kHz
            n = int(len(audio) * 16000 / sample_rate)
            audio = np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)
        segments, _ = _model().transcribe(
            audio, language="es", beam_size=1, without_timestamps=True, condition_on_previous_text=False,
            vad_filter=False,  # UtteranceDetector ya recortó la frase
            initial_prompt="Dolores, proyecto, MiniMax, agents.md, build, deploy, commit.",
        )
        return " ".join(s.text.strip() for s in segments).strip()

    text = await asyncio.to_thread(_run)
    return "" if _HALLUCINATIONS.search(text) else text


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
        self.queue.put_nowait(clean)

    async def _run(self) -> None:
        while (sentence := await self.queue.get()) is not None:
            try:
                pcm = await synthesize_pcm(sentence)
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
