"""Fuente WIPO — Global Innovation Index 2025 (solo las filas CALCULADAS por la WIPO).

Fichero: ``https://www.wipo.int/gii-ranking/data/model_2025.csv`` (el explorador de datos del
GII sirve la edición anterior como ``model_2025.csv``; 1,3 MB, una fila por economía e
``INDEX``/``CODE`` del modelo). Licencia **CC BY 4.0** con atribución a la WIPO (página de
copyright de la edición 2025).

El fichero mezcla dos cosas con licencia distinta de hecho:

  · filas del ÍNDICE, de los sub-índices y de los pilares: las calcula la WIPO a partir de los
    indicadores (``CODE`` = ``Index``, ``Inputs``…);
  · filas de INDICADOR (~100 códigos: ``AppCrea``, ``BrandVal``, ``GovEff``…): son datos de
    terceros (Banco Mundial, UIT, OMPI, QS, Brand Finance…) que la WIPO solo recopila.

Solo se publican las primeras, y se quedan solo ellas en el blob: ``recortar`` descarta el
resto ANTES de guardar. Hoy se ingiere únicamente ``Index`` (puntuación global 0-100).
"""

from __future__ import annotations

import csv
import io

from ..net import PoliteResponse, PoliteSession
from . import ficheros
from .ficheros import AnualSerie

URL = "https://www.wipo.int/gii-ranking/data/model_2025.csv"
EDICION = 2025

# `CODE` de las filas calculadas por la WIPO que se conservan.
CODIGOS_CALCULADOS = ("Index",)

CABECERA = ("GIIYR", "INDEX", "CODE", "ISO3", "SCORE", "RANK")


def recortar(texto: str) -> str:
    """Deja solo las filas de `CODIGOS_CALCULADOS` y las columnas de `CABECERA`."""
    lector = csv.DictReader(io.StringIO(texto.lstrip("﻿")))
    faltan = [c for c in CABECERA if c not in (lector.fieldnames or [])]
    if faltan:
        raise RuntimeError(f"WIPO GII: al fichero le faltan las columnas {faltan}")
    salida = io.StringIO()
    w = csv.writer(salida, lineterminator="\n")
    w.writerow(CABECERA)
    n = 0
    for f in lector:
        if f["CODE"] not in CODIGOS_CALCULADOS:
            continue
        if f["GIIYR"] != str(EDICION):
            raise RuntimeError(
                f"WIPO GII: fila de la edición {f['GIIYR']!r}, se esperaba {EDICION}")
        w.writerow([f[c] for c in CABECERA])
        n += 1
    if n < 100:
        raise RuntimeError(f"WIPO GII: solo {n} filas calculadas; captura incompleta")
    return salida.getvalue()


def fetch_datos(session: PoliteSession) -> tuple[str, PoliteResponse, str]:
    resp = ficheros.descargar_una_vez(session, URL)
    texto = recortar(resp.content.decode("utf-8"))
    return URL, ficheros.sintetica(URL, resp, texto.encode("utf-8")), texto


def parse_datos(
    payload: str, code: str, *, nombre: str = "", unidad: str = ""
) -> list[AnualSerie]:
    """Una serie por economía con la puntuación (`SCORE`) del `CODE` pedido."""
    series = []
    for f in csv.DictReader(io.StringIO(payload)):
        if f["CODE"] != code:
            continue
        valor = ficheros.numero(f["SCORE"])
        iso = f["ISO3"].strip().upper()
        if valor is None or not iso:
            continue
        series.append(
            AnualSerie(cod=f"{code}.{iso}", nombre=nombre, unidad=unidad, nivel="pais",
                       codigo_ine=iso, metadata={},
                       datos=[ficheros.dato_anual(int(f["GIIYR"]), valor)])
        )
    return sorted(series, key=lambda s: s.cod)
