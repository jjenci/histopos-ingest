"""Migración 185 (fase 7, A4): `meta.campo.publico` y que una columna nueva nazca privada.

La ficha pública de un agente (paso A5 de la app) lee solo los campos públicos. Lo que se
prueba aquí es que nada se publique solo: meta-sync da de alta cada columna nueva sin nombrar
`publico` (el DEFAULT false la deja privada) y no lo toca al actualizar; el backfill publica
los campos activos de los objetos con facetas salvo los internos de las fuentes.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`; en el CI corren en el job `bd-desde-cero`
sobre la BD recién levantada, cada una en una transacción que se revierte. Úsalas solo contra
una BD desechable: añaden una columna a raw.raw_sources dentro de la transacción.
"""

from __future__ import annotations

import os
import re

import pytest
from test_catalogo_agregacion import _db
from test_meta_sync import OBJETO, FakeConn, _columnas

from datamaps_ingest import meta_sync

INTERNOS_FUENTE = ("notes", "ingestion_status", "descarte_motivo", "licencia_evidencia_id")


def _migracion(sufijo: str) -> str:
    rutas = list((_db() / "migrations").glob(f"185_*.{sufijo}.sql"))
    assert len(rutas) == 1, rutas
    return rutas[0].read_text(encoding="utf-8")


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", sql)).strip()


UP = _plano(_migracion("up"))
DOWN = _plano(_migracion("down"))


# ── Sin BD ────────────────────────────────────────────────────────────────────


def test_la_columna_nace_falsa_y_el_down_la_quita() -> None:
    assert "ALTER TABLE meta.campo ADD COLUMN publico boolean NOT NULL DEFAULT false;" in UP
    assert DOWN == "ALTER TABLE meta.campo DROP COLUMN publico;"


def test_el_backfill_excluye_los_internos_de_las_fuentes() -> None:
    update = UP[UP.index("UPDATE meta.campo"):]
    assert "c.activo" in update and "meta.faceta" in update and "f.activo" in update
    excluidos = re.search(r"o\.clave = 'raw_source' AND c\.clave IN \(([^)]*)\)", update)
    assert excluidos, "sin la exclusión de raw_source"
    assert set(re.findall(r"'([a-z_]+)'", excluidos.group(1))) == set(INTERNOS_FUENTE)


def test_meta_sync_da_de_alta_sin_publicar() -> None:
    """Una columna nueva entra sin nombrar `publico`: el DEFAULT false de la 185 la deja
    privada. Si alguien añade `publico` al INSERT, este test le obliga a pensarlo."""
    conn = FakeConn(OBJETO, _columnas(("descarte_motivo", "text", "text")), campos=[])
    cambios = meta_sync.sincronizar(conn)
    assert [c.accion for c in cambios] == ["alta"]
    insert = next(s for s, _ in conn.sql if "INSERT INTO meta.campo" in s)
    assert "publico" not in insert


def test_meta_sync_no_toca_publico_al_actualizar() -> None:
    conn = FakeConn(
        OBJETO,
        _columnas(("poblacion", "bigint", "int8")),
        campos=[("poblacion", "poblacion", "texto", False)],  # inactivo y con otro tipo
    )
    assert meta_sync.sincronizar(conn)[0].accion == "actualiza"
    assert "publico" not in conn.escrituras()


# ── Con BD: en una transacción que se revierte ────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            if not c.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'meta' "
                "AND table_name = 'campo' AND column_name = 'publico'"
            ).fetchone()[0]:
                c.execute(_migracion("up"))
            yield c
        finally:
            c.rollback()


@con_bd
def test_una_columna_nueva_nace_privada(conn) -> None:
    """De punta a punta: una columna nueva en una tabla con ficha pública pasa por meta-sync
    y queda con publico = false."""
    conn.execute("ALTER TABLE raw.raw_sources ADD COLUMN zz_prueba_185 text")
    cambios = meta_sync.sincronizar(conn, solo_objeto="raw_source")
    assert any(c.campo == "zz_prueba_185" and c.accion == "alta" for c in cambios)
    filas = dict(conn.execute(
        "SELECT c.clave, c.publico FROM meta.campo c JOIN meta.objeto o ON o.id = c.objeto_id "
        "WHERE o.clave = 'raw_source'"
    ).fetchall())
    assert filas["zz_prueba_185"] is False
    # Y los internos que hoy aún no son campo (descarte_motivo, licencia_evidencia_id) también
    # entran privados si la tabla los tiene.
    for interno in INTERNOS_FUENTE:
        if interno in filas:
            assert filas[interno] is False, interno


@con_bd
def test_backfill_publico_en_objetos_con_ficha(conn) -> None:
    filas = conn.execute(
        """
        SELECT o.clave, c.clave, c.publico, c.activo,
               EXISTS (SELECT 1 FROM meta.faceta f WHERE f.objeto_id = o.id AND f.activo)
          FROM meta.campo c JOIN meta.objeto o ON o.id = c.objeto_id
        """
    ).fetchall()
    assert filas
    if not any(publico for *_, publico, _activo, _faceta in filas):
        pytest.skip("la 185 ya estaba aplicada y sin campos públicos: nada que mirar")
    for objeto, campo, publico, activo, con_faceta in filas:
        if objeto == "raw_source" and campo in INTERNOS_FUENTE:
            assert not publico, f"{objeto}.{campo}"
        elif publico:
            assert activo and con_faceta, f"{objeto}.{campo} público sin ficha o inactivo"


@con_bd
def test_app_web_lee_y_marca_la_columna(conn) -> None:
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'app_web'").fetchone():
        pytest.skip("sin el rol app_web")
    lee, marca = conn.execute(
        "SELECT has_column_privilege('app_web', 'meta.campo', 'publico', 'SELECT'), "
        "has_column_privilege('app_web', 'meta.campo', 'publico', 'UPDATE')"
    ).fetchone()
    assert lee and marca


@con_bd
def test_el_down_quita_la_columna(conn) -> None:
    conn.execute(_migracion("down"))
    assert not conn.execute(
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'meta' "
        "AND table_name = 'campo' AND column_name = 'publico'"
    ).fetchone()[0]
