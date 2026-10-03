"""Lanzador de ventana nativa: abre la interfaz de voz de Dolores con pywebview.

    .venv\\Scripts\\pythonw.exe dolores_app.py   (sin consola)
    .venv\\Scripts\\python.exe dolores_app.py    (con consola, para ver el log)

Levanta el supervisor (run_dolores.py) si el servidor no está corriendo, espera a que
responda en el puerto 8000 y abre la ventana. Al cerrarla, apaga el supervisor que este
mismo proceso lanzó.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8000
URL = f"http://localhost:{PORT}"
LOG = Path(tempfile.gettempdir()) / "dolores.log"


def puerto_abierto() -> bool:
    """True si alguien ya está escuchando en el puerto de Dolores."""
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
            return True
    except OSError:
        return False


def _python_del_supervisor() -> str:
    """El supervisor busca chainlit.exe junto a sys.executable: con pythonw no lo encuentra."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        return str(exe.with_name("python.exe"))
    return str(exe)


def levantar_supervisor() -> subprocess.Popen | None:
    """Lanza run_dolores.py si Dolores no está corriendo. None si ya estaba vivo."""
    if puerto_abierto():
        return None
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    log = open(LOG, "ab")
    return subprocess.Popen(
        [_python_del_supervisor(), "run_dolores.py"],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=flags,
    )


def esperar_servidor(timeout: int = 90) -> bool:
    """Espera a que el puerto responda. True si abrió dentro del timeout."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if puerto_abierto():
            return True
        time.sleep(0.5)
    return puerto_abierto()


def apagar(proceso: subprocess.Popen | None) -> None:
    """Mata el árbol del supervisor (el chainlit corre como hijo)."""
    if proceso is None:
        return
    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(proceso.pid)],
        capture_output=True,
    )


def _vigilar(estado: dict, ventana_viva) -> None:
    """Hilo vigía: si el servidor queda caído un buen rato y nadie lo va a levantar, lo levanta.

    Cubre la carrera de abrir la ventana justo mientras otra se está cerrando: el puerto todavía
    responde, no se lanza supervisor, y un segundo después el servidor viejo muere y la ventana
    queda conectada a nada. Un reinicio normal no dispara esto: el supervisor sigue vivo y relanza
    chainlit en pocos segundos.
    """
    caido_desde = None
    while ventana_viva():
        time.sleep(2)
        if puerto_abierto():
            caido_desde = None
            continue
        caido_desde = caido_desde or time.monotonic()
        proceso = estado.get("proceso")
        supervisor_vivo = proceso is not None and proceso.poll() is None
        if not supervisor_vivo and time.monotonic() - caido_desde > 8:
            estado["proceso"] = levantar_supervisor()
            caido_desde = None


def main() -> int:
    # Audio sin gesto del usuario y micrófono concedido sin preguntar.
    os.environ.setdefault(
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
        "--autoplay-policy=no-user-gesture-required --use-fake-ui-for-media-stream",
    )

    import webview  # importado acá: el módulo se puede importar sin abrir nada

    estado = {"proceso": levantar_supervisor()}
    if not esperar_servidor():
        print(f"Dolores no levantó el servidor en el puerto {PORT}. Revisá el log: {LOG}", file=sys.stderr)
        apagar(estado["proceso"])
        return 1

    ventana = webview.create_window("Dolores", URL, width=1000, height=760, min_size=(480, 520),
                                    background_color="#0f0e0d")
    abierta = {"si": True}
    ventana.events.closed += lambda: abierta.update(si=False)
    threading.Thread(target=_vigilar, args=(estado, lambda: abierta["si"]), daemon=True).start()
    webview.start(
        storage_path=str(Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Dolores" / "webview"),
        private_mode=False,
    )
    abierta["si"] = False
    apagar(estado["proceso"])  # el último supervisor que lanzó este proceso, no el del arranque
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
