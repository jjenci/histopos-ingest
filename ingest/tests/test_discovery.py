"""Tests del descubrimiento de catálogo (S0) y su volcado a CSV de propuesta."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from datamaps_ingest.pipeline import DiscoveredSeries, write_discovery_csv
from datamaps_ingest.sources import imf

PAYLOAD = {
    "api": {"version": "1"},
    "indicators": {
        # Suciedad real de la fuente: label con salto de línea sobrante,
        # description multilínea y una entrada sin `unit`.
        "NGDPDPC": {
            "label": "GDP per capita, current prices\n",
            "description": "Gross domestic product per\n  capita, current prices.",
            "source": "World Economic Outlook (April 2026)",
            "unit": "U.S. dollars",
            "dataset": "WEO",
            "last-modified": "2026-04-08 16:07:35",
        },
        "NGDPD": {
            "label": "GDP, current prices",
            "description": "Total value at current prices.",
            "source": "World Economic Outlook (April 2026)",
            "unit": "Billions of U.S. dollars",
            "dataset": "WEO",
            "last-modified": "2026-04-08 16:07:35",
        },
        "SIN_UNIT": {
            "label": "Algo sin unidad",
            "description": "Entrada con unit nulo.",
            "source": "African Regional Economic Outlook",
            "unit": None,
            "dataset": "AFRREO",
            "last-modified": "",
        },
        "": {"label": "clave vacía"},          # se ignora
        "MALA": "no es un objeto",              # se ignora
    },
}


def test_parse_indicators_sanea_label_y_descripcion() -> None:
    por_codigo = {i.codigo: i for i in imf.parse_indicators(PAYLOAD)}
    assert por_codigo["NGDPDPC"].label == "GDP per capita, current prices"  # sin \n
    assert "\n" not in por_codigo["NGDPDPC"].description
    assert por_codigo["NGDPDPC"].description == (
        "Gross domestic product per capita, current prices."
    )


def test_parse_indicators_tolera_unit_nulo_y_entradas_invalidas() -> None:
    indicadores = imf.parse_indicators(PAYLOAD)
    codigos = {i.codigo for i in indicadores}
    assert codigos == {"NGDPD", "NGDPDPC", "SIN_UNIT"}  # clave vacía y no-dict fuera
    assert {i.codigo: i.unidad_fuente for i in indicadores}["SIN_UNIT"] == ""


def test_parse_indicators_ordena_por_dataset_y_codigo() -> None:
    orden = [(i.dataset, i.codigo) for i in imf.parse_indicators(PAYLOAD)]
    assert orden == sorted(orden)
    assert orden[0][0] == "AFRREO"  # agrupado por dataset


def test_parse_indicators_conserva_dataset_y_fuente() -> None:
    por_codigo = {i.codigo: i for i in imf.parse_indicators(PAYLOAD)}
    assert por_codigo["NGDPD"].dataset == "WEO"
    assert por_codigo["NGDPD"].fuente_label == "World Economic Outlook (April 2026)"
    assert por_codigo["SIN_UNIT"].dataset == "AFRREO"  # no todo el FMI es WEO


def test_parse_indicators_rechaza_payload_sin_clave() -> None:
    assert imf.parse_indicators({"api": {"version": "1"}}) == []


def test_indicators_url() -> None:
    assert imf.indicators_url() == (
        "https://www.imf.org/external/datamapper/api/v1/indicators"
    )


# ── Volcado a CSV de propuesta ────────────────────────────────────────────────


def _series() -> list[DiscoveredSeries]:
    return [
        DiscoveredSeries(serie_externa="NGDPD", label="GDP", grupo="WEO"),
        DiscoveredSeries(serie_externa="NUEVA", label="Otra", grupo="AFRREO"),
    ]


def test_write_discovery_csv_marca_lo_ya_catalogado(tmp_path: Path) -> None:
    destino = tmp_path / "d.csv"
    n = write_discovery_csv(destino, "imf_weo_2026_04", _series(),
                            ya_catalogadas={"NGDPD"})
    assert n == 2
    filas = {r["serie_externa"]: r for r in csv.DictReader(destino.open(encoding="utf-8"))}
    assert filas["NGDPD"]["ya_catalogada"] == "si"
    assert filas["NUEVA"]["ya_catalogada"] == "no"
    assert filas["NGDPD"]["source_id"] == "imf_weo_2026_04"


def test_write_discovery_csv_crea_directorio(tmp_path: Path) -> None:
    destino = tmp_path / "sub" / "dir" / "d.csv"
    write_discovery_csv(destino, "s", _series(), ya_catalogadas=set())
    assert destino.exists()


def test_discovery_csv_no_es_el_catalogo_de_ingesta(tmp_path: Path) -> None:
    """El CSV de propuesta NO debe poder confundirse con series_catalog.csv:
    no lleva `indicador`, así que cargarlo como catálogo falla en vez de ingerir
    algo sin decidir."""
    from datamaps_ingest.pipeline import load_series_catalog

    destino = tmp_path / "d.csv"
    write_discovery_csv(destino, "imf_weo_2026_04", _series(), ya_catalogadas=set())
    with pytest.raises(ValueError, match="inválida"):
        load_series_catalog(destino)
