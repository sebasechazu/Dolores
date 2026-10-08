"""Conecta a Dolores con tu Google Calendar y Gmail. Se corre UNA vez:

    .venv\\Scripts\\python.exe google_auth.py

Antes hay que bajar las credenciales de Google Cloud y dejarlas en memoria\\google\\credentials.json (ver GOOGLE.md).
Abre el navegador, elegís tu cuenta, aceptás los permisos y el token queda en memoria\\google\\token.json (git lo ignora).
"""
from dolores import google

if __name__ == "__main__":
    try:
        google.autorizar()
    except google.GoogleError as e:
        raise SystemExit(str(e))
    print(f"Listo: Google conectado. Token en {google.TOKEN}")
