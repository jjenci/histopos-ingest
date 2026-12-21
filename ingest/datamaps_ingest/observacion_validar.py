"""Cierre de la migración 172 en una BD con datos: entidad obligatoria y nivel con FK.

La 172 deja `NOT VALID` el `CHECK (entidad_id IS NOT NULL)` y la FK de `nivel` de
`indicadores.observacion` (7 M filas) y la FK de `nivel` de `indicadores.fuente_serie`:
validarlas dentro de la migración retendría hasta su COMMIT el ACCESS EXCLUSIVE con que las
crea, y la web no podría leer observaciones mientras se recorre la tabla. Aquí, aparte:

1. Los tres `VALIDATE`, uno por transacción: SHARE UPDATE EXCLUSIVE sobre la tabla (no bloquea
   lecturas ni escrituras) y ROW SHARE sobre `nivel_esquema`.
2. `SET NOT NULL` de `entidad_id` y fuera el CHECK, en una transacción de milisegundos: con el
   CHECK ya validado, Postgres (12+) sabe que no hay NULL y no recorre la tabla. El ACCESS
   EXCLUSIVE se pide con NOWAIT y reintentos: sin hacer cola, una petición pendiente no frena a
   las lecturas que llegan detrás.

Idempotente: lo ya validado no se repite, y con `entidad_id` ya NOT NULL solo queda quitar el
CHECK si siguiera. Lo que se dé de alta mientras corre ya pasa el trigger de la 172 y las
restricciones NOT VALID. No escribe ninguna fila: ni VACUUM ni ANALYZE hacen falta después.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

CHECK = "observacion_entidad_no_nula"
# (tabla, restricción) en el orden en que se validan: la pequeña primero.
RESTRICCIONES = (
    ("indicadores.fuente_serie", "fuente_serie_nivel_fkey"),
    ("indicadores.observacion", "observacion_nivel_fkey"),
    ("indicadores.observacion", CHECK),
)
INTENTOS = 300
PAUSA = 0.1


class SinMigracionError(RuntimeError):
    """Falta la migración 172 (las FK de nivel de `observacion` y `fuente_serie`)."""


class TablaOcupadaError(RuntimeError):
    """`indicadores.observacion` no quedó libre para el ACCESS EXCLUSIVE en ningún intento."""


def _estado(cur: Any) -> tuple[bool, dict[str, bool]]:
    """(entidad_id es NOT NULL, {restricción de la 172 que existe: validada})."""
    cur.execute(
        "SELECT attnotnull FROM pg_attribute WHERE attrelid = 'indicadores.observacion'::regclass"
        " AND attname = 'entidad_id' AND NOT attisdropped")
    fila = cur.fetchone()
    if fila is None:
        raise SinMigracionError("indicadores.observacion no tiene entidad_id (082)")
    cur.execute(
        "SELECT conname::text, convalidated FROM pg_constraint"
        " WHERE conrelid IN ('indicadores.observacion'::regclass,"
        "                    'indicadores.fuente_serie'::regclass)"
        "   AND conname = ANY(%s)",
        ([nombre for _, nombre in RESTRICCIONES],))
    return bool(fila[0]), {nombre: bool(v) for nombre, v in cur.fetchall()}


def _es_lock(exc: BaseException) -> bool:
    return getattr(exc, "sqlstate", None) == "55P03"  # lock_not_available


def validar(
    conn: Any,
    *,
    confirmar: bool = True,
    intentos: int = INTENTOS,
    pausa: float = PAUSA,
    progreso: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Valida las restricciones de la 172 y deja `entidad_id` NOT NULL sin el CHECK.

    `confirmar=False` no hace COMMIT ni reintenta (todo queda en la transacción de quien
    llama: para los tests). Sin el lock tras `intentos`, `TablaOcupadaError`. Devuelve las
    restricciones validadas, si se hizo el NOT NULL, los segundos de cada paso y los intentos
    que costó el lock.
    """
    if intentos < 1:
        raise ValueError("hace falta al menos un intento")
    avisar = progreso or (lambda _texto: None)
    segundos: dict[str, float] = {}
    with conn.cursor() as cur:
        no_nula, restricciones = _estado(cur)
        faltan = [n for _, n in RESTRICCIONES
                  if n not in restricciones and not (n == CHECK and no_nula)]
        if faltan:
            raise SinMigracionError(f"falta la migración 172: no están {', '.join(faltan)}")
        if confirmar:
            conn.commit()

        validadas = []
        for tabla, nombre in RESTRICCIONES:
            if restricciones.get(nombre) is False:
                avisar(f"validando {nombre}…")
                t0 = time.monotonic()
                cur.execute(f"ALTER TABLE {tabla} VALIDATE CONSTRAINT {nombre}")
                if confirmar:
                    conn.commit()
                segundos[nombre] = round(time.monotonic() - t0, 2)
                validadas.append(nombre)
                avisar(f"validada {nombre} ({segundos[nombre]} s)")

        n_intentos = 0
        if CHECK in restricciones:
            sentencias = [
                "LOCK TABLE indicadores.observacion IN ACCESS EXCLUSIVE MODE NOWAIT",
                *([] if no_nula else
                  ["ALTER TABLE indicadores.observacion ALTER COLUMN entidad_id SET NOT NULL"]),
                f"ALTER TABLE indicadores.observacion DROP CONSTRAINT {CHECK}",
            ]
            while True:
                n_intentos += 1
                t0 = time.monotonic()
                try:
                    for sentencia in sentencias:
                        cur.execute(sentencia)
                    if confirmar:
                        conn.commit()
                    break
                except Exception as exc:
                    if not (confirmar and _es_lock(exc)):
                        raise
                    conn.rollback()
                    if n_intentos >= intentos:
                        raise TablaOcupadaError(
                            f"indicadores.observacion ocupada en {intentos} intentos (una consulta "
                            "larga, una carga o un autovacuum): las restricciones ya están "
                            "validadas; repite el comando cuando acabe") from exc
                    if n_intentos % 50 == 0:
                        avisar(f"observacion ocupada: {n_intentos} intentos")
                    time.sleep(pausa)
            segundos["not_null"] = round(time.monotonic() - t0, 3)
            avisar(("entidad_id NOT NULL y " if not no_nula else "")
                   + f"fuera {CHECK} ({segundos['not_null']} s, {n_intentos} intentos)")
    return {"validadas": validadas, "not_null": CHECK in restricciones and not no_nula,
            "segundos": segundos, "intentos": n_intentos}
