"""Búsqueda semántica local: encontrar DÓNDE se hace algo por lo que significa, sin saber cómo se llama.

"¿dónde se maneja el reinicio?" no comparte palabras con `_restart()` ni con `restart_request`; un grep no lo halla y
leer el proyecto entero cuesta miles de fichas. Acá cada archivo se parte en fragmentos con sentido (una función, una
clase, una sección), cada fragmento se convierte en un vector con un modelo de embeddings que corre en esta PC (ONNX
sobre CPU, vía fastembed) y una pregunta se busca por cercanía. Nada sale a la red salvo la descarga única del modelo.

Dos refuerzos para que acierte más:
  - Los fragmentos llevan su ruta y su nombre ("dolores/voice_id.py · def warmup"): la ruta ya dice mucho.
  - Búsqueda híbrida: el significado (vectores) y las palabras exactas (BM25) se combinan por rango. Los embeddings
    fallan con identificadores literales (MAX_CARACTERES) y las palabras fallan con paráfrasis; juntos se cubren.

El índice de cada proyecto vive en ~/.dolores/indices/<proyecto>/ (fuera del repositorio: nunca llega a git) y se
actualiza solo con lo que cambió (tamaño y fecha de cada archivo). No se indexan archivos de secretos, la memoria
personal, dependencias ni binarios: las mismas exclusiones que dolores/archivos.py.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import archivos, filtro
from .project_manager import DOLORES_HOME, Project

# Elegido midiendo 20 preguntas sobre este mismo repositorio (14 de concepto y 6 de identificador literal), top-3:
#   palabras solas 16/20 · MiniLM multilingüe (0,22 GB) 16/20, igual que las palabras · este modelo (0,64 GB, español e
#   inglés) 19/20 con la búsqueda híbrida. El liviano no mejoraba nada: no vale lo que ocupa.
MODELO = os.getenv("DOLORES_EMBEDDINGS", "jinaai/jina-embeddings-v2-base-es")
CARPETA_MODELOS = DOLORES_HOME / "modelos" / "embeddings"
CARPETA_INDICES = DOLORES_HOME / "indices"
VERSION_INDICE = 2  # cambiarla invalida los índices viejos (cambió el modo de partir los archivos o de titular los fragmentos)

EXTENSIONES = {".py", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".astro", ".vue", ".css", ".scss", ".html", ".md",
               ".markdown", ".txt", ".toml", ".yml", ".yaml", ".ini", ".cfg", ".sql", ".sh", ".bat", ".ps1", ".java",
               ".kt", ".go", ".rs", ".c", ".h", ".cpp", ".cs", ".rb", ".php", ".gd", ".json"}
IGNORADOS = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock", "uv.lock", "composer.lock"}
MAX_ARCHIVO = 400 * 1024  # un archivo más grande suele ser un volcado de datos, no código para entender
MAX_ARCHIVOS = 4000
MAX_FRAGMENTOS = 40_000
TAM_FRAGMENTO = 1400  # caracteres por fragmento: el modelo trunca a ~512 tokens
LINEAS_VENTANA, LINEAS_SOLAPE = 40, 8  # para lo que no es Python ni Markdown
LOTE = 24
PESO_DOCUMENTACION = 0.8  # los .md y .txt valen un poco menos que el código a igual parecido (ver buscar)

_modelo = None
_candado = threading.Lock()


@dataclass
class Resultado:
    ruta: str
    inicio: int
    fin: int
    titulo: str
    puntaje: float
    extracto: str


# ------------------------------------------------------------------------------------------------ el modelo

def disponible() -> bool:
    """True si fastembed está instalado (no carga el modelo ni toca la red)."""
    try:
        import fastembed  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _embeber(textos: list[str], modelo_nombre: str | None = None) -> np.ndarray:
    """Los vectores normalizados (uno por texto). El modelo se carga una sola vez por proceso."""
    global _modelo
    nombre = modelo_nombre or MODELO
    with _candado:
        if _modelo is None or _modelo[0] != nombre:
            from fastembed import TextEmbedding
            CARPETA_MODELOS.mkdir(parents=True, exist_ok=True)
            # La mitad de los núcleos: indexar no puede dejar sorda a la voz mientras corre
            _modelo = (nombre, TextEmbedding(model_name=nombre, cache_dir=str(CARPETA_MODELOS),
                                             threads=max(1, (os.cpu_count() or 2) // 2)))
        # Ordenados por largo: cada tanda se rellena hasta el texto más largo que tiene, y mezclar cortos con largos
        # desperdiciaba casi la mitad del cálculo (medido: 66 s -> 37 s por cada 100 fragmentos)
        orden = sorted(range(len(textos)), key=lambda i: len(textos[i]))
        ordenados = np.array(list(_modelo[1].embed([textos[i] for i in orden], batch_size=LOTE)), dtype=np.float32)
        vectores = np.empty_like(ordenados)
        vectores[orden] = ordenados  # de vuelta al orden en que se pidieron
    normas = np.linalg.norm(vectores, axis=1, keepdims=True)
    return vectores / np.maximum(normas, 1e-9)


def warmup() -> None:
    """Precargar el modelo en un hilo de fondo (si ya está descargado)."""
    try:
        if any(CARPETA_MODELOS.glob("**/*.onnx")):
            _embeber(["calentamiento"])
    except Exception as e:  # noqa: BLE001
        print(f"[semántica] no pude precargar el modelo: {e}", flush=True)


# ------------------------------------------------------------------------------------------------ partir archivos

def _partir_python(ruta: str, fuente: str) -> list[tuple[int, int, str, str]]:
    """(inicio, fin, título, texto) por función, clase y método; el resto del módulo, en un fragmento al comienzo."""
    arbol = ast.parse(fuente)
    lineas = fuente.split("\n")
    trozos: list[tuple[int, int, str, str]] = []
    cubiertas: set[int] = set()

    def agregar(nodo, prefijo=""):
        tipo = "class" if isinstance(nodo, ast.ClassDef) else ("async def" if isinstance(nodo, ast.AsyncFunctionDef) else "def")
        fin = nodo.end_lineno or nodo.lineno
        # una clase grande se parte en sus métodos; su fragmento propio es solo la cabecera y el docstring
        if isinstance(nodo, ast.ClassDef) and fin - nodo.lineno > 60:
            primero = min((h.lineno for h in nodo.body if isinstance(h, (ast.FunctionDef, ast.AsyncFunctionDef))), default=fin)
            trozos.append((nodo.lineno, primero - 1, f"{prefijo}class {nodo.name}", "\n".join(lineas[nodo.lineno - 1: primero - 1])))
            cubiertas.update(range(nodo.lineno, primero))
            for hijo in nodo.body:
                if isinstance(hijo, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    agregar(hijo, f"{prefijo}{nodo.name}.")
            return
        trozos.append((nodo.lineno, fin, f"{tipo} {prefijo}{nodo.name}", "\n".join(lineas[nodo.lineno - 1: fin])))  # "def Clase.metodo"
        cubiertas.update(range(nodo.lineno, fin + 1))

    for nodo in arbol.body:
        if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            agregar(nodo)
    resto = [(n, l) for n, l in enumerate(lineas, 1) if n not in cubiertas and l.strip()]
    if resto:
        trozos.append((resto[0][0], resto[-1][0], "módulo (constantes, imports y docstring)", "\n".join(l for _, l in resto[:60])))
    return sorted(trozos)


def _partir_markdown(fuente: str) -> list[tuple[int, int, str, str]]:
    """Un fragmento por sección (título hasta el siguiente), con las secciones largas partidas por párrafos."""
    lineas = fuente.split("\n")
    secciones, inicio, titulo, en_codigo = [], 1, "inicio", False
    for n, linea in enumerate(lineas, 1):
        if linea.lstrip().startswith(("```", "~~~")):
            en_codigo = not en_codigo
        elif not en_codigo and re.match(r"^#{1,4}\s+\S", linea):
            if n > inicio:
                secciones.append((inicio, n - 1, titulo))
            inicio, titulo = n, linea.strip("# ").strip()
    secciones.append((inicio, len(lineas), titulo))
    trozos = []
    for ini, fin, nombre in secciones:
        cuerpo = "\n".join(lineas[ini - 1: fin]).strip()
        if not cuerpo:
            continue
        if len(cuerpo) <= TAM_FRAGMENTO:
            trozos.append((ini, fin, nombre, cuerpo))
            continue
        actual, desde = "", ini
        for k, linea in enumerate(lineas[ini - 1: fin], ini):
            if actual and len(actual) + len(linea) > TAM_FRAGMENTO and not linea.strip():
                trozos.append((desde, k, nombre, actual.strip()))
                actual, desde = "", k + 1
            actual += linea + "\n"
        if actual.strip():
            trozos.append((desde, fin, nombre, actual.strip()))
    return trozos


def _partir_ventanas(fuente: str) -> list[tuple[int, int, str, str]]:
    """Ventanas de líneas con solape para lo que no tiene estructura que aprovechar (JS, CSS, TOML…)."""
    lineas = fuente.split("\n")
    trozos, paso = [], LINEAS_VENTANA - LINEAS_SOLAPE
    for ini in range(0, max(1, len(lineas)), paso):
        ventana = lineas[ini: ini + LINEAS_VENTANA]
        texto = "\n".join(ventana).strip()
        if texto:
            trozos.append((ini + 1, ini + len(ventana), "", texto))
        if ini + LINEAS_VENTANA >= len(lineas):
            break
    return trozos


def partir(ruta: str, fuente: str) -> list[tuple[int, int, str, str]]:
    """Los fragmentos de un archivo: (inicio, fin, título, texto), con el texto ya acotado."""
    sufijo = Path(ruta).suffix.lower()
    try:
        if sufijo == ".py":
            trozos = _partir_python(ruta, fuente)
        elif sufijo in (".md", ".markdown", ".txt"):
            trozos = _partir_markdown(fuente)
        else:
            trozos = _partir_ventanas(fuente)
    except (SyntaxError, ValueError, RecursionError):  # código con un error de sintaxis: por ventanas
        trozos = _partir_ventanas(fuente)
    return [(i, f, t, x[:TAM_FRAGMENTO * 2]) for i, f, t, x in trozos if x.strip()]


def _texto_a_embeber(ruta: str, titulo: str, texto: str) -> str:
    return f"{ruta}\n{titulo}\n{texto}"[:TAM_FRAGMENTO + 200] if titulo else f"{ruta}\n{texto}"[:TAM_FRAGMENTO + 200]


# ------------------------------------------------------------------------------------------------ el índice

def _carpeta(proyecto: Project) -> Path:
    return CARPETA_INDICES / re.sub(r"[^\w.-]+", "_", proyecto.project_id)


def _archivos_del_proyecto(proyecto: Project) -> dict[str, tuple[int, int]]:
    """{ruta relativa: (fecha, tamaño)} de lo que vale la pena indexar."""
    encontrados: dict[str, tuple[int, int]] = {}
    for carpeta, subdirs, nombres in os.walk(proyecto.root):
        subdirs[:] = sorted(d for d in subdirs if d not in archivos.EXCLUIDAS and not d.startswith("."))
        for nombre in sorted(nombres):
            ruta = Path(carpeta) / nombre
            if (ruta.suffix.lower() not in EXTENSIONES or nombre in IGNORADOS or nombre.endswith((".min.js", ".min.css"))
                    or archivos.es_secreto(ruta)):
                continue
            try:
                st = ruta.stat()
            except OSError:
                continue
            if 0 < st.st_size <= MAX_ARCHIVO:
                encontrados[ruta.relative_to(proyecto.root).as_posix()] = (st.st_mtime_ns, st.st_size)
            if len(encontrados) >= MAX_ARCHIVOS:
                return encontrados
    return encontrados


def _cargar(proyecto: Project):
    carpeta = _carpeta(proyecto)
    try:
        meta = json.loads((carpeta / "meta.json").read_text(encoding="utf-8"))
        if meta.get("version") != VERSION_INDICE or meta.get("modelo") != MODELO:
            return None
        vectores = np.load(carpeta / "vectores.npy")
        fragmentos = json.loads((carpeta / "fragmentos.json").read_text(encoding="utf-8"))
        return (meta, vectores, fragmentos) if len(fragmentos) == len(vectores) else None
    except (OSError, ValueError, KeyError, EOFError):  # índice cortado a medias: se reconstruye
        return None


def existe(proyecto: Project) -> bool:
    return _datos(proyecto) is not None


def _pendientes(proyecto: Project):
    """(archivos actuales, índice previo o None, archivos que cambiaron o son nuevos, archivos borrados)."""
    actuales = _archivos_del_proyecto(proyecto)
    previo = _cargar(proyecto)
    meta_archivos = {} if previo is None else previo[0]["archivos"]
    cambiados = [r for r, firma in actuales.items() if meta_archivos.get(r) != list(firma)]
    borrados = [r for r in meta_archivos if r not in actuales]
    return actuales, previo, cambiados, borrados


_escritura = threading.Lock()  # un índice se escribe de a uno: dos actualizaciones a la vez se pisarían


def actualizar(proyecto: Project) -> dict:
    """Pone el índice al día: re-indexa solo los archivos que cambiaron y olvida los borrados. Devuelve un resumen."""
    with _escritura:
        return _actualizar(proyecto)


def _actualizar(proyecto: Project) -> dict:
    inicio = time.monotonic()
    actuales, previo, cambiados, borrados = _pendientes(proyecto)
    meta_archivos, fragmentos, vectores = ({}, [], np.zeros((0, 1), dtype=np.float32)) if previo is None else (
        previo[0]["archivos"], previo[2], previo[1])
    if previo is not None and not cambiados and not borrados:
        return {"archivos": len(actuales), "fragmentos": len(fragmentos), "nuevos": 0, "segundos": 0.0, "sin_cambios": True}
    quitar = set(cambiados) | set(borrados)
    conservar = [i for i, f in enumerate(fragmentos) if f["ruta"] not in quitar]
    fragmentos = [fragmentos[i] for i in conservar]
    vectores = vectores[conservar] if len(conservar) else np.zeros((0, vectores.shape[1] if vectores.ndim == 2 else 1), dtype=np.float32)
    nuevos, textos = [], []
    for ruta in cambiados:
        try:
            fuente = (proyecto.root / ruta).read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        if "\0" in fuente[:4096]:
            continue
        for ini, fin, titulo, texto in partir(ruta, fuente):
            if len(fragmentos) + len(nuevos) >= MAX_FRAGMENTOS:
                break
            nuevos.append({"ruta": ruta, "inicio": ini, "fin": fin, "titulo": titulo, "texto": texto})
            textos.append(_texto_a_embeber(ruta, titulo, texto))
    if textos:
        nuevos_vectores = _embeber(textos)
        vectores = nuevos_vectores if vectores.shape[0] == 0 else np.vstack([vectores, nuevos_vectores])
        fragmentos = fragmentos + nuevos
    carpeta = _carpeta(proyecto)
    carpeta.mkdir(parents=True, exist_ok=True)
    np.save(carpeta / "vectores.npy", vectores.astype(np.float32))
    (carpeta / "fragmentos.json").write_text(json.dumps(fragmentos, ensure_ascii=False), encoding="utf-8")
    (carpeta / "meta.json").write_text(json.dumps({
        "version": VERSION_INDICE, "modelo": MODELO, "archivos": {r: list(f) for r, f in actuales.items()},
        "actualizado": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False), encoding="utf-8")
    return {"archivos": len(actuales), "fragmentos": len(fragmentos), "nuevos": len(nuevos),
            "segundos": time.monotonic() - inicio, "sin_cambios": False}


# ------------------------------------------------------------------------------------------------ buscar

_VACIAS = set("""a al algo ante con contra cual cuales cuando de del desde donde dos el ella ellas ellos en entre era es esa
ese eso esta este esto fue ha han hasta hay la las le les lo los mas me mi muy no nos o para pero por que quien se si sin
sobre su sus te un una uno unos unas y ya como cuanto donde dónde manejo maneja hace hacen""".split())


def _terminos(texto: str) -> list[str]:
    plano = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")
    # los identificadores se parten (cargar_archivo, cargarArchivo) para que "cargar" y "archivo" cuenten por separado
    plano = re.sub(r"([a-z])([A-Z])", r"\1 \2", plano)
    return [t for t in re.split(r"[^a-z0-9ñ]+", plano) if len(t) >= 3 and t not in _VACIAS]


def _terminos_de_fragmentos(fragmentos: list[dict]) -> list[list[str]]:
    return [_terminos(f"{f['ruta']} {f['titulo']} {f['texto']}") for f in fragmentos]


def _bm25(fragmentos: list[dict], consulta: str, k1: float = 1.4, b: float = 0.75,
          docs: list[list[str]] | None = None) -> np.ndarray:
    """BM25 sobre los fragmentos. `docs` son sus términos ya calculados (se guardan: calcularlos en cada búsqueda
    costaba ~200 ms con 460 fragmentos)."""
    buscados = set(_terminos(consulta))
    puntajes = np.zeros(len(fragmentos), dtype=np.float32)
    if not buscados or not fragmentos:
        return puntajes
    docs = docs if docs is not None else _terminos_de_fragmentos(fragmentos)
    largo_medio = max(1.0, sum(map(len, docs)) / len(docs))
    n = len(docs)
    for t in buscados:
        df = sum(1 for d in docs if t in d)
        if df == 0:
            continue
        idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
        for i, d in enumerate(docs):
            tf = d.count(t)
            if tf:
                puntajes[i] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(d) / largo_medio))
    return puntajes


_cache_indices: dict[str, tuple] = {}  # carpeta -> (firma, vectores, fragmentos, términos)


def _datos(proyecto: Project):
    """(vectores, fragmentos, términos) del índice, leídos del disco solo cuando cambió. None si no existe."""
    carpeta = _carpeta(proyecto)
    try:
        firma = (carpeta / "meta.json").stat().st_mtime_ns
    except OSError:
        return None
    guardado = _cache_indices.get(str(carpeta))
    if guardado and guardado[0] == firma:
        return guardado[1:]
    previo = _cargar(proyecto)
    if previo is None:
        return None
    _, vectores, fragmentos = previo
    _cache_indices[str(carpeta)] = (firma, vectores, fragmentos, _terminos_de_fragmentos(fragmentos))
    return _cache_indices[str(carpeta)][1:]


def parece_identificador(consulta: str) -> bool:
    """True si la consulta es (o contiene) un nombre de código: snake_case, MAYUSCULAS_CON_GUION, camelCase o f()."""
    return bool(re.search(r"[A-Za-z]+_[A-Za-z0-9_]+|\b[a-z]+[A-Z]\w+\b|\w+\(\)", consulta))


def _rangos(puntajes: np.ndarray) -> dict[int, int]:
    """{posición: rango} (0 es el mejor) solo de los que tienen puntaje positivo."""
    orden = np.argsort(-puntajes)
    return {int(i): r for r, i in enumerate(orden) if puntajes[i] > 0}


def buscar(proyecto: Project, consulta: str, k: int = 8, por_archivo: int = 2, minimo: float = 0.18) -> list[Resultado]:
    """Los fragmentos del proyecto más cercanos a la consulta, por significado y por palabras (híbrido por rango).

    Lanza RuntimeError si el índice no existe: hay que construirlo antes con actualizar()."""
    datos = _datos(proyecto)
    if datos is None:
        raise RuntimeError("El proyecto todavía no está indexado.")
    vectores, fragmentos, terminos = datos
    if not fragmentos:
        return []
    similitud = vectores @ _embeber([consulta])[0]
    lexico = _bm25(fragmentos, consulta, docs=terminos)
    r_sem, r_lex = _rangos(np.where(similitud >= minimo, similitud, 0.0)), _rangos(lexico)
    # Un identificador literal (TIEMPO_BUSQUEDA_S, _restart, cargarArchivo) es terreno de las palabras: los vectores
    # no distinguen un nombre de otro parecido. Ahí mandan las palabras; en una pregunta, el significado.
    identificador = parece_identificador(consulta)
    p_sem, p_lex = (1.0, 2.5) if identificador else (1.2, 1.0)
    fusion: dict[int, float] = {}
    for i in set(r_sem) | set(r_lex):
        # fusión por rango recíproco: 60 es la constante clásica
        fusion[i] = p_sem / (60 + r_sem[i]) if i in r_sem else 0.0
        fusion[i] += p_lex / (60 + r_lex[i]) if i in r_lex else 0.0
    if identificador and r_lex:
        # si las palabras tienen un ganador claro, queda primero aunque otro aparezca también entre los vectores
        orden = sorted(r_lex, key=r_lex.get)
        if len(orden) == 1 or lexico[orden[0]] >= 1.25 * lexico[orden[1]]:
            fusion[orden[0]] += 1.0
    for i in fusion:
        # La prosa que describe el sistema (el prompt, agents.md) menciona todo y le ganaba al código que lo hace:
        # para "¿dónde se hace X?" se prefiere, levemente, el código
        if fragmentos[i]["ruta"].lower().endswith((".md", ".markdown", ".txt")):
            fusion[i] *= PESO_DOCUMENTACION
        # Probado y descartado: restarle peso a la cabecera del archivo ("módulo …"). Con 0,85 los conceptos bajaron de
        # 13/14 a 10/14: en un archivo chico la cabecera es casi todo el archivo y es justo la respuesta correcta
    resultados, usados = [], {}
    for i, puntaje in sorted(fusion.items(), key=lambda x: -x[1]):
        f = fragmentos[i]
        if usados.get(f["ruta"], 0) >= por_archivo:
            continue
        usados[f["ruta"]] = usados.get(f["ruta"], 0) + 1
        resultados.append(Resultado(f["ruta"], f["inicio"], f["fin"], f["titulo"], float(similitud[i]), f["texto"]))
        if len(resultados) >= k:
            break
    return resultados


def formatear(resultados: list[Resultado], extracto: int = 260) -> str:
    """Los resultados como texto para el cerebro: ruta, líneas, título y un extracto ya revisado por el filtro."""
    if not resultados:
        return "No encontré nada que se parezca a eso en el proyecto."
    filas = []
    for r in resultados:
        fragmento = filtro.revisar(re.sub(r"\n{2,}", "\n", r.extracto).strip()[:extracto], "archivo").texto
        filas.append(f"{r.ruta}:{r.inicio}-{r.fin}" + (f"  [{r.titulo}]" if r.titulo else "") + f"  (parecido {r.puntaje:.2f})\n"
                     + "\n".join("    " + l for l in fragmento.split("\n")[:5]))
    return "\n".join([f"{len(resultados)} fragmentos relacionados (usá leer_archivo con esas líneas para ver el código):", *filas])


# ------------------------------------------------------------------------------------------------ para el cerebro

MAX_SINCRONICOS = 8  # hasta tantos archivos cambiados se re-indexan en el momento; más, en segundo plano
_hilos: dict[str, threading.Thread] = {}


def _en_segundo_plano(proyecto: Project) -> None:
    """Construye o actualiza el índice en un hilo, una sola vez por proyecto a la vez."""
    clave = str(_carpeta(proyecto))
    hilo = _hilos.get(clave)
    if hilo and hilo.is_alive():
        return

    def trabajo():
        try:
            r = actualizar(proyecto)
            print(f"[semántica] {proyecto.project_id}: {r['fragmentos']} fragmentos, {r['nuevos']} nuevos, "
                  f"{r['segundos']:.0f}s", flush=True)
        except Exception as e:  # noqa: BLE001 — indexar es un extra: nunca puede romper nada
            print(f"[semántica] no pude indexar {proyecto.project_id}: {type(e).__name__}: {e}", flush=True)

    _hilos[clave] = threading.Thread(target=trabajo, daemon=True, name=f"indice-{proyecto.project_id}")
    _hilos[clave].start()


def refrescar_si_existe(proyecto: Project) -> None:
    """Al activar un proyecto que ya tiene índice, se actualiza solo en segundo plano. No crea uno nuevo."""
    if disponible() and _carpeta(proyecto).exists():
        _en_segundo_plano(proyecto)


def para_cerebro(proyecto: Project, consulta: str, k=8) -> str:
    """Lo que devuelve la herramienta buscar_por_significado: resultados, o una frase de qué pasa. Nunca lanza."""
    consulta = (consulta or "").strip()[:400]
    if not consulta:
        return "Falta la consulta."
    if not disponible():
        return "La búsqueda por significado no está instalada. Usá buscar_en_codigo."
    try:
        k = max(1, min(20, int(k)))
    except (TypeError, ValueError):
        k = 8
    hilo = _hilos.get(str(_carpeta(proyecto)))
    if hilo and hilo.is_alive() and not existe(proyecto):
        return ("Estoy indexando este proyecto por primera vez (tarda unos 3 minutos y sigue en segundo plano). "
                "Mientras tanto usá buscar_en_codigo, y probá esta búsqueda más tarde.")
    if not existe(proyecto):
        _en_segundo_plano(proyecto)
        return ("Este proyecto todavía no está indexado: empecé a indexarlo en segundo plano (la primera vez tarda unos "
                "3 minutos). Mientras tanto usá buscar_en_codigo, y probá esta búsqueda más tarde.")
    nota = ""
    try:
        _, _, cambiados, borrados = _pendientes(proyecto)
        if len(cambiados) + len(borrados) > MAX_SINCRONICOS:
            _en_segundo_plano(proyecto)
            nota = "(El índice se está actualizando con cambios recientes: puede faltar algo nuevo.)\n"
        elif cambiados or borrados:
            actualizar(proyecto)
        return nota + formatear(buscar(proyecto, consulta, k))
    except Exception as e:  # noqa: BLE001
        print(f"[semántica] la búsqueda falló: {type(e).__name__}: {e}", flush=True)
        return "No pude buscar por significado ahora. Usá buscar_en_codigo."
