"""Migración 179 (fase 5, I2): resultado y participación por entidad.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`.

* solo DDL aditivo: crea tres vistas y dos funciones, sin tocar nada que exista;
* sin literales de país, jurisdicción, nivel ni esquema (ni `origen_modelo`/`codigo_legacy`);
* las funciones son SQL de una sentencia, STABLE, sin STRICT ni SET (el planificador las
  despliega dentro de la consulta que las llama);
* nada ordena salvo los `LIMIT 1` de v_eleccion_niveles, con desempate;
* GRANT a app_web; el down borra solo lo que crea.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. En el CI corren en el job `bd-desde-cero`,
sobre la BD que acaba de levantar `db/bootstrap.sh --ci` (si está en la 178, aplican la 179 dentro
de su transacción). Siembran una jurisdicción y dos elecciones sintéticas con datos en todos los
niveles (una provincia circunscripción con copia en resultado_provincia, otra que no lo es, un
municipio, una sección con dos mesas, un partido fundido en su canónico) en una transacción que
se revierte. Úsalas con una BD desechable (se saltan con más de 100.000 observaciones):

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_resultado_por_entidad.py

La paridad con las consultas de hoy de la app (provincias, municipios de España, secciones de la
provincia 28 y del municipio 28079, mesas de una sección; 2023 y 2019-11) y los presupuestos de
tiempo se midieron con los datos reales en la BD del PC, dentro de BEGIN … ROLLBACK (informe del
paso I2 de la fase 5).
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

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


UP = _migracion("179", "up")
DOWN = _migracion("179", "down")
VISTAS = ("v_resultado_entidad", "v_participacion_entidad", "v_eleccion_niveles")
FIRMA = "(text, bigint[], integer, integer)"
FUNCIONES = ("resultado_de", "participacion_de")


def _sentencias(sql: str) -> list[str]:
    """Las sentencias de primer nivel (fuera de $$ … $$ y de las cadenas)."""
    plano = _plano(sql)
    fuera = re.sub(r"\$\$.*?\$\$", "$$", plano)
    fuera = re.sub(r"'(?:[^']|'')*'", "''", fuera)
    return [s.strip() for s in fuera.split(";") if s.strip()]


def _funcion(nombre: str) -> str:
    p = _plano(UP)
    inicio = p.index(f"CREATE FUNCTION elections.{nombre}(")
    return p[inicio: p.index("$$;", inicio) + 3]


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_solo_crea_objetos_nuevos() -> None:
    verbos = {" ".join(s.split()[:2]) for s in _sentencias(UP)}
    assert verbos <= {"CREATE VIEW", "CREATE FUNCTION", "COMMENT ON", "GRANT SELECT",
                      "GRANT EXECUTE"}, verbos
    for prohibido in ("CREATE OR REPLACE", "ALTER ", "DROP ", "INSERT ", "UPDATE ", "DELETE ",
                      "TRUNCATE", "CREATE INDEX", "LOCK TABLE"):
        assert prohibido not in _plano(UP), prohibido
    p = _plano(UP)
    for v in VISTAS:
        assert f"CREATE VIEW elections.{v} AS" in p
    for f in FUNCIONES:
        assert f"CREATE FUNCTION elections.{f}(p_eleccion text, p_entidades bigint[], " \
               "p_vuelta integer DEFAULT 1, p_tier integer DEFAULT 1)" in p


def test_sin_literales_de_pais_jurisdiccion_ni_nivel() -> None:
    # Sin comentarios: el código. Los únicos literales son los nombres de las tablas que se leen
    # (columna `origen`) y 'circunscripcion', el nivel cuando el esquema no casa (plan § 2).
    p = _plano(UP)
    literales = set(re.findall(r"'((?:[^']|'')*)'", p))
    permitidos = {"circunscripcion", "elections.resultado", "elections.resultado_provincia",
                  "elections.resultado_municipio", "elections.resultado_mesa",
                  "elections.participacion", "elections.censo_participacion",
                  "elections.censo_mesa"}
    cuerpo_comentarios = re.findall(r"COMMENT ON [^;]*?IS ((?:'(?:[^']|'')*' ?)+);", p)
    en_comentarios = {x for c in cuerpo_comentarios for x in re.findall(r"'((?:[^']|'')*)'", c)}
    assert literales - en_comentarios <= permitidos, literales - en_comentarios - permitidos
    for prohibido in ("ES-CD", "ESP", "ine_", "origen_modelo", "codigo_legacy", "'geo."):
        assert prohibido not in re.sub(r"COMMENT ON [^;]*;", "", p), prohibido


def test_las_funciones_se_despliegan_en_quien_las_llama() -> None:
    for nombre, vista in zip(FUNCIONES, VISTAS[:2], strict=True):
        f = _funcion(nombre)
        assert "LANGUAGE sql STABLE PARALLEL SAFE" in f
        for prohibido in ("STRICT", "SECURITY DEFINER", " SET ", "VOLATILE", "ORDER BY"):
            assert prohibido not in f.split("$$")[0] + f.split("$$")[2], prohibido
        cuerpo = f.split("$$")[1]
        assert cuerpo.count("SELECT") == 1 and ";" not in cuerpo
        assert f"FROM elections.{vista} v" in cuerpo
        for cond in ("v.eleccion_id = p_eleccion", "v.entidad_id = ANY (p_entidades)",
                     "v.vuelta = p_vuelta", "v.tier = p_tier"):
            assert cond in cuerpo
    assert ("RETURNS TABLE (entidad_id bigint, candidatura_id integer, partido_id integer, "
            "votos bigint, escanos integer)") in _funcion("resultado_de")
    assert ("RETURNS TABLE (entidad_id bigint, censo bigint, votantes bigint, "
            "votos_validos bigint, votos_blancos bigint, votos_nulos bigint)"
            ) in _funcion("participacion_de")


def test_nada_ordena_salvo_los_limit_1_con_desempate() -> None:
    p = _plano(UP)
    ordenes = re.findall(r"ORDER BY ([^)]*?) LIMIT 1", p)
    assert len(ordenes) == p.count("ORDER BY") == 5
    assert set(ordenes) == {"ne.prioridad, ne.nivel"}


def test_la_generica_manda_y_el_partido_es_el_canonico() -> None:
    for vista, generica in (("v_resultado_entidad", "elections.resultado g"),
                            ("v_participacion_entidad", "elections.participacion g")):
        p = _plano(UP)
        v = p[p.index(f"CREATE VIEW elections.{vista} AS"):]
        v = v[: v.index(";")]
        # Cuatro ramas de tablas españolas, cada una con la genérica por delante.
        assert v.count("UNION ALL") == 4
        assert v.count(f"NOT EXISTS (SELECT 1 FROM {generica}") == 4
        assert v.count("AND g.vuelta = 1 AND g.tier = 1") == 4
        # La entidad de un territorio, por su uuid.
        assert v.count("ON e.entity_id = t.entity_id") == 4
    r = _plano(UP)
    r = r[r.index("CREATE VIEW elections.v_resultado_entidad AS"):]
    r = r[: r.index(";")]
    assert r.count("COALESCE(pa.canonico_id, pa.id)") == 5


def test_permisos_y_down() -> None:
    p = _plano(UP)
    assert ("GRANT SELECT ON elections.v_resultado_entidad, elections.v_participacion_entidad, "
            "elections.v_eleccion_niveles TO app_web;") in p
    assert (f"GRANT EXECUTE ON FUNCTION elections.resultado_de{FIRMA}, "
            f"elections.participacion_de{FIRMA} TO app_web;") in p
    d = _sentencias(DOWN)
    assert d == [f"DROP FUNCTION elections.participacion_de{FIRMA}",
                 f"DROP FUNCTION elections.resultado_de{FIRMA}",
                 "DROP VIEW elections.v_eleccion_niveles",
                 "DROP VIEW elections.v_participacion_entidad",
                 "DROP VIEW elections.v_resultado_entidad"]


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")

#: Más observaciones que esto es una BD con datos de verdad (la del PC o la del VPS): estas pruebas
#: siembran filas (y aplican la 179 o su down) en su transacción; ahí no corren.
UMBRAL_BD_DESECHABLE = 100_000
JUR = "YY-PE"
ELEC = "prueba-179-a"
ELEC2 = "prueba-179-b"
FECHA = "2031-06-08"


def _es_bd_con_datos(conn) -> bool:
    estimadas = conn.execute(
        "SELECT reltuples FROM pg_class WHERE oid = 'indicadores.observacion'::regclass"
    ).fetchone()[0]
    if estimadas is not None and estimadas > UMBRAL_BD_DESECHABLE:
        return True
    return conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT %s) x",
        (UMBRAL_BD_DESECHABLE + 1,)).fetchone()[0] > UMBRAL_BD_DESECHABLE


def _tiene_179(conn) -> bool:
    return conn.execute(
        "SELECT to_regclass('elections.v_resultado_entidad') IS NOT NULL").fetchone()[0]


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            if _es_bd_con_datos(c):
                pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): estas "
                            "pruebas siembran filas en su transacción; solo en una BD desechable")
            if not _tiene_179(c):
                c.execute(UP)
            yield c
        finally:
            c.rollback()


GEOM = "SRID=4326;MULTIPOLYGON(((0 0,0 1,1 1,0 0)))"


def _entidad_de(c, tabla: str, legacy_id: int, esquema: str, codigo: str) -> int:
    """La entidad de un territorio como la deja la sincronización del modelo único: el mismo
    entity_id que su fila, origen_modelo = la tabla, codigo_legacy = su id, y su código."""
    eid = c.execute(
        f"INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        f" SELECT t.entity_id, 'territorio', 'Prueba 179 · ' || %s, %s, t.id::text"
        f"   FROM {tabla} t WHERE t.id = %s RETURNING id",
        (codigo, tabla, legacy_id)).fetchone()[0]
    c.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)"
              " VALUES (%s, %s, %s, true)", (eid, esquema, codigo))
    return eid


@pytest.fixture
def mundo(conn):
    """Una jurisdicción y dos elecciones con datos en todos los niveles.

    ELEC (el Congreso): P1 es circunscripción (resultado y participacion genéricos, con una copia
    DISTINTA en resultado_provincia y censo_participacion, que no debe salir) y tiene vuelta 2;
    P2 no lo es (resultado_provincia, con escaños, y censo_participacion); M1 municipio; S1 sección
    con dos mesas ME1 y ME2; ME0, mesa sin sección. Tres candidaturas: cA (PA), cB (PB, fundido en
    PA) y cC (PC).
    ELEC2 (como el Senado): una circunscripción de un esquema que no es nivel del catálogo, sobre
    P2, y resultado_provincia de P1.
    """
    c = conn
    ent_pais = str(uuid.uuid4())
    c.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')",
              (ent_pais,))
    pais = c.execute("INSERT INTO geo.entidad (entity_id, tipo, nombre, clase)"
                     " VALUES (%s, 'territorio', 'Prueba 179 · país', 'pais') RETURNING id",
                     (ent_pais,)).fetchone()[0]
    c.execute("INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema, nombre_camara)"
              " VALUES (%s, %s, 'congreso', 'lista_pr', 'Cámara de prueba')", (JUR, pais))
    ca = c.execute("INSERT INTO geo.comunidad_autonoma (codigo, nombre, geom)"
                   " VALUES ('Y8', 'Prueba 179 · región', %s) RETURNING id", (GEOM,)).fetchone()[0]
    leg: dict[str, int] = {}
    ent: dict[str, int] = {}
    for cod in ("Y3", "Y4"):
        leg[cod] = c.execute("INSERT INTO geo.provincia (codigo_ine, nombre, ca_id, geom)"
                             " VALUES (%s, %s, %s, %s) RETURNING id",
                             (cod, f"Prueba 179 · {cod}", ca, GEOM)).fetchone()[0]
        ent[cod] = _entidad_de(c, "geo.provincia", leg[cod], "ine_provincia", cod)
    leg["M1"] = c.execute("INSERT INTO geo.municipio (codigo_ine, nombre, provincia_id, geom)"
                          " VALUES ('Y3901', 'Prueba 179 · M1', %s, %s) RETURNING id",
                          (leg["Y3"], GEOM)).fetchone()[0]
    ent["M1"] = _entidad_de(c, "geo.municipio", leg["M1"], "ine_municipio", "Y3901")
    leg["S1"] = c.execute("INSERT INTO geo.seccion_censal (codigo_ine, municipio_id)"
                          " VALUES ('Y390101001', %s) RETURNING id", (leg["M1"],)).fetchone()[0]
    ent["S1"] = _entidad_de(c, "geo.seccion_censal", leg["S1"], "ine_seccion", "Y390101001")
    for mesa, seccion in (("ME1", leg["S1"]), ("ME2", leg["S1"]), ("ME0", None)):
        cod = f"Y390101001{mesa}"
        leg[mesa] = c.execute("INSERT INTO geo.mesa_electoral (codigo_ine, municipio_id,"
                              " seccion_id) VALUES (%s, %s, %s) RETURNING id",
                              (cod, leg["M1"], seccion)).fetchone()[0]
        ent[mesa] = _entidad_de(c, "geo.mesa_electoral", leg[mesa], "ine_mesa", cod)
    for e in (ELEC, ELEC2):
        c.execute("INSERT INTO elections.eleccion (id, tipo, fecha, denominacion, jurisdiccion_id)"
                  " VALUES (%s, 'prueba179', %s, 'Prueba 179', %s)", (e, FECHA, JUR))
    par: dict[str, int] = {}
    for sigla, canonico in (("PA179", None), ("PB179", "PA179"), ("PC179", None)):
        par[sigla] = c.execute(
            "WITH s AS (SELECT nextval(pg_get_serial_sequence('elections.partido', 'id')) AS id)"
            " INSERT INTO elections.partido (id, sigla, nombre, jurisdiccion_id, canonico_id)"
            " SELECT s.id, %s, %s, %s, COALESCE(%s, s.id) FROM s RETURNING id",
            (sigla, sigla, JUR, par.get(canonico or ""))).fetchone()[0]
    cand: dict[tuple[str, str], int] = {}
    for e in (ELEC, ELEC2):
        for clave, sigla in (("cA", "PA179"), ("cB", "PB179"), ("cC", "PC179")):
            cand[(e, clave)] = c.execute(
                "INSERT INTO elections.candidatura (eleccion_id, partido_id, sigla_local)"
                " VALUES (%s, %s, %s) RETURNING id", (e, par[sigla], sigla)).fetchone()[0]

    def k(clave: str, e: str = ELEC) -> int:
        return cand[(e, clave)]

    # ── ELEC: P1 (Y3) circunscripción ──
    c.execute("INSERT INTO elections.circunscripcion (eleccion_id, entidad_id, tier, escanos,"
              " esquema) VALUES (%s, %s, 1, 3, 'ine_provincia')", (ELEC, ent["Y3"]))
    for clave, votos, escanos, vuelta in (("cA", 100, 2, 1), ("cB", 50, 1, 1), ("cC", 10, 0, 1),
                                          ("cA", 80, None, 2)):
        c.execute("INSERT INTO elections.resultado (eleccion_id, entidad_id, candidatura_id, votos,"
                  " escanos, vuelta, tier) VALUES (%s, %s, %s, %s, %s, %s, 1)",
                  (ELEC, ent["Y3"], k(clave), votos, escanos, vuelta))
    c.execute("INSERT INTO elections.participacion (eleccion_id, entidad_id, vuelta, tier, censo,"
              " votantes, votos_validos, votos_blancos, votos_nulos)"
              " VALUES (%s, %s, 1, 1, 300, 200, 160, 10, 5)", (ELEC, ent["Y3"]))
    # Copia distinta en las tablas españolas: la genérica manda.
    c.execute("INSERT INTO elections.resultado_provincia VALUES (%s, %s, %s, 999, 3)",
              (ELEC, leg["Y3"], k("cA")))
    # P2 (Y4) no es circunscripción de ELEC.
    for clave, votos, escanos in (("cA", 70, 2), ("cB", 90, 3)):
        c.execute("INSERT INTO elections.resultado_provincia VALUES (%s, %s, %s, %s, %s)",
                  (ELEC, leg["Y4"], k(clave), votos, escanos))
    for prov, datos in (("Y3", (999, 999, 999, 9, 9)), ("Y4", (400, 300, 290, 4, 6))):
        c.execute("INSERT INTO elections.censo_participacion (eleccion_id, ambito_tipo,"
                  " ambito_ref_id, provincia_id, censo, votantes, votos_validos, votos_blancos,"
                  " votos_nulos) VALUES (%s, 'provincia', %s, %s, %s, %s, %s, %s, %s)",
                  (ELEC, leg[prov], leg[prov], *datos))
    for clave, votos in (("cA", 40), ("cB", 20), ("cC", 5)):
        c.execute("INSERT INTO elections.resultado_municipio VALUES (%s, %s, %s, %s)",
                  (ELEC, leg["M1"], k(clave), votos))
    c.execute("INSERT INTO elections.censo_participacion (eleccion_id, ambito_tipo, ambito_ref_id,"
              " municipio_id, censo, votantes, votos_validos, votos_blancos, votos_nulos)"
              " VALUES (%s, 'municipio', %s, %s, 120, 80, 70, 2, 3)", (ELEC, leg["M1"], leg["M1"]))
    for mesa, filas, censo in (("ME1", (("cA", 10), ("cB", 5)), (50, 30, 28, 1, 1)),
                               ("ME2", (("cA", 7), ("cC", 3)), (40, 20, 19, 0, 1)),
                               ("ME0", (("cA", 4),), (10, 5, 4, 0, 1))):
        for clave, votos in filas:
            c.execute("INSERT INTO elections.resultado_mesa VALUES (%s, %s, %s, %s)",
                      (ELEC, leg[mesa], k(clave), votos))
        c.execute("INSERT INTO elections.censo_mesa (eleccion_id, mesa_id, censo, votantes,"
                  " votos_validos, votos_blancos, votos_nulos)"
                  " VALUES (%s, %s, %s, %s, %s, %s, %s)", (ELEC, leg[mesa], *censo))

    # ── ELEC2: circunscripción de otro esquema sobre P2; P1 solo en resultado_provincia ──
    c.execute("INSERT INTO elections.circunscripcion (eleccion_id, entidad_id, tier, escanos,"
              " esquema) VALUES (%s, %s, 1, 2, 'yy_circ_prueba_179')", (ELEC2, ent["Y4"]))
    c.execute("INSERT INTO elections.resultado (eleccion_id, entidad_id, candidatura_id, votos,"
              " escanos) VALUES (%s, %s, %s, 33, 2)", (ELEC2, ent["Y4"], k("cA", ELEC2)))
    c.execute("INSERT INTO elections.resultado_provincia VALUES (%s, %s, %s, 21, 0)",
              (ELEC2, leg["Y3"], k("cC", ELEC2)))
    return {"ent": ent, "par": par, "cand": cand}


def _res(c, eleccion: str, ents: list[int], *args: int) -> dict[int, set[tuple]]:
    filas = c.execute("SELECT * FROM elections.resultado_de(%s, %s" + ", %s" * len(args) + ")",
                      (eleccion, ents, *args)).fetchall()
    out: dict[int, set[tuple]] = {}
    for entidad, candidatura, partido, votos, escanos in filas:
        out.setdefault(entidad, set()).add((candidatura, partido, votos, escanos))
    return out


@con_bd
def test_resultado_por_nivel(conn, mundo) -> None:
    ent, par, cand = mundo["ent"], mundo["par"], mundo["cand"]
    pa, pc = par["PA179"], par["PC179"]
    a, b, cc = (cand[(ELEC, x)] for x in ("cA", "cB", "cC"))
    todas = [ent[x] for x in ("Y3", "Y4", "M1", "S1", "ME1", "ME2", "ME0")]
    # Un id que no existe y uno repetido no cambian nada.
    r = _res(conn, ELEC, [*todas, ent["Y3"], -1])
    assert r == {
        # La genérica manda (no los 999 de resultado_provincia); PB sale como su canónico PA.
        ent["Y3"]: {(a, pa, 100, 2), (b, pa, 50, 1), (cc, pc, 10, 0)},
        # La provincia que no es circunscripción, de resultado_provincia, con sus escaños.
        ent["Y4"]: {(a, pa, 70, 2), (b, pa, 90, 3)},
        ent["M1"]: {(a, pa, 40, None), (b, pa, 20, None), (cc, pc, 5, None)},
        # La sección es la suma de SUS mesas (no de ME0).
        ent["S1"]: {(a, pa, 17, None), (b, pa, 5, None), (cc, pc, 3, None)},
        ent["ME1"]: {(a, pa, 10, None), (b, pa, 5, None)},
        ent["ME2"]: {(a, pa, 7, None), (cc, pc, 3, None)},
        ent["ME0"]: {(a, pa, 4, None)},
    }
    # Vuelta 2: solo la genérica (las tablas españolas son de vuelta 1 y tier 1).
    assert _res(conn, ELEC, todas, 2) == {ent["Y3"]: {(a, pa, 80, None)}}
    assert _res(conn, ELEC, todas, 1, 2) == {}
    assert _res(conn, ELEC, []) == {}
    # ELEC2: la circunscripción de otro esquema y la provincia que no lo es.
    assert _res(conn, ELEC2, [ent["Y3"], ent["Y4"], ent["M1"]]) == {
        ent["Y4"]: {(cand[(ELEC2, "cA")], pa, 33, 2)},
        ent["Y3"]: {(cand[(ELEC2, "cC")], pc, 21, 0)},
    }


@con_bd
def test_participacion_por_nivel(conn, mundo) -> None:
    ent = mundo["ent"]
    todas = [ent[x] for x in ("Y3", "Y4", "M1", "S1", "ME1", "ME2", "ME0")]
    filas = conn.execute("SELECT * FROM elections.participacion_de(%s, %s)",
                         (ELEC, [*todas, -1])).fetchall()
    assert {f[0]: f[1:] for f in filas} == {
        ent["Y3"]: (300, 200, 160, 10, 5),
        ent["Y4"]: (400, 300, 290, 4, 6),
        ent["M1"]: (120, 80, 70, 2, 3),
        ent["S1"]: (90, 50, 47, 1, 2),
        ent["ME1"]: (50, 30, 28, 1, 1),
        ent["ME2"]: (40, 20, 19, 0, 1),
        ent["ME0"]: (10, 5, 4, 0, 1),
    }
    assert len(filas) == 7
    assert conn.execute("SELECT count(*) FROM elections.participacion_de(%s, %s, 2)",
                        (ELEC, todas)).fetchone()[0] == 0


@con_bd
def test_las_vistas_y_su_origen(conn, mundo) -> None:
    ent = mundo["ent"]
    origen = dict(conn.execute(
        "SELECT entidad_id, string_agg(DISTINCT origen, ',') FROM elections.v_resultado_entidad"
        " WHERE eleccion_id = %s AND vuelta = 1 GROUP BY 1", (ELEC,)).fetchall())
    assert origen == {
        ent["Y3"]: "elections.resultado", ent["Y4"]: "elections.resultado_provincia",
        ent["M1"]: "elections.resultado_municipio", ent["S1"]: "elections.resultado_mesa",
        ent["ME1"]: "elections.resultado_mesa", ent["ME2"]: "elections.resultado_mesa",
        ent["ME0"]: "elections.resultado_mesa"}
    origen = dict(conn.execute(
        "SELECT entidad_id, origen FROM elections.v_participacion_entidad WHERE eleccion_id = %s",
        (ELEC,)).fetchall())
    assert origen[ent["Y3"]] == "elections.participacion"
    assert origen[ent["Y4"]] == origen[ent["M1"]] == "elections.censo_participacion"
    assert origen[ent["S1"]] == origen[ent["ME1"]] == "elections.censo_mesa"
    tipos = conn.execute(
        "SELECT table_name,"
        " string_agg(column_name || ':' || data_type, ',' ORDER BY ordinal_position)"
        " FROM information_schema.columns WHERE table_schema = 'elections'"
        " AND table_name IN ('v_resultado_entidad', 'v_participacion_entidad',"
        " 'v_eleccion_niveles')"
        " GROUP BY 1").fetchall()
    assert dict(tipos) == {
        "v_resultado_entidad": "eleccion_id:text,entidad_id:bigint,vuelta:smallint,tier:smallint,"
                               "candidatura_id:integer,partido_id:integer,votos:bigint,"
                               "escanos:integer,origen:text",
        "v_participacion_entidad": "eleccion_id:text,entidad_id:bigint,vuelta:smallint,"
                                   "tier:smallint,censo:bigint,votantes:bigint,"
                                   "votos_validos:bigint,votos_blancos:bigint,"
                                   "votos_nulos:bigint,origen:text",
        "v_eleccion_niveles": "eleccion_id:text,nivel:text,esquema:text,tier:smallint,"
                              "circunscripcion:boolean,origen:text,agregada:boolean,"
                              "prioridad:smallint",
    }


@con_bd
def test_niveles_de_cada_eleccion(conn, mundo) -> None:
    def niveles(e: str) -> set[tuple]:
        return set(conn.execute(
            "SELECT nivel, esquema, tier, circunscripcion, origen, agregada"
            " FROM elections.v_eleccion_niveles WHERE eleccion_id = %s", (e,)).fetchall())

    # El Congreso: la provincia una vez, como circunscripción; el desglose debajo.
    assert niveles(ELEC) == {
        ("provincia", "ine_provincia", 1, True, "elections.resultado", False),
        ("municipio", "ine_municipio", 1, False, "elections.resultado_municipio", False),
        ("seccion", "ine_seccion", 1, False, "elections.resultado_mesa", True),
        ("mesa", "ine_mesa", 1, False, "elections.resultado_mesa", False),
    }
    # Un esquema que no es nivel del catálogo es 'circunscripcion'; la provincia sigue de desglose.
    assert niveles(ELEC2) == {
        ("circunscripcion", "yy_circ_prueba_179", 1, True, "elections.resultado", False),
        ("provincia", "ine_provincia", 1, False, "elections.resultado_provincia", False),
    }


@con_bd
def test_la_funcion_se_despliega_y_usa_indices(conn, mundo) -> None:
    # Desde la 182 es PL/pgSQL (lee la tabla de cada nivel; test_resultado_de_por_nivel.py).
    lenguaje = conn.execute(
        "SELECT l.lanname FROM pg_proc p JOIN pg_language l ON l.oid = p.prolang"
        " WHERE p.oid = %s::regprocedure", (f"elections.resultado_de{FIRMA}",)).fetchone()[0]
    if lenguaje != "sql":
        pytest.skip("la BD está en la 182 o después: la función ya no se despliega")
    plan ="\n".join(r[0] for r in conn.execute(
        "EXPLAIN SELECT * FROM elections.resultado_de(%s, %s)",
        (ELEC, [mundo["ent"]["S1"]])).fetchall())
    assert "Function Scan" not in plan


@con_bd
def test_app_web_puede_leerlas(conn, mundo) -> None:
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'app_web'").fetchone():
        pytest.skip("sin el rol app_web")
    for v in VISTAS:
        assert conn.execute("SELECT has_table_privilege('app_web', %s, 'SELECT')",
                            (f"elections.{v}",)).fetchone()[0]
    for f in FUNCIONES:
        assert conn.execute("SELECT has_function_privilege('app_web', %s, 'EXECUTE')",
                            (f"elections.{f}{FIRMA}",)).fetchone()[0]


@con_bd
def test_el_down_borra_solo_lo_suyo(conn, mundo) -> None:
    antes = conn.execute("SELECT count(*) FROM elections.resultado WHERE eleccion_id = %s",
                         (ELEC,)).fetchone()[0]
    # En una BD ya en una migración posterior, primero sus downs, de la última hacia atrás.
    version = conn.execute("SELECT version FROM schema_migrations").fetchone()[0]
    for posterior in range(version, 179, -1):
        conn.execute(_migracion(str(posterior), "down"))
    conn.execute(DOWN)
    assert not _tiene_179(conn)
    for f in FUNCIONES:
        assert conn.execute("SELECT to_regprocedure(%s)", (f"elections.{f}{FIRMA}",)
                            ).fetchone()[0] is None
    assert conn.execute("SELECT to_regclass('elections.v_eleccion_niveles')").fetchone()[0] is None
    assert conn.execute("SELECT count(*) FROM elections.resultado WHERE eleccion_id = %s",
                        (ELEC,)).fetchone()[0] == antes


@con_bd
def test_la_entidad_por_uuid_es_la_del_origen(conn) -> None:
    """Las vistas cruzan cada territorio con su entidad por el uuid (entity_id). Es la misma que
    la de origen_modelo + codigo_legacy (la que usa la app): ninguna fila con las dos distintas."""
    for tabla in ("geo.provincia", "geo.municipio", "geo.seccion_censal", "geo.mesa_electoral"):
        distintas = conn.execute(
            f"SELECT count(*) FROM {tabla} t"
            "  JOIN geo.entidad e ON e.origen_modelo = %s AND e.codigo_legacy = t.id::text"
            " WHERE e.entity_id IS DISTINCT FROM t.entity_id", (tabla,)).fetchone()[0]
        assert distintas == 0, tabla
