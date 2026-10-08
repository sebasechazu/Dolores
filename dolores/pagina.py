"""Lector local de páginas web: baja la página y se queda solo con el artículo, en esta PC.

Hasta ahora "leé esta página" iba a Claude (WebFetch) y gastaba el plan Pro, porque MiniMax no abre páginas. Acá la
descarga y la limpieza ([trafilatura](https://trafilatura.readthedocs.io): sin menús, publicidad ni scripts) las hace el
código; a la IA solo le llega el texto, y eso alcanza para que MiniMax lo resuma sin tener ninguna herramienta.

Como baja direcciones que pide una persona (o que aparecen en un texto), es una puerta hacia la red de la casa y se
trata como tal (SSRF):
  - solo http y https, solo los puertos 80 y 443, sin usuario ni contraseña en la dirección;
  - cada nombre se resuelve y TODAS las direcciones tienen que ser públicas: nada de localhost, la red local
    (192.168.x.x, 10.x.x.x), el enlace local (169.254.x.x, donde viven los metadatos de la nube) ni IPv6 interno;
  - las redirecciones no se siguen solas: cada salto se revalida (una página pública puede mandar a una interna);
  - tope de 2 MB y 15 s, y solo texto/HTML.
Limitación conocida: entre que se valida un nombre y se conecta, un servidor hostil podría cambiar su respuesta DNS
("DNS rebinding"). Para el uso de un escritorio con pedidos del propio dueño se acepta; no es un servicio abierto.
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests

MAX_BYTES = 2_000_000
TIMEOUT_S = 15
MAX_REDIRECCIONES = 3
TIEMPO_TOTAL_S = 30  # TIMEOUT_S es por lectura: un servidor que gotea bytes podía colgar la descarga
MAX_TEXTO = 6000  # caracteres que se le dejan a la IA: una página larga se resume igual con el principio
PUERTOS = (None, 80, 443)
TIPOS = ("text/html", "application/xhtml", "text/plain")
USER_AGENT = "Mozilla/5.0 (compatible; Dolores/1.0; lector local)"
_NOMBRES_INTERNOS = re.compile(r"(?:^|\.)(?:localhost|local|internal|intranet|lan|home|corp)$", re.I)


@dataclass
class Pagina:
    ok: bool
    titulo: str = ""
    texto: str = ""
    url: str = ""  # la dirección final, después de las redirecciones
    error: str = ""  # una frase hablable, sin rutas ni detalles técnicos


def destino_publico(url: str) -> tuple[bool, str]:
    """(True, "") si la dirección es una página pública que se puede bajar; si no, (False, el motivo hablable)."""
    try:
        partes = urlsplit(url.strip())
        host, puerto = partes.hostname, partes.port
    except ValueError:
        return False, "Esa dirección no es válida."
    if partes.scheme not in ("http", "https"):
        return False, "Solo abro direcciones web (http o https)."
    if not host or partes.username or partes.password or "@" in partes.netloc:
        return False, "Esa dirección no es válida."
    if puerto not in PUERTOS:
        return False, "Esa dirección usa un puerto que no abro."
    if _NOMBRES_INTERNOS.search(host) or "." not in host and ":" not in host:
        return False, "Esa dirección es de una red interna: no la abro."
    try:  # una IP literal se valida sola; un nombre se resuelve y se valida CADA dirección que devuelva
        direcciones = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            direcciones = [ipaddress.ip_address(info[4][0].split("%")[0])
                           for info in socket.getaddrinfo(host, puerto or 443, proto=socket.IPPROTO_TCP)]
        except (socket.gaierror, ValueError, OSError):
            return False, "No pude encontrar esa dirección."
    if not direcciones or not all(d.is_global for d in direcciones):
        return False, "Esa dirección es de una red interna: no la abro."
    return True, ""


def _descargar(url: str) -> tuple[bytes, str, str]:
    """(contenido, tipo, dirección final). Lanza ValueError con una frase hablable."""
    sesion = requests.Session()
    limite = time.monotonic() + TIEMPO_TOTAL_S
    sesion.trust_env = False  # sin proxies del entorno: la validación de arriba tiene que ser sobre lo que se conecta
    for _ in range(MAX_REDIRECCIONES + 1):
        ok, motivo = destino_publico(url)
        if not ok:
            raise ValueError(motivo)
        try:
            r = sesion.get(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9"},
                           timeout=TIMEOUT_S, stream=True, allow_redirects=False)
        except requests.exceptions.SSLError:
            raise ValueError("Esa página tiene un certificado de seguridad inválido: no la abro.")
        except requests.exceptions.RequestException:
            raise ValueError("No pude abrir esa página.")
        with r:
            if r.is_redirect and r.headers.get("Location"):
                url = urljoin(url, r.headers["Location"])  # el siguiente salto se vuelve a validar arriba
                continue
            if r.status_code >= 400:
                raise ValueError(f"La página respondió con un error ({r.status_code}).")
            tipo = (r.headers.get("Content-Type", "") or "").split(";")[0].strip().lower()
            if not tipo.startswith(TIPOS):
                raise ValueError("Esa dirección no es una página de texto: no la leo.")
            trozos, total = [], 0
            for trozo in r.iter_content(chunk_size=65536):
                if time.monotonic() > limite:
                    raise ValueError("La página tardó demasiado en responder.")
                total += len(trozo)
                if total > MAX_BYTES:
                    raise ValueError("La página es demasiado pesada para leerla.")
                trozos.append(trozo)
            return b"".join(trozos), tipo, url
    raise ValueError("La página me redirige demasiadas veces.")


def _extraer(contenido: bytes, tipo: str, url: str) -> tuple[str, str]:
    """(título, texto del artículo) sin menús ni publicidad."""
    if tipo.startswith("text/plain"):
        return "", contenido.decode("utf-8", errors="replace")
    import trafilatura
    titulo, texto = "", ""
    try:
        meta = trafilatura.extract_metadata(contenido)
        titulo = (meta.title or "").strip() if meta else ""
        # Sin tablas: en Wikipedia el cuadro lateral se comía todo el cupo de texto antes del primer párrafo
        texto = trafilatura.extract(contenido, url=url, include_comments=False, include_tables=False,
                                    favor_precision=True) or ""
    except Exception:  # noqa: BLE001 — HTML roto: se prueba el modo tosco
        texto = ""
    if not texto.strip():  # trafilatura no halló un artículo (portadas, páginas de acciones): todo el texto visible
        html = contenido.decode("utf-8", errors="replace")
        html = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)\b.*?</\1>", " ", html)
        texto = re.sub(r"(?s)<[^>]+>", " ", html)
        texto = re.sub(r"&nbsp;|&amp;|&quot;|&#39;", " ", texto)
    return titulo, re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", texto)).strip()


def _leer_sync(url: str) -> Pagina:
    try:
        contenido, tipo, final = _descargar(url)
    except ValueError as e:
        return Pagina(False, url=url, error=str(e))
    except Exception as exc:  # noqa: BLE001 — nunca un error técnico al dueño
        print(f"[pagina] fallo inesperado: {type(exc).__name__}: {exc}", flush=True)
        return Pagina(False, url=url, error="No pude abrir esa página.")
    titulo, texto = _extraer(contenido, tipo, final)
    if not texto:
        return Pagina(False, titulo, url=final, error="Abrí la página pero no encontré texto para leer.")
    return Pagina(True, titulo, texto[:MAX_TEXTO], final)


async def leer(url: str) -> Pagina:
    """Baja y limpia una página sin trabar el micrófono (la red y el análisis van en un hilo). Nunca lanza."""
    return await asyncio.to_thread(_leer_sync, url)
