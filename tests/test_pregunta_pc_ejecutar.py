"""La confirmación de pc_ejecutar es conversacional: no le dicta el comando crudo al dueño."""

from dolores.strategist import pregunta_de


def test_pc_ejecutar_no_cita_el_comando():
    p = pregunta_de("pc_ejecutar", {"comando": "Stop-Process -Name chrome -Force"})
    assert "Stop-Process" not in p
    assert "chrome" not in p
    assert "leelo" in p
    assert p.startswith("¿Ejecuto")