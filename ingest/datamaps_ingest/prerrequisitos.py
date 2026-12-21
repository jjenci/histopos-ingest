"""Comprobaciones previas a una carga: esquema al día y catálogo de fuentes cargado.

Existen para que un paso saltado falle con un mensaje que diga QUÉ ejecutar, en vez
de con una violación de clave foránea a mitad de carga. Es la misma clase de fallo
que rompía `migrate up` sobre una BD vacía (042, 045…: objetos que solo existen si la
ingesta ya corrió). La secuencia completa es `db/bootstrap.sh`; aquí solo se vigila
que no se haya saltado un paso.

La versión que el repo espera es el número del último fichero de `db/migrations`,
que el contenedor `ingest` monta en `/db` (solo lectura) y que en el checkout está
dos niveles por encima de este paquete.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import click
import psycopg

#: Variable de escape para emergencias: con cualquier valor, no se comprueba nada.
ESCAPE_ENV = "DATAMAPS_SIN_COMPROBAR_ESQUEMA"

#: Dónde buscar las migraciones: el volumen del contenedor y el checkout.
CANDIDATOS_MIGRACIONES = (
    Path("/db/migrations"),
    Path(__file__).resolve().parents[2] / "db" / "migrations",
)

#: Fuentes que `catalog-load` tiene que haber dado de alta antes de cargar nada:
#: las referencian las FK de geometrías, elecciones y seccionado.
FUENTES_BASE = (
    "ign_cnig_lineas_limite",
    "mir_infoelectoral_resultados",
    "ine_cartografia_seccionado",
)

_NUMERO = re.compile(r"^0*(\d+)_.*\.up\.sql$")


def directorio_migraciones() -> Path | None:
    """El primer directorio de migraciones que exista, o None si no hay ninguno."""
    return next((d for d in CANDIDATOS_MIGRACIONES if d.is_dir()), None)


def version_repo(directorio: Path) -> int:
    """La versión más alta entre los `*.up.sql` del directorio."""
    numeros = [
        int(m.group(1))
        for ruta in directorio.glob("*.up.sql")
        if (m := _NUMERO.match(ruta.name))
    ]
    if not numeros:
        raise click.ClickException(f"No hay migraciones en {directorio}")
    return max(numeros)


def version_bd(conn: psycopg.Connection) -> tuple[int | None, bool]:
    """`(version, dirty)` de `schema_migrations`; `(None, False)` si la tabla no existe."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.schema_migrations') IS NOT NULL")
        if not cur.fetchone()[0]:
            return None, False
        cur.execute("SELECT version, dirty FROM schema_migrations")
        fila = cur.fetchone()
    if fila is None:
        return None, False
    return int(fila[0]), bool(fila[1])


def catalogo_cargado(conn: psycopg.Connection) -> list[str]:
    """Las fuentes de FUENTES_BASE que faltan en `raw.raw_sources`."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT source_id FROM raw.raw_sources WHERE source_id = ANY(%s)",
            (list(FUENTES_BASE),),
        )
        presentes = {r[0] for r in cur.fetchall()}
    return [f for f in FUENTES_BASE if f not in presentes]


def comprobar(conn: psycopg.Connection, *, catalogo: bool = False) -> None:
    """Aborta con `click.ClickException` si el esquema no está al día o, con
    `catalogo=True`, si `catalog-load` no ha corrido. No escribe nada."""
    if os.environ.get(ESCAPE_ENV):
        return

    directorio = directorio_migraciones()
    if directorio is not None:
        esperada = version_repo(directorio)
        actual, dirty = version_bd(conn)
        if actual is None:
            raise click.ClickException(
                "La BD no tiene esquema (falta schema_migrations). "
                "Ejecuta antes: db/bootstrap.sh"
            )
        if dirty:
            raise click.ClickException(
                f"schema_migrations está sucia en la v{actual}: revisa la migración que falló "
                f"y limpia con `migrate force {actual}` antes de seguir."
            )
        if actual < esperada:
            raise click.ClickException(
                f"Esquema en la v{actual}, el repo espera la v{esperada}. "
                f"Ejecuta antes: `migrate up` (o db/bootstrap.sh en una BD nueva)."
            )
        if actual > esperada:
            click.echo(
                f"aviso: la BD está en la v{actual} y este checkout solo llega a la "
                f"v{esperada}; actualiza el repo.",
                err=True,
            )

    if catalogo:
        faltan = catalogo_cargado(conn)
        if faltan:
            raise click.ClickException(
                f"Catálogo de fuentes sin cargar (faltan {', '.join(faltan)}). "
                f"Ejecuta antes: catalog-load"
            )
