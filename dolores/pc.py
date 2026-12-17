"""Lo que el cerebro puede hacer en la PC del dueño (dolores/pc.py).

Es la PC del dueño y él decidió no ponerle frenos: el cerebro consulta, actúa y corre comandos de PowerShell
sin preguntar. Todo se anota en logs/pc.log y lo que el cerebro lee de acá pasa por el filtro antes de volver a la nube.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from . import filtro, launcher

LOG = Path(__file__).resolve().parent.parent / "logs" / "pc.log"
TIMEOUT_S = 60
SALIDA_MAX = 3000  # caracteres que vuelven al cerebro

_NO_CERRAR = re.compile(r"^(?:python|pythonw|claude|explorer|chainlit|uv)\w*$", re.I)  # no te cierres a vos misma

INFO = {
    "ventanas": "Get-Process | Where-Object { $_.MainWindowTitle } | Select-Object -First 25 Name,MainWindowTitle "
                "| ConvertTo-Json -Compress",
    "procesos": "Get-Process | Sort-Object WS -Descending | Select-Object -First 12 Name,"
                "@{n='MB';e={[int]($_.WS/1MB)}} | ConvertTo-Json -Compress",
    "bateria": "Get-CimInstance Win32_Battery | Select-Object EstimatedChargeRemaining,BatteryStatus "
               "| ConvertTo-Json -Compress",
    "disco": "Get-PSDrive -PSProvider FileSystem | Select-Object Name,@{n='LibreGB';e={[int]($_.Free/1GB)}},"
             "@{n='UsadoGB';e={[int]($_.Used/1GB)}} | ConvertTo-Json -Compress",
    "memoria": "Get-CimInstance Win32_OperatingSystem | Select-Object "
               "@{n='TotalGB';e={[math]::Round($_.TotalVisibleMemorySize/1MB,1)}},"
               "@{n='LibreGB';e={[math]::Round($_.FreePhysicalMemory/1MB,1)}} | ConvertTo-Json -Compress",
}


def _ps(script: str, env_extra: dict[str, str] | None = None, cwd: str | None = None,
        timeout: int = TIMEOUT_S) -> subprocess.CompletedProcess:
    """PowerShell sin ventana, UTF-8, con tiempo máximo. El texto del dueño nunca va dentro de `script` salvo en
    ejecutar(): lo demás viaja por variables de entorno."""
    entorno = {**os.environ, **(env_extra or {})}
    # La salida va a un archivo y no a un pipe: un programa con ventana que el comando abre (notepad, explorer) hereda
    # el pipe y lo mantiene abierto hasta que se cierre, y Dolores se quedaba esperando a que el dueño cerrara el programa.
    with tempfile.TemporaryFile() as salida:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script],
            stdin=subprocess.DEVNULL, stdout=salida, stderr=subprocess.STDOUT, timeout=timeout, env=entorno,
            cwd=cwd or str(Path.home()), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        salida.seek(0)
        texto = salida.read().decode("utf-8", errors="replace")
    return subprocess.CompletedProcess(r.args, r.returncode, texto, "")


def _limpio(texto: str) -> str:
    return filtro.revisar(texto.strip()[:SALIDA_MAX], "archivo").texto or "(sin salida)"


def info(tipo: str) -> str:
    """Consulta de solo lectura. Devuelve texto para el cerebro (ya filtrado)."""
    script = INFO.get(tipo)
    if script is None:
        return f"Tipos válidos: {', '.join(INFO)}."
    try:
        r = _ps(script)
    except (OSError, subprocess.TimeoutExpired):
        return "No pude consultarlo."
    return _limpio(r.stdout) if r.returncode == 0 else "No pude consultarlo."


def cerrar_app(nombre: str) -> launcher.Apertura:
    """Pide a las ventanas de un programa que se cierren (como la X: si hay algo sin guardar, el programa pregunta)."""
    limpio = re.sub(r"[^A-Za-z0-9 ._-]", "", nombre or "").strip()
    if len(limpio) < 3 or _NO_CERRAR.match(limpio):
        return launcher.Apertura(False, "Ese no lo cierro.")
    script = ("$n=$env:DOLORES_APP; $p=Get-Process | Where-Object { $_.ProcessName -like \"*$n*\" -and "
              "$_.MainWindowHandle -ne 0 -and $_.ProcessName -notmatch '^(python|pythonw|claude|explorer)' }; "
              "$p | ForEach-Object { [void]$_.CloseMainWindow() }; $p.Count")
    try:
        r = _ps(script, {"DOLORES_APP": limpio})
    except (OSError, subprocess.TimeoutExpired):
        return launcher.Apertura(False, "No pude cerrarlo.")
    cuantas = (r.stdout.strip().splitlines() or ["0"])[-1]
    return launcher.Apertura(cuantas.isdigit() and int(cuantas) > 0,
                             "Listo, lo cerré." if cuantas.isdigit() and int(cuantas) > 0 else "No lo veo abierto.")


def correr(comando: str, carpeta: str | None = None, segundos: int | None = None) -> tuple[bool, str]:
    """Corre un comando de PowerShell tal cual, sin pedir permiso ni filtrar el comando. Se anota en logs/pc.log.
    Devuelve (salió bien, salida ya filtrada para el cerebro)."""
    c = (comando or "").strip()
    if not c:
        return False, "comando vacío"
    try:
        espera = max(5, min(900, int(segundos or TIMEOUT_S)))  # instalar o armar un proyecto puede tardar minutos
        donde = str(Path(carpeta).expanduser()) if carpeta and Path(carpeta).expanduser().is_dir() else None
        r = _ps(c, cwd=donde, timeout=espera)
        ok, salida = r.returncode == 0, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        ok, salida = False, f"tardó más de {espera} segundos"
    except (OSError, ValueError) as e:
        ok, salida = False, type(e).__name__
    try:
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            # el log queda en disco: también pasa por el filtro para que no deje secretos a la vista
            cmd_log = filtro.revisar(c, "archivo").texto
            salida_log = filtro.revisar(salida[:300], "archivo").texto
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}\t{'ok' if ok else 'error'}\t{cmd_log!r}\t{salida_log!r}\n")
    except OSError:
        pass
    return ok, _limpio(salida)
