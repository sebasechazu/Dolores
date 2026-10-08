"""Crear un proyecto desde cero, o adoptar una carpeta que ya existe (dolores/nuevo_proyecto.py).

Sirve para cualquier tipo de proyecto (Python, Angular, lo que sea): acá solo se prepara la base —carpeta, git,
agents.md, registro—; el armado del stack lo hace Dolores después, con un contrato para MiniMax o con pc_ejecutar.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from .project_manager import Project, ProjectRegistry, bootstrap_agents_md, repo_roots

GITIGNORE = """# Dolores: lo mínimo que casi todo proyecto quiere ignorar
.venv/
venv/
node_modules/
__pycache__/
*.pyc
.env
.env.*
dist/
build/
.angular/
.idea/
.vscode/
*.log
"""


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-")


def carpeta_base() -> Path:
    """Dónde nacen los proyectos nuevos: la primera raíz de repos configurada, o ~/repositorios."""
    for raiz in repo_roots():
        if raiz.is_dir():
            return raiz
    return Path.home() / "repositorios"


def buscar_carpeta(nombre: str) -> Path | None:
    """Una carpeta ya existente con ese nombre, mirando donde el dueño suele tener sus cosas."""
    buscado = _slug(nombre)
    if not buscado:
        return None
    sitios = [*repo_roots(), Path.home() / "repositorios", Path.home() / "Desktop", Path.home() / "Documents",
              Path.home() / "OneDrive" / "Escritorio", Path.home()]
    for sitio in sitios:
        try:
            if not sitio.is_dir():
                continue
            for hija in sorted(sitio.iterdir()):
                if hija.is_dir() and not hija.name.startswith(".") and _slug(hija.name) == buscado:
                    return hija
                # un nivel más adentro (repositorios/prueba): contenedores como ~/repositorios dentro de ~
                if hija.is_dir() and _slug(hija.name) in ("repositorios", "repos", "proyectos", "code"):
                    sub = hija / nombre.strip()
                    if sub.is_dir():
                        return sub
                    for nieta in sorted(hija.iterdir()):
                        if nieta.is_dir() and _slug(nieta.name) == buscado:
                            return nieta
        except OSError:
            continue
    return None


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def crear(registry: ProjectRegistry, nombre: str, git: bool = True) -> tuple[Project, str]:
    """Deja listo un proyecto: carpeta (nueva o la que ya existía), git con su primer commit, agents.md y registro.

    `nombre` es un nombre ('prueba', 'tienda nueva') o una ruta absoluta. Un nombre que coincide con una carpeta
    existente la adopta; si no, nace en la carpeta base. Devuelve (proyecto, frase para decir)."""
    nombre = (nombre or "").strip().strip("\"'")
    if not _slug(nombre) and not Path(nombre).is_absolute():
        raise ValueError("Decime cómo se llama el proyecto.")
    if Path(nombre).expanduser().is_absolute():
        root, existia = Path(nombre).expanduser(), Path(nombre).expanduser().is_dir()
    else:
        encontrada = buscar_carpeta(nombre)
        root, existia = (encontrada, True) if encontrada else (carpeta_base() / _slug(nombre), False)
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve()

    pid = _slug(root.name) or "proyecto"
    if pid in registry.all() and Path(registry.all()[pid]).resolve() != root:
        pid = _slug(f"{root.parent.name}-{root.name}")  # mismo nombre en otra carpeta: se desambigua con el padre
    project = registry.register(root, pid)
    if not project.agents_path.exists():
        bootstrap_agents_md(project)

    notas = []
    if git:
        try:
            if not (root / ".git").exists():
                _git(root, "init", "-b", "main")
                notas.append("con Git")
            if not (root / ".gitignore").exists():
                (root / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
            if _git(root, "rev-parse", "--verify", "HEAD").returncode != 0:  # todavía sin ningún commit
                _git(root, "add", "-A")
                if _git(root, "commit", "-m", "Proyecto inicial").returncode != 0:
                    notas.append("sin primer commit (revisá tu nombre de Git)")
        except (OSError, subprocess.TimeoutExpired):
            notas.append("sin Git: no lo encontré")
    cabeza = f"Adopté la carpeta {root.name} como proyecto" if existia else f"Creé el proyecto {root.name}"
    return project, f"{cabeza}{' ' + ' '.join(notas) if notas else ''}. Ya está activo."


def _es_carpeta_delicada(raiz: Path) -> bool:
    """La carpeta personal, una raíz de disco, o algo que contiene a Dolores o a la carpeta personal: nunca a la Papelera."""
    try:
        raiz = raiz.resolve()
        casa, dolores = Path.home().resolve(), Path(__file__).resolve().parent.parent
        return raiz == Path(raiz.anchor) or raiz == casa or casa.is_relative_to(raiz) or dolores.is_relative_to(raiz) \
            or raiz.parent == casa and raiz.name.lower() in {"documents", "documentos", "desktop", "escritorio", "downloads",
                                                              "descargas", "pictures", "imagenes", "onedrive", ".ssh", "appdata"}
    except OSError:
        return True


def borrar(registry: ProjectRegistry, nombre: str, carpeta: bool = False) -> str:
    """Saca un proyecto del registro. Con `carpeta`, además manda su carpeta a la Papelera de Windows (recuperable).

    El proyecto 'dolores' (ella misma) no se borra. Devuelve la frase para decir."""
    query = (nombre or "").strip()
    ruta = Path(query.strip("\"'")).expanduser() if query else None
    if ruta is not None and ruta.is_absolute():  # resolve() adoptaría cualquier carpeta y después se podría mandar a la Papelera
        try:
            conocidas = {Path(p).resolve() for p in registry.all().values()}
            if ruta.resolve() not in conocidas:
                return f"No encuentro el proyecto {query}: solo borro proyectos registrados."
        except OSError:
            return f"No encuentro el proyecto {query}."
    try:
        project = registry.resolve(query)  # nombre exacto o difuso, o ruta; nunca otra cosa
    except Exception:  # noqa: BLE001 — ProjectError u OSError: Dolores solo dice que no lo encontró
        return f"No encuentro el proyecto {query or 'que decís'}."
    if project.project_id == "dolores" or project.root == Path(__file__).resolve().parent.parent:
        return "A mí misma no me borro."
    if carpeta and _es_carpeta_delicada(project.root):
        return f"No mando esa carpeta a la Papelera: es demasiado importante ({project.root.name}). Saco el proyecto a mano si querés."
    registry.unregister(project.project_id)
    if not carpeta:
        return f"Saqué {project.project_id} de mis proyectos. La carpeta sigue en el disco."
    if not project.root.is_dir():
        return f"Saqué {project.project_id}. Su carpeta ya no existía."
    guion = ("Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory("
             "$env:DOLORES_CARPETA, 'OnlyErrorDialogs', 'SendToRecycleBin')")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", guion], capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL,
                           env={**os.environ, "DOLORES_CARPETA": str(project.root)},
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return f"Saqué {project.project_id}, pero no pude mandar la carpeta a la Papelera."
    if r.returncode != 0 or project.root.exists():
        return f"Saqué {project.project_id}, pero la carpeta no se pudo borrar."
    return f"Borré {project.project_id} y mandé su carpeta a la Papelera."
