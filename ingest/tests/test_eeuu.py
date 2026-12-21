"""EE. UU. por estado a nivel `adm1`: BLS, BEA, CDC y Census (migraciones 136 y 140)."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from datamaps_ingest.indicadores import BEA, BLS, CDC_NCHS, CENSUS_POVERTY, SOURCES
from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.pipeline import load_series_catalog
from datamaps_ingest.sources import bea, bls, cdc_nchs, census_pobreza, estados_eeuu

# ── Tabla de cruce ────────────────────────────────────────────────────────────


def test_tabla_de_cruce_51_mas_puerto_rico() -> None:
    assert len(estados_eeuu.ISO_51) == 51 and "US-DC" in estados_eeuu.ISO_51
    assert {"US-PR"} == estados_eeuu.ISO_TODOS - estados_eeuu.ISO_51
    assert estados_eeuu.iso_de_fips(' "06000"') == "US-CA"
    assert estados_eeuu.iso_de_fips("11") == "US-DC"
    assert estados_eeuu.iso_de_fips(' "00000"') is None      # total de EE. UU.
    assert estados_eeuu.iso_de_fips(' "91000"') is None      # región del BEA
    assert estados_eeuu.iso_de_nombre("California 1") == "US-CA"
    assert estados_eeuu.iso_de_nombre("District of Columbia") == "US-DC"
    assert estados_eeuu.iso_de_nombre("Far West *") is None
    assert estados_eeuu.iso_de_nombre("United States") is None


def test_huecos_de_las_cuatro_fuentes() -> None:
    for marca in ("---", "(NA)", "(D)", "(NM)", "-", "", None):
        assert estados_eeuu.numero(marca) is None
    assert estados_eeuu.numero("4.9000000000000004") == pytest.approx(4.9)
    assert estados_eeuu.numero("-14298.3") == -14298.3


# ── BLS ───────────────────────────────────────────────────────────────────────


def test_bls_ventanas_cubren_el_rango_sin_solaparse() -> None:
    assert bls.ventanas(1976, 2026, 10) == [
        (2017, 2026), (2007, 2016), (1997, 2006), (1987, 1996), (1977, 1986), (1976, 1976)]
    assert bls.ventanas(1976, 2026, 20) == [(2007, 2026), (1987, 2006), (1976, 1986)]


class _SesionBls:
    """Responde a la API v2 con un valor por mes y apunta cada consulta."""

    def __init__(self) -> None:
        self.cuerpos: list[dict] = []

    def post(self, url: str, *, data=None, json=None) -> PoliteResponse:
        self.cuerpos.append(json)
        series = []
        for sid in json["seriesid"]:
            datos = []
            for anyo in range(int(json["startyear"]), int(json["endyear"]) + 1):
                for mes in (1, 13):
                    datos.append({"year": str(anyo), "period": f"M{mes:02d}", "value": "4.0",
                                  "footnotes": [{}]})
            if sid == bls.id_serie("06"):
                datos.append({"year": "2025", "period": "M10", "value": "-", "footnotes": [{}]})
                datos.append({"year": "2026", "period": "M08", "value": "5.1",
                              "footnotes": [{"code": "P", "text": "Preliminary."}]})
            series.append({"seriesID": sid, "data": datos})
        cuerpo = {"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": series}}
        return PoliteResponse(url=url, status=200,
                              content=__import__("json").dumps(cuerpo).encode(), headers={})


def test_bls_una_ingesta_completa_son_18_consultas_sin_clave() -> None:
    sesion = _SesionBls()
    _, _, payload = bls.fetch_datos(sesion, "03", desde=1976, hasta=2026, clave="")
    assert len(sesion.cuerpos) == 18
    assert all(len(c["seriesid"]) <= 25 and "registrationkey" not in c for c in sesion.cuerpos)
    assert len(payload["series"]) == 52


def test_bls_con_clave_lotes_y_ventanas_mayores() -> None:
    sesion = _SesionBls()
    bls.fetch_datos(sesion, "03", desde=1976, hasta=2026, clave="k")
    assert len(sesion.cuerpos) == 6
    assert all(c["registrationkey"] == "k" for c in sesion.cuerpos)


def test_bls_parse_mensual_sin_medias_anuales_ni_huecos() -> None:
    _, _, payload = bls.fetch_datos(_SesionBls(), "03", desde=2025, hasta=2026, clave="")
    series = {s.codigo_ine: s for s in bls.parse_datos(payload, "03", nombre="Paro", unidad="%")}
    assert len(series) == 52 and all(s.nivel == "adm1" for s in series.values())
    ca = series["US-CA"]
    assert ca.cod == "laus_03.US-CA"
    assert [d.periodo for d in ca.datos] == ["2025-M01", "2026-M01", "2026-M08"]
    ultimo = ca.datos[-1]
    assert (ultimo.valor, ultimo.tipo_dato, ultimo.fecha.isoformat()) == (5.1, "P", "2026-08-01")


def test_bls_falla_si_la_api_rechaza() -> None:
    class Rechazo(_SesionBls):
        def post(self, url, *, data=None, json=None):
            cuerpo = {"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold"]}
            return PoliteResponse(url=url, status=200,
                                  content=__import__("json").dumps(cuerpo).encode(),
                                  headers={})

    with pytest.raises(RuntimeError, match="daily threshold"):
        bls.fetch_datos(Rechazo(), "03", desde=2025, hasta=2026, clave="")


# ── BEA ───────────────────────────────────────────────────────────────────────

CAB = ('"GeoFIPS","GeoName","Region","TableName","LineCode","IndustryClassification",'
       '"Description","Unit","2023","2024"\n')


def _zip_bea(tabla: str, filas: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{tabla}__ALL_AREAS_1997_2024.csv", (CAB + filas).encode("latin-1"))
        zf.writestr(f"{tabla}11__ALL_AREAS_1998_2024.csv", "no")
    return buf.getvalue()


def test_bea_transcribe_solo_estados_y_lineas_del_catalogo() -> None:
    filas = (
        ' "00000","United States","","SAGDP1","3","...","Current-dollar GDP",'
        '"Millions of current dollars","1","2"\n'
        ' "06000","California","8","SAGDP1","1","...","Real GDP",'
        '"Millions of chained 2017 dollars","3203898.4","3312182.2"\n'
        ' "06000","California","8","SAGDP1","3","...","Current-dollar GDP",'
        '"Millions of current dollars","3820394.5","(NA)"\n'
        ' "06000","California","8","SAGDP1","4","...","Compensation",'
        '"Millions of current dollars","9","9"\n'
        ' "91000","New England","1","SAGDP1","3","...","Current-dollar GDP",'
        '"Millions of current dollars","5","5"\n'
        'Note: See the included footnote file.\n'
    )
    doc = bea.transcribir(_zip_bea("SAGDP1", filas), "SAGDP1", url="u")
    assert doc["anyos"] == [2023, 2024]
    assert [(f[0], f[1]) for f in doc["filas"]] == [("US-CA", "1"), ("US-CA", "3")]
    nominal = bea.parse_datos(json.loads(json.dumps(doc)), "SAGDP1.3", unidad="M US$")
    assert [(s.codigo_ine, [(d.periodo, d.valor) for d in s.datos]) for s in nominal] == [
        ("US-CA", [("2023", 3820394.5)])]
    assert nominal[0].cod == "SAGDP1.3.US-CA"


def test_bea_rechaza_una_pagina_de_error_y_series_desconocidas() -> None:
    with pytest.raises(RuntimeError, match="zip"):
        bea.transcribir(b"<html>error</html>", "SAGDP1", url="u")
    with pytest.raises(ValueError):
        bea.parse_datos({"miembro": "SAGDP1__x", "anyos": [], "filas": []}, "SAGDP1.4")


# ── CDC ───────────────────────────────────────────────────────────────────────


def _hoja_cdc(huecos: bool = False) -> list[list[str | None]]:
    anyos = [str(a) for a in range(2023, 1998, -1)] + ["1995", "1990"]
    filas: list[list[str | None]] = [
        ["Marriage rates by State"], [None], ["State", None, "Marriage rate"],
        [None, *anyos], [None]]
    for _, iso, nombre in estados_eeuu.ESTADOS:
        if iso == "US-PR":
            continue
        valor = "---" if huecos and iso == "US-CA" else "4.9000000000000004"
        filas.append([nombre + (" 1" if iso == "US-CA" else ""), *[valor] * len(anyos)])
    filas += [[], ["--- Data not available."]]
    return filas


def test_cdc_transcribe_51_estados_con_huecos() -> None:
    url = cdc_nchs._url("divorce")
    doc = cdc_nchs.transcribir(_hoja_cdc(huecos=True), url=url, sha256="x")
    assert len(doc["filas"]) == 51 and doc["anyos"][0] == 2023 and doc["anyos"][-1] == 1990
    parseadas = cdc_nchs.parse_datos(doc, "divorce", unidad="por 1.000 hab.")
    series = {s.codigo_ine: s for s in parseadas}
    assert "US-CA" not in series                      # solo «---»: sin serie
    assert series["US-NV"].datos[0].valor == pytest.approx(4.9)
    with pytest.raises(RuntimeError):
        cdc_nchs.parse_datos(doc, "marriage")


def test_cdc_falla_si_faltan_estados() -> None:
    with pytest.raises(RuntimeError, match="51"):
        cdc_nchs.transcribir(_hoja_cdc()[:30], url="u", sha256="x")


# ── Census ────────────────────────────────────────────────────────────────────


def _hoja_census() -> list[list[str | None]]:
    filas: list[list[str | None]] = [["Table with row headers…"], ["Table 19…"], ["(Population…)"]]
    cab = ["State", "Total population", "Number in poverty", "Margin of error (±) (29)",
           "Percent in poverty", "Margin of error (±) (29)"]
    bloques = [("2025", "10")] + [(str(a), "11") for a in range(2024, 2017, -1)]
    bloques += [("2017 (4)", "12"), ("2017", "99")]
    bloques += [(str(a), "13") for a in range(2016, 1979, -1)]
    for rotulo, pct in bloques:
        filas.append([rotulo, None, None, None, None, None])
        filas.append(cab)
        for _, iso, nombre in estados_eeuu.ESTADOS:
            if iso != "US-PR":
                filas.append([nombre, "1000", "100", "10", pct, "1"])
    filas.append(["Source: U.S. Census Bureau…", None])
    return filas


def test_census_primer_bloque_de_cada_ano() -> None:
    doc = census_pobreza.transcribir(_hoja_census(), url="u", sha256="x")
    assert len(doc["anyos"]) == 46
    assert doc["anyos"]["2017"]["US-TX"] == "12"      # el (4), no el 99 de la metodología vieja
    series = {s.codigo_ine: s for s in census_pobreza.parse_datos(doc, "pct", unidad="%")}
    assert len(series) == 51
    assert series["US-AL"].datos[0].periodo == "1980"
    assert series["US-AL"].datos[-1].valor == 10.0


def test_census_falla_si_cambia_la_cabecera() -> None:
    hoja = [[c.replace("Percent in poverty", "Pct") if isinstance(c, str) else c for c in f]
            for f in _hoja_census()]
    with pytest.raises(RuntimeError, match="Percent in poverty"):
        census_pobreza.transcribir(hoja, url="u", sha256="x")


# ── Registro y catálogo ───────────────────────────────────────────────────────


def test_las_cuatro_fuentes_tienen_adaptador_y_catalogo_en_adm1() -> None:
    esperado = {"bls_timeseries": 1, "bea_regional": 5, "cdc_nchs_marriage_divorce": 2,
                "census_poverty": 1}
    for fuente in (BLS, BEA, CDC_NCHS, CENSUS_POVERTY):
        assert SOURCES[fuente.source_id] is fuente
        filas = load_series_catalog(source_id=fuente.source_id)
        assert len(filas) == esperado[fuente.source_id]
        assert all(f.nivel_filtro == "adm1" for f in filas)


def test_admitir_solo_estados() -> None:
    s = estados_eeuu.serie("x", "US-CA", [], nombre="", unidad="")
    assert BEA.admitir(s, None, BEA.preparar_ctx(None)).decision == "publicar"  # type: ignore[arg-type]
    s.codigo_ine = "ESP"
    assert BEA.admitir(s, None, BEA.preparar_ctx(None)).decision == "filtrar"  # type: ignore[arg-type]
