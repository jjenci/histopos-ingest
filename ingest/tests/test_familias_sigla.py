"""Migración 183 (fase 5, I6): las familias de siglas y los valores por defecto de las plantillas de
consulta electorales como dato.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`,
`scripts/sembrar_jurisdicciones.sql` y la fixture de la app.

* la regla sembrada es la de `normalizeSigla` (`web/lib/clasificacion/normalize.ts`): EXACT y
  PREFIX uno a uno y en su orden;
* los valores por defecto de las plantillas (`web/lib/dominios/electoral/plantillas.ts`), iguales en
  la fila por defecto y en la del Congreso, y el bloque del Congreso igual en la migración y en el
  script de una BD reconstruida;
* v_partido es la de la 181 con `familia` al final, y el down la devuelve tal cual; el down solo
  borra lo que la 183 creó y el up no cambia ningún dato que exista.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. En el CI corren en el job `bd-desde-cero` (si
la BD está por debajo de la 183, la aplican dentro de su transacción). En una transacción que se
revierte: la paridad con `normalizeSigla` ejecutado (`fixtures/familias_sigla_app.json`: 1.440
casos, las siglas de la BD del PC y una lista sintética), la regla propia de una jurisdicción, la
familia en v_partido, los valores por defecto por jurisdicción, los CHECK, app_web y el down. Úsalas
con una BD desechable (se saltan con más de 100.000 observaciones):

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -v $WT/scripts:/scripts:ro -w /app \\
        datamaps-ingest:latest python -m pytest -q tests/test_familias_sigla.py
"""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path

import pytest
from test_catalogo_agregacion import _db

#: EXACT de web/lib/clasificacion/normalize.ts (líneas 24-42), en su orden.
EXACT = (
    ("PSOE", "PSOE"), ("PSOEPROGR", "PSOE"), ("PSC", "PSOE"), ("PSCPSOE", "PSOE"),
    ("PSEEE", "PSOE"), ("PSDEG", "PSOE"), ("PSN", "PSOE"), ("PSIB", "PSOE"),
    ("PP", "PP"), ("VOX", "VOX"), ("SUMAR", "SUMAR"),
    ("CS", "CS"), ("CIUDADANOS", "CS"), ("UPYD", "UPYD"),
    ("PNV", "PNV"), ("EAJPNV", "PNV"),
    ("CC", "CC"), ("CCA", "CC"),
    ("UPN", "UPN"), ("NA+", "NA+"), ("NAVARRASUMA", "NA+"), ("FAC", "FAC"), ("PAR", "PAR"),
    ("CDS", "CDS"),
    ("BNG", "BNG"), ("NOS", "BNG"), ("CHA", "CHA"), ("EQUO", "EQUO"), ("EA", "EA"),
    ("HB", "BILDU"), ("AMAIUR", "BILDU"), ("EHBILDU", "BILDU"), ("NABAI", "BILDU"),
    ("GBAI", "BILDU"),
    ("PA", "PA"), ("PRC", "PRC"),
)
#: PREFIX de normalize.ts (líneas 47-67), en su orden.
PREFIX = (
    ("PODEMOS", "PODEMOS"), ("ESQUERRA", "ERC"), ("ERC", "ERC"), ("ENCOMU", "ECP"), ("ECP", "ECP"),
    ("ENMAREA", "ENMAREA"), ("IULV", "IU"), ("IUUPEC", "IU"), ("IU", "IU"),
    ("MESCOMPROM", "COMPROMIS"), ("COMPROMIS", "COMPROMIS"), ("MASPAIS", "MASPAIS"),
    ("MPAIS", "MASPAIS"), ("ARALAR", "BILDU"), ("CDC", "CIU"), ("PDECAT", "CIU"),
    ("CONVERGENCIA", "CIU"), ("CIU", "CIU"), ("CCAPNC", "CC"), ("CCPNC", "CC"), ("CCNCPNC", "CC"),
)
#: Los literales de plantillas.ts: el partido de «Ganadas por…» y compañía, los dos bloques y la
#: elección de referencia de las cruzadas.
CONSULTA_HOY = ("PP", {"bloqueDerecha": ["PP", "VOX"], "bloqueProgresista": ["PSOE", "SUMAR"]},
                "generales-2019-11-10")

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "familias_sigla_app.json"


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list((_db() / "migrations").glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", sql)).strip()


UP = _migracion("183", "up")
DOWN = _migracion("183", "down")


def _semilla_familias() -> list[tuple[str, str, str, int]]:
    alta = UP[UP.index("INSERT INTO elections.familia_sigla"):]
    alta = alta[: alta.index(";")]
    return [(t, c, f, int(o)) for t, c, f, o in re.findall(
        r"\(NULL, '(exacta|prefijo)', +'([^']+)', +'([^']+)', +(\d+)\)", alta)]


def _bloque_consultas(texto: str) -> str:
    m = re.search(r"-- >>> semillas de las consultas \(183\).*?-- <<< semillas de las consultas "
                  r"\(183\)\n", texto, re.S)
    assert m, "sin el bloque de semillas de la 183"
    return m.group(0)


def _vista(sql: str, nombre: str) -> str:
    """El cuerpo de CREATE [OR REPLACE] VIEW nombre, plano, hasta su `;`."""
    m = re.search(rf"CREATE (?:OR REPLACE )?VIEW {re.escape(nombre)} AS (.*?);", _plano(sql))
    assert m, nombre
    return m.group(1)


def _casos_app() -> list[tuple[str, str, str]]:
    return [tuple(c) for c in json.loads(FIXTURE.read_text(encoding="utf-8"))["casos"]]


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_la_regla_sembrada_es_la_del_codigo() -> None:
    sem = _semilla_familias()
    assert [(c, f) for t, c, f, _ in sem if t == "exacta"] == list(EXACT)
    assert [(c, f) for t, c, f, _ in sem if t == "prefijo"] == list(PREFIX)
    for tipo, n in (("exacta", len(EXACT)), ("prefijo", len(PREFIX))):
        assert [o for t, _, _, o in sem if t == tipo] == list(range(1, n + 1)), tipo
    # Toda clave es ya una forma compacta (si no, nunca casaría): mayúsculas ASCII y «+».
    assert all(re.fullmatch(r"[A-Z+]+", c) for _, c, _, _ in sem)


def test_la_fixture_de_la_app_cubre_cada_entrada() -> None:
    casos = _casos_app()
    assert len(casos) == 1440
    por_sigla = {s: f for s, f, _ in casos}
    for clave, familia in EXACT:
        assert por_sigla[clave] == familia, clave
    for clave, familia in PREFIX:
        assert por_sigla[clave + "X"] == familia, clave
    assert por_sigla[""] == ""
    assert {o for _, _, o in casos} >= {"bd", "sint-exacta", "sint-prefijo", "sint-varios"}


def test_los_valores_de_las_plantillas_son_los_del_codigo() -> None:
    filas = re.findall(r"\((NULL|'ES-CD'), '([^']+)',\s+'(\{[^']+\})',\s+'([a-z0-9-]+)'\)", UP)
    assert {j for j, *_ in filas} == {"NULL", "'ES-CD'"}
    for _, sigla, coal, ref in filas:
        assert (sigla, json.loads(coal), ref) == CONSULTA_HOY


def test_el_script_de_una_bd_reconstruida_siembra_lo_mismo() -> None:
    candidatos = [Path("/scripts"), Path(__file__).resolve().parents[2] / "scripts"]
    script = next((d / "sembrar_jurisdicciones.sql" for d in candidatos
                   if (d / "sembrar_jurisdicciones.sql").is_file()), None)
    if script is None:
        pytest.skip("sin scripts/ (monta el repo entero o -v $WT/scripts:/scripts:ro)")
    assert _bloque_consultas(script.read_text(encoding="utf-8")) == _bloque_consultas(UP)


def test_v_partido_es_la_de_la_181_con_la_familia_al_final() -> None:
    v181 = _vista(_migracion("181", "up"), "elections.v_partido")
    nueva = _vista(UP, "elections.v_partido")
    assert nueva == v181.replace(
        "END AS origen_color FROM colores",
        "END AS origen_color, elections.familia_de_sigla(sigla, jurisdiccion_id) AS familia"
        " FROM colores")
    assert _vista(DOWN, "elections.v_partido") == v181
    # Va la última: su ACCESS EXCLUSIVE dura hasta el COMMIT.
    plano = _plano(UP)
    assert plano.index("CREATE OR REPLACE VIEW elections.v_partido") > max(
        plano.index(f"CREATE {x}") for x in ("TABLE elections.consulta_defecto",
                                             "TABLE elections.familia_sigla",
                                             "VIEW elections.v_consulta_defecto"))


def test_el_down_solo_borra_lo_que_la_183_creo() -> None:
    plano = _plano(DOWN)
    assert set(re.findall(r"DROP (?:VIEW|TABLE|FUNCTION) (elections\.\w+)", plano)) == {
        "elections.v_consulta_defecto", "elections.consulta_defecto", "elections.v_partido",
        "elections.familia_de_sigla", "elections.familia_sigla", "elections.sigla_compacta"}
    assert "GRANT SELECT ON elections.v_partido TO app_web" in plano
    for x in ("DELETE", "TRUNCATE", "UPDATE"):
        assert x not in plano, x
    up = _plano(UP)
    for x in ("UPDATE ", "DELETE FROM", "TRUNCATE", "ALTER TABLE"):
        assert x not in up, x
    assert set(re.findall(r"INSERT INTO (\S+)", up)) == {"elections.familia_sigla",
                                                          "elections.consulta_defecto"}


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")
UMBRAL_BD_DESECHABLE = 100_000


def _es_bd_con_datos(conn) -> bool:
    estimadas = conn.execute(
        "SELECT reltuples FROM pg_class WHERE oid = 'indicadores.observacion'::regclass"
    ).fetchone()[0]
    if estimadas is not None and estimadas > UMBRAL_BD_DESECHABLE:
        return True
    return conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT %s) x",
        (UMBRAL_BD_DESECHABLE + 1,)).fetchone()[0] > UMBRAL_BD_DESECHABLE


def _tiene_183(conn) -> bool:
    return conn.execute("SELECT to_regclass('elections.familia_sigla') IS NOT NULL").fetchone()[0]


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            if _es_bd_con_datos(c):
                pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): estas "
                            "pruebas aplican la 183 o su down en su transacción; solo en una BD "
                            "desechable")
            if not _tiene_183(c):
                c.execute(UP)
            yield c
        finally:
            c.rollback()


def _jurisdiccion(c, jid: str) -> None:
    ent = str(uuid.uuid4())
    c.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    eid = c.execute("INSERT INTO geo.entidad (entity_id, tipo, nombre, clase) VALUES"
                    " (%s, 'territorio', %s, 'pais') RETURNING id",
                    (ent, f"País {jid}")).fetchone()[0]
    c.execute("INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema, nombre_camara)"
              " VALUES (%s, %s, 'congreso', 'lista_pr', %s)", (jid, eid, f"Cámara {jid}"))


def _partido(c, sigla: str, jurisdiccion: str) -> int:
    return c.execute(
        "WITH s AS (SELECT nextval(pg_get_serial_sequence('elections.partido', 'id')) AS id)"
        " INSERT INTO elections.partido (id, sigla, nombre, jurisdiccion_id, canonico_id)"
        " SELECT s.id, %s, %s, %s, s.id FROM s RETURNING id",
        (sigla, f"Partido {sigla}", jurisdiccion)).fetchone()[0]


@con_bd
def test_la_familia_es_la_de_normalize_sigla(conn) -> None:
    casos = _casos_app()
    calc = conn.execute(
        "SELECT s, elections.familia_de_sigla(s) FROM unnest(%s::text[]) AS s",
        ([s for s, _, _ in casos],)).fetchall()
    esperado = {s: f for s, f, _ in casos}
    distintas = [(s, esperado[s], f) for s, f in calc if f != esperado[s]]
    assert distintas == []
    # La forma compacta, en los casos sin regla (la familia es la compacta).
    assert conn.execute("SELECT elections.sigla_compacta(%s)", ("Straße ’n-Co. ",)).fetchone()[0] \
        == "STRASSENCO"
    assert conn.execute("SELECT elections.sigla_compacta(NULL)").fetchone()[0] is None
    assert conn.execute("SELECT elections.familia_de_sigla(NULL)").fetchone()[0] is None


@con_bd
def test_la_regla_propia_de_una_jurisdiccion_manda(conn) -> None:
    c = conn
    _jurisdiccion(c, "YY-FA")
    assert c.execute("SELECT elections.familia_de_sigla('P.P.', 'YY-FA')").fetchone()[0] == "PP"
    c.execute("INSERT INTO elections.familia_sigla (jurisdiccion_id, tipo, clave, familia, orden)"
              " VALUES ('YY-FA', 'exacta', 'PP', 'PP-YY', 1),"
              " ('YY-FA', 'prefijo', 'IU', 'IU-YY', 1)")
    pares = (("P.P.", "YY-FA"), ("P.P.", None), ("IU-LV", "YY-FA"), ("IU-LV", None),
             ("PSC", "YY-FA"))
    assert [c.execute("SELECT elections.familia_de_sigla(%s, %s)", p).fetchone()[0]
            for p in pares] == ["PP-YY", "PP", "IU-YY", "IU", "PSOE"]
    # La familia de cada partido en v_partido, con su jurisdicción.
    for s in ("P.P.", "Podemos-IU", "Straße"):
        _partido(c, s, "YY-FA")
    assert dict(c.execute("SELECT sigla, familia FROM elections.v_partido"
                          " WHERE jurisdiccion_id = 'YY-FA'").fetchall()) == {
        "P.P.": "PP-YY", "Podemos-IU": "PODEMOS", "Straße": "STRASSE"}


@con_bd
def test_los_check_de_la_regla(conn) -> None:
    import psycopg

    for clave in ("psoe", "P.P", "", "IU LV"):
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute("INSERT INTO elections.familia_sigla (tipo, clave, familia, orden)"
                         " VALUES ('exacta', %s, 'X', 99)", (clave,))
    with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
        conn.execute("INSERT INTO elections.familia_sigla (tipo, clave, familia, orden)"
                     " VALUES ('exacta', 'PP', 'X', 99)")


@con_bd
def test_los_valores_por_defecto_de_cada_jurisdiccion(conn) -> None:
    import psycopg

    c = conn
    _jurisdiccion(c, "YY-PL")
    _jurisdiccion(c, "YY-PR")
    c.execute("INSERT INTO elections.consulta_defecto (jurisdiccion_id, sigla, coaliciones,"
              " eleccion_referencia) VALUES ('YY-PR', 'ABC', '{\"bloque\": [\"ABC\", \"DEF\"]}',"
              " 'no-cargada-1999')")
    filas = {j: (s, co, r, o, cargada) for j, s, co, r, o, cargada in c.execute(
        "SELECT jurisdiccion_id, sigla, coaliciones, eleccion_referencia, origen,"
        " eleccion_referencia_cargada FROM elections.v_consulta_defecto"
        " WHERE jurisdiccion_id IN ('YY-PL', 'YY-PR')").fetchall()}
    cargada = c.execute("SELECT EXISTS (SELECT 1 FROM elections.eleccion"
                        " WHERE id = 'generales-2019-11-10' AND deleted_at IS NULL)").fetchone()[0]
    assert filas["YY-PL"] == (*CONSULTA_HOY, "defecto", cargada)
    assert filas["YY-PR"] == ("ABC", {"bloque": ["ABC", "DEF"]}, "no-cargada-1999", "propio", False)
    # La fila por defecto y, si está la jurisdicción, la del Congreso: los valores de hoy.
    for j, s, co, r in c.execute("SELECT jurisdiccion_id, sigla, coaliciones, eleccion_referencia"
                                 " FROM elections.consulta_defecto"
                                 " WHERE jurisdiccion_id IS NULL OR jurisdiccion_id = 'ES-CD'"):
        assert (s, co, r) == CONSULTA_HOY, j
    # Una sola fila por defecto y coaliciones bien formadas.
    malas = ('{"a": ["PP"]}', '{"a": "PP"}', '{"a": ["PP", 3]}', '{"a": ["PP", ""]}',
             '["PP", "VOX"]')
    for co in malas:
        with pytest.raises(psycopg.errors.CheckViolation), c.transaction():
            c.execute("INSERT INTO elections.consulta_defecto (jurisdiccion_id, sigla, coaliciones,"
                      " eleccion_referencia) VALUES ('YY-PL', 'PP', %s, 'x')", (co,))
    with pytest.raises(psycopg.errors.UniqueViolation), c.transaction():
        c.execute("INSERT INTO elections.consulta_defecto (sigla, coaliciones, eleccion_referencia)"
                  " VALUES ('PP', '{}', 'x')")


@con_bd
def test_app_web_puede_leerlas(conn) -> None:
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'app_web'").fetchone():
        pytest.skip("sin el rol app_web")
    for rel in ("elections.familia_sigla", "elections.consulta_defecto",
                "elections.v_consulta_defecto", "elections.v_partido"):
        assert conn.execute("SELECT has_table_privilege('app_web', %s, 'SELECT')",
                            (rel,)).fetchone()[0], rel
    conn.execute("SET LOCAL ROLE app_web")
    assert conn.execute("SELECT elections.familia_de_sigla('P.S.C.')").fetchone()[0] == "PSOE"
    conn.execute("RESET ROLE")


@con_bd
def test_el_down_quita_lo_suyo_y_deja_lo_demas(conn) -> None:
    c = conn
    def cuenta() -> tuple[int, int]:
        return c.execute("SELECT (SELECT count(*) FROM elections.jurisdiccion),"
                         " (SELECT count(*) FROM elections.partido)").fetchone()
    antes = cuenta()
    c.execute(DOWN)
    assert not _tiene_183(c)
    assert cuenta() == antes
    assert c.execute("SELECT to_regclass('elections.consulta_defecto'),"
                     " to_regprocedure('elections.sigla_compacta(text)')"
                     ).fetchone() == (None, None)
    columnas = [r[0] for r in c.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = 'elections.v_partido'::regclass"
        " AND attnum > 0 ORDER BY attnum")]
    assert columnas[-1] == "origen_color" and "familia" not in columnas
    # Y vuelve a subir limpia.
    c.execute(UP)
    assert _tiene_183(c)
