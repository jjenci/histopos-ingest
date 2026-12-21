"""Fuente CDC / NCHS — tasas de nupcialidad y de divorcio por estado (NVSS).

Ficheros (uno por tasa, ~20 kB):
``www.cdc.gov/nchs/data/dvs/marriage-divorce/state-{marriage,divorce}-rates-90-95-00-23.xlsx``.
Una hoja con una fila por estado y una columna por año: 1990, 1995 y 1999-2023, del más
reciente al más antiguo. Tasa por 1.000 habitantes, por estado de OCURRENCIA (no de
residencia: Nevada sale con 26 por mil). El nombre del fichero lleva el último año: cuando el
CDC publique 2024 cambiará de URL y la ingesta fallará a la vista, no en silencio.

Rarezas: ``---`` = sin dato (130 huecos de divorcios: California, Hawái, Indiana, Minnesota y
Nuevo México no los publican); nombres con llamada de nota («California 1»); decimales en
coma flotante cruda (``4.9000000000000004``), que ``float`` deja como 4.9.

User-Agent: el CDC devuelve 403 al UA genérico ``datamaps-ingest/1.0 (contacto)`` a veces y
200 al de la ingesta (con URL del proyecto), medido el 2026-10-18.

LICENCIA: dominio público (NCHS, «may be reproduced without permission»), con cita.
"""

from __future__ import annotations

import json
import re

from ..net import PoliteResponse, PoliteSession
from . import ficheros, xlsx
from .estados_eeuu import dato_anual, iso_de_nombre, numero, serie

URL = "https://www.cdc.gov/nchs/data/dvs/marriage-divorce/state-{tasa}-rates-90-95-00-23.xlsx"
TASAS = ("marriage", "divorce")


def _url(tasa: str) -> str:
    if tasa not in TASAS:
        raise ValueError(f"CDC NCHS: tasa {tasa!r} desconocida; hay {TASAS}")
    return URL.format(tasa=tasa)


def transcribir(filas: list[list[str | None]], *, url: str, sha256: str) -> dict:
    """Recorta la hoja a (ISO, valores por año) y comprueba su forma."""
    cab = next((i for i, f in enumerate(filas)
                if sum(1 for c in f[1:] if re.fullmatch(r"\d{4}", (c or "").strip())) >= 20), None)
    if cab is None:
        raise RuntimeError(f"CDC NCHS: {url} sin fila de años")
    cols = [(int(c.strip()), i) for i, c in enumerate(filas[cab])
            if i > 0 and re.fullmatch(r"\d{4}", (c or "").strip())]
    datos = []
    for f in filas[cab + 1:]:
        iso = iso_de_nombre(f[0] if f else None)
        if iso is None:
            continue
        datos.append([iso, *[(f[i] if i < len(f) else None) for _, i in cols]])
    if len(datos) != 51:
        raise RuntimeError(f"CDC NCHS: {url} trae {len(datos)} estados, se esperaban 51")
    return {"url": url, "sha256": sha256, "anyos": [a for a, _ in cols], "filas": sorted(datos)}


def fetch_datos(session: PoliteSession, tasa: str) -> tuple[str, PoliteResponse, dict]:
    url = _url(tasa)
    resp = ficheros.descargar_una_vez(session, url)
    doc = transcribir(xlsx.leer_hoja(resp.content, indice=0), url=url,
                      sha256=ficheros.sha256(resp.content))
    blob = ficheros.json_estable(doc)
    return url, ficheros.sintetica(url, resp, blob), json.loads(blob)


def parse_datos(payload: dict, tasa: str, *, nombre: str = "", unidad: str = ""):
    if payload["url"] != _url(tasa):
        raise RuntimeError(f"CDC NCHS: el blob es de {payload['url']}, no de la tasa {tasa!r}")
    series = []
    for iso, *valores in payload["filas"]:
        datos = [dato_anual(a, v) for a, t in zip(payload["anyos"], valores, strict=False)
                 if (v := numero(t)) is not None]
        if datos:
            series.append(serie(tasa, iso, datos, nombre=nombre, unidad=unidad))
    return sorted(series, key=lambda s: s.cod)
