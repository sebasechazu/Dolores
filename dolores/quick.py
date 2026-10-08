"""Comandos rápidos: consultas frecuentes resueltas sin ninguna IA.

Frase fija -> comando fijo -> respuesta por plantilla. Menos de un segundo (más lo que tarde el
comando), cero cuota de Claude o MiniMax. Las consultas pasan por la política de run_check. La única
escritura es el commit local: seguro y reversible, así que tampoco pide confirmación (push, nunca).
"""
from __future__ import annotations

import asyncio
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Awaitable, Callable

from . import archivos, selfmod
from .executor import CommandResult, run_check
from .intents import strip_leading
from .project_manager import Project, read_section


@dataclass
class Quick:
    name: str
    pattern: re.Pattern
    command: Callable[[Project], str | None] = lambda p: None  # None: el proyecto no tiene ese comando
    summarize: Callable[[CommandResult], str] = lambda r: ""
    missing: str = ""
    action: Callable[[Project, str], Awaitable[str]] | None = None  # en vez de comando + resumen


# ------------------------------------------------------------------ commit local

def _git(project: Project, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=project.root, capture_output=True, text=True, encoding="utf-8")


def _quitar_secretos(project: Project) -> list[str]:
    """Saca del commit los archivos de secretos (.env, claves) que `git add -A` acaba de sumar. Devuelve cuáles."""
    r = _git(project, "diff", "--cached", "--name-only", "-z")
    secretos = [f for f in r.stdout.split("\0") if f and archivos.es_secreto(Path(f))]
    if secretos:
        _git(project, "reset", "-q", "--", *secretos)
    return secretos


def commit(project: Project, message: str | None = None) -> str:
    """git add -A + commit en el proyecto. Devuelve la frase a decir. Nunca hace push."""
    status = _git(project, "status", "--porcelain")
    if status.returncode != 0:
        return "Este proyecto no tiene repositorio git."
    files = [_short(line[3:]) for line in status.stdout.splitlines() if line.strip()]
    if not files:
        return "No hay nada para commitear."
    message = (message or f"Actualiza {_join(files)}").strip().rstrip(".")
    aparte = ""
    if selfmod.is_self(project):
        selfmod.commit_all(message)
    else:
        _git(project, "add", "-A")
        if secretos := _quitar_secretos(project):  # un commit por voz no puede meter una clave al historial
            aparte = f" Dejé afuera {len(secretos)} archivo{'s' if len(secretos) > 1 else ''} de secretos."
        result = _git(project, "commit", "-q", "-m", message)
        if result.returncode != 0 and "identity" in (result.stderr or "").lower():  # git sin usuario configurado
            result = _git(project, "-c", "user.name=Dolores", "-c", "user.email=dolores@localhost",
                          "commit", "-q", "-m", message)
        if result.returncode != 0:
            return f"No pude commitear: {(result.stderr or result.stdout).strip().splitlines()[-1][:120]}"
    return f"Commit hecho con {len(files)} archivo{'s' if len(files) > 1 else ''}: {message}.{aparte}"


async def _commit_action(project: Project, text: str) -> str:
    m = re.search(r"(?:con\s+(?:el\s+)?mensaje|que\s+diga)\s+(.+)$", strip_leading(text), re.I)
    return await asyncio.to_thread(commit, project, m.group(1) if m else None)


def _short(path: str) -> str:
    return PurePosixPath(path.strip().strip('"').replace("\\", "/")).name


def _join(items: list[str], limit: int = 3) -> str:
    shown = items[:limit]
    text = ", ".join(shown[:-1]) + (" y " + shown[-1] if len(shown) > 1 else shown[0])
    return text + (f", y {len(items) - limit} más" if len(items) > limit else "")


def _profile_command(project: Project, action: str) -> str | None:
    """Comando de la tabla de 01 · Profile (fila `| test | \\`cmd\\` |`)."""
    if selfmod.is_self(project) and action == "test":
        return f"{selfmod.PY} selftest.py"
    m = re.search(rf"^\|\s*{action}\s*\|\s*`([^`]+)`", read_section(project, "profile"), re.M | re.I)
    return m.group(1).strip() if m else None


def _status_summary(r: CommandResult) -> str:
    if r.exit_code != 0:
        return "No pude leer git. ¿Este proyecto tiene repositorio?"
    files = [_short(line[3:]) for line in r.stdout_tail.splitlines() if line.strip()]
    files = [f for f in files if f != "agents.md"] or files
    if not files:
        return "No hay cambios pendientes."
    return f"Hay {len(files)} archivo{'s' if len(files) > 1 else ''} con cambios: {_join(files)}."


def _log_summary(r: CommandResult) -> str:
    subjects = [re.sub(r"^dolores:\s*", "", s.strip()) for s in r.stdout_tail.splitlines() if s.strip()]
    if r.exit_code != 0 or not subjects:
        return "No hay commits todavía."
    return f"Último commit: {subjects[0]}." + (f" Antes: {subjects[1]}." if len(subjects) > 1 else "")


def _run_summary(ok: str, failed: str) -> Callable[[CommandResult], str]:
    def summarize(r: CommandResult) -> str:
        if r.exit_code == 0:
            return ok
        return f"{failed}: {r.signature or 'sin detalle'}. ¿Lo reviso?"
    return summarize


QUICK: list[Quick] = [
    Quick("commit",  # "comita" / "comitea": así lo suele transcribir MiniMax
          re.compile(r"\b(?:com+it(?:e|i)?[aá](?:me)?|com+it(?:e|i)?ar|hac[eé]\s+(?:un\s+)?com+it|hacer\s+(?:un\s+)?com+it"
                     r"|guard[aá]\s+(?:los\s+|todos\s+los\s+)?cambios)\b", re.I),
          action=_commit_action),
    Quick("git_status",
          re.compile(r"\b(?:estado\s+de(?:l)?\s+git|git\s+status|hay\s+cambios|cambios\s+(?:pendientes|sin\s+(?:commitear|guardar))"
                     r"|qu[eé]\s+(?:archivos\s+)?(?:cambi[oó]|cambiaste|est[aá]\s+modificado))\b", re.I),
          lambda p: "git status --porcelain", _status_summary),
    Quick("git_log",
          re.compile(r"\b(?:[uú]ltimos?\s+commits?|git\s+log|historial\s+de\s+(?:git|commits))\b", re.I),
          lambda p: "git log --format=%s -n 3", _log_summary),
    Quick("git_branch",
          re.compile(r"\b(?:en\s+qu[eé]\s+rama|qu[eé]\s+rama|rama\s+actual)\b", re.I),
          lambda p: "git branch --show-current",
          lambda r: f"Estás en la rama {r.stdout_tail.strip()}." if r.exit_code == 0 and r.stdout_tail.strip()
          else "No pude leer la rama."),
    Quick("tests",
          re.compile(r"\b(?:(?:corr[eé]|correr|corre|ejecut[aá]|ejecuta|ejecutar|prob[aá]|probar)\s+(?:los\s+|mis\s+)?tests?"
                     r"|pasan\s+(?:los\s+|mis\s+)?tests?|(?:los\s+|mis\s+)?tests?\s+pasan)\b", re.I),
          lambda p: _profile_command(p, "test"), _run_summary("Pasan todos los tests.", "Fallan los tests"),
          missing="Este proyecto no tiene comando de tests en su perfil."),
    Quick("build",
          re.compile(r"\b(?:compil[aá]|compila|compilar|(?:corr[eé]|correr|corre|hac[eé]|hacer)\s+(?:el\s+)?build)\b", re.I),
          lambda p: _profile_command(p, "build"), _run_summary("El build salió bien.", "Falla el build"),
          missing="Este proyecto no tiene comando de build en su perfil."),
]


def match(text: str) -> Quick | None:
    """Solo frases cortas y directas: un pedido largo ('corré los tests y arreglá lo que falle') va a Dolores."""
    t = strip_leading(text)
    compound = re.search(r"\b(?:y|despu[eé]s|luego|entonces)\b", t, re.I) and len(t.split()) > 4
    if len(t.split()) > 8 or compound:
        return None
    return next((q for q in QUICK if q.pattern.search(t)), None)


async def execute(q: Quick, project: Project, text: str = "") -> str:
    if q.action:
        return await q.action(project, text)
    command = q.command(project)
    if not command:
        return q.missing
    return q.summarize(await run_check(command, project))
