"""Migración 172 (observación por entidad obligatoria y nivel como dato, fase 3) y su comando
(`observacion-validar`).

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de `db/migrations`.

* el up deja `NOT VALID` el `CHECK (entidad_id IS NOT NULL)` y las FK de nivel de
  `observacion` y `fuente_serie`, quita los dos CHECK literales de la 136 y
  `nivel_esquema_resuelve`, añade `nivel_esquema.alias_de` (nacional -> pais) y la fila
  `desconocido`; no reescribe ninguna observación;
* bajo el ACCESS EXCLUSIVE (tomado de una vez, NOWAIT y con reintentos) solo hay catálogo; los
  VALIDATE y el SET NOT NULL, solo en el bloque de las BD pequeñas, el mismo trabajo que el
  comando;
* el trigger de la 082 falla con `not_null_violation` si no resuelve y vuelve a resolver si
  cambian el nivel o el código;
* el down devuelve el trigger de la 082 y los CHECK de la 136 letra a letra;
* todos los niveles que admitían los CHECK literales están en las semillas de `nivel_esquema`
  del baseline (más `desconocido`): las FK validan en una BD desde cero;
* el comando valida lo pendiente (uno por transacción), deja `entidad_id` NOT NULL con un lock
  NOWAIT y reintentos, y es idempotente (con una conexión doblada).

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final; si la BD ya está en la 172, aplican el down dentro de ella. Toman ACCESS
EXCLUSIVE sobre `indicadores.observacion` hasta el ROLLBACK y siembran entidades, una fuente y
una serie: úsalas con una BD desechable (baseline + migraciones, o una copia), nunca con la que
sirve a la web.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_observacion_entidad_nivel.py
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import pytest
from click.testing import CliRunner

from datamaps_ingest import observacion_validar as ov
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


def _bloques_do(sql: str) -> list[str]:
    return [s for s in _sentencias(sql) if s.startswith("DO $$")]


def _literal(sql: str, constraint: str) -> list[str]:
    """La lista del CHECK literal `constraint` (… CHECK (nivel = ANY (ARRAY[…]))) de un SQL."""
    plano = _plano(sql)
    i = plano.index(f"ADD CONSTRAINT {constraint} CHECK")
    lista = plano[i: plano.index("])", i)]
    return re.findall(r"'([a-z0-9_]+)'", lista)


def _funcion_trigger(sql: str) -> str:
    return _sentencia(sql, "CREATE OR REPLACE FUNCTION indicadores.observacion_resolver_entidad()")


UP = _migracion("172", "up")
DOWN = _migracion("172", "down")


def _semillas_nivel_esquema() -> dict[str, list[str]]:
    """Filas de indicadores.nivel_esquema en las semillas del baseline: nivel -> columnas."""
    semillas = (_raiz() / "baseline" / "semillas.sql").read_text(encoding="utf-8")
    bloque = semillas.split("COPY indicadores.nivel_esquema (", 1)[1]
    columnas = bloque.split(")", 1)[0].split(", ")
    filas = bloque.split("FROM stdin;\n", 1)[1].split("\n\\.\n", 1)[0].splitlines()
    return {f.split("\t")[0]: dict(zip(columnas, f.split("\t"), strict=True)) for f in filas}


# ── Guardas estáticas: qué cambia ─────────────────────────────────────────────────────


def test_las_restricciones_nuevas_sin_validar_y_fuera_los_literales() -> None:
    obs = _sentencia(UP, "ALTER TABLE indicadores.observacion ")
    assert "ADD CONSTRAINT observacion_entidad_no_nula CHECK (entidad_id IS NOT NULL) NOT VALID" \
        in obs
    assert ("ADD CONSTRAINT observacion_nivel_fkey FOREIGN KEY (nivel) REFERENCES "
            "indicadores.nivel_esquema (nivel) NOT VALID") in obs
    assert "DROP CONSTRAINT observacion_nivel_check" in obs
    fs = _sentencia(UP, "ALTER TABLE indicadores.fuente_serie ")
    assert ("ADD CONSTRAINT fuente_serie_nivel_fkey FOREIGN KEY (nivel) REFERENCES "
            "indicadores.nivel_esquema (nivel) NOT VALID") in fs
    assert "DROP CONSTRAINT fuente_serie_nivel_check" in fs
    # Los nombres son los del comando.
    assert {n for _, n in ov.RESTRICCIONES} == {
        "observacion_entidad_no_nula", "observacion_nivel_fkey", "fuente_serie_nivel_fkey"}
    # Sin ON DELETE/UPDATE CASCADE: renombrar o borrar un nivel con datos no arrastra 7 M filas.
    assert "CASCADE" not in obs and "CASCADE" not in fs


def test_nivel_esquema_alias_y_desconocido() -> None:
    ne = _sentencia(UP, "ALTER TABLE indicadores.nivel_esquema ")
    assert "ADD COLUMN alias_de text" in ne
    assert ("ADD CONSTRAINT nivel_esquema_alias_de_fkey FOREIGN KEY (alias_de) REFERENCES "
            "indicadores.nivel_esquema (nivel)") in ne
    assert "ADD CONSTRAINT nivel_esquema_alias_distinto CHECK (alias_de <> nivel)" in ne
    assert "DROP CONSTRAINT nivel_esquema_resuelve" in ne
    alta = _sentencia(UP, "INSERT INTO indicadores.nivel_esquema ")
    assert "('desconocido', NULL, NULL," in alta
    assert alta.endswith("ON CONFLICT (nivel) DO NOTHING;")
    alias = _sentencia(UP, "UPDATE indicadores.nivel_esquema ")
    assert alias.startswith("UPDATE indicadores.nivel_esquema SET alias_de = 'pais' "
                            "WHERE nivel = 'nacional' AND EXISTS")


def test_las_semillas_del_baseline_cubren_los_literales() -> None:
    """En una BD desde cero, las FK validan: todo nivel que admitían los CHECK de la 136 es una
    fila de nivel_esquema (desconocido la añade la 172), y el alias apunta a un canónico."""
    semillas = _semillas_nivel_esquema()
    m136 = _migracion("136", "up")
    obs = _literal(m136, "observacion_nivel_check")
    fs = _literal(m136, "fuente_serie_nivel_check")
    assert set(obs) <= set(semillas)
    assert set(fs) <= set(semillas) | {"desconocido"}
    assert "desconocido" not in semillas
    assert {"nacional", "pais"} <= set(semillas)


def test_no_reescribe_observaciones_ni_valida_fuera_del_bloque_pequeno() -> None:
    sentencias = _sentencias(UP)
    for s in sentencias:
        assert not re.match(
            r"(UPDATE|DELETE FROM|INSERT INTO) indicadores\.(observacion|fuente_serie)\b", s), s
        if not s.startswith("DO $$"):
            assert "VALIDATE" not in s and "SET NOT NULL" not in s, s
    lock, pequeno = _bloques_do(UP)
    assert "VALIDATE" not in lock and "ALTER TABLE" not in lock
    assert pequeno.startswith(
        "DO $$ BEGIN IF current_setting('datamaps.m172_validar', true) = 'true' THEN")
    # El mismo trabajo que el comando, en su orden, y fuera el CHECK al final.
    for tabla, nombre in ov.RESTRICCIONES:
        assert f"ALTER TABLE {tabla} VALIDATE CONSTRAINT {nombre};" in pequeno
    posiciones = [pequeno.index(f"VALIDATE CONSTRAINT {n};") for _, n in ov.RESTRICCIONES]
    assert posiciones == sorted(posiciones)
    assert (pequeno.index("VALIDATE CONSTRAINT observacion_entidad_no_nula;")
            < pequeno.index("ALTER COLUMN entidad_id SET NOT NULL;")
            < pequeno.index("DROP CONSTRAINT observacion_entidad_no_nula;"))
    # El recuento lee como mucho un lote más uno.
    recuento = _sentencia(UP, "SELECT set_config('datamaps.m172_validar'")
    assert "LIMIT 100001) x) <= 100000)::text, true);" in recuento


def test_el_lock_de_las_tres_tablas_a_la_vez_sin_hacer_cola() -> None:
    lock = _bloques_do(UP)[0]
    assert ("LOCK TABLE indicadores.observacion, indicadores.fuente_serie, "
            "indicadores.nivel_esquema IN ACCESS EXCLUSIVE MODE NOWAIT;") in lock
    assert "EXCEPTION WHEN lock_not_available THEN" in lock
    assert "PERFORM pg_sleep(0.05);" in lock and "IF intento >= 600 THEN RAISE EXCEPTION" in lock


def test_el_orden_lo_minimo_bajo_el_lock() -> None:
    s = _sentencias(UP)
    lock = s.index(_bloques_do(UP)[0])
    pasos = [_indice(s, "CREATE OR REPLACE FUNCTION indicadores.observacion_resolver_entidad()"),
             _indice(s, "SELECT set_config('datamaps.m172_validar'"),
             lock,
             _indice(s, "ALTER TABLE indicadores.observacion "),
             _indice(s, "ALTER TABLE indicadores.fuente_serie "),
             _indice(s, "ALTER TABLE indicadores.nivel_esquema "),
             _indice(s, "INSERT INTO indicadores.nivel_esquema "),
             _indice(s, "UPDATE indicadores.nivel_esquema "),
             s.index(_bloques_do(UP)[1])]
    assert pasos == sorted(pasos)
    # Antes del lock, nada que tome más que ACCESS SHARE sobre las tres tablas.
    tablas = r"indicadores\.(observacion|fuente_serie|nivel_esquema)\b"
    for x in s[:lock]:
        assert not re.match(rf"(ALTER TABLE|UPDATE|DELETE FROM|INSERT INTO|COMMENT ON COLUMN) "
                            rf"{tablas}", x), x


def test_nada_que_confirme_ni_vacie_dentro() -> None:
    for sql in (UP, DOWN):
        for sentencia in _sentencias(sql):
            assert not re.match(r"(BEGIN|COMMIT|ROLLBACK|START|END|VACUUM|ANALYZE|CALL)\b",
                                sentencia), sentencia
        for bloque in _bloques_do(sql):
            assert not re.search(r"\b(COMMIT|ROLLBACK)\b", bloque)


def test_el_trigger_falla_claro_y_resuelve_al_cambiar_el_codigo() -> None:
    cuerpo = _funcion_trigger(UP)
    assert ("IF NEW.entidad_id IS NULL OR (TG_OP = 'UPDATE' AND NEW.entidad_id IS NOT DISTINCT "
            "FROM OLD.entidad_id AND (NEW.nivel, NEW.codigo_ine) IS DISTINCT FROM "
            "(OLD.nivel, OLD.codigo_ine)) THEN "
            "NEW.entidad_id := indicadores.resolver_entidad(NEW.nivel, NEW.codigo_ine);") in cuerpo
    assert "IF NEW.entidad_id IS NULL THEN RAISE EXCEPTION 'observación sin entidad:" in cuerpo
    assert "ERRCODE = 'not_null_violation'" in cuerpo
    assert "COLUMN = 'entidad_id'" in cuerpo
    # Sigue siendo el trigger de la 082 (mismo nombre y eventos): no se recrea.
    assert "CREATE TRIGGER" not in _plano(UP)


def test_el_down_devuelve_la_082_y_la_136_letra_a_letra() -> None:
    m082 = _sentencia(_migracion("082", "up"),
                      "CREATE OR REPLACE FUNCTION indicadores.observacion_resolver_entidad()")
    assert _funcion_trigger(DOWN) == m082
    m136 = _migracion("136", "up")
    for nombre in ("observacion_nivel_check", "fuente_serie_nivel_check"):
        assert _literal(DOWN, nombre) == _literal(m136, nombre), nombre
    plano = _plano(DOWN)
    # El de observacion, NOT VALID y validado solo si la tabla es pequeña (como el up).
    assert "'adm5'])) NOT VALID;" in plano
    assert ("IF current_setting('datamaps.m172_validar', true) = 'true' THEN ALTER TABLE "
            "indicadores.observacion VALIDATE CONSTRAINT observacion_nivel_check;") in plano
    pasos = [plano.index("DROP CONSTRAINT IF EXISTS observacion_entidad_no_nula"),
             plano.index("ALTER COLUMN entidad_id DROP NOT NULL"),
             plano.index("DROP CONSTRAINT IF EXISTS observacion_nivel_fkey"),
             plano.index("DROP CONSTRAINT IF EXISTS fuente_serie_nivel_fkey"),
             plano.index("ALTER TABLE indicadores.nivel_esquema DROP COLUMN IF EXISTS alias_de;"),
             plano.index("DELETE FROM indicadores.nivel_esquema WHERE nivel = 'desconocido';"),
             plano.index("ADD CONSTRAINT nivel_esquema_resuelve CHECK (esquema IS NOT NULL OR "
                         "entidad_fija_id IS NOT NULL);")]
    assert pasos == sorted(pasos)
    assert _bloques_do(DOWN)[0] == _bloques_do(UP)[0].replace(
        " USING HINT = 'Espera a que acaben y repite (migrate force 171; migrate up).'", "")


def test_el_comando_esta_registrado() -> None:
    r = CliRunner().invoke(main, ["observacion-validar", "--help"])
    assert r.exit_code == 0, r.output
    assert "--intentos" in r.output


# ── El comando, con una conexión doblada ─────────────────────────────────────────────


class _LockError(Exception):
    sqlstate = "55P03"


class _Cursor:
    def __init__(self, conn: _Conexion) -> None:
        self.conn = conn
        self._filas: list[tuple] = []

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        plano = " ".join(sql.split())
        self.conn.registro.append(plano)
        if plano.startswith("SELECT attnotnull"):
            self._filas = [] if self.conn.no_nula is None else [(self.conn.no_nula,)]
        elif plano.startswith("SELECT conname"):
            self._filas = list(self.conn.restricciones.items())
        elif plano.startswith("LOCK TABLE"):
            if self.conn.ocupada > 0:
                self.conn.ocupada -= 1
                raise _LockError("could not obtain lock")
        elif " VALIDATE CONSTRAINT " in plano:
            self.conn.restricciones[plano.rsplit(" ", 1)[1]] = True
        elif plano.endswith("SET NOT NULL"):
            assert self.conn.restricciones.get(ov.CHECK) is True, "SET NOT NULL sin CHECK validado"
            self.conn.no_nula = True
        elif plano.startswith("ALTER TABLE indicadores.observacion DROP CONSTRAINT"):
            del self.conn.restricciones[plano.rsplit(" ", 1)[1]]

    def fetchone(self) -> tuple | None:
        return self._filas[0] if self._filas else None

    def fetchall(self) -> list[tuple]:
        return self._filas


class _Conexion:
    def __init__(self, *, no_nula: bool | None = False, restricciones: dict | None = None,
                 ocupada: int = 0) -> None:
        self.no_nula = no_nula
        self.restricciones = ({n: False for _, n in ov.RESTRICCIONES}
                              if restricciones is None else dict(restricciones))
        self.ocupada = ocupada
        self.registro: list[str] = []

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        self.registro.append("COMMIT")

    def rollback(self) -> None:
        self.registro.append("ROLLBACK")


def _pasos(conn: _Conexion) -> list[str]:
    return [r if r in ("COMMIT", "ROLLBACK") else " ".join(r.split()[:3]) for r in conn.registro]


def test_validar_tras_la_172() -> None:
    conn = _Conexion()
    r = ov.validar(conn, pausa=0)
    assert r["validadas"] == [n for _, n in ov.RESTRICCIONES]
    assert r["not_null"] is True and r["intentos"] == 1
    assert conn.no_nula is True and ov.CHECK not in conn.restricciones
    assert all(conn.restricciones.values())
    # Cada VALIDATE en su transacción; el NOT NULL, con el lock NOWAIT, en la suya.
    assert _pasos(conn) == [
        "SELECT attnotnull FROM", "SELECT conname::text, convalidated", "COMMIT",
        "ALTER TABLE indicadores.fuente_serie", "COMMIT",
        "ALTER TABLE indicadores.observacion", "COMMIT",
        "ALTER TABLE indicadores.observacion", "COMMIT",
        "LOCK TABLE indicadores.observacion", "ALTER TABLE indicadores.observacion",
        "ALTER TABLE indicadores.observacion", "COMMIT"]
    assert conn.registro[-4].endswith("IN ACCESS EXCLUSIVE MODE NOWAIT")


def test_validar_reintenta_si_la_tabla_esta_ocupada() -> None:
    conn = _Conexion(ocupada=3)
    avisos: list[str] = []
    r = ov.validar(conn, pausa=0, progreso=avisos.append)
    assert r["intentos"] == 4 and conn.no_nula is True
    assert conn.registro.count("ROLLBACK") == 3
    # Sin lock tras los intentos: error claro; lo validado ya quedó confirmado.
    conn = _Conexion(ocupada=5)
    with pytest.raises(ov.TablaOcupadaError, match="ya están validadas"):
        ov.validar(conn, intentos=3, pausa=0)
    assert conn.registro.count("ROLLBACK") == 3 and conn.no_nula is False
    assert all(conn.restricciones.values())


def test_validar_sin_confirmar_no_hace_commit_ni_reintenta() -> None:
    conn = _Conexion()
    r = ov.validar(conn, confirmar=False)
    assert r["not_null"] is True
    assert "COMMIT" not in conn.registro and "ROLLBACK" not in conn.registro
    with pytest.raises(_LockError):
        ov.validar(_Conexion(ocupada=1), confirmar=False)


def test_validar_es_idempotente() -> None:
    hecho = {n: True for _, n in ov.RESTRICCIONES if n != ov.CHECK}
    conn = _Conexion(no_nula=True, restricciones=hecho)
    assert ov.validar(conn) == {"validadas": [], "not_null": False, "segundos": {},
                                "intentos": 0}
    assert not [r for r in conn.registro if r.startswith(("ALTER", "LOCK"))]
    # Interrumpido tras el NOT NULL con el CHECK aún puesto: solo lo quita.
    conn = _Conexion(no_nula=True, restricciones={**hecho, ov.CHECK: True})
    r = ov.validar(conn, pausa=0)
    assert r["validadas"] == [] and r["not_null"] is False and r["intentos"] == 1
    assert not [x for x in conn.registro if x.endswith("SET NOT NULL")]
    assert ov.CHECK not in conn.restricciones


def test_validar_sin_la_172_falla() -> None:
    with pytest.raises(ov.SinMigracionError, match="observacion_nivel_fkey"):
        ov.validar(_Conexion(restricciones={}))
    with pytest.raises(ov.SinMigracionError):
        ov.validar(_Conexion(no_nula=None))
    with pytest.raises(ValueError):
        ov.validar(_Conexion(), intentos=0)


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


def _hay_172(conn) -> bool:
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid ="
        " 'indicadores.nivel_esquema'::regclass AND attname = 'alias_de' AND NOT attisdropped)"
    ).fetchone()[0]


@pytest.fixture
def en_171(conn):
    """La BD como antes de la 172 (aplica el down dentro de la transacción si hace falta)."""
    if _hay_172(conn):
        conn.execute(DOWN)
    return conn


def _aplicar_sin_validar(conn) -> None:
    """El up de una tabla grande: todo menos el bloque final (restricciones sin validar).

    Sobre el texto del fichero: aplanadas, dos literales seguidos en líneas distintas
    (concatenación de SQL) quedarían en la misma y no serían SQL válido.
    """
    up, n = re.subn(r"^-- ── 5\..*?^END \$\$;\n", "", UP, flags=re.DOTALL | re.MULTILINE)
    assert n == 1 and "SET NOT NULL" not in _plano(up)
    conn.execute(up)


def _forma(conn) -> dict[str, object]:
    tablas = ("'indicadores.observacion'::regclass, 'indicadores.fuente_serie'::regclass,"
              " 'indicadores.nivel_esquema'::regclass")
    # Ordenadas aquí: un «ORDER BY 1» dentro de array_agg ordena por la constante 1, no por la
    # columna, y el orden físico del catálogo cambia con cualquier DDL revertido de antes.
    return {
        "restricciones": sorted(conn.execute(
            "SELECT array_agg(conrelid::regclass::text || '.' || conname || ':'"
            "                 || replace(pg_get_constraintdef(oid), ' NOT VALID', ''))"
            f" FROM pg_constraint WHERE conrelid IN ({tablas})").fetchone()[0]),
        "columnas": sorted(conn.execute(
            "SELECT array_agg(attrelid::regclass::text || '.' || attname || ':' || attnotnull"
            "                 || coalesce(':' || col_description(attrelid, attnum), ''))"
            f" FROM pg_attribute WHERE attrelid IN ({tablas}) AND attnum > 0"
            " AND NOT attisdropped").fetchone()[0]),
        "niveles": conn.execute(
            "SELECT array_agg(to_jsonb(ne)::text ORDER BY nivel) FROM indicadores.nivel_esquema ne"
        ).fetchone()[0],
        "trigger": conn.execute(
            "SELECT md5(pg_get_functiondef('indicadores.observacion_resolver_entidad'::regproc)),"
            " obj_description('indicadores.observacion_resolver_entidad'::regproc, 'pg_proc')"
        ).fetchone(),
    }


def _estado(conn) -> dict[str, object]:
    return {
        "no_nula": conn.execute(
            "SELECT attnotnull FROM pg_attribute WHERE attrelid = 'indicadores.observacion'"
            "::regclass AND attname = 'entidad_id'").fetchone()[0],
        "validadas": dict(conn.execute(
            "SELECT conname::text, convalidated FROM pg_constraint WHERE conname = ANY(%s)",
            ([n for _, n in ov.RESTRICCIONES],)).fetchall()),
    }


# Siembra mínima: una fuente, un documento, una captura, una serie y entidades con código.
PREFIJO = "prueba_172"


def _entidad(conn, nombre: str, codigos: list[tuple[str, str]]) -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    eid = conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, 'geo.municipio', %s) RETURNING id",
        (ent, f"{PREFIJO} · {nombre}", str(ent))).fetchone()[0]
    for esquema, codigo in codigos:
        conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo)"
                     " VALUES (%s, %s, %s)", (eid, esquema, codigo))
    return eid


def _aplicar(conn) -> None:
    """El up entero si la tabla es pequeña; si no, sin el bloque que valida."""
    if conn.execute("SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT 100001) x"
                    ).fetchone()[0] <= 100000:
        conn.execute(UP)
    else:
        _aplicar_sin_validar(conn)


def _resuelve(conn, nivel: str, codigo: str | None) -> int | None:
    return conn.execute("SELECT indicadores.resolver_entidad(%s, %s)",
                        (nivel, codigo)).fetchone()[0]


def _siembra(conn) -> dict[str, object]:
    """Parientes de una observación y entidades: un municipio, una sección y la raíz (la del
    nivel nacional, con su alfa-3: la de la BD si ya resuelve, si no una de prueba)."""
    fuente = conn.execute("SELECT source_id FROM raw.raw_sources ORDER BY 1 LIMIT 1").fetchone()[0]
    indicador = conn.execute(
        "SELECT codigo FROM indicadores.indicador ORDER BY 1 LIMIT 1").fetchone()[0]
    doc = conn.execute(
        "INSERT INTO raw.raw_documents (source_id, document_url, access_method)"
        " VALUES (%s, %s, 'prueba') RETURNING id",
        (fuente, f"https://prueba.invalid/{uuid.uuid4()}")).fetchone()[0]
    captura = conn.execute(
        "INSERT INTO raw.raw_snapshots (document_id, snapshot_hash, content_size_bytes,"
        " storage_uri, fetch_agent) VALUES (%s, %s, 0, 'prueba', 'prueba') RETURNING id",
        (doc, uuid.uuid4().hex * 2)).fetchone()[0]
    serie = conn.execute(
        "INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
        " licencia, nivel, periodicidad) VALUES (%s, %s, %s, 'prueba 172', 'CC BY 4.0',"
        " 'municipio', 'anual') RETURNING id",
        (fuente, f"{PREFIJO}.{uuid.uuid4()}", indicador)).fetchone()[0]
    raiz = conn.execute("SELECT indicadores.codigo_raiz()").fetchone()[0]
    assert raiz, "geo.nacion sin raíz"
    pais = _resuelve(conn, "nacional", raiz)
    if pais is None:
        pais = _entidad(conn, "raíz", [("iso_3166_1_alpha2", raiz),
                                       ("iso_3166_1_alpha3", "QZQ")])
    alfa3 = conn.execute(
        "SELECT min(codigo) FROM geo.entidad_codigo WHERE entidad_id = %s"
        " AND esquema = 'iso_3166_1_alpha3'", (pais,)).fetchone()[0]
    muni = _entidad(conn, "municipio", [("ine_municipio", "99901"), ("ine_municipio", "99902")])
    otro = _entidad(conn, "otro municipio", [("ine_municipio", "99903")])
    seccion = _entidad(conn, "sección", [("ine_seccion", "9990101001")])
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")  # la FK diferida de entity_id, ya
    return {"serie": serie, "captura": captura, "raiz": raiz, "pais": pais, "alfa3": alfa3,
            "muni": muni, "otro": otro, "seccion": seccion}


def _carga(conn, s: dict, nivel: str, codigo: str | None, periodo: str = "2020") -> int:
    """Una fila con la sentencia del cargador (pipeline.OBSERVACION_SQL, con su ON CONFLICT)."""
    from datamaps_ingest import pipeline

    conn.execute(pipeline.OBSERVACION_SQL,
                 (s["serie"], nivel, codigo, periodo, int(periodo[:4]), "A", None, 1.0, None,
                  s["captura"], None, None))  # entidad_id NULL: la resuelve el trigger
    return conn.execute(
        "SELECT entidad_id FROM indicadores.observacion WHERE serie_id = %s AND nivel = %s"
        " AND codigo_ine = coalesce(%s, indicadores.codigo_raiz()) AND periodo = %s",
        (s["serie"], nivel, codigo, periodo)).fetchone()[0]


@con_bd
def test_bd_el_up_en_una_tabla_pequena_lo_deja_todo_hecho(en_171) -> None:
    conn = en_171
    if conn.execute("SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT 100001) x"
                    ).fetchone()[0] > 100000:
        pytest.skip("la tabla es grande: el up lo deja a observacion-validar")
    conn.execute(UP)
    assert _estado(conn) == {"no_nula": True, "validadas": {
        "observacion_nivel_fkey": True, "fuente_serie_nivel_fkey": True}}
    assert conn.execute(
        "SELECT alias_de FROM indicadores.nivel_esquema WHERE nivel = 'nacional'"
    ).fetchone()[0] == "pais"
    assert conn.execute(
        "SELECT esquema, entidad_fija_id, alias_de FROM indicadores.nivel_esquema"
        " WHERE nivel = 'desconocido'").fetchone() == (None, None, None)
    # Ningún alias apunta a otro alias.
    assert conn.execute(
        "SELECT count(*) FROM indicadores.nivel_esquema a JOIN indicadores.nivel_esquema b"
        " ON b.nivel = a.alias_de WHERE b.alias_de IS NOT NULL").fetchone()[0] == 0


@con_bd
def test_bd_tabla_grande_el_comando_valida_y_deja_not_null(en_171) -> None:
    conn = en_171
    s = _siembra(conn)
    _carga(conn, s, "municipio", "99901")  # una de antes
    _aplicar_sin_validar(conn)
    assert _estado(conn) == {"no_nula": False, "validadas": {
        "observacion_entidad_no_nula": False, "observacion_nivel_fkey": False,
        "fuente_serie_nivel_fkey": False}}
    # Mientras tanto la carga sigue: la fila nueva pasa el trigger y las restricciones NOT VALID.
    assert _carga(conn, s, "municipio", "99903", "2021") == s["otro"]
    r = ov.validar(conn, confirmar=False)
    assert r["validadas"] == [n for _, n in ov.RESTRICCIONES] and r["not_null"] is True
    assert _estado(conn) == {"no_nula": True, "validadas": {
        "observacion_nivel_fkey": True, "fuente_serie_nivel_fkey": True}}
    # Idempotente.
    assert ov.validar(conn, confirmar=False) == {"validadas": [], "not_null": False,
                                                 "segundos": {}, "intentos": 0}


@con_bd
@pytest.mark.parametrize("validado", [False, True], ids=["antes-del-comando", "despues"])
def test_bd_las_cargas(en_171, validado: bool) -> None:
    import psycopg

    conn = en_171
    s = _siembra(conn)
    _aplicar_sin_validar(conn)
    if validado:
        ov.validar(conn, confirmar=False)

    # Un código que resuelve: su entidad.
    assert _carga(conn, s, "municipio", "99901") == s["muni"]
    # El alias nacional: sin código (el trigger de la 105 pone el de la raíz) o con él, la
    # misma entidad que el país por su alfa-3; nada se reescribe.
    assert _carga(conn, s, "nacional", None) == s["pais"]
    assert _carga(conn, s, "nacional", s["raiz"], "2021") == s["pais"]
    if s["alfa3"]:
        assert _carga(conn, s, "pais", s["alfa3"]) == s["pais"]
    # Un nivel nuevo es una fila de nivel_esquema: seccion ya lo es y el CHECK literal no la
    # dejaba entrar.
    assert _carga(conn, s, "seccion", "9990101001") == s["seccion"]

    # Sin entidad: error claro, no una fila con entidad NULL.
    for nivel, codigo in [("municipio", "00000"), ("desconocido", "x"), ("comarca", "01")]:
        with pytest.raises(psycopg.errors.NotNullViolation) as e, conn.transaction():
            _carga(conn, s, nivel, codigo)
        assert "observación sin entidad" in str(e.value) and repr(codigo) in str(e.value)
        assert e.value.diag.column_name == "entidad_id"
        assert e.value.diag.message_hint and "nivel_esquema" in e.value.diag.message_hint
    # Con la entidad puesta, un nivel que no está en nivel_esquema lo para la FK.
    with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
        conn.execute("INSERT INTO indicadores.observacion (serie_id, nivel, codigo_ine, periodo,"
                     " anyo, snapshot_id, entidad_id) VALUES (%s, 'comarca', '01', '2020', 2020,"
                     " %s, %s)", (s["serie"], s["captura"], s["muni"]))

    # Cambiar el código vuelve a resolver la entidad (antes se quedaba la de antes); a uno que
    # no resuelve, error; si la sentencia fija otra entidad, manda la suya.
    def _cambia(de: str, a: str, entidad: int | None = None) -> int:
        fija = "" if entidad is None else ", entidad_id = %(e)s"
        conn.execute(f"UPDATE indicadores.observacion SET codigo_ine = %(a)s{fija}"
                     " WHERE serie_id = %(s)s AND nivel = 'municipio' AND codigo_ine = %(de)s",
                     {"a": a, "de": de, "e": entidad, "s": s["serie"]})
        return conn.execute("SELECT entidad_id FROM indicadores.observacion WHERE serie_id = %s"
                            " AND nivel = 'municipio' AND codigo_ine = %s",
                            (s["serie"], a)).fetchone()[0]

    assert _cambia("99901", "99903") == s["otro"]
    with pytest.raises(psycopg.errors.NotNullViolation), conn.transaction():
        _cambia("99903", "00000")
    assert _cambia("99903", "99902") == s["muni"]  # otro código de muni
    assert _cambia("99902", "99901", s["otro"]) == s["otro"]
    # Quitarle la entidad por la puerta de atrás: el CHECK (antes) o el NOT NULL (después).
    with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.NotNullViolation)), \
            conn.transaction():
        conn.execute("UPDATE indicadores.observacion SET entidad_id = NULL WHERE serie_id = %s",
                     (s["serie"],))
    # Un nivel con datos no se borra ni se renombra.
    with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
        conn.execute("DELETE FROM indicadores.nivel_esquema WHERE nivel = 'seccion'")


@con_bd
def test_bd_las_series(en_171) -> None:
    import psycopg

    conn = en_171
    s = _siembra(conn)
    _aplicar(conn)
    fuente, indicador = conn.execute(
        "SELECT source_id, indicador FROM indicadores.fuente_serie WHERE id = %s",
        (s["serie"],)).fetchone()
    alta = ("INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
            " licencia, periodicidad{}) VALUES (%s, %s, %s, 'prueba 172', 'CC BY 4.0', 'anual'{})"
            " RETURNING nivel")
    # Sin nivel, desconocido (el DEFAULT), que ahora es una fila de nivel_esquema.
    assert conn.execute(alta.format("", ""), (fuente, f"{PREFIJO}.a", indicador)
                        ).fetchone()[0] == "desconocido"
    # Un nivel de nivel_esquema que el CHECK literal no admitía.
    assert conn.execute(alta.format(", nivel", ", 'seccion'"),
                        (fuente, f"{PREFIJO}.b", indicador)).fetchone()[0] == "seccion"
    with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
        conn.execute(alta.format(", nivel", ", 'comarca'"), (fuente, f"{PREFIJO}.c", indicador))
    # El alias ha de ser un nivel, y no el propio.
    with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
        conn.execute("UPDATE indicadores.nivel_esquema SET alias_de = 'comarca'"
                     " WHERE nivel = 'mundo'")
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        conn.execute("UPDATE indicadores.nivel_esquema SET alias_de = nivel WHERE nivel = 'mundo'")


@con_bd
def test_bd_permisos_de_app_web(en_171) -> None:
    conn = en_171
    _aplicar(conn)
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web')"
                        ).fetchone()[0]:
        pytest.skip("la BD no tiene el rol app_web (148)")
    conn.execute("SET LOCAL ROLE app_web")
    try:
        assert conn.execute("SELECT alias_de FROM indicadores.nivel_esquema"
                            " WHERE nivel = 'nacional'").fetchone() == ("pais",)
    finally:
        conn.execute("RESET ROLE")


@con_bd
def test_bd_el_down_deja_la_forma_como_estaba(en_171) -> None:
    conn = en_171
    antes = _forma(conn)
    pequena = conn.execute("SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion"
                           " LIMIT 100001) x").fetchone()[0] <= 100000
    caminos = [_aplicar_sin_validar,
               lambda c: (_aplicar_sin_validar(c), ov.validar(c, confirmar=False))]
    if pequena:
        caminos.append(lambda c: c.execute(UP))
    for aplicar in caminos:
        aplicar(conn)
        assert _forma(conn) != antes
        conn.execute(DOWN)
        assert _forma(conn) == antes
