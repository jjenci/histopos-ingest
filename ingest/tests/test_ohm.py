"""Tests del ensamblado de lindes de OpenHistoricalMap.

El caso que justifica el fichero entero es `test_dos_tramos_abiertos_mas_islotes`: es la
forma exacta de la Francia de 1697 (`ohm:relation/2955283`), que entro en la BD midiendo
2.131 km2 en vez de ~540.000 porque `polygonize()` se quedo con los islotes cerrados y
tiro en silencio los dos tramos del contorno continental que no cerraban.

Las geometrias son sinteticas a proposito: un cuadrado de 10x10 grados no es Francia, pero
tiene la MISMA topologia que el caso real y falla igual si la guarda desaparece.
"""
from __future__ import annotations

import pytest
from shapely import wkb

from datamaps_ingest.ohm import (
    ESQUEMA_OHM,
    ESQUEMA_WIKIDATA,
    UMBRAL_PLAUSIBLE,
    clave_de_relacion,
    cuatro_puntos,
    ensambla,
    intervalo,
    parsea_ref,
    plausible,
    ref,
    ref_de_relacion,
    vigencia_del_grupo,
)

# ── Utilidades para fabricar relaciones ───────────────────────────────────────


def rel(*, outer: list[int], inner: list[int] | None = None) -> dict:
    miembros = [{"type": "way", "ref": r, "role": "outer"} for r in outer]
    miembros += [{"type": "way", "ref": r, "role": "inner"} for r in (inner or [])]
    return {"id": 1, "type": "relation", "members": miembros, "tags": {}}


def cuadrado(x0: float, y0: float, lado: float) -> list[tuple[float, float]]:
    return [(x0, y0), (x0 + lado, y0), (x0 + lado, y0 + lado), (x0, y0 + lado), (x0, y0)]


def area_de(res) -> float:
    return wkb.loads(bytes.fromhex(res.geom_hex)).area


# ── Ensamblado ────────────────────────────────────────────────────────────────


def test_anillo_cerrado_da_area():
    """Un unico way que cierra sobre si mismo: el caso sano."""
    ways = {10: cuadrado(0, 0, 10)}
    res = ensambla(rel(outer=[10]), ways)
    assert res.ok
    assert res.abiertos == 0
    assert area_de(res) == 100.0


def test_dos_tramos_que_cierran_entre_si():
    """Dos ways abiertos que unidos forman un anillo: OHM parte los contornos asi."""
    ways = {
        10: [(0, 0), (10, 0), (10, 10)],
        11: [(10, 10), (0, 10), (0, 0)],
    }
    res = ensambla(rel(outer=[10, 11]), ways)
    assert res.ok
    assert res.abiertos == 0
    assert area_de(res) == 100.0


def test_dos_tramos_abiertos_mas_islotes_se_rechaza():
    """EL CASO FRANCIA 1697.

    El contorno continental esta partido en dos tramos que NO se tocan, y la relacion
    lleva ademas tres islotes perfectamente cerrados. `polygonize()` devolveria los tres
    islotes y la linde entraria en la BD midiendo el 0,4 % de lo que mide el pais.
    """
    ways = {
        10: [(0, 0), (10, 0), (10, 10)],  # tramo 1: no cierra
        11: [(20, 20), (30, 20), (30, 30)],  # tramo 2: separado, tampoco cierra
        12: cuadrado(50, 50, 1),  # islote cerrado
        13: cuadrado(53, 50, 1),  # islote cerrado
        14: cuadrado(56, 50, 1),  # islote cerrado
    }
    res = ensambla(rel(outer=[10, 11, 12, 13, 14]), ways)
    assert not res.ok
    assert res.geom_hex is None
    assert res.abiertos == 2
    assert res.tramos == 5
    assert "no cierran" in res.motivo


def test_inner_que_no_cierra_no_invalida_la_linde():
    """Un hueco roto se ignora; el contorno exterior sigue valiendo."""
    ways = {
        10: cuadrado(0, 0, 10),
        20: [(2, 2), (4, 2), (4, 4)],  # hueco abierto
    }
    res = ensambla(rel(outer=[10], inner=[20]), ways)
    assert res.ok
    assert area_de(res) == 100.0


def test_inner_que_cierra_se_resta():
    ways = {10: cuadrado(0, 0, 10), 20: cuadrado(2, 2, 2)}
    res = ensambla(rel(outer=[10], inner=[20]), ways)
    assert res.ok
    assert area_de(res) == 96.0


def test_sin_ways_outer():
    res = ensambla(rel(outer=[]), {})
    assert not res.ok
    assert res.motivo == "sin ways outer"


def test_way_ausente_del_fichero_de_geometrias():
    """Si el way referenciado no esta descargado, la relacion no se inventa."""
    res = ensambla(rel(outer=[999]), {10: cuadrado(0, 0, 10)})
    assert not res.ok


# ── Fechas ────────────────────────────────────────────────────────────────────


def test_intervalo_los_tres_formatos():
    assert intervalo("1939-10-28")[2] == "day"
    assert intervalo("1939-10")[2] == "month"
    assert intervalo("1951")[2] == "year"
    assert intervalo(None)[2] == "unknown"
    assert intervalo("vete a saber")[2] == "unknown"


def test_intervalo_un_anyo_es_un_intervalo_no_un_punto():
    ini, fin, prec = intervalo("1951")
    assert (ini.isoformat(), fin.isoformat(), prec) == ("1951-01-01", "1951-12-31", "year")


def test_intervalo_mes_llega_al_ultimo_dia():
    ini, fin, _ = intervalo("1939-02")
    assert (ini.day, fin.day) == (1, 28)
    assert intervalo("1940-02")[1].day == 29  # bisiesto


def test_cuatro_puntos_precision_mixta_se_queda_con_la_mas_gruesa():
    """Empieza en 1951 (año) y acaba el 1939-10-28 (dia): la fila es de precision año."""
    se, sl, ee, el, prec = cuatro_puntos({"start_date": "1951", "end_date": "1939-10-28"})
    assert prec == "year"
    assert se.isoformat() == "1951-01-01"
    assert sl.isoformat() == "1951-12-31"
    assert ee == el
    assert ee.isoformat() == "1939-10-28"


def test_cuatro_puntos_sin_fechas_es_unknown():
    assert cuatro_puntos({})[4] == "unknown"


def test_una_linde_aun_vigente_no_es_una_linde_sin_fecha():
    """El fallo que vaciaba el mapa moderno.

    Una relacion con `start_date` y sin `end_date` NO es una de la que no se sabe nada:
    es una que sigue vigente. Marcarla `unknown` la excluia del mapa (las `unknown` casan
    con todos los años y por eso no se pintan), y el mundo de 2020 se quedaba en 8 lindes.
    """
    se, sl, ee, el, prec = cuatro_puntos({"start_date": "1993-01-01"})
    assert prec == "day"
    assert se.isoformat() == "1993-01-01"
    assert ee is None and el is None  # sigue vigente: el final no tiene extremo


def test_una_linde_ya_cerrada_sin_inicio_conocido_conserva_su_precision():
    """Y al reves: sin `start_date` pero con `end_date`, la precision es la del final."""
    assert cuatro_puntos({"end_date": "1991"})[4] == "year"


def test_sin_ninguna_de_las_dos_fechas_si_es_unknown():
    assert cuatro_puntos({"name": "Sin fechas"})[4] == "unknown"


# ── Plausibilidad ─────────────────────────────────────────────────────────────


def test_plausible_rechaza_por_debajo_del_umbral():
    assert not plausible(2_131, 540_000)  # Francia 1697 contra su propia mediana
    assert plausible(527_857, 540_000)  # su vecina de 1718


def test_plausible_justo_en_el_umbral_se_acepta():
    assert plausible(UMBRAL_PLAUSIBLE * 1000, 1000)
    assert not plausible(UMBRAL_PLAUSIBLE * 1000 - 1, 1000)


def test_plausible_sin_mediana_acepta():
    """Una entidad con una sola version no tiene con que compararse."""
    assert plausible(10, None)
    assert plausible(10, 0)


def test_plausible_rechaza_area_nula():
    assert not plausible(0, 1000)
    assert not plausible(None, 1000)


# ── Coordenadas en numpy ──────────────────────────────────────────────────────
# El cargador guarda cada way como un array de numpy (16 bytes por punto en vez de
# ~120) porque `ways_geom.json` son 289 MB y de otro modo el proceso muere por OOM.
# `if g and len(g) > 1` sobre un array lanza ValueError, y eso reventó el reprocesado
# a mitad: estos dos tests son la red para esa forma de entrada.


def test_acepta_ways_como_array_de_numpy():
    np = pytest.importorskip("numpy")
    ways = {10: np.array(cuadrado(0, 0, 10), dtype="f8")}
    res = ensambla(rel(outer=[10]), ways)
    assert res.ok
    assert area_de(res) == 100.0


def test_rechaza_igual_con_arrays_de_numpy():
    np = pytest.importorskip("numpy")
    ways = {
        10: np.array([(0, 0), (10, 0), (10, 10)], dtype="f8"),
        11: np.array(cuadrado(50, 50, 1), dtype="f8"),
    }
    res = ensambla(rel(outer=[10, 11]), ways)
    assert not res.ok
    assert res.abiertos == 1


# ── Vigencia de la entidad ────────────────────────────────────────────────────


def test_una_version_abierta_deja_la_entidad_abierta():
    """El caso España.

    Una entidad con 18 versiones de linde, diecisiete cerradas y una en curso, NO acabo en
    la fecha de la ultima cerrada: sigue viva. Antes salia «1479-09-04 -> 1977-01-08».
    """
    se, sl, ee, el, prec = vigencia_del_grupo([
        {"start_date": "1479-09-04", "end_date": "1808-05-02"},
        {"start_date": "1808-05-02", "end_date": "1977-01-08"},
        {"start_date": "1977-01-08"},  # la de hoy: sin final
    ])
    assert se.isoformat() == "1479-09-04"
    assert ee is None and el is None
    assert prec == "day"


def test_una_entidad_desaparecida_si_tiene_final():
    se, _, ee, el, _ = vigencia_del_grupo([
        {"start_date": "1922-12-30", "end_date": "1991-12-26"},
    ])
    assert se.isoformat() == "1922-12-30"
    assert el.isoformat() == "1991-12-26"


def test_una_version_sin_fechar_no_degrada_la_entidad_entera():
    """`unknown` es lo que el mapa NO pinta: no puede contagiarse desde una sola version."""
    prec = vigencia_del_grupo([
        {"start_date": "1804-12-02", "end_date": "1814-04-11"},
        {},  # una version sin ninguna fecha
    ])[4]
    assert prec == "day"


def test_una_entidad_sin_ninguna_fecha_si_es_unknown():
    assert vigencia_del_grupo([{}, {}])[4] == "unknown"


def test_entidad_sin_versiones():
    assert vigencia_del_grupo([]) == (None, None, None, None, "unknown")


# ── Identificadores ───────────────────────────────────────────────────────────


def relacion(rid: int, **tags: str) -> dict:
    return {"id": rid, "type": "relation", "members": [], "tags": tags}


def test_clave_con_qid_agrupa_por_wikidata():
    """Dos versiones de la linde de la URSS con el mismo QID son la misma entidad."""
    a = clave_de_relacion(relacion(101, wikidata="Q15180"))
    b = clave_de_relacion(relacion(102, wikidata="Q15180"))
    assert a == b == (ESQUEMA_WIKIDATA, "Q15180")


def test_clave_sin_qid_usa_la_relacion():
    assert clave_de_relacion(relacion(4567)) == (ESQUEMA_OHM, "4567")


@pytest.mark.parametrize("basura", ["none exists", "", "Q0", "q42", "Q12 x", "Q"])
def test_tag_wikidata_basura_no_agrupa(basura):
    """EL CASO «none exists»: un tag que no es un QID fundio cuatro relaciones en una.

    Cada relacion debe quedar como su propia entidad.
    """
    claves = {clave_de_relacion(relacion(rid, wikidata=basura)) for rid in (1, 2, 3, 4)}
    assert claves == {(ESQUEMA_OHM, str(rid)) for rid in (1, 2, 3, 4)}


def test_qid_con_espacios_se_acepta():
    assert clave_de_relacion(relacion(7, wikidata=" Q142 ")) == (ESQUEMA_WIKIDATA, "Q142")


def test_ref_ida_y_vuelta():
    for clave in [(ESQUEMA_WIKIDATA, "Q123"), (ESQUEMA_OHM, "4567")]:
        assert parsea_ref(ref(*clave)) == clave
    assert ref(ESQUEMA_WIKIDATA, "Q123") == "wikidata:Q123"
    assert ref(ESQUEMA_OHM, "4567") == "ohm_relation:4567"


def test_ref_de_relacion_es_el_src_ref_canonico():
    assert ref_de_relacion(relacion(2955283, wikidata="Q142")) == "ohm_relation:2955283"


@pytest.mark.parametrize(
    "vieja, clave",
    [
        ("OHM/Q1", (ESQUEMA_WIKIDATA, "Q1")),
        ("OHM/ohm:1", (ESQUEMA_OHM, "1")),
        ("ohm:1", (ESQUEMA_OHM, "1")),
        ("ohm:relation/1", (ESQUEMA_OHM, "1")),
        ("ohm:relation:1", (ESQUEMA_OHM, "1")),
        ("Q1", (ESQUEMA_WIKIDATA, "Q1")),
    ],
)
def test_parsea_ref_grafias_viejas(vieja, clave):
    assert parsea_ref(vieja) == clave


@pytest.mark.parametrize(
    "no_ref",
    [
        "OHM/none exists",
        "4567",
        "",
        None,
        "Organizacion creada desde Wikidata Q1065 como destino de member_of",
        "ohm_relation:abc",
        "wikidata:Q",
        "wikidata:4567",
        "iso_3166_1_alpha3:ESP",
    ],
)
def test_parsea_ref_rechaza_lo_que_no_es_referencia(no_ref):
    assert parsea_ref(no_ref) is None
