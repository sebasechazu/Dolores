"""Verificación de hablante: solo el perfil enrolado puede disparar comandos.

El perfil es un embedding de voz (Resemblyzer) guardado en ~/.dolores/voice_profile.npy. Cada turno
se compara contra ese perfil por similitud coseno; si no llega al umbral, el turno se descarta sin
responder. Mientras no exista perfil, Dolores deja pasar todo (modo arranque).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import voice

THRESHOLD = 0.72  # similitud coseno mínima para dar por reconocida la voz
PROFILE_PATH = Path.home() / ".dolores" / "voice_profile.npy"

_encoder = None  # una sola instancia global: cargar el modelo es caro


def _encoder_instance():
    global _encoder
    if _encoder is None:
        from resemblyzer import VoiceEncoder  # lazy: pesa y solo hace falta si hay perfil

        _encoder = VoiceEncoder()
    return _encoder


def has_profile() -> bool:
    return PROFILE_PATH.exists()


def _embed(pcm: bytes, sample_rate: int) -> np.ndarray:
    return _encoder_instance().embed_utterance(voice._to_16k(pcm, sample_rate))


def enroll_pcm(pcm: bytes, sample_rate: int) -> None:
    """Guarda el embedding de esta voz como el perfil del dueño."""
    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.save(str(PROFILE_PATH), _embed(pcm, sample_rate))


def verify_pcm(pcm: bytes, sample_rate: int) -> float:
    """Similitud coseno entre el audio recibido y el perfil. Sin perfil devuelve -1.0."""
    if not has_profile():
        return -1.0
    profile = np.load(str(PROFILE_PATH))
    emb = _embed(pcm, sample_rate)
    return float(np.dot(emb, profile) / (np.linalg.norm(emb) * np.linalg.norm(profile)))
