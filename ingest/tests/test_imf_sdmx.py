from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest.indicadores import ImfSdmxSource
from datamaps_ingest.pipeline import CatalogEntry
from datamaps_ingest.sources import imf_sdmx

FIXTURE = Path(__file__).parent / "fixtures" / "imf_sdmx_weo_recorte.xml"
PAISES = {"ESP", "FRA"}


def _contenido() -> bytes:
    return FIXTURE.read_bytes()


def _entry(serie: str, *, nivel_filtro: str = "", notes: str = "") -> CatalogEntry:
    return CatalogEntry(
        source_id="imf_weo_2026_04", serie_externa=serie, indicador="x", nombre="X",
        periodicidad="anual", unidad="u", nivel_filtro=nivel_filtro, notes=notes,
    )


def test_atributos_del_dataset() -> None:
    datos = imf_sdmx.parse_datos(_contenido())
    assert datos.publicacion is not None
    assert (datos.publicacion.year, datos.publicacion.month) == (2026, 4)
    assert "SUGGESTED_CITATION" in datos.atributos


def test_valores_en_unidades_no_escalados() -> None:
    # SDMX da el PIB en dólares (SCALE=9 es solo cómo lo muestra el FMI);
    # el DataMapper lo daba en miles de millones. El factor del catálogo cambia.
    datos = imf_sdmx.parse_datos(_contenido())
    series = {s.cod: s for s in imf_sdmx.a_series(datos, "NGDPD")}
    esp = {d.anyo: d.valor for d in series["NGDPD.ESP"].datos}
    assert esp[2024] is not None and 1.6e12 < esp[2024] < 1.9e12
    serie = next(s for s in datos.series if s.dimensiones.get("COUNTRY") == "ESP"
                 and s.dimensiones.get("INDICATOR") == "NGDPD")
    assert imf_sdmx.escala_de(serie) == 9


def test_cod_igual_que_el_datamapper() -> None:
    datos = imf_sdmx.parse_datos(_contenido())
    cods = {s.cod for s in imf_sdmx.a_series(datos, "LUR")}
    assert "LUR.ESP" in cods
    # Otros indicadores de la misma respuesta no se cuelan bajo LUR.
    assert all(c.startswith("LUR.") for c in cods)


def test_periodo_anual_ordenado() -> None:
    datos = imf_sdmx.parse_datos(_contenido())
    esp = {s.cod: s for s in imf_sdmx.a_series(datos, "LUR")}["LUR.ESP"]
    anyos = [d.anyo for d in esp.datos]
    assert anyos == sorted(anyos) and anyos[0] == 2023
    assert esp.datos[0].periodo == "2023" and esp.datos[0].periodo_codigo == "A"


def test_admitir_filtra_agregados() -> None:
    fuente = ImfSdmxSource("imf_weo_2026_04", agency="IMF.RES", flow="WEO")
    entry = _entry("NGDPD")
    series = fuente.parse(_contenido(), entry)
    admitidas = {s.codigo_ine for s in series
                 if fuente.admitir(s, entry, PAISES).decision == "publicar"}
    assert admitidas == {"ESP"}


def test_nivel_mundo_solo_el_agregado_world() -> None:
    fuente = ImfSdmxSource("imf_weo_2026_04", agency="IMF.RES", flow="WEO")
    entry = _entry("POILBRE", nivel_filtro="mundo")
    series = fuente.parse(_contenido(), entry)
    admitidas = [s for s in series if fuente.admitir(s, entry, PAISES).decision == "publicar"]
    assert [(s.cod, s.nivel, s.codigo_ine) for s in admitidas] == [
        ("POILBRE.WLD", "mundo", "WLD")
    ]


def test_guardia_de_vintage() -> None:
    otra = ImfSdmxSource("imf_weo_2026_10", agency="IMF.RES", flow="WEO")
    with pytest.raises(RuntimeError, match="vintage"):
        otra.parse(_contenido(), _entry("LUR"))


def _publicar_todo(fuente: ImfSdmxSource, entry: CatalogEntry, contenido: bytes) -> None:
    for s in fuente.parse(contenido, entry):
        fuente.admitir(s, entry, PAISES)


def test_guardia_de_escala() -> None:
    fuente = ImfSdmxSource("imf_weo_2026_04", agency="IMF.RES", flow="WEO")
    _publicar_todo(fuente, _entry("NGDPD", notes="escala=9"), _contenido())
    with pytest.raises(RuntimeError, match="SCALE"):
        _publicar_todo(fuente, _entry("NGDPD", notes="escala=0"), _contenido())


def test_clave_pais_vacio_es_todos() -> None:
    assert imf_sdmx.clave("LUR") == ".LUR.A"
    assert imf_sdmx.clave("XDC_USD.PA_RT", pais="ESP") == "ESP.XDC_USD.PA_RT.A"


def test_guardia_de_escala_ignora_los_agregados() -> None:
    """El empleo de un grupo (G110) es un índice (SCALE=0) y el de un país, personas
    (SCALE=6): la guardia mira solo lo que se publica, o el WEO no entraría."""
    serie_g110 = (b'COUNTRY="G110" INDICATOR="NGDPD" FREQUENCY="A" OVERLAP="OL" '
                  b'DECIMALS_DISPLAYED="3"')
    xml = _contenido().replace(serie_g110 + b' SCALE="9"', serie_g110 + b' SCALE="0"')
    assert xml != _contenido()
    fuente = ImfSdmxSource("imf_weo_2026_04", agency="IMF.RES", flow="WEO")
    _publicar_todo(fuente, _entry("NGDPD", notes="escala=9"), xml)
