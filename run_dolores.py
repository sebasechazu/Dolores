"""Supervisor: mantiene a Dolores viva y la relanza cuando se reinicia para aplicar una automejora.

    .venv\\Scripts\\python.exe run_dolores.py

- Código de salida 75 (selfmod.RESTART_CODE): reinicio pedido -> se relanza al instante.
- Cualquier otra caída: se relanza tras unos segundos, hasta 5 veces seguidas.
- Si una automejora deja a Dolores sin poder arrancar, el supervisor revierte el último
  cambio (git) y la vuelve a levantar con el código anterior.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHAINLIT = [str(Path(sys.executable).with_name("chainlit.exe" if sys.platform == "win32" else "chainlit")),
            "run", "app.py", "--headless", "--port", "8000"]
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
        if just_restarted and lived < HEALTHY_AFTER_S and revert_last_selfmod():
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
