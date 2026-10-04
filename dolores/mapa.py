"""Mapa de un archivo: qué contiene y en qué líneas, para leer solo el trozo que hace falta.

El cerebro abre archivos enteros con `leer_archivo` y cada línea cuesta fichas. Con este índice (funciones y clases con su rango
de líneas, títulos de un markdown, secciones de un CSS…) pide después solo el rango que le interesa, con offset y limit.

Python se analiza con `ast` (exacto, incluye dónde termina cada cosa). El resto, con patrones simples: alcanza para
ubicarse y no depende de ninguna librería. Nunca imprime valores —solo nombres y líneas—, así que un `.env` o un
archivo de claves no se filtra por acá.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024  # un archivo más grande no es código que valga la pena mapear
MAX_ENTRADAS = 120
GRANDE = 400  # a partir de acá conviene leer por rangos
MAX_DESCRIPCION = 90
SIN_MAPA = {".env", ".pem", ".key", ".pfx", ".p12"}  # secretos: ni nombres de claves


def _corto(texto: str, tope: int = MAX_DESCRIPCION) -> str:
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto if len(texto) <= tope else texto[: tope - 1].rstrip() + "…"


def _firma(nodo: ast.AST) -> str:
    a = nodo.args
    partes = [x.arg for x in getattr(a, "posonlyargs", [])] + [x.arg for x in a.args]
    if a.vararg:
        partes.append("*" + a.vararg.arg)
    partes += [x.arg for x in a.kwonlyargs]
    if a.kwarg:
        partes.append("**" + a.kwarg.arg)
    return ", ".join(partes)


def _python(fuente: str) -> list[tuple[int, int, str]]:
    """(inicio, fin, descripción) de cada función, clase y constante de nivel superior, y de los métodos."""
    arbol = ast.parse(fuente)
    entradas: list[tuple[int, int, str]] = []

    def doc(nodo) -> str:
        d = ast.get_docstring(nodo)
        return f" — {_corto(d.splitlines()[0], 70)}" if d else ""

    def visitar(cuerpo, prefijo=""):
        for nodo in cuerpo:
            if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)):
                tipo = "async def" if isinstance(nodo, ast.AsyncFunctionDef) else "def"
                entradas.append((nodo.lineno, nodo.end_lineno or nodo.lineno,
                                 f"{prefijo}{tipo} {nodo.name}({_corto(_firma(nodo), 60)}){doc(nodo)}"))
            elif isinstance(nodo, ast.ClassDef):
                bases = ", ".join(_corto(ast.unparse(b), 30) for b in nodo.bases)
                entradas.append((nodo.lineno, nodo.end_lineno or nodo.lineno,
                                 f"{prefijo}class {nodo.name}{f'({bases})' if bases else ''}{doc(nodo)}"))
                if not prefijo:
                    visitar(nodo.body, "    ")  # sus métodos, una sola vuelta
            elif not prefijo and isinstance(nodo, ast.Assign):
                for destino in nodo.targets:
                    if isinstance(destino, ast.Name) and destino.id.isupper():
                        entradas.append((nodo.lineno, nodo.end_lineno or nodo.lineno, destino.id))

    visitar(arbol.body)
    return sorted(entradas)


_PATRONES = {
    # lenguajes con llaves
    "js": [re.compile(p) for p in (
        r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)\s*\(",
        r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+(\w+)",
        r"^\s*(?:export\s+)?(?:interface|type|enum)\s+(\w+)",
        r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>",
        r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Z][A-Z0-9_]{2,})\s*=",
    )],
    "css": [re.compile(p) for p in (
        r"^(@[\w-]+[^{]*)\{", r"^([.#\[:*a-zA-Z][^{};]*)\{", r"^/\*\s*-{3,}\s*(.+?)\s*-{3,}",
    )],
    "md": [re.compile(r"^(#{1,4}\s+.+)$")],
    "ini": [re.compile(r"^(\[[^\]]+\])\s*$"), re.compile(r"^([A-Za-z_][\w.-]*)\s*:\s*$")],
}
_FAMILIA = {".js": "js", ".jsx": "js", ".mjs": "js", ".ts": "js", ".tsx": "js", ".astro": "js", ".vue": "js",
            ".css": "css", ".scss": "css", ".md": "md", ".markdown": "md", ".toml": "ini", ".ini": "ini",
            ".yml": "ini", ".yaml": "ini", ".cfg": "ini"}


def _por_patrones(fuente: str, familia: str) -> list[tuple[int, int, str]]:
    """Entradas por línea de inicio; el fin es la línea anterior a la siguiente entrada (aproximado)."""
    patrones = _PATRONES[familia]
    inicios: list[tuple[int, str]] = []
    en_codigo = False  # markdown: un "# comentario" dentro de un bloque de código no es un título
    for n, linea in enumerate(fuente.splitlines(), 1):
        if familia == "md":
            if linea.lstrip().startswith(("```", "~~~")):
                en_codigo = not en_codigo
                continue
            if en_codigo:
                continue
        for p in patrones:
            if m := p.match(linea):
                inicios.append((n, _corto(m.group(1))))
                break
    total = fuente.count("\n") + 1
    return [(ini, (inicios[i + 1][0] - 1 if i + 1 < len(inicios) else total), desc)
            for i, (ini, desc) in enumerate(inicios)]


def _json(fuente: str) -> list[tuple[int, int, str]]:
    datos = json.loads(fuente)
    if isinstance(datos, dict):
        return [(1, 1, f"{clave}: {type(v).__name__}" + (f"[{len(v)}]" if isinstance(v, (list, dict)) else ""))
                for clave, v in list(datos.items())[:MAX_ENTRADAS]]
    return [(1, 1, f"lista de {len(datos)} elementos")] if isinstance(datos, list) else []


def mapa(ruta: Path) -> str:
    """El mapa del archivo como texto para el cerebro. Nunca lanza: si no se puede, dice por qué en una línea."""
    ruta = Path(ruta)
    try:
        if not ruta.is_file():
            return f"{ruta.name}: no es un archivo."
        tam = ruta.stat().st_size
        if tam > MAX_BYTES:
            return f"{ruta.name}: pesa {tam // 1024} KB; es demasiado grande para mapearlo."
        crudo = ruta.read_bytes()
    except OSError as e:
        return f"{ruta.name}: no pude abrirlo ({type(e).__name__})."
    if b"\0" in crudo[:8192]:
        return f"{ruta.name}: es un archivo binario ({tam // 1024} KB); no tiene líneas de texto que mapear."
    fuente = crudo.decode("utf-8", errors="replace")
    lineas = fuente.count("\n") + (0 if fuente.endswith("\n") or not fuente else 1)
    cabecera = f"{ruta.name} · {lineas} líneas · {max(1, tam // 1024)} KB"
    if ruta.suffix.lower() in SIN_MAPA or ruta.name.lower().startswith(".env"):
        return f"{cabecera}\nArchivo de secretos: no se mapea. Si hace falta, leelo con leer_archivo."
    sufijo = ruta.suffix.lower()
    try:
        if sufijo == ".py":
            entradas = _python(fuente)
        elif sufijo == ".json":
            entradas = _json(fuente)
        elif sufijo in _FAMILIA:
            entradas = _por_patrones(fuente, _FAMILIA[sufijo])
        else:
            entradas = []
    except (SyntaxError, ValueError, RecursionError):  # código con un error de sintaxis o un JSON roto
        entradas = _por_patrones(fuente, "js") if sufijo == ".py" else []
        cabecera += " (no se pudo analizar: el mapa es aproximado)" if entradas else " (no se pudo analizar)"
    if not entradas:
        sugerencia = "Es corto: leelo entero con leer_archivo." if lineas <= GRANDE else "Leelo por rangos con leer_archivo (offset y limit)."
        return f"{cabecera}\nSin estructura reconocible para este tipo de archivo. {sugerencia}"
    filas = [f"L{ini}" + (f"-L{fin}" if fin > ini else "") + f"  {desc}" for ini, fin, desc in entradas[:MAX_ENTRADAS]]
    pie = []
    if len(entradas) > MAX_ENTRADAS:
        pie.append(f"(se muestran {MAX_ENTRADAS} de {len(entradas)} entradas)")
    pie.append("Para leer un trozo: leer_archivo con offset=<línea de inicio> y limit=<cuántas líneas>."
               if lineas > GRANDE else "Es corto: si lo necesitás entero, leer_archivo sin offset.")
    return "\n".join([cabecera, *filas, *pie])
