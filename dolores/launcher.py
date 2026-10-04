"""Abrir programas, carpetas y sitios en la PC del dueño, y acciones del sistema (dolores/launcher.py).

Es SU computadora y la voz del dueño: no hay lista cerrada de programas. Se abre, en este orden:
  1. una app conocida (WHITELIST: nombre, protocolo, ruta, alias de cómo la transcribe la voz);
  2. cualquier acceso del menú Inicio (Todos los programas) cuyo nombre coincida;
  3. una carpeta conocida (descargas, documentos, escritorio...);
  4. un sitio ("youtube", "github.com").
Nunca se ejecuta texto como comando: solo se abre algo que ya existe (os.startfile / webbrowser). Las acciones del
sistema (volumen, música, bloquear, captura) son una lista fija de teclas y llamadas de Windows.
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import time
import unicodedata
import webbrowser
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class App:
    nombre: str  # cómo lo llama Dolores al hablar de él
    objetivo: str = ""  # lo que se le pasa a os.startfile: un protocolo ("spotify:") o un nombre registrado
    ruta: str = ""  # dónde suele instalarse; %LOCALAPPDATA%, %APPDATA% y %ProgramFiles% se expanden
    ejecutable: str = ""  # el .exe, para el caso de que esté en el PATH
    aliases: tuple[str, ...] = ()  # como puede transcribirlo la voz (sin tildes ni espacios)

    def candidatos(self) -> list[str]:
        """Las formas de abrirla, de la más segura a la menos: el protocolo funciona si el programa
        está registrado aunque no esté en la ruta de siempre."""
        salida = [self.objetivo] if self.objetivo else []
        if self.ruta:
            salida.append(os.path.expandvars(self.ruta))
        if self.ejecutable:
            salida.append(self.ejecutable)
        return salida


@dataclass
class Apertura:
    ok: bool
    hablado: str  # una frase corta para decir, nunca un error técnico crudo


WHITELIST: dict[str, App] = {
    "spotify": App(nombre="Spotify", objetivo="spotify:", ruta=r"%LOCALAPPDATA%\Spotify\Spotify.exe",
                   ejecutable="Spotify.exe", aliases=("spotifai", "spotifyapp", "spotify musical")),
    "chrome": App(nombre="Chrome", ruta=r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", objetivo="chrome",
                  aliases=("googlechrome", "crome", "cromo", "navegador", "elnavegador")),
    "vscode": App(nombre="VS Code", ruta=r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
                  aliases=("visualstudiocode", "vscode", "vicode", "codigo", "code", "visualcode", "vsco")),
    "explorador": App(nombre="el Explorador", objetivo="explorer.exe",
                      aliases=("explorador", "exploradordearchivos", "archivos", "explorer")),
    "calculadora": App(nombre="la Calculadora", objetivo="calc.exe", aliases=("calculadora", "calcu")),
    "bloc de notas": App(nombre="el Bloc de notas", objetivo="notepad.exe",
                         aliases=("blocdenotas", "notepad", "bloc", "notas")),
    "terminal": App(nombre="la Terminal", objetivo="wt.exe", ejecutable="powershell.exe",
                    aliases=("terminal", "consola", "powershell", "windowsterminal")),
    "administrador de tareas": App(nombre="el Administrador de tareas", objetivo="taskmgr.exe",
                                   aliases=("administradordetareas", "taskmanager", "tareas")),
    "configuracion": App(nombre="la Configuración", objetivo="ms-settings:",
                         aliases=("configuracion", "ajustes", "settings")),
    "paint": App(nombre="Paint", objetivo="mspaint.exe", aliases=("paint", "pint")),
}

_CARPETAS = {
    "descargas": "Downloads", "documentos": "Documents", "escritorio": "Desktop", "imagenes": "Pictures",
    "fotos": "Pictures", "musica": "Music", "videos": "Videos",
}
_SITIOS = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "github": "https://github.com", "whatsapp": "https://web.whatsapp.com", "netflix": "https://www.netflix.com",
    "drive": "https://drive.google.com", "twitter": "https://x.com", "chatgpt": "https://chatgpt.com",
}


def _plano(texto: str) -> str:
    """'Visual Studio Code' -> 'visualstudiocode': sin tildes, sin espacios ni signos."""
    t = unicodedata.normalize("NFD", texto.lower())
    return re.sub(r"[^a-z0-9]+", "", "".join(c for c in t if not unicodedata.combining(c)))


def _inicio() -> dict[str, Path]:
    """Los accesos del menú Inicio por nombre plano. Se vuelve a leer cada vez: instalar algo no requiere reiniciar."""
    carpetas = [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
                Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"]
    accesos: dict[str, Path] = {}
    for base in carpetas:
        try:
            for lnk in base.rglob("*.lnk"):
                accesos.setdefault(_plano(lnk.stem), lnk)
        except OSError:
            continue
    return accesos


def _de_whitelist(pedido: str) -> str:
    plano = _plano(pedido)
    for clave, app in WHITELIST.items():
        if plano and plano in (_plano(clave), *app.aliases):
            return clave
    return ""


def _acceso(pedido: str) -> Path | None:
    """El acceso del menú Inicio que mejor responde al nombre: exacto, o el único que lo contiene al principio."""
    plano = _plano(pedido)
    if len(plano) < 3:
        return None
    accesos = _inicio()
    if plano in accesos:
        return accesos[plano]
    parecidos = [p for n, p in accesos.items() if n.startswith(plano) and "uninstall" not in n and "desinstal" not in n]
    return min(parecidos, key=lambda p: len(p.stem)) if parecidos else None


def _carpeta(pedido: str) -> Path | None:
    """La carpeta conocida que se pidió ('descargas', 'la carpeta de documentos'), si existe en esta PC."""
    plano = _plano(re.sub(r"^(?:la\s+|el\s+)?carpeta\s+(?:de\s+)?", "", pedido.strip(), flags=re.I))
    nombre = _CARPETAS.get(plano)
    if nombre and (ruta := Path.home() / nombre).exists():
        return ruta
    return None


def _sitio(pedido: str) -> str:
    limpio = pedido.strip().lower().replace(" punto ", ".")
    plano = _plano(limpio)
    if plano in _SITIOS:
        return _SITIOS[plano]
    if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|ar|dev|app|ai|es|gov|edu)(?:/\S*)?", limpio):
        return "https://" + limpio
    return ""


def resolver(pedido: str) -> str:
    """Qué es lo que se pidió abrir: 'app:<clave>' | 'inicio:<nombre>' | 'carpeta:<nombre>' | 'sitio:<url>' | ''."""
    if clave := _de_whitelist(pedido):
        return f"app:{clave}"
    if _carpeta(pedido) is not None:
        return f"carpeta:{pedido.strip().lower()}"
    if url := _sitio(pedido):
        return f"sitio:{url}"
    if (a := _acceso(pedido)) is not None:
        return f"inicio:{a.stem}"
    return ""


def _abrir_ruta(objetivo: str, hablado: str) -> Apertura:
    if not hasattr(os, "startfile"):  # abrir el escritorio es cosa de Windows
        return Apertura(False, "Acá no puedo abrir programas: esto corre en Windows.")
    try:
        os.startfile(objetivo)
        return Apertura(True, hablado)
    except (OSError, ValueError):
        return Apertura(False, "No pude abrirlo.")


def abrir(destino: str) -> Apertura:
    """Abre lo que devolvió resolver(). Nunca lanza excepción: devuelve una frase para hablar."""
    tipo, _, valor = destino.partition(":")
    if tipo == "app":
        return abrir_app(valor)
    if tipo == "carpeta":
        ruta = _carpeta(valor)
        return _abrir_ruta(str(ruta), f"Abro {ruta.name}.") if ruta else Apertura(False, "No encuentro esa carpeta.")
    if tipo == "sitio":
        try:
            webbrowser.open(valor)
            return Apertura(True, "Abro el sitio.")
        except Exception:  # noqa: BLE001 — el navegador puede fallar de mil formas; Dolores solo lo dice
            return Apertura(False, "No pude abrir el sitio.")
    if tipo == "inicio":
        acceso = _acceso(valor)
        return _abrir_ruta(str(acceso), f"Abro {valor}.") if acceso else Apertura(False, f"No encontré {valor}.")
    return Apertura(False, "No sé qué abrir.")


def abrir_app(nombre: str) -> Apertura:
    """Abre una app conocida. Si no está instalada devuelve un mensaje para hablar, no un error."""
    clave = (nombre or "").strip().lower()
    app = WHITELIST.get(clave)
    if app is None:
        return Apertura(False, f"No conozco {clave or 'eso'}.")
    if not hasattr(os, "startfile"):
        return Apertura(False, "Acá no puedo abrir programas: esto corre en Windows.")
    for candidato in app.candidatos():
        try:
            os.startfile(candidato)
            return Apertura(True, f"Abro {app.nombre}.")
        except (OSError, ValueError):
            continue  # este candidato no existe en esta PC: se prueba el siguiente
    return Apertura(False, f"No encontré {app.nombre} en esta PC.")


def permitidas() -> str:
    """Las apps conocidas, para responder 'qué podés abrir' (cualquier otra se busca en el menú Inicio)."""
    return ", ".join(app.nombre for app in WHITELIST.values())


# ---------------------------------------------------------------- acciones del sistema (lista fija)

_VK = {"mute": 0xAD, "vol_bajar": 0xAE, "vol_subir": 0xAF, "siguiente": 0xB0, "anterior": 0xB1, "play": 0xB3}
_PASOS_VOLUMEN = 5  # cada tecla mueve 2%: "subí el volumen" sube un 10%


def _tecla(vk: int, veces: int = 1) -> None:
    user32 = ctypes.windll.user32
    for _ in range(veces):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
        time.sleep(0.02)


def _captura() -> Apertura:
    from PIL import ImageGrab  # ya está en el entorno (Pillow)
    carpeta = Path.home() / "Pictures" / "Capturas Dolores"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / time.strftime("captura_%Y%m%d_%H%M%S.png")
    ImageGrab.grab(all_screens=True).save(ruta)
    return Apertura(True, "Captura guardada en Imágenes.")


ACCIONES = ("play", "siguiente", "anterior", "vol_subir", "vol_bajar", "mute", "bloquear", "captura", "cancelar_apagado")
# Estas dos no se ejecutan al instante: app.py pide un "sí" antes (confirmar_sistema).
ACCIONES_CONFIRMADAS = {"apagar": "¿Apago la PC?", "suspender": "¿Suspendo la PC?"}
PLAZO_APAGADO_S = 10  # el apagado arranca con cuenta atrás: "cancelá el apagado" lo frena


def accion_sistema(accion: str) -> Apertura:
    """Ejecuta una acción del sistema de la lista fija. Nunca lanza excepción."""
    if accion not in ACCIONES and accion not in ACCIONES_CONFIRMADAS:
        return Apertura(False, "Eso no sé hacerlo.")
    if not hasattr(ctypes, "windll"):
        return Apertura(False, "Acá no puedo tocar el sistema: esto corre en Windows.")
    try:
        if accion == "bloquear":
            ctypes.windll.user32.LockWorkStation()
            return Apertura(True, "Bloqueo la pantalla.")
        if accion == "captura":
            return _captura()
        if accion == "apagar":  # argumentos fijos: nada de lo dicho llega al comando
            subprocess.run(["shutdown", "/s", "/t", str(PLAZO_APAGADO_S)], check=True, capture_output=True)
            return Apertura(True, f"Apago la PC en {PLAZO_APAGADO_S} segundos. Decí cancelá el apagado para frenarlo.")
        if accion == "cancelar_apagado":
            subprocess.run(["shutdown", "/a"], check=True, capture_output=True)
            return Apertura(True, "Apagado cancelado.")
        if accion == "suspender":
            ctypes.windll.powrprof.SetSuspendState(0, 0, 0)
            return Apertura(True, "Suspendida.")
        if accion in ("vol_subir", "vol_bajar"):
            _tecla(_VK[accion], _PASOS_VOLUMEN)
            return Apertura(True, "Listo.")
        _tecla(_VK[accion])
        return Apertura(True, {"play": "Listo.", "siguiente": "Siguiente.", "anterior": "Anterior.",
                               "mute": "Listo."}[accion])
    except subprocess.CalledProcessError:
        return Apertura(False, "No hay ningún apagado en curso." if accion == "cancelar_apagado" else "No pude hacerlo.")
    except Exception:  # noqa: BLE001 — una tecla que no sale no debe tumbar la conversación
        return Apertura(False, "No pude hacerlo.")


def fijar_volumen(nivel: int) -> Apertura:
    """Volumen a un nivel de 0 a 100 con las teclas de volumen: baja todo y sube hasta el nivel (cada tecla, 2%)."""
    if not hasattr(ctypes, "windll"):
        return Apertura(False, "Acá no puedo tocar el sistema: esto corre en Windows.")
    try:
        n = max(0, min(100, int(nivel)))
        _tecla(_VK["vol_bajar"], 50)
        _tecla(_VK["vol_subir"], round(n / 2))
        return Apertura(True, f"Volumen al {n}.")
    except (ValueError, TypeError):
        return Apertura(False, "Decime un número de cero a cien.")
    except Exception:  # noqa: BLE001
        return Apertura(False, "No pude hacerlo.")
