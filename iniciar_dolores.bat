@echo off
rem Levanta a Dolores (supervisor) y abre la interfaz de voz en Chrome. Cerrar esta ventana la apaga.
title Dolores
cd /d "%~dp0"
start "" /b cmd /c "timeout /t 7 /nobreak >nul & start chrome --user-data-dir=\"%LOCALAPPDATA%\Dolores\chrome\" --autoplay-policy=no-user-gesture-required http://localhost:8000"
".venv\Scripts\python.exe" run_dolores.py
echo.
echo Dolores se detuvo. Presiona una tecla para cerrar.
pause >nul
