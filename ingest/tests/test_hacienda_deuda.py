"""Deuda viva de los ayuntamientos (Hacienda, Central de Información)."""

from __future__ import annotations

import json

import pytest

from datamaps_ingest.sources import hacienda_deuda as hd


def _doc(filas: list[list[str]]) -> bytes:
    return json.dumps({"filas": filas}).encode("utf-8")


# La forma de 2017: cabecera en la fila 8, repetida debajo con nombres técnicos,
# y la fila TOTAL al final (verificado en vivo el 2026-10-03).
FILAS_2017 = [
    [""] * 8,
    ["Ejercicio", "Código     CC.AA.", "CC.AA.", "Código Provincia", "Provincia",
     "Código Municipio", "Municipio", "Deuda viva    31/12/2017"],
    ["Ejercicio", "cdcdad", "nomcdad010", "cdprov", "nomprov010", "cdcorp", "nomcorp",
     "ImpDeudViva"],
    ["2017", "01", "ANDALUCIA", "04", "ALMERIA", "001", "Abla                 ", "310.037"],
    ["2017", "01", "ANDALUCIA", "04", "ALMERIA", "4", "Albánchez", "0"],
    ["2017", "13", "MADRID", "28", "MADRID", "079", "Madrid", "3482000.5"],
    ["", "", "", "", "", "", "TOTAL", "9999999"],
]


def test_ejercicios_y_urls() -> None:
    assert hd.ejercicio_de("deuda_viva:2025") == 2025
    assert hd.url_de(2010).endswith("deudavivaayuntamientos2010.xls")
    assert set(hd.URLS) == set(range(2010, 2026))
    with pytest.raises(ValueError):
        hd.ejercicio_de("deuda_viva:2009")
    assert hd.es_recurso("deuda_viva:2020") and not hd.es_recurso("2020:13")


def test_parse_lee_la_forma_de_2017() -> None:
    series = {s.codigo_ine: s for s in
              hd.parse(_doc(FILAS_2017), "deuda_viva:2017", nombre="Deuda viva",
                       unidad="miles de euros", minimo=1)}
    # La fila técnica y el TOTAL no son municipios; el código se rellena a 5 cifras.
    assert set(series) == {"04001", "04004", "28079"}
    assert series["28079"].datos[0].valor == 3482000.5
    assert series["28079"].datos[0].periodo == "2017"
    # Un 0 es «sin deuda viva», un dato real.
    assert series["04004"].datos[0].valor == 0.0
    # No choca con las series de presupuesto (CONPREL) de la misma fuente.
    assert series["04001"].cod == "deuda_viva:04001"


def test_un_fichero_casi_vacio_se_rechaza() -> None:
    with pytest.raises(RuntimeError, match="solo 3 municipios"):
        hd.parse(_doc(FILAS_2017), "deuda_viva:2017", nombre="x", unidad="x")
