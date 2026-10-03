"""Project Manager: única autoridad sobre rutas y agents.md.

Ni Dolores (Claude) ni MiniMax deciden rutas. Este módulo resuelve proyectos,
valida que todo quede dentro de la raíz activa y edita agents.md por secciones.
"""
from __future__ import annotations

import difflib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DOLORES_HOME = Path(os.getenv("DOLORES_HOME", Path.home() / ".dolores"))
REGISTRY_PATH = DOLORES_HOME / "projects.json"
STATE_PATH = DOLORES_HOME / "state.json"  # último proyecto activo: sobrevive reinicios y F5
TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "templates" / "agents.md"
AGENTS_FILENAME = "agents.md"

# Secciones que cada actor puede escribir. Dolores no toca errors/handoff: los escribe el backend.
DOLORES_WRITABLE = {"profile", "directive", "memory"}
BACKEND_WRITABLE = {"profile", "errors", "handoff", "directive", "memory"}
MAX_ERROR_ROWS = 10


class ProjectError(Exception):
    pass


@dataclass(frozen=True)
class Project:
    project_id: str
    root: Path

    @property
    def agents_path(self) -> Path:
        return self.root / AGENTS_FILENAME

    def resolve_inside(self, relative: str) -> Path:
        """Resuelve una ruta relativa y rechaza cualquier escape (.., absolutas, symlinks)."""
        target = (self.root / relative).resolve()
        if not target.is_relative_to(self.root):
            raise ProjectError(f"Ruta fuera del proyecto: {relative}")
        return target


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class ProjectRegistry:
    def __init__(self, path: Path = REGISTRY_PATH):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, str] = (
            json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        )

    def save(self) -> None:
        self.path.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")

    def all(self) -> dict[str, str]:
        return dict(self._data)

    def register(self, root: Path, project_id: str | None = None) -> Project:
        root = root.resolve()
        pid = project_id or _slug(root.name)
        self._data[pid] = str(root)
        self.save()
        return Project(pid, root)

    def resolve(self, query: str) -> Project:
        """Nombre del registro (exacto o difuso) o ruta absoluta. Nunca otra cosa."""
        query = query.strip().strip("\"'")
        as_path = Path(query).expanduser()
        if as_path.is_absolute():
            return self._validate(as_path, register=True)

        slug = _slug(query)
        if slug in self._data:
            return self._validate(Path(self._data[slug]), pid=slug)
        # Coincidencia difusa: "ftn" -> "ftn-tasks" (prefijo) y "tiendo online" -> "tienda-online" (error de STT).
        compact = {pid.replace("-", ""): pid for pid in self._data}
        matches = [pid for c, pid in compact.items() if slug.replace("-", "") in c]
        if not matches:
            close = difflib.get_close_matches(slug.replace("-", ""), list(compact), n=2, cutoff=0.8)
            matches = [compact[c] for c in close]
        if len(matches) == 1:
            return self._validate(Path(self._data[matches[0]]), pid=matches[0])
        if len(matches) > 1:
            raise ProjectError(f"Ambiguo: {', '.join(matches)}")
        raise ProjectError(f"No conozco el proyecto '{query}'")

    def detect_from_cwd(self, start: Path | None = None) -> Project | None:
        """Sube desde cwd buscando agents.md (como git busca .git)."""
        current = (start or Path.cwd()).resolve()
        for folder in (current, *current.parents):
            if (folder / AGENTS_FILENAME).is_file():
                return self.register(folder)
        return None

    def _validate(self, root: Path, pid: str | None = None, register: bool = False) -> Project:
        root = root.resolve()
        if not root.is_dir():
            raise ProjectError(f"El directorio no existe: {root}")
        project = self.register(root, pid) if register else Project(pid or _slug(root.name), root)
        if project.agents_path.parent != project.root:  # invariante explícita
            raise ProjectError("agents.md fuera de la raíz")
        if not project.agents_path.exists():
            bootstrap_agents_md(project)
        return project


def save_last_project(project_id: str) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps({"last_project": project_id}), encoding="utf-8")


def load_last_project() -> str | None:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8")).get("last_project")
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- agents.md I/O

_BLOCK = r"(<!-- DOLORES:BEGIN {name} -->\n)(.*?)(\n<!-- DOLORES:END {name} -->)"


def bootstrap_agents_md(project: Project) -> None:
    text = TEMPLATE_PATH.read_text(encoding="utf-8")
    text = re.sub(r"^project_id: .*$", f"project_id: {project.project_id}", text, count=1, flags=re.M)
    project.agents_path.write_text(text, encoding="utf-8")


def read_agents_md(project: Project) -> str:
    return project.agents_path.read_text(encoding="utf-8")


def read_section(project: Project, name: str) -> str:
    m = re.search(_BLOCK.format(name=re.escape(name)), read_agents_md(project), flags=re.S)
    return m.group(2) if m else ""


def write_section(project: Project, name: str, content: str, actor: str = "backend") -> None:
    allowed = DOLORES_WRITABLE if actor == "dolores" else BACKEND_WRITABLE
    if name not in allowed:
        raise ProjectError(f"{actor} no puede escribir la sección '{name}'")
    text = read_agents_md(project)
    pattern = _BLOCK.format(name=re.escape(name))
    if not re.search(pattern, text, flags=re.S):
        raise ProjectError(f"Marcadores de '{name}' no encontrados en agents.md")
    text = re.sub(pattern, lambda m: m.group(1) + content.strip() + m.group(3), text, count=1, flags=re.S)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = re.sub(r"^last_sync: .*$", f"last_sync: {stamp}", text, count=1, flags=re.M)
    project.agents_path.write_text(text, encoding="utf-8")


def append_error(project: Project, contract_id: str, command: str, exit_code: int,
                 signature: str, status: str = "abierto") -> None:
    """Agrega una fila al Error Registry y conserva solo las últimas MAX_ERROR_ROWS."""
    lines = read_section(project, "errors").splitlines()
    header, rows = lines[:2], [l for l in lines[2:] if l.startswith("|")]
    sig = signature.replace("|", "/").replace("\n", " ")[:120]
    date = datetime.now().strftime("%Y-%m-%d %H:%M")
    rows.append(f"| {date} | {contract_id} | `{command}` | {exit_code} | {sig} | {status} |")
    write_section(project, "errors", "\n".join(header + rows[-MAX_ERROR_ROWS:]))
