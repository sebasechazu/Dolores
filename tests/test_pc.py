from dolores import pc


def test_correr_ejecuta_sin_filtros_y_devuelve_la_salida():
    ok, salida = pc.correr("Write-Output hola")
    assert ok and "hola" in salida
    assert pc.correr("")[0] is False


def test_info_tipos_y_cerrar_protegido():
    assert "ventanas" in pc.info("nada")  # tipo inválido: lista los válidos sin ejecutar nada
    assert pc.cerrar_app("python").ok is False and pc.cerrar_app("ab").ok is False
