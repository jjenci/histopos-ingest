"""Watcher S1: vigilancia de fuentes y calendario de capturas.

Para cada fuente activa con calendario, el comando `watch` comprueba cada cierto
tiempo y SIN descargar todo si la fuente ha publicado algo nuevo. Si hay datos
nuevos, encola su `series-ingest` en `ops.job` con `origen='cron'`. Si cambió la
FORMA de lo publicado, no ingiere nada: marca la fuente para revisión (gate S6) y,
como mucho, encola un `series-discover`.

Principios (docs/arquitectura-ingesta-normalizacion.md §1): el watcher solo LEE la
fuente y ENCOLA. No escribe en canónica ni ingiere por sí mismo.

## Piezas

  · Calendario (`ops.calendario`): configuración, cuyo dueño es
    `catalogs/calendario_fuentes.csv` (lo carga `catalog-load`).
  · Estado (`ops.vigilancia`) e historial (`ops.vigilancia_evento`): los escribe solo
    este módulo. La app lee `ops.v_calendario`.
  · `Huella` (pipeline.py): lo que un adaptador observa de su fuente. Cada adaptador
    la aporta con un método opcional `huella(session, entradas)`.

## Estructura del módulo

El núcleo es PURO (sin red ni BD) y se prueba con datos en memoria:
`debidas`, `clasificar`, `formas_distintas`, `proxima_tras_error` y `decidir`.
Todo el acceso a la BD pasa por un `Repo` (`RepoSQL` en producción), de modo que
`vigilar` se prueba con un repositorio en memoria y sin servidor.

## Huella ingerida

`huella_ingerida` no se compara con `raw_snapshots.snapshot_hash`: ese es el hash del
blob transcrito, y para obtenerlo habría que bajar la fuente. Se guarda la huella
observada cuando la fuente se ingirió por última vez, y SOLO avanza cuando el job que
el watcher encoló terminó en `succeeded` (si falla o expira, se reencola con backoff).

Límite conocido: en la primera comprobación (`baseline`) se da por ingerido lo que hay
si la fuente ya tiene capturas, sin poder comprobarlo. Con `--forzar` se encola igual.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import psycopg
import requests
from psycopg.types.json import Json

from . import indicadores, ops
from .net import PoliteResponse, PoliteSession
from .pipeline import CatalogEntry, Huella, SinSoporte, load_series_catalog

METODOS = ("head", "api_fecha", "release", "reingesta", "manual")
#: Métodos que necesitan `huella()` en el adaptador.
METODOS_CON_HUELLA = ("head", "api_fecha", "release")

#: Valores de `ops.vigilancia.ultimo_resultado` (CHECK de la 146). `menor` y
#: `correccion` están reservados: `clasificar` aún no los distingue de `nuevos_datos`.
RESULTADOS = (
    "baseline", "sin_cambio", "menor", "estructural", "nuevos_datos", "correccion",
    "posible_rotura_parser", "error", "sin_soporte",
)

#: Errores seguidos a partir de los cuales una persona tiene que mirar la fuente.
UMBRAL_ERRORES = 3
#: Tope del multiplicador del backoff (intervalo × min(2^errores_previos, TOPE)).
TOPE_BACKOFF = 8
#: Por defecto: jobs que una pasada puede encolar y sondas (fuentes comprobadas).
MAX_ENCOLADOS = 5
MAX_SONDAS = 25
PRIORIDAD_CRON = 7
ORIGEN_CRON = "cron"
SOLICITADO_POR = "watch"
MOTIVO_ERRORES = "errores seguidos"

ESTADOS_JOB_VIVOS = ("queued", "claimed", "running")


# ══ Calendario: el CSV que es dueño de la configuración ═══════════════════════

CALENDARIO_COLUMNAS = (
    "source_id", "metodo", "intervalo_dias", "periodo_dias", "gracia_horas", "nota",
)


class CalendarioError(ValueError):
    """El CSV del calendario no se puede leer o está mal formado."""


@dataclass(frozen=True)
class FilaCalendario:
    source_id: str
    metodo: str
    intervalo_dias: int
    periodo_dias: int | None = None
    gracia_horas: int = 24
    nota: str = ""


def default_calendario_path() -> Path:
    return Path(__file__).resolve().parent.parent / "catalogs" / "calendario_fuentes.csv"


def _entero(valor: str, campo: str, linea: int, errores: list[str]) -> int | None:
    try:
        return int(valor)
    except ValueError:
        errores.append(f"línea {linea}: {campo}={valor!r} no es un entero")
        return None


def load_calendario(path: Path | None = None) -> list[FilaCalendario]:
    """Lee `calendario_fuentes.csv`. Si falta o está mal formado, lanza
    `CalendarioError` con TODOS los problemas de formato, y no devuelve nada."""
    ruta = path or default_calendario_path()
    if not ruta.is_file():
        raise CalendarioError(
            f"no existe el calendario de fuentes {ruta}. Sin él no se carga ni se valida "
            f"nada de la vigilancia (columnas: {','.join(CALENDARIO_COLUMNAS)})"
        )
    errores: list[str] = []
    filas: list[FilaCalendario] = []
    with ruta.open(newline="", encoding="utf-8") as fh:
        lector = csv.DictReader(fh)
        cabecera = tuple(lector.fieldnames or ())
        if cabecera != CALENDARIO_COLUMNAS:
            raise CalendarioError(
                f"{ruta.name}: cabecera {cabecera}, se esperaba {CALENDARIO_COLUMNAS}"
            )
        for n, r in enumerate(lector, start=2):
            source_id = (r.get("source_id") or "").strip()
            intervalo_txt = (r.get("intervalo_dias") or "").strip()
            intervalo = _entero(intervalo_txt, "intervalo_dias", n, errores)
            periodo_txt = (r.get("periodo_dias") or "").strip()
            periodo = _entero(periodo_txt, "periodo_dias", n, errores) if periodo_txt else None
            gracia_txt = (r.get("gracia_horas") or "").strip()
            gracia = _entero(gracia_txt, "gracia_horas", n, errores) if gracia_txt else 24
            if None in (intervalo, gracia) or (periodo_txt and periodo is None):
                continue
            filas.append(FilaCalendario(
                source_id=source_id,
                metodo=(r.get("metodo") or "").strip(),
                intervalo_dias=intervalo,  # type: ignore[arg-type]
                periodo_dias=periodo,
                gracia_horas=gracia,  # type: ignore[arg-type]
                nota=(r.get("nota") or "").strip(),
            ))
    if errores:
        raise CalendarioError(f"{ruta.name}: " + "; ".join(errores))
    return filas


def validar_calendario(
    filas: Sequence[FilaCalendario],
    fuentes: Collection[str],
    *,
    adaptadores: Mapping[str, Any] | None = None,
) -> list[str]:
    """Errores de coherencia: fuente existente, método válido, rangos del CHECK y, si se
    pasan los adaptadores, que el método tenga con qué ejecutarse (`huella()` o, para
    `reingesta`, un adaptador de series)."""
    errores: list[str] = []
    vistos: set[str] = set()
    for f in filas:
        if f.source_id in vistos:
            errores.append(f"{f.source_id}: aparece más de una vez")
        vistos.add(f.source_id)
        if f.source_id not in fuentes:
            errores.append(f"{f.source_id or '(vacío)'}: no está en el catálogo de fuentes")
        if f.metodo not in METODOS:
            errores.append(f"{f.source_id}: método {f.metodo!r} (válidos: {', '.join(METODOS)})")
        if not 1 <= f.intervalo_dias <= 3660:
            errores.append(f"{f.source_id}: intervalo_dias={f.intervalo_dias} fuera de 1..3660")
        if f.periodo_dias is not None and not 1 <= f.periodo_dias <= 3660:
            errores.append(f"{f.source_id}: periodo_dias={f.periodo_dias} fuera de 1..3660")
        if not 0 <= f.gracia_horas <= 8760:
            errores.append(f"{f.source_id}: gracia_horas={f.gracia_horas} fuera de 0..8760")
        if adaptadores is not None and f.metodo in METODOS:
            if f.metodo in METODOS_CON_HUELLA and not soporta(f.source_id, f.metodo, adaptadores):
                errores.append(
                    f"{f.source_id}: método {f.metodo!r} pero su adaptador no tiene huella() "
                    f"(usa 'reingesta' o 'manual')"
                )
            elif f.metodo == "reingesta" and f.source_id not in adaptadores:
                errores.append(f"{f.source_id}: 'reingesta' sin adaptador de series")
            elif f.metodo == "reingesta" and getattr(adaptadores[f.source_id], "solo_revision",
                                                     False):
                errores.append(f"{f.source_id}: 'reingesta' encolaría una fuente que se ingiere a "
                               f"mano, tras revisarla (solo_revision)")
    return errores


def cargar_calendario(conn: psycopg.Connection, path: Path | None = None) -> tuple[int, int]:
    """Vuelca el CSV a `ops.calendario`. Devuelve (cargadas, retiradas).

    El CSV es el dueño: lo que no está en él se retira. No toca `activo` (un humano lo
    puede pausar) y NO escribe nada si el fichero falta o está mal formado."""
    filas = load_calendario(path)
    with conn.cursor() as cur:
        n = 0
        for f in filas:
            cur.execute(
                """
                INSERT INTO ops.calendario
                    (source_id, metodo, intervalo_dias, periodo_dias, gracia_horas, nota)
                SELECT %s, %s, %s, %s, %s, %s
                 WHERE EXISTS (SELECT 1 FROM raw.raw_sources WHERE source_id = %s)
                ON CONFLICT (source_id) DO UPDATE
                    SET metodo = EXCLUDED.metodo,
                        intervalo_dias = EXCLUDED.intervalo_dias,
                        periodo_dias = EXCLUDED.periodo_dias,
                        gracia_horas = EXCLUDED.gracia_horas,
                        nota = EXCLUDED.nota,
                        actualizado_en = now()
                """,
                (f.source_id, f.metodo, f.intervalo_dias, f.periodo_dias, f.gracia_horas,
                 f.nota, f.source_id),
            )
            n += cur.rowcount
        cur.execute(
            "DELETE FROM ops.calendario WHERE source_id <> ALL(%s)",
            ([f.source_id for f in filas],),
        )
        retiradas = cur.rowcount
    return n, retiradas


def fuentes_vigilables() -> dict[str, Any]:
    """Lo que el watcher sabe sondear: las fuentes de series y las de fronteras (160).

    Las de fronteras solo saben dar su huella: como su `forma` es la propia huella, un cambio
    siempre sale `estructural` y nunca encola una ingesta (`hist_fuentes.VIGILABLES`).
    """
    from . import hist_fuentes

    return {**indicadores.SOURCES, **hist_fuentes.VIGILABLES}


def soporta(source_id: str, metodo: str, fuentes: Mapping[str, Any]) -> bool:
    """¿Hay con qué ejecutar este método para esta fuente?"""
    fuente = fuentes.get(source_id)
    if fuente is None:
        return False
    if metodo == "reingesta":
        return True
    if metodo in METODOS_CON_HUELLA:
        return hasattr(fuente, "huella")
    return False


# ══ Estado ═════════════════════════════════════════════════════════════════════


@dataclass
class Estado:
    """Una fila de `ops.vigilancia`."""

    source_id: str
    ultima_comprobacion: datetime | None = None
    proxima_comprobacion: datetime | None = None
    ultimo_resultado: str | None = None
    huella: str | None = None
    forma: str | None = None
    huella_ingerida: str | None = None
    huella_detalle: dict[str, Any] = field(default_factory=dict)
    huella_encolada: str | None = None
    ultimo_cambio_en: datetime | None = None
    errores_consecutivos: int = 0
    ultimo_error: str | None = None
    ultimo_http: int | None = None
    requiere_revision: bool = False
    motivo_revision: str | None = None
    job_id: int | None = None


@dataclass(frozen=True)
class Fila:
    """Una fuente con calendario y el estado que lleva (None = nunca comprobada)."""

    source_id: str
    metodo: str
    intervalo_dias: int
    gracia_horas: int
    estado: Estado | None = None


@dataclass(frozen=True)
class RunInfo:
    """El último `normalization_run` de la fuente."""

    status: str
    etapa: str | None = None

    @property
    def fallo_de_parser(self) -> bool:
        return self.status == "failed" and self.etapa == "parse"


@dataclass(frozen=True)
class Debida:
    fila: Fila
    motivo: str

    @property
    def source_id(self) -> str:
        return self.fila.source_id

    @property
    def proxima(self) -> datetime | None:
        return self.fila.estado.proxima_comprobacion if self.fila.estado else None


def debidas(
    filas: Sequence[Fila],
    ahora: datetime,
    *,
    forzar: bool = False,
    fuentes: Mapping[str, Any] | None = None,
) -> list[Debida]:
    """Las fuentes que tocan comprobar, con el motivo.

    `filas` ya viene filtrado por la BD a fuentes `ingestion_status='active'` con
    calendario activo y método distinto de `manual`. Aquí se quitan las que no tienen
    con qué ejecutarse (sin `huella()` ni `reingesta`) y se deja las vencidas:

      · «nunca comprobada»  sin estado o sin comprobación previa
      · «vencida hace Nd»   `proxima_comprobacion` ya pasó
      · «forzada»           `forzar`: se comprueba aunque no toque
    """
    fuentes = fuentes_vigilables() if fuentes is None else fuentes
    out: list[Debida] = []
    for f in filas:
        if f.metodo == "manual" or not soporta(f.source_id, f.metodo, fuentes):
            continue
        e = f.estado
        if forzar:
            motivo: str | None = "forzada"
        elif e is None or e.ultima_comprobacion is None:
            motivo = "nunca comprobada"
        elif e.proxima_comprobacion is None or e.proxima_comprobacion <= ahora:
            dias = 0 if e.proxima_comprobacion is None else (ahora - e.proxima_comprobacion).days
            motivo = f"vencida hace {dias}d"
        else:
            motivo = None
        if motivo:
            out.append(Debida(f, motivo))
    out.sort(key=lambda d: (d.proxima is not None, d.proxima or ahora, d.source_id))
    return out


# ══ Clasificación (pura) ═══════════════════════════════════════════════════════


def formas_distintas(aceptada: str | None, observada: str | None) -> bool:
    """¿Cambió la forma de lo publicado?

    Vacío en cualquiera de los lados = no se sabe = no hay cambio. Si las dos son un
    JSON `{recurso: forma}`, solo se comparan los recursos presentes en AMBAS: añadir
    una entrada al catálogo de series no es un cambio estructural de la fuente.
    """
    if not aceptada or not observada:
        return False
    try:
        a, b = json.loads(aceptada), json.loads(observada)
    except ValueError:
        return aceptada != observada
    if isinstance(a, dict) and isinstance(b, dict):
        return any(a[k] != b[k] for k in a.keys() & b.keys())
    return aceptada != observada


def clasificar(
    prev: Estado | None,
    nueva: Huella,
    ultimo_run: RunInfo | None = None,
    *,
    tiene_capturas: bool = True,
    forzar: bool = False,
) -> str:
    """Resultado de comparar la huella observada con lo ya ingerido.

      baseline               primera comprobación de una fuente que ya tiene capturas
      sin_cambio             la huella coincide con la ingerida
      estructural            cambió la forma (series, dimensiones, ficheros)
      posible_rotura_parser  cambió el contenido y la última ingesta falló en el parser
      nuevos_datos           cambió el contenido

    `menor` y `correccion` quedan reservados en el CHECK de la BD: distinguirlos
    exigiría comparar valores, no huellas, y no se hace en esta fase.
    """
    primera = prev is None or (prev.huella is None and prev.huella_ingerida is None)
    if primera:
        # Lo publicado no es lo que se fijó (fronteras, 160): nadie lo ha ingerido, por muchas
        # capturas que haya. Como baseline, ese cambio ya no se avisaría nunca.
        if nueva.detalle.get("distinta_del_pin"):
            return "nuevos_datos"
        return "baseline" if tiene_capturas and not forzar else "nuevos_datos"
    assert prev is not None
    no_catalogado = bool(nueva.detalle.get("no_catalogado"))
    if nueva.valor == prev.huella_ingerida and not no_catalogado:
        return "sin_cambio"
    if formas_distintas(prev.forma, nueva.forma):
        return "estructural"
    contenido_nuevo = nueva.valor != prev.huella_ingerida
    if contenido_nuevo and ultimo_run is not None and ultimo_run.fallo_de_parser:
        return "posible_rotura_parser"
    return "nuevos_datos"


def proxima_tras_error(ahora: datetime, intervalo_dias: int, errores_previos: int) -> datetime:
    """Backoff: intervalo × min(2^errores_previos, 8). El primer error espera el
    intervalo normal; el cuarto y siguientes, ocho veces más."""
    return ahora + timedelta(days=intervalo_dias * min(2 ** errores_previos, TOPE_BACKOFF))


# ══ Decisión (pura): qué escribir y qué encolar ═══════════════════════════════


@dataclass(frozen=True)
class Accion:
    """Un job que el watcher encola."""

    comando: str
    args: dict[str, Any]

    @property
    def dedupe_key(self) -> str:
        # Misma convención que la app (`encolarJob`: «comando:fuente»), para que un
        # clic en la UI y el watcher no lancen a la vez la ingesta de la misma fuente.
        return f"{self.comando}:{self.args.get('source', '')}"


@dataclass
class Decision:
    resultado: str
    estado: Estado                      # el estado completo a guardar
    sin_cambio: bool = False            # basta el UPDATE ligero (ultima, proxima)
    acciones: list[Accion] = field(default_factory=list)
    evento: bool = False                # ¿va al historial?
    detalle: dict[str, Any] = field(default_factory=dict)
    texto: str = ""                     # una línea para el log
    # Acción que se evitó por el tope de encolados: la fuente queda para la siguiente pasada.
    diferida: bool = False
    huella_previa: str | None = None


def _huella_detalle(h: Huella) -> dict[str, Any]:
    return {
        "metodo": h.metodo,
        "forma_observada": h.forma,
        "por_serie": h.por_serie,
        "detalle": h.detalle,
    }


def decidir_error(
    fila: Fila, ahora: datetime, exc: BaseException
) -> Decision:
    """Una comprobación que falla NO lanza: queda como resultado `error`."""
    prev = fila.estado or Estado(fila.source_id)
    if isinstance(exc, SinSoporte):
        e = replace(
            prev, ultima_comprobacion=ahora,
            proxima_comprobacion=ahora + timedelta(days=fila.intervalo_dias),
            ultimo_resultado="sin_soporte", ultimo_error=str(exc)[:500], ultimo_http=None,
        )
        return Decision("sin_soporte", e, evento=True, detalle={"motivo": str(exc)},
                        texto=f"sin soporte: {exc}", huella_previa=prev.huella)

    http = None
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        http = int(exc.response.status_code)
    errores = prev.errores_consecutivos + 1
    e = replace(
        prev, ultima_comprobacion=ahora,
        proxima_comprobacion=proxima_tras_error(
            ahora, fila.intervalo_dias, prev.errores_consecutivos
        ),
        ultimo_resultado="error", errores_consecutivos=errores,
        ultimo_error=f"{type(exc).__name__}: {exc}"[:500], ultimo_http=http,
    )
    if errores >= UMBRAL_ERRORES and not e.requiere_revision:
        e.requiere_revision = True
        e.motivo_revision = f"{MOTIVO_ERRORES}: {errores} comprobaciones fallidas"
    return Decision(
        "error", e, evento=True,
        detalle={"error": e.ultimo_error, "http": http, "errores_consecutivos": errores},
        texto=f"error ({e.ultimo_error}), reintento {e.proxima_comprobacion:%Y-%m-%d}",
        huella_previa=prev.huella,
    )




def decidir(
    fila: Fila,
    nueva: Huella | None,
    ahora: datetime,
    *,
    ultimo_run: RunInfo | None = None,
    tiene_capturas: bool = True,
    forzar: bool = False,
    puede_descubrir: bool = False,
    promovido: bool = False,
    puede_ingerir: bool = True,
) -> Decision:
    """De una huella observada a lo que hay que escribir y encolar. Pura.

    `nueva=None` es el método `reingesta`: no hay huella y toca ingerir.
    `promovido`: antes de sondear se promovió `huella_ingerida` (el job anterior
    terminó bien), así que ya no basta el UPDATE ligero de `sin_cambio`.
    `puede_ingerir=False`: la fuente no pasa por `series-ingest` (fronteras, 160): lo nuevo
    nunca se encola, solo se marca para revisión.
    """
    prev = fila.estado or Estado(fila.source_id)
    ingest = Accion("series-ingest", {"source": fila.source_id})

    # Un sondeo bueno limpia los errores y, con ellos, la revisión que causaron.
    base = replace(
        prev, ultima_comprobacion=ahora,
        proxima_comprobacion=ahora + timedelta(days=fila.intervalo_dias),
        errores_consecutivos=0, ultimo_error=None,
    )
    if (base.motivo_revision or "").startswith(MOTIVO_ERRORES):
        base.requiere_revision, base.motivo_revision = False, None
    revision_abierta = base.requiere_revision

    if nueva is None:  # reingesta: sin huella, se ingiere en cada vencimiento
        base.ultimo_resultado = "nuevos_datos"
        base.ultimo_cambio_en = ahora
        if not puede_ingerir:
            # `validar_calendario` lo rechaza, pero una fila editada en `ops.calendario` llega
            # aquí igual: «nunca encola» no puede depender del CSV.
            base.requiere_revision = True
            base.motivo_revision = "calendario con 'reingesta' en una fuente que no se ingiere sola"
            return Decision("nuevos_datos", base, evento=True, detalle={"metodo": "reingesta"},
                            huella_previa=prev.huella, texto="reingesta no permitida: revisión")
        return Decision("nuevos_datos", base, acciones=[ingest], evento=True,
                        detalle={"metodo": "reingesta"}, huella_previa=prev.huella,
                        texto="reingesta programada → series-ingest")

    resultado = clasificar(prev, nueva, ultimo_run, tiene_capturas=tiene_capturas, forzar=forzar)
    base.ultimo_http = nueva.http_status
    base.ultimo_resultado = resultado
    base.huella = nueva.valor

    if resultado == "sin_cambio":
        return Decision("sin_cambio", base, sin_cambio=not promovido, texto="sin cambios",
                        huella_previa=prev.huella)

    base.huella_detalle = _huella_detalle(nueva)
    detalle: dict[str, Any] = {
        "forma_anterior": prev.forma, "forma_nueva": nueva.forma, "http": nueva.http_status,
    }
    if nueva.detalle:
        detalle["adaptador"] = nueva.detalle
    # Misma observación que la última vez: no se repite ni el evento ni el discover.
    repetido = prev.ultimo_resultado == resultado and prev.huella == nueva.valor

    if resultado == "baseline":
        base.forma = nueva.forma
        base.huella_ingerida = nueva.valor
        return Decision("baseline", base, evento=True, detalle=detalle, huella_previa=prev.huella,
                        texto="baseline: se toma lo publicado como lo ya ingerido")

    base.ultimo_cambio_en = ahora
    if base.forma is None:
        base.forma = nueva.forma

    if resultado in ("estructural", "posible_rotura_parser"):
        base.requiere_revision = True
        base.motivo_revision = (
            "cambió la forma de lo publicado (series, dimensiones o ficheros)"
            if resultado == "estructural"
            else "cambió el contenido y la última ingesta falló en el parser"
        )
        acciones = []
        if puede_descubrir and not repetido:
            acciones.append(
                Accion("series-discover", {"source": fila.source_id, "solo_nuevas": True})
            )
        return Decision(resultado, base, acciones=acciones, evento=not repetido, detalle=detalle,
                        huella_previa=prev.huella,
                        texto=f"{resultado}: revisión" + (" + series-discover" if acciones else ""))

    if not puede_ingerir:
        base.requiere_revision = True
        base.motivo_revision = "versión nueva publicada: se ingiere a mano, tras revisarla"
        return Decision(resultado, base, evento=not repetido, detalle=detalle,
                        huella_previa=prev.huella, texto=f"{resultado}: revisión")

    # nuevos_datos. Con una revisión ya abierta NO se ingiere nada solo (gate S6).
    no_catalogado = [str(x) for x in nueva.detalle.get("no_catalogado") or []]
    if no_catalogado and not revision_abierta:
        base.requiere_revision = True
        base.motivo_revision = "recurso publicado y no catalogado: " + ", ".join(no_catalogado)
        detalle["no_catalogado"] = no_catalogado
    if revision_abierta or nueva.valor == prev.huella_ingerida:
        motivo = base.motivo_revision or "revisión pendiente"
        return Decision("nuevos_datos", base, evento=not repetido, detalle=detalle,
                        huella_previa=prev.huella,
                        texto=("retenido, " if revision_abierta else "") + f"revisión: {motivo}")
    base.huella_encolada = nueva.valor
    extra = f" (y revisión: {base.motivo_revision})" if base.requiere_revision else ""
    return Decision("nuevos_datos", base, acciones=[ingest], evento=True, detalle=detalle,
                    huella_previa=prev.huella, texto="nuevos datos → series-ingest" + extra)


def decidir_job_terminado(fila: Fila, estado_job: str, ahora: datetime) -> Decision | None:
    """Si el job de ingesta que el watcher encoló terminó mal, ¿qué pasa?

    Devuelve None salvo para `failed` / `timeout` de un `series-ingest`: cuenta como
    error y se reintenta con el backoff de siempre (así el reencolado queda acotado).
    Un job cancelado a propósito, o un `series-discover` que falló, no cuentan: el
    llamador simplemente olvida el vínculo (ver `promover`)."""
    prev = fila.estado
    if prev is None or prev.job_id is None or prev.huella_encolada is None:
        return None
    if estado_job not in ("failed", "timeout"):
        return None
    limpio = replace(prev, job_id=None, huella_encolada=None)
    d = decidir_error(
        replace(fila, estado=limpio), ahora,
        RuntimeError(f"la ingesta (job {prev.job_id}) terminó en {estado_job}"),
    )
    d.detalle["job_id"] = prev.job_id
    return d


def promover(estado: Estado, estado_job: str | None) -> None:
    """Cierra el vínculo con el job encolado la vez anterior.

    Si terminó en `succeeded`, la huella que lo motivó pasa a ser la ingerida: es lo
    ÚNICO que hace avanzar `huella_ingerida`. En cualquier otro final (cancelado, un
    `series-discover` fallido) el vínculo se olvida sin promover nada."""
    if estado_job == "succeeded" and estado.huella_encolada is not None:
        estado.huella_ingerida = estado.huella_encolada
    estado.huella_encolada = None
    estado.job_id = None


# ══ Acceso a datos ════════════════════════════════════════════════════════════


class Repo(Protocol):
    """Todo lo que `vigilar` necesita de la BD. `RepoSQL` en producción."""

    def filas(self, source: str | None) -> list[Fila]: ...
    def tiene_capturas(self, source_id: str) -> bool: ...
    def ultimo_run(self, source_id: str) -> RunInfo | None: ...
    def estado_job(self, job_id: int) -> str | None: ...
    def guardar(self, estado: Estado) -> None: ...
    def marcar_sin_cambio(self, estado: Estado) -> None: ...
    def registrar_evento(
        self, source_id: str, *, en: datetime, resultado: str, huella_anterior: str | None,
        huella_nueva: str | None, detalle: dict[str, Any], job_id: int | None,
    ) -> None: ...
    def encolar(self, accion: Accion) -> tuple[int | None, bool]: ...
    def commit(self) -> None: ...


_COLUMNAS_ESTADO = (
    "ultima_comprobacion", "proxima_comprobacion", "ultimo_resultado", "huella", "forma",
    "huella_ingerida", "huella_detalle", "huella_encolada", "ultimo_cambio_en",
    "errores_consecutivos", "ultimo_error", "ultimo_http", "requiere_revision",
    "motivo_revision", "job_id",
)


class RepoSQL:
    """`Repo` sobre una conexión psycopg. Cada fuente se confirma por separado."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    def filas(self, source: str | None) -> list[Fila]:
        with self.conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT c.source_id, c.metodo, c.intervalo_dias, c.gracia_horas,
                       v.source_id IS NOT NULL,
                       {", ".join("v." + col for col in _COLUMNAS_ESTADO)}
                  FROM ops.calendario c
                  JOIN raw.raw_sources s ON s.source_id = c.source_id
                  LEFT JOIN ops.vigilancia v ON v.source_id = c.source_id
                 WHERE c.activo AND s.ingestion_status = 'active' AND c.metodo <> 'manual'
                   AND (%s::text IS NULL OR c.source_id = %s)
                 ORDER BY c.source_id
                """,
                (source, source),
            )
            filas = []
            for r in cur.fetchall():
                estado = None
                if r[4]:
                    estado = Estado(r[0], **dict(zip(_COLUMNAS_ESTADO, r[5:], strict=True)))
                    estado.huella_detalle = estado.huella_detalle or {}
                filas.append(Fila(r[0], r[1], int(r[2]), int(r[3]), estado))
        return filas

    def tiene_capturas(self, source_id: str) -> bool:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT EXISTS (SELECT 1 FROM raw.raw_documents d
                                 JOIN raw.raw_snapshots sn ON sn.document_id = d.id
                                WHERE d.source_id = %s)
                """,
                (source_id,),
            )
            return bool(cur.fetchone()[0])

    def ultimo_run(self, source_id: str) -> RunInfo | None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT status, validations->>'etapa'
                  FROM staging.normalization_runs
                 WHERE source_id = %s
                 ORDER BY started_at DESC LIMIT 1
                """,
                (source_id,),
            )
            r = cur.fetchone()
        return RunInfo(r[0], r[1]) if r else None

    def estado_job(self, job_id: int) -> str | None:
        with self.conn.cursor() as cur:
            cur.execute("SELECT estado FROM ops.job WHERE id = %s", (job_id,))
            r = cur.fetchone()
        return r[0] if r else None

    def guardar(self, estado: Estado) -> None:
        valores = [getattr(estado, c) for c in _COLUMNAS_ESTADO]
        valores[_COLUMNAS_ESTADO.index("huella_detalle")] = Json(estado.huella_detalle)
        with self.conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO ops.vigilancia (source_id, {", ".join(_COLUMNAS_ESTADO)})
                VALUES (%s, {", ".join(["%s"] * len(_COLUMNAS_ESTADO))})
                ON CONFLICT (source_id) DO UPDATE SET
                    {", ".join(f"{c} = EXCLUDED.{c}" for c in _COLUMNAS_ESTADO)}
                """,
                (estado.source_id, *valores),
            )

    def marcar_sin_cambio(self, estado: Estado) -> None:
        """El caso común (casi todas las pasadas): un UPDATE de siete columnas."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ops.vigilancia
                   SET ultima_comprobacion = %s, proxima_comprobacion = %s,
                       ultimo_resultado = 'sin_cambio', huella = %s, ultimo_http = %s,
                       errores_consecutivos = 0, ultimo_error = NULL,
                       requiere_revision = %s, motivo_revision = %s
                 WHERE source_id = %s
                """,
                (estado.ultima_comprobacion, estado.proxima_comprobacion, estado.huella,
                 estado.ultimo_http, estado.requiere_revision, estado.motivo_revision,
                 estado.source_id),
            )

    def registrar_evento(
        self, source_id: str, *, en: datetime, resultado: str, huella_anterior: str | None,
        huella_nueva: str | None, detalle: dict[str, Any], job_id: int | None,
    ) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ops.vigilancia_evento
                    (source_id, en, resultado, huella_anterior, huella_nueva, detalle, job_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (source_id, en, resultado, huella_anterior, huella_nueva, Json(detalle), job_id),
            )

    def encolar(self, accion: Accion) -> tuple[int | None, bool]:
        return ops.encolar(
            self.conn, accion.comando, accion.args, origen=ORIGEN_CRON,
            solicitado_por=SOLICITADO_POR, prioridad=PRIORIDAD_CRON,
            dedupe_key=accion.dedupe_key,
        )

    def commit(self) -> None:
        self.conn.commit()


def aceptar(repo: Repo, source_id: str, ahora: datetime) -> bool:
    """Da por resuelta una revisión: lo observado pasa a ser la referencia.

    Es decisión humana (por eso `--aceptar` no está en la lista blanca del worker):
    la forma observada se vuelve la forma aceptada, la huella observada la ingerida
    y se cierra la revisión. Devuelve False si la fuente no tiene estado."""
    for fila in repo.filas(source_id):
        e = fila.estado
        if e is None or fila.source_id != source_id:
            continue
        e.forma = (e.huella_detalle or {}).get("forma_observada") or e.forma
        e.huella_ingerida = e.huella
        e.huella_encolada, e.job_id = None, None
        e.requiere_revision, e.motivo_revision = False, None
        e.errores_consecutivos, e.ultimo_error = 0, None
        e.ultimo_resultado = "baseline"
        e.ultima_comprobacion = ahora
        repo.guardar(e)
        repo.registrar_evento(
            source_id, en=ahora, resultado="baseline", huella_anterior=None,
            huella_nueva=e.huella, detalle={"motivo": "revisión aceptada a mano"}, job_id=None,
        )
        repo.commit()
        return True
    return False


# ══ Red: una sesión educada por dominio, con robots.txt ═══════════════════════


class RobotsProhibido(SinSoporte):  # noqa: N818 - es un resultado, no un fallo
    """`robots.txt` del dominio no permite esta URL a nuestro User-Agent."""


class SesionVigilante:
    """Reparte las peticiones del watcher: una `PoliteSession` por dominio (cada una con
    su rate-limit, en serie) y una comprobación de `robots.txt` por dominio, con caché
    en memoria. Ofrece `get` y `head` como `PoliteSession`, que es lo que ven los
    adaptadores."""

    def __init__(
        self,
        factoria: Callable[[], PoliteSession] = PoliteSession,
        *,
        respetar_robots: bool = True,
    ) -> None:
        self._factoria = factoria
        self._respetar_robots = respetar_robots
        self._sesiones: dict[str, PoliteSession] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self.peticiones = 0

    def _sesion(self, url: str) -> PoliteSession:
        host = urlsplit(url).netloc
        if host not in self._sesiones:
            self._sesiones[host] = self._factoria()
        return self._sesiones[host]

    def _robots_de(self, url: str, sesion: PoliteSession) -> RobotFileParser | None:
        partes = urlsplit(url)
        host = partes.netloc
        if host not in self._robots:
            robots_url = f"{partes.scheme}://{host}/robots.txt"
            try:
                self.peticiones += 1
                texto = sesion.get(robots_url).content.decode("utf-8", errors="replace")
                rp = RobotFileParser()
                rp.parse(texto.splitlines())
                self._robots[host] = rp
            except Exception:  # noqa: BLE001 - sin robots.txt legible, no se bloquea
                self._robots[host] = None
        return self._robots[host]

    def _comprobar(self, url: str, sesion: PoliteSession) -> None:
        if not self._respetar_robots:
            return
        rp = self._robots_de(url, sesion)
        if rp is not None and not rp.can_fetch(sesion.user_agent, url.split("?", 1)[0]):
            raise RobotsProhibido(f"robots.txt de {urlsplit(url).netloc} no permite {url}")

    def get(
        self, url: str, *, params: dict | None = None, headers: dict | None = None
    ) -> PoliteResponse:
        sesion = self._sesion(url)
        self._comprobar(url, sesion)
        self.peticiones += 1
        return sesion.get(url, params=params, headers=headers)

    def head(self, url: str, headers: dict | None = None) -> PoliteResponse:
        sesion = self._sesion(url)
        self._comprobar(url, sesion)
        self.peticiones += 1
        return sesion.head(url, headers=headers)


# ══ La pasada ═════════════════════════════════════════════════════════════════


@dataclass
class Informe:
    debidas: int = 0
    sondeadas: int = 0
    resultados: dict[str, int] = field(default_factory=dict)
    encolados: list[tuple[str, int | None]] = field(default_factory=list)
    diferidas: list[str] = field(default_factory=list)
    omitidas: list[str] = field(default_factory=list)

    def contar(self, resultado: str) -> None:
        self.resultados[resultado] = self.resultados.get(resultado, 0) + 1


def _catalogo_por_fuente(entradas: Sequence[CatalogEntry]) -> dict[str, list[CatalogEntry]]:
    por_fuente: dict[str, list[CatalogEntry]] = {}
    for e in entradas:
        por_fuente.setdefault(e.source_id, []).append(e)
    return por_fuente


def vigilar(
    repo: Repo,
    ahora: datetime,
    *,
    source: str | None = None,
    forzar: bool = False,
    dry_run: bool = False,
    sondear: bool = False,
    max_encolados: int = MAX_ENCOLADOS,
    max_sondas: int = MAX_SONDAS,
    sesion: Any = None,
    fuentes: Mapping[str, Any] | None = None,
    catalogo: Sequence[CatalogEntry] | None = None,
    out: Callable[[str], None] = print,
) -> Informe:
    """Una pasada del watcher.

    `dry_run` no escribe NADA (ni estado, ni historial, ni cola) y, sin `sondear`, no
    toca la red: dice qué fuentes tocan y por qué. Con `sondear` hace las lecturas
    y dice qué encolaría.
    """
    fuentes = fuentes_vigilables() if fuentes is None else fuentes
    informe = Informe()
    pendientes = debidas(repo.filas(source), ahora, forzar=forzar, fuentes=fuentes)
    informe.debidas = len(pendientes)
    if not pendientes:
        out("[watch] ninguna fuente toca comprobar")
        return informe

    if dry_run and not sondear:
        out(f"[watch] --dry-run: tocan {len(pendientes)} fuente(s)")
        for d in pendientes:
            proxima = f"{d.proxima:%Y-%m-%d %H:%M}" if d.proxima else "-"
            out(f"  {d.source_id}  método={d.fila.metodo}  próxima={proxima}  motivo={d.motivo}")
        return informe

    por_fuente = _catalogo_por_fuente(load_series_catalog() if catalogo is None else catalogo)
    sesion = SesionVigilante() if sesion is None else sesion
    presupuesto = max_encolados
    escribir = not dry_run

    for d in pendientes:
        fila = d.fila
        if informe.sondeadas >= max_sondas:
            informe.diferidas.append(fila.source_id)
            continue
        fuente = fuentes[fila.source_id]
        prev = fila.estado

        # 1. El job que encolé la vez anterior: ¿terminó?
        promovido = False
        if prev is not None and prev.job_id is not None:
            estado_job = repo.estado_job(prev.job_id)
            if estado_job in ESTADOS_JOB_VIVOS and prev.huella_encolada is not None:
                informe.omitidas.append(fila.source_id)
                out(f"[watch] {fila.source_id}: ingesta en curso (job {prev.job_id}), no se sondea")
                continue
            if estado_job not in ESTADOS_JOB_VIVOS:
                terminado = decidir_job_terminado(fila, estado_job or "", ahora)
                if terminado is not None:
                    informe.contar(terminado.resultado)
                    out(f"[watch] {fila.source_id}: error — la ingesta (job {prev.job_id}) "
                        f"terminó en {estado_job}")
                    if escribir:
                        repo.guardar(terminado.estado)
                        repo.registrar_evento(
                            fila.source_id, en=ahora, resultado=terminado.resultado,
                            huella_anterior=terminado.huella_previa,
                            huella_nueva=terminado.estado.huella, detalle=terminado.detalle,
                            job_id=prev.job_id,
                        )
                        repo.commit()
                    continue
                estado = replace(prev)
                promover(estado, estado_job)
                fila, promovido = replace(fila, estado=estado), True

        # 2. Sondeo (solo la red va dentro del try: un fallo de BD no es un fallo de la fuente).
        informe.sondeadas += 1
        nueva: Huella | None = None
        error: Exception | None = None
        if fila.metodo != "reingesta":
            try:
                nueva = fuente.huella(sesion, por_fuente.get(fila.source_id, []))
            except Exception as exc:  # noqa: BLE001 - un fallo de red no tumba la pasada
                error = exc
        if error is not None:
            decision = decidir_error(fila, ahora, error)
        else:
            decision = decidir(
                fila, nueva, ahora,
                ultimo_run=repo.ultimo_run(fila.source_id) if nueva is not None else None,
                tiene_capturas=repo.tiene_capturas(fila.source_id) if nueva is not None else True,
                forzar=forzar, puede_descubrir=hasattr(fuente, "descubrir"), promovido=promovido,
                puede_ingerir=not getattr(fuente, "solo_revision", False),
            )

        # 3. Tope de encolados: lo que no cabe espera a la siguiente pasada.
        decision = _ajustar_al_presupuesto(decision, fila, ahora, presupuesto)
        informe.contar(decision.resultado)
        out(f"[watch] {fila.source_id}: {decision.resultado} — {decision.texto}")

        # 4. Aplicar.
        job_ids: list[int | None] = []
        for accion in decision.acciones:
            if dry_run:
                out(f"    encolaría {accion.comando} {json.dumps(accion.args)}")
                informe.encolados.append((accion.comando, None))
                continue
            job_id, nuevo = repo.encolar(accion)
            job_ids.append(job_id)
            presupuesto -= 1 if nuevo else 0
            informe.encolados.append((f"{accion.comando}:{fila.source_id}", job_id))
            out(f"    {'encolado' if nuevo else 'ya encolado'} {accion.comando} → job {job_id}")
        if not escribir:
            continue
        if job_ids:
            decision.estado.job_id = next((j for j in job_ids if j is not None), None)
        if decision.diferida:
            informe.diferidas.append(fila.source_id)
        if decision.sin_cambio and fila.estado is not None:
            repo.marcar_sin_cambio(decision.estado)
        else:
            repo.guardar(decision.estado)
        if decision.evento:
            repo.registrar_evento(
                fila.source_id, en=ahora, resultado=decision.resultado,
                huella_anterior=decision.huella_previa, huella_nueva=decision.estado.huella,
                detalle=decision.detalle, job_id=decision.estado.job_id,
            )
        repo.commit()

    _resumen(informe, out)
    return informe


def _ajustar_al_presupuesto(
    decision: Decision, fila: Fila, ahora: datetime, presupuesto: int
) -> Decision:
    """Recorta las acciones al presupuesto de encolados que queda en la pasada.

    El `series-discover` es opcional y simplemente se omite. Un `series-ingest` que no
    cabe NO se pierde: se guarda lo observado pero la fuente queda vencida ya, y la
    próxima pasada vuelve a ver `nuevos_datos` y lo encola."""
    if len(decision.acciones) <= presupuesto:
        return decision
    prev = fila.estado or Estado(fila.source_id)
    if any(a.comando == "series-ingest" for a in decision.acciones):
        e = replace(
            decision.estado, proxima_comprobacion=ahora, huella_encolada=prev.huella_encolada
        )
        return replace(
            decision, estado=e, acciones=[], evento=False, diferida=True,
            texto="nuevos datos, pero se alcanzó el tope de encolados: "
                  "queda para la siguiente pasada",
        )
    return replace(decision, acciones=decision.acciones[:max(presupuesto, 0)])


def _resumen(informe: Informe, out: Callable[[str], None]) -> None:
    partes = ", ".join(f"{k}={v}" for k, v in sorted(informe.resultados.items())) or "nada"
    out(f"[watch] {informe.sondeadas} sondeada(s) de {informe.debidas} que tocaban: {partes}")
    if informe.diferidas:
        out(f"[watch] aplazadas a la siguiente pasada: {', '.join(informe.diferidas)}")


def ahora_utc() -> datetime:
    return datetime.now(UTC)
