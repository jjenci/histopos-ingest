"""Lo que ya existia lee y escribe solo la interpretacion por defecto (160).

Hoy todo esta en `estandar`, asi que el fallo no se ve hasta cargar otra fuente, y entonces sale
tarde: `hist-ohm-sync` y `hist-reparto` abortan por los triggers de la 160, o fusiones y metricas
se tragan filas ajenas. Aqui se siembra una unidad de otra interpretacion EN EL PEOR CASO, con
los codigos que una fuente no debe usar (el QID y el `ohm_relation` de una polity de OHM, un
`wikidata` basura, su mismo nombre primario), y se comprueba que nada de lo de antes la ve.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DB` y SE NIEGAN a correr si el nombre de la BD
no empieza por `t_`: vacian `hist.*`. Las de migracion no necesitan BD.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_hist_lindes_db import SIN_CAMBIOS_SYNC, VACIAR, catalogo, instantanea

from datamaps_ingest import gobiernos_db, hist_ohm, hist_reparto, relaciones_hist_db
from datamaps_ingest import hist_lindes as hl
from datamaps_ingest.relaciones_hist import Ref

DSN = os.environ.get("DATAMAPS_TEST_DB")
CAJA = "SRID=4326;MULTIPOLYGON(((-20 -40,-18 -40,-18 -38,-20 -38,-20 -40)))"


@pytest.fixture()
def conn():
    if not DSN:
        pytest.skip("sin DATAMAPS_TEST_DB (integracion con BD)")
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(DSN) as c:
        with c.cursor() as cur:
            cur.execute("SELECT current_database()")
            nombre = cur.fetchone()[0]
            if not nombre.startswith("t_"):
                pytest.fail(f"BD {nombre!r}: esta prueba vacia hist.* y solo corre en una t_*")
            cur.execute(f"TRUNCATE {VACIAR} CASCADE")
            cur.execute("DELETE FROM geo.entidad WHERE origen_modelo = 'hist.polity'")
        c.commit()
        yield c


def _sync(conn) -> hist_ohm.Informe:
    return hist_ohm.sincroniza(conn, instantanea(), wikidata=False, progreso=lambda _m: None)


def _entidad(cur, tipo: str) -> str:
    cur.execute("INSERT INTO public.entities (entity_type) VALUES (%s) RETURNING id", (tipo,))
    return str(cur.fetchone()[0])


def _afirmacion_ajena(cur, interpretacion: str = "cliopatria") -> str:
    src = _entidad(cur, "source")
    cur.execute("""INSERT INTO hist.source (entity_id, source_kind, title, license, raw_source_id)
                   VALUES (%s, 'dataset', 'Cliopatria', 'CC-BY-4.0', 'cliopatria')""", (src,))
    cur.execute("""INSERT INTO hist.assertion (source_id, locator, evidence_kind, confidence)
                   VALUES (%s, 'prueba', 'known', 'probable') RETURNING id""", (src,))
    asrt = str(cur.fetchone()[0])
    cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                   SELECT id, %s FROM hist.interpretation WHERE key = %s""", (asrt, interpretacion))
    return asrt


def _unidad(cur, asrt: str, codigos: tuple[tuple[str, str], ...] = (), asrt_codigos=None,
            nombre: str = "Alfa", clave: str = "1") -> SimpleNamespace:
    """Una unidad de otra fuente, con todo lo que cuelga de una polity."""
    pol, ter = _entidad(cur, "polity"), _entidad(cur, "territory")
    cur.execute("""INSERT INTO hist.polity (entity_id, polity_kind, start_earliest, start_latest,
                                            end_earliest, end_latest, assertion_id)
                   VALUES (%s, 'dataset_unit', '1800-01-01', '1800-01-01', '1900-01-01',
                           '1900-01-01', %s)""", (pol, asrt))
    cur.execute("INSERT INTO hist.territory (entity_id, territory_kind) VALUES (%s, 'country')",
                (ter,))
    cur.execute("""INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                                         start_latest, end_earliest, end_latest, assertion_id)
                   VALUES (%s, %s, 'sovereign_of', '1800-01-01', '1800-01-01', '1900-01-01',
                           '1900-01-01', %s)""", (pol, ter, asrt))
    cur.execute("""INSERT INTO hist.territory_shape
                     (territory_id, geom_core, start_earliest, start_latest, end_earliest,
                      end_latest, src_ref, assertion_id)
                   VALUES (%s, ST_GeomFromEWKT(%s), '1800-01-01', '1800-01-01', '1900-01-01',
                           '1900-01-01', %s, %s) RETURNING id""",
                (ter, CAJA, f"cliopatria:{clave}", asrt))
    forma = str(cur.fetchone()[0])
    cur.execute("""INSERT INTO hist.entity_name (entity_id, name, lang, name_kind, is_primary,
                                                 assertion_id)
                   VALUES (%s, %s, 'en', 'common', true, %s)""", (pol, nombre, asrt))
    for esquema, codigo in codigos:
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                                                     assertion_id)
                       VALUES (%s, %s, %s, true, %s)""",
                    (pol, esquema, codigo, asrt_codigos or asrt))
    return SimpleNamespace(polity=pol, territorio=ter, forma=forma, asrt=asrt)


def _peor_caso(cur) -> SimpleNamespace:
    return _unidad(cur, _afirmacion_ajena(cur),
                   (("wikidata", "Q900001"), ("ohm_relation", "101"),
                    ("wikidata", "none exists")))


def _foto_ajena(cur, u: SimpleNamespace) -> dict:
    """Las filas de la unidad, tal cual: el sync no puede cambiar ni una."""
    out = {}
    for k, q, arg in (
        ("polity", "SELECT polity_kind, possible, note, assertion_id FROM hist.polity "
                   "WHERE entity_id = %s", u.polity),
        ("vinculos", "SELECT subject_id, territory_id, possible FROM hist.tie "
                     "WHERE subject_id = %s", u.polity),
        ("lindes", "SELECT id, territory_id, src_ref, possible, md5(ST_AsBinary(geom_core)) "
                   "FROM hist.territory_shape WHERE territory_id = %s", u.territorio),
        ("codigos", "SELECT scheme, code, is_primary, assertion_id FROM hist.entity_code "
                    "WHERE entity_id = %s ORDER BY scheme, code", u.polity),
        ("nombres", "SELECT name, is_primary FROM hist.entity_name WHERE entity_id = %s",
         u.polity),
        ("pais", "SELECT modern_country_id FROM hist.territory WHERE entity_id = %s",
         u.territorio),
    ):
        cur.execute(q, (arg,))
        out[k] = cur.fetchall()
    return out


def _medidas(cur) -> dict:
    return {**hist_ohm.medidas(cur), **hist_ohm.medidas(cur, hist_ohm.COMPROBACIONES)}


def _polity_ohm(cur, qid: str) -> str:
    cur.execute("SELECT entity_id::text FROM hist.v_entity_code "
                "WHERE scheme = 'wikidata' AND code = %s", (qid,))
    return cur.fetchone()[0]


# ── hist-ohm-sync ─────────────────────────────────────────────────────────────


def test_el_sync_no_ve_ni_toca_una_unidad_con_los_codigos_de_ohm(conn):
    _sync(conn)
    with conn.cursor() as cur:
        antes = _medidas(cur)
        cur.execute("""SELECT count(*), count(*) FILTER (WHERE entidad_id IS NOT NULL)
                         FROM geo.entidad_frontera WHERE origen_modelo = 'hist.territory_shape'""")
        espejo = cur.fetchone()
        u = _peor_caso(cur)
        foto = _foto_ajena(cur, u)
        alfa = _polity_ohm(cur, "Q900001")
    conn.commit()

    inf = _sync(conn)

    assert inf.c["fusiones"] == 0
    assert inf.c["codigos_basura_borrados"] == 0
    assert inf.c["codigos_ohm_movidos"] == 0
    assert {k: inf.c[k] for k in SIN_CAMBIOS_SYNC} == dict.fromkeys(SIN_CAMBIOS_SYNC, 0)
    with conn.cursor() as cur:
        assert _foto_ajena(cur, u) == foto
        assert _medidas(cur) == antes
        cur.execute("""SELECT count(*), count(*) FILTER (WHERE entidad_id IS NOT NULL)
                         FROM geo.entidad_frontera WHERE origen_modelo = 'hist.territory_shape'""")
        assert cur.fetchone() == espejo
        cur.execute("SELECT count(*) FROM geo.entidad_codigo WHERE codigo = %s", (u.polity,))
        assert cur.fetchone()[0] == 0
        # Los lectores de codigos resuelven a la polity de OHM, no a la unidad.
        assert relaciones_hist_db.mapa_refs(cur)[Ref("wikidata", "Q900001")].entity_id == alfa
        assert relaciones_hist_db.mapa_refs(cur)[Ref("ohm_relation", "101")].entity_id == alfa
        assert u.polity not in relaciones_hist_db.vigencia_polity(cur)
        assert gobiernos_db.entidad_de_qid(cur, "Q900001") == alfa


def test_un_codigo_de_otra_interpretacion_no_impide_el_de_ohm(conn):
    """El INSERT ... WHERE NOT EXISTS mira solo la interpretacion por defecto."""
    _sync(conn)
    with conn.cursor() as cur:
        beta = _polity_ohm(cur, "Q900002")
        cur.execute("DELETE FROM hist.entity_code WHERE entity_id = %s AND scheme = 'ohm_relation' "
                    "AND code = '201'", (beta,))
        ajena = _afirmacion_ajena(cur)
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                                                     assertion_id)
                       VALUES (%s, 'ohm_relation', '201', true, %s) RETURNING id""", (beta, ajena))
        codigo_ajeno = cur.fetchone()[0]
    conn.commit()

    inf = _sync(conn)

    assert inf.c["codigos_nuevos"] == 1
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM hist.v_entity_code WHERE entity_id = %s "
                    "AND scheme = 'ohm_relation' AND code = '201'", (beta,))
        assert cur.fetchone()[0] == 1
        # ...y la de la otra sigue como estaba: ni borrada ni despojada de su primario.
        cur.execute("SELECT is_primary FROM hist.entity_code WHERE id = %s", (codigo_ajeno,))
        assert cur.fetchone() == (True,)


def test_una_candidata_ajena_es_un_error_y_no_una_fusion(conn):
    _sync(conn)
    with conn.cursor() as cur:
        # El dato roto que el filtro no puede ocultar: la unidad es de otra interpretacion, pero
        # su QID se ha escrito con una afirmacion de la de defecto.
        cur.execute("SELECT DISTINCT assertion_id::text FROM hist.v_tie")
        defecto = cur.fetchone()[0]
        u = _unidad(cur, _afirmacion_ajena(cur), (("wikidata", "Q900001"),), asrt_codigos=defecto)
    conn.commit()

    with pytest.raises(hist_ohm.InterpretacionAjenaError, match=u.polity):
        _sync(conn)
    conn.rollback()

    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM hist.polity WHERE entity_id = %s", (u.polity,))
        assert cur.fetchone()[0] == 1


def _segunda_beta(cur) -> str:
    """Una polity de defecto con el QID de Beta y sin lindes: el sync la funde en Beta."""
    cur.execute("SELECT DISTINCT assertion_id::text FROM hist.v_tie")
    defecto = cur.fetchone()[0]
    per = _entidad(cur, "polity")
    cur.execute("INSERT INTO hist.polity (entity_id, assertion_id) VALUES (%s, %s)", (per, defecto))
    cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id)
                   VALUES (%s, 'wikidata', 'Q900002', true, %s)""", (per, defecto))
    return per


def test_la_fusion_reapunta_la_equivalencia_a_la_superviviente(conn):
    _sync(conn)
    with conn.cursor() as cur:
        beta = _polity_ohm(cur, "Q900002")
        per = _segunda_beta(cur)
        ajena = _afirmacion_ajena(cur)
        u = _unidad(cur, ajena, (("cliopatria", "Alfa"),))
        cur.execute("SELECT id FROM hist.interpretation WHERE key = 'cliopatria'")
        interp = cur.fetchone()[0]
        # La misma equivalencia con las dos: al fundirlas sobra una, y sin quitarla el UPDATE
        # chocaria con `equivalencia_unica`.
        for destino, relacion in ((per, "misma"), (beta, "misma"), (per, "solapa")):
            cur.execute("""INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id,
                                                          relacion, metodo, evidencia, assertion_id)
                           VALUES (%s, %s, %s, %s, 'revision_humana', 'prueba', %s)""",
                        (interp, u.polity, destino, relacion, ajena))
    conn.commit()

    inf = _sync(conn)

    assert inf.c["fusiones"] == 1
    assert inf.c["fusion_equivalencias_reapuntadas"] == 1
    with conn.cursor() as cur:
        cur.execute("SELECT destino_id::text, relacion FROM hist.equivalencia "
                    "WHERE polity_id = %s ORDER BY relacion", (u.polity,))
        assert cur.fetchall() == [(beta, "misma"), (beta, "solapa")]
        cur.execute("SELECT count(*) FROM hist.polity WHERE entity_id = %s", (per,))
        assert cur.fetchone()[0] == 0


def test_no_funde_una_polity_con_filas_de_otra_interpretacion(conn):
    _sync(conn)
    with conn.cursor() as cur:
        per = _segunda_beta(cur)
        ajena = _afirmacion_ajena(cur)
        cur.execute("""INSERT INTO hist.entity_name (entity_id, name, name_kind, is_primary,
                                                     assertion_id)
                       VALUES (%s, 'Beta segun otra fuente', 'common', true, %s)""", (per, ajena))
    conn.commit()

    with pytest.raises(hist_ohm.InterpretacionAjenaError, match="1 nombres"):
        _sync(conn)
    conn.rollback()

    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM hist.polity WHERE entity_id = %s", (per,))
        assert cur.fetchone()[0] == 1


def test_la_dedupe_de_la_fusion_no_borra_el_codigo_ajeno_de_la_superviviente(conn):
    _sync(conn)
    with conn.cursor() as cur:
        beta = _polity_ohm(cur, "Q900002")
        _segunda_beta(cur)
        ajena = _afirmacion_ajena(cur)
        # Id menor que cualquiera: la dedupe conserva el id menor de cada (esquema, codigo).
        menor = str(uuid.UUID(int=1))
        cur.execute("""INSERT INTO hist.entity_code (id, entity_id, scheme, code, is_primary,
                                                     assertion_id)
                       VALUES (%s, %s, 'wikidata', 'Q900002', false, %s)""", (menor, beta, ajena))
    conn.commit()

    inf = _sync(conn)

    assert inf.c["fusiones"] == 1
    with conn.cursor() as cur:
        cur.execute("SELECT id::text FROM hist.entity_code WHERE entity_id = %s "
                    "AND scheme = 'wikidata' AND code = 'Q900002' ORDER BY id", (beta,))
        filas = [r[0] for r in cur.fetchall()]
        assert menor in filas
        cur.execute("SELECT count(*) FROM hist.v_entity_code WHERE entity_id = %s "
                    "AND scheme = 'wikidata' AND code = 'Q900002'", (beta,))
        assert cur.fetchone()[0] == 1


# ── Derivados: tierra y reparto ───────────────────────────────────────────────


def test_shape_tierra_solo_recorre_lindes_de_defecto(conn):
    """Con la linde ajena en la lista, el trigger de `hist.shape_tierra` abortaria el lote."""
    _sync(conn)
    with conn.cursor() as cur:
        _peor_caso(cur)
        cur.execute("SELECT count(*) FROM hist.v_shape_base")
        n = cur.fetchone()[0]
    conn.commit()
    mensajes: list[str] = []
    with conn.cursor() as cur:
        hist_ohm._llena_shape_tierra(conn, cur, mensajes.append)
    assert f"recortando {n} lindes contra la tierra de hoy..." in mensajes
    assert any(m.endswith("0 no se pudieron recortar") for m in mensajes)


def test_el_reparto_solo_mide_lindes_de_defecto(conn, monkeypatch):
    """Una fila ajena en las caches (de antes de los triggers) no vuelve a medirse: al escribirla,
    el trigger abortaria `hist-reparto`."""
    _sync(conn)
    pais, nivel = 990_001, "prueba"
    with conn.cursor() as cur:
        u = _peor_caso(cur)
        cur.execute("SELECT id::text FROM hist.v_shape_base WHERE src_ref ~ '^ohm_relation:'")
        propias = sorted(r[0] for r in cur.fetchall())
        cur.execute("SET session_replication_role = replica")
        for s in [*propias, u.forma]:
            cur.execute("INSERT INTO hist.shape_tierra (shape_id, geom) VALUES "
                        "(%s, ST_GeomFromEWKT(%s))", (s, CAJA))
    conn.commit()

    lotes: list[list[dict]] = []

    def _anota(_conn, _cur, _sql, ls, **_kw):
        lotes.append(ls)
        return 0, 0, 0

    monkeypatch.setattr(hist_reparto, "_por_lotes", _anota)
    with conn.cursor() as cur:
        hist_reparto.refresca_areas(conn, cur, progreso=lambda _m: None)
        medidas = [i for lote in lotes[-1] for i in lote["ids"]]
        assert sorted(medidas) == propias

        for s in [*propias, u.forma]:
            cur.execute("INSERT INTO hist.reparto_area (shape_id, pais_entidad_id, area_km2) "
                        "VALUES (%s, %s, 1)", (s, pais))
        hist_reparto.refresca_solapes(conn, cur, progreso=lambda _m: None)
        pares = [p for lote in lotes[-1] for p in [*lote["a"], *lote["b"]]]
        assert pares, "las dos polities de OHM si coexisten y se tocan"
        assert u.forma not in pares

        cur.execute("INSERT INTO hist.reparto_pieza (nivel, pieza, pais_entidad_id, area_km2) "
                    "VALUES (%s, 'p', %s, 1)", (nivel, pais))
        hist_reparto.refresca_areas_pieza(conn, cur, SimpleNamespace(nivel=nivel),
                                          progreso=lambda _m: None)
        assert sorted(i for lote in lotes[-1] for i in lote["ids"]) == propias
        cur.execute("SET session_replication_role = origin")
        cur.execute("DELETE FROM hist.reparto_pieza WHERE nivel = %s", (nivel,))
    conn.commit()


# ── Editoriales y organizaciones ──────────────────────────────────────────────


def test_una_unidad_con_el_mismo_qid_no_vuelve_ambigua_la_editorial(conn, tmp_path: Path):
    _sync(conn)
    with conn.cursor() as cur:
        u = _peor_caso(cur)
    conn.commit()

    c, _est = hl.carga(conn, catalogo(tmp_path), progreso=lambda _m: None)

    assert c["lindes_nuevas"] == 1
    with conn.cursor() as cur:
        cur.execute("SELECT s.territory_id::text FROM hist.territory_shape s "
                    "WHERE s.src_ref = 'editorial:alfa_1850'")
        assert cur.fetchone()[0] != u.territorio


def test_crea_organizacion_no_reutiliza_la_unidad_de_otra_fuente(conn):
    with conn.cursor() as cur:
        u = _unidad(cur, _afirmacion_ajena(cur), (("wikidata", "Q900777"),))
        cur.execute("""INSERT INTO hist.assertion (evidence_kind, confidence, locator)
                       VALUES ('known', 'probable', 'prueba') RETURNING id""")
        asrt = str(cur.fetchone()[0])
        cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                       SELECT id, %s FROM hist.interpretation WHERE is_default""", (asrt,))
        ent = relaciones_hist_db.crea_organizacion(
            cur, "Q900777", "league", "Liga", None, (None, None, None, None, "unknown"), asrt)
        assert ent != u.polity
        assert relaciones_hist_db.mapa_refs(cur)[Ref("wikidata", "Q900777")].entity_id == ent
    conn.rollback()


# ── La migracion ──────────────────────────────────────────────────────────────


class _Cur:
    def __init__(self, fila: tuple) -> None:
        self.fila = fila

    def execute(self, *_a, **_k) -> None:
        pass

    def fetchone(self) -> tuple:
        return self.fila


@pytest.mark.parametrize("fila", [("g", "i", "e", None, "v"), ("g", "i", "e", "q", None)])
def test_el_sync_exige_la_159(fila):
    with pytest.raises(hist_ohm.SinMigracionError, match="160_fronteras_historicas_fuentes"):
        hist_ohm._comprueba_migracion(_Cur(fila))


def test_el_reparto_exige_la_159():
    with pytest.raises(hist_reparto.SinMigracionError, match="160_fronteras_historicas_fuentes"):
        hist_reparto._comprueba_migracion(_Cur(("p", "l", "d", None)))

