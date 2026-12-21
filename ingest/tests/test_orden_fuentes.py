"""Migración 175 (fase 4, I1): orden de fuentes en la BD y preferencia por ámbito.

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations` y
el CSV de niveles.

* `preferencia_dato.ambito_entidad_id` con FK a `geo.entidad` e índice parcial; la PK no cambia;
* `orden_fuentes` es SQL `STABLE` con cuerpo de texto (sin `BEGIN ATOMIC`: no ata
  `catalogo_cobertura` en pg_depend, la 177 la renombra), lee el catálogo y no `observacion`, y
  `app_web` la ejecuta;
* los niveles M49 `region` y `subregion` (esquema `un_m49`), por detrás de `mundo` (80), y el
  CSV de niveles les da su nivel del dato;
* el down se para si hay preferencias con ámbito y quita la columna al final.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. En el CI corren en el job `bd-desde-cero`,
sobre la BD que acaba de levantar `db/bootstrap.sh --ci` (paso «pruebas con BD de la 175»):

* las de la función siembran indicador, datasets, ediciones, series, observaciones (con
  `session_replication_role = replica`) y preferencias, refrescan `catalogo_cobertura` y se
  revierten al final; si la BD no está en la 175 la aplican dentro de la transacción. Úsalas con
  una BD desechable (baseline + migraciones), nunca con la que sirve a la web (se saltan con más
  de 100.000 observaciones);
* la de paridad (`scripts/orden_fuentes_paridad.py`) solo lee: compara la función con el orden
  de la app de hoy en todo `catalogo_cobertura`. No aplica nada: sin la 175, se salta. Vale
  contra la BD del PC una vez aplicada.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_orden_fuentes.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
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


UP = _migracion("175", "up")
DOWN = _migracion("175", "down")
FIRMA = "indicadores.orden_fuentes(text, text, jsonb, bigint[])"
FUNCION = "CREATE OR REPLACE FUNCTION indicadores.orden_fuentes("


def _funcion() -> str:
    [f] = [s for s in _sentencias(UP) if s.startswith(FUNCION)]
    return f


# ── Guardas estáticas ─────────────────────────────────────────────────────────────────


def test_la_preferencia_gana_un_ambito_con_fk_e_indice_parcial() -> None:
    s = _sentencias(UP)
    assert ("ALTER TABLE indicadores.preferencia_dato ADD COLUMN ambito_entidad_id bigint "
            "REFERENCES geo.entidad (id);") in s
    assert ("CREATE INDEX preferencia_dato_ambito ON indicadores.preferencia_dato "
            "(ambito_entidad_id) WHERE ambito_entidad_id IS NOT NULL;") in s
    # La PK (y con ella el ON CONFLICT de la 090) no se toca.
    assert "preferencia_dato_pkey" not in _plano(UP)


def test_la_funcion_es_sql_estable_de_texto_y_lee_el_catalogo() -> None:
    f = _funcion()
    assert f.startswith(
        FUNCION + " p_indicador text, p_nivel text, p_dimensiones jsonb DEFAULT '{}'::jsonb, "
        "p_camino bigint[] DEFAULT '{}'::bigint[]) RETURNS TABLE (source_id text, dataset text, "
        "orden integer) LANGUAGE sql STABLE AS $$")
    # Cuerpo de texto: sin BEGIN ATOMIC no hay pg_depend con catalogo_cobertura (177, E.1).
    assert "BEGIN ATOMIC" not in f.upper()
    assert "FROM indicadores.catalogo_cobertura c" in f
    assert "observacion" not in f
    # El orden de ORDEN_FUENTE con el nivel antes que sus alias en medio.
    orden = re.search(r"row_number\(\) OVER \( ORDER BY (.*?)\) - 1\)", f).group(1)
    # Titular y edición fijada solo suben una edición de un alias con preferencia con ámbito.
    assert [c.strip() for c in orden.split(", ")] == [
        "(pref.dataset IS NOT NULL AND dv.dataset = pref.dataset AND f.sube) DESC",
        "(pref.fijar_version IS NOT NULL AND dv.id = pref.fijar_version AND f.sube) DESC",
        "f.propio DESC", "d.prioridad ASC", "(dv.estado = 'vigente') DESC",
        "dv.vigente_desde DESC NULLS LAST", "dv.source_id ASC"]
    assert "(f.propio OR coalesce(pref.con_ambito, false)) AS sube" in f
    # Las retiradas fuera antes de decidir si hay propias: una propia retirada no abre el alias.
    assert "AND v.estado <> 'retirado' GROUP BY c.source_id, v.dataset" in f
    # Las de un alias: solo con alguna propia o con una preferencia con ámbito que las nombre.
    assert ("WHERE f.propio OR EXISTS (SELECT 1 FROM fuente g WHERE g.propio) OR "
            "(coalesce(pref.con_ambito, false) AND f.dataset = pref.dataset)") in f
    # Los alias del nivel pedido (172) y la preferencia con ámbito solo dentro del camino.
    assert "WHERE ne.alias_de = p_nivel" in f
    assert "AND (p.ambito_entidad_id IS NULL OR c.id IS NOT NULL)" in f
    assert "ORDER BY (p.ambito_entidad_id IS NOT NULL) DESC, c.hondura DESC NULLS LAST, " \
           "(p.nivel <> '*') DESC," in f
    assert (f"GRANT EXECUTE ON FUNCTION {FIRMA} TO app_web;") in _sentencias(UP)


def test_los_niveles_m49_van_detras_de_mundo() -> None:
    plano = _plano(UP)
    for nivel, prioridad in (("region", 85), ("subregion", 86)):
        assert f"('{nivel}', 'un_m49', {prioridad}," in plano
    assert "ON CONFLICT (nivel) DO NOTHING;" in plano
    # El mundo lleva también el M49 001: su código de nivel tiene que seguir siendo WLD.
    assert "VALUES ('mundo', 'agregado_bm', 80," in _plano(_migracion("141", "up"))


def test_el_csv_da_nivel_del_dato_a_regiones_y_subregiones() -> None:
    cat = {(f.ambito, f.cartografia, f.profundidad): f for f in niveles.load_niveles()}
    assert cat[("un_m49:001", "un_m49", -2)].nivel_dato == "region"
    assert cat[("un_m49:001", "un_m49", -1)].nivel_dato == "subregion"


def test_nada_pesado_ni_destructivo_en_el_up() -> None:
    for s in _sentencias(UP):
        assert not re.match(r"(BEGIN|COMMIT|ROLLBACK|LOCK|DROP|DELETE|TRUNCATE|VACUUM|UPDATE)\b",
                            s), s
        assert not re.match(r"INSERT INTO indicadores\.(observacion|preferencia_dato)\b", s), s


def test_el_down_no_borra_preferencias_y_quita_la_columna_al_final() -> None:
    s = _sentencias(DOWN)
    assert s[0].startswith("DO $$ BEGIN IF EXISTS (SELECT 1 FROM indicadores.preferencia_dato "
                           "WHERE ambito_entidad_id IS NOT NULL) THEN RAISE EXCEPTION")
    assert f"DROP FUNCTION IF EXISTS {FIRMA};" in s
    assert "DELETE FROM indicadores.nivel_esquema WHERE nivel IN ('region', 'subregion');" in s
    assert s[-1] == ("ALTER TABLE indicadores.preferencia_dato DROP COLUMN IF EXISTS "
                     "ambito_entidad_id;")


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


def _tiene_175(conn) -> bool:
    return conn.execute(f"SELECT to_regprocedure('{FIRMA}') IS NOT NULL").fetchone()[0]


@pytest.fixture
def en_175(conn):
    """Una BD pequeña con la 175 (la aplica dentro de la transacción si hace falta)."""
    if conn.execute("SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT 100001) x"
                    ).fetchone()[0] > 100000:
        pytest.skip("BD grande: estas pruebas refrescan catalogo_cobertura entera")
    if not _tiene_175(conn):
        conn.execute(UP)
    return conn


def _forma(conn) -> dict[str, object]:
    return {
        "funcion": conn.execute(f"SELECT to_regprocedure('{FIRMA}')::text").fetchone()[0],
        "columna": conn.execute(
            "SELECT count(*) FROM pg_attribute WHERE attrelid = "
            "'indicadores.preferencia_dato'::regclass AND attname = 'ambito_entidad_id' "
            "AND NOT attisdropped").fetchone()[0],
        "indice": conn.execute(
            "SELECT to_regclass('indicadores.preferencia_dato_ambito')::text").fetchone()[0],
        "m49": conn.execute(
            "SELECT array_agg(nivel || ':' || esquema ORDER BY nivel)"
            "  FROM indicadores.nivel_esquema WHERE nivel IN ('region', 'subregion')"
            ).fetchone()[0],
    }


@con_bd
def test_bd_up_y_down(en_175) -> None:
    conn = en_175
    con = _forma(conn)
    assert con == {"funcion": FIRMA.replace(", ", ","), "columna": 1,
                   "indice": "indicadores.preferencia_dato_ambito",
                   "m49": ["region:un_m49", "subregion:un_m49"]}
    assert conn.execute(f"SELECT has_function_privilege('app_web', '{FIRMA}', 'EXECUTE')"
                        ).fetchone()[0]
    conn.execute(DOWN)
    assert _forma(conn) == {"funcion": None, "columna": 0, "indice": None, "m49": None}
    conn.execute(UP)
    assert _forma(conn) == con


PREFIJO = "prueba_175"
IND = "prueba_175"
DIMS = {"normalizacion": "total"}


def _entidad(conn, nombre: str) -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    return conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, 'world.country', %s) RETURNING id",
        (ent, f"{PREFIJO} · {nombre}", str(ent))).fetchone()[0]


# Una celda que solo publica el alias (como deuda_pde o el ipc del INE en 'nacional').
SOLO_ALIAS = {"normalizacion": "solo_alias"}
# Una celda con dos ediciones del mismo dataset que solo se distinguen por vigente_desde (una
# nula), y otra con una edición que publica a la vez en el nivel y en su alias.
NULO = {"normalizacion": "vigente_desde_nulo"}
AMBOS = {"normalizacion": "nivel_y_alias"}
# Ediciones: (source_id, dataset, estado, vigente_desde, nivel, dimensiones)
EDICIONES = [
    ("prueba_175_a1", "prueba_175_a", "vigente", "2026-10-01", "pais", DIMS),
    ("prueba_175_a0", "prueba_175_a", "historico", "2026-04-01", "pais", DIMS),
    ("prueba_175_b1", "prueba_175_b", "vigente", "2026-07-01", "pais", DIMS),
    ("prueba_175_c1", "prueba_175_c", "vigente", None, "nacional", DIMS),  # el «INE»
    ("prueba_175_d1", "prueba_175_d", "retirado", "2026-01-01", "pais", DIMS),
    ("prueba_175_e1", "prueba_175_e", "vigente", "2026-01-01", "pais", {"normalizacion": "otra"}),
    # La celda de solo alias: dos ediciones del alias y una propia, pero retirada.
    ("prueba_175_f1", "prueba_175_f", "vigente", None, "nacional", SOLO_ALIAS),
    ("prueba_175_g1", "prueba_175_g", "vigente", None, "nacional", SOLO_ALIAS),
    ("prueba_175_h1", "prueba_175_h", "retirado", "2026-01-01", "pais", SOLO_ALIAS),
    # vigente_desde nula detrás; el source_id solo no las ordenaría así («i0» < «i1»).
    ("prueba_175_i1", "prueba_175_i", "historico", "2026-01-01", "pais", NULO),
    ("prueba_175_i0", "prueba_175_i", "historico", None, "pais", NULO),
    # «j1» publica en 'pais' y en 'nacional' (otra serie abajo, SERIES_EXTRA); «k1», solo en el
    # alias, y «l1», solo en 'pais', los dos con un dataset más prioritario que el de «j1».
    ("prueba_175_j1", "prueba_175_j", "vigente", None, "pais", AMBOS),
    ("prueba_175_k1", "prueba_175_k", "vigente", None, "nacional", AMBOS),
    ("prueba_175_l1", "prueba_175_l", "vigente", None, "pais", AMBOS),
]
# Series de más de una edición ya listada: (source_id, nivel, dimensiones).
SERIES_EXTRA = [("prueba_175_j1", "nacional", AMBOS)]
# Prioridad de cada dataset: el de 'nacional' es el más prioritario (como el INE).
PRIORIDAD = {"prueba_175_a": 2, "prueba_175_b": 2, "prueba_175_c": 1, "prueba_175_d": 1,
             "prueba_175_e": 1, "prueba_175_f": 1, "prueba_175_g": 2, "prueba_175_h": 1,
             "prueba_175_i": 1, "prueba_175_j": 2, "prueba_175_k": 1, "prueba_175_l": 1}


def _siembra(conn) -> dict[str, int]:
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    base_fuente = conn.execute("SELECT source_id FROM raw.raw_sources ORDER BY 1 LIMIT 1"
                               ).fetchone()[0]
    for sid, *_ in EDICIONES:
        conn.execute(
            "INSERT INTO raw.raw_sources SELECT (jsonb_populate_record(r, jsonb_build_object("
            "'source_id', %s::text, 'name', %s::text))).* FROM raw.raw_sources r"
            " WHERE r.source_id = %s", (sid, f"{PREFIJO} {sid}", base_fuente))
    base_ind = conn.execute("SELECT codigo FROM indicadores.indicador ORDER BY 1 LIMIT 1"
                            ).fetchone()[0]
    conn.execute(
        "INSERT INTO indicadores.indicador SELECT (jsonb_populate_record(i, jsonb_build_object("
        "'codigo', %s::text, 'nombre', %s::text, 'expresion_defecto', '{}'::jsonb))).*"
        "  FROM indicadores.indicador i WHERE i.codigo = %s", (IND, PREFIJO, base_ind))
    for ds, prio in PRIORIDAD.items():
        conn.execute("INSERT INTO indicadores.dataset (codigo, nombre, proveedor, prioridad)"
                     " VALUES (%s, %s, 'prueba', %s)", (ds, ds, prio))
    ids = {}
    for sid, ds, estado, desde, _nivel, _dims in EDICIONES:
        ids[sid] = conn.execute(
            "INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde,"
            " estado) VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (ds, sid, sid, desde, estado)).fetchone()[0]
    ent = _entidad(conn, "país")
    # Con la 176, la serie lleva frecuencia (NOT NULL) y la observación fecha (CHECK): con los
    # triggers apagados nadie las pone, así que van escritas (sin la 176, solo periodicidad).
    frecuencia = conn.execute(
        "SELECT count(*) FROM pg_attribute WHERE attrelid = 'indicadores.fuente_serie'::regclass"
        " AND attname = 'frecuencia' AND NOT attisdropped").fetchone()[0] == 1
    conn.execute("SET LOCAL session_replication_role = replica")
    series = [(sid, nivel, dims) for sid, _ds, _e, _d, nivel, dims in EDICIONES]
    for sid, nivel, dims in series + SERIES_EXTRA:
        serie = conn.execute(
            "INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
            " licencia, nivel, dimensiones, periodicidad"
            + (", frecuencia" if frecuencia else "") + ") VALUES (%s, %s, %s, 'prueba 175',"
            " 'CC BY 4.0', %s, %s::jsonb, 'anual'" + (", 'anual'" if frecuencia else "")
            + ") RETURNING id",
            (sid, f"{PREFIJO}.{uuid.uuid4()}", IND, nivel, json.dumps(dims))).fetchone()[0]
        conn.execute(
            "INSERT INTO indicadores.observacion (serie_id, nivel, codigo_ine, periodo, anyo,"
            " fecha, snapshot_id, entidad_id, valor) VALUES (%s, %s, 'QZ', '2020', 2020,"
            " '2020-01-01', gen_random_uuid(), %s, 1.0)", (serie, nivel, ent))
    conn.execute("SET LOCAL session_replication_role = origin")
    conn.execute("REFRESH MATERIALIZED VIEW indicadores.catalogo_cobertura")
    return ids


def _orden(conn, nivel: str = "pais", dims: dict | None = None,
           camino: list[int] | None = None) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT source_id FROM indicadores.orden_fuentes(%s, %s, %s::jsonb, %s::bigint[])"
        " ORDER BY orden", (IND, nivel, json.dumps(DIMS if dims is None else dims),
                            camino or [])).fetchall()]


def _pref(conn, nivel: str, dataset: str, prioridad: int = 1, dims: dict | None = None,
          ambito: int | None = None, fijar: int | None = None) -> None:
    conn.execute(
        "INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset,"
        " dimensiones, ambito_entidad_id, fijar_version) VALUES (%s, %s, %s, %s, %s::jsonb, %s,"
        " %s)", (IND, nivel, prioridad, dataset, json.dumps(dims or {}), ambito, fijar))


A1, A0, B1, C1, D1, E1, F1, G1, H1, I1, I0, J1, K1, L1 = (e[0] for e in EDICIONES)


@con_bd
def test_bd_orden_sin_preferencias(en_175) -> None:
    conn = en_175
    _siembra(conn)
    # Prioridad del dataset, la vigente antes que la histórica, la más reciente; la retirada
    # fuera; la de otra expresión fuera; el alias (nacional) detrás aunque su dataset sea el más
    # prioritario.
    assert _orden(conn) == [A1, B1, A0, C1]
    filas = conn.execute(
        "SELECT source_id, dataset, orden FROM indicadores.orden_fuentes(%s, 'pais', %s::jsonb)",
        (IND, json.dumps(DIMS))).fetchall()
    assert filas == [(A1, "prueba_175_a", 0), (B1, "prueba_175_b", 1), (A0, "prueba_175_a", 2),
                     (C1, "prueba_175_c", 3)]
    # El alias es de un solo sentido: nacional no mira pais.
    assert _orden(conn, "nacional") == [C1]
    # Sin series al nivel, o con otra expresión, nada.
    assert _orden(conn, "municipio") == []
    assert _orden(conn, dims={"normalizacion": "otra"}) == [E1]
    assert _orden(conn, dims={}) == []
    # Regla 1: un alias no da ediciones a un nivel que no tiene ninguna propia en la celda (la
    # propia retirada no cuenta); al alias mismo, sí.
    assert _orden(conn, dims=SOLO_ALIAS) == []
    assert _orden(conn, "nacional", dims=SOLO_ALIAS) == [F1, G1]


@con_bd
def test_bd_la_preferencia_mas_especifica(en_175) -> None:
    conn = en_175
    ids = _siembra(conn)
    _pref(conn, "*", "prueba_175_a")
    assert _orden(conn) == [A1, A0, B1, C1]
    # La del nivel gana a la comodín.
    _pref(conn, "pais", "prueba_175_b", prioridad=5)
    assert _orden(conn) == [B1, A1, A0, C1]
    # La que coincide en más ejes gana a la del nivel con menos.
    _pref(conn, "pais", "prueba_175_a", prioridad=9, dims=DIMS)
    assert _orden(conn) == [A1, A0, B1, C1]
    # Una incompatible (otro valor en un eje pedido) no aplica.
    _pref(conn, "pais", "prueba_175_b", prioridad=1, dims={"normalizacion": "otra"})
    assert _orden(conn) == [A1, A0, B1, C1]
    # A igualdad de ejes, la de menor prioridad.
    _pref(conn, "pais", "prueba_175_b", prioridad=2, dims=DIMS)
    assert _orden(conn) == [B1, A1, A0, C1]
    # La edición fijada, por delante de las demás de su dataset.
    conn.execute("UPDATE indicadores.preferencia_dato SET dataset = 'prueba_175_a',"
                 " fijar_version = %s WHERE indicador = %s AND prioridad = 2", (ids[A0], IND))
    assert _orden(conn) == [A0, A1, B1, C1]


@con_bd
def test_bd_una_preferencia_incompatible_no_aplica(en_175) -> None:
    """Compatibilidad de ejes: una preferencia que nombra otro valor de un eje pedido no aplica,
    ni cuando es la única ni cuando empata en ejes coincidentes con menor prioridad."""
    conn = en_175
    _siembra(conn)
    # La única candidata, incompatible: el orden de siempre.
    _pref(conn, "pais", "prueba_175_b", prioridad=1, dims={"normalizacion": "otra"})
    assert _orden(conn) == [A1, B1, A0, C1]
    # Una compatible con los mismos ejes coincidentes (ninguno) y peor prioridad: gana ella.
    _pref(conn, "pais", "prueba_175_a", prioridad=5)
    assert _orden(conn) == [A1, A0, B1, C1]


@con_bd
def test_bd_preferencia_por_ambito(en_175) -> None:
    conn = en_175
    _siembra(conn)
    region, pais, otro = (_entidad(conn, n) for n in ("región", "país del ámbito", "otro"))
    equivalente = _entidad(conn, "país equivalente")
    conn.execute("UPDATE geo.entidad SET canonica_id = %s WHERE id = %s", (pais, equivalente))
    _pref(conn, "pais", "prueba_175_a")
    for camino in ([], [region, pais], [otro]):
        assert _orden(conn, camino=camino) == [A1, A0, B1, C1]
    # Dentro del ámbito manda el «INE» (de nivel nacional, alias de pais), aunque haya una
    # preferencia del nivel concreto sin ámbito, y con otra prioridad (la PK no cambia). Detrás,
    # las demás por su orden de siempre (la «a» ya no es titular).
    _pref(conn, "*", "prueba_175_c", prioridad=7, ambito=pais)
    assert _orden(conn, camino=[region, pais]) == [C1, A1, B1, A0]
    # Por su canónica: el camino puede traer la equivalente.
    assert _orden(conn, camino=[region, equivalente]) == [C1, A1, B1, A0]
    # Con p_camino vacío, o fuera del ámbito, como si la fila no estuviera.
    assert _orden(conn, camino=[]) == [A1, A0, B1, C1]
    assert _orden(conn) == [A1, A0, B1, C1]
    assert _orden(conn, camino=[otro]) == [A1, A0, B1, C1]
    assert _orden(conn, camino=[region]) == [A1, A0, B1, C1]
    # El ámbito más hondo gana al de encima.
    _pref(conn, "pais", "prueba_175_b", prioridad=8, ambito=region)
    assert _orden(conn, camino=[region]) == [B1, A1, A0, C1]
    assert _orden(conn, camino=[region, pais]) == [C1, A1, B1, A0]


@con_bd
def test_bd_ambito_de_la_preferencia_por_su_canonica(en_175) -> None:
    """La preferencia puede nombrar una entidad NO canónica: aplica si su canónica está en el
    camino."""
    conn = en_175
    _siembra(conn)
    pais, otro = _entidad(conn, "país del ámbito"), _entidad(conn, "otro")
    equivalente = _entidad(conn, "país equivalente")
    conn.execute("UPDATE geo.entidad SET canonica_id = %s WHERE id = %s", (pais, equivalente))
    _pref(conn, "*", "prueba_175_c", prioridad=7, ambito=equivalente)
    assert _orden(conn, camino=[pais]) == [C1, A1, B1, A0]
    assert _orden(conn, camino=[otro]) == [A1, B1, A0, C1]
    assert _orden(conn) == [A1, B1, A0, C1]


@con_bd
def test_bd_vigente_desde_nula_va_detras(en_175) -> None:
    conn = en_175
    _siembra(conn)
    assert _orden(conn, dims=NULO) == [I1, I0]


@con_bd
def test_bd_edicion_en_el_nivel_y_en_su_alias_cuenta_como_propia(en_175) -> None:
    """Una edición con cobertura en p_nivel Y en el alias es propia: entra sin preferencia con
    ámbito, va delante de una solo del alias aunque su dataset sea menos prioritario, y una
    preferencia sin ámbito la puede hacer titular."""
    conn = en_175
    _siembra(conn)
    # Sin otra propia (la «l1», retirada: orden_fuentes lee el estado de dataset_version).
    conn.execute("UPDATE indicadores.dataset_version SET estado = 'retirado' WHERE source_id = %s",
                 (L1,))
    assert _orden(conn, dims=AMBOS) == [J1, K1]
    conn.execute("UPDATE indicadores.dataset_version SET estado = 'vigente' WHERE source_id = %s",
                 (L1,))
    # Con otra propia más prioritaria: «j1» por delante de la del alias, y titular con una
    # preferencia del nivel sin ámbito (que no podría subir una edición solo del alias).
    assert _orden(conn, dims=AMBOS) == [L1, J1, K1]
    _pref(conn, "pais", "prueba_175_j", dims=AMBOS)
    assert _orden(conn, dims=AMBOS) == [J1, L1, K1]
    assert _orden(conn, "nacional", dims=AMBOS) == [K1, J1]


@con_bd
def test_bd_la_comodin_no_hace_titular_a_un_alias(en_175) -> None:
    """poblacion tiene «* → ine_datos_abiertos» (dentro de España manda el INE): sin la
    preferencia de 'pais', el INE de 'nacional' no puede pasar a titular del mapa mundial."""
    conn = en_175
    ids = _siembra(conn)
    _pref(conn, "*", "prueba_175_c")
    assert _orden(conn) == [A1, B1, A0, C1]
    conn.execute("UPDATE indicadores.preferencia_dato SET fijar_version = %s WHERE indicador = %s",
                 (ids[C1], IND))
    assert _orden(conn) == [A1, B1, A0, C1]
    # Ni a una celda que solo publica el alias.
    _pref(conn, "*", "prueba_175_f", prioridad=2, dims=SOLO_ALIAS)
    assert _orden(conn, dims=SOLO_ALIAS) == []
    # Con ámbito, sí: dentro de él manda el alias que nombra.
    pais = _entidad(conn, "país del ámbito")
    _pref(conn, "*", "prueba_175_c", prioridad=3, ambito=pais)
    assert _orden(conn, camino=[pais]) == [C1, A1, B1, A0]
    assert _orden(conn) == [A1, B1, A0, C1]


@con_bd
def test_bd_una_del_nivel_sin_ambito_tampoco_sube_al_alias(en_175) -> None:
    """Regla 2 también para una preferencia del nivel concreto (no solo la '*'): sin ámbito, una
    edición de un alias no pasa por delante de las propias ni entra en una celda sin propias."""
    conn = en_175
    ids = _siembra(conn)
    _pref(conn, "pais", "prueba_175_c", fijar=ids[C1])
    assert _orden(conn) == [A1, B1, A0, C1]
    _pref(conn, "pais", "prueba_175_g", prioridad=2, dims=SOLO_ALIAS)
    assert _orden(conn, dims=SOLO_ALIAS) == []
    # Al nivel del alias la misma preferencia de 'pais' no aplica: su orden de siempre.
    assert _orden(conn, "nacional", dims=SOLO_ALIAS) == [F1, G1]


@con_bd
def test_bd_alias_solo_con_preferencia_por_ambito_que_lo_nombre(en_175) -> None:
    conn = en_175
    _siembra(conn)
    pais, otro = _entidad(conn, "país del ámbito"), _entidad(conn, "otro")
    # Una preferencia con ámbito que nombra otro dataset no abre la puerta al alias.
    _pref(conn, "*", "prueba_175_a", prioridad=1, ambito=pais)
    assert _orden(conn, dims=SOLO_ALIAS, camino=[pais]) == []
    # La que nombra uno del alias, sí: solo ese dataset (no el otro del alias) y solo dentro del
    # ámbito.
    _pref(conn, "*", "prueba_175_g", prioridad=2, dims=SOLO_ALIAS, ambito=pais)
    assert _orden(conn, dims=SOLO_ALIAS, camino=[pais]) == [G1]
    assert _orden(conn, dims=SOLO_ALIAS, camino=[otro]) == []
    assert _orden(conn, dims=SOLO_ALIAS) == []
    # En una celda con propias, la de ámbito que nombra «a» la hace titular; la del alias (que
    # ninguna preferencia nombra ahí), detrás de las propias.
    assert _orden(conn, camino=[pais]) == [A1, A0, B1, C1]


@con_bd
def test_bd_app_web_la_ejecuta_y_no_escribe(en_175) -> None:
    import psycopg

    conn = en_175
    _siembra(conn)
    esperado = _orden(conn)
    conn.execute("SET LOCAL ROLE app_web")
    assert _orden(conn) == esperado
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE indicadores.preferencia_dato SET ambito_entidad_id = NULL")


@con_bd
def test_bd_el_down_se_para_con_preferencias_por_ambito(en_175) -> None:
    import psycopg

    conn = en_175
    _siembra(conn)
    _pref(conn, "*", "prueba_175_c", prioridad=7, ambito=_entidad(conn, "ámbito"))
    with pytest.raises(psycopg.errors.RaiseException, match="preferencias con ámbito"):
        conn.execute(DOWN)


# ── Paridad con la app de hoy (solo lee) ────────────────────────────────────────────


def _script():
    ruta = Path(__file__).resolve().parents[1] / "scripts" / "orden_fuentes_paridad.py"
    spec = importlib.util.spec_from_file_location("orden_fuentes_paridad", ruta)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # las dataclasses del script lo buscan ahí
    spec.loader.exec_module(mod)
    return mod


def test_la_reescritura_de_la_app() -> None:
    """La copia en Python del orden de la app (sin BD)."""
    p = _script()
    ed = p.Edicion
    eds = [ed("x2", "x", "vigente", 2, "2026-01-01", 1), ed("y1", "y", "vigente", 1, None, 2),
           ed("x1", "x", "historico", 2, "2026-06-01", 3), ed("z1", "z", "vigente", 2, None, 4),
           ed("w1", "w", "vigente", 2, "2026-01-01", 5)]
    assert p.orden_app(eds, None, con_fijada=False)[0] == ["y1", "w1", "x2", "z1", "x1"]
    pref = p.titular([p.Preferencia("*", "z", 1, {}, None),
                      p.Preferencia("pais", "x", 3, {}, 3),
                      p.Preferencia("pais", "w", 5, {"sexo": "mujeres"}, None)],
                     "pais", {"normalizacion": "total"})
    assert pref.dataset == "x"
    assert p.orden_app(eds, pref, con_fijada=False)[0] == ["x2", "x1", "y1", "w1", "z1"]
    assert p.orden_app(eds, pref, con_fijada=True)[0] == ["x1", "x2", "y1", "w1", "z1"]
    assert p.clave_expresion({}) == "" and p.clave_variante({}) == "{}"
    assert p.clave_expresion({"b": "1", "a": "ñ"}) == '{"a":"ñ","b":"1"}'


@con_bd
def test_bd_paridad_con_la_app_en_todo_el_catalogo(conn) -> None:
    if not _tiene_175(conn):
        pytest.skip("sin la 175: la paridad solo lee, no la aplica")
    # Una copia puede traerla como tabla (sin fila en pg_matviews): vale igual.
    if not conn.execute("SELECT coalesce((SELECT ispopulated FROM pg_matviews WHERE schemaname ="
                        " 'indicadores' AND matviewname = 'catalogo_cobertura'), true)"
                        ).fetchone()[0]:
        pytest.skip("catalogo_cobertura sin poblar")
    inf = _script().comparar(conn)
    if inf.preferencias_con_ambito:
        pytest.skip("hay preferencias por ámbito: la app de hoy no las conoce")
    assert inf.distintos == [] and inf.distintos_sql == []
    assert inf.extras_sin_explicar == [] and inf.primero_alias == []
    assert inf.alias_sin_propias == [] and inf.alias_delante == []
    assert inf.combinaciones_alias > 0 or not inf.filas
    assert inf.iguales == inf.grupos
