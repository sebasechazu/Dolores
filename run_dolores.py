"""Supervisor: mantiene a Dolores viva y la relanza cuando se reinicia para aplicar una automejora.

    .venv\\Scripts\\python.exe run_dolores.py

- Código de salida 75 (selfmod.RESTART_CODE): reinicio pedido -> se relanza al instante.
- Cualquier otra caída: se relanza tras unos segundos, hasta 5 veces seguidas.
- Si una automejora deja el código sin poder compilar o importar y Dolores no arranca, el supervisor revierte el último
  cambio (git) y la vuelve a levantar con el código anterior.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHAINLIT = [str(Path(sys.executable).with_name("chainlit.exe" if sys.platform == "win32" else "chainlit")),
            "run", "app.py", "--headless", "--host", "127.0.0.1", "--port", "8000"]
RESTART_CODE = 75
MAX_CRASHES = 5
HEALTHY_AFTER_S = 30  # si vivió más que esto, el arranque se considera sano


def revert_last_selfmod() -> bool:
    sys.path.insert(0, str(ROOT))
    from dolores import selfmod
    try:
        undone = selfmod.undo_last()
        print(f"[supervisor] Arranque roto: revertí la última automejora ({undone}).", flush=True)
        return True
    except selfmod.SelfModError as e:
        print(f"[supervisor] No pude revertir: {e}", flush=True)
        return False


def arranque_roto_por_codigo() -> bool:
    """True si el código actual no compila o no se puede importar. Un arranque caído por la red, una clave o el puerto
    no es culpa de la última automejora: en ese caso no se la revierte."""
    comprobaciones = ([sys.executable, "-m", "compileall", "-q", "app.py", "dolores"],
                      [sys.executable, "-c", "import app"])
    for cmd in comprobaciones:
        try:
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=180,
                               env={**os.environ, "DOLORES_NO_WARMUP": "1"})
        except (OSError, subprocess.TimeoutExpired):
            continue  # no se pudo comprobar: ante la duda, no se revierte
        if r.returncode != 0:
            print("[supervisor] El código nuevo falla: " + (r.stderr or b"").decode(errors="replace").strip()[-300:], flush=True)
            return True
    return False


def main() -> int:
    crashes = 0
    just_restarted = False
    while True:
        started = time.monotonic()
        code = subprocess.call(CHAINLIT, cwd=ROOT)
        lived = time.monotonic() - started
        if code == RESTART_CODE:
            print("[supervisor] Reinicio pedido por Dolores.", flush=True)
            crashes, just_restarted = 0, True
            continue
        if code == 0:
            return 0  # cierre normal (Ctrl+C)
        if just_restarted and lived < HEALTHY_AFTER_S and arranque_roto_por_codigo() and revert_last_selfmod():
            just_restarted = False
            continue  # el código nuevo no arranca: volver al anterior
        crashes = crashes + 1 if lived < HEALTHY_AFTER_S else 1
        just_restarted = False
        if crashes >= MAX_CRASHES:
            print("[supervisor] Demasiadas caídas seguidas. Me detengo.", flush=True)
            return code
        print(f"[supervisor] Dolores cayó (código {code}). Relanzo en 3 s.", flush=True)
        time.sleep(3)


if __name__ == "__main__":
    sys.exit(main())
