"""`cerrar_job` frente al reaper, contra una BD de verdad: solo con DATAMAPS_TEST_DSN.

Todo va en UNA transacción que se revierte al final (no deja nada), así que sirve una
BD con el esquema de DataMaps: una copia desechable o un Postgres efímero cargado con
db/baseline (esquema + semillas, por `ops.comando`).

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_ops_pg.py
"""
from __future__ import annotations

import os

import psycopg
import pytest

from datamaps_ingest import ops

DSN = os.environ.get("DATAMAPS_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


@pytest.fixture
def conn():
    with psycopg.connect(DSN) as c:
        try:
            yield c
        finally:
            c.rollback()


def _comando(conn) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT clave FROM ops.comando ORDER BY clave LIMIT 1")
        row = cur.fetchone()
    assert row, "ops.comando vacío: carga las semillas del baseline"
    return row[0]


def _job(conn, job_id: int) -> tuple:
    with conn.cursor() as cur:
        cur.execute("SELECT estado, error_resumen, exit_code FROM ops.job WHERE id = %s", (job_id,))
        return cur.fetchone()


def test_el_reaper_falla_un_job_sin_latido_y_el_cierre_lo_anota(conn) -> None:
    job_id = ops.abrir_job(conn, _comando(conn), {"prueba": True})
    with conn.cursor() as cur:
        cur.execute("UPDATE ops.job SET heartbeat_en = now() - interval '5 minutes' WHERE id = %s",
                    (job_id,))
    assert ops.reaper(conn, "test", arranque=False) >= 1
    assert _job(conn, job_id)[0] == "failed"

    previo = ops.cerrar_job(conn, job_id, estado="succeeded", exit_code=0)
    assert previo == "failed"
    estado, error, exit_code = _job(conn, job_id)
    assert (estado, exit_code) == ("succeeded", 0)
    assert error.startswith("ya estaba failed desde ")
    assert "sin heartbeat" in error


def test_un_cierre_normal_no_anota_nada(conn) -> None:
    job_id = ops.abrir_job(conn, _comando(conn), {})
    assert ops.cerrar_job(conn, job_id, estado="failed", exit_code=1, error_resumen="boom") is None
    assert _job(conn, job_id)[:2] == ("failed", "boom")
    job_id = ops.abrir_job(conn, _comando(conn), {})
    assert ops.cerrar_job(conn, job_id, estado="succeeded", exit_code=0) is None
    assert _job(conn, job_id)[1] is None
