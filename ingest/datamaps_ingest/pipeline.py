"""Driver genérico de la tubería de series → esquema canónico `indicadores`.

Implementa UNA sola vez las etapas comunes a toda fuente de series numéricas
(ver `docs/arquitectura-ingesta-normalizacion.md`):

  S2 captura  → raw.raw_documents + raw.raw_snapshots (+ blob inmutable en disco)
  S3/S4 parse → staging.normalization_runs (run_kind='parser')
  S5 validate → política de admisión; lo no resoluble va a staging.unmapped_raw_records
  S7 publish  → indicadores.fuente_serie (con licencia) + indicadores.observacion

Una fuente concreta (INE, FMI, …) solo aporta las TRES cosas que de verdad
cambian entre proveedores — `fetch`, `parse` y `admitir` — implementando el
protocolo `SeriesSource`. Todo lo demás (gate de licencia, blob, documento,
snapshot, run, upserts idempotentes, cierre del run) vive aquí y no se duplica.

Trazabilidad garantizada: cada observación enlaza serie_id (fuente) + snapshot_id
(captura raw) + run_id (normalización). La licencia se lee de raw.raw_sources y se
copia a cada serie, de modo que ninguna serie/dato existe sin licencia.
"""

from __future__ import annotations

import csv
import hashlib
import json
import traceback
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

import psycopg
from psycopg.types.json import Json

from . import catalog, licencias_serie, ops
from .db import bitacora_connection
from .net import PoliteResponse, PoliteSession

# ── Contrato de datos: qué tiene que producir el parser de una fuente ──────────


@runtime_checkable
class Dato(Protocol):
    """Una observación de una serie, ya en vocabulario canónico."""

    anyo: int
    periodo_codigo: str        # 'A', 'M12', 'T3'… tal cual lo da el proveedor
    periodo: str               # etiqueta canónica: '2025' | '2025-M12' | '2025-T3'
    valor: float | None        # None = dato no disponible
    tipo_dato: str
    fecha: Any                 # datetime.date | None


@runtime_checkable
class Serie(Protocol):
    """Una serie de un proveedor, ya en vocabulario canónico.

    Formaliza el duck typing que antes unía `ine.IneSerie` e `imf.ImfSerie`:
    cualquier dataclass con estos atributos se publica sin tocar el pipeline.

    **Atributo opcional `derivacion`** (migración 048): un `dict` cuando la serie
    NO la publica la fuente sino que la calculamos a partir de otras series de la
    misma captura — `{operacion, operandos, formula, factor}`. Va aquí y no en un
    parámetro del pipeline porque es una propiedad de la serie, y no se declara
    como atributo del protocolo para no romper a las fuentes que no lo usan (que
    son todas menos una): `_upsert_serie` lo lee con `getattr`. Sin él, la serie
    se publica como `observado`, que es lo que era el mundo hasta la 048.
    """

    cod: str                     # identificador de la serie EN EL PROVEEDOR
    nombre: str
    unidad: str
    nivel: str                   # pais|nacional|ccaa|provincia|municipio|desconocido
    codigo_ine: str | None       # código de ubicación (ISO-3 en país, INE en España)
    # Etiquetas CRUDAS del proveedor (Sexo, Grupo, Tipo de dato…). Definen la
    # VARIANTE en la capa web, así que van VACÍAS salvo que de verdad haya
    # variantes. No confundir con `fuente_serie.dimensiones` (migración 084),
    # que es vocabulario CONTROLADO y lo declara el catálogo, no la fuente.
    metadata: dict[str, str]
    datos: list[Any]             # list[Dato]


# ── Catálogo unificado de series ──────────────────────────────────────────────


@dataclass(frozen=True)
class CatalogEntry:
    """Una fila del catálogo de series, común a todas las fuentes.

    `serie_externa` es el identificador del recurso EN EL PROVEEDOR: id de tabla
    del INE, código WEO del FMI, indicador del Banco Mundial… `tipo` es el
    subtipo de recurso dentro del proveedor cuando este distingue (el INE separa
    'tabla' de 'serie'); vacío en fuentes que no lo necesitan.
    """

    source_id: str
    serie_externa: str
    indicador: str
    nombre: str
    periodicidad: str
    unidad: str
    tipo: str = ""
    notes: str = ""
    # Si se indica, solo se publican las series de ese nivel territorial; las de
    # otros niveles (p.ej. secciones censales del ADRH cuando solo queremos
    # municipios) se omiten limpiamente, sin inundar el bucket de no-mapeables.
    nivel_filtro: str = ""
    # Unidad en la que se PUBLICA el dato, con independencia de cómo la sirva el
    # proveedor. Dos series del mismo `indicador` deben compartirla o los
    # agregados mezclan escalas (ver `conflictos_de_unidad`).
    unidad_canonica: str = ""
    # Multiplicador de la fuente a la unidad canónica. El FMI da población en
    # millones y la unidad canónica es personas → 1000000.
    factor_canonico: float = 1.0
    # Expresión CONTROLADA de la serie (migración 084), como `k=v;k=v`:
    # `normalizacion=total;conversion=ppa;precios=corrientes;moneda=int$`.
    # Es lo que permite que un solo `indicador` publique varias formas del mismo
    # número (el PIB en dólares corrientes y en int$ de 2011 son la misma
    # magnitud expresada distinto) sin acuñar un código por combinación.
    # La declara el CATÁLOGO; `Serie.metadata` la declara la FUENTE. No se cruzan.
    dimensiones: str = ""

    @property
    def unidad_publicada(self) -> str:
        """Unidad que acaba en `indicadores.fuente_serie.unidad`."""
        return self.unidad_canonica or self.unidad

    @property
    def dims(self) -> dict[str, str]:
        """`dimensiones` como dict, listo para `fuente_serie.dimensiones`."""
        return dict(
            p.split("=", 1) for p in self.dimensiones.split(";") if p.strip()
        )

    @property
    def clave_dimensiones(self) -> str:
        """Clave canónica (orden estable) de la celda que ocupa esta serie."""
        d = self.dims
        return ";".join(f"{k}={d[k]}" for k in sorted(d))


def default_series_catalog_path() -> Path:
    return Path(__file__).resolve().parent.parent / "catalogs" / "series_catalog.csv"


def load_series_catalog(
    path: Path | None = None, *, source_id: str | None = None
) -> list[CatalogEntry]:
    """Carga el catálogo unificado de series, opcionalmente filtrado por fuente."""
    catalog_path = path or default_series_catalog_path()
    with catalog_path.open(newline="", encoding="utf-8") as fh:
        rows = [
            CatalogEntry(
                source_id=(r.get("source_id") or "").strip(),
                serie_externa=(r.get("serie_externa") or "").strip(),
                indicador=(r.get("indicador") or "").strip(),
                nombre=(r.get("nombre") or "").strip(),
                periodicidad=(r.get("periodicidad") or "").strip(),
                unidad=(r.get("unidad") or "").strip(),
                tipo=(r.get("tipo") or "").strip(),
                notes=(r.get("notes") or "").strip(),
                nivel_filtro=(r.get("nivel_filtro") or "").strip(),
                unidad_canonica=(r.get("unidad_canonica") or "").strip(),
                factor_canonico=float((r.get("factor_canonico") or "1").strip() or "1"),
                dimensiones=(r.get("dimensiones") or "").strip(),
            )
            for r in csv.DictReader(fh)
        ]
    for row in rows:
        if not row.source_id or not row.serie_externa or not row.indicador:
            raise ValueError(f"Entrada de catálogo de series inválida: {row!r}")
        if row.factor_canonico <= 0:
            raise ValueError(
                f"factor_canonico debe ser > 0 en {row.source_id}/{row.serie_externa}: "
                f"{row.factor_canonico!r}"
            )
        if row.factor_canonico != 1.0 and not row.unidad_canonica:
            raise ValueError(
                f"{row.source_id}/{row.serie_externa}: factor_canonico "
                f"{row.factor_canonico} sin `unidad_canonica`. Convertir sin declarar "
                f"la unidad destino deja el dato sin significado."
            )
        for par in row.dimensiones.split(";"):
            if par.strip() and "=" not in par:
                raise ValueError(
                    f"{row.source_id}/{row.serie_externa}: `dimensiones` mal formado "
                    f"en {par!r}. Formato: clave=valor;clave=valor. El vocabulario "
                    f"lo valida la BD (indicadores.dimension_valor)."
                )
    if not rows:
        raise ValueError(f"{catalog_path}: catálogo de series vacío")

    duplicadas = [
        k for k, n in Counter((r.source_id, r.serie_externa) for r in rows).items() if n > 1
    ]
    if duplicadas:
        raise ValueError(f"{catalog_path}: (source_id, serie_externa) duplicado: {duplicadas}")

    if source_id is not None:
        rows = [r for r in rows if r.source_id == source_id]
    return rows


def conflictos_de_unidad(
    rows: list[CatalogEntry],
) -> dict[tuple[str, str], set[str]]:
    """Celdas `(indicador, dimensiones)` cuyas series NO comparten unidad publicada.

    Es el invariante que sostiene los agregados: si dos series intercambiables
    llegan en escalas distintas, sumarlas o promediarlas produce un número sin
    significado. Fue un bug real (el FMI servía población en millones y el INE
    en personas bajo `indicador=poblacion`).

    Desde la migración 084 el invariante NO es «una unidad por indicador» —el
    PIB se publica a propósito en M US$, M int$, M€ y M LCU— sino «una unidad
    por CELDA»: dos series que ocupan la misma casilla del cubo tienen que ser
    intercambiables al dato, porque `preferencia_dato` elige entre ellas y lo
    haría entre escalas distintas sin avisar. Series con dimensiones distintas
    pueden y deben tener unidades distintas.
    """
    por_celda: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in rows:
        por_celda[(r.indicador, r.clave_dimensiones)].add(r.unidad_publicada)
    return {celda: us for celda, us in por_celda.items() if len(us) > 1}


# ── Contrato de fuente: los tres puntos de extensión ──────────────────────────

Decision = Literal["publicar", "filtrar", "no_mapeable"]


@dataclass(frozen=True)
class Admision:
    """Qué hacer con una serie parseada, y por qué.

    `filtrar` = fuera de alcance pero bien clasificada (no es un fallo: agregados
    del FMI, niveles territoriales que no queremos). `no_mapeable` = deberíamos
    saber colocarla y no sabemos → deja rastro en staging.unmapped_raw_records.
    """

    decision: Decision
    motivo: str = ""


PUBLICAR = Admision("publicar")


@dataclass(frozen=True)
class DiscoveredSeries:
    """Una serie que el proveedor declara disponible, aún SIN decidir nada.

    Es la salida de S0 (descubrimiento) y la entrada del mapeo S4: describe lo
    que la fuente ofrece, con su vocabulario y sus unidades sin normalizar. La
    decisión de qué indicador es y en qué unidad canónica va NO se toma aquí.
    """

    serie_externa: str
    label: str
    description: str = ""
    unidad_fuente: str = ""
    grupo: str = ""          # agrupación del proveedor (dataset del FMI, operación del INE…)
    fuente_label: str = ""   # nombre legible del informe/vintage concreto
    last_modified: str = ""


class SupportsDiscovery(Protocol):
    """Fuente capaz de enumerar su propio catálogo (S0).

    Opcional: no todo proveedor publica un catálogo legible por máquina. Las
    fuentes que no lo implementen simplemente no aparecen en `series-discover`.
    """

    def descubrir(self, session: PoliteSession) -> tuple[str, list[DiscoveredSeries]]:
        """Devuelve (url consultada, series disponibles)."""
        ...


# ── Vigilancia (S1): la huella de lo que la fuente publica ────────────────────


@dataclass(frozen=True)
class Huella:
    """Lo que un adaptador observa de una fuente SIN descargarla entera.

    Es la salida de `SupportsWatch.huella` y la entrada de `vigilancia.clasificar`:
    el watcher compara `valor` con la huella de lo ya ingerido y `forma` con la
    forma aceptada. No es el `snapshot_hash` de `raw_snapshots` (ese es el hash del
    blob transcrito, y para comparar hay que bajarlo).
    """

    metodo: str                      # head | api_fecha | release (como ops.calendario.metodo)
    valor: str                       # huella global de la fuente: igual = sin cambios
    # Huella por recurso o serie (diagnóstico: qué parte cambió).
    por_serie: dict[str, str] = field(default_factory=dict)
    # Forma de lo publicado (series, dimensiones, ficheros). '' = el adaptador no la
    # sabe. Si es un JSON `{recurso: forma}`, solo se comparan los recursos presentes en
    # las dos observaciones (añadir una entrada al catálogo no es un cambio estructural).
    forma: str = ""
    http_status: int | None = None
    # Lo que el adaptador quiera dejar en la bitácora. Claves con significado:
    # `no_catalogado`: recursos publicados que el catálogo aún no conoce (revisión).
    detalle: dict[str, Any] = field(default_factory=dict)


class SinSoporte(Exception):  # noqa: N818 - es un resultado (`sin_soporte`), no un fallo
    """El adaptador no puede vigilar esta fuente ahora (p. ej. el servidor no da
    validadores en HEAD). El watcher lo registra como `sin_soporte`, no como error."""


def hash_huella(*partes: str) -> str:
    """Huella estable de unas cuantas cadenas (SHA-256 hex; el separador NUL evita que
    `("ab", "c")` y `("a", "bc")` den lo mismo)."""
    h = hashlib.sha256()
    for p in partes:
        h.update(p.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def forma_json(formas: dict[str, str]) -> str:
    """Forma por recurso como JSON estable: lo que `vigilancia.formas_distintas` compara
    recurso a recurso (añadir un recurso al catálogo no es un cambio estructural)."""
    return json.dumps(dict(sorted(formas.items())), ensure_ascii=False, separators=(",", ":"))


class SupportsWatch(Protocol):
    """Fuente capaz de decir si ha cambiado sin bajarse todo (S1).

    Opcional y detectado con `hasattr`, como `SupportsDiscovery`: sin `huella`, la
    fuente solo se puede vigilar con el método `reingesta` del calendario.
    """

    def huella(self, session: Any, entradas: Sequence[CatalogEntry]) -> Huella:
        """`session` ofrece `get` y `head` como `PoliteSession`. `entradas` son las
        filas del catálogo de series de esta fuente. Una huella por FUENTE."""
        ...


DISCOVERY_FIELDS = [
    "source_id", "serie_externa", "grupo", "fuente_label",
    "unidad_fuente", "last_modified", "ya_catalogada", "label", "description",
]


def write_discovery_csv(
    path: Path,
    source_id: str,
    series: list[DiscoveredSeries],
    *,
    ya_catalogadas: set[str],
) -> int:
    """Vuelca el catálogo descubierto a un CSV de PROPUESTA.

    No es `series_catalog.csv` y no se ingiere: es el insumo del mapeo S4 y de la
    revisión humana. `ya_catalogada` marca lo que ya se está ingiriendo, para que
    la revisión se centre en lo nuevo.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=DISCOVERY_FIELDS)
        w.writeheader()
        for s in series:
            w.writerow({
                "source_id": source_id,
                "serie_externa": s.serie_externa,
                "grupo": s.grupo,
                "fuente_label": s.fuente_label,
                "unidad_fuente": s.unidad_fuente,
                "last_modified": s.last_modified,
                "ya_catalogada": "si" if s.serie_externa in ya_catalogadas else "no",
                "label": s.label,
                "description": s.description,
            })
    return len(series)


class SeriesSource(Protocol):
    """Lo que una fuente de series debe aportar al driver.

    Solo estos cuatro métodos varían entre proveedores; el resto del pipeline es
    común. Añadir una fuente nueva = implementar esto + filas en los catálogos.
    """

    source_id: str
    parser_version: str
    mapping_version: str
    agent_name: str
    blob_subdir: str
    content_type: str

    def preparar_ctx(self, conn: psycopg.Connection) -> Any:
        """Datos de BD que la política de admisión necesita, cargados una vez por run."""
        ...

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        """Descarga el recurso. Devuelve (url, respuesta, payload ya deserializado)."""
        ...

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        """Convierte el payload en series canónicas. NO filtra: eso es `admitir`."""
        ...

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: Any) -> Admision:
        """Política de admisión de una serie parseada."""
        ...


# ── Helpers compartidos (etapas comunes) ──────────────────────────────────────


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class LicenciaFuente:
    """Lo que `raw.raw_sources` dice de la licencia de una fuente.

    Antes era una tupla `(licencia, atribucion, atribucion_requerida)` consumida
    por posición; con los cuatro flags de la 078 la posición dejó de ser un
    contrato razonable. Los flags son TRI-ESTADO: `None` = no consta.
    """

    licencia: str
    atribucion: str
    atribucion_requerida: bool
    redistribuible: bool | None = None
    derivable: bool | None = None
    comercial: bool | None = None
    copyleft: bool | None = None
    #: `evidencia` | `inferida` | `manual` | None (sin clasificar).
    clasificacion: str | None = None


def read_source_license(conn: psycopg.Connection, source_id: str) -> LicenciaFuente:
    """Devuelve la licencia de la fuente (`LicenciaFuente`) desde raw.raw_sources.

    Es el *gate de licencia*: si la fuente no existe, no tiene licencia real o su
    licencia NO permite redistribuir, el pipeline aborta antes de escribir nada en
    canónica. Los flags a NULL (sin clasificar) NO abortan aquí: la fuente puede
    ingerirse, pero el CHECK de la 078 impide activarla y la app no la sirve
    mientras sigan a NULL (NULL cierra al servir).
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT license, provider, name, attribution_required, "
            "       redistribuible, derivable, comercial, copyleft, licencia_clasificacion "
            "FROM raw.raw_sources WHERE source_id = %s",
            (source_id,),
        )
        row = cur.fetchone()
    if row is None:
        raise RuntimeError(
            f"Fuente {source_id!r} no está en raw.raw_sources. "
            f"Ejecuta antes: cli catalog-load"
        )
    (license_name, provider, name, attribution_required,
     redistribuible, derivable, comercial, copyleft, clasificacion) = row
    if not license_name or license_name.strip() == "":
        raise RuntimeError(f"Fuente {source_id!r} sin licencia: no se puede publicar")
    if redistribuible is False:
        raise RuntimeError(
            f"Fuente {source_id!r}: su licencia no permite redistribuir "
            f"(redistribuible=false): no se puede publicar"
        )
    return LicenciaFuente(
        licencia=license_name,
        atribucion=f"{provider} — {name}",
        atribucion_requerida=bool(attribution_required),
        redistribuible=redistribuible,
        derivable=derivable,
        comercial=comercial,
        copyleft=copyleft,
        clasificacion=clasificacion,
    )


def _write_blob(cache_dir: Path, subdir: str, serie_externa: str, content: bytes) -> str:
    """Guarda el blob inmutable en disco y devuelve su storage_uri."""
    blob_dir = cache_dir / "raw" / subdir / serie_externa
    blob_dir.mkdir(parents=True, exist_ok=True)
    blob_path = blob_dir / f"{_sha256(content)}.json"
    if not blob_path.exists():
        blob_path.write_bytes(content)
    return str(blob_path)


def _upsert_document(
    conn: psycopg.Connection,
    source_id: str,
    url: str,
    license_name: str,
    atribucion: str,
    content_type: str,
) -> str:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO raw.raw_documents
                (source_id, document_url, title, retrieved_at, access_method,
                 content_type, license_at_retrieval, attribution_text)
            VALUES (%s, %s, %s, now(), 'api', %s, %s, %s)
            ON CONFLICT (source_id, document_url) DO UPDATE
                SET retrieved_at = now(),
                    license_at_retrieval = EXCLUDED.license_at_retrieval,
                    attribution_text = EXCLUDED.attribution_text
            RETURNING id
            """,
            (source_id, url, url, content_type, license_name, atribucion),
        )
        return cur.fetchone()[0]


def _insert_snapshot(
    conn: psycopg.Connection,
    document_id: str,
    *,
    content: bytes,
    storage_uri: str,
    http_status: int | None,
    headers: dict,
    agent_name: str,
) -> tuple[str, str, bool]:
    """Inserta el snapshot inmutable. Idempotente por (document_id, hash).

    Devuelve (snapshot_id, snapshot_hash, is_new).
    """
    snapshot_hash = _sha256(content)
    # Sin NUL: `content_sample` es `text` y Postgres no los admite. Un blob de
    # texto no los trae; uno binario (el ZIP del Nomenclátor) sí.
    sample = content[:500].decode("utf-8", errors="replace").replace("\x00", "")
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO raw.raw_snapshots
                (document_id, snapshot_hash, content_size_bytes, storage_uri,
                 fetch_agent, agent_kind, http_status, headers, content_sample)
            VALUES (%s, %s, %s, %s, %s, 'capturer', %s, %s, %s)
            ON CONFLICT (document_id, snapshot_hash) DO NOTHING
            RETURNING id
            """,
            (document_id, snapshot_hash, len(content), storage_uri,
             agent_name, http_status, Json(headers), sample),
        )
        row = cur.fetchone()
        if row is not None:
            return row[0], snapshot_hash, True
        cur.execute(
            "SELECT id FROM raw.raw_snapshots WHERE document_id=%s AND snapshot_hash=%s",
            (document_id, snapshot_hash),
        )
        return cur.fetchone()[0], snapshot_hash, False


def registrar_descarga(
    conn: psycopg.Connection,
    source_id: str,
    url: str,
    content: bytes,
    content_type: str,
    *,
    cache_dir: Path,
    blob_subdir: str,
    extension: str,
    agent_name: str,
    http_status: int | None = 200,
    headers: dict | None = None,
) -> tuple[str, str, bool]:
    """Deja en el raw lake una descarga que NO es una serie de indicadores.

    Para las fuentes que alimentan `geo.*` (el Nomenclátor del IGN) y no pasan
    por `run_ingest`: mismo documento y mismo snapshot inmutable, sin
    `normalization_run`. Pasa por el gate de licencia igual que `run_ingest`.

    El blob va a `<cache_dir>/raw/<blob_subdir>/<sha256>.<extension>`. Idempotente
    por `(document_id, sha256)`: volver a registrar los mismos bytes devuelve el
    snapshot que ya existía. Devuelve `(snapshot_id, sha256, es_nuevo)`.
    `http_status=None` para un fichero que no llegó por HTTP (descarga manual).
    """
    lic = read_source_license(conn, source_id)
    blob_dir = cache_dir / "raw" / blob_subdir
    blob_dir.mkdir(parents=True, exist_ok=True)
    blob_path = blob_dir / f"{_sha256(content)}.{extension.lstrip('.')}"
    if not blob_path.exists():
        blob_path.write_bytes(content)
    document_id = _upsert_document(
        conn, source_id, url, lic.licencia, lic.atribucion, content_type
    )
    return _insert_snapshot(
        conn, document_id, content=content, storage_uri=str(blob_path),
        http_status=http_status, headers=headers or {}, agent_name=agent_name,
    )


class RunLogger:
    """Bitácora de `staging.normalization_runs` sobre una conexión **lateral**.

    Existe por un fallo de diseño concreto que arregla: antes el run se abría en
    la misma transacción que hacía los upserts, así que cuando el parser lanzaba,
    el rollback se llevaba por delante el run, el snapshot y el documento. Un
    fallo no dejaba **ningún** rastro en la BD — solo un traceback en stdout que
    nadie volvía a ver. Era imposible pintar un rojo honesto en ninguna pantalla.

    Escribiendo el estado del run por una conexión en autocommit, el rollback del
    trabajo no toca la bitácora: queda `status='failed'` con su motivo, apuntando
    al snapshot que sí sobrevivió. Que es exactamente lo que hace falta para
    reintentar sin volver a descargar.

    No se usan savepoints porque no sobreviven al rollback del bloque exterior, y
    no basta con "abrir el run en su propia transacción" porque el FK
    `normalization_runs.snapshot_id` no vería un snapshot aún sin confirmar.
    """

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def open_run(
        self,
        source_id: str,
        snapshot_id: str,
        input_hash: str,
        *,
        agent_name: str,
        parser_version: str,
        mapping_version: str,
        job_id: int | None = None,
        run_kind: str = "parser",
    ) -> str:
        # `run_kind`: 'publisher' para lo que publica a partir de lo ya normalizado sin
        # parsear nada (hist-reparto, 143); el resto de la tuberia es 'parser'.
        with self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO staging.normalization_runs
                    (source_id, snapshot_id, run_kind, agent_name, parser_version,
                     mapping_version, input_hash, status, job_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'running', %s)
                RETURNING id
                """,
                (source_id, snapshot_id, run_kind, agent_name, parser_version,
                 mapping_version, input_hash, job_id),
            )
            return cur.fetchone()[0]

    def close_run(self, run_id: str, *, status: str, validations: dict) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE staging.normalization_runs "
                "SET status=%s, validations=%s, finished_at=now() WHERE id=%s",
                (status, Json(validations), run_id),
            )

    def fail_run(self, run_id: str, *, decision_reason: str, validations: dict) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE staging.normalization_runs
                   SET status='failed',
                       decision_reason=left(%s, 2000),
                       validations=%s,
                       finished_at=now()
                 WHERE id=%s
                """,
                (decision_reason, Json(validations), run_id),
            )


@contextmanager
def run_logger() -> Iterator[RunLogger]:
    with bitacora_connection() as conn:
        yield RunLogger(conn)


def _upsert_serie(
    conn: psycopg.Connection,
    *,
    source_id: str,
    serie: Serie,
    entry: CatalogEntry,
    url: str,
    licencia: str,
    atribucion: str,
    atribucion_requerida: bool,
) -> int:
    # Serie DERIVADA (migración 048): la calculamos nosotros a partir de otras
    # series de la misma captura. Si el parser no lo dice, es observada — que es lo
    # que eran todas hasta ahora.
    derivacion = getattr(serie, "derivacion", None) or {}
    # Una serie puede declarar su `calculo` (143: `repartido`, que tambien lleva
    # derivacion pero con otra forma). Sin declararlo, manda la derivacion.
    calculo = getattr(serie, "calculo", None) or ("derivado" if derivacion else "observado")
    # Excepciones de licencia de ESTA serie (dueño: catalogs/series_licencias.csv).
    # Todo None = hereda de la fuente; se escriben siempre para que quitar una
    # excepción del CSV también la quite de la BD. Una serie que trae sus propios
    # flags (`licencias`: la repartida por proxy, 149, combina los del origen y los
    # del proxy) manda sobre el CSV.
    lic = getattr(serie, "licencias", None) or licencias_serie.flags_de_serie(
        entry.source_id, entry.serie_externa)

    # `frecuencia` (176, FK a indicadores.frecuencia) y `periodicidad` (el texto de antes, que
    # la app aún lee) van iguales: el trigger trg_fuente_serie_frecuencia lo exige.
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO indicadores.fuente_serie
                (source_id, serie_externa, indicador, nombre, unidad, periodicidad,
                 frecuencia, nivel, url, licencia, atribucion, atribucion_requerida,
                 metadata, dimensiones, calculo, derivacion,
                 redistribuible, derivable, comercial, copyleft, actualizado_en)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, now())
            ON CONFLICT (source_id, serie_externa) DO UPDATE
                SET indicador = EXCLUDED.indicador,
                    nombre = EXCLUDED.nombre,
                    unidad = EXCLUDED.unidad,
                    periodicidad = EXCLUDED.periodicidad,
                    frecuencia = EXCLUDED.frecuencia,
                    nivel = EXCLUDED.nivel,
                    url = EXCLUDED.url,
                    licencia = EXCLUDED.licencia,
                    atribucion = EXCLUDED.atribucion,
                    atribucion_requerida = EXCLUDED.atribucion_requerida,
                    metadata = EXCLUDED.metadata,
                    dimensiones = EXCLUDED.dimensiones,
                    calculo = EXCLUDED.calculo,
                    derivacion = EXCLUDED.derivacion,
                    redistribuible = EXCLUDED.redistribuible,
                    derivable = EXCLUDED.derivable,
                    comercial = EXCLUDED.comercial,
                    copyleft = EXCLUDED.copyleft,
                    actualizado_en = now()
            RETURNING id
            """,
            (source_id, serie.cod, entry.indicador, serie.nombre,
             entry.unidad_publicada or serie.unidad, entry.periodicidad, entry.periodicidad,
             serie.nivel, url, licencia, atribucion, atribucion_requerida, Json(serie.metadata),
             Json(entry.dims), calculo, Json(derivacion),
             lic["redistribuible"], lic["derivable"], lic["comercial"], lic["copyleft"]),
        )
        return cur.fetchone()[0]


# El WHERE del DO UPDATE salta las filas que ya están igual: re-ingerir una captura
# sin cambios (mismo snapshot, que `_insert_snapshot` reutiliza por hash) no reescribe
# millones de tuplas idénticas, con su WAL, sus índices y su autovacuum. `snapshot_id`
# entra en la comparación para no romper el linaje: una captura NUEVA sigue
# reclamando todas sus observaciones aunque el valor no cambie. Lo que se queda sin
# tocar en una fila saltada es `run_id`/`actualizado_en`, que siguen apuntando al
# run que la escribió desde ESE mismo snapshot. `_upsert_observaciones` no usa el
# rowcount (cuenta las filas publicadas, no las escritas).
#
# `entidad_id` (el último parámetro) la resuelve el pipeline por lotes antes de escribir
# (`resolver_entidades`, ING-66); con NULL la sigue resolviendo el trigger fila a fila
# (trg_observacion_entidad, 172), que es lo que hacía siempre. NO está en el DO UPDATE: una fila
# que ya existe conserva su entidad, como antes (el trigger tampoco la cambia si el nivel y el
# código no cambian). `fecha` NULL la pone el trigger de la 176 (el primer día del periodo).
OBSERVACION_SQL = """
    INSERT INTO indicadores.observacion
        (serie_id, nivel, codigo_ine, periodo, anyo, periodo_codigo,
         fecha, valor, tipo_dato, snapshot_id, run_id, actualizado_en, entidad_id)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now(), %s)
    ON CONFLICT (serie_id, nivel, codigo_ine, periodo) DO UPDATE
        SET valor = EXCLUDED.valor,
            tipo_dato = EXCLUDED.tipo_dato,
            fecha = EXCLUDED.fecha,
            snapshot_id = EXCLUDED.snapshot_id,
            run_id = EXCLUDED.run_id,
            actualizado_en = now()
        WHERE (observacion.valor, observacion.tipo_dato, observacion.fecha,
               observacion.snapshot_id)
              IS DISTINCT FROM
              (EXCLUDED.valor, EXCLUDED.tipo_dato, EXCLUDED.fecha, EXCLUDED.snapshot_id)
"""


def _a_unidad_canonica(valor: float | None, factor: float) -> float | None:
    """Escala el valor del proveedor a la unidad canónica. `None` se conserva:
    un dato no disponible no es un cero."""
    if valor is None:
        return None
    return valor if factor == 1.0 else valor * factor


def _upsert_observaciones(
    conn: psycopg.Connection,
    serie_db_id: int,
    serie: Serie,
    snapshot_id: str,
    run_id: str,
    *,
    factor: float = 1.0,
    entidad_id: int | None = None,
) -> int:
    """Publica las observaciones de una serie en un solo `executemany`.

    `entidad_id`: la entidad de (nivel, código) de la serie, ya resuelta por lotes
    (`resolver_entidades`). Sin ella (None) la resuelve el trigger de la BD fila a fila.

    psycopg3 lo ejecuta en pipeline mode: un roundtrip por lote en vez de uno por
    fila. Medido contra la BD de dev sobre las 11.009 observaciones de LP: 3,95 s
    fila a fila vs 2,42 s por lotes (**×1,6**), o ~7 min vs ~4 min extrapolado a
    los 1,2 M de observaciones de todo el catálogo del FMI.

    La mejora es real pero modesta, y conviene no exagerarla: con la BD en la
    misma red Docker la latencia de roundtrip es pequeña y el coste dominante es
    Postgres resolviendo el upsert. Si algún día la BD queda al otro lado de una
    red con latencia, esta diferencia crece mucho.
    """
    filas = [
        (serie_db_id, serie.nivel, serie.codigo_ine, d.periodo, d.anyo,
         d.periodo_codigo, d.fecha, _a_unidad_canonica(d.valor, factor), d.tipo_dato,
         snapshot_id, run_id, entidad_id)
        for d in serie.datos
    ]
    if not filas:
        return 0
    with conn.cursor() as cur:
        cur.executemany(OBSERVACION_SQL, filas)
    return len(filas)


def _codigo_raiz(conn: psycopg.Connection) -> str:
    """Código de la raíz de geo.* (ISO-2, hoy `ES`): el que lleva el nivel `nacional`.

    Se lee de la BD (`indicadores.codigo_raiz()`, migración 105) en vez de fijarlo
    aquí: es la misma fuente de la que tira el trigger de compatibilidad, así que
    el cargador y la BD no pueden discrepar.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT indicadores.codigo_raiz()")
        codigo = cur.fetchone()[0]
    if not codigo:
        raise RuntimeError("geo.nacion no tiene raíz: no hay código para el nivel nacional")
    return codigo


#: Cuántos códigos (o entradas) se nombran en un error de los de abajo, por nivel; el recuento
#: va siempre entero.
TOPE_CODIGOS = 20


# ── Frecuencia de la serie (176) ──────────────────────────────────────────────


class FrecuenciaDesconocidaError(ValueError):
    """Una entrada del catálogo declara una periodicidad que no es de indicadores.frecuencia."""


def frecuencias(conn: psycopg.Connection) -> list[str]:
    """Las frecuencias válidas (`indicadores.frecuencia`, 176), de la más larga a la más corta.

    El vocabulario vive en la BD y no aquí: es la tabla a la que apunta la FK de
    `fuente_serie.frecuencia`, así que el pipeline y la BD no pueden discrepar.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT clave FROM indicadores.frecuencia ORDER BY orden")
        return [r[0] for r in cur.fetchall()]


def exigir_frecuencias(conn: psycopg.Connection, entradas: Sequence[CatalogEntry]) -> None:
    """Falla antes de descargar ni escribir nada si alguna entrada declara una periodicidad que
    no es una frecuencia de la BD (la FK de la 176 lo rechazaría a mitad de la carga)."""
    validas = frecuencias(conn)
    malas = sorted({(e.source_id, e.serie_externa, e.periodicidad)
                    for e in entradas if e.periodicidad not in validas})
    if malas:
        lista = "; ".join(f"{s}/{x}: {p!r}" for s, x, p in malas[:TOPE_CODIGOS])
        mas = f" y {len(malas) - TOPE_CODIGOS} más" if len(malas) > TOPE_CODIGOS else ""
        raise FrecuenciaDesconocidaError(
            f"{len(malas)} entrada(s) del catálogo de series con una periodicidad que no es una "
            f"de indicadores.frecuencia ({', '.join(validas)}): {lista}{mas}. Corrige "
            f"series_catalog.csv; no se ha descargado ni escrito nada.")


# ── Entidades por lotes (ING-66) ──────────────────────────────────────────────

#: Pares (nivel, código) por consulta al resolver.
LOTE_RESOLVER = 5000

# La misma función que usa el trigger de la 172 (indicadores.resolver_entidad: el esquema del
# nivel en indicadores.nivel_esquema, su esquema alterno o su entidad fija, y el código en
# geo.entidad_por_codigo; o una referencia `entidad:id:N`), sin fecha, como el trigger: por
# construcción, la misma entidad_id que habría puesto él. Una vez por par distinto y no una por
# fila. El esquema del nivel viaja para el mensaje de error.
RESOLVER_SQL = """
    SELECT t.nivel, t.codigo, indicadores.resolver_entidad(t.nivel, t.codigo),
           ne.esquema, ne.esquema_alterno
      FROM unnest(%s::text[], %s::text[]) AS t(nivel, codigo)
      LEFT JOIN indicadores.nivel_esquema ne ON ne.nivel = t.nivel
"""


class CodigosSinEntidadError(RuntimeError):
    """Hay observaciones cuyo (nivel, código) no resuelve ninguna entidad: no se escribe nada.

    `sin_entidad`: {nivel: códigos}; `esquemas`: {nivel: cómo se leen sus códigos}.
    """

    def __init__(self, origen: str, sin_entidad: dict[str, list[str | None]],
                 esquemas: dict[str, str]) -> None:
        self.origen = origen
        self.sin_entidad = sin_entidad
        total = sum(len(c) for c in sin_entidad.values())
        lineas = []
        for nivel in sorted(sin_entidad):
            codigos = sorted(sin_entidad[nivel], key=lambda c: (c is None, c or ""))
            nombrados = ", ".join(repr(c) for c in codigos[:TOPE_CODIGOS])
            mas = f" y {len(codigos) - TOPE_CODIGOS} más" if len(codigos) > TOPE_CODIGOS else ""
            lineas.append(f"  {nivel} ({esquemas.get(nivel) or 'sin esquema'}; "
                          f"{len(codigos)}): {nombrados}{mas}")
        super().__init__(
            f"{origen}: {total} código(s) de {len(sin_entidad)} nivel(es) no resuelven ninguna "
            f"entidad (indicadores.resolver_entidad); no se ha escrito nada de esta carga.\n"
            + "\n".join(lineas)
            + "\nDa de alta la entidad o su código en geo.entidad_codigo, o deja la serie fuera "
              "en admitir() (filtrar / no_mapeable).")


def resolver_entidades(
    conn: psycopg.Connection, pares: Sequence[tuple[str, str | None]]
) -> tuple[dict[tuple[str, str | None], int | None], dict[str, str]]:
    """La entidad de cada (nivel, código) distinto, por lotes, y el esquema de cada nivel.

    Devuelve ({(nivel, código): entidad_id o None}, {nivel: «esquema[/alterno]»}).
    """
    distintos = sorted(set(pares), key=lambda p: (p[0], p[1] is None, p[1] or ""))
    entidades: dict[tuple[str, str | None], int | None] = {}
    esquemas: dict[str, str] = {}
    with conn.cursor() as cur:
        for i in range(0, len(distintos), LOTE_RESOLVER):
            trozo = distintos[i:i + LOTE_RESOLVER]
            cur.execute(RESOLVER_SQL, ([n for n, _ in trozo], [c for _, c in trozo]))
            for nivel, codigo, entidad, esquema, alterno in cur.fetchall():
                entidades[(nivel, codigo)] = entidad
                if esquema:
                    esquemas[nivel] = esquema + (f"/{alterno}" if alterno else "")
    return entidades, esquemas


def _entidades_de_la_carga(
    conn: psycopg.Connection, origen: str, series: Sequence[Any]
) -> dict[tuple[str, str | None], int | None]:
    """Resuelve las entidades de las series que van a escribir observaciones; si alguna no
    resuelve, `CodigosSinEntidadError` antes de escribir nada. Las series sin datos no cuentan
    (no escriben ninguna observación, y hoy tampoco fallan)."""
    pares = [(s.nivel, s.codigo_ine) for s in series if s.datos]
    if not pares:
        return {}
    entidades, esquemas = resolver_entidades(conn, pares)
    sin: dict[str, list[str | None]] = defaultdict(list)
    for (nivel, codigo), entidad in entidades.items():
        if entidad is None:
            sin[nivel].append(codigo)
    if sin:
        raise CodigosSinEntidadError(origen, dict(sin), esquemas)
    return entidades


def _podar_observaciones(conn: psycopg.Connection, serie_db_id: int, serie: Serie) -> int:
    """Borra las observaciones de la serie cuyo periodo NO viene en esta captura.

    Solo para fuentes que lo piden (`poda_periodos`): las que dejan de emitir los
    periodos sin dato (el WDI, que antes guardaba el rectángulo de nulos). Para las
    demás, un periodo ausente puede ser una captura parcial, y borrar sería perder
    datos. Se limita al nivel de la serie: una serie no comparte observaciones con
    otra, pero el filtro deja escrito qué se está podando.
    """
    periodos = [d.periodo for d in serie.datos]
    with conn.cursor() as cur:
        cur.execute(
            """
            DELETE FROM indicadores.observacion
             WHERE serie_id = %s AND nivel = %s
               AND codigo_ine IS NOT DISTINCT FROM %s
               AND NOT (periodo = ANY(%s))
            """,
            (serie_db_id, serie.nivel, serie.codigo_ine, periodos),
        )
        return cur.rowcount


def _register_unmapped(
    conn: psycopg.Connection,
    source_id: str,
    snapshot_id: str,
    run_id: str,
    serie: Serie,
    reason: str,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO staging.unmapped_raw_records
                (source_id, snapshot_id, run_id, reason, raw_pointer, sample_payload)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (source_id, snapshot_id, run_id, reason,
             Json({"serie": serie.cod}),
             Json({"nombre": serie.nombre, "metadata": serie.metadata})),
        )


# ── Resultado y driver ────────────────────────────────────────────────────────


def _contadores(series: Sequence[Any], n: Counter) -> dict[str, int]:
    """Los cinco contadores que van a `normalization_runs.validations`.

    Mismo diccionario en el cierre y en el fallo: si algo revienta a mitad, lo
    contado hasta ahí es información útil (¿había publicado ya 40 series?), no
    ruido que convenga descartar.
    """
    return {
        "series_total": len(series),
        "series_publicadas": n["publicadas"],
        "series_no_mapeadas": n["no_mapeadas"],
        "series_filtradas": n["filtradas"],
        "observaciones": n["observaciones"],
        "observaciones_podadas": n["podadas"],
    }


@dataclass
class IngestResult:
    source_id: str
    serie_externa: str
    indicador: str
    series_total: int
    series_publicadas: int
    series_no_mapeadas: int
    series_filtradas: int
    observaciones: int
    snapshot_nuevo: bool


@dataclass(frozen=True)
class RefrescoCatalogo:
    """Resultado de refrescar el catálogo materializado."""

    ms: int
    n_variantes: int
    n_serie_nivel: int


def refrescar_catalogo(
    conn: psycopg.Connection, *, concurrente: bool = True
) -> RefrescoCatalogo:
    """Reconstruye el catálogo de indicadores que sirve la web.

    **Por qué esto existe.** `/api/indicadores` sin parámetros —el selector de
    indicadores, es decir la portada— se calculaba recorriendo entera
    `indicadores.observacion` en cada petición: ~16 s de SQL puro con 2,88 M de
    observaciones, y creciendo linealmente con lo que ingerimos. La migración 050
    lo pasó a dos vistas materializadas. El precio de esa mudanza es que ahora hay
    un derivado que alguien tiene que mantener al día, y ese alguien somos
    nosotros: el catálogo cambia exactamente cuando publicamos datos.

    **Dónde se llama.** Al final de `series-ingest`, una vez por fuente y no una
    vez por serie: el refresco cuesta ~7 s y una fuente son cientos de entradas de
    catálogo, así que hacerlo por entrada multiplicaría por cien un trabajo que
    solo hace falta al final. Y a mano con `catalogo-refrescar`, que es lo que hay
    que ejecutar después de tocar `indicadores.observacion` por fuera del pipeline
    (una migración que borra series, un arreglo puntual).

    **No es fatal si falla.** Un refresco que no sale deja el catálogo *desfasado*,
    no roto: la web sigue sirviendo la versión anterior, que es justamente lo que
    da `REFRESH ... CONCURRENTLY`. Por eso quien llama puede avisar y seguir en vez
    de tirar abajo una ingesta que ya publicó sus datos correctamente.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ms, n_variantes, n_serie_nivel"
            "  FROM indicadores.refrescar_catalogo(%s)",
            (concurrente,),
        )
        ms, n_var, n_sn = cur.fetchone()
    conn.commit()
    return RefrescoCatalogo(ms=ms or 0, n_variantes=n_var or 0, n_serie_nivel=n_sn or 0)


def run_ingest(
    conn: psycopg.Connection,
    session: PoliteSession,
    source: SeriesSource,
    entry: CatalogEntry,
    cache_dir: Path,
    *,
    opciones: dict[str, Any] | None = None,
    bitacora: RunLogger | None = None,
) -> IngestResult:
    """Captura, normaliza y publica una entrada de catálogo, de forma idempotente
    y con trazabilidad/licencia completas.

    Es el ÚNICO camino de publicación de series: INE, FMI y cualquier fuente
    futura pasan por aquí. Lo específico del proveedor está en `source`.

    **Dos transacciones, a propósito.** La captura (documento + snapshot) se
    confirma en cuanto existe, antes de parsear: es un hecho inmutable del raw
    lake y no tiene por qué evaporarse porque el parser esté roto. Además
    `_insert_snapshot` es idempotente por `(document_id, snapshot_hash)`, así que
    confirmar ahí no puede duplicar nada y ahorra volver a descargar en el
    reintento. La normalización va en una segunda transacción que sí se revierte
    entera si algo falla; el run queda registrado como `failed` por la bitácora,
    que escribe en su propia conexión (ver `RunLogger`).

    **Límite conocido:** si lo que falla es la *captura* (la fuente devuelve 404,
    la red se cae), no hay snapshot al que colgar un run, así que no se crea
    ninguno. Ese fallo queda registrado en `ops.job` con su traceback en
    `ops.job_log`, no en `staging.normalization_runs`. Consecuencia para quien
    consulte el estado de una fuente: hay que mirar **jobs y runs**, no solo
    runs, o una fuente que ni siquiera se deja descargar parecerá sana.
    """
    # La frecuencia, antes de nada: una periodicidad que la BD no conoce rompería la carga a
    # mitad (FK de fuente_serie.frecuencia, 176) después de descargar.
    exigir_frecuencias(conn, [entry])
    lic = read_source_license(conn, source.source_id)
    ctx = source.preparar_ctx(conn)

    url, resp, payload = source.fetch(session, entry, opciones or {})
    content = resp.content

    storage_uri = _write_blob(cache_dir, source.blob_subdir, entry.serie_externa, content)
    document_id = _upsert_document(
        conn, source.source_id, url, lic.licencia, lic.atribucion, source.content_type
    )
    snapshot_id, snapshot_hash, is_new = _insert_snapshot(
        conn, document_id, content=content, storage_uri=storage_uri,
        http_status=resp.status, headers=resp.headers, agent_name=source.agent_name,
    )
    # Cierre de la etapa de captura: a partir de aquí, pase lo que pase, la
    # evidencia queda en el raw lake y el run podrá apuntar a ella.
    conn.commit()

    with ExitStack() as stack:
        if bitacora is None:
            bitacora = stack.enter_context(run_logger())
        run_id = bitacora.open_run(
            source.source_id, snapshot_id, snapshot_hash,
            agent_name=source.agent_name, parser_version=source.parser_version,
            mapping_version=source.mapping_version, job_id=ops.job_actual(),
        )

        n = Counter()
        series: list[Any] = []
        codigo_raiz: str | None = None
        try:
            series = source.parse(payload, entry)
            # Dos pasadas. La primera decide sin escribir nada: admisión, código de la raíz y
            # la entidad de cada (nivel, código) por lotes (ING-66); si alguno no resuelve, la
            # carga falla aquí con la lista, antes de la primera fila. La segunda escribe, en
            # el orden de siempre.
            plan: list[tuple[Any, Admision | None]] = []
            for serie in series:
                if not serie.cod:
                    # Sin identificador en el proveedor no hay serie que publicar
                    # ni que investigar: fuera de alcance, pero contabilizado
                    # (antes se perdía).
                    n["filtradas"] += 1
                    continue

                admision = source.admitir(serie, entry, ctx)
                if admision.decision == "filtrar":
                    n["filtradas"] += 1
                    continue
                if admision.decision == "no_mapeable":
                    plan.append((serie, admision))
                    continue

                if serie.nivel == "nacional" and serie.codigo_ine is None:
                    # Los parsers dicen «nacional» sin territorio; la BD exige el
                    # código desde la 105 (la raíz de geo.*, hoy ES). Se pone aquí
                    # y no en el trigger de compatibilidad para que la poda, que
                    # filtra por código, vea las mismas filas que el upsert.
                    if codigo_raiz is None:
                        codigo_raiz = _codigo_raiz(conn)
                    serie.codigo_ine = codigo_raiz
                plan.append((serie, None))

            entidades = _entidades_de_la_carga(
                conn, f"{source.source_id}/{entry.serie_externa}",
                [serie for serie, admision in plan if admision is None])

            for serie, admision in plan:
                if admision is not None:
                    _register_unmapped(
                        conn, source.source_id, snapshot_id, run_id, serie, admision.motivo
                    )
                    n["no_mapeadas"] += 1
                    continue

                # Los cuatro flags NO se copian a la serie: `fuente_serie` solo
                # guarda la EXCEPCION por serie (NULL = hereda de la fuente) y
                # el valor efectivo lo resuelve `v_observacion` con COALESCE.
                serie_db_id = _upsert_serie(
                    conn, source_id=source.source_id, serie=serie, entry=entry, url=url,
                    licencia=lic.licencia, atribucion=lic.atribucion,
                    atribucion_requerida=lic.atribucion_requerida,
                )
                n["observaciones"] += _upsert_observaciones(
                    conn, serie_db_id, serie, snapshot_id, run_id,
                    factor=entry.factor_canonico,
                    entidad_id=entidades.get((serie.nivel, serie.codigo_ine)),
                )
                if getattr(source, "poda_periodos", False):
                    n["podadas"] += _podar_observaciones(conn, serie_db_id, serie)
                n["publicadas"] += 1
            conn.commit()
        except BaseException as exc:
            conn.rollback()
            bitacora.fail_run(
                run_id,
                decision_reason=f"{type(exc).__name__}: {exc}",
                validations={
                    "etapa": "parse" if not series else "publicacion",
                    "traceback": traceback.format_exc()[-4000:],
                    **_contadores(series, n),
                },
            )
            raise

        bitacora.close_run(
            run_id, status="published", validations=_contadores(series, n)
        )

    # No fatal, a propósito (mismo patrón que `refrescar_catalogo`): las series
    # ya están publicadas y correctas, y que `ingestion_status` se quede un rato
    # más en `candidate` no es un fallo de esta ingesta. Se puede rehacer a mano
    # con `sources-reconcile`.
    try:
        promovidas = catalog.reconciliar_estado_fuentes(conn)
        conn.commit()
        if promovidas:
            ops.click_echo_err(f"✓ ingestion_status → active: {', '.join(promovidas)}")
    except Exception as exc:  # noqa: BLE001 - el dato ya está publicado; esto es aparte
        conn.rollback()
        ops.click_echo_err(
            f"⚠ estado de fuentes NO reconciliado ({type(exc).__name__}: {exc}); "
            f"ejecuta `sources-reconcile`."
        )

    return IngestResult(
        source_id=source.source_id,
        serie_externa=entry.serie_externa,
        indicador=entry.indicador,
        series_total=len(series),
        series_publicadas=n["publicadas"],
        series_no_mapeadas=n["no_mapeadas"],
        series_filtradas=n["filtradas"],
        observaciones=n["observaciones"],
        snapshot_nuevo=is_new,
    )
