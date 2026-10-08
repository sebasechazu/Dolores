"""Ejecutor: puente hacia MiniMax + validación local (build/test) con captura de stderr.

MiniMax corre dentro de Claude Code en modo headless (`claude -p`), apuntado a la API
Anthropic-compatible de MiniMax con la clave de suscripción del M Plan. La configuración
vive SOLO en el entorno de ese proceso y en un CLAUDE_CONFIG_DIR propio: no toca el
Claude Code del usuario. MiniMax puede leer y editar; no tiene terminal. Los comandos de
validación los corre el backend, que además normaliza el resultado para Dolores.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field

from . import selfmod, usage
from .project_manager import DOLORES_HOME, Project, read_agents_md

MINIMAX_BASE_URL = os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io/anthropic")
MINIMAX_MODEL = os.getenv("MINIMAX_MODEL", "MiniMax-M3.1-Flash-Preview[1m]")
EXECUTOR_CONFIG_DIR = DOLORES_HOME / "executor-claude"
# Herramientas del ejecutor: leer y editar dentro del proyecto. Sin Bash ni web.
MINIMAX_CMD = os.getenv("MINIMAX_CMD", (
    "claude -p --output-format json --permission-mode acceptEdits"
    " --allowedTools Read,Edit,Write,Glob,Grep --disallowedTools Bash,WebFetch,WebSearch"
    " --strict-mcp-config --no-session-persistence"
))
EXEC_TIMEOUT = int(os.getenv("MINIMAX_TIMEOUT", "900"))
VALIDATE_TIMEOUT = int(os.getenv("VALIDATE_TIMEOUT", "600"))
STDERR_TAIL = 60
SUMMARY_MAX = 160  # caracteres: MiniMax tiende a explayarse; Dolores solo necesita el hecho

FORBIDDEN = re.compile(r"\b(rm\s+-rf|git\s+(push|reset\s+--hard|clean)|del\s+/s|format\s+[a-z]:|Remove-Item.*-Recurse)\b", re.I)
# Comandos que Dolores puede correr SIN aprobación: solo consultan o prueban, nunca cambian código.
_CHECK_ALLOWED = re.compile(
    r"^(?:git\s+(?:status|log|diff|show|branch(?:\s+(?:-a|-r|-v|-vv|--all|--remotes|--list|--show-current|--merged|--no-merged))*\s*$|remote\s+-v|ls-files|blame|rev-parse|describe|shortlog|stash\s+list)\b"
    r"|(?:python3?|py|\"[^\"]*python(?:\.exe)?\")\s+(?:-m\s+(?:pytest|compileall|unittest|mypy|ruff\s+check)|selftest\.py)\b"
    r"|(?:pytest|mypy|ruff\s+check|eslint|tsc\s+--noEmit|cargo\s+(?:test|check|clippy)|go\s+(?:test|vet))\b"
    r"|(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:test|lint|build|typecheck|check)\b"
    r"|node\s+--test\b)",
    re.I,
)
_CHAINING = re.compile(r"&&|\|\||[;|<>`]|\$\(|\n")
# Opciones que convierten una consulta en escritura: git diff --output=x escribe un archivo; --fix reescribe código.
_ESCRIBE = re.compile(r"(?:^|\s)(?:--output(?:=|\s|$)|--fix(?:-dry-run|-type)?\b|--write\b)", re.I)
# En validate_commands (los escribe el modelo) se tolera "&&" pero no pipes, redirecciones, ";" ni sustituciones.
_PELIGRO_VALIDACION = re.compile(r"\|\||(?<!\|)\|(?!\|)|[;<>`]|\$\(|\n")


def check_command_problem(command: str) -> str | None:
    """None si el comando es de solo consulta/prueba; si no, el motivo del rechazo."""
    cmd = command.strip()
    if not cmd:
        return "comando vacío"
    if _CHAINING.search(cmd):
        return "no se permiten comandos encadenados, pipes ni redirecciones"
    if FORBIDDEN.search(cmd):
        return "comando destructivo"
    if _ESCRIBE.search(cmd):
        return "esa opción escribe archivos: no es una consulta"
    if not _CHECK_ALLOWED.match(cmd):
        return ("solo consultas y pruebas: git status/log/diff/show/branch, tests, lint, build o typecheck. "
                "Para cambiar algo, mandá un contrato")
    return None


async def run_check(command: str, project: Project, timeout: int = 300) -> CommandResult:
    """Corre un comando de consulta/prueba en la raíz del proyecto (sin aprobación humana)."""
    if problem := check_command_problem(command):
        return CommandResult(command, 126, "", problem, problem)
    if selfmod.is_self(project):  # en el repo de Dolores, "python" es su venv (no el del PATH)
        command = re.sub(r"^(?:python3?|py)\b", lambda _: selfmod.PY, command.strip(), count=1)
    return await _run(command, project, timeout)


ERROR_LINE = re.compile(r"(error|exception|failed|traceback|TS\d{4}|E\d{3,4})", re.I)


@dataclass
class CommandResult:
    command: str
    exit_code: int
    stdout_tail: str
    stderr_tail: str
    signature: str  # primera línea relevante: lo que se habla y se registra


@dataclass
class ExecutionReport:
    contract_id: str
    status: str  # "ok" | "failed" | "rejected"
    executor_summary: str = ""
    files_changed: list[str] = field(default_factory=list)
    results: list[CommandResult] = field(default_factory=list)
    restart_required: bool = False  # automejora aceptada: el código nuevo corre tras reiniciar

    @property
    def first_failure(self) -> CommandResult | None:
        return next((r for r in self.results if r.exit_code != 0), None)

    def for_strategist(self) -> str:
        """Lo único que Dolores ve del ciclo: compacto y sin ruido."""
        data = asdict(self)
        data["executor_summary"] = data["executor_summary"][:SUMMARY_MAX]
        for r in data["results"]:
            r["stderr_tail"] = _tail(r["stderr_tail"], 30)
            r["stdout_tail"] = _tail(r["stdout_tail"], 15)
            if r["exit_code"] == 0:
                r["stdout_tail"] = r["stderr_tail"] = ""
        return json.dumps(data, ensure_ascii=False)


def _tail(text: str, n: int = STDERR_TAIL) -> str:
    return "\n".join(text.splitlines()[-n:])


def _signature(stderr: str, stdout: str) -> str:
    for line in (stderr + "\n" + stdout).splitlines():
        if ERROR_LINE.search(line):
            return line.strip()[:200]
    return (stderr or stdout).strip().splitlines()[-1][:200] if (stderr or stdout).strip() else "sin salida"


def executor_env() -> dict[str, str]:
    """Entorno aislado para MiniMax: sin credenciales de Anthropic ni config de la sesión padre."""
    key = os.getenv("MINIMAX_API_KEY", "")
    if not key.startswith("sk-cp-"):
        raise RuntimeError("MINIMAX_API_KEY debe ser la clave de suscripción del M Plan (sk-cp-…)")
    EXECUTOR_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("ANTHROPIC_", "CLAUDE"))}
    env.update({
        "ANTHROPIC_BASE_URL": MINIMAX_BASE_URL,
        "ANTHROPIC_AUTH_TOKEN": key,
        "ANTHROPIC_MODEL": MINIMAX_MODEL,
        "ANTHROPIC_DEFAULT_OPUS_MODEL": MINIMAX_MODEL,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": MINIMAX_MODEL,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": MINIMAX_MODEL,
        "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "524288",
        "CLAUDE_CONFIG_DIR": str(EXECUTOR_CONFIG_DIR),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    })
    return env


def parse_executor_output(stdout: str) -> tuple[str, dict]:
    """`claude -p --output-format json` -> (texto final, JSON de cierre que pedimos en el prompt)."""
    text = stdout.strip()
    try:
        envelope = json.loads(text)
        u = envelope.get("usage") or {}  # el consumo de MiniMax en esta corrida; puede faltar
        if isinstance(u, dict):
            usage.add("minimax", u.get("input_tokens", 0) + u.get("output_tokens", 0))
        text = str(envelope.get("result", ""))
        if envelope.get("is_error"):
            return text, {"blocked": True, "reason": text[:200] or "error del ejecutor"}
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip().strip("`")
        if line.startswith("{") and '"summary"' in line:
            try:
                return text, json.loads(line)
            except json.JSONDecodeError:
                break
    return text, {}


async def _matar_arbol(proc: asyncio.subprocess.Process) -> None:
    """Mata el proceso y sus hijos: en Windows proc.kill() solo mata el shell y deja vivo a claude.exe."""
    if os.name == "nt" and proc.pid:
        try:
            await asyncio.to_thread(subprocess.run, ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                    capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass
    try:
        await asyncio.wait_for(proc.wait(), 10)
    except asyncio.TimeoutError:
        pass


async def _run(command: str, project: Project, timeout: int, stdin: str | None = None,
               env: dict[str, str] | None = None, tail: bool = True) -> CommandResult:
    proc = await asyncio.create_subprocess_shell(
        command,
        cwd=project.root,
        stdin=asyncio.subprocess.PIPE if stdin else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**(env or os.environ), "CI": "1", "DOLORES_PROJECT_ROOT": str(project.root)},
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin.encode() if stdin else None), timeout)
    except asyncio.TimeoutError:
        await _matar_arbol(proc)
        return CommandResult(command, 124, "", f"timeout tras {timeout}s", f"timeout tras {timeout}s")
    so, se = out.decode(errors="replace"), err.decode(errors="replace")
    if not tail:  # salida JSON del ejecutor: se necesita completa para parsearla
        return CommandResult(command, proc.returncode or 0, so, _tail(se), _signature(se, so) if proc.returncode else "")
    return CommandResult(command, proc.returncode or 0, _tail(so), _tail(se), _signature(se, so) if proc.returncode else "")


def build_executor_prompt(contract: dict, project: Project) -> str:
    """Prompt para MiniMax: agents.md completo + contrato en JSON. Formato fijo, sin prosa."""
    return (
        "Sos el EJECUTOR. No decidís arquitectura: implementás el contrato exactamente.\n"
        f"Raíz del proyecto (no salgas de acá): {project.root}\n\n"
        "=== agents.md ===\n" + read_agents_md(project) + "\n\n"
        "=== CONTRATO ===\n" + json.dumps(contract, indent=2, ensure_ascii=False) + "\n\n"
        "No tenés terminal y no la necesitás: NO corras validate_commands ni tests; el backend los "
        "ejecuta después de tu entrega y te devuelve el resultado si fallan.\n"
        "blocked=true SOLO si no podés implementar el contrato (archivo inexistente, contrato contradictorio, "
        "necesitás tocar un archivo fuera de files_allowed).\n"
        "No expliques lo que hacés ni resumas el código: nadie lo lee.\n"
        "El campo summary y el campo reason van SIEMPRE en español rioplatense, sin importar el idioma "
        "del contrato ni el del código.\n"
        "Al terminar, imprimí en la última línea SOLO este JSON (summary: máximo 15 palabras, "
        "el hecho, sin adjetivos; reason: máximo 15 palabras):\n"
        '{"summary": "...", "files_changed": ["ruta/relativa", ...], "blocked": false, "reason": ""}'
    )


async def _git_changed(project: Project) -> list[str] | None:
    """Archivos que cambiaron según git (la verdad, no el relato de MiniMax); None si git no pudo decirlo.

    -z y --untracked-files=all: sin eso una carpeta nueva sale como "tests/", las rutas con acentos salen entre
    comillas, y _run recortaba a las últimas 60 líneas (un cambio grande escondía archivos de la auditoría)."""
    r = await _run("git status --porcelain -z --untracked-files=all", project, 30, tail=False)
    if r.exit_code != 0:
        return None
    entradas, cambios, i = r.stdout_tail.split("\0"), [], 0
    while i < len(entradas):
        e = entradas[i]
        i += 1
        if len(e) < 4:
            continue
        cambios.append(e[3:])
        if e[0] in "RC" or e[1] in "RC":  # renombrado/copiado: la ruta de origen va en la entrada siguiente
            if i < len(entradas) and entradas[i]:
                cambios.append(entradas[i])
            i += 1
    return cambios


async def execute_contract(contract: dict, project: Project) -> ExecutionReport:
    if not selfmod.is_self(project):
        return await _execute(contract, project)

    # Automejora: snapshot -> MiniMax -> autotest obligatorio -> aceptar o revertir
    cid = contract["contract_id"]
    contract = {**contract, "validate_commands": [
        *contract.get("validate_commands", []),
        *[c for c in selfmod.SELF_VALIDATE if c not in contract.get("validate_commands", [])],
    ]}
    try:
        snap = await asyncio.to_thread(selfmod.snapshot, cid)
    except selfmod.SelfModError as e:
        return ExecutionReport(cid, "rejected", f"Sin snapshot no hay automejora: {e}")
    report = await _execute(contract, project, strict=True)
    if report.status == "ok" and selfmod.falta_prueba(report.files_changed):
        # Todo arreglo de código lleva su prueba: sin ella el mismo error vuelve y nadie lo nota
        report.status = "failed"
        report.executor_summary += (" | FALTA UNA PRUEBA: el cambio toca código y no agrega ni modifica ninguna prueba. "
                                    "Reemití el contrato con tests/test_<tema>.py en files_allowed y un paso que la escriba")
    if report.status == "ok":
        antes = await asyncio.to_thread(selfmod.prueba_falla_antes, snap, report.files_changed)
        if antes is False:
            report.executor_summary += " | AVISO: la prueba nueva también pasa sin el arreglo; puede que no lo cubra"
        elif antes:
            report.executor_summary += " | la prueba nueva falla sin el arreglo: lo cubre"
        await asyncio.to_thread(selfmod.accept, cid, contract["objective"])
        report.restart_required = True
        report.executor_summary += " | Aplicado al reiniciar."
    else:
        await asyncio.to_thread(selfmod.rollback, snap)
        report.executor_summary += " | REVERTIDO: el código quedó como antes."
    return report


async def _execute(contract: dict, project: Project, strict: bool = False) -> ExecutionReport:
    cid = contract["contract_id"]
    for cmd in contract.get("validate_commands", []):
        if FORBIDDEN.search(cmd) or _PELIGRO_VALIDACION.search(cmd):
            return ExecutionReport(cid, "rejected", f"Comando prohibido en validación: {cmd}")
    for rel in contract.get("files_allowed", []):
        project.resolve_inside(rel)  # lanza ProjectError si escapa de la raíz

    # 1) MiniMax implementa
    try:
        env = executor_env()
    except RuntimeError as e:
        return ExecutionReport(cid, "rejected", str(e))
    run = await _run(MINIMAX_CMD, project, EXEC_TIMEOUT, stdin=build_executor_prompt(contract, project),
                     env=env, tail=False)
    text, closing = parse_executor_output(run.stdout_tail)
    run.stdout_tail = _tail(text, 15)  # lo que se guarda del relato de MiniMax: poco
    summary = closing.get("summary") or text.strip()[-SUMMARY_MAX:]
    claimed = closing.get("files_changed", [])
    if closing.get("blocked"):
        return ExecutionReport(cid, "failed", f"MiniMax bloqueado: {closing.get('reason')}", claimed, [run])
    if run.exit_code != 0:
        return ExecutionReport(cid, "failed", "El ejecutor terminó con error", claimed, [run])

    # 2) Auditoría: lo que MiniMax tocó vs. lo que el contrato permitía (git es la verdad, no su relato)
    # agents.md lo escribe el backend: no es trabajo de MiniMax y no debe parecer una violación
    visto = await _git_changed(project)
    if visto is None and strict:  # sin git no hay auditoría, y en el repo de Dolores no se confía en el relato del modelo
        return ExecutionReport(cid, "failed", "No pude auditar los cambios con git", claimed, [run])
    changed = [f for f in (visto if visto is not None else claimed)
               if f != "agents.md" and not f.replace("\\", "/").startswith("memoria/")]  # memoria: la escribe Dolores
    allowed = set(contract.get("files_allowed", []))
    outside = [f for f in changed if allowed and f.replace("\\", "/") not in allowed]
    if outside and strict:  # en el repo de Dolores no se tolera: el cambio se revierte
        return ExecutionReport(cid, "failed", f"MiniMax tocó archivos fuera del contrato: {outside}", changed, [run])
    if outside:
        summary += f" | ADVERTENCIA: tocó archivos fuera del contrato: {outside}"

    # 3) Validación del backend
    results = []
    for cmd in contract.get("validate_commands", []):
        r = await _run(cmd, project, VALIDATE_TIMEOUT)
        results.append(r)
        if r.exit_code != 0:
            break  # el primer fallo es el que importa; no gastar tiempo
    status = "ok" if all(r.exit_code == 0 for r in results) else "failed"
    return ExecutionReport(cid, status, summary, changed, results)
