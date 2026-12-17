"""Automejora: Dolores modificando su propio código, con red de seguridad.

Reglas que impone el código (no el modelo):
- Todo contrato sobre el repo de Dolores es risk=high: requiere el "sí" del humano.
- Antes de ejecutarlo se toma un snapshot con git; si la validación falla, se revierte solo.
- La validación siempre incluye el autotest (selftest.py), además de lo que pida el contrato.
- Si MiniMax toca archivos fuera del contrato, el cambio se revierte.
- El código nuevo se aplica al reiniciar (exit code RESTART_CODE; run_dolores.py la relanza).
"""
from __future__ import annotations

import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .project_manager import Project

DOLORES_ROOT = Path(__file__).resolve().parent.parent
PY = f'"{sys.executable}"'  # el Python de Dolores: "python" en el PATH puede ser otro intérprete
SELF_VALIDATE = [f"{PY} -m compileall -q app.py dolores selftest.py", f"{PY} selftest.py", f"{PY} -m pytest tests -q"]
RESTART_CODE = 75  # run_dolores.py relanza el servidor cuando sale con este código
MEMORY_REL = "memoria"  # lo que Dolores aprendió: versionado aparte y preservado en reversiones
# Archivos que sostienen la seguridad: tocarlos SIEMPRE exige el "sí" del humano.
# El resto de las automejoras corre solo, con snapshot + autotest + reversión automática + "deshacé".
SAFETY_CRITICAL = frozenset({
    "dolores/executor.py", "dolores/selfmod.py", "dolores/project_manager.py", "dolores/strategist.py",
    "dolores/quick.py", "selftest.py", "run_dolores.py", ".gitignore", ".chainlit/config.toml",
    "app.py", "dolores/pc.py", "dolores/filtro.py", "dolores/archivos.py", "dolores/google.py",
    "dolores/pagina.py", "dolores/launcher.py",
})


def _normalizar(ruta: str) -> str:
    """Ruta comparable: barras normales, sin "./" inicial ni "..", en minúsculas (Windows no distingue mayúsculas).
    lstrip("./") quitaba TODOS los puntos iniciales y volvía ".gitignore" en "gitignore": se saltaba la aprobación."""
    return posixpath.normpath(ruta.strip().replace("\\", "/")).lower()


_CRITICOS = frozenset(_normalizar(f) for f in SAFETY_CRITICAL)


def needs_approval(files_allowed: list[str]) -> bool:
    """True si la automejora toca un archivo crítico (o no declara qué toca)."""
    files = {_normalizar(f) for f in files_allowed}
    if not files or files & _CRITICOS:
        return True
    # una carpeta (o "." o un comodín) que contenga un archivo crítico también cuenta
    return any(f in (".", "") or "*" in f or any(c.startswith(f + "/") for c in _CRITICOS) for f in files)


COMMIT_PREFIX = "dolores:"
GITIGNORE = """.venv/
__pycache__/
*.pyc
.files/
.chainlit/translations/*
!.chainlit/translations/es.json
.env
.env.*
!.env.example
*.pem
*.key
"""


class SelfModError(Exception):
    pass


def _es_prueba(ruta: str) -> bool:
    ruta = ruta.replace("\\", "/")
    return ruta == "selftest.py" or (ruta.startswith("tests/") and ruta.endswith(".py"))


def falta_prueba(archivos: list[str]) -> bool:
    """True si el cambio toca código Python y ninguna prueba (tests/*.py o selftest.py): un arreglo sin prueba vuelve a
    romperse sin que nadie se entere. Cambios solo de prompt, interfaz o documentos no la necesitan."""
    cambiados = [a.replace("\\", "/") for a in archivos]
    codigo = [a for a in cambiados if a.endswith(".py") and not _es_prueba(a)]
    return bool(codigo) and not any(_es_prueba(a) for a in cambiados)


def prueba_falla_antes(sha: str, archivos: list[str]) -> bool | None:
    """Corre las pruebas NUEVAS (tests/*.py) contra el código de antes del cambio: True si fallan (prueban algo de verdad),
    False si pasan igual (quizá no cubren el arreglo), None si no se pudo o no hay pruebas en tests/. Informativo."""
    pruebas = [a.replace("\\", "/") for a in archivos if a.replace("\\", "/").startswith("tests/") and a.endswith(".py")]
    if not pruebas:
        return None
    destino = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            destino = Path(tmp) / "previo"
            _git("worktree", "add", "--detach", str(destino), sha)
            for rel in pruebas:
                (destino / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(DOLORES_ROOT / rel, destino / rel)
            r = subprocess.run([sys.executable, "-m", "pytest", *pruebas, "-q", "-x", "-p", "no:cacheprovider"], cwd=destino,
                               capture_output=True, timeout=240, env={**os.environ, "DOLORES_NO_WARMUP": "1"})
            return r.returncode != 0
    except (OSError, subprocess.SubprocessError, SelfModError):
        return None
    finally:
        if destino is not None:
            try:
                _git("worktree", "remove", "--force", str(destino))
            except SelfModError:
                pass


def ultimo_cambio(desde: float = 0.0) -> str:
    """Qué cambió la última automejora aceptada (o deshecha) desde `desde` (segundos desde 1970), en pocas palabras.
    "" si no hubo ninguna. Para decirlo al volver de un reinicio."""
    try:
        log = _git("log", "--format=%ct%x09%s", "-n", "20").splitlines()
    except SelfModError:
        return ""
    for linea in log:
        try:
            ts, asunto = linea.split("\t", 1)
        except ValueError:
            continue
        if not asunto.startswith(COMMIT_PREFIX) or float(ts) < desde:
            continue
        que = asunto[len(COMMIT_PREFIX):].strip()
        if que.startswith(("snapshot antes de", "memoria")):
            continue
        que = re.sub(r"^C-\d+\s+", "", que)
        return ("deshice " + que[len("revertido"):].strip()) if que.startswith("revertido") else que
    return ""


def is_self(project: Project) -> bool:
    return project.root.resolve() == DOLORES_ROOT


def _git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=DOLORES_ROOT, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise SelfModError(f"git {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def _commit(message: str, paths: tuple[str, ...] | None = None) -> str:
    """Commitea solo `paths`. Por defecto todo MENOS la memoria: el código y lo aprendido van por separado.

    Con la memoria en .gitignore no se le pide a git que la excluya: `git add -- . :(exclude)memoria` falla con
    "The following paths are ignored" cuando esa ruta ya está ignorada, y eso rompía el snapshot de toda automejora."""
    if paths is None:
        paths = (".",) if memoria_ignorada() else (".", f":(exclude){MEMORY_REL}")
    _git("add", "-A", "--", *paths)
    if _git("diff", "--cached", "--name-only"):
        _git("-c", "user.name=Dolores", "-c", "user.email=dolores@localhost", "commit", "-q", "-m", message)
    return _git("rev-parse", "HEAD")


def memoria_ignorada() -> bool:
    """True si .gitignore deja la memoria fuera de git: es personal y no debe llegar a GitHub.
    La barra final es necesaria: `memoria/` solo ignora directorios y en un clon limpio (CI) la carpeta no existe."""
    return subprocess.run(["git", "check-ignore", "-q", MEMORY_REL + "/"], cwd=DOLORES_ROOT).returncode == 0


def commit_memory() -> None:
    """Versiona lo que Dolores aprendió (commit propio, nunca mezclado con código), salvo que esté ignorada.

    Con la memoria en .gitignore no se commitea nada y esto no falla: `git add` sobre una ruta ignorada da error,
    y esto se llama al final de "deshacé el último cambio", que no puede romperse por eso."""
    if (DOLORES_ROOT / MEMORY_REL).exists():
        ensure_repo()
        if memoria_ignorada():
            return
        _commit(f"{COMMIT_PREFIX} memoria actualizada", paths=(MEMORY_REL,))


@contextmanager
def _memory_preserved():
    """Ninguna operación sobre el código puede hacerle olvidar algo a Dolores."""
    folder = DOLORES_ROOT / MEMORY_REL
    saved = {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()} if folder.exists() else {}
    try:
        yield
    finally:
        for rel, content in saved.items():
            target = folder / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        commit_memory()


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
    commit_memory()
    return _commit(f"{COMMIT_PREFIX} snapshot antes de {contract_id}")


def commit_all(message: str) -> str:
    """Commit pedido por el usuario sobre el repo de Dolores (memoria aparte, como siempre)."""
    ensure_repo()
    commit_memory()
    return _commit(f"{COMMIT_PREFIX} {message}"[:200])


def accept(contract_id: str, objective: str) -> str:
    return _commit(f"{COMMIT_PREFIX} {contract_id} {objective}"[:200])


def rollback(sha: str) -> None:
    """Vuelve exactamente al snapshot: descarta lo que hizo MiniMax, incluidos archivos nuevos."""
    with _memory_preserved():
        _git("reset", "-q", "--hard", sha)
        _git("clean", "-q", "-fd")  # respeta .gitignore: no toca .venv ni modelos


def undo_last() -> str:
    """Deshace la última automejora aceptada creando un commit inverso (historial intacto)."""
    ensure_repo()
    log = _git("log", "--format=%H%x09%s", "-n", "50").splitlines()
    for line in log:
        sha, subject = line.split("\t", 1)
        what = subject[len(COMMIT_PREFIX):].strip()
        if subject.startswith(COMMIT_PREFIX) and not what.startswith(("snapshot antes de", "revertido", "memoria")):
            with _memory_preserved():
                _git("revert", "--no-edit", "--no-commit", sha)
                _commit(f"{COMMIT_PREFIX} revertido {what}"[:200])
            return what
    raise SelfModError("No hay automejoras para deshacer.")
