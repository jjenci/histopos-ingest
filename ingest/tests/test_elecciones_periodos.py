"""Migración 181 (fase 5, I4): las elecciones como periodos, el vocabulario electoral como dato y
los colores de partido curados en la BD.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`,
`scripts/sembrar_jurisdicciones.sql` y los CSV del repo.

* el vocabulario: los métodos del CHECK de regla_reparto y circunscripcion son los del
  vocabulario, `motor` solo en los once del motor de la app, y sistemas y ámbitos casan con sus
  CHECK (155, 156);
* las semillas de la jurisdicción, iguales en la migración y en el script de una BD reconstruida;
* cada rótulo sembrado con su traducción al día (md5 del español);
* el catálogo curado de colores (`colores_partido.csv`) y su cargador;
* los locks de una vez, con NOWAIT y reintentos; el down solo borra lo que la 181 creó.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. En el CI corren en el job `bd-desde-cero`
(si la BD está por debajo de la 181, la aplican dentro de su transacción). Siembran jurisdicciones,
partidos y elecciones sintéticos en una transacción que se revierte: el color de cada regla, el
cargador (idempotente; rechaza el Congreso), la elección como periodo y el down. Úsalas con una BD
desechable (se saltan con más de 100.000 observaciones):

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -v $WT/scripts:/scripts:ro -w /app \\
        datamaps-ingest:latest python -m pytest -q tests/test_elecciones_periodos.py
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path

import pytest
from test_catalogo_agregacion import _db

from datamaps_ingest import colores_partido, traducciones

#: Los métodos que implementa el motor de reparto de la app (`APPORTION_METHODS`,
#: web/lib/dominios/electoral/motor/apportion.ts), en su orden.
MOTOR = ("dhondt", "sainte_lague", "sainte_lague_mod", "imperiali", "danish", "adams",
         "huntington_hill", "hare", "droop", "hagenbach_bischoff", "imperiali_quota")
#: Los que no implementa: los del CHECK de la 156 que no son del motor.
SIN_MOTOR = ("voto_limitado", "mayoritario_plurinominal", "fptp", "dos_vueltas", "mmp", "mixto",
             "stv", "irv")


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list((_db() / "migrations").glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", sql)).strip()


UP = _migracion("181", "up")
DOWN = _migracion("181", "down")


def _vocabulario() -> dict[tuple[str, str], tuple[str, bool, int]]:
    """(tipo, clave) → (rótulo, motor, orden) del INSERT del vocabulario."""
    alta = UP[UP.index("INSERT INTO elections.vocabulario"):]
    alta = alta[: alta.index("ON CONFLICT")]
    filas = re.findall(r"\('(\w+)', '(\w+)', +'((?:[^']|'')*)', +(true|false), +(\d+)\)", alta)
    return {(t, c): (r.replace("''", "'"), m == "true", int(o)) for t, c, r, m, o in filas}


def _check(sql: str, nombre: str) -> set[str]:
    m = re.search(rf"ADD CONSTRAINT {nombre} CHECK \((\w+) IN \(([^)]*)\)\)", _plano(sql))
    assert m, nombre
    return set(re.findall(r"'(\w+)'", m.group(2)))


def _bloque_semillas(texto: str) -> str:
    m = re.search(r"-- >>> semillas de la jurisdicción \(181\).*?-- <<< semillas de la "
                  r"jurisdicción \(181\)\n", texto, re.S)
    assert m, "sin el bloque de semillas de la 181"
    return m.group(0)


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_el_vocabulario_y_los_check_de_metodo_van_juntos() -> None:
    voc = _vocabulario()
    metodos = {c for (t, c) in voc if t == "metodo"}
    assert metodos == set(MOTOR) | set(SIN_MOTOR)
    assert len(metodos) == 19
    for nombre in ("regla_reparto_metodo_check", "circunscripcion_metodo_check"):
        assert _check(UP, nombre) == metodos, nombre
        # El down vuelve a los 11 de la 156.
        assert _check(DOWN, nombre) == set(SIN_MOTOR) | {"dhondt", "sainte_lague", "hare"}
    # motor = exactamente los del motor, en el orden del selector.
    assert sorted((o, c) for (t, c), (_, m, o) in voc.items() if t == "metodo" and m) == \
        list(enumerate(MOTOR, start=1))
    assert not any(m for (t, _), (_, m, _) in voc.items() if t != "metodo")
    # Sistemas: los del CHECK de la 155; ámbitos de barrera: los de la 156.
    sistemas = re.search(r"CHECK \(sistema IN \(([^)]*)\)\)", _plano(_migracion("155", "up")))
    assert {c for (t, c) in voc if t == "sistema"} == set(re.findall(r"'(\w+)'", sistemas.group(1)))
    ambitos = re.search(r"umbral_ambito text CHECK \(umbral_ambito IN \(([^)]*)\)\)",
                        _plano(_migracion("156", "up")))
    assert {c for (t, c) in voc if t == "umbral_ambito"} == \
        set(re.findall(r"'(\w+)'", ambitos.group(1)))
    # Orden sin huecos por tipo.
    for tipo in ("sistema", "metodo", "umbral_ambito"):
        ordenes = sorted(o for (t, _), (_, _, o) in voc.items() if t == tipo)
        assert ordenes == list(range(1, len(ordenes) + 1)), tipo


def test_las_semillas_de_la_jurisdiccion_son_las_del_codigo() -> None:
    bloque = _bloque_semillas(UP)
    filas = re.findall(r"\('([A-Z]{2}-[A-Z]{2,4})', +(NULL(?:::smallint)?|\d+), +"
                       r"(NULL|'[^']*'), +'(bd|curado)'\)", bloque)
    sem = {j: (None if o.startswith("NULL") else int(o), None if r == "NULL" else r[1:-1], c)
           for j, o, r, c in filas}
    # ORDEN_ESPANA y CAMARA_ESPANA de web/lib/core/eleccion.ts; las de fuera, detrás por rótulo y
    # con su nombre_camara. Solo ES-CD pinta el color de la BD (coloresPartido.ts, colorPartido).
    assert sem == {
        "ES-CD": (1, "Congreso de los Diputados", "bd"),
        "ES-SE": (2, "Senado", "curado"),
        "ES-EP": (3, "Parlamento Europeo", "curado"),
        "ES-MU": (4, "Elecciones municipales", "curado"),
        "DE-BT": (None, None, "curado"),
        "FR-AN": (None, None, "curado"),
        "IT-CD": (None, None, "curado"),
        "PT-AR": (None, None, "curado"),
        "CZ-PS": (None, None, "curado"),
    }
    tiers = set(re.findall(r"\('([A-Z]{2}-[A-Z]{2})', (\d), '([^']+)'\)", bloque))
    assert tiers == {("DE-BT", "1", "Erststimme · Wahlkreise"),
                     ("DE-BT", "2", "Zweitstimme · listas"),
                     ("IT-CD", "1", "Uninominale · collegi"),
                     ("IT-CD", "2", "Plurinominale · listas")}


def test_el_script_de_una_bd_reconstruida_siembra_lo_mismo() -> None:
    candidatos = [Path("/scripts"), Path(__file__).resolve().parents[2] / "scripts"]
    script = next((d / "sembrar_jurisdicciones.sql" for d in candidatos
                   if (d / "sembrar_jurisdicciones.sql").is_file()), None)
    if script is None:
        pytest.skip("sin scripts/ (monta el repo entero o -v $WT/scripts:/scripts:ro)")
    assert _bloque_semillas(script.read_text(encoding="utf-8")) == _bloque_semillas(UP)


def test_cada_rotulo_sembrado_tiene_su_traduccion_al_dia() -> None:
    hashes = {(t.ambito, t.clave, t.campo): t.hash_origen
              for t in traducciones.load_traducciones()}
    esperadas: dict[tuple[str, str, str], str] = {}
    for (tipo, clave), (rotulo, _, _) in _vocabulario().items():
        esperadas[("vocabulario", f"{tipo}/{clave}", "rotulo")] = rotulo
    bloque = _bloque_semillas(UP)
    for j, r in re.findall(r"\('([A-Z]{2}-[A-Z]{2})', +\d+, +'([^']+)', +'(?:bd|curado)'\)",
                           bloque):
        esperadas[("jurisdiccion", j, "rotulo_camara")] = r
    for j, t, r in re.findall(r"\('([A-Z]{2}-[A-Z]{2})', (\d), '([^']+)'\)", bloque):
        esperadas[("jurisdiccion_tier", f"{j}/{t}", "rotulo")] = r
    assert len(esperadas) == 30 + 4 + 4
    for pk, espanol in esperadas.items():
        assert hashes.get(pk) == hashlib.md5(espanol.encode()).hexdigest(), pk
    # Y ninguna de más en esos ámbitos.
    for ambito in ("vocabulario", "jurisdiccion", "jurisdiccion_tier"):
        assert {k for k in hashes if k[0] == ambito} == {k for k in esperadas if k[0] == ambito}


def test_el_catalogo_curado_de_colores() -> None:
    filas = colores_partido.load_colores()
    por = {}
    for f in filas:
        por.setdefault(f.jurisdiccion_id, {})[f.sigla] = f.color_hex
    # El CATALOGO_COLORES de web/lib/core/coloresPartido.ts: 91 colores, ninguno del Congreso.
    assert {j: len(s) for j, s in por.items()} == {
        "CZ-PS": 14, "DE-BT": 12, "FR-AN": 30, "IT-CD": 10, "PT-AR": 25}
    assert por["DE-BT"]["CDU"] == "#151518" and por["PT-AR"]["CDU"] == "#C4161C"
    assert por["DE-BT"]["GRÜNE"] == "#1AA037" and por["PT-AR"]["PàF"] == "#FF8C00"
    assert por["IT-CD"]["FRATELLI D'ITALIA"] == "#0B3D91" and por["CZ-PS"]["KSČM"] == "#CC0000"


def test_el_cargador_rechaza_un_csv_malo(tmp_path: Path) -> None:
    malo = tmp_path / "colores.csv"
    malo.write_text("jurisdiccion_id,sigla,color_hex\nDE-BT,CDU,#151518\nDE-BT,CDU,#000000\n"
                    "de-bt,X,#000000\nDE-BT, Y,#000000\nDE-BT,Z,red\n", encoding="utf-8")
    with pytest.raises(colores_partido.CatalogoColoresError) as exc:
        colores_partido.load_colores(malo)
    texto = str(exc.value)
    for trozo in ("fila repetida", "jurisdiccion_id mal formada", "espacios en los bordes",
                  "no es #RRGGBB"):
        assert trozo in texto, trozo
    cabecera = tmp_path / "cabecera.csv"
    cabecera.write_text("jurisdiccion,sigla,color\n", encoding="utf-8")
    with pytest.raises(colores_partido.CatalogoColoresError, match="cabecera"):
        colores_partido.load_colores(cabecera)


def test_los_locks_de_una_vez_sin_hacer_cola() -> None:
    for sql in (UP, DOWN):
        plano = _plano(sql)
        lock = plano.index("LOCK TABLE elections.jurisdiccion, elections.regla_reparto, "
                           "elections.circunscripcion IN ACCESS EXCLUSIVE MODE NOWAIT")
        fin = plano.index("END $$;", lock)
        assert "EXCEPTION WHEN lock_not_available" in plano[lock:fin]
        # Nada toca las tablas que lee la web antes de tener los locks.
        for tabla in ("jurisdiccion", "regla_reparto", "circunscripcion"):
            for verbo in ("ALTER TABLE", "UPDATE"):
                pos = plano.find(f"{verbo} elections.{tabla}")
                assert pos == -1 or pos > fin, (verbo, tabla)


def test_el_down_solo_borra_lo_que_la_181_creo() -> None:
    plano = _plano(DOWN)
    borra = set(re.findall(r"DROP (?:VIEW|TABLE) (elections\.\w+)", plano))
    assert borra == {"elections.v_partido", "elections.v_eleccion_periodo",
                     "elections.color_partido_curado", "elections.jurisdiccion_tier",
                     "elections.vocabulario"}
    columnas = set(re.findall(r"DROP COLUMN (\w+)", plano))
    assert columnas == {"orden", "rotulo_camara", "color_partido"}
    for x in ("DELETE", "TRUNCATE", "UPDATE"):
        assert x not in plano, x
    # Y el up no cambia ningún dato que exista: solo siembra sus columnas nuevas.
    up = _plano(UP)
    assert re.findall(r"UPDATE (\S+)", up) == ["elections.jurisdiccion"]
    assert "SET orden = v.orden, rotulo_camara = v.rotulo, color_partido = v.color" in up
    assert "elections.partido " not in up.split("CREATE VIEW elections.v_partido")[0]
    assert "DELETE FROM" not in up and "TRUNCATE" not in up


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")
#: Mismo umbral que la 176-180: con más observaciones es una BD de verdad (PC o VPS) y estas
#: pruebas aplican la 181 o su down en su transacción (ACCESS EXCLUSIVE sobre jurisdiccion).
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


def _tiene_181(conn) -> bool:
    return conn.execute("SELECT to_regclass('elections.vocabulario') IS NOT NULL").fetchone()[0]


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            if _es_bd_con_datos(c):
                pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): estas "
                            "pruebas aplican la 181 o su down en su transacción; solo en una BD "
                            "desechable")
            if not _tiene_181(c):
                c.execute(UP)
            yield c
        finally:
            c.rollback()


def _jurisdiccion(c, jid: str, color: str, sistema: str = "lista_pr") -> None:
    ent = str(uuid.uuid4())
    c.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    eid = c.execute("INSERT INTO geo.entidad (entity_id, tipo, nombre, clase) VALUES"
                    " (%s, 'territorio', %s, 'pais') RETURNING id",
                    (ent, f"País {jid}")).fetchone()[0]
    c.execute("INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema, nombre_camara,"
              " color_partido) VALUES (%s, %s, 'congreso', %s, %s, %s)",
              (jid, eid, sistema, f"Cámara {jid}", color))


def _partido(c, sigla: str, color: str, jurisdiccion: str | None) -> int:
    return c.execute(
        "WITH s AS (SELECT nextval(pg_get_serial_sequence('elections.partido', 'id')) AS id)"
        " INSERT INTO elections.partido (id, sigla, nombre, color_hex, jurisdiccion_id,"
        " canonico_id) SELECT s.id, %s, %s, %s, %s, s.id FROM s RETURNING id",
        (sigla, f"Partido {sigla}", color, jurisdiccion)).fetchone()[0]


def _eleccion(c, eid: str, jid: str, fecha: str, partidos: list[int]) -> None:
    c.execute("INSERT INTO elections.eleccion (id, tipo, fecha, denominacion, jurisdiccion_id)"
              " VALUES (%s, 'prueba181', %s, %s, %s)", (eid, fecha, f"Prueba {eid}", jid))
    for p in partidos:
        c.execute("INSERT INTO elections.candidatura (eleccion_id, partido_id, sigla_local)"
                  " VALUES (%s, %s, 'x')", (eid, p))


def _colores(c, jid: str) -> dict[str, tuple[str | None, str]]:
    return {s: (color, origen) for s, color, origen in c.execute(
        "SELECT sigla, color, origen_color FROM elections.v_partido WHERE jurisdiccion_id = %s",
        (jid,)).fetchall()}


@con_bd
def test_el_vocabulario_y_los_metodos(conn) -> None:
    import psycopg

    c = conn
    assert dict(c.execute("SELECT tipo, count(*) FROM elections.vocabulario GROUP BY tipo"
                          ).fetchall()) == {"sistema": 8, "metodo": 19, "umbral_ambito": 3}
    assert {r[0] for r in c.execute("SELECT clave FROM elections.vocabulario WHERE motor")} == \
        set(MOTOR)
    _jurisdiccion(c, "YY-MT", "curado")
    c.execute("INSERT INTO elections.regla_reparto (jurisdiccion_id, vigente_desde, metodo,"
              " magnitud_origen) VALUES ('YY-MT', '2000-01-01', 'droop', 'fija')")
    with pytest.raises(psycopg.errors.CheckViolation), c.transaction():
        c.execute("UPDATE elections.regla_reparto SET metodo = 'inventado'"
                  " WHERE jurisdiccion_id = 'YY-MT'")
    with pytest.raises(psycopg.errors.CheckViolation), c.transaction():
        c.execute("INSERT INTO elections.vocabulario (tipo, clave, rotulo, motor, orden)"
                  " VALUES ('sistema', 'nuevo', 'Nuevo', true, 99)")


@con_bd
def test_el_color_de_cada_regla(conn) -> None:
    c = conn
    _jurisdiccion(c, "YY-BD", "bd")
    _jurisdiccion(c, "YY-CU", "curado")
    c.execute("INSERT INTO elections.color_partido_curado VALUES ('YY-CU', 'CUR', '#123ABC'),"
              " ('YY-CU', 'PRO', '#000001'), ('YY-BD', 'GRI', '#ABCDEF')")
    # Un partido sin jurisdicción (el catálogo español) en una elección de cada regla, y los
    # propios de YY-CU sin candidatura: también salen.
    gris = _partido(c, "GRI", "#888888", None)
    propio = _partido(c, "PRO", "#4D8C40", None)
    _partido(c, "CUR", "#888888", "YY-CU")
    _partido(c, "DET", "#E5E7EB", "YY-CU")
    _eleccion(c, "prueba181-bd", "YY-BD", "2001-01-01", [gris, propio])
    _eleccion(c, "prueba181-cu", "YY-CU", "2001-01-01", [gris, propio])
    # bd: el color_hex tal cual, el gris también (aunque tenga uno curado).
    assert _colores(c, "YY-BD") == {"GRI": ("#888888", "bd"), "PRO": ("#4D8C40", "bd")}
    # curado: el propio si no es un relleno; si no, el curado; si no, NULL (determinista).
    assert _colores(c, "YY-CU") == {"GRI": (None, "determinista"), "PRO": ("#4D8C40", "propio"),
                                    "CUR": ("#123ABC", "curado"), "DET": (None, "determinista")}


@con_bd
def test_el_cargador_de_colores(conn) -> None:
    c = conn
    _jurisdiccion(c, "YY-BD", "bd")
    _jurisdiccion(c, "YY-CU", "curado")
    filas = [colores_partido.ColorCurado("YY-CU", "A", "#111111"),
             colores_partido.ColorCurado("YY-CU", "B", "#222222")]
    c.execute("DELETE FROM elections.color_partido_curado")
    assert colores_partido.cargar(c, filas) == {"nuevas": 2, "cambiadas": 0, "iguales": 0,
                                                "borradas": 0}
    assert colores_partido.cargar(c, filas) == {"nuevas": 0, "cambiadas": 0, "iguales": 2,
                                                "borradas": 0}
    otra = [colores_partido.ColorCurado("YY-CU", "A", "#333333"), filas[1],
            colores_partido.ColorCurado("YY-CU", "C", "#444444")]
    assert colores_partido.cargar(c, otra) == {"nuevas": 1, "cambiadas": 1, "iguales": 1,
                                               "borradas": 0}
    with pytest.raises(colores_partido.CargaPeligrosaError, match="más de la mitad"):
        colores_partido.cargar(c, [filas[1]])
    with pytest.raises(colores_partido.CargaPeligrosaError, match="color_partido = 'bd'"):
        colores_partido.cargar(c, [colores_partido.ColorCurado("YY-BD", "A", "#111111")])
    with pytest.raises(colores_partido.CargaPeligrosaError, match="no existen"):
        colores_partido.cargar(c, [colores_partido.ColorCurado("YY-NO", "A", "#111111")])
    with pytest.raises(colores_partido.CargaPeligrosaError, match="permitir-vacio"):
        colores_partido.cargar(c, [])
    # Nunca toca el color de los partidos.
    antes = c.execute("SELECT md5(string_agg(id || color_hex, ',' ORDER BY id))"
                      " FROM elections.partido").fetchone()
    colores_partido.cargar(c, otra, permitir_borrado=True)
    assert c.execute("SELECT md5(string_agg(id || color_hex, ',' ORDER BY id))"
                     " FROM elections.partido").fetchone() == antes


@con_bd
def test_la_eleccion_como_periodo(conn) -> None:
    c = conn
    _jurisdiccion(c, "YY-PE", "curado", sistema="mmp")
    c.execute("UPDATE elections.jurisdiccion SET orden = 7, rotulo_camara = 'Cámara Y'"
              " WHERE id = 'YY-PE'")
    c.execute("INSERT INTO elections.jurisdiccion_tier VALUES ('YY-PE', 1, 'Uno'), ('YY-PE', 2,"
              " 'Dos')")
    c.execute("INSERT INTO elections.regla_reparto (jurisdiccion_id, vigente_desde, vigente_hasta,"
              " metodo, umbral_pct, umbral_ambito, magnitud_origen) VALUES"
              " ('YY-PE', '1990-01-01', '2010-01-01', 'sainte_lague', 0.05, 'nacional', 'fija'),"
              " ('YY-PE', '2010-01-01', NULL, 'dhondt', NULL, NULL, 'fichero')")
    _eleccion(c, "prueba181-a", "YY-PE", "2005-05-05", [])
    _eleccion(c, "prueba181-b", "YY-PE", "2015-05-05", [])
    c.execute("UPDATE elections.eleccion SET vueltas = 2, escanos_totales = 99"
              " WHERE id = 'prueba181-b'")
    filas = {r[0]: r[1:] for r in c.execute(
        "SELECT id, fecha::text, camara, rotulo_camara, orden, tiers, tiers_rotulo, regla,"
        " regla_umbral_base, vueltas, escanos_totales, sistema, pais_clave"
        " FROM elections.v_eleccion_periodo WHERE jurisdiccion_id = 'YY-PE'").fetchall()}
    ent = c.execute("SELECT entidad_id FROM elections.jurisdiccion WHERE id = 'YY-PE'"
                    ).fetchone()[0]
    assert filas["prueba181-a"] == (
        "2005-05-05", "Cámara YY-PE", "Cámara Y", 7, None, {"1": "Uno", "2": "Dos"},
        {"metodo": "sainte_lague", "umbral_pct": 0.05, "umbral_ambito": "nacional",
         "magnitud_origen": "fija"}, "validos", 1, None, "mmp", f"id:{ent}")
    assert filas["prueba181-b"][6] == {"metodo": "dhondt", "umbral_pct": None,
                                       "umbral_ambito": None, "magnitud_origen": "fichero"}
    assert filas["prueba181-b"][8:10] == (2, 99)
    # Sin rótulo propio, el nombre de la cámara; las borradas no salen.
    c.execute("UPDATE elections.jurisdiccion SET rotulo_camara = NULL WHERE id = 'YY-PE'")
    c.execute("UPDATE elections.eleccion SET deleted_at = now() WHERE id = 'prueba181-a'")
    assert c.execute("SELECT id, rotulo_camara FROM elections.v_eleccion_periodo"
                     " WHERE jurisdiccion_id = 'YY-PE'").fetchall() == [
        ("prueba181-b", "Cámara YY-PE")]


@con_bd
def test_el_down_quita_lo_suyo_y_deja_lo_demas(conn) -> None:
    c = conn
    def cuenta() -> tuple[int, int, int]:
        return c.execute("SELECT (SELECT count(*) FROM elections.jurisdiccion),"
                         " (SELECT count(*) FROM elections.regla_reparto),"
                         " (SELECT count(*) FROM elections.partido)").fetchone()
    antes = cuenta()
    c.execute(DOWN)
    assert not _tiene_181(c)
    assert cuenta() == antes
    assert c.execute("SELECT count(*) FROM pg_attribute WHERE attrelid ="
                     " 'elections.jurisdiccion'::regclass AND attname IN ('orden',"
                     " 'rotulo_camara', 'color_partido') AND NOT attisdropped").fetchone()[0] == 0
    # Y vuelve a subir limpia.
    c.execute(UP)
    assert _tiene_181(c)
