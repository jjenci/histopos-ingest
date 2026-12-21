from __future__ import annotations

import json
from pathlib import Path

from datamaps_ingest.sources import imf

FIXTURE = Path(__file__).parent / "fixtures" / "imf_weo_sample.json"


def _payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_parse_una_serie_por_pais() -> None:
    series = {s.cod: s for s in imf.parse_values(_payload(), "NGDPD", nombre="GDP", unidad="US$")}
    assert "NGDPD.ESP" in series
    esp = series["NGDPD.ESP"]
    assert esp.nivel == "pais"
    assert esp.codigo_ine == "ESP"          # ISO 3166-1 alpha-3 = código de ubicación
    assert esp.unidad == "US$"
    # Sin variante: metadata vacío (todos los países comparten "Total").
    assert esp.metadata == {}


def test_datos_ordenados_por_anyo() -> None:
    esp = {s.cod: s for s in imf.parse_values(_payload(), "NGDPD")}["NGDPD.ESP"]
    anyos = [d.anyo for d in esp.datos]
    assert anyos == sorted(anyos)


def test_valor_null_es_none() -> None:
    esp = {s.cod: s for s in imf.parse_values(_payload(), "NGDPD")}["NGDPD.ESP"]
    por_anyo = {d.anyo: d.valor for d in esp.datos}
    assert por_anyo[2024] == 1731.5
    assert por_anyo[2025] is None           # dato no disponible se conserva como None


def test_periodo_anual_canonico() -> None:
    esp = {s.cod: s for s in imf.parse_values(_payload(), "NGDPD")}["NGDPD.ESP"]
    d0 = esp.datos[0]
    assert d0.periodo == str(d0.anyo)
    assert d0.periodo_codigo == "A"
    assert d0.fecha is None


def test_solo_toma_el_indicador_pedido() -> None:
    # La clave hermana vacía '' bajo values no debe romper el parseo.
    series = imf.parse_values(_payload(), "NGDPD")
    assert series and all(s.cod.startswith("NGDPD.") for s in series)
    # Los agregados (WEOWORLD) se parsean como serie; el FILTRADO a países soberanos
    # lo hace el pipeline contra world.country, no el parser.
    assert "NGDPD.WEOWORLD" in {s.cod for s in series}


def test_indicator_url() -> None:
    assert imf.indicator_url("NGDPD") == (
        "https://www.imf.org/external/datamapper/api/v1/NGDPD"
    )
    assert imf.indicator_url("LP", iso3s=["ESP", "USA"]) == (
        "https://www.imf.org/external/datamapper/api/v1/LP/ESP,USA"
    )
