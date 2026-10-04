"""Armado del turno: une los fragmentos de voz de una persona que piensa mientras habla.

Cada pausa cierra un fragmento (que se transcribe enseguida), pero el TURNO se envía solo cuando
la persona dejó de hablar de verdad: si lo dicho quedó colgado ("hay un…", "como…") se espera más,
y mientras siga llegando voz o haya fragmentos transcribiéndose, no se responde.
"""
from __future__ import annotations

import asyncio
import inspect
import time
from typing import Awaitable, Callable

from . import voice


def _wants_pcm(fn: Callable) -> bool:
    """El turno se entrega como (texto, pcm); los callbacks de un solo argumento siguen funcionando."""
    try:
        return len(inspect.signature(fn).parameters) >= 2
    except (TypeError, ValueError):
        return True


class TurnAssembler:
    def __init__(self, transcribe: Callable[[bytes], Awaitable[str]], is_speaking: Callable[[], bool],
                 on_partial: Callable[[str], Awaitable[None]], on_turn: Callable[[str, bytes], Awaitable[None]],
                 grace: float | None = None, grace_incomplete: float | None = None):
        self.transcribe, self.is_speaking = transcribe, is_speaking
        self.on_partial, self.on_turn = on_partial, on_turn
        self._on_turn_pcm = _wants_pcm(on_turn)
        self.grace = voice.TURN_GRACE_S if grace is None else grace
        self.grace_incomplete = voice.TURN_GRACE_INCOMPLETE_S if grace_incomplete is None else grace_incomplete
        self.parts: dict[int, str] = {}
        self.audio: dict[int, bytes] = {}  # PCM crudo de cada fragmento (verificación de hablante)
        self.seq = 0
        self.pending = 0
        self.timer: asyncio.Task | None = None
        self.last_end = 0.0  # cuándo terminó de hablar (fin del último fragmento)

    def fragment(self, pcm: bytes) -> asyncio.Task:
        """Llega un fragmento (el detector vio una pausa)."""
        seq, self.seq = self.seq, self.seq + 1
        self.pending += 1
        self.last_end = time.monotonic()
        return asyncio.create_task(self._transcribe(seq, pcm))

    @property
    def text(self) -> str:
        return " ".join(self.parts[k] for k in sorted(self.parts))

    @property
    def raw(self) -> bytes:
        """El audio del turno completo, en orden: sirve para verificar quién habló."""
        return b"".join(self.audio[k] for k in sorted(self.audio))

    async def _transcribe(self, seq: int, pcm: bytes) -> None:
        self.audio[seq] = pcm
        text = ""
        try:
            text = await self.transcribe(pcm)
        except Exception as exc:
            # Un fragmento que no se pudo transcribir se descarta, pero el turno se reprograma igual:
            # si no, el reloj queda sin armar y lo que dijo la persona se pierde en silencio.
            print(f"[voz] fragmento {seq}: no se pudo transcribir ({exc})", flush=True)
        else:
            print(f"[voz] fragmento {seq}: {text!r}", flush=True)
        finally:
            self.pending -= 1
        if text:
            self.parts[seq] = text
            await self.on_partial(self.text)
        else:
            self.audio.pop(seq, None)  # ruido o silencio: su audio bajaría el puntaje de la verificación de voz
        self._schedule()

    def _schedule(self) -> None:
        if self.timer and not self.timer.done():
            self.timer.cancel()  # llegó otro fragmento: el reloj vuelve a empezar
        self.timer = asyncio.create_task(self._dispatch_when_done())

    async def _dispatch_when_done(self) -> None:
        if not self.text:
            return
        # La espera corre desde que DEJÓ DE HABLAR, no desde que terminó la transcripción: el tiempo de
        # transcribir ya cuenta como espera, así que en la práctica casi no suma demora.
        grace = self.grace_incomplete if voice.ends_incomplete(self.text) else self.grace
        await asyncio.sleep(max(0.0, self.last_end + grace - time.monotonic()))
        waited = 0.0
        while (self.pending or self.is_speaking()) and waited < 20:  # sigue hablando: esperar
            await asyncio.sleep(0.2)
            waited += 0.2
        text, self.parts, self.timer = self.text, {}, None  # desde acá ya no se cancela
        raw, self.audio = self.raw, {}  # el audio del turno se lleva antes de limpiar
        print(f"[voz] turno ({time.monotonic() - self.last_end:.1f}s después de que dejó de hablar): {text!r}",
              flush=True)
        await self.on_turn(text, raw) if self._on_turn_pcm else await self.on_turn(text)
