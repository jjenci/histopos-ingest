"""Migración 170 (geometría a varias resoluciones, fase 3) y su relleno (`resoluciones-refrescar`).

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`.

* `geo.resolucion` trae las tolerancias del plan y todas las que pide hoy la app (paridad);
* `geo.frontera_resolucion` con las columnas, la PK y los índices del plan, en cascada con la
  frontera; sin índice espacial nuevo en `geo.entidad_frontera`;
* el cálculo es la misma expresión que la app (`ST_Multi(ST_SimplifyPreserveTopology(geom, t))`),
  de la más gruesa a la nativa, sin literales de fuente;
* la migración no llena nada en una BD grande (lo hace `resoluciones-refrescar`) ni confirma;
* `app_web` lee las tablas y ejecuta las lectoras (en dos pasos, con smallint); el down lo
  deshace y devuelve `world.refrescar_subregiones` de la 148.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final; si la BD ya está en la 170, aplican el down dentro de ella. Toman SHARE ROW
EXCLUSIVE sobre `geo.entidad_frontera` hasta el ROLLBACK: úsalas con una BD desechable, no con la
que sirve a la web. La de la carrera con el refresco es la excepción: necesita dos sesiones, así
que confirma sus filas (tres fronteras de la fuente `prueba_170`) y las borra al acabar; se salta
si la BD no está ya en la 170.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_frontera_resoluciones.py
"""

from __future__ import annotations

import math
import os
import re
import uuid
from pathlib import Path

import pytest
from click.testing import CliRunner

from datamaps_ingest import resoluciones
from datamaps_ingest.cli import main

# Las del plan (§ A.1 de la fase 3).
PLAN = {0.05, 0.02, 0.01, 0.005, 0.003, 0.002, 0.0008, 0.0006, 0.0002}
# Las que pide hoy la app (web/lib/core/tolerancias.ts, `politicaGeom` y `/api/geom`): por
# nivel, y las de las divisiones ADM1-ADM5, 0,01 / 2^(p-1) (`simplifyDivisiones`).
APP = {0.05, 0.02, 0.01, 0.005, 0.003, 0.002, 0.0008, 0.0006, 0.0002} | {
    0.01 / 2 ** (p - 1) for p in range(1, 6)}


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


def _funcion(sql: str, nombre: str) -> str:
    """El bloque `CREATE [OR REPLACE] FUNCTION <nombre>( … $$;` tal cual está en el fichero."""
    m = re.search(rf"^CREATE (?:OR REPLACE )?FUNCTION {re.escape(nombre)}\(.*?^(?:END )?\$\$;$",
                  sql, re.DOTALL | re.MULTILINE)
    assert m, f"no encuentro {nombre}"
    return m.group(0)


UP = _migracion("170", "up")
DOWN = _migracion("170", "down")


def _sembradas() -> dict[int, float]:
    valores = re.search(r"INSERT INTO geo\.resolucion \(id, tolerancia\) VALUES (.*?);",
                        _plano(UP)).group(1)
    return {int(i): float(t) for i, t in re.findall(r"\((\d+), ([0-9.]+)\)", valores)}


# ── El catálogo ───────────────────────────────────────────────────────────────────────


def test_las_resoluciones_cubren_el_plan_y_la_app() -> None:
    sembradas = set(_sembradas().values())
    assert len(sembradas) == len(_sembradas()) == 12
    assert not PLAN - sembradas, PLAN - sembradas
    # Paridad exacta: cada tolerancia que pide hoy la app está, como el mismo double.
    assert not APP - sembradas, APP - sembradas
    assert sembradas == APP


# ── La tabla ──────────────────────────────────────────────────────────────────────────


def test_frontera_resolucion_tiene_lo_del_plan() -> None:
    plano = _plano(UP)
    tabla = re.search(r"CREATE TABLE geo\.frontera_resolucion \((.*?)\);", plano).group(1)
    for columna in ("frontera_id bigint NOT NULL REFERENCES geo.entidad_frontera(id) "
                    "ON DELETE CASCADE",
                    "resolucion_id smallint NOT NULL REFERENCES geo.resolucion(id)",
                    "entidad_id bigint NOT NULL", "fuente_id text NOT NULL",
                    "vigencia daterange NOT NULL", "n_puntos integer NOT NULL",
                    "geom geometry(MultiPolygon, 4326) NOT NULL"):
        assert columna in tabla, columna
    assert ("PRIMARY KEY (fuente_id, resolucion_id, entidad_id, frontera_id)"
            " INCLUDE (n_puntos, vigencia)") in tabla
    # Copia de la frontera: sin FK a geo.entidad (bloquearía filas en cada lote).
    assert "REFERENCES geo.entidad(" not in tabla
    # El CASCADE y el trigger buscan por frontera; el GiST, por fuente y resolución delante.
    assert "ON geo.frontera_resolucion (frontera_id)" in plano
    assert "ON geo.frontera_resolucion USING gist (fuente_id, resolucion_id, geom);" in plano
    # Las nativas: lo pendiente (antijoin) y el segundo paso de la lectura, por entidad y bbox.
    assert ("ON geo.frontera_resolucion (fuente_id, entidad_id, resolucion_id, frontera_id)"
            " INCLUDE (n_puntos, vigencia) WHERE nativa;") in plano
    assert ("ON geo.frontera_resolucion USING gist (fuente_id, resolucion_id, geom)"
            " WHERE nativa;") in plano
    # Sobre geo.entidad_frontera, solo el btree por fuente de lo pendiente: sin GiST en sus
    # crudas, a propósito.
    assert re.findall(r"CREATE INDEX[^;]* ON geo\.entidad_frontera[^;]*;", plano) == [
        "CREATE INDEX ix_frontera_fuente ON geo.entidad_frontera (fuente_id, entidad_id, id)"
        " INCLUDE (n_puntos);"]
    assert "COMMENT ON COLUMN geo.entidad_frontera.geom IS" in plano


def test_el_calculo_es_el_de_la_app() -> None:
    cuerpo = _plano(_funcion(UP, "geo.calcular_resoluciones"))
    # La expresión de queries.ts (getGeomPaises, getGeomDivisiones) y de la 031/056.
    assert ("ST_Multi(ST_SimplifyPreserveTopology(f.geom, v_r.tolerancia)) "
            "::geometry(MultiPolygon, 4326)") in cuerpo
    # Siempre desde la cruda, de la más gruesa a la más fina, hasta la nativa.
    assert "ORDER BY r.tolerancia DESC" in cuerpo
    assert "ST_NPoints(s.g) >= s.n_cruda OR v_r.id = v_fina" in cuerpo
    assert "FILTER (WHERE NOT w.nativa)" in cuerpo
    # Sin redondear (eso es del lector, ST_AsGeoJSON(geom, 6)) ni reparar.
    for otra in ("ST_SnapToGrid", "ST_ReducePrecision", "ST_MakeValid", "ST_Simplify("):
        assert otra not in cuerpo, otra
    # Solo polígonos.
    assert "GeometryType(f.geom) = 'MULTIPOLYGON'" in cuerpo


def test_sin_literales_de_fuente() -> None:
    for nombre in ("geo.calcular_resoluciones", "geo.lote_resoluciones",
                   "geo.refrescar_resoluciones", "geo.fuentes_resoluciones",
                   "geo.frontera_resolucion_al_dia", "geo.sincronizar_subregion_boundary"):
        cuerpo = _plano(_funcion(UP, nombre))
        for literal in ("'geoboundaries", "'ign_", "'ine_", "'natural_earth'", "'un_m49'",
                        "'openhistoricalmap'", "'ohm_"):
            assert literal not in cuerpo, (nombre, literal)


def test_el_relleno_va_fuera_en_una_bd_grande() -> None:
    plano = _plano(UP)
    bloque = re.search(r"DO \$\$ DECLARE v_f text; BEGIN (.*?) END \$\$;", plano).group(1)
    assert "LIMIT 20001" in bloque and "<= 20000" in bloque
    assert "geo.refrescar_resoluciones(v_f, NULL, NULL)" in bloque
    assert plano.count("PERFORM geo.refrescar_resoluciones") == 1
    for prohibido in ("COMMIT;", "VACUUM", "TRUNCATE", "CLUSTER"):
        assert prohibido not in plano, prohibido
    # De geo.entidad_frontera solo se escriben las subregiones (y el trigger, lo suyo).
    assert re.findall(r"INSERT INTO geo\.entidad_frontera", plano) == [
        "INSERT INTO geo.entidad_frontera"]
    assert "'world.subregion_boundary'" in _funcion(UP, "geo.sincronizar_subregion_boundary")


LECTORAS = ("geo.resolucion_de(double precision)",
            "geo.geometria_resolucion(text, double precision, bigint[], geometry, date)",
            "geo.puntos_resolucion(text, bigint[], geometry, date)")


def test_permisos_de_la_web() -> None:
    plano = _plano(UP)
    assert "GRANT SELECT ON geo.resolucion, geo.frontera_resolucion TO app_web;" in plano
    # La web ejecuta las lectoras; las que escriben son de la ingesta.
    grant = re.findall(r"GRANT EXECUTE ON FUNCTION (.*?) TO app_web;", plano)
    assert grant == [", ".join(LECTORAS)]
    for escribe in ("calcular_resoluciones", "lote_resoluciones", "refrescar_resoluciones",
                    "sincronizar_subregion_boundary"):
        assert escribe not in grant[0]
    for nombre in ("geo.resolucion_de", "geo.geometria_resolucion", "geo.puntos_resolucion"):
        cuerpo = _plano(_funcion(UP, nombre))
        assert " STABLE " in cuerpo, nombre
        assert not re.search(r"\b(INSERT|UPDATE|DELETE)\b", cuerpo), nombre


def test_la_lectura_va_en_dos_pasos_con_smallint() -> None:
    """La resolución como smallint (con un entero btree_gist no usa el GiST) y dos consultas:
    la fila exacta y, aparte, las nativas más gruesas; nunca `OR nativa`."""
    cuerpo = _plano(_funcion(UP, "geo.geometria_resolucion"))
    assert "v_r smallint := geo.resolucion_de(p_tolerancia);" in cuerpo
    assert "v_gruesas smallint[] :=" in cuerpo
    assert cuerpo.count("RETURN QUERY") == 4  # dos pasos, por entidades y por bbox
    assert "x.resolucion_id = v_r" in cuerpo and "x.resolucion_id = ANY (v_gruesas)" in cuerpo
    assert "OR x.nativa" not in cuerpo and "OR nativa" not in cuerpo


def test_el_trigger_sigue_a_la_frontera() -> None:
    plano = _plano(UP)
    # BEFORE: un AFTER por fila vuelve a leer del disco cada fila vieja al acabar la sentencia.
    assert ("BEFORE UPDATE OF geom, entidad_id, fuente_id, vigencia ON geo.entidad_frontera"
            " FOR EACH ROW") in plano
    # Por fila nunca simplifica: lo cambiado va a la cola (pendiente).
    fila = _plano(_funcion(UP, "geo.frontera_resolucion_al_dia"))
    # A la cola sin borrar sus filas (costaría borrar su TOAST), y esté o no calculada: con
    # «IF EXISTS sus filas», la que calcula un refresco sin confirmar no se encolaba.
    assert ("INSERT INTO geo.frontera_resolucion_cola (frontera_id) VALUES (NEW.id)"
            " ON CONFLICT DO NOTHING") in fila
    assert "IF EXISTS" not in fila and "FOR SHARE" not in plano
    assert ("(coalesce(NEW.n_puntos, 0) >= 4 OR coalesce(OLD.n_puntos, 0) >= 4)"
            " AND NEW.geom::bytea IS DISTINCT FROM OLD.geom::bytea") in fila
    # Entidad, fuente o vigencia: copiadas; si no había filas que copiar, también a la cola.
    assert "GET DIAGNOSTICS v_copiadas = ROW_COUNT" in fila
    assert "v_encolar := v_copiadas = 0 AND coalesce(NEW.n_puntos, 0) >= 4" in fila
    assert "DELETE FROM" not in fila
    assert "calcular_resoluciones" not in fila
    assert "PERFORM geo.frontera_resolucion_apuntar(NEW.id)" in fila
    # Las altas poligonales también se apuntan.
    assert ("BEFORE INSERT ON geo.entidad_frontera FOR EACH ROW WHEN (NEW.n_puntos >= 4)"
            " EXECUTE FUNCTION geo.frontera_resolucion_alta()") in plano
    assert not re.search(r"AFTER [^;]*FOR EACH ROW", plano)
    # Cada frontera una vez y hasta 100 apuntes: un upsert apunta dos ids por fila (el de la
    # secuencia, en el alta, y el suyo, en el cambio); el de sentencia cuenta las que existen.
    apuntar = _plano(_funcion(UP, "geo.frontera_resolucion_apuntar"))
    assert "IF p_id::text = ANY (v_ids) THEN RETURN;" in apuntar
    assert "cardinality(v_ids) >= 100" in apuntar
    assert "set_config('geo.resolucion_pendientes', 'muchas', true)" in apuntar
    # Por sentencia, sin tabla de transición (guardaría la geometría entera de cada fila).
    assert "REFERENCING" not in plano
    for evento in ("UPDATE OF geom, entidad_id, fuente_id, vigencia", "INSERT"):
        assert (f"AFTER {evento} ON geo.entidad_frontera FOR EACH STATEMENT"
                " EXECUTE FUNCTION geo.frontera_resolucion_en_el_acto()") in plano
    sentencia = _plano(_funcion(UP, "geo.frontera_resolucion_en_el_acto"))
    assert "IF v = 'muchas' OR geo.geos_con_fallo() THEN RETURN NULL;" in sentencia
    assert ("IF cardinality(v_ids) > 50"
            f" OR NOT pg_try_advisory_xact_lock({resoluciones.CANDADO})") in sentencia
    assert sentencia.index("RETURN NULL") < sentencia.index("PERFORM geo.calcular_resoluciones")
    # Se crean después de copiar las subregiones: la migración no calcula esas 46.
    assert (plano.index("PERFORM geo.sincronizar_subregion_boundary(); END IF; END $$;")
            < plano.index("CREATE TRIGGER trg_frontera_resolucion_alta"))


def test_la_guarda_de_geos_es_la_del_comando() -> None:
    """geo.geos_con_fallo() tiene los mismos límites que resoluciones.GEOS_CON_FALLO."""
    cuerpo = _plano(_funcion(UP, "geo.geos_con_fallo"))
    (a, b, c), (d, e, f) = resoluciones.GEOS_CON_FALLO
    assert f"v >= ARRAY[{a}, {b}, {c}] AND v < ARRAY[{d}, {e}, {f}]" in cuerpo
    assert "postgis_geos_version()" in cuerpo
    # Lo automático no simplifica con esa GEOS: ni el trigger ni el relleno de la migración.
    bloque = re.search(r"DO \$\$ DECLARE v_f text; BEGIN (.*?) END \$\$;", _plano(UP)).group(1)
    assert bloque.startswith("IF NOT geo.geos_con_fallo() AND")


def test_refrescar_subregiones_es_la_de_la_148_mas_la_copia() -> None:
    def cuerpo(sql: str) -> str:
        f = _funcion(sql, "world.refrescar_subregiones")
        return f.replace("CREATE OR REPLACE FUNCTION", "CREATE FUNCTION", 1)

    vieja = cuerpo(_migracion("148", "up"))
    assert cuerpo(DOWN) == vieja, "el down tiene que traer la función de la 148 letra a letra"
    nueva = cuerpo(UP)
    assert nueva.replace("    PERFORM geo.sincronizar_subregion_boundary();\n", "") == vieja


def test_el_down_lo_deshace() -> None:
    plano = _plano(DOWN)
    pasos = [plano.index("CREATE OR REPLACE FUNCTION world.refrescar_subregiones()"),
             plano.index("DROP TRIGGER IF EXISTS trg_frontera_resolucion_al_dia"),
             plano.index("DROP TRIGGER IF EXISTS trg_frontera_resolucion_en_el_acto_ins"),
             plano.index("DROP TABLE IF EXISTS geo.frontera_resolucion_cola;"),
             plano.index("DROP TABLE IF EXISTS geo.frontera_resolucion;"),
             plano.index("DROP TABLE IF EXISTS geo.resolucion;"),
             plano.index("DELETE FROM geo.entidad_frontera WHERE origen_modelo = "
                         "'world.subregion_boundary';")]
    assert pasos == sorted(pasos)
    for objeto in ("geo.frontera_resolucion_al_dia()", "geo.geos_con_fallo(text)",
                   "geo.frontera_resolucion_en_el_acto()", "geo.frontera_resolucion_alta()",
                   "geo.frontera_resolucion_apuntar(bigint)", *LECTORAS,
                   "geo.refrescar_resoluciones(text, bigint, bigint, boolean)",
                   "geo.lote_resoluciones(text, bigint, bigint, boolean)",
                   "geo.calcular_resoluciones(bigint[])", "geo.fuentes_resoluciones()",
                   "geo.sincronizar_subregion_boundary()"):
        assert f"DROP FUNCTION IF EXISTS {objeto};" in plano, objeto
    assert "COMMENT ON COLUMN geo.entidad_frontera.geom IS NULL;" in plano


def test_el_comando_esta_registrado() -> None:
    r = CliRunner().invoke(main, ["resoluciones-refrescar", "--help"])
    assert r.exit_code == 0, r.output
    for opcion in ("--fuente", "--rehacer", "--lote-puntos", "--geos-con-fallo"):
        assert opcion in r.output, opcion


VERSIONES_GEOS = [
    ("3.12.2-CAPI-1.18.2", True), ("3.12.0", True), ("3.12.1dev-CAPI-1.18.1", True),
    ("3.12.3-CAPI-1.18.3", False), ("3.13.0-CAPI-1.19.0", False), ("3.14.1-CAPI-1.20.5", False),
    ("3.11.4-CAPI-1.17.4", False), ("3.12", True), ("4.0.0", False), ("3.12.2rc3", True),
]


@pytest.mark.parametrize(("texto", "con_fallo"), VERSIONES_GEOS)
def test_geos_con_fallo(texto: str, con_fallo: bool) -> None:
    """La quita de extremos de anillo (3.12.0, GH-784) tumba backends hasta la 3.12.3 (GH-1110)."""
    assert resoluciones.geos_con_fallo(texto) is con_fallo


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")
FUENTE = "prueba_170"


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '5s'")
            yield c
        finally:
            c.rollback()


def _hay_170(conn) -> bool:
    return conn.execute("SELECT to_regclass('geo.frontera_resolucion') IS NOT NULL").fetchone()[0]


def _subregiones_pobladas(conn) -> bool:
    return conn.execute("SELECT ispopulated FROM pg_matviews WHERE schemaname = 'world'"
                        " AND matviewname = 'subregion_boundary'").fetchone()[0]


def _forma(conn) -> dict[str, object]:
    return {
        "objetos": conn.execute(
            "SELECT to_regclass('geo.resolucion'), to_regclass('geo.frontera_resolucion'),"
            " to_regprocedure('geo.calcular_resoluciones(bigint[])')").fetchone(),
        "refrescar_subregiones": conn.execute(
            "SELECT pg_get_functiondef('world.refrescar_subregiones()'::regprocedure)").fetchone(),
        "triggers": conn.execute(
            "SELECT array_agg(tgname ORDER BY tgname) FROM pg_trigger"
            " WHERE tgrelid = 'geo.entidad_frontera'::regclass AND NOT tgisinternal").fetchone(),
        "subregiones": conn.execute(
            "SELECT count(*) FROM geo.entidad_frontera"
            " WHERE origen_modelo = 'world.subregion_boundary'").fetchone(),
    }


@pytest.fixture
def en_170(conn):
    """La 170 recién aplicada sin el relleno del final (aplica el down antes si ya estaba)."""
    if _hay_170(conn):
        conn.execute(DOWN)
    up, n = re.subn(r"^-- ── 7\..*", "", UP, flags=re.DOTALL | re.MULTILINE)
    assert n == 1
    conn.execute(up)
    return conn


def _entidad(conn, nombre: str) -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    return conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, 'world.admin_area', %s) RETURNING id",
        (ent, f"prueba 170 · {nombre}", str(ent))).fetchone()[0]


# Un 100-gono regular de radio 1°: cada vértice se aparta R·(1 − cos(2π/100)) ≈ 0,00197° de la
# cuerda de sus vecinos, así que simplificar a 0,002 o más quita vértices y a 0,00125 o menos no
# quita ninguno: su nativa es 0,00125.
POLIGONO = ("ST_Multi(ST_MakePolygon(ST_MakeLine(ARRAY("
            "SELECT ST_MakePoint(%(x)s + cos(2 * pi() * (i %% 100) / 100),"
            "                    %(y)s + sin(2 * pi() * (i %% 100) / 100))"
            "  FROM generate_series(0, 100) i ORDER BY i))))")
NATIVA_POLIGONO = 0.00125
assert 0.00125 < 1 - math.cos(2 * math.pi / 100) < 0.002


def _frontera(conn, entidad: int, geom_sql: str, params: dict, vigencia: str = "(,)") -> int:
    return conn.execute(
        "INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, vigencia, geom, origen_modelo,"
        f" origen_id) VALUES (%(e)s, %(f)s, %(v)s::daterange, ST_SetSRID({geom_sql}, 4326),"
        " 'prueba_170', %(o)s) RETURNING id",
        {**params, "e": entidad, "f": FUENTE, "v": vigencia, "o": str(uuid.uuid4())}).fetchone()[0]


def _filas(conn, frontera: int) -> list[tuple]:
    return conn.execute(
        "SELECT r.tolerancia, x.nativa, x.n_puntos FROM geo.frontera_resolucion x"
        "  JOIN geo.resolucion r ON r.id = x.resolucion_id"
        " WHERE x.frontera_id = %s ORDER BY r.tolerancia DESC", (frontera,)).fetchall()


def _fuente_por_defecto(conn) -> None:
    """La fuente de pruebas en una cartografía sin fecha: el trigger de sentencia la calcula."""
    conn.execute("INSERT INTO geo.cartografia (id, nombre, proveedor, orden)"
                 " VALUES ('prueba_170', 'prueba', 'prueba', 999)")
    conn.execute("INSERT INTO geo.cartografia_fuente VALUES ('prueba_170', %s, 1, 1)", (FUENTE,))


@con_bd
def test_bd_up_y_down_dejan_la_forma(conn) -> None:
    if _hay_170(conn):
        conn.execute(DOWN)
    antes = _forma(conn)
    assert antes["objetos"] == (None, None, None)
    conn.execute("SET LOCAL track_functions = 'all'")
    llamadas = conn.execute(
        "SELECT coalesce(sum(calls), 0) FROM pg_stat_xact_user_functions WHERE funcid ="
        " 'st_simplifypreservetopology(geometry, double precision)'::regprocedure").fetchone()[0]
    conn.execute(UP)
    # En una BD grande la migración no simplifica nada (ni las subregiones que copia).
    if conn.execute("SELECT count(*) FROM (SELECT 1 FROM geo.entidad_frontera LIMIT 20001) x"
                    ).fetchone()[0] > 20000:
        assert conn.execute(
            "SELECT coalesce(sum(calls), 0) FROM pg_stat_xact_user_functions WHERE funcid ="
            " 'st_simplifypreservetopology(geometry, double precision)'::regprocedure"
        ).fetchone()[0] == llamadas
    despues = _forma(conn)
    assert despues != antes
    assert "trg_frontera_resolucion_al_dia" in despues["triggers"][0]
    # Las subregiones de world.subregion_boundary que tienen entidad, copiadas (si hay vista).
    esperadas = 0
    if _subregiones_pobladas(conn):
        esperadas = conn.execute(
            "SELECT count(*) FROM world.subregion_boundary sb JOIN geo.entidad e"
            "    ON e.origen_modelo = 'world.subregion'"
            "   AND e.codigo_legacy = btrim(sb.subregion_code)").fetchone()[0]
    assert despues["subregiones"] == (esperadas,)
    conn.execute(DOWN)
    assert _forma(conn) == antes


@con_bd
def test_bd_calcular_de_la_gruesa_a_la_nativa(en_170) -> None:
    conn = en_170
    e = _entidad(conn, "100-gono")
    f = _frontera(conn, e, POLIGONO, {"x": 10, "y": 10})
    cruda = conn.execute("SELECT n_puntos FROM geo.entidad_frontera WHERE id = %s", (f,)
                         ).fetchone()[0]
    assert cruda == 101
    r = conn.execute("SELECT * FROM geo.calcular_resoluciones(ARRAY[%s]::bigint[])", (f,)
                     ).fetchone()
    filas = _filas(conn, f)
    # De la más gruesa a la nativa, sin saltarse ninguna, y ahí para.
    assert [t for t, _n, _p in filas] == sorted(
        (t for t in APP if t >= NATIVA_POLIGONO), reverse=True)
    assert [n for _t, n, _p in filas] == [False] * (len(filas) - 1) + [True]
    assert filas[-1][2] == cruda and all(p < cruda for _t, _n, p in filas[:-1])
    assert r == (1, len(filas), sum(p for _t, _n, p in filas))
    # Cada fila es, byte a byte, lo que la app sirve simplificando la cruda a esa tolerancia.
    distintas = conn.execute(
        "SELECT count(*) FROM geo.frontera_resolucion x"
        "  JOIN geo.resolucion r ON r.id = x.resolucion_id"
        "  JOIN geo.entidad_frontera f ON f.id = x.frontera_id"
        " WHERE x.frontera_id = %s"
        "   AND x.geom::bytea"
        "       <> ST_Multi(ST_SimplifyPreserveTopology(f.geom, r.tolerancia))::bytea",
        (f,)).fetchone()[0]
    assert distintas == 0
    # Y la nativa vale para las más finas que no se guardan: es la cruda.
    assert conn.execute(
        "SELECT bool_and(x.geom::bytea"
        "                = ST_Multi(ST_SimplifyPreserveTopology(f.geom, r.tolerancia))::bytea)"
        "  FROM geo.frontera_resolucion x JOIN geo.entidad_frontera f ON f.id = x.frontera_id,"
        "       geo.resolucion r"
        " WHERE x.frontera_id = %s AND x.nativa AND r.tolerancia < %s",
        (f, NATIVA_POLIGONO)).fetchone()[0] is True


@con_bd
def test_bd_puntos_y_cuadrados(en_170) -> None:
    conn = en_170
    e = _entidad(conn, "punto")
    p = _frontera(conn, e, "ST_MakePoint(1, 1)", {})
    c = _frontera(conn, e, "ST_Multi(ST_MakeEnvelope(0, 0, 1, 1))", {})
    assert conn.execute("SELECT fronteras FROM geo.calcular_resoluciones(ARRAY[%s, %s]::bigint[])",
                        (p, c)).fetchone() == (1,)
    assert _filas(conn, p) == []
    # Un cuadrado ya es su nativa a la más gruesa: una sola fila.
    assert _filas(conn, c) == [(0.05, True, 5)]


@con_bd
def test_bd_lotes_por_diferencia(en_170) -> None:
    conn = en_170
    a, b = sorted((_entidad(conn, "a"), _entidad(conn, "b")))
    fa1 = _frontera(conn, a, POLIGONO, {"x": 0, "y": 0}, "(,2000-01-01)")
    fa2 = _frontera(conn, a, POLIGONO, {"x": 0, "y": 0}, "[2000-01-01,)")
    fb = _frontera(conn, b, POLIGONO, {"x": 2, "y": 0})
    # Un lote de un punto: la primera entidad entera (sus dos fronteras), y sigue.
    assert conn.execute("SELECT fronteras, hasta FROM geo.lote_resoluciones(%s, NULL, 1)",
                        (FUENTE,)).fetchone() == ([fa1, fa2], a)
    assert conn.execute("SELECT fronteras, hasta FROM geo.lote_resoluciones(%s, %s, 1)",
                        (FUENTE, a)).fetchone() == ([fb], None)
    r = conn.execute("SELECT * FROM geo.refrescar_resoluciones(%s, NULL, NULL)", (FUENTE,)
                     ).fetchone()
    assert r[0] is None and r[1] == 3
    # Segunda pasada: nada pendiente. Con rehacer, otra vez las tres.
    assert conn.execute("SELECT fronteras FROM geo.refrescar_resoluciones(%s)", (FUENTE,)
                        ).fetchone() == (0,)
    assert conn.execute("SELECT fronteras FROM geo.lote_resoluciones(%s, NULL, NULL, true)",
                        (FUENTE,)).fetchone() == ([fa1, fa2, fb],)
    # La vigencia y la entidad van copiadas.
    assert conn.execute("SELECT DISTINCT vigencia::text, entidad_id FROM geo.frontera_resolucion"
                        " WHERE frontera_id = %s", (fa1,)).fetchall() == [("(,2000-01-01)", a)]
    # El módulo del comando, sin confirmar: lo mismo por la fuente pedida.
    cuenta = resoluciones.refrescar(conn, [FUENTE], rehacer=True, confirmar=False,
                                    permitir_geos_con_fallo=True)
    assert [(c["fuente"], c["fronteras"], c["fallidas"]) for c in cuenta] == [(FUENTE, 3, [])]


@con_bd
def test_bd_el_trigger_mantiene_lo_calculado(en_170) -> None:
    conn = en_170
    _fuente_por_defecto(conn)
    conn.execute("SET LOCAL track_functions = 'all'")
    e, otra = _entidad(conn, "e"), _entidad(conn, "otra")
    # Un alta de una fila (la gestión, un cargador fila a fila): calculada al momento.
    f = _frontera(conn, e, POLIGONO, {"x": 0, "y": 0})
    assert len(_filas(conn, f)) == 8
    # Otra geometría (un cuadrado) en una sentencia de una fila: recalculada en el acto.
    conn.execute("UPDATE geo.entidad_frontera SET geom = ST_SetSRID(ST_Multi("
                 "ST_MakeEnvelope(0, 0, 1, 1)), 4326) WHERE id = %s", (f,))
    assert _filas(conn, f) == [(0.05, True, 5)]
    # Vigencia y entidad: copiadas, sin simplificar.
    base = _simplificaciones(conn)
    conn.execute("UPDATE geo.entidad_frontera SET vigencia = '[1990-01-01,)', entidad_id = %s"
                 " WHERE id = %s", (otra, f))
    assert conn.execute("SELECT vigencia::text, entidad_id FROM geo.frontera_resolucion"
                        " WHERE frontera_id = %s", (f,)).fetchall() == [("[1990-01-01,)", otra)]
    assert _simplificaciones(conn) == base
    # Borrar la frontera borra sus filas.
    conn.execute("DELETE FROM geo.entidad_frontera WHERE id = %s", (f,))
    assert _filas(conn, f) == []


@con_bd
def test_bd_una_sentencia_masiva_deja_pendientes_sin_simplificar(en_170) -> None:
    """51 fronteras calculadas cambian de geometría y vigencia en una sentencia (como
    sincronizar_admin_area): no se simplifica nada, sus filas siguen (con la vigencia nueva) y
    quedan en la cola, pendientes."""
    conn = en_170
    _fuente_por_defecto(conn)
    conn.execute("SET LOCAL track_functions = 'all'")
    e = _entidad(conn, "masiva")
    conn.execute(
        "INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, origen_modelo, origen_id)"
        " SELECT %s, %s, ST_SetSRID(ST_Multi(ST_MakeEnvelope(i, 0, i + 0.9, 0.9)), 4326),"
        "        'prueba_170', 'masiva:' || i FROM generate_series(1, 51) i", (e, FUENTE))
    ids = [r[0] for r in conn.execute("SELECT id FROM geo.entidad_frontera"
                                      " WHERE origen_id LIKE 'masiva:%' ORDER BY id").fetchall()]
    # 51 altas en una sentencia: tampoco se calculan al momento.
    assert conn.execute("SELECT count(*) FROM geo.frontera_resolucion WHERE frontera_id = ANY(%s)",
                        (ids,)).fetchone()[0] == 0
    conn.execute("SELECT geo.calcular_resoluciones(%s::bigint[])", (ids,))
    base = _simplificaciones(conn)
    antes = conn.execute("SELECT md5(string_agg(geom::text, ',' ORDER BY frontera_id))"
                         "  FROM geo.frontera_resolucion WHERE frontera_id = ANY(%s)", (ids,)
                         ).fetchone()[0]
    conn.execute("UPDATE geo.entidad_frontera SET geom = ST_Translate(geom, 0, 0.05),"
                 " vigencia = '[2001-01-01,)' WHERE id = ANY(%s)", (ids,))
    assert _simplificaciones(conn) == base
    # Siguen sus filas (la geometría anterior, con la vigencia ya copiada) y quedan en la cola.
    assert conn.execute("SELECT md5(string_agg(geom::text, ',' ORDER BY frontera_id))"
                        "  FROM geo.frontera_resolucion WHERE frontera_id = ANY(%s)", (ids,)
                        ).fetchone()[0] == antes
    assert conn.execute("SELECT array_agg(DISTINCT vigencia::text) FROM geo.frontera_resolucion"
                        " WHERE frontera_id = ANY(%s)", (ids,)).fetchone()[0] == [
        "[2001-01-01,)"]
    assert conn.execute("SELECT count(*) FROM geo.frontera_resolucion_cola"
                        " WHERE frontera_id = ANY(%s)", (ids,)).fetchone()[0] == 51
    assert sorted(conn.execute("SELECT fronteras FROM geo.lote_resoluciones(%s)", (FUENTE,)
                               ).fetchone()[0]) == ids
    # El refresco las rehace y las saca de la cola.
    conn.execute("SELECT geo.refrescar_resoluciones(%s, NULL, NULL)", (FUENTE,))
    assert conn.execute("SELECT count(*) FROM geo.frontera_resolucion_cola"
                        " WHERE frontera_id = ANY(%s)", (ids,)).fetchone()[0] == 0
    assert conn.execute("SELECT fronteras FROM geo.lote_resoluciones(%s)", (FUENTE,)
                        ).fetchone()[0] == []


@con_bd
def test_bd_sincronizar_subregiones_por_diferencia(en_170) -> None:
    conn = en_170
    if not _subregiones_pobladas(conn):
        pytest.skip("world.subregion_boundary sin poblar")
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM geo.entidad_frontera"
                        " WHERE origen_modelo = 'world.subregion_boundary')").fetchone()[0]:
        pytest.skip("world.subregion_boundary sin subregiones que copiar (BD vacía)")
    assert conn.execute("SELECT geo.sincronizar_subregion_boundary()").fetchone() == (0,)
    # La geometría copiada es la que sirve la app (geom_simple), no la unión de las crudas.
    assert conn.execute(
        "SELECT count(*) FROM geo.entidad_frontera f JOIN world.subregion_boundary sb"
        "    ON f.origen_id = sb.source_id || ':' || btrim(sb.subregion_code)"
        " WHERE f.origen_modelo = 'world.subregion_boundary'"
        "   AND f.geom::bytea <> sb.geom_simple::bytea").fetchone() == (0,)
    # Una que ya no está en la vista se va; al volver, vuelve.
    conn.execute("UPDATE geo.entidad_frontera SET origen_id = 'no:esta'"
                 " WHERE id = (SELECT min(id) FROM geo.entidad_frontera"
                 "              WHERE origen_modelo = 'world.subregion_boundary')")
    assert conn.execute("SELECT geo.sincronizar_subregion_boundary()").fetchone() == (2,)


@con_bd
def test_bd_geos_con_fallo_como_el_comando(en_170) -> None:
    conn = en_170
    for texto, con_fallo in VERSIONES_GEOS:
        r = conn.execute("SELECT geo.geos_con_fallo(%s)", (texto,)).fetchone()[0]
        assert r is con_fallo, texto
    # Sin argumento, la del servidor (la desechable de los tests es 16-3.5: GEOS 3.14).
    servidor = conn.execute("SELECT postgis_geos_version()").fetchone()[0]
    assert conn.execute("SELECT geo.geos_con_fallo()").fetchone()[0] is (
        resoluciones.geos_con_fallo(servidor))


def _en_cola(conn, frontera: int) -> bool:
    return conn.execute("SELECT EXISTS (SELECT 1 FROM geo.frontera_resolucion_cola"
                        " WHERE frontera_id = %s)", (frontera,)).fetchone()[0]


def _simplificaciones(conn) -> int:
    """Llamadas a ST_SimplifyPreserveTopology en esta transacción (track_functions = all)."""
    return conn.execute(
        "SELECT coalesce(sum(calls), 0) FROM pg_stat_xact_user_functions"
        " WHERE funcid = 'st_simplifypreservetopology(geometry, double precision)'::regprocedure"
    ).fetchone()[0]


@con_bd
def test_bd_con_geos_mala_nada_automatico_simplifica(en_170) -> None:
    """Con la GEOS del servidor simulada como mala, ni el trigger (UPDATE directo, como la
    gestión) ni un INSERT … ON CONFLICT DO UPDATE (como los sincronizar_* y los cargadores) ni
    un INSERT llaman a ST_SimplifyPreserveTopology: la frontera queda pendiente."""
    conn = en_170
    _fuente_por_defecto(conn)
    conn.execute("SET LOCAL track_functions = 'all'")
    e = _entidad(conn, "guarda")
    f = _frontera(conn, e, POLIGONO, {"x": 0, "y": 0})
    conn.execute("SELECT geo.calcular_resoluciones(ARRAY[%s]::bigint[])", (f,))
    assert _simplificaciones(conn) > 0  # el contador ve las llamadas de verdad
    origen = conn.execute("SELECT origen_id FROM geo.entidad_frontera WHERE id = %s", (f,)
                          ).fetchone()[0]
    # La GEOS del servidor, simulada como 3.12.2 (se revierte con la transacción).
    conn.execute("CREATE OR REPLACE FUNCTION geo.geos_con_fallo(p_version text DEFAULT NULL)"
                 " RETURNS boolean LANGUAGE sql STABLE AS $$ SELECT true $$")
    base = _simplificaciones(conn)
    # Cambia la geometría (UPDATE directo): a la cola, sin simplificar.
    conn.execute("UPDATE geo.entidad_frontera SET geom = ST_SetSRID(ST_Multi("
                 "ST_MakeEnvelope(0, 0, 1, 1)), 4326) WHERE id = %s", (f,))
    assert len(_filas(conn, f)) == 8  # la anterior, hasta el refresco
    assert _en_cola(conn, f)
    assert conn.execute("SELECT fronteras FROM geo.lote_resoluciones(%s)", (FUENTE,)
                        ).fetchone()[0] == [f]
    assert _simplificaciones(conn) == base
    # Calcular a mano sí simplifica (es lo que pide quien lo llama); después, una alta y una
    # puesta al día por INSERT … ON CONFLICT DO UPDATE no.
    conn.execute("SELECT geo.calcular_resoluciones(ARRAY[%s]::bigint[])", (f,))
    assert _filas(conn, f) == [(0.05, True, 5)] and not _en_cola(conn, f)
    base = _simplificaciones(conn)
    _frontera(conn, e, POLIGONO, {"x": 5, "y": 5})
    conn.execute(
        "INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, origen_modelo, origen_id)"
        f" VALUES (%(e)s, %(f)s, ST_SetSRID({POLIGONO}, 4326), 'prueba_170', %(o)s)"
        " ON CONFLICT (origen_modelo, origen_id) DO UPDATE SET geom = EXCLUDED.geom",
        {"x": 9, "y": 9, "e": e, "f": FUENTE, "o": origen})
    assert _simplificaciones(conn) == base
    assert _en_cola(conn, f)
    # La vigencia sí se sigue copiando (no simplifica).
    conn.execute("SELECT geo.calcular_resoluciones(ARRAY[%s]::bigint[])", (f,))
    base = _simplificaciones(conn)
    conn.execute("UPDATE geo.entidad_frontera SET vigencia = '[1990-01-01,)' WHERE id = %s", (f,))
    assert {v for (v,) in conn.execute("SELECT vigencia::text FROM geo.frontera_resolucion"
                                       " WHERE frontera_id = %s", (f,)).fetchall()} == {
        "[1990-01-01,)"}
    assert _simplificaciones(conn) == base


@con_bd
def test_bd_resolucion_de(en_170) -> None:
    def de(t: float) -> float:
        return conn.execute("SELECT r.tolerancia FROM geo.resolucion r"
                            " WHERE r.id = geo.resolucion_de(%s)", (t,)).fetchone()[0]

    conn = en_170
    assert conn.execute("SELECT pg_typeof(geo.resolucion_de(0.01))::text").fetchone() == (
        "smallint",)
    # La más gruesa que no pase de la pedida; por debajo de la más fina, la más fina.
    assert [de(t) for t in (0.05, 0.01, 0.004, 0.0007, 0.0001, 1.0)] == [
        0.05, 0.01, 0.003, 0.000625, 0.0002, 0.05]
    # Con ruido de redondeo por debajo (margen relativo de 1e-6), la del catálogo, no la
    # siguiente más fina; un 1e-5 por debajo ya es pedir más detalle.
    assert [de(t) for t in (0.00059999999, 0.0006 * (1 - 1e-7), 0.0006 * (1 - 1e-5),
                            0.01 * (1 - 1e-9), 0.01 / 2 ** 4)] == [
        0.0006, 0.0006, 0.0002, 0.01, 0.000625]
    # Sin tolerancia, NULL (no la más fina); la lectora lo dice.
    assert conn.execute("SELECT geo.resolucion_de(NULL)").fetchone() == (None,)
    with pytest.raises(Exception, match="falta la tolerancia"):
        conn.execute("SELECT * FROM geo.geometria_resolucion(%s, NULL, ARRAY[1]::bigint[])",
                     (FUENTE,))


@con_bd
def test_bd_geometria_y_puntos_resolucion(en_170) -> None:
    """La lectora da, por frontera, la fila de la tolerancia o su nativa (la cruda), que es lo
    mismo que simplificar en vivo; puntos_resolucion suma lo mismo sin leer geometría."""
    conn = en_170
    e1, e2 = _entidad(conn, "100-gono"), _entidad(conn, "cuadrado")
    f1 = _frontera(conn, e1, POLIGONO, {"x": 20, "y": 20})
    f2 = _frontera(conn, e2, "ST_Multi(ST_MakeEnvelope(30, 20, 31, 21))", {})
    conn.execute("SELECT geo.calcular_resoluciones(ARRAY[%s, %s]::bigint[])", (f1, f2))
    caja = "ST_MakeEnvelope(19, 19, 32, 22, 4326)"
    puntos = {t: (u, p) for t, u, p in conn.execute(
        "SELECT * FROM geo.puntos_resolucion(%s, ARRAY[%s, %s]::bigint[])",
        (FUENTE, e1, e2)).fetchall()}
    assert puntos == {t: (u, p) for t, u, p in conn.execute(
        f"SELECT * FROM geo.puntos_resolucion(%s, NULL, {caja})", (FUENTE,)).fetchall()}
    assert sorted(puntos) == sorted(APP)
    for t in sorted(APP):
        por_entidad = conn.execute(
            "SELECT g.frontera_id, g.tolerancia, g.n_puntos,"
            "       g.geom::bytea = ST_Multi(ST_SimplifyPreserveTopology(f.geom, %s))::bytea"
            "  FROM geo.geometria_resolucion(%s, %s, ARRAY[%s, %s]::bigint[]) g"
            "  JOIN geo.entidad_frontera f ON f.id = g.frontera_id ORDER BY 1",
            (t, FUENTE, t, e1, e2)).fetchall()
        por_bbox = conn.execute(
            "SELECT g.frontera_id, g.tolerancia, g.n_puntos, true"
            f"  FROM geo.geometria_resolucion(%s, %s, NULL, {caja}) g ORDER BY 1",
            (FUENTE, t)).fetchall()
        assert por_entidad == por_bbox, t
        assert [r[0] for r in por_entidad] == [f1, f2], t
        assert all(r[3] for r in por_entidad), t  # igual que simplificar en vivo a t
        # El cuadrado siempre es su nativa (0,05); el 100-gono, la suya por debajo de 0,00125.
        assert por_entidad[1][1] == 0.05
        assert por_entidad[0][1] == max(t, NATIVA_POLIGONO)
        assert puntos[t] == (2, sum(r[2] for r in por_entidad)), t
    with pytest.raises(Exception, match="hacen falta entidades o un bbox"):
        conn.execute("SELECT * FROM geo.geometria_resolucion(%s, 0.01)", (FUENTE,))


def _iguales_a_simplificar(conn, fronteras: list[int]) -> bool:
    """Cada fila de esas fronteras es su cruda actual simplificada a su tolerancia, byte a byte."""
    return conn.execute(
        "SELECT count(*) = 0 FROM geo.frontera_resolucion x"
        "  JOIN geo.resolucion r ON r.id = x.resolucion_id"
        "  JOIN geo.entidad_frontera f ON f.id = x.frontera_id"
        " WHERE x.frontera_id = ANY(%s)"
        "   AND x.geom::bytea"
        "       <> ST_Multi(ST_SimplifyPreserveTopology(f.geom, r.tolerancia))::bytea",
        (fronteras,)).fetchone()[0]


@con_bd
def test_bd_un_upsert_de_40_se_calcula_en_el_acto(en_170) -> None:
    """Un INSERT … ON CONFLICT DO UPDATE de 40 fronteras ya calculadas (como los sincronizar_*):
    cada fila pasa por el trigger de altas, con un id de la secuencia que no llega a existir, y por
    el de cambios, con el suyo. Son 80 apuntes pero 40 fronteras: se recalculan en el acto."""
    conn = en_170
    _fuente_por_defecto(conn)
    conn.execute("SET LOCAL track_functions = 'all'")
    e = _entidad(conn, "upsert")
    upsert = (
        "INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, origen_modelo, origen_id)"
        " SELECT %(e)s, %(f)s, ST_SetSRID(ST_Multi(ST_MakeEnvelope(i, 0, i + %(ancho)s, 0.9)),"
        "        4326), 'prueba_170', 'upsert:' || i FROM generate_series(1, 40) i"
        " ON CONFLICT (origen_modelo, origen_id) DO UPDATE SET geom = EXCLUDED.geom")
    conn.execute(upsert, {"e": e, "f": FUENTE, "ancho": 0.9})
    ids = [r[0] for r in conn.execute("SELECT id FROM geo.entidad_frontera"
                                      " WHERE origen_id LIKE 'upsert:%' ORDER BY id").fetchall()]
    assert len(ids) == 40
    # 40 altas: calculadas al momento.
    assert conn.execute("SELECT count(*) FROM geo.frontera_resolucion WHERE frontera_id = ANY(%s)",
                        (ids,)).fetchone()[0] == 40
    # La misma sentencia otra vez, sin cambiar nada: no se encola ni se simplifica nada.
    base = _simplificaciones(conn)
    conn.execute(upsert, {"e": e, "f": FUENTE, "ancho": 0.9})
    assert _simplificaciones(conn) == base
    # Con otra geometría: las 40, recalculadas en el acto con la nueva y fuera de la cola.
    conn.execute(upsert, {"e": e, "f": FUENTE, "ancho": 0.8})
    assert _simplificaciones(conn) > base
    assert _iguales_a_simplificar(conn, ids)
    assert conn.execute("SELECT count(*) FROM geo.frontera_resolucion_cola"
                        " WHERE frontera_id = ANY(%s)", (ids,)).fetchone()[0] == 0
    assert conn.execute("SELECT fronteras FROM geo.lote_resoluciones(%s)", (FUENTE,)
                        ).fetchone()[0] == []
    # La variable de la transacción queda vacía para la siguiente sentencia.
    assert conn.execute("SELECT current_setting('geo.resolucion_pendientes', true)"
                        ).fetchone()[0] == ""


@con_bd
def test_bd_de_poligono_a_punto_sale_de_la_cola(en_170) -> None:
    """Una frontera que deja de ser polígono pierde sus filas y sale de la cola, por el refresco
    (fuente que no se calcula en el acto) o en el acto (fuente por defecto)."""
    conn = en_170
    punto = "ST_SetSRID(ST_MakePoint(0, 0), 4326)"
    e = _entidad(conn, "a punto")
    f = _frontera(conn, e, POLIGONO, {"x": 0, "y": 0})
    conn.execute("SELECT geo.calcular_resoluciones(ARRAY[%s]::bigint[])", (f,))
    assert len(_filas(conn, f)) == 8
    conn.execute(f"UPDATE geo.entidad_frontera SET geom = {punto} WHERE id = %s", (f,))
    assert _en_cola(conn, f) and len(_filas(conn, f)) == 8
    assert conn.execute("SELECT fronteras FROM geo.lote_resoluciones(%s)", (FUENTE,)
                        ).fetchone()[0] == [f]
    assert conn.execute("SELECT fronteras FROM geo.refrescar_resoluciones(%s)", (FUENTE,)
                        ).fetchone() == (0,)
    assert _filas(conn, f) == [] and not _en_cola(conn, f)
    assert conn.execute("SELECT fronteras FROM geo.lote_resoluciones(%s)", (FUENTE,)
                        ).fetchone()[0] == []
    # En una fuente por defecto, en el acto.
    _fuente_por_defecto(conn)
    g = _frontera(conn, e, POLIGONO, {"x": 5, "y": 5})
    assert len(_filas(conn, g)) == 8
    conn.execute(f"UPDATE geo.entidad_frontera SET geom = {punto} WHERE id = %s", (g,))
    assert _filas(conn, g) == [] and not _en_cola(conn, g)


@con_bd
def test_bd_bbox_sobre_la_cruda(en_170) -> None:
    """Por bbox entra la frontera cuya cruda toca el bbox, como en la app (`geom && bbox` sobre la
    cruda), aunque su simplificada no lo toque; y no entra la que solo toca el bbox ampliado."""
    conn = en_170
    e1, e2, e3 = _entidad(conn, "pico"), _entidad(conn, "cerca"), _entidad(conn, "dentro")
    # Un cuadrado con un pico de 0,03° hacia el este: a 0,05 el pico se va, a 0,02 no.
    f1 = _frontera(conn, e1, "ST_GeomFromText('MULTIPOLYGON(((0 0, 1 0, 1 0.49, 1.03 0.5,"
                   " 1 0.51, 1 1, 0 1, 0 0)))')", {})
    # A 0,03° del bbox: dentro del bbox ampliado en 0,05, pero su cruda no lo toca.
    f2 = _frontera(conn, e2, "ST_Multi(ST_MakeEnvelope(0.9, 0.45, 0.98, 0.55))", {})
    f3 = _frontera(conn, e3, "ST_Multi(ST_MakeEnvelope(1.5, 0.45, 1.6, 0.55))", {})
    conn.execute("SELECT geo.calcular_resoluciones(ARRAY[%s, %s, %s]::bigint[])", (f1, f2, f3))
    caja = "ST_MakeEnvelope(1.01, 0.4, 2, 0.6, 4326)"
    # La app: la cruda.
    app = [r[0] for r in conn.execute(
        f"SELECT id FROM geo.entidad_frontera WHERE id = ANY(%s) AND geom && {caja} ORDER BY id",
        ([f1, f2, f3],)).fetchall()]
    assert app == [f1, f3]
    # El caso del borde de verdad: a 0,05 la simplificada del pico no toca el bbox.
    assert conn.execute(
        f"SELECT geom && {caja} FROM geo.frontera_resolucion x JOIN geo.resolucion r"
        "    ON r.id = x.resolucion_id WHERE x.frontera_id = %s AND r.tolerancia = 0.05",
        (f1,)).fetchone() == (False,)
    puntos = {t: u for t, u, _p in conn.execute(
        f"SELECT * FROM geo.puntos_resolucion(%s, NULL, {caja})", (FUENTE,)).fetchall()}
    for t in sorted(APP):
        por_bbox = [r[0] for r in conn.execute(
            f"SELECT frontera_id FROM geo.geometria_resolucion(%s, %s, NULL, {caja}) ORDER BY 1",
            (FUENTE, t)).fetchall()]
        por_entidad = [r[0] for r in conn.execute(
            "SELECT frontera_id FROM geo.geometria_resolucion(%s, %s, ARRAY[%s, %s, %s]::bigint[],"
            f" {caja}) ORDER BY 1", (FUENTE, t, e1, e2, e3)).fetchall()]
        assert por_bbox == por_entidad == app, t
        assert puntos[t] == len(app), t


@con_bd
def test_bd_carrera_con_el_refresco() -> None:
    """Dos sesiones, con datos confirmados (la BD tiene que estar ya en la 170). A, como un
    resoluciones-refrescar, tiene el candado y calcula tres fronteras sin confirmar; mientras, B,
    como la gestión, cambia y confirma la geometría de una que A calcula por primera vez (g), la
    vigencia de otra igual (v) y la vigencia de una que A está rehaciendo (m). A confirma lo
    calculado con lo viejo. Las tres quedan en la cola y el siguiente refresco las deja como
    están ahora. B no espera a A salvo en m (copiar la vigencia a filas que A está borrando)."""
    import threading
    import time

    import psycopg

    with (psycopg.connect(DSN, autocommit=True) as a, psycopg.connect(DSN, autocommit=True) as b,
          psycopg.connect(DSN, autocommit=True) as mira):
        if not _hay_170(a):
            pytest.skip("la BD no está en la 170 (confirmada)")
        b.execute("SET lock_timeout = '5s'")
        entidades: list[int] = []
        fronteras: list[int] = []
        try:
            for i, nombre in enumerate(("carrera g", "carrera v", "carrera m")):
                entidades.append(_entidad(b, nombre))
                fronteras.append(_frontera(b, entidades[-1], POLIGONO, {"x": 40 + 3 * i, "y": 40}))
            g, v, m = fronteras
            b.execute("SELECT geo.calcular_resoluciones(ARRAY[%s]::bigint[])", (m,))
            assert not any(_en_cola(b, f) for f in fronteras)
            cuadrado = "ST_SetSRID(ST_Multi(ST_MakeEnvelope(40, 40, 41, 41)), 4326)"
            with a.transaction():
                a.execute("SELECT pg_advisory_xact_lock(%s)", (resoluciones.CANDADO,))
                a.execute("SELECT geo.calcular_resoluciones(%s::bigint[])", (fronteras,))
                # B no espera: ni la geometría de g ni la vigencia de v (A aún no las tenía).
                t0 = time.monotonic()
                b.execute(f"UPDATE geo.entidad_frontera SET geom = {cuadrado} WHERE id = %s",
                          (g,))
                b.execute("UPDATE geo.entidad_frontera SET vigencia = '[2001-01-01,)'"
                          " WHERE id = %s", (v,))
                assert time.monotonic() - t0 < 2
                # La vigencia de m espera a que A confirme (A borró sus filas para rehacerlas).
                error: list[BaseException] = []

                def vigencia_m() -> None:
                    try:
                        b.execute("SET lock_timeout = '60s'")
                        b.execute("UPDATE geo.entidad_frontera SET vigencia = '[2001-01-01,)'"
                                  " WHERE id = %s", (m,))
                    except BaseException as exc:  # noqa: BLE001 - se relanza en el hilo principal
                        error.append(exc)

                hilo = threading.Thread(target=vigencia_m)
                hilo.start()
                pid = b.info.backend_pid
                for _ in range(100):
                    if mira.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                                    (pid,)).fetchone() == ("Lock",):
                        break
                    time.sleep(0.05)
                else:
                    raise AssertionError("B no llegó a esperar a A con m")
            hilo.join(30)
            assert not hilo.is_alive() and not error, error
            b.execute("SET lock_timeout = '5s'")
            # A confirmó lo viejo: g con el 100-gono, v y m con la vigencia de antes...
            assert len(_filas(b, g)) == 8
            assert b.execute("SELECT array_agg(DISTINCT vigencia::text)"
                             " FROM geo.frontera_resolucion WHERE frontera_id = ANY(%s)",
                             ([v, m],)).fetchone()[0] == ["(,)"]
            # ... pero las tres están en la cola: el siguiente lote las toma.
            assert all(_en_cola(b, f) for f in fronteras)
            lote = b.execute("SELECT fronteras FROM geo.lote_resoluciones(%s, NULL, NULL)",
                             (FUENTE,)).fetchone()[0]
            assert set(fronteras) <= set(lote)
            b.execute("SELECT geo.calcular_resoluciones(%s::bigint[])", (fronteras,))
            assert _filas(b, g) == [(0.05, True, 5)]
            assert _iguales_a_simplificar(b, fronteras)
            assert b.execute("SELECT array_agg(DISTINCT vigencia::text)"
                             " FROM geo.frontera_resolucion WHERE frontera_id = ANY(%s)",
                             ([v, m],)).fetchone()[0] == ["[2001-01-01,)"]
            assert not any(_en_cola(b, f) for f in fronteras)
        finally:
            b.execute("SET lock_timeout = '5s'")
            b.execute("DELETE FROM geo.entidad_frontera WHERE id = ANY(%s)", (fronteras,))
            ents = [r[0] for r in b.execute(
                "DELETE FROM geo.entidad WHERE id = ANY(%s) RETURNING entity_id",
                (entidades,)).fetchall()]
            b.execute("DELETE FROM public.entities WHERE id = ANY(%s)", (ents,))
