"""La población de los asentamientos como serie del catálogo (fase 4, I5; IND-32).

`geo.asentamiento_poblacion` (130) guarda la población por año de cada asentamiento, que la app
servía por su propio camino (`/api/asentamientos`). Aquí se publica como una serie más del
indicador de población, al nivel del asentamiento: con su fuente, su edición, su licencia y su
procedencia, y por el camino de siempre (`pipeline.run_ingest`). La tabla no cambia: es el
origen, y la app de hoy la sigue leyendo hasta que los puntos lean el dato (D13).

QUÉ HACE CADA PIEZA
  * `AsentamientosPoblacionSource`, el adaptador: su «descarga» es la tabla de origen, leída en
    una consulta y serializada en un JSON estable (mismas filas, mismos bytes). Ese JSON es el
    snapshot: la procedencia de cada observación es su fila de ese documento (entidad, año,
    fuente). Lo demás —licencia, snapshot, run, admisión, entidades por lotes (ING-66),
    frecuencia— lo hace el pipeline. NO está en `indicadores.SOURCES` ni en
    `series_catalog.csv`: solo lo usa `asentamientos-publicar` (que crea la edición, comprueba y
    poda), nunca `series-ingest` ni el worker.
  * LA IDENTIDAD DE LA SERIE. Una serie por asentamiento, como el WDI o Maddison publican una
    por país, nombrada por el código VIGENTE de la entidad en el esquema de su nivel
    (`indicadores.nivel_esquema`; si tuviera varios, el primario y luego el menor: un orden
    fijo). Ese código es el `codigo_ine` y va al final del `serie_externa`
    (`P1082.wikidata:Q220`). El código del esquema `asentamiento` se acuña al crear la entidad y
    no cambia (una fusión lo pasa a `asentamiento_alias` de la superviviente); si aun así cambia
    o se cierra, lo publicado con el viejo deja de ser la serie de esa fila: es SOBRANTE (lo ven
    el simulacro, la comprobación y `--podar`) y la fila se publica con el nuevo (o va a no
    mapeables si ya no tiene ninguno). Simulacro, sobrantes y comprobación casan por (entidad,
    año, código), no por (entidad, año).
  * `asegurar_edicion`: el dataset y su edición (`indicadores.dataset`, `dataset_version`), que
    toda serie del catálogo tiene y sin los que ni `orden_fuentes` ni la cobertura del catálogo
    ven la fuente. Las demás fuentes los siembran en su migración; esta no tiene: se crean aquí,
    idempotentes, y nunca se reescriben si ya existen.
  * `diferencias`: lo que cambiaría (nuevas, corregidas, iguales, sobrantes) sin escribir nada.
  * `sobrantes` / `podar`: observaciones publicadas que ya no son la de una fila del origen.
    Ninguna pasada las borra sola (un origen a medias no puede vaciar el catálogo): se listan, y
    solo `--podar` las borra (y las series de esta publicación que se quedan vacías).
  * `comprobar`: después de publicar, lo publicado contra el origen.
  * La fusión de asentamientos (`load.fusionar_asentamientos`) no funde una entidad con datos
    propios en `observacion` (su FK no cascadea). Lo publicado aquí no es dato propio: es una
    copia de la tabla, que la fusión ya pasa a la superviviente. `entidades_con_datos_propios`
    le dice a la fusión cuáles tienen OTROS datos, y `borrar_de_absorbidas` quita lo publicado
    de las absorbidas antes de borrarlas, igual que la fusión hace con sus filas de
    `asentamiento_poblacion` (pasan a la superviviente y las de la absorbida se van con ella):
    la pasada siguiente lo publica en la superviviente.

Las constantes de dominio (fuente, nivel, recurso, la fila de catálogo y la edición) viven aquí.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import psycopg

from . import pipeline
from .asentamientos import FUENTE_WIKIDATA
from .net import PoliteResponse
from .pipeline import PUBLICAR, Admision, CatalogEntry

# ── Dominio ───────────────────────────────────────────────────────────────────

#: La fuente de las cifras (`geo.asentamiento_poblacion.fuente_id` y `raw.raw_sources`).
FUENTE = FUENTE_WIKIDATA
#: El recurso del proveedor: la propiedad «población» de Wikidata (con su P585, el año). Es el
#: `serie_externa` de la fila del catálogo; el de cada serie le añade el código del asentamiento.
RECURSO = "P1082"
#: El nivel del dato (`indicadores.nivel_esquema`, 172).
NIVEL = "asentamiento"
#: El documento del que «se descarga»: la propiedad que dice qué es cada cifra. Es también la
#: url de cada serie (la ficha de procedencia la enseña). El documento de la consulta SPARQL de
#: `ingest-asentamientos` es otro (otro `document_url`): este no es su respuesta, sino la tabla
#: que se cargó de ella.
URL = "https://www.wikidata.org/wiki/Property:P1082"
#: La tabla de origen, tal como se nombra en el documento.
ORIGEN = "geo.asentamiento_poblacion"


@dataclass(frozen=True)
class Edicion:
    """El dataset y la edición de la fuente (`indicadores.dataset`, `dataset_version`)."""

    dataset: str
    nombre: str
    proveedor: str
    descripcion: str
    #: Prioridad entre datasets del mismo indicador (1-5; 3 es el defecto de la tabla).
    prioridad: int
    #: Wikidata no publica ediciones: es un flujo continuo, como Eurostat o la API del INE.
    vintage: str


EDICION = Edicion(
    dataset=FUENTE,
    nombre="Wikidata: población de ciudades",
    proveedor="Wikimedia Foundation",
    descripcion=(
        "Población por año de ciudades actuales e históricas (P1082 con su P585) tal como la "
        "carga ingest-asentamientos en geo.asentamiento_poblacion: una cifra por lugar y año "
        "(de dos del mismo año, la mayor). La publica asentamientos-publicar al nivel del "
        "asentamiento."),
    prioridad=3,
    vintage="continuo",
)


#: La entrada de catálogo de la serie. No va en `series_catalog.csv`: todo lo de ese CSV lo
#: puede lanzar `series-ingest` (y la pantalla de procesos), y esta solo se publica con su
#: comando. Mismo indicador, unidad, frecuencia y expresión que las demás poblaciones totales
#: (lo comprueban los tests contra el CSV).
ENTRADA = CatalogEntry(
    source_id=FUENTE,
    serie_externa=RECURSO,
    indicador="poblacion",
    nombre="Población (Wikidata)",
    periodicidad="anual",
    unidad="personas",
    dimensiones="normalizacion=total",
    notes=("Población por año de cada asentamiento (P1082 con P585) tal como la carga "
           "ingest-asentamientos en geo.asentamiento_poblacion; la publica asentamientos-publicar"),
)

#: El comando que la publica (lo nombra el error de `series-ingest`).
COMANDO = "asentamientos-publicar"


def entrada_catalogo() -> CatalogEntry:
    return ENTRADA


def prefijo_series(entry: CatalogEntry) -> str:
    """El `serie_externa` de cada serie publicada empieza por esto."""
    return f"{entry.serie_externa}."


# ── El adaptador ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Fila:
    """Una fila del origen, con lo que la publica: el código de su entidad y su nombre."""

    codigo: str | None
    entidad_id: int
    nombre: str
    anyo: int
    valor: int


@dataclass(frozen=True)
class DatoAnual:
    anyo: int
    periodo_codigo: str
    periodo: str
    valor: float | None
    tipo_dato: str
    #: None: la pone el trigger de la 176 (`fecha_de_periodo`; Python no tiene años a. C.).
    fecha: Any


@dataclass
class SerieAsentamiento:
    cod: str
    nombre: str
    unidad: str
    nivel: str
    codigo_ine: str | None
    #: Vacía: la variante es la de las series sin metadata (el WDI, Eurostat).
    metadata: dict[str, str]
    datos: list[DatoAnual] = field(default_factory=list)


#: Las filas del origen de una fuente, con el código vigente de su entidad en el esquema del
#: nivel (el primario primero) y su nombre. Ordenadas: mismas filas, mismo documento.
FILAS_SQL = """
    SELECT k.codigo, ap.entidad_id, e.nombre, ap.anyo, ap.valor
      FROM geo.asentamiento_poblacion ap
      JOIN geo.entidad e ON e.id = ap.entidad_id
      LEFT JOIN LATERAL (
          SELECT c.codigo
            FROM geo.entidad_codigo c
            JOIN indicadores.nivel_esquema ne ON ne.nivel = %(nivel)s AND ne.esquema = c.esquema
           WHERE c.entidad_id = ap.entidad_id AND upper_inf(c.vigencia)
           ORDER BY c.primario DESC, c.codigo
           LIMIT 1) k ON true
     WHERE ap.fuente_id = %(fuente)s
     ORDER BY ap.entidad_id, ap.anyo
"""


def leer_filas(conn: psycopg.Connection, fuente: str = FUENTE, nivel: str = NIVEL) -> list[Fila]:
    with conn.cursor() as cur:
        cur.execute(FILAS_SQL, {"fuente": fuente, "nivel": nivel})
        return [Fila(*r) for r in cur.fetchall()]


def documento(filas: list[Fila], *, fuente: str = FUENTE, nivel: str = NIVEL) -> bytes:
    """El JSON estable del origen: lo que se guarda como snapshot y lo que se publica."""
    cuerpo = {
        "origen": ORIGEN,
        "fuente_id": fuente,
        "nivel": nivel,
        "columnas": ["codigo", "entidad_id", "nombre", "anyo", "valor"],
        "filas": [[f.codigo, f.entidad_id, f.nombre, f.anyo, f.valor] for f in filas],
    }
    return json.dumps(cuerpo, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def series_de(payload: dict, entry: CatalogEntry) -> list[SerieAsentamiento]:
    """Una serie por entidad, con una observación anual por fila (el año, tal cual: ya viene
    sin año 0 y con los años a. C. en negativo, que es la etiqueta de periodo del catálogo)."""
    nivel = payload["nivel"]
    por_entidad: dict[int, SerieAsentamiento] = {}
    for codigo, entidad_id, nombre, anyo, valor in payload["filas"]:
        s = por_entidad.get(entidad_id)
        if s is None:
            s = por_entidad[entidad_id] = SerieAsentamiento(
                # Sin código no hay serie que nombrar: `admitir` la manda a no mapeables con la
                # entidad en el identificador, para que se pueda buscar.
                cod=f"{prefijo_series(entry)}{codigo if codigo else f'entidad:id:{entidad_id}'}",
                nombre=f"{entry.nombre} · {nombre}",
                unidad=entry.unidad,
                nivel=nivel,
                codigo_ine=codigo,
                metadata={},
            )
        s.datos.append(DatoAnual(anyo=anyo, periodo_codigo="A", periodo=str(anyo),
                                 valor=float(valor), tipo_dato="", fecha=None))
    return list(por_entidad.values())


class AsentamientosPoblacionSource:
    """Adaptador de `pipeline.run_ingest` cuya «descarga» es `geo.asentamiento_poblacion`.

    La tabla se lee en `preparar_ctx`, con la conexión de la carga y antes de `fetch` (es el orden
    de `run_ingest`): una sola consulta, en la misma transacción que luego escribe. `fetch` solo
    serializa lo leído; sin `preparar_ctx` antes, falla.
    """

    source_id = FUENTE
    parser_version = "asentamiento-poblacion-1"
    mapping_version = "asentamiento-poblacion-1"
    agent_name = "publisher/asentamientos-publicar"
    blob_subdir = "asentamientos_publicar"
    content_type = "application/json"
    #: Un año que desaparece del origen NO se borra solo (ver `sobrantes`).
    poda_periodos = False

    def __init__(self) -> None:
        self._filas: list[Fila] | None = None

    def preparar_ctx(self, conn: psycopg.Connection) -> None:
        self._filas = leer_filas(conn, FUENTE, NIVEL)
        return None

    def fetch(self, session: Any, entry: CatalogEntry,
              opciones: dict[str, Any]) -> tuple[str, PoliteResponse, Any]:
        filas, self._filas = self._filas, None
        if filas is None:
            raise RuntimeError("fetch sin preparar_ctx: el origen se lee con la conexión de la "
                               "carga")
        if not filas:
            raise RuntimeError(f"{ORIGEN} no tiene filas de {FUENTE}: nada que publicar "
                               f"(¿falta ingest-asentamientos --fuente wikidata?)")
        contenido = documento(filas)
        # Sin HTTP: `status` None (raw_snapshots.http_status admite NULL, como una descarga manual).
        resp = PoliteResponse(url=URL, status=None, content=contenido,  # type: ignore[arg-type]
                              headers={"origen": ORIGEN, "filas": str(len(filas))})
        return URL, resp, json.loads(contenido)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[SerieAsentamiento]:
        return series_de(payload, entry)

    def admitir(self, serie: SerieAsentamiento, entry: CatalogEntry, ctx: Any) -> Admision:
        if not serie.codigo_ine:
            return Admision("no_mapeable", f"la entidad no tiene código vigente del esquema del "
                                           f"nivel {serie.nivel!r}")
        return PUBLICAR


# ── Una pasada a la vez y los runs que deja un corte ──────────────────────────

#: Candado de sesión (pg_advisory_lock) que serializa las pasadas: con él, un run de este
#: agente en `running` es de una pasada que ya no existe.
CANDADO = "datamaps_ingest.asentamientos_publicar"


def tomar_candado(conn: psycopg.Connection) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(hashtext(%s))", (CANDADO,))
        return bool(cur.fetchone()[0])


def soltar_candado(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_unlock(hashtext(%s))", (CANDADO,))


# ── Estadísticas al acabar ─────────────────────────────────────────────────────

#: Las tablas que una pasada llena. La primera publicación trae un nivel entero que el
#: planificador no conoce: sin ANALYZE, `/api/datos?nivel=asentamiento` y la pestaña «Dato» de un
#: asentamiento agotaban el statement_timeout (62 s → 503; con ANALYZE, 0,18 s; 2026-12-01).
TABLAS_ANALIZAR = ("indicadores.fuente_serie", "indicadores.observacion")

#: Lo que se espera al bloqueo de ANALYZE (un VACUUM en marcha lo tiene): mejor avisar que colgar.
ESPERA_ANALYZE = "30s"


def analizar(conn: psycopg.Connection) -> None:
    """ANALYZE de `TABLAS_ANALIZAR`, una por transacción (COMMIT tras cada una). No escribe filas
    ni bloquea lecturas ni escrituras; ~26 s las dos en el PC."""
    with conn.cursor() as cur:
        for tabla in TABLAS_ANALIZAR:
            cur.execute(f"SET LOCAL lock_timeout = '{ESPERA_ANALYZE}'")
            cur.execute(f"ANALYZE {tabla}")
            conn.commit()


def cerrar_runs_abandonados(conn: psycopg.Connection) -> int:
    """Los runs de este agente que se quedaron en `running` (una pasada cortada no llega a
    cerrarlos: la bitácora los escribe por su propia conexión) pasan a `failed`. Solo con el
    candado tomado. No hace commit."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE staging.normalization_runs
               SET status = 'failed', finished_at = now(),
                   decision_reason = 'abandonado: la pasada se cortó sin cerrarlo (lo cierra la '
                                     'siguiente asentamientos-publicar)'
             WHERE source_id = %s AND agent_name = %s AND status = 'running'
        """, (FUENTE, AsentamientosPoblacionSource.agent_name))
        return cur.rowcount


# ── La edición ────────────────────────────────────────────────────────────────


def asegurar_edicion(conn: psycopg.Connection, edicion: Edicion = EDICION,
                     fuente: str = FUENTE) -> dict[str, bool]:
    """Crea el dataset y la edición de la fuente si faltan. Nunca reescribe los que hay (los
    pueden haber cambiado a mano o una migración). No hace commit."""
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (codigo) DO NOTHING
        """, (edicion.dataset, edicion.nombre, edicion.proveedor, edicion.descripcion,
              edicion.prioridad))
        dataset = cur.rowcount == 1
        cur.execute("""
            INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, estado)
            SELECT %s, %s, %s, 'vigente'
             WHERE NOT EXISTS (SELECT 1 FROM indicadores.dataset_version WHERE source_id = %s)
            ON CONFLICT DO NOTHING
        """, (edicion.dataset, fuente, edicion.vintage, fuente))
        version = cur.rowcount == 1
    return {"dataset": dataset, "edicion": version}


# ── Lo que cambia, lo que sobra, lo publicado ─────────────────────────────────
#
# El origen y lo publicado se leen una vez cada uno (dos consultas sin cruces: ~45.000 filas cada
# una) y se cuadran en Python por (entidad, año). Así no depende de cómo estime el planificador
# un cruce entre los dos: con `left(serie_externa)` estimaba 2 series y recorría el origen entero
# por cada observación publicada (la segunda pasada pasó de 92 s a ~15 min en la ronda 2). Vale
# igual en el simulacro, que va en una transacción de solo lectura (sin tablas temporales).

#: Lo publicado de esta serie: las observaciones de sus series (fuente, prefijo y nivel), con lo
#: que la comprobación mira de cada una (su fecha y su entidad), calculado en la BD.
_PUBLICADAS = """
    SELECT o.id, o.serie_id, o.entidad_id, o.anyo, o.periodo, o.valor, o.codigo_ine,
           o.fecha IS NULL AS sin_fecha,
           (o.fecha IS DISTINCT FROM make_date(o.anyo, 1, 1) OR o.periodo <> o.anyo::text)
               AS fecha_mal,
           -- Resolver cada código cuesta: solo cuando lo pide la comprobación.
           CASE WHEN %(con_entidad)s THEN o.entidad_id IS DISTINCT FROM
                     indicadores.resolver_entidad(%(nivel)s, o.codigo_ine)
                ELSE false END AS otra_entidad
      FROM indicadores.observacion o
      JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     WHERE fs.source_id = %(fuente)s AND fs.nivel = %(nivel)s
       AND left(fs.serie_externa, length(%(prefijo)s)) = %(prefijo)s
       AND o.nivel = %(nivel)s
"""


def _params(entry: CatalogEntry) -> dict[str, str]:
    return {"fuente": FUENTE, "nivel": NIVEL, "prefijo": prefijo_series(entry)}


@dataclass(frozen=True)
class Publicada:
    id: int
    serie_id: int
    entidad_id: int
    anyo: int
    periodo: str
    valor: float | None
    codigo: str
    sin_fecha: bool
    fecha_mal: bool
    otra_entidad: bool


@dataclass
class Cuadre:
    """El origen contra lo publicado, observación a observación.

    Una publicada es la de su fila si el origen tiene ese (entidad, año) con ese mismo código
    vigente. Si no:
      * REEMPLAZADA: el origen tiene ese (entidad, año) con OTRO código vigente y la pasada ya lo
        ha publicado con él (ya está, con su valor de hoy, en la serie nueva). Se borra sola.
      * POR REEMPLAZAR: lo mismo, pero aún sin publicar con el código nuevo (lo que anuncia el
        simulacro: la pasada la reemplazará).
      * SOBRANTE de verdad: el origen ya no tiene ese (entidad, año), o lo tiene sin código vigente.
        Solo la borra `--podar`.
    """

    filas: int = 0
    entidades: int = 0
    anyo_min: int | None = None
    anyo_max: int | None = None
    anyo_cero: int = 0
    sin_codigo: int = 0
    nuevas: int = 0
    corregidas: int = 0
    iguales: int = 0
    publicadas: int = 0
    series: int = 0
    entidades_publicadas: int = 0
    pub_anyo_min: int | None = None
    pub_anyo_max: int | None = None
    pub_anyo_cero: int = 0
    sin_fecha: int = 0
    fecha_mal: int = 0
    otra_entidad: int = 0
    #: (entidad, año) con más de una observación publicada.
    duplicados: int = 0
    sobrantes: list[Publicada] = field(default_factory=list)
    reemplazadas: list[Publicada] = field(default_factory=list)
    por_reemplazar: list[Publicada] = field(default_factory=list)


def cuadrar(conn: psycopg.Connection, entry: CatalogEntry, *,
            con_entidad: bool = False) -> Cuadre:
    """`con_entidad`: comprobar además que la entidad de cada publicada es la de su código
    (`otra_entidad`; la usa `comprobar`)."""
    origen = leer_filas(conn, FUENTE, NIVEL)
    with conn.cursor() as cur:
        cur.execute(_PUBLICADAS, {**_params(entry), "con_entidad": con_entidad})
        pub = [Publicada(*r) for r in cur.fetchall()]
    c = Cuadre(filas=len(origen), entidades=len({f.entidad_id for f in origen}),
               publicadas=len(pub))
    if origen:
        c.anyo_min, c.anyo_max = min(f.anyo for f in origen), max(f.anyo for f in origen)
    c.anyo_cero = sum(f.anyo == 0 for f in origen)
    c.sin_codigo = sum(f.codigo is None for f in origen)
    por_fila = {(f.entidad_id, f.anyo): f for f in origen}
    publicada = {(p.entidad_id, p.anyo, p.codigo): p for p in pub}
    for f in origen:
        if f.codigo is None:
            continue
        p = publicada.get((f.entidad_id, f.anyo, f.codigo))
        if p is None:
            c.nuevas += 1
        elif p.valor != float(f.valor):
            c.corregidas += 1
        else:
            c.iguales += 1
    vistos: dict[tuple[int, int], int] = {}
    for p in pub:
        vistos[(p.entidad_id, p.anyo)] = vistos.get((p.entidad_id, p.anyo), 0) + 1
        f = por_fila.get((p.entidad_id, p.anyo))
        if f is not None and f.codigo == p.codigo:
            continue
        if f is not None and f.codigo is not None:
            ya = (f.entidad_id, f.anyo, f.codigo) in publicada
            (c.reemplazadas if ya else c.por_reemplazar).append(p)
        else:
            c.sobrantes.append(p)
    c.duplicados = sum(n > 1 for n in vistos.values())
    c.series = len({p.serie_id for p in pub})
    c.entidades_publicadas = len({p.entidad_id for p in pub})
    if pub:
        c.pub_anyo_min, c.pub_anyo_max = min(p.anyo for p in pub), max(p.anyo for p in pub)
    c.pub_anyo_cero = sum(p.anyo == 0 for p in pub)
    c.sin_fecha = sum(p.sin_fecha for p in pub)
    c.fecha_mal = sum(p.fecha_mal for p in pub)
    c.otra_entidad = sum(p.otra_entidad for p in pub)
    return c


@dataclass
class Diferencias:
    filas: int = 0
    entidades: int = 0
    anyo_min: int | None = None
    anyo_max: int | None = None
    anyo_cero: int = 0
    sin_codigo: int = 0
    nuevas: int = 0
    corregidas: int = 0
    iguales: int = 0
    #: Sobrantes de verdad (solo con --podar).
    sobrantes: int = 0
    #: Las que la pasada reemplazará con el código nuevo de su entidad (y borrará sola).
    por_reemplazar: int = 0
    edicion: bool = False


def diferencias(conn: psycopg.Connection, entry: CatalogEntry) -> Diferencias:
    """Lo que haría una pasada, sin escribir: filas del origen y, contra lo publicado, cuántas
    observaciones serían nuevas, cambiarían de valor, quedarían igual, se reemplazarían (código
    nuevo) o sobrarían. Las filas sin código del nivel no cuentan como nuevas (no se publican: van
    a no mapeables)."""
    c = cuadrar(conn, entry)
    with conn.cursor() as cur:
        cur.execute("SELECT EXISTS (SELECT 1 FROM indicadores.dataset_version"
                    " WHERE source_id = %s)", (FUENTE,))
        edicion = cur.fetchone()[0]
    return Diferencias(filas=c.filas, entidades=c.entidades, anyo_min=c.anyo_min,
                       anyo_max=c.anyo_max, anyo_cero=c.anyo_cero, sin_codigo=c.sin_codigo,
                       nuevas=c.nuevas, corregidas=c.corregidas, iguales=c.iguales,
                       sobrantes=len(c.sobrantes),
                       por_reemplazar=len(c.por_reemplazar) + len(c.reemplazadas),
                       edicion=edicion)


def _ejemplos(lista: list[Publicada], limite: int) -> list[tuple[str, str, float]]:
    return [(p.codigo, p.periodo, p.valor)
            for p in sorted(lista, key=lambda p: (p.codigo, p.periodo))[:limite]]


def sobrantes(conn: psycopg.Connection, entry: CatalogEntry,
              limite: int = pipeline.TOPE_CODIGOS) -> tuple[int, list[tuple[str, str, float]]]:
    """Los sobrantes de verdad: (cuántos, los primeros `limite` como (código, periodo, valor))."""
    c = cuadrar(conn, entry)
    return len(c.sobrantes), _ejemplos(c.sobrantes, limite)


def _borrar(conn: psycopg.Connection, entry: CatalogEntry, ids: list[int]) -> tuple[int, int]:
    """Borra esas observaciones y las series de esta publicación que se quedan sin ninguna."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM indicadores.observacion WHERE id = ANY(%s)", (ids,))
        obs = cur.rowcount
        cur.execute("""
            DELETE FROM indicadores.fuente_serie fs
             WHERE fs.source_id = %(fuente)s AND fs.nivel = %(nivel)s
               AND left(fs.serie_externa, length(%(prefijo)s)) = %(prefijo)s
               AND NOT EXISTS (SELECT 1 FROM indicadores.observacion o WHERE o.serie_id = fs.id)
        """, _params(entry))
        return obs, cur.rowcount


def podar(conn: psycopg.Connection, entry: CatalogEntry) -> tuple[int, int]:
    """Borra los sobrantes de verdad (y las series de esta publicación que se quedan vacías: la
    de un código que cambió, la de una absorbida). Devuelve (observaciones, series). No hace
    commit."""
    return _borrar(conn, entry, [p.id for p in cuadrar(conn, entry).sobrantes])


def quitar_reemplazadas(conn: psycopg.Connection, entry: CatalogEntry) -> tuple[int, int]:
    """Borra lo publicado con un código viejo cuyo (entidad, año) la pasada ya ha publicado con
    el código vigente: no se pierde ningún dato y no quedan dos series de la misma entidad. Lo
    hace cada pasada, sin --podar. Devuelve (observaciones, series). No hace commit."""
    return _borrar(conn, entry, [p.id for p in cuadrar(conn, entry).reemplazadas])


def sin_codigo(conn: psycopg.Connection,
               limite: int = pipeline.TOPE_CODIGOS) -> tuple[int, int, list[tuple[int, str]]]:
    """Asentamientos del origen sin código vigente del nivel (no se publican: no mapeables):
    (filas, entidades, los primeros `limite` como (entidad_id, nombre))."""
    sin = [f for f in leer_filas(conn, FUENTE, NIVEL) if f.codigo is None]
    nombres = sorted({(f.entidad_id, f.nombre) for f in sin})
    return len(sin), len(nombres), nombres[:limite]


@dataclass
class Comprobacion:
    publicadas: int
    origen: int
    #: Sobrantes de verdad (esperan a --podar; no hacen falsa la comprobación).
    sin_fila: int
    #: Reemplazadas por un código nuevo que siguen ahí (la pasada las borra: aquí, 0).
    reemplazadas: int
    #: (entidad, año) con más de una observación publicada: la app vería dos series.
    duplicados: int
    valor_distinto: int
    sin_publicar: int
    entidad_distinta: int
    sin_codigo: int
    sin_fecha: int
    fecha_mal: int
    anyo_cero: int
    series: int
    entidades: int
    anyo_min: int | None
    anyo_max: int | None

    @property
    def ok(self) -> bool:
        """Cada fila del origen publicada, bien, una sola vez. Los sobrantes de verdad no cuentan:
        se listan aparte y su borrado es una decisión (`--podar`). Una reemplazada que siga ahí
        es por fuerza un duplicado (su entidad y año ya están con el código nuevo)."""
        return (not self.duplicados and not self.valor_distinto
                and not self.sin_publicar and not self.entidad_distinta and not self.sin_fecha
                and not self.fecha_mal and not self.anyo_cero)


def comprobar(conn: psycopg.Connection, entry: CatalogEntry) -> Comprobacion:
    """Lo publicado contra el origen: una observación por fila (y una sola por entidad y año),
    con su valor, su entidad (la del código de su serie, que es la de la fila), su fecha (1 de
    enero del año) y sin año 0."""
    c = cuadrar(conn, entry, con_entidad=True)
    return Comprobacion(
        publicadas=c.publicadas, origen=c.filas, sin_fila=len(c.sobrantes),
        reemplazadas=len(c.reemplazadas) + len(c.por_reemplazar), duplicados=c.duplicados,
        valor_distinto=c.corregidas, sin_publicar=c.nuevas + c.sin_codigo,
        entidad_distinta=c.otra_entidad, sin_codigo=c.sin_codigo, sin_fecha=c.sin_fecha,
        fecha_mal=c.fecha_mal, anyo_cero=c.pub_anyo_cero, series=c.series,
        entidades=c.entidades_publicadas, anyo_min=c.pub_anyo_min, anyo_max=c.pub_anyo_max)


#: ¿Es la observación `o` (con su serie `fs`) de esta publicación? Una copia de la tabla de
#: origen, no un dato propio de la entidad.
_ES_PUBLICADA = """
    (fs.source_id = %(fuente)s AND fs.nivel = %(nivel)s
     AND left(fs.serie_externa, length(%(prefijo)s)) = %(prefijo)s)
"""


def entidades_con_datos_propios(cur: psycopg.Cursor, entidades: list[int]) -> set[int]:
    """Las de `entidades` con alguna observación que NO es de esta publicación: las que la
    fusión de asentamientos no puede borrar. Lo publicado aquí no cuenta: es una copia de
    `geo.asentamiento_poblacion`, que la fusión pasa a la superviviente."""
    cur.execute(f"""
        SELECT DISTINCT o.entidad_id
          FROM indicadores.observacion o
          JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
         WHERE o.entidad_id = ANY(%(entidades)s) AND NOT {_ES_PUBLICADA}
    """, {**_params(ENTRADA), "entidades": list(entidades)})
    return {r[0] for r in cur.fetchall()}


def borrar_de_absorbidas(cur: psycopg.Cursor, tabla_fusion: str = "tmp_fusion") -> int:
    """Antes de borrar las entidades absorbidas de una fusión (`tabla_fusion(origen, destino)`):
    sus observaciones de esta publicación (la FK de `observacion.entidad_id` no cascadea). La
    fusión pasa sus filas de `asentamiento_poblacion` a la superviviente (el año que ya tenga la
    superviviente se queda con el suyo) y las de la absorbida se van con ella: lo publicado sigue
    la misma suerte, y la siguiente `asentamientos-publicar` publica en la superviviente lo que
    le ha llegado. Solo lo de esta publicación: una absorbida con otros datos no llega aquí
    (`entidades_con_datos_propios`)."""
    entry = entrada_catalogo()
    cur.execute(f"""
        DELETE FROM indicadores.observacion o
         USING {tabla_fusion} m, indicadores.fuente_serie fs
         WHERE o.entidad_id = m.origen AND fs.id = o.serie_id
           AND fs.source_id = %(fuente)s AND fs.nivel = %(nivel)s
           AND left(fs.serie_externa, length(%(prefijo)s)) = %(prefijo)s
    """, _params(entry))
    return cur.rowcount
