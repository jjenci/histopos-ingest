"""Migración 188 (fase 6, I3): «quién gobierna» como medida, contenedores y clases de asentamiento.

Sin BD: lo que crea el up lo quita el down. Con BD (`DATAMAPS_TEST_DSN`, desechable; todo en una
transacción que se revierte): los CHECK de `categoria`/`heredar`, el indicador, las clases y las
tres funciones sobre un caso mínimo (un país con su presidente, una región dentro y un punto).

La equivalencia con `hist.gobiernos_en` sobre los datos de verdad (países en 1990, comunidades y
provincias en 2020, estados de EE. UU.) se comprueba en el ensayo de la migración, no aquí.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from typing import Any

import pytest
from test_catalogo_agregacion import _db

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")

FUNCIONES = ("hist.afiliacion_en", "hist.gobierno_celdas", "hist.gobierno_cambios",
             "geo.contenedores_de")


def _migracion(sufijo: str) -> str:
    rutas = list((_db() / "migrations").glob(f"188_*.{sufijo}.sql"))
    assert len(rutas) == 1, rutas
    return rutas[0].read_text(encoding="utf-8")


# ── Sin BD ────────────────────────────────────────────────────────────────────


def test_el_down_quita_lo_que_crea_el_up() -> None:
    up, down = _migracion("up"), _migracion("down")
    for objeto in (*FUNCIONES, "geo.clase_asentamiento", "ix_tenure_polity_role_possible",
                   "indicador_categoria_check",
                   "dimension_valor_categoria_check"):
        assert objeto in up, objeto
        assert objeto in down, objeto
    # hist.partido_de vuelve a su cuerpo: el down no la deja leyendo hist.afiliacion_en.
    cuerpo = re.search(r"FUNCTION hist\.partido_de.*?\$function\$;", down, re.S)
    assert cuerpo and "afiliacion_en" not in cuerpo.group(0)


def test_las_clases_son_las_del_check_de_asentamiento() -> None:
    up = _migracion("up")
    sembradas = re.findall(r"\('([a-z_]+)',\s+'[^']+',\s+\d+, (?:true|false)\)", up)
    # El CHECK de geo.asentamiento (la 110 y siguientes): las ocho clases.
    assert sorted(sembradas) == sorted(["capital_estado", "ciudad", "capital_municipio",
                                        "ciudad_historica", "nucleo", "diseminado",
                                        "yacimiento", "agrupacion"])


# ── Con BD ────────────────────────────────────────────────────────────────────


@pytest.fixture
def conn() -> Iterator[Any]:
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            yield c
        finally:
            c.rollback()


@con_bd
def test_el_indicador_gobierno_es_una_categoria_que_se_hereda(conn: Any) -> None:
    with conn.cursor() as cur:
        cur.execute("""SELECT magnitud, agregacion, dominio FROM indicadores.indicador
                        WHERE codigo = 'gobierno'""")
        assert cur.fetchone() == ("categoria", "heredar", "historico")


@con_bd
@pytest.mark.parametrize("magnitud,agregacion", [("categoria", "suma"),
                                                 ("extensiva", "heredar"),
                                                 ("categoria", "media_ponderada")])
def test_una_categoria_ni_se_suma_ni_se_promedia(conn: Any, magnitud: str, agregacion: str) -> None:
    import psycopg

    with conn.cursor() as cur, pytest.raises(psycopg.errors.CheckViolation):
        cur.execute("""INSERT INTO indicadores.indicador (codigo, nombre, magnitud, agregacion,
                              peso_indicador)
                       VALUES ('prueba_188', 'Prueba', %s, %s,
                               CASE WHEN %s = 'media_ponderada' THEN 'poblacion' END)""",
                    (magnitud, agregacion, agregacion))


@con_bd
def test_toda_clase_de_asentamiento_tiene_su_fila(conn: Any) -> None:
    with conn.cursor() as cur:
        cur.execute("""SELECT pg_get_constraintdef(oid) FROM pg_constraint
                        WHERE conname = 'asentamiento_clase_check'""")
        del_check = set(re.findall(r"'([a-z_]+)'::text", cur.fetchone()[0]))
        cur.execute("SELECT clave, en_mapa FROM geo.clase_asentamiento")
        filas = dict(cur.fetchall())
    assert set(filas) == del_check
    assert [c for c, en_mapa in filas.items() if not en_mapa] == ["agrupacion"]


def _caso_minimo(cur: Any) -> dict[str, int]:
    """Un país con su presidente (mandato de 2000 a 2010), una región dentro y un punto en ella."""
    cur.execute("SELECT id FROM hist.interpretation WHERE is_default")
    interp = cur.fetchone()[0]
    cur.execute("""
        WITH ent AS (
            INSERT INTO public.entities (id, entity_type)
            VALUES (gen_random_uuid(), 'polity'), (gen_random_uuid(), 'person')
            RETURNING id, entity_type)
        SELECT (SELECT id FROM ent WHERE entity_type = 'polity'),
               (SELECT id FROM ent WHERE entity_type = 'person')""")
    polity, persona = cur.fetchone()
    cur.execute("INSERT INTO hist.assertion DEFAULT VALUES RETURNING id")  # sin fuente: editorial
    afirmacion = cur.fetchone()[0]
    cur.execute("""INSERT INTO hist.person (entity_id, note, assertion_id)
                   VALUES (%s, 'Presidenta P', %s)""", (persona, afirmacion))
    cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                   VALUES (%s, %s)""", (interp, afirmacion))
    # possible y certain salen de las cuatro fechas (columnas generadas).
    cur.execute("""INSERT INTO hist.tenure (id, person_id, polity_id, role, start_earliest,
                                            start_latest, end_earliest, end_latest, assertion_id)
                   VALUES (gen_random_uuid(), %s, %s, 'head_of_government', '2000-01-01',
                           '2000-01-01', '2010-01-01', '2010-01-01', %s)""",
                (persona, polity, afirmacion))
    cur.execute("""INSERT INTO public.entities (id, entity_type)
                   VALUES (gen_random_uuid(), 'territory') RETURNING id""")
    territorio = cur.fetchone()[0]
    cur.execute("""INSERT INTO geo.entidad (entity_id, tipo, nombre, clase)
                   VALUES (%s, 'territorio', 'País P', 'pais') RETURNING id""", (polity,))
    pais = cur.fetchone()[0]
    cur.execute("""INSERT INTO geo.entidad (entity_id, tipo, nombre, clase)
                   VALUES (%s, 'territorio', 'Región R', 'pais') RETURNING id""", (territorio,))
    region = cur.fetchone()[0]
    cur.execute("""INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, fuente_id)
                   VALUES (%s, %s, 'prueba')""", (pais, region))
    return {"pais": pais, "region": region}


@con_bd
def test_la_region_hereda_el_gobierno_del_pais(conn: Any) -> None:
    with conn.cursor() as cur:
        ids = _caso_minimo(cur)
        cur.execute("""SELECT entidad_id, entidad_origen_id, heredado, persona, valor
                         FROM hist.gobierno_celdas(%s, '2005-06-01', true) ORDER BY 1""",
                    ([ids["pais"], ids["region"]],))
        assert cur.fetchall() == [(ids["pais"], ids["pais"], False, "Presidenta P", None),
                                  (ids["region"], ids["pais"], True, "Presidenta P", None)]
        cur.execute("SELECT count(*) FROM hist.gobierno_celdas(%s, '2005-06-01', false)",
                    ([ids["region"]],))
        assert cur.fetchone()[0] == 0
        # Un tramo, de 2000 a 2010, para cada una.
        cur.execute("""SELECT entidad_id, desde::text, hasta::text, heredado
                         FROM hist.gobierno_cambios(%s, '1990-01-01', '2020-01-01', true)
                        ORDER BY 1""", ([ids["pais"], ids["region"]],))
        assert cur.fetchall() == [(ids["pais"], "2000-01-01", "2010-01-01", False),
                                  (ids["region"], "2000-01-01", "2010-01-01", True)]
