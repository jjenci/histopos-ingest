"""Helpers para conectar a Postgres desde el ingest."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg


def get_dsn() -> str:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL no está definido en el entorno")
    return dsn


@contextmanager
def connection(*, autocommit: bool = False) -> Iterator[psycopg.Connection]:
    with psycopg.connect(get_dsn(), autocommit=autocommit) as conn:
        yield conn


@contextmanager
def bitacora_connection() -> Iterator[psycopg.Connection]:
    """Conexión **lateral** en autocommit, para escribir lo que debe sobrevivir
    al rollback de la conexión principal.

    Existe por un problema concreto: el pipeline abre el `normalization_run` en
    la misma transacción que hace los upserts. Si el parser lanza, el
    `with psycopg.connect()` revierte la transacción entera y el run desaparece
    junto con el error — no queda ni rastro de que se intentó. Escribiendo el
    estado del run por este canal, un fallo deja `status='failed'` y su motivo.

    No sirve para datos: es solo para la bitácora (runs y jobs). Todo lo que sea
    dato canónico sigue yendo por la conexión transaccional.
    """
    with psycopg.connect(get_dsn(), autocommit=True) as conn:
        yield conn
