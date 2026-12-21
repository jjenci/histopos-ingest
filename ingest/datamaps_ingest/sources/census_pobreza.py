"""Fuente Census Bureau — tasa de pobreza por estado (CPS ASEC, tabla histórica 19).

Fichero:
``www2.census.gov/programs-surveys/cps/tables/time-series/historical-poverty-people/hstpov19.xlsx``
(90 kB). **``hstpov19``, no ``hstpov21``**: la 21 son medias de tres años. Una sola hoja con 48
bloques anuales 1980-2025, del más reciente al más antiguo: rótulo del año (``2024 (2)``, con
llamada de nota), cabecera (``State``, ``Total population``, ``Number in poverty``, ``Margin of
error``, ``Percent in poverty``, ``Margin of error``) y 51 filas. Se ingiere el porcentaje.

DOS AÑOS REPETIDOS: 2017 y 2013 salen dos veces, con dos metodologías. El primer bloque de cada
uno es el comparable con los años posteriores —2017 (4): sistema de proceso actualizado; 2013
(5): preguntas de renta rediseñadas— y el segundo, con los anteriores. Se queda el PRIMERO.

El margen de error al 90 % no se guarda: la tubería aún no escribe ``valor_ic_*``.

LICENCIA: sin declaración expresa; obra del Gobierno federal (17 U.S.C. §105), dominio
público (clasificación ``inferida``). Se cita al Census Bureau.
"""

from __future__ import annotations

import json
import re

from ..net import PoliteResponse, PoliteSession
from . import ficheros, xlsx
from .estados_eeuu import dato_anual, iso_de_nombre, numero, serie

URL = ("https://www2.census.gov/programs-surveys/cps/tables/time-series/"
       "historical-poverty-people/hstpov19.xlsx")
COLUMNAS = {"pct": "Percent in poverty"}
_ANYO = re.compile(r"^(\d{4})(\s*\(\d+\))?$")


def transcribir(filas: list[list[str | None]], *, url: str, sha256: str) -> dict:
    """{año: {ISO: porcentaje}} con el PRIMER bloque de cada año."""
    por_anyo: dict[str, dict[str, str | None]] = {}
    anyo: str | None = None
    col: int | None = None
    for f in filas:
        c0 = (f[0] if f else None) or ""
        m = _ANYO.match(c0.strip())
        if m and (len(f) < 2 or not any(f[1:])):
            anyo, col = m[1], None
            continue
        if c0.strip() == "State":
            cab = [(c or "").strip() for c in f]
            if COLUMNAS["pct"] not in cab:
                raise RuntimeError(f"Census hstpov19: cabecera sin {COLUMNAS['pct']!r}: {cab}")
            col = cab.index(COLUMNAS["pct"])
            continue
        iso = iso_de_nombre(c0)
        if anyo is None or col is None or iso is None:
            continue
        # `setdefault` sin pisar: el segundo bloque de 2013 y 2017 (otra metodología) no entra.
        por_anyo.setdefault(anyo, {}).setdefault(iso, f[col] if col < len(f) else None)
    if len(por_anyo) < 45 or any(len(b) != 51 for b in por_anyo.values()):
        raise RuntimeError(f"Census hstpov19: forma inesperada ({len(por_anyo)} años; "
                           f"{ {a: len(b) for a, b in por_anyo.items() if len(b) != 51} })")
    return {"url": url, "sha256": sha256, "columna": COLUMNAS["pct"],
            "anyos": dict(sorted(por_anyo.items()))}


def fetch_datos(session: PoliteSession) -> tuple[str, PoliteResponse, dict]:
    resp = ficheros.descargar_una_vez(session, URL)
    doc = transcribir(xlsx.leer_hoja(resp.content, indice=0), url=URL,
                      sha256=ficheros.sha256(resp.content))
    blob = ficheros.json_estable(doc)
    return URL, ficheros.sintetica(URL, resp, blob), json.loads(blob)


def parse_datos(payload: dict, columna: str = "pct", *, nombre: str = "", unidad: str = ""):
    if COLUMNAS.get(columna) != payload.get("columna"):
        raise RuntimeError(f"Census hstpov19: columna {columna!r} no está en el blob")
    por_iso: dict[str, list] = {}
    for anyo, bloque in payload["anyos"].items():
        for iso, texto in bloque.items():
            v = numero(texto)
            if v is not None:
                por_iso.setdefault(iso, []).append(dato_anual(int(anyo), v))
    return sorted((serie(f"hstpov19_{columna}", iso, datos, nombre=nombre, unidad=unidad)
                   for iso, datos in por_iso.items()), key=lambda s: s.cod)
