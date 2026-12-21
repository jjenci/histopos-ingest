"""Migración 178 (fase 5, I1): el Congreso en las tablas genéricas.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations` y
el código del cargador.

* `participacion` particionada por elección, con su partición por defecto, y
  `add_resultado_partition` crea las dos particiones;
* `eleccion.jurisdiccion_id` obligatoria y `candidatura.ambito_entidad_id` con su FK;
* las dos vistas solo con la rama genérica (sin 'ES-CD', geo.provincia ni escanos_congreso), con
  los tipos de antes fijados con casts; el down vuelve a las de la 158 y no toca lo que la 178 no
  creó (enmienda E.4);
* los locks de una vez, con NOWAIT y reintentos;
* `ingest-congreso` lleva la jurisdicción y llama a la sincronización antes del COMMIT.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. En el CI corren en el job `bd-desde-cero`,
sobre la BD que acaba de levantar `db/bootstrap.sh --ci` (ya en la 178; si la BD está en la 177,
aplican la 178 dentro de su transacción). Siembran una jurisdicción, dos provincias con su entidad
y una elección sintéticas en una transacción que se revierte: la sincronización (recuentos,
magnitud de la elección o la vigente, idempotencia, lo que se retira, la negativa con
circunscripciones de otro esquema), la paridad de las dos vistas con la rama del Congreso de la
158 y el down. Úsalas con una BD desechable (se saltan con más de 100.000 observaciones):

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_congreso_generico.py
"""

from __future__ import annotations

import inspect
import os
import re
import uuid
from pathlib import Path

import pytest

from datamaps_ingest import cli, congreso_es, load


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


UP = _migracion("178", "up")
DOWN = _migracion("178", "down")


def _vista(sql: str, nombre: str) -> str:
    """El CREATE OR REPLACE VIEW de `nombre`, en una línea, hasta su `;`."""
    plano = _plano(sql)
    inicio = plano.index(f"CREATE OR REPLACE VIEW elections.{nombre} AS")
    return plano[inicio: plano.index(";", inicio) + 1]


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_participacion_particionada_con_su_defecto_y_permiso() -> None:
    p = _plano(UP)
    assert "CREATE TABLE elections.participacion (" in p
    assert ") PARTITION BY LIST (eleccion_id);" in p
    assert "PRIMARY KEY (eleccion_id, entidad_id, vuelta, tier)" in p
    for col in ("censo", "votantes", "votos_validos", "votos_blancos", "votos_nulos"):
        assert f"{col} bigint CHECK ({col} >= 0)" in p
    assert "eleccion_id text NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE" in p
    assert "entidad_id bigint NOT NULL REFERENCES geo.entidad(id)" in p
    assert ("CREATE TABLE elections.participacion_default "
            "PARTITION OF elections.participacion DEFAULT;") in p
    assert "GRANT SELECT ON elections.participacion TO app_web;" in p


def test_add_resultado_partition_crea_las_dos_particiones() -> None:
    p = _plano(UP)
    f = p[p.index("CREATE OR REPLACE FUNCTION elections.add_resultado_partition"):]
    f = f[: f.index("$$;") + 3]
    assert "PARTITION OF elections.resultado" in f
    assert "PARTITION OF elections.participacion" in f


def test_jurisdiccion_obligatoria_y_ambito_como_entidad() -> None:
    p = _plano(UP)
    assert "ALTER TABLE elections.eleccion ALTER COLUMN jurisdiccion_id SET NOT NULL;" in p
    assert ("ALTER TABLE elections.candidatura ADD COLUMN ambito_entidad_id bigint "
            "REFERENCES geo.entidad(id);") in p
    # El relleno sale de las tablas de siempre, por el origen de la entidad.
    assert "('provincia', 'geo.provincia')" in p


def test_las_vistas_solo_leen_la_rama_generica_con_los_tipos_de_antes() -> None:
    rc = _vista(UP, "v_resultado_circunscripcion")
    rr = _vista(UP, "v_regla_circunscripcion")
    for v in (rc, rr):
        assert "UNION" not in v
        for literal in ("ES-CD", "geo.provincia", "escanos_congreso", "ine_provincia",
                        "v_resultado_provincia", "elections.escanos_circunscripcion"):
            assert literal not in v, literal
    # vuelta y tier eran integer (el UNION con los literales 1 de la rama del Congreso).
    assert "v.vuelta::integer AS vuelta" in rc and "v.tier::integer AS tier" in rc
    assert "v.votos::numeric AS votos" in rc and "v.escanos::bigint AS escanos" in rc


def test_el_down_vuelve_a_la_158_y_no_borra_lo_que_no_creo() -> None:
    d = _plano(DOWN)
    assert "el.jurisdiccion_id = 'ES-CD'" in _vista(DOWN, "v_resultado_circunscripcion")
    assert "WHERE e.jurisdiccion_id = 'ES-CD';" in _vista(DOWN, "v_regla_circunscripcion")
    assert "DROP FUNCTION elections.sincronizar_provincias_genericas(text);" in d
    assert "DROP TABLE elections.participacion;" in d
    assert "ALTER TABLE elections.candidatura DROP COLUMN ambito_entidad_id;" in d
    assert "ALTER TABLE elections.eleccion ALTER COLUMN jurisdiccion_id DROP NOT NULL;" in d
    # Solo las copias: circunscripciones ine_provincia de entidades de geo.provincia.
    assert "WHERE ci.esquema = 'ine_provincia'" in d
    for tabla in ("resultado_provincia", "censo_participacion", "escanos_circunscripcion",
                  "geo.provincia", "v_resultado_provincia"):
        patron = rf"(DELETE FROM|DROP \w+|ALTER \w+|TRUNCATE)\s+[\w.]*{tabla}\b"
        assert not re.search(patron, d), tabla


def test_los_locks_de_una_vez_sin_hacer_cola() -> None:
    for sql in (UP, DOWN):
        p = _plano(sql)
        assert "IN ACCESS EXCLUSIVE MODE NOWAIT;" in p
        assert "EXCEPTION WHEN lock_not_available THEN" in p
        assert "PERFORM set_config('lock_timeout', '20ms', true);" in p
        # Las vistas, sin LOCK TABLE (bloquearía también sus tablas).
        assert ("ALTER VIEW elections.v_resultado_circunscripcion "
                "ALTER COLUMN eleccion_id DROP DEFAULT;") in p
        assert not re.search(r"LOCK TABLE[^;]*v_re", p)
    # El orden de los locks en el up.
    p = _plano(UP)
    # Las FK de participacion, con SHARE ROW EXCLUSIVE tomado antes y sin cola; el ACCESS
    # EXCLUSIVE, después de lo lento (la tabla nueva y la copia) y antes de tocar eleccion,
    # candidatura y las vistas.
    sre = p.index("LOCK TABLE geo.entidad, elections.eleccion IN SHARE ROW EXCLUSIVE MODE NOWAIT;")
    ae = p.index("LOCK TABLE elections.eleccion, elections.candidatura "
                 "IN ACCESS EXCLUSIVE MODE NOWAIT;")
    copia = p.index("PERFORM elections.sincronizar_provincias_genericas(r.id);")
    assert sre < p.index("CREATE TABLE elections.participacion (") < copia < ae
    assert ae < p.index("ALTER TABLE elections.eleccion ALTER COLUMN jurisdiccion_id SET NOT NULL")
    assert ae < p.index("ALTER TABLE elections.candidatura ADD COLUMN")


def test_la_funcion_es_idempotente_y_se_niega_con_otro_esquema() -> None:
    p = _plano(UP)
    f = p[p.index("CREATE FUNCTION elections.sincronizar_provincias_genericas(p_eleccion text)"):]
    f = f[: f.index("$$;")]
    assert f.count("ON CONFLICT") == 3
    assert f.count("IS DISTINCT FROM") == 3
    assert "ya tiene circunscripciones de otro" in f
    # Sin particiones por elección para las copias (crear una cuesta ~0,4 s en el PC).
    assert "add_resultado_partition" not in f


def test_ingest_congreso_lleva_la_jurisdiccion_y_sincroniza_antes_del_commit() -> None:
    src = inspect.getsource(cli._run_ingest_congreso)
    assert "jurisdiccion_id=congreso_es.JURISDICCION" in src
    i_esc = src.index("load.upsert_escanos_circunscripcion(")
    i_sinc = src.index("load.sincronizar_provincias_genericas(conn, eleccion_id)")
    i_commit = src.index("conn.commit()")
    assert i_esc < i_sinc < i_commit
    assert congreso_es.JURISDICCION == "ES-CD"


def test_upsert_eleccion_escribe_la_jurisdiccion() -> None:
    log: list[tuple[str, tuple]] = []

    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def execute(self, sql, params=()):
            log.append((" ".join(sql.split()), params))

    class _Conn:
        def cursor(self):
            return _Cur()

    load.upsert_eleccion(_Conn(), "generales-2027-01-01", "generales", "2027-01-01", "G",
                         jurisdiccion_id="ES-CD")
    sql, params = log[0]
    assert "jurisdiccion_id = EXCLUDED.jurisdiccion_id" in sql
    assert params[4] == "ES-CD"
    with pytest.raises(TypeError):
        load.upsert_eleccion(_Conn(), "x", "generales", "2027-01-01", "G")  # type: ignore[call-arg]


def test_sincronizar_devuelve_los_recuentos() -> None:
    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def execute(self, sql, params=()):
            self.sql, self.params = sql, params

        def fetchone(self):
            return (52, 600, 52, 0)

    class _Conn:
        def cursor(self):
            return _Cur()

    assert load.sincronizar_provincias_genericas(_Conn(), "generales-2023-07-23") == {
        "circunscripciones": 52, "resultados": 600, "participaciones": 52, "retiradas": 0}


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")

#: Más observaciones que esto es una BD con datos de verdad (la del PC o la del VPS): estas
#: pruebas aplican la 178 o su down dentro de su transacción (ACCESS EXCLUSIVE sobre eleccion,
#: candidatura, resultado y las vistas), así que ahí no corren. Mismo umbral que la 176/177.
UMBRAL_BD_DESECHABLE = 100_000
JUR = "YY-PR"
ELEC = "prueba-178-a"
FECHA = "2031-05-04"


def _es_bd_con_datos(conn) -> bool:
    estimadas = conn.execute(
        "SELECT reltuples FROM pg_class WHERE oid = 'indicadores.observacion'::regclass"
    ).fetchone()[0]
    if estimadas is not None and estimadas > UMBRAL_BD_DESECHABLE:
        return True
    return conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT %s) x",
        (UMBRAL_BD_DESECHABLE + 1,)).fetchone()[0] > UMBRAL_BD_DESECHABLE


def _tiene_178(conn) -> bool:
    return conn.execute(
        "SELECT to_regclass('elections.participacion') IS NOT NULL").fetchone()[0]


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            if _es_bd_con_datos(c):
                pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): estas "
                            "pruebas aplican la 178 o su down en su transacción; solo en una BD "
                            "desechable")
            if not _tiene_178(c):
                c.execute(UP)
            yield c
        finally:
            c.rollback()


def _entidad(c, nombre: str, clase: str, origen: str | None = None,
             legacy: str | None = None) -> int:
    ent = str(uuid.uuid4())
    c.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    return c.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, clase, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, %s, %s, %s) RETURNING id",
        (ent, nombre, clase, origen, legacy)).fetchone()[0]


@pytest.fixture
def mundo(conn):
    """Una jurisdicción, dos provincias con su entidad y código, una elección con dos
    candidaturas, su resultado y censo por provincia, y la magnitud de una de las dos."""
    c = conn
    pais = _entidad(c, "Prueba 178 · país", "pais")
    c.execute("INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema, nombre_camara)"
              " VALUES (%s, %s, 'congreso', 'lista_pr', 'Cámara de prueba')", (JUR, pais))
    c.execute("INSERT INTO elections.regla_reparto (jurisdiccion_id, vigente_desde, metodo,"
              " umbral_pct, umbral_ambito, magnitud_origen)"
              " VALUES (%s, '1977-01-01', 'dhondt', 0.03, 'circunscripcion', 'fichero')", (JUR,))
    geom = "SRID=4326;MULTIPOLYGON(((0 0,0 1,1 1,0 0)))"
    ca = c.execute("INSERT INTO geo.comunidad_autonoma (codigo, nombre, geom)"
                   " VALUES ('Y9', 'Prueba 178 · región', %s) RETURNING id", (geom,)).fetchone()[0]
    prov: dict[str, tuple[int, int]] = {}
    for cod, magnitud in (("Y1", 3), ("Y2", 5)):
        pid = c.execute("INSERT INTO geo.provincia (codigo_ine, nombre, ca_id, escanos_congreso,"
                        " geom) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                        (cod, f"Prueba 178 · {cod}", ca, magnitud, geom)).fetchone()[0]
        eid = _entidad(c, f"Prueba 178 · {cod}", "division", "geo.provincia", str(pid))
        c.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)"
                  " VALUES (%s, 'ine_provincia', %s, true)", (eid, cod))
        prov[cod] = (pid, eid)
    c.execute("INSERT INTO elections.eleccion (id, tipo, fecha, denominacion, jurisdiccion_id)"
              " VALUES (%s, 'prueba178', %s, 'Prueba 178', %s)", (ELEC, FECHA, JUR))
    # Magnitud de la elección solo en Y1 (4, no los 3 de hoy); Y2 cae en la vigente (5).
    c.execute("INSERT INTO elections.escanos_circunscripcion (provincia_id, eleccion_tipo,"
              " valid_from, escanos) VALUES (%s, 'prueba178', %s, 4)", (prov["Y1"][0], FECHA))
    cand = []
    for sigla in ("PA178", "PB178"):
        pid = c.execute(
            "WITH s AS (SELECT nextval(pg_get_serial_sequence('elections.partido', 'id')) AS id)"
            " INSERT INTO elections.partido (id, sigla, nombre, jurisdiccion_id, canonico_id)"
            " SELECT s.id, %s, %s, %s, s.id FROM s RETURNING id", (sigla, sigla, JUR)).fetchone()[0]
        cand.append(c.execute(
            "INSERT INTO elections.candidatura (eleccion_id, partido_id, sigla_local)"
            " VALUES (%s, %s, %s) RETURNING id", (ELEC, pid, sigla)).fetchone()[0])
    for cod, votos in (("Y1", (100, 50)), ("Y2", (70, 90))):
        pid = prov[cod][0]
        for cid, v, e in zip(cand, votos, (2, 1) if cod == "Y1" else (2, 3), strict=True):
            c.execute("INSERT INTO elections.resultado_provincia VALUES (%s, %s, %s, %s, %s)",
                      (ELEC, pid, cid, v, e))
        c.execute("INSERT INTO elections.censo_participacion (eleccion_id, ambito_tipo,"
                  " ambito_ref_id, provincia_id, censo, votantes, votos_validos, votos_blancos,"
                  " votos_nulos) VALUES (%s, 'provincia', %s, %s, 300, 200, 160, 10, 5)",
                  (ELEC, pid, pid))
    return {"prov": prov, "cand": cand}


def _sinc(c) -> tuple[int, int, int, int]:
    return c.execute("SELECT * FROM elections.sincronizar_provincias_genericas(%s)",
                     (ELEC,)).fetchone()


#: La rama del Congreso de la 158 (v_resultado_circunscripcion), sin el filtro de jurisdicción.
RAMA_158 = """
SELECT rp.eleccion_id, e.id AS entidad_id, 1 AS vuelta, 1 AS tier, 'ine_provincia' AS esquema,
       p.codigo_ine::text AS codigo, p.nombre,
       COALESCE(ec.escanos, p.escanos_congreso) AS escanos_circunscripcion,
       rp.partido_id, rp.sigla, rp.nombre AS partido, rp.color_hex,
       rp.votos::numeric, rp.escanos
  FROM elections.v_resultado_provincia rp
  JOIN elections.eleccion el ON el.id = rp.eleccion_id
  JOIN geo.provincia p ON p.id = rp.provincia_id
  JOIN geo.entidad e ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = p.id::text
  LEFT JOIN elections.escanos_circunscripcion ec
    ON ec.provincia_id = p.id AND ec.eleccion_tipo = el.tipo
   AND ec.valid_from <= el.fecha AND (ec.valid_to IS NULL OR el.fecha < ec.valid_to)
 WHERE rp.eleccion_id = %(e)s
"""


@con_bd
def test_sincroniza_circunscripciones_resultado_y_participacion(conn, mundo) -> None:
    assert _sinc(conn) == (2, 4, 2, 0)
    circ = dict(conn.execute(
        "SELECT entidad_id, escanos FROM elections.circunscripcion WHERE eleccion_id = %s"
        " AND esquema = 'ine_provincia' AND tier = 1", (ELEC,)).fetchall())
    # La magnitud de la elección donde la hay; si no, la vigente de geo.provincia.
    assert circ == {mundo["prov"]["Y1"][1]: 4, mundo["prov"]["Y2"][1]: 5}
    part = conn.execute(
        "SELECT count(*), sum(censo), sum(votantes), sum(votos_validos), sum(votos_blancos),"
        " sum(votos_nulos) FROM elections.participacion WHERE eleccion_id = %s", (ELEC,)).fetchone()
    assert part == (2, 600, 400, 320, 20, 10)
    # En las particiones por defecto: la copia no crea particiones.
    for tabla, n in (("resultado", 4), ("participacion", 2)):
        assert conn.execute(f"SELECT count(*) FROM elections.{tabla}_default"
                            " WHERE eleccion_id = %s", (ELEC,)).fetchone()[0] == n
    # Idempotente: la segunda llamada no escribe nada.
    assert _sinc(conn) == (0, 0, 0, 0)


@con_bd
def test_retira_lo_que_ya_no_esta_y_sigue_los_cambios(conn, mundo) -> None:
    _sinc(conn)
    y1_pid, y1_ent = mundo["prov"]["Y1"]
    conn.execute("DELETE FROM elections.resultado_provincia WHERE eleccion_id = %s"
                 " AND provincia_id = %s AND candidatura_id = %s", (ELEC, y1_pid, mundo["cand"][1]))
    conn.execute("UPDATE elections.resultado_provincia SET votos = 101 WHERE eleccion_id = %s"
                 " AND provincia_id = %s", (ELEC, y1_pid))
    conn.execute("UPDATE elections.escanos_circunscripcion SET escanos = 6"
                 " WHERE eleccion_tipo = 'prueba178' AND provincia_id = %s", (y1_pid,))
    assert _sinc(conn) == (1, 1, 0, 1)
    assert conn.execute("SELECT votos FROM elections.resultado WHERE eleccion_id = %s"
                        " AND entidad_id = %s", (ELEC, y1_ent)).fetchall() == [(101,)]
    # Una provincia que se queda sin nada sale entera de la copia.
    y2_pid, y2_ent = mundo["prov"]["Y2"]
    conn.execute("DELETE FROM elections.resultado_provincia WHERE provincia_id = %s", (y2_pid,))
    conn.execute("DELETE FROM elections.censo_participacion WHERE provincia_id = %s", (y2_pid,))
    assert _sinc(conn) == (0, 0, 0, 4)  # 2 resultados, 1 participación, 1 circunscripción
    assert conn.execute("SELECT count(*) FROM elections.circunscripcion WHERE entidad_id = %s",
                        (y2_ent,)).fetchone()[0] == 0


@con_bd
def test_se_niega_con_circunscripciones_de_otro_esquema(conn, mundo) -> None:
    import psycopg

    conn.execute("INSERT INTO elections.circunscripcion (eleccion_id, entidad_id, tier, escanos,"
                 " esquema) VALUES (%s, %s, 1, 4, 'es_senado_circ')",
                 (ELEC, mundo["prov"]["Y1"][1]))
    with pytest.raises(psycopg.errors.RaiseException, match="otro esquema"):
        _sinc(conn)


@con_bd
def test_las_vistas_dan_lo_que_daba_la_rama_del_congreso(conn, mundo) -> None:
    _sinc(conn)
    columnas = ("eleccion_id, entidad_id, vuelta, tier, esquema, codigo, nombre, "
                "escanos_circunscripcion, partido_id, sigla, partido, color_hex, votos, escanos")
    nueva = conn.execute(f"SELECT {columnas} FROM elections.v_resultado_circunscripcion"
                         " WHERE eleccion_id = %s ORDER BY 2, 9", (ELEC,)).fetchall()
    vieja = conn.execute(f"SELECT * FROM ({RAMA_158}) x ORDER BY 2, 9", {"e": ELEC}).fetchall()
    assert nueva == vieja and len(nueva) == 4
    regla = conn.execute(
        "SELECT entidad_id, tier, escanos, metodo, umbral_pct, umbral_ambito, umbral_base,"
        " magnitud_origen, votos_por_elector, jurisdiccion_id"
        " FROM elections.v_regla_circunscripcion WHERE eleccion_id = %s ORDER BY 1",
        (ELEC,)).fetchall()
    ents = sorted(e for _, e in mundo["prov"].values())
    assert [r[0] for r in regla] == ents
    assert {(r[1], r[3], float(r[4]), r[5], r[6], r[7], r[8], r[9]) for r in regla} == {
        (1, "dhondt", 0.03, "circunscripcion", "validos", "fichero", None, JUR)}
    # Los tipos de la vista, los de la 158.
    tipos = conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns"
        " WHERE table_schema = 'elections' AND table_name = 'v_resultado_circunscripcion'"
        " ORDER BY ordinal_position").fetchall()
    assert tipos == [
        ("eleccion_id", "text"), ("entidad_id", "bigint"), ("vuelta", "integer"),
        ("tier", "integer"), ("esquema", "text"), ("codigo", "text"), ("nombre", "text"),
        ("escanos_circunscripcion", "smallint"), ("partido_id", "integer"), ("sigla", "text"),
        ("partido", "text"), ("color_hex", "character"), ("votos", "numeric"),
        ("escanos", "bigint")]


@con_bd
def test_app_web_lee_la_participacion(conn, mundo) -> None:
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'app_web'").fetchone():
        pytest.skip("sin el rol app_web")
    assert conn.execute("SELECT has_table_privilege('app_web', 'elections.participacion',"
                        " 'SELECT')").fetchone()[0]


@con_bd
def test_el_down_quita_las_copias_y_deja_lo_demas(conn, mundo) -> None:
    _sinc(conn)
    antes = conn.execute("SELECT count(*), sum(votos) FROM elections.resultado_provincia"
                         " WHERE eleccion_id = %s", (ELEC,)).fetchone()
    # En una BD ya en una migración posterior (la 179 lee participacion), primero sus downs, de
    # la última hacia atrás, en la misma transacción.
    version = conn.execute("SELECT version FROM schema_migrations").fetchone()[0]
    for posterior in range(version, 178, -1):
        conn.execute(_migracion(str(posterior), "down"))
    conn.execute(DOWN)
    assert not _tiene_178(conn)
    assert conn.execute("SELECT count(*) FROM elections.circunscripcion WHERE eleccion_id = %s",
                        (ELEC,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM elections.resultado WHERE eleccion_id = %s",
                        (ELEC,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*), sum(votos) FROM elections.resultado_provincia"
                        " WHERE eleccion_id = %s", (ELEC,)).fetchone() == antes
    assert "'ES-CD'" in conn.execute(
        "SELECT pg_get_viewdef('elections.v_resultado_circunscripcion')").fetchone()[0]
    assert conn.execute("SELECT attnotnull FROM pg_attribute WHERE attrelid ="
                        " 'elections.eleccion'::regclass AND attname = 'jurisdiccion_id'"
                        ).fetchone()[0] is False
