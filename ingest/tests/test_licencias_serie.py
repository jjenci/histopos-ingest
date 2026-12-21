"""Licencia por serie: las excepciones del WDI a su CC BY (catalogs/*licencia*.csv)."""

from __future__ import annotations

from datamaps_ingest import licencias_serie
from datamaps_ingest.pipeline import load_series_catalog


def test_cada_serie_del_wdi_declara_su_origen() -> None:
    assert licencias_serie.validar(load_series_catalog()) == []


def test_cada_origen_trae_evidencia_literal() -> None:
    for o in licencias_serie.load_origenes().values():
        assert o.evidencia_url.startswith("http")
        assert len(o.evidencia_texto) > 40, o.origen


def test_el_co2_de_la_aie_no_es_comercial_ni_derivable() -> None:
    # EDGAR publica el CO2 de la combustión bajo CC BY-NC-ND 4.0 por los datos de la AIE.
    f = licencias_serie.flags_de_serie("wb_wdi_2026_07", "EN.GHG.CO2.PC.CE.AR5")
    assert f == {"redistribuible": None, "derivable": False, "comercial": False, "copyleft": None}


def test_excepciones_conocidas() -> None:
    def f(serie: str) -> dict:
        return licencias_serie.flags_de_serie("wb_wdi_2026_07", serie)
    assert f("SE.ADT.LITR.ZS")["copyleft"] is True          # UNESCO UIS, CC BY-SA 4.0
    assert f("SH.XPD.CHEX.GD.ZS")["derivable"] is False     # OMS: alterar exige permiso
    assert f("BX.TRF.PWKR.CD.DT")["comercial"] is False     # FMI
    assert f("IT.NET.USER.ZS")["comercial"] is False        # UIT, lectura restrictiva


def test_lo_propio_del_banco_hereda() -> None:
    for serie in ("SI.POV.DDAY", "NY.GDP.MKTP.CD", "SP.POP.TOTL", "EG.ELC.ACCS.ZS"):
        assert set(licencias_serie.flags_de_serie("wb_wdi_2026_07", serie).values()) == {None}


def test_una_serie_sin_origen_es_un_error() -> None:
    series = load_series_catalog(source_id="wb_wdi_2026_07")
    mapa = licencias_serie.load_series_licencias()
    mapa.pop(("wb_wdi_2026_07", "SP.POP.TOTL"))
    errores = licencias_serie.validar(series, mapa=mapa)
    assert any("SP.POP.TOTL" in e for e in errores)


def test_otras_fuentes_no_necesitan_origen() -> None:
    assert licencias_serie.flags_de_serie("ine_datos_abiertos", "cualquiera") == dict.fromkeys(
        licencias_serie.FLAGS)
