"""Fuente BEA — cuentas regionales anuales por estado (``SAGDP1`` y ``SAINC1``).

Ficheros: ``apps.bea.gov/regional/zip/SAGDP.zip`` (10 MB) y ``SAINC.zip`` (17 MB), con un CSV
por tabla y área. Se lee solo ``<TABLA>__ALL_AREAS_<años>.csv`` de la tabla pedida:

  · ``SAGDP1`` (1997-2025): línea 1 = PIB real (millones de dólares encadenados de 2017),
    línea 3 = PIB nominal (millones de dólares corrientes).
  · ``SAINC1`` (1929-2025): línea 1 = renta personal (millones de dólares), línea 2 = población,
    línea 3 = renta personal per cápita (dólares).

La ``serie_externa`` del catálogo es ``<TABLA>.<línea>`` (``SAGDP1.3``).

Rarezas medidas el 2026-10-07 y el 2026-10-18: CSV en latin-1; ``GeoFIPS`` entre comillas y
con un espacio delante (`` "06000"``); huecos ``(NA)``, ``(D)``, ``(NM)``, ``(L)``; filas de
pie («Note:», «Last updated…»); y una URL inexistente devuelve 200 con una página de error,
así que se comprueba que lo descargado sea un zip. Las regiones del BEA (``91000``…) y el
total (``00000``) no están en la tabla de cruce y se descartan.

LICENCIA: sin declaración expresa en el sitio; obra del Gobierno federal (17 U.S.C. §105),
dominio público. Se cita al BEA.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile

from ..net import PoliteResponse, PoliteSession
from . import ficheros
from .estados_eeuu import dato_anual, iso_de_fips, numero, serie

URLS = {
    "SAGDP1": "https://apps.bea.gov/regional/zip/SAGDP.zip",
    "SAINC1": "https://apps.bea.gov/regional/zip/SAINC.zip",
}
#: Líneas que se transcriben de cada tabla (las del catálogo).
LINEAS = {"SAGDP1": {"1", "3"}, "SAINC1": {"1", "2", "3"}}


def _tabla(serie_externa: str) -> tuple[str, str]:
    tabla, _, linea = serie_externa.partition(".")
    if tabla not in URLS or linea not in LINEAS[tabla]:
        raise ValueError(f"BEA: serie {serie_externa!r} desconocida; hay "
                         f"{sorted(f'{t}.{n}' for t, ls in LINEAS.items() for n in ls)}")
    return tabla, linea


def transcribir(content: bytes, tabla: str, *, url: str) -> dict:
    """Del zip, la tabla `tabla` de todas las áreas, recortada a estados y líneas útiles."""
    if not content.startswith(b"PK"):
        raise RuntimeError(f"BEA: {url} no devolvió un zip ({content[:80]!r})")
    zf = zipfile.ZipFile(io.BytesIO(content))
    patron = rf"{tabla}__ALL_AREAS_\d{{4}}_\d{{4}}\.csv"
    miembros = [n for n in zf.namelist() if re.fullmatch(patron, n)]
    if len(miembros) != 1:
        raise RuntimeError(f"BEA: {tabla} sin fichero ALL_AREAS único en {url}: {miembros}")
    filas = list(csv.reader(io.StringIO(zf.read(miembros[0]).decode("latin-1"))))
    cab = [c.strip() for c in filas[0]]
    if cab[:8] != ["GeoFIPS", "GeoName", "Region", "TableName", "LineCode",
                   "IndustryClassification", "Description", "Unit"]:
        raise RuntimeError(f"BEA: cabecera inesperada en {miembros[0]}: {cab[:8]}")
    anyos = [int(c) for c in cab[8:]]
    datos = []
    for f in filas[1:]:
        if len(f) < 8 or (f[3] or "").strip() != tabla or (f[4] or "").strip() not in LINEAS[tabla]:
            continue
        iso = iso_de_fips(f[0])
        if iso is None:
            continue
        datos.append([iso, f[4].strip(), f[7].strip(), *[c.strip() for c in f[8:]]])
    return {"url": url, "sha256": ficheros.sha256(content), "miembro": miembros[0],
            "anyos": anyos, "filas": sorted(datos)}


def fetch_datos(session: PoliteSession, serie_externa: str) -> tuple[str, PoliteResponse, dict]:
    tabla, _ = _tabla(serie_externa)
    url = URLS[tabla]
    resp = ficheros.descargar_una_vez(session, url)
    blob = ficheros.json_estable(transcribir(resp.content, tabla, url=url))
    return url, ficheros.sintetica(url, resp, blob), json.loads(blob)


def parse_datos(payload: dict, serie_externa: str, *, nombre: str = "", unidad: str = ""):
    tabla, linea = _tabla(serie_externa)
    if not payload["miembro"].startswith(f"{tabla}__"):
        raise RuntimeError(f"BEA: el blob es de {payload['miembro']}, no de {tabla}")
    series = []
    for iso, lin, _unidad, *valores in payload["filas"]:
        if lin != linea:
            continue
        datos = [dato_anual(a, v) for a, t in zip(payload["anyos"], valores, strict=False)
                 if (v := numero(t)) is not None]
        if datos:
            series.append(serie(serie_externa, iso, datos, nombre=nombre, unidad=unidad))
    return sorted(series, key=lambda s: s.cod)
