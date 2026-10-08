"""Documentos (PDF, Word, Excel, CSV): se leen en esta PC y a la IA solo le llegan los fragmentos que responden.

Subir un documento no manda nada a ningún servicio: el texto se extrae acá —los PDF escaneados, páginas sin texto,
pasan por el mismo OCR local que las imágenes— y queda en la sesión. Cuando hay una pregunta, `relevantes()` elige los
fragmentos que más se parecen (sin modelos ni dependencias: un puntaje por términos compartidos) y solo esos van a la
IA, ya revisados por el filtro de seguridad. Un documento de 40 páginas no se convierte en 15.000 fichas por pregunta.

Librerías: pypdfium2 (PDF: texto y páginas como imagen), python-docx (Word), openpyxl (Excel), csv. Ninguna ejecuta
nada del archivo: ni macros, ni JavaScript de un PDF, ni fórmulas (Excel se lee con los valores ya calculados).
Los archivos de Office son ZIP: se mira cuánto pesarían descomprimidos antes de abrirlos (bombas).
"""
from __future__ import annotations

import asyncio
import csv
import io
import math
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import vision

FORMATOS = {".pdf", ".docx", ".xlsx", ".csv"}
MAX_BYTES = 15 * 1024 * 1024
MAX_DESCOMPRIMIDO = 120 * 1024 * 1024  # un .docx/.xlsx es un ZIP: pesaría esto abierto como máximo
MAX_ENTRADAS_ZIP = 5000
MAX_PAGINAS = 60  # páginas de un PDF de las que se extrae texto
MAX_PIXELES_OCR = 40_000_000  # una página de PDF declarada enorme no se renderiza
MAX_PAGINAS_OCR = 8  # páginas escaneadas que se leen con OCR (~1,5 s cada una)
MAX_HOJAS, MAX_FILAS, MAX_COLUMNAS = 12, 300, 30
MAX_CARACTERES = 60_000  # lo que se guarda por documento en la sesión

# Palabras que no distinguen un fragmento de otro cuando se busca por términos
_VACIAS = set("""a al algo ante con contra cual cuales cuando de del desde donde dos el ella ellas ellos en entre era
eran es esa esas ese eso esos esta estan estas este esto estos fue ha han hasta hay la las le les lo los mas me mi mis
muy nada ni no nos nosotros o os otra otro para pero por porque que quien quienes se sea ser si sin sobre su sus tambien
te ti tu tus un una uno unos unas y ya yo dice dicen documento archivo pdf word excel hoja pagina decime contame
explicame resumi resumen resumime trata tratan habla hablan contiene contienen tema temas principal principales puntos
clave claves importante importantes breve brevemente general generales cuanto cuanta cuantos cuantas como""".split())


@dataclass
class Documento:
    ok: bool
    nombre: str = ""
    tipo: str = ""
    texto: str = ""
    paginas: int = 0  # páginas (PDF), hojas (Excel) o 0
    notas: list[str] = field(default_factory=list)  # avisos hablables: "leí 8 de 20 páginas escaneadas"
    error: str = ""  # una frase hablable


def _normalizar(texto: str) -> str:
    plano = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^\w\s]", " ", plano)


def _revisar_zip(ruta: Path) -> None:
    """Rechaza un Office que descomprimido pesaría de más (zip bomb). Lanza ValueError con una frase hablable."""
    try:
        with zipfile.ZipFile(ruta) as z:
            info = z.infolist()
    except zipfile.BadZipFile:
        raise ValueError("Ese archivo está dañado o no es un documento de Office.")
    if len(info) > MAX_ENTRADAS_ZIP or sum(i.file_size for i in info) > MAX_DESCOMPRIMIDO:
        raise ValueError("Ese documento es demasiado grande para abrirlo.")


def _pdf(ruta: Path) -> tuple[str, int, list[str]]:
    import pypdfium2 as pdfium
    try:
        pdf = pdfium.PdfDocument(str(ruta))
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise ValueError("Ese PDF está protegido con contraseña: no puedo abrirlo.")
        raise ValueError("No pude abrir ese PDF: parece dañado.")
    try:
        total = len(pdf)
        leidas = min(total, MAX_PAGINAS)
        paginas: list[str] = []
        for i in range(leidas):
            pagina = pdf[i]
            try:
                paginas.append((pagina.get_textpage().get_text_bounded() or "").strip())
            finally:
                pagina.close()
        notas: list[str] = []
        if total > leidas:
            notas.append(f"Leí las primeras {leidas} de {total} páginas.")
        sin_texto = [i for i, t in enumerate(paginas) if len(t) < 20]  # escaneadas: son una imagen, no tienen texto
        hechas = 0
        for i in sin_texto[:MAX_PAGINAS_OCR]:
            pagina = pdf[i]
            try:
                ancho, alto = pagina.get_size()
                if ancho * alto * 4 > MAX_PIXELES_OCR:  # scale=2 multiplica por cuatro la superficie
                    continue
                imagen = pagina.render(scale=2).to_pil()  # ~144 ppp: alcanza para el OCR y no pesa
            finally:
                pagina.close()
            lectura = vision.leer_imagen_sync(imagen)
            if lectura.ok and lectura.texto:
                paginas[i] = lectura.texto
                hechas += 1
        if sin_texto:
            notas.append(f"{hechas} de {len(sin_texto)} páginas eran imágenes y las leí con OCR"
                         + (f" (el tope son {MAX_PAGINAS_OCR})." if len(sin_texto) > MAX_PAGINAS_OCR else "."))
        texto = "\n\n".join(f"[Página {i + 1}]\n{t}" for i, t in enumerate(paginas) if t)
        return texto, total, notas
    finally:
        pdf.close()


def _docx(ruta: Path) -> str:
    _revisar_zip(ruta)
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    try:
        documento = docx.Document(str(ruta))
    except Exception:  # noqa: BLE001 — un .docx roto lanza de todo
        raise ValueError("No pude abrir ese documento de Word: parece dañado.")
    partes: list[str] = []
    for hijo in documento.element.body.iterchildren():  # en orden: párrafos y tablas como aparecen en la hoja
        if hijo.tag.endswith("}p"):
            if (t := Paragraph(hijo, documento).text.strip()):
                partes.append(t)
        elif hijo.tag.endswith("}tbl"):
            for fila in Table(hijo, documento).rows:
                celdas = []
                for c in fila.cells:
                    if (t := c.text.strip().replace("\n", " ")) and (not celdas or celdas[-1] != t):  # celdas combinadas
                        celdas.append(t)
                if celdas:
                    partes.append(" | ".join(celdas))
    return "\n".join(partes)


def _xlsx(ruta: Path) -> tuple[str, int, list[str]]:
    _revisar_zip(ruta)
    import openpyxl
    try:  # data_only: los valores ya calculados; ninguna fórmula se evalúa. read_only: no carga todo en memoria
        libro = openpyxl.load_workbook(str(ruta), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        raise ValueError("No pude abrir esa planilla de Excel: parece dañada.")
    try:
        notas: list[str] = []
        hojas = libro.worksheets
        if len(hojas) > MAX_HOJAS:
            notas.append(f"Leí las primeras {MAX_HOJAS} de {len(hojas)} hojas.")
        partes = []
        for hoja in hojas[:MAX_HOJAS]:
            filas = []
            for n, fila in enumerate(hoja.iter_rows(values_only=True), 1):
                if n > MAX_FILAS:
                    notas.append(f"De la hoja «{hoja.title}» leí las primeras {MAX_FILAS} filas.")
                    break
                valores = ["" if v is None else str(v).strip() for v in fila[:MAX_COLUMNAS]]
                if any(valores):
                    filas.append(" | ".join(valores).rstrip(" |"))
            if filas:
                partes.append(f"## Hoja: {hoja.title}\n" + "\n".join(filas))
        return "\n\n".join(partes), len(hojas), notas
    finally:
        libro.close()


def _csv(ruta: Path) -> tuple[str, list[str]]:
    crudo = ruta.read_bytes()
    texto = None
    for codificacion in ("utf-8-sig", "cp1252"):  # Excel en español guarda en cp1252
        try:
            texto = crudo.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    if texto is None:
        raise ValueError("No pude leer ese CSV: no reconozco su codificación.")
    try:
        dialecto = csv.Sniffer().sniff(texto[:4096], delimiters=",;\t|")
    except csv.Error:
        dialecto = csv.excel
    filas, notas = [], []
    for n, fila in enumerate(csv.reader(io.StringIO(texto), dialecto), 1):
        if n > MAX_FILAS:
            notas.append(f"Leí las primeras {MAX_FILAS} filas.")
            break
        valores = [v.strip() for v in fila[:MAX_COLUMNAS]]
        if any(valores):
            filas.append(" | ".join(valores).rstrip(" |"))
    return "\n".join(filas), notas


def extraer_sync(ruta: str | Path, nombre: str = "") -> Documento:
    """Extrae el texto de un documento. Nunca lanza: si no se puede, `error` dice por qué en una frase."""
    ruta = Path(ruta)
    nombre = (nombre or ruta.name).strip()[:80]
    tipo = ruta.suffix.lower() or Path(nombre).suffix.lower()
    try:
        if tipo not in FORMATOS:
            raise ValueError("Ese tipo de archivo no lo leo: acepto PDF, Word (.docx), Excel (.xlsx) y CSV.")
        if not ruta.is_file():
            raise ValueError("No encontré el archivo.")
        if ruta.stat().st_size > MAX_BYTES:
            raise ValueError("El archivo pesa demasiado: el máximo son 15 megas.")
        paginas, notas = 0, []
        if tipo == ".pdf":
            texto, paginas, notas = _pdf(ruta)
        elif tipo == ".docx":
            texto = _docx(ruta)
        elif tipo == ".xlsx":
            texto, paginas, notas = _xlsx(ruta)
        else:
            texto, notas = _csv(ruta)
    except ValueError as e:
        return Documento(False, nombre, tipo, error=str(e))
    except Exception as exc:  # noqa: BLE001 — nunca un error técnico al dueño
        print(f"[documento] {nombre!r}: {type(exc).__name__}: {exc}", flush=True)
        return Documento(False, nombre, tipo, error="No pude leer ese documento.")
    texto = texto.strip()
    if not texto:
        return Documento(False, nombre, tipo, error="Abrí el documento pero no encontré texto para leer.")
    if len(texto) > MAX_CARACTERES:
        texto = texto[:MAX_CARACTERES]
        notas.append("Es muy largo: me quedé con el principio.")
    return Documento(True, nombre, tipo, texto, paginas, notas)


async def extraer(ruta: str | Path, nombre: str = "") -> Documento:
    """Extrae el texto sin trabar el micrófono (es CPU y disco: va en un hilo). Nunca lanza."""
    return await asyncio.to_thread(extraer_sync, ruta, nombre)


# ---------------------------------------------------------------------------- qué parte le llega a la IA

def _fragmentos(texto: str, tam: int = 900) -> list[str]:
    """El texto en trozos de ~`tam` caracteres que respetan los párrafos."""
    trozos, actual = [], ""
    for parrafo in re.split(r"\n\s*\n|\n(?=\[Página|## Hoja)", texto):
        parrafo = parrafo.strip()
        if not parrafo:
            continue
        while len(parrafo) > tam * 1.5:  # un párrafo gigante (una planilla) se parte por líneas o por tamaño
            corte = parrafo.rfind("\n", 0, tam)
            corte = corte if corte > tam // 3 else tam
            trozos.append(parrafo[:corte].strip())
            parrafo = parrafo[corte:].strip()
        if actual and len(actual) + len(parrafo) > tam:
            trozos.append(actual)
            actual = ""
        actual = f"{actual}\n{parrafo}".strip() if actual else parrafo
    if actual:
        trozos.append(actual)
    return trozos


def _terminos(texto: str) -> list[str]:
    return [p for p in _normalizar(texto).split() if len(p) >= 3 and p not in _VACIAS]


UMBRAL_SIMILITUD = 0.30  # medido: lo que responde la pregunta da 0.38-0.64; lo que no habla de eso, 0.05 o menos
RELATIVO_SIMILITUD = 0.75  # y se queda con lo que llega al 75 % del mejor, para no arrastrar fragmentos flojos


def indexar_sync(texto: str) -> dict | None:
    """Los vectores de los fragmentos del documento (en esta PC, dolores/semantica.py), para elegir por significado.

    None si no hay con qué calcularlos: `relevantes` sigue funcionando solo con palabras. Tarda unos segundos por
    cada 30 fragmentos, así que se llama en segundo plano al subir el documento, no al preguntar."""
    from . import semantica
    fragmentos = _fragmentos(texto)
    if not fragmentos or not semantica.disponible():
        return None
    try:
        return {"fragmentos": fragmentos, "vectores": semantica._embeber(fragmentos)}
    except Exception:  # noqa: BLE001 — sin modelo descargado o sin memoria: queda la búsqueda por palabras
        return None


def _por_significado(indice: dict, pregunta: str) -> dict[int, float]:
    """{posición del fragmento: similitud} de los que responden la pregunta (vacío si ninguno)."""
    from . import semantica
    try:
        sim = indice["vectores"] @ semantica._embeber([pregunta])[0]
    except Exception:  # noqa: BLE001
        return {}
    mejor = float(sim.max()) if len(sim) else 0.0
    if mejor < UMBRAL_SIMILITUD:
        return {}
    corte = max(UMBRAL_SIMILITUD, mejor * RELATIVO_SIMILITUD)
    return {int(i): float(sim[i]) for i in range(len(sim)) if sim[i] >= corte}


def relevantes(texto: str, pregunta: str, presupuesto: int = 3000, indice: dict | None = None) -> list[str]:
    """Los fragmentos del documento que más se parecen a la pregunta, en el orden en que aparecen, hasta `presupuesto`
    caracteres. Puntaje por términos compartidos con peso por rareza (como BM25, sin su afinación) y, si hay
    `indice` (ver indexar_sync), también por significado: se fusionan por rango, así una paráfrasis sin ninguna
    palabra en común igual encuentra su fragmento. Una pregunta general ("de qué trata") sin términos propios
    devuelve el comienzo. Si ni las palabras ni el significado encuentran nada, no devuelve nada: ese documento no
    habla de eso."""
    fragmentos = _fragmentos(texto)
    if not fragmentos:
        return []
    buscados = set(_terminos(pregunta))
    if not buscados:
        elegidos, usados = [], 0
        for f in fragmentos:
            if usados + len(f) > presupuesto and elegidos:
                break
            elegidos.append(f)
            usados += len(f)
        return elegidos
    tokens = [_terminos(f) for f in fragmentos]
    n = len(fragmentos)
    df = {t: sum(1 for toks in tokens if t in toks) for t in buscados}
    puntajes = []
    for i, toks in enumerate(tokens):
        p = sum((1 + math.log(toks.count(t))) * math.log(1 + n / (1 + df[t])) for t in buscados if t in toks)
        puntajes.append((p, i))
    lexico = [i for p, i in sorted(puntajes, reverse=True) if p > 0]
    significado = []
    if indice and len(indice.get("fragmentos", ())) == n:
        sim = _por_significado(indice, pregunta)
        significado = sorted(sim, key=lambda i: -sim[i])
    # fusión por rango recíproco: lo que las dos búsquedas ponen arriba va primero
    fusion: dict[int, float] = {}
    for lista in (lexico, significado):
        for rango, i in enumerate(lista):
            fusion[i] = fusion.get(i, 0.0) + 1 / (60 + rango)
    elegidos_idx, usados = [], 0
    for i in sorted(fusion, key=lambda j: -fusion[j]):
        if usados + len(fragmentos[i]) > presupuesto and elegidos_idx:
            continue
        elegidos_idx.append(i)
        usados += len(fragmentos[i])
    return [fragmentos[i] for i in sorted(elegidos_idx)]
