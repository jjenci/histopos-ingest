"""Migración 182 (fase 5, I5): resultado_de y participacion_de leen la tabla del nivel pedido.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`.

* solo reemplaza las dos funciones de la 179 (misma firma, mismas columnas), con su GRANT;
* PL/pgSQL STABLE con plan_cache_mode = force_custom_plan, sin STRICT, SECURITY DEFINER ni orden;
* sin literales (ni de país, jurisdicción, nivel o esquema, ni `origen_modelo`/`codigo_legacy`);
* la genérica primero, las cuatro tablas de clase por el uuid y el partido canónico;
* el down devuelve, letra por letra, las definiciones de la 179.

Las pruebas con BD usan el mundo sintético de `test_resultado_por_entidad.py` (una jurisdicción y
dos elecciones con datos en todos los niveles, en una transacción que se revierte; se saltan sin
`DATAMAPS_TEST_DSN` o con una BD con datos). Si la BD aún no está en la 182, la aplican dentro de
su transacción. Comparan las funciones con las vistas de la 179, que siguen siendo la regla, con
listas pequeñas y grandes (los dos caminos del reparto), mezcladas, con repetidas, NULL e ids que
no existen; y el down.

La paridad con los datos reales (10 generales × provincias, municipios de España, secciones de las
provincias 28 y 08 y del municipio 28079, mesas de tres secciones y una lista mezclada) y los
tiempos frente a la 179 y a las consultas viejas de la app se midieron en la BD del PC dentro de
BEGIN … ROLLBACK (informe del paso I5 de la fase 5).
"""

from __future__ import annotations

import re

import pytest
from test_resultado_por_entidad import (  # noqa: F401 (fixtures)
    DSN,
    ELEC,
    ELEC2,
    FIRMA,
    FUNCIONES,
    _migracion,
    _plano,
    _sentencias,
    conn,
    mundo,
)

UP = _migracion("182", "up")
DOWN = _migracion("182", "down")
UP179 = _migracion("179", "up")
TABLAS_DE_CLASE = ("geo.provincia", "geo.municipio", "geo.seccion_censal", "geo.mesa_electoral")


def _funcion(sql: str, nombre: str, verbo: str = "CREATE OR REPLACE FUNCTION") -> str:
    p = _plano(sql)
    inicio = p.index(f"{verbo} elections.{nombre}(")
    return p[inicio: p.index("$$;", inicio) + 3]


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_solo_reemplaza_las_dos_funciones() -> None:
    verbos = [" ".join(s.split()[:5]) for s in _sentencias(UP)]
    assert verbos == [
        "CREATE OR REPLACE FUNCTION elections.resultado_de(p_eleccion",
        "COMMENT ON FUNCTION elections.resultado_de(text, bigint[],",
        "CREATE OR REPLACE FUNCTION elections.participacion_de(p_eleccion",
        "COMMENT ON FUNCTION elections.participacion_de(text, bigint[],",
        "GRANT EXECUTE ON FUNCTION elections.resultado_de(text,",
    ], verbos
    sin_cuerpos = re.sub(r"\$\$.*?\$\$", "$$", _plano(UP))
    for prohibido in ("ALTER ", "DROP ", "INSERT ", "UPDATE ", "DELETE ", "TRUNCATE",
                      "CREATE INDEX", "CREATE VIEW", "LOCK TABLE"):
        assert prohibido not in sin_cuerpos, prohibido
    assert (f"GRANT EXECUTE ON FUNCTION elections.resultado_de{FIRMA}, "
            f"elections.participacion_de{FIRMA} TO app_web;") in _plano(UP)


def test_misma_firma_y_mismas_columnas_que_la_179() -> None:
    for f in FUNCIONES:
        nueva = _funcion(UP, f)
        vieja = _funcion(UP179, f, "CREATE FUNCTION")
        cabecera = re.compile(r"\((p_eleccion.*?)\) RETURNS TABLE \((.*?)\)")
        assert cabecera.search(nueva).groups() == cabecera.search(vieja).groups(), f


def test_plpgsql_planificada_en_cada_llamada() -> None:
    for f in FUNCIONES:
        cab = _funcion(UP, f).split("$$")[0]
        assert ("LANGUAGE plpgsql STABLE PARALLEL SAFE "
                "SET plan_cache_mode = force_custom_plan") in cab
        for prohibido in ("STRICT", "SECURITY DEFINER", "VOLATILE"):
            assert prohibido not in cab, prohibido
        assert "ORDER BY" not in _funcion(UP, f)


def test_sin_literales() -> None:
    # Los cuerpos sin comentarios: ningún literal de texto (las tablas van como nombres).
    for f in FUNCIONES:
        cuerpo = _funcion(UP, f).split("$$")[1]
        assert re.findall(r"'((?:[^']|'')*)'", cuerpo) == [], f
        for prohibido in ("origen_modelo", "codigo_legacy", "clase", "ES-CD", "ESP", "ine_"):
            assert prohibido not in cuerpo, (f, prohibido)


def test_la_generica_manda_y_luego_las_tablas_de_clase() -> None:
    for f, generica, tablas in (
        ("resultado_de", "elections.resultado",
         ("elections.resultado_provincia", "elections.resultado_municipio",
          "elections.resultado_mesa")),
        ("participacion_de", "elections.participacion",
         ("elections.censo_participacion", "elections.censo_mesa")),
    ):
        cuerpo = _funcion(UP, f).split("$$")[1]
        # La genérica, primero, con la vuelta y el tier pedidos.
        primera = cuerpo.index("RETURN QUERY")
        assert f"FROM {generica} " in cuerpo[primera: primera + 400]
        assert "vuelta = p_vuelta" in cuerpo[primera: primera + 400]
        # Las tablas de clase, solo en vuelta 1 y tier 1 y sin las de la genérica.
        assert "IF p_vuelta IS DISTINCT FROM 1 OR p_tier IS DISTINCT FROM 1 THEN RETURN;" in cuerpo
        assert cuerpo.count(f"NOT EXISTS (SELECT 1 FROM {generica} g") == 2
        assert cuerpo.count("AND g.vuelta = 1 AND g.tier = 1") == 2
        # Cada territorio, por su uuid (en los dos caminos del reparto).
        for t in TABLAS_DE_CLASE:
            assert cuerpo.count(f"FROM {t} t WHERE t.entity_id = e.entity_id") == 1, (f, t)
            assert cuerpo.count(f"JOIN {t} t ON t.entity_id = x.u") == 1, (f, t)
        for t in tablas:
            assert f"JOIN {t} " in cuerpo, (f, t)
    r = _funcion(UP, "resultado_de").split("$$")[1]
    assert r.count("COALESCE(pa.canonico_id, pa.id)") == 5


def test_el_down_devuelve_la_179_letra_por_letra() -> None:
    assert [" ".join(s.split()[:5]) for s in _sentencias(DOWN)] == [
        "CREATE OR REPLACE FUNCTION elections.resultado_de(p_eleccion",
        "COMMENT ON FUNCTION elections.resultado_de(text, bigint[],",
        "CREATE OR REPLACE FUNCTION elections.participacion_de(p_eleccion",
        "COMMENT ON FUNCTION elections.participacion_de(text, bigint[],",
        "GRANT EXECUTE ON FUNCTION elections.resultado_de(text,",
    ]
    for f in FUNCIONES:
        assert (_funcion(DOWN, f).replace("CREATE OR REPLACE FUNCTION", "CREATE FUNCTION")
                == _funcion(UP179, f, "CREATE FUNCTION")), f
        comentario = re.compile(rf"COMMENT ON FUNCTION elections\.{f}\(.*?;")
        assert comentario.search(_plano(DOWN)).group(0) == comentario.search(_plano(UP179)).group(0)


# ── Con BD: en la transacción del mundo sintético, que se revierte ───────────────────

con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


def _lenguaje(c, f: str) -> str:
    return c.execute("SELECT l.lanname FROM pg_proc p JOIN pg_language l ON l.oid = p.prolang"
                     " WHERE p.oid = %s::regprocedure", (f"elections.{f}{FIRMA}",)).fetchone()[0]


@pytest.fixture
def c182(conn, mundo):  # noqa: F811 (fixtures de test_resultado_por_entidad)
    if _lenguaje(conn, "resultado_de") == "sql":
        conn.execute(UP)
    return conn


def _funcion_bd(c, f: str, e: str, ents: list, *args: int) -> list[tuple]:
    extra = ", %s::int" * len(args)
    return sorted(c.execute(f"SELECT * FROM elections.{f}(%s, %s::bigint[]{extra})",
                            (e, ents, *args)).fetchall(), key=repr)


def _vista(c, f: str, e: str, ents: list, vuelta: int = 1, tier: int = 1) -> list[tuple]:
    vista, columnas = {
        "resultado_de": ("v_resultado_entidad",
                         "entidad_id, candidatura_id, partido_id, votos, escanos"),
        "participacion_de": ("v_participacion_entidad",
                             "entidad_id, censo, votantes, votos_validos, votos_blancos,"
                             " votos_nulos"),
    }[f]
    return sorted(c.execute(
        f"SELECT {columnas} FROM elections.{vista} WHERE eleccion_id = %s"
        " AND entidad_id = ANY (%s::bigint[]) AND vuelta = %s AND tier = %s",
        (e, ents, vuelta, tier)).fetchall(), key=repr)


@con_bd
def test_es_la_182(c182) -> None:
    for f in FUNCIONES:
        assert _lenguaje(c182, f) == "plpgsql"
        assert c182.execute("SELECT proconfig FROM pg_proc WHERE oid = %s::regprocedure",
                            (f"elections.{f}{FIRMA}",)).fetchone()[0] == [
            "plan_cache_mode=force_custom_plan"]


@con_bd
def test_las_mismas_filas_que_las_vistas(c182, mundo) -> None:  # noqa: F811
    ent = mundo["ent"]
    todas = [ent[x] for x in ("Y3", "Y4", "M1", "S1", "ME1", "ME2", "ME0")]
    # Ids que no existen para pasar de 256 (el camino de muchas entidades, tabla a tabla).
    relleno = list(range(-1, -300, -1))
    listas = {
        "todas": todas,
        "mezclada, con repetidas, NULL y una que no existe": [ent["ME1"], ent["Y4"], None,
                                                              ent["M1"], ent["ME1"], -1],
        "muchas": [*relleno, *todas],
        "muchas, solo mesas": [*relleno, ent["ME0"], ent["ME2"]],
        "vacía": [],
        **{f"solo {k}": [v] for k, v in ent.items()},
    }
    vistas = 0
    for f in FUNCIONES:
        for e in (ELEC, ELEC2):
            for vuelta, tier in ((1, 1), (2, 1), (1, 2)):
                for nombre, ents in listas.items():
                    esperado = _vista(c182, f, e, ents, vuelta, tier)
                    vistas += len(esperado)
                    assert _funcion_bd(c182, f, e, ents, vuelta, tier) == esperado, (
                        f, e, vuelta, tier, nombre)
    assert vistas > 0


@con_bd
def test_argumentos_nulos_y_listas_vacias(c182, mundo) -> None:  # noqa: F811
    ent = mundo["ent"]["Y4"]
    for f in FUNCIONES:
        assert _funcion_bd(c182, f, ELEC, [ent]) != []
        for args in ((None, [ent]), (ELEC, None), (ELEC, [])):
            assert c182.execute(f"SELECT count(*) FROM elections.{f}(%s, %s::bigint[])",
                                args).fetchone()[0] == 0, (f, args)
        assert c182.execute(f"SELECT count(*) FROM elections.{f}(%s, %s, NULL, 1)",
                            (ELEC, [ent])).fetchone()[0] == 0


@con_bd
def test_app_web_puede_llamarlas(c182) -> None:
    if not c182.execute("SELECT 1 FROM pg_roles WHERE rolname = 'app_web'").fetchone():
        pytest.skip("sin el rol app_web")
    for f in FUNCIONES:
        assert c182.execute("SELECT has_function_privilege('app_web', %s, 'EXECUTE')",
                            (f"elections.{f}{FIRMA}",)).fetchone()[0]


@con_bd
def test_el_down_vuelve_a_la_179(c182, mundo) -> None:  # noqa: F811
    ent = mundo["ent"]
    todas = [ent[x] for x in ("Y3", "Y4", "M1", "S1", "ME1", "ME2", "ME0")]
    antes = {f: _funcion_bd(c182, f, ELEC, todas) for f in FUNCIONES}
    c182.execute(DOWN)
    for f in FUNCIONES:
        assert _lenguaje(c182, f) == "sql"
        assert _funcion_bd(c182, f, ELEC, todas) == antes[f]
    plan = "\n".join(r[0] for r in c182.execute(
        "EXPLAIN SELECT * FROM elections.resultado_de(%s, %s)", (ELEC, [ent["S1"]])).fetchall())
    assert "Function Scan" not in plan
