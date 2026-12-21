"""Tests de la fuente SEPE (paro registrado por municipio).

Los tres fixtures son recortes de ficheros REALES de la fuente, no datos
inventados: se han filtrado filas, no editado celdas, de modo que las trampas de
formato son exactamente las que publica el SEPE.

  · `sepe_paro_2018_recorte.csv` — Adra, Madrid y Vitoria-Gasteiz en enero y
    febrero de 2018. Trae la trampa del **cero inicial**: en los ficheros de
    2006-2018 las provincias 01-09 vienen con 4 caracteres (`4003`, `1059`)
    mientras Madrid ya viene con 5 (`28079`). Un fixture con solo Madrid no
    detectaria el fallo.

  · `sepe_paro_2023_recorte.csv` — enero de 2023. Trae el marcador de supresion
    **`<5`** en la columna del total (Turrillas), y dos municipios que la fuente
    publica y `geo.municipio` NO tiene (Emperador, Llocnou de la Corona), que es
    el caso de admision no-mapeable.

  · `sepe_paro_2013_s2_transcripcion.json` — la transcripcion que
    `transcribir_xls` produce del XLS legacy del segundo semestre de 2013,
    recortada a seis filas. Es el camino que tapa el hueco de mayo-diciembre de
    2013, y verifica que la lectura del XLS y la del CSV acaban en la misma tabla.

Lo que de verdad se prueba aqui son las tres trampas de parseo (cero inicial,
`<5` y el `.0` del XLS), porque las tres fallan EN SILENCIO: no lanzan, publican
un dato equivocado. La primera dejaria nueve provincias enteras sin casar, la
segunda inventaria municipios con cero paro y la tercera no casaria ningun
codigo.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest import indicadores
from datamaps_ingest.pipeline import CatalogEntry, load_series_catalog
from datamaps_ingest.sources import sepe

FIXTURES = Path(__file__).parent / "fixtures"
CSV_2018 = FIXTURES / "sepe_paro_2018_recorte.csv"
CSV_2023 = FIXTURES / "sepe_paro_2023_recorte.csv"
XLS_2013 = FIXTURES / "sepe_paro_2013_s2_transcripcion.json"


def _entry(serie_externa: str) -> CatalogEntry:
    return CatalogEntry(
        source_id="sepe_paro_municipios",
        serie_externa=serie_externa,
        indicador="paro_registrado",
        nombre="Paro registrado",
        periodicidad="mensual",
        unidad="personas",
        nivel_filtro="municipio",
    )


def _parse(path: Path, serie_externa: str) -> dict[str, sepe.SepeSerie]:
    series = sepe.parse_recurso(
        path.read_bytes(), serie_externa, nombre="Paro registrado", unidad="personas"
    )
    return {s.cod: s for s in series}


# ── `serie_externa`: formato + recurso ────────────────────────────────────────


def test_serie_externa_se_parte_en_formato_y_recurso() -> None:
    assert sepe.parse_serie_externa("csv:2019") == ("csv", "2019")
    assert sepe.parse_serie_externa("xls:segundo_semestre_2013") == (
        "xls",
        "segundo_semestre_2013",
    )


@pytest.mark.parametrize("malo", ["", "2019", "csv:", ":2019", "csv:2019:x"])
def test_serie_externa_mal_formada_lanza(malo: str) -> None:
    with pytest.raises(ValueError, match="mal formada"):
        sepe.parse_serie_externa(malo)


def test_formato_desconocido_lanza() -> None:
    """Antes de descargar nada: un formato que no sabemos leer no es un 404."""
    with pytest.raises(ValueError, match="formato"):
        sepe.parse_serie_externa("xlsx:2019")


def test_la_url_repite_el_formato_como_hace_la_fuente() -> None:
    assert sepe.url_del_recurso("csv:2019").endswith(
        "/Paro_por_municipios_2019_csv.csv"
    )
    assert sepe.url_del_recurso("xls:primer_semestre_2013").endswith(
        "/Paro_por_municipios_primer_semestre_2013_xls.xls"
    )


# ── Trampa 1: el cero inicial del codigo de municipio ─────────────────────────


def test_el_codigo_se_rellena_a_cinco_digitos() -> None:
    """`1001` es `01001`, no el municipio 10.01: la fuente pierde el cero."""
    assert sepe.normalizar_codigo("1059") == "01059"
    assert sepe.normalizar_codigo("4003") == "04003"
    assert sepe.normalizar_codigo("28079") == "28079"


def test_el_codigo_del_xls_pierde_el_float_y_gana_el_cero() -> None:
    """`xlrd` tipa todo numero de un BIFF como float: `1059.0` es `01059`."""
    assert sepe.normalizar_codigo(1059.0) == "01059"
    assert sepe.normalizar_codigo(28079.0) == "28079"


def test_las_provincias_de_un_digito_casan_con_el_codigo_ine_de_geo() -> None:
    """La regresion que importa: sin rellenar, nueve provincias no casan.

    `geo.municipio.codigo_ine` es de 5 caracteres. Si Vitoria-Gasteiz sale como
    `1059`, Alava entera (y Albacete, Alicante, Almeria, Avila, Badajoz,
    Baleares, Barcelona y Burgos) se queda sin un solo dato, y el sintoma es un
    mapa con huecos, no un error.
    """
    series = _parse(CSV_2018, "csv:2018")
    assert set(series) == {"01059", "04003", "28079"}
    assert all(len(c) == 5 for c in series)


# ── Trampa 2: `<5` es supresion, no un numero ─────────────────────────────────


def test_el_marcador_menor_que_cinco_es_nulo_y_deja_rastro() -> None:
    """Turrillas tiene `<5` parados en enero de 2023.

    Publicar 0 diria que no hay ningun parado; publicar 5 diria un numero que la
    fuente no ha dado. Va nulo, con el marcador conservado en `tipo_dato`.
    """
    series = _parse(CSV_2023, "csv:2023")
    dato = series["04094"].datos[0]
    assert dato.valor is None
    assert dato.tipo_dato == "<5"


def test_un_valor_normal_no_lleva_marcador() -> None:
    series = _parse(CSV_2023, "csv:2023")
    dato = series["28079"].datos[0]
    assert dato.valor == 145707  # Madrid, enero de 2023
    assert dato.tipo_dato == ""


def test_un_token_desconocido_lanza_en_vez_de_publicar_un_numero_inventado() -> None:
    """Deriva de formato: descubrirla tarde es haber publicado datos mal leidos."""
    doc = json.loads(XLS_2013.read_text(encoding="utf-8"))
    doc["filas"][2][8] = "n.d."
    payload = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    with pytest.raises(ValueError, match="no numérico"):
        sepe.parse_recurso(
            payload, "xls:segundo_semestre_2013", nombre="Paro", unidad="personas"
        )


# ── Periodo mensual ───────────────────────────────────────────────────────────


def test_el_periodo_usa_el_vocabulario_canonico_mensual() -> None:
    """Mismo formato que el IPC mensual del INE, que la linea temporal ya lee."""
    series = _parse(CSV_2018, "csv:2018")
    datos = sorted(series["28079"].datos, key=lambda d: d.periodo)
    assert [d.periodo for d in datos] == ["2018-M01", "2018-M02"]
    assert [d.periodo_codigo for d in datos] == ["M01", "M02"]
    assert [d.anyo for d in datos] == [2018, 2018]
    assert [d.fecha for d in datos] == [date(2018, 1, 1), date(2018, 2, 1)]


def test_un_mes_ilegible_lanza() -> None:
    doc = json.loads(XLS_2013.read_text(encoding="utf-8"))
    doc["filas"][2][0] = "201399"
    payload = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    with pytest.raises(ValueError, match="mes fuera de rango"):
        sepe.parse_recurso(
            payload, "xls:segundo_semestre_2013", nombre="Paro", unidad="personas"
        )


# ── Una serie = un municipio (lo que hace continua la linea temporal) ─────────


def test_una_serie_por_municipio_con_todos_sus_meses() -> None:
    """El recurso capturado es un AÑO, pero la serie publicada es el municipio.

    Si `cod` incluyera el año, los 23 recursos trocearian cada municipio en 23
    series inconexas y la linea temporal se rompería en cada 1 de enero.
    """
    series = _parse(CSV_2018, "csv:2018")
    assert len(series) == 3
    assert all(len(s.datos) == 2 for s in series.values())
    madrid = series["28079"]
    assert madrid.nivel == "municipio"
    assert madrid.codigo_ine == "28079"
    assert madrid.cod == "28079"
    assert madrid.nombre == "Paro registrado — Madrid"
    assert madrid.unidad == "personas"
    # `metadata` vacio a proposito: un metadata no vacio activa el modelo de
    # variantes de la capa web, y esta pasada publica solo el TOTAL.
    assert madrid.metadata == {}


def test_la_cabecera_y_el_titulo_no_se_cuelan_como_datos() -> None:
    """Se reconoce una fila de datos por su AAAAMM, no por su posicion."""
    series = _parse(CSV_2023, "csv:2023")
    assert "00000" not in series
    assert all(s.cod.isdigit() for s in series.values())


def test_un_fichero_sin_filas_de_datos_lanza() -> None:
    """Un cambio de esquema no debe pasar por "este año no hubo paro"."""
    solo_cabecera = CSV_2018.read_bytes().split(b"\n")[0] + b"\n"
    with pytest.raises(RuntimeError, match="ninguna fila de datos"):
        sepe.parse_recurso(solo_cabecera, "csv:2018", nombre="Paro", unidad="personas")


# ── Trampa 3: el XLS transcrito llega a la misma tabla que el CSV ─────────────


def test_el_xls_transcrito_se_lee_igual_que_el_csv() -> None:
    series = _parse(XLS_2013, "xls:segundo_semestre_2013")
    assert set(series) == {"01059", "04003", "28079"}
    adra = series["04003"]
    assert {d.periodo for d in adra.datos} == {"2013-M07", "2013-M12"}
    julio = next(d for d in adra.datos if d.periodo == "2013-M07")
    assert julio.valor == 3414
    assert julio.fecha == date(2013, 7, 1)


def test_la_transcripcion_conserva_la_identidad_del_xls_original() -> None:
    """El blob deja de ser el fichero, pero no deja de identificarlo."""
    doc = json.loads(XLS_2013.read_text(encoding="utf-8"))
    assert doc["url"].endswith("Paro_por_municipios_segundo_semestre_2013_xls.xls")
    assert doc["bytes_original"] == 10799104
    assert len(doc["sha256_original"]) == 64


def test_una_transcripcion_sin_filas_lanza() -> None:
    payload = json.dumps({"url": "x"}).encode("utf-8")
    with pytest.raises(RuntimeError, match="no trae 'filas'"):
        sepe.parse_recurso(
            payload, "xls:segundo_semestre_2013", nombre="Paro", unidad="personas"
        )


# ── Politica de admision ──────────────────────────────────────────────────────

FUENTE = indicadores.SEPE
CTX = {"28079", "04003", "01059", "04094", "46250"}


def test_publica_los_municipios_con_ubicacion() -> None:
    series = _parse(CSV_2018, "csv:2018")
    for serie in series.values():
        assert FUENTE.admitir(serie, _entry("csv:2018"), CTX).decision == "publicar"


def test_un_municipio_sin_geometria_es_no_mapeable_y_no_se_filtra() -> None:
    """Emperador y Llocnou de la Corona existen y `geo.municipio` no los tiene.

    Son NO-MAPEABLES, no filtrados: filtrarlos diria "fuera de alcance", y no lo
    estan — son municipios españoles que deberiamos saber colocar. El rastro en
    `staging.unmapped_raw_records` es el inventario de lo que le falta a la capa
    geografica, y se pierde si se filtran.
    """
    series = _parse(CSV_2023, "csv:2023")
    for cod in ("46117", "46152"):
        admision = FUENTE.admitir(series[cod], _entry("csv:2023"), CTX)
        assert admision.decision == "no_mapeable"
        assert cod in admision.motivo


def test_el_nivel_filtro_del_catalogo_se_respeta() -> None:
    series = _parse(CSV_2018, "csv:2018")
    entry = CatalogEntry(
        source_id="sepe_paro_municipios",
        serie_externa="csv:2018",
        indicador="paro_registrado",
        nombre="Paro registrado",
        periodicidad="mensual",
        unidad="personas",
        nivel_filtro="provincia",
    )
    assert FUENTE.admitir(series["28079"], entry, CTX).decision == "filtrar"


# ── El catalogo ───────────────────────────────────────────────────────────────


def test_el_catalogo_cubre_la_serie_entera_sin_saltarse_ningun_anio() -> None:
    filas = load_series_catalog(source_id="sepe_paro_municipios")
    recursos = {f.serie_externa for f in filas}
    assert recursos == {f"csv:{a}" for a in range(2006, 2027)} | {
        "xls:primer_semestre_2013",
        "xls:segundo_semestre_2013",
    }


def test_los_dos_xls_estan_para_tapar_2013_y_solo_para_eso() -> None:
    """El CSV de 2013 solo trae enero-abril; sin los XLS, ocho meses del pico
    historico del paro serian un agujero en la serie."""
    filas = {f.serie_externa: f for f in load_series_catalog(source_id="sepe_paro_municipios")}
    xls = [k for k in filas if k.startswith("xls:")]
    assert sorted(xls) == ["xls:primer_semestre_2013", "xls:segundo_semestre_2013"]
    assert "2013" in filas["csv:2013"].notes


def test_todas_las_filas_publican_el_mismo_indicador_y_unidad() -> None:
    """Dos series del mismo indicador en unidades distintas rompen los agregados
    (es lo que vigila `conflictos_de_unidad`)."""
    filas = load_series_catalog(source_id="sepe_paro_municipios")
    assert {f.indicador for f in filas} == {"paro_registrado"}
    assert {f.unidad_publicada for f in filas} == {"personas"}
    assert {f.periodicidad for f in filas} == {"mensual"}
    assert {f.nivel_filtro for f in filas} == {"municipio"}
