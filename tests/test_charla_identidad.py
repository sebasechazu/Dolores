"""Si te preguntan quién sos, Dolores contesta su identidad y no devuelve la pregunta de quién es él."""
from dolores import charla

CLAVE = "no le devuelvas la pregunta de quién es él"


def test_el_prompt_de_identidad_no_devuelve_la_pregunta():
    assert CLAVE in charla.ESTILO_MODO_CHARLA


def test_prompt_de_charla_arma_el_turno():
    prompt = charla._prompt("che, ¿y vos quién sos?", [("sebas", "hola")], contexto="", modo_charla=True)
    assert "Sebastián dice ahora: che, ¿y vos quién sos?" in prompt