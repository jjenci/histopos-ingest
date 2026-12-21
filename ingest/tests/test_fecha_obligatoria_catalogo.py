"""Migración 177 (fase 4, I3): fecha obligatoria y catálogo de cobertura con periodos tipados.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`.

* `observacion.fecha`: el CHECK de la 176 se valida primero (antes de nada caro), el SET NOT NULL
  va con el CHECK aún presente (no recorre la tabla) y el CHECK se quita después;
* la vista vieja no se borra (enmienda E.1): se renombra a `catalogo_cobertura_anterior_177` y la
  nueva, creada antes con un nombre provisional, toma el nombre y los índices de siempre, al
  final y sin hacer cola (LOCK … NOWAIT y lock_timeout corto, con reintentos);
* `refrescar_catalogo()` no cambia (refresca la vista por su nombre);
* el down borra solo la nueva y devuelve el nombre a la vieja, con el CHECK y el comentario de la
  176 letra a letra.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. En el CI corren en el job `bd-desde-cero`,
sobre la BD que acaba de levantar `db/bootstrap.sh --ci` (paso «pruebas con BD de la 175, la 176
y la 177»): cada una en una transacción que se revierte; siembran series y observaciones (con
`session_replication_role = replica`), refrescan las vistas y, si la BD no está en la 177, la
aplican dentro. Solo en una BD desechable (se saltan con más de 100.000 observaciones: toman
ACCESS EXCLUSIVE sobre observacion y las vistas del catálogo).

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_fecha_obligatoria_catalogo.py
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

import pytest


def _raiz() -> Path:
    candidatos = [Path("/db"), Path(__file__).resolve().parents[2] / "db"]
    raiz = next((d for d in candidatos if (d / "migrations").is_dir()), None)
    assert raiz is not None, f"no encuentro las migraciones en {candidatos}"
    return raiz


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list((_raiz() / "migrations").glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", sql)).strip()


UP = _migracion("177", "up")
DOWN = _migracion("177", "down")
VIEJA = "catalogo_cobertura_anterior_177"
#: Las columnas de la 106, en su orden y con sus tipos, y las tres de la 177 detrás.
COLUMNAS_106 = [("indicador", "text"), ("metadata", "jsonb"), ("dimensiones", "jsonb"),
                ("nivel", "text"), ("source_id", "text"), ("anyos", "smallint[]"),
                ("periodos", "text[]"), ("anyo_desde", "smallint"), ("anyo_hasta", "smallint")]
COLUMNAS_177 = COLUMNAS_106 + [("frecuencia", "text"), ("fechas", "date[]"), ("n_obs", "bigint")]
COMUNES = ", ".join(c for c, _ in COLUMNAS_106)


def _pos(plano: str, trozo: str) -> int:
    assert plano.count(trozo) == 1, f"esperaba una vez: {trozo}"
    return plano.index(trozo)


def _comentario_fecha(sql: str) -> str:
    m = re.search(r"COMMENT ON COLUMN indicadores\.observacion\.fecha IS ((?:'[^']*' ?)+);",
                  _plano(sql))
    assert m, "sin el comentario de observacion.fecha"
    return m.group(1)


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_valida_primero_crea_despues_y_cambia_al_final() -> None:
    p = _plano(UP)
    validar = _pos(p, "ALTER TABLE indicadores.observacion VALIDATE CONSTRAINT "
                      "observacion_fecha_no_nula;")
    crear = _pos(p, "CREATE MATERIALIZED VIEW indicadores.catalogo_cobertura_177 AS")
    pk = _pos(p, "CREATE UNIQUE INDEX catalogo_cobertura_177_pk ON "
                 "indicadores.catalogo_cobertura_177 (indicador, metadata, dimensiones, nivel, "
                 "source_id);")
    lock = _pos(p, "LOCK TABLE indicadores.observacion IN ACCESS EXCLUSIVE MODE NOWAIT;")
    renombres = [_pos(p, s) for s in (
        f"ALTER MATERIALIZED VIEW indicadores.catalogo_cobertura RENAME TO {VIEJA};",
        f"ALTER INDEX indicadores.catalogo_cobertura_pk RENAME TO {VIEJA}_pk;",
        f"ALTER INDEX indicadores.catalogo_cobertura_ind_nivel RENAME TO {VIEJA}_ind_nivel;",
        "ALTER MATERIALIZED VIEW indicadores.catalogo_cobertura_177 RENAME TO catalogo_cobertura;",
        "ALTER INDEX indicadores.catalogo_cobertura_177_pk RENAME TO catalogo_cobertura_pk;",
        "ALTER INDEX indicadores.catalogo_cobertura_177_ind_nivel RENAME TO "
        "catalogo_cobertura_ind_nivel;")]
    not_null = _pos(p, "ALTER TABLE indicadores.observacion ALTER COLUMN fecha SET NOT NULL;")
    fuera = _pos(p, "ALTER TABLE indicadores.observacion DROP CONSTRAINT "
                    "observacion_fecha_no_nula;")
    # Lo caro antes de los locks que frenan; la vieja deja su nombre antes de que lo tome la
    # nueva; el NOT NULL con el CHECK aún ahí y, en otra sentencia, fuera el CHECK. Dentro del
    # intento, la vista vieja primero y observacion (NOWAIT) solo con ella.
    assert validar < crear < pk < renombres[0] < lock < renombres[1]
    assert renombres == sorted(renombres)
    assert lock < not_null < fuera
    # Antes de intentar, pg_locks; el tope es de tiempo; el intento, en su subtransacción.
    paso5 = p[pk:fuera]
    for trozo in ("PERFORM set_config('lock_timeout', cola, true);", "FROM pg_locks l",
                  "PERFORM pg_stat_clear_snapshot();", "IF ocupado IS NULL THEN",
                  "IF clock_timestamp() - t0 >= tope THEN",
                  "EXCEPTION WHEN lock_not_available THEN", "PERFORM pg_sleep(0.01);",
                  "coalesce(nullif(current_setting('datamaps.m177_espera', true), ''), '120 s')"):
        assert trozo in paso5, trozo
    assert "intento >=" not in p and "pg_sleep" not in p[renombres[0]:not_null]


def test_la_vista_vieja_no_se_borra_y_la_funcion_de_refresco_no_cambia() -> None:
    p = _plano(UP)
    assert "DROP MATERIALIZED VIEW" not in p and "DROP VIEW" not in p
    assert "refrescar_catalogo" not in re.sub(r"'[^']*'", "''", p)
    # refrescar_catalogo() (la de la 173) nombra la vista: tras el cambio de nombre es la nueva.
    f173 = _plano(_migracion("173", "up"))
    assert ("EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_cobertura', modo);"
            in f173)
    assert "ANALYZE indicadores.catalogo_cobertura;" in f173
    assert "GRANT SELECT ON indicadores.catalogo_cobertura_177 TO app_web;" in p


def test_las_columnas_de_la_106_y_las_nuevas_detras() -> None:
    p = _plano(UP)
    assert ("SELECT c.indicador, c.metadata, c.dimensiones, c.nivel, c.source_id, c.anyos, "
            "c.periodos, c.anyo_desde, c.anyo_hasta, f.frecuencia, c.fechas, c.n_obs FROM celda c"
            ) in p
    # Las agregaciones de la 106, letra a letra, y las fechas en el mismo orden que periodos.
    for trozo in ("array_agg(DISTINCT anyo ORDER BY anyo) AS anyos",
                  "array_agg(periodo ORDER BY anyo, periodo) AS periodos",
                  "min(anyo) AS anyo_desde", "max(anyo) AS anyo_hasta",
                  "array_agg(indicadores.fecha_de_periodo(periodo) ORDER BY anyo, periodo) AS "
                  "fechas", "sum(n)::bigint AS n_obs", "WHERE o.valor IS NOT NULL"):
        assert trozo in p, trozo
    v106 = _plano(_migracion("106", "up"))
    for trozo in ("array_agg(DISTINCT anyo ORDER BY anyo) AS anyos",
                  "array_agg(periodo ORDER BY anyo, periodo) AS periodos",
                  "WHERE o.valor IS NOT NULL"):
        assert trozo in v106, trozo


def test_el_down_borra_solo_la_nueva_y_devuelve_la_176() -> None:
    p = _plano(DOWN)
    assert p.count("DROP MATERIALIZED VIEW") == 1
    assert "DROP MATERIALIZED VIEW indicadores.catalogo_cobertura;" in p
    borrar = _pos(p, "DROP MATERIALIZED VIEW indicadores.catalogo_cobertura;")
    nombre = _pos(p, f"ALTER MATERIALIZED VIEW indicadores.{VIEJA} RENAME TO catalogo_cobertura;")
    assert borrar < nombre
    for trozo in (f"ALTER INDEX indicadores.{VIEJA}_pk RENAME TO catalogo_cobertura_pk;",
                  f"ALTER INDEX indicadores.{VIEJA}_ind_nivel RENAME TO "
                  "catalogo_cobertura_ind_nivel;",
                  "ALTER TABLE indicadores.observacion ALTER COLUMN fecha DROP NOT NULL;",
                  "ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_fecha_no_nula "
                  "CHECK (fecha IS NOT NULL) NOT VALID;",
                  "LOCK TABLE indicadores.observacion IN ACCESS EXCLUSIVE MODE NOWAIT;"):
        assert trozo in p, trozo
    assert "refrescar_catalogo" not in re.sub(r"'[^']*'", "''", p)
    # El comentario de la columna, el de la 176 letra a letra.
    assert _comentario_fecha(DOWN) == _comentario_fecha(_migracion("176", "up"))
    # Si el dueño ya borró la vieja, vuelve con la definición de la 106.
    v106 = _plano(_migracion("106", "up"))
    cuerpo = v106[v106.index("WITH obs AS"):v106.index("GROUP BY indicador, metadata, "
                                                       "dimensiones, nivel, source_id;")]
    assert cuerpo in p


def test_el_ci_corre_estas_pruebas_con_bd() -> None:
    ci = (_raiz().parent / ".github" / "workflows" / "ci.yml")
    if not ci.exists():
        pytest.skip("sin el checkout entero (solo ingest/ y db/)")
    assert "tests/test_fecha_obligatoria_catalogo.py" in ci.read_text(encoding="utf-8")


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")
UMBRAL_BD_DESECHABLE = 100_000
PREFIJO = "prueba_177"


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            yield c
        finally:
            c.rollback()


def _tiene_177(conn) -> bool:
    return conn.execute(
        "SELECT count(*) = 1 FROM pg_attribute WHERE attrelid ="
        " to_regclass('indicadores.catalogo_cobertura') AND attname = 'fechas'"
        " AND NOT attisdropped").fetchone()[0]


def _es_bd_con_datos(conn) -> bool:
    estimadas = conn.execute(
        "SELECT reltuples FROM pg_class WHERE oid = 'indicadores.observacion'::regclass"
    ).fetchone()[0]
    if estimadas is not None and estimadas > UMBRAL_BD_DESECHABLE:
        return True
    return conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT %s) x",
        (UMBRAL_BD_DESECHABLE + 1,)).fetchone()[0] > UMBRAL_BD_DESECHABLE


@pytest.fixture
def en_177(conn):
    """Una BD desechable con la 177 (la aplica dentro de la transacción si falta)."""
    if _es_bd_con_datos(conn):
        pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): estas pruebas "
                    "toman ACCESS EXCLUSIVE sobre observacion y el catálogo")
    if conn.execute("SELECT to_regprocedure('indicadores.fecha_de_periodo(text)') IS NULL"
                    ).fetchone()[0]:
        pytest.skip("la BD no tiene la 176")
    if not _tiene_177(conn):
        conn.execute(UP)
    return conn


def _columnas(conn, vista: str) -> list[tuple[str, str]] | None:
    filas = conn.execute(
        "SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a"
        " WHERE a.attrelid = to_regclass(%s) AND a.attnum > 0 AND NOT a.attisdropped"
        " ORDER BY a.attnum", (f"indicadores.{vista}",)).fetchall()
    return [tuple(f) for f in filas] or None


def _forma(conn) -> dict[str, Any]:
    uno = lambda sql, *a: conn.execute(sql, a).fetchone()[0]  # noqa: E731
    return {
        "nueva": _columnas(conn, "catalogo_cobertura"),
        "vieja": _columnas(conn, VIEJA),
        "provisional": uno("SELECT to_regclass('indicadores.catalogo_cobertura_177')::text"),
        "indices": conn.execute(
            "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname ="
            " 'indicadores' AND tablename LIKE 'catalogo_cobertura%' ORDER BY 1, 2").fetchall(),
        "acl": conn.execute(
            "SELECT relname, relacl::text FROM pg_class WHERE relnamespace ="
            " 'indicadores'::regnamespace AND relname LIKE 'catalogo_cobertura%%'"
            " AND relkind = 'm' ORDER BY 1").fetchall(),
        "comentario": uno("SELECT obj_description(to_regclass('indicadores.catalogo_cobertura'),"
                          " 'pg_class')"),
        "fecha_not_null": uno("SELECT attnotnull FROM pg_attribute WHERE attrelid ="
                              " 'indicadores.observacion'::regclass AND attname = 'fecha'"),
        "check": uno("SELECT (SELECT convalidated FROM pg_constraint WHERE conrelid ="
                     " 'indicadores.observacion'::regclass AND conname ="
                     " 'observacion_fecha_no_nula')"),
        "comentario_fecha": uno("SELECT col_description('indicadores.observacion'::regclass,"
                                " (SELECT attnum FROM pg_attribute WHERE attrelid ="
                                " 'indicadores.observacion'::regclass AND attname = 'fecha'))"),
        "triggers": uno("SELECT array_agg(tgname::text ORDER BY tgname) FROM pg_trigger WHERE"
                        " tgrelid = 'indicadores.observacion'::regclass AND tgname LIKE"
                        " 'trg_observacion_fecha%%'"),
        "refrescar": uno("SELECT pg_get_functiondef('indicadores.refrescar_catalogo(boolean)'"
                         "::regprocedure)"),
        "orden_fuentes": uno("SELECT pg_get_functiondef(to_regprocedure("
                             "'indicadores.orden_fuentes(text, text, jsonb, bigint[])'))"),
    }


@con_bd
def test_bd_forma(en_177) -> None:
    f = _forma(en_177)
    assert f["nueva"] == COLUMNAS_177
    assert f["vieja"] == COLUMNAS_106
    assert f["provisional"] is None
    assert [(t, i) for t, i, _ in f["indices"]] == [
        ("catalogo_cobertura", "catalogo_cobertura_ind_nivel"),
        ("catalogo_cobertura", "catalogo_cobertura_pk"),
        (VIEJA, f"{VIEJA}_ind_nivel"), (VIEJA, f"{VIEJA}_pk")]
    defs = {i: d for _, i, d in f["indices"]}
    assert defs["catalogo_cobertura_pk"] == (
        "CREATE UNIQUE INDEX catalogo_cobertura_pk ON indicadores.catalogo_cobertura USING btree"
        " (indicador, metadata, dimensiones, nivel, source_id)")
    assert defs["catalogo_cobertura_ind_nivel"] == (
        "CREATE INDEX catalogo_cobertura_ind_nivel ON indicadores.catalogo_cobertura USING btree"
        " (indicador, nivel)")
    assert all("app_web=r/" in acl for _, acl in f["acl"]), f["acl"]
    assert "177" in f["comentario"]
    assert (f["fecha_not_null"], f["check"]) == (True, None)
    assert f["triggers"] == ["trg_observacion_fecha", "trg_observacion_fecha_upd"]


@con_bd
def test_bd_up_y_down(en_177) -> None:
    conn = en_177
    con = _forma(conn)
    conn.execute(DOWN)
    sin = _forma(conn)
    assert sin["nueva"] == COLUMNAS_106 and sin["vieja"] is None
    assert [(t, i) for t, i, _ in sin["indices"]] == [
        ("catalogo_cobertura", "catalogo_cobertura_ind_nivel"),
        ("catalogo_cobertura", "catalogo_cobertura_pk")]
    assert [acl for _, acl in sin["acl"]] == [con["acl"][1][1]]  # el de la vieja, intacto
    assert "177" not in sin["comentario"]
    assert (sin["fecha_not_null"], sin["check"]) == (False, False)
    assert "NOT VALID" in sin["comentario_fecha"]
    assert sin["triggers"] == con["triggers"]
    assert (sin["refrescar"], sin["orden_fuentes"]) == (con["refrescar"], con["orden_fuentes"])
    conn.execute(UP)
    assert _forma(conn) == con
    # Sin la vieja (el dueño la borró): el down la vuelve a crear con la definición de la 106.
    definicion = conn.execute(f"SELECT pg_get_viewdef('indicadores.{VIEJA}'::regclass)"
                              ).fetchone()[0]
    conn.execute(f"DROP MATERIALIZED VIEW indicadores.{VIEJA}")
    conn.execute(DOWN)
    assert _forma(conn) == sin
    assert conn.execute("SELECT pg_get_viewdef('indicadores.catalogo_cobertura'::regclass)"
                        ).fetchone()[0] == definicion
    conn.execute(UP)
    assert _forma(conn) == con


@con_bd
def test_bd_set_not_null_no_recorre_la_tabla(en_177) -> None:
    """Con el CHECK validado y presente, Postgres prueba el NOT NULL sin leer la tabla (lo dice
    en DEBUG1)."""
    conn = en_177
    conn.execute(DOWN)
    avisos: list[str] = []
    conn.add_notice_handler(lambda d: avisos.append(d.message_primary or ""))
    conn.execute("SET LOCAL client_min_messages = debug1")
    conn.execute(UP)
    conn.execute("SET LOCAL client_min_messages = notice")
    assert ('existing constraints on column "observacion.fecha" are sufficient to prove that it '
            'does not contain nulls') in avisos, avisos[-20:]
    assert any(a.startswith("locks tomados al intento ") for a in avisos)


# Siembra: series y observaciones de prueba escritas sin triggers (las FK no se miran), en
# celdas propias; la vista vieja se refresca con ellas para comparar.


def _serie(conn, fuente: str, nivel: str, frecuencia: str, metadata: dict | None = None,
           dims: dict | None = None) -> int:
    return conn.execute(
        "INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
        " licencia, nivel, metadata, dimensiones, periodicidad, frecuencia)"
        " VALUES (%s, %s, %s, 'prueba 177', 'CC BY 4.0', %s, %s::jsonb, %s::jsonb, %s, %s)"
        " RETURNING id",
        (fuente, f"{PREFIJO}.{uuid.uuid4()}", PREFIJO, nivel, json.dumps(metadata or {}),
         json.dumps(dims or {}), frecuencia, frecuencia)).fetchone()[0]


def _obs(conn, serie: int, nivel: str, periodo: str, codigos: int = 1,
         valor: float | None = 1.0) -> None:
    anyo = int(re.match(r"-?\d+", periodo).group(0))
    for k in range(codigos):
        conn.execute(
            "INSERT INTO indicadores.observacion (serie_id, nivel, codigo_ine, periodo, anyo,"
            " fecha, snapshot_id, entidad_id, valor) VALUES (%s, %s, %s, %s, %s,"
            " indicadores.fecha_de_periodo(%s), gen_random_uuid(), %s, %s)",
            (serie, nivel, f"QZ{k}", periodo, anyo, periodo, -1 - k, valor))


#: (fuente, nivel, frecuencia, metadata, dimensiones, periodos, códigos por periodo)
SIEMBRA = [
    ("prueba_177_a", "pais", "anual", None, {"normalizacion": "total"},
     ["730", "1999", "2000", "-44", "2020"], 3),
    ("prueba_177_b", "pais", "anual", None, {"normalizacion": "total"}, ["2001", "2002"], 1),
    ("prueba_177_a", "municipio", "mensual", None, None,
     ["2020-M01", "2020-M12", "2019-M10", "2021-M02"], 2),
    ("prueba_177_a", "ccaa", "trimestral", None, None,
     ["2020-T1", "2020-T4", "2019-T3", "2020-T2"], 1),
    ("prueba_177_a", "nacional", "diaria", {"frecuencia": "diaria"}, None,
     ["2024-02-29", "2024-03-01", "2023-12-31"], 1),
    ("prueba_177_a", "nacional", "semanal", None, None, ["2024-12-30", "2025-01-06"], 1),
    ("prueba_177_a", "provincia", "semestral", None, None, ["2020-S2", "2020-S1", "2019-S2"], 2),
]


def _sembrar(conn) -> dict[str, int]:
    conn.execute("SET LOCAL session_replication_role = replica")
    series = {}
    for i, (fuente, nivel, frec, meta, dims, periodos, codigos) in enumerate(SIEMBRA):
        s = _serie(conn, fuente, nivel, frec, meta, dims)
        series[f"{i}"] = s
        for p in periodos:
            _obs(conn, s, nivel, p, codigos)
    # Una observación sin valor no cuenta (ni su periodo, si es el único).
    _obs(conn, series["1"], "pais", "1990", valor=None)
    conn.execute("SET LOCAL session_replication_role = origin")
    return series


def _refrescar(conn) -> None:
    conn.execute(f"REFRESH MATERIALIZED VIEW indicadores.{VIEJA}")
    conn.execute("REFRESH MATERIALIZED VIEW indicadores.catalogo_cobertura")


def _diferencias(conn) -> tuple[int, int]:
    nueva = f"SELECT {COMUNES} FROM indicadores.catalogo_cobertura"
    vieja = f"SELECT {COMUNES} FROM indicadores.{VIEJA}"
    return (conn.execute(f"SELECT count(*) FROM ({vieja} EXCEPT ALL {nueva}) x").fetchone()[0],
            conn.execute(f"SELECT count(*) FROM ({nueva} EXCEPT ALL {vieja}) x").fetchone()[0])


@con_bd
def test_bd_paridad_con_la_106_y_lo_nuevo(en_177) -> None:
    conn = en_177
    _sembrar(conn)
    _refrescar(conn)
    assert _diferencias(conn) == (0, 0)
    filas = conn.execute(
        "SELECT nivel, source_id, frecuencia, periodos, fechas::text[], n_obs, anyos, anyo_desde"
        "  FROM indicadores.catalogo_cobertura WHERE indicador = %s"
        " ORDER BY nivel, source_id, frecuencia",
        (PREFIJO,)).fetchall()
    assert [(n, s, f) for n, s, f, *_ in filas] == [
        ("ccaa", "prueba_177_a", "trimestral"), ("municipio", "prueba_177_a", "mensual"),
        ("nacional", "prueba_177_a", "diaria"), ("nacional", "prueba_177_a", "semanal"),
        ("pais", "prueba_177_a", "anual"), ("pais", "prueba_177_b", "anual"),
        ("provincia", "prueba_177_a", "semestral")]
    por = {(n, s, f): (p, fe, no, a, d) for n, s, f, p, fe, no, a, d in filas}
    # Por año y etiqueta (como la 106): el 44 a. C. primero, el 730 antes que el 1999.
    assert por[("pais", "prueba_177_a", "anual")] == (
        ["-44", "730", "1999", "2000", "2020"],
        ["0044-01-01 BC", "0730-01-01", "1999-01-01", "2000-01-01", "2020-01-01"],
        15, [-44, 730, 1999, 2000, 2020], -44)
    # Sin valor no cuenta: el 1990 no está.
    assert por[("pais", "prueba_177_b", "anual")][:3] == (
        ["2001", "2002"], ["2001-01-01", "2002-01-01"], 2)
    assert por[("ccaa", "prueba_177_a", "trimestral")][:3] == (
        ["2019-T3", "2020-T1", "2020-T2", "2020-T4"],
        ["2019-07-01", "2020-01-01", "2020-04-01", "2020-10-01"], 4)
    assert por[("municipio", "prueba_177_a", "mensual")][:3] == (
        ["2019-M10", "2020-M01", "2020-M12", "2021-M02"],
        ["2019-10-01", "2020-01-01", "2020-12-01", "2021-02-01"], 8)
    assert por[("nacional", "prueba_177_a", "diaria")][:2] == (
        ["2023-12-31", "2024-02-29", "2024-03-01"], ["2023-12-31", "2024-02-29", "2024-03-01"])
    assert por[("provincia", "prueba_177_a", "semestral")][:3] == (
        ["2019-S2", "2020-S1", "2020-S2"], ["2019-07-01", "2020-01-01", "2020-07-01"], 6)
    # En toda la vista: fechas[i] = fecha_de_periodo(periodos[i]); n_obs y frecuencia, los reales.
    assert conn.execute(
        "SELECT count(*) FROM indicadores.catalogo_cobertura c"
        " WHERE cardinality(c.fechas) <> cardinality(c.periodos) OR EXISTS ("
        "   SELECT 1 FROM generate_subscripts(c.periodos, 1) i"
        "    WHERE c.fechas[i] IS DISTINCT FROM indicadores.fecha_de_periodo(c.periodos[i]))"
    ).fetchone()[0] == 0
    assert conn.execute(
        "WITH r AS (SELECT fs.indicador, fs.metadata, fs.dimensiones, o.nivel, fs.source_id,"
        "                  count(*) AS n, array_agg(DISTINCT fs.frecuencia) AS fr"
        "             FROM indicadores.fuente_serie fs"
        "             JOIN indicadores.observacion o ON o.serie_id = fs.id"
        "            WHERE o.valor IS NOT NULL GROUP BY 1, 2, 3, 4, 5)"
        " SELECT count(*) FROM indicadores.catalogo_cobertura c"
        "   FULL JOIN r USING (indicador, metadata, dimensiones, nivel, source_id)"
        "  WHERE c.n_obs IS DISTINCT FROM r.n OR r.fr IS DISTINCT FROM ARRAY[c.frecuencia]"
    ).fetchone()[0] == 0


@con_bd
def test_bd_una_celda_con_dos_frecuencias_no_se_parte(en_177) -> None:
    """Hoy ninguna celda mezcla frecuencias; si una lo hiciera, sigue siendo UNA fila (las
    columnas de la 106 no cambian) con la frecuencia de más observaciones y, a igualdad, la más
    larga."""
    conn = en_177
    conn.execute("SET LOCAL session_replication_role = replica")
    mensual = _serie(conn, "prueba_177_m", "pais", "mensual")
    anual = _serie(conn, "prueba_177_m", "pais", "anual")
    for p in ("2020-M01", "2020-M02", "2020-M03"):
        _obs(conn, mensual, "pais", p)
    for p in ("2020", "2021"):
        _obs(conn, anual, "pais", p)
    conn.execute("SET LOCAL session_replication_role = origin")
    _refrescar(conn)
    celda = ("SELECT frecuencia, n_obs, periodos FROM indicadores.catalogo_cobertura"
             " WHERE indicador = %s AND source_id = 'prueba_177_m'")
    assert conn.execute(celda, (PREFIJO,)).fetchall() == [
        ("mensual", 5, ["2020", "2020-M01", "2020-M02", "2020-M03", "2021"])]
    assert _diferencias(conn) == (0, 0)
    # A igualdad (3 y 3), la más larga.
    conn.execute("SET LOCAL session_replication_role = replica")
    _obs(conn, anual, "pais", "2022")
    conn.execute("SET LOCAL session_replication_role = origin")
    _refrescar(conn)
    assert [r[:2] for r in conn.execute(celda, (PREFIJO,)).fetchall()] == [("anual", 6)]
    # Por observaciones y no por periodos: la mensual tiene más periodos (3) y la anual más
    # observaciones (2 periodos × 3 códigos = 6).
    conn.execute("SET LOCAL session_replication_role = replica")
    m2 = _serie(conn, "prueba_177_p", "pais", "mensual")
    a2 = _serie(conn, "prueba_177_p", "pais", "anual")
    for p in ("2020-M01", "2020-M02", "2020-M03"):
        _obs(conn, m2, "pais", p)
    for p in ("2020", "2021"):
        _obs(conn, a2, "pais", p, codigos=3)
    # Empate entre semanal y diaria (2 y 2): la más larga, la semanal (no la primera por orden
    # alfabético, que sería la diaria).
    s2 = _serie(conn, "prueba_177_s", "pais", "semanal")
    d2 = _serie(conn, "prueba_177_s", "pais", "diaria")
    for p in ("2024-01-01", "2024-01-08"):
        _obs(conn, s2, "pais", p)
    for p in ("2024-01-02", "2024-01-03"):
        _obs(conn, d2, "pais", p)
    conn.execute("SET LOCAL session_replication_role = origin")
    _refrescar(conn)
    assert conn.execute(
        "SELECT source_id, frecuencia, n_obs FROM indicadores.catalogo_cobertura"
        " WHERE indicador = %s AND source_id IN ('prueba_177_p', 'prueba_177_s') ORDER BY 1",
        (PREFIJO,)).fetchall() == [("prueba_177_p", "anual", 9), ("prueba_177_s", "semanal", 4)]
    assert _diferencias(conn) == (0, 0)


@con_bd
def test_bd_up_falla_claro_con_una_fecha_nula_y_no_cambia_nada(en_177) -> None:
    import psycopg

    conn = en_177
    conn.execute(DOWN)
    antes = _forma(conn)
    conn.execute("ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_fecha_no_nula")
    conn.execute("SET LOCAL session_replication_role = replica")
    serie = _serie(conn, "prueba_177_n", "pais", "anual")
    _obs(conn, serie, "pais", "2020", codigos=2)
    conn.execute("UPDATE indicadores.observacion SET fecha = NULL WHERE serie_id = %s", (serie,))
    conn.execute("SET LOCAL session_replication_role = origin")
    conn.execute("ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_fecha_no_nula"
                 " CHECK (fecha IS NOT NULL) NOT VALID")
    with pytest.raises(psycopg.errors.CheckViolation) as e, conn.transaction():
        conn.execute(UP)
    assert "hay 2 observaciones sin fecha" in str(e.value)
    assert "fechas-completar" in e.value.diag.message_hint
    assert _forma(conn) == antes


@con_bd
def test_bd_app_web_lee_la_nueva_y_no_escribe(en_177) -> None:
    import psycopg

    conn = en_177
    for vista in ("catalogo_cobertura", VIEJA):
        assert conn.execute("SELECT has_table_privilege('app_web', %s, 'SELECT')",
                            (f"indicadores.{vista}",)).fetchone()[0], vista
        for priv in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            assert not conn.execute("SELECT has_table_privilege('app_web', %s, %s)",
                                    (f"indicadores.{vista}", priv)).fetchone()[0], (vista, priv)
    conn.execute("SET LOCAL ROLE app_web")
    conn.execute("SELECT frecuencia, fechas, n_obs, anyos, periodos"
                 "  FROM indicadores.catalogo_cobertura LIMIT 1").fetchall()
    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
        conn.execute("REFRESH MATERIALIZED VIEW indicadores.catalogo_cobertura")
    conn.execute("RESET ROLE")


@con_bd
def test_bd_refrescar_catalogo_refresca_la_nueva_y_no_la_vieja(en_177) -> None:
    conn = en_177
    vieja_antes = conn.execute(f"SELECT count(*) FROM indicadores.{VIEJA}").fetchone()[0]
    _sembrar(conn)
    fila = conn.execute("SELECT n_cobertura FROM indicadores.refrescar_catalogo(true)").fetchone()
    nueva = conn.execute("SELECT count(*) FROM indicadores.catalogo_cobertura").fetchone()[0]
    assert fila == (nueva,)
    assert conn.execute("SELECT count(*) FROM indicadores.catalogo_cobertura WHERE indicador = %s",
                        (PREFIJO,)).fetchone()[0] == len(SIEMBRA)
    assert conn.execute(f"SELECT count(*) FROM indicadores.{VIEJA}").fetchone()[0] == vieja_antes
    assert conn.execute(f"SELECT count(*) FROM indicadores.{VIEJA} WHERE indicador = %s",
                        (PREFIJO,)).fetchone()[0] == 0


@con_bd
def test_bd_nada_depende_de_las_vistas(en_177) -> None:
    """Ninguna vista lee catalogo_cobertura ni la vieja (pg_depend): renombrarlas no arrastra a
    nadie. La nueva depende de lo que lee: si la 176 se deshace, antes hay que deshacer esta."""
    conn = en_177
    assert conn.execute(
        "SELECT count(*) FROM pg_depend d JOIN pg_rewrite r ON d.classid = 'pg_rewrite'::regclass"
        " AND r.oid = d.objid WHERE d.refobjid = ANY (ARRAY["
        " 'indicadores.catalogo_cobertura'::regclass, %s::regclass])"
        " AND r.ev_class <> d.refobjid", (f"indicadores.{VIEJA}",)).fetchone()[0] == 0
    lee = {r[0] for r in conn.execute(
        "SELECT DISTINCT coalesce(c.oid::regclass::text, p.oid::regprocedure::text)"
        "  FROM pg_rewrite r JOIN pg_depend d ON d.classid = 'pg_rewrite'::regclass"
        "   AND d.objid = r.oid"
        "  LEFT JOIN pg_class c ON d.refclassid = 'pg_class'::regclass AND c.oid = d.refobjid"
        "  LEFT JOIN pg_proc p ON d.refclassid = 'pg_proc'::regclass AND p.oid = d.refobjid"
        " WHERE r.ev_class = 'indicadores.catalogo_cobertura'::regclass"
        "   AND d.refobjid <> r.ev_class AND (c.oid IS NOT NULL OR p.oid IS NOT NULL)")}
    assert lee == {"indicadores.fuente_serie", "indicadores.observacion", "indicadores.frecuencia",
                   "indicadores.fecha_de_periodo(text)"}


@con_bd
def test_bd_la_vista_nueva_nace_analizada(en_177) -> None:
    """ANALYZE en el up: la vista nueva tiene estadísticas de columnas al acabar (un índice
    nuevo no las crea; la siguiente las pondría refrescar_catalogo, pero la web la lee antes)."""
    conn = en_177
    conn.execute(DOWN)
    _sembrar(conn)
    conn.execute(UP)
    assert conn.execute("SELECT count(*) FROM pg_stats WHERE schemaname = 'indicadores'"
                        " AND tablename = 'catalogo_cobertura'").fetchone()[0] > 0


# ── El paso 5 con contención ─────────────────────────────────────────────────────────
# El bloque DO del cambio (del up y del down), tal cual está en el fichero, sobre copias vacías
# de los objetos que toca en un esquema propio CONFIRMADO (otra sesión tiene que poder retenerlos
# mientras el bloque espera). El esquema se borra al acabar y, si una pasada se corta, al empezar
# la siguiente. Los topes, cortos con SET LOCAL datamaps.m177_espera / _cola / _joven.

ESQ = "prueba_177_paso5"


def _bloque(sql: str, marca: str) -> str:
    bloques = [b for b in re.findall(r"^DO \$\$.*?^END \$\$;", sql, re.S | re.M) if marca in b]
    assert len(bloques) == 1, marca
    return bloques[0]


def _en(esq: str, sql: str) -> str:
    return re.sub(r"\bindicadores\.(observacion|catalogo_cobertura\w*)\b", rf"{esq}.\1", sql)


PASO5_UP = _bloque(UP, "ALTER COLUMN fecha SET NOT NULL")
PASO2_DOWN = _bloque(DOWN, "ALTER COLUMN fecha DROP NOT NULL")


def _conectar(**kw):
    import psycopg

    return psycopg.connect(DSN, **kw)


@pytest.fixture
def esquema():
    """Copias vacías de observacion y de las dos vistas, confirmadas, en un esquema propio."""
    with _conectar(autocommit=True) as c:
        if _es_bd_con_datos(c):
            pytest.skip("BD con datos")
        for (viejo,) in c.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE %s",
                                  (f"{ESQ}%",)).fetchall():
            c.execute(f"DROP SCHEMA {viejo} CASCADE")
        e = f"{ESQ}_{uuid.uuid4().hex[:8]}"
        c.execute(f"CREATE SCHEMA {e}")
        try:
            yield c, e
        finally:
            c.execute(f"DROP SCHEMA {e} CASCADE")


def _objetos(c, e: str, para: str) -> None:
    if para == "up":
        c.execute(f"CREATE TABLE {e}.observacion (id int, fecha date, CONSTRAINT"
                  " observacion_fecha_no_nula CHECK (fecha IS NOT NULL))")
        vistas = [("catalogo_cobertura", "1 AS a"), ("catalogo_cobertura_177", "1 AS a, 2 AS b")]
    else:
        c.execute(f"CREATE TABLE {e}.observacion (id int, fecha date NOT NULL)")
        vistas = [("catalogo_cobertura", "1 AS a, 2 AS b"), (VIEJA, "1 AS a")]
    for v, sel in vistas:
        c.execute(f"CREATE MATERIALIZED VIEW {e}.{v} AS SELECT {sel}")
        c.execute(f"CREATE UNIQUE INDEX {v}_pk ON {e}.{v} (a)")
        c.execute(f"CREATE INDEX {v}_ind_nivel ON {e}.{v} (a)")


class _Retiene:
    """Otra sesión con una transacción abierta que lee `objeto` (ACCESS SHARE) y lo suelta a los
    `segundos` (None: al salir del bloque)."""

    def __init__(self, sql: str, segundos: float | None = None) -> None:
        import threading

        self.c = _conectar()
        self.c.execute(sql)
        self.pid = self.c.info.backend_pid
        self.t = threading.Timer(segundos, self.c.commit) if segundos is not None else None

    def __enter__(self):
        time.sleep(0.05)  # que su transacción sea «vieja» (más que `joven`)
        if self.t:
            self.t.start()
        return self

    def __exit__(self, *exc) -> None:
        if self.t:
            self.t.join()
        self.c.close()


class _Mira:
    """Mientras el bloque espera, otra sesión prueba sin esperar (lock_timeout de 5 ms) a leer la
    vista y a tomar observacion: cuántas veces lo encuentra cogido por el bloque. Solo cuentan los
    intentos de antes de que el bloque entrara (`hasta`): el cambio mismo retiene las dos unos
    milisegundos, y eso es lo esperado."""

    def __init__(self, e: str) -> None:
        import threading

        self.e, self.fin, self.n = e, threading.Event(), 0
        self.fallos: list[tuple[str, float]] = []
        self.hasta = float("inf")
        self.h = threading.Thread(target=self._bucle)

    def _cuenta(self, campo: str) -> int:
        return sum(1 for c, t in self.fallos if c == campo and t < self.hasta)

    @property
    def vista(self) -> int:
        return self._cuenta("vista")

    @property
    def obs(self) -> int:
        return self._cuenta("obs")

    def _bucle(self) -> None:
        import psycopg

        with _conectar(autocommit=True) as c:
            c.execute("SET lock_timeout = '5ms'")
            while not self.fin.is_set():
                self.n += 1
                for sql, campo in ((f"SELECT count(*) FROM {self.e}.catalogo_cobertura", "vista"),
                                   (f"BEGIN; LOCK TABLE {self.e}.observacion IN ACCESS SHARE MODE;"
                                    " COMMIT", "obs")):
                    t = time.monotonic()
                    try:
                        c.execute(sql)
                    except psycopg.errors.LockNotAvailable:
                        c.execute("ROLLBACK")
                        self.fallos.append((campo, t))
                time.sleep(0.003)

    def __enter__(self):
        self.h.start()
        return self

    def parar(self) -> None:
        """Antes de que el bloque, ya dentro, suelte sus locks con el ROLLBACK."""
        self.fin.set()
        self.h.join()

    def __exit__(self, *exc) -> None:
        self.parar()


def _correr(e: str, bloque: str, espera: str = "10 s", mira: _Mira | None = None, **guc: str):
    """El bloque en su transacción (que se revierte): (error o None, segundos, avisos)."""
    import psycopg

    avisos: list[str] = []
    with _conectar() as a:
        a.add_notice_handler(lambda d: avisos.append(d.message_primary or ""))
        a.execute("SET LOCAL statement_timeout = '8s'")
        a.execute("SELECT set_config('datamaps.m177_espera', %s, true)", (espera,))
        for k, v in guc.items():
            a.execute("SELECT set_config(%s, %s, true)", (f"datamaps.m177_{k}", v))
        t0 = time.monotonic()
        try:
            a.execute(_en(e, bloque))
            error = None
        except psycopg.Error as x:
            error = x
        dt = time.monotonic() - t0
        if mira:
            mira.hasta = t0 + dt - 0.05
            mira.parar()
        a.rollback()
    return error, dt, avisos


@con_bd
def test_bd_paso5_sin_nadie_entra_al_primer_intento(esquema) -> None:
    c, e = esquema
    _objetos(c, e, "up")
    error, dt, avisos = _correr(e, PASO5_UP)
    assert error is None and dt < 1, (error, dt)
    assert any(a.startswith("locks tomados al intento 1 (vuelta 1)") for a in avisos), avisos


@con_bd
@pytest.mark.parametrize("bloque, para", [(PASO5_UP, "up"), (PASO2_DOWN, "down")],
                         ids=["up", "down"])
@pytest.mark.parametrize("objeto", ["catalogo_cobertura", "observacion"])
def test_bd_paso5_espera_sin_frenar_y_entra_al_soltarse(esquema, bloque, para, objeto) -> None:
    """Una transacción ajena retiene la vista u observacion 0,4 s: el bloque espera sin tomar
    nada (la vista se sigue leyendo y observacion se sigue pudiendo tomar) y entra en cuanto se
    suelta, sin el retraso de un reintento largo."""
    c, e = esquema
    _objetos(c, e, para)
    with _Retiene(f"SELECT count(*) FROM {e}.{objeto}", 0.4), _Mira(e) as mira:
        error, dt, avisos = _correr(e, bloque, mira=mira)
    assert error is None, error
    assert 0.35 <= dt < 0.8, dt
    assert (mira.vista, mira.obs) == (0, 0), (mira.vista, mira.obs, mira.n)
    assert mira.n > 10


@con_bd
@pytest.mark.parametrize("bloque, para", [(PASO5_UP, "up"), (PASO2_DOWN, "down")],
                         ids=["up", "down"])
@pytest.mark.parametrize("objeto", ["catalogo_cobertura", "observacion"])
def test_bd_paso5_falla_limpio_al_agotar_el_tope(esquema, bloque, para, objeto) -> None:
    import psycopg

    c, e = esquema
    _objetos(c, e, para)
    with _Retiene(f"SELECT count(*) FROM {e}.{objeto}") as r, _Mira(e) as mira:
        error, dt, _ = _correr(e, bloque, espera="1 s", mira=mira)
    assert isinstance(error, psycopg.errors.LockNotAvailable), error
    assert f"{e}.{objeto} por el pid {r.pid}" in str(error), str(error)
    assert "Nada ha cambiado" in error.diag.message_hint
    assert 1.0 <= dt < 3.0, dt  # holgura para una máquina cargada; sin tope, 8 s
    assert (mira.vista, mira.obs) == (0, 0), (mira.vista, mira.obs)
    # Nada cambió: las dos vistas y la columna, como estaban.
    assert [r[0] for r in c.execute(
        "SELECT relname FROM pg_class WHERE relnamespace = %s::regnamespace AND relkind = 'm'"
        " ORDER BY 1", (e,))] == sorted(["catalogo_cobertura",
                                         "catalogo_cobertura_177" if para == "up" else VIEJA])


@con_bd
@pytest.mark.parametrize("bloque, para", [(PASO5_UP, "up"), (PASO2_DOWN, "down")],
                         ids=["up", "down"])
def test_bd_paso5_el_intento_hace_poca_cola_y_no_retiene_observacion(esquema, bloque,
                                                                     para) -> None:
    """Con la comprobación de pg_locks desactivada para la vista (joven = 1 h: toda transacción
    que la tiene se cree corta), el bloque lo intenta una y otra vez contra una sesión que la
    retiene: cada intento hace como mucho `cola` (20 ms) de cola y nunca tiene observacion
    mientras espera la vista; al tope, falla."""
    import psycopg

    c, e = esquema
    _objetos(c, e, para)
    with _Retiene(f"SELECT count(*) FROM {e}.catalogo_cobertura"), _Mira(e) as mira:
        error, dt, _ = _correr(e, bloque, espera="1 s", mira=mira, joven="1h")
    assert isinstance(error, psycopg.errors.LockNotAvailable), error
    assert "entre la comprobación y el intento" in str(error)
    assert 1.0 <= dt < 3.0, dt  # holgura para una máquina cargada; sin tope, 8 s
    assert mira.obs == 0, mira.obs


# ── El ASSERT del paso 4 ─────────────────────────────────────────────────────────────


@con_bd
def test_bd_el_paso4_para_una_vista_incoherente(esquema) -> None:
    import psycopg

    c, e = esquema
    for tabla, columnas in (("catalogo_cobertura", COLUMNAS_106),
                            ("catalogo_cobertura_177", COLUMNAS_177)):
        cols = ", ".join(f"{n} {t}" for n, t in columnas)
        c.execute(f"CREATE TABLE {e}.{tabla} ({cols})")
    bueno = ("INSERT INTO {e}.catalogo_cobertura_177 VALUES ('x', '{{}}', '{{}}', 'pais', 's',"
             " '{{2020}}', '{{2020}}', 2020, 2020, 'anual', %s::date[], %s)")
    paso4 = _en(e, _bloque(UP, "filas incoherentes"))
    c.execute(bueno.format(e=e), ("{2020-01-01}", 1))
    c.execute(paso4)  # coherente: pasa
    for fechas, n in (("{}", 1), ("{2020-01-01}", 0)):
        c.execute(f"TRUNCATE {e}.catalogo_cobertura_177")
        c.execute(bueno.format(e=e), (fechas, n))
        with pytest.raises(psycopg.errors.AssertFailure, match="filas incoherentes"):
            c.execute(paso4)
