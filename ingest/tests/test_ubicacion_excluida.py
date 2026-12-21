"""Migración 174 (unidades excluidas de los niveles de una cartografía, fase 3): la regla como dato.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`.

* `geo.ubicacion_excluida` por (cartografía, esquema, código), nunca por id de entidad, con su
  motivo obligatorio; la semilla (ign_es, ine_ccaa, 20) por código; `app_web` la lee y no escribe;
* `geo.refrescar_niveles` es la de la 169 con solo los tres añadidos marcados «174» (misma firma:
  `niveles-refrescar` no cambia), y el down la devuelve letra a letra con su comentario;
* la migración no refresca nada en una BD grande (lo hace `niveles-refrescar`), no borra ni
  reescribe filas fuera de la función y no confirma.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final; si la BD ya está en la 174, aplican el down dentro de ella. Siembran
entidades, cartografías y aristas y rehacen sus niveles: úsalas con una BD desechable (baseline +
migraciones), no con la que sirve a la web.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_ubicacion_excluida.py
"""

from __future__ import annotations

import inspect
import os
import re
import uuid
from pathlib import Path

import pytest

from datamaps_ingest import niveles


def _raiz() -> Path:
    candidatos = [Path("/db"), Path(__file__).resolve().parents[2] / "db"]
    raiz = next((d for d in candidatos if (d / "migrations").is_dir()), None)
    assert raiz is not None, f"no encuentro las migraciones en {candidatos}"
    return raiz


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list((_raiz() / "migrations").glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _sin_comentarios(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", _sin_comentarios(sql)).strip()


def _sentencias(sql: str) -> list[str]:
    """Las sentencias, sin comentarios y en una línea: parte por `;` fuera de '…' y $$…$$."""
    plano, trozos, inicio, i = _plano(sql), [], 0, 0
    while i < len(plano):
        if plano[i] == "'":
            i = re.compile(r"'(?:[^']|'')*'").match(plano, i).end()
            continue
        if m := re.compile(r"\$[A-Za-z_]*\$").match(plano, i):
            i = plano.index(m.group(0), m.end()) + len(m.group(0))
            continue
        if plano[i] == ";":
            trozos.append(plano[inicio: i + 1].strip())
            inicio = i + 1
        i += 1
    return trozos


def _funcion(sql: str) -> str:
    """El bloque `CREATE [OR REPLACE] FUNCTION geo.refrescar_niveles( … END $$;` tal cual."""
    m = re.search(r"^CREATE (?:OR REPLACE )?FUNCTION geo\.refrescar_niveles\(.*?^END \$\$;$",
                  sql, re.DOTALL | re.MULTILINE)
    assert m, "no encuentro geo.refrescar_niveles"
    return m.group(0)


def _comentario(sql: str) -> str:
    m = re.search(r"^COMMENT ON FUNCTION geo\.refrescar_niveles\(text\) IS\n.*?';$",
                  sql, re.DOTALL | re.MULTILINE)
    assert m, "no encuentro el comentario de geo.refrescar_niveles"
    return m.group(0)


UP = _migracion("174", "up")
DOWN = _migracion("174", "down")
M169 = _migracion("169", "up")
TABLA = "CREATE TABLE geo.ubicacion_excluida ("

# Los tres añadidos de la 174 a la función de la 169, tal cual (sin ellos, la de la 169).
ANADIDOS = (
    "    v_excluidas bigint[];  -- 174\n",
    "        -- 174: las unidades excluidas de esta cartografía, las que llevan un código de\n"
    "        -- geo.ubicacion_excluida (en cualquier tramo) y las de su clase (171). Pocas.\n"
    "        SELECT array_agg(DISTINCT q.id ORDER BY q.id) INTO v_excluidas\n"
    "          FROM geo.ubicacion_excluida x\n"
    "          JOIN geo.entidad_codigo k ON k.esquema = x.esquema AND k.codigo = x.codigo\n"
    "         CROSS JOIN LATERAL geo.equivalentes(k.entidad_id) AS q(id)\n"
    "         WHERE x.cartografia_id = v_c;\n"
    "\n",
    "        -- 174: fuera las excluidas y lo que cuelga de ellas, antes de fundir: una "
    "unidad que\n"
    "        -- además tiene una posición que no pasa por ninguna excluida se queda con esa.\n"
    "        IF v_excluidas IS NOT NULL THEN\n"
    "            DELETE FROM tmp_un_nuevo n\n"
    "             WHERE n.entidad_id = ANY (v_excluidas) OR n.camino && v_excluidas;\n"
    "        END IF;\n"
    "\n",
)


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_la_tabla_es_por_codigo_con_motivo() -> None:
    tabla = next(s for s in _sentencias(UP) if s.startswith(TABLA))
    for columna in ("cartografia_id text NOT NULL REFERENCES geo.cartografia(id) ON UPDATE CASCADE "
                    "ON DELETE CASCADE",
                    "esquema text NOT NULL CHECK (btrim(esquema) <> '')",
                    "codigo text NOT NULL CHECK (btrim(codigo) <> '')",
                    "motivo text NOT NULL CHECK (btrim(motivo) <> '')",
                    "PRIMARY KEY (cartografia_id, esquema, codigo)"):
        assert columna in tabla, columna
    # Por código, nunca por id: los ids de geo.entidad no son los mismos en el PC y en el VPS.
    assert "entidad" not in tabla and "bigint" not in tabla


def test_la_semilla_es_la_20_del_ine_en_el_ign() -> None:
    altas = [s for s in _sentencias(UP) if s.startswith("INSERT INTO geo.ubicacion_excluida")]
    assert len(altas) == 1
    alta = altas[0]
    assert alta.startswith("INSERT INTO geo.ubicacion_excluida (cartografia_id, esquema, codigo, "
                           "motivo) SELECT c.id, 'ine_ccaa', '20', ")
    assert alta.endswith("FROM geo.cartografia c WHERE c.id = 'ign_es' ON CONFLICT DO NOTHING;")
    # Un motivo que se pueda leer sin la migración delante.
    assert "Territorios no asociados a ninguna autonomía" in alta and "Gibraltar" in alta
    # Ningún id de entidad en toda la migración (283080 es el del PC): números largos, solo el
    # umbral de la BD pequeña.
    assert set(re.findall(r"\b\d{5,}\b", _sin_comentarios(UP))) == {"100000", "100001"}


def test_la_web_la_lee_y_no_escribe() -> None:
    sentencias = _sentencias(UP)
    assert "GRANT SELECT ON geo.ubicacion_excluida TO app_web;" in sentencias
    assert [s for s in sentencias if s.startswith("GRANT")] == [
        "GRANT SELECT ON geo.ubicacion_excluida TO app_web;"]


def test_refrescar_niveles_es_la_169_con_los_tres_anadidos() -> None:
    nueva, vieja = _funcion(UP), _funcion(M169)
    assert nueva.startswith("CREATE OR REPLACE FUNCTION geo.refrescar_niveles(")
    assert vieja.startswith("CREATE FUNCTION geo.refrescar_niveles(")
    sin = nueva
    for anadido in ANADIDOS:
        assert nueva.count(anadido) == 1, anadido
        sin = sin.replace(anadido, "")
    assert sin == vieja.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    # Las excluidas se quitan antes de fundir los tramos y de contar.
    assert (nueva.index("CREATE TEMP TABLE tmp_un_nuevo AS")
            < nueva.index("DELETE FROM tmp_un_nuevo n")
            < nueva.index("CREATE TEMP TABLE tmp_un_fundido AS"))
    assert _comentario(UP) != _comentario(M169) and "(174)" in _comentario(UP)


def test_la_firma_no_cambia_para_niveles_refrescar() -> None:
    cabecera = re.compile(r"^CREATE (?:OR REPLACE )?FUNCTION geo\.refrescar_niveles\((.*?)\$\$",
                          re.DOTALL)
    nueva = _plano(cabecera.match(_funcion(UP)).group(1))
    vieja = _plano(cabecera.match(_funcion(M169)).group(1))
    assert nueva == vieja
    # niveles.refrescar lee las seis columnas por posición.
    assert re.search(r'\("cartografia", "ubicaciones", "altas", "bajas", "niveles",\s+"dudosas"\)',
                     inspect.getsource(niveles.refrescar))


def test_el_down_devuelve_la_169_letra_a_letra() -> None:
    vieja = _funcion(M169).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    assert vieja + "\n\n" + _comentario(M169) in DOWN
    sentencias = _sentencias(DOWN)
    funcion = next(i for i, s in enumerate(sentencias)
                   if s.startswith("CREATE OR REPLACE FUNCTION geo.refrescar_niveles("))
    refresco = next(i for i, s in enumerate(sentencias) if s.startswith("DO $$"))
    # La función, el refresco (que aún lee la tabla) y la tabla, la última.
    assert funcion < refresco < len(sentencias) - 1
    assert sentencias[-1] == "DROP TABLE IF EXISTS geo.ubicacion_excluida;"


def test_solo_refresca_en_una_bd_pequena_y_las_cartografias_con_exclusiones() -> None:
    for sql in (UP, DOWN):
        bloques = [s for s in _sentencias(sql) if s.startswith("DO $$")]
        assert len(bloques) == 1
        bloque = bloques[0]
        # El umbral de la 169: contar hasta 100.001 aristas de cartografía.
        assert ("IF (SELECT count(*) FROM (SELECT 1 FROM geo.entidad_jerarquia j WHERE j.fuente_id "
                "IN (SELECT f.fuente_id FROM geo.cartografia_fuente f) LIMIT 100001) x) <= 100000 "
                "THEN") in bloque
        assert ("FOR v_c IN SELECT DISTINCT x.cartografia_id FROM geo.ubicacion_excluida x "
                "ORDER BY 1 LOOP PERFORM * FROM geo.refrescar_niveles(v_c); END LOOP;") in bloque
        # Fuera de la función y del refresco, ni se borra ni se reescribe nada, ni se confirma.
        for s in _sentencias(sql):
            if s.startswith(("CREATE OR REPLACE FUNCTION", "DO $$")):
                continue
            assert not re.match(r"(BEGIN|COMMIT|ROLLBACK|LOCK|DELETE|UPDATE|TRUNCATE|VACUUM)\b",
                                s), s
            if s.startswith("DROP"):
                assert sql is DOWN and s == "DROP TABLE IF EXISTS geo.ubicacion_excluida;", s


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


@pytest.fixture
def en_173(conn):
    """La BD como antes de la 174 (aplica el down dentro de la transacción si hace falta)."""
    if conn.execute("SELECT to_regclass('geo.ubicacion_excluida') IS NOT NULL").fetchone()[0]:
        conn.execute(DOWN)
    return conn


def _pequena(conn) -> bool:
    return conn.execute(
        "SELECT count(*) <= 100000 FROM (SELECT 1 FROM geo.entidad_jerarquia j"
        " WHERE j.fuente_id IN (SELECT f.fuente_id FROM geo.cartografia_fuente f)"
        " LIMIT 100001) x").fetchone()[0]


def _forma(conn) -> dict[str, object]:
    return {
        "funcion": conn.execute(
            "SELECT md5(pg_get_functiondef('geo.refrescar_niveles(text)'::regprocedure)),"
            " obj_description('geo.refrescar_niveles(text)'::regprocedure, 'pg_proc')").fetchone(),
        "tabla": conn.execute("SELECT to_regclass('geo.ubicacion_excluida')::text").fetchone()[0],
    }


CA, CB = "prueba_174_a", "prueba_174_b"
DIV, BAJO = "prueba_174_div", "prueba_174_bajo"
ESQUEMA = "prueba_174"
CON_CODIGO = "INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo) VALUES (%s, %s, 'RX')"


def _entidad(conn, nombre: str, origen: str = "world.admin_area") -> int:
    """Una entidad de prueba; la clase la pone el trigger de la 168 por su origen."""
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    return conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, %s, %s) RETURNING id",
        (ent, f"prueba 174 · {nombre}", origen, str(ent))).fetchone()[0]


def _arista(conn, padre: int, hijo: int, fuente: str) -> None:
    conn.execute("INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, fuente_id)"
                 " VALUES (%s, %s, %s)", (padre, hijo, fuente))


def _arbol(conn) -> dict[str, int]:
    """Un país con dos cartografías de las mismas fuentes (DIV en 1-2, BAJO en la 3):

    pais ─ rx ─ dx ─ mx          rx lleva el código prueba_174:RX
         │    └ d3               d3 cuelga a la vez de rx y de r1 (rx < r1: sin exclusión, gana rx)
         ├ r1 ─ d1 ─ m1, m2
         │    └ d3
         └ r2 ─ d2
    """
    for c, orden in ((CA, 998), (CB, 999)):
        conn.execute("INSERT INTO geo.cartografia (id, nombre, proveedor, orden)"
                     " VALUES (%s, 'prueba', 'prueba', %s)", (c, orden))
        conn.execute("INSERT INTO geo.cartografia_fuente VALUES (%s, %s, 1, 2), (%s, %s, 3, 3)",
                     (c, DIV, c, BAJO))
    e = {"pais": _entidad(conn, "país", "world.country")}
    for n in ("rx", "r1", "r2", "dx", "d1", "d2", "d3", "mx", "m1", "m2"):
        e[n] = _entidad(conn, n)
    conn.execute(CON_CODIGO, (e["rx"], ESQUEMA))
    for padre, hijo in (("pais", "rx"), ("pais", "r1"), ("pais", "r2"), ("rx", "dx"),
                        ("rx", "d3"), ("r1", "d3"), ("r1", "d1"), ("r2", "d2")):
        _arista(conn, e[padre], e[hijo], DIV)
    for padre, hijo in (("dx", "mx"), ("d1", "m1"), ("d1", "m2")):
        _arista(conn, e[padre], e[hijo], BAJO)
    return e


def _filas(conn, c: str) -> dict[int, tuple]:
    return {r[0]: r[1:] for r in conn.execute(
        "SELECT entidad_id, padre_id, pais_id, profundidad, camino, vigencia::text"
        "  FROM geo.ubicacion_nivel WHERE cartografia_id = %s", (c,)).fetchall()}


def _recuento(conn, ambito: int, c: str) -> dict[int, int]:
    return dict(conn.execute(
        "SELECT profundidad_rel, n_unidades FROM geo.nivel_local"
        " WHERE ambito_id = %s AND cartografia_id = %s AND n_unidades IS NOT NULL",
        (ambito, c)).fetchall())


def _refrescar(conn, c: str) -> tuple[int, int]:
    return conn.execute("SELECT altas, bajas FROM geo.refrescar_niveles(%s)", (c,)).fetchone()


def _excluir(conn, c: str, codigo: str = "RX") -> None:
    conn.execute("INSERT INTO geo.ubicacion_excluida VALUES (%s, %s, %s, 'prueba 174')",
                 (c, ESQUEMA, codigo))


@con_bd
def test_bd_la_exclusion_quita_la_unidad_y_lo_que_cuelga(en_173) -> None:
    conn = en_173
    conn.execute(UP)
    e = _arbol(conn)
    p = e["pais"]
    _refrescar(conn, CA)
    todas = _filas(conn, CA)
    assert todas[e["d3"]][:4] == (e["rx"], p, 2, [p, e["rx"]])  # sin exclusión, bajo rx
    assert _recuento(conn, p, CA) == {1: 3, 2: 4, 3: 3}

    _excluir(conn, CA)
    # Fuera rx, dx y mx; d3 cambia de posición (una baja y un alta).
    assert _refrescar(conn, CA) == (1, 4)
    filas = _filas(conn, CA)
    assert set(todas) - set(filas) == {e["rx"], e["dx"], e["mx"]}
    # d3 se queda con la posición que no pasa por rx, en vez de perderse.
    assert filas[e["d3"]][:4] == (e["r1"], p, 2, [p, e["r1"]])
    assert all(filas[k] == todas[k] for k in filas if k != e["d3"])
    assert _recuento(conn, p, CA) == {1: 2, 2: 3, 3: 2}
    # Las lecturas de la 169/171 ya no la ven.
    assert conn.execute("SELECT profundidad, n_unidades FROM geo.niveles_de(%s, %s)", (p, CA)
                        ).fetchall() == [(1, 2), (2, 3), (3, 2)]
    assert {h[0] for h in conn.execute("SELECT entidad_id FROM geo.hijas_de(%s, %s)", (p, CA)
                                       ).fetchall()} == {e["r1"], e["r2"]}
    assert conn.execute("SELECT geo.profundidad_de(%s, %s), geo.entidad_en_cartografia(%s, %s)",
                        (e["rx"], CA, e["rx"], CA)).fetchone() == (None, None)
    # La entidad no se borra: sigue con su código y su arista, y su token la resuelve.
    assert conn.execute("SELECT geo.ubicacion_de(%s)", (f"{ESQUEMA}:RX",)).fetchone() == (e["rx"],)
    assert conn.execute("SELECT count(*) FROM geo.entidad_jerarquia WHERE hijo_id = %s",
                        (e["rx"],)).fetchone() == (1,)
    # Por diferencia: una segunda pasada no toca nada.
    assert _refrescar(conn, CA) == (0, 0)
    # Sin la fila, vuelve todo.
    conn.execute("DELETE FROM geo.ubicacion_excluida WHERE cartografia_id = %s", (CA,))
    assert _refrescar(conn, CA) == (4, 1)
    assert _filas(conn, CA) == todas


@con_bd
def test_bd_una_exclusion_de_otra_cartografia_no_afecta(en_173) -> None:
    conn = en_173
    conn.execute(UP)
    e = _arbol(conn)
    _refrescar(conn, CA)
    _refrescar(conn, CB)
    a, b = _filas(conn, CA), _filas(conn, CB)
    _excluir(conn, CB)
    assert _refrescar(conn, CA) == (0, 0)
    assert _filas(conn, CA) == a
    assert _refrescar(conn, CB) == (1, 4)
    assert set(b) - set(_filas(conn, CB)) == {e["rx"], e["dx"], e["mx"]}
    # Un código que no lleva nadie no quita nada.
    _excluir(conn, CA, "NADIE")
    assert _refrescar(conn, CA) == (0, 0)


@con_bd
def test_bd_la_exclusion_alcanza_a_las_equivalentes(en_173) -> None:
    """El código lo lleva la canónica, que no está en la cartografía; rx es su equivalente (171)."""
    conn = en_173
    conn.execute(UP)
    e = _arbol(conn)
    otra = _entidad(conn, "rx de otra cartografía")
    conn.execute("DELETE FROM geo.entidad_codigo WHERE entidad_id = %s", (e["rx"],))
    conn.execute(CON_CODIGO, (otra, ESQUEMA))
    conn.execute("UPDATE geo.entidad SET canonica_id = %s WHERE id = %s", (otra, e["rx"]))
    _refrescar(conn, CA)
    _excluir(conn, CA)
    _refrescar(conn, CA)
    assert not {e["rx"], e["dx"], e["mx"]} & set(_filas(conn, CA))


@con_bd
def test_bd_la_semilla_quita_la_20_del_ine_en_el_ign(en_173) -> None:
    """La fila de la migración, con un país de prueba en ign_es: fuera la 20 y lo suyo."""
    conn = en_173
    if conn.execute("SELECT EXISTS (SELECT 1 FROM geo.entidad_codigo"
                    " WHERE esquema = 'ine_ccaa' AND codigo = '20')").fetchone()[0]:
        pytest.skip("la BD ya tiene la 20 del INE")
    fuente = conn.execute("SELECT fuente_id FROM geo.cartografia_fuente WHERE cartografia_id ="
                          " 'ign_es' AND profundidad_desde = 1").fetchone()[0]
    p = _entidad(conn, "país", "world.country")
    c1, c20, hija = (_entidad(conn, n, "geo.comunidad_autonoma") for n in ("c1", "c20", "hija"))
    conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo) VALUES"
                 " (%s, 'ine_ccaa', '20')", (c20,))
    for padre, hijo in ((p, c1), (p, c20), (c20, hija)):
        _arista(conn, padre, hijo, fuente)
    _refrescar(conn, "ign_es")
    assert {c1, c20, hija} <= set(_filas(conn, "ign_es"))
    conn.execute(UP)
    if not _pequena(conn):
        _refrescar(conn, "ign_es")  # en una BD grande lo hace niveles-refrescar
    filas = _filas(conn, "ign_es")
    assert c1 in filas and not {c20, hija} & set(filas)
    assert _recuento(conn, p, "ign_es") == {1: 1}


@con_bd
def test_bd_permisos_de_app_web(en_173) -> None:
    conn = en_173
    conn.execute(UP)
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web')"
                        ).fetchone()[0]:
        pytest.skip("la BD no tiene el rol app_web (148)")
    assert conn.execute("SELECT has_table_privilege('app_web', 'geo.ubicacion_excluida', 'SELECT'),"
                        " has_table_privilege('app_web', 'geo.ubicacion_excluida', 'INSERT')"
                        ).fetchone() == (True, False)


@con_bd
def test_bd_el_down_deja_todo_como_antes(en_173) -> None:
    conn = en_173
    e = _arbol(conn)
    _refrescar(conn, CA)
    antes, filas_antes = _forma(conn), _filas(conn, CA)
    recuento_antes = _recuento(conn, e["pais"], CA)
    conn.execute(UP)
    assert _forma(conn) != antes
    _excluir(conn, CA)
    _refrescar(conn, CA)
    assert _filas(conn, CA) != filas_antes
    conn.execute(DOWN)
    assert _forma(conn) == antes
    if _pequena(conn):
        # El down ya la ha refrescado (con la función de la 169): nada que hacer.
        assert _filas(conn, CA) == filas_antes
    _refrescar(conn, CA)
    assert _filas(conn, CA) == filas_antes
    assert _recuento(conn, e["pais"], CA) == recuento_antes
