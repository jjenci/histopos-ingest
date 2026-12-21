"""Tests de la fuente Eurostat (datos regionales por NUTS).

Los dos fixtures son respuestas REALES de la API, pedidas con pocas `geo` y pocos
años para que quepan en el repositorio. No están editadas a mano: se capturaron
así, de modo que la estructura del índice aplanado es exactamente la que sirve
Eurostat.

  · `eurostat_nama_10r_3gdp_recorte.json` — PIB en M€ para 7 regiones × 3 años.
    Trae de fábrica los cinco casos de admisión que hay que cubrir: NUTS 2 (ES51),
    NUTS 3 (ES511, ES512), una isla que NO mapea a provincia (ES532 Mallorca), un
    NUTS 1 (ES5), el Extra-Regio (ESZZZ) y una región de otro país (FR10).

  · `eurostat_lfst_r_lfu3rt_recorte.json` — paro para 2 regiones × 3 años. Sirve
    para dos cosas que el otro no cubre: tiene SIETE dimensiones con `geo` en la
    posición 5 (no en la 2), así que verifica que el decodificador lee el orden de
    `id` y no una posición fija; y trae celdas que solo aparecen en `status`, sin
    valor.

El decodificador del índice aplanado es lo que de verdad se prueba aquí: es donde
se esconden los errores de esta fuente, porque un off-by-one da datos de otra
región sin que nada falle.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest import indicadores
from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.pipeline import CatalogEntry, load_series_catalog
from datamaps_ingest.sources import eurostat

FIXTURES = Path(__file__).parent / "fixtures"
PIB = FIXTURES / "eurostat_nama_10r_3gdp_recorte.json"
PARO = FIXTURES / "eurostat_lfst_r_lfu3rt_recorte.json"

SERIE_PIB = "nama_10r_3gdp:unit=MIO_EUR"
SERIE_PARO = "lfst_r_lfu3rt:age=Y15-74:isced11=TOTAL:sex=T:unit=PC"


def _pib() -> dict:
    return json.loads(PIB.read_text(encoding="utf-8"))


def _paro() -> dict:
    return json.loads(PARO.read_text(encoding="utf-8"))


class SessionDeFixture:
    """Doble de `PoliteSession` que devuelve un payload fijo y registra la URL."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.urls: list[str] = []

    def get(self, url: str, *, params: dict | None = None) -> PoliteResponse:
        self.urls.append(url)
        return PoliteResponse(
            url=url,
            status=200,
            content=json.dumps(self.payload, ensure_ascii=False).encode("utf-8"),
            headers={"content-type": "application/json"},
        )


# ── El índice aplanado ────────────────────────────────────────────────────────


def test_decodifica_el_valor_conocido_de_barcelona() -> None:
    """El ancla de toda la fuente: ES511 en 2022 vale 191.251,4 M€.

    Comprobado contra la web de Eurostat. Si el decodificador se desplaza una
    celda, este número cae en otra provincia o en otro año y el resto de tests
    seguiría pasando.
    """
    celdas = {
        (geo, tiempo): valor for geo, tiempo, valor, _ in eurostat.decodificar(_pib())
    }
    assert celdas[("ES511", "2022")] == 191251.4
    # Los vecinos inmediatos en el índice, para fijar que no hay desplazamiento:
    # el anterior es el mismo territorio un año antes y el siguiente, un año después.
    assert celdas[("ES511", "2021")] == 173917.4
    assert celdas[("ES511", "2023")] == 209563.8
    # Y la región de al lado en el eje `geo`, que es el error de off-by-one grande.
    assert celdas[("ES512", "2022")] == 26290.9


def test_decodifica_todas_las_celdas_del_recorte() -> None:
    """21 celdas = 7 geo × 3 años, cada una en su sitio."""
    celdas = list(eurostat.decodificar(_pib()))
    assert len(celdas) == 21
    geos = {c[0] for c in celdas}
    assert geos == {"ES5", "ES51", "ES511", "ES512", "ES532", "ESZZZ", "FR10"}
    assert {c[1] for c in celdas} == {"2021", "2022", "2023"}
    # Cada (geo, año) aparece exactamente una vez.
    assert len({(c[0], c[1]) for c in celdas}) == 21


def test_strides_row_major() -> None:
    """La aritmética del índice, aislada: row-major sobre `size`."""
    assert eurostat._strides([1, 1, 7, 3]) == [21, 21, 3, 1]
    assert eurostat._strides([2, 3, 4]) == [12, 4, 1]
    assert eurostat._strides([5]) == [1]


def test_la_posicion_de_geo_se_lee_de_id_no_se_supone() -> None:
    """En `lfst_r_lfu3rt` hay 7 dimensiones y `geo` es la 6ª, no la 3ª.

    Un decodificador que diera por hecha la forma de `nama_10r_3gdp` leería aquí
    la dimensión equivocada. Los valores esperados vienen de la web de Eurostat.
    """
    payload = _paro()
    assert payload["id"].index("geo") == 5  # el fixture es real: si cambia, el test avisa
    celdas = {(g, t): v for g, t, v, _ in eurostat.decodificar(payload)}
    assert celdas[("ES51", "2000")] == 8.8
    assert celdas[("ES51", "2002")] == 9.5
    assert celdas[("ES64", "2000")] == 21.2


# ── `status`: banderas y celdas suprimidas ────────────────────────────────────


def test_las_banderas_de_status_viajan_a_tipo_dato() -> None:
    estados = {(g, t): s for g, t, _v, s in eurostat.decodificar(_pib())}
    assert estados[("ES511", "2023")] == "p"   # provisional
    assert estados[("ES511", "2022")] == ""    # sin bandera
    estados_paro = {(g, t): s for g, t, _v, s in eurostat.decodificar(_paro())}
    assert estados_paro[("ES51", "2001")] == "b"   # ruptura de serie
    assert estados_paro[("ES64", "2000")] == "u"   # poco fiable


def test_las_celdas_solo_con_status_salen_con_valor_none() -> None:
    """La fuente marca la celda pero no publica número: es 'suprimido', no 'cero'.

    ES64 (Melilla) en 2001 y 2002 aparece en `status` (`bu`, `u`) y NO en `value`.
    Perder esa marca confundiría "la fuente lo suprimió" con "nunca existió".
    """
    celdas = {(g, t): (v, s) for g, t, v, s in eurostat.decodificar(_paro())}
    assert celdas[("ES64", "2001")] == (None, "bu")
    assert celdas[("ES64", "2002")] == (None, "u")
    # Y no se inventa un cero en ningún sitio.
    assert all(v != 0 for v, _ in celdas.values() if v is not None)


def test_las_celdas_ausentes_no_se_emiten() -> None:
    """Ausente de `value` y de `status` = no hay dato, y no se fabrica ninguno."""
    payload = _pib()
    del payload["value"]["7"]          # ES511 / 2022
    payload["status"].pop("7", None)
    celdas = {(g, t) for g, t, _v, _s in eurostat.decodificar(payload)}
    assert ("ES511", "2022") not in celdas
    assert len(celdas) == 20


# ── El invariante de las dimensiones filtradas ────────────────────────────────


def test_una_dimension_sin_filtrar_es_un_error_duro() -> None:
    """Sin filtrar `sex`, las celdas de hombres y mujeres caerían en la misma serie.

    Es el fallo que no se ve mirando el mapa: los números salen, pero son de otra
    cosa. Mejor reventar la ingesta que publicar eso.
    """
    payload = _pib()
    payload["id"].insert(2, "sex")
    payload["size"].insert(2, 3)
    with pytest.raises(RuntimeError, match="dimensiones sin filtrar"):
        list(eurostat.decodificar(payload))


def test_falta_una_dimension_obligatoria() -> None:
    payload = _pib()
    i = payload["id"].index("time")
    payload["id"].pop(i)
    payload["size"].pop(i)
    with pytest.raises(RuntimeError, match="'time'"):
        list(eurostat.decodificar(payload))


# ── `serie_externa` y URL ─────────────────────────────────────────────────────


def test_serie_externa_lleva_dataset_y_filtros() -> None:
    dataset, filtros = eurostat.parse_serie_externa(SERIE_PARO)
    assert dataset == "lfst_r_lfu3rt"
    assert filtros == {
        "age": "Y15-74", "isced11": "TOTAL", "sex": "T", "unit": "PC",
    }


def test_serie_externa_sin_filtros() -> None:
    assert eurostat.parse_serie_externa("demo_r_pjangrp3") == ("demo_r_pjangrp3", {})


def test_serie_externa_mal_escrita() -> None:
    with pytest.raises(ValueError, match="sin '='"):
        eurostat.parse_serie_externa("nama_10r_3gdp:unit")


def test_la_url_es_estable_pase_lo_que_pase_con_el_orden() -> None:
    """La URL es la clave de `raw_documents`: si variara, cada captura crearía
    un documento nuevo y la idempotencia del raw lake se perdería."""
    a = eurostat.dataset_url("d", {"unit": "PC", "age": "TOTAL", "sex": "T"})
    b = eurostat.dataset_url("d", {"sex": "T", "unit": "PC", "age": "TOTAL"})
    assert a == b
    assert a == f"{eurostat.BASE_URL}/d?format=JSON&lang=EN&age=TOTAL&sex=T&unit=PC"


def test_fetch_pide_el_dataset_con_sus_filtros() -> None:
    session = SessionDeFixture(_pib())
    url, resp, payload = eurostat.fetch_dataset(session, SERIE_PIB)
    assert session.urls == [url]
    assert "nama_10r_3gdp?" in url and "unit=MIO_EUR" in url
    assert resp.status == 200
    assert payload["id"] == ["freq", "unit", "geo", "time"]


def test_fetch_rechaza_un_documento_que_no_es_jsonstat() -> None:
    session = SessionDeFixture({"mensaje": "no existe"})
    with pytest.raises(RuntimeError, match="JSON-stat"):
        eurostat.fetch_dataset(session, SERIE_PIB)


# ── El parser ─────────────────────────────────────────────────────────────────


def test_parse_produce_una_serie_por_region() -> None:
    series = eurostat.parse_dataset(_pib(), SERIE_PIB, nombre="PIB", unidad="M€")
    assert len(series) == 7
    por_cod = {s.cod: s for s in series}
    bcn = por_cod[f"{SERIE_PIB}:ES511"]
    assert bcn.unidad == "M€"
    assert [d.periodo for d in bcn.datos] == ["2021", "2022", "2023"]
    assert [d.anyo for d in bcn.datos] == [2021, 2022, 2023]
    assert all(d.periodo_codigo == "A" and d.fecha is None for d in bcn.datos)
    assert bcn.datos[1].valor == 191251.4
    assert bcn.datos[2].tipo_dato == "p"


def test_el_parser_deja_el_territorio_sin_resolver() -> None:
    """El parser es puro: no sabe de CCAA ni de provincias, eso lo hace `admitir`."""
    series = eurostat.parse_dataset(_pib(), SERIE_PIB)
    assert {s.nivel for s in series} == {eurostat.NIVEL_SIN_RESOLVER}
    assert {s.codigo_ine for s in series} == {
        "ES5", "ES51", "ES511", "ES512", "ES532", "ESZZZ", "FR10"
    }


def test_el_parser_no_filtra_nada() -> None:
    """Filtrar es política de admisión, no del parser (igual que en el FMI)."""
    series = eurostat.parse_dataset(_pib(), SERIE_PIB)
    assert f"{SERIE_PIB}:ESZZZ" in {s.cod for s in series}
    assert f"{SERIE_PIB}:FR10" in {s.cod for s in series}


def test_metadata_vacio() -> None:
    """Un metadata no vacío rompe el modelo de variante de la capa web."""
    series = eurostat.parse_dataset(_pib(), SERIE_PIB)
    assert all(s.metadata == {} for s in series)


def test_el_updated_del_dataset_viaja_en_el_payload() -> None:
    """Es lo que sustituye al vintage en el `source_id` (ver la 045)."""
    assert eurostat.actualizado(_pib()).startswith("2026-02-10")


# ── La política de admisión: NUTS → ubicación ─────────────────────────────────

# Mapa mínimo, con la forma que devuelve `EurostatSource.preparar_ctx`.
CTX = {
    "ES51": ("ccaa", "09"),        # Cataluña
    "ES511": ("provincia", "08"),  # Barcelona
    "ES512": ("provincia", "17"),  # Girona
    "ES64": ("ccaa", "19"),        # Melilla
}

ENTRY = CatalogEntry(
    source_id="eurostat_dissemination",
    serie_externa=SERIE_PIB,
    indicador="pib_eur",
    nombre="PIB",
    periodicidad="anual",
    unidad="M€",
)


def _admitidas(entry: CatalogEntry = ENTRY) -> dict[str, tuple[str, str]]:
    fuente = indicadores.EurostatSource()
    out = {}
    for serie in eurostat.parse_dataset(_pib(), entry.serie_externa):
        nuts = serie.codigo_ine
        if fuente.admitir(serie, entry, CTX).decision == "publicar":
            out[nuts] = (serie.nivel, serie.codigo_ine)
    return out


def test_una_captura_sirve_los_dos_niveles() -> None:
    """Lo que hace barata esta fuente: NUTS 2 y NUTS 3 llegan en la misma respuesta."""
    admitidas = _admitidas()
    assert admitidas == {
        "ES51": ("ccaa", "09"),
        "ES511": ("provincia", "08"),
        "ES512": ("provincia", "17"),
    }


def test_se_filtra_lo_que_no_es_ubicacion_nuestra() -> None:
    """NUTS 1, Extra-Regio, otros países y las islas: válidos en la fuente, no aquí."""
    fuente = indicadores.EurostatSource()
    for nuts in ("ES5", "ESZZZ", "FR10", "ES532"):
        serie = next(
            s for s in eurostat.parse_dataset(_pib(), SERIE_PIB) if s.codigo_ine == nuts
        )
        admision = fuente.admitir(serie, ENTRY, CTX)
        # `filtrar`, NO `no_mapeable`: son entidades que sabemos colocar fuera de
        # alcance, no datos que deberíamos saber colocar y no sabemos.
        assert admision.decision == "filtrar", nuts


def test_la_isla_de_mallorca_no_se_cuela_como_provincia() -> None:
    """Baleares y Canarias se desagregan en islas: 3 provincias se quedan sin dato.

    Sumarlas en la ingesta metería un número RECONSTRUIDO en `observacion`
    indistinguible de uno observado, que es lo que el eje de procedencia existe
    para impedir.
    """
    assert "ES532" not in _admitidas()


def test_nivel_filtro_restringe_a_un_solo_nivel() -> None:
    entry = CatalogEntry(**{**ENTRY.__dict__, "nivel_filtro": "ccaa"})
    assert _admitidas(entry) == {"ES51": ("ccaa", "09")}


# ── El catálogo ───────────────────────────────────────────────────────────────


def test_la_fuente_esta_registrada() -> None:
    fuente = indicadores.get_source("eurostat_dissemination")
    assert isinstance(fuente, indicadores.EurostatSource)
    # Sin sufijo de vintage: es un flujo continuo (ver la 045).
    assert not fuente.source_id[-8:].replace("_", "").isdigit()


def test_las_series_catalogadas_son_parseables() -> None:
    filas = load_series_catalog(source_id="eurostat_dissemination")
    # 6 regionales (migración 045) + 19 por país (092) + 14 de la 094 (trimestrales,
    # semestrales, PIB en euros y desgloses por sexo) + la prima de riesgo (101).
    assert len(filas) == 40
    regionales = [f for f in filas if f.nivel_filtro != "pais"]
    assert len(regionales) == 6
    # Las de país lo dicen en `nivel_filtro`: es lo único que las deja pasar por
    # `EurostatSource.admitir`, y sin él un dataset regional no publica países.
    assert all(f.nivel_filtro == "pais" for f in filas if f not in regionales)
    for fila in filas:
        dataset, filtros = eurostat.parse_serie_externa(fila.serie_externa)
        assert dataset and dataset.islower()
        # Cada serie declara sus filtros de dimensión: sin ellos, `demo_r_pjangrp3`
        # baja 24,4 MB para tirar el 98 %.
        if dataset != "nama_10r_3gdp":
            assert filtros, fila.serie_externa


def test_los_codigos_reutilizados_conservan_la_unidad_de_su_indicador() -> None:
    """Tres series entran por un código que ya existía. Si la unidad no coincidiera,
    los agregados mezclarían escalas (es lo que vigila `conflictos_de_unidad`)."""
    filas = {f.indicador: f for f in load_series_catalog(source_id="eurostat_dissemination")}
    assert filas["poblacion"].unidad_publicada == "personas"
    assert filas["esperanza_vida"].unidad_publicada == "años"
    assert filas["tasa_paro_oit"].unidad_publicada == "% de la población activa"


# ── Series por PAÍS y periodos mensuales (ola 1 de Datosmacro, migración 092) ──

SERIE_PARO_MES = "une_rt_m:age=TOTAL:s_adj=SA:sex=T:unit=PC_ACT"


def _paro_mensual() -> dict:
    """Mini JSON-stat mensual con cuatro `geo`: dos países, un agregado y Grecia."""
    return {
        "id": ["freq", "geo", "time"],
        "size": [1, 4, 3],
        "dimension": {
            "freq": {"category": {"index": {"M": 0}}},
            "geo": {"category": {"index": {"ES": 0, "EL": 1, "EU27_2020": 2, "ES51": 3}}},
            "time": {"category": {"index": {"2026-06": 0, "2026-07": 1, "2026-Q2": 2}}},
        },
        # ES: jun y jul; EL: jun; EU27: jul; ES51: jun. La columna 2026-Q2 lleva un
        # valor en ES (índice 2) que NO debe publicarse.
        "value": {"0": 10.2, "1": 10.0, "3": 8.1, "7": 5.9, "9": 7.7},
        "status": {"1": "p"},
    }


CTX_PAIS = {
    **CTX,
    "PAIS:ES": ("pais", "ESP"),
    "PAIS:GR": ("pais", "GRC"),
}

ENTRY_PAIS = CatalogEntry(
    source_id="eurostat_dissemination",
    serie_externa=SERIE_PARO_MES,
    indicador="tasa_paro_mensual",
    nombre="Paro",
    periodicidad="mensual",
    unidad="% de la población activa",
    nivel_filtro="pais",
)


@pytest.mark.parametrize(
    ("tiempo", "esperado"),
    [
        ("2024", (2024, "A", "2024", None)),
        ("2026-08", (2026, "M08", "2026-M08", date(2026, 8, 1))),
        ("2026-Q1", (2026, "T1", "2026-T1", date(2026, 1, 1))),
        ("2026-Q4", (2026, "T4", "2026-T4", date(2026, 10, 1))),
        ("2026-S2", (2026, "S2", "2026-S2", date(2026, 7, 1))),
        ("2026-Q5", None),
        ("2026-W01", None),
        ("2026-13", None),
        ("", None),
    ],
)
def test_periodo_de(tiempo: str, esperado: object) -> None:
    assert eurostat.periodo_de(tiempo) == esperado


def test_el_mes_sale_con_la_etiqueta_del_ine_y_del_sepe() -> None:
    """`AAAA-Mmm` y día 1: una tercera forma de escribir un mes partiría el eje."""
    es = next(s for s in eurostat.parse_dataset(_paro_mensual(), SERIE_PARO_MES)
              if s.codigo_ine == "ES")
    assert [d.periodo for d in es.datos] == ["2026-M06", "2026-M07"]
    assert [d.periodo_codigo for d in es.datos] == ["M06", "M07"]
    assert [d.fecha for d in es.datos] == [date(2026, 6, 1), date(2026, 7, 1)]
    assert es.datos[1].tipo_dato == "p"


def test_con_nivel_filtro_pais_se_publican_paises_y_solo_paises() -> None:
    fuente = indicadores.EurostatSource()
    out = {}
    for serie in eurostat.parse_dataset(_paro_mensual(), SERIE_PARO_MES):
        geo = serie.codigo_ine
        if fuente.admitir(serie, ENTRY_PAIS, CTX_PAIS).decision == "publicar":
            out[geo] = (serie.nivel, serie.codigo_ine)
    # EL es Grecia: Eurostat no usa el ISO-2 (GR). El agregado y la CCAA se filtran.
    assert out == {"ES": ("pais", "ESP"), "EL": ("pais", "GRC")}


def test_una_fila_regional_sigue_sin_publicar_paises() -> None:
    """El contexto trae países, pero sin `nivel_filtro=pais` no se admiten.

    Si se admitieran, `nama_10r_3gdp` (que trae ES y DE junto a los NUTS)
    empezaría a publicar un `pib` nacional en euros sin que nadie lo pidiera.
    """
    fuente = indicadores.EurostatSource()
    entry = CatalogEntry(
        source_id="eurostat_dissemination", serie_externa=SERIE_PARO_MES,
        indicador="x", nombre="x", periodicidad="mensual", unidad="%",
    )
    decisiones = {
        s.codigo_ine: fuente.admitir(s, entry, CTX_PAIS).decision
        for s in eurostat.parse_dataset(_paro_mensual(), SERIE_PARO_MES)
    }
    assert decisiones["ES"] == "filtrar"
    assert decisiones["EL"] == "filtrar"
    assert decisiones["ES51"] == "publicar"


def test_una_serie_que_mezcla_frecuencias_se_rechaza() -> None:
    """Meses y trimestres en la misma serie partirían el eje de tiempo de la app."""
    payload = _paro_mensual()
    payload["value"]["2"] = 99.0  # ES en la columna '2026-Q2'
    with pytest.raises(RuntimeError, match="mezcla frecuencias"):
        eurostat.parse_dataset(payload, SERIE_PARO_MES)



# ── Prima de riesgo: serie derivada dentro de la misma captura (094) ──────────

SERIE_PRIMA = "irt_lt_mcby_m:int_rt=MCBY:_diferencial=DE"


def _bonos() -> dict:
    return {
        "id": ["freq", "int_rt", "geo", "time"],
        "size": [1, 1, 3, 2],
        "dimension": {
            "freq": {"category": {"index": {"M": 0}}},
            "int_rt": {"category": {"index": {"MCBY": 0}}},
            "geo": {"category": {"index": {"DE": 0, "ES": 1, "IT": 2}}},
            "time": {"category": {"index": {"2026-07": 0, "2026-08": 1}}},
        },
        # DE 2,70 / 2,75 · ES 3,60 / 3,63 · IT solo agosto 3,90
        "value": {"0": 2.70, "1": 2.75, "2": 3.60, "3": 3.63, "5": 3.90},
    }


def test_la_directiva_no_viaja_a_la_url() -> None:
    dataset, filtros = eurostat.parse_serie_externa(SERIE_PRIMA)
    url = eurostat.dataset_url(dataset, filtros)
    assert "_diferencial" not in url
    # La misma URL que el rendimiento: una sola captura sirve a las dos series.
    assert url == eurostat.dataset_url(*eurostat.parse_serie_externa("irt_lt_mcby_m:int_rt=MCBY"))


def test_la_prima_de_riesgo_es_el_diferencial_en_puntos_basicos() -> None:
    series = {s.codigo_ine: s for s in eurostat.parse_dataset(_bonos(), SERIE_PRIMA)}
    # Alemania no se publica a sí misma (su prima sería 0 por definición).
    assert set(series) == {"ES", "IT"}
    assert [(d.periodo, d.valor) for d in series["ES"].datos] == [
        ("2026-M07", 90.0), ("2026-M08", 88.0),
    ]
    # Italia no tiene julio: no se resta contra un hueco.
    assert [d.periodo for d in series["IT"].datos] == ["2026-M08"]
    assert series["ES"].derivacion["operacion"] == "diferencia"
    assert series["ES"].derivacion["factor"] == 100.0


def test_sin_la_serie_de_referencia_no_se_inventa_la_prima() -> None:
    with pytest.raises(RuntimeError, match="referencia"):
        eurostat.parse_dataset(_bonos(), "irt_lt_mcby_m:int_rt=MCBY:_diferencial=FR")
