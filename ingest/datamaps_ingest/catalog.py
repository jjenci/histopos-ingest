"""Catalogo de fuentes de Fase 1.

El catalogo es deliberadamente conservador: una fuente puede existir como
`candidate`, pero no debe pasar a `active` sin licencia y URL oficial trazables.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import psycopg

CATALOG_COLUMNS = (
    "source_id",
    "name",
    "entity_scope",
    "data_scope",
    "territorial_level",
    "provider",
    "official_url",
    "access_method",
    "license",
    "attribution_required",
    "update_frequency",
    "raw_format",
    "priority",
    "notes",
    "descarte_motivo",
    # Bloque 5 (migracion 078): los cuatro ejes de la licencia, tri-estado, y de
    # donde sale la clasificacion. Vacio = NULL = "no consta", y al servir NULL
    # cierra la puerta; el CHECK `active ⇒ clasificada` de la BD lo delata.
    "redistribuible",
    "derivable",
    "comercial",
    "copyleft",
    "licencia_clasificacion",
    # Migracion 186: el identificador SPDX de la licencia, si lo tiene. Vacio = NULL.
    "licencia_spdx",
)

#: Formato de `licencia_spdx` (CHECK de la 186): un identificador SPDX, una expresion
#: con AND/OR/WITH, o `LicenseRef-<x>`.
RE_SPDX = re.compile(
    r"^(LicenseRef-[A-Za-z0-9.-]+|[A-Za-z0-9.+-]+( (AND|OR|WITH) [A-Za-z0-9.+-]+)*)$"
)

#: Valores admitidos en `licencia_clasificacion` (CHECK de la 078).
CLASIFICACIONES_LICENCIA = ("evidencia", "inferida", "manual")


@dataclass(frozen=True)
class SourceCatalogRow:
    source_id: str
    name: str
    entity_scope: str
    data_scope: str
    territorial_level: str
    provider: str
    official_url: str
    access_method: str
    license: str
    attribution_required: bool
    update_frequency: str
    raw_format: str
    priority: int
    notes: str
    #: Vacio salvo en las fuentes descartadas. Es la UNICA columna del catalogo
    #: que decide `ingestion_status`: ver `upsert_raw_sources`.
    descarte_motivo: str
    #: Los cuatro ejes de la licencia. `None` = no consta (NULL en la BD). Los
    #: cuatro van juntos: o estan todos o no esta ninguno, y `licencia_clasificacion`
    #: dice de donde salen (`evidencia` | `inferida` | `manual`; "" = sin clasificar).
    redistribuible: bool | None = None
    derivable: bool | None = None
    comercial: bool | None = None
    copyleft: bool | None = None
    licencia_clasificacion: str = ""
    #: SPDX de la licencia (186). "" = no tiene (NULL en la BD).
    licencia_spdx: str = ""

    @property
    def licencia_clasificada(self) -> bool:
        return self.redistribuible is not None


#: Clave donde DictReader deja los campos que sobran de una fila. No es un
#: nombre de columna real: si aparece, la fila esta mal formada.
_SOBRANTE = "__sobrante__"


def default_catalog_path() -> Path:
    return Path(__file__).resolve().parents[1] / "catalogs" / "phase1_spain_sources.csv"


def _parse_bool(value: str, *, field: str, source_id: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"true", "1", "yes", "si", "sí"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    raise ValueError(f"{source_id}: {field} debe ser booleano, recibido {value!r}")


def _parse_bool_tri(value: str | None, *, field: str, source_id: str) -> bool | None:
    """Booleano TRI-ESTADO: vacio = None (no consta). No confundir con `_parse_bool`,
    que exige valor: aqui el vacio es un valor legitimo y significa "no se sabe"."""
    if value is None or value.strip() == "":
        return None
    return _parse_bool(value, field=field, source_id=source_id)


def _require_http_url(value: str, *, field: str, source_id: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{source_id}: {field} debe ser URL http(s), recibido {value!r}")
    return value


def _required(row: dict[str, str], field: str, source_id: str) -> str:
    value = (row.get(field) or "").strip()
    if not value:
        raise ValueError(f"{source_id}: {field} es obligatorio")
    return value


def _row_from_dict(row: dict[str, str]) -> SourceCatalogRow:
    source_id = (row.get("source_id") or "").strip()
    if not source_id:
        raise ValueError("source_id es obligatorio")

    try:
        priority = int(_required(row, "priority", source_id))
    except ValueError as exc:
        raise ValueError(f"{source_id}: priority debe ser entero") from exc
    if priority < 1 or priority > 5:
        raise ValueError(f"{source_id}: priority debe estar entre 1 y 5")

    license_name = _required(row, "license", source_id)
    if license_name.lower() in {"unknown", "desconocida", "sin licencia"}:
        raise ValueError(f"{source_id}: license no puede ser desconocida")

    flags = {
        campo: _parse_bool_tri(row.get(campo), field=campo, source_id=source_id)
        for campo in ("redistribuible", "derivable", "comercial", "copyleft")
    }
    clasificacion = (row.get("licencia_clasificacion") or "").strip().lower()
    _validar_licencia(source_id, flags, clasificacion)
    spdx = (row.get("licencia_spdx") or "").strip()
    if spdx and not RE_SPDX.match(spdx):
        raise ValueError(f"{source_id}: licencia_spdx no es un identificador SPDX: {spdx!r}")

    return SourceCatalogRow(
        source_id=source_id,
        name=_required(row, "name", source_id),
        entity_scope=_required(row, "entity_scope", source_id),
        data_scope=_required(row, "data_scope", source_id),
        territorial_level=_required(row, "territorial_level", source_id),
        provider=_required(row, "provider", source_id),
        official_url=_require_http_url(
            _required(row, "official_url", source_id),
            field="official_url",
            source_id=source_id,
        ),
        access_method=_required(row, "access_method", source_id),
        license=license_name,
        attribution_required=_parse_bool(
            _required(row, "attribution_required", source_id),
            field="attribution_required",
            source_id=source_id,
        ),
        update_frequency=_required(row, "update_frequency", source_id),
        raw_format=_required(row, "raw_format", source_id),
        priority=priority,
        notes=(row.get("notes") or "").strip(),
        descarte_motivo=(row.get("descarte_motivo") or "").strip(),
        licencia_clasificacion=clasificacion,
        licencia_spdx=spdx,
        **flags,
    )


def _validar_licencia(source_id: str, flags: dict[str, bool | None], clasificacion: str) -> None:
    """Reglas de coherencia de los flags (las mismas que los CHECK de la 078).

    - Los cuatro van juntos: un flag suelto no es una clasificacion, es una errata.
    - Clasificados ⇔ con `licencia_clasificacion`: decir de donde sale la
      clasificacion es lo que permite que la app diga "por confirmar" a lo que no
      sea `evidencia`.
    - `copyleft` sin `derivable` es incoherente: el copyleft solo habla de las
      obras derivadas.
    """
    informados = [v for v in flags.values() if v is not None]
    if informados and len(informados) != len(flags):
        vacios = sorted(k for k, v in flags.items() if v is None)
        raise ValueError(f"{source_id}: flags de licencia incompletos, faltan {vacios}")
    if clasificacion and clasificacion not in CLASIFICACIONES_LICENCIA:
        raise ValueError(
            f"{source_id}: licencia_clasificacion debe ser una de "
            f"{list(CLASIFICACIONES_LICENCIA)}, recibido {clasificacion!r}"
        )
    if informados and not clasificacion:
        raise ValueError(f"{source_id}: flags de licencia sin licencia_clasificacion")
    if clasificacion and not informados:
        raise ValueError(f"{source_id}: licencia_clasificacion sin flags de licencia")
    if flags["copyleft"] is True and flags["derivable"] is False:
        raise ValueError(f"{source_id}: copyleft=true con derivable=false es incoherente")


def avisos_licencia(rows: list[SourceCatalogRow]) -> list[str]:
    """Filas que `catalog-validate` debe senalar sin rechazar: una fuente viva
    (sin `descarte_motivo`) sin clasificar podra cargarse, pero nunca activarse
    (CHECK de la 078) y la app no la servira (NULL cierra)."""
    return [
        f"{row.source_id}: sin flags de licencia (no podra activarse ni servirse)"
        for row in rows
        if not row.descarte_motivo and not row.licencia_clasificada
    ]


def load_source_catalog(path: Path | None = None) -> list[SourceCatalogRow]:
    catalog_path = path or default_catalog_path()
    with catalog_path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh, restkey=_SOBRANTE)
        if reader.fieldnames != list(CATALOG_COLUMNS):
            raise ValueError(
                f"{catalog_path}: cabecera esperada {list(CATALOG_COLUMNS)}, "
                f"recibida {reader.fieldnames}"
            )
        rows = []
        for row in reader:
            # Una coma sin comillas en `notes` partia la fila en campos de mas, y
            # DictReader se los tragaba en el restkey: la nota entraba en la BD
            # cortada por la primera coma y nadie se enteraba. Paso 2026-09-10 con
            # sepe_paro_municipios y con ine_cartografia_seccionado.
            if row.get(_SOBRANTE):
                raise ValueError(
                    f"{row.get('source_id')}: la fila tiene campos de mas "
                    f"({len(CATALOG_COLUMNS) + len(row[_SOBRANTE])}). "
                    "Entrecomilla los valores que lleven comas."
                )
            rows.append(_row_from_dict(row))

    seen: set[str] = set()
    for row in rows:
        if row.source_id in seen:
            raise ValueError(f"{catalog_path}: source_id duplicado {row.source_id!r}")
        seen.add(row.source_id)
    if not rows:
        raise ValueError(f"{catalog_path}: catalogo vacio")
    return rows


def upsert_raw_sources(conn: psycopg.Connection, rows: list[SourceCatalogRow]) -> int:
    """Vuelca el CSV en `raw.raw_sources`.

    Sobre `ingestion_status` la regla de la 039 sigue en pie: el CSV describe la
    fuente y no decide si la queremos ahora, asi que `candidate`/`active`/
    `paused`/`retired` son de la seccion /ingesta de la app y aqui no se tocan.

    La excepcion es `descartada`, que no habla de calendario sino de la fuente:
    la escribe `descarte_motivo`, y quitar el motivo del CSV devuelve la fuente a
    `candidate` (nunca a `active`: reconsiderarla no es ingerirla).
    """
    sql = """
        INSERT INTO raw.raw_sources (
            source_id, name, entity_scope, data_scope, territorial_level,
            provider, official_url, access_method, license, attribution_required,
            update_frequency, raw_format, priority, notes, descarte_motivo,
            redistribuible, derivable, comercial, copyleft,
            licencia_clasificacion, licencia_evidencia_id, licencia_spdx,
            ingestion_status, updated_at
        )
        VALUES (
            %(source_id)s, %(name)s, %(entity_scope)s, %(data_scope)s,
            %(territorial_level)s, %(provider)s, %(official_url)s,
            %(access_method)s, %(license)s, %(attribution_required)s,
            %(update_frequency)s, %(raw_format)s, %(priority)s, %(notes)s,
            %(descarte_motivo)s,
            %(redistribuible)s, %(derivable)s, %(comercial)s, %(copyleft)s,
            NULLIF(%(licencia_clasificacion)s, ''),
            -- La evidencia no viaja en el CSV (sus ids son de cada BD): con
            -- clasificacion `evidencia` se enlaza la ultima fila citable de la
            -- fuente, que las migraciones siembran antes que catalog-load. Si no
            -- existe, el CHECK evidencia ⇒ evidencia_id lo delata.
            CASE WHEN %(licencia_clasificacion)s = 'evidencia'
                 THEN (SELECT max(e.id) FROM raw.raw_license_evidence e
                        WHERE e.source_id = %(source_id)s)
                 END,
            NULLIF(%(licencia_spdx)s, ''),
            CASE WHEN btrim(%(descarte_motivo)s) <> '' THEN 'descartada'
                 ELSE 'candidate' END,
            now()
        )
        ON CONFLICT (source_id) DO UPDATE
        SET name = EXCLUDED.name,
            entity_scope = EXCLUDED.entity_scope,
            data_scope = EXCLUDED.data_scope,
            territorial_level = EXCLUDED.territorial_level,
            provider = EXCLUDED.provider,
            official_url = EXCLUDED.official_url,
            access_method = EXCLUDED.access_method,
            license = EXCLUDED.license,
            attribution_required = EXCLUDED.attribution_required,
            update_frequency = EXCLUDED.update_frequency,
            raw_format = EXCLUDED.raw_format,
            priority = EXCLUDED.priority,
            notes = EXCLUDED.notes,
            descarte_motivo = EXCLUDED.descarte_motivo,
            -- El CSV es el dueno tambien de los flags: vacio significa NULL, y
            -- un catalog-load con la celda vacia BORRA la clasificacion (para una
            -- fuente activa lo para el CHECK de la 078 antes de escribir nada).
            redistribuible = EXCLUDED.redistribuible,
            derivable = EXCLUDED.derivable,
            comercial = EXCLUDED.comercial,
            copyleft = EXCLUDED.copyleft,
            licencia_clasificacion = EXCLUDED.licencia_clasificacion,
            licencia_evidencia_id = EXCLUDED.licencia_evidencia_id,
            licencia_spdx = EXCLUDED.licencia_spdx,
            ingestion_status =
                CASE WHEN btrim(EXCLUDED.descarte_motivo) <> '' THEN 'descartada'
                     WHEN raw.raw_sources.ingestion_status = 'descartada' THEN 'candidate'
                     ELSE raw.raw_sources.ingestion_status END,
            updated_at = now()
    """
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(sql, row.__dict__)
    return len(rows)


def reconciliar_estado_fuentes(conn: psycopg.Connection) -> list[str]:
    """Deriva `active` de haber ingerido. SOLO promueve.

    Mismo criterio que uso la 039 para activar en caliente: `candidate` con al
    menos una serie publicada en `indicadores.fuente_serie` y licencia trazable
    (no vacia ni `pendiente`/`unknown`/`desconocid`), y desde la 078 ademas con
    los cuatro flags de licencia clasificados: el CHECK `active ⇒ clasificada`
    rechazaria el UPDATE entero, y una fuente sin clasificar no debe promoverse
    en silencio (la app no la sirve mientras sus flags sean NULL). Repetirlo aqui, en vez de
    limitarlo a la migracion, es lo que evita que una fuente se quede en
    `candidate` para siempre solo porque nadie se acuerde de hacer el `PATCH`
    a mano.

    El `WHERE ingestion_status = 'candidate'` no es solo el filtro obvio:
    tambien es la garantia de las otras dos invariantes de golpe. No degrada
    nunca (`active` no aparece en el WHERE, asi que nunca se toca). No
    resucita `paused`/`retired`: son decisiones deliberadas de la seccion
    /ingesta y, si esta funcion las pisara, seria imposible pausar una fuente
    sin que la siguiente ingesta la reactivara sola. Y no toca `descartada`,
    cuyo dueno sigue siendo el CSV via `descarte_motivo`.

    No hace `commit`: como `upsert_raw_sources`, commitea quien llama.
    """
    sql = """
        UPDATE raw.raw_sources s
           SET ingestion_status = 'active', updated_at = now()
         WHERE s.ingestion_status = 'candidate'
           AND EXISTS (
               SELECT 1 FROM indicadores.fuente_serie fs
                WHERE fs.source_id = s.source_id
           )
           AND btrim(s.license) <> ''
           AND s.license !~* 'pendiente|unknown|desconocid'
           AND s.redistribuible IS NOT NULL AND s.derivable IS NOT NULL
           AND s.comercial IS NOT NULL AND s.copyleft IS NOT NULL
           AND s.licencia_clasificacion IS NOT NULL
        RETURNING s.source_id
    """
    with conn.cursor() as cur:
        cur.execute(sql)
        promovidas = sorted(r[0] for r in cur.fetchall())
    return promovidas
