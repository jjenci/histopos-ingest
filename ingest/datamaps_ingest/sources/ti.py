"""Fuente Transparencia Internacional — Índice de Percepción de la Corrupción (CPI) 2025.

Fichero: ``CPI2025_Results.xlsx`` (images.transparencycdn.org, redirige a files.…; 3 MB).
Hoja ``CPI Timeseries 2012 - 2025``: una fila por país con ``CPI score AAAA``, ``Rank``,
``Sources`` y ``Standard error`` por año. Solo se ingiere la puntuación (0-100). Las ediciones
anteriores a 2012 usan otra escala y no son comparables: el propio fichero empieza en 2012.

LICENCIA: **CC BY-ND 4.0** (términos de transparency.org y pie de la página del CPI 2025,
«salvo que se indique otra cosa»). La cláusula ND prohíbe distribuir material modificado, así
que la fuente se marca ``derivable=false`` (decisión D2 del plan de fase B): los valores se
publican TAL CUAL y la app impide agregarlos, fusionarlos o derivar con ellos. Por eso aquí
no se transforma nada: ni escala, ni redondeo, ni factor.

El libro está en OOXML «Strict» (lo soporta `xlsx.py`). El blob es la transcripción JSON de las
columnas de puntuación, con la procedencia y el sha-256 del `.xlsx` original dentro.
"""

from __future__ import annotations

import json
import re

from ..net import PoliteResponse, PoliteSession
from . import ficheros, xlsx
from .ficheros import AnualSerie

URL = "https://images.transparencycdn.org/images/CPI2025_Results.xlsx"
HOJA = "CPI Timeseries 2012 - 2025"
EDICION = 2025

# Sin distinguir mayúsculas: las columnas de 2012 y 2013 vienen como «CPI Score AAAA».
_SCORE = re.compile(r"^CPI score (\d{4})$", re.IGNORECASE)


def transcribir(filas: list[list[str | None]], *, url: str, sha256: str) -> dict:
    """Recorta la hoja a (país, ISO3, puntuación por año) y comprueba su forma."""
    cab = next((i for i, f in enumerate(filas) if len(f) > 1 and (f[1] or "").strip() == "ISO3"),
               None)
    if cab is None:
        raise RuntimeError(f"CPI: la hoja {HOJA!r} no tiene columna 'ISO3'")
    cabecera = [(c or "").strip() for c in filas[cab]]
    cols = [(int(m[1]), i) for i, c in enumerate(cabecera) if (m := _SCORE.match(c))]
    if not cols or max(a for a, _ in cols) != EDICION:
        raise RuntimeError(f"CPI: columnas de puntuación inesperadas {cabecera[:8]}")
    cols.sort()
    datos = []
    for f in filas[cab + 1:]:
        iso = (f[1] if len(f) > 1 and f[1] else "").strip()
        if len(iso) != 3:
            continue
        datos.append([iso, (f[0] or "").strip(),
                      *[(f[i] if i < len(f) else None) for _, i in cols]])
    return {"url": url, "sha256": sha256, "hoja": HOJA,
            "anyos": [a for a, _ in cols], "filas": datos}


def fetch_datos(session: PoliteSession) -> tuple[str, PoliteResponse, dict]:
    resp = ficheros.descargar_una_vez(session, URL)
    doc = transcribir(xlsx.leer_hoja(resp.content, nombre=HOJA), url=URL,
                      sha256=ficheros.sha256(resp.content))
    blob = ficheros.json_estable(doc)
    return URL, ficheros.sintetica(URL, resp, blob), json.loads(blob)


def parse_datos(
    payload: dict, clave: str = "cpi", *, nombre: str = "", unidad: str = ""
) -> list[AnualSerie]:
    anyos = payload["anyos"]
    series = []
    for iso, pais, *valores in payload["filas"]:
        datos = [ficheros.dato_anual(a, v) for a, t in zip(anyos, valores, strict=False)
                 if (v := ficheros.numero(t)) is not None]
        if datos:
            series.append(
                AnualSerie(cod=f"{clave}.{iso.upper()}",
                           nombre=f"{nombre} · {pais}" if pais else nombre, unidad=unidad,
                           nivel="pais", codigo_ine=iso.upper(), metadata={}, datos=datos)
            )
    return sorted(series, key=lambda s: s.cod)
