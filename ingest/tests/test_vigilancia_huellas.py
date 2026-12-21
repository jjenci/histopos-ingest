"""Huellas de vigilancia (S1) de los cinco adaptadores, con respuestas grabadas.

Ninguna toca la red: `SesionGrabada` sirve respuestas por URL, lanza `HTTPError` en
4xx/5xx como `PoliteSession` y anota cada petición. Las fixtures de INE y Eurostat son
las de sus tests de parseo; las de FMI y Dataverse están escritas a mano en
`fixtures/vigilancia/` con el formato que el código ya parsea. Lo que NO se ha podido
comprobar es que las APIs de hoy respondan exactamente así.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
import requests

from datamaps_ingest import catalog, indicadores, vigilancia
from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.pipeline import CatalogEntry, Huella, SinSoporte
from datamaps_ingest.sources import eurostat, imf, ine, maddison, sepe

FIXTURES = Path(__file__).parent / "fixtures"


def cargar(nombre: str) -> Any:
    return json.loads((FIXTURES / nombre).read_text(encoding="utf-8"))


class SesionGrabada:
    """Doble de `PoliteSession`: `respuestas` mapea URL (o prefijo) a (status, cuerpo, cabs)."""

    def __init__(self, respuestas: dict[str, tuple[int, Any, dict[str, str]]]) -> None:
        self.respuestas = respuestas
        self.pedidas: list[tuple[str, str, dict | None]] = []

    def _servir(self, metodo: str, url: str, headers: dict | None) -> PoliteResponse:
        self.pedidas.append((metodo, url, headers))
        for patron, (status, cuerpo, cabeceras) in self.respuestas.items():
            if url == patron or url.startswith(patron):
                contenido = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()
                if metodo == "HEAD":
                    contenido = b""
                if status >= 400:
                    resp = requests.Response()
                    resp.status_code = status
                    raise requests.HTTPError(f"{status} {url}", response=resp)
                return PoliteResponse(url, status, contenido, cabeceras)
        raise AssertionError(f"petición no grabada: {metodo} {url}")

    def get(self, url: str, *, params: dict | None = None, headers: dict | None = None):
        return self._servir("GET", url, headers)

    def head(self, url: str, headers: dict | None = None):
        return self._servir("HEAD", url, headers)


def entrada(source_id: str, serie_externa: str, tipo: str = "") -> CatalogEntry:
    return CatalogEntry(
        source_id=source_id, serie_externa=serie_externa, indicador="x", nombre="n",
        periodicidad="anual", unidad="u", tipo=tipo,
    )


# ── INE ───────────────────────────────────────────────────────────────────────

INE_TABLA = cargar("ine_tabla_sample.json")


def _nult1(payload: list[dict]) -> list[dict]:
    """Lo que devuelve `DATOS_TABLA/{id}?nult=1`: el último dato de cada serie."""
    return [{**copy.deepcopy(s), "Data": copy.deepcopy((s.get("Data") or [])[-1:])}
            for s in payload]


def _ine(tabla: list[dict], serie: dict | None = None) -> SesionGrabada:
    resp = {
        ine.tabla_url("2852", nult=1): (200, tabla, {}),
        ine.tabla_url("50902", nult=1): (200, tabla, {}),
    }
    if serie is not None:
        resp[ine.serie_url("CNTR4865", nult=1)] = (200, serie, {})
    return SesionGrabada(resp)


ENTRADAS_INE = [entrada("ine_datos_abiertos", "2852", "tabla"),
                entrada("ine_datos_abiertos", "50902|Índices y Tasas=Índice", "tabla")]


def test_ine_pide_el_ultimo_dato_de_cada_tabla_una_vez() -> None:
    ses = _ine(_nult1(INE_TABLA))
    huella = ine.huella_recursos(ses, ENTRADAS_INE)  # type: ignore[arg-type]
    assert sorted(u for _, u, _ in ses.pedidas) == sorted(
        [ine.tabla_url("2852", nult=1), ine.tabla_url("50902", nult=1)]
    )
    assert huella.metodo == "api_fecha" and set(huella.por_serie) == {"2852", "50902"}


def test_ine_la_misma_respuesta_da_la_misma_huella() -> None:
    a = ine.huella_recursos(_ine(_nult1(INE_TABLA)), ENTRADAS_INE)  # type: ignore[arg-type]
    b = ine.huella_recursos(_ine(copy.deepcopy(_nult1(INE_TABLA))), ENTRADAS_INE)  # type: ignore[arg-type]
    assert a == b


def test_ine_un_periodo_nuevo_o_un_valor_revisado_cambia_la_huella() -> None:
    base = ine.huella_recursos(_ine(_nult1(INE_TABLA)), ENTRADAS_INE)  # type: ignore[arg-type]
    nuevo_periodo = _nult1(INE_TABLA)
    nuevo_periodo[0]["Data"][0]["Fecha"] = "2023-01-01T00:00:00.000+01:00"
    revisado = _nult1(INE_TABLA)
    revisado[0]["Data"][0]["Valor"] = 1.0
    h1 = ine.huella_recursos(_ine(nuevo_periodo), ENTRADAS_INE)  # type: ignore[arg-type]
    h2 = ine.huella_recursos(_ine(revisado), ENTRADAS_INE)  # type: ignore[arg-type]
    assert len({base.valor, h1.valor, h2.valor}) == 3
    # Un periodo nuevo no cambia la FORMA: son las mismas series.
    assert h1.forma == base.forma == h2.forma


def test_ine_una_serie_nueva_en_la_tabla_cambia_la_forma() -> None:
    base = ine.huella_recursos(_ine(_nult1(INE_TABLA)), ENTRADAS_INE)  # type: ignore[arg-type]
    mas = _nult1(INE_TABLA) + [{"COD": "DPOP99", "Nombre": "Nueva", "MetaData": [], "Data": []}]
    nueva = ine.huella_recursos(_ine(mas), ENTRADAS_INE)  # type: ignore[arg-type]
    assert nueva.valor != base.valor
    assert vigilancia.formas_distintas(base.forma, nueva.forma)


def test_ine_una_tabla_nueva_en_el_catalogo_no_es_cambio_estructural() -> None:
    base = ine.huella_recursos(_ine(_nult1(INE_TABLA)), ENTRADAS_INE[:1])  # type: ignore[arg-type]
    ampliada = ine.huella_recursos(_ine(_nult1(INE_TABLA)), ENTRADAS_INE)  # type: ignore[arg-type]
    assert ampliada.valor != base.valor        # hay algo nuevo que ingerir
    assert not vigilancia.formas_distintas(base.forma, ampliada.forma)


def test_ine_las_series_sueltas_se_piden_por_datos_serie() -> None:
    serie = {"COD": "CNTR4865", "Nombre": "PIB", "MetaData": [],
             "Data": [{"Fecha": "2026-04-01T00:00:00.000+02:00", "Valor": 101.2}]}
    ses = _ine(_nult1(INE_TABLA), serie)
    ine.huella_recursos(ses, ENTRADAS_INE + [entrada("ine", "CNTR4865", "serie")])  # type: ignore[arg-type]
    assert ine.serie_url("CNTR4865", nult=1) in [u for _, u, _ in ses.pedidas]


def test_ine_sin_entradas_es_sin_soporte() -> None:
    with pytest.raises(SinSoporte):
        ine.huella_recursos(SesionGrabada({}), [])  # type: ignore[arg-type]


# ── Eurostat ──────────────────────────────────────────────────────────────────

EUROSTAT = cargar("eurostat_nama_10r_3gdp_recorte.json")
ENTRADAS_EUROSTAT = [entrada("eurostat_dissemination", "nama_10r_3gdp:unit=MIO_EUR")]


def _eurostat(payload: dict) -> SesionGrabada:
    url = eurostat.dataset_url("nama_10r_3gdp", {"unit": "MIO_EUR"}) + "&lastTimePeriod=1"
    return SesionGrabada({url: (200, payload, {})})


def test_eurostat_pide_solo_el_ultimo_periodo() -> None:
    ses = _eurostat(EUROSTAT)
    huella = eurostat.huella_datasets(ses, ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    (_, url, _), = ses.pedidas
    assert url.endswith("&lastTimePeriod=1") and "unit=MIO_EUR" in url
    assert huella.detalle == {"datasets": 1}


def test_eurostat_igual_misma_huella_y_updated_cambiado_otra() -> None:
    a = eurostat.huella_datasets(_eurostat(EUROSTAT), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    b = eurostat.huella_datasets(_eurostat(copy.deepcopy(EUROSTAT)), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    assert a == b
    nuevo = copy.deepcopy(EUROSTAT)
    nuevo["updated"] = "2026-06-01T11:00:00+0200"
    c = eurostat.huella_datasets(_eurostat(nuevo), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    assert c.valor != a.valor and c.forma == a.forma


def test_eurostat_un_periodo_nuevo_cambia_la_huella() -> None:
    a = eurostat.huella_datasets(_eurostat(EUROSTAT), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    nuevo = copy.deepcopy(EUROSTAT)
    nuevo["dimension"]["time"]["category"]["index"]["2024"] = 3
    b = eurostat.huella_datasets(_eurostat(nuevo), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    assert b.valor != a.valor


def test_eurostat_una_dimension_nueva_cambia_la_forma_pero_no_el_numero_de_regiones() -> None:
    a = eurostat.huella_datasets(_eurostat(EUROSTAT), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    mas_regiones = copy.deepcopy(EUROSTAT)
    mas_regiones["size"][2] += 100
    b = eurostat.huella_datasets(_eurostat(mas_regiones), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    assert not vigilancia.formas_distintas(a.forma, b.forma)

    con_dim = copy.deepcopy(EUROSTAT)
    con_dim["id"].insert(1, "sex")
    con_dim["size"].insert(1, 3)
    c = eurostat.huella_datasets(_eurostat(con_dim), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]
    assert vigilancia.formas_distintas(a.forma, c.forma)
    assert eurostat.forma_dataset(con_dim) == "freq:1,sex:3,unit:1,geo"


def test_eurostat_respuesta_que_no_es_json_stat_es_error() -> None:
    with pytest.raises(RuntimeError, match="JSON-stat"):
        eurostat.huella_datasets(_eurostat({"error": "x"}), ENTRADAS_EUROSTAT)  # type: ignore[arg-type]


# ── Maddison ──────────────────────────────────────────────────────────────────

DATAVERSE = cargar("vigilancia/dataverse_mpd.json")


def _dataverse(payload: dict) -> SesionGrabada:
    return SesionGrabada({maddison.dataset_url(): (200, payload, {})})


def test_maddison_no_baja_el_excel() -> None:
    ses = _dataverse(DATAVERSE)
    maddison.huella_release(ses)  # type: ignore[arg-type]
    assert [u for _, u, _ in ses.pedidas] == [maddison.dataset_url()]


def test_maddison_igual_misma_huella_y_checksum_o_version_distintos_otra() -> None:
    a = maddison.huella_release(_dataverse(DATAVERSE))  # type: ignore[arg-type]
    assert a == maddison.huella_release(_dataverse(copy.deepcopy(DATAVERSE)))  # type: ignore[arg-type]
    cambio = copy.deepcopy(DATAVERSE)
    cambio["data"]["latestVersion"]["files"][0]["dataFile"]["checksum"]["value"] = "f" * 40
    version = copy.deepcopy(DATAVERSE)
    version["data"]["latestVersion"]["versionMinorNumber"] = 1
    hechos = copy.deepcopy(DATAVERSE)
    hechos["data"]["latestVersion"]["releaseTime"] = "2025-01-01T00:00:00Z"
    valores = {maddison.huella_release(_dataverse(p)).valor  # type: ignore[arg-type]
               for p in (cambio, version, hechos)}
    assert a.valor not in valores and len(valores) == 3


def test_maddison_un_fichero_nuevo_en_el_release_cambia_la_forma_no_el_contenido() -> None:
    a = maddison.huella_release(_dataverse(DATAVERSE))  # type: ignore[arg-type]
    mas = copy.deepcopy(DATAVERSE)
    mas["data"]["latestVersion"]["files"].append(
        {"dataFile": {"id": 1, "filename": "notas.pdf", "filesize": 1, "checksum": {}}})
    b = maddison.huella_release(_dataverse(mas))  # type: ignore[arg-type]
    assert b.valor == a.valor and vigilancia.formas_distintas(a.forma, b.forma)


def test_maddison_si_desaparece_el_excel_la_forma_cambia() -> None:
    sin = copy.deepcopy(DATAVERSE)
    sin["data"]["latestVersion"]["files"].pop(0)
    a = maddison.huella_release(_dataverse(DATAVERSE))  # type: ignore[arg-type]
    b = maddison.huella_release(_dataverse(sin))  # type: ignore[arg-type]
    assert b.detalle == {"fichero_ausente": maddison.FICHERO}
    assert b.valor != a.valor and vigilancia.formas_distintas(a.forma, b.forma)


# ── SEPE (HEAD) ───────────────────────────────────────────────────────────────

ENTRADAS_SEPE = [entrada("sepe_paro_municipios", f"csv:{a}") for a in (2024, 2025, 2026)] + [
    entrada("sepe_paro_municipios", "xls:primer_semestre_2013")]
HEAD_OK = {"ETag": '"abc"', "Last-Modified": "Mon, 01 Oct 2026 08:00:00 GMT",
           "Content-Length": "2048"}


def _sepe(cabeceras: dict[str, dict[str, str]], proximo: tuple[int, dict[str, str]] = (404, {})):
    resp = {sepe.url_del_recurso(f"csv:{a}"): (200, b"", c) for a, c in cabeceras.items()}
    resp[sepe.url_del_recurso("csv:2027")] = (proximo[0], b"", proximo[1])
    return SesionGrabada(resp)


def test_sepe_hace_head_de_los_dos_ultimos_y_sonda_el_siguiente() -> None:
    ses = _sepe({2025: HEAD_OK, 2026: HEAD_OK})
    huella = sepe.huella_head(ses, ENTRADAS_SEPE)  # type: ignore[arg-type]
    assert [(m, u.rsplit("_", 2)[-2]) for m, u, _ in ses.pedidas] == [
        ("HEAD", "2025"), ("HEAD", "2026"), ("HEAD", "2027")]
    assert set(huella.por_serie) == {"csv:2025", "csv:2026"} and huella.metodo == "head"
    assert "no_catalogado" not in huella.detalle           # 404: el año siguiente no existe


def test_sepe_etag_o_last_modified_distintos_cambian_la_huella() -> None:
    a = sepe.huella_head(_sepe({2025: HEAD_OK, 2026: HEAD_OK}), ENTRADAS_SEPE)  # type: ignore[arg-type]
    b = sepe.huella_head(_sepe({2025: HEAD_OK, 2026: HEAD_OK}), ENTRADAS_SEPE)  # type: ignore[arg-type]
    assert a == b
    otro_etag = {**HEAD_OK, "ETag": '"def"'}
    otra_fecha = {**HEAD_OK, "Last-Modified": "Tue, 01 Nov 2026 08:00:00 GMT"}
    c = sepe.huella_head(_sepe({2025: HEAD_OK, 2026: otro_etag}), ENTRADAS_SEPE)  # type: ignore[arg-type]
    d = sepe.huella_head(_sepe({2025: otra_fecha, 2026: HEAD_OK}), ENTRADAS_SEPE)  # type: ignore[arg-type]
    assert len({a.valor, c.valor, d.valor}) == 3


def test_sepe_cabeceras_en_minusculas_tambien_valen() -> None:
    bajas = {k.lower(): v for k, v in HEAD_OK.items()}
    a = sepe.huella_head(_sepe({2025: HEAD_OK, 2026: HEAD_OK}), ENTRADAS_SEPE)  # type: ignore[arg-type]
    b = sepe.huella_head(_sepe({2025: bajas, 2026: bajas}), ENTRADAS_SEPE)  # type: ignore[arg-type]
    assert a.valor == b.valor


def test_sepe_un_ano_nuevo_publicado_y_no_catalogado_se_senala() -> None:
    ses = _sepe({2025: HEAD_OK, 2026: HEAD_OK}, proximo=(200, {"Content-Length": "10"}))
    huella = sepe.huella_head(ses, ENTRADAS_SEPE)  # type: ignore[arg-type]
    assert huella.detalle["no_catalogado"] == ["csv:2027"]
    # La huella de lo catalogado no se mueve por ello.
    base = sepe.huella_head(_sepe({2025: HEAD_OK, 2026: HEAD_OK}), ENTRADAS_SEPE)  # type: ignore[arg-type]
    assert huella.valor == base.valor


def test_sepe_un_200_con_html_en_el_ano_siguiente_es_un_404_maquillado() -> None:
    ses = _sepe({2025: HEAD_OK, 2026: HEAD_OK},
                proximo=(200, {"Content-Type": "text/html; charset=utf-8"}))
    assert "no_catalogado" not in sepe.huella_head(ses, ENTRADAS_SEPE).detalle  # type: ignore[arg-type]


def test_sepe_un_404_en_un_recurso_catalogado_es_error() -> None:
    ses = SesionGrabada({sepe.url_del_recurso("csv:2026"): (404, b"", {})})
    with pytest.raises(requests.HTTPError):
        sepe.huella_head(ses, ENTRADAS_SEPE[2:3])  # type: ignore[arg-type]


def test_sepe_un_head_sin_validadores_es_sin_soporte() -> None:
    ses = _sepe({2025: {}, 2026: {}})
    with pytest.raises(SinSoporte, match="HEAD sin ETag"):
        sepe.huella_head(ses, ENTRADAS_SEPE)  # type: ignore[arg-type]


def test_sepe_ignora_los_xls_semestrales_de_2013() -> None:
    solo_xls = [entrada("sepe_paro_municipios", "xls:primer_semestre_2013")]
    with pytest.raises(SinSoporte):
        sepe.huella_head(SesionGrabada({}), solo_xls)  # type: ignore[arg-type]


# ── FMI ───────────────────────────────────────────────────────────────────────

IMF_IND = cargar("vigilancia/imf_indicators.json")
ENTRADAS_IMF = [entrada("imf_weo_2026_10", c) for c in ("NGDPD", "NGDPDPC")]


def _imf(payload: dict, status: int = 200) -> SesionGrabada:
    return SesionGrabada({imf.indicators_url(): (status, payload, {})})


def test_imf_una_sola_peticion_para_todos_los_indicadores() -> None:
    ses = _imf(IMF_IND)
    huella = imf.huella_indicadores(ses, ENTRADAS_IMF, dataset="WEO")  # type: ignore[arg-type]
    assert [u for _, u, _ in ses.pedidas] == [imf.indicators_url()]
    assert set(huella.por_serie) == {"NGDPD", "NGDPDPC"}


def test_imf_last_modified_cambiado_da_otra_huella_y_solo_cuenta_su_dataset() -> None:
    a = imf.huella_indicadores(_imf(IMF_IND), ENTRADAS_IMF, dataset="WEO")  # type: ignore[arg-type]
    otro_dataset = copy.deepcopy(IMF_IND)
    otro_dataset["indicators"]["GGXWDG_NGDP"]["last-modified"] = "2027-01-01 00:00:00"
    assert imf.huella_indicadores(_imf(otro_dataset), ENTRADAS_IMF, dataset="WEO") == a  # type: ignore[arg-type]
    cambio = copy.deepcopy(IMF_IND)
    cambio["indicators"]["NGDPD"]["last-modified"] = "2026-11-02 09:00:00"
    b = imf.huella_indicadores(_imf(cambio), ENTRADAS_IMF, dataset="WEO")  # type: ignore[arg-type]
    assert b.valor != a.valor and b.forma == a.forma


def test_imf_un_vintage_nuevo_es_un_cambio_estructural_no_datos_nuevos() -> None:
    a = imf.huella_indicadores(_imf(IMF_IND), ENTRADAS_IMF, dataset="WEO")  # type: ignore[arg-type]
    nuevo = copy.deepcopy(IMF_IND)
    for i in nuevo["indicators"].values():
        i["source"] = i["source"].replace("October 2026", "April 2027")
        i["last-modified"] = "2027-04-14 10:00:00"
    b = imf.huella_indicadores(_imf(nuevo), ENTRADAS_IMF, dataset="WEO")  # type: ignore[arg-type]
    assert vigilancia.clasificar(
        vigilancia.Estado("imf", huella=a.valor, huella_ingerida=a.valor, forma=a.forma), b
    ) == "estructural"


def test_imf_un_indicador_que_desaparece_es_estructural() -> None:
    a = imf.huella_indicadores(_imf(IMF_IND), ENTRADAS_IMF, dataset="WEO")  # type: ignore[arg-type]
    menos = copy.deepcopy(IMF_IND)
    del menos["indicators"]["NGDPDPC"]
    b = imf.huella_indicadores(_imf(menos), ENTRADAS_IMF, dataset="WEO")  # type: ignore[arg-type]
    assert b.detalle["ausentes"] == ["NGDPDPC"]
    assert vigilancia.formas_distintas(a.forma, b.forma)


def test_imf_un_403_es_http_error_que_el_watcher_registra() -> None:
    with pytest.raises(requests.HTTPError) as exc:
        imf.huella_indicadores(_imf({}, status=403), ENTRADAS_IMF, dataset="WEO")  # type: ignore[arg-type]
    assert exc.value.response.status_code == 403


# ── Los adaptadores registrados ───────────────────────────────────────────────


def test_los_cinco_adaptadores_declaran_huella_y_el_resto_no_hace_falta() -> None:
    con = {sid for sid, s in indicadores.SOURCES.items() if hasattr(s, "huella")}
    assert {"ine_datos_abiertos", "eurostat_dissemination", "ggdc_mpd_2023",
            "sepe_paro_municipios", "imf_weo_2026_10"} <= con


def test_la_huella_del_adaptador_delega_en_su_modulo() -> None:
    fuente = indicadores.SOURCES["imf_weo_2026_10"]
    huella = fuente.huella(_imf(IMF_IND), ENTRADAS_IMF)  # type: ignore[attr-defined]
    assert isinstance(huella, Huella) and huella.metodo == "api_fecha"
    huella = indicadores.SOURCES["ggdc_mpd_2023"].huella(_dataverse(DATAVERSE), [])  # type: ignore[attr-defined]
    assert huella.metodo == "release"


# ── El calendario real ────────────────────────────────────────────────────────


def test_el_csv_del_calendario_es_valido_y_coherente_con_los_adaptadores() -> None:
    filas = vigilancia.load_calendario()
    assert filas
    catalogo = {r.source_id for r in catalog.load_source_catalog()}
    assert vigilancia.validar_calendario(
        filas, catalogo, adaptadores=vigilancia.fuentes_vigilables()) == []


def test_catalog_validate_tambien_valida_el_calendario() -> None:
    from click.testing import CliRunner

    from datamaps_ingest.cli import main

    r = CliRunner().invoke(main, ["catalog-validate"])
    assert r.exit_code == 0, r.output
    assert "Calendario de vigilancia: 9 fuentes" in r.output
