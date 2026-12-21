"""Migración 180 (fase 5, I3): las medidas electorales en el catálogo de indicadores.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations` y
reconstruyen el catálogo con el lector del test de la fase 1 (`test_catalogo_agregacion.py`).

* las diez medidas con `dominio = 'electoral'`, su regla, su peso, su magnitud y sus ejes;
* los cinco ejes con `dominio`, `partido` y `candidatura` abiertos, y los valores de vuelta y tier;
* `sincronizar_catalogo` sin literales de jurisdicción, con triggers por sentencia en
  `jurisdiccion` y `regla_reparto`;
* los locks de una vez, con NOWAIT y reintentos; el down solo borra lo que la 180 creó.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. En el CI corren en el job `bd-desde-cero`,
sobre la BD que acaba de levantar `db/bootstrap.sh --ci` (si está por debajo de la 180, la aplican
dentro de su transacción). Siembran jurisdicciones sintéticas en una transacción que se revierte:
el catálogo creado, el eje abierto, el voto limitado (no agregable al insertar una regla de
reparto, y fuera al cambiarla), la idempotencia y el down. Úsalas con una BD desechable (se saltan
con más de 100.000 observaciones):

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_medidas_electorales_catalogo.py
"""

from __future__ import annotations

import os
import re
import uuid

import pytest
from test_catalogo_agregacion import Catalogo, _db, _migraciones, _version, reconstruir

DOMINIO = "electoral"
#: codigo → (agregacion, peso, magnitud, unidad, ejes)
MEDIDAS = {
    "votos": ("suma", None, "extensiva", "votos",
              ("jurisdiccion", "vuelta", "tier", "partido", "candidatura")),
    "escanos": ("suma", None, "extensiva", "escaños",
                ("jurisdiccion", "vuelta", "tier", "partido", "candidatura")),
    "escanos_en_juego": ("suma", None, "extensiva", "escaños", ("jurisdiccion", "vuelta", "tier")),
    "censo_electoral": ("suma", None, "extensiva", "electores", ("jurisdiccion", "vuelta", "tier")),
    "votantes": ("suma", None, "extensiva", "votantes", ("jurisdiccion", "vuelta", "tier")),
    "votos_validos": ("suma", None, "extensiva", "votos", ("jurisdiccion", "vuelta", "tier")),
    "votos_blancos": ("suma", None, "extensiva", "votos", ("jurisdiccion", "vuelta", "tier")),
    "votos_nulos": ("suma", None, "extensiva", "votos", ("jurisdiccion", "vuelta", "tier")),
    "participacion": ("media_ponderada", "censo_electoral", "intensiva", "% del censo",
                      ("jurisdiccion", "vuelta", "tier")),
    "pct_votos": ("media_ponderada", "votos_validos", "intensiva", "% de los votos válidos",
                  ("jurisdiccion", "vuelta", "tier", "partido", "candidatura")),
}
EJES = {"jurisdiccion": False, "vuelta": False, "tier": False, "partido": True, "candidatura": True}


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list((_db() / "migrations").glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", sql)).strip()


UP = _migracion("180", "up")
DOWN = _migracion("180", "down")


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def catalogo() -> Catalogo:
    db = _db()
    return reconstruir(db / "baseline/semillas.sql", _version(db), _migraciones(db))


def test_las_medidas_con_su_regla_su_peso_y_su_magnitud(catalogo: Catalogo) -> None:
    for codigo, (agregacion, peso, magnitud, _, _) in MEDIDAS.items():
        f = catalogo.indicadores[codigo]
        assert (f["agregacion"], f["peso_indicador"], f["magnitud"]) == (agregacion, peso, magnitud)
        if peso is not None:
            # El peso, de la misma elección: los ejes que fijan la elección se heredan.
            assert f["peso_hereda"] == ("jurisdiccion", "vuelta", "tier"), codigo
            assert catalogo.indicadores[peso]["agregacion"] == "suma"
    assert set(EJES) <= set(catalogo.dimensiones)
    for eje, valores in (("vuelta", {"1", "2"}), ("tier", {"1", "2"})):
        assert {v for (d, v) in catalogo.valores if d == eje} == valores


def test_el_alta_lleva_dominio_unidad_y_ejes() -> None:
    plano = _plano(UP)
    alta = plano[plano.index("INSERT INTO indicadores.indicador"):]
    alta = alta[: alta.index("ON CONFLICT DO NOTHING")]
    assert ("magnitud, agregacion, peso_indicador, peso_dimensiones, peso_hereda, ejes, "
            "dominio") in alta
    for codigo, (agregacion, _, magnitud, unidad, ejes) in MEDIDAS.items():
        tupla = re.search(rf"\('{codigo}', '[^']+', '{re.escape(unidad)}', .*?'{DOMINIO}'\)", alta)
        assert tupla, codigo
        assert f"'{magnitud}', '{agregacion}'" in tupla.group(0), codigo
        assert "'{" + ",".join(ejes) + "}', '" + DOMINIO + "'" in tupla.group(0), codigo
    ejes = plano[plano.index("INSERT INTO indicadores.dimension "):]
    ejes = ejes[: ejes.index("ON CONFLICT DO NOTHING")]
    for eje, abierta in EJES.items():
        m = re.search(rf"\('{eje}', .*?, \d+, (true|false), '{DOMINIO}'\)", ejes)
        assert m and m.group(1) == str(abierta).lower(), eje


def test_columnas_nuevas_y_validar_expresion_con_ejes_abiertos() -> None:
    plano = _plano(UP)
    assert ("ALTER TABLE indicadores.indicador ADD COLUMN dominio text, "
            "ADD COLUMN ejes text[]") in plano
    assert ("ALTER TABLE indicadores.dimension ADD COLUMN dominio text, "
            "ADD COLUMN abierta boolean NOT NULL DEFAULT false") in plano
    fn = plano[plano.index("CREATE OR REPLACE FUNCTION indicadores.validar_expresion"):]
    assert "d.clave = k AND d.abierta" in fn[: fn.index("$fn$;")]


def test_la_sincronizacion_sin_literales_de_jurisdiccion_y_con_triggers_por_sentencia() -> None:
    plano = _plano(UP)
    fn = plano[plano.index("CREATE FUNCTION elections.sincronizar_catalogo()"):]
    fn = fn[: fn.index("$fn$;")]
    ids = re.findall(r"'([A-Z]{2}-[A-Z]{2})'", fn)
    assert not ids, f"literales de jurisdicción en sincronizar_catalogo: {ids}"
    assert "c_metodo constant text := 'voto_limitado'" in fn
    assert "c_medidas constant text[] := ARRAY['votos', 'pct_votos']" in fn
    for tabla in ("jurisdiccion", "regla_reparto"):
        assert re.search(rf"AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON elections\.{tabla} "
                         r"FOR EACH STATEMENT EXECUTE FUNCTION "
                         r"elections\.trg_sincronizar_catalogo\(\)",
                         plano), tabla
    # La migración la llama al final (catálogo al día en cuanto sube).
    assert plano.rstrip().endswith("SELECT * FROM elections.sincronizar_catalogo();")


def test_los_locks_de_una_vez_sin_hacer_cola() -> None:
    for sql in (UP, DOWN):
        plano = _plano(sql)
        bloque = plano[: plano.index("END $$;")]
        assert ("LOCK TABLE indicadores.indicador, indicadores.dimension IN ACCESS EXCLUSIVE MODE "
                "NOWAIT") in bloque
        assert ("LOCK TABLE elections.jurisdiccion, elections.regla_reparto IN SHARE ROW EXCLUSIVE "
                "MODE NOWAIT") in bloque
        assert "EXCEPTION WHEN lock_not_available" in bloque
        # Antes del primer ALTER, CREATE o DELETE.
        primero = min(plano.index(x) for x in ("ALTER TABLE", "DROP ", "CREATE ") if x in plano)
        assert plano.index("END $$;") < primero


def test_el_down_solo_borra_lo_que_la_180_creo() -> None:
    plano = _plano(DOWN)
    borrado = plano[plano.index("DELETE FROM indicadores.indicador"):
                    plano.index("DELETE FROM indicadores.dimension")]
    codigos = set(re.findall(r"'(\w+)'", borrado))
    assert codigos == set(MEDIDAS)
    claves = re.search(r"DELETE FROM indicadores\.dimension WHERE clave IN \(([^)]*)\)", plano)
    assert claves and set(re.findall(r"'(\w+)'", claves.group(1))) == set(EJES)
    for x in ("DROP COLUMN abierta", "DROP COLUMN dominio", "DROP COLUMN ejes",
              "DROP FUNCTION elections.sincronizar_catalogo()",
              "DROP TRIGGER trg_jurisdiccion_catalogo", "DROP TRIGGER trg_regla_reparto_catalogo"):
        assert x in plano, x
    # validar_expresion vuelve a la de la 161 (sin ejes abiertos).
    fn = plano[plano.index("CREATE OR REPLACE FUNCTION indicadores.validar_expresion"):]
    assert "abierta" not in fn[: fn.index("$fn$;")]
    assert "TRUNCATE" not in plano and "DELETE FROM elections" not in plano


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")
#: Mismo umbral que la 176-178: con más observaciones es una BD de verdad (PC o VPS) y estas
#: pruebas aplican la 180 o su down en su transacción (ACCESS EXCLUSIVE sobre indicador).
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


def _tiene_180(conn) -> bool:
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_attribute"
        " WHERE attrelid = 'indicadores.indicador'::regclass"
        " AND attname = 'dominio' AND NOT attisdropped)").fetchone()[0]


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            if _es_bd_con_datos(c):
                pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): estas "
                            "pruebas aplican la 180 o su down en su transacción; solo en una BD "
                            "desechable")
            if not _tiene_180(c):
                c.execute(UP)
            yield c
        finally:
            c.rollback()


def _jurisdiccion(c, jid: str, metodo: str | None, desde: str = "1977-06-15") -> None:
    ent = str(uuid.uuid4())
    c.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    eid = c.execute("INSERT INTO geo.entidad (entity_id, tipo, nombre, clase) VALUES"
                    " (%s, 'territorio', %s, 'pais') RETURNING id",
                    (ent, f"País {jid}")).fetchone()[0]
    c.execute("INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema, nombre_camara)"
              " VALUES (%s, %s, 'senado', 'voto_limitado', %s)", (jid, eid, f"Cámara {jid}"))
    if metodo is not None:
        _regla(c, jid, metodo, desde)


def _regla(c, jid: str, metodo: str, desde: str) -> None:
    c.execute("INSERT INTO elections.regla_reparto (jurisdiccion_id, vigente_desde, metodo,"
              " magnitud_origen) VALUES (%s, %s, %s, 'fija')", (jid, desde, metodo))


def _no_agregables(c, jid: str) -> list[tuple[str, str]]:
    return c.execute(
        "SELECT indicador, agregacion FROM indicadores.regla_agregacion_expresion"
        " WHERE cuando = jsonb_build_object('jurisdiccion', %s::text) ORDER BY indicador",
        (jid,)).fetchall()


def _sinc(c) -> tuple[int, ...]:
    return c.execute("SELECT * FROM elections.sincronizar_catalogo()").fetchone()


@con_bd
def test_el_catalogo_electoral(conn) -> None:
    filas = conn.execute(
        "SELECT codigo, agregacion, peso_indicador, magnitud, unidad_defecto, ejes"
        " FROM indicadores.indicador WHERE dominio = %s ORDER BY codigo", (DOMINIO,)).fetchall()
    assert {f[0]: (f[1], f[2], f[3], f[4], tuple(f[5])) for f in filas} == MEDIDAS
    ejes = dict(conn.execute("SELECT clave, abierta FROM indicadores.dimension WHERE dominio = %s",
                             (DOMINIO,)).fetchall())
    assert ejes == EJES
    # Los del núcleo, sin dominio ni ejes propios.
    assert conn.execute("SELECT count(*) FROM indicadores.indicador WHERE dominio IS NULL"
                        " AND ejes IS NOT NULL").fetchone()[0] == 0
    # Los valores del eje jurisdiccion son las jurisdicciones.
    assert conn.execute(
        "SELECT count(*) FROM elections.jurisdiccion j FULL JOIN (SELECT valor FROM"
        " indicadores.dimension_valor WHERE dimension = 'jurisdiccion') v ON v.valor = j.id"
        " WHERE j.id IS NULL OR v.valor IS NULL").fetchone()[0] == 0


@con_bd
def test_un_eje_abierto_admite_cualquier_valor_y_los_cerrados_no(conn) -> None:
    import psycopg

    conn.execute("SELECT indicadores.validar_expresion('{\"partido\": \"999999\", \"candidatura\":"
                 " \"cualquiera\", \"vuelta\": \"2\"}', 'prueba')")
    for malo in ('{"vuelta": "3"}', '{"tier": "x"}', '{"normalizacion": "inventada"}',
                 '{"eje_inventado": "1"}'):
        with pytest.raises(psycopg.errors.RaiseException,
                                                match="dimension desconocida"), conn.transaction():
            conn.execute("SELECT indicadores.validar_expresion(%s::jsonb, 'prueba')", (malo,))
    # Por el camino de verdad: una regla por expresión con un partido.
    conn.execute("INSERT INTO indicadores.regla_agregacion_expresion (indicador, cuando, orden,"
                 " agregacion) VALUES ('votos', '{\"partido\": \"424242\"}', 900, 'no_agregable')")


@con_bd
def test_los_ejes_de_una_medida_se_validan(conn) -> None:
    import psycopg

    for ejes, mensaje in (("{jurisdiccion,inventado}", "eje desconocido"),
                          ("{jurisdiccion,jurisdiccion}", "ejes repetidos"),
                          ("{partido}", "peso_hereda")):
        with pytest.raises(psycopg.errors.RaiseException, match=mensaje), conn.transaction():
            conn.execute("UPDATE indicadores.indicador SET ejes = %s::text[]"
                         " WHERE codigo = 'participacion'", (ejes,))


@con_bd
def test_voto_limitado_hace_los_votos_no_agregables(conn) -> None:
    c = conn
    _jurisdiccion(c, "YY-VL", "voto_limitado")
    _jurisdiccion(c, "YY-PR", "dhondt")
    # El trigger por sentencia ya ha sincronizado: votos y pct_votos, no escanos.
    assert _no_agregables(c, "YY-VL") == [("pct_votos", "no_agregable"), ("votos", "no_agregable")]
    assert _no_agregables(c, "YY-PR") == []
    assert c.execute("SELECT nombre FROM indicadores.dimension_valor WHERE dimension ="
                     " 'jurisdiccion' AND valor = 'YY-VL'").fetchone() == ("Cámara YY-VL",)
    # Las reglas son válidas para el catálogo: mandan sobre la del indicador en esa jurisdicción.
    assert c.execute("SELECT count(*) FROM indicadores.regla_agregacion_expresion"
                     " WHERE indicador = 'escanos'").fetchone()[0] == 0
    # La regla vigente es la más reciente: si cambia a D'Hondt, las reglas se van ...
    _regla(c, "YY-VL", "dhondt", "2030-01-01")
    assert _no_agregables(c, "YY-VL") == []
    # ... y si la otra pasa a voto limitado, llegan.
    c.execute("UPDATE elections.regla_reparto SET metodo = 'voto_limitado'"
              " WHERE jurisdiccion_id = 'YY-PR'")
    assert [i for i, _ in _no_agregables(c, "YY-PR")] == ["pct_votos", "votos"]
    # Fuera la jurisdicción (y en cascada su regla): fuera su valor y sus reglas.
    c.execute("DELETE FROM elections.jurisdiccion WHERE id = 'YY-PR'")
    assert _no_agregables(c, "YY-PR") == []
    assert c.execute("SELECT count(*) FROM indicadores.dimension_valor WHERE dimension ="
                     " 'jurisdiccion' AND valor = 'YY-PR'").fetchone()[0] == 0


@con_bd
def test_la_sincronizacion_es_idempotente_y_arregla_lo_tocado_a_mano(conn) -> None:
    c = conn
    _sinc(c)
    assert _sinc(c) == (0, 0, 0, 0, 0, 0)
    _jurisdiccion(c, "YY-VL", "voto_limitado")
    assert _sinc(c) == (0, 0, 0, 0, 0, 0)
    # Una regla tocada a mano vuelve a no agregable; una borrada vuelve; un nombre cambiado, igual.
    c.execute("UPDATE indicadores.regla_agregacion_expresion SET agregacion = 'suma'"
              " WHERE indicador = 'votos' AND cuando = '{\"jurisdiccion\": \"YY-VL\"}'")
    c.execute("DELETE FROM indicadores.regla_agregacion_expresion"
              " WHERE indicador = 'pct_votos' AND cuando = '{\"jurisdiccion\": \"YY-VL\"}'")
    c.execute("UPDATE indicadores.dimension_valor SET nombre = 'otro'"
              " WHERE dimension = 'jurisdiccion' AND valor = 'YY-VL'")
    assert _sinc(c) == (0, 1, 0, 1, 1, 0)
    assert _no_agregables(c, "YY-VL") == [("pct_votos", "no_agregable"), ("votos", "no_agregable")]
    assert _sinc(c) == (0, 0, 0, 0, 0, 0)
    # Una regla con más ejes no es de la sincronización: no la toca.
    c.execute("INSERT INTO indicadores.regla_agregacion_expresion (indicador, cuando, orden,"
              " agregacion) VALUES ('votos', '{\"jurisdiccion\": \"YY-VL\", \"vuelta\": \"2\"}',"
              " 901, 'no_agregable')")
    c.execute("DELETE FROM elections.jurisdiccion WHERE id = 'YY-VL'")
    assert c.execute("SELECT count(*) FROM indicadores.regla_agregacion_expresion"
                     " WHERE cuando ->> 'jurisdiccion' = 'YY-VL'").fetchone()[0] == 1


@con_bd
def test_el_down_quita_lo_suyo_y_deja_lo_demas(conn) -> None:
    import psycopg

    c = conn
    # Las del dominio electoral se van; las de otros dominios (gobierno, 188) se quedan.
    antes = c.execute("SELECT count(*) FROM indicadores.indicador"
                      " WHERE dominio IS DISTINCT FROM 'electoral'").fetchone()[0]
    ejes_antes = c.execute("SELECT count(*) FROM indicadores.dimension WHERE dominio IS NULL"
                           ).fetchone()[0]
    c.execute(DOWN)
    assert c.execute("SELECT count(*) FROM indicadores.indicador").fetchone()[0] == antes
    assert c.execute("SELECT count(*) FROM indicadores.dimension").fetchone()[0] == ejes_antes
    assert not _tiene_180(c)
    sinc = c.execute("SELECT to_regprocedure('elections.sincronizar_catalogo()')").fetchone()
    assert sinc == (None,)
    desconocida = pytest.raises(psycopg.errors.RaiseException, match="dimension desconocida")
    with desconocida, c.transaction():
        c.execute("SELECT indicadores.validar_expresion('{\"partido\": \"1\"}', 'prueba')")
    # Y vuelve a subir limpia.
    c.execute(UP)
    assert _tiene_180(c)

