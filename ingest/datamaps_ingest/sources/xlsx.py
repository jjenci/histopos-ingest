"""Lector mínimo de hojas `.xlsx` (OOXML), sin dependencias nuevas.

Un `.xlsx` es un ZIP de XML: leer una hoja son unas pocas líneas de `zipfile` +
`ElementTree`, así que no hace falta añadir `openpyxl` al proyecto por esto.
Nació en `sources/maddison.py` para leer una única hoja por nombre; lo usa
también `sources/hacienda.py`, que necesita la hoja por **posición** (el último
CCAA del fichero cambia de nombre en cada descarga) — de ahí que
`leer_hoja` acepte `nombre` o `indice`, y no solo lo primero.
"""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

# OOXML "Strict" (Excel → «Libro de Excel estricto», lo que usa p. ej. el CPI de
# Transparencia Internacional) declara otros espacios de nombres para exactamente las
# mismas etiquetas. Se reescriben a los de la variante «Transitional» antes de parsear.
_STRICT = {
    b"http://purl.oclc.org/ooxml/spreadsheetml/main":
        b"http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    b"http://purl.oclc.org/ooxml/officeDocument/relationships":
        b"http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def _xml(z: zipfile.ZipFile, ruta: str) -> ET.Element:
    """Lee una parte del libro como XML, aceptando la variante Strict."""
    datos = z.read(ruta)
    for estricto, transicional in _STRICT.items():
        datos = datos.replace(estricto, transicional)
    return ET.fromstring(datos)


def indice_columna(ref: str) -> int:
    """`'A1'` → 0, `'F131145'` → 5. Traduce la referencia de celda a índice.

    Se usa el atributo `r` de cada celda en vez de contar celdas en orden porque
    **Excel omite las celdas vacías**: una fila sin dato en una columna correría
    las siguientes sin que nada lo delate.
    """
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + (ord(ch.upper()) - ord("A") + 1)
    return n - 1


def nombres_hojas(content: bytes) -> list[str]:
    """Nombres de las hojas del libro, en el orden en que las declara."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        libro = _xml(z, "xl/workbook.xml")
        return [h.get("name") or "" for h in libro.iter(f"{NS}sheet")]


def _ruta_de_hoja(z: zipfile.ZipFile, *, nombre: str | None, indice: int | None) -> str:
    """Ruta interna de la hoja pedida (el orden de los ficheros del ZIP no la da)."""
    libro = _xml(z, "xl/workbook.xml")
    hojas = list(libro.iter(f"{NS}sheet"))
    if nombre is not None:
        hoja = next((h for h in hojas if h.get("name") == nombre), None)
        if hoja is None:
            disponibles = [h.get("name") for h in hojas]
            raise RuntimeError(f"xlsx: el libro no tiene la hoja {nombre!r}; hay {disponibles}")
    else:
        if indice is None or not 0 <= indice < len(hojas):
            raise RuntimeError(
                f"xlsx: índice de hoja {indice!r} fuera de rango (el libro tiene {len(hojas)})"
            )
        hoja = hojas[indice]

    rid = hoja.get(f"{NS_REL}id")
    rels = _xml(z, "xl/_rels/workbook.xml.rels")
    for rel in rels:
        if rel.get("Id") == rid:
            destino = rel.get("Target") or ""
            return destino if destino.startswith("xl/") else f"xl/{destino.lstrip('/')}"
    raise RuntimeError(f"xlsx: relación {rid!r} sin destino para la hoja {hoja.get('name')!r}")


def leer_hoja(
    content: bytes, *, nombre: str | None = None, indice: int | None = None
) -> list[list[str | None]]:
    """Devuelve las filas de una hoja como listas de texto (`None` = celda vacía).

    Exactamente uno de `nombre`/`indice` debe indicarse. No interpreta tipos:
    los números se devuelven como texto y es el parser de cada fuente quien
    decide qué es un año, un código o un valor.
    """
    if (nombre is None) == (indice is None):
        raise ValueError("xlsx.leer_hoja: pasa exactamente uno de `nombre` o `indice`")

    with zipfile.ZipFile(io.BytesIO(content)) as z:
        compartidas: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            compartidas = [
                "".join(t.text or "" for t in si.iter(f"{NS}t"))
                for si in _xml(z, "xl/sharedStrings.xml")
            ]
        ruta = _ruta_de_hoja(z, nombre=nombre, indice=indice)
        hoja = _xml(z, ruta)

    filas: list[list[str | None]] = []
    datos = hoja.find(f"{NS}sheetData")
    for fila in datos if datos is not None else []:
        celdas: list[str | None] = []
        for celda in fila:
            idx = indice_columna(celda.get("r") or "A1")
            while len(celdas) <= idx:
                celdas.append(None)
            tipo = celda.get("t")
            v = celda.find(f"{NS}v")
            if tipo == "s" and v is not None and v.text is not None:
                celdas[idx] = compartidas[int(v.text)]
            elif tipo == "inlineStr":
                el = celda.find(f"{NS}is")
                celdas[idx] = (
                    "".join(t.text or "" for t in el.iter(f"{NS}t")) if el is not None else None
                )
            else:
                celdas[idx] = v.text if v is not None else None
        filas.append(celdas)
    return filas
