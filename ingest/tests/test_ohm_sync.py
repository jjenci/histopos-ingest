"""Tests de la sincronizacion de OpenHistoricalMap (134): fechas, ensamblado, agrupacion.

Los casos salen de la descarga real del 2026-10-11: el Japon de 1947 (7 versiones sin
QID con «Japan (1947-1952)» en name:en), Ayutthaya (20 sin QID con huecos de 4 y 15
años), Guatemala (Q774 y 6 versiones sin QID despues), el Reino de Francia (name:en igual
en dos QID distintos), el Imperio otomano (1880 -> 1881 y 1526-08-28 -> 08-29) y la
Republica romana (-0509, año astronomico).
"""
from __future__ import annotations

import gzip
import io
import json

import pytest
from shapely import wkb
from shapely.geometry import box

from datamaps_ingest import ohm
from datamaps_ingest.fechas import Fecha, fecha_pg
from datamaps_ingest.ohm import (
    Version,
    agrupa,
    clasifica_kind,
    cose_huecos_de_un_dia,
    ensambla,
    ensambla_compuesta,
    intervalo_edtf,
    intervalo_txt,
    inverosimiles,
    nombres,
    normaliza_nombre,
    puntos,
    sugerencias_cronologia,
)

# ── Fechas ────────────────────────────────────────────────────────────────────


def test_fecha_ordinal_ida_y_vuelta_antes_de_cristo():
    for f in (Fecha(-752, 4, 21), Fecha(0, 12, 31), Fecha(1, 1, 1), Fecha(-4699, 1, 1),
              Fecha(2024, 2, 29)):
        assert Fecha.de_ordinal(f.ordinal()) == f
    assert Fecha(0, 12, 31).mas(1) == Fecha(1, 1, 1)
    assert Fecha(-1, 2, 28).mas(1) == Fecha(-1, 3, 1)  # -1 (2 a. C.) no es bisiesto
    assert Fecha(-4, 2, 28).mas(1) == Fecha(-4, 2, 29)  # -4 (5 a. C.) si


def test_anio_astronomico_como_documenta_ohm():
    """«0000 es el 1 a. C., -0001 el 2 a. C.»: -0027 es el 28 a. C."""
    assert intervalo_txt("-0027").ini.pg() == "0028-01-01 BC"
    assert intervalo_txt("0000").ini.pg() == "0001-01-01 BC"
    assert intervalo_txt("-0752-04-21").ini.pg() == "0753-04-21 BC"
    assert intervalo_txt("999").ini.pg() == "0999-01-01"  # 3 cifras, sin ceros


def test_fecha_anterior_al_minimo_de_postgres_se_acota_y_avisa():
    p = puntos({"start_date": "-5799", "end_date": "-4999"})
    assert p.se.pg() == fecha_pg(-4699)
    assert "fecha_recortada" in p.avisos
    assert p.precision == "year"


def test_republica_romana_ya_no_es_unknown():
    p = puntos({"start_date": "-0509", "end_date": "-0338"})
    assert p.precision == "year"
    assert p.se.pg() == "0510-01-01 BC"
    # fin exclusivo: el ultimo dia posible es el 31-12 del 339 a. C.; se guarda el siguiente
    assert p.el.pg() == "0338-01-01 BC"


def test_fin_de_anio_o_mes_es_exclusivo_y_el_de_dia_no():
    assert puntos({"start_date": "1878-07-13", "end_date": "1880"}).el.pg() == "1881-01-01"
    assert puntos({"start_date": "1800", "end_date": "1821-05"}).el.pg() == "1821-06-01"
    assert puntos({"start_date": "1800", "end_date": "1908-10-06"}).el.pg() == "1908-10-06"


def test_otomano_1880_y_1881_ya_no_dejan_hueco():
    a = puntos({"start_date": "1878-07-13", "end_date": "1880"})
    b = puntos({"start_date": "1881", "end_date": "1897"})
    assert a.el == b.se  # [.., 1881-01-01) y [1881-01-01, ..): contiguas


def test_hueco_de_un_dia_se_cose():
    """Otomano: una version acaba el 1526-08-28 (inclusivo) y la siguiente empieza el 29."""
    a = puntos({"start_date": "1500", "end_date": "1526-08-28"})
    b = puntos({"start_date": "1526-08-29", "end_date": "1538"})
    out, n = cose_huecos_de_un_dia([a, b])
    assert n == 1
    assert out[0].el == b.se
    assert out[1] == b


def test_hueco_mayor_no_se_cose():
    a = puntos({"start_date": "1500", "end_date": "1526-08-28"})
    b = puntos({"start_date": "1526-09-15", "end_date": "1538"})
    assert cose_huecos_de_un_dia([a, b])[1] == 0


@pytest.mark.parametrize("valor, ini, fin", [
    ("1500~", "1500-01-01", "1500-12-31"),
    ("~1500", "1500-01-01", "1500-12-31"),
    ("1500?", "1500-01-01", "1500-12-31"),
    ("1500/1510", "1500-01-01", "1510-12-31"),
    ("[1500..1510]", "1500-01-01", "1510-12-31"),
    ("[1500-03..1500-05]", "1500-03-01", "1500-05-31"),
    ("19XX", "1900-01-01", "1999-12-31"),
    ("1950-01-01T00:00:00+01:00", "1950-01-01", "1950-01-01"),
    ("-3200~", "3201-01-01 BC", "3201-12-31 BC"),
    ("-0500/-0490", "0501-01-01 BC", "0491-12-31 BC"),
])
def test_edtf(valor, ini, fin):
    iv = intervalo_edtf(valor)
    assert iv is not None
    assert iv.ini.pg() == ini
    assert iv.fin.pg() == fin


def test_edtf_abierto_por_un_lado_se_completa_con_el_plano():
    """Sindh: start_date=-0500 y start_date:edtf=[..-0325~] (en o antes del 326 a. C.)."""
    p = puntos({"start_date": "-0500", "start_date:edtf": "[..-0325~]", "end_date": "1843"})
    assert p.se.pg() == "0501-01-01 BC"  # el lado abierto lo pone el valor plano
    assert p.sl.pg() == "0326-12-31 BC"


def test_edtf_ilegible_cae_al_plano_y_avisa():
    p = puntos({"start_date": "1700", "start_date:edtf": "Dynasty established"})
    assert p.se.pg() == "1700-01-01"
    assert "start_date:edtf_ilegible" in p.avisos


def test_edtf_rango_ancho_baja_la_precision():
    p = puntos({"start_date": "1500", "start_date:edtf": "1500/1540"})
    assert p.precision == "century"
    assert p.sl.pg() == "1540-12-31"


def test_sin_ninguna_fecha_sigue_siendo_unknown():
    assert puntos({}).precision == "unknown"
    assert puntos({}).sin_fechas


def test_cuatro_puntos_legado_devuelve_none_antes_del_anio_1():
    se, sl, ee, el, prec = ohm.cuatro_puntos({"start_date": "-0027", "end_date": "0014"})
    assert se is None and sl is None
    assert el.isoformat() == "0015-01-01"
    assert prec == "year"


# ── Ensamblado ────────────────────────────────────────────────────────────────


def cuadrado(x0, y0, lado):
    return [(x0, y0), (x0 + lado, y0), (x0 + lado, y0 + lado), (x0, y0 + lado), (x0, y0)]


def rel(miembros: list[tuple[int, str]], rid: int = 1) -> dict:
    return {"id": rid, "type": "relation", "tags": {},
            "members": [{"type": "way", "ref": r, "role": rol} for r, rol in miembros]}


def area(res) -> float:
    return wkb.loads(bytes.fromhex(res.geom_hex)).area


def test_rol_vacio_cuenta_como_contorno():
    """73 relaciones de OHM llevan ways sin rol; antes se ignoraban y el anillo no cerraba."""
    ways = {1: [(0, 0), (10, 0), (10, 10)], 2: [(10, 10), (0, 10), (0, 0)]}
    res = ensambla(rel([(1, "outer"), (2, "")]), ways)
    assert res.ok and area(res) == pytest.approx(100.0)


def test_extremos_casi_iguales_se_ajustan_a_la_rejilla():
    ways = {1: [(0, 0), (10, 0), (10, 10)], 2: [(10, 10 + 4e-8), (0, 10), (0, 0)]}
    res = ensambla(rel([(1, "outer"), (2, "outer")]), ways)
    assert res.ok and res.puentes == 0


def test_hueco_pequenio_se_cose_con_un_puente():
    ways = {1: [(0, 0), (10, 0), (10, 10)], 2: [(10, 10.005), (0, 10), (0, 0)]}
    res = ensambla(rel([(1, "outer"), (2, "outer")]), ways)
    assert res.ok
    assert res.puentes == 1
    assert res.hueco_max == pytest.approx(0.005)


def test_hueco_grande_sigue_rechazando_y_se_mide():
    ways = {1: [(0, 0), (10, 0), (10, 10)], 2: [(10, 10.5), (0, 10), (0, 0)]}
    res = ensambla(rel([(1, "outer"), (2, "outer")]), ways)
    assert not res.ok
    assert res.hueco_max == pytest.approx(0.5)
    assert "no cierran" in res.motivo


def test_anillo_abierto_dice_sus_extremos_y_su_extension():
    """Para el backlog (154): por donde no cierra y donde esta, aunque no se cargue."""
    ways = {1: [(0, 0), (10, 0), (10, 10)], 2: [(10, 10.5), (0, 10), (0, 0)]}
    r = rel([(1, "outer"), (2, "outer")])
    res = ensambla(r, ways)
    assert not res.ok
    assert set(res.extremos) == {(10.0, 10.0), (10.0, 10.5)}
    assert ohm.extension_de_ways(r, ways) == (0.0, 0.0, 10.0, 10.5)
    assert ohm.extension_de_ways(rel([]), ways) is None
    # Una que cierra no tiene extremos abiertos.
    assert ensambla(rel([(1, "outer")], 2), {1: cuadrado(0, 0, 1)}).extremos == ()


def test_hueco_sin_rol_inner_se_coloca_por_anidamiento():
    """Un anillo sin rol DENTRO del contorno es un hueco (par = contorno, impar = hueco)."""
    ways = {1: cuadrado(0, 0, 10), 2: cuadrado(2, 2, 2)}
    res = ensambla(rel([(1, "outer"), (2, "")]), ways)
    assert res.ok and area(res) == pytest.approx(96.0)
    assert res.roles_corregidos == 1  # se conto como contorno y el anidamiento lo hizo hueco


def test_isla_dentro_de_un_lago_se_queda():
    ways = {1: cuadrado(0, 0, 10), 2: cuadrado(2, 2, 6), 3: cuadrado(4, 4, 2)}
    res = ensambla(rel([(1, "outer"), (2, "inner"), (3, "outer")]), ways)
    assert res.ok and area(res) == pytest.approx(100 - 36 + 4)


def test_red_cerrada_con_cruce_interior():
    """Frontera interior compartida (Imperio ruso): tres tramos en un nodo; linemerge no
    los une, pero la red esta cerrada y no hay ningun tramo colgando."""
    ways = {
        1: [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)],
        2: [(5, 0), (5, 10)],
    }
    ways[1] = [(0, 0), (5, 0)]
    ways[3] = [(5, 0), (10, 0), (10, 10), (5, 10)]
    ways[4] = [(5, 10), (0, 10), (0, 0)]
    res = ensambla(rel([(1, "outer"), (2, "outer"), (3, "outer"), (4, "outer")]), ways)
    assert res.ok and area(res) == pytest.approx(100.0)


def test_faltan_ways_lo_dice():
    res = ensambla(rel([(1, "outer"), (99, "outer")]), {1: cuadrado(0, 0, 1)})
    assert not res.ok and res.ways_faltan == 1


def test_compuesta_es_la_union_de_sus_miembros():
    a = ensambla(rel([(1, "outer")], 10), {1: cuadrado(0, 0, 1)})
    b = ensambla(rel([(2, "outer")], 11), {2: cuadrado(1, 0, 1)})
    padre = {"id": 12, "tags": {}, "members": [{"type": "relation", "ref": 10, "role": "subarea"},
                                                {"type": "relation", "ref": 11, "role": ""},
                                                {"type": "node", "ref": 5, "role": "label"}]}
    res = ensambla_compuesta(padre, {10: a.geom_hex, 11: b.geom_hex})
    assert res.ok and area(res) == pytest.approx(2.0)


def test_compuesta_con_un_miembro_sin_linde_se_rechaza():
    a = ensambla(rel([(1, "outer")], 10), {1: cuadrado(0, 0, 1)})
    padre = {"id": 12, "tags": {}, "members": [{"type": "relation", "ref": 10, "role": "subarea"},
                                                {"type": "relation", "ref": 11, "role": "subarea"}]}
    res = ensambla_compuesta(padre, {10: a.geom_hex, 11: None})
    assert not res.ok and "sin linde" in res.motivo


def test_solo_un_nodo_label_no_tiene_linde():
    """El Reino de Francia 1050-1648 en OHM: la relacion solo lleva su nodo `label`."""
    padre = {"id": 2810170, "tags": {}, "members": [{"type": "node", "ref": 1, "role": "label"}]}
    assert ensambla_compuesta(padre, {}).motivo == "sin ways outer"


def test_inverosimil_solo_el_bache_entre_dos_grandes():
    assert inverosimiles([100, 2, 100]) == {1}
    assert inverosimiles([2, 100, 100]) == set()          # la primera no se juzga
    assert inverosimiles([100, 60, 15, 15]) == set()      # encoger de verdad se queda


# ── Agrupacion ────────────────────────────────────────────────────────────────


def v(rid, nombre, ini, fin, geom, qid=None):
    p = puntos({k: x for k, x in (("start_date", ini), ("end_date", fin)) if x})
    return Version(rid, qid, normaliza_nombre(nombre), p.ini_ord, p.fin_ord, not p.sin_fechas, geom)


JAPON = box(129, 30, 146, 46)


def test_japon_1947_sin_qid_es_una_sola_entidad():
    tramos = [("1947-05-03", "1947-07-18"), ("1947-07-18", "1952-04-28"), ("1952-04-28", "1953"),
              ("1953", "1968-06-26"), ("1968-06-26", "1972-05-15"), ("1972-05-15", "1977-07-01"),
              ("1977-07-01", None)]
    vs = [v(100 + i, "日本 Japan", a, b, JAPON) for i, (a, b) in enumerate(tramos)]
    # El Imperio del Japon, otro nombre, contiguo y solapado: NO se une.
    vs.append(v(200, "大日本帝国", "1945-10-25", "1947-05-03", JAPON))
    g = agrupa(vs).grupos
    assert g[("ohm_relation", "100")] == [100, 101, 102, 103, 104, 105, 106]
    assert g[("ohm_relation", "200")] == [200]


def test_el_parentesis_con_fechas_no_cuenta_en_el_nombre():
    assert normaliza_nombre("Japan (1947-1952)") == normaliza_nombre("Japan (1977-)") == "japan"
    assert normaliza_nombre("Royaume de France") == "royaume de france"
    assert normaliza_nombre("Česko") == "cesko"


def test_ayutthaya_huecos_de_varios_anios_no_se_unen():
    t = box(98, 12, 103, 20)
    vs = [v(1, "อาณาจักรอยุธยา", "1351-03-12", "1377", t),
          v(2, "อาณาจักรอยุธยา", "1378", "1564-02-06", t),
          v(3, "อาณาจักรอยุธยา", "1568", "1569-08-06", t),      # 4 años despues
          v(4, "อาณาจักรอยุธยา", "1584", "1764", t),            # 15 años despues
          v(5, "อาณาจักรอยุธยา", "1765", "1767-04-06", t, qid="Q841364")]
    g = agrupa(vs).grupos
    assert g[("wikidata", "Q841364")] == [4, 5]
    assert g[("ohm_relation", "1")] == [1, 2]
    assert g[("ohm_relation", "3")] == [3]


def test_guatemala_las_versiones_sin_qid_se_unen_a_q774():
    t = box(-92, 13, -88, 18)
    vs = [v(1, "Guatemala", "1849-05-08", "1859-04-30", t, qid="Q774"),
          v(2, "Guatemala", "1859-04-30", "1883-05-01", t),
          v(3, "Guatemala", "1883-05-01", "1921-09-09", t),
          v(4, "Guatemala", "1922-01-14", None, t)]          # hueco de 4 meses: vale
    g = agrupa(vs)
    assert g.grupos == {("wikidata", "Q774"): [1, 2, 3, 4]}
    assert {u[0] for u in g.uniones} == {2, 3, 4}


def test_mismo_nombre_y_fechas_pero_otra_geometria_no_se_une():
    vs = [v(1, "Baden", "1800", "1806", box(7, 47, 9, 49)),
          v(2, "Baden", "1806", "1810", box(15, 47, 17, 49))]
    assert len(agrupa(vs).grupos) == 2


def test_mismo_nombre_y_sitio_pero_50_anios_despues_no_se_une():
    t = box(0, 0, 5, 5)
    vs = [v(1, "Reino X", "1500", "1550", t), v(2, "Reino X", "1600", "1650", t)]
    assert len(agrupa(vs).grupos) == 2


def test_version_sin_qid_entre_dos_qid_no_se_une_a_ninguno():
    """El caso Francia 1648-1659 si se comparase por name:en: casaria con dos QID."""
    t = box(-5, 42, 8, 51)
    vs = [v(1, "Kingdom of France", "1500", "1648-10-24", t, qid="Q237131"),
          v(2, "Kingdom of France", "1648-10-24", "1659-11-07", t),
          v(3, "Kingdom of France", "1659-11-07", "1700", t, qid="Q70972")]
    g = agrupa(vs)
    assert g.grupos[("ohm_relation", "2")] == [2]
    assert g.ambiguos == [([2], ["Q237131", "Q70972"])]


def test_dos_qid_distintos_nunca_se_funden():
    t = box(0, 0, 5, 5)
    vs = [v(1, "Francia", "1500", "1600", t, qid="Q1"),
          v(2, "Francia", "1600", "1700", t, qid="Q2")]
    assert len(agrupa(vs).grupos) == 2


def test_francia_por_name_reaume_y_royaume():
    t = box(-5, 42, 8, 51)
    vs = [v(1, "Reaume de France", "0987-06-01", "1050", t, qid="Q237131"),
          v(2, "Reaume de France", "1050", "1212-02-25", t),
          v(3, "Royaume de France", "1648-10-24", "1659-11-07", t),
          v(4, "Royaume de France", "1659-11-07", "1661", t, qid="Q70972")]
    g = agrupa(vs).grupos
    assert g[("wikidata", "Q237131")] == [1, 2]
    assert g[("wikidata", "Q70972")] == [3, 4]


def test_sin_geometria_no_se_une():
    vs = [v(1, "X", "1500", "1600", box(0, 0, 1, 1), qid="Q9"), v(2, "X", "1600", "1700", None)]
    assert len(agrupa(vs).grupos) == 2


def test_cronologias_solo_se_cuentan():
    grupos = {("ohm_relation", "1"): [1, 2], ("ohm_relation", "3"): [3], ("wikidata", "Q5"): [5],
              ("wikidata", "Q6"): [6]}
    cr = [{"members": [{"type": "relation", "ref": 1}, {"type": "relation", "ref": 3}]},
          {"members": [{"type": "relation", "ref": 5}, {"type": "relation", "ref": 6}]}]
    assert sugerencias_cronologia(grupos, cr) == {"cronologias": 2, "fusiones_seguras": 1,
                                                  "fusiones_entre_qids": 1}


# ── Tipo de entidad y nombres ─────────────────────────────────────────────────


def test_clasifica_no_estados():
    assert clasifica_kind([{"name": "Uruk culture"}]) == "culture"
    assert clasifica_kind([{"name": "龙山文化"}]) == "culture"
    malaya = {"name": "マライ", "name:en": "Japanese occupation of Malaya"}
    assert clasifica_kind([malaya]) == "occupation"
    assert clasifica_kind([{"name": "Shoshone Indian Reservation"}]) == "reservation"
    assert clasifica_kind([{"name": "Louisiana Disputed Territory"}]) == "disputed_territory"
    tanger = {"name": "Tangier International Zone", "place": "condominium"}
    assert clasifica_kind([tanger]) == "condominium"
    assert clasifica_kind([{"name": "X", "border_type": "occupation"}]) == "occupation"
    assert clasifica_kind([{"name": "Royaume de France", "border_type": "kingdom"}]) is None
    assert clasifica_kind([{"name": "Foo"}], {"Q465299"}) == "culture"


def test_nombres_union_de_vigencias_y_claves_nuevas():
    a = ({"name": "Japan", "name:zh-Hant": "日本國", "alt_name": "Nippon;Nihon",
          "official_name:en": "State of Japan", "name:etymology": "sol"},
         puntos({"start_date": "1947", "end_date": "1952"}))
    b = ({"name": "Japan"}, puntos({"start_date": "1952"}))
    ns = {(n.nombre, n.lang, n.kind): n for n in nombres([a, b])}
    assert ("日本國", "zh-Hant", "common") in ns          # sin el limite de 12 caracteres
    assert ("Nippon", None, "alternative") in ns and ("Nihon", None, "alternative") in ns
    assert ("State of Japan", "en", "official") in ns
    assert not any(k[1] == "etymology" for k in ns)
    japan = ns[("Japan", None, "common")]
    assert japan.primario and japan.ini.pg() == "1947-01-01" and japan.fin is None


# ── Instantanea ───────────────────────────────────────────────────────────────


def test_leer_instantanea():
    from datamaps_ingest.sources import ohm_fronteras as of

    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
        for obj in ({"formato": of.FORMATO, "timestamp_osm_base": "2026-10-11T00:00:00Z"},
                    {"relaciones": [rel([(1, "outer")])]}, {"cronologias": []}, {"miembros": []},
                    {"ways": [{"id": 1, "g": cuadrado(0, 0, 1)}]}):
            gz.write(json.dumps(obj).encode() + b"\n")
    ins = of.leer(buf.getvalue())
    assert len(ins.relaciones) == 1 and 1 in ins.ways
    assert ensambla(ins.relaciones[0], ins.ways).ok
    assert of.ids_de_ways(ins.relaciones) == [1]
