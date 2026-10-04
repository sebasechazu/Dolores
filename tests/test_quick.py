"""Pruebas de quick.match: frases cortas y directas se resuelven sin IA; las compuestas, no."""
from __future__ import annotations

import pytest

from dolores.quick import match


@pytest.mark.parametrize("frase, nombre", [
    ("comitame", "commit"),
    ("estado de git", "git_status"),
    ("git log", "git_log"),
    ("en que rama", "git_branch"),
    ("corre los tests", "tests"),
    ("corre el build", "build"),
])
def test_frases_cortas_devuelven_su_quick(frase, nombre):
    quick = match(frase)
    assert quick is not None, f"'{frase}' no matcheó ningún Quick"
    assert quick.name == nombre


def test_build_matchea_por_nombre_sin_depender_del_comando_del_proyecto():
    # match() solo mira la frase: el comando del proyecto (que puede no existir) es otro tema.
    quick = match("corre el build")
    assert quick is not None, "'corre el build' no matcheó ningún Quick"
    assert quick.name == "build"


def test_frase_larga_y_compuesta_no_es_quick():
    # 10 palabras (> 8) y conector compuesto ('y'): va a Dolores, no a un comando rápido.
    assert match("corre los tests y despues avisame que paso con todo") is None
