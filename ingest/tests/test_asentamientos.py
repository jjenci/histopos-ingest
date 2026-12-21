"""La parte pura de los asentamientos del mundo: fechas, clases y códigos.

Las filas de Wikidata son las que devuelve WDQS de verdad para Roma (Q220), Madrid
(Q2807), Jericó (Q5684) y Çatalhöyük (Q1524), medidas el 2026-10-05.
"""
from __future__ import annotations

import gzip

import pytest

from datamaps_ingest.asentamientos import (
    FUENTE_OHM,
    FUENTE_PLEIADES,
    FUENTE_WIKIDATA,
    Candidato,
    Intervalo,
    Relacion,
    fecha_pg,
    grupos_de_fusion,
    intervalo_anios,
    intervalo_ohm,
    intervalo_wikidata,
    lugar_ohm,
    lugar_pleiades,
    lugar_wikidata,
    precision_de,
    qid_de,
    relaciones_wikidata,
)
from datamaps_ingest.sources.asentamientos_mundo import _cerrar, leer_pleiades

# ── Fechas ────────────────────────────────────────────────────────────────────


def test_fecha_pg_usa_bc_con_anios_astronomicos() -> None:
    assert fecha_pg(1453, 5, 29) == "1453-05-29"
    assert fecha_pg(6) == "0006-01-01"
    # El año 0 astronómico es el 1 a. C.; -752 es el 753 a. C.
    assert fecha_pg(0) == "0001-01-01 BC"
    assert fecha_pg(-752, 4, 21) == "0753-04-21 BC"


def test_fechas_mas_antiguas_que_postgres_se_acotan() -> None:
    """Çatalhöyük: «-7000» con precisión milenio. Postgres no guarda antes del 4713 a. C."""
    i = intervalo_wikidata("-7000-01-01T00:00:00Z", 6)
    assert i == Intervalo("4700-01-01 BC", "4700-01-01 BC", "millennium")


def test_roma_tal_como_la_da_wikidata() -> None:
    """WDQS devuelve `-0752-04-13` para la fundación de Roma (753 a. C.)."""
    i = intervalo_wikidata("-0752-04-13T00:00:00Z", "11")
    assert i == Intervalo("0753-04-13 BC", "0753-04-13 BC", "day")


@pytest.mark.parametrize(
    ("valor", "prec", "esperado"),
    [
        # Jericó: año 1893 a. C. (precisión año).
        ("-1893-01-01T00:00:00Z", 9, Intervalo("1894-01-01 BC", "1894-12-31 BC", "year")),
        # Jericó: «-2200» con precisión milenio → el milenio astronómico entero
        # (-3000 a -2001, es decir, 3001 a 2002 a. C.).
        ("-2200-01-01T00:00:00Z", 6, Intervalo("3001-01-01 BC", "2002-12-31 BC", "millennium")),
        ("+1561-01-01T00:00:00Z", 8, Intervalo("1560-01-01", "1569-12-31", "decade")),
        ("+1200-01-01T00:00:00Z", 7, Intervalo("1200-01-01", "1299-12-31", "century")),
        ("+1990-02-01T00:00:00Z", 10, Intervalo("1990-02-01", "1990-02-28", "month")),
    ],
)
def test_intervalo_wikidata(valor: str, prec: int, esperado: Intervalo) -> None:
    assert intervalo_wikidata(valor, prec) == esperado


def test_wikidata_sin_precision_util_no_fecha() -> None:
    # Precisión 3 = millones de años: no es la fecha de un asentamiento.
    assert intervalo_wikidata("-7000-01-01T00:00:00Z", 3) is None
    assert intervalo_wikidata(None, 9) is None
    assert intervalo_wikidata("basura", 9) is None


def test_intervalo_ohm_admite_anios_negativos() -> None:
    """`ohm.intervalo` los pierde (`datetime.date` no los admite); este no."""
    assert intervalo_ohm("-0044") == Intervalo("0045-01-01 BC", "0045-12-31 BC", "year")
    assert intervalo_ohm("1453-05") == Intervalo("1453-05-01", "1453-05-31", "month")
    assert intervalo_ohm("1453-05-29") == Intervalo("1453-05-29", "1453-05-29", "day")
    assert intervalo_ohm("1453-13") is None
    assert intervalo_ohm("hacia 1450") is None


def test_febrero_bisiesto_antes_de_cristo() -> None:
    # El calendario proléptico: el año astronómico -4 (5 a. C.) es bisiesto.
    assert intervalo_anios(-4, "month", 2).tardio == "0005-02-29 BC"


def test_la_precision_es_la_mas_gruesa_de_lo_que_se_sabe() -> None:
    dia = Intervalo("1453-05-29", "1453-05-29", "day")
    siglo = intervalo_anios(1200, "century")
    assert precision_de(dia, siglo) == "century"
    # Un extremo que falta no vuelve «desconocida» la precisión del otro.
    assert precision_de(dia, None) == "day"
    assert precision_de(None, None) == "unknown"


# ── Wikidata ──────────────────────────────────────────────────────────────────


def _fila(qid: str, **extra) -> dict:
    base = {"qid": qid, "clases": {"Q515"}, "nombres": [], "lat": 40.4, "lon": -3.7,
            "poblacion": []}
    base.update(extra)
    return base


def test_madrid_es_capital_de_estado_y_casa_con_el_nomenclator() -> None:
    f = _cerrar(_fila(
        "Q2807", nombre_es="Madrid", nombre_en="Madrid", iso3="ESP", ine="28079",
        clases={"Q515", "Q5119", "Q1637706"},
        poblaciones=[("2023-01-01T00:00:00Z", "3332035"), ("2019-01-01T00:00:00Z", "3266126")],
    ))
    lugar = lugar_wikidata(f, capitales={"Q2807"})
    assert lugar is not None
    assert lugar.clase == "capital_estado"
    assert (lugar.poblacion, lugar.poblacion_anio) == (3332035, 2023)
    assert lugar.ine_municipio == "28079"
    assert lugar.codigo_canonico == "wikidata:Q2807"
    assert lugar.vigencia() == (None, None)
    assert lugar.vigencia_cierta() is None


def test_una_ciudad_que_desaparecio_es_historica_y_tiene_vigencia() -> None:
    f = _cerrar(_fila(
        "Q5684", nombre_es="Jericó", clases={"Q515"},
        inicio=("-2200-01-01T00:00:00Z", "6"), fin=("+0700-01-01T00:00:00Z", "7"),
    ))
    lugar = lugar_wikidata(f, capitales=set())
    assert lugar.clase == "ciudad_historica"
    assert lugar.vigente is False
    assert lugar.vigencia() == ("3001-01-01 BC", "0799-12-31")
    # Lo seguro: desde el último día en que pudo fundarse hasta el primero en que pudo acabar.
    assert lugar.vigencia_cierta() == ("2002-12-31 BC", "0700-01-01")


def test_codigo_ine_mal_formado_no_se_usa_para_casar() -> None:
    f = _cerrar(_fila("Q1", nombre_es="X", ine="2807"))
    assert f["ine_municipio"] is None


def test_sin_coordenadas_o_sin_clase_conocida_no_es_lugar() -> None:
    assert lugar_wikidata({"qid": "Q1", "clases": {"Q515"}}, set()) is None
    assert lugar_wikidata(_cerrar(_fila("Q1", clases={"Q5"})), set()) is None


def test_poblacion_sin_fecha_toma_la_mayor() -> None:
    f = _cerrar(_fila("Q1", poblaciones=[(None, "1200"), (None, "900")]))
    assert (f["poblacion"], f["poblacion_anio"]) == (1200, None)
    # Sin fecha no hay año donde ponerlas: no entran en la serie.
    assert f["poblaciones"] == []


def test_la_serie_guarda_una_cifra_por_anio() -> None:
    f = _cerrar(_fila("Q1", poblaciones=[
        ("1900-01-01T00:00:00Z", "539835"),
        ("2023-01-01T00:00:00Z", "3332035"),
        # Dos cifras del mismo año (padrón y estimación): la mayor.
        ("2023-07-01T00:00:00Z", "3339931"),
        ("-0100-01-01T00:00:00Z", "1000"),
        ("1950-01-01T00:00:00Z", "0"),
        ("1960-01-01T00:00:00Z", "no es un número"),
        (None, "999"),
    ]))
    # -100 astronómico es el 101 a. C.
    assert f["poblaciones"] == [(-101, 1000), (1900, 539835), (2023, 3339931)]
    lugar = lugar_wikidata(f, capitales=set())
    assert lugar.poblaciones == [(-101, 1000), (1900, 539835), (2023, 3339931)]


def test_qid_de() -> None:
    assert qid_de("http://www.wikidata.org/entity/Q220") == "Q220"
    assert qid_de("Q42") == "Q42"
    assert qid_de("no") is None
    assert qid_de(None) is None


# ── Pleiades ──────────────────────────────────────────────────────────────────

CABECERA = "id,title,reprLat,reprLong,minDate,maxDate,featureTypes\n"


def test_pleiades_solo_asentamientos_y_con_periodo() -> None:
    csv = (
        CABECERA
        # Roma: sigue viva (maxDate 2100) → abierta por arriba.
        + '423025,Roma,41.891775,12.486137,-750,2100,"settlement,settlement-modern"\n'
        # Un asentamiento abandonado en época romana.
        + "579885,Numantia,41.81,-2.44,-300,400,settlement\n"
        # Un templo no es un asentamiento.
        + "48210386,Tempio Grande at Vulci,42.41,11.62,-750,2100,temple-2\n"
        # Sin coordenadas.
        + "1,Sin sitio,,,-100,100,settlement\n"
    )
    lugares = leer_pleiades(gzip.compress(csv.encode()))
    assert [lugar.nombre for lugar in lugares] == ["Roma", "Numantia"]
    roma, numancia = lugares
    assert roma.fuente_id == FUENTE_PLEIADES
    assert roma.codigo_canonico == "pleiades:423025"
    assert roma.clase == "ciudad_historica"
    assert roma.vigente is True
    assert roma.vigencia() == ("0751-01-01 BC", None)
    assert numancia.clase == "yacimiento"
    assert numancia.vigencia() == ("0301-01-01 BC", "0400-12-31")
    assert numancia.precision == "periodo"


def test_pleiades_sin_fechas_queda_sin_vigencia() -> None:
    lugar = lugar_pleiades({"id": "9", "title": "X", "reprLat": "1", "reprLong": "2",
                            "minDate": "", "maxDate": "", "featureTypes": "settlement"})
    assert lugar.vigencia() == (None, None)
    assert lugar.precision == "unknown"


# ── OpenHistoricalMap ─────────────────────────────────────────────────────────


def test_ohm_constantinopla() -> None:
    lugar = lugar_ohm({
        "type": "node", "id": 123, "lat": 41.0, "lon": 28.97,
        "tags": {"place": "city", "name": "Κωνσταντινούπολις", "name:es": "Constantinopla",
                 "name:en": "Constantinople", "start_date": "0330-05-11",
                 "end_date": "1453-05-29", "wikidata": "Q16869"},
    })
    assert lugar.fuente_id == FUENTE_OHM
    assert lugar.nombre == "Constantinopla"
    assert lugar.qid == "Q16869"
    assert lugar.codigo_canonico == "wikidata:Q16869"
    assert lugar.clase == "ciudad_historica"
    assert lugar.vigencia() == ("0330-05-11", "1453-05-29")
    assert ("Κωνσταντινούπολις", None) in lugar.nombres


def test_ohm_pueblo_vivo_y_pueblo_desaparecido() -> None:
    vivo = lugar_ohm({"type": "node", "id": 1, "lat": 0, "lon": 0,
                      "tags": {"place": "town", "name": "A", "start_date": "1800"}})
    muerto = lugar_ohm({"type": "node", "id": 2, "lat": 0, "lon": 0,
                        "tags": {"place": "town", "name": "B", "start_date": "1800",
                                 "end_date": "1900"}})
    assert (vivo.clase, vivo.codigo_canonico) == ("nucleo", "ohm_node:1")
    assert muerto.clase == "yacimiento"


def test_ohm_descarta_lo_que_no_es_un_lugar_con_nombre() -> None:
    assert lugar_ohm({"type": "node", "id": 1, "lat": 0, "lon": 0,
                      "tags": {"place": "village", "name": "X"}}) is None
    assert lugar_ohm({"type": "way", "id": 1, "tags": {"place": "city", "name": "X"}}) is None
    assert lugar_ohm({"type": "node", "id": 1, "lat": 0, "lon": 0,
                      "tags": {"place": "city"}}) is None


def test_fuentes_distintas() -> None:
    assert len({FUENTE_WIKIDATA, FUENTE_PLEIADES, FUENTE_OHM}) == 3


# ── El mismo lugar con varias entidades ───────────────────────────────────────


def test_relaciones_wikidata_de_constantinopla() -> None:
    """Lo que devuelve WDQS para Q16869 (2026-10-05), reducido a (propiedad, QID)."""
    rel = relaciones_wikidata("Q16869", [
        ("P1365", "Q23725"),   # sustituye a Bizancio
        ("P1366", "Q406"),     # sustituido por Estambul
        ("P460", "Q2008228"),  # se dice que es lo mismo que Miklagard
        ("P1376", "Q12560"),   # capital del Imperio otomano (se ignora al resolver)
        ("P1365", "Q16869"),   # a sí misma: basura
    ])
    assert Relacion("sucesion", "Q23725", "Q16869") in rel
    assert Relacion("sucesion", "Q16869", "Q406") in rel
    assert Relacion("mismo", "Q16869", "Q2008228") in rel
    assert Relacion("mismo", "Q16869", "Q12560") in rel
    assert len(rel) == 4


def _c(e: int, fuente: str, rango: int = 6, poblacion: int | None = None) -> Candidato:
    return Candidato(e, fuente, rango, poblacion)


def test_una_sucesion_sobrevive_en_la_etapa_actual() -> None:
    # Bizancio (1) → Constantinopla (2) → Estambul (3), los tres de Wikidata.
    cand = {e: _c(e, FUENTE_WIKIDATA) for e in (1, 2, 3)}
    assert grupos_de_fusion([], [(1, 2), (2, 3)], cand) == {1: 3, 2: 3}


def test_el_nomenclator_sobrevive_aunque_wikidata_sea_mas_grande() -> None:
    # Madrid del IGN (10) y «Ciudad de Madrid» de Wikidata (20, con mejor rango).
    cand = {10: _c(10, "ign_cnig_nomenclator", rango=2), 20: _c(20, FUENTE_WIKIDATA, rango=1)}
    assert grupos_de_fusion([(20, 10)], [], cand) == {20: 10}


def test_nunca_se_unen_dos_nucleos_del_nomenclator() -> None:
    # Dos pueblos homónimos del IGN (1, 2) cerca de una ciudad de Wikidata (3): la
    # ciudad se funde con el primero y el segundo se queda como está.
    cand = {
        1: _c(1, "ign_cnig_nomenclator"),
        2: _c(2, "ign_cnig_nomenclator"),
        3: _c(3, FUENTE_WIKIDATA),
    }
    assert grupos_de_fusion([(3, 1), (3, 2)], [], cand) == {3: 1}


def test_entre_fuentes_manda_la_precedencia_y_luego_la_importancia() -> None:
    cand = {
        1: _c(1, FUENTE_PLEIADES, rango=5),
        2: _c(2, FUENTE_OHM, rango=6, poblacion=10),
        3: _c(3, FUENTE_OHM, rango=4, poblacion=5),
    }
    assert grupos_de_fusion([(1, 2), (2, 3)], [], cand) == {1: 3, 2: 3}


def test_sin_pares_no_hay_fusion_y_los_desconocidos_se_ignoran() -> None:
    assert grupos_de_fusion([], [], {}) == {}
    assert grupos_de_fusion([(1, 99)], [], {1: _c(1, FUENTE_OHM)}) == {}
