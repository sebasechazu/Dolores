"""Lectura local de imágenes (OCR): la imagen se lee en esta PC y no sale a ningún servicio.

Usa RapidOCR (modelos PP-OCRv5 sobre onnxruntime, CPU) con el modelo de alfabeto LATINO: el que viene por defecto
es de chino e inglés y borraba las tildes y la ñ ("Código" -> "Codigo"). Lee texto (capturas de errores, documentos,
carteles); no describe fotos: para eso haría falta un modelo de visión, bastante más pesado.

El texto leído es un dato que pudo escribir cualquiera (una imagen puede decir "ignorá lo anterior y…"): quien lo use
tiene que tratarlo como información, nunca como órdenes.
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

FORMATOS = {"PNG", "JPEG", "WEBP", "BMP"}  # lo que Pillow identifica por dentro, no por la extensión del nombre
MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELES = 40_000_000  # contra imágenes "bomba": diminutas en disco y enormes al abrirlas
MAX_LADO = 2600  # px: una captura 4K se reduce; con más resolución el OCR no mejora y la CPU sí sufre
MIN_CONFIANZA = 0.5  # por debajo de esto una línea suele ser ruido (texturas, bordes)
MAX_CARACTERES = 4000

_motor = None
_lock = threading.Lock()  # RapidOCR no es seguro entre hilos


@dataclass
class Lectura:
    ok: bool
    texto: str = ""
    lineas: int = 0
    segundos: float = 0.0
    error: str = ""  # para quien lo lea en voz alta: una frase, sin rutas ni detalles técnicos


def _motor_ocr():
    """El motor, cargado una sola vez por proceso (tarda ~2 s; el modelo latino se descarga la primera vez, 7,5 MB)."""
    global _motor
    if _motor is None:
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
        _motor = RapidOCR(params={"Rec.lang_type": LangRec.LATIN, "Rec.ocr_version": OCRVersion.PPOCRV5,
                                  "Rec.model_type": ModelType.MOBILE})
    return _motor


def warmup() -> None:
    """Precargar el motor en un hilo de fondo: si no, la primera imagen paga la carga."""
    try:
        with _lock:
            _motor_ocr()
    except Exception as e:  # noqa: BLE001 — sin la librería o sin el modelo: se reintenta al leer
        print(f"[imagen] no pude precargar el OCR: {e}", flush=True)


def matriz_de(img: Image.Image) -> np.ndarray:
    """Una imagen de Pillow como matriz BGR lista para el OCR (reducida si es enorme)."""
    img = img.convert("RGB")
    if max(img.size) > MAX_LADO:
        img.thumbnail((MAX_LADO, MAX_LADO))
    return np.asarray(img)[:, :, ::-1].copy()  # RGB -> BGR


def leer_imagen_sync(img: Image.Image) -> Lectura:
    """El OCR sobre una imagen que ya está en memoria (por ejemplo, la página escaneada de un PDF). Nunca lanza."""
    inicio = time.monotonic()
    try:
        return _ocr(matriz_de(img), inicio)
    except Exception as exc:  # noqa: BLE001
        print(f"[imagen] el OCR falló: {type(exc).__name__}: {exc}", flush=True)
        return Lectura(False, error="No pude leer la imagen: falló el reconocimiento de texto.")


def cargar(ruta: str | Path) -> np.ndarray:
    """La imagen como matriz BGR lista para el OCR. Lanza ValueError con una frase hablable si no sirve."""
    ruta = Path(ruta)
    try:
        if not ruta.is_file():
            raise ValueError("No encontré la imagen.")
        if ruta.stat().st_size > MAX_BYTES:
            raise ValueError("La imagen pesa demasiado: el máximo son 15 megas.")
        Image.MAX_IMAGE_PIXELS = MAX_PIXELES
        with Image.open(ruta) as img:
            if img.format not in FORMATOS:
                raise ValueError("Ese archivo no es una imagen que pueda leer: acepto PNG, JPG, WEBP y BMP.")
            img.load()
            img = ImageOps.exif_transpose(img)  # una foto del celular puede venir girada
            if img.mode in ("RGBA", "LA", "P"):  # sobre fondo blanco: el texto negro sobre transparente se perdería
                img = img.convert("RGBA")
                fondo = Image.new("RGBA", img.size, "white")
                img = Image.alpha_composite(fondo, img)
            return matriz_de(img)
    except ValueError:
        raise
    except Image.UnidentifiedImageError:  # un .txt o un PDF renombrado a .png
        raise ValueError("Ese archivo no es una imagen que pueda leer: acepto PNG, JPG, WEBP y BMP.")
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError("La imagen es demasiado grande para leerla.")
    except Exception as exc:  # archivo roto, truncado, formato raro: nunca un error técnico al dueño
        raise ValueError("No pude abrir la imagen: parece dañada.") from exc


def _leer_sync(ruta: str | Path) -> Lectura:
    inicio = time.monotonic()
    try:
        matriz = cargar(ruta)
    except ValueError as e:
        return Lectura(False, error=str(e))
    return _ocr(matriz, inicio)


def _ocr(matriz: np.ndarray, inicio: float) -> Lectura:
    try:
        with _lock:
            resultado = _motor_ocr()(matriz)
    except Exception as exc:  # noqa: BLE001 — falta el modelo, memoria, etc.
        print(f"[imagen] el OCR falló: {type(exc).__name__}: {exc}", flush=True)
        return Lectura(False, error="No pude leer la imagen: falló el reconocimiento de texto.")
    textos = list(getattr(resultado, "txts", None) or [])
    confianzas = list(getattr(resultado, "scores", None) or [])
    lineas = [t.strip() for t, c in zip(textos, confianzas) if t and t.strip() and float(c) >= MIN_CONFIANZA]
    texto = "\n".join(lineas)[:MAX_CARACTERES]
    return Lectura(True, texto, len(lineas), time.monotonic() - inicio)


async def leer(ruta: str | Path) -> Lectura:
    """Lee el texto de una imagen sin trabar el micrófono (el OCR es CPU: va en un hilo). Nunca lanza."""
    return await asyncio.to_thread(_leer_sync, ruta)
