"""Migración 187 (fase 6, I2): una cartografía nueva sin tocar la app.

Una interpretación nueva en `hist.interpretacion_fuente` se da de alta sola como cartografía con
fecha (dominio `historico`, dato `ninguno`, año 1900), sale en `geo.v_cartografia` con lindes y,
tras refrescar `geo.eje_cartografia`, tiene su eje de años. La parte de `geo.fronteras_en` llega
con la 189.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN` y van en una transacción que se revierte
(el REFRESH de la vista materializada también). Solo contra una BD desechable: el REFRESH toma un
lock exclusivo sobre `geo.eje_cartografia` hasta el ROLLBACK.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
from test_catalogo_agregacion import _db

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")

INTERP = "00000000-0000-4187-a000-000000000001"
SOURCE = "00000000-0000-4187-a000-000000000002"
ASSERTION = "00000000-0000-4187-a000-000000000003"
TERRITORIO = "00000000-0000-4187-a000-000000000004"


def _migracion(sufijo: str) -> str:
    rutas = list((_db() / "migrations").glob(f"187_*.{sufijo}.sql"))
    assert len(rutas) == 1, rutas
    return rutas[0].read_text(encoding="utf-8")


# ── Sin BD ────────────────────────────────────────────────────────────────────


def test_el_eje_nace_vacio_y_el_down_lo_quita() -> None:
    up, down = _migracion("up"), _migracion("down")
    assert "WITH NO DATA" in up
    for objeto in ("geo.eje_cartografia", "geo.rejilla_anios", "geo.v_cartografia",
                   "tg_interpretacion_cartografia"):
        assert objeto in down, objeto


# ── Con BD ────────────────────────────────────────────────────────────────────


@pytest.fixture
def conn() -> Iterator[Any]:
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            yield c
        finally:
            c.rollback()


def _cartografia_nueva(cur: Any) -> None:
    """Una interpretación `prueba_x` con su fuente y dos lindes de un mismo territorio."""
    cur.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'source'), "
                "(%s, 'territory')", (SOURCE, TERRITORIO))
    cur.execute("INSERT INTO hist.interpretation (id, key, label, is_default) "
                "VALUES (%s, 'prueba_x', 'Prueba X', false)", (INTERP,))
    cur.execute("""INSERT INTO hist.interpretacion_fuente
                     (interpretation_id, raw_source_id, licencia_spdx, licencia_url, origen_url,
                      modo_temporal, atribucion)
                   VALUES (%s, 'datamaps_editorial', 'CC0-1.0', 'https://example.org/l',
                           'https://example.org/o', 'intervalo', 'Prueba X')""", (INTERP,))
    cur.execute("""INSERT INTO hist.source (entity_id, source_kind, title, license, raw_source_id)
                   VALUES (%s, 'bibliography', 'Prueba X', 'CC0-1.0', 'datamaps_editorial')""",
                (SOURCE,))
    cur.execute("INSERT INTO hist.assertion (id, source_id, locator) VALUES (%s, %s, 'prueba')",
                (ASSERTION, SOURCE))
    cur.execute("INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id) "
                "VALUES (%s, %s)", (INTERP, ASSERTION))
    cur.execute("INSERT INTO hist.territory (entity_id, territory_kind, note) "
                "VALUES (%s, 'country', 'prueba')", (TERRITORIO,))
    cur.execute("""INSERT INTO hist.territory_shape
                     (territory_id, geom_core, start_earliest, start_latest, end_earliest,
                      end_latest, precision, src_ref, assertion_id)
                   VALUES (%s, ST_Multi(ST_MakeEnvelope(-20, -40, -18, -38, 4326)),
                           '1800-01-01', '1800-01-01', '1850-01-01', '1850-01-01', 'year',
                           'prueba:1', %s),
                          (%s, ST_Multi(ST_MakeEnvelope(-20, -40, -19, -38, 4326)),
                           '1850-01-01', '1850-01-01', '1900-01-01', '1900-01-01', 'year',
                           'prueba:2', %s)""", (TERRITORIO, ASSERTION, TERRITORIO, ASSERTION))


@con_bd
def test_una_interpretacion_nueva_es_una_cartografia_con_fecha(conn: Any) -> None:
    with conn.cursor() as cur:
        _cartografia_nueva(cur)
        cur.execute("""SELECT con_fecha, raw_source_id, interpretacion, modo_temporal,
                              anio_defecto, dato, dominio, con_lindes, licencia_spdx
                         FROM geo.v_cartografia WHERE id = 'prueba_x'""")
        assert cur.fetchone() == (True, "datamaps_editorial", "prueba_x", "intervalo", 1900,
                                  "ninguno", "historico", True, None)


@con_bd
def test_la_cartografia_nueva_tiene_su_eje_tras_refrescar(conn: Any) -> None:
    with conn.cursor() as cur:
        _cartografia_nueva(cur)
        # El eje lee hist.cobertura_anual; en una BD recién creada aún no tiene datos.
        cur.execute("SELECT relispopulated FROM pg_class"
                    " WHERE oid = 'hist.cobertura_anual'::regclass")
        if not cur.fetchone()[0]:
            cur.execute("REFRESH MATERIALIZED VIEW hist.cobertura_anual")
        cur.execute("REFRESH MATERIALIZED VIEW geo.eje_cartografia")
        cur.execute("""SELECT min(anio), max(anio), max(n_unidades),
                              count(*) FILTER (WHERE pct IS NOT NULL)
                         FROM geo.eje_cartografia WHERE cartografia_id = 'prueba_x'""")
        # Una unidad (un territorio) de 1800 a 1899, año a año en la rejilla.
        assert cur.fetchone() == (1800, 1899, 1, 0)


@con_bd
def test_la_rejilla_es_la_de_la_cobertura(conn: Any) -> None:
    with conn.cursor() as cur:
        cur.execute("""SELECT count(*), min(anio), count(*) FILTER (WHERE anio = 0)
                         FROM geo.rejilla_anios()""")
        n, minimo, ceros = cur.fetchone()
        assert minimo == -3000 and ceros == 0 and n > 700


# ── 189: geo.fronteras_en ─────────────────────────────────────────────────────


def _hay_189(cur: Any) -> bool:
    # Cinco argumentos en la 189; seis (p_soberania) desde la 190.
    cur.execute("SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
                " WHERE n.nspname = 'geo' AND p.proname = 'fronteras_en'")
    return cur.fetchone()[0] > 0


@con_bd
def test_la_cartografia_nueva_dibuja_sus_lindes_en_geo_fronteras_en(conn: Any) -> None:
    with conn.cursor() as cur:
        if not _hay_189(cur):
            pytest.skip("sin la migración 189")
        _cartografia_nueva(cur)
        sql = """SELECT fuente, src_ref, vigencia_desde::text, n_puntos, fecha_efectiva::text,
                        instantanea
                   FROM geo.fronteras_en('prueba_x', %s::date, 0.05, %s)"""
        cur.execute(sql, ("1825-07-01", None))
        assert cur.fetchall() == [("prueba_x", "prueba:1", "1800-01-01", 5, "1825-07-01", None)]
        cur.execute(sql, ("1875-07-01", None))
        assert [r[1] for r in cur.fetchall()] == ["prueba:2"]
        # Con caja: solo lo que la toca.
        cur.execute(sql, ("1825-07-01", [0.0, 0.0, 10.0, 10.0]))
        assert cur.fetchall() == []
        cur.execute(sql, ("1825-07-01", [-25.0, -45.0, -15.0, -35.0]))
        assert len(cur.fetchall()) == 1


@con_bd
def test_geo_fronteras_en_rechaza_una_cartografia_sin_fecha(conn: Any) -> None:
    import psycopg

    with conn.cursor() as cur:
        if not _hay_189(cur):
            pytest.skip("sin la migración 189")
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            cur.execute("SELECT * FROM geo.fronteras_en('natural_earth', '1900-07-01')")


@con_bd
def test_geo_fronteras_en_solo_calcula_la_soberania_si_se_pide(conn: Any) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regprocedure("
                    "'geo.fronteras_en(text,date,float8,float8[],text,boolean)')")
        if cur.fetchone()[0] is None:
            pytest.skip("sin la migración 190")
        _cartografia_nueva(cur)
        cols = "clave, nombre, n_puntos, fecha_efectiva"
        cur.execute(f"SELECT {cols}, soberano, pais_actual"
                    " FROM geo.fronteras_en('prueba_x', '1825-07-01', 0.05, NULL, 'es')")
        sin = cur.fetchall()
        assert len(sin) == 1 and sin[0][4:] == (None, None)
        cur.execute(f"SELECT {cols}"
                    " FROM geo.fronteras_en('prueba_x', '1825-07-01', 0.05, NULL, 'es', true)")
        assert cur.fetchall() == [r[:4] for r in sin]
