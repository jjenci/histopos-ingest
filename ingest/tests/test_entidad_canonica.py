"""Migración 171 (una entidad por territorio, fase 3) y su comando (`equivalencias-calcular`).

Las guardas estáticas corren siempre (también en el CI sin BD), como las de la 169: leen el SQL
de `db/migrations`.

* `geo.entidad.canonica_id` con FK y CHECK `NOT VALID` y su índice parcial, al final del up (el
  ACCESS EXCLUSIVE de `geo.entidad` dura lo mínimo); `geo.entidad_equivalencia` con su PK, una
  aceptada por entidad y un par por criterio;
* `geo.canonica` es `COALESCE(canonica_id, id)`;
* las cinco lecturas de la 169 cambian con `CREATE OR REPLACE` y el down las devuelve letra a
  letra; `geo.ubicacion_de` es la de la 169 con `geo.canonica` alrededor;
* la migración no calcula ni acepta nada (lo hacen `equivalencias-calcular` y
  `equivalencias-aceptar`), no lleva literales de país y bajo el ACCESS EXCLUSIVE de `geo.entidad`
  solo hay catálogo y el índice; ni `indicadores.observacion` ni `resolver_entidad` se tocan;
* un trigger en `geo.entidad` cierra cadenas y ciclos a quien escriba `canonica_id` directamente.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final; si la BD ya está en la 171, aplican el down dentro de ella. Toman ACCESS
EXCLUSIVE sobre `geo.entidad` hasta el ROLLBACK, siembran entidades y (para una observación)
apagan los triggers un momento con `session_replication_role`: úsalas con una BD desechable
(baseline + migraciones, o una copia), como superusuario, no con la que sirve a la web.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_entidad_canonica.py
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import pytest
from click.testing import CliRunner

from datamaps_ingest import equivalencias
from datamaps_ingest.cli import main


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


def _funcion(sql: str, nombre: str) -> str:
    """El bloque `CREATE [OR REPLACE] FUNCTION <nombre>( … $$;` tal cual está en el fichero."""
    m = re.search(rf"^CREATE (?:OR REPLACE )?FUNCTION {re.escape(nombre)}\(.*?^(?:END )?\$\$;$",
                  sql, re.DOTALL | re.MULTILINE)
    assert m, f"no encuentro {nombre}"
    return m.group(0)


def _comentario(sql: str, nombre: str) -> str:
    m = re.search(rf"^COMMENT ON FUNCTION {re.escape(nombre)}\(.*?';$", sql,
                  re.DOTALL | re.MULTILINE)
    assert m, f"no encuentro el comentario de {nombre}"
    return m.group(0)


UP = _migracion("171", "up")
DOWN = _migracion("171", "down")
UP169 = _migracion("169", "up")
LECTURAS = ("geo.cartografia_de", "geo.profundidad_de", "geo.ubicacion_de", "geo.niveles_de",
            "geo.hijas_de")
NUEVAS = ("geo.canonica", "geo.equivalentes", "geo.entidad_en_cartografia", "geo.orden_canonica",
          "geo.paises_a_comparar", "geo.calcular_equivalencias", "geo.aceptar_equivalencias",
          "geo.entidad_equivalencia_aplicar", "geo.entidad_canonica_sin_cadena")


# ── El esquema ────────────────────────────────────────────────────────────────────────


def test_la_tabla_de_equivalencias_tiene_lo_del_plan() -> None:
    plano = _plano(UP)
    tabla = re.search(r"CREATE TABLE geo\.entidad_equivalencia \((.*?)\); CREATE UNIQUE", plano
                      ).group(1)
    for columna in ("entidad_id bigint NOT NULL,", "canonica_id bigint NOT NULL,",
                    "criterio text NOT NULL", "medida double precision",
                    "aceptada boolean NOT NULL DEFAULT false",
                    "PRIMARY KEY (entidad_id, canonica_id, criterio)",
                    "CHECK (entidad_id <> canonica_id)",
                    "CHECK (criterio IN ('iso_3166_2', 'iou', 'manual'))"):
        assert columna in tabla, columna
    # Una canónica aceptada por entidad; un par por criterio, en el sentido que sea.
    assert ("ON geo.entidad_equivalencia (entidad_id) WHERE aceptada" in plano)
    assert ("(least(entidad_id, canonica_id), greatest(entidad_id, canonica_id), criterio)"
            in plano)


def _sentencias_tras(plano: str, marca: str) -> str:
    """Lo que va desde `marca` hasta el final, sin los cuerpos de las funciones."""
    return re.sub(r"\$\$.*?\$\$", "$$…$$", plano[plano.index(marca):])


def test_canonica_id_sin_recorrer_la_tabla_y_al_final() -> None:
    plano = _plano(UP)
    # La columna y sus restricciones, en una sola sentencia.
    columna = "ALTER TABLE geo.entidad ADD COLUMN canonica_id bigint, ADD CONSTRAINT"
    assert columna in plano
    assert ("FOREIGN KEY (canonica_id) REFERENCES geo.entidad(id) ON DELETE SET NULL NOT VALID"
            in plano)
    assert "CHECK (canonica_id <> id) NOT VALID" in plano
    assert ("CREATE INDEX ix_entidad_canonica ON geo.entidad (canonica_id) "
            "WHERE canonica_id IS NOT NULL;" in plano)
    # El recuento y las FK de la tabla (SHARE ROW EXCLUSIVE sobre geo.entidad), antes del ACCESS
    # EXCLUSIVE; la tabla se crea sin FK.
    recuento = plano.index("SELECT set_config('datamaps.m171_validar'")
    fk = plano.index("FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE")
    assert "FOREIGN KEY (canonica_id) REFERENCES geo.entidad(id) ON DELETE CASCADE" in plano
    # La tabla entera, por el montón: la deja en caché para el índice de la ventana.
    assert "count(e.actualizado_en) FROM geo.entidad e" in plano[recuento:fk]
    assert recuento < fk < plano.index(columna)
    assert "REFERENCES" not in plano[:fk]
    # Bajo el lock: solo catálogo, el índice, funciones SQL, el trigger, el GRANT y los VALIDATE
    # de una BD pequeña. Nada que cuente, recorra, calcule, acepte o escriba filas.
    ventana = _sentencias_tras(plano, columna)
    for fuera in ("count(", "LIMIT 100001", "LANGUAGE plpgsql", "UPDATE geo.", "INSERT INTO",
                  "DELETE FROM", "calcular_equivalencias(", "aceptar_equivalencias(", "ANALYZE"):
        assert fuera not in ventana, fuera
    funciones = re.findall(r"CREATE (?:OR REPLACE )?FUNCTION (geo\.\w+)\(", ventana)
    assert set(funciones) == {"geo.canonica", "geo.equivalentes", "geo.entidad_en_cartografia",
                              "geo.cartografia_de", "geo.profundidad_de", "geo.ubicacion_de"}
    assert re.findall(r"LANGUAGE (\w+)", ventana) == ["sql"] * len(funciones)
    # Los VALIDATE solo en una BD pequeña (el recuento, de antes del lock): en una grande, el
    # comando.
    bloque = re.findall(r"DO \$\$ BEGIN (.*?) END \$\$;", plano)[-1]
    assert "current_setting('datamaps.m171_validar', true) = 'true'" in bloque
    assert "VALIDATE CONSTRAINT entidad_canonica_fkey" in bloque
    assert set(equivalencias.RESTRICCIONES) == {"entidad_canonica_fkey",
                                                "entidad_canonica_distinta"}


def test_canonica_es_coalesce() -> None:
    cuerpo = _plano(_funcion(UP, "geo.canonica"))
    assert " STABLE " in cuerpo
    assert ("SELECT coalesce(e.canonica_id, e.id) FROM geo.entidad e WHERE e.id = p_entidad"
            in cuerpo)


def test_la_migracion_no_calcula_ni_acepta() -> None:
    """Las candidatas, equivalencias-calcular; la decisión (EE. UU.), equivalencias-aceptar."""
    fuera = _plano(re.sub(r"^CREATE (?:OR REPLACE )?FUNCTION .*?^(?:END )?\$\$;$", "", UP,
                          flags=re.DOTALL | re.MULTILINE))
    llamadas = re.findall(r"geo\.(calcular|aceptar)_equivalencias\(([^)]*)\)", fuera)
    assert llamadas == [("calcular", "text, bigint, double precision"),
                        ("aceptar", "text, bigint")], llamadas  # los COMMENT ON FUNCTION
    assert "aceptada = true" not in fuera
    for pesado in ("ST_Intersection", "ST_Area", "world.admin_area"):
        assert pesado not in fuera, pesado
    for prohibido in ("COMMIT", "VACUUM", "TRUNCATE", "indicadores.observacion SET",
                      "ALTER TABLE indicadores", "FUNCTION indicadores.resolver_entidad"):
        assert prohibido not in _plano(UP), prohibido


def test_sin_literales_de_pais_ni_de_cartografia_en_las_funciones() -> None:
    for nombre in NUEVAS + LECTURAS:
        cuerpo = _sin_comentarios(_funcion(UP, nombre))
        for literal in ("'USA'", "'ESP'", "'geoboundaries", "'natural_earth'", "'ign_es'",
                        "'un_m49'", "iso_3166_1"):
            assert literal not in cuerpo, (nombre, literal)
    # Ni en la migración: EE. UU. lo acepta el comando.
    assert "'USA'" not in _sin_comentarios(UP)


def test_las_lecturas_cambian_con_create_or_replace_y_la_misma_firma() -> None:
    for nombre in LECTURAS:
        nueva, vieja = _funcion(UP, nombre), _funcion(UP169, nombre)
        assert nueva.startswith(f"CREATE OR REPLACE FUNCTION {nombre}("), nombre
        firma = re.compile(r"^CREATE (?:OR REPLACE )?FUNCTION (.*?) AS \$\$", re.DOTALL)
        assert (re.sub(r"\s+", " ", firma.match(nueva).group(1))
                == re.sub(r"\s+", " ", firma.match(vieja).group(1))), nombre
    # Y quien recibe un ámbito lo pasa a la unidad de esa cartografía.
    for nombre in ("geo.niveles_de", "geo.hijas_de"):
        assert ("v_ambito := coalesce(geo.entidad_en_cartografia(v_ambito, v_c, v_f), v_ambito);"
                in _plano(_funcion(UP, nombre))), nombre


def test_ubicacion_de_es_la_de_la_169_con_la_canonica() -> None:
    vieja = _funcion(UP169, "geo.ubicacion_de")
    esperada = (vieja.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
                .replace("    SELECT CASE\n", "    SELECT geo.canonica(CASE\n", 1)
                .replace("    END\n      FROM t", "    END)\n      FROM t", 1))
    assert esperada != vieja
    assert _funcion(UP, "geo.ubicacion_de") == esperada


def test_hijas_de_devuelve_ids_canonicas_y_el_nombre_de_la_unidad() -> None:
    cuerpo = _plano(_funcion(UP, "geo.hijas_de"))
    assert ("SELECT coalesce(e.canonica_id, s.entidad_id), e.nombre, "
            "coalesce(op.canonica_id, s.padre_id), coalesce(oq.canonica_id, s.pais_id)" in cuerpo)
    # Las hijas se cuentan por la unidad cruda de la cartografía.
    assert "h.padre_id = s.entidad_id" in cuerpo


def test_el_down_devuelve_las_de_la_169_letra_a_letra() -> None:
    plano = _plano(DOWN)
    for nombre in LECTURAS:
        vieja = _funcion(UP169, nombre).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
        assert vieja in DOWN, f"{nombre}: el down tiene que traer la de la 169 tal cual"
        assert _comentario(UP169, nombre) in DOWN, nombre
        # Antes de quitar lo que llaman las de la 171.
        assert (plano.index(_plano(vieja))
                < plano.index("DROP FUNCTION IF EXISTS geo.canonica(bigint);"))
    for objeto in ("DROP VIEW IF EXISTS geo.v_entidad_equivalencia;",
                   "DROP TABLE IF EXISTS geo.entidad_equivalencia;",
                   "DROP FUNCTION IF EXISTS geo.entidad_equivalencia_aplicar();",
                   "DROP FUNCTION IF EXISTS geo.calcular_equivalencias(text, bigint, double"
                   " precision);",
                   "DROP FUNCTION IF EXISTS geo.paises_a_comparar();",
                   "DROP FUNCTION IF EXISTS geo.aceptar_equivalencias(text, bigint);",
                   "DROP FUNCTION IF EXISTS geo.orden_canonica(bigint);",
                   "DROP FUNCTION IF EXISTS geo.entidad_en_cartografia(bigint, text, date);",
                   "DROP FUNCTION IF EXISTS geo.equivalentes(bigint);",
                   "DROP INDEX IF EXISTS geo.ix_entidad_canonica;",
                   "ALTER TABLE geo.entidad DROP COLUMN IF EXISTS canonica_id;"):
        assert objeto in plano, objeto


def test_permisos_de_la_web() -> None:
    plano = _plano(UP)
    assert ("GRANT SELECT ON geo.entidad_equivalencia, geo.v_entidad_equivalencia TO app_web;"
            in plano)
    grant = re.search(r"GRANT EXECUTE ON FUNCTION (.*?) TO app_web;", plano).group(1)
    for firma in ("geo.canonica(bigint)", "geo.equivalentes(bigint)",
                  "geo.entidad_en_cartografia(bigint, text, date)"):
        assert firma in grant, firma
    assert "calcular_equivalencias" not in grant  # escribe: es de la ingesta
    for nombre in ("geo.canonica", "geo.equivalentes", "geo.entidad_en_cartografia"):
        cuerpo = _plano(_funcion(UP, nombre))
        assert " STABLE " in cuerpo, nombre
        assert not re.search(r"\b(INSERT|UPDATE|DELETE)\b", cuerpo), nombre


# ── El comando ────────────────────────────────────────────────────────────────────────


def test_los_comandos_estan_registrados() -> None:
    r = CliRunner().invoke(main, ["equivalencias-calcular", "--help"])
    assert r.exit_code == 0, r.output
    assert "--criterio" in r.output and "--pais" in r.output and "--umbral" in r.output
    r = CliRunner().invoke(main, ["equivalencias-aceptar", "--help"])
    assert r.exit_code == 0, r.output
    assert "--pais" in r.output and "--dry-run" in r.output


def test_aceptar_es_por_pais_y_criterio() -> None:
    cuerpo = _plano(_funcion(UP, "geo.aceptar_equivalencias"))
    assert "u.pais_id = p_pais" in cuerpo and "NOT c.aceptada" in cuerpo
    assert "c.criterio = p_criterio" in cuerpo


def test_el_trigger_de_geo_entidad_solo_salta_al_escribir_canonica_id() -> None:
    """Sin coste en las cargas: no salta si canonica_id es nula ni si el UPDATE no la nombra."""
    plano = _plano(UP)
    assert ("CREATE TRIGGER trg_entidad_canonica BEFORE INSERT OR UPDATE OF canonica_id ON "
            "geo.entidad FOR EACH ROW WHEN (NEW.canonica_id IS NOT NULL) EXECUTE FUNCTION "
            "geo.entidad_canonica_sin_cadena();" in plano)
    assert plano.index("CREATE TRIGGER trg_entidad_canonica") > plano.index(
        "ALTER TABLE geo.entidad ADD COLUMN canonica_id")
    cuerpo = _plano(_funcion(UP, "geo.entidad_canonica_sin_cadena"))
    assert "e.id = NEW.canonica_id" in cuerpo and "e.canonica_id = NEW.id" in cuerpo
    abajo = _plano(DOWN)
    assert (abajo.index("DROP TRIGGER IF EXISTS trg_entidad_canonica ON geo.entidad;")
            < abajo.index("ALTER TABLE geo.entidad DROP COLUMN IF EXISTS canonica_id;"))
    assert "DROP FUNCTION IF EXISTS geo.entidad_canonica_sin_cadena();" in abajo


@pytest.mark.parametrize(("kwargs", "error"), [
    ({"criterios": ["otro"]}, "criterio desconocido"),
    ({"umbral": 0}, "umbral"),
    ({"umbral": 1.5}, "umbral"),
])
def test_calcular_rechaza_antes_de_tocar_la_bd(kwargs: dict, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        equivalencias.calcular(object(), **kwargs)


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '5s'")
            yield c
        finally:
            c.rollback()


def _hay_171(conn) -> bool:
    return conn.execute("SELECT to_regclass('geo.entidad_equivalencia') IS NOT NULL").fetchone()[0]


@pytest.fixture
def en_170(conn):
    """La BD como antes de la 171 (aplica el down dentro de la transacción si hace falta)."""
    if _hay_171(conn):
        conn.execute(DOWN)
    return conn


def _forma(conn) -> dict[str, object]:
    return {
        "funciones": conn.execute(
            "SELECT array_agg(p.oid::regprocedure::text || md5(pg_get_functiondef(p.oid))"
            "                 ORDER BY p.oid::regprocedure::text)"
            "  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
            " WHERE n.nspname = 'geo' AND p.prokind = 'f'").fetchone()[0],
        "comentarios": conn.execute(
            "SELECT array_agg(obj_description(p.oid, 'pg_proc') ORDER BY p.oid::regprocedure::text)"
            "  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
            " WHERE n.nspname = 'geo' AND p.proname IN ('cartografia_de', 'profundidad_de',"
            " 'ubicacion_de', 'niveles_de', 'hijas_de')").fetchone()[0],
        "columnas": conn.execute(
            "SELECT array_agg(attname ORDER BY attnum) FROM pg_attribute"
            " WHERE attrelid = 'geo.entidad'::regclass AND attnum > 0 AND NOT attisdropped"
        ).fetchone()[0],
        "restricciones": conn.execute(
            "SELECT array_agg(conname::text ORDER BY conname) FROM pg_constraint"
            " WHERE conrelid = 'geo.entidad'::regclass").fetchone()[0],
        "indices": conn.execute(
            "SELECT array_agg(indexrelid::regclass::text ORDER BY 1) FROM pg_index"
            " WHERE indrelid = 'geo.entidad'::regclass").fetchone()[0],
    }


CA, CB = "prueba_171_a", "prueba_171_b"
FA, FB = "prueba_171_fa", "prueba_171_fb"


def _entidad(conn, nombre: str, origen: str = "world.admin_area") -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    return conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, %s, %s) RETURNING id",
        (ent, f"prueba 171 · {nombre}", origen, str(ent))).fetchone()[0]


def _arista(conn, padre: int, hijo: int, fuente: str) -> None:
    conn.execute("INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, fuente_id)"
                 " VALUES (%s, %s, %s)", (padre, hijo, fuente))


def _cuadro(conn, ent: int, fuente: str, x0: float, y0: float, x1: float, y1: float) -> None:
    conn.execute(
        "INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom)"
        " VALUES (%s, %s, ST_Multi(ST_MakeEnvelope(%s, %s, %s, %s, 4326)))",
        (ent, fuente, x0, y0, x1, y1))


def _mundo(conn) -> dict[str, int]:
    """Un país con dos cartografías (A: FA 1-2; B: FB 1-1) y estas unidades:

    a1 [0,1]x[0,1] (A, con hija a11) ~ b1 [0,1]x[0,1.02] (B, con una observación): IoU 0,98
    a2 [2,3]x[0,1] (A, ISO QZ-02 en world.admin_area) ~ b2 [2.3,3.3]x[0,1] (B, QZ-02 en
       geo.entidad_codigo): IoU 0,54, el punto de cada una dentro de la otra
    x1 [5,6]x[0,1] en A y en B ~ y1, el mismo cuadro solo en B: comparten B, no son candidatas
    """
    conn.execute("INSERT INTO geo.cartografia (id, nombre, proveedor, orden) VALUES"
                 " (%s, 'prueba a', 'prueba', 998), (%s, 'prueba b', 'prueba', 999)", (CA, CB))
    conn.execute("INSERT INTO geo.cartografia_fuente VALUES (%s, %s, 1, 2), (%s, %s, 1, 1)",
                 (CA, FA, CB, FB))
    e = {"pais": _entidad(conn, "país", "world.country")}
    for n in ("a1", "a11", "a2", "b1", "b2", "x1", "y1"):
        e[n] = _entidad(conn, n)
    for padre, hijo, fuente in (("pais", "a1", FA), ("a1", "a11", FA), ("pais", "a2", FA),
                                ("pais", "x1", FA), ("pais", "b1", FB), ("pais", "b2", FB),
                                ("pais", "x1", FB), ("pais", "y1", FB)):
        _arista(conn, e[padre], e[hijo], fuente)
    _cuadro(conn, e["a1"], FA, 0, 0, 1, 1)
    _cuadro(conn, e["a11"], FA, 0, 0, 0.5, 1)
    _cuadro(conn, e["b1"], FB, 0, 0, 1, 1.02)
    _cuadro(conn, e["a2"], FA, 2, 0, 3, 1)
    _cuadro(conn, e["b2"], FB, 2.3, 0, 3.3, 1)
    _cuadro(conn, e["x1"], FA, 5, 0, 6, 1)
    _cuadro(conn, e["x1"], FB, 5, 0, 6, 1)
    _cuadro(conn, e["y1"], FB, 5, 0, 6, 1)
    # El ISO de a2 está en su unidad de world.admin_area (como el de CGAZ en EE. UU., 136).
    unidad = conn.execute(
        "INSERT INTO world.dataset_unit (source_id, level, license, attribution)"
        " VALUES ('geoboundaries_cgaz', 1, 'prueba', 'prueba') RETURNING id").fetchone()[0]
    conn.execute(
        "INSERT INTO world.admin_area (dataset_unit_id, source_id, source_code, level, name,"
        " iso_3166_2, geom) VALUES (%s, 'geoboundaries_cgaz', 'prueba171-a2', 1, 'a2', 'QZ-02',"
        " ST_Multi(ST_MakeEnvelope(2, 0, 3, 1, 4326)))", (unidad,))
    conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo) VALUES"
                 " (%s, 'geoboundaries_cgaz', 'prueba171-a2'), (%s, 'iso_3166_2', 'QZ-02')",
                 (e["a2"], e["b2"]))
    for c in (CA, CB):
        conn.execute("SELECT * FROM geo.refrescar_niveles(%s)", (c,))
    # Una observación de b1 (sin serie ni instantánea: los triggers y las FK, apagados un momento).
    conn.execute("SET LOCAL session_replication_role = replica")
    conn.execute("INSERT INTO indicadores.observacion (serie_id, nivel, codigo_ine, periodo, anyo,"
                 " snapshot_id, entidad_id, valor) VALUES (-171, 'adm1', 'QZ-01', '2020', 2020,"
                 " gen_random_uuid(), %s, 1)", (e["b1"],))
    conn.execute("SET LOCAL session_replication_role = origin")
    return e


def _candidatas(conn, e: dict[str, int]) -> dict[tuple[int, int, str], tuple]:
    ids = list(e.values())
    return {(r[0], r[1], r[2]): (r[3], r[4]) for r in conn.execute(
        "SELECT entidad_id, canonica_id, criterio, round(medida::numeric, 3)::float8, aceptada"
        "  FROM geo.entidad_equivalencia WHERE entidad_id = ANY (%s) OR canonica_id = ANY (%s)",
        (ids, ids)).fetchall()}


@con_bd
def test_bd_up_y_down_dejan_la_forma(en_170) -> None:
    conn = en_170
    antes = _forma(conn)
    conn.execute(UP)
    despues = _forma(conn)
    assert despues != antes
    assert "canonica_id" in despues["columnas"]
    # Validadas solo en una BD pequeña; en una grande, las valida equivalencias-calcular.
    pequena = conn.execute(
        "SELECT count(*) <= 100000 FROM (SELECT 1 FROM geo.entidad LIMIT 100001) x").fetchone()[0]
    assert conn.execute(
        "SELECT conname, convalidated FROM pg_constraint WHERE conrelid = 'geo.entidad'::regclass"
        " AND conname LIKE 'entidad_canonica%' ORDER BY 1").fetchall() == [
        ("entidad_canonica_distinta", pequena), ("entidad_canonica_fkey", pequena)]
    conn.execute(DOWN)
    assert _forma(conn) == antes


@con_bd
def test_bd_calcular_y_elegir_la_canonica(en_170) -> None:
    conn = en_170
    conn.execute(UP)
    e = _mundo(conn)
    iou = conn.execute("SELECT * FROM geo.calcular_equivalencias('iou', %s)", (e["pais"],)
                       ).fetchone()
    assert iou[:2] == ("iou", e["pais"]) and iou[3:] == (1, 1, 0, 0)
    iso = conn.execute("SELECT * FROM geo.calcular_equivalencias('iso_3166_2', %s)", (e["pais"],)
                       ).fetchone()
    assert iso[3:] == (1, 1, 0, 0)
    # b1 tiene el dato: es la canónica; a2 y b2 sin dato: la de la cartografía de defecto del país
    # (A, que refrescar_niveles deduce porque solo subdivide ese país). x1 e y1 comparten B.
    assert _candidatas(conn, e) == {
        (e["a1"], e["b1"], "iou"): (pytest.approx(0.98, abs=1e-3), False),
        (e["b2"], e["a2"], "iso_3166_2"): (pytest.approx(0.538, abs=1e-3), False),
    }
    assert conn.execute("SELECT geo.cartografia_de(%s)", (e["pais"],)).fetchone() == (CA,)
    # Por diferencia: otra pasada no cambia nada; una que ya no sale, se va.
    assert conn.execute("SELECT altas, bajas FROM geo.calcular_equivalencias('iou', %s)",
                        (e["pais"],)).fetchone() == (0, 0)
    conn.execute("UPDATE geo.entidad_frontera SET geom = ST_Multi(ST_MakeEnvelope(0, 0, 1, 1.5,"
                 " 4326)) WHERE entidad_id = %s", (e["b1"],))
    assert conn.execute("SELECT candidatas, bajas FROM geo.calcular_equivalencias('iou', %s)",
                        (e["pais"],)).fetchone() == (0, 1)
    # Con un umbral menor salen también a2 ~ b2 (0,54) y a1 ~ b1 estirada (1 / 1,5).
    assert conn.execute("SELECT candidatas FROM geo.calcular_equivalencias('iou', %s, 0.5)",
                        (e["pais"],)).fetchone() == (2,)


@con_bd
def test_bd_aceptar_pone_la_canonica_sin_cadenas(en_170) -> None:
    conn = en_170
    conn.execute(UP)
    e = _mundo(conn)
    conn.execute("SELECT * FROM geo.calcular_equivalencias('iou', %s)", (e["pais"],))
    conn.execute("SELECT * FROM geo.calcular_equivalencias('iso_3166_2', %s)", (e["pais"],))

    def canonica(x: str) -> tuple:
        return conn.execute("SELECT e.canonica_id, geo.canonica(e.id) FROM geo.entidad e"
                            " WHERE e.id = %s", (e[x],)).fetchone()

    assert canonica("a1") == (None, e["a1"])
    conn.execute("UPDATE geo.entidad_equivalencia SET aceptada = true WHERE entidad_id = %s",
                 (e["a1"],))
    assert canonica("a1") == (e["b1"], e["b1"])
    assert {r[0] for r in conn.execute("SELECT geo.equivalentes(%s)", (e["a1"],))} == {
        e["a1"], e["b1"]}
    conn.execute("UPDATE geo.entidad_equivalencia SET aceptada = false WHERE entidad_id = %s",
                 (e["a1"],))
    assert canonica("a1") == (None, e["a1"])
    conn.execute("UPDATE geo.entidad_equivalencia SET aceptada = true WHERE entidad_id = %s",
                 (e["a1"],))
    import psycopg

    def falla(sql: str, args: tuple, error: str) -> None:
        with pytest.raises(psycopg.Error, match=error), conn.transaction():
            conn.execute(sql, args)

    manual = ("INSERT INTO geo.entidad_equivalencia (entidad_id, canonica_id, criterio, aceptada)"
              " VALUES (%s, %s, 'manual', true)")
    # b1 es canónica de a1: no puede tener canónica; nadie puede tener por canónica a a1.
    falla(manual, (e["b1"], e["y1"]), "es la canónica de otras")
    falla(manual, (e["y1"], e["a1"]), "tiene a su vez canónica")
    # a2 (en A) no puede entrar en la clase de b1, que ya tiene a a1 en A.
    falla(manual, (e["a2"], e["b1"]), "dos unidades en una cartografía")
    # Una entidad, una canónica aceptada.
    falla(manual, (e["a1"], e["y1"]), "ux_entidad_equivalencia_aceptada")
    # Borrar la canónica deja a las suyas sin canónica (a2, sin observaciones que la retengan).
    conn.execute("UPDATE geo.entidad_equivalencia SET aceptada = true WHERE entidad_id = %s",
                 (e["b2"],))
    assert canonica("b2") == (e["a2"], e["a2"])
    conn.execute("DELETE FROM geo.entidad WHERE id = %s", (e["a2"],))
    assert canonica("b2") == (None, e["b2"])
    assert conn.execute("SELECT count(*) FROM geo.entidad_equivalencia WHERE entidad_id = %s",
                        (e["b2"],)).fetchone() == (0,)


@con_bd
def test_bd_lecturas_por_la_clase(en_170) -> None:
    conn = en_170
    conn.execute(UP)
    e = _mundo(conn)
    conn.execute("INSERT INTO geo.entidad_equivalencia (entidad_id, canonica_id, criterio,"
                 " aceptada) VALUES (%s, %s, 'manual', true)", (e["a1"], e["b1"]))

    def uno(sql: str, *args) -> object:
        return conn.execute(sql, args).fetchone()[0]

    # El token de la equivalente da la canónica.
    assert uno("SELECT geo.ubicacion_de(%s)", f"id:{e['a1']}") == e["b1"]
    assert uno("SELECT geo.ubicacion_de(%s)", f"id:{e['b1']}") == e["b1"]
    # b1 no está en A, pero su clase sí (a1).
    assert uno("SELECT geo.entidad_en_cartografia(%s, %s)", e["b1"], CA) == e["a1"]
    assert uno("SELECT geo.entidad_en_cartografia(%s, %s)", e["b1"], CB) == e["b1"]
    assert uno("SELECT geo.profundidad_de(%s, %s)", e["b1"], CA) == 1
    assert uno("SELECT geo.cartografia_de(%s, %s)", e["b1"], CA) == CA
    assert conn.execute("SELECT profundidad, n_unidades FROM geo.niveles_de(%s, %s)",
                        (e["b1"], CA)).fetchall() == [(2, 1)]
    # Las hijas de b1 en A son las de a1, con el padre canónico.
    assert conn.execute("SELECT entidad_id, padre_id, pais_id, profundidad"
                        "  FROM geo.hijas_de(%s, %s)",
                        (e["b1"], CA)).fetchall() == [(e["a11"], e["b1"], e["pais"], 2)]
    # Las del país en A: a1 sale con la id canónica y el nombre de su unidad en A.
    hijas = {r[0]: r[1] for r in conn.execute(
        "SELECT entidad_id, nombre FROM geo.hijas_de(%s, %s, 1)", (e["pais"], CA)).fetchall()}
    assert hijas == {e["b1"]: "prueba 171 · a1", e["a2"]: "prueba 171 · a2",
                     e["x1"]: "prueba 171 · x1"}
    # Sin la equivalencia, como en la 169.
    conn.execute("DELETE FROM geo.entidad_equivalencia WHERE entidad_id = %s", (e["a1"],))
    assert uno("SELECT geo.profundidad_de(%s, %s)", e["b1"], CA) is None
    assert conn.execute("SELECT count(*) FROM geo.hijas_de(%s, %s)", (e["b1"], CA)
                        ).fetchone() == (0,)


@con_bd
def test_bd_permisos_de_app_web(en_170) -> None:
    conn = en_170
    conn.execute(UP)
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web')"
                        ).fetchone()[0]:
        pytest.skip("la BD no tiene el rol app_web (148)")
    e = _mundo(conn)
    conn.execute("INSERT INTO geo.entidad_equivalencia (entidad_id, canonica_id, criterio,"
                 " aceptada) VALUES (%s, %s, 'manual', true)", (e["a1"], e["b1"]))
    assert not conn.execute("SELECT has_table_privilege('app_web', 'geo.entidad_equivalencia',"
                            " 'INSERT')").fetchone()[0]
    conn.execute("SET LOCAL ROLE app_web")
    try:
        assert conn.execute("SELECT count(*) FROM geo.v_entidad_equivalencia WHERE entidad_id = %s",
                            (e["a1"],)).fetchone() == (1,)
        assert conn.execute("SELECT geo.canonica(%s), geo.entidad_en_cartografia(%s, %s)",
                            (e["a1"], e["b1"], CA)).fetchone() == (e["b1"], e["a1"])
        assert conn.execute("SELECT count(*) FROM geo.hijas_de(%s, %s)", (e["b1"], CA)
                            ).fetchone() == (1,)
    finally:
        conn.execute("RESET ROLE")


@con_bd
def test_bd_eeuu_con_datos(en_170) -> None:
    """Con el mundo cargado: lo que acepta equivalencias-aceptar para EE. UU. son divisiones de
    EE. UU. y su canónica es la entidad con el ISO 3166-2 en geo.entidad_codigo (la de NE)."""
    conn = en_170
    usa = conn.execute("SELECT geo.entidad_por_codigo('iso_3166_1_alpha3', 'USA')").fetchone()[0]
    if usa is None or not conn.execute(
            "SELECT EXISTS (SELECT 1 FROM geo.ubicacion_nivel WHERE pais_id = %s"
            " AND profundidad = 1)", (usa,)).fetchone()[0]:
        pytest.skip("la BD no tiene las divisiones de EE. UU.")
    conn.execute(UP)
    # La migración no acepta nada: lo hacen equivalencias-calcular y equivalencias-aceptar.
    assert conn.execute("SELECT count(*) FROM geo.entidad_equivalencia").fetchone() == (0,)
    conn.execute("SELECT * FROM geo.calcular_equivalencias('iso_3166_2', %s)", (usa,))
    assert conn.execute("SELECT geo.aceptar_equivalencias('iso_3166_2', %s)", (usa,)
                        ).fetchone()[0] >= 50
    filas = conn.execute(
        "SELECT q.entidad_id, q.canonica_id, q.criterio, q.medida,"
        "       EXISTS (SELECT 1 FROM geo.entidad_codigo k WHERE k.entidad_id = q.canonica_id"
        "                  AND k.esquema = 'iso_3166_2'),"
        "       (SELECT e.canonica_id FROM geo.entidad e WHERE e.id = q.entidad_id)"
        "  FROM geo.entidad_equivalencia q WHERE q.aceptada").fetchall()
    assert len(filas) >= 50
    for entidad, canonica, criterio, medida, con_iso, puesta in filas:
        assert criterio == "iso_3166_2"
        assert con_iso, entidad
        assert puesta == canonica
        assert medida is None or medida > 0.5, (entidad, medida)
    # Las de CGAZ salen en hijas_de con la canónica, sin repetir ninguna.
    hijas = [r[0] for r in conn.execute(
        "SELECT entidad_id FROM geo.hijas_de(%s, 'geoboundaries_cgaz', 1)", (usa,)).fetchall()]
    assert len(hijas) == len(set(hijas))
    cgaz = {r[0] for r in conn.execute(
        "SELECT entidad_id FROM geo.ubicacion_nivel WHERE cartografia_id = 'geoboundaries_cgaz'"
        " AND pais_id = %s AND profundidad = 1", (usa,)).fetchall()}
    aceptadas = {entidad: canonica for entidad, canonica, *_ in filas if entidad in cgaz}
    assert aceptadas
    assert set(aceptadas.values()) <= set(hijas)
    assert not set(aceptadas) & set(hijas)


@con_bd
def test_bd_aceptar_por_pais(en_170) -> None:
    conn = en_170
    conn.execute(UP)
    e = _mundo(conn)
    conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo)"
                 " VALUES (%s, 'iso_3166_1_alpha3', 'QZQ')", (e["pais"],))
    # calcular valida al final las restricciones de geo.entidad (en una BD grande siguen NOT
    # VALID): un ALTER no puede con la FK diferida de las entidades de prueba pendiente.
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    r = equivalencias.calcular(conn, pais="iso_3166_1_alpha3:QZQ", confirmar=False)
    assert [(f["criterio"], f["candidatas"]) for f in r] == [("iso_3166_2", 1), ("iou", 1)]
    # Solo las del criterio y el país; una segunda vez, nada.
    assert equivalencias.aceptar(conn, "iou", "iso_3166_1_alpha3:QZQ", confirmar=False) == 1
    assert equivalencias.aceptar(conn, "iou", "iso_3166_1_alpha3:QZQ", confirmar=False) == 0
    assert conn.execute("SELECT canonica_id FROM geo.entidad WHERE id = %s", (e["a1"],)
                        ).fetchone() == (e["b1"],)
    assert conn.execute("SELECT aceptada FROM geo.entidad_equivalencia WHERE entidad_id = %s",
                        (e["b2"],)).fetchone() == (False,)
    with pytest.raises(ValueError, match="no resuelve"):
        equivalencias.aceptar(conn, "iou", "iso_3166_1_alpha3:QQQ", confirmar=False)


@con_bd
def test_bd_escritura_directa_sin_cadenas_ni_ciclos(en_170) -> None:
    """Quien escriba geo.entidad.canonica_id sin pasar por las equivalencias no deja cadenas."""
    import psycopg

    conn = en_170
    conn.execute(UP)
    d, e, f = (_entidad(conn, n) for n in ("d", "e", "f"))

    def falla(sql: str, args: tuple, error: str) -> None:
        with pytest.raises(psycopg.Error, match=error), conn.transaction():
            conn.execute(sql, args)

    poner = "UPDATE geo.entidad SET canonica_id = %s WHERE id = %s"
    conn.execute(poner, (e, d))                                  # d → e
    falla(poner, (d, e), "tiene a su vez canónica")              # e → d: ciclo
    falla(poner, (d, f), "tiene a su vez canónica")              # f → d: cadena
    falla(poner, (f, e), "es la canónica de otras")              # e → f: cadena
    # Las dos a la vez en una sentencia: la segunda fila ve la primera.
    conn.execute("UPDATE geo.entidad SET canonica_id = NULL WHERE id = %s", (d,))
    falla("UPDATE geo.entidad SET canonica_id = CASE id WHEN %s THEN %s ELSE %s END"
          " WHERE id IN (%s, %s)", (d, e, d, d, e), "tiene a su vez canónica|es la canónica")
    # Un alta con canónica también pasa por él; sin canónica (las cargas), no salta.
    conn.execute(poner, (e, d))
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    with pytest.raises(psycopg.Error, match="tiene a su vez canónica"), conn.transaction():
        conn.execute("INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo,"
                     " codigo_legacy, canonica_id) VALUES (%s, 'territorio', 'prueba 171 · g',"
                     " 'world.admin_area', %s, %s)", (ent, str(ent), d))
    assert conn.execute("SELECT tgname FROM pg_trigger WHERE tgname = 'trg_entidad_canonica'"
                        " AND tgrelid = 'geo.entidad'::regclass").fetchone() == (
        "trg_entidad_canonica",)
