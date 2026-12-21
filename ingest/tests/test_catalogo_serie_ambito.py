"""Migración 173 (ámbito en la cobertura del catálogo, fase 3): `indicadores.catalogo_serie_ambito`.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`.

* la vista nace sin poblar, lee las dos vistas del catálogo y `geo.ubicacion_nivel` (nunca
  `observacion`), casa por la canónica (la del dato, sus equivalentes y la de cada ámbito) y
  toma por ámbitos el camino y el mundo;
* su índice único (solo columnas, sin WHERE) es la clave de su GROUP BY: vale para
  `REFRESH … CONCURRENTLY`; `app_web` la lee;
* `refrescar_catalogo()` es la de la 116 (con su `SET work_mem`) con la vista al final y sin
  CONCURRENTLY mientras no esté poblada; el down devuelve la de la 116 letra a letra;
* el relleno, solo en una BD pequeña, sin leer una vista sin poblar; el único ACCESS EXCLUSIVE
  (la columna del contador), al final.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final; si la BD ya está en la 173, aplican el down dentro de ella. Siembran
entidades, cartografías, filas de `geo.ubicacion_nivel`, series y observaciones (con
`session_replication_role = replica`) y refrescan el catálogo entero: úsalas con una BD
desechable (baseline + migraciones), nunca con la que sirve a la web.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_catalogo_serie_ambito.py
"""

from __future__ import annotations

import inspect
import os
import re
import uuid
from pathlib import Path

import pytest

from datamaps_ingest import pipeline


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


def _indice(sentencias: list[str], inicio: str) -> int:
    posiciones = [i for i, s in enumerate(sentencias) if s.startswith(inicio)]
    assert len(posiciones) == 1, f"esperaba una sentencia {inicio!r}, hay {len(posiciones)}"
    return posiciones[0]


def _sentencia(sql: str, inicio: str) -> str:
    return _sentencias(sql)[_indice(_sentencias(sql), inicio)]


UP = _migracion("173", "up")
DOWN = _migracion("173", "down")
M116 = _migracion("116", "up")
VISTA = "CREATE MATERIALIZED VIEW indicadores.catalogo_serie_ambito AS"
FUNCION = "CREATE OR REPLACE FUNCTION indicadores.refrescar_catalogo("
CLAVE = ["indicador", "nivel_dato", "source_id", "metadata", "dimensiones", "cartografia_id",
         "ambito_id", "profundidad"]
COLUMNAS = ["indicador", "metadata", "dimensiones", "nivel_dato", "source_id", "cartografia_id",
            "ambito_id", "profundidad", "n_unidades", "n_obs", "anyo_desde", "anyo_hasta"]
POBLADA = ("(SELECT m.ispopulated FROM pg_catalog.pg_matviews m WHERE m.schemaname = "
           "'indicadores' AND m.matviewname = 'catalogo_serie_ambito')")


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_la_vista_nace_sin_poblar_y_lee_el_catalogo_y_los_niveles() -> None:
    vista = _sentencia(UP, VISTA)
    assert vista.endswith(" WITH NO DATA;")
    for de in ("FROM indicadores.catalogo_entidad_serie s",
               "JOIN indicadores.catalogo_serie_nivel sn ON sn.serie_id = s.serie_id",
               "JOIN indicadores.fuente_serie fs ON fs.id = s.serie_id",
               "JOIN geo.ubicacion_nivel u ON u.entidad_id = c.cruda"):
        assert de in vista, de
    # Lo caro (7 M observaciones) ya lo resumió catalogo_entidad_serie.
    assert "observacion" not in vista
    # Por la canónica: la del dato, sus equivalentes (las que la tienen por canónica) y la de
    # cada ámbito; ámbitos = el camino y el mundo, la unidad no.
    assert "coalesce(e.canonica_id, e.id) AS entidad_id" in vista
    assert "WHERE e.canonica_id IN (SELECT d.entidad_id FROM dato d)" in vista
    assert "coalesce(a.canonica_id, a.id) AS ambito_id" in vista
    assert "unnest(u.camino || (SELECT m.id FROM mundo m)) AS k(id)" in vista
    assert "SELECT min(e.id) AS id FROM geo.entidad e WHERE e.clase = 'mundo'" in vista
    # Cada unidad una vez por (cartografía, profundidad, ámbito), aunque tenga varios tramos.
    assert "SELECT DISTINCT c.canonica AS entidad_id, u.cartografia_id, u.profundidad," in vista


def test_el_indice_unico_es_la_clave_y_la_web_la_lee() -> None:
    pk = _sentencia(UP, "CREATE UNIQUE INDEX catalogo_serie_ambito_pk")
    # Solo columnas y sin WHERE: lo exige REFRESH … CONCURRENTLY.
    assert pk == ("CREATE UNIQUE INDEX catalogo_serie_ambito_pk ON "
                  f"indicadores.catalogo_serie_ambito ({', '.join(CLAVE)});")
    vista = _sentencia(UP, VISTA)
    grupo = vista[vista.rindex("GROUP BY ") + len("GROUP BY "):].removesuffix(" WITH NO DATA;")
    assert sorted(c.split(".")[1] for c in grupo.split(", ")) == sorted(CLAVE)
    assert _sentencia(UP, "CREATE INDEX catalogo_serie_ambito_ambito") == (
        "CREATE INDEX catalogo_serie_ambito_ambito ON indicadores.catalogo_serie_ambito "
        "(cartografia_id, ambito_id, profundidad);")
    assert "GRANT SELECT ON indicadores.catalogo_serie_ambito TO app_web;" in _sentencias(UP)


def test_refrescar_catalogo_es_la_116_con_la_vista_al_final() -> None:
    nueva, vieja = _sentencia(UP, FUNCION), _sentencia(M116, FUNCION)
    # Sin la cláusula SET, CREATE OR REPLACE la quitaría (116).
    assert "SET work_mem TO '256MB'" in nueva
    patron = r"REFRESH MATERIALIZED VIEW %s indicadores\.(\w+)"
    assert re.findall(patron, nueva) == re.findall(patron, vieja) + ["catalogo_serie_ambito"]
    assert re.findall(r"ANALYZE indicadores\.(\w+);", nueva) == (
        re.findall(r"ANALYZE indicadores\.(\w+);", vieja) + ["catalogo_serie_ambito"])
    # Sin poblar, sin CONCURRENTLY (no vale); poblada, el modo que se pida.
    assert ("EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_serie_ambito', "
            f"CASE WHEN {POBLADA} THEN modo ELSE '' END);") in nueva
    assert "(SELECT count(*) FROM indicadores.catalogo_serie_ambito)" in nueva
    assert "n_serie_ambito = EXCLUDED.n_serie_ambito" in nueva
    # La firma y el tipo fila, los de siempre.
    assert nueva.startswith(FUNCION + "concurrente boolean DEFAULT true) RETURNS "
                            "indicadores.catalogo_refresco LANGUAGE plpgsql")


def test_el_down_devuelve_la_116_letra_a_letra() -> None:
    # Desde la sentencia (la cabecera de la 116 nombra CREATE OR REPLACE FUNCTION en un comentario).
    assert M116[M116.index("\nCREATE OR REPLACE FUNCTION") + 1:] in DOWN
    sentencias = _sentencias(DOWN)
    funcion = _indice(sentencias, FUNCION)
    vista = sentencias.index("DROP MATERIALIZED VIEW IF EXISTS indicadores.catalogo_serie_ambito;")
    columna = sentencias.index(
        "ALTER TABLE indicadores.catalogo_refresco DROP COLUMN IF EXISTS n_serie_ambito;")
    assert funcion < vista < columna == len(sentencias) - 1


def test_el_relleno_solo_en_una_bd_pequena_sin_leer_vistas_sin_poblar() -> None:
    relleno, contador = [s for s in _sentencias(UP) if s.startswith("DO $$")]
    # Un IF dentro de otro: leer una vista sin poblar falla al preparar la consulta.
    assert relleno.startswith(
        "DO $$ BEGIN IF (SELECT bool_and(m.ispopulated) FROM pg_catalog.pg_matviews m WHERE "
        "m.schemaname = 'indicadores' AND m.matviewname IN ('catalogo_entidad_serie', "
        "'catalogo_serie_nivel')) THEN IF (SELECT count(*) FROM (SELECT 1 FROM "
        "indicadores.catalogo_entidad_serie LIMIT 100001) x) <= 100000 THEN "
        "REFRESH MATERIALIZED VIEW indicadores.catalogo_serie_ambito;")
    assert "CONCURRENTLY" not in relleno
    assert contador == (f"DO $$ BEGIN IF {POBLADA} THEN UPDATE indicadores.catalogo_refresco "
                        "SET n_serie_ambito = (SELECT count(*) FROM "
                        "indicadores.catalogo_serie_ambito); END IF; END $$;")


def test_el_unico_lock_fuerte_al_final_y_nada_mas() -> None:
    sentencias = _sentencias(UP)
    alter = [i for i, s in enumerate(sentencias) if s.startswith("ALTER ")]
    assert [sentencias[i] for i in alter] == [
        "ALTER TABLE indicadores.catalogo_refresco ADD COLUMN IF NOT EXISTS n_serie_ambito "
        "integer;"]
    # Detrás, solo el contador.
    assert alter[0] == len(sentencias) - 2 and sentencias[-1].startswith("DO $$")
    for s in sentencias:
        assert not re.match(r"(BEGIN|COMMIT|ROLLBACK|LOCK|DROP|DELETE|TRUNCATE|VACUUM)\b", s), s
        assert not re.match(r"(UPDATE|INSERT INTO) indicadores\.observacion\b", s), s


def test_la_ingesta_lee_el_refresco_por_nombre() -> None:
    """La columna nueva va al final del tipo fila que devuelve refrescar_catalogo: quien lee
    por nombre no se entera."""
    assert '"SELECT ms, n_variantes, n_serie_nivel"' in inspect.getsource(
        pipeline.refrescar_catalogo)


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
def en_172(conn):
    """La BD como antes de la 173 (aplica el down dentro de la transacción si hace falta)."""
    if conn.execute("SELECT to_regclass('indicadores.catalogo_serie_ambito') IS NOT NULL"
                    ).fetchone()[0]:
        conn.execute(DOWN)
    if conn.execute("SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT 100001) x"
                    ).fetchone()[0] > 100000:
        pytest.skip("BD grande: estas pruebas refrescan el catálogo entero")
    return conn


def _aplicar_sin_rellenar(conn) -> None:
    """El up de una BD con datos: todo menos el bloque que rellena la vista (sección 4)."""
    up, n = re.subn(r"^-- ── 4\..*?^END \$\$;\n", "", UP, flags=re.DOTALL | re.MULTILINE)
    assert n == 1 and "LIMIT 100001" not in up
    conn.execute(up)


def _poblada(conn) -> bool:
    return conn.execute(f"SELECT {POBLADA}").fetchone()[0]


def _forma(conn) -> dict[str, object]:
    return {
        "funcion": conn.execute(
            "SELECT md5(pg_get_functiondef('indicadores.refrescar_catalogo(boolean)'"
            "::regprocedure)), obj_description('indicadores.refrescar_catalogo(boolean)'"
            "::regprocedure, 'pg_proc')").fetchone(),
        "refresco": conn.execute(
            "SELECT array_agg(attname::text ORDER BY attnum) FROM pg_attribute WHERE attrelid ="
            " 'indicadores.catalogo_refresco'::regclass AND attnum > 0 AND NOT attisdropped"
        ).fetchone()[0],
        "vista": conn.execute(
            "SELECT to_regclass('indicadores.catalogo_serie_ambito')::text").fetchone()[0],
    }


PREFIJO = "prueba_173"
CA, CB = "prueba_173_a", "prueba_173_b"
META = '{"prueba": "173"}'


def _entidad(conn, nombre: str, origen: str) -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    return conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, %s, %s) RETURNING id",
        (ent, f"{PREFIJO} · {nombre}", origen, str(ent))).fetchone()[0]


def _siembra(conn) -> dict[str, int]:
    """Dos cartografías y estas unidades (camino entre corchetes):

    A: region -1 []; pais 0 [region]; d1 1 [region, pais] en dos tramos; d2 1 [region, pais];
       m2 2 [region, pais, d1] hasta 2000 y [region, pais, d2] desde 2000
    B: region; pais; d2b 1 [region, pais] (equivalente de d2: canonica_id = d2);
       m 2 [region, pais, d2b]
    Y un mundo (clase mundo) y una polity con dato que no está en ninguna cartografía.
    Series (todas con metadata META, celdas solo de la prueba): dos adm1 de la misma celda
    (d1 2019, 2020 y 2018; d2 2021 y un valor nulo en 2030), una de país (pais y la polity) y
    una de municipio (m 2022, m2 2023).
    """
    conn.execute("INSERT INTO geo.cartografia (id, nombre, proveedor, orden) VALUES"
                 " (%s, 'prueba a', 'prueba', 998), (%s, 'prueba b', 'prueba', 999)", (CA, CB))
    e = {n: _entidad(conn, n, origen) for n, origen in (
        ("mundo", "indicadores.nivel_mundo"), ("region", "world.region"),
        ("pais", "world.country"), ("d1", "world.admin_area"), ("d2", "world.admin_area"),
        ("d2b", "world.admin_area"), ("m", "geo.municipio"), ("m2", "geo.municipio"),
        ("polity", "hist.polity"))}
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")  # la FK diferida de entity_id, ya
    assert conn.execute("SELECT clase FROM geo.entidad WHERE id = %s",
                        (e["mundo"],)).fetchone()[0] == "mundo"
    conn.execute("UPDATE geo.entidad SET canonica_id = %s WHERE id = %s", (e["d2"], e["d2b"]))
    sitios = [
        (CA, "region", None, -1, [], "(,)"), (CA, "pais", "region", 0, ["region"], "(,)"),
        (CA, "d1", "pais", 1, ["region", "pais"], "(,2000-01-01)"),
        (CA, "d1", "pais", 1, ["region", "pais"], "[2000-01-01,)"),
        (CA, "d2", "pais", 1, ["region", "pais"], "(,)"),
        (CA, "m2", "d1", 2, ["region", "pais", "d1"], "(,2000-01-01)"),
        (CA, "m2", "d2", 2, ["region", "pais", "d2"], "[2000-01-01,)"),
        (CB, "region", None, -1, [], "(,)"), (CB, "pais", "region", 0, ["region"], "(,)"),
        (CB, "d2b", "pais", 1, ["region", "pais"], "(,)"),
        (CB, "m", "d2b", 2, ["region", "pais", "d2b"], "(,)"),
    ]
    for c, ent, padre, prof, camino, vig in sitios:
        conn.execute(
            "INSERT INTO geo.ubicacion_nivel (cartografia_id, entidad_id, padre_id, pais_id,"
            " profundidad, camino, vigencia) VALUES (%s, %s, %s, %s, %s, %s, %s::daterange)",
            (c, e[ent], e[padre] if padre else None, e["pais"] if prof >= 0 else None, prof,
             [e[x] for x in camino], vig))

    fuente = conn.execute("SELECT source_id FROM raw.raw_sources ORDER BY 1 LIMIT 1").fetchone()[0]
    indicador = conn.execute(
        "SELECT codigo FROM indicadores.indicador ORDER BY 1 LIMIT 1").fetchone()[0]
    series = {}
    for s, nivel in (("s1", "adm1"), ("s1b", "adm1"), ("s2", "pais"), ("s3", "municipio")):
        series[s] = conn.execute(
            "INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
            " licencia, nivel, metadata, periodicidad) VALUES (%s, %s, %s, 'prueba 173',"
            " 'CC BY 4.0', %s, %s::jsonb, 'anual') RETURNING id",
            (fuente, f"{PREFIJO}.{uuid.uuid4()}", indicador, nivel, META)).fetchone()[0]
    # Sin instantánea ni resolución por código: los triggers y las FK, apagados un momento.
    conn.execute("SET LOCAL session_replication_role = replica")
    for s, nivel, codigo, anyo, ent, valor in (
            ("s1", "adm1", "QZ-1", 2019, "d1", 1.0), ("s1", "adm1", "QZ-1", 2020, "d1", 1.0),
            ("s1b", "adm1", "QZ-1", 2018, "d1", 1.0), ("s1", "adm1", "QZ-2", 2021, "d2", 1.0),
            ("s1", "adm1", "QZ-2", 2030, "d2", None),
            ("s2", "pais", "QZQ", 2020, "pais", 1.0), ("s2", "pais", "QZP", 2020, "polity", 1.0),
            ("s3", "municipio", "99901", 2022, "m", 1.0),
            ("s3", "municipio", "99902", 2023, "m2", 1.0)):
        conn.execute(
            "INSERT INTO indicadores.observacion (serie_id, nivel, codigo_ine, periodo, anyo,"
            " fecha, snapshot_id, entidad_id, valor) VALUES (%s, %s, %s, %s, %s,"
            " make_date(%s, 1, 1), gen_random_uuid(), %s, %s)",
            (series[s], nivel, codigo, str(anyo), anyo, anyo, e[ent], valor))
    conn.execute("SET LOCAL session_replication_role = origin")
    e["W"] = conn.execute("SELECT min(id) FROM geo.entidad WHERE clase = 'mundo'").fetchone()[0]
    return e


def _filas(conn) -> set[tuple]:
    return set(conn.execute(
        "SELECT nivel_dato, cartografia_id, ambito_id, profundidad, n_unidades, n_obs,"
        "       anyo_desde, anyo_hasta"
        "  FROM indicadores.catalogo_serie_ambito WHERE metadata = %s::jsonb", (META,)).fetchall())


def _esperadas(e: dict[str, int]) -> set[tuple]:
    filas = set()
    for amb in ("pais", "region", "W"):
        filas |= {("adm1", CA, e[amb], 1, 2, 4, 2018, 2021),  # d1 (dos tramos, una vez) y d2
                  ("adm1", CB, e[amb], 1, 1, 1, 2021, 2021),  # d2b, que es d2: sin el nulo
                  ("municipio", CA, e[amb], 2, 1, 1, 2023, 2023),  # m2, en dos tramos
                  ("municipio", CB, e[amb], 2, 1, 1, 2022, 2022)}
    for amb in ("region", "W"):
        filas |= {("pais", CA, e[amb], 0, 1, 1, 2020, 2020),  # la polity no está
                  ("pais", CB, e[amb], 0, 1, 1, 2020, 2020)}
    # m2 está bajo d1 y bajo d2 (cambió de padre); m, bajo la canónica de d2b, que es d2.
    filas |= {("municipio", CA, e["d1"], 2, 1, 1, 2023, 2023),
              ("municipio", CA, e["d2"], 2, 1, 1, 2023, 2023),
              ("municipio", CB, e["d2"], 2, 1, 1, 2022, 2022)}
    return filas


@con_bd
def test_bd_columnas_de_la_vista(en_172) -> None:
    conn = en_172
    _aplicar_sin_rellenar(conn)
    assert conn.execute(
        "SELECT array_agg(attname::text ORDER BY attnum) FROM pg_attribute WHERE attrelid ="
        " 'indicadores.catalogo_serie_ambito'::regclass AND attnum > 0").fetchone()[0] == COLUMNAS
    assert conn.execute(
        "SELECT indisunique FROM pg_index WHERE indexrelid ="
        " 'indicadores.catalogo_serie_ambito_pk'::regclass").fetchone()[0]


@con_bd
def test_bd_cobertura_por_ambito(en_172) -> None:
    conn = en_172
    conn.execute(UP)  # BD pequeña: la deja poblada
    assert _poblada(conn)
    e = _siembra(conn)
    ref = conn.execute("SELECT n_serie_ambito FROM indicadores.refrescar_catalogo(false)"
                       ).fetchone()[0]
    filas = _filas(conn)
    assert filas == _esperadas(e)
    assert ref == conn.execute("SELECT count(*) FROM indicadores.catalogo_serie_ambito"
                               ).fetchone()[0]
    # Ningún ámbito crudo (d2b) ni la unidad como ámbito de sí misma.
    assert not {f for f in filas if f[2] in (e["d2b"], e["m"], e["m2"], e["polity"])}
    # Con CONCURRENTLY, lo mismo.
    conn.execute("SELECT indicadores.refrescar_catalogo(true)")
    assert _filas(conn) == filas


@con_bd
def test_bd_sin_poblar_el_refresco_la_llena_y_despues_concurrente(en_172) -> None:
    conn = en_172
    _aplicar_sin_rellenar(conn)
    assert not _poblada(conn)
    # El contador no se tocó (leer la vista sin poblar habría fallado).
    e = _siembra(conn)
    n = conn.execute("SELECT n_serie_ambito FROM indicadores.refrescar_catalogo(true)"
                     ).fetchone()[0]
    assert _poblada(conn) and n >= len(_esperadas(e))
    assert _filas(conn) == _esperadas(e)
    conn.execute("SELECT indicadores.refrescar_catalogo(true)")  # ya poblada: CONCURRENTLY
    assert _filas(conn) == _esperadas(e)
    assert conn.execute("SELECT n_serie_ambito FROM indicadores.catalogo_refresco"
                        ).fetchone()[0] == n


@con_bd
def test_bd_permisos_de_app_web(en_172) -> None:
    conn = en_172
    conn.execute(UP)
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web')"
                        ).fetchone()[0]:
        pytest.skip("la BD no tiene el rol app_web (148)")
    conn.execute("SET LOCAL ROLE app_web")
    try:
        conn.execute("SELECT count(*) FROM indicadores.catalogo_serie_ambito").fetchone()
    finally:
        conn.execute("RESET ROLE")


@con_bd
def test_bd_el_down_deja_la_forma_como_estaba(en_172) -> None:
    conn = en_172
    antes = _forma(conn)
    for aplicar in (lambda c: c.execute(UP), _aplicar_sin_rellenar):
        aplicar(conn)
        assert _forma(conn) != antes
        conn.execute(DOWN)
        assert _forma(conn) == antes
