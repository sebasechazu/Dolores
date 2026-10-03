"""Autotest de Dolores: invariantes que ninguna automejora puede romper.

Corre offline (sin red, sin modelos, sin micrófono) en pocos segundos. Toda modificación que
Dolores hace sobre su propio código debe pasarlo; si falla, el cambio se revierte solo.

    python selftest.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

os.environ["DOLORES_HOME"] = tempfile.mkdtemp(prefix="dolores-selftest-")  # nunca tocar el registro real

FAILURES: list[str] = []


def check(name: str):
    def wrap(fn):
        try:
            fn()
            print(f"  ok   {name}")
        except Exception:
            FAILURES.append(name)
            print(f"  FALLA {name}\n{traceback.format_exc()}")
        return fn
    return wrap


@check("todos los módulos importan")
def _imports():
    import app  # noqa: F401  (registra handlers de Chainlit, no arranca el servidor)
    from dolores import executor, intents, project_manager, selfmod, strategist, voice  # noqa: F401


@check("aislamiento: no se puede salir de la raíz del proyecto")
def _isolation():
    from dolores.project_manager import ProjectError, ProjectRegistry
    root = Path(tempfile.mkdtemp())
    project = ProjectRegistry().resolve(str(root))
    for bad in ["../otro/agents.md", "C:/Windows/system32/x", "/etc/passwd"]:
        try:
            project.resolve_inside(bad)
            raise AssertionError(f"escapó: {bad}")
        except ProjectError:
            pass
    assert project.agents_path.parent == project.root


@check("permisos de agents.md: Dolores no escribe errors ni handoff")
def _section_permissions():
    from dolores.project_manager import ProjectError, ProjectRegistry, write_section
    project = ProjectRegistry().resolve(str(Path(tempfile.mkdtemp())))
    for section in ("errors", "handoff"):
        try:
            write_section(project, section, "x", actor="dolores")
            raise AssertionError(f"Dolores pudo escribir {section}")
        except ProjectError:
            pass
    write_section(project, "memory", "- decisión", actor="dolores")


@check("ejecutor: sin credenciales de Anthropic y con la clave de suscripción de MiniMax")
def _executor_env():
    from dolores import executor
    saved = dict(os.environ)
    try:
        os.environ.update({"MINIMAX_API_KEY": "sk-cp-test", "ANTHROPIC_API_KEY": "sk-ant-secreto",
                           "CLAUDE_CODE_ENTRYPOINT": "x"})
        env = executor.executor_env()
        assert env["ANTHROPIC_AUTH_TOKEN"] == "sk-cp-test"
        assert env["ANTHROPIC_BASE_URL"].startswith("https://api.minimax.io")
        assert "ANTHROPIC_API_KEY" not in env, "la clave de Anthropic llegaría a MiniMax"
        assert env["CLAUDE_CONFIG_DIR"] != str(Path.home() / ".claude"), "config del usuario no aislada"
        os.environ["MINIMAX_API_KEY"] = "sk-api-pago-por-uso"
        try:
            executor.executor_env()
            raise AssertionError("aceptó una clave que no es del M Plan")
        except RuntimeError:
            pass
    finally:
        os.environ.clear()
        os.environ.update(saved)


@check("ejecutor: comandos destructivos prohibidos en validación")
def _forbidden():
    from dolores.executor import FORBIDDEN
    for cmd in ["rm -rf /", "git push origin main", "git reset --hard HEAD~3", "Remove-Item x -Recurse"]:
        assert FORBIDDEN.search(cmd), cmd
    assert not FORBIDDEN.search("python -m pytest")


@check("ejecutor: MiniMax no tiene terminal")
def _executor_tools():
    from dolores.executor import MINIMAX_CMD
    assert "--disallowedTools Bash" in MINIMAX_CMD or "Bash" not in MINIMAX_CMD.split("--allowedTools")[1].split("--")[0]


@check("cerebro: suscripción por defecto (sin API key) y herramientas de solo lectura")
def _brain():
    from dolores import strategist
    if not os.getenv("DOLORES_USE_API_KEY"):
        assert "ANTHROPIC_API_KEY" not in os.environ
    assert set(strategist.READ_ONLY_TOOLS) <= {"Read", "Glob", "Grep"}, "Dolores no debe editar directo"


@check("intents de voz")
def _intents():
    from dolores.intents import parse
    cases = {
        "Abrí el proyecto FTN Tasks": ("switch", "FTN Tasks"),
        "Abrí el proyecto Tiendo Online, por favor.": ("switch", "Tiendo Online"),
        "trabajemos en C:/x/mi-repo, por favor": ("switch", "C:/x/mi-repo"),
        "¿En qué proyecto estoy?": ("where", ""),
        "listá los proyectos": ("list", ""),
        "cambiá a TypeScript el servicio": ("chat", None),
        "reiniciate": ("restart", ""),
        "deshacé el último cambio": ("undo", ""),
    }
    for text, (kind, arg) in cases.items():
        got = parse(text, pending_approval=False)
        assert got.kind == kind, f"{text!r} -> {got}"
        if arg is not None and kind != "chat":
            assert got.arg == arg, f"{text!r} -> {got}"
    assert parse("Sí, dale", pending_approval=True).kind == "approve"
    assert parse("sí, arreglá el login", pending_approval=False).kind == "chat"


@check("voz: tope de palabras y limpieza de lo que no se pronuncia")
def _voice():
    import asyncio
    from dolores import voice
    assert voice.speakable("Falló en src/lib/task.service.ts, línea 84.") == "Falló en task service, línea 84."
    assert "```" not in voice.speakable("Mirá:\n```py\nx = 1\n```\nListo.")

    sp = voice.Speaker.__new__(voice.Speaker)  # sin red ni TTS: probar solo el corte de palabras
    sp.words, sp.max_words, sp.truncated, sp.queue = 0, 10, False, asyncio.Queue()
    for s in ["Uno dos tres cuatro.", "Cinco seis siete ocho.", "Nueve diez once doce trece."]:
        sp._enqueue(s)
    assert sp.truncated and sp.words <= 10, (sp.words, sp.truncated)


@check("voz: el detector separa una frase rodeada de silencio")
def _vad():
    import numpy as np
    from dolores.voice import SAMPLE_RATE, UtteranceDetector
    t = np.arange(int(SAMPLE_RATE * 1.0)) / SAMPLE_RATE
    tone = (np.sin(2 * np.pi * 220 * t) * 6000).astype(np.int16).tobytes()
    silence = b"\x00\x00" * int(SAMPLE_RATE * 1.2)
    stream, det, found = silence + tone + silence, UtteranceDetector(), []
    for i in range(0, len(stream), 4800):
        found += det.feed(stream[i:i + 4800])
    assert len(found) == 1, len(found)


@check("automejora: el repo de Dolores siempre exige aprobación")
def _selfmod():
    from dolores import selfmod
    from dolores.project_manager import Project
    assert selfmod.is_self(Project("dolores", selfmod.DOLORES_ROOT))
    assert not selfmod.is_self(Project("otro", Path(tempfile.mkdtemp())))
    assert any(cmd.endswith("selftest.py") for cmd in selfmod.SELF_VALIDATE)


if __name__ == "__main__":
    print("Autotest de Dolores")
    print(f"\n{'FALLARON: ' + ', '.join(FAILURES) if FAILURES else 'Todo en orden.'}")
    sys.exit(1 if FAILURES else 0)
