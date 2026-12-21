"""Licencia POR SERIE: las excepciones a la licencia de su fuente (Bloque 5).

La 078 dejó cuatro columnas anulables en `indicadores.fuente_serie`
(`redistribuible`, `derivable`, `comercial`, `copyleft`; NULL = hereda de la
fuente) y nadie las escribía: todas las series del WDI heredaban el CC BY 4.0 del
Banco Mundial, aunque el propio Banco avisa de que los datos de terceros conservan
sus condiciones. El CO2 es de la AIE vía EDGAR (CC BY-NC-ND), el gasto sanitario de
la OMS, la alfabetización de la UNESCO (CC BY-SA)…

Dos ficheros, dueños de esas columnas igual que `series_catalog.csv` lo es de
`indicador` y `dimensiones`:

  · `catalogs/licencias_origen.csv` — UNA fila por publicador original, con los
    cuatro flags como EXCEPCIÓN (vacío = hereda de la fuente) y la evidencia
    LITERAL que los respalda. La evidencia va a `raw.raw_license_evidence`.
  · `catalogs/series_licencias.csv` — qué origen tiene cada serie del catálogo.

Para las fuentes de `FUENTES_CON_ORIGEN`, toda serie del catálogo TIENE que tener
origen declarado (`catalog-validate` lo exige): decidir la licencia serie a serie
deja de ser algo que se pueda olvidar al añadir una.

Ojo con la semántica: en la serie NULL significa «hereda», no «no consta». Una
licencia que no se ha podido leer no se puede expresar como NULL aquí; se escribe
la lectura restrictiva y se dice en la nota (ver `uit`).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import psycopg
from psycopg.types.json import Json

from .catalog import _parse_bool_tri, _require_http_url, _required

#: Fuentes que republican datos de terceros y cuyas series DEBEN declarar origen.
FUENTES_CON_ORIGEN = frozenset({"wb_wdi_2026_07"})

FLAGS = ("redistribuible", "derivable", "comercial", "copyleft")


@dataclass(frozen=True)
class OrigenLicencia:
    origen: str
    nombre: str
    licencia: str
    redistribuible: bool | None
    derivable: bool | None
    comercial: bool | None
    copyleft: bool | None
    evidencia_url: str
    evidencia_texto: str
    nota: str

    def flags(self) -> dict[str, bool | None]:
        return {f: getattr(self, f) for f in FLAGS}


def _catalogs() -> Path:
    return Path(__file__).resolve().parent.parent / "catalogs"


def load_origenes(path: Path | None = None) -> dict[str, OrigenLicencia]:
    origenes: dict[str, OrigenLicencia] = {}
    with (path or _catalogs() / "licencias_origen.csv").open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            origen = _required(r, "origen", "licencias_origen")
            if origen in origenes:
                raise ValueError(f"licencias_origen: origen duplicado {origen!r}")
            origenes[origen] = OrigenLicencia(
                origen=origen,
                nombre=_required(r, "nombre", origen),
                licencia=_required(r, "licencia", origen),
                **{f: _parse_bool_tri(r.get(f), field=f, source_id=origen) for f in FLAGS},
                evidencia_url=_require_http_url(
                    _required(r, "evidencia_url", origen), field="evidencia_url", source_id=origen
                ),
                # La evidencia es la cita LITERAL: sin ella el flag es una opinión.
                evidencia_texto=_required(r, "evidencia_texto", origen),
                nota=(r.get("nota") or "").strip(),
            )
    return origenes


def load_series_licencias(path: Path | None = None) -> dict[tuple[str, str], str]:
    """(source_id, serie_externa del catálogo) → origen."""
    mapa: dict[tuple[str, str], str] = {}
    with (path or _catalogs() / "series_licencias.csv").open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            clave = (_required(r, "source_id", "series_licencias"),
                     _required(r, "serie_externa", "series_licencias"))
            if clave in mapa:
                raise ValueError(f"series_licencias: serie duplicada {clave}")
            mapa[clave] = _required(r, "origen", f"{clave[0]}/{clave[1]}")
    return mapa


@lru_cache(maxsize=1)
def _indice() -> dict[tuple[str, str], OrigenLicencia]:
    origenes = load_origenes()
    return {clave: origenes[o] for clave, o in load_series_licencias().items() if o in origenes}


def flags_de_serie(source_id: str, serie_externa: str) -> dict[str, bool | None]:
    """Las cuatro excepciones de una serie del catálogo. Todo None = hereda."""
    o = _indice().get((source_id, serie_externa))
    return o.flags() if o else dict.fromkeys(FLAGS)


def validar(series: list, origenes: dict[str, OrigenLicencia] | None = None,
            mapa: dict[tuple[str, str], str] | None = None) -> list[str]:
    """Errores de coherencia entre el catálogo de series y el de licencias."""
    origenes = load_origenes() if origenes is None else origenes
    mapa = load_series_licencias() if mapa is None else mapa
    errores: list[str] = []
    claves = {(s.source_id, s.serie_externa) for s in series}
    for s in series:
        if s.source_id in FUENTES_CON_ORIGEN and (s.source_id, s.serie_externa) not in mapa:
            errores.append(f"{s.source_id}/{s.serie_externa}: sin origen en series_licencias.csv")
    for clave, origen in sorted(mapa.items()):
        if origen not in origenes:
            errores.append(f"{clave[0]}/{clave[1]}: origen desconocido {origen!r}")
        if clave not in claves:
            errores.append(f"{clave[0]}/{clave[1]}: en series_licencias.csv pero no en el catálogo")
    return errores


def cargar_evidencia(conn: psycopg.Connection) -> int:
    """Guarda la cita literal de cada origen en `raw.raw_license_evidence`.

    La tabla no tiene UNIQUE salvo la PK (aprendido con el BdE): un ON CONFLICT no
    dispararía nunca y duplicaría la evidencia en cada carga. El guardia es
    `NOT EXISTS (source_id, evidence_url)`.
    """
    origenes = load_origenes()
    usados = {(src, o) for (src, _s), o in load_series_licencias().items()}
    n = 0
    with conn.cursor() as cur:
        for source_id, origen in sorted(usados):
            o = origenes[origen]
            cur.execute(
                """
                INSERT INTO raw.raw_license_evidence
                    (source_id, evidence_url, license_name, license_text, attribution_text,
                     captured_by, metadata)
                SELECT %s, %s, %s, %s, %s, 'catalog-load/licencias_origen', %s
                 WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence
                                    WHERE source_id = %s AND evidence_url = %s)
                """,
                (source_id, o.evidencia_url, o.licencia, o.evidencia_texto, o.nombre,
                 Json({"origen": o.origen, "nota": o.nota, "flags": o.flags()}),
                 source_id, o.evidencia_url),
            )
            n += cur.rowcount
    return n
