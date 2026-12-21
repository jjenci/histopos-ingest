"""Tests de la logica pura de relaciones entre agentes (`datamaps_ingest.relaciones_hist`).

Las fixtures de `fixtures/relaciones_hist/` son respuestas REALES de WDQS capturadas en la
fase 0 (2026-10-05) con las mismas plantillas que usa el cargador, sobre los casos de prueba
cerrados del plan. Si Wikidata cambia, estos tests siguen describiendo lo que se midio.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from datamaps_ingest import relaciones_hist as rh

D = dt.date
FIX = Path(__file__).parent / "fixtures" / "relaciones_hist"
CATALOGOS = Path(__file__).resolve().parents[1] / "catalogs"


def _fx(nombre: str) -> list[dict]:
    return rh.aplana(json.loads((FIX / f"{nombre}.json").read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def clasif() -> dict[str, rh.Clasificacion]:
    return rh.clasifica(_fx("p31"), rh.cierre_de(_fx("cierre")))


# ── Clasificacion ────────────────────────────────────────────────────────────────


def test_cuba_capitania_es_colonia(clasif):
    assert clasif["Q2039931"].tipo == "colony_of"


def test_raj_colonia_con_fechas_de_la_clase(clasif):
    c = clasif["Q129286"]
    assert c.tipo == "colony_of"
    se, _, ee, _, prec = c.puntos_clase
    assert se == D(1858, 1, 1) and ee == D(1947, 1, 1)


def test_marruecos_frances_protectorado(clasif):
    """El protectorado tambien alcanza «Estado cliente» y «territorio dependiente»: gana la
    clase mas especifica."""
    assert clasif["Q907234"].tipo == "protectorate_of"


def test_manchukuo_titere(clasif):
    assert clasif["Q30623"].tipo == "client_of"


def test_valaquia_principal_en_la_clase(clasif):
    c = clasif["Q389004"]
    assert (c.tipo, c.principal_fijo) == ("vassal_of", "Q12560")
    assert c.puntos_clase[2] == D(1859, 1, 1)


def test_sin_relacion(clasif):
    """Joseon (Estado soberano), Castilla y Francia no afirman dependencia; la Corona de
    Aragon lleva «union personal» en P31, que se excluye porque no dice con quien."""
    for q in ("Q28179", "Q217196", "Q142", "Q204920"):
        assert q not in clasif, q


def test_excluida_no_cuenta_aunque_alcance_raiz():
    cierre = {"Q2577883": {"Q161243"}, "Q1351282": {"Q133156", "Q161243"}}
    assert rh.tipo_de_clases(["Q2577883"], cierre) is None
    assert rh.tipo_de_clases(["Q2577883", "Q1351282"], cierre) == "colony_of"


def test_orden_de_clases_no_tiene_duplicados():
    raices = [q for q, _ in rh.CLASES]
    assert len(raices) == len(set(raices))
    assert set(t for _, t in rh.CLASES) <= set(rh.TIPOS)
    assert not set(raices) & set(rh.EXCLUIDAS)


# ── Principal ────────────────────────────────────────────────────────────────────


def test_principales_p17_antes_que_p361():
    pr = rh.principales(_fx("principal"))
    assert [o for p, o, _, _ in pr["Q907234"] if p == "P17"] == ["Q1028", "Q142"]
    assert pr["Q2039931"][0][:2] == ("P17", "Q80702")
    raj = [p for p, _, _, _ in pr["Q129286"]]
    assert raj == sorted(raj, key=rh.PROPS_PRINCIPAL.index)


def test_enunciado_sin_fecha_cede_ante_fechados():
    """Gibraltar: P17 España sin fecha no puede abrir una dependencia «desde siempre»."""
    imperio = (D(1492, 1, 1), D(1492, 12, 31), D(1704, 1, 1), D(1704, 12, 31), "year")
    uk = (D(1713, 1, 1), D(1713, 12, 31), None, None, "year")
    en = [("P17", "Q80702", imperio, "a"), ("P17", "Q29", None, "b"),
          ("P17", "Q145", uk, "c"), ("P361", "Q1", None, "d")]
    assert [o for _, o, _, _ in rh.con_fecha_ganan(en)] == ["Q80702", "Q145", "Q1"]


FRANCIA = [
    rh.Candidato("q71092", D(1848, 11, 4), D(1870, 9, 3)),
    rh.Candidato("q70802", D(1870, 9, 3), D(1940, 6, 22)),
    rh.Candidato("q69808", D(1940, 6, 25), D(1944, 8, 9)),
    rh.Candidato("q69829", D(1945, 4, 22), D(1947, 2, 10)),
    rh.Candidato("q142", D(1947, 1, 1), None),
]


def test_marruecos_se_parte_en_cuatro_fragmentos_de_francia():
    rel = (D(1912, 3, 30), D(1912, 3, 30), D(1956, 3, 2), D(1956, 3, 2), "day")
    marruecos_1973 = rh.Candidato("q1028", D(1973, 3, 2), None)
    filas = rh.parte_por_fragmentos(rel, FRANCIA + [marruecos_1973])
    assert [e for e, _, _ in filas] == ["q70802", "q69808", "q69829", "q142"]
    tercera = filas[0][1]
    assert tercera[0] == D(1912, 3, 30) and tercera[3] == D(1940, 6, 22)
    ultima = filas[-1][1]
    assert ultima[0] == D(1947, 1, 1) and ultima[3] == D(1956, 3, 2)
    assert all(rec for _, _, rec in filas)


def test_fragmento_unico_sin_recorte():
    rel = (D(1607, 1, 1), D(1607, 12, 31), D(1898, 1, 1), D(1898, 12, 31), "year")
    filas = rh.parte_por_fragmentos(rel, [rh.Candidato("esp", D(1479, 9, 4), None)])
    assert filas == [("esp", rel, False)]


def test_fragmento_unico_no_se_recorta_aunque_acabe_antes():
    """Castilla-Aragon: la polity de OHM acaba en 1479, la union llega a 1716."""
    rel = (D(1479, 1, 19), D(1516, 3, 14), D(1707, 6, 29), D(1716, 1, 16), "day")
    filas = rh.parte_por_fragmentos(rel, [rh.Candidato("aragon", D(1164, 7, 18), D(1479, 9, 4))])
    assert filas == [("aragon", rel, False)]


def test_fechas_prestadas_se_recortan_al_principal():
    """Kalat existe desde 1638; su vasallaje del Raj (1858-1947) no puede empezar antes."""
    rel = (D(1638, 1, 1), D(1638, 12, 31), D(1955, 10, 14), D(1955, 10, 14), "year")
    raj = rh.Candidato("raj", D(1858, 8, 2), D(1947, 8, 14))
    [(e, p, rec)] = rh.parte_por_fragmentos(rel, [raj], recorta_siempre=True)
    assert (e, p[0], p[1], p[3], rec) == ("raj", D(1858, 8, 2), D(1858, 8, 2), D(1947, 8, 14), True)
    assert rh.fechas_prestadas("inicio:existencia_sujeto,fin:calificador")
    assert not rh.fechas_prestadas("inicio:calificador,fin:clase")


def test_sucesor_excluido():
    rel = (D(1900, 1, 1), D(1900, 1, 1), None, None, "day")
    cands = [rh.Candidato("a", None, None), rh.Candidato("b", None, None)]
    assert [e for e, _, _ in rh.parte_por_fragmentos(rel, cands, excluir={"a"})] == ["b"]


def test_candidatos_por_alias():
    alias = {"Q8680": [rh.Ref("wikidata", "Q174193"), rh.Ref("wikidata", "Q145")],
             "ohm:Britain": ["Q8680"]}
    por_ref = {rh.Ref("wikidata", "Q174193"): rh.Candidato("ukgbi", D(1801, 1, 1), D(1922, 12, 5)),
               rh.Ref("wikidata", "Q145"): rh.Candidato("uk", D(1922, 12, 5), None)}
    assert [c.entity_id for c in rh.candidatos_de("Q8680", alias, por_ref)] == ["ukgbi", "uk"]
    assert rh.expande_alias("ohm:Britain", alias) == alias["Q8680"]


def test_alias_ciclico_no_cuelga():
    alias = {"a": ["b"], "b": ["a", rh.Ref("wikidata", "Q1")]}
    assert rh.expande_alias("a", alias) == [rh.Ref("wikidata", "Q1")]


# ── Fechas ───────────────────────────────────────────────────────────────────────


def test_puntos_wd():
    assert rh.puntos_wd("+1858-01-01T00:00:00Z", "9") == (D(1858, 1, 1), D(1858, 12, 31), "year")
    assert rh.puntos_wd("+1912-03-30T00:00:00Z", 11) == (D(1912, 3, 30), D(1912, 3, 30), "day")
    assert rh.puntos_wd("-0500-01-01T00:00:00Z", 9) == (None, None, "unknown")
    assert rh.puntos_wd(None, None) == (None, None, "unknown")


def test_elige_fechas_por_lado():
    calif = (D(1858, 1, 1), D(1858, 12, 31), None, None, "year")
    clase = (D(1850, 1, 1), D(1850, 1, 1), D(1947, 8, 15), D(1947, 8, 15), "day")
    p, origen = rh.elige_fechas([("calificador", calif), ("clase", clase)])
    assert p == (D(1858, 1, 1), D(1858, 12, 31), D(1947, 8, 15), D(1947, 8, 15), "year")
    assert origen == "inicio:calificador,fin:clase"


def test_elige_fechas_sin_nada():
    assert rh.elige_fechas([("calificador", None)]) == (
        (None, None, None, None, "unknown"), "inicio:sin_fecha,fin:sin_fecha")


def test_elige_fechas_no_mezcla_mitades_incompatibles():
    a = (D(1950, 1, 1), D(1950, 1, 1), None, None, "day")
    b = (D(1800, 1, 1), D(1800, 1, 1), D(1900, 1, 1), D(1900, 1, 1), "day")
    p, origen = rh.elige_fechas([("calificador", a), ("existencia_sujeto", b)])
    assert p == a and origen == "inicio:calificador,fin:calificador"


def test_interseccion():
    a = (D(1882, 1, 1), D(1882, 12, 31), D(1915, 1, 1), D(1915, 12, 31), "year")
    b = (D(1871, 5, 4), D(1871, 5, 4), D(1918, 11, 11), D(1918, 11, 11), "day")
    assert rh.interseccion(a, b) == (
        D(1882, 1, 1), D(1882, 12, 31), D(1915, 1, 1), D(1915, 12, 31), "year")
    c = (D(1920, 1, 1), D(1920, 1, 1), None, None, "day")
    assert rh.interseccion(a, c) is None


# ── Simetricas, alianzas, ciclos ─────────────────────────────────────────────────


def test_canon():
    a, b = "0f000000-0000-0000-0000-000000000000", "a0000000-0000-0000-0000-000000000000"
    assert rh.canon(b, a, "allied_with") == (a, b)
    assert rh.canon(b, a, "colony_of") == (b, a)
    r = rh.Relacion(b, a, "personal_union_with", (None,) * 4 + ("unknown",), "x").canonica()
    assert (r.subject_id, r.object_id) == (a, b)


def test_triple_alianza_tres_pares():
    vig = (D(1882, 5, 20), D(1882, 5, 20), D(1915, 5, 3), D(1915, 5, 3), "day")
    pares = rh.pares_alianza({"c": vig, "a": vig, "b": vig})
    assert [(x, y) for x, y, _ in pares] == [("a", "b"), ("a", "c"), ("b", "c")]


def test_alianza_grande_no_se_parea():
    vig = (None, None, None, None, "unknown")
    assert rh.pares_alianza({str(i): vig for i in range(rh.MAX_MIEMBROS_PAREADOS + 1)}) == []


def test_alianza_triple_en_fixture():
    filas = [f for f in _fx("alianzas") if f["a"] == "Q153867"]
    assert {f["m"] for f in filas} == {"Q43287", "Q172579", "Q28513"}
    org = {f["o"]: f for f in _fx("org")}
    assert org["Q153867"]["alianza"] == "true"
    assert rh.kind_de_organizacion("Q42908", False) == "league"
    assert rh.kind_de_organizacion("Q7184", True) == "military_alliance"


def test_francia_otan_en_fixture():
    f = next(f for f in _fx("p463") if f["e"] == "Q142" and f["o"] == "Q7184")
    assert rh.puntos_fila(f)[0] == D(1949, 4, 4)


def test_ciclos():
    assert rh.ciclos([("a", "b"), ("b", "c"), ("c", "a"), ("c", "d")]) == [["a", "b", "c"]]
    assert rh.ciclos([("a", "b")]) == []


def test_ciclos_coetaneos_solo_si_se_solapan():
    p1 = (D(1800, 1, 1), D(1800, 1, 1), D(1850, 1, 1), D(1850, 1, 1), "day")
    p2 = (D(1900, 1, 1), D(1900, 1, 1), None, None, "day")
    assert rh.ciclos_coetaneos([("a", "b", p1), ("b", "a", p2)]) == set()
    assert rh.ciclos_coetaneos([("a", "b", p1), ("b", "a", p1)]) == {("a", "b"), ("b", "a")}


# ── OHM ──────────────────────────────────────────────────────────────────────────


def test_indicios_ohm():
    assert rh.indicios_ohm({"colony_of": "British Empire", "name": "Kenya"}) == [
        ("colony_of", "ohm:British Empire")]
    assert rh.indicios_ohm({"part_of:empire": "Q200464"}) == [("dependency_of", "Q200464")]
    assert rh.indicios_ohm({"part_of:empire": "spanish"}) == []


# ── Catalogos ────────────────────────────────────────────────────────────────────

CABECERA = ",".join(rh.COLUMNAS_CSV)


def test_catalogo_valido(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text(
        CABECERA + "\n# comentario\n"
        "wikidata,Q28179,wikidata,Q8733,tributary_to,1637-01-01,1637-12-31,1895-04-17,1895-04-17,"
        "year,probable,nota\n", encoding="utf-8")
    [f] = rh.lee_catalogo(p)
    assert f.tipo == "tributary_to" and f.puntos[0] == D(1637, 1, 1)
    assert f.clave.startswith("csv:wikidata:Q28179|tributary_to|wikidata:Q8733|")


@pytest.mark.parametrize("fila, error", [
    ("wikidata,Q1,wikidata,Q2,vasallo,,,,,year,probable,n", "tipo"),
    ("wikidata,Q1,wikidata,Q2,vassal_of,,,,,year,probable,", "nota"),
    ("wikidata,Q1,wikidata,Q2,vassal_of,1900-01-01,,1800-01-01,,year,probable,n", "desordenadas"),
    ("isbn,Q1,wikidata,Q2,vassal_of,,,,,year,probable,n", "referencia"),
    ("wikidata,Q1,wikidata,Q2,vassal_of,,,,,year,seguro,n", "confianza"),
])
def test_catalogo_invalido(tmp_path, fila, error):
    p = tmp_path / "c.csv"
    p.write_text(CABECERA + "\n" + fila + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        rh.lee_catalogo(p)


def test_catalogos_del_repo_cargan():
    """Los dos ficheros reales pasan la validacion y todo alias apunta a algo."""
    filas = rh.lee_catalogo(CATALOGOS / "hist_relaciones.csv")
    assert filas
    alias = rh.lee_alias(CATALOGOS / "hist_alias_principal.csv")
    for clave in alias:
        assert rh.expande_alias(clave, alias), clave


# ── Fusion de duplicados ─────────────────────────────────────────────────────────


def test_fusiona_mismo_hecho_por_dos_caminos():
    """Costa de Marfil: P17 Francia y P17 imperio colonial frances -> el mismo fragmento."""
    p = (D(1893, 1, 1), D(1893, 12, 31), D(1940, 6, 22), D(1940, 6, 22), "year")
    a = rh.Relacion("civ", "fr3", "colony_of", p, "wd:Q39074482|P17|Q142|x", {"fechas": "a"})
    b = rh.Relacion("civ", "fr3", "colony_of", p, "wd:Q39074482|P17|Q179023|y", {"fechas": "b"})
    [r] = rh.fusiona([b, a])
    assert r.src_ref == a.src_ref and r.attrs["fuentes"] == [a.src_ref, b.src_ref]


def test_fusiona_une_vigencias_y_respeta_las_que_no_se_tocan():
    p1 = (D(1900, 1, 1), D(1900, 1, 1), D(1910, 1, 1), D(1910, 1, 1), "day")
    p2 = (D(1905, 1, 1), D(1905, 1, 1), None, None, "day")
    p3 = (D(1950, 1, 1), D(1950, 1, 1), D(1960, 1, 1), D(1960, 1, 1), "day")
    rs = rh.fusiona(
        [rh.Relacion("a", "b", "member_of", p, f"r{i}") for i, p in enumerate((p1, p2))])
    assert len(rs) == 1 and rs[0].puntos[0] == D(1900, 1, 1) and rs[0].puntos[3] is None
    p1c = (D(1900, 1, 1), D(1900, 1, 1), D(1910, 1, 1), D(1910, 1, 1), "day")
    rs = rh.fusiona([rh.Relacion("a", "b", "member_of", p1c, "r1"),
                     rh.Relacion("a", "b", "member_of", p3, "r3")])
    assert len(rs) == 2


def test_fusiona_aliados_de_dos_alianzas():
    p = (D(1914, 1, 1), D(1914, 1, 1), D(1918, 1, 1), D(1918, 1, 1), "day")
    a = rh.Relacion("y", "x", "allied_with", p, "alianza:Q1|x|y", {"organizacion": "o1"})
    b = rh.Relacion("x", "y", "allied_with", p, "alianza:Q2|x|y", {"organizacion": "o2"})
    [r] = rh.fusiona([a, b])
    assert (r.subject_id, r.object_id) == ("x", "y") and r.attrs["organizaciones"] == ["o1", "o2"]


def test_fecha_acotada_lee_fechas_ac_como_el_anio_1():
    from datamaps_ingest.relaciones_hist_db import _FechaAcotada

    loader = _FechaAcotada(1082)
    assert loader.load(b"0028-01-01 BC") == dt.date.min
    assert loader.load(b"1415-01-01") == dt.date(1415, 1, 1)
