"""Worker de la cola `ops.job`: lo único del sistema que ejecuta procesos.

La app web no ejecuta nada — inserta una fila en `ops.job`. Este worker la
reclama y lanza el subcomando del CLI como proceso hijo **dentro de su propio
contenedor**, sin socket de Docker por medio.

## La barrera de seguridad

Está aquí, en `COMANDOS`, y en ningún otro sitio. `ops.comando` en la BD es solo
el contrato que la UI usa para pintar el formulario: quien tenga acceso a la BD
puede insertar la fila que quiera, así que **nada de lo que venga de la BD se
trata como confiable**.

Tres reglas que lo sostienen:

1. **Lista blanca cerrada.** Un `comando` que no esté en `COMANDOS` falla el job;
   no hay camino para ejecutar un binario arbitrario.
2. **El argv se construye aquí, elemento a elemento.** El jsonb `args` nunca se
   concatena en una cadena ni pasa por una shell (`shell=False`). Una clave que
   no esté declarada aborta; un valor que no encaje con su tipo aborta.
3. **Lo peligroso, simplemente no se expone.** `catalog-load` y
   `catalog-validate` aceptan `--path` en el CLI, pero aquí no se declara: sin
   parámetro no hay que defenderse de un path traversal. La superficie más
   segura es la que no existe.
"""

from __future__ import annotations

import contextlib
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from . import indicadores, ops
from .db import bitacora_connection

# Un identificador de proveedor/indicador/serie razonable. No es la defensa (el
# argv es una lista, no una shell), es higiene: rechaza pronto lo que sería un
# error del que llama.
PATRON_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,119}$")

TipoParam = Literal["str", "int", "bool", "enum_fuente"]


@dataclass(frozen=True)
class Param:
    tipo: TipoParam
    flag: str
    requerido: bool = False
    # Para los booleanos pareados de click (`--mesas/--no-mesas`). Si es None, el
    # flag es de los simples: se pone cuando es cierto y se omite cuando no.
    flag_falso: str | None = None
    minimo: int | None = None
    maximo: int | None = None


@dataclass(frozen=True)
class Comando:
    subcomando: str
    params: Mapping[str, Param] = field(default_factory=dict)
    timeout_s: int = 3600


COMANDOS: dict[str, Comando] = {
    "ping": Comando("ping", timeout_s=60),
    "catalog-validate": Comando("catalog-validate", timeout_s=120),
    "catalog-load": Comando("catalog-load", timeout_s=300),
    "sources-reconcile": Comando("sources-reconcile", timeout_s=120),
    "series-catalog": Comando(
        "series-catalog",
        {"source": Param("enum_fuente", "--source")},
        timeout_s=120,
    ),
    "series-validate": Comando("series-validate", timeout_s=120),
    # Sin parámetros a propósito: el único que tiene el comando es `--no-concurrente`,
    # que bloquea las lecturas mientras dura. Desde la cola siempre hay una web
    # sirviendo al otro lado, así que ese modo no se ofrece; queda para la terminal.
    # El timeout es holgado porque el coste del refresco crece con la ingesta.
    "catalogo-refrescar": Comando("catalogo-refrescar", timeout_s=1800),
    "series-discover": Comando(
        "series-discover",
        {
            "source": Param("enum_fuente", "--source", requerido=True),
            "grupo": Param("str", "--grupo"),
            "solo_nuevas": Param("bool", "--solo-nuevas"),
        },
        timeout_s=1800,
    ),
    "series-ingest": Comando(
        "series-ingest",
        {
            "source": Param("enum_fuente", "--source", requerido=True),
            "indicador": Param("str", "--indicador"),
            "serie": Param("str", "--serie"),
            "nult": Param("int", "--nult", minimo=1, maximo=1000),
        },
        timeout_s=7200,
    ),
    # Watcher S1 (146). Lee y encola, nunca ingiere por sí mismo. `--aceptar` (dar por
    # resuelta una revisión) es decisión humana y solo existe en la terminal.
    "watch": Comando(
        "watch",
        {
            "source": Param("enum_fuente", "--source"),
            "dry_run": Param("bool", "--dry-run"),
            "forzar": Param("bool", "--forzar"),
            "max_encolados": Param("int", "--max-encolados", minimo=1, maximo=50),
        },
        timeout_s=1800,
    ),
    "ingest-geo": Comando("ingest-geo", timeout_s=1800),
    # Solo el catalogo editorial: es local y rapido. Los cargadores de red de Wikidata y OHM
    # siguen siendo scripts manuales. `--path` no se expone (misma regla que catalog-load).
    "hist-relaciones-load": Comando("hist-relaciones-load", timeout_s=300),
    # Catalogos editoriales de gobiernos (153). El cargador de Wikidata es un script manual.
    "hist-gobiernos-load": Comando("hist-gobiernos-load", timeout_s=300),
    # OHM: descarga de Overpass + sincronizacion + cobertura. `--archivo`/`--guardar` son
    # de terminal (rutas) y no se exponen; `--sin-wikidata` tampoco (solo para pruebas).
    "hist-ohm-sync": Comando(
        "hist-ohm-sync",
        {
            "dry_run": Param("bool", "--dry-run"),
            "sin_cobertura": Param("bool", "--sin-cobertura"),
        },
        timeout_s=7200,
    ),
    # Fuentes de fronteras con interpretacion propia (160). `--archivo`, `--archivo-extra` y
    # `--guardar` son de terminal (rutas) y no se exponen.
    "hist-cliopatria-sync": Comando(
        "hist-cliopatria-sync", {"dry_run": Param("bool", "--dry-run")}, timeout_s=7200,
    ),
    "hist-cshapes-sync": Comando(
        "hist-cshapes-sync", {"dry_run": Param("bool", "--dry-run")}, timeout_s=3600,
    ),
    "hist-hbm-sync": Comando(
        "hist-hbm-sync", {"dry_run": Param("bool", "--dry-run")}, timeout_s=7200,
    ),
    "hist-chronoatlas-sync": Comando(
        "hist-chronoatlas-sync", {"dry_run": Param("bool", "--dry-run")}, timeout_s=1800,
    ),
    "hist-fuentes-reconcilia": Comando(
        "hist-fuentes-reconcilia", {"dry_run": Param("bool", "--dry-run")}, timeout_s=1800,
    ),
    # Lindes editoriales (154): local y rapido. `--path` no se expone (como catalog-load).
    "hist-lindes-load": Comando(
        "hist-lindes-load",
        {"dry_run": Param("bool", "--dry-run")},
        timeout_s=1800,
    ),
    # Reparto por area (143) y por proxy (149) a las polities historicas. Despues de
    # hist-ohm-sync. `metodo`: todos | area | proxy (lo valida click.Choice en el CLI).
    "hist-reparto": Comando(
        "hist-reparto",
        {
            "dataset": Param("str", "--dataset"),
            "dry_run": Param("bool", "--dry-run"),
            "sin_areas": Param("bool", "--sin-areas"),
            "rehacer_areas": Param("bool", "--rehacer-areas"),
            "metodo": Param("str", "--metodo"),
        },
        timeout_s=7200,
    ),
    "ingest-seccionado": Comando(
        "ingest-seccionado",
        {"anio": Param("int", "--anio", minimo=1990, maximo=2100)},
        timeout_s=3600,
    ),
    # Sin parámetros: `--zip` (fichero bajado a mano) es una ruta dentro del
    # contenedor y solo tiene sentido desde la terminal, como el `--url` de
    # `ingest-seccionado`.
    "ingest-nomenclator": Comando("ingest-nomenclator", timeout_s=3600),
    # `--archivo` y `--limite` son de terminal; desde la cola se descarga siempre.
    "ingest-asentamientos": Comando(
        "ingest-asentamientos",
        {"fuente": Param("str", "--fuente", requerido=True)},
        timeout_s=7200,
    ),
    "ingest-23j": Comando(
        "ingest-23j",
        {"mesas": Param("bool", "--mesas", flag_falso="--no-mesas")},
        timeout_s=7200,
    ),
    "ingest-congreso": Comando(
        "ingest-congreso",
        {
            "anio": Param("int", "--anio", requerido=True, minimo=1975, maximo=2100),
            "mes": Param("int", "--mes", requerido=True, minimo=1, maximo=12),
            "mesas": Param("bool", "--mesas", flag_falso="--no-mesas"),
        },
        timeout_s=7200,
    ),
    "ingest-all-congreso": Comando(
        "ingest-all-congreso",
        {"mesas": Param("bool", "--mesas", flag_falso="--no-mesas")},
        timeout_s=28800,
    ),
    # Elecciones genéricas (117-119). `--archivo` es de terminal y no se expone.
    "ingest-elecciones": Comando(
        "ingest-elecciones",
        {
            "pais": Param("str", "--pais", requerido=True),
            "anio": Param("int", "--anio", minimo=1945, maximo=2100),
            "geometrias": Param("bool", "--geometrias", flag_falso="--no-geometrias"),
        },
        timeout_s=7200,
    ),
    "elecciones-fuentes-load": Comando("elecciones-fuentes-load", timeout_s=300),
    # Senado, europeas y municipales de España (155-157). `--zip` es de terminal.
    "ingest-mir": Comando(
        "ingest-mir",
        {
            "tipo": Param("str", "--tipo", requerido=True),
            "anio": Param("int", "--anio", requerido=True, minimo=1977, maximo=2100),
            "mes": Param("int", "--mes", requerido=True, minimo=1, maximo=12),
        },
        timeout_s=7200,
    ),
    "bootstrap": Comando("bootstrap", timeout_s=28800),
    "adapters-sync": Comando("adapters-sync", timeout_s=120),
    # Faltaba desde la 040, que ya sembraba la fila en `ops.comando` con `activo` y sus
    # dos parámetros: el panel pintaba el botón y el worker fallaba el job con "no está
    # en la lista blanca". Lo destapó generalizar el test de coherencia, que hasta ahora
    # solo miraba la semilla de la 037. La forma se copia de esa fila, no se inventa.
    "meta-sync": Comando(
        "meta-sync",
        {
            "objeto": Param("str", "--objeto"),
            "dry_run": Param("bool", "--dry-run"),
        },
        timeout_s=300,
    ),
    "ops-purge": Comando(
        "ops-purge",
        {"dias": Param("int", "--dias", minimo=1, maximo=3650)},
        timeout_s=300,
    ),
}


class ComandoNoPermitidoError(ValueError):
    """El job pide algo que no está en la lista blanca, o con argumentos que no
    encajan. Siempre falla el job: nunca se ejecuta "lo más parecido"."""


def construir_argv(comando: str, args: Mapping[str, Any] | None = None) -> list[str]:
    """Traduce (comando, args) a un argv concreto, o revienta.

    Es la función que hay que leer para auditar la seguridad de todo esto.
    """
    if comando not in COMANDOS:
        raise ComandoNoPermitidoError(
            f"comando {comando!r} no está en la lista blanca "
            f"(permitidos: {', '.join(sorted(COMANDOS))})"
        )
    spec = COMANDOS[comando]
    args = dict(args or {})

    desconocidas = set(args) - set(spec.params)
    if desconocidas:
        raise ComandoNoPermitidoError(
            f"argumentos no declarados para {comando!r}: {', '.join(sorted(desconocidas))}"
        )

    argv = [sys.executable, "-m", "datamaps_ingest.cli", spec.subcomando]
    for nombre, param in spec.params.items():
        valor = args.get(nombre)
        if valor is None:
            if param.requerido:
                raise ComandoNoPermitidoError(f"falta el argumento requerido {nombre!r}")
            continue
        argv.extend(_render(comando, nombre, param, valor))
    return argv


def _render(comando: str, nombre: str, param: Param, valor: Any) -> list[str]:
    if param.tipo == "bool":
        if not isinstance(valor, bool):
            raise ComandoNoPermitidoError(
                f"{nombre!r} debe ser booleano, no {type(valor).__name__}")
        if valor:
            return [param.flag]
        return [param.flag_falso] if param.flag_falso else []

    if param.tipo == "int":
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise ComandoNoPermitidoError(
                f"{nombre!r} debe ser entero, no {type(valor).__name__}")
        if param.minimo is not None and valor < param.minimo:
            raise ComandoNoPermitidoError(
                f"{nombre!r}={valor} por debajo del mínimo {param.minimo}")
        if param.maximo is not None and valor > param.maximo:
            raise ComandoNoPermitidoError(
                f"{nombre!r}={valor} por encima del máximo {param.maximo}")
        return [param.flag, str(valor)]

    if not isinstance(valor, str):
        raise ComandoNoPermitidoError(f"{nombre!r} debe ser texto, no {type(valor).__name__}")
    if not PATRON_ID.match(valor):
        raise ComandoNoPermitidoError(f"{nombre!r}={valor!r} tiene caracteres no permitidos")

    if param.tipo == "enum_fuente" and valor not in indicadores.SOURCES:
        raise ComandoNoPermitidoError(
            f"{nombre!r}={valor!r} no es una fuente con adaptador "
            f"(conocidas: {', '.join(sorted(indicadores.SOURCES))})"
        )
    return [param.flag, valor]


# ── El tick del watcher ───────────────────────────────────────────────────────

#: Cada cuántos minutos el worker encola un `watch`. Sin definir (o no positivo) el tick
#: está APAGADO: el watcher solo corre si alguien lo lanza (`watch` a mano o desde la app).
ENV_WATCH_EVERY_MIN = "DATAMAPS_WATCH_EVERY_MIN"
#: Misma convención de clave que la app (`encolarJob`: «comando:fuente», aquí sin fuente):
#: un `watch` encolado o en marcha, venga de donde venga, impide encolar otro.
WATCH_DEDUPE_KEY = "watch:"


def intervalo_watch_min(entorno: Mapping[str, str] | None = None) -> int | None:
    """Minutos entre ticks del watcher, o None si está apagado o mal configurado."""
    valor = (os.environ if entorno is None else entorno).get(ENV_WATCH_EVERY_MIN, "").strip()
    try:
        minutos = int(valor)
    except ValueError:
        return None
    return minutos if minutos > 0 else None


def toca_tick_watch(ahora: float, ultimo: float | None, cada_min: int | None) -> bool:
    """¿Toca encolar un `watch`? `ahora` y `ultimo` en segundos monotónicos."""
    if cada_min is None:
        return False
    return ultimo is None or ahora - ultimo >= cada_min * 60


# ── Latido ────────────────────────────────────────────────────────────────────
#
# El healthcheck del servicio `worker` (docker-compose.yml) mira la edad de este
# fichero: el worker lo reescribe tras cada `ops.reclamar` (cada `poll_interval`,
# 2 s, con la cola vacía: un worker en reposo sigue sano) y tras cada
# `ops.heartbeat` de un job en marcha (cada INTERVALO_CONTROL). Si la BD se cuelga
# o el bucle se atasca, el fichero envejece y Docker marca el contenedor `unhealthy`.

#: Ruta del fichero de latido. Si se cambia, el healthcheck del compose lee la misma variable.
ENV_LATIDO = "DATAMAPS_WORKER_LATIDO"
LATIDO_DEFECTO = "/tmp/worker-latido"


def ruta_latido(entorno: Mapping[str, str] | None = None) -> str:
    """Ruta del fichero de latido (`DATAMAPS_WORKER_LATIDO` o `/tmp/worker-latido`)."""
    valor = (os.environ if entorno is None else entorno).get(ENV_LATIDO, "").strip()
    return valor or LATIDO_DEFECTO


def escribir_latido(ruta: str) -> bool:
    """Deja en `ruta` la hora actual (epoch). Nunca lanza: el latido es accesorio y
    un disco lleno o una ruta mal configurada no pueden tumbar el worker."""
    try:
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(f"{time.time():.0f}\n")
    except OSError:
        return False
    return True


# ── El bucle ──────────────────────────────────────────────────────────────────

LOTE_LINEAS = 50
INTERVALO_FLUSH = 0.5
INTERVALO_CONTROL = 2.0
GRACIA_SIGKILL = 10.0


class Worker:
    """Reclama jobs y los ejecuta de uno en uno.

    Concurrencia 1 por defecto y a conciencia: la ingesta es educada con las
    fuentes externas y la BD es compartida con la app. `FOR UPDATE SKIP LOCKED`
    ya hace seguro levantar varias réplicas el día que haga falta.
    """

    def __init__(self, worker_id: str, *, poll_interval: float = 2.0, once: bool = False) -> None:
        self.worker_id = worker_id
        self.poll_interval = poll_interval
        self.once = once
        self._parar = threading.Event()
        self._ultimo_watch: float | None = None
        self._ruta_latido = ruta_latido()
        self._latido_fallido = False

    def _latir(self) -> None:
        """Escribe el latido; si falla, lo avisa una vez (no en cada vuelta)."""
        ok = escribir_latido(self._ruta_latido)
        if not ok and not self._latido_fallido:
            print(f"[worker] aviso: no se pudo escribir el latido en {self._ruta_latido}",
                  file=sys.stderr)
        self._latido_fallido = not ok

    def instalar_señales(self) -> None:
        def _manejar(signum: int, _frame: Any) -> None:
            print(f"[worker] señal {signum}: dejo de reclamar jobs", file=sys.stderr)
            self._parar.set()

        signal.signal(signal.SIGTERM, _manejar)
        signal.signal(signal.SIGINT, _manejar)

    def run(self) -> int:
        with bitacora_connection() as conn:
            n = ops.reaper(conn, self.worker_id, arranque=True)
            if n:
                print(f"[worker] {n} job(s) huérfanos de un arranque previo cerrados")
            self._sincronizar_adaptadores(conn)

            ultimo_reaper = time.monotonic()
            while not self._parar.is_set():
                if time.monotonic() - ultimo_reaper > 60:
                    ops.reaper(conn, self.worker_id, arranque=False)
                    self._tick_watch(conn)
                    ultimo_reaper = time.monotonic()

                job = ops.reclamar(conn, self.worker_id)
                self._latir()
                if job is None:
                    if self.once:
                        return 0
                    self._parar.wait(self.poll_interval)
                    continue

                print(f"[worker] job {job['id']} · {job['comando']} · {job['args']}")
                self._ejecutar(conn, job)
                if self.once:
                    return 0
        return 0

    def _tick_watch(self, conn: Any) -> bool:
        """Encola un `watch` con `origen='cron'` si `DATAMAPS_WATCH_EVERY_MIN` lo pide.

        El worker ya es el único proceso largo del sistema, así que no hace falta un
        timer aparte (ni nada instalado en el VPS). No duplica: la clave de dedupe
        `watch:` choca con el índice único parcial mientras haya uno encolado o en
        marcha. Nunca tumba el worker: un fallo de la cola se avisa y se reintenta."""
        ahora = time.monotonic()
        if not toca_tick_watch(ahora, self._ultimo_watch, intervalo_watch_min()):
            return False
        self._ultimo_watch = ahora
        try:
            job_id, nuevo = ops.encolar(
                conn, "watch", {}, origen="cron", solicitado_por="cron",
                prioridad=7, dedupe_key=WATCH_DEDUPE_KEY,
            )
        except Exception as exc:  # noqa: BLE001 - el tick es accesorio
            print(f"[worker] aviso: no se pudo encolar el watch ({exc})", file=sys.stderr)
            return False
        if nuevo:
            print(f"[worker] tick: watch encolado (job {job_id})")
        return bool(nuevo)

    def _sincronizar_adaptadores(self, conn: Any) -> None:
        """Al arrancar, deja `ops.adaptador` al día. Sin esto la UI no puede
        distinguir una fuente catalogada de una que sabemos ingerir."""
        try:
            sincronizar_adaptadores(conn)
        except Exception as exc:  # noqa: BLE001
            print(f"[worker] aviso: adapters-sync falló ({exc})", file=sys.stderr)

    # ── Ejecución de un job ──────────────────────────────────────────────────

    def _ejecutar(self, conn: Any, job: dict[str, Any]) -> None:
        job_id = job["id"]
        try:
            argv = construir_argv(job["comando"], job["args"])
        except ComandoNoPermitidoError as exc:
            ops.escribir_log(conn, job_id, [("sys", f"rechazado: {exc}")])
            ops.cerrar_job(conn, job_id, estado="failed", exit_code=None,
                           error_resumen=str(exc))
            return

        timeout_s = job["timeout_s"] or COMANDOS[job["comando"]].timeout_s
        entorno = {
            **os.environ,
            ops.JOB_ENV: str(job_id),
            # Sin esto el hijo bufferiza stdout al no ser una tty y el log llega
            # a golpes al final, que es justo lo contrario de "log en vivo".
            "PYTHONUNBUFFERED": "1",
        }

        proc = subprocess.Popen(  # noqa: S603 — argv de lista blanca, shell=False
            argv,
            shell=False,
            start_new_session=True,  # grupo propio: matamos al hijo y a sus nietos
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=entorno,
            cwd="/app",
        )
        ops.marcar_corriendo(conn, job_id, proc.pid)
        ops.escribir_log(conn, job_id, [("sys", " ".join(argv[2:]))])

        estado, exit_code, error = self._bombear(conn, job_id, proc, timeout_s)
        ops.cerrar_job(
            conn, job_id, estado=estado, exit_code=exit_code, error_resumen=error,
            resumen=ops.resumen_de_runs(conn, job_id),
        )
        print(f"[worker] job {job_id} → {estado} (exit {exit_code})")

    def _bombear(
        self, conn: Any, job_id: int, proc: subprocess.Popen, timeout_s: int
    ) -> tuple[str, int | None, str | None]:
        """Vuelca la salida del hijo a `ops.job_log` mientras vigila timeout y
        cancelación. Devuelve (estado, exit_code, error_resumen)."""
        cola: queue.Queue[str | None] = queue.Queue()

        def leer() -> None:
            assert proc.stdout is not None
            for linea in proc.stdout:
                cola.put(linea.rstrip("\n"))
            cola.put(None)

        hilo = threading.Thread(target=leer, daemon=True, name=f"log-{job_id}")
        hilo.start()

        buffer: list[tuple[str, str]] = []
        ultimo_flush = time.monotonic()
        ultimo_control = time.monotonic()
        inicio = time.monotonic()
        motivo_muerte: str | None = None
        fin_stream = False

        while True:
            try:
                linea = cola.get(timeout=0.2)
            except queue.Empty:
                linea = ""
            else:
                if linea is None:
                    fin_stream = True
                else:
                    buffer.append(("stdout", linea))

            ahora = time.monotonic()
            if buffer and (len(buffer) >= LOTE_LINEAS or ahora - ultimo_flush >= INTERVALO_FLUSH):
                ops.escribir_log(conn, job_id, buffer)
                buffer.clear()
                ultimo_flush = ahora

            if ahora - ultimo_control >= INTERVALO_CONTROL:
                ultimo_control = ahora
                ops.heartbeat(conn, job_id)
                self._latir()
                if motivo_muerte is None and ops.cancelacion_pedida(conn, job_id):
                    motivo_muerte = "cancelled"
                    self._matar(proc, "cancelación pedida desde la UI")
                if motivo_muerte is None and ahora - inicio > timeout_s:
                    motivo_muerte = "timeout"
                    self._matar(proc, f"timeout de {timeout_s}s superado")

            if fin_stream and proc.poll() is not None:
                break

        if buffer:
            ops.escribir_log(conn, job_id, buffer)

        exit_code = proc.wait()
        if motivo_muerte == "cancelled":
            return "cancelled", exit_code, "cancelado desde la UI"
        if motivo_muerte == "timeout":
            return "timeout", exit_code, f"superó el timeout de {timeout_s}s"
        if exit_code == 0:
            return "succeeded", 0, None
        return "failed", exit_code, f"el comando terminó con código {exit_code}"

    def _matar(self, proc: subprocess.Popen, motivo: str) -> None:
        """SIGTERM al grupo, y SIGKILL si no se va por las buenas.

        Al grupo y no al pid porque el hijo puede haber lanzado nietos; matar
        solo al padre dejaría la descarga corriendo."""
        print(f"[worker] matando pid {proc.pid}: {motivo}", file=sys.stderr)
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=GRACIA_SIGKILL)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)


# ── adapters-sync ─────────────────────────────────────────────────────────────


def sincronizar_adaptadores(conn: Any) -> int:
    """Vuelca el registro `indicadores.SOURCES` a `ops.adaptador`.

    Es la diferencia entre "fuente catalogada" (22 filas en `raw.raw_sources`) y
    "fuente que sabemos ingerir" (las que tienen adaptador). Esa distinción solo
    existía en un dict de Python, así que la UI no podía consultarla.

    Solo se registran las fuentes que además están catalogadas: el FK contra
    `raw_sources` lo exige, y un adaptador sin fila de catálogo no puede ingerir
    de todos modos (el gate de licencia aborta antes).
    """
    filas = []
    for source_id, source in indicadores.SOURCES.items():
        filas.append((
            source_id,
            type(source).__module__,
            type(source).__name__,
            source.parser_version,
            source.mapping_version,
            # `hasattr` y no `isinstance(source, SupportsDiscovery)`: ese Protocol
            # no es `@runtime_checkable`, y es la misma comprobación que hace
            # `series-discover` en el CLI. Una sola forma de preguntarlo.
            hasattr(source, "descubrir"),
        ))

    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO ops.adaptador
                (source_id, modulo, clase, parser_version, mapping_version,
                 soporta_descubrimiento, actualizado_en)
            SELECT %s, %s, %s, %s, %s, %s, now()
             WHERE EXISTS (SELECT 1 FROM raw.raw_sources WHERE source_id = %s)
            ON CONFLICT (source_id) DO UPDATE
                SET modulo = EXCLUDED.modulo,
                    clase = EXCLUDED.clase,
                    parser_version = EXCLUDED.parser_version,
                    mapping_version = EXCLUDED.mapping_version,
                    soporta_descubrimiento = EXCLUDED.soporta_descubrimiento,
                    actualizado_en = now()
            """,
            [(f[0], f[1], f[2], f[3], f[4], f[5], f[0]) for f in filas],
        )
        # Un adaptador retirado del código deja de existir aquí.
        cur.execute(
            "DELETE FROM ops.adaptador WHERE source_id <> ALL(%s)",
            (list(indicadores.SOURCES),),
        )
    return len(filas)
