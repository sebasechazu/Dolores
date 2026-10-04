"""Lo que el cerebro puede hacer en la PC del dueño (dolores/pc.py).

Tres niveles, de menor a mayor poder:
  1. Consultas de solo lectura (ventanas, procesos, batería, disco, memoria): sin preguntar.
  2. Acciones tipadas y reversibles (abrir, cerrar una ventana, volumen, música, captura): sin preguntar.
  3. Un comando libre de PowerShell: NUNCA lo ejecuta el cerebro. Queda pendiente, la app lo muestra y lo dice, y solo
     corre cuando el dueño responde "sí" (app.py). Igual se rechaza lo destructivo de executor.FORBIDDEN.
Todo lo que el cerebro lee de acá pasa por el filtro antes de volver a la nube.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

from . import filtro, launcher
from .executor import FORBIDDEN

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


def _ps(script: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """PowerShell sin ventana, UTF-8, con tiempo máximo. El texto del dueño nunca va dentro de `script` salvo en
    ejecutar(): lo demás viaja por variables de entorno."""
    entorno = {**os.environ, **(env_extra or {})}
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S, env=entorno,
        cwd=str(Path.home()), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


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


def problema(comando: str) -> str | None:
    """None si el comando puede quedar pendiente de confirmación; si no, el motivo."""
    c = (comando or "").strip()
    if not c:
        return "comando vacío"
    if len(c) > 2000:
        return "comando demasiado largo"
    if FORBIDDEN.search(c):
        return "comando destructivo: eso no lo hago ni con confirmación"
    return None


def ejecutar(comando: str) -> launcher.Apertura:
    """Corre un comando de PowerShell que el dueño YA confirmó. Se anota en logs/pc.log."""
    if (p := problema(comando)):
        return launcher.Apertura(False, p)
    try:
        r = _ps(comando)
        ok, salida = r.returncode == 0, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        ok, salida = False, f"tardó más de {TIMEOUT_S} segundos"
    except OSError as e:
        ok, salida = False, type(e).__name__
    try:
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}\t{'ok' if ok else 'error'}\t{comando!r}\t{salida[:300]!r}\n")
    except OSError:
        pass
    if ok:
        return launcher.Apertura(True, "Hecho." if not salida else f"Hecho. {salida.splitlines()[0][:80]}")
    return launcher.Apertura(False, f"Falló: {(salida.splitlines() or ['sin detalle'])[0][:80]}")
