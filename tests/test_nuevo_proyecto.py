from pathlib import Path

from dolores import nuevo_proyecto
from dolores.intents import Intent, parse
from dolores.project_manager import ProjectRegistry


def test_intents_crear_y_borrar():
    assert parse("Creá un proyecto nuevo llamado tienda de ropa", False) == Intent("new_project", "tienda de ropa")
    assert parse("agregá la carpeta prueba como proyecto", False) == Intent("new_project", "prueba")
    assert parse("borrá el proyecto prueba", False) == Intent("delete_project", "prueba")
    assert parse("borrá el proyecto prueba y sus archivos", False) == Intent("delete_project", "prueba", extra="disco")
    assert parse("abrí el proyecto turnero", False).kind == "switch"  # abrir sigue siendo cambiar


def test_crear_y_borrar_proyecto(tmp_path, monkeypatch):
    reg = ProjectRegistry(tmp_path / "projects.json")  # un registro de prueba: nunca el real
    carpeta = tmp_path / "mi-app"
    proyecto, frase = nuevo_proyecto.crear(reg, str(carpeta))
    assert proyecto.project_id == "mi-app" and "mi-app" in reg.all()
    assert (carpeta / ".git").exists() and (carpeta / "agents.md").exists() and (carpeta / ".gitignore").exists()
    assert "Creé" in frase
    otra, _ = nuevo_proyecto.crear(reg, str(carpeta))  # adoptar la misma carpeta no duplica
    assert otra.project_id == "mi-app" and len(reg.all()) == 1
    assert "sigue en el disco" in nuevo_proyecto.borrar(reg, "mi-app")
    assert reg.all() == {} and carpeta.exists()


def test_borrar_no_toca_a_dolores(tmp_path):
    reg = ProjectRegistry(tmp_path / "projects.json")
    reg.register(Path(nuevo_proyecto.__file__).resolve().parent.parent, "dolores")
    assert "no me borro" in nuevo_proyecto.borrar(reg, "dolores", carpeta=True)
    assert "dolores" in reg.all()
