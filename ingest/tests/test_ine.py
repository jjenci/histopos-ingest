from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest.sources import ine

FIXTURE = Path(__file__).parent / "fixtures" / "ine_tabla_sample.json"


def _series() -> list[ine.IneSerie]:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return ine.parse_tabla(payload)


def test_parse_detecta_nivel_nacional_por_codigo_00() -> None:
    series = {s.cod: s for s in _series()}
    # CCAA con código 00 = total nacional → nivel nacional, sin código.
    assert series["DPOP1"].nivel == "nacional"
    assert series["DPOP1"].codigo_ine is None
    # Variable "Totales Territoriales" también es nacional.
    assert series["IPC251852"].nivel == "nacional"


def test_parse_detecta_ccaa_con_codigo() -> None:
    s = {x.cod: x for x in _series()}["DPOP12"]
    assert s.nivel == "ccaa"
    assert s.codigo_ine == "01"


def test_metadata_no_territorial_se_guarda() -> None:
    s = {x.cod: x for x in _series()}["DPOP1"]
    assert s.metadata == {"Sexo": "Total"}
    assert "Comunidades y Ciudades Autónomas" not in s.metadata


def test_periodos_canonicos() -> None:
    s = {x.cod: x for x in _series()}
    assert s["DPOP1"].datos[0].periodo == "2021"          # anual
    assert s["IPC251852"].datos[0].periodo == "2025-M12"  # mensual
    assert s["NOLOC9"].datos[0].periodo == "2023-T3"      # trimestral


def test_valores_y_fechas() -> None:
    s = {x.cod: x for x in _series()}
    assert s["DPOP1"].datos[0].valor == 47385107.0
    assert s["DPOP1"].datos[0].fecha == date(2021, 1, 1)
    # Valor null se conserva como None (dato no disponible).
    assert s["DPOP12"].datos[1].valor is None


def test_serie_sin_territorio_queda_desconocida() -> None:
    s = {x.cod: x for x in _series()}["NOLOC9"]
    assert s.nivel == "desconocido"
    assert s.codigo_ine is None


def test_tabla_url() -> None:
    assert ine.tabla_url("2852", nult=3) == (
        "https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/2852?tip=AM&nult=3"
    )


# ── Filtro por metadato en `serie_externa` (tanda INE por CCAA, 2026-10-03) ──


def test_serie_externa_con_filtros() -> None:
    from datamaps_ingest.sources import ine as ine_mod

    assert ine_mod.parse_serie_externa("70177") == ("70177", {})
    assert ine_mod.parse_serie_externa(
        "70177|Índices y Tasas=Índice|TOTALES VARIABLES CNAE=Total industria"
    ) == ("70177", {"Índices y Tasas": "Índice", "TOTALES VARIABLES CNAE": "Total industria"})
    with pytest.raises(ValueError, match="mal formado"):
        ine_mod.parse_serie_externa("70177|Índices y Tasas")


def test_admitir_filtra_por_metadato() -> None:
    from types import SimpleNamespace

    from datamaps_ingest import indicadores
    from datamaps_ingest.pipeline import CatalogEntry

    entry = CatalogEntry(
        source_id="ine_datos_abiertos",
        serie_externa="20171|Tipo de disolución matrimonial=Divorcios",
        indicador="divorcios", nombre="x", periodicidad="anual", unidad="divorcios",
        tipo="tabla", nivel_filtro="ccaa",
    )
    fuente = indicadores.IneSource()

    def serie(tipo: str, nivel: str = "ccaa") -> SimpleNamespace:
        return SimpleNamespace(nivel=nivel, metadata={"Tipo de disolución matrimonial": tipo})

    assert fuente.admitir(serie("Divorcios"), entry, None).decision == "publicar"
    # «Total» son TODAS las disoluciones (divorcios + separaciones + nulidades):
    # como variante por defecto de `divorcios` sería otro dato.
    assert fuente.admitir(serie("Total"), entry, None).decision == "filtrar"
    assert fuente.admitir(serie("Divorcios", nivel="nacional"), entry, None).decision == "filtrar"
