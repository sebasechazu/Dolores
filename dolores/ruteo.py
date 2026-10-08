"""Quién atiende cada turno (dolores/ruteo.py): la decisión, como una función pura.

handle() (app.py) la usa para decidir y la herramienta simular_ruteo la usa para explicar: "si dijeras X, ¿a quién le toca?"
sin ejecutar nada. Estar en un solo lugar evita que lo explicado y lo que de verdad pasa se separen.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import charla

SIN_CHARLA = ("approve", "reject", "pantalla")  # estos turnos van siempre al cerebro


@dataclass
class Ruta:
    charla_primero: bool  # lo contesta primero la charla (frase fija o MiniMax); si escala, sigue el cerebro
    barato: bool  # el cerebro que sigue es el barato (MiniMax) y no Claude
    agente: str  # "minimax" | "claude": quién piensa si el turno llega al cerebro
    correo_turnos: int  # cuántos turnos más se sigue hablando de mails
    razon: str

    def contar(self) -> str:
        cerebro = "MiniMax (barato)" if self.agente == "minimax" else "Claude"
        if self.charla_primero:
            return f"Lo contesta primero la charla ({self.razon}); si contesta ESCALAR pasa al cerebro {cerebro}."
        return f"Va directo al cerebro {cerebro}: {self.razon}."


def decidir(texto: str, intent_kind: str, *, modo_asistente: bool, modo_charla_definido: bool, modo_charla: bool,
            bajo_consumo: bool, correo_turnos: int, hay_pendiente: bool, pregunta_abierta: bool) -> Ruta:
    """El camino de un turno que no es un comando directo."""
    if charla.menciona_correo(texto):
        turnos, hablan_de_mails = charla.CORREO_TURNOS, True  # los mails solo los ve Claude (MiniMax no tiene Gmail)
    elif correo_turnos > 0 and charla.sigue_el_correo(texto):
        turnos, hablan_de_mails = correo_turnos, True  # seguimiento: "borralos", "esos cuatro"
    else:
        turnos, hablan_de_mails = max(0, correo_turnos - 1), False
    activo = turnos > 0
    if intent_kind in SIN_CHARLA or activo:
        charla_primero = False
    elif modo_charla_definido:
        charla_primero = modo_charla
    else:
        charla_primero = (charla.es_charla(texto) or charla.respuesta_fija(texto) is not None
                          or charla.es_conversacion(texto, hay_contrato=hay_pendiente, pregunta_abierta=pregunta_abierta))
    pide_claude = charla.pide_claude(texto)
    barato = bool(modo_asistente and not pide_claude and not activo and intent_kind != "pantalla")
    agente = "minimax" if (barato or bajo_consumo) else "claude"
    if hablan_de_mails:
        razon = "se habla de mails y solo Claude los ve"
    elif intent_kind == "pantalla":
        razon = "la pantalla solo la ve Claude"
    elif pide_claude:
        razon = "pediste a Claude"
    elif charla_primero and modo_asistente:
        razon = "modo asistente: conversa MiniMax"
    elif barato:
        razon = "modo asistente barato"
    elif bajo_consumo:
        razon = "modo bajo consumo"
    elif charla_primero:
        razon = "es charla"
    else:
        razon = "es trabajo: lo piensa el cerebro"
    return Ruta(charla_primero, barato, agente, turnos, razon)
