"""Migración 167 (catálogo de cartografías, fase 3): guardas estáticas y, con BD, el efecto.

Las guardas estáticas corren siempre (también en el CI sin BD), como `test_escenario_tipo.py`:
leen el SQL de `db/migrations`.

* el up crea `geo.cartografia`, `geo.cartografia_fuente` y `geo.ambito_cartografia` con sus
  únicos parciales (una de defecto; una de defecto por ámbito) y siembra el catálogo del plan;
* España se resuelve por su código ISO, nunca por id (vale en el VPS), y la misma fila la
  repite `scripts/sembrar_ambito_cartografia.sql` para una BD levantada desde el baseline;
* `geo.etiqueta_nivel` sube por `geo.fuentes_de_reserva` en vez de por el literal CGAZ (ING-31):
  el literal ya no aparece fuera de las semillas, y el resto de la función es el de la 142;
* `app_web` lee las tres tablas (GRANT explícito, como la 159);
* el down devuelve la función de la 142 letra a letra y deshace lo demás.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final (no deja nada); si la BD ya está en la 167, aplican el down dentro de ella.
El FK a `geo.entidad` toma SHARE ROW EXCLUSIVE hasta el ROLLBACK y algunas siembran entidades:
úsalas con una BD desechable (baseline + migraciones), no con la que sirve a la web.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_catalogo_cartografias.py
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import pytest

CGAZ = "geoboundaries_cgaz"
CARTOGRAFIAS = {CGAZ, "natural_earth", "ign_es", "un_m49", "openhistoricalmap",
                "cliopatria", "historical_basemaps", "cshapes_2_0", "chronoatlas"}
CON_FECHA = {"openhistoricalmap", "cliopatria", "historical_basemaps", "cshapes_2_0",
             "chronoatlas"}
# Las del plan (§ A.1, 167), con sus profundidades.
FUENTES_DEL_PLAN = {
    (CGAZ, CGAZ, 1, 2),
    (CGAZ, "geoboundaries_gbopen", 3, 5),
    ("ign_es", "ign_cnig_lineas_limite", 1, 3),
    ("ign_es", "ine_cartografia_seccionado", 4, 4),
}
RESERVA_DE_HOY = [CGAZ, "geoboundaries_gbopen"]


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


def _sin_literales(sql: str) -> str:
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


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


def _sentencia(sql: str, inicio: str) -> str:
    """La única sentencia (sin comentarios, en una línea) que empieza por `inicio`."""
    encontradas = [s for s in _sentencias(sql) if s.startswith(inicio)]
    assert len(encontradas) == 1, f"esperaba una sentencia {inicio!r}, hay {len(encontradas)}"
    return encontradas[0]


def _funcion(sql: str, nombre: str) -> str:
    """El bloque `CREATE [OR REPLACE] FUNCTION <nombre>( … $$;` tal cual está en el fichero."""
    m = re.search(rf"^CREATE (?:OR REPLACE )?FUNCTION {re.escape(nombre)}\(.*?^\$\$;$", sql,
                  re.DOTALL | re.MULTILINE)
    assert m, f"no encuentro {nombre}"
    return m.group(0)


def _valores(sql: str, tabla: str) -> list[list[object]]:
    """Filas del `INSERT INTO <tabla> (…) VALUES (…), (…)` como listas de literales Python."""
    sentencia = _sentencia(sql, f"INSERT INTO {tabla} ")
    cuerpo = sentencia[sentencia.index(" VALUES ") + len(" VALUES "):]
    filas: list[list[object]] = []
    fila: list[object] | None = None
    i = 0
    while i < len(cuerpo):
        c = cuerpo[i]
        if c == "(" and fila is None:
            fila = []
        elif c == ")" and fila is not None:
            filas.append(fila)
            fila = None
        elif fila is not None and c == "'":
            fin = i + 1
            while True:
                fin = cuerpo.index("'", fin)
                if cuerpo[fin + 1: fin + 2] != "'":
                    break
                fin += 2
            fila.append(cuerpo[i + 1: fin].replace("''", "'"))
            i = fin
        elif fila is not None and (m := re.match(r"-?\d+|NULL|true|false", cuerpo[i:])):
            palabra = m.group(0)
            constantes = {"NULL": None, "true": True, "false": False}
            fila.append(constantes[palabra] if palabra in constantes else int(palabra))
            i += len(palabra) - 1
        elif fila is None and c not in " ,":
            break  # ON CONFLICT …
        i += 1
    return filas


def _cartografias() -> dict[str, dict[str, object]]:
    columnas = ("id", "nombre", "proveedor", "licencia_fuente", "defecto", "con_fecha",
                "reserva_id", "orden")
    up = _migracion("167", "up")
    assert f"INSERT INTO geo.cartografia ({', '.join(columnas)}) VALUES" in _plano(up)
    filas = _valores(up, "geo.cartografia")
    assert all(len(f) == len(columnas) for f in filas), filas
    return {f[0]: dict(zip(columnas, f, strict=True)) for f in filas}


def _fuentes() -> set[tuple[object, ...]]:
    return {tuple(f) for f in _valores(_migracion("167", "up"), "geo.cartografia_fuente")}


# ── Guardas estáticas: el esquema ───────────────────────────────────────────────────


def test_el_up_crea_las_tres_tablas() -> None:
    up = _plano(_migracion("167", "up"))
    for columna in ("id text PRIMARY KEY", "nombre text NOT NULL", "proveedor text NOT NULL",
                    "licencia_fuente text", "defecto boolean NOT NULL DEFAULT false",
                    "con_fecha boolean NOT NULL DEFAULT false",
                    "reserva_id text REFERENCES geo.cartografia(id)", "orden smallint NOT NULL",
                    "CHECK (reserva_id <> id)"):
        assert columna in _sentencia(up, "CREATE TABLE geo.cartografia ("), columna
    fuente = _sentencia(up, "CREATE TABLE geo.cartografia_fuente (")
    for columna in ("cartografia_id text NOT NULL REFERENCES geo.cartografia(id)",
                    "fuente_id text NOT NULL", "profundidad_desde smallint NOT NULL",
                    "profundidad_hasta smallint NOT NULL",
                    "PRIMARY KEY (cartografia_id, fuente_id)",
                    "CHECK (profundidad_desde <= profundidad_hasta)",
                    "EXCLUDE USING gist ( cartografia_id WITH =, "
                    "int4range(profundidad_desde, profundidad_hasta, '[]') WITH &&)"):
        assert columna in fuente, columna
    ambito = _sentencia(up, "CREATE TABLE geo.ambito_cartografia (")
    for columna in ("ambito_id bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE",
                    "cartografia_id text NOT NULL REFERENCES geo.cartografia(id)",
                    "defecto boolean NOT NULL DEFAULT false",
                    "PRIMARY KEY (ambito_id, cartografia_id)"):
        assert columna in ambito, columna


def test_una_de_defecto_y_una_por_ambito() -> None:
    up = _plano(_migracion("167", "up"))
    assert ("CREATE UNIQUE INDEX ux_cartografia_defecto ON geo.cartografia (defecto) "
            "WHERE defecto;") in up
    assert ("CREATE UNIQUE INDEX ux_ambito_cartografia_defecto ON geo.ambito_cartografia "
            "(ambito_id) WHERE defecto;") in up


def test_app_web_lee_las_tres_tablas() -> None:
    up = _plano(_migracion("167", "up"))
    assert ("GRANT SELECT ON geo.cartografia, geo.cartografia_fuente, geo.ambito_cartografia "
            "TO app_web;") in up


# ── Guardas estáticas: las semillas ─────────────────────────────────────────────────


def test_las_cartografias_del_plan() -> None:
    cartografias = _cartografias()
    assert set(cartografias) == CARTOGRAFIAS
    assert [c for c, f in cartografias.items() if f["defecto"]] == [CGAZ]
    assert {c for c, f in cartografias.items() if f["con_fecha"]} == CON_FECHA
    assert all(f["nombre"] and f["proveedor"] for f in cartografias.values())


def test_las_cuatro_de_la_160_son_sus_interpretaciones() -> None:
    insercion = _sentencia(_migracion("160", "up"), "INSERT INTO hist.interpretation ")
    interpretaciones = set(re.findall(r"(?:VALUES|,) \('([a-z0-9_]+)'", insercion))
    assert interpretaciones == CON_FECHA - {"openhistoricalmap"}


def test_la_reserva_apunta_a_una_cartografia_sembrada() -> None:
    cartografias = _cartografias()
    for c, f in cartografias.items():
        assert f["reserva_id"] is None or f["reserva_id"] in cartografias, c
        assert f["reserva_id"] != c
    # Hoy todo sube por CGAZ: las modernas lo declaran; la de defecto y las históricas, sin
    # reserva, caen en la de defecto.
    assert {c for c, f in cartografias.items() if f["reserva_id"] == CGAZ} == {
        "ign_es", "natural_earth", "un_m49"}


def test_el_orden_es_el_de_la_gestion_de_territorios() -> None:
    # web/lib/core/territorios.ts (NIV-79): IGN, CGAZ, Natural Earth, M49; luego el resto.
    cartografias = _cartografias()
    orden = sorted(cartografias, key=lambda c: (cartografias[c]["orden"], c))
    assert orden[:4] == ["ign_es", CGAZ, "natural_earth", "un_m49"]
    assert set(orden[4:]) == CON_FECHA
    assert len({f["orden"] for f in cartografias.values()}) == len(cartografias)


def test_las_fuentes_del_plan_y_sin_solape() -> None:
    fuentes = _fuentes()
    assert fuentes >= FUENTES_DEL_PLAN
    # Las otras dos modernas declaran la suya; las históricas no declaran ninguna (sus lindes
    # viven en hist.* por interpretación).
    assert fuentes - FUENTES_DEL_PLAN == {("natural_earth", "natural_earth", 1, 1),
                                         ("un_m49", "un_m49", -2, -1)}
    assert {f[0] for f in fuentes} <= CARTOGRAFIAS - CON_FECHA
    for c in {f[0] for f in fuentes}:
        rangos = sorted((f[2], f[3]) for f in fuentes if f[0] == c)
        assert all(d <= h for d, h in rangos), c
        assert all(a[1] < b[0] for a, b in zip(rangos, rangos[1:], strict=False)), c


def test_espana_se_resuelve_por_codigo() -> None:
    up = _migracion("167", "up")
    insercion = _sentencia(up, "INSERT INTO geo.ambito_cartografia ")
    assert ("SELECT geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP'), 'ign_es', true "
            "WHERE geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP') IS NOT NULL") in insercion
    # Ni el id de España en el PC ni ningún otro id fijo.
    assert not re.search(r"\b\d{4,}\b", _sin_literales(_sin_comentarios(up)))
    # Una BD levantada desde el baseline no tiene países al migrar: el bootstrap lo recuerda.
    assert "scripts/sembrar_ambito_cartografia.sql" in (_raiz() / "bootstrap.sh").read_text(
        encoding="utf-8")


def test_el_script_de_siembra_repite_el_insert_de_la_167() -> None:
    insercion = _sentencia(_migracion("167", "up"), "INSERT INTO geo.ambito_cartografia ")
    for base in (Path("/scripts"), Path(__file__).resolve().parents[2] / "scripts"):
        script = base / "sembrar_ambito_cartografia.sql"
        if script.is_file():
            texto = script.read_text(encoding="utf-8")
            assert _sentencia(texto, "INSERT INTO geo.ambito_cartografia ") == insercion
            return
    pytest.skip("no se encuentra scripts/sembrar_ambito_cartografia.sql")


# ── Guardas estáticas: etiqueta_nivel ───────────────────────────────────────────────


def test_el_literal_cgaz_solo_queda_en_las_semillas() -> None:
    sentencias = _sentencias(_migracion("167", "up"))
    semillas = [s for s in sentencias if s.startswith(("INSERT INTO geo.cartografia ",
                                                       "INSERT INTO geo.cartografia_fuente "))]
    assert len(semillas) == 2
    resto = " ".join(s for s in sentencias if s not in semillas)
    assert CGAZ not in resto
    assert "geoboundaries_gbopen" not in resto


def test_etiqueta_nivel_sube_por_la_reserva() -> None:
    funcion = _plano(_funcion(_migracion("167", "up"), "geo.etiqueta_nivel"))
    assert "geo.fuentes_de_reserva(j.fuente_id) AS reserva" in funcion
    assert "j.fuente_id = ANY (s.reserva)" in funcion
    assert "j3.fuente_id = ANY (s.reserva)" in funcion


def test_etiqueta_nivel_es_la_de_la_142_salvo_la_subida() -> None:
    nueva = _plano(_funcion(_migracion("167", "up"), "geo.etiqueta_nivel"))
    vieja = _plano(_funcion(_migracion("142", "up"), "geo.etiqueta_nivel"))

    def partes(f: str) -> tuple[str, str]:
        i = f.index("SELECT DISTINCT ON")
        return f[: f.index("WITH RECURSIVE")], f[i:]

    # Misma firma y misma selección final: solo cambia la subida.
    assert partes(nueva) == partes(vieja)


def test_el_down_devuelve_la_142_y_deshace_lo_demas() -> None:
    down = _migracion("167", "down")
    vieja = _funcion(_migracion("142", "up"), "geo.etiqueta_nivel")
    assert vieja in down, "el down tiene que traer la función de la 142 letra a letra"
    plano = _plano(down)
    pasos = [plano.index(_plano(vieja)),
             plano.index("DROP FUNCTION IF EXISTS geo.fuentes_de_reserva(text);"),
             plano.index("DROP TABLE IF EXISTS geo.ambito_cartografia;"),
             plano.index("DROP TABLE IF EXISTS geo.cartografia_fuente;"),
             plano.index("DROP TABLE IF EXISTS geo.cartografia;")]
    assert pasos == sorted(pasos)


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            # Si alguien tiene las tablas, mejor fallar que hacer cola delante de él.
            c.execute("SET LOCAL lock_timeout = '2s'")
            yield c
        finally:
            c.rollback()


def _aplicar(conn, sufijo: str) -> None:
    conn.execute(_migracion("167", sufijo))


def _hay_catalogo(conn) -> bool:
    return conn.execute("SELECT to_regclass('geo.cartografia') IS NOT NULL").fetchone()[0]


def _forma(conn) -> dict[str, object]:
    """Lo que la 167 toca: la función, y si existen sus tablas y su función nueva."""
    return {
        "etiqueta_nivel": conn.execute(
            "SELECT pg_get_functiondef('geo.etiqueta_nivel(bigint, text)'::regprocedure)"
        ).fetchone()[0],
        "objetos": conn.execute(
            "SELECT to_regclass('geo.cartografia'), to_regclass('geo.cartografia_fuente'),"
            " to_regclass('geo.ambito_cartografia'),"
            " to_regprocedure('geo.fuentes_de_reserva(text)')"
        ).fetchone(),
    }


@pytest.fixture
def en_165(conn):
    """La BD como antes de la 167 (aplica el down dentro de la transacción si hace falta).

    Con la 169 aplicada, primero su down: geo.nivel_local y geo.ubicacion_nivel apuntan al
    catálogo y el de la 167 no podría quitarlo."""
    if conn.execute("SELECT to_regclass('geo.ubicacion_nivel') IS NOT NULL").fetchone()[0]:
        conn.execute(_migracion("169", "down"))
    if _hay_catalogo(conn):
        _aplicar(conn, "down")
    return conn


def _espana(conn) -> int | None:
    return conn.execute(
        "SELECT geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP')").fetchone()[0]


def _entidad(conn, nombre: str) -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')",
                 (ent,))
    return conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre) VALUES (%s, 'territorio', %s)"
        " RETURNING id", (ent, f"prueba 167 · {nombre}")
    ).fetchone()[0]


def _reserva(conn, fuente: str) -> list[str]:
    return conn.execute("SELECT geo.fuentes_de_reserva(%s)", (fuente,)).fetchone()[0]


@con_bd
def test_bd_el_up_siembra_el_catalogo(en_165) -> None:
    conn = en_165
    _aplicar(conn, "up")
    filas = {f[0]: f[1:] for f in conn.execute(
        "SELECT id, defecto, con_fecha, reserva_id FROM geo.cartografia").fetchall()}
    assert set(filas) == CARTOGRAFIAS
    assert [c for c, (defecto, _, _) in filas.items() if defecto] == [CGAZ]
    assert {c for c, (_, con_fecha, _) in filas.items() if con_fecha} == CON_FECHA
    fuentes = set(conn.execute(
        "SELECT cartografia_id, fuente_id, profundidad_desde, profundidad_hasta"
        " FROM geo.cartografia_fuente").fetchall())
    assert fuentes >= FUENTES_DEL_PLAN
    ambitos = conn.execute(
        "SELECT ambito_id, cartografia_id, defecto FROM geo.ambito_cartografia").fetchall()
    espana = _espana(conn)
    assert ambitos == ([(espana, "ign_es", True)] if espana else [])


@con_bd
def test_bd_las_restricciones(en_165) -> None:
    import psycopg

    conn = en_165
    _aplicar(conn, "up")
    rechazos = [
        (psycopg.errors.UniqueViolation,
         "UPDATE geo.cartografia SET defecto = true WHERE id = 'natural_earth'"),
        (psycopg.errors.CheckViolation,
         "UPDATE geo.cartografia SET reserva_id = id WHERE id = 'ign_es'"),
        (psycopg.errors.ForeignKeyViolation,
         "UPDATE geo.cartografia SET reserva_id = 'no_existe' WHERE id = 'ign_es'"),
        (psycopg.errors.CheckViolation,
         "INSERT INTO geo.cartografia (id, nombre, proveedor, orden) VALUES ('Mal', 'x', 'y', 1)"),
        (psycopg.errors.ExclusionViolation,
         "INSERT INTO geo.cartografia_fuente VALUES ('ign_es', 'prueba_167', 3, 5)"),
        (psycopg.errors.CheckViolation,
         "INSERT INTO geo.cartografia_fuente VALUES ('ign_es', 'prueba_167', 6, 5)"),
    ]
    for error, sql in rechazos:
        with pytest.raises(error), conn.transaction():
            conn.execute(sql)
    # Una de defecto por ámbito, y las que se quieran sin serlo.
    ambito = _entidad(conn, "ámbito")
    conn.execute("INSERT INTO geo.ambito_cartografia VALUES (%s, 'natural_earth', true),"
                 " (%s, %s, false)", (ambito, ambito, CGAZ))
    with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
        conn.execute("INSERT INTO geo.ambito_cartografia VALUES (%s, 'ign_es', true)", (ambito,))


@con_bd
def test_bd_fuentes_de_reserva(en_165) -> None:
    conn = en_165
    _aplicar(conn, "up")
    # Hoy, cualquier fuente (de una cartografía o de ninguna) sube por la de defecto.
    for fuente in (CGAZ, "geoboundaries_gbopen", "ign_cnig_lineas_limite",
                   "ine_cartografia_seccionado", "natural_earth", "un_m49",
                   "ign_cnig_nomenclator", "mir_infoelectoral_resultados", "no_existe"):
        assert _reserva(conn, fuente) == RESERVA_DE_HOY, fuente
    # La reserva es dato: el IGN pasa a subir por Natural Earth.
    conn.execute("UPDATE geo.cartografia SET reserva_id = 'natural_earth' WHERE id = 'ign_es'")
    assert _reserva(conn, "ine_cartografia_seccionado") == ["natural_earth"]
    assert _reserva(conn, "natural_earth") == RESERVA_DE_HOY
    # Sin cartografía de defecto no hay reserva para quien no declara la suya.
    conn.execute("UPDATE geo.cartografia SET defecto = false")
    assert _reserva(conn, "no_existe") == []
    assert _reserva(conn, "ine_cartografia_seccionado") == ["natural_earth"]


def _grafo(conn) -> dict[str, int]:
    """Sección → municipio, que cuelga de dos padres: uno por CGAZ y otro por otra fuente.

    La fuente de la sección no tiene arista desde el municipio: el padre lo decide la reserva.
    Cada padre etiqueta la profundidad 2 con su nombre, para ver por dónde subió.
    """
    e = {n: _entidad(conn, n) for n in ("pais", "por_cgaz", "por_otra", "municipio", "seccion")}
    for padre, hijo, fuente in (("municipio", "seccion", "prueba_167_sec"),
                                ("por_cgaz", "municipio", CGAZ),
                                ("por_otra", "municipio", "prueba_167_otra"),
                                ("pais", "por_cgaz", CGAZ),
                                ("pais", "por_otra", "prueba_167_otra")):
        conn.execute("INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, fuente_id)"
                     " VALUES (%s, %s, %s)", (e[padre], e[hijo], fuente))
    for padre in ("por_cgaz", "por_otra"):
        conn.execute("INSERT INTO geo.nivel_local (ambito_id, profundidad_rel, label_sing,"
                     " label_plur) VALUES (%s, 2, %s, %s)", (e[padre], padre, padre))
    return e


def _etiqueta(conn, entidad: int) -> list[tuple]:
    return conn.execute("SELECT * FROM geo.etiqueta_nivel(%s) ORDER BY fuente_id",
                        (entidad,)).fetchall()


@con_bd
def test_bd_etiqueta_nivel_sube_por_la_reserva(en_165) -> None:
    conn = en_165
    e = _grafo(conn)
    antes = _etiqueta(conn, e["seccion"])
    assert [f[3] for f in antes] == ["por_cgaz"]  # la 142: por el literal CGAZ
    _aplicar(conn, "up")
    assert _etiqueta(conn, e["seccion"]) == antes  # la reserva de hoy es CGAZ
    # La fuente de la sección entra en una cartografía cuya reserva es la de la otra fuente.
    conn.execute("INSERT INTO geo.cartografia (id, nombre, proveedor, orden) VALUES"
                 " ('prueba_167_otra', 'otra', 'prueba', 101)")
    conn.execute("INSERT INTO geo.cartografia (id, nombre, proveedor, reserva_id, orden) VALUES"
                 " ('prueba_167', 'prueba', 'prueba', 'prueba_167_otra', 100)")
    conn.execute("INSERT INTO geo.cartografia_fuente VALUES"
                 " ('prueba_167', 'prueba_167_sec', 4, 4),"
                 " ('prueba_167_otra', 'prueba_167_otra', 1, 2)")
    assert [f[3] for f in _etiqueta(conn, e["seccion"])] == ["por_otra"]
    # Sin arista de la reserva en el municipio, cualquiera (como la 131).
    conn.execute("DELETE FROM geo.cartografia_fuente WHERE cartografia_id = 'prueba_167_otra'")
    assert {f[3] for f in _etiqueta(conn, e["seccion"])} <= {"por_cgaz", "por_otra"}
    _aplicar(conn, "down")
    assert _etiqueta(conn, e["seccion"]) == antes


@con_bd
def test_bd_etiqueta_nivel_igual_en_una_muestra(en_165) -> None:
    """Con datos de verdad: España, Francia y EE. UU., tres entidades por fuente y profundidad."""
    conn = en_165
    muestra = [r[0] for r in conn.execute(
        """WITH RECURSIVE baja AS (
               SELECT p.id AS pais, p.id AS ent, 0 AS prof, NULL::text AS fuente
                 FROM (SELECT geo.entidad_por_codigo('iso_3166_1_alpha3', c) AS id
                         FROM unnest(ARRAY['ESP', 'FRA', 'USA']) AS c) p
                WHERE p.id IS NOT NULL
               UNION
               SELECT b.pais, j.hijo_id, b.prof + 1, j.fuente_id
                 FROM baja b JOIN geo.entidad_jerarquia j ON j.padre_id = b.ent
                  AND j.tipo = 'contiene'
                WHERE b.prof < 6)
           SELECT DISTINCT ent FROM (
               SELECT ent, row_number() OVER (PARTITION BY pais, prof, fuente
                                              ORDER BY md5(ent::text)) AS n
                 FROM baja) x
            WHERE n <= 3 ORDER BY ent""").fetchall()]
    if len(muestra) < 10:
        pytest.skip("la BD no tiene la jerarquía de España, Francia y EE. UU.")
    antes = {ent: _etiqueta(conn, ent) for ent in muestra}
    _aplicar(conn, "up")
    despues = {ent: _etiqueta(conn, ent) for ent in muestra}
    assert despues == antes


@con_bd
def test_bd_permisos_de_app_web(en_165) -> None:
    conn = en_165
    _aplicar(conn, "up")
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web')"
                        ).fetchone()[0]:
        pytest.skip("la BD no tiene el rol app_web (148)")
    for tabla in ("geo.cartografia", "geo.cartografia_fuente", "geo.ambito_cartografia"):
        assert conn.execute("SELECT has_table_privilege('app_web', %s, 'SELECT')",
                            (tabla,)).fetchone()[0], tabla
        assert not conn.execute("SELECT has_table_privilege('app_web', %s, 'INSERT')",
                                (tabla,)).fetchone()[0], tabla
    assert conn.execute("SELECT has_function_privilege('app_web',"
                        " 'geo.fuentes_de_reserva(text)', 'EXECUTE')").fetchone()[0]
    # La web llama a etiqueta_nivel (agentes/lista.ts, ficha.ts): con su rol, sigue andando.
    e = _grafo(conn)
    conn.execute("SET LOCAL ROLE app_web")
    try:
        assert [f[3] for f in _etiqueta(conn, e["seccion"])] == ["por_cgaz"]
    finally:
        conn.execute("RESET ROLE")


@con_bd
def test_bd_el_down_deja_la_forma_como_estaba(en_165) -> None:
    conn = en_165
    antes = _forma(conn)
    assert antes["objetos"] == (None, None, None, None)
    _aplicar(conn, "up")
    assert _forma(conn) != antes
    _aplicar(conn, "down")
    assert _forma(conn) == antes
