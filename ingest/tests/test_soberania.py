"""Soberanía de hoy y país actual (189): `catalogs/soberania.csv`, `soberania-load`,
`geo.soberano_en`, `geo.v_pais_actual` y `geo.nombre_en`.

Lo que va con BD necesita `DATAMAPS_TEST_DSN` (una BD desechable con la 189) y deshace todo.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_catalogo_agregacion import _db

from datamaps_ingest import soberania

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


def _migracion(sufijo: str, numero: str = "189") -> str:
    rutas = list((_db() / "migrations").glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, rutas
    return rutas[0].read_text(encoding="utf-8")


# ── Sin BD ────────────────────────────────────────────────────────────────────


def test_el_csv_es_el_de_las_tres_tablas_de_la_app() -> None:
    filas = soberania.load_soberania()
    por = {}
    for f in filas:
        por[(f.tipo, f.esquema)] = por.get((f.tipo, f.esquema), 0) + 1
    # SOBERANO_DE 52, CODIGOS_ANTIGUOS 16, QID_A_PAIS 186.
    assert por == {("soberania", "iso_3166_1_alpha3"): 52,
                   ("pais_actual", "iso_3166_1_alpha3"): 16,
                   ("pais_actual", "wikidata"): 186}


@pytest.mark.parametrize("linea", [
    "otro,iso_3166_1_alpha3,GRL,DNK,x",
    "soberania,wikidata,Q1,DNK,x",
    "pais_actual,iso_3166_1_alpha3,grl,DNK,x",
    "pais_actual,wikidata,Q1,DK,x",
])
def test_una_fila_mal_formada_es_un_error(tmp_path: Path, linea: str) -> None:
    p = tmp_path / "s.csv"
    p.write_text("tipo,esquema,codigo,alpha3,nota\n" + linea + "\n", encoding="utf-8")
    with pytest.raises(soberania.CatalogoSoberaniaError):
        soberania.load_soberania(p)


def test_una_fila_repetida_es_un_error(tmp_path: Path) -> None:
    p = tmp_path / "s.csv"
    p.write_text("tipo,esquema,codigo,alpha3,nota\n" + "soberania,iso_3166_1_alpha3,GRL,DNK,\n" * 2,
                 encoding="utf-8")
    with pytest.raises(soberania.CatalogoSoberaniaError):
        soberania.load_soberania(p)


def test_el_down_quita_lo_que_crea_y_devuelve_la_sincronizacion_de_la_160() -> None:
    up, down = _migracion("up"), _migracion("down")
    for objeto in ("geo.fronteras_en", "geo.mapa_de_entidad", "geo.soberano_en",
                   "geo.v_pais_actual",
                   "geo.nombre_en", "geo.orden_idioma", "geo.escalera_hist"):
        assert objeto in up and objeto in down, objeto
    assert "nombres_nuevos" in up and "nombres_nuevos" not in down
    assert "DELETE FROM geo.entidad_nombre" in up and "DELETE FROM geo.entidad_nombre" not in down
    assert "DROP TABLE" not in up.replace("DROP TABLE IF EXISTS tmp_", "")


def test_la_190_solo_reescribe_y_su_down_devuelve_la_189() -> None:
    up, down = _migracion("up", "190"), _migracion("down", "190")
    # La vista: la regla de la 108 sin el OR (mismas filas), y el down la devuelve tal cual.
    assert "WHERE NOT b.editorial" in up and "WHERE b.editorial\n        OR NOT EXISTS" in down
    assert "p_soberania boolean DEFAULT false" in up and "p_soberania" not in down
    assert "DROP FUNCTION geo.soberanos_de(bigint[], date)" in down
    for sql in (up, down):
        assert "DELETE" not in sql and "TRUNCATE" not in sql and "DROP TABLE" not in sql


# ── Con BD ────────────────────────────────────────────────────────────────────


@pytest.fixture
def conn() -> Iterator[Any]:
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            with c.cursor() as cur:
                cur.execute("SELECT to_regclass('geo.v_pais_actual')")
                if cur.fetchone()[0] is None:
                    pytest.skip("sin la migración 189")
            yield c
        finally:
            c.rollback()


def _entidad(cur: Any, nombre: str, origen: str, codigos: dict[str, str]) -> int:
    cur.execute("INSERT INTO public.entities (id, entity_type)"
                " VALUES (gen_random_uuid(), 'territorio') RETURNING id")
    uid = cur.fetchone()[0]
    cur.execute("""INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
                   VALUES (%s, 'territorio', %s, %s, %s) RETURNING id""",
                (uid, nombre, origen, f"prueba189:{nombre}"))
    eid = cur.fetchone()[0]
    for esquema, codigo in codigos.items():
        cur.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo)"
                    " VALUES (%s, %s, %s)", (eid, esquema, codigo))
    return eid


def _mundo(cur: Any) -> dict[str, int]:
    cur.execute("""DELETE FROM geo.entidad_codigo WHERE esquema = 'iso_3166_1_alpha3'
                      AND codigo IN ('ZZA', 'ZZB', 'ZZC', 'ZZO')""")
    return {
        "dinamarca": _entidad(cur, "Pz Dinamarca", "world.country", {"iso_3166_1_alpha3": "ZZA"}),
        "isla": _entidad(cur, "Pz Isla", "world.country", {"iso_3166_1_alpha3": "ZZB"}),
        "rusia": _entidad(cur, "Pz Rusia", "world.country", {"iso_3166_1_alpha3": "ZZC"}),
        "union": _entidad(cur, "Pz Unión", "hist.polity", {"iso_3166_1_alpha3": "ZZO"}),
        "imperio": _entidad(cur, "Pz Imperio", "hist.polity", {"wikidata": "Q999999991"}),
    }


_FILAS = [
    soberania.Fila("soberania", "iso_3166_1_alpha3", "ZZB", "ZZA", ""),
    soberania.Fila("pais_actual", "iso_3166_1_alpha3", "ZZO", "ZZC", ""),
    soberania.Fila("pais_actual", "wikidata", "Q999999991", "ZZC", ""),
    soberania.Fila("pais_actual", "wikidata", "Q999999992", "ZZC", ""),
    soberania.Fila("soberania", "iso_3166_1_alpha3", "ZZB", "ZZX", ""),
]


@con_bd
def test_soberania_load_carga_aristas_y_cuenta_lo_que_no_resuelve(conn: Any) -> None:
    with conn.cursor() as cur:
        e = _mundo(cur)
    c = soberania.cargar(conn, _FILAS)
    assert c["nuevas"] == 3
    assert sorted(c["sin_resolver"]) == [
        ("pais_actual", "wikidata", "Q999999992", "ZZC", "ninguna entidad con ese código"),
        ("soberania", "iso_3166_1_alpha3", "ZZB", "ZZX", "sin país de hoy con ese alfa-3"),
    ]
    # Idempotente.
    c = soberania.cargar(conn, _FILAS)
    assert (c["nuevas"], c["borradas"]) == (0, 0)
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM geo.soberano_en(%s, current_date)", (e["isla"],))
        assert cur.fetchall() == [(e["dinamarca"], f"id:{e['dinamarca']}", "ZZA", "dependencia")]
        # Antes de hoy, la tabla editorial no cuenta (no dice desde cuándo).
        cur.execute("SELECT count(*) FROM geo.soberano_en(%s, '1900-07-01')", (e["isla"],))
        assert cur.fetchone()[0] == 0
        cur.execute("""SELECT entidad_id, pais_id, alpha3, metodo FROM geo.v_pais_actual
                        WHERE entidad_id = ANY (%s) ORDER BY entidad_id""",
                    ([e["rusia"], e["union"], e["imperio"]],))
        assert cur.fetchall() == sorted([
            (e["rusia"], e["rusia"], "ZZC", "iso"),
            (e["union"], e["rusia"], "ZZC", "codigo_antiguo"),
            (e["imperio"], e["rusia"], "ZZC", "qid"),
        ])
    # Una fila que desaparece del CSV se quita.
    c = soberania.cargar(conn, _FILAS[1:])
    assert c["borradas"] == 1


@con_bd
def test_nombre_en_sin_fecha_y_con_fecha(conn: Any) -> None:
    with conn.cursor() as cur:
        e = _entidad(cur, "Pz Ciudad", "hist.polity", {})
        cur.executemany(
            """INSERT INTO geo.entidad_nombre
                 (entidad_id, nombre, lang, primario, vigencia, fuente_id)
               VALUES (%s, %s, %s, %s, %s::daterange, %s)""",
            [(e, "Ciudad", "es", True, "(,)", "wikidata"),
             (e, "City", "en", True, "(,)", "wikidata"),
             (e, "Urbs", None, False, "[0100-01-01,1200-01-01)", "pleiades_places"),
             (e, "Ciudad Vieja", "es", False, "[1000-01-01,1200-01-01)", "ohm_openhistoricalmap")])
        def nombre(fecha: str | None, lang: str) -> str:
            cur.execute("SELECT geo.nombre_en(%s, %s::date, %s)", (e, fecha, lang))
            return cur.fetchone()[0]
        assert nombre(None, "es") == "Ciudad"
        assert nombre(None, "en") == "City"
        assert nombre(None, "fr") == "Ciudad"
        assert nombre("2000-01-01", "en") == "City"
        # Con época antes que de siempre; entre dos con época, el idioma.
        assert nombre("1100-01-01", "es") == "Ciudad Vieja"
        assert nombre("0500-01-01", "es") == "Urbs"
        cur.execute("SELECT geo.nombre_en(%s, '1100-01-01', 'es')",
                    (_entidad(cur, "Pz Sin nombres", "hist.polity", {}),))
        assert cur.fetchone()[0] == "Pz Sin nombres"


@con_bd
def test_soberanos_de_es_soberano_en_por_lote(conn: Any) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regprocedure('geo.soberanos_de(bigint[],date)')")
        if cur.fetchone()[0] is None:
            pytest.skip("sin la migración 190")
        e = _mundo(cur)
    soberania.cargar(conn, _FILAS)
    with conn.cursor() as cur:
        # Las de prueba y una muestra de las que tengan código de polity (con datos reales,
        # la cadena de hist.principal_en), en tres fechas: lo mismo que una a una.
        cur.execute("""SELECT array_agg(DISTINCT k.entidad_id) FROM (
                         SELECT entidad_id FROM geo.entidad_codigo
                          WHERE esquema = 'hist_polity' ORDER BY entidad_id LIMIT 300) k""")
        ids = list(e.values()) + (cur.fetchone()[0] or [])
        for fecha in ("current_date", "'1900-07-01'::date", "'1950-07-01'::date"):
            cur.execute(f"""SELECT u.id, s.* FROM unnest(%s::bigint[]) u(id),
                                   geo.soberano_en(u.id, {fecha}) s ORDER BY 1""", (ids,))
            uno = cur.fetchall()
            cur.execute(f"SELECT * FROM geo.soberanos_de(%s, {fecha}) ORDER BY 1", (ids,))
            assert cur.fetchall() == uno, fecha
        cur.execute("SELECT * FROM geo.soberanos_de(%s, current_date)", ([e["isla"], e["isla"]],))
        assert cur.fetchall() == [(e["isla"], e["dinamarca"], f"id:{e['dinamarca']}", "ZZA",
                                   "dependencia")]
        cur.execute("SELECT count(*) FROM geo.soberanos_de(%s, current_date)",
                    ([e["rusia"], None],))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT count(*) FROM geo.soberanos_de(NULL, current_date)")
        assert cur.fetchone()[0] == 0
