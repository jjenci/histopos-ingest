"""Cliopatria contra Postgres de verdad, con la mini-instantánea y polities «de OHM» de juguete.

Se salta sin `DATAMAPS_TEST_DB`. Como `test_hist_fuentes_db.py`, no vacía ni confirma nada: todo
corre en UNA transacción que acaba en ROLLBACK, y `_Conexion` convierte en savepoints el
`commit`/`rollback` de `carga()`. Exige una BD en la 160 con la interpretación `cliopatria` vacía
(si no lo está, falla y lo dice); con eso vale en cualquiera.
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import psycopg
import pytest

from datamaps_ingest import hist_fuentes as hf
from datamaps_ingest.hist_fuentes import Lote
from datamaps_ingest.sources import cliopatria as m

DSN = os.environ.get("DATAMAPS_TEST_DB")
pytestmark = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DB (integracion con BD)")

MINI = Path(__file__).parent / "fixtures" / "cliopatria" / "cliopatria_mini.geojson"
#: Filas base (lindes), y unidades de la mini-instantánea: 19 con lindes y 4 agrupaciones.
LINDES, UNIDADES = 28, 23
#: Lo que dejaría rastro si la prueba confirmase algo.
TABLAS = ("hist.polity", "hist.territory", "hist.territory_shape", "hist.tie", "hist.entity_name",
          "hist.entity_code", "hist.relation", "hist.assertion", "hist.source",
          "hist.fuente_informe", "hist.equivalencia", "staging.hist_identidad_propuesta",
          "staging.hist_cruce", "public.entities", "raw.raw_documents")


class _Conexion:
    """`commit`/`rollback` como savepoints de una transacción exterior (ver el docstring)."""

    def __init__(self, real: psycopg.Connection) -> None:
        self.real = real
        self._ejecuta("SAVEPOINT carga")

    def _ejecuta(self, *sentencias: str) -> None:
        with self.real.cursor() as cur:
            for s in sentencias:
                cur.execute(s)

    def cursor(self, *a: Any, **k: Any) -> psycopg.Cursor:
        return self.real.cursor(*a, **k)

    def commit(self) -> None:
        self._ejecuta("RELEASE SAVEPOINT carga", "SAVEPOINT carga")

    def rollback(self) -> None:
        self._ejecuta("ROLLBACK TO SAVEPOINT carga")

    def transaction(self, *a: Any, **k: Any) -> Any:
        return self.real.transaction(*a, **k)


def _recuentos(c: psycopg.Connection) -> dict[str, int]:
    with c.cursor() as cur:
        out = {}
        for t in TABLAS:
            cur.execute(f"SELECT count(*) FROM {t}")
            out[t] = cur.fetchone()[0]
    c.rollback()
    return out


@pytest.fixture(scope="module")
def _antes() -> Iterator[None]:
    """Comprueba de verdad, con otra conexión, que el módulo entero no deja rastro."""
    with psycopg.connect(DSN) as c:
        antes = _recuentos(c)
    yield
    with psycopg.connect(DSN) as c:
        assert _recuentos(c) == antes


@pytest.fixture()
def conn(_antes: None) -> Iterator[_Conexion]:
    with psycopg.connect(DSN) as real:
        with real.cursor() as cur:
            cur.execute("""SELECT count(*) FROM hist.interpretation_assertion ia
                             JOIN hist.interpretation i ON i.id = ia.interpretation_id
                            WHERE i.key = 'cliopatria'""")
            if cur.fetchone()[0]:
                pytest.fail("la interpretación cliopatria no está vacía en esta BD")
        try:
            yield _Conexion(real)
        finally:
            real.rollback()


def lote_mini() -> Lote:
    return m.normaliza_features(json.loads(MINI.read_text(encoding="utf-8"))["features"])


def carga(c: _Conexion, lote: Lote | None = None, **kw: Any) -> Any:
    return hf.carga(c, m.FUENTE, lote or lote_mini(), extra=m.carga_extra, **kw)


def filas(c: _Conexion, sql: str, *params: Any) -> list[tuple]:
    with c.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def uno(c: _Conexion, sql: str, *params: Any) -> Any:
    return filas(c, sql, *params)[0][0]


def geom(lote: Lote, locator: str) -> bytes:
    return next(x.geom for x in lote.lindes if x.locator == locator)


def polity_ohm(c: _Conexion, nombres: list[tuple[str, str | None]], qid: str, ewkb: bytes,
               desde: str, hasta: str | None = None) -> str:
    """Una polity de la interpretación por defecto, como las de OHM, con su territorio y linde."""
    with c.cursor() as cur:
        cur.execute("SELECT id FROM hist.assertion WHERE locator = 'prueba: defecto'")
        fila = cur.fetchone()
        if fila:
            asrt = fila[0]
        else:
            cur.execute("""INSERT INTO hist.assertion (locator, note)
                           VALUES ('prueba: defecto', 'prueba') RETURNING id""")
            asrt = cur.fetchone()[0]
            cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id,
                                                                      assertion_id)
                           SELECT id, %s FROM hist.interpretation WHERE is_default""", (asrt,))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('polity') RETURNING id")
        pid = cur.fetchone()[0]
        v = (desde, desde, hasta, hasta)
        cur.execute("""INSERT INTO hist.polity (entity_id, start_earliest, start_latest,
                                                end_earliest, end_latest, assertion_id)
                       VALUES (%s, %s::date, %s::date, %s::date, %s::date, %s)""", (pid, *v, asrt))
        for i, (nombre, lang) in enumerate(nombres):
            cur.execute("""INSERT INTO hist.entity_name (entity_id, name, lang, is_primary,
                                                         assertion_id)
                           VALUES (%s, %s, %s, %s, %s)""", (pid, nombre, lang, i == 0, asrt))
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                                                     assertion_id)
                       VALUES (%s, 'wikidata', %s, true, %s)""", (pid, qid, asrt))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('territory') RETURNING id")
        ter = cur.fetchone()[0]
        cur.execute("INSERT INTO hist.territory (entity_id, territory_kind) VALUES (%s, 'country')",
                    (ter,))
        cur.execute("""INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                                             start_latest, end_earliest, end_latest, assertion_id)
                       VALUES (%s, %s, 'sovereign_of', %s::date, %s::date, %s::date, %s::date, %s)
                    """, (pid, ter, *v, asrt))
        cur.execute("""INSERT INTO hist.territory_shape (territory_id, geom_core, start_earliest,
                               start_latest, end_earliest, end_latest, src_ref, assertion_id)
                       VALUES (%s, ST_GeomFromEWKB(%s), %s::date, %s::date, %s::date, %s::date, %s,
                               %s)""", (ter, ewkb, *v, f"ohm_relation:9{qid[1:]}", asrt))
    return str(pid)


def siembra_ohm(c: _Conexion) -> dict[str, str]:
    """Los casos de prueba: la polity buena y la que el QID malo de Cliopatria señala."""
    x = lote_mini()
    return {
        "Q1000": polity_ohm(c, [("Gabon", None)], "Q1000", geom(x, "Gabon|1961|2023"),
                            "1960-08-17"),
        "Q214": polity_ohm(c, [("Slovensko", None), ("Slovakia", "en")], "Q214",
                           geom(x, "Slovakia|1992|2023"), "1993-01-01"),
        "Q33946": polity_ohm(c, [("Československo", None), ("Czechoslovakia", "en")], "Q33946",
                             geom(x, "Czechoslovakia|1919|1919"), "1918-10-28", "1993-01-01"),
        "Q884": polity_ohm(c, [("대한민국", None), ("Republic of Korea", "en")], "Q884",
                           geom(x, "Republic of Korea|1948|1952"), "1948-08-15"),
        "Q423": polity_ohm(c, [("조선", None)], "Q423",
                           geom(x, "Democratic People's Republic of Korea|1948|1952"),
                           "1948-09-09"),
        "Q2277": polity_ohm(c, [("Imperium Romanum", None), ("Roman Empire", "en")], "Q2277",
                            geom(x, "Roman Empire|-14|0"), "0028-01-01 BC", "0395-01-01"),
        "Q12544": polity_ohm(c, [("Imperium Romanum Orientale", None)], "Q12544",
                             geom(x, "Eastern Roman Empire|395|395"), "0395-01-01", "1454-01-01"),
        "Q148": polity_ohm(c, [("中华人民共和国", None)], "Q148",
                           geom(x, "People's Republic of China|1950|1952"), "1949-10-01"),
        "Q13426199": polity_ohm(c, [("中華民國", None)], "Q13426199",
                                geom(x, "Republic of China|1914|1915"), "1912-01-01"),
    }


def cruce(c: _Conexion, origen: str, destino: str, **kw: str) -> None:
    with c.cursor() as cur:
        cur.execute(
            """INSERT INTO staging.hist_cruce (raw_source_id, version, fichero, dataset, ref_origen,
                        ref_destino, tipo, por_que, licencia, revisado)
               VALUES ('chronoatlas', '4df9d52', 'data/imports/cliopatria/polity-crosswalk.yaml',
                       'cliopatria', %s, %s, %s, 'Prueba.', 'CC-BY-4.0', true)""",
            (origen, destino, kw.get("tipo", "same-state")))


def casadas(c: _Conexion) -> dict[str, tuple]:
    """Unidad → (polity destino, método, licencia, inicio, fin)."""
    return {u: (str(d), me, li, a, b) for u, d, me, li, a, b in filas(c, """
        SELECT cod.code, q.destino_id, q.metodo, q.licencia_evidencia, q.start_earliest::text,
               q.end_latest::text
          FROM hist.equivalencia q
          JOIN hist.v_entity_code_interp cod ON cod.entity_id = q.polity_id
         WHERE cod.interpretacion = 'cliopatria' AND cod.scheme = 'cliopatria'""")}


def foto(c: _Conexion) -> dict[str, Any]:
    """Todo lo que deja la carga, sin los ids generados."""
    return {
        "polities": sorted(filas(c, """SELECT p.polity_kind, p.start_earliest::text,
                p.end_latest::text, p.note FROM hist.v_polity_interp p
                WHERE p.interpretacion = 'cliopatria'""")),
        "lindes": sorted(filas(c, """SELECT src_ref, md5(ST_AsEWKB(geom_core)),
                start_earliest::text, end_latest::text, certainty, locator
                FROM hist.v_shape_interp WHERE interpretacion = 'cliopatria'""")),
        "codigos": sorted(filas(c, """SELECT scheme, code, is_primary, note
                FROM hist.v_entity_code_interp WHERE interpretacion = 'cliopatria'""")),
        "nombres": sorted(filas(c, """SELECT name, lang, is_primary FROM hist.v_name_interp
                WHERE interpretacion = 'cliopatria'""")),
        "relaciones": sorted(filas(c, """SELECT r.src_ref, r.relation_type, r.start_earliest::text,
                r.end_latest::text FROM hist.relation r
                JOIN hist.interpretation_assertion ia USING (assertion_id)
                JOIN hist.interpretation i ON i.id = ia.interpretation_id
                WHERE i.key = 'cliopatria'""")),
        "informe": sorted(filas(c, """SELECT locator, estado, motivo, version
                FROM hist.fuente_informe WHERE raw_source_id = 'cliopatria'""")),
        "equivalencias": sorted(casadas(c).items()),
        "propuestas": sorted(filas(c, """SELECT unidad_ref, tipo, motivo
                FROM staging.hist_identidad_propuesta WHERE raw_source_id = 'cliopatria'""")),
    }


# ── La carga ──────────────────────────────────────────────────────────────────


def test_segundo_run_sin_cambios(conn: _Conexion) -> None:
    siembra_ohm(conn)
    cruce(conn, "cliopatria-republic-of-china", "wikidata:Q13426199")
    uno_c = carga(conn)
    assert uno_c["lindes_nuevas"] == LINDES
    assert uno_c["unidades_nuevas"] == UNIDADES
    antes = foto(conn)
    dos = carga(conn)
    assert hf.cambios(dos) == {}
    assert dos["lindes_iguales"] == LINDES
    assert foto(conn) == antes


def test_dry_run_no_deja_nada(conn: _Conexion) -> None:
    c = carga(conn, dry_run=True)
    assert c["lindes_nuevas"] == LINDES
    assert not filas(conn, """SELECT 1 FROM hist.v_shape_interp
                               WHERE interpretacion = 'cliopatria'""")


def test_el_comando_de_punta_a_punta_con_archivo(conn: _Conexion, tmp_path: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("cliopatria_polities_only_v999.geojson", MINI.read_text(encoding="utf-8"))
    archivo = tmp_path / "c.zip"
    archivo.write_bytes(buf.getvalue())
    p = hf.pin("cliopatria")
    fijada = replace(p, sha256=hf.sha256(buf.getvalue()), bytes=len(buf.getvalue()))
    monkeypatch.setattr(hf, "pines", lambda path=None: [fijada])
    c = hf.ejecuta("cliopatria", conn, None, archivo=archivo, cache_dir=tmp_path)
    assert c["lindes_nuevas"] == LINDES
    assert uno(conn, """SELECT version_ref->>'sha256' FROM hist.interpretacion_fuente f
                          JOIN hist.interpretation i ON i.id = f.interpretation_id
                         WHERE i.key = 'cliopatria'""") == fijada.sha256
    assert hf.cambios(hf.ejecuta("cliopatria", conn, None, archivo=archivo,
                                 cache_dir=tmp_path)) == {}


def test_atribucion_y_version_en_lo_que_lee_la_web(conn: _Conexion) -> None:
    carga(conn)
    version, atribucion, spdx, nc = filas(conn, """
        SELECT version, atribucion, licencia_spdx, no_comercial
          FROM hist.v_interpretacion_licencia WHERE interpretacion = 'cliopatria'""")[0]
    assert version == hf.pin("cliopatria").version
    assert version in atribucion
    assert (spdx, nc) == ("CC-BY-4.0", False)


def test_como_queda_clasificado_lo_que_lee_la_web(conn: _Conexion) -> None:
    carga(conn)
    assert filas(conn, """SELECT DISTINCT certainty, boundary_kind, evidence_kind, confidence
                            FROM hist.v_shape_interp WHERE interpretacion = 'cliopatria'""") == [
        ("approximate", "linear", "reconstructed", "probable")]
    assert filas(conn, """SELECT DISTINCT polity_kind FROM hist.v_polity_interp
                           WHERE interpretacion = 'cliopatria'""") == [("dataset_unit",)]


def test_una_agrupacion_no_tiene_lindes_y_una_relation_no_es_unidad(conn: _Conexion) -> None:
    carga(conn)
    claves = {x[0] for x in filas(conn, """SELECT code FROM hist.v_entity_code_interp
        WHERE interpretacion = 'cliopatria' AND scheme = 'cliopatria'""")}
    assert "(British Empire)" in claves
    assert "(Alliance between Elam and Babylonia)" not in claves
    assert not [r for r in foto(conn)["lindes"] if r[0].startswith("cliopatria:(")]
    estados = dict(filas(conn, """SELECT motivo, count(*) FROM hist.fuente_informe
                                   WHERE raw_source_id = 'cliopatria' GROUP BY 1"""))
    assert estados == {"": LINDES, m.MOTIVO_AGRUPACION: 4, m.MOTIVO_RELATION: 1}


def test_member_of_en_hist_relation(conn: _Conexion) -> None:
    carga(conn)
    assert [r[:2] for r in foto(conn)["relaciones"] if "British Raj" in r[0]] == [
        ("cliopatria:member_of:British Raj|(British Empire)|1859", "member_of")]


def test_el_codigo_seshat_y_el_qid_se_guardan_y_ningun_reservado(conn: _Conexion) -> None:
    carga(conn)
    esquemas = {x[0] for x in foto(conn)["codigos"]}
    assert esquemas == {"cliopatria", "seshat", "wikidata_fuente"}


# ── Fechas en la BD ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(("fecha", "src_ref"), [
    ("0015-01-01 BC", "cliopatria:Roman Empire|-14|0"),
    ("0001-12-31 BC", "cliopatria:Roman Empire|-14|0"),   # el año 0, entero
    ("0001-01-01", "cliopatria:Roman Empire|1|5"),
    ("0005-12-31", "cliopatria:Roman Empire|1|5"),
])
def test_lo_que_se_pinta_en_el_ano_cero(conn: _Conexion, fecha: str, src_ref: str) -> None:
    carga(conn)
    assert [x[0] for x in filas(conn, """SELECT src_ref FROM hist.shape_de('cliopatria', %s::date)
                                          WHERE nombre = 'Roman Empire'""", fecha)] == [src_ref]


@pytest.mark.parametrize(("fecha", "n"), [
    ("3000-07-01 BC", 1),
    ("2702-12-31 BC", 1),    # el último día del año astronómico -2701, que es el 2702 a. C.
    ("2701-01-01 BC", 0),    # final exclusivo: el primer día del hueco
    ("2500-07-01 BC", 0),    # dentro del hueco, aunque el casco de la unidad lo cubra
    ("2150-07-01 BC", 1),
])
def test_un_hueco_no_se_pinta(conn: _Conexion, fecha: str, n: int) -> None:
    carga(conn)
    assert uno(conn, """SELECT count(*) FROM hist.shape_de('cliopatria', %s::date)
                         WHERE nombre = 'Elam'""", fecha) == n


def test_la_vigencia_de_la_polity_es_el_casco(conn: _Conexion) -> None:
    carga(conn)
    filas_elam = filas(conn, """SELECT p.start_earliest::text, p.end_latest::text, p.note
                                  FROM hist.v_polity_interp p
                                  JOIN hist.v_name_interp n ON n.entity_id = p.entity_id
                                   AND n.interpretacion = p.interpretacion
                                 WHERE p.interpretacion = 'cliopatria' AND n.name = 'Elam'""")
    assert filas_elam == [("3201-01-01 BC", "2101-01-01 BC", "Sin filas en los años -2700..-2201.")]


# ── Casamiento de identidad ───────────────────────────────────────────────────


def test_casos_de_prueba_de_identidad(conn: _Conexion) -> None:
    ohm = siembra_ohm(conn)
    carga(conn)
    q = casadas(conn)
    # Un QID bueno.
    assert q["Gabon"][:3] == (ohm["Q1000"], "qid_verificado", "CC-BY-4.0")
    # Un QID malo no casa con lo que nombra; el nombre, con la polity buena.
    assert q["Slovakia"][:2] == (ohm["Q214"], "nombre_vigencia_iou")
    assert q["Republic of Korea"][:2] == (ohm["Q884"], "nombre_vigencia_iou")
    assert q["Roman Empire"][:2] == (ohm["Q2277"], "nombre_vigencia_iou")
    # La evidencia vale donde coinciden unidad y destino, no toda la vida de la unidad.
    assert q["Slovakia"][3:] == ("1993-01-01", "2025-01-01")
    # Y las dudas dicen qué candidato se ha quedado fuera.
    dudas = {(u, t): cand for u, t, cand in filas(conn, """
        SELECT unidad_ref, tipo, candidatos FROM staging.hist_identidad_propuesta
         WHERE raw_source_id = 'cliopatria'""")}
    assert dudas[("Slovakia", "qid_sospechoso")] == [
        {"polity_id": ohm["Q33946"], "ref": "wikidata:Q33946"}]
    assert dudas[("Republic of China", "qid_sospechoso")] == [
        {"polity_id": ohm["Q148"], "ref": "wikidata:Q148"}]


def test_el_dueno_de_un_qid_compartido_espera_a_una_persona(conn: _Conexion) -> None:
    siembra_ohm(conn)
    carga(conn)
    q = casadas(conn)
    assert "People's Republic of China" not in q
    assert "Democratic People's Republic of Korea" not in q


def test_un_cruce_de_chronoatlas_casa_la_republica_de_china(conn: _Conexion) -> None:
    ohm = siembra_ohm(conn)
    cruce(conn, "cliopatria-republic-of-china", "wikidata:Q13426199")
    cruce(conn, "cliopatria-ya-no-existe", "wikidata:Q214")
    cruce(conn, "cliopatria-han", "wikidata:Q214")
    cruce(conn, "cliopatria-gabon", "north-korea-1948-1953")
    c = carga(conn)
    assert casadas(conn)["Republic of China"][:3] == (ohm["Q13426199"], "cruce_chronoatlas",
                                                      "CC-BY-4.0")
    assert (c["cruces_leidos"], c["cruces_usados"], c["cruces_slug_perdido"],
            c["cruces_slug_ambiguo"], c["cruces_destino_sin_resolver"]) == (4, 1, 1, 1, 1)


def test_sin_cruces_se_carga_igual(conn: _Conexion) -> None:
    c = carga(conn)
    assert c["cruces_leidos"] == 0
    assert c["lindes_nuevas"] == LINDES


def test_un_cruce_contra_un_qid_verificado_abre_una_duda(conn: _Conexion) -> None:
    ohm = siembra_ohm(conn)
    cruce(conn, "cliopatria-gabon", "wikidata:Q214")
    carga(conn)
    assert "Gabon" not in casadas(conn)
    [(tipo, candidatos)] = filas(conn, """SELECT tipo, candidatos
        FROM staging.hist_identidad_propuesta
        WHERE raw_source_id = 'cliopatria' AND unidad_ref = 'Gabon'""")
    assert tipo == "cruce_contradictorio"
    assert {x["polity_id"] for x in candidatos} == {ohm["Q1000"], ohm["Q214"]}


def test_un_qid_y_un_cruce_a_polities_de_tiempos_distintos_son_dos_tramos(conn: _Conexion) -> None:
    # A y su sucesora B. El cruce no trae fechas, y no por eso se solapa con todo.
    x = lote_mini()
    g = geom(x, "Gabon|1961|2023")
    antes = polity_ohm(conn, [("Gabon", None)], "Q1000", g, "1960-08-17", "1990-01-01")
    despues = polity_ohm(conn, [("République gabonaise", None)], "Q777777", g, "1990-01-01")
    cruce(conn, "cliopatria-gabon", "wikidata:Q777777")
    c = carga(conn)
    assert c["cruces_contradictorios"] == 0
    tramos = filas(conn, """
        SELECT q.destino_id::text, q.metodo, q.start_earliest::text, q.end_latest::text
          FROM hist.equivalencia q
          JOIN hist.v_entity_code_interp cod ON cod.entity_id = q.polity_id
         WHERE cod.interpretacion = 'cliopatria' AND cod.scheme = 'cliopatria'
           AND cod.code = 'Gabon' ORDER BY 3""")
    assert tramos == [(antes, "qid_verificado", "1961-01-01", "1990-01-01"),
                      (despues, "cruce_chronoatlas", "1990-01-01", "2025-01-01")]
    assert not filas(conn, """SELECT 1 FROM staging.hist_identidad_propuesta
        WHERE raw_source_id = 'cliopatria' AND unidad_ref = 'Gabon'""")


def test_la_duda_de_un_qid_dice_que_un_cruce_llega_a_la_misma_polity(conn: _Conexion) -> None:
    ohm = siembra_ohm(conn)
    cruce(conn, "cliopatria-people-s-republic-of-china", "wikidata:Q148")
    c = carga(conn)
    assert casadas(conn)["People's Republic of China"][:2] == (ohm["Q148"], "cruce_chronoatlas")
    assert c["qid_en_duda_con_cruce_al_mismo_destino"] == 1
    assert uno(conn, """SELECT evidencia FROM staging.hist_identidad_propuesta
        WHERE raw_source_id = 'cliopatria' AND unidad_ref = %s AND tipo = 'qid_sospechoso'""",
               "People's Republic of China")["cruce_al_mismo_destino"] == ["wikidata:Q148"]
    # Y la duda de quien no tiene cruce sigue sin decirlo.
    assert "cruce_al_mismo_destino" not in uno(conn, """SELECT evidencia
        FROM staging.hist_identidad_propuesta
        WHERE raw_source_id = 'cliopatria' AND unidad_ref = 'Republic of China'
          AND tipo = 'qid_sospechoso'""")


def test_nada_se_escribe_sobre_las_polities_de_ohm(conn: _Conexion) -> None:
    ohm = siembra_ohm(conn)

    def de_ohm() -> list[tuple]:
        return sorted(filas(conn, """SELECT entity_id::text, scheme, code FROM hist.entity_code
                                      WHERE entity_id = ANY(%s::uuid[])""", list(ohm.values())))

    antes = de_ohm()
    carga(conn)
    assert de_ohm() == antes
    assert not filas(conn, """SELECT 1 FROM hist.v_entity_code_interp
                               WHERE interpretacion = 'cliopatria' AND scheme = 'wikidata'""")


# ── El freno ──────────────────────────────────────────────────────────────────


def test_un_fichero_sin_filas_no_borra_la_capa(conn: _Conexion) -> None:
    carga(conn)
    with pytest.raises(hf.FrenoDeSeguridad):
        carga(conn, m.normaliza_features([]))
    assert filas(conn, """SELECT 1 FROM hist.v_shape_interp
                           WHERE interpretacion = 'cliopatria' LIMIT 1""")


def test_una_primera_carga_sin_filas_tampoco_pasa(conn: _Conexion) -> None:
    with pytest.raises(hf.FrenoDeSeguridad, match="vacío"):
        carga(conn, m.normaliza_features([]))


def _sin_unidades(lote: Lote, n: int) -> Lote:
    fuera = {u.clave for u in lote.unidades[:n]}
    lote.unidades = lote.unidades[n:]
    lote.lindes = [x for x in lote.lindes if x.unidad not in fuera]
    lote.relaciones = [r for r in lote.relaciones
                       if r.sujeto not in fuera and r.objeto not in fuera]
    lote.informe = [i for i in lote.informe if i.unidad not in fuera]
    lote.identidad = [e for e in lote.identidad if e.unidad not in fuera]
    lote.propuestas = [p for p in lote.propuestas if p.unidad not in fuera]
    return lote


def test_permitir_borrado_salta_el_freno(conn: _Conexion) -> None:
    carga(conn)
    # Sin la unidad, sus lindes se van. Se deja una: se borra todo lo demás.
    with pytest.raises(hf.FrenoDeSeguridad):
        carga(conn, _sin_unidades(lote_mini(), UNIDADES - 1))
    c = carga(conn, _sin_unidades(lote_mini(), UNIDADES - 1), permitir_borrado=True)
    assert c["unidades_borradas"] == UNIDADES - 1
