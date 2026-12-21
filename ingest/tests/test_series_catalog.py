"""Tests del catálogo unificado de series (`catalogs/series_catalog.csv`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest import indicadores
from datamaps_ingest.pipeline import load_series_catalog


def test_catalogo_real_carga_y_no_tiene_duplicados() -> None:
    rows = load_series_catalog()
    assert rows
    claves = {(r.source_id, r.serie_externa) for r in rows}
    assert len(claves) == len(rows)


def test_toda_fuente_del_catalogo_tiene_adaptador() -> None:
    """Un source_id catalogado sin adaptador es una serie que nunca se ingerirá."""
    fuentes = {r.source_id for r in load_series_catalog()}
    assert fuentes <= set(indicadores.SOURCES), (
        f"Fuentes sin adaptador: {sorted(fuentes - set(indicadores.SOURCES))}"
    )


def test_filtro_por_fuente_devuelve_solo_esa_fuente() -> None:
    ine = load_series_catalog(source_id=indicadores.INE.source_id)
    imf = load_series_catalog(source_id=indicadores.IMF.source_id)
    assert ine and imf
    assert {r.source_id for r in ine} == {indicadores.INE.source_id}
    assert {r.source_id for r in imf} == {indicadores.IMF.source_id}


def test_el_filtro_particiona_el_catalogo() -> None:
    """Filtrar por cada fuente cubre el catálogo entero y sin solapes.

    Sin suponer cuántas fuentes hay: dar de alta un dataset nuevo no debe romper
    este test, solo hacerlo más ancho.
    """
    todas = load_series_catalog()
    fuentes = {r.source_id for r in todas}
    assert len(fuentes) > 1  # si esto falla, el filtro no se está ejercitando
    total = sum(len(load_series_catalog(source_id=f)) for f in fuentes)
    assert total == len(todas)


def test_series_ine_conservan_tipo_y_nivel_filtro() -> None:
    ine = {r.serie_externa: r for r in load_series_catalog(source_id="ine_datos_abiertos")}
    assert ine["2852"].tipo == "tabla"
    assert ine["CNTR4865"].tipo == "serie"      # DATOS_SERIE, no DATOS_TABLA
    assert ine["30656"].nivel_filtro == "municipio"  # ADRH: solo municipios


def test_series_imf_declaran_indicador_y_unidad() -> None:
    imf = {r.serie_externa: r for r in load_series_catalog(source_id="imf_weo_2026_10")}
    assert imf["NGDPD"].indicador == "pib"
    assert imf["LP"].indicador == "poblacion"
    assert imf["LP"].unidad  # unidad declarada (millones de personas en el WEO)


def test_ediciones_del_weo_publican_lo_mismo() -> None:
    """Octubre (139) es abril con otro `source_id`: mismas series, indicador, factor y
    dimensiones. Si una edición publicara una celda distinta, el mapa cambiaría de
    expresión al cambiar de edición vigente, no solo de dato."""

    def celdas(source_id: str) -> dict[str, tuple]:
        return {
            r.serie_externa: (r.indicador, r.unidad_canonica, r.factor_canonico,
                              r.dimensiones, r.nivel_filtro)
            for r in load_series_catalog(source_id=source_id)
        }

    abril, octubre = celdas("imf_weo_2026_04"), celdas("imf_weo_2026_10")
    assert abril and octubre == abril


def test_rechaza_filas_incompletas(tmp_path: Path) -> None:
    csv = tmp_path / "bad.csv"
    csv.write_text(
        "source_id,serie_externa,tipo,indicador,nombre,periodicidad,unidad,nivel_filtro,notes\n"
        "fuente,,,pib,PIB,anual,US$,,\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="inválida"):
        load_series_catalog(csv)


def test_rechaza_serie_duplicada_en_la_misma_fuente(tmp_path: Path) -> None:
    csv = tmp_path / "dup.csv"
    csv.write_text(
        "source_id,serie_externa,tipo,indicador,nombre,periodicidad,unidad,nivel_filtro,notes\n"
        "fuente,X1,,pib,PIB,anual,US$,,\n"
        "fuente,X1,,poblacion,Pob,anual,personas,,\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicado"):
        load_series_catalog(csv)


def test_get_source_desconocida_da_error_legible() -> None:
    with pytest.raises(KeyError, match="sin adaptador"):
        indicadores.get_source("no_existe")
