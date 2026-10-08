"""Leer, buscar y listar archivos del proyecto para el cerebro: solo dentro de la raíz y pasando por el filtro.

Son el reemplazo de `Read`, `Grep` y `Glob` de Claude Code, por dos motivos:

  1. Aislamiento. Las herramientas integradas están autorizadas sin límite de ruta: el cerebro podía leer cualquier
     archivo de tu disco (~/.ssh, el .env de otro proyecto, la memoria personal de Dolores). Estas resuelven toda
     ruta con Project.resolve_inside, que rechaza "..", rutas absolutas y enlaces que se salgan de la raíz del
     proyecto activo, y ni siquiera abren archivos de secretos ni la carpeta de memoria.
  2. Filtro. Lo que Claude lee viaja a la nube. Los archivos pasan por filtro.revisar(modo="archivo"): se ocultan
     claves, tokens, tarjetas, CBU y CUIT, y se sacan los caracteres invisibles (en código son un ataque conocido,
     "Trojan Source"). El modo "archivo" no desarma etiquetas ni alarma por frases: el código de Dolores las nombra.

Todas son de solo lectura y nunca lanzan: si no se puede, devuelven una frase que explica por qué.
"""
from __future__ import annotations

import fnmatch
import os
import re
import time
from pathlib import Path

import regex  # como `re`, pero con tiempo máximo: un patrón malicioso (o torpe) no puede colgar la búsqueda

from . import filtro, mapa
from .project_manager import Project, ProjectError

MAX_BYTES = 2 * 1024 * 1024
MAX_LINEAS = 1000  # tope de líneas por lectura
LINEAS_POR_DEFECTO = 400
MAX_CARACTERES_LINEA = 2000
MAX_CARACTERES = 60_000  # tope de lo que devuelve una lectura
MAX_RESULTADOS = 100
MAX_PATRON = 200
MAX_ARCHIVO_BUSQUEDA = 1024 * 1024
TIEMPO_BUSQUEDA_S = 6.0
TIEMPO_LINEA_S = 0.05  # por línea: un patrón de backtracking catastrófico se corta acá
MAX_AGOTADOS = 20  # líneas que agotan el tiempo antes de abandonar el patrón por costoso
MAX_LISTA = 200

# Carpetas que no se leen, buscan ni listan: ruido (dependencias, compilados), el repositorio por dentro y la memoria
# personal de Dolores (datos del dueño: tiene sus propias herramientas)
EXCLUIDAS = {".git", ".venv", "venv", "env", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache",
             "dist", "build", ".next", ".astro", ".files", "memoria", ".idea", ".vscode"}
_SECRETOS_SUFIJO = {".pem", ".key", ".pfx", ".p12", ".kdbx", ".keystore", ".jks"}
_SECRETOS_NOMBRE = {"credentials", "credentials.json", "secrets.json", ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519",
                    "id_ecdsa", "id_dsa"}
_EJEMPLOS = ("example", "sample", "template", "ejemplo")


def es_secreto(ruta: Path) -> bool:
    """True si por su nombre es un archivo de secretos (.env, claves privadas, credenciales): no se abre ni se busca."""
    nombre = ruta.name.lower()
    if nombre == ".env" or (nombre.startswith(".env.") and not nombre.endswith(_EJEMPLOS)):
        return True
    return (ruta.suffix.lower() in _SECRETOS_SUFIJO or nombre in _SECRETOS_NOMBRE
            or nombre.startswith(("id_rsa", "id_ed25519", "id_ecdsa")))


def _excluida(partes: tuple[str, ...]) -> bool:
    return any(p in EXCLUIDAS for p in partes)


def _relativa(proyecto: Project, ruta: Path) -> str:
    return ruta.relative_to(proyecto.root).as_posix()


def _resolver(proyecto: Project, relativa: str) -> tuple[Path | None, str]:
    """(ruta resuelta dentro del proyecto, "") o (None, frase de error)."""
    relativa = (relativa or ".").strip()
    try:
        ruta = proyecto.resolve_inside(relativa)
    except (ProjectError, OSError, ValueError) as e:
        return None, f"project_error: {e}"
    if _excluida(ruta.relative_to(proyecto.root).parts):
        return None, "Esa carpeta no se lee con esta herramienta (dependencias, repositorio interno o memoria personal)."
    return ruta, ""


def _numero(valor, por_defecto: int, minimo: int, maximo: int) -> int:
    try:
        return max(minimo, min(maximo, int(valor)))
    except (TypeError, ValueError):
        return por_defecto


def leer(proyecto: Project, relativa: str, offset=1, limit=LINEAS_POR_DEFECTO) -> str:
    """Un trozo de un archivo del proyecto, con las líneas numeradas, ya revisado por el filtro."""
    ruta, error = _resolver(proyecto, relativa)
    if error:
        return error
    try:
        if not ruta.is_file():
            return f"{relativa}: no es un archivo."
        if es_secreto(ruta):
            return (f"{ruta.name}: es un archivo de secretos y no se lee con esta herramienta. Si necesitás saber qué "
                    "variables usa el proyecto, mirá su .env.example.")
        tam = ruta.stat().st_size
        if tam > MAX_BYTES:
            return f"{ruta.name}: pesa {tam // 1024} KB; es demasiado grande para leerlo entero. Probá con mapa_archivo."
        crudo = ruta.read_bytes()
    except OSError as e:
        return f"{ruta.name}: no pude abrirlo ({type(e).__name__})."
    if b"\0" in crudo[:8192]:
        return f"{ruta.name}: es un archivo binario ({tam // 1024} KB); no tiene líneas de texto."
    lineas = crudo.decode("utf-8", errors="replace").split("\n")
    if lineas and lineas[-1] == "":
        lineas.pop()  # el salto de línea final no es una línea más
    total = len(lineas)
    inicio = _numero(offset, 1, 1, max(1, total))
    cuantas = _numero(limit, LINEAS_POR_DEFECTO, 1, MAX_LINEAS)
    trozo = [l[:MAX_CARACTERES_LINEA] for l in lineas[inicio - 1: inicio - 1 + cuantas]]
    rev = filtro.revisar("\n".join(trozo), "archivo")
    visibles = rev.texto.split("\n")
    fin = inicio - 1 + len(trozo)
    cuerpo = "\n".join(f"{inicio + i:>6}\t{l}" for i, l in enumerate(visibles))
    if len(cuerpo) > MAX_CARACTERES:
        cuerpo = cuerpo[:MAX_CARACTERES] + "\n… (se cortó: pedí un rango más chico con offset y limit)"
    cabecera = f"{_relativa(proyecto, ruta)} · líneas {inicio}-{fin} de {total}"
    if total == 0:
        return f"{cabecera}\n(archivo vacío)"
    pie = [f"(Hay más: seguí con offset={fin + 1}.)"] if fin < total else []
    if rev.ocultados:
        plural = "" if rev.ocultados == 1 else "s"
        pie.append(f"(Se ocultaron {rev.ocultados} valor{'es' if plural else ''} sensible{plural} de este trozo: no los copies a ningún contrato; "
                   "el ejecutor ve el archivo real.)")
    if any("invisibles" in a for a in rev.avisos):
        pie.append("(Tenía caracteres invisibles, que se sacaron: en código puede ser un ataque. Avisale a Sebastián.)")
    return "\n".join([cabecera, cuerpo, *pie])


def buscar(proyecto: Project, patron: str, subruta: str = ".", glob: str = "", maximo=60) -> str:
    """Las líneas del proyecto que coinciden con una expresión regular: ruta:línea: texto (revisado por el filtro)."""
    patron = (patron or "").strip()
    if not patron:
        return "Falta el patrón a buscar."
    if len(patron) > MAX_PATRON:
        return f"El patrón es demasiado largo (máximo {MAX_PATRON} caracteres)."
    try:
        rx = regex.compile(patron)
    except regex.error as e:
        return f"El patrón no es una expresión regular válida: {e}"
    base, error = _resolver(proyecto, subruta)
    if error:
        return error
    tope = _numero(maximo, 60, 1, MAX_RESULTADOS)
    glob = (glob or "").strip()
    archivos = [base] if base.is_file() else None
    hallazgos: list[str] = []
    revisados, agotados, inicio = 0, 0, time.monotonic()
    truncado = costoso = False

    def candidatos():
        if archivos is not None:
            yield from archivos
            return
        for carpeta, subdirs, nombres in os.walk(base):
            relativo = Path(carpeta).relative_to(proyecto.root)
            subdirs[:] = sorted(d for d in subdirs if d not in EXCLUIDAS)
            for nombre in sorted(nombres):
                yield Path(carpeta) / nombre

    for archivo in candidatos():
        rel = _relativa(proyecto, archivo)
        if _excluida(archivo.relative_to(proyecto.root).parts) or es_secreto(archivo):
            continue
        if glob and not (fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(archivo.name, glob)):
            continue
        try:
            if archivo.stat().st_size > MAX_ARCHIVO_BUSQUEDA:
                continue
            crudo = archivo.read_bytes()
        except OSError:
            continue
        if b"\0" in crudo[:4096]:
            continue
        revisados += 1
        for n, linea in enumerate(crudo.decode("utf-8", errors="replace").split("\n"), 1):
            if time.monotonic() - inicio > TIEMPO_BUSQUEDA_S:
                truncado = True
                break
            try:
                if not rx.search(linea[:MAX_CARACTERES_LINEA], timeout=TIEMPO_LINEA_S):
                    continue
            except TimeoutError:
                agotados += 1
                if agotados >= MAX_AGOTADOS:
                    costoso = True
                    break
                continue
            texto = filtro.revisar(linea.strip()[:300], "archivo").texto
            hallazgos.append(f"{rel}:{n}: {texto}")
            if len(hallazgos) >= tope:
                truncado = True
                break
        if truncado or costoso:
            break
    if costoso:
        return "Ese patrón es demasiado costoso de evaluar (probablemente tiene repeticiones anidadas). Probá con uno más simple."
    if not hallazgos:
        return f"Sin coincidencias para «{patron}» en {revisados} archivos."
    cabecera = f"{len(hallazgos)} coincidencia{'s' if len(hallazgos) != 1 else ''} en {revisados} archivos" + (" (hay más: acotá el patrón o la ruta)" if truncado else "")
    return "\n".join([cabecera, *hallazgos])


def _glob_a_regex(patron: str) -> re.Pattern:
    """Un glob relativo ("**/*.py", "src/*.ts", "?.md") como expresión regular sobre rutas con "/". "**/" cruza carpetas
    (o ninguna), "*" no cruza "/". Sin distinguir mayúsculas, como Windows."""
    salida, i = "", 0
    while i < len(patron):
        if patron.startswith("**/", i):
            salida, i = salida + "(?:.*/)?", i + 3
        elif patron.startswith("**", i):
            salida, i = salida + ".*", i + 2
        else:
            c = patron[i]
            salida += "[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)
            i += 1
    return re.compile(salida + r"\Z", re.I)


def listar(proyecto: Project, patron: str = "**/*", maximo=MAX_LISTA) -> str:
    """Los archivos del proyecto que coinciden con un patrón glob ("**/*.py"), con ruta relativa."""
    patron = (patron or "**/*").strip().replace("\\", "/")
    if ".." in patron.split("/") or patron.startswith("/") or re.match(r"^[A-Za-z]:", patron):
        return "project_error: el patrón tiene que ser relativo al proyecto, sin '..'."
    tope = _numero(maximo, MAX_LISTA, 1, MAX_LISTA)
    encontrados: list[str] = []
    truncado = False
    try:
        rx = _glob_a_regex(patron)
        for carpeta, subdirs, nombres in os.walk(proyecto.root):
            subdirs[:] = sorted(d for d in subdirs if d not in EXCLUIDAS)  # no se entra a .venv ni node_modules
            for nombre in sorted(nombres):
                ruta = Path(carpeta) / nombre
                rel = ruta.relative_to(proyecto.root).as_posix()
                if not rx.match(rel):
                    continue
                try:
                    ruta.resolve().relative_to(proyecto.root)  # un enlace simbólico que escape de la raíz no aparece
                except ValueError:
                    continue
                if es_secreto(ruta):
                    continue
                if len(encontrados) >= tope:
                    truncado = True
                    break
                encontrados.append(rel)
            if truncado:
                break
    except (ValueError, OSError, re.error) as e:
        return f"El patrón no sirve: {e}"
    if not encontrados:
        return f"No hay archivos que coincidan con «{patron}»."
    return "\n".join([f"{len(encontrados)} archivos" + (" (hay más: acotá el patrón)" if truncado else ""), *encontrados])
