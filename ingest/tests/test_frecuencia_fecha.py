"""Migración 176 (fase 4, I2 e I4): frecuencia tipada, fecha de cada observación,
`fechas-completar` y entidades por lotes en el pipeline (ING-66).

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`,
el fichero de casos `fixtures/fecha_de_periodo.tsv` y el catálogo de series.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. En el CI corren en el job `bd-desde-cero`,
sobre la BD que acaba de levantar `db/bootstrap.sh --ci` (paso «pruebas con BD de la 175, la 176
y la 177»). Cada una va en una transacción que se revierte: siembra lo que necesita (entidades,
una serie, observaciones; para las observaciones «de antes» sin fecha quita el CHECK de la 176 un
momento) y, si la BD no está en la 176, la aplica dentro (solo en una BD pequeña). Si está en la
177 (la fecha ya es NOT NULL), aplica antes dentro el down de la 177. Las de `confirmado`
confirman filas sin fecha: con la 177, la columna vuelve a anulable (con el CHECK NOT VALID de la
176) mientras duran y la 177 se restablece al acabar. Úsalas con una BD desechable, nunca con la
que sirve a la web (toman ACCESS EXCLUSIVE sobre observacion).

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_frecuencia_fecha.py
"""

from __future__ import annotations

import csv
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from datamaps_ingest import fechas_completar, pipeline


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


UP = _migracion("176", "up")
DOWN = _migracion("176", "down")
#: La 177 hace NOT NULL la fecha: estas pruebas siembran filas «de antes» sin ella, así que en una
#: BD con la 177 vuelven antes a la 176 (dentro de su transacción) con su down.
DOWN_177 = _migracion("177", "down")
FUNCION = "indicadores.fecha_de_periodo(text)"
CASOS = Path(__file__).parent / "fixtures" / "fecha_de_periodo.tsv"


def _casos() -> list[tuple[str, str, str]]:
    with CASOS.open(encoding="utf-8", newline="") as fh:
        filas = [ln for ln in fh if not ln.startswith("#")]
    lector = csv.DictReader(filas, delimiter="\t", quoting=csv.QUOTE_NONE)
    assert lector.fieldnames == ["etiqueta", "frecuencia", "fecha"]
    return [(r["etiqueta"], r["frecuencia"], r["fecha"]) for r in lector]


def _frecuencias_de_la_migracion() -> list[str]:
    valores = re.search(r"INSERT INTO indicadores\.frecuencia \(clave, orden, etiqueta\) "
                        r"VALUES (.*?) ON CONFLICT", _plano(UP)).group(1)
    return [c for c, _ in sorted(((c, int(o)) for c, o in
                                  re.findall(r"\('([a-z]+)', (\d+), '[^']+'\)", valores)),
                                 key=lambda x: x[1])]


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_el_fichero_de_casos_cubre_todas_las_formas() -> None:
    casos = _casos()
    assert len({(e, f) for e, f, _ in casos}) == len(casos), "casos repetidos"
    assert {f for _, f, _ in casos} == set(_frecuencias_de_la_migracion())
    validos = {e for e, _, d in casos if d}
    # Las formas reales de la BD del PC (2026-11-27) y los bordes del encargo.
    for e in ("2024", "1", "730", "9999", "-4501", "2024-S2", "2024-T4", "2024-M12",
              "2024-02-29", "-0044-03-15"):
        assert e in validos, e
    # La semana que cruza el año, y las semanales y diarias con la misma forma.
    assert ("2024-12-30", "semanal", "2024-12-30") in casos
    assert any(f == "diaria" for _, f, d in casos if d)
    # Lo que no se entiende también está: año 0, día inexistente, fuera de rango.
    for e in ("0", "2023-02-29", "2024-T5", "2024-M13", "2024-M1"):
        assert e in {x for x, _, d in casos if not d}, e
    for _, _, d in casos:
        assert d == "" or re.fullmatch(r"-?\d{4}-\d{2}-\d{2}", d), d


def test_frecuencias_en_orden_y_el_catalogo_de_series_solo_usa_esas() -> None:
    assert _frecuencias_de_la_migracion() == [
        "anual", "semestral", "trimestral", "mensual", "semanal", "diaria"]
    usadas = {e.periodicidad for e in pipeline.load_series_catalog()}
    assert usadas <= set(_frecuencias_de_la_migracion()), usadas


def test_fecha_de_periodo_inmutable_estricta_y_con_make_date() -> None:
    plano = _plano(UP)
    assert ("CREATE OR REPLACE FUNCTION indicadores.fecha_de_periodo(p_periodo text) RETURNS date "
            "LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE AS $$") in plano
    assert "make_date(anyo, mes, dia)" in plano
    assert "to_date" not in plano.lower()
    # Sin año 0 y sin lo que el date de Postgres no representa: NULL, no error.
    assert "IF anyo = 0 OR anyo < -4713 THEN RETURN NULL; END IF;" in plano


def test_la_176_no_reescribe_ni_valida_observacion() -> None:
    plano = _plano(UP)
    assert "UPDATE indicadores.observacion" not in plano
    assert "VALIDATE CONSTRAINT" not in plano
    assert ("ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_fecha_no_nula "
            "CHECK (fecha IS NOT NULL) NOT VALID;") in plano
    assert "SET NOT NULL" not in plano
    # Las tablas grandes, a la vez y sin hacer cola; en el down también.
    for sql in (UP, DOWN):
        assert ("LOCK TABLE indicadores.fuente_serie, indicadores.observacion IN ACCESS "
                "EXCLUSIVE MODE NOWAIT;") in _plano(sql)


def test_la_frecuencia_nace_sin_reescribir_las_anuales() -> None:
    plano = _plano(UP)
    assert ("ALTER TABLE indicadores.fuente_serie ADD COLUMN frecuencia text NOT NULL DEFAULT "
            "'anual'; ALTER TABLE indicadores.fuente_serie ALTER COLUMN frecuencia DROP DEFAULT; "
            "UPDATE indicadores.fuente_serie SET frecuencia = periodicidad WHERE frecuencia IS "
            "DISTINCT FROM periodicidad;") in plano
    assert "REFERENCES indicadores.frecuencia (clave)" in plano


def test_triggers_con_when_y_permisos_de_la_web() -> None:
    plano = _plano(UP)
    assert ("CREATE TRIGGER trg_observacion_fecha BEFORE INSERT ON indicadores.observacion FOR "
            "EACH ROW WHEN (NEW.fecha IS NULL) EXECUTE FUNCTION indicadores.observacion_fecha();"
            ) in plano
    assert ("CREATE TRIGGER trg_observacion_fecha_upd BEFORE UPDATE ON indicadores.observacion "
            "FOR EACH ROW WHEN (NEW.fecha IS NULL OR NEW.periodo IS DISTINCT FROM OLD.periodo) "
            "EXECUTE FUNCTION indicadores.observacion_fecha();") in plano
    assert ("CREATE TRIGGER trg_fuente_serie_frecuencia BEFORE INSERT OR UPDATE OF periodicidad, "
            "frecuencia ON indicadores.fuente_serie") in plano
    assert "GRANT SELECT ON indicadores.frecuencia TO app_web;" in plano
    assert f"GRANT EXECUTE ON FUNCTION {FUNCION} TO app_web;" in plano


def test_el_upsert_de_observaciones_no_cambia_la_entidad_de_una_fila_existente() -> None:
    sql = _plano(pipeline.OBSERVACION_SQL)
    insert, conflicto = sql.split("ON CONFLICT")
    assert "entidad_id" in insert
    assert "entidad_id" not in conflicto


def test_la_guarda_de_bd_con_datos_salta() -> None:
    """Sin BD, con la consulta doblada: con muchas filas (por la estimación o por el LIMIT, si
    la estimación es vieja o falta) se salta la prueba; con pocas, no."""
    class _Conn:
        def __init__(self, estimadas: float | None, contadas: int) -> None:
            self.estimadas, self.contadas, self.sql = estimadas, contadas, []

        def execute(self, sql: str, params: tuple = ()):
            self.sql.append(sql)
            fila = (self.estimadas,) if "reltuples" in sql else (min(self.contadas, params[0]),)
            return type("R", (), {"fetchone": lambda _self: fila})()

    for estimadas, contadas in ((7.0e6, 7_029_332), (-1.0, 7_029_332), (12.0, 200_000),
                                (None, 100_001)):
        c = _Conn(estimadas, contadas)
        with pytest.raises(pytest.skip.Exception, match="BD con datos"):
            _solo_bd_desechable(c)
        assert not any("count(*) FROM indicadores.observacion" in q for q in c.sql)
    for estimadas, contadas in ((0.0, 0), (-1.0, 3), (90_000.0, 100_000)):
        _solo_bd_desechable(_Conn(estimadas, contadas))


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            yield c
        finally:
            c.rollback()


def _tiene_176(conn) -> bool:
    return conn.execute(f"SELECT to_regprocedure('{FUNCION}') IS NOT NULL").fetchone()[0]


def _tiene_177(conn) -> bool:
    """¿Está la 177? Su catalogo_cobertura tiene `fechas` (no se mira el NOT NULL de la fecha: el
    fixture `confirmado` lo quita un rato)."""
    return conn.execute(
        "SELECT count(*) = 1 FROM pg_attribute WHERE attrelid ="
        " to_regclass('indicadores.catalogo_cobertura') AND attname = 'fechas'"
        " AND NOT attisdropped").fetchone()[0]


def _fecha_not_null(conn) -> bool:
    return conn.execute(
        "SELECT attnotnull FROM pg_attribute WHERE attrelid = 'indicadores.observacion'::regclass"
        " AND attname = 'fecha'").fetchone()[0]


def _sanear() -> None:
    """Deshace lo que dejó confirmado una pasada interrumpida de `confirmado` (pytest matado a
    mitad): sus filas (las marca CONFIRMADO) y, en una BD con la 177, la fecha anulable con el
    CHECK NOT VALID. Y los esquemas `prueba_177_paso5_*` que deja suelto un test de contención de
    la 177 cortado a mitad (copias de observacion y de las vistas con los mismos nombres).
    Idempotente: sin restos no hace nada. En su propia conexión y antes de que la prueba toque
    observacion (lleva ACCESS EXCLUSIVE). Nunca en una BD con datos."""
    with _conexion() as c:
        if _es_bd_con_datos(c):
            return
        for (esquema,) in c.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE %s",
                                    (f"{ESQUEMA_177}%",)).fetchall():
            c.execute(f'DROP SCHEMA "{esquema}" CASCADE')
        c.commit()
        if not _tiene_176(c):
            return
        series = [r[0] for r in c.execute(
            "SELECT id FROM indicadores.fuente_serie WHERE serie_externa LIKE %s",
            (f"{CONFIRMADO}.%",))]
        if series:
            c.execute("DELETE FROM indicadores.observacion WHERE serie_id = ANY(%s)", (series,))
            c.execute("DELETE FROM indicadores.fuente_serie WHERE id = ANY(%s)", (series,))
        docs = [r[0] for r in c.execute(
            "SELECT id FROM raw.raw_documents WHERE document_url LIKE %s",
            (f"https://prueba.invalid/{CONFIRMADO}/%",))]
        if docs:
            c.execute("DELETE FROM raw.raw_snapshots WHERE document_id = ANY(%s)", (docs,))
            c.execute("DELETE FROM raw.raw_documents WHERE id = ANY(%s)", (docs,))
        for eid, ent in c.execute("SELECT id, entity_id FROM geo.entidad WHERE nombre = %s",
                                  (f"{PREFIJO} · {CONFIRMADO}",)).fetchall():
            c.execute("DELETE FROM geo.entidad WHERE id = %s", (eid,))
            c.execute("DELETE FROM public.entities WHERE id = %s", (ent,))
        if _tiene_177(c) and not _fecha_not_null(c):
            _restablecer_177(c)
        c.commit()


def _restablecer_177(c) -> None:
    """La fecha como la deja la 177: CHECK validado, NOT NULL (sin recorrer) y fuera el CHECK."""
    c.execute("ALTER TABLE indicadores.observacion VALIDATE CONSTRAINT observacion_fecha_no_nula")
    c.execute("ALTER TABLE indicadores.observacion ALTER COLUMN fecha SET NOT NULL")
    c.execute("ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_fecha_no_nula")


def _a_la_176(conn) -> None:
    """Deja la BD (dentro de la transacción de la prueba) en la 176: el down de la 177 si está."""
    if _tiene_177(conn):
        conn.execute(DOWN_177)


#: Más observaciones que esto es una BD con datos de verdad (la del PC o la del VPS): las pruebas
#: con BD de este fichero no corren en ella (toman ACCESS EXCLUSIVE sobre observacion, aplican la
#: 176 o su down dentro de su transacción, y las de `confirmado` confirman filas).
UMBRAL_BD_DESECHABLE = 100_000

#: Ninguna conexión de estas pruebas hace cola detrás de un lock ajeno.
LOCK_TIMEOUT = "2s"


def _es_bd_con_datos(conn) -> bool:
    """¿Tiene `observacion` más de UMBRAL_BD_DESECHABLE filas? Sin recorrerla: la estimación del
    catálogo (`reltuples`) y, si dice que es pequeña (o no hay estadística), contar como mucho
    UMBRAL + 1 filas."""
    estimadas = conn.execute(
        "SELECT reltuples FROM pg_class WHERE oid = 'indicadores.observacion'::regclass"
    ).fetchone()[0]
    if estimadas is not None and estimadas > UMBRAL_BD_DESECHABLE:
        return True
    return conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT %s) x",
        (UMBRAL_BD_DESECHABLE + 1,)).fetchone()[0] > UMBRAL_BD_DESECHABLE


def _solo_bd_desechable(conn) -> None:
    if _es_bd_con_datos(conn):
        pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): estas pruebas "
                    "toman ACCESS EXCLUSIVE sobre observacion o confirman filas; solo en una BD "
                    "desechable")


@pytest.fixture
def en_176(conn):
    """Una BD desechable con la 176 (la aplica dentro de la transacción si falta)."""
    _sanear()
    _solo_bd_desechable(conn)
    _a_la_176(conn)
    if not _tiene_176(conn):
        conn.execute(UP)
    return conn


def _fecha(conn, etiqueta: str) -> str:
    """fecha_de_periodo en la forma de la app (año con signo y cuatro cifras), '' si NULL."""
    return conn.execute(
        "SELECT coalesce(CASE WHEN d < '0001-01-01' THEN '-' ELSE '' END"
        "                || to_char(d, 'YYYY-MM-DD'), '')"
        "  FROM (SELECT indicadores.fecha_de_periodo(%s) AS d) x", (etiqueta,)).fetchone()[0]


@con_bd
def test_bd_fecha_de_periodo_en_todos_los_casos(en_176) -> None:
    fallos = [(e, f, d, _fecha(en_176, e)) for e, f, d in _casos() if _fecha(en_176, e) != d]
    assert not fallos


@con_bd
def test_bd_fecha_de_periodo_es_immutable_strict_parallel_safe(en_176) -> None:
    assert en_176.execute(
        "SELECT provolatile, proisstrict, proparallel FROM pg_proc"
        f" WHERE oid = '{FUNCION}'::regprocedure").fetchone() == ("i", True, "s")
    assert en_176.execute("SELECT indicadores.fecha_de_periodo(NULL)").fetchone()[0] is None


#: Las tablas de verdad: un esquema de pruebas que se quedó suelto (los de contención de la 177,
#: `prueba_177_paso5_*`) tiene objetos con los mismos nombres de restricción.
_TABLAS = "('indicadores.observacion'::regclass, 'indicadores.fuente_serie'::regclass)"


def _forma(conn) -> dict[str, Any]:
    return {
        "tabla": conn.execute("SELECT to_regclass('indicadores.frecuencia')::text").fetchone()[0],
        "funciones": conn.execute(
            "SELECT array_agg(p.oid::regprocedure::text ORDER BY 1) FROM pg_proc p"
            " WHERE p.pronamespace = 'indicadores'::regnamespace AND p.proname IN"
            " ('fecha_de_periodo', 'observacion_fecha', 'fuente_serie_frecuencia')"
        ).fetchone()[0],
        "columna": conn.execute(
            "SELECT attnotnull FROM pg_attribute WHERE attrelid = 'indicadores.fuente_serie'"
            "::regclass AND attname = 'frecuencia' AND NOT attisdropped").fetchone(),
        "restricciones": conn.execute(
            "SELECT array_agg(conname || ':' || convalidated ORDER BY conname) FROM pg_constraint"
            " WHERE conname IN ('observacion_fecha_no_nula', 'fuente_serie_frecuencia_fkey')"
            f" AND conrelid IN {_TABLAS}").fetchone()[0],
        "triggers": conn.execute(
            "SELECT array_agg(tgname ORDER BY tgname) FROM pg_trigger WHERE tgname IN"
            " ('trg_observacion_fecha', 'trg_observacion_fecha_upd',"
            f"  'trg_fuente_serie_frecuencia') AND tgrelid IN {_TABLAS}").fetchone()[0],
    }


@con_bd
def test_bd_up_y_down(en_176) -> None:
    conn = en_176
    con = _forma(conn)
    assert con == {
        "tabla": "indicadores.frecuencia",
        "funciones": ["indicadores.fecha_de_periodo(text)",
                      "indicadores.fuente_serie_frecuencia()",
                      "indicadores.observacion_fecha()"],
        "columna": (True,),
        "restricciones": ["fuente_serie_frecuencia_fkey:true",
                          "observacion_fecha_no_nula:false"],
        "triggers": ["trg_fuente_serie_frecuencia", "trg_observacion_fecha",
                     "trg_observacion_fecha_upd"]}
    conn.execute(DOWN)
    assert _forma(conn) == {"tabla": None, "funciones": None, "columna": None,
                            "restricciones": None, "triggers": None}
    conn.execute(UP)
    assert _forma(conn) == con


@con_bd
def test_bd_frecuencias_y_la_de_cada_serie(en_176) -> None:
    assert [r[0] for r in en_176.execute(
        "SELECT clave FROM indicadores.frecuencia ORDER BY orden")] == \
        _frecuencias_de_la_migracion()
    assert en_176.execute("SELECT count(*) FROM indicadores.fuente_serie"
                          " WHERE frecuencia IS DISTINCT FROM periodicidad").fetchone()[0] == 0
    assert pipeline.frecuencias(en_176) == _frecuencias_de_la_migracion()


@con_bd
def test_bd_app_web_lee_lo_nuevo_y_no_escribe(en_176) -> None:
    conn = en_176
    assert conn.execute(
        "SELECT has_table_privilege('app_web', 'indicadores.frecuencia', 'SELECT'),"
        "       has_function_privilege('app_web', %s, 'EXECUTE'),"
        "       has_column_privilege('app_web', 'indicadores.fuente_serie', 'frecuencia',"
        "                            'SELECT')", (FUNCION,)).fetchone() == (True, True, True)
    for priv in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        assert not conn.execute("SELECT has_table_privilege('app_web', 'indicadores.frecuencia',"
                                " %s)", (priv,)).fetchone()[0], priv
    conn.execute("SET LOCAL ROLE app_web")
    assert conn.execute("SELECT indicadores.fecha_de_periodo('2024-T2')::text").fetchone()[0] \
        == "2024-04-01"
    assert conn.execute("SELECT count(*) FROM indicadores.frecuencia").fetchone()[0] == 6
    conn.execute("RESET ROLE")


# Siembra: una fuente y un indicador que ya existan, un documento, una captura, una serie y
# entidades con código.
PREFIJO = "prueba_176"
#: Marca de lo que `confirmado` confirma, para que `_sanear` lo encuentre si una pasada se corta.
CONFIRMADO = f"{PREFIJO}_confirmado"
#: Prefijo de los esquemas de los tests de contención de la 177
#: (test_fecha_obligatoria_catalogo.py).
ESQUEMA_177 = "prueba_177_paso5_"


@dataclass
class Siembra:
    fuente: str
    indicador: str
    captura: Any
    serie: int
    ent: dict[str, int] = field(default_factory=dict)
    raiz: str | None = None


def _entidad(conn, nombre: str, codigos: list[tuple[str, str, str]]) -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    eid = conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, 'geo.municipio', %s) RETURNING id",
        (ent, f"{PREFIJO} · {nombre}", str(ent))).fetchone()[0]
    for esquema, codigo, vigencia in codigos:
        conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, vigencia)"
                     " VALUES (%s, %s, %s, %s::daterange)", (eid, esquema, codigo, vigencia))
    return eid


def _serie(conn, s: Siembra, periodicidad: str = "anual") -> int:
    return conn.execute(
        "INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
        " licencia, nivel, periodicidad) VALUES (%s, %s, %s, 'prueba 176', 'CC BY 4.0',"
        " 'municipio', %s) RETURNING id",
        (s.fuente, f"{PREFIJO}.{uuid.uuid4()}", s.indicador, periodicidad)).fetchone()[0]


def _siembra(conn) -> Siembra:
    fuente = conn.execute(
        "SELECT source_id FROM raw.raw_sources WHERE coalesce(btrim(license), '') <> ''"
        " AND redistribuible IS NOT FALSE ORDER BY 1 LIMIT 1").fetchone()[0]
    indicador = conn.execute(
        "SELECT codigo FROM indicadores.indicador ORDER BY 1 LIMIT 1").fetchone()[0]
    doc = conn.execute(
        "INSERT INTO raw.raw_documents (source_id, document_url, access_method)"
        " VALUES (%s, %s, 'prueba') RETURNING id",
        (fuente, f"https://prueba.invalid/{uuid.uuid4()}")).fetchone()[0]
    captura = conn.execute(
        "INSERT INTO raw.raw_snapshots (document_id, snapshot_hash, content_size_bytes,"
        " storage_uri, fetch_agent) VALUES (%s, %s, 0, 'prueba', 'prueba') RETURNING id",
        (doc, uuid.uuid4().hex * 2)).fetchone()[0]
    s = Siembra(fuente, indicador, captura, 0)
    s.serie = _serie(conn, s)
    t = "(,)"
    s.ent["muni"] = _entidad(conn, "municipio", [("ine_municipio", "99901", t),
                                                 ("ine_municipio", "99902", t)])
    # Un código que cambió de entidad: la vigente (abierta) gana, sin fecha.
    s.ent["viejo"] = _entidad(conn, "municipio viejo",
                              [("ine_municipio", "99903", "[1900-01-01,2000-01-01)")])
    s.ent["nuevo"] = _entidad(conn, "municipio nuevo",
                              [("ine_municipio", "99903", "[2000-01-01,)")])
    s.ent["pais"] = _entidad(conn, "país", [("iso_3166_1_alpha3", "QZQ", t)])
    # adm1 se lee con world_admin_area o, en los datos, con su alterno ISO 3166-2.
    s.ent["adm1"] = _entidad(conn, "estado", [("iso_3166_2", "QZ-QZ", t)])
    # La raíz (nacional): la de la BD si ya resuelve; si no (la BD del CI), una de prueba.
    s.raiz = conn.execute("SELECT indicadores.codigo_raiz()").fetchone()[0]
    if s.raiz and conn.execute("SELECT indicadores.resolver_entidad('nacional', %s)",
                               (s.raiz,)).fetchone()[0] is None:
        _entidad(conn, "raíz", [("iso_3166_1_alpha2", s.raiz, t)])
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    return s


def _pares(s: Siembra) -> list[tuple[str, str]]:
    pares = [("municipio", "99901"), ("municipio", "99902"), ("municipio", "99903"),
             ("pais", "QZQ"), ("adm1", "QZ-QZ"), ("pais", f"entidad:id:{s.ent['muni']}")]
    if s.raiz:
        pares.append(("nacional", s.raiz))
    return pares


def _fila(s: Siembra, serie: int, nivel: str, codigo: str, periodo: str = "2020",
          fecha: Any = None, entidad: int | None = None, valor: float = 1.0) -> tuple:
    """Una fila de pipeline.OBSERVACION_SQL (el orden de sus parámetros)."""
    return (serie, nivel, codigo, periodo, int(periodo.lstrip("-")[:4] or 0), "A", fecha, valor,
            None, s.captura, None, entidad)


def _sin_check(conn):
    """Para sembrar observaciones «de antes» (sin fecha): fuera el CHECK de la 176 y sus
    triggers apagados mientras dura el bloque; el CHECK vuelve NOT VALID."""
    class _Bloque:
        def __enter__(self):
            conn.execute("ALTER TABLE indicadores.observacion"
                         " DROP CONSTRAINT observacion_fecha_no_nula")
            conn.execute("SET LOCAL session_replication_role = replica")

        def __exit__(self, *exc):
            conn.execute("SET LOCAL session_replication_role = origin")
            conn.execute("ALTER TABLE indicadores.observacion ADD CONSTRAINT"
                         " observacion_fecha_no_nula CHECK (fecha IS NOT NULL) NOT VALID")
    return _Bloque()


def _fecha_de(conn, serie: int, periodo: str) -> str | None:
    return conn.execute("SELECT fecha::text FROM indicadores.observacion WHERE serie_id = %s"
                        " AND periodo = %s", (serie, periodo)).fetchone()[0]


@con_bd
def test_bd_trigger_de_la_fecha(en_176) -> None:
    conn = en_176
    s = _siembra(conn)
    sql = pipeline.OBSERVACION_SQL
    conn.execute(sql, _fila(s, s.serie, "municipio", "99901", "2021"))
    assert _fecha_de(conn, s.serie, "2021") == "2021-01-01"
    # La fecha que manda la carga se respeta (un trimestre fechado por su último mes).
    serie_t = _serie(conn, s, "trimestral")
    conn.execute(sql, _fila(s, serie_t, "municipio", "99901", "2021-T2", fecha="2021-06-01"))
    conn.execute(sql, _fila(s, serie_t, "municipio", "99901", "2021-T3"))
    assert _fecha_de(conn, serie_t, "2021-T2") == "2021-06-01"
    assert _fecha_de(conn, serie_t, "2021-T3") == "2021-07-01"
    # Una etiqueta que no entiende y sin fecha: error con contexto.
    import psycopg

    with pytest.raises(psycopg.errors.NotNullViolation) as e, conn.transaction():
        conn.execute(sql, _fila(s, s.serie, "municipio", "99901", "2021-Q1"))
    assert "el periodo '2021-Q1' no es una etiqueta" in str(e.value)
    assert f"serie_id {s.serie}" in e.value.diag.message_detail
    # Un UPDATE que cambia el periodo sin tocar la fecha la recalcula; con fecha, la respeta.
    conn.execute("UPDATE indicadores.observacion SET periodo = '2021-T4' WHERE serie_id = %s"
                 " AND periodo = '2021-T3'", (serie_t,))
    assert _fecha_de(conn, serie_t, "2021-T4") == "2021-10-01"
    conn.execute("UPDATE indicadores.observacion SET periodo = '2021-T1', fecha = '2021-03-01'"
                 " WHERE serie_id = %s AND periodo = '2021-T2'", (serie_t,))
    assert _fecha_de(conn, serie_t, "2021-T1") == "2021-03-01"
    # Una fila de antes sin fecha gana la suya con cualquier UPDATE (el CHECK no la deja así).
    with _sin_check(conn):
        conn.execute(sql, _fila(s, s.serie, "municipio", "99901", "730",
                                entidad=s.ent["muni"]))
    assert _fecha_de(conn, s.serie, "730") is None
    conn.execute("UPDATE indicadores.observacion SET valor = 2 WHERE serie_id = %s"
                 " AND periodo = '730'", (s.serie,))
    assert _fecha_de(conn, s.serie, "730") == "0730-01-01"
    # Y el upsert del pipeline también (su DO UPDATE trae la fecha del trigger de INSERT).
    with _sin_check(conn):
        conn.execute(sql, _fila(s, s.serie, "municipio", "99901", "1", entidad=s.ent["muni"]))
    conn.execute(sql, _fila(s, s.serie, "municipio", "99901", "1"))
    assert _fecha_de(conn, s.serie, "1") == "0001-01-01"
    assert conn.execute("SELECT convalidated FROM pg_constraint"
                        " WHERE conname = 'observacion_fecha_no_nula'"
                        " AND conrelid = 'indicadores.observacion'::regclass"
                        ).fetchone()[0] is False


@con_bd
def test_bd_trigger_de_la_frecuencia(en_176) -> None:
    import psycopg

    conn = en_176
    s = _siembra(conn)
    alta = ("INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
            " licencia{}) VALUES (%s, %s, %s, 'prueba 176', 'CC BY 4.0'{})"
            " RETURNING periodicidad, frecuencia")

    def nueva(cols: str = "", vals: tuple = ()) -> tuple:
        marcas = "".join(", %s" for _ in vals)
        return conn.execute(alta.format(cols, marcas),
                            (s.fuente, f"{PREFIJO}.{uuid.uuid4()}", s.indicador, *vals)
                            ).fetchone()

    # Un cargador viejo (solo periodicidad) y uno nuevo (solo frecuencia).
    assert nueva(", periodicidad", ("mensual",)) == ("mensual", "mensual")
    assert nueva(", frecuencia", ("semanal",)) == ("semanal", "semanal")
    assert nueva(", periodicidad, frecuencia", ("diaria", "diaria")) == ("diaria", "diaria")
    # Mal: una periodicidad que no es de las seis, sin nada, o las dos distintas.
    for cols, vals, error, texto in (
            (", periodicidad", ("quincenal",), psycopg.errors.ForeignKeyViolation,
             "'quincenal' no es una de anual, semestral, trimestral, mensual, semanal, diaria"),
            ("", (), psycopg.errors.ForeignKeyViolation, "'' no es una de anual"),
            (", periodicidad, frecuencia", ("anual", "mensual"), psycopg.errors.CheckViolation,
             "frecuencia 'mensual' y periodicidad 'anual'")):
        with pytest.raises(error, match=re.escape(texto)), conn.transaction():
            nueva(cols, vals)
    # UPDATE: si cambia una, la otra la sigue.
    conn.execute("UPDATE indicadores.fuente_serie SET periodicidad = 'trimestral' WHERE id = %s",
                 (s.serie,))
    assert conn.execute("SELECT periodicidad, frecuencia FROM indicadores.fuente_serie"
                        " WHERE id = %s", (s.serie,)).fetchone() == ("trimestral", "trimestral")
    conn.execute("UPDATE indicadores.fuente_serie SET frecuencia = 'semestral' WHERE id = %s",
                 (s.serie,))
    assert conn.execute("SELECT periodicidad, frecuencia FROM indicadores.fuente_serie"
                        " WHERE id = %s", (s.serie,)).fetchone() == ("semestral", "semestral")


@con_bd
def test_bd_fechas_completar(en_176) -> None:
    conn = en_176
    s = _siembra(conn)
    sql = pipeline.OBSERVACION_SQL
    periodos = ["1", "730", "1999", "2000-T3", "2001-M02", "2002-06-15", "2003-Q1", "2004-S2"]
    with _sin_check(conn):
        for p in periodos:
            conn.execute(sql, _fila(s, s.serie, "municipio", "99901", p, entidad=s.ent["muni"]))
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM indicadores.observacion WHERE serie_id = %s ORDER BY id", (s.serie,))]
    kw = {"confirmar": False, "lote": 3, "desde_id": ids[0], "hasta_id": ids[-1],
          "recontar": False}
    # Simulacro: cuenta y no escribe.
    r = fechas_completar.completar(conn, simulacro=True, **kw)
    assert (r.rellenadas, r.convertibles, dict(r.sin_convertir)) == (0, 7, {"2003-Q1": 1})
    assert all(_fecha_de(conn, s.serie, p) is None for p in periodos)
    # De verdad, en lotes de tres filas.
    vistos: list[str] = []
    r = fechas_completar.completar(conn, progreso=vistos.append, **kw)
    assert (r.rellenadas, r.convertibles, r.lotes) == (7, 7, 3)
    assert dict(r.sin_convertir) == {"2003-Q1": 1}
    assert r.ultimo_id == ids[-1]
    assert "--desde-id" in vistos[0]
    assert {p: _fecha_de(conn, s.serie, p) for p in periodos} == {
        "1": "0001-01-01", "730": "0730-01-01", "1999": "1999-01-01", "2000-T3": "2000-07-01",
        "2001-M02": "2001-02-01", "2002-06-15": "2002-06-15", "2003-Q1": None,
        "2004-S2": "2004-07-01"}
    # Idempotente: otra vez, nada que hacer.
    r = fechas_completar.completar(conn, **kw)
    assert (r.rellenadas, r.convertibles) == (0, 0)
    # Desde un id y hasta otro: solo ese rango.
    with _sin_check(conn):
        conn.execute("UPDATE indicadores.observacion SET fecha = NULL WHERE id = ANY(%s)",
                     (ids,))
    r = fechas_completar.completar(conn, **{**kw, "desde_id": ids[2], "hasta_id": ids[3]})
    assert r.rellenadas == 2
    assert [_fecha_de(conn, s.serie, p) is not None for p in periodos] == [
        False, False, True, True, False, False, False, False]
    # El recuento final de toda la tabla lista la etiqueta que no sabe convertir.
    r = fechas_completar.completar(conn, **{**kw, "recontar": True})
    assert r.quedan_por_etiqueta["2003-Q1"] >= 1 and r.quedan >= 1
    assert r.rellenadas == 5


@con_bd
def test_bd_fechas_completar_sin_la_176(conn) -> None:
    _sanear()
    _solo_bd_desechable(conn)  # el down toma ACCESS EXCLUSIVE sobre observacion
    _a_la_176(conn)
    if _tiene_176(conn):
        conn.execute(DOWN)
    with pytest.raises(fechas_completar.SinMigracionError):
        fechas_completar.completar(conn, confirmar=False)


@con_bd
def test_bd_entidades_por_lotes_igual_que_el_trigger(en_176) -> None:
    """ING-66: la entidad que resuelve el pipeline por lotes es la que pone el trigger de la 172
    fila a fila (el camino de antes, con entidad_id NULL), en todos los casos: varios códigos de
    una entidad, un código que cambió de entidad, esquema alterno, referencia entidad:id y la
    raíz."""
    conn = en_176
    s = _siembra(conn)
    pares = _pares(s)
    serie_vieja, serie_nueva = s.serie, _serie(conn, s)
    for nivel, codigo in pares:  # el camino de antes
        conn.execute(pipeline.OBSERVACION_SQL, _fila(s, serie_vieja, nivel, codigo))
    entidades, esquemas = pipeline.resolver_entidades(conn, pares + pares[:2])
    assert len(entidades) == len(pares)
    for (nivel, codigo), entidad in entidades.items():  # el de ahora
        conn.execute(pipeline.OBSERVACION_SQL, _fila(s, serie_nueva, nivel, codigo,
                                                      entidad=entidad))
    filas = {}
    for serie in (serie_vieja, serie_nueva):
        filas[serie] = dict(((n, c), e) for n, c, e in conn.execute(
            "SELECT nivel, codigo_ine, entidad_id FROM indicadores.observacion"
            " WHERE serie_id = %s", (serie,)))
    assert filas[serie_vieja] == filas[serie_nueva]
    # Lo que resolvió el lote (no lo que acabó en la fila: con None, el trigger lo arreglaría).
    assert entidades == filas[serie_vieja]
    assert filas[serie_nueva][("municipio", "99903")] == s.ent["nuevo"]
    assert filas[serie_nueva][("adm1", "QZ-QZ")] == s.ent["adm1"]
    assert filas[serie_nueva][("pais", f"entidad:id:{s.ent['muni']}")] == s.ent["muni"]
    assert esquemas["municipio"] == "ine_municipio"
    assert esquemas["adm1"].endswith("/iso_3166_2")
    # Una fila que ya existe conserva su entidad al recargarla, como con el trigger (que no la
    # vuelve a resolver si el nivel y el código no cambian): la entidad no está en el DO UPDATE.
    conn.execute(pipeline.OBSERVACION_SQL, _fila(s, serie_nueva, "municipio", "99901", "1999",
                                                  entidad=s.ent["viejo"]))
    for entidad in (entidades[("municipio", "99901")], None):
        conn.execute(pipeline.OBSERVACION_SQL, _fila(s, serie_nueva, "municipio", "99901",
                                                      "1999", entidad=entidad, valor=2.0))
        assert conn.execute("SELECT entidad_id, valor FROM indicadores.observacion"
                            " WHERE serie_id = %s AND periodo = '1999'", (serie_nueva,)
                            ).fetchone() == (s.ent["viejo"], 2.0)


@dataclass
class _Dato:
    periodo: str
    anyo: int
    periodo_codigo: str = "A"
    valor: float | None = 1.0
    tipo_dato: str = ""
    fecha: Any = None


@dataclass
class _Serie:
    cod: str
    nivel: str
    codigo_ine: str | None
    datos: list[Any]
    nombre: str = "prueba 176"
    unidad: str = "u"
    metadata: dict[str, str] = field(default_factory=dict)


class _Fuente:
    """Una fuente de prueba sobre la BD de verdad: sin red, admite todo."""

    parser_version = mapping_version = "prueba-176"
    agent_name = "capturer/prueba-176"
    blob_subdir = "prueba_176"
    content_type = "application/json"

    def __init__(self, source_id: str, series: list[_Serie]) -> None:
        self.source_id = source_id
        self.series = series

    def preparar_ctx(self, conn: Any) -> None:
        return None

    def fetch(self, session: Any, entry: Any, opciones: dict[str, Any]) -> tuple:
        from datamaps_ingest.net import PoliteResponse

        resp = PoliteResponse(url=f"https://prueba.invalid/{uuid.uuid4()}", status=200,
                              content=uuid.uuid4().bytes, headers={})
        return resp.url, resp, None

    def parse(self, payload: Any, entry: Any) -> list[_Serie]:
        return self.series

    def admitir(self, serie: Any, entry: Any, ctx: Any) -> pipeline.Admision:
        return pipeline.PUBLICAR


class _SinCommit:
    """La conexión de la prueba para run_ingest: sus COMMIT no confirman nada (todo se revierte
    al final de la prueba) y su ROLLBACK vuelve al punto de guardado de antes de la carga."""

    def __init__(self, conn: Any) -> None:
        self._c = conn
        conn.execute("SAVEPOINT antes_de_cargar")

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        self._c.execute("ROLLBACK TO SAVEPOINT antes_de_cargar")

    def __getattr__(self, nombre: str) -> Any:
        return getattr(self._c, nombre)


def _entrada(s: Siembra, serie_externa: str, periodicidad: str) -> pipeline.CatalogEntry:
    return pipeline.CatalogEntry(source_id=s.fuente, serie_externa=serie_externa,
                                 indicador=s.indicador, nombre="prueba 176",
                                 periodicidad=periodicidad, unidad="u")


@con_bd
def test_bd_run_ingest_entidades_frecuencia_y_fecha(en_176, tmp_path: Path) -> None:
    """De punta a punta por run_ingest: la carga escribe la frecuencia, cada observación con su
    entidad (la del trigger: se comprueba fila a fila) y su fecha; con un código sin entidad,
    falla antes de escribir nada y lo lista."""
    conn = en_176
    s = _siembra(conn)
    series = [_Serie(f"{PREFIJO}.s{i}", n, c, [_Dato("2020-M01", 2020), _Dato("2020-M02", 2020)])
              for i, (n, c) in enumerate(_pares(s))]
    proxy = _SinCommit(conn)
    res = pipeline.run_ingest(proxy, None, _Fuente(s.fuente, series),
                              _entrada(s, f"{PREFIJO}.x", "mensual"), tmp_path,
                              bitacora=pipeline.RunLogger(conn))
    assert res.series_publicadas == len(series)
    assert res.observaciones == 2 * len(series)
    filas = conn.execute(
        "SELECT fs.frecuencia, fs.periodicidad, o.nivel, o.codigo_ine, o.entidad_id,"
        "       indicadores.resolver_entidad(o.nivel, o.codigo_ine), o.fecha::text, o.periodo"
        "  FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id"
        " WHERE fs.serie_externa LIKE %s", (f"{PREFIJO}.s%",)).fetchall()
    assert len(filas) == 2 * len(series)
    for frec, per, _n, _c, entidad, del_trigger, fecha, periodo in filas:
        assert (frec, per) == ("mensual", "mensual")
        assert entidad == del_trigger and entidad is not None
        assert fecha == f"2020-{periodo[-2:]}-01"
    # Con un código sin entidad, nada.
    malas = [*series, _Serie(f"{PREFIJO}.mala", "municipio", "99999", [_Dato("2020", 2020)]),
             _Serie(f"{PREFIJO}.mala2", "provincia", "QZ", [_Dato("2020", 2020)])]
    proxy = _SinCommit(conn)
    antes = conn.execute("SELECT count(*) FROM indicadores.observacion").fetchone()[0]
    with pytest.raises(pipeline.CodigosSinEntidadError) as e:
        pipeline.run_ingest(proxy, None, _Fuente(s.fuente, malas),
                            _entrada(s, f"{PREFIJO}.y", "anual"), tmp_path,
                            bitacora=pipeline.RunLogger(conn))
    assert e.value.sin_entidad == {"municipio": ["99999"], "provincia": ["QZ"]}
    assert f"{s.fuente}/{PREFIJO}.y: 2 código(s) de 2 nivel(es)" in str(e.value)
    assert "  municipio (ine_municipio; 1): '99999'" in str(e.value)
    assert conn.execute("SELECT count(*) FROM indicadores.observacion").fetchone()[0] == antes


# ── fechas-completar: la CLI, el recuento de toda la tabla, locks y concurrencia ─────


def test_la_cli_sale_con_error_si_quedan_nulas(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin BD: la CLI con el resultado doblado. Si quedan nulas, error (la 177 no pasaría);
    si no quedan, o en simulacro, sale bien."""
    from collections import Counter
    from contextlib import contextmanager

    from click.testing import CliRunner

    from datamaps_ingest import cli

    class _Conn:
        def rollback(self) -> None:
            return None

    @contextmanager
    def _conexion():
        yield _Conn()

    resultado: dict[str, fechas_completar.Resultado] = {}
    monkeypatch.setattr(cli, "connection", _conexion)
    monkeypatch.setattr(fechas_completar, "completar", lambda conn, **kw: resultado["r"])

    def correr(quedan: int, *args: str):
        resultado["r"] = fechas_completar.Resultado(
            rellenadas=5, convertibles=5, lotes=1, quedan=quedan,
            quedan_por_etiqueta=Counter({"2003-Q1": quedan} if quedan else {}))
        return CliRunner().invoke(cli.main, ["fechas-completar", *args])

    mal = correr(2)
    assert mal.exit_code == 1
    assert "quedan observaciones sin fecha: '2003-Q1' (2)" in mal.output
    bien = correr(0)
    assert bien.exit_code == 0, bien.output
    assert "Observaciones con fecha NULL en toda la tabla: 0" in bien.output
    assert correr(2, "--dry-run").exit_code == 0


@con_bd
def test_bd_fechas_completar_recuenta_toda_la_tabla(en_176) -> None:
    """El recuento final es de toda la tabla, no del rango ni del último lote: una etiqueta sin
    convertir en el primer lote y otra fuera del rango salen las dos."""
    conn = en_176
    s = _siembra(conn)
    periodos = ["2003-Q1", "1999", "2000", "2001", "2002", "2005-X"]
    with _sin_check(conn):
        for p in periodos:
            conn.execute(pipeline.OBSERVACION_SQL,
                         _fila(s, s.serie, "municipio", "99901", p, entidad=s.ent["muni"]))
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM indicadores.observacion WHERE serie_id = %s ORDER BY id", (s.serie,))]
    r = fechas_completar.completar(conn, confirmar=False, lote=2, desde_id=ids[0],
                                   hasta_id=ids[-2])
    assert r.lotes == 3 and r.rellenadas == 4
    assert r.quedan_por_etiqueta["2003-Q1"] >= 1   # en el primer lote
    assert r.quedan_por_etiqueta["2005-X"] >= 1    # fuera del rango recorrido
    assert r.quedan == conn.execute("SELECT count(*) FROM indicadores.observacion"
                                    " WHERE fecha IS NULL").fetchone()[0]


@pytest.fixture
def confirmado():
    """Filas sin fecha CONFIRMADAS (las de abajo usan varias conexiones), que se borran al acabar:
    una captura, una serie y tres observaciones «de antes» (el CHECK de la 176 se quita y vuelve
    NOT VALID en la misma transacción, como en una BD con datos de antes de la 176). Con la 177,
    la fecha vuelve a anulable con el CHECK NOT VALID (confirmado, como la 176) y al acabar se
    restablece: CHECK validado, NOT NULL y fuera el CHECK, como deja la 177. Si la pasada se corta
    (pytest matado) antes de deshacerlo, la siguiente lo deshace al empezar (`_sanear`)."""
    _sanear()
    with _conexion() as c:
        _solo_bd_desechable(c)
        if not _tiene_176(c):
            pytest.skip("la BD no tiene la 176")
        con_177 = _tiene_177(c)
        if con_177:
            c.execute("ALTER TABLE indicadores.observacion ALTER COLUMN fecha DROP NOT NULL")
            c.execute("ALTER TABLE indicadores.observacion ADD CONSTRAINT"
                      " observacion_fecha_no_nula CHECK (fecha IS NOT NULL) NOT VALID")
        fuente = c.execute("SELECT source_id FROM raw.raw_sources ORDER BY 1 LIMIT 1").fetchone()[0]
        indicador = c.execute("SELECT codigo FROM indicadores.indicador ORDER BY 1 LIMIT 1"
                              ).fetchone()[0]
        entidad = _entidad(c, CONFIRMADO, [])
        ent_uuid = c.execute("SELECT entity_id FROM geo.entidad WHERE id = %s",
                             (entidad,)).fetchone()[0]
        doc = c.execute("INSERT INTO raw.raw_documents (source_id, document_url, access_method)"
                        " VALUES (%s, %s, 'prueba') RETURNING id",
                        (fuente, f"https://prueba.invalid/{CONFIRMADO}/{uuid.uuid4()}")
                        ).fetchone()[0]
        captura = c.execute(
            "INSERT INTO raw.raw_snapshots (document_id, snapshot_hash, content_size_bytes,"
            " storage_uri, fetch_agent) VALUES (%s, %s, 0, 'prueba', 'prueba') RETURNING id",
            (doc, uuid.uuid4().hex * 2)).fetchone()[0]
        serie = c.execute(
            "INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
            " licencia, periodicidad) VALUES (%s, %s, %s, 'prueba 176', 'CC BY 4.0', 'anual')"
            " RETURNING id", (fuente, f"{CONFIRMADO}.{uuid.uuid4()}", indicador)).fetchone()[0]
        s = Siembra(fuente, indicador, captura, serie)
        with _sin_check(c):
            for p in ("1997", "1998", "1999"):
                c.execute(pipeline.OBSERVACION_SQL,
                          _fila(s, serie, "municipio", "QZ", p, entidad=entidad))
        ids = [r[0] for r in c.execute("SELECT id FROM indicadores.observacion"
                                       " WHERE serie_id = %s ORDER BY id", (serie,))]
        c.commit()
        try:
            yield {"serie": serie, "ids": ids}
        finally:
            c.rollback()
            c.execute("DELETE FROM indicadores.observacion WHERE serie_id = %s", (serie,))
            c.execute("DELETE FROM indicadores.fuente_serie WHERE id = %s", (serie,))
            c.execute("DELETE FROM raw.raw_snapshots WHERE id = %s", (captura,))
            c.execute("DELETE FROM raw.raw_documents WHERE id = %s", (doc,))
            c.execute("DELETE FROM geo.entidad WHERE id = %s", (entidad,))
            c.execute("DELETE FROM public.entities WHERE id = %s", (ent_uuid,))
            if con_177:
                _restablecer_177(c)
            c.commit()


def _conexion(options: str = "", **kw):
    """Una conexión más a la BD de prueba, siempre con lock_timeout (más las opciones dadas)."""
    import psycopg

    return psycopg.connect(DSN, options=f"-c lock_timeout={LOCK_TIMEOUT} {options}".strip(),
                           **kw)


@con_bd
def test_bd_fechas_completar_no_se_queda_en_la_cola_de_un_lock(confirmado) -> None:
    """Toda consulta lleva lock_timeout y pasa por el reintento: con un ACCESS EXCLUSIVE ajeno
    sobre observacion al empezar, a mitad (antes del siguiente lote) o antes del recuento, el
    comando no espera en la cola: reintenta y, agotados los intentos, para diciendo el
    --desde-id. Si el lock se suelta mientras reintenta, sigue y acaba. (statement_timeout de
    8 s de guarda: sin lock_timeout se quedaría esperando y saldría por ahí.)"""
    import threading

    ids = confirmado["ids"]
    kw = {"simulacro": True, "lote": 1, "desde_id": ids[0], "hasta_id": ids[-1],
          "recontar": False, "intentos": 3, "pausa": 0.1, "lock_timeout": "100ms"}
    a = _conexion(options="-c statement_timeout=8000")
    bloqueo = _conexion()
    try:
        def bloquear() -> None:
            bloqueo.execute("LOCK TABLE indicadores.observacion IN ACCESS EXCLUSIVE MODE")

        # Al empezar: los límites de la tabla.
        bloquear()
        t0 = time.monotonic()
        with pytest.raises(fechas_completar.TablaOcupadaError,
                           match=rf"límites de la tabla.*--desde-id {ids[0]}\."):
            fechas_completar.completar(a, **kw)
        assert time.monotonic() - t0 < 5
        bloqueo.rollback()
        # A mitad: tras el primer lote, antes del final del segundo.
        vistos: list[str] = []

        def tras_un_lote(texto: str) -> None:
            vistos.append(texto)
            if texto.startswith("lote 1:"):
                bloquear()

        with pytest.raises(fechas_completar.TablaOcupadaError,
                           match=rf"lote desde el id {ids[1]}.*relanza con --desde-id {ids[1]}\."):
            fechas_completar.completar(a, progreso=tras_un_lote, **kw)
        assert sum(t.startswith("lote ") and "reintento" in t for t in vistos) == 2
        bloqueo.rollback()
        # Antes del recuento final.
        def tras_el_ultimo(texto: str) -> None:
            if texto.startswith(f"lote {len(ids)}:"):
                bloquear()

        with pytest.raises(fechas_completar.TablaOcupadaError,
                           match=rf"recuento final.*--desde-id {ids[-1] + 1}\."):
            fechas_completar.completar(a, progreso=tras_el_ultimo, **{**kw, "recontar": True})
        bloqueo.rollback()
        # El lock se suelta mientras reintenta: sigue y acaba.
        bloquear()
        threading.Timer(0.5, bloqueo.rollback).start()
        r = fechas_completar.completar(a, **{**kw, "intentos": 40})
        assert (r.lotes, r.convertibles, r.rellenadas) == (len(ids), len(ids), 0)
    finally:
        bloqueo.rollback()
        bloqueo.close()
        a.close()


@con_bd
def test_bd_fechas_completar_no_pisa_una_fecha_puesta_entre_medias(confirmado) -> None:
    """Concurrencia: otra transacción pone la fecha de una fila del lote después de que el lote
    la haya seleccionado (sin fecha) y antes de que la actualice. El UPDATE espera su lock, la
    vuelve a mirar y la deja como la dejó la otra (`o.fecha IS NULL` en el UPDATE)."""
    import threading

    ids = confirmado["ids"]
    otra = _conexion()
    a = _conexion(options="-c statement_timeout=15000")
    try:
        otra.execute("UPDATE indicadores.observacion SET fecha = '1997-12-31' WHERE id = %s",
                     (ids[0],))  # sin confirmar: tiene el lock de la fila
        pid = a.info.backend_pid

        def confirmar_cuando_espere() -> None:
            # Confirma la otra cuando el UPDATE del lote ya espera su fila (ya la seleccionó).
            with _conexion(autocommit=True) as mira:
                for _ in range(300):
                    if mira.execute("SELECT wait_event_type = 'Lock' FROM pg_stat_activity"
                                    " WHERE pid = %s", (pid,)).fetchone()[0]:
                        break
                    time.sleep(0.05)
            otra.commit()

        hilo = threading.Thread(target=confirmar_cuando_espere)
        hilo.start()
        r = fechas_completar.completar(a, lote=10, desde_id=ids[0], hasta_id=ids[-1],
                                       recontar=False, lock_timeout="10s")
        hilo.join()
        assert r.convertibles == 3          # las tres estaban sin fecha al seleccionar
        assert r.rellenadas == 2            # la de la otra transacción, no
        assert [f for (f,) in a.execute(
            "SELECT fecha::text FROM indicadores.observacion WHERE id = ANY(%s) ORDER BY id",
            (ids,))] == ["1997-12-31", "1998-01-01", "1999-01-01"]
    finally:
        otra.rollback()
        otra.close()
        a.close()
