"""Plano de control: la cola `ops.job` y su bitácora.

Este módulo es la **unidad de ejecución** del sistema. Una fila de `ops.job` es
"alguien pidió que se ejecutara este comando con estos argumentos", y los N
`staging.normalization_runs` que produzca quedan colgando de ella por `job_id`.

Dos entradas posibles y una sola representación:

- **El worker** reclama un job de la cola, exporta `DATAMAPS_JOB_ID` y lanza el
  subcomando. El CLI lo *adopta*: no crea nada, solo etiqueta sus runs.
- **Una persona** lanza el mismo subcomando a mano por terminal. El decorador
  `@con_job` le crea su propia fila con `origen='cli'`.

El resultado es que la pantalla de procesos ve las dos por igual, y no hay un
carril de ejecuciones invisibles.

Todo lo de aquí va por una conexión **en autocommit** (`db.bitacora_connection`):
la bitácora tiene que sobrevivir al rollback del trabajo que describe.
"""

from __future__ import annotations

import contextlib
import functools
import os
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Any

import psycopg
from psycopg.types.json import Json

from .db import bitacora_connection

JOB_ENV = "DATAMAPS_JOB_ID"

ESTADOS_VIVOS = ("queued", "claimed", "running")
ESTADOS_FINALES = ("succeeded", "failed", "cancelled", "timeout")

# Cada cuánto late un job de CLI (`@con_job`). Muy por debajo de los 2 minutos sin
# heartbeat a partir de los cuales el reaper de rutina da un job por muerto.
LATIDO_S = 30.0


def job_actual() -> int | None:
    """Job al que pertenece este proceso, si lo hay.

    Lo lee del entorno en vez de pasarlo por parámetro para no tener que
    atravesar con un `job_id` toda la cadena CLI → pipeline → helpers.
    """
    valor = os.environ.get(JOB_ENV)
    if not valor:
        return None
    try:
        return int(valor)
    except ValueError:
        return None


# ── Ciclo de vida ─────────────────────────────────────────────────────────────


def abrir_job(
    conn: psycopg.Connection,
    comando: str,
    args: dict[str, Any] | None = None,
    *,
    origen: str = "cli",
    solicitado_por: str = "cli",
    prioridad: int = 5,
    dedupe_key: str | None = None,
) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ops.job
                (comando, args, estado, origen, solicitado_por, prioridad,
                 dedupe_key, iniciado_en, heartbeat_en,
                 timeout_s)
            SELECT %s, %s, 'running', %s, %s, %s, %s, now(), now(), c.timeout_s
              FROM ops.comando c WHERE c.clave = %s
            RETURNING id
            """,
            (comando, Json(args or {}), origen, solicitado_por, prioridad,
             dedupe_key, comando),
        )
        row = cur.fetchone()
    if row is None:
        raise RuntimeError(
            f"Comando {comando!r} no está en ops.comando. "
            f"Si es nuevo, añádelo en una migración y en worker.COMANDOS."
        )
    return int(row[0])


def encolar(
    conn: psycopg.Connection,
    comando: str,
    args: dict[str, Any] | None = None,
    *,
    origen: str = "cron",
    solicitado_por: str = "watch",
    prioridad: int = 7,
    dedupe_key: str | None = None,
) -> tuple[int | None, bool]:
    """Pone un job en la cola (`estado='queued'`) para que lo ejecute el worker.

    Es el lado «pedir» de `ops.job`, el mismo que usa la app: `abrir_job` crea la fila
    ya en `running` para el proceso que se ejecuta a sí mismo. `timeout_s` sale de
    `ops.comando`, como en la app.

    Con `dedupe_key` la inserción es idempotente: el índice único parcial
    `ux_job_dedupe` (037) solo admite una fila VIVA (queued, claimed o running) por
    clave, así que dos llamadas seguidas dejan un solo job. Devuelve `(id, nuevo)`: el
    id del job nuevo, o el del que ya estaba vivo con `nuevo=False`. La condición de
    `ON CONFLICT` repite el predicado de ese índice, que es lo que Postgres necesita
    para inferirlo.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ops.job
                (comando, args, estado, origen, solicitado_por, prioridad, dedupe_key, timeout_s)
            SELECT %s, %s, 'queued', %s, %s, %s, %s, c.timeout_s
              FROM ops.comando c WHERE c.clave = %s AND c.activo
            ON CONFLICT (dedupe_key)
                WHERE dedupe_key IS NOT NULL AND estado IN ('queued','claimed','running')
            DO NOTHING
            RETURNING id
            """,
            (comando, Json(args or {}), origen, solicitado_por, prioridad, dedupe_key, comando),
        )
        row = cur.fetchone()
        if row is not None:
            return int(row[0]), True
        cur.execute("SELECT 1 FROM ops.comando WHERE clave = %s AND activo", (comando,))
        if cur.fetchone() is None:
            raise RuntimeError(
                f"Comando {comando!r} no está en ops.comando o está desactivado. "
                f"Si es nuevo, añádelo en una migración y en worker.COMANDOS."
            )
        if dedupe_key is None:  # pragma: no cover - sin clave el INSERT no puede chocar
            return None, False
        cur.execute(
            """
            SELECT id FROM ops.job
             WHERE dedupe_key = %s AND estado IN ('queued','claimed','running')
            """,
            (dedupe_key,),
        )
        existente = cur.fetchone()
    if existente is None:
        # El job vivo terminó entre el INSERT y el SELECT: la siguiente pasada lo reencola.
        return None, False
    return int(existente[0]), False


def cerrar_job(
    conn: psycopg.Connection,
    job_id: int,
    *,
    estado: str,
    exit_code: int | None = None,
    error_resumen: str | None = None,
    resumen: dict[str, Any] | None = None,
) -> str | None:
    """Pone el estado final. Devuelve el estado final que el job YA tenía, si otro
    (el reaper, casi siempre) lo había cerrado antes, o None.

    El cierre del dueño manda, porque es quien sabe cómo acabó el trabajo, pero no
    pisa en silencio: el cierre anterior queda anotado al final de `error_resumen`.
    """
    if estado not in ESTADOS_FINALES:
        raise ValueError(f"{estado!r} no es un estado final de job")
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE ops.job j
               SET estado = %s,
                   exit_code = %s,
                   error_resumen = left(nullif(concat_ws(' · ', %s::text,
                       CASE WHEN a.estado = ANY(%s) THEN
                           -- %% doble: psycopg toma el sencillo por un parámetro.
                           format('ya estaba %%s desde %%s (%%s) cuando terminó el proceso',
                                  a.estado, to_char(a.finalizado_en, 'YYYY-MM-DD HH24:MI:SS TZ'),
                                  coalesce(a.error_resumen, 'sin motivo'))
                       END), ''), 2000),
                   -- El cast explícito no es cosmético: psycopg manda `Json` como
                   -- `json` y la columna es `jsonb`. En una asignación directa
                   -- Postgres aplica el cast solo, pero dentro de COALESCE tiene
                   -- que unificar los dos tipos primero y falla con CannotCoerce.
                   resumen = coalesce(%s::jsonb, j.resumen),
                   finalizado_en = now(),
                   heartbeat_en = now()
              FROM (SELECT id, estado, error_resumen, finalizado_en
                      FROM ops.job WHERE id = %s FOR UPDATE) a
             WHERE j.id = a.id
            RETURNING CASE WHEN a.estado = ANY(%s) THEN a.estado END
            """,
            (estado, exit_code, error_resumen, list(ESTADOS_FINALES),
             Json(resumen) if resumen is not None else None, job_id,
             list(ESTADOS_FINALES)),
        )
        row = cur.fetchone()
    return row[0] if row else None


def heartbeat(conn: psycopg.Connection, job_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute("UPDATE ops.job SET heartbeat_en = now() WHERE id = %s", (job_id,))


@contextlib.contextmanager
def latiendo(job_id: int, cada: float | None = None) -> Iterator[None]:
    """Mantiene vivo el heartbeat de un job mientras dura el bloque.

    Un job lanzado por el worker late desde el bucle del worker; uno de CLI no tiene
    a nadie que lo haga, y sin esto el reaper de rutina lo daba por muerto a los
    2 minutos aunque siguiera corriendo. Es un hilo daemon que abre su propia
    conexión de bitácora en cada latido (una cada 30 s: barato, y sobrevive a que
    la BD se reinicie a mitad de una ingesta larga). Un latido fallido se ignora,
    como todo lo de la bitácora; el siguiente lo reintenta.
    """
    parar = threading.Event()
    intervalo = LATIDO_S if cada is None else cada

    def _latir() -> None:
        while not parar.wait(intervalo):
            try:
                with bitacora_connection() as conn:
                    heartbeat(conn, job_id)
            except Exception:  # noqa: BLE001 — la bitácora nunca bloquea
                pass

    hilo = threading.Thread(target=_latir, name=f"latido-job-{job_id}", daemon=True)
    hilo.start()
    try:
        yield
    finally:
        parar.set()
        # Si un latido está a medias (conectando), no se le espera más de unos segundos:
        # es daemon y no impide que el proceso termine.
        hilo.join(timeout=5)


def cancelacion_pedida(conn: psycopg.Connection, job_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT cancel_solicitado FROM ops.job WHERE id = %s", (job_id,))
        row = cur.fetchone()
    return bool(row and row[0])


def escribir_log(
    conn: psycopg.Connection,
    job_id: int,
    lineas: Sequence[tuple[str, str]],
) -> None:
    """Vuelca un lote de `(stream, linea)` y refresca los campos desnormalizados.

    Se escribe por lotes a propósito: una fila por línea de stdout haría un
    roundtrip por línea y el log de una ingesta larga son decenas de miles.
    `ultima_linea` y `lineas_log` viven en `ops.job` para que el grid de la UI
    no tenga que consultar `job_log` por cada fila de la tabla.
    """
    if not lineas:
        return
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO ops.job_log (job_id, stream, linea) VALUES (%s, %s, %s)",
            [(job_id, stream, linea) for stream, linea in lineas],
        )
        cur.execute(
            """
            UPDATE ops.job
               SET ultima_linea = left(%s, 2000),
                   lineas_log = lineas_log + %s,
                   heartbeat_en = now()
             WHERE id = %s
            """,
            (lineas[-1][1], len(lineas), job_id),
        )


def resumen_de_runs(conn: psycopg.Connection, job_id: int) -> dict[str, Any]:
    """Contadores agregados de los runs que produjo este job.

    Sale de `normalization_runs.validations`, no de `count(*)` sobre
    `indicadores.observacion`: la tabla de hechos tiene millones de filas y este
    resumen se pinta en cada refresco de la pantalla de procesos.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*) FILTER (WHERE status = 'published'),
                   count(*) FILTER (WHERE status = 'failed'),
                   count(*),
                   coalesce(sum((validations->>'observaciones')::bigint), 0),
                   coalesce(sum((validations->>'series_publicadas')::bigint), 0),
                   coalesce(sum((validations->>'series_no_mapeadas')::bigint), 0),
                   coalesce(sum((validations->>'series_filtradas')::bigint), 0)
              FROM staging.normalization_runs
             WHERE job_id = %s
            """,
            (job_id,),
        )
        row = cur.fetchone()
    publicados, fallidos, total, obs, pub, nomap, filtradas = row
    return {
        "runs_total": total,
        "runs_publicados": publicados,
        "runs_fallidos": fallidos,
        "observaciones": int(obs),
        "series_publicadas": int(pub),
        "series_no_mapeadas": int(nomap),
        "series_filtradas": int(filtradas),
    }


# ── Lado worker ───────────────────────────────────────────────────────────────


def reclamar(conn: psycopg.Connection, worker_id: str) -> dict[str, Any] | None:
    """Toma el siguiente job de la cola, o None si no hay.

    `FOR UPDATE SKIP LOCKED` es lo que hace seguro tener varias réplicas del
    worker sin coordinación externa: dos workers nunca reclaman la misma fila y
    ninguno espera al otro.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE ops.job j
               SET estado = 'claimed',
                   worker_id = %s,
                   intentos = j.intentos + 1,
                   iniciado_en = now(),
                   heartbeat_en = now()
             WHERE j.id = (
                     SELECT id FROM ops.job
                      WHERE estado = 'queued'
                      ORDER BY prioridad, creado_en
                        FOR UPDATE SKIP LOCKED
                      LIMIT 1)
            RETURNING j.id, j.comando, j.args, j.timeout_s
            """,
            (worker_id,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return {"id": int(row[0]), "comando": row[1], "args": row[2] or {}, "timeout_s": int(row[3])}


def marcar_corriendo(conn: psycopg.Connection, job_id: int, pid: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE ops.job SET estado='running', pid=%s, heartbeat_en=now() WHERE id=%s",
            (pid, job_id),
        )


def reaper(conn: psycopg.Connection, worker_id: str, *, arranque: bool) -> int:
    """Cierra jobs que nadie va a terminar.

    Sin esto un `docker restart` del worker deja jobs en `running` para siempre y
    la UI muestra un spinner eterno. Dos casos:

    - **arranque**: los jobs que este mismo worker dejó a medias. Su proceso hijo
      murió con él, seguro.
    - **rutina**: cualquier job activo cuyo heartbeat lleve más de 2 minutos
      parado, sea de quien sea. Cubre al worker que muere sin poder limpiar.
    """
    if arranque:
        cond, params = "j.worker_id = %s", (worker_id,)
    else:
        cond, params = "j.heartbeat_en < now() - interval '2 minutes'", ()
    motivo = "worker reiniciado" if arranque else "sin heartbeat (worker caído)"
    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE ops.job j
               SET estado = 'failed',
                   error_resumen = %s,
                   finalizado_en = now()
             WHERE j.estado IN ('claimed','running') AND {cond}
            """,
            (motivo, *params),
        )
        return cur.rowcount


# ── Decorador para el CLI ─────────────────────────────────────────────────────


def con_job(comando: str) -> Callable:
    """Envuelve un comando del CLI para que siempre exista una fila de `ops.job`.

    - Si `DATAMAPS_JOB_ID` viene puesto, lo **adopta**: el worker ya creó la fila
      y es él quien la cierra según el código de salida del proceso. Aquí solo se
      hereda el id para etiquetar los runs.
    - Si no, crea una fila con `origen='cli'`, la mantiene latiendo mientras corre
      (`latiendo`: si no, el reaper la mataría a los 2 minutos) y la cierra al
      terminar. Así una ingesta lanzada a mano desde la terminal aparece en la
      misma pantalla que las de la cola, en vez de ser una ejecución fantasma.

    Nunca hace fallar el comando por un problema de bitácora: si la BD de control
    no responde, se avisa por stderr y el trabajo real sigue. La bitácora existe
    para observar el trabajo, no para impedirlo.
    """

    def decorador(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if job_actual() is not None:
                return fn(*args, **kwargs)

            job_id: int | None = None
            try:
                with bitacora_connection() as conn:
                    job_id = abrir_job(conn, comando, _args_de_click(kwargs), origen="cli")
            except Exception as exc:  # noqa: BLE001 — la bitácora nunca bloquea
                click_echo_err(f"aviso: no se pudo abrir el job de bitácora ({exc})")
                return fn(*args, **kwargs)

            os.environ[JOB_ENV] = str(job_id)
            try:
                with latiendo(job_id):
                    resultado = fn(*args, **kwargs)
            except BaseException as exc:
                _cerrar_silencioso(job_id, "failed", 1, f"{type(exc).__name__}: {exc}")
                raise
            else:
                _cerrar_silencioso(job_id, "succeeded", 0, None)
                return resultado
            finally:
                os.environ.pop(JOB_ENV, None)

        return wrapper

    return decorador


def _args_de_click(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Quédate con lo serializable y con valor: los `None` de las opciones no
    dadas solo ensucian el `args` que luego se pinta en la UI."""
    return {
        k: v for k, v in kwargs.items()
        if v is not None and isinstance(v, (str, int, float, bool))
    }


def _cerrar_silencioso(
    job_id: int, estado: str, exit_code: int, error: str | None
) -> None:
    try:
        with bitacora_connection() as conn:
            previo = cerrar_job(
                conn, job_id, estado=estado, exit_code=exit_code,
                error_resumen=error, resumen=resumen_de_runs(conn, job_id),
            )
    except Exception as exc:  # noqa: BLE001
        click_echo_err(f"aviso: no se pudo cerrar el job {job_id} ({exc})")
        return
    if previo is not None:
        click_echo_err(
            f"aviso: el job {job_id} ya estaba '{previo}' (¿el reaper?); queda '{estado}' "
            f"y el cierre anterior anotado en error_resumen"
        )


def click_echo_err(mensaje: str) -> None:
    """Aviso por stderr sin importar click (este módulo lo usa el worker, que no
    es un comando de click)."""
    import sys

    print(mensaje, file=sys.stderr)


def iter_lineas(chunks: Iterable[str]) -> Iterable[str]:
    """Normaliza saltos de línea y descarta el vacío final."""
    for chunk in chunks:
        yield chunk.rstrip("\n")
