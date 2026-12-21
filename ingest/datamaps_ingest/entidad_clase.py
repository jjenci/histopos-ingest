"""Relleno de `geo.entidad.clase` (migración 168) por lotes, fuera de la migración.

La 168 añade la columna, el trigger y la FK y el CHECK `NOT VALID` en milisegundos. Rellenar
1,27 M filas dentro de ella retendría el ACCESS EXCLUSIVE del ADD COLUMN casi 4 minutos (la
web no podría leer `geo.entidad`), así que el relleno va aquí: lotes de 100.000 ids con
COMMIT por lote, que solo bloquean las filas del lote mientras dura, y al final los dos
VALIDATE (SHARE UPDATE EXCLUSIVE: no bloquea lecturas ni escrituras).

Idempotente: solo toca filas sin clase y un VALIDATE de una restricción ya válida no hace
nada. Lo que se dé de alta mientras corre ya trae su clase (el trigger de la 168). Con
`vacuum=True` pasa un VACUUM tras cada lote: el siguiente reaprovecha el hueco y la tabla no
dobla su tamaño. Después conviene `VACUUM ANALYZE geo.entidad`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

LOTE = 100_000
RESTRICCIONES = ("entidad_clase_fkey", "entidad_clase_no_nula")


class SinMigracionError(RuntimeError):
    """Falta la migración 168 (`geo.entidad.clase`)."""


def _hay_columna(cur: Any) -> bool:
    cur.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = 'geo.entidad'::regclass"
        " AND attname = 'clase' AND NOT attisdropped)")
    return bool(cur.fetchone()[0])


def rellenar_clase(
    conn: Any,
    *,
    lote: int = LOTE,
    confirmar: bool = True,
    vacuum: bool = False,
    progreso: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Rellena la clase de las filas que no la tienen y valida la FK y el CHECK de la 168.

    `confirmar=False` no hace COMMIT ni VACUUM (todo queda en la transacción de quien llama:
    para los tests). Devuelve filas rellenadas, lotes y restricciones validadas.
    """
    if lote < 1:
        raise ValueError("el lote tiene que ser de al menos una fila")
    avisar = progreso or (lambda _texto: None)
    with conn.cursor() as cur:
        if not _hay_columna(cur):
            raise SinMigracionError("falta la migración 168 (geo.entidad.clase)")
        cur.execute("SELECT min(id), max(id) FROM geo.entidad WHERE clase IS NULL")
        desde, hasta = cur.fetchone()
        if confirmar:
            conn.commit()
        filas = lotes = 0
        while desde is not None and desde <= hasta:
            cur.execute(
                """UPDATE geo.entidad
                      SET clase = geo.clase_por_origen(origen_modelo, tipo)
                    WHERE id >= %s AND id < %s AND clase IS NULL""",
                (desde, desde + lote))
            filas += cur.rowcount
            lotes += 1
            if confirmar:
                conn.commit()
                if vacuum:
                    _vacuum(conn)
            avisar(f"lote {lotes}: ids {desde}..{desde + lote - 1}, {filas} filas en total")
            desde += lote
        validadas = 0
        for nombre in RESTRICCIONES:
            cur.execute(
                "SELECT NOT convalidated FROM pg_constraint"
                " WHERE conrelid = 'geo.entidad'::regclass AND conname = %s", (nombre,))
            fila = cur.fetchone()
            if fila is None:
                raise SinMigracionError(f"falta la restricción {nombre} de la migración 168")
            if fila[0]:
                cur.execute(f"ALTER TABLE geo.entidad VALIDATE CONSTRAINT {nombre}")
                validadas += 1
                avisar(f"validada {nombre}")
        if confirmar:
            conn.commit()
    return {"filas": filas, "lotes": lotes, "validadas": validadas}


def _vacuum(conn: Any) -> None:
    """VACUUM de geo.entidad (no puede ir en una transacción: autocommit un momento)."""
    autocommit = conn.autocommit
    conn.autocommit = True
    try:
        conn.execute("VACUUM geo.entidad")
    finally:
        conn.autocommit = autocommit
