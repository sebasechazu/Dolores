from dolores import pc


def test_comando_libre_rechaza_lo_destructivo():
    assert pc.problema("Get-Date") is None
    assert pc.problema("") and pc.problema("Remove-Item C:/x -Recurse") and pc.problema("git push origin main")
    assert pc.ejecutar("rm -rf /").ok is False


def test_info_tipos_y_cerrar_protegido():
    assert "ventanas" in pc.info("nada")  # tipo inválido: lista los válidos sin ejecutar nada
    assert pc.cerrar_app("python").ok is False and pc.cerrar_app("ab").ok is False
