"""Registro de fuentes del FMI: un dataset del DataMapper = una fuente propia."""

from __future__ import annotations

import pytest

from datamaps_ingest import indicadores
from datamaps_ingest.catalog import load_source_catalog
from datamaps_ingest.pipeline import DiscoveredSeries
from datamaps_ingest.sources import imf

DATASETS_INSTITUCIONALES = {
    "imf_weo_2026_10": "WEO",
    "imf_weo_2026_04": "WEO",  # edicion historica (139): su adaptador se conserva
    "imf_fm_2026_04": "FM",
    "imf_ara_2026_05": "ARA",
    "imf_gdd_2025_09": "GDD",
    "imf_fpp_2025_12": "FPP",
    # Portal SDMX (095): flujos continuos, sin vintage en el id.
    "imf_cpi": "CPI",
    "imf_er": "ER",
    "imf_gfs_cofog": "GFS_COFOG",
    "imf_fas": "FAS",
}

# AFRREO estuvo registrado y se RETIRO el 2026-08-14 sin llegar a ingerirse (ver la
# migracion 046 y `test_afrreo_sigue_retirado`).
RETIRADOS = {"imf_afrreo_2026_04"}


def test_los_cinco_datasets_estan_registrados() -> None:
    for source_id, dataset in DATASETS_INSTITUCIONALES.items():
        source = indicadores.get_source(source_id)
        assert source.dataset == dataset


def test_cada_dataset_es_una_fuente_distinta() -> None:
    """Vintage, licencia y atribución son por dataset: no pueden compartir id."""
    ids = [s.source_id for s in indicadores.SOURCES.values()]
    assert len(ids) == len(set(ids))


def test_imf_sigue_apuntando_al_weo() -> None:
    """Alias histórico: los comandos `imf-*` del CLI dependen de él."""
    assert indicadores.IMF.source_id == "imf_weo_2026_10"


def test_toda_fuente_registrada_tiene_licencia_en_el_catalogo() -> None:
    """El gate de licencia lee raw.raw_sources, que se puebla de este CSV: una
    fuente con adaptador pero sin fila aquí aborta en tiempo de ingesta."""
    catalogadas = {r.source_id: r for r in load_source_catalog()}
    for source_id in DATASETS_INSTITUCIONALES:
        assert source_id in catalogadas, f"{source_id} sin fila en el catálogo de fuentes"
        assert catalogadas[source_id].license.strip()


def test_afrreo_sigue_retirado() -> None:
    """AFRREO se retiro a proposito: que no vuelva sin resolver antes su problema.

    Sus 26 indicadores repiten conceptos que ya publican el WEO y el Fiscal Monitor
    (deuda, gasto, ingresos, saldo fiscal, inflacion) pero solo para 45 paises
    africanos. Y la app elige UN dataset por (indicador, nivel): un dataset regional
    o no gana nunca —y es peso muerto en el Gestor— o gana y deja sin dato al resto
    del mundo. Volver a darlo de alta exige resolver eso primero.
    """
    catalogadas = {r.source_id for r in load_source_catalog()}
    for source_id in RETIRADOS:
        assert source_id not in indicadores.SOURCES
        assert source_id not in catalogadas


PAYLOAD = {
    "indicators": {
        "GGR_G01_GDP_PT": {"label": "Revenue", "description": "", "source": "FM",
                           "unit": "% of GDP", "dataset": "FM", "last-modified": ""},
        "GG_DEBT_GDP": {"label": "Debt", "description": "", "source": "GDD",
                        "unit": "Percent of GDP", "dataset": "GDD", "last-modified": ""},
    }
}


class _FakeSession:
    def get(self, url: str, **kw):  # pragma: no cover - no se usa la respuesta
        raise AssertionError("no debería hacer red en este test")


def test_descubrir_filtra_por_dataset(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cada fuente propone SOLO sus indicadores: mezclarlos publicaría series
    bajo una licencia y una atribución que no son las suyas."""
    monkeypatch.setattr(imf, "fetch_indicators", lambda s: ("u", None, PAYLOAD))

    # El WEO ya no entra por el DataMapper (095): el ejemplo es el Fiscal Monitor.
    _, fm = indicadores.get_source("imf_fm_2026_04").descubrir(_FakeSession())
    _, gdd = indicadores.get_source("imf_gdd_2025_09").descubrir(_FakeSession())

    assert [s.serie_externa for s in fm] == ["GGR_G01_GDP_PT"]
    assert [s.serie_externa for s in gdd] == ["GG_DEBT_GDP"]
    assert all(isinstance(s, DiscoveredSeries) for s in fm + gdd)


def test_dataset_sin_indicadores_devuelve_vacio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(imf, "fetch_indicators", lambda s: ("u", None, PAYLOAD))
    _, ara = indicadores.get_source("imf_ara_2026_05").descubrir(_FakeSession())
    assert ara == []
