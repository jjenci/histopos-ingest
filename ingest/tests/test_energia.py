from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from datamaps_ingest import indicadores
from datamaps_ingest.pipeline import load_series_catalog
from datamaps_ingest.sources import eia, ember

FIX = Path(__file__).parent / "fixtures"


class _Sesion:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.llamadas = 0

    def get(self, url: str, **_: object) -> eia.PoliteResponse:
        self.llamadas += 1
        return eia.PoliteResponse(url=url, status=200, content=self.content, headers={})


@pytest.fixture(autouse=True)
def _sin_cache() -> None:
    eia._CACHE.clear()
    ember._CACHE.clear()


def test_eia_fetch_streaming_solo_devuelve_la_rebanada_y_sin_agregados() -> None:
    ses = _Sesion((FIX / "eia_intl_recorte.zip").read_bytes())
    _, resp, payload = eia.fetch_datos(ses, "2-12-BKWH.A")  # type: ignore[arg-type]
    ids = [json.loads(ln)["series_id"] for ln in payload.splitlines()]
    # ni WORL, SUN, OECD, ni otra unidad, ni otro producto
    assert ids == ["INTL.2-12-ESP-BKWH.A"]
    assert resp.content == payload
    eia.fetch_datos(ses, "33-12-BKWH.A")  # type: ignore[arg-type]
    assert ses.llamadas == 1                      # el ZIP se baja una vez por proceso


def test_eia_parse_anual_descarta_sin_dato() -> None:
    ses = _Sesion((FIX / "eia_intl_recorte.zip").read_bytes())
    _, _, payload = eia.fetch_datos(ses, "2-12-BKWH.A")  # type: ignore[arg-type]
    (s,) = eia.parse_datos(payload, "2-12-BKWH.A", unidad="TWh")
    assert s.codigo_ine == "ESP" and s.nivel == "pais" and s.cod == "2-12-BKWH.A.ESP"
    assert [(d.periodo, d.periodo_codigo) for d in s.datos] == [("2023", "A"), ("2024", "A")]
    assert s.datos[-1].valor == pytest.approx(267.18)


def test_eia_parse_mensual_y_reaplica_el_filtro() -> None:
    crudo = (FIX / "eia_intl_recorte.zip").read_bytes()
    texto = zipfile.ZipFile(io.BytesIO(crudo)).read("INTL.txt")   # el ZIP ENTERO, sin recortar
    (s,) = eia.parse_datos(texto, "57-1-TBPD.M")
    assert [d.periodo for d in s.datos] == ["2026-M04", "2026-M05"]
    assert s.datos[0].fecha.isoformat() == "2026-04-01"
    assert eia.parse_datos(texto, "2-12-BKWH.A")[0].codigo_ine == "ESP"   # WORL/SUN fuera


def test_eia_es_pais() -> None:
    for g in ("WORL", "OECD", "OPEC", "EU27", "AFRC", "SUN", "YUG", "CSK", "WP11"):
        assert not eia.es_pais(g), g
    for g in ("ESP", "USA", "CHN"):
        assert eia.es_pais(g), g


def test_eia_serie_externa_mal_formada() -> None:
    with pytest.raises(ValueError):
        eia.dividir_serie_externa("2-12")


def test_ember_fetch_y_parse_quitan_regiones_porcentajes_y_vacios() -> None:
    ses = _Sesion((FIX / "ember_monthly_recorte.csv").read_bytes())
    _, _, payload = ember.fetch_datos(ses, "Electricity generation/Fuel/Coal")  # type: ignore[arg-type]
    parseadas = ember.parse_datos(payload, "Electricity generation/Fuel/Coal")
    series = {s.codigo_ine: s for s in parseadas}
    assert set(series) == {"ESP", "FRA"}          # sin EU (Region) ni XKX (sin valor)
    esp = series["ESP"]
    assert [(d.periodo, d.periodo_codigo, d.valor) for d in esp.datos] == [
        ("2026-M04", "M04", 0.12), ("2026-M05", "M05", 0.10)]   # el 0,5 en % no entra
    assert esp.datos[0].fecha.isoformat() == "2026-04-01"


def test_ember_rebanadas_no_se_mezclan() -> None:
    contenido = (FIX / "ember_monthly_recorte.csv").read_bytes()
    (tot,) = ember.parse_datos(contenido, "Electricity generation/Total/Total Generation")
    assert tot.datos[0].valor == pytest.approx(20.5)
    (gas,) = ember.parse_datos(contenido, "Electricity generation/Fuel/Gas")
    assert gas.datos[0].valor == pytest.approx(3.1)


def test_ember_serie_externa_mal_formada() -> None:
    with pytest.raises(ValueError):
        ember.dividir_serie_externa("Coal")


def test_fuentes_registradas_y_admision_por_world_country() -> None:
    for sid, _mod in (("eia_opendata", eia), ("ember_electricity", ember)):
        src = indicadores.get_source(sid)
        assert src.source_id == sid
    entry = next(e for e in load_series_catalog(source_id="eia_opendata"))
    s = eia.EiaSerie(cod="x", nombre="", unidad="", nivel="pais", codigo_ine="ZZZ", metadata={})
    assert indicadores.EIA.admitir(s, entry, {"ESP"}).decision == "filtrar"
    s.codigo_ine = "ESP"
    assert indicadores.EIA.admitir(s, entry, {"ESP"}).decision == "publicar"


def test_catalogo_energia_dimensiones_y_unidades() -> None:
    eia_rows = load_series_catalog(source_id="eia_opendata")
    ember_rows = load_series_catalog(source_id="ember_electricity")
    assert {r.indicador for r in eia_rows} == {
        "consumo_electricidad", "generacion_electricidad", "capacidad_electrica",
        "produccion_crudo"}
    assert {r.indicador for r in ember_rows} == {"consumo_electricidad", "generacion_electricidad"}
    # Lo anual no lleva `frecuencia` (principal); lo mensual sí; el total no lleva fuente_energia.
    total = next(r for r in eia_rows if r.serie_externa == "2-12-BKWH.A")
    assert total.dims == {} and total.unidad == "TWh"
    tbpd = next(r for r in eia_rows if r.serie_externa == "57-1-TBPD.M")
    assert tbpd.dims == {"frecuencia": "mensual"}
    assert all(r.dims.get("frecuencia") == "mensual" for r in ember_rows)
    fuentes = {r.dims.get("fuente_energia") for r in eia_rows + ember_rows} - {None}
    assert "total" not in fuentes and {"solar", "eolica", "nuclear", "carbon"} <= fuentes
    # Agregados (fosil/renovable/limpia) existen en el vocabulario de la migración.
    mig = (Path(__file__).parents[2] / "db/migrations/125_energia_eia_ember.up.sql").read_text()
    for v in fuentes:
        assert f"('fuente_energia', '{v}'" in mig, v
