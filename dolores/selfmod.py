"""Automejora: Dolores modificando su propio código, con red de seguridad.

Reglas que impone el código (no el modelo):
- Todo contrato sobre el repo de Dolores es risk=high: requiere el "sí" del humano.
- Antes de ejecutarlo se toma un snapshot con git; si la validación falla, se revierte solo.
- La validación siempre incluye el autotest (selftest.py), además de lo que pida el contrato.
- Si MiniMax toca archivos fuera del contrato, el cambio se revierte.
- El código nuevo se aplica al reiniciar (exit code RESTART_CODE; run_dolores.py la relanza).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from .project_manager import Project

DOLORES_ROOT = Path(__file__).resolve().parent.parent
_PY = f'"{sys.executable}"'  # el Python de Dolores: "python" en el PATH puede ser otro intérprete
SELF_VALIDATE = [f"{_PY} -m compileall -q app.py dolores selftest.py", f"{_PY} selftest.py"]
RESTART_CODE = 75  # run_dolores.py relanza el servidor cuando sale con este código
COMMIT_PREFIX = "dolores:"
GITIGNORE = """.venv/
__pycache__/
*.pyc
.files/
.chainlit/translations/*
!.chainlit/translations/es.json
"""


class SelfModError(Exception):
    pass


def is_self(project: Project) -> bool:
    return project.root.resolve() == DOLORES_ROOT


def _git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=DOLORES_ROOT, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise SelfModError(f"git {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def _commit(message: str) -> str:
    _git("add", "-A")
    if _git("status", "--porcelain"):
        _git("-c", "user.name=Dolores", "-c", "user.email=dolores@localhost", "commit", "-q", "-m", message)
    return _git("rev-parse", "HEAD")


def ensure_repo() -> None:
    """El repo de Dolores necesita git para poder revertir. Se crea la primera vez."""
    if not (DOLORES_ROOT / ".git").exists():
        _git("init", "-q")
    gitignore = DOLORES_ROOT / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(GITIGNORE, encoding="utf-8")


def snapshot(contract_id: str) -> str:
    """Guarda el estado actual (incluidos cambios manuales sin guardar) y devuelve su commit."""
    ensure_repo()
    return _commit(f"{COMMIT_PREFIX} snapshot antes de {contract_id}")


def accept(contract_id: str, objective: str) -> str:
    return _commit(f"{COMMIT_PREFIX} {contract_id} {objective}"[:200])


def rollback(sha: str) -> None:
    """Vuelve exactamente al snapshot: descarta lo que hizo MiniMax, incluidos archivos nuevos."""
    _git("reset", "-q", "--hard", sha)
    _git("clean", "-q", "-fd")  # respeta .gitignore: no toca .venv ni modelos


def undo_last() -> str:
    """Deshace la última automejora aceptada creando un commit inverso (historial intacto)."""
    ensure_repo()
    log = _git("log", "--format=%H%x09%s", "-n", "30").splitlines()
    for line in log:
        sha, subject = line.split("\t", 1)
        if subject.startswith(COMMIT_PREFIX) and "snapshot antes de" not in subject and "revertido" not in subject:
            _git("revert", "--no-edit", "--no-commit", sha)
            _commit(f"{COMMIT_PREFIX} revertido {subject[len(COMMIT_PREFIX):].strip()}"[:200])
            return subject[len(COMMIT_PREFIX):].strip()
    raise SelfModError("No hay automejoras para deshacer.")
