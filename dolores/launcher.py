"""Abrir programas de Windows desde una lista blanca (dolores/launcher.py).

El nombre llega por voz, así que no puede abrirse cualquier cosa: lo único que sale de acá está
escrito en WHITELIST. Sin dependencias: os.startfile y, si hace falta, la ruta donde se instala.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class App:
    nombre: str  # cómo lo llama Dolores al hablar de él
    objetivo: str = ""  # lo que se le pasa a os.startfile: un protocolo ("spotify:") o una ruta
    ruta: str = ""  # dónde suele instalarse; %LOCALAPPDATA% y %APPDATA% se expanden
    ejecutable: str = ""  # el .exe, para el caso de que esté en el PATH
    aliases: tuple[str, ...] = ()  # como puede transcribirlo la voz (sin tildes ni espacios)

    def candidatos(self) -> list[str]:
        """Las formas de abrirla, de la más segura a la menos: el protocolo funciona si el programa
        está registrado aunque no esté en la ruta de siempre."""
        salida = [self.objetivo] if self.objetivo else []
        if self.ruta:
            salida.append(os.path.expandvars(self.ruta))
        if self.ejecutable:
            salida.append(self.ejecutable)
        return salida


@dataclass
class Apertura:
    ok: bool
    hablado: str  # una frase corta para decir, nunca un error técnico crudo


# La lista blanca. Para sumar un programa alcanza con agregar una entrada acá (y el alias que entienda la voz).
WHITELIST: dict[str, App] = {
    "spotify": App(nombre="Spotify", objetivo="spotify:", ruta=r"%LOCALAPPDATA%\Spotify\Spotify.exe",
                   ejecutable="Spotify.exe", aliases=("spotifai", "spotifyapp", "spotify musical")),
}


def abrir_app(nombre: str) -> Apertura:
    """Abre una app de la lista blanca. Nunca lanza excepción: si no está instalada o no existe,
    devuelve un mensaje para hablar, no un error."""
    clave = (nombre or "").strip().lower()
    app = WHITELIST.get(clave)
    if app is None:
        return Apertura(False, f"No puedo abrir {clave or 'eso'}: no está permitido.")
    if not hasattr(os, "startfile"):  # abrir el escritorio es cosa de Windows
        return Apertura(False, "Acá no puedo abrir programas: esto corre en Windows.")
    for candidato in app.candidatos():
        try:
            os.startfile(candidato)
            return Apertura(True, f"Abro {app.nombre}.")
        except (OSError, ValueError):
            continue  # este candidato no existe en esta PC: se prueba el siguiente
    return Apertura(False, f"No encontré {app.nombre} en esta PC.")


def permitidas() -> str:
    """Los nombres de la lista blanca, para responder 'qué podés abrir'."""
    return ", ".join(app.nombre for app in WHITELIST.values()) or "ninguna"
