"""Migración 165 (tipo de escenario: `escenario` | `vista`): guardas estáticas y, con BD, el efecto.

Las guardas estáticas corren siempre (también en el CI sin BD), como `test_regla_agregacion.py`:
leen el SQL de `db/migrations`.

* el up añade `tipo text NOT NULL DEFAULT 'escenario'` con su CHECK, pasa a `vista` las filas
  con la marca `descripcion = 'datamaps:vista'` sin borrarla y crea el índice parcial;
* `app_web` escribe la columna por los permisos de tabla de la 148 (§ 2), que nadie retira
  después: por eso la 165 no lleva GRANT;
* el down devuelve la marca a las vistas y deshace el índice y la columna.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final (no deja nada); si la BD ya está en la 165, aplican el down dentro de ella
para probar el up sobre filas de antes. El ALTER toma ACCESS EXCLUSIVE sobre
`analysis.escenario` hasta el ROLLBACK: úsalas con una BD desechable (baseline + migraciones),
no con la que sirve a la web.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_escenario_tipo.py
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

MARCA = "datamaps:vista"


def _directorio() -> Path:
    candidatos = [Path("/db/migrations"), Path(__file__).resolve().parents[2] / "db/migrations"]
    directorio = next((d for d in candidatos if d.is_dir()), None)
    assert directorio is not None, f"no encuentro las migraciones en {candidatos}"
    return directorio


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list(_directorio().glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _sin_comentarios(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", _sin_comentarios(sql))


# ── Guardas estáticas ───────────────────────────────────────────────────────────────


def test_el_up_anade_tipo_con_defecto_y_check() -> None:
    up = _plano(_migracion("165", "up"))
    m = re.search(r"ALTER TABLE analysis\.escenario (.*?);", up)
    assert m, "no encuentro ALTER TABLE analysis.escenario"
    assert "ADD COLUMN tipo text NOT NULL DEFAULT 'escenario'" in m.group(1)
    assert re.search(r"CHECK \(tipo IN \('escenario', 'vista'\)\)", m.group(1))


def test_el_up_pasa_a_vista_las_filas_con_la_marca_y_no_la_borra() -> None:
    up = _plano(_migracion("165", "up"))
    assert (f"UPDATE analysis.escenario SET tipo = 'vista' WHERE descripcion = '{MARCA}';"
            in up)
    # La app de antes de E19 sigue leyendo la marca hasta que se despliegue la nueva.
    assert not re.search(r"\bSET\b(?:(?!\bWHERE\b)[^;])*\bdescripcion\s*=", up)


def test_el_up_crea_el_indice_parcial() -> None:
    up = _plano(_migracion("165", "up"))
    assert ("CREATE INDEX ix_escenario_tipo ON analysis.escenario (tipo) "
            "WHERE deleted_at IS NULL;" in up)


def test_app_web_escribe_la_columna_sin_grant_propio() -> None:
    # La 148 da permisos de TABLA en todo `analysis`: cubren cualquier columna nueva.
    rol = _plano(_migracion("148", "up"))
    assert "GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA analysis TO app_web;" in rol
    # Si una migración posterior los retirara, la columna nueva necesitaría su GRANT.
    for ruta in sorted(_directorio().glob("*.up.sql")):
        if int(ruta.name.split("_", 1)[0]) <= 148:
            continue
        sql = _plano(ruta.read_text(encoding="utf-8"))
        assert not re.search(r"REVOKE [^;]* ON (ALL TABLES IN SCHEMA analysis|analysis\.escenario)"
                             r"\b[^;]*\bapp_web", sql, re.IGNORECASE), ruta.name


def test_el_down_devuelve_la_marca_y_deshace_el_up() -> None:
    down = _plano(_migracion("165", "down"))
    marca = down.index(f"UPDATE analysis.escenario SET descripcion = '{MARCA}' "
                       "WHERE tipo = 'vista'")
    # Con esquema: el search_path de migrate no incluye `analysis`.
    indice = down.index("DROP INDEX IF EXISTS analysis.ix_escenario_tipo;")
    columna = re.search(r"ALTER TABLE analysis\.escenario DROP COLUMN IF EXISTS tipo;", down)
    assert columna
    assert marca < columna.start() and indice < columna.start()


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            # Si alguien tiene la tabla, mejor fallar que hacer cola delante de él.
            c.execute("SET LOCAL lock_timeout = '2s'")
            yield c
        finally:
            c.rollback()


def _aplicar(conn, sufijo: str) -> None:
    conn.execute(_migracion("165", sufijo))


def _hay_tipo(conn) -> bool:
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'analysis'"
        " AND table_name = 'escenario' AND column_name = 'tipo')"
    ).fetchone()[0]


def _forma(conn) -> dict[str, list[tuple]]:
    """Columnas, índices y restricciones de `analysis.escenario`, para comparar antes y después."""
    columnas = conn.execute(
        "SELECT column_name, data_type, is_nullable, column_default"
        " FROM information_schema.columns WHERE table_schema = 'analysis'"
        " AND table_name = 'escenario' ORDER BY ordinal_position"
    ).fetchall()
    indices = conn.execute(
        "SELECT pg_get_indexdef(indexrelid) FROM pg_index"
        " WHERE indrelid = 'analysis.escenario'::regclass ORDER BY 1"
    ).fetchall()
    restricciones = conn.execute(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conrelid = 'analysis.escenario'::regclass ORDER BY 1"
    ).fetchall()
    return {"columnas": columnas, "indices": indices, "restricciones": restricciones}


def _alta(conn, nombre: str, descripcion: str | None) -> str:
    return conn.execute(
        "INSERT INTO analysis.escenario (nombre, descripcion) VALUES (%s, %s) RETURNING id",
        (nombre, descripcion),
    ).fetchone()[0]


def _tipo(conn, id_: str) -> str:
    return conn.execute("SELECT tipo FROM analysis.escenario WHERE id = %s", (id_,)).fetchone()[0]


@pytest.fixture
def en_164(conn):
    """La tabla como antes de la 165, con una fila de cada clase. Devuelve sus ids."""
    if _hay_tipo(conn):
        _aplicar(conn, "down")
    return {
        "vista": _alta(conn, "prueba 165 · vista", MARCA),
        "sin_descripcion": _alta(conn, "prueba 165 · escenario", None),
        "con_descripcion": _alta(conn, "prueba 165 · escenario descrito", "una descripción"),
    }


@con_bd
def test_bd_el_up_pasa_a_vista_solo_las_filas_con_la_marca(conn, en_164) -> None:
    _aplicar(conn, "up")
    assert _tipo(conn, en_164["vista"]) == "vista"
    assert _tipo(conn, en_164["sin_descripcion"]) == "escenario"
    assert _tipo(conn, en_164["con_descripcion"]) == "escenario"
    # La marca se queda en la vista.
    assert conn.execute("SELECT descripcion FROM analysis.escenario WHERE id = %s",
                        (en_164["vista"],)).fetchone()[0] == MARCA


@con_bd
def test_bd_el_defecto_es_escenario_y_el_check_rechaza_otro_valor(conn, en_164) -> None:
    import psycopg

    _aplicar(conn, "up")
    columna = conn.execute(
        "SELECT data_type, is_nullable, column_default FROM information_schema.columns"
        " WHERE table_schema = 'analysis' AND table_name = 'escenario' AND column_name = 'tipo'"
    ).fetchone()
    assert columna == ("text", "NO", "'escenario'::text")
    assert _tipo(conn, _alta(conn, "prueba 165 · nueva", None)) == "escenario"
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        conn.execute("INSERT INTO analysis.escenario (nombre, tipo) VALUES ('prueba 165', 'otro')")
    with pytest.raises(psycopg.errors.NotNullViolation), conn.transaction():
        conn.execute("UPDATE analysis.escenario SET tipo = NULL WHERE id = %s",
                     (en_164["vista"],))


@con_bd
def test_bd_el_indice_y_los_permisos_de_app_web(conn, en_164) -> None:
    _aplicar(conn, "up")
    [definicion] = conn.execute(
        "SELECT pg_get_indexdef('analysis.ix_escenario_tipo'::regclass)").fetchone()
    assert definicion.endswith("ON analysis.escenario USING btree (tipo) "
                               "WHERE (deleted_at IS NULL)")
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web')"
                        ).fetchone()[0]:
        pytest.skip("la BD no tiene el rol app_web (148)")
    for priv in ("SELECT", "INSERT", "UPDATE"):
        assert conn.execute(
            "SELECT has_column_privilege('app_web', 'analysis.escenario', 'tipo', %s)", (priv,)
        ).fetchone()[0], priv


@con_bd
def test_bd_el_down_deja_la_tabla_como_estaba(conn, en_164) -> None:
    antes = _forma(conn)
    _aplicar(conn, "up")
    # Una vista como la guardará la app nueva: por tipo, sin la marca.
    nueva = _alta(conn, "prueba 165 · vista sin marca", None)
    conn.execute("UPDATE analysis.escenario SET tipo = 'vista' WHERE id = %s", (nueva,))
    _aplicar(conn, "down")
    assert _forma(conn) == antes
    descripciones = dict(conn.execute(
        "SELECT id, descripcion FROM analysis.escenario WHERE id = ANY(%s)",
        ([nueva, *en_164.values()],),
    ).fetchall())
    assert descripciones == {
        nueva: MARCA,
        en_164["vista"]: MARCA,
        en_164["sin_descripcion"]: None,
        en_164["con_descripcion"]: "una descripción",
    }
