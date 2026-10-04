"""Pruebas de intents.parse: los intents deterministas nunca pueden cambiar de comportamiento."""
from __future__ import annotations

from dolores.intents import Intent, fold_accents, parse


def test_switch_explicito_por_nombre_de_proyecto():
    assert parse("abrime el proyecto facturas", False) == Intent("switch", "facturas")


def test_switch_por_ruta():
    assert parse("abrime C:/code/x", False) == Intent("switch", "C:/code/x")


def test_switch_maybe():
    # "vamos a <nombre>" no dice "proyecto" ni trae ruta: queda como switch_maybe.
    assert parse("vamos a facturas", False) == Intent("switch_maybe", "facturas")


def test_restart():
    assert parse("reiniciate", False) == Intent("restart")


def test_undo_solo_con_la_frase_completa():
    assert parse("deshacé el ultimo cambio", False) == Intent("undo")


def test_undo_sin_ultimo_cambio_cae_en_chat():
    # '/undo' solo no matchea: el patrón exige "último cambio".
    assert parse("/undo", False) == Intent("chat", "/undo")


def test_lowpower_on():
    assert parse("activa el modo bajo consumo", False) == Intent("lowpower_on")


def test_lowpower_off():
    assert parse("vuelve al modo normal", False) == Intent("lowpower_off")


def test_lowpower_on_any():
    # La orden no abre la frase ("dale activa el modo bajo consumo porfa"): igual es lowpower_on.
    assert parse("dale activa el modo bajo consumo porfa", False) == Intent("lowpower_on")


def test_lowpower_off_any():
    # "bueno," es muletilla inicial: se saca antes de decidir.
    assert parse("bueno, pasa al modo normal", False) == Intent("lowpower_off")


def test_negacion_anula_la_orden_de_modo():
    texto = "no quiero que salgas del bajo consumo"
    assert parse(texto, False) == Intent("chat", texto)


def test_enroll_voice():
    assert parse("grabame mi voz", False) == Intent("enroll_voice")


def test_enroll_con_no_antes():
    # Un "no" al principio anula el enrolado: la frase cae en chat con su texto original.
    texto = "no quiero grabar mi voz"
    assert parse(texto, False) == Intent("chat", texto)


def test_where():
    assert parse("/where", False) == Intent("where")


def test_list():
    assert parse("/projects", False) == Intent("list")


def test_approve_con_pendiente():
    assert parse("dale", True) == Intent("approve")


def test_reject_con_pendiente():
    # _NO matchea 'cancela' (no 'cancelar': la r final no está en el patrón).
    assert parse("cancela", True) == Intent("reject")


def test_fallback_chat():
    assert parse("hola como estas", False) == Intent("chat", "hola como estas")


def test_fold_accents_conserva_la_enie():
    # La ñ nunca se toca; la á solo pierde la tilde. No se agregan letras que no estaban.
    assert fold_accents("mañana reiniáte") == "mañana reiniate"


def test_sistema_y_abrir():
    for dicho, accion in (("pausá la música", "play"), ("siguiente canción", "siguiente"), ("subí el volumen", "vol_subir"),
                          ("bajá el volumen", "vol_bajar"), ("silenciá", "mute"), ("bloqueá la pc", "bloquear"),
                          ("sacá una captura de pantalla", "captura")):
        assert parse(dicho, False) == Intent("system", accion), dicho
    assert parse("Abre Chrome.", False) == Intent("open_app", "app:chrome")
    assert parse("abrí el VS Code", False) == Intent("open_app", "app:vscode")
    assert parse("pausa un momento mientras te explico el proyecto", False).kind == "chat"
    assert parse("abre el proyecto facturas", False) == Intent("switch", "facturas")


def test_apagar_suspender_piden_confirmacion():
    assert parse("apagá la pc", False) == Intent("system_confirm", "apagar")
    assert parse("quiero que apagues la compu", False) == Intent("system_confirm", "apagar")
    assert parse("suspendé la computadora", False) == Intent("system_confirm", "suspender")
    assert parse("poné la pc en suspensión", False) == Intent("system_confirm", "suspender")
    assert parse("cancelá el apagado", False) == Intent("system", "cancelar_apagado")
    assert parse("apagá la luz", False).kind != "system_confirm"


def test_apagar_el_sistema_con_vocativo_mal_transcrito():
    assert parse("Dolor es apagar el sistema.", False) == Intent("system_confirm", "apagar")
    assert parse("Dolores, apagá el sistema", False) == Intent("system_confirm", "apagar")


def test_apagar_en_indicativo():  # la transcripción devolvió "Apago el sistema." por "Apagá el sistema"
    assert parse("Apago el sistema.", False) == Intent("system_confirm", "apagar")
    assert parse("apaga la pc", False) == Intent("system_confirm", "apagar")
    assert parse("suspendo la compu", False) == Intent("system_confirm", "suspender")
