"""Verificación de hablante: solo el perfil enrolado puede disparar comandos.

El perfil es un embedding de voz (Resemblyzer) guardado en ~/.dolores/voice_profile.npy. Cada turno
se compara contra ese perfil por similitud coseno; si no llega al umbral, el turno se descarta sin
responder. Mientras no exista perfil, Dolores deja pasar todo (modo arranque).
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from . import voice

# Medido con la voz del dueño en uso real: 15 turnos entre 0,61 y 0,81, y con 0,72 se rechazaban 4 de 15
# (0,719, 0,719, 0,675 y 0,612). Un filtro que ignora al dueño una de cada cuatro veces es peor que uno flojo.
UMBRAL_POR_DEFECTO = 0.60


def _umbral() -> float:
    """DOLORES_VOICE_THRESHOLD (0 a 1), si es válida; si no, el valor por defecto. Nunca rompe el arranque."""
    try:
        valor = float(os.getenv("DOLORES_VOICE_THRESHOLD", str(UMBRAL_POR_DEFECTO)))
    except ValueError:
        return UMBRAL_POR_DEFECTO
    return valor if 0.0 <= valor <= 1.0 else UMBRAL_POR_DEFECTO


THRESHOLD = _umbral()  # similitud coseno mínima para dar por reconocida la voz (se lee al arrancar)
PROFILE_PATH = Path.home() / ".dolores" / "voice_profile.npy"

_encoder = None  # una sola instancia global: cargar el modelo es caro


def _encoder_instance():
    global _encoder
    if _encoder is None:
        from resemblyzer import VoiceEncoder  # lazy: pesa y solo hace falta si hay perfil

        _encoder = VoiceEncoder()
    return _encoder


def warmup() -> None:
    """Precargar el modelo y las librerías de audio con un audio de prueba, en un hilo de fondo.

    Sin esto, la primera verificación o el primer enrolamiento de cada arranque tardan ~25 s
    (imports y compilación de librosa/numba): el turno quedaba sin respuesta todo ese tiempo."""
    try:
        sr = 16000
        _embed((np.random.randn(sr * 2) * 800).astype(np.int16).tobytes(), sr)
    except Exception as e:  # noqa: BLE001 — sin la librería: se reintenta al primer uso real
        print(f"[voz] no pude precargar la verificación de hablante: {e}", flush=True)


def has_profile() -> bool:
    return PROFILE_PATH.exists()


def _embed(pcm: bytes, sample_rate: int) -> np.ndarray:
    return _encoder_instance().embed_utterance(voice._to_16k(pcm, sample_rate))


def enroll_pcm(pcm: bytes, sample_rate: int) -> None:
    """Guarda el embedding de esta voz como el perfil del dueño."""
    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    nuevo = _embed(pcm, sample_rate)  # si el modelo falla, el perfil anterior sigue intacto
    if PROFILE_PATH.exists():  # enrolar de nuevo pisa el perfil: queda la copia por si el nuevo sale peor
        PROFILE_PATH.with_suffix(".bak.npy").write_bytes(PROFILE_PATH.read_bytes())
    np.save(str(PROFILE_PATH), nuevo)


def verify_pcm(pcm: bytes, sample_rate: int) -> float:
    """Similitud coseno entre el audio recibido y el perfil. Sin perfil devuelve -1.0."""
    if not has_profile():
        return -1.0
    profile = np.load(str(PROFILE_PATH))
    emb = _embed(pcm, sample_rate)
    return float(np.dot(emb, profile) / (np.linalg.norm(emb) * np.linalg.norm(profile)))
