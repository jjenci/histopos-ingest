from __future__ import annotations

from pathlib import Path

from datamaps_ingest.indicadores import BisSource
from datamaps_ingest.pipeline import CatalogEntry
from datamaps_ingest.sources import bis

FIXTURE = Path(__file__).parent / "fixtures" / "bis_cbpol_recorte.csv"

# Recorte real (verificado el 2026-10-07): España y Alemania cortadas en 1998-12
# (entrada en el euro), la zona euro (XM) en 1999-01/02 y en 2026-07/08, y EEUU
# en 2026-07/08. Mismas filas que trae el endpoint real, sin tocar valores.
CTX = {"ES": "ESP", "DE": "DEU", "US": "USA"}  # ISO2 -> ISO3 de world.country


def _contenido() -> bytes:
    return FIXTURE.read_bytes()


def _entry() -> CatalogEntry:
    return CatalogEntry(
        source_id="bis_data_portal", serie_externa="M", indicador="tipo_interes_oficial",
        nombre="Tipo de interés oficial", periodicidad="mensual", unidad="%",
    )


def test_parse_una_serie_por_area_incluida_xm() -> None:
    series = bis.parse_datos(_contenido(), "M", unidad="%")
    cods = {s.cod: s for s in series}
    assert set(cods) == {"M.ES", "M.DE", "M.XM", "M.US"}
    assert cods["M.ES"].codigo_ine == "ES"
    assert cods["M.ES"].nivel == "pais"


def test_espana_se_corta_en_el_euro() -> None:
    series = {s.cod: s for s in bis.parse_datos(_contenido(), "M", unidad="%")}
    esp = series["M.ES"]
    periodos = [d.periodo for d in esp.datos]
    assert periodos == ["1998-M10", "1998-M11", "1998-M12"]
    assert esp.datos[-1].valor == 3.0


def test_replicar_zona_euro_desde_adhesion() -> None:
    series = bis.parse_datos(_contenido(), "M", unidad="%")
    derivadas = {s.codigo_ine: s for s in bis.replicar_zona_euro(series, "M", unidad="%")}
    # España entró el 1999-01-01: la derivada arranca justo donde se corta la observada.
    esp = derivadas["ES"]
    assert [d.periodo for d in esp.datos] == ["1999-M01", "1999-M02", "2026-M07", "2026-M08"]
    assert esp.derivacion is not None
    assert esp.derivacion["operacion"] == "replicacion"
    assert esp.derivacion["referencia"] == "XM"
    # Bulgaria entra el 2026-01-01: con este recorte (1999, 2026-07/08) solo
    # tiene datos en los dos meses de 2026 que sí vienen en el fixture.
    bul = derivadas["BG"]
    assert [d.periodo for d in bul.datos] == ["2026-M07", "2026-M08"]


def test_replicar_zona_euro_no_incluye_xm_ni_no_miembros() -> None:
    series = bis.parse_datos(_contenido(), "M", unidad="%")
    derivadas = {s.codigo_ine for s in bis.replicar_zona_euro(series, "M", unidad="%")}
    assert "XM" not in derivadas
    assert "US" not in derivadas


def test_fuente_nunca_publica_xm_y_admite_derivadas() -> None:
    fuente = BisSource()
    entry = _entry()
    series = fuente.parse(_contenido(), entry)
    # La serie XM original no debe llegar al pipeline bajo ningún alias.
    assert all(s.codigo_ine != "XM" for s in series)
    publicadas = []
    for s in series:
        admision = fuente.admitir(s, entry, CTX | {"BG": "BGR"})
        if admision.decision == "publicar":
            publicadas.append(s)
    codigos = {(s.codigo_ine, getattr(s, "derivacion", None) is not None) for s in publicadas}
    assert ("ESP", False) in codigos   # observada, Banco de España
    assert ("ESP", True) in codigos    # derivada, vía zona euro
    assert ("DEU", True) in codigos
    assert ("USA", False) in codigos
    assert ("BGR", True) in codigos


def test_admitir_filtra_areas_sin_pais() -> None:
    fuente = BisSource()
    entry = _entry()
    serie = bis.BisSerie(cod="M.ZZ", nombre="x", unidad="%", nivel="pais",
                          codigo_ine="ZZ", metadata={})
    assert fuente.admitir(serie, entry, CTX).decision == "filtrar"
