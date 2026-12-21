"""Fuentes de fronteras históricas con interpretación propia (migración 160).

Cliopatria, Historical Basemaps, CShapes 2.0 y ChronoAtlas entran por aquí: un adaptador en
`sources/<fuente>.py` dice cómo se captura y se lee cada una (puro, sin BD), y este módulo
hace lo que es igual para todas: versión fijada, raw lake, geometría, carga idempotente,
informe de rechazos y casamiento de identidad.

LAS REGLAS QUE ESTE MÓDULO IMPONE (por qué, en la cabecera de la 160):

1. Todo lo de una fuente cuelga de afirmaciones de SU interpretación, nunca de la de defecto.
2. Cada fuente crea SUS unidades (`hist.polity`) y SUS territorios. Nada se escribe sobre una
   polity de OHM. La identidad entre fuentes es `hist.equivalencia`, con su evidencia.
3. Una fuente no usa los esquemas de código `wikidata`, `ohm_relation` ni `iso_*`: los lee
   `hist-ohm-sync` para decidir qué funde. El QID que declara va en `wikidata_fuente`.
4. Nunca se funde nada: la duda va a `staging.hist_identidad_propuesta`, para una persona.
5. Una versión que no coincide con `catalogs/hist_fuentes_versiones.csv` no se ingiere: lo
   comprueba `ejecuta`, aunque el adaptador también lo haga (`exige_sha256`).
6. Una carga que se llevaría por delante la capa no se confirma (`FrenoDeSeguridad`): lote vacío,
   o demasiados rechazos o borrados. `--permitir-borrado` lo salta, y solo desde la terminal.
7. Dos cargas de la misma fuente no se solapan: cerrojo por fuente al empezar la transacción.
8. Una equivalencia vale para el tramo en que unidad, destino y evidencia coinciden, nunca para
   toda la vida de la unidad. Las decisiones humanas firmes están en
   `catalogs/hist_identidad_revisada.csv`, por referencias estables y no por uuid.

La geometría se repara con shapely, en este proceso. `ST_MakeValid` de PostGIS 3.4 en alpine
ha dado un segmentation fault que se lleva la conexión entera (`docs/ingesta-ohm.md`); una
excepción de shapely, en cambio, solo rechaza su fila.

QUÉ TIENE QUE DAR UN ADAPTADOR (`sources/<fuente>.py`, sin BD):

  FUENTE: Fuente
  capturar(session, archivo, extra=()) -> Captura
      `contenido` y `sha256` tienen que cuadrar. Cada fichero de esta fuente en
      `hist_fuentes_versiones.csv` tiene que venir, como `contenido` o como un `Anexo` en
      `Captura.extra` (lo comprueba `ejecuta`). Los anexos van al raw lake con su URL y extensión.
  normaliza(captura) -> Lote
      `_valida_lote` aborta antes de escribir: fechas de `fechas.fecha_pg` y vigencias no vacías,
      `certainty`, `boundary_kind`, `confidence` y `evidence_kind` de `hist.vocab`, un locator por
      linde, `src_ref` con el prefijo de la fuente. Lo que no se puede cargar va al informe.
  carga_extra(cur, fuente, lote, afirmaciones, claves, contadores)   (opcional)
      Lo propio de la fuente, en la misma transacción, con `afirmaciones.de(locator, ...)`.
"""
from __future__ import annotations

import csv
import hashlib
import importlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

import psycopg
import shapely
from psycopg.types.json import Json
from shapely import wkb
from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.geometry.base import BaseGeometry

from .fechas import ultimo_dia
from .hist_ohm import InterpretacionAjenaError
from .ohm import normaliza_nombre
from .pipeline import Huella, hash_huella, read_source_license, registrar_descarga

#: La misma rejilla que OHM (`ohm.ensambla`): 1e-7°.
REJILLA = 1e-7
#: Solape mínimo para casar por nombre y vigencia: el de `ohm.agrupa`.
IOU_NOMBRE = 0.3
#: Por debajo de esto, una evidencia de identidad se contradice con el mapa: va a revisión.
IOU_CONTRADICE = 0.02
#: Por nombre, parte de la vigencia de la UNIDAD que tiene que coincidir con el destino; lo que
#: no llega va a `casamiento_dudoso`. Medido el 2026-11-04 con los 416 pares de mismo nombre y
#: vigencias solapadas entre las unidades de Cliopatria y las polities de OHM: por debajo del
#: 30 % casi todos son un error (Romania 1990-2025 con la de 1965-1991, el Kingdom of France de
#: 990-1792 con cada uno de sus tramos de OHM), y entre el 30 y el 60 % apenas hay pares (16 hasta
#: el 50 %, 9 hasta el 60 %). El 50 % cae en ese valle y sigue separando Hungary 1947-2025 de la
#: de 1989, o Syria 1973-2025 de la polity que empieza en 2024.
FRACCION_VIGENCIA_NOMBRE = 0.5
#: Pares de lindes que se miden por cada (unidad, destino), de más a menos días en común. En
#: Cliopatria una unidad tiene 4 lindes de mediana, 18 en el percentil 90 y 66 en el 99 (máximo
#: 132), y las de un destino se suceden en el tiempo, así que casi nunca se llega: el tope solo
#: evita que una unidad con cien tramos multiplique el coste, y lo que deja fuera es lo que menos
#: pesa en la media.
TOPE_PARES_IOU = 64
#: Un tramo abierto cuenta hasta aquí. Una fecha fija y no la de hoy: el mismo contenido tiene
#: que dar lo mismo otro día, o una recarga sin cambios acabaría viendo un IoU distinto.
HORIZONTE_ABIERTO = date(2030, 1, 1)
#: El freno de seguridad salta si se borra más de esta parte de lo que había, o si la BD rechaza
#: más de esta parte de lo que llega. Una versión nueva cambia lindes, no las tira, y la
#: geometría ya llega reparada: un rechazo es raro.
UMBRAL_BORRADO = 0.2
UMBRAL_RECHAZO = 0.05
#: Por debajo de este número de filas el freno solo salta si no queda nada de lo que había: una
#: fuente pequeña pierde el 20 % con cualquier cosa.
UMBRAL_MINIMO_FRENO = 20
#: Esquemas que una fuente con interpretación propia no puede usar.
ESQUEMAS_PROHIBIDOS = frozenset(
    {"wikidata", "ohm_relation", "superseded_by", "iso_3166_1_alpha2", "iso_3166_1_alpha3",
     "iso_3166_3", "hist_polity", "hist_territory"}
)
#: Prefijos de `src_ref` que tienen dueño: `hist-ohm-sync` y `hist-lindes-load`.
SRC_REF_PROHIBIDOS = ("ohm_relation:", "ohm:relation/", "editorial:")
#: Motivos estándar del informe. Un adaptador puede añadir los suyos.
MOTIVO_GEOM_VACIA = "geometria_vacia_tras_reparar"
MOTIVO_GEOM_ROTA = "geometria_irreparable"
MOTIVO_GEOM_BD = "geometria_rechazada_por_la_bd"
#: Los vocabularios de `hist.vocab` que ninguna restricción de la BD comprueba: un valor mal
#: escrito entraría sin más. `test_los_vocabularios_son_los_de_la_bd` los mantiene al día.
CERTEZAS = frozenset({"exact", "approximate", "schematic", "unknown"})
TIPOS_LINDE = frozenset({"linear", "frontier_zone"})
PRECISIONES = frozenset({"day", "month", "year", "decade", "century", "unknown"})
CONFIANZAS = frozenset({"certain", "probable", "possible", "doubtful"})
EVIDENCIAS = frozenset({"known", "reconstructed", "estimated", "interpretation", "contested"})
#: Los CHECK de `hist.equivalencia` y de `staging.hist_identidad_propuesta`.
RELACIONES_IDENTIDAD = frozenset({"misma", "parte_de", "contiene", "dependencia_de", "solapa"})
#: Lo que puede traer un adaptador. `nombre_vigencia_iou` lo decide esta tubería y
#: `revision_humana` solo sale del catálogo: una fuente no firma por una persona.
METODOS_EVIDENCIA = frozenset({"qid_verificado", "cruce_chronoatlas"})
TIPOS_PROPUESTA = frozenset({"fusion", "conflicto", "qid_sospechoso", "casamiento_dudoso",
                             "cruce_contradictorio"})
#: `EvidenciaIdentidad.destino`: las referencias que sobreviven a una fusión o una reingesta.
RE_DESTINO = re.compile(r"wikidata:Q[1-9]\d*|ohm_relation:[1-9]\d*")
#: Los locators de las afirmaciones comunes de cada fuente («<source_id>: unidades»...).
LOCATORES_PROPIOS = ("unidades", "relaciones", "identidad", "identidad revisada")

_CATALOGOS = Path(__file__).resolve().parent.parent / "catalogs"
_CSV_VERSIONES = _CATALOGOS / "hist_fuentes_versiones.csv"
_CSV_IDENTIDAD = _CATALOGOS / "hist_identidad_revisada.csv"


class SinMigracionError(RuntimeError):
    """La BD no tiene la migración 160."""


class VersionNoFijada(RuntimeError):  # noqa: N818 - es una decisión, no un fallo de programa
    """Lo capturado no coincide con la versión fijada: requiere revisión humana."""


class FrenoDeSeguridad(RuntimeError):  # noqa: N818 - es una decisión, no un fallo de programa
    """La carga se llevaría por delante la capa: se deshace y lo decide una persona."""

    def __init__(self, motivo: str, contadores: Mapping[str, int] | None = None) -> None:
        super().__init__(motivo)
        #: Lo que habría pasado, para que el comando lo pueda enseñar.
        self.contadores: Counter = Counter(contadores or {})


# ── Versión fijada ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Pin:
    source_id: str
    version: str
    ref: str
    url: str
    fichero: str
    sha256: str
    bytes: int | None
    revisado: str
    nota: str


def pines(path: Path | None = None) -> list[Pin]:
    with (path or _CSV_VERSIONES).open(newline="", encoding="utf-8") as fh:
        return [
            Pin(r["source_id"], r["version"], r["ref"], r["url"], r["fichero"], r["sha256"],
                int(r["bytes"]) if r["bytes"] else None, r["revisado"], r["nota"])
            for r in csv.DictReader(fh)
        ]


def pin(source_id: str, fichero: str | None = None, *, path: Path | None = None) -> Pin:
    """La versión fijada de una fuente (la primera fila, o la de ese fichero)."""
    for p in pines(path):
        if p.source_id == source_id and (fichero is None or p.fichero == fichero):
            return p
    raise VersionNoFijada(f"{source_id}: sin versión fijada en hist_fuentes_versiones.csv"
                          + (f" para {fichero}" if fichero else ""))


def sha256(contenido: bytes) -> str:
    return hashlib.sha256(contenido).hexdigest()


def exige_sha256(contenido: bytes, p: Pin) -> str:
    """Un cambio de checksum nunca se ingiere solo. Devuelve el sha256 si coincide."""
    real = sha256(contenido)
    if real != p.sha256:
        raise VersionNoFijada(
            f"{p.source_id}: {p.fichero} tiene sha256 {real} y la versión fijada ({p.version}) "
            f"espera {p.sha256}. No se ingiere: revisa qué ha cambiado (licencia incluida) y "
            f"actualiza catalogs/hist_fuentes_versiones.csv en una PR."
        )
    return real


# ── Lo que produce un adaptador (todo puro) ───────────────────────────────────


@dataclass(frozen=True)
class Vigencia:
    """Los cuatro puntos de `hist.*`, en texto de Postgres (`fechas.fecha_pg`). Final EXCLUSIVO."""

    start_earliest: str | None
    start_latest: str | None
    end_earliest: str | None
    end_latest: str | None
    precision: str = "year"

    def puntos(self) -> tuple[str | None, str | None, str | None, str | None]:
        return (self.start_earliest, self.start_latest, self.end_earliest, self.end_latest)


@dataclass(frozen=True)
class Nombre:
    texto: str
    lang: str | None = "en"
    kind: str = "common"
    primario: bool = False


@dataclass(frozen=True)
class Codigo:
    scheme: str
    code: str
    primario: bool = False
    nota: str = ""


@dataclass
class Unidad:
    """Una entidad TAL COMO LA DEFINE la fuente: una polity propia con su territorio."""

    clave: str                 # el código primario de su esquema principal
    nombres: list[Nombre]
    vigencia: Vigencia
    kind: str = "state"
    codigos: list[Codigo] = field(default_factory=list)
    nota: str = ""


@dataclass
class Linde:
    unidad: str                # Unidad.clave
    src_ref: str               # estable entre cargas de la misma versión
    locator: str               # dónde está en la fuente, legible (va en la afirmación)
    geom: bytes                # EWKB de `normaliza_geometria`
    vigencia: Vigencia
    certainty: str = "approximate"
    boundary_kind: str = "linear"
    confidence: str = "probable"
    evidence_kind: str = "known"
    nota: str = ""


@dataclass
class FilaInforme:
    locator: str
    estado: str                # cargada | rechazada | omitida
    motivo: str = ""
    nombre: str | None = None
    unidad: str | None = None
    start_earliest: str | None = None
    end_latest: str | None = None
    detalle: dict[str, Any] = field(default_factory=dict)


@dataclass
class Relacion:
    sujeto: str                # Unidad.clave
    objeto: str                # Unidad.clave
    tipo: str                  # clave de hist.vocab relation_type
    src_ref: str
    vigencia: Vigencia
    attrs: dict[str, Any] = field(default_factory=dict)
    nota: str = ""


@dataclass
class EvidenciaIdentidad:
    """Una razón para creer que una unidad es (o se relaciona con) una polity por defecto.

    `destino` es `wikidata:Q…` u `ohm_relation:N`. Quien la produce responde de haberla
    verificado: un QID crudo de la fuente no es evidencia.
    """

    unidad: str
    destino: str
    metodo: str                # qid_verificado | cruce_chronoatlas
    texto: str
    relacion: str = "misma"
    licencia: str = "CC0-1.0"
    vigencia: Vigencia | None = None
    confidence: str = "probable"


@dataclass
class Propuesta:
    """Algo que el adaptador ya sabe que debe mirar una persona (p. ej. un QID sospechoso).

    `candidatos`: `wikidata:Q…` u `ohm_relation:N` (también vale `Q…`), o el uuid de una polity
    por defecto. Se guardan con su referencia estable y su uuid resuelto (`_candidatos_estables`).
    `licencia`: la de lo que sostiene la duda. Vacía, la de la fuente: una duda sacada de CShapes
    es CC BY-NC-SA.
    """

    unidad: str
    tipo: str
    motivo: str
    candidatos: list[str] = field(default_factory=list)
    evidencia: dict[str, Any] = field(default_factory=dict)
    licencia: str = ""


@dataclass
class Lote:
    """El resultado de leer una versión de una fuente. Sin BD ni red: testeable con un fixture."""

    unidades: list[Unidad] = field(default_factory=list)
    lindes: list[Linde] = field(default_factory=list)
    relaciones: list[Relacion] = field(default_factory=list)
    informe: list[FilaInforme] = field(default_factory=list)
    identidad: list[EvidenciaIdentidad] = field(default_factory=list)
    propuestas: list[Propuesta] = field(default_factory=list)
    #: Lo que se guarda en hist.interpretacion_fuente.version_ref.
    version_ref: dict[str, Any] = field(default_factory=dict)
    version: str = ""
    #: Si la versión cargada cambia el texto que se enseña.
    atribucion: str | None = None
    #: El aviso que acompaña a la atribución, si la versión cargada lo cambia (la cita larga, lo
    #: modificado): la atribución es el rótulo que cabe sobre el mapa.
    aviso: str | None = None
    #: Contadores propios del adaptador, para el informe del comando.
    contadores: Counter = field(default_factory=Counter)
    #: Datos que solo entiende el adaptador (`carga_extra`).
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Fuente:
    """La ficha de una fuente: lo que necesita hist.source y la carga."""

    source_id: str
    interpretacion: str
    titulo: str
    autor: str
    url: str
    licencia_spdx: str
    atribucion: str
    esquema: str               # el esquema de código de `Unidad.clave`
    prefijo_src: str           # con qué empieza el src_ref de sus lindes
    nota: str = ""
    published_year: int | None = None
    #: Casar por nombre + vigencia + IoU (como ohm.agrupa) lo que no tenga otra evidencia.
    casa_por_nombre: bool = True


@dataclass(frozen=True)
class Anexo:
    """Otro fichero de la misma captura. Va al raw lake con su propia URL y su extensión."""

    contenido: bytes
    url: str
    content_type: str
    extension: str
    http_status: int | None = None


@dataclass
class Captura:
    """Los bytes de una versión, verificados, y de dónde salieron."""

    contenido: bytes
    url: str
    content_type: str
    extension: str
    sha256: str
    http_status: int | None = None
    #: Otros ficheros de la misma captura, por nombre (el paquete R de CShapes). Sin esto, lo que
    #: venga en ellos se ingeriría sin snapshot y esa carga no se podría reconstruir.
    extra: dict[str, Anexo] = field(default_factory=dict)


class Adaptador(Protocol):
    FUENTE: Fuente

    def capturar(self, session: Any, archivo: Path | None,
                 extra: Sequence[Path] = ()) -> Captura: ...

    def normaliza(self, captura: Captura) -> Lote: ...


#: Fuente → módulo de su adaptador. El comando `hist-<corto>-sync` sale de aquí.
ADAPTADORES: dict[str, str] = {
    "cliopatria": "datamaps_ingest.sources.cliopatria",
    "historical_basemaps": "datamaps_ingest.sources.historical_basemaps",
    "cshapes_2_0": "datamaps_ingest.sources.cshapes",
    "chronoatlas": "datamaps_ingest.sources.chronoatlas",
}


def adaptador(source_id: str) -> Adaptador:
    return importlib.import_module(ADAPTADORES[source_id])  # type: ignore[return-value]


# ── Geometría ─────────────────────────────────────────────────────────────────


def _valida(g: BaseGeometry) -> BaseGeometry:
    # `structure` y no `linework`, el método por defecto: con `linework` el solape entre dos
    # partes de un MultiPolygon queda como un agujero (dos cajas de 4 que se pisan en 1 dan 6,
    # no 7) y el territorio pierde justo lo que las dos partes afirman.
    return shapely.make_valid(g, method="structure", keep_collapsed=False)


def _poligonos(g: BaseGeometry) -> list[Polygon]:
    """Las superficies de una geometría. Las líneas y los puntos sueltos no son una linde."""
    partes: list[Polygon] = []
    pila: list[BaseGeometry] = [g]
    while pila:
        x = pila.pop()
        if isinstance(x, Polygon):
            if not x.is_empty and x.area > 0:
                partes.append(x)
        elif hasattr(x, "geoms"):
            pila.extend(x.geoms)
    # Ordenadas: la misma entrada da siempre los mismos bytes, y de eso vive la idempotencia.
    return sorted(partes, key=lambda p: p.bounds)


def _repara(g: BaseGeometry) -> MultiPolygon | None:
    """Válida, en la rejilla, y MultiPolygon. `None` si no queda ninguna superficie."""
    if g.is_empty:
        return None
    # Sin Z ni M: `geometry(MultiPolygon, 4326)` no los admite.
    g = shapely.force_2d(g)
    if not g.is_valid:
        g = _valida(g)
    # La rejilla puede volver a colapsar anillos: `set_precision` deja el resultado válido.
    g = shapely.set_precision(g, REJILLA)
    if g.is_empty:
        return None
    if not g.is_valid:
        g = _valida(g)
    partes = _poligonos(g)
    if not partes:
        return None
    m = MultiPolygon(partes)
    if m.is_valid:
        return m
    # Una GeometryCollection es «válida» aunque sus polígonos se pisen o compartan arista,
    # pero como MultiPolygon no lo sería. La unión mete vértices fuera de la rejilla.
    partes = _poligonos(shapely.set_precision(shapely.union_all(partes), REJILLA))
    if not partes:
        return None
    m = MultiPolygon(partes)
    if not m.is_valid:
        raise ValueError("no queda válida tras unir sus partes")
    return m


def normaliza_geometria(geojson: Mapping[str, Any] | None) -> tuple[bytes | None, str]:
    """De una geometría GeoJSON a EWKB (SRID 4326) lista para cargar.

    Devuelve `(ewkb, "")`, o `(None, motivo)` si no se puede cargar: esa fila va al informe.
    Una excepción de GEOS es un rechazo, no una caída de la carga.
    """
    if not geojson or not (geojson.get("coordinates") or geojson.get("geometries")):
        return None, MOTIVO_GEOM_VACIA
    try:
        m = _repara(shape(geojson))
        if m is None:
            return None, MOTIVO_GEOM_VACIA
        minx, miny, maxx, maxy = m.bounds
        if minx < -180.0001 or maxx > 180.0001 or miny < -90.0001 or maxy > 90.0001:
            return None, MOTIVO_GEOM_ROTA + ": fuera de EPSG:4326"
        return shapely.to_wkb(shapely.set_srid(m, 4326), include_srid=True), ""
    except Exception as exc:  # shapely/GEOS: cualquier fallo rechaza solo esta fila
        return None, f"{MOTIVO_GEOM_ROTA}: {exc}"[:200]


def une_geometrias(partes: Iterable[bytes]) -> bytes | None:
    """Une varias geometrías de una misma unidad en una sola linde (Fiji son 35 features).

    `None` si no queda superficie o GEOS no puede: como en `normaliza_geometria`, un fallo de
    GEOS rechaza esa fila y no se lleva la carga.
    """
    gs = [wkb.loads(p) for p in partes]
    if not gs:
        return None
    if len(gs) == 1:
        return shapely.to_wkb(shapely.set_srid(gs[0], 4326), include_srid=True)
    try:
        m = _repara(shapely.union_all(gs))
    except Exception:  # shapely/GEOS
        return None
    return None if m is None else shapely.to_wkb(shapely.set_srid(m, 4326), include_srid=True)


def extension_hex(ewkb: bytes) -> str:
    """El rectángulo que envuelve una geometría, para el informe."""
    g = wkb.loads(ewkb)
    return shapely.to_wkb(shapely.set_srid(shapely.box(*g.bounds), 4326), include_srid=True,
                          hex=True)


# ── Carga ─────────────────────────────────────────────────────────────────────


def _exige_migracion(cur) -> None:
    cur.execute("SELECT to_regclass('hist.interpretacion_fuente') IS NOT NULL")
    if not cur.fetchone()[0]:
        raise SinMigracionError("Falta la migración 160: ejecuta `migrate up`.")


_RE_FECHA = re.compile(r"(\d{4})-(\d{2})-(\d{2})( BC)?")


def orden_fecha(texto: str) -> tuple[int, int, int]:
    """(año astronómico, mes, día) de una fecha en texto de Postgres, para compararla.

    Lanza `ValueError` si Postgres no la admitiría. Sin esto, una fecha rota de un adaptador
    llegaba hasta el INSERT y parecía una geometría rechazada.
    """
    m = _RE_FECHA.fullmatch(texto)
    if m is None:
        raise ValueError(f"fecha {texto!r}: se espera 'YYYY-MM-DD' o 'YYYY-MM-DD BC'")
    anio, mes, dia, ac = int(m[1]), int(m[2]), int(m[3]), m[4]
    if anio == 0:
        raise ValueError(f"fecha {texto!r}: no hay año 0000 (`fecha_pg` recibe año astronómico)")
    if ac and anio > 4713:
        raise ValueError(f"fecha {texto!r}: `date` no llega antes del 4713 a. C.: va al informe")
    astronomico = 1 - anio if ac else anio
    if not 1 <= mes <= 12 or not 1 <= dia <= ultimo_dia(astronomico, mes):
        raise ValueError(f"fecha {texto!r}: ese día no existe")
    return astronomico, mes, dia


def _valida_vigencia(v: Vigencia) -> None:
    """Sus puntos, y que no salga un rango vacío: esa fila nunca se pintaría, y sin decirlo."""
    ini, ini_tarde, fin_pronto, fin = (None if t is None else orden_fecha(t) for t in v.puntos())
    if v.precision not in PRECISIONES:
        raise ValueError(f"precision {v.precision!r}")
    if ini and ini_tarde and ini > ini_tarde:
        raise ValueError(f"start_earliest posterior a start_latest: {v.puntos()}")
    if fin_pronto and fin and fin_pronto > fin:
        raise ValueError(f"end_earliest posterior a end_latest: {v.puntos()}")
    if ini and fin and ini >= fin:
        raise ValueError(f"vigencia vacía o al revés (el final es exclusivo): {v.puntos()}")


def _valida_lote(f: Fuente, lote: Lote) -> None:
    """Lo que rompería las reglas de la 160. Es un fallo del adaptador: aborta antes de escribir."""
    if f.esquema in ESQUEMAS_PROHIBIDOS:
        raise ValueError(f"{f.source_id}: el esquema principal {f.esquema} está reservado")
    claves = [u.clave for u in lote.unidades]
    repetidas = [k for k, n in Counter(claves).items() if n > 1]
    if repetidas:
        raise ValueError(f"{f.source_id}: unidades repetidas: {repetidas[:5]}")
    conocidas = set(claves)

    def vigencia(v: Vigencia, que: str) -> None:
        try:
            _valida_vigencia(v)
        except ValueError as exc:
            raise ValueError(f"{f.source_id}: {que}: {exc}") from exc

    for u in lote.unidades:
        _nombres_deseados(u)  # una unidad sin nombre revienta aquí, antes de escribir nada
        vigencia(u.vigencia, f"unidad {u.clave!r}")
        for c in u.codigos:
            if c.scheme in ESQUEMAS_PROHIBIDOS:
                raise ValueError(f"{f.source_id}: {u.clave} usa el esquema reservado {c.scheme}")
    refs = [x.src_ref for x in lote.lindes]
    repetidas = [k for k, n in Counter(refs).items() if n > 1]
    if repetidas:
        raise ValueError(f"{f.source_id}: src_ref repetidos: {repetidas[:5]}")
    # Una afirmación por linde. Compartida, rechazar una linde se llevaba la afirmación de la otra
    # y el informe la daba por rechazada a ella también. HBM une sus features por unidad e
    # instantánea antes de llegar aquí, así que cada linde es una fila de la fuente.
    locs = [x.locator for x in lote.lindes]
    repetidas = [k for k, n in Counter(locs).items() if n > 1]
    if repetidas:
        raise ValueError(f"{f.source_id}: locators repetidos en las lindes: {repetidas[:5]}")
    propios = {f"{f.source_id}: {x}" for x in LOCATORES_PROPIOS}
    for x in lote.lindes:
        if x.unidad not in conocidas:
            raise ValueError(f"{f.source_id}: linde {x.src_ref} sin unidad {x.unidad!r}")
        if x.src_ref.startswith(SRC_REF_PROHIBIDOS) or not x.src_ref.startswith(f.prefijo_src):
            raise ValueError(f"{f.source_id}: src_ref {x.src_ref!r} no empieza por "
                             f"{f.prefijo_src!r} o usa un prefijo reservado")
        if not x.locator.strip() or x.locator in propios:
            raise ValueError(f"{f.source_id}: linde {x.src_ref} con locator {x.locator!r} vacío o "
                             "reservado")
        vigencia(x.vigencia, f"linde {x.src_ref}")
        for valor, permitidos, campo in ((x.certainty, CERTEZAS, "certainty"),
                                         (x.boundary_kind, TIPOS_LINDE, "boundary_kind"),
                                         (x.confidence, CONFIANZAS, "confidence"),
                                         (x.evidence_kind, EVIDENCIAS, "evidence_kind")):
            if valor not in permitidos:
                raise ValueError(f"{f.source_id}: linde {x.src_ref} con {campo} {valor!r}")
    # Repetidos, el segundo pisaría al primero en cada carga: nunca habría «sin cambios».
    refs = [r.src_ref for r in lote.relaciones]
    repetidas = [k for k, n in Counter(refs).items() if n > 1]
    if repetidas:
        raise ValueError(f"{f.source_id}: relaciones con src_ref repetido: {repetidas[:5]}")
    for r in lote.relaciones:
        if r.sujeto not in conocidas or r.objeto not in conocidas:
            raise ValueError(f"{f.source_id}: relación {r.src_ref} con una unidad desconocida")
        if r.src_ref.startswith(SRC_REF_PROHIBIDOS):
            raise ValueError(f"{f.source_id}: relación con src_ref reservado: {r.src_ref!r}")
        vigencia(r.vigencia, f"relación {r.src_ref}")
    locs = [i.locator for i in lote.informe]
    repetidas = [k for k, n in Counter(locs).items() if n > 1]
    if repetidas:
        raise ValueError(f"{f.source_id}: locators repetidos en el informe: {repetidas[:5]}")
    for i in lote.informe:
        if i.estado not in ("cargada", "rechazada", "omitida") or (
                i.estado != "cargada" and not i.motivo.strip()):
            raise ValueError(f"{f.source_id}: fila de informe {i.locator!r} con estado "
                             f"{i.estado!r} y motivo {i.motivo!r}")
        for t in (i.start_earliest, i.end_latest):
            if t is not None:
                try:
                    orden_fecha(t)
                except ValueError as exc:
                    raise ValueError(f"{f.source_id}: informe {i.locator!r}: {exc}") from exc
    for ev in lote.identidad:
        if ev.metodo not in METODOS_EVIDENCIA or ev.relacion not in RELACIONES_IDENTIDAD:
            raise ValueError(f"{f.source_id}: evidencia de {ev.unidad!r} con método {ev.metodo!r} "
                             f"y relación {ev.relacion!r}")
        if not RE_DESTINO.fullmatch(ev.destino):
            raise ValueError(f"{f.source_id}: evidencia de {ev.unidad!r} con destino "
                             f"{ev.destino!r}: se espera wikidata:Q… u ohm_relation:N")
        if ev.vigencia is not None:
            vigencia(ev.vigencia, f"evidencia de {ev.unidad!r}")
    for p in lote.propuestas:
        if p.tipo not in TIPOS_PROPUESTA or not p.motivo.strip():
            raise ValueError(f"{f.source_id}: propuesta de {p.unidad!r} con tipo {p.tipo!r} y "
                             f"motivo {p.motivo!r}")


def _lote_vacio(lote: Lote) -> bool:
    """Sin nada que cargar. `extra` cuenta: ChronoAtlas puede traer solo eventos y cruces."""
    return not (lote.unidades or lote.lindes or lote.relaciones or lote.identidad
                or lote.propuestas or lote.extra)


def _fuente(cur, f: Fuente) -> str:
    """Get-or-create de hist.source. La licencia y la atribución las manda el adaptador."""
    cur.execute("SELECT entity_id FROM hist.source WHERE raw_source_id = %s", (f.source_id,))
    fila = cur.fetchone()
    if fila:
        cur.execute(
            """UPDATE hist.source SET title=%s, author=%s, url=%s, license=%s, attribution=%s,
                      note=%s, published_year=%s
                WHERE entity_id=%s
                  AND (title, author, url, license, attribution, note, published_year)
                      IS DISTINCT FROM (%s::text, %s::text, %s::text, %s::text, %s::text,
                                        %s::text, %s::int)""",
            (f.titulo, f.autor, f.url, f.licencia_spdx, f.atribucion, f.nota, f.published_year,
             fila[0],
             f.titulo, f.autor, f.url, f.licencia_spdx, f.atribucion, f.nota, f.published_year))
        return str(fila[0])
    cur.execute("INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
    src = str(cur.fetchone()[0])
    cur.execute(
        """INSERT INTO hist.source (entity_id, source_kind, title, author, published_year, url,
                                    license, attribution, raw_source_id, note)
           VALUES (%s,'dataset',%s,%s,%s,%s,%s,%s,%s,%s)""",
        (src, f.titulo, f.autor, f.published_year, f.url, f.licencia_spdx, f.atribucion,
         f.source_id, f.nota))
    return src


class _Afirmaciones:
    """Afirmaciones de una fuente, de una en una por locator, siempre en su interpretación.

    Get-or-create en bloque: una por linde son miles, y la de `relaciones_hist_db.afirmacion`
    hace dos consultas por cada una.
    """

    def __init__(self, cur, src: str, interp_id: str) -> None:
        self.cur, self.src, self.interp = cur, src, interp_id
        cur.execute("""SELECT locator, confidence, id, evidence_kind, note
                         FROM hist.assertion WHERE source_id = %s""", (src,))
        filas = cur.fetchall()
        self.ids: dict[tuple[str, str], str] = {(a, b): str(c) for a, b, c, _, _ in filas}
        self.datos: dict[str, tuple[str, str]] = {str(c): (d, e) for _, _, c, d, e in filas}
        self.usadas: set[str] = set()
        #: Las creadas en esta carga: descartarlas no es un cambio respecto a la anterior.
        self.nuevas: set[str] = set()
        self.cambiadas = 0

    def de(self, locator: str, *, confidence: str = "probable", evidence_kind: str = "known",
           nota: str = "") -> str:
        clave = (locator, confidence)
        asrt = self.ids.get(clave)
        if asrt is None:
            self.cur.execute(
                """INSERT INTO hist.assertion (source_id, locator, evidence_kind, confidence, note)
                   VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                (self.src, locator, evidence_kind, confidence, nota))
            asrt = str(self.cur.fetchone()[0])
            self.cur.execute(
                """INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                   VALUES (%s,%s)""", (self.interp, asrt))
            self.ids[clave] = asrt
            self.datos[asrt] = (evidence_kind, nota)
            self.nuevas.add(asrt)
        elif asrt not in self.usadas and self.datos[asrt] != (evidence_kind, nota):
            # Solo la primera vez en cada carga: si `carga_extra` usa un locator para varias
            # filas con distinta nota, no se la pisan (y la carga siguiente no vería un cambio).
            self.cur.execute("UPDATE hist.assertion SET evidence_kind=%s, note=%s WHERE id=%s",
                             (evidence_kind, nota, asrt))
            self.datos[asrt] = (evidence_kind, nota)
            self.cambiadas += 1
        self.usadas.add(asrt)
        return asrt

    def descarta(self, asrt: str) -> None:
        """Lo que iba a sostener esta afirmación no entró: `_limpia_afirmaciones` decide."""
        self.usadas.discard(asrt)


def _nombres_deseados(u: Unidad) -> list[Nombre]:
    """Sin repetidos y con un solo primario: el primero marcado, o el primero."""
    vistos: dict[tuple[str, str | None], Nombre] = {}
    for n in u.nombres:
        t = n.texto.strip()
        if t:
            vistos.setdefault((t, n.lang), Nombre(t, n.lang, n.kind, n.primario))
    lista = list(vistos.values())
    if not lista:
        raise ValueError(f"unidad {u.clave!r} sin nombre")
    prim = next((i for i, n in enumerate(lista) if n.primario), 0)
    return [Nombre(n.texto, n.lang, n.kind, i == prim) for i, n in enumerate(lista)]


def _escribe_unidades(cur, f: Fuente, lote: Lote, afs: _Afirmaciones, c: Counter
                      ) -> tuple[dict[str, str], dict[str, str]]:
    """Polities, territorios, vínculos, nombres y códigos. Da clave → polity y → territorio."""
    asrt = afs.de(f"{f.source_id}: unidades", nota="Unidades de la fuente tal como las define.")
    cur.execute(
        """SELECT c.code, c.entity_id
             FROM hist.v_entity_code_interp c
            WHERE c.interpretacion = %s AND c.scheme = %s AND c.is_primary""",
        (f.interpretacion, f.esquema))
    polity = {code: str(eid) for code, eid in cur.fetchall()}
    cur.execute(
        """SELECT t.subject_id, t.territory_id FROM hist.v_tie_interp t
            WHERE t.interpretacion = %s AND t.tie_type = 'sovereign_of'""", (f.interpretacion,))
    territorio_de = {str(a): str(b) for a, b in cur.fetchall()}

    deseadas = {u.clave: u for u in lote.unidades}
    c["unidades_previas"] = len(polity)
    # Las unidades que la fuente ya no trae se van, con todo lo suyo: no son datos de nadie más.
    for clave, pid in list(polity.items()):
        if clave not in deseadas:
            _exige_solo_suyo(cur, pid, territorio_de.get(pid), afs.interp)
            # Una decisión de una persona no sobrevive a su unidad (la FK no lo admite), pero
            # tiene que constar: el resumen del comando es el único sitio donde se vería.
            cur.execute("""SELECT count(*) FROM hist.equivalencia
                            WHERE polity_id = %s AND metodo = 'revision_humana'""", (pid,))
            c["equivalencias_humanas_perdidas"] += cur.fetchone()[0]
            c["lindes_borradas_con_su_unidad"] += _borra_unidad(cur, pid, territorio_de.get(pid))
            del polity[clave]
            c["unidades_borradas"] += 1

    claves: dict[str, str] = {}
    territorios: dict[str, str] = {}
    for u in lote.unidades:
        v = u.vigencia
        pid = polity.get(u.clave)
        if pid is None:
            cur.execute("INSERT INTO public.entities (entity_type) VALUES ('polity') RETURNING id")
            pid = str(cur.fetchone()[0])
            cur.execute(
                """INSERT INTO hist.polity (entity_id, polity_kind, start_earliest, start_latest,
                        end_earliest, end_latest, precision, note, assertion_id)
                   VALUES (%s,%s,%s::date,%s::date,%s::date,%s::date,%s,%s,%s)""",
                (pid, u.kind, *v.puntos(), v.precision, u.nota, asrt))
            c["unidades_nuevas"] += 1
        else:
            cur.execute(
                """UPDATE hist.polity SET polity_kind=%s, start_earliest=%s::date,
                          start_latest=%s::date, end_earliest=%s::date, end_latest=%s::date,
                          "precision"=%s, note=%s
                    WHERE entity_id=%s
                      AND (polity_kind, start_earliest, start_latest, end_earliest, end_latest,
                           "precision", note)
                          IS DISTINCT FROM (%s::text, %s::date, %s::date, %s::date, %s::date,
                                            %s::text, %s::text)""",
                (u.kind, *v.puntos(), v.precision, u.nota, pid,
                 u.kind, *v.puntos(), v.precision, u.nota))
            c["unidades_cambiadas"] += cur.rowcount
        claves[u.clave] = pid

        ter = territorio_de.get(pid)
        if ter is None:
            cur.execute(
                "INSERT INTO public.entities (entity_type) VALUES ('territory') RETURNING id")
            ter = str(cur.fetchone()[0])
            cur.execute("INSERT INTO hist.territory (entity_id, territory_kind, note) "
                        "VALUES (%s,'country',%s)", (ter, f"{f.source_id}:{u.clave}"))
            cur.execute(
                """INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                        start_latest, end_earliest, end_latest, precision, assertion_id)
                   VALUES (%s,%s,'sovereign_of',%s::date,%s::date,%s::date,%s::date,%s,%s)""",
                (pid, ter, *v.puntos(), v.precision, asrt))
        else:
            cur.execute(
                """UPDATE hist.tie SET start_earliest=%s::date, start_latest=%s::date,
                          end_earliest=%s::date, end_latest=%s::date, "precision"=%s
                    WHERE territory_id=%s AND subject_id=%s AND tie_type='sovereign_of'
                      AND assertion_id=%s
                      AND (start_earliest, start_latest, end_earliest, end_latest, "precision")
                          IS DISTINCT FROM (%s::date, %s::date, %s::date, %s::date, %s::text)""",
                (*v.puntos(), v.precision, ter, pid, asrt, *v.puntos(), v.precision))
        territorios[u.clave] = ter

    _sincroniza_nombres(cur, lote.unidades, claves, asrt, c)
    _sincroniza_codigos(cur, f, lote.unidades, claves, asrt, c)
    return claves, territorios


def _sincroniza_nombres(cur, unidades: Sequence[Unidad], claves: Mapping[str, str], asrt: str,
                        c: Counter) -> None:
    cur.execute("""SELECT id, entity_id, name, lang, name_kind, is_primary
                     FROM hist.entity_name WHERE assertion_id = %s""", (asrt,))
    actuales: dict[tuple[str, str, str | None], tuple[str, str, bool]] = {
        (str(e), n, lang): (str(i), k, p) for i, e, n, lang, k, p in cur.fetchall()}
    deseados: set[tuple[str, str, str | None]] = set()
    for u in unidades:
        pid = claves[u.clave]
        for n in _nombres_deseados(u):
            k = (pid, n.texto, n.lang)
            deseados.add(k)
            a = actuales.get(k)
            if a is None:
                cur.execute(
                    """INSERT INTO hist.entity_name (entity_id, name, lang, name_kind, is_primary,
                            precision, assertion_id)
                       VALUES (%s,%s,%s,%s,%s,'unknown',%s)""",
                    (pid, n.texto, n.lang, n.kind, n.primario, asrt))
                c["nombres_nuevos"] += 1
            elif (a[1], a[2]) != (n.kind, n.primario):
                cur.execute("UPDATE hist.entity_name SET name_kind=%s, is_primary=%s WHERE id=%s",
                            (n.kind, n.primario, a[0]))
                c["nombres_cambiados"] += 1
    sobran = [v[0] for k, v in actuales.items() if k not in deseados]
    if sobran:
        cur.execute("DELETE FROM hist.entity_name WHERE id = ANY(%s::uuid[])", (sobran,))
        c["nombres_borrados"] += cur.rowcount


def _sincroniza_codigos(cur, f: Fuente, unidades: Sequence[Unidad], claves: Mapping[str, str],
                        asrt: str, c: Counter) -> None:
    cur.execute("""SELECT id, entity_id, scheme, code, is_primary, note
                     FROM hist.entity_code WHERE assertion_id = %s""", (asrt,))
    actuales = {(str(e), s, co): (str(i), p, n) for i, e, s, co, p, n in cur.fetchall()}
    deseados: set[tuple[str, str, str]] = set()
    for u in unidades:
        pid = claves[u.clave]
        lista = [Codigo(f.esquema, u.clave, True)] + [
            Codigo(x.scheme, x.code, False, x.nota) for x in u.codigos
            if (x.scheme, x.code) != (f.esquema, u.clave)]
        for x in lista:
            k = (pid, x.scheme, x.code)
            if k in deseados:
                continue
            deseados.add(k)
            a = actuales.get(k)
            if a is None:
                cur.execute(
                    """INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, note,
                            assertion_id) VALUES (%s,%s,%s,%s,%s,%s)""",
                    (pid, x.scheme, x.code, x.primario, x.nota, asrt))
                c["codigos_nuevos"] += 1
            elif (a[1], a[2]) != (x.primario, x.nota):
                cur.execute("UPDATE hist.entity_code SET is_primary=%s, note=%s WHERE id=%s",
                            (x.primario, x.nota, a[0]))
                c["codigos_cambiados"] += 1
    sobran = [v[0] for k, v in actuales.items() if k not in deseados]
    if sobran:
        cur.execute("DELETE FROM hist.entity_code WHERE id = ANY(%s::uuid[])", (sobran,))
        c["codigos_borrados"] += cur.rowcount


_SQL_FILAS_AJENAS = """
    SELECT f.que, count(*)
      FROM (SELECT 'vinculos' AS que, x.assertion_id FROM hist.tie x
             WHERE x.subject_id = %(p)s::uuid OR x.via_polity_id = %(p)s::uuid
                OR x.territory_id = %(t)s::uuid
            UNION ALL
            SELECT 'lindes', x.assertion_id FROM hist.territory_shape x
             WHERE x.territory_id = %(t)s::uuid
            UNION ALL
            SELECT 'codigos', x.assertion_id FROM hist.entity_code x
             WHERE x.entity_id = %(p)s::uuid
            UNION ALL
            SELECT 'nombres', x.assertion_id FROM hist.entity_name x
             WHERE x.entity_id = %(p)s::uuid
            UNION ALL
            SELECT 'relaciones', x.assertion_id FROM hist.relation x
             WHERE x.subject_id = %(p)s::uuid OR x.object_id = %(p)s::uuid
            UNION ALL
            SELECT 'participaciones', e.assertion_id
              FROM hist.event_participant x JOIN hist.event e ON e.entity_id = x.event_id
             WHERE x.participant_id = %(p)s::uuid
            UNION ALL
            SELECT 'eventos', e.assertion_id FROM hist.event e
             WHERE e.place_id = %(t)s::uuid) f
     WHERE NOT EXISTS (SELECT 1 FROM hist.interpretation_assertion ia
                        WHERE ia.assertion_id = f.assertion_id AND ia.interpretation_id = %(i)s)
     GROUP BY f.que ORDER BY f.que
"""


def _exige_solo_suyo(cur, polity: str, territorio: str | None, interp_id: str) -> None:
    """Lo que `_borra_unidad` se llevaría por delante es todo de esta interpretación.

    La guarda simétrica de `hist_ohm._exige_sin_filas_ajenas`. Ningún escritor de hoy cuelga filas
    de otra interpretación de una unidad; si aparece uno o un dato roto, se aborta en vez de borrar
    en silencio lindes o vínculos de OHM.
    """
    cur.execute(_SQL_FILAS_AJENAS, {"p": polity, "t": territorio, "i": interp_id})
    filas = cur.fetchall()
    if filas:
        detalle = ", ".join(f"{n} {que}" for que, n in filas)
        raise InterpretacionAjenaError(
            f"la unidad {polity} (territorio {territorio}) tiene filas de otra interpretación "
            f"({detalle}): no se borra")


def _borra_unidad(cur, polity: str, territorio: str | None) -> int:
    """Todo lo que cuelga de una unidad, nodos de `public.entities` incluidos. Da sus lindes.

    Una fusión de `hist-ohm-sync` deja el nodo porque `superseded_by` lo sigue resolviendo;
    aquí nadie va a volver a nombrarlo: si la fuente la recupera, nace otra unidad.
    """
    lindes = 0
    cur.execute("DELETE FROM hist.relation WHERE subject_id=%s OR object_id=%s", (polity, polity))
    cur.execute("DELETE FROM hist.event_participant WHERE participant_id=%s", (polity,))
    cur.execute("DELETE FROM hist.equivalencia WHERE polity_id=%s", (polity,))
    cur.execute("DELETE FROM hist.tie WHERE subject_id=%s OR via_polity_id=%s", (polity, polity))
    if territorio:
        cur.execute("UPDATE hist.event SET place_id=NULL WHERE place_id=%s", (territorio,))
        cur.execute("DELETE FROM hist.territory_shape WHERE territory_id=%s", (territorio,))
        lindes = cur.rowcount
        cur.execute("DELETE FROM hist.territory WHERE entity_id=%s", (territorio,))
    cur.execute("DELETE FROM hist.entity_code WHERE entity_id=%s", (polity,))
    cur.execute("DELETE FROM hist.entity_name WHERE entity_id=%s", (polity,))
    cur.execute("DELETE FROM hist.polity WHERE entity_id=%s", (polity,))
    nodos = [polity] if territorio is None else [polity, territorio]
    cur.execute("DELETE FROM public.entities WHERE id = ANY(%s::uuid[])", (nodos,))
    return lindes


_SQL_INSERTA_LINDE = """
    INSERT INTO hist.territory_shape (territory_id, geom_core, certainty, boundary_kind,
        start_earliest, start_latest, end_earliest, end_latest, precision, src_ref, assertion_id)
    VALUES (%s, ST_GeomFromEWKB(%s), %s, %s, %s::date, %s::date, %s::date, %s::date, %s, %s, %s)
"""


#: Lo que Postgres responde a una geometría que no puede guardar: bytes que no son EWKB (XX000
#: de PostGIS), otro tipo u otro SRID que los de la columna (22023). Cualquier otro error (una
#: fecha, un permiso, la conexión) no es culpa de esa fila y aborta la carga.
_ERRORES_DE_GEOMETRIA = (psycopg.errors.InternalError_, psycopg.errors.InvalidParameterValue)


def _escribe_lindes(cur, f: Fuente, lote: Lote, afs: _Afirmaciones,
                    territorios: Mapping[str, str], c: Counter) -> dict[str, str]:
    """Por src_ref: lo igual no se toca, lo distinto se actualiza y lo que falta se borra.

    Devuelve los src_ref rechazados por la BD, con su motivo. Compara por md5 del EWKB, sin
    traerse las geometrías. Cada escritura va en un SAVEPOINT: una geometría rechazada no se
    lleva el resto de la carga (`_comprueba_freno` mira si fueron demasiadas). Si lo rechazado
    es la versión nueva de una linde que ya estaba, la vieja se va: la capa no mezcla dos
    versiones de la fuente, y el informe dice por qué falta.
    """
    cur.execute(
        """SELECT sh.src_ref, sh.id, md5(ST_AsEWKB(sh.geom_core)), sh.territory_id, sh.certainty,
                  sh.boundary_kind, sh.start_earliest::text, sh.start_latest::text,
                  sh.end_earliest::text, sh.end_latest::text, sh."precision", sh.assertion_id
             FROM hist.territory_shape sh
             JOIN hist.interpretation_assertion ia ON ia.assertion_id = sh.assertion_id
             JOIN hist.interpretation i ON i.id = ia.interpretation_id
            WHERE i.key = %s""", (f.interpretacion,))
    actuales = {r[0]: r for r in cur.fetchall()}
    rechazadas: dict[str, str] = {}
    vistos: set[str] = set()
    for x in lote.lindes:
        vistos.add(x.src_ref)
        v = x.vigencia
        asrt = afs.de(x.locator, confidence=x.confidence, evidence_kind=x.evidence_kind,
                      nota=x.nota)
        ter = territorios[x.unidad]
        a = actuales.get(x.src_ref)
        huella = hashlib.md5(x.geom).hexdigest()  # noqa: S324 - comparación, no seguridad
        try:
            with cur.connection.transaction():
                if a is None:
                    cur.execute(_SQL_INSERTA_LINDE,
                                (ter, x.geom, x.certainty, x.boundary_kind, *v.puntos(),
                                 v.precision, x.src_ref, asrt))
                    c["lindes_nuevas"] += 1
                else:
                    cur.execute(
                        """UPDATE hist.territory_shape SET territory_id=%s,
                                  geom_core=CASE WHEN md5(ST_AsEWKB(geom_core)) = %s THEN geom_core
                                                 ELSE ST_GeomFromEWKB(%s) END,
                                  certainty=%s, boundary_kind=%s, start_earliest=%s::date,
                                  start_latest=%s::date, end_earliest=%s::date,
                                  end_latest=%s::date, "precision"=%s, assertion_id=%s
                            WHERE id=%s
                              AND (md5(ST_AsEWKB(geom_core)) <> %s
                                   OR (territory_id, certainty, boundary_kind, start_earliest,
                                       start_latest, end_earliest, end_latest, "precision",
                                       assertion_id)
                                      IS DISTINCT FROM (%s::uuid, %s::text, %s::text, %s::date,
                                                        %s::date, %s::date, %s::date, %s::text,
                                                        %s::uuid))""",
                        (ter, huella, x.geom, x.certainty, x.boundary_kind, *v.puntos(),
                         v.precision, asrt, a[1], huella, ter, x.certainty, x.boundary_kind,
                         *v.puntos(), v.precision, asrt))
                    c["lindes_cambiadas"] += cur.rowcount
                    c["lindes_iguales"] += 1 - cur.rowcount
        except _ERRORES_DE_GEOMETRIA as exc:
            rechazadas[x.src_ref] = f"{MOTIVO_GEOM_BD}: {str(exc).splitlines()[0]}"[:200]
            c["lindes_rechazadas_bd"] += 1
            afs.descarta(asrt)
            vistos.discard(x.src_ref)
    sobran = [str(r[1]) for k, r in actuales.items() if k not in vistos]
    if sobran:
        cur.execute("DELETE FROM hist.territory_shape WHERE id = ANY(%s::uuid[])", (sobran,))
        c["lindes_borradas"] += cur.rowcount
    return rechazadas


def _escribe_relaciones(cur, f: Fuente, lote: Lote, afs: _Afirmaciones,
                        claves: Mapping[str, str], c: Counter) -> None:
    asrt = afs.de(f"{f.source_id}: relaciones",
                  nota="Relaciones entre unidades de la fuente.")
    cur.execute("SELECT src_ref, id FROM hist.relation WHERE assertion_id = %s", (asrt,))
    actuales = {a: str(b) for a, b in cur.fetchall()}
    cur.execute("SELECT key FROM hist.vocab WHERE kind = 'relation_type' AND simetrica")
    simetricas = {r[0] for r in cur.fetchall()}
    vistos: set[str] = set()
    for r in lote.relaciones:
        s, o = claves[r.sujeto], claves[r.objeto]
        if s == o:
            c["relaciones_reflexivas_omitidas"] += 1
            continue
        # `hist.relation_valida` exige sujeto < objeto en las simétricas, y los uuid son aleatorios:
        # sin esto la carga entera abortaba o no según le tocara a cada unidad.
        if r.tipo in simetricas and UUID(s) > UUID(o):
            s, o = o, s
        vistos.add(r.src_ref)
        v = r.vigencia
        cur.execute(
            """INSERT INTO hist.relation (subject_id, object_id, relation_type, attrs,
                    start_earliest, start_latest, end_earliest, end_latest, precision, src_ref,
                    note, assertion_id)
               VALUES (%s,%s,%s,%s,%s::date,%s::date,%s::date,%s::date,%s,%s,%s,%s)
               ON CONFLICT (assertion_id, src_ref) DO UPDATE
                 SET subject_id=EXCLUDED.subject_id, object_id=EXCLUDED.object_id,
                     relation_type=EXCLUDED.relation_type, attrs=EXCLUDED.attrs,
                     start_earliest=EXCLUDED.start_earliest, start_latest=EXCLUDED.start_latest,
                     end_earliest=EXCLUDED.end_earliest, end_latest=EXCLUDED.end_latest,
                     "precision"=EXCLUDED."precision", note=EXCLUDED.note
               WHERE (hist.relation.subject_id, hist.relation.object_id,
                      hist.relation.relation_type, hist.relation.attrs,
                      hist.relation.start_earliest, hist.relation.start_latest,
                      hist.relation.end_earliest, hist.relation.end_latest,
                      hist.relation."precision", hist.relation.note)
                     IS DISTINCT FROM
                     (EXCLUDED.subject_id, EXCLUDED.object_id, EXCLUDED.relation_type,
                      EXCLUDED.attrs, EXCLUDED.start_earliest, EXCLUDED.start_latest,
                      EXCLUDED.end_earliest, EXCLUDED.end_latest, EXCLUDED."precision",
                      EXCLUDED.note)""",
            (s, o, r.tipo, Json(r.attrs), *v.puntos(), v.precision, r.src_ref, r.nota, asrt))
        c["relaciones_escritas"] += cur.rowcount
    sobran = [i for k, i in actuales.items() if k not in vistos]
    if sobran:
        cur.execute("DELETE FROM hist.relation WHERE id = ANY(%s::uuid[])", (sobran,))
        c["relaciones_borradas"] += cur.rowcount


def _escribe_informe(cur, f: Fuente, lote: Lote, claves: Mapping[str, str],
                     rechazadas: Mapping[str, str], c: Counter) -> None:
    """La tabla entera de esta fuente se rehace: es el estado de la última carga."""
    cur.execute("DELETE FROM hist.fuente_informe WHERE raw_source_id = %s", (f.source_id,))
    por_ref = {x.src_ref: x for x in lote.lindes}
    fallidos = {por_ref[k].locator: m for k, m in rechazadas.items()}
    # Una linde rechazada aquí consta aunque el adaptador no diera fila de informe para ella.
    con_fila = {i.locator for i in lote.informe}
    faltan = {por_ref[k].locator: por_ref[k] for k in rechazadas
              if por_ref[k].locator not in con_fila}
    informe = list(lote.informe) + [
        FilaInforme(loc, "rechazada", fallidos[loc], unidad=x.unidad,
                    start_earliest=x.vigencia.start_earliest, end_latest=x.vigencia.end_latest)
        for loc, x in faltan.items()]
    filas = []
    for i in informe:
        estado, motivo = i.estado, i.motivo
        if i.locator in fallidos:
            estado, motivo = "rechazada", fallidos[i.locator]
        c[f"informe_{estado}"] += 1
        if estado != "cargada":
            c[f"motivo:{estado}:{motivo.split(':')[0]}"] += 1
        filas.append((f.source_id, i.locator, lote.version, estado, motivo, i.nombre,
                      claves.get(i.unidad) if i.unidad else None, i.start_earliest, i.end_latest,
                      Json(i.detalle)))
    if filas:
        cur.executemany(
            """INSERT INTO hist.fuente_informe (raw_source_id, locator, version, estado, motivo,
                    nombre, polity_id, start_earliest, end_latest, detalle)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s::date,%s::date,%s)""", filas)


# ── Identidad ─────────────────────────────────────────────────────────────────


#: Días entre el origen de los tramos y lo que cuenta como «hoy» en uno abierto.
_ORIGEN = date(2000, 1, 1)
_DIA_HORIZONTE = (HORIZONTE_ABIERTO - _ORIGEN).days


@dataclass(frozen=True)
class _Tramo:
    """Un rango de fechas, final exclusivo: en días para operar y en texto para guardar.

    En días porque `datetime.date` no llega al año 0, y sin consultar a Postgres por cada par
    porque se comparan miles. El extremo de una intersección siempre es uno de los dados, así que
    su texto ya viene escrito.
    """

    ini: int | None = None
    fin: int | None = None
    ini_txt: str | None = None
    fin_txt: str | None = None

    @property
    def vacio(self) -> bool:
        return self.ini is not None and self.fin is not None and self.ini >= self.fin

    def corta(self, otro: _Tramo) -> _Tramo:
        ini, ini_txt = self.ini, self.ini_txt
        if otro.ini is not None and (ini is None or otro.ini > ini):
            ini, ini_txt = otro.ini, otro.ini_txt
        fin, fin_txt = self.fin, self.fin_txt
        if otro.fin is not None and (fin is None or otro.fin < fin):
            fin, fin_txt = otro.fin, otro.fin_txt
        return _Tramo(ini, fin, ini_txt, fin_txt)

    def solapa(self, otro: _Tramo) -> bool:
        return not self.corta(otro).vacio

    def dias(self) -> int | None:
        """Lo que dura; un final abierto, hasta el horizonte. `None` si no tiene principio."""
        if self.ini is None:
            return None
        return max((_DIA_HORIZONTE if self.fin is None else self.fin) - self.ini, 0)


_VACIO = _Tramo(0, 0)
_SIN_LIMITE = _Tramo()
#: Las columnas de un `daterange` que hacen falta para un `_Tramo`.
_COLS_TRAMO = """isempty({r}), lower({r}) - DATE '2000-01-01', upper({r}) - DATE '2000-01-01',
                 lower({r})::text, upper({r})::text"""


def _tramo_de_fila(vacio: bool | None, ini: int | None, fin: int | None, ini_txt: str | None,
                   fin_txt: str | None) -> _Tramo:
    return _VACIO if vacio else _Tramo(ini, fin, ini_txt, fin_txt)


def _tramos_polities(cur) -> dict[str, _Tramo]:
    """La vigencia de todas las polities, de una vez: unidades y destinos."""
    cur.execute(f"SELECT entity_id, {_COLS_TRAMO.format(r='possible')} FROM hist.polity")
    return {str(fila[0]): _tramo_de_fila(*fila[1:]) for fila in cur.fetchall()}


def _tramo_de_vigencia(cur, v: Vigencia) -> _Tramo:
    r = "hist.rango(%(a)s::date, %(b)s::date)"
    cur.execute(f"SELECT {_COLS_TRAMO.format(r=r)}", {"a": v.start_earliest, "b": v.end_latest})
    return _tramo_de_fila(*cur.fetchone())


@dataclass(frozen=True)
class _Candidata:
    destino: str
    relacion: str
    metodo: str
    texto: str
    licencia: str
    confidence: str
    #: Donde vale: unidad ∩ destino (∩ evidencia, si la trae).
    tramo: _Tramo = _SIN_LIMITE
    iou: float | None = None


@dataclass(frozen=True)
class _Humana:
    """Una equivalencia `revision_humana` ya en la BD."""

    destino: str
    relacion: str
    tramo: _Tramo


def _contradice(humanas: Iterable[_Humana], destino: str, relacion: str, tramo: _Tramo) -> bool:
    """Una candidata que iría contra lo que decidió una persona: habla del mismo destino, o dice
    `misma` de otro en un tiempo en que esa persona ya dijo cuál es. El resto no le afecta: quien
    confirma Qing en el gwcode 710 no está diciendo nada de la República."""
    return any(h.destino == destino
               or (relacion == "misma" and h.relacion == "misma" and h.tramo.solapa(tramo))
               for h in humanas)


def iou_geometrias(a: bytes, b: bytes) -> float | None:
    """Intersección sobre unión, en grados (basta para comparar). `None` si GEOS falla: no hay
    medida, y `_iou_con_destino` no cuenta ese par."""
    try:
        ga, gb = shapely.make_valid(wkb.loads(a)), shapely.make_valid(wkb.loads(b))
        inter = ga.intersection(gb).area
        union = ga.area + gb.area - inter
        return inter / union if union > 0 else 0.0
    except Exception:  # GEOS
        return None


def _destinos_por_codigo(cur) -> dict[str, list[str]]:
    """`wikidata:Q…` / `ohm_relation:N` → polities de la interpretación por defecto."""
    cur.execute(
        """SELECT c.scheme || ':' || c.code, c.entity_id
             FROM hist.v_entity_code c
             JOIN hist.v_polity p ON p.entity_id = c.entity_id
            WHERE c.scheme IN ('wikidata', 'ohm_relation')""")
    out: dict[str, list[str]] = defaultdict(list)
    for ref, e in cur.fetchall():
        out[ref].append(str(e))
    return {k: sorted(v) for k, v in out.items()}


def _destinos_por_nombre(cur) -> dict[str, list[str]]:
    cur.execute(
        """SELECT DISTINCT n.name, n.entity_id
             FROM hist.v_name n
             JOIN hist.v_polity p ON p.entity_id = n.entity_id
            WHERE n.is_primary OR n.lang IN ('en', 'es') OR n.lang IS NULL""")
    out: dict[str, set[str]] = defaultdict(set)
    for nombre, e in cur.fetchall():
        norm = normaliza_nombre(nombre)
        if norm:
            out[norm].add(str(e))
    return {k: sorted(v) for k, v in out.items()}


_SQL_PARES_LINDES = """
    WITH r AS (SELECT daterange(%(ini)s::date, %(fin)s::date, '[)') AS v),
    a AS (
        SELECT DISTINCT ON (sh.id) sh.id, sh.src_ref, sh.geom_simple, sh.possible
          FROM hist.v_tie_interp t
          JOIN hist.v_shape_interp sh ON sh.territory_id = t.territory_id
                                     AND sh.interpretacion = t.interpretacion
         WHERE t.interpretacion = %(interp)s AND t.subject_id = %(unidad)s
           AND t.tie_type = 'sovereign_of'
           AND sh."precision" <> 'unknown' AND NOT isempty(sh.possible)
         ORDER BY sh.id
    ), b AS (
        SELECT DISTINCT ON (sh.id) sh.id, sh.src_ref, sh.geom_simple, sh.possible
          FROM hist.v_tie t
          JOIN hist.v_shape sh ON sh.territory_id = t.territory_id
         WHERE t.subject_id = %(destino)s AND t.tie_type = 'sovereign_of'
           AND sh."precision" <> 'unknown' AND NOT isempty(sh.possible)
           AND (t.possible IS NULL OR t.possible && sh.possible)
         ORDER BY sh.id
    )
    SELECT ST_AsEWKB(a.geom_simple), ST_AsEWKB(b.geom_simple), x.dias
      FROM a JOIN b ON a.possible && b.possible
     CROSS JOIN r
     CROSS JOIN LATERAL (SELECT a.possible * b.possible * r.v AS s) y
     CROSS JOIN LATERAL (
           SELECT coalesce(upper(y.s), %(horizonte)s::date)
                  - coalesce(lower(y.s), DATE '4700-01-01 BC') AS dias) x
     WHERE NOT isempty(y.s) AND x.dias > 0
     ORDER BY x.dias DESC, a.src_ref, b.src_ref, a.id, b.id
     LIMIT %(tope)s
"""


def _iou_con_destino(cur, f: Fuente, polity: str, destino: str,
                     tramo: _Tramo = _SIN_LIMITE) -> float | None:
    """IoU entre la unidad y el destino dentro de `tramo`. `None` si no hay nada que comparar.

    Media ponderada por los días en común de TODOS los pares de lindes coetáneas, hasta
    `TOPE_PARES_IOU` por (unidad, destino), los de más días, con un orden total. Antes mandaba un
    solo par: el de más días, y entre iguales el que Postgres leyera primero, de modo que el mismo
    contenido daba `misma` o `conflicto` según el orden físico de las filas (Novgorod, IoU 0,014 o
    0,75), y entre 1500-1501 y 1600-1601 ganaba el año bisiesto.
    """
    cur.execute(_SQL_PARES_LINDES, {
        "ini": tramo.ini_txt, "fin": tramo.fin_txt, "interp": f.interpretacion, "unidad": polity,
        "destino": destino, "horizonte": HORIZONTE_ABIERTO.isoformat(), "tope": TOPE_PARES_IOU})
    suma, peso = 0.0, 0
    for ga, gb, dias in cur.fetchall():
        iou = None if ga is None or gb is None else iou_geometrias(bytes(ga), bytes(gb))
        if iou is not None:
            suma += iou * dias
            peso += dias
    return suma / peso if peso else None


def _funde_propuestas(propuestas: Iterable[Propuesta]) -> list[Propuesta]:
    """Una por (unidad, tipo), como exige la BD: dos QID sospechosos de una unidad son una duda
    con dos candidatos, no una fila que la segunda carga pisa con la otra."""
    grupos: dict[tuple[str, str], list[Propuesta]] = defaultdict(list)
    for p in propuestas:
        grupos[(p.unidad, p.tipo)].append(p)
    out: list[Propuesta] = []
    for (unidad, tipo), ps in grupos.items():
        if len(ps) == 1:
            out.append(ps[0])
            continue
        candidatos = sorted({c for p in ps for c in p.candidatos})
        licencias = sorted({p.licencia for p in ps if p.licencia})
        out.append(Propuesta(unidad, tipo, " · ".join(dict.fromkeys(p.motivo for p in ps)),
                             candidatos, {"varias": [p.evidencia for p in ps]},
                             " + ".join(licencias)))
    return out


_RE_QID = re.compile(r"Q[1-9]\d*")
_RE_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _ref_de_candidato(c: str) -> str:
    return f"wikidata:{c}" if _RE_QID.fullmatch(c) else c


def _polities_en_duda(propuestas: Iterable[Propuesta],
                      por_codigo: Mapping[str, list[str]]) -> dict[str, set[str]]:
    """Unidad → polities que una duda pendiente menciona: el nombre no decide por una persona."""
    out: dict[str, set[str]] = defaultdict(set)
    for p in propuestas:
        for c in p.candidatos:
            ref = _ref_de_candidato(c)
            out[p.unidad].update(por_codigo.get(ref, [ref]))
    return out


def resuelve_identidad(
    cur, f: Fuente, lote: Lote, claves: Mapping[str, str], *,
    humanas: Mapping[str, Sequence[_Humana]] | None = None,
) -> tuple[dict[str, list[_Candidata]], list[Propuesta]]:
    """Decide qué evidencias se aceptan y cuáles van a revisión. No escribe nada.

    Una evidencia solo se acepta si resuelve a UNA polity por defecto y unidad, destino y su
    propia vigencia coinciden en algún tramo, sea cual sea la relación, y ese tramo es el que
    se guarda. De una `misma`, además, la geometría no puede contradecirla; si no hay con qué
    medirla (el destino no tiene lindes de ese tiempo, o GEOS falla) se acepta rebajada a
    `possible`: la evidencia sigue ahí, pero no se ha podido contrastar con el mapa.

    Por nombre se exige más, porque no hay otra evidencia: IoU sobre `IOU_NOMBRE` y que el destino
    cubra `FRACCION_VIGENCIA_NOMBRE` de la vigencia de la unidad. Lo que no llega va a
    `casamiento_dudoso`. Una polity que ya está en una duda de esa unidad no se casa por nombre;
    casar con otra sí (rescata el Q148 que Cliopatria da a la República de China), y queda dicho
    en la evidencia de la duda.

    Una unidad con dos destinos `misma` distintos que se solapan en el tiempo sugiere fundir dos
    polities de OHM: eso nunca se hace solo.
    """
    humanas = humanas or {}
    por_codigo = _destinos_por_codigo(cur)
    tramos = _tramos_polities(cur)
    aceptadas: dict[str, list[_Candidata]] = defaultdict(list)
    propuestas: list[Propuesta] = list(lote.propuestas)

    for ev in lote.identidad:
        pid = claves.get(ev.unidad)
        if pid is None:
            # Una unidad que la fuente da por mala no llega al lote: su cruce no tiene dónde ir.
            continue
        destinos = por_codigo.get(ev.destino, [])
        base = {"evidencia": ev.texto, "metodo": ev.metodo, "destino": ev.destino}
        if not destinos:
            # Una polity que OHM no tiene: no es un error, es una unidad sin casar.
            continue
        if len(destinos) > 1:
            propuestas.append(Propuesta(
                ev.unidad, "casamiento_dudoso", f"{ev.destino} resuelve a {len(destinos)} polities",
                destinos, base, ev.licencia))
            continue
        destino = destinos[0]
        tramo = tramos[pid].corta(tramos[destino])
        if ev.vigencia is not None:
            tramo = tramo.corta(_tramo_de_vigencia(cur, ev.vigencia))
        hs = humanas.get(pid, ())
        if any(h.destino == destino for h in hs):
            # Ya lo ha mirado una persona: sin duda que abrir. `_escribe_identidad` la salta.
            aceptadas[ev.unidad].append(_Candidata(
                destino, ev.relacion, ev.metodo, ev.texto, ev.licencia, ev.confidence, tramo))
            continue
        if tramo.vacio:
            propuestas.append(Propuesta(
                ev.unidad, "qid_sospechoso",
                f"{ev.destino}: las vigencias de la unidad, el destino y la evidencia no se tocan",
                [destino], base, ev.licencia))
            continue
        iou = _iou_con_destino(cur, f, pid, destino, tramo)
        if ev.relacion == "misma" and iou is not None and iou < IOU_CONTRADICE:
            propuestas.append(Propuesta(
                ev.unidad, "conflicto",
                f"{ev.destino}: la geometría lo contradice (IoU {iou:.3f})",
                [destino], {**base, "iou": round(iou, 4)}, ev.licencia))
            continue
        confianza = "possible" if ev.relacion == "misma" and iou is None else ev.confidence
        aceptadas[ev.unidad].append(_Candidata(
            destino, ev.relacion, ev.metodo, ev.texto, ev.licencia, confianza, tramo, iou))

    rescates: dict[str, str] = {}
    if f.casa_por_nombre:
        por_nombre = _destinos_por_nombre(cur)
        en_duda = _polities_en_duda(propuestas, por_codigo)
        for u in lote.unidades:
            # Solo una `misma` hace innecesario el nombre: un `contiene` (la metrópoli de una
            # colonia) no dice quién es la unidad, y dejaba sin casar a Francia y al Reino Unido.
            ya = aceptadas.get(u.clave, ())
            if any(x.relacion == "misma" for x in ya) or u.clave not in claves:
                continue
            pid = claves[u.clave]
            hs = humanas.get(pid, ())
            cands: dict[str, tuple[float, _Tramo]] = {}
            for n in u.nombres:
                for d in por_nombre.get(normaliza_nombre(n.texto), []):
                    tramo = tramos[pid].corta(tramos[d])
                    if (d in cands or d in en_duda[u.clave] or tramo.vacio
                            or _contradice(hs, d, "misma", tramo)):
                        continue
                    iou = _iou_con_destino(cur, f, pid, d, tramo)
                    if iou is not None and iou > IOU_NOMBRE:
                        cands[d] = (iou, tramo)
            vida = tramos[pid].dias()
            fraccion = {d: (t.dias() or 0) / vida if vida else 0.0 for d, (_, t) in cands.items()}
            fuertes = sorted(d for d, x in fraccion.items() if x >= FRACCION_VIGENCIA_NOMBRE)
            if len(fuertes) == 1:
                d = fuertes[0]
                iou, tramo = cands[d]
                aceptadas[u.clave].append(_Candidata(
                    d, "misma", "nombre_vigencia_iou",
                    f"mismo nombre normalizado, vigencias solapadas e IoU {iou:.2f}",
                    f.licencia_spdx, "possible", tramo, iou))
                rescates[u.clave] = d
            # Con dos fuertes, las dos a revisión; con una, solo las que no llegan.
            dudosos = sorted(set(cands) - ({fuertes[0]} if len(fuertes) == 1 else set()))
            if dudosos:
                motivo = (f"el nombre casa con {len(fuertes)} polities coetáneas con solape"
                          if len(fuertes) > 1 else
                          "el nombre casa con una polity que no cubre "
                          f"el {FRACCION_VIGENCIA_NOMBRE:.0%} de la vigencia de la unidad")
                propuestas.append(Propuesta(
                    u.clave, "casamiento_dudoso", motivo, dudosos,
                    {"iou": {d: round(cands[d][0], 4) for d in dudosos},
                     "solape_vigencia": {d: round(fraccion[d], 3) for d in dudosos}},
                    f.licencia_spdx))

    # Dos destinos `misma` que se solapan en el tiempo: no se acepta ninguno. Lo que ya contradice
    # a una persona no cuenta: se va a saltar igualmente y no hay nada que preguntar.
    for clave, lista in list(aceptadas.items()):
        hs = humanas.get(claves[clave], ())
        mismas = [x for x in lista if x.relacion == "misma"
                  and not _contradice(hs, x.destino, x.relacion, x.tramo)]
        destinos = {x.destino for x in mismas}
        if len(destinos) > 1 and _se_solapan(mismas):
            propuestas.append(Propuesta(
                clave, "fusion",
                f"la unidad equivale a {len(destinos)} polities en el mismo tiempo: ¿son la misma?",
                sorted(destinos),
                {"evidencias": [x.texto for x in mismas]},
                mismas[0].licencia))
            aceptadas[clave] = [x for x in lista if x.relacion != "misma"]
            rescates.pop(clave, None)
    return aceptadas, [
        replace(p, evidencia={**p.evidencia, "casada_por_nombre_con": rescates[p.unidad]})
        if p.unidad in rescates else p
        for p in _funde_propuestas(propuestas)]


def _se_solapan(lista: Sequence[_Candidata]) -> bool:
    return any(a.destino != b.destino and a.tramo.solapa(b.tramo)
               for i, a in enumerate(lista) for b in lista[i + 1:])


# ── Decisiones humanas: el catálogo ───────────────────────────────────────────


COLUMNAS_IDENTIDAD = ("fuente", "unidad", "destino", "relacion", "desde", "hasta", "nota",
                      "revisor", "fecha")


@dataclass(frozen=True)
class DecisionIdentidad:
    """Una fila de `catalogs/hist_identidad_revisada.csv`."""

    fuente: str
    unidad: str
    destino: str
    relacion: str
    desde: str | None
    hasta: str | None
    nota: str
    revisor: str
    fecha: str


def identidad_revisada(path: Path | None = None) -> list[DecisionIdentidad]:
    """Las decisiones humanas de identidad. Un fichero mal formado aborta: no se adivina nada."""
    out: list[DecisionIdentidad] = []
    vistas: set[tuple] = set()
    with (path or _CSV_IDENTIDAD).open(newline="", encoding="utf-8") as fh:
        lector = csv.DictReader(line for line in fh if not line.lstrip().startswith("#"))
        if tuple(lector.fieldnames or ()) != COLUMNAS_IDENTIDAD:
            raise ValueError(f"hist_identidad_revisada.csv: cabecera {lector.fieldnames}, se "
                             f"espera {list(COLUMNAS_IDENTIDAD)}")
        for r in lector:
            d = DecisionIdentidad(r["fuente"].strip(), r["unidad"].strip(), r["destino"].strip(),
                                  r["relacion"].strip(), r["desde"].strip() or None,
                                  r["hasta"].strip() or None, r["nota"].strip(),
                                  r["revisor"].strip(), r["fecha"].strip())
            donde = f"hist_identidad_revisada.csv: {d.fuente}/{d.unidad}"
            if d.fuente not in ADAPTADORES:
                raise ValueError(f"{donde}: fuente desconocida")
            if not d.unidad or not d.nota or not d.revisor:
                raise ValueError(f"{donde}: unidad, nota y revisor son obligatorios")
            if not RE_DESTINO.fullmatch(d.destino):
                raise ValueError(f"{donde}: destino {d.destino!r}: se espera wikidata:Q… u "
                                 "ohm_relation:N, no un uuid: no sobrevive a una reingesta")
            if d.relacion not in RELACIONES_IDENTIDAD:
                raise ValueError(f"{donde}: relación {d.relacion!r}")
            try:
                date.fromisoformat(d.fecha)
                _valida_vigencia(Vigencia(d.desde, d.desde, d.hasta, d.hasta))
            except ValueError as exc:
                raise ValueError(f"{donde}: {exc}") from exc
            clave = (d.fuente, d.unidad, d.destino, d.relacion, d.desde, d.hasta)
            if clave in vistas:
                raise ValueError(f"{donde}: fila repetida")
            vistas.add(clave)
            out.append(d)
    return out


def _aplica_identidad_revisada(cur, f: Fuente, afs: _Afirmaciones, claves: Mapping[str, str],
                               interp_id: str, c: Counter, progreso: Callable[[str], None]) -> None:
    """El catálogo manda sobre lo suyo: lo que entra y lo que se retira, por referencias estables.

    Lo que distingue una fila del catálogo es su afirmación, no el método: una `revision_humana`
    hecha a mano en la BD no está aquí, y no se toca. La licencia es CC0 porque la decisión es
    nuestra, no de la fuente.
    """
    locator = f"{f.source_id}: identidad revisada"
    filas = [d for d in identidad_revisada() if d.fuente == f.source_id]
    previa = afs.ids.get((locator, "certain"))
    if not filas and previa is None:
        return
    asrt = previa
    if filas:
        asrt = afs.de(locator, confidence="certain", evidence_kind="interpretation",
                      nota="catalogs/hist_identidad_revisada.csv")
    por_codigo = _destinos_por_codigo(cur)
    vivas: set[tuple] = set()
    for d in filas:
        pid = claves.get(d.unidad)
        destinos = por_codigo.get(d.destino, [])
        if pid is None:
            c["identidad_revisada_sin_unidad"] += 1
            progreso(f"   ⚠ identidad revisada: la unidad {d.unidad!r} no está en esta versión")
            continue
        if len(destinos) != 1:
            c["identidad_revisada_sin_destino"] += 1
            progreso(f"   ⚠ identidad revisada: {d.destino} resuelve a {len(destinos)} polities")
            continue
        vivas.add((pid, destinos[0], d.relacion, d.desde, d.hasta))
        cur.execute(
            """INSERT INTO hist.equivalencia AS q (interpretation_id, polity_id, destino_id,
                    relacion, metodo, evidencia, licencia_evidencia, iou, start_earliest,
                    end_latest, confidence, assertion_id)
               VALUES (%s,%s,%s,%s,'revision_humana',%s,'CC0-1.0',NULL,%s::date,%s::date,
                       'certain',%s)
               ON CONFLICT ON CONSTRAINT equivalencia_unica DO UPDATE
                 SET metodo=EXCLUDED.metodo, evidencia=EXCLUDED.evidencia,
                     licencia_evidencia=EXCLUDED.licencia_evidencia, iou=NULL,
                     confidence=EXCLUDED.confidence, assertion_id=EXCLUDED.assertion_id,
                     actualizado_en=now()
               WHERE (q.metodo, q.evidencia, q.licencia_evidencia, q.iou, q.confidence,
                      q.assertion_id)
                     IS DISTINCT FROM
                     (EXCLUDED.metodo, EXCLUDED.evidencia, EXCLUDED.licencia_evidencia,
                      NULL::numeric, EXCLUDED.confidence, EXCLUDED.assertion_id)""",
            (interp_id, pid, destinos[0], d.relacion, f"{d.nota} ({d.revisor}, {d.fecha})",
             d.desde, d.hasta, asrt))
        c["identidad_revisada_escrita"] += cur.rowcount
    cur.execute("""SELECT id, polity_id, destino_id, relacion, start_earliest::text,
                          end_latest::text
                     FROM hist.equivalencia WHERE assertion_id = %s""", (asrt,))
    retiradas = [str(i) for i, p, de, r, s, e in cur.fetchall()
                 if (str(p), str(de), r, s, e) not in vivas]
    if retiradas:
        cur.execute("DELETE FROM hist.equivalencia WHERE id = ANY(%s::uuid[])", (retiradas,))
        c["identidad_revisada_retirada"] += cur.rowcount


def _humanas(cur, interp_id: str) -> dict[str, list[_Humana]]:
    cur.execute(
        f"""SELECT polity_id, destino_id, relacion, {_COLS_TRAMO.format(r='possible')}
              FROM hist.equivalencia
             WHERE interpretation_id = %s AND metodo = 'revision_humana'""", (interp_id,))
    out: dict[str, list[_Humana]] = defaultdict(list)
    for p, d, r, *tramo in cur.fetchall():
        out[str(p)].append(_Humana(str(d), r, _tramo_de_fila(*tramo)))
    return out


def _escribe_identidad(cur, f: Fuente, lote: Lote, afs: _Afirmaciones, claves: Mapping[str, str],
                       interp_id: str, c: Counter,
                       progreso: Callable[[str], None] = lambda _: None) -> None:
    _aplica_identidad_revisada(cur, f, afs, claves, interp_id, c, progreso)
    humanas = _humanas(cur, interp_id)
    aceptadas, propuestas = resuelve_identidad(cur, f, lote, claves, humanas=humanas)
    asrt = afs.de(f"{f.source_id}: identidad", evidence_kind="interpretation",
                  nota="Equivalencias con la interpretación por defecto, con su evidencia.")
    # Lo que decidió una persona no se toca. Lo automático se rehace: la evidencia manda.
    cur.execute(
        """SELECT id, polity_id, destino_id, relacion, start_earliest::text, end_latest::text,
                  metodo, evidencia, licencia_evidencia, iou, confidence
             FROM hist.equivalencia
            WHERE interpretation_id = %s AND metodo <> 'revision_humana'""", (interp_id,))
    actuales = {(str(p), str(d), r, s, e): (str(i), m, ev, li, io, co)
                for i, p, d, r, s, e, m, ev, li, io, co in cur.fetchall()}
    vistos: set[tuple] = set()
    for clave, lista in aceptadas.items():
        pid = claves[clave]
        for x in lista:
            if _contradice(humanas.get(pid, ()), x.destino, x.relacion, x.tramo):
                c["identidad_revisada_conservada"] += 1
                continue
            s, e = x.tramo.ini_txt, x.tramo.fin_txt
            k = (pid, x.destino, x.relacion, s, e)
            if k in vistos:
                continue
            vistos.add(k)
            iou = None if x.iou is None else round(float(x.iou), 4)
            a = actuales.get(k)
            if a is None:
                cur.execute(
                    """INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id,
                            relacion, metodo, evidencia, licencia_evidencia, iou, start_earliest,
                            end_latest, confidence, assertion_id)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::date,%s::date,%s,%s)""",
                    (interp_id, pid, x.destino, x.relacion, x.metodo, x.texto, x.licencia, iou,
                     s, e, x.confidence, asrt))
                c["equivalencias_nuevas"] += 1
            elif (a[1], a[2], a[3], None if a[4] is None else float(a[4]), a[5]) != (
                    x.metodo, x.texto, x.licencia, iou, x.confidence):
                cur.execute(
                    """UPDATE hist.equivalencia SET metodo=%s, evidencia=%s, licencia_evidencia=%s,
                              iou=%s, confidence=%s, actualizado_en=now() WHERE id=%s""",
                    (x.metodo, x.texto, x.licencia, iou, x.confidence, a[0]))
                c["equivalencias_cambiadas"] += 1
    sobran = [v[0] for k, v in actuales.items() if k not in vistos]
    if sobran:
        cur.execute("DELETE FROM hist.equivalencia WHERE id = ANY(%s::uuid[])", (sobran,))
        c["equivalencias_borradas"] += cur.rowcount

    cur.execute("""SELECT count(DISTINCT polity_id) FROM hist.equivalencia
                    WHERE interpretation_id = %s AND relacion = 'misma'""", (interp_id,))
    c["unidades_casadas"] = cur.fetchone()[0]
    c["unidades_sin_casar"] = len(lote.unidades) - c["unidades_casadas"]
    _escribe_propuestas(cur, f, propuestas, claves, c)


def _candidatos_estables(candidatos: Iterable[str], por_codigo: Mapping[str, list[str]]
                         ) -> tuple[list[dict[str, str | None]], str]:
    """`[{polity_id, ref}]` y su clave: las referencias ordenadas.

    El uuid de OHM cambia con una fusión o una reingesta y `fusiona` no reescribe esta tabla; la
    referencia (`wikidata:Q…`, `ohm_relation:N`) sobrevive, y con ella se vuelve a resolver el uuid
    en cada carga. La clave es lo que dice si dos dudas hablan de los mismos candidatos. Sin
    referencia (una polity sin códigos, algo que dijo la fuente) se usa lo que haya.
    """
    # La que solo tiene esa polity, si la hay: dos con el mismo QID son justo lo que se duda.
    refs_de: dict[str, str] = {}
    for ref in sorted(por_codigo, key=lambda r: (len(por_codigo[r]) > 1,
                                                 not r.startswith("wikidata:"), r)):
        for p in por_codigo[ref]:
            refs_de.setdefault(p, ref)
    filas: dict[tuple[str, str], dict[str, str | None]] = {}
    for bruto in candidatos:
        c = _ref_de_candidato(bruto)
        if _RE_UUID.fullmatch(c):
            ref = refs_de.get(c)
            filas[(ref or c, c)] = {"polity_id": c, "ref": ref}
        else:
            destinos = por_codigo.get(c, [])
            polity = destinos[0] if len(destinos) == 1 else None
            filas[(c, polity or "")] = {"polity_id": polity, "ref": c}
    return [filas[k] for k in sorted(filas)], " ".join(sorted({k[0] for k in filas}))


def _escribe_propuestas(cur, f: Fuente, propuestas: Iterable[Propuesta], claves: Mapping[str, str],
                        c: Counter) -> None:
    """Una duda por unidad y tipo sigue viva; lo revisado queda aparte, y no se pisa.

    Una propuesta revisada es una decisión sobre UNOS candidatos: con los mismos, solo se ponen al
    día los uuid (el de la unidad y los de los candidatos, que una reingesta cambia). Con otros, se
    abre una pendiente nueva: que la anterior se rechazara no dice nada de ellos.
    """
    por_codigo = _destinos_por_codigo(cur)
    # Las que abre `reconcilia` cruzan fuentes: son suyas y una carga de una fuente no las toca.
    cur.execute("""SELECT id, unidad_ref, tipo, estado, candidatos_clave, polity_id
                     FROM staging.hist_identidad_propuesta
                    WHERE raw_source_id = %s AND unidad_ref NOT LIKE 'reconcilia:%%'""",
                (f.source_id,))
    pendientes: dict[tuple[str, str], str] = {}
    revisadas: dict[tuple[str, str, str], str] = {}
    for i, u, t, estado, clave, _ in (filas := cur.fetchall()):
        if estado == "pendiente":
            pendientes[(u, t)] = str(i)
        else:
            revisadas[(u, t, clave)] = str(i)
    vivas: set[str] = set()
    for p in propuestas:
        candidatos, clave = _candidatos_estables(p.candidatos, por_codigo)
        pid = claves.get(p.unidad)
        licencia = p.licencia or f.licencia_spdx
        c[f"propuestas:{p.tipo}"] += 1
        revisada = revisadas.get((p.unidad, p.tipo, clave))
        if revisada is not None:
            cur.execute(
                """UPDATE staging.hist_identidad_propuesta
                      SET polity_id=%s, candidatos=%s, actualizado_en=now()
                    WHERE id=%s
                      AND (polity_id, candidatos) IS DISTINCT FROM (%s::uuid, %s::jsonb)""",
                (pid, Json(candidatos), revisada, pid, Json(candidatos)))
            continue
        pendiente = pendientes.get((p.unidad, p.tipo))
        if pendiente is None:
            cur.execute(
                """INSERT INTO staging.hist_identidad_propuesta (raw_source_id, unidad_ref,
                        polity_id, tipo, candidatos, candidatos_clave, motivo, evidencia,
                        licencia_evidencia)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (f.source_id, p.unidad, pid, p.tipo, Json(candidatos), clave, p.motivo,
                 Json(p.evidencia), licencia))
            continue
        vivas.add(pendiente)
        cur.execute(
            """UPDATE staging.hist_identidad_propuesta
                  SET polity_id=%s, candidatos=%s, candidatos_clave=%s, motivo=%s, evidencia=%s,
                      licencia_evidencia=%s, actualizado_en=now()
                WHERE id=%s
                  AND (polity_id, candidatos, candidatos_clave, motivo, evidencia,
                       licencia_evidencia)
                      IS DISTINCT FROM (%s::uuid, %s::jsonb, %s::text, %s::text, %s::jsonb,
                                        %s::text)""",
            (pid, Json(candidatos), clave, p.motivo, Json(p.evidencia), licencia, pendiente,
             pid, Json(candidatos), clave, p.motivo, Json(p.evidencia), licencia))
    # Lo pendiente que ya no sale se va.
    fuera = [i for i in pendientes.values() if i not in vivas]
    if fuera:
        cur.execute("DELETE FROM staging.hist_identidad_propuesta WHERE id = ANY(%s::uuid[])",
                    (fuera,))
    # Lo revisado se queda aunque ya no salga, pero siguiendo a su unidad: si esta renace con otro
    # uuid (o ya no está), `polity_id` no puede quedarse apuntando a una polity que no existe.
    for i, u, _, estado, _, actual in filas:
        pid = claves.get(u)
        if estado != "pendiente" and (None if actual is None else str(actual)) != pid:
            cur.execute("""UPDATE staging.hist_identidad_propuesta
                              SET polity_id=%s, actualizado_en=now() WHERE id=%s""", (pid, i))


def _limpia_afirmaciones(cur, src: str, afs: _Afirmaciones, c: Counter) -> None:
    """Las afirmaciones de esta fuente que ya no sostienen nada (una linde que se fue)."""
    sin_uso = [a for a in afs.ids.values() if a not in afs.usadas]
    if not sin_uso:
        return
    cur.execute(
        """WITH fuera AS (DELETE FROM hist.assertion a
            WHERE a.id = ANY(%s::uuid[]) AND a.source_id = %s
              AND NOT EXISTS (SELECT 1 FROM hist.territory_shape x WHERE x.assertion_id = a.id)
              AND NOT EXISTS (SELECT 1 FROM hist.tie x WHERE x.assertion_id = a.id)
              AND NOT EXISTS (SELECT 1 FROM hist.polity x WHERE x.assertion_id = a.id)
              AND NOT EXISTS (SELECT 1 FROM hist.entity_name x WHERE x.assertion_id = a.id)
              AND NOT EXISTS (SELECT 1 FROM hist.entity_code x WHERE x.assertion_id = a.id)
              AND NOT EXISTS (SELECT 1 FROM hist.relation x WHERE x.assertion_id = a.id)
              AND NOT EXISTS (SELECT 1 FROM hist.event x WHERE x.assertion_id = a.id)
              AND NOT EXISTS (SELECT 1 FROM hist.equivalencia x WHERE x.assertion_id = a.id)
            RETURNING a.id)
           SELECT id FROM fuera""",
        (sin_uso, src))
    # Las nacidas en esta carga para una linde que la BD rechazó no existían antes.
    c["afirmaciones_borradas"] += sum(str(r[0]) not in afs.nuevas for r in cur.fetchall())


def _cerrojo(cur, f: Fuente) -> None:
    """Una carga por fuente: la segunda espera a que la primera confirme, y luego ve lo suyo.

    `concurrente=false` solo protege la cola, y `hist-*-sync` desde la terminal no pasa por ella.
    Sin esto, dos cargas solapadas duplican la capa para siempre y las recargas dicen «sin
    cambios». Con `_xact`, un `rollback` o una conexión caída lo sueltan solos.
    """
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"hist_fuentes:{f.source_id}",))


def _comprueba_freno(lote: Lote, c: Counter, *, permitir_borrado: bool = False) -> None:
    """¿Esta carga se lleva por delante la capa? Entonces no se confirma: lo decide una persona.

    Un parser que deja de entender la fuente da un lote casi vacío, y una versión rota, miles de
    rechazos. Sin esto, la capa se borraba, se hacía COMMIT y el comando acababa bien.
    """
    if permitir_borrado:
        return
    motivos: list[str] = []
    for que, previas, borradas in (
        ("lindes", c["lindes_previas"], c["lindes_borradas"] + c["lindes_borradas_con_su_unidad"]),
        ("unidades", c["unidades_previas"], c["unidades_borradas"]),
    ):
        if previas and borradas >= previas:
            motivos.append(f"se borrarían las {previas} {que} que había")
        elif borradas > max(UMBRAL_MINIMO_FRENO, UMBRAL_BORRADO * previas):
            motivos.append(f"se borrarían {borradas} de {previas} {que}")
    total, rechazadas = len(lote.lindes), c["lindes_rechazadas_bd"]
    if total and rechazadas >= total:
        motivos.append(f"la BD rechaza las {total} lindes del lote")
    elif rechazadas > max(UMBRAL_MINIMO_FRENO, UMBRAL_RECHAZO * total):
        motivos.append(f"la BD rechaza {rechazadas} de {total} lindes")
    if motivos:
        raise FrenoDeSeguridad(
            "; ".join(motivos) + ". No se ha confirmado nada. Si es lo que quieres, "
            "--permitir-borrado.", c)


def carga(
    conn: psycopg.Connection,
    f: Fuente,
    lote: Lote,
    *,
    dry_run: bool = False,
    progreso: Callable[[str], None] = lambda _: None,
    extra: Callable[[Any, Fuente, Lote, _Afirmaciones, Mapping[str, str], Counter], None]
    | None = None,
    permitir_borrado: bool = False,
) -> Counter:
    """Deja `hist.*` como dice el lote, en una sola transacción. Idempotente.

    Con `dry_run` hace todo y deshace: los contadores son los de verdad, y el freno de seguridad
    salta igual, porque un simulacro tiene que decir lo que haría la carga. Si algo falla, nada
    queda a medias: se deshace la transacción entera, también lo que la llamada traía sin
    confirmar (`ejecuta` registra ahí la captura).
    """
    try:
        return _carga(conn, f, lote, dry_run, progreso, extra, permitir_borrado)
    except Exception:
        conn.rollback()
        raise


def _carga(conn: psycopg.Connection, f: Fuente, lote: Lote, dry_run: bool,
           progreso: Callable[[str], None],
           extra: Callable[[Any, Fuente, Lote, _Afirmaciones, Mapping[str, str], Counter], None]
           | None, permitir_borrado: bool) -> Counter:
    _valida_lote(f, lote)
    if _lote_vacio(lote) and not permitir_borrado:
        raise FrenoDeSeguridad(f"{f.source_id}: el lote viene vacío. No se ha tocado nada. Si es "
                               "lo que quieres, --permitir-borrado.")
    read_source_license(conn, f.source_id)  # gate de licencia, como cualquier otra fuente
    c: Counter = Counter(lote.contadores)
    c["filas_informe"] = len(lote.informe)
    with conn.cursor() as cur:
        _exige_migracion(cur)
        _cerrojo(cur, f)
        cur.execute(
            """SELECT i.id, i.is_default FROM hist.interpretation i
                 JOIN hist.interpretacion_fuente p ON p.interpretation_id = i.id
                WHERE i.key = %s AND p.raw_source_id = %s""", (f.interpretacion, f.source_id))
        fila = cur.fetchone()
        if fila is None:
            raise SinMigracionError(
                f"{f.interpretacion}: sin política en hist.interpretacion_fuente (160)")
        if fila[1]:
            raise ValueError(f"{f.interpretacion} es la interpretación por defecto")
        interp_id = str(fila[0])
        _valida_tipos_de_unidad(cur, f, lote)
        src = _fuente(cur, f)
        afs = _Afirmaciones(cur, src, interp_id)
        progreso(f"   {len(lote.unidades)} unidades, {len(lote.lindes)} lindes, "
                 f"{len(lote.relaciones)} relaciones")
        cur.execute("""SELECT count(*) FROM hist.territory_shape sh
                         JOIN hist.interpretation_assertion ia ON ia.assertion_id = sh.assertion_id
                        WHERE ia.interpretation_id = %s""", (interp_id,))
        c["lindes_previas"] = cur.fetchone()[0]
        claves, territorios = _escribe_unidades(cur, f, lote, afs, c)
        rechazadas = _escribe_lindes(cur, f, lote, afs, territorios, c)
        _comprueba_freno(lote, c, permitir_borrado=permitir_borrado)
        _escribe_relaciones(cur, f, lote, afs, claves, c)
        if extra is not None:
            extra(cur, f, lote, afs, claves, c)
        _escribe_informe(cur, f, lote, claves, rechazadas, c)
        progreso("   casando identidad…")
        _escribe_identidad(cur, f, lote, afs, claves, interp_id, c, progreso)
        _limpia_afirmaciones(cur, src, afs, c)
        c["afirmaciones_cambiadas"] += afs.cambiadas
        if lote.version:
            cur.execute(
                """UPDATE hist.interpretacion_fuente
                      SET version=%s, version_ref=%s, atribucion=%s,
                          aviso=COALESCE(%s, aviso), cargado_en=now()
                    WHERE interpretation_id=%s""",
                (lote.version, Json(lote.version_ref), lote.atribucion or f.atribucion, lote.aviso,
                 interp_id))
    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    return c


def _valida_tipos_de_unidad(cur, f: Fuente, lote: Lote) -> None:
    """`polity_kind` no tiene restricción en la BD, y su vocabulario crece: se lee de ella."""
    cur.execute("SELECT key FROM hist.vocab WHERE kind = 'polity_kind'")
    validos = {r[0] for r in cur.fetchall()}
    malos = sorted({u.kind for u in lote.unidades} - validos)
    if malos:
        raise ValueError(f"{f.source_id}: polity_kind fuera de hist.vocab: {malos[:5]}")


#: Contadores que dicen que algo cambió: en un segundo run sobre lo mismo, todos a 0.
CONTADORES_DE_CAMBIO = (
    "unidades_nuevas", "unidades_cambiadas", "unidades_borradas", "nombres_nuevos",
    "nombres_cambiados", "nombres_borrados", "codigos_nuevos", "codigos_cambiados",
    "codigos_borrados", "lindes_nuevas", "lindes_cambiadas", "lindes_borradas",
    "relaciones_escritas", "relaciones_borradas", "equivalencias_nuevas",
    "equivalencias_cambiadas", "equivalencias_borradas", "equivalencias_humanas_perdidas",
    "identidad_revisada_escrita", "identidad_revisada_retirada",
    "afirmaciones_cambiadas",
    "afirmaciones_borradas",
)


def cambios(c: Mapping[str, int]) -> dict[str, int]:
    """Lo que cambió en esta carga. Vacío = segundo run sin cambios."""
    return {k: c[k] for k in CONTADORES_DE_CAMBIO if c.get(k)}


def _exige_captura_fijada(source_id: str, captura: Captura) -> None:
    """La regla 5, sin depender de que cada adaptador se acuerde.

    `Captura.sha256` tiene que ser el de `contenido`, y cada fichero fijado para esta fuente en el
    CSV tiene que venir en la captura, como `contenido` o como un anexo. Lo que no tiene fila en
    el CSV (cada GeoJSON de Historical Basemaps, que se fija por un índice) sigue siendo cosa del
    adaptador.
    """
    real = sha256(captura.contenido)
    if real != captura.sha256:
        raise VersionNoFijada(f"{source_id}: la captura dice tener sha256 {captura.sha256} y su "
                              f"contenido tiene {real}. No se ingiere.")
    filas = [p for p in pines() if p.source_id == source_id]
    if not filas:
        raise VersionNoFijada(f"{source_id}: sin versión fijada en hist_fuentes_versiones.csv")
    presentes = {real} | {sha256(x.contenido) for x in captura.extra.values()}
    for p in filas:
        if p.sha256 not in presentes:
            raise VersionNoFijada(
                f"{source_id}: la captura no trae {p.fichero} con el sha256 fijado ({p.version}: "
                f"{p.sha256}); trae {sorted(presentes)}. No se ingiere: revisa qué ha cambiado "
                "(licencia incluida) y actualiza catalogs/hist_fuentes_versiones.csv en una PR.")


def ejecuta(
    source_id: str,
    conn: psycopg.Connection,
    session: Any,
    *,
    archivo: Path | None = None,
    extra: Sequence[Path] = (),
    guardar: Path | None = None,
    dry_run: bool = False,
    cache_dir: Path | None = None,
    progreso: Callable[[str], None] = lambda _: None,
    permitir_borrado: bool = False,
) -> Counter:
    """El comando `hist-*-sync`: captura verificada → raw lake → normaliza → carga."""
    ad = adaptador(source_id)
    f = ad.FUENTE
    progreso(f"→ {f.titulo}: {'leyendo ' + str(archivo) if archivo else 'descargando'} …")
    captura = ad.capturar(session, archivo, extra)
    _exige_captura_fijada(source_id, captura)
    if guardar is not None:
        guardar.write_bytes(captura.contenido)
    lote = ad.normaliza(captura)
    if not dry_run:
        # Como hist-ohm-sync: un simulacro no registra la descarga. Todo en la transacción de la
        # carga, con su cerrojo: un freno de seguridad no deja una captura sin su carga.
        with conn.cursor() as cur:
            _cerrojo(cur, f)
        cache = cache_dir or Path("_cache")
        registrar_descarga(
            conn, source_id, captura.url, captura.contenido, captura.content_type,
            cache_dir=cache, blob_subdir=source_id,
            extension=captura.extension, agent_name=f"hist-fuentes/{source_id}",
            http_status=captura.http_status, headers={"sha256": captura.sha256},
        )
        for nombre, x in sorted(captura.extra.items()):
            registrar_descarga(
                conn, source_id, x.url, x.contenido, x.content_type,
                cache_dir=cache, blob_subdir=source_id,
                extension=x.extension, agent_name=f"hist-fuentes/{source_id}",
                http_status=x.http_status,
                headers={"sha256": sha256(x.contenido), "anexo": nombre},
            )
        # registrar_descarga deja el proveedor en attribution_text; la atribución de verdad es esta.
        with conn.cursor() as cur:
            cur.execute("""UPDATE raw.raw_documents SET attribution_text = %s
                            WHERE source_id = %s AND attribution_text IS DISTINCT FROM %s""",
                        (lote.atribucion or f.atribucion, source_id,
                         lote.atribucion or f.atribucion))
    return carga(conn, f, lote, dry_run=dry_run, progreso=progreso,
                 extra=getattr(ad, "carga_extra", None), permitir_borrado=permitir_borrado)


# ── Reconciliación entre fuentes (fase C) ─────────────────────────────────────
#
# Cada carga casa su fuente con OHM y no ve a las demás. Lo que solo se ve juntándolas son las
# contradicciones entre ellas. Nada de esto toca una equivalencia ni el mapa: abre dudas.
# Va después de cargar todas las fuentes, y se puede repetir.

_SQL_MISMO_NOMBRE_OTRO_DESTINO = """
    SELECT i.key, q.polity_id, q.destino_id, q.possible::text, n.name
      FROM hist.equivalencia q
      JOIN hist.interpretation i ON i.id = q.interpretation_id
      JOIN hist.v_name_interp n ON n.entity_id = q.polity_id AND n.interpretacion = i.key
                               AND n.is_primary
     WHERE q.relacion = 'misma'
"""

_SQL_MISMA_FUENTE_MISMO_DESTINO = """
    SELECT i.key, f.raw_source_id, a.polity_id, b.polity_id, a.destino_id, na.name, nb.name
      FROM hist.equivalencia a
      JOIN hist.equivalencia b ON b.destino_id = a.destino_id AND a.polity_id < b.polity_id
                              AND a.interpretation_id = b.interpretation_id
                              AND a.relacion = 'misma' AND b.relacion = 'misma'
                              AND (a.possible IS NULL OR b.possible IS NULL
                                   OR a.possible && b.possible)
      JOIN hist.interpretation i ON i.id = a.interpretation_id
      JOIN hist.interpretacion_fuente f ON f.interpretation_id = i.id
      LEFT JOIN hist.v_name_interp na ON na.entity_id = a.polity_id AND na.interpretacion = i.key
                                     AND na.is_primary
      LEFT JOIN hist.v_name_interp nb ON nb.entity_id = b.polity_id AND nb.interpretacion = i.key
                                     AND nb.is_primary
"""


def _licencia_mas_restrictiva(cur, fuentes: Iterable[str]) -> tuple[str, str]:
    """La fuente cuya licencia manda en una duda que se apoya en varias. NC antes que copyleft."""
    cur.execute("""SELECT raw_source_id, licencia_spdx FROM hist.v_interpretacion_licencia
                    WHERE raw_source_id = ANY(%s)
                    ORDER BY no_comercial DESC, copyleft DESC, raw_source_id LIMIT 1""",
                (sorted(set(fuentes)),))
    fila = cur.fetchone()
    return fila[0], fila[1]


#: Solo para la licencia de una duda de una sola fuente.
LICENCIAS_FUENTE = {"cliopatria": "CC-BY-4.0", "cshapes_2_0": "CC-BY-NC-SA-4.0",
                    "historical_basemaps": "GPL-3.0-only", "chronoatlas": "CC0-1.0"}


def reconcilia_dudas(cur) -> list[tuple[str, str, Propuesta]]:
    """Las contradicciones entre fuentes: `(raw_source_id, licencia, propuesta)`. Solo lee.

    1. Un cruce de ChronoAtlas dice que una unidad de CShapes es una de Cliopatria, y cada una
       está casada con una polity distinta en el mismo tiempo.
    2. Dos fuentes tienen una unidad del mismo nombre, y cada una la casa con una polity distinta.
    3. Dos unidades de una misma fuente, casadas con la misma polity en el mismo tiempo.
    """
    from .sources.cliopatria import slug_chronoatlas

    dudas: list[tuple[str, str, Propuesta]] = []
    cur.execute(_SQL_MISMO_NOMBRE_OTRO_DESTINO)
    filas = cur.fetchall()
    fuente_de = {"cliopatria": "cliopatria", "cshapes_2_0": "cshapes_2_0",
                 "historical_basemaps": "historical_basemaps", "chronoatlas": "chronoatlas"}

    # Se comparan en la BD y como texto: datetime.date no llega a las vigencias a. C.
    cache: dict[tuple[str | None, str | None], bool] = {}

    def _solapan(a: str | None, b: str | None) -> bool:
        if a is None or b is None:
            return True
        if (a, b) not in cache:
            cur.execute("SELECT %s::daterange && %s::daterange", (a, b))
            cache[(a, b)] = bool(cur.fetchone()[0])
        return cache[(a, b)]

    # 1. Cruces CShapes -> Cliopatria.
    clio: dict[str, list[tuple]] = defaultdict(list)
    for key, _pid, destino, rango, nombre in filas:
        if key == "cliopatria":
            clio[slug_chronoatlas(nombre)].append((str(destino), rango, nombre))
    cur.execute("""SELECT c.code, q.destino_id, q.possible::text
                     FROM hist.equivalencia q
                     JOIN hist.v_entity_code_interp c ON c.entity_id = q.polity_id
                          AND c.interpretacion = 'cshapes_2_0' AND c.scheme = 'cshapes_gw'
                    WHERE q.relacion = 'misma'""")
    gw: dict[str, list[tuple]] = defaultdict(list)
    for code, destino, rango in cur.fetchall():
        gw[code].append((str(destino), rango))
    cur.execute("""SELECT ref_origen, ref_destino FROM staging.hist_cruce
                    WHERE dataset = 'cshapes_2_0' AND tipo = 'same-state'
                      AND ref_destino LIKE 'cliopatria-%'""")
    cruces = cur.fetchall()
    fuente, lic = _licencia_mas_restrictiva(cur, ["cshapes_2_0", "cliopatria"])
    for ref_o, ref_d in cruces:
        for d_a, r_a in gw.get(ref_o.removeprefix("cshapes-"), ()):
            for d_b, r_b, nombre in clio.get(ref_d.removeprefix("cliopatria-"), ()):
                if d_a != d_b and _solapan(r_a, r_b):
                    dudas.append((fuente, lic, Propuesta(
                        f"reconcilia:{ref_o}|{ref_d}", "cruce_contradictorio",
                        f"ChronoAtlas dice que {ref_o} es {nombre}, pero cada una está casada con "
                        "una polity distinta en el mismo tiempo",
                        [d_a, d_b], {"cruce": [ref_o, ref_d]}, lic)))
    # 2. El mismo nombre en dos fuentes, con destinos distintos.
    por_nombre: dict[str, list[tuple]] = defaultdict(list)
    for key, _pid, destino, rango, nombre in filas:
        por_nombre[normaliza_nombre(nombre)].append((key, str(destino), rango, nombre))
    for norm, lista in sorted(por_nombre.items()):
        pares = sorted({
            (a[0], b[0], a[1], b[1]) for a in lista for b in lista
            if a[0] < b[0] and a[1] != b[1] and _solapan(a[2], b[2])})
        for ka, kb, da, db in pares:
            fuente, lic = _licencia_mas_restrictiva(cur, [fuente_de[ka], fuente_de[kb]])
            dudas.append((fuente, lic, Propuesta(
                f"reconcilia:{norm}|{ka}|{kb}|{da}|{db}", "conflicto",
                f"«{lista[0][3]}»: {ka} y {kb} lo casan con polities distintas en el mismo tiempo",
                [da, db], {"nombre": lista[0][3], "fuentes": [ka, kb]}, lic)))
    # 3. Dos unidades de una fuente, una sola polity.
    cur.execute(_SQL_MISMA_FUENTE_MISMO_DESTINO)
    for key, src, a, b, destino, na, nb in cur.fetchall():
        fuente, lic = src, LICENCIAS_FUENTE[src]
        dudas.append((fuente, lic, Propuesta(
            f"reconcilia:{key}|{a}|{b}", "casamiento_dudoso",
            f"{key}: «{na}» y «{nb}» están casadas con la misma polity en el mismo tiempo",
            [str(destino)], {"unidades": [str(a), str(b)]}, lic)))
    return dudas


def reconcilia(conn: psycopg.Connection, *, dry_run: bool = False,
               progreso: Callable[[str], None] = lambda _: None) -> Counter:
    """Deja en `staging.hist_identidad_propuesta` las contradicciones entre fuentes. Idempotente.

    Lo revisado no se pisa; lo pendiente que ya no sale se va. No toca `hist.equivalencia`: una
    duda no cambia lo que se pinta hasta que una persona la decide en
    `catalogs/hist_identidad_revisada.csv`.
    """
    c: Counter = Counter()
    with conn.cursor() as cur:
        _exige_migracion(cur)
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('hist_fuentes:reconcilia'))")
        dudas = reconcilia_dudas(cur)
        por_codigo = _destinos_por_codigo(cur)
        cur.execute("""SELECT id, unidad_ref, tipo, estado FROM staging.hist_identidad_propuesta
                        WHERE unidad_ref LIKE 'reconcilia:%'""")
        previas = {(u, t): (str(i), e) for i, u, t, e in cur.fetchall()}
        vivas: set[tuple[str, str]] = set()
        for fuente, lic, p in dudas:
            k = (p.unidad, p.tipo)
            vivas.add(k)
            c[f"propuestas:{p.tipo}"] += 1
            candidatos, clave = _candidatos_estables(p.candidatos, por_codigo)
            previa = previas.get(k)
            if previa is None:
                cur.execute(
                    """INSERT INTO staging.hist_identidad_propuesta (raw_source_id, unidad_ref,
                            tipo, candidatos, candidatos_clave, motivo, evidencia,
                            licencia_evidencia) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (fuente, p.unidad, p.tipo, Json(candidatos), clave, p.motivo,
                     Json(p.evidencia), lic))
                c["reconcilia_nuevas"] += 1
        fuera = [i for k, (i, e) in previas.items() if k not in vivas and e == "pendiente"]
        if fuera:
            cur.execute("DELETE FROM staging.hist_identidad_propuesta WHERE id = ANY(%s::uuid[])",
                        (fuera,))
            c["reconcilia_retiradas"] = cur.rowcount
    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    progreso(f"   {len(dudas)} contradicciones entre fuentes")
    return c


def resumen(c: Mapping[str, int]) -> str:
    return ", ".join(f"{k}={v}" for k, v in sorted(c.items()) if v)


# ── Vigilancia (S1): nunca se ingiere solo ────────────────────────────────────
#
# `forma = valor` hace que cualquier cambio salga como `estructural` en
# `vigilancia.clasificar`: marca la fuente para revisión y no encola nada. La primera
# observación es la `baseline`.


def _distinta_del_pin(source_id: str | None, observado: str | int | None,
                      fijado: Callable[[Pin], str | int | None]) -> bool:
    """¿Lo publicado ya no es lo fijado? `vigilancia.clasificar` no lo toma entonces como baseline.

    Sin esto, un cambio entre el pin y la primera pasada tras la carga quedaba como ya ingerido, y
    no se avisaba nunca. Si falta alguno de los dos valores no hay nada que comparar.
    """
    if source_id is None or observado is None:
        return False
    esperado = fijado(pin(source_id))
    return esperado is not None and esperado != observado


@dataclass(frozen=True)
class VigilaGitHub:
    """Último release (`tag`) o último commit de la rama por defecto, por la API de GitHub."""

    repo: str
    release: bool = False
    solo_revision: bool = True  # el watcher no encola nada: ver vigilancia.decidir
    #: Con qué fila de `hist_fuentes_versiones.csv` se compara.
    source_id: str | None = None

    def huella(self, session: Any, entradas: Sequence[Any]) -> Huella:
        ruta = "releases/latest" if self.release else "commits?per_page=1"
        r = session.get(f"https://api.github.com/repos/{self.repo}/{ruta}")
        datos = json.loads(r.content)
        valor = str(datos["tag_name"]) if self.release else str(datos[0]["sha"])
        h = hash_huella(self.repo, valor)
        detalle: dict[str, Any] = {"repo": self.repo, "observado": valor}
        if _distinta_del_pin(self.source_id, valor,
                             lambda p: p.version if self.release else p.ref):
            detalle["distinta_del_pin"] = True
        return Huella("release", h, forma=h, http_status=r.status, detalle=detalle)


@dataclass(frozen=True)
class VigilaHead:
    """ETag y Last-Modified de un fichero, sin bajarlo."""

    url: str
    solo_revision: bool = True  # el watcher no encola nada: ver vigilancia.decidir
    source_id: str | None = None

    def huella(self, session: Any, entradas: Sequence[Any]) -> Huella:
        r = session.head(self.url)
        cab = {k.lower(): v for k, v in r.headers.items()}
        valor = hash_huella(cab.get("etag", ""), cab.get("last-modified", ""),
                            cab.get("content-length", ""))
        detalle: dict[str, Any] = {"etag": cab.get("etag"),
                                   "last_modified": cab.get("last-modified")}
        # Del pin solo se sabe el tamaño: el sha256 no se puede comprobar sin bajar el fichero.
        tam = cab.get("content-length")
        if _distinta_del_pin(self.source_id, int(tam) if tam else None, lambda p: p.bytes):
            detalle["distinta_del_pin"] = True
        return Huella("head", valor, forma=valor, http_status=r.status, detalle=detalle)


#: Lo que el watcher sabe vigilar de estas fuentes. No son `SeriesSource`: no pasan por
#: `series-ingest`, y por eso nunca pueden encolar una ingesta.
VIGILABLES: dict[str, Any] = {
    "cliopatria": VigilaGitHub("Seshat-Global-History-Databank/cliopatria", release=True,
                               source_id="cliopatria"),
    "historical_basemaps": VigilaGitHub("aourednik/historical-basemaps",
                                        source_id="historical_basemaps"),
    "cshapes_2_0": VigilaHead("https://icr.ethz.ch/data/cshapes/CShapes-2.0.geojson",
                              source_id="cshapes_2_0"),
    "chronoatlas": VigilaGitHub("chronoatlas-org/chronoatlas", source_id="chronoatlas"),
}


def anio_de(d: date | str | None) -> str | None:
    return None if d is None else str(d)


_RE_ESPACIOS = re.compile(r"\s+")


def limpia_texto(t: Any) -> str:
    """Espacios (NBSP incluido) colapsados. Los NAME de las fuentes los traen de todo tipo."""
    if t is None:
        return ""
    return _RE_ESPACIOS.sub(" ", str(t).replace("\xa0", " ")).strip()
