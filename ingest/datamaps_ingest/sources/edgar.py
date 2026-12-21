"""Fuente EDGAR 2025 (JRC, Comisión Europea) — emisiones de metano por país (`emisiones_ch4`).

Fichero: ``EDGAR_CH4_1970_2024.zip`` (5,3 MB, HTTP 200 sin clave, comprobado el
2026-10-07), con ``EDGAR_CH4_1970_2024.xlsx`` dentro. Se lee la hoja
``TOTALS BY COUNTRY``: 9 filas de metadatos (``Unit: Gg`` = kt) y después la
cabecera ``IPCC_annex, C_group_IM24_sh, Country_code_A3, Name, Substance, Y_1970…Y_2024``.

SOLO metano. EDGAR publica también CO2 y GEI totales, pero esos llevan CO2 de
combustibles fósiles de la IEA (CC BY-NC-ND) y no se pueden republicar.

Códigos casi ISO-3. Se descartan los que no son un país: ``AIR`` y ``SEA`` (aviación
y transporte marítimo internacionales), ``EU27``, ``GLOBAL TOTAL`` y los estados
extintos ``SCG`` y ``ANT``. Varios códigos EDGAR AGREGAN territorios vecinos (ver
`COMBINADOS`): la serie lo dice en su nombre, para que nadie lea el dato de España
como España sola.

El blob del raw lake es una transcripción JSON de la hoja (un .xlsx lleva NUL en
sus primeros bytes y `raw_snapshots.content_sample` es `text`), con la URL, el
tamaño y el sha256 del zip dentro: mismo criterio que `sources/maddison.py`.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from . import xlsx

URL = (
    "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/EDGAR/datasets/"
    "EDGAR_2025_GHG/EDGAR_CH4_1970_2024.zip"
)
FICHERO = "EDGAR_CH4_1970_2024.xlsx"
HOJA = "TOTALS BY COUNTRY"

COLUMNAS_FIJAS = ("IPCC_annex", "C_group_IM24_sh", "Country_code_A3", "Name", "Substance")
COL_CODIGO = 2
COL_NOMBRE = 3
COL_PRIMER_ANYO = 5

DESCARTAR = frozenset({"AIR", "SEA", "EU27", "GLOBAL TOTAL", "SCG", "ANT"})

# Código EDGAR → territorios que el país incluye (nota de EDGAR sobre agregación).
COMBINADOS: dict[str, str] = {
    "ESP": "Andorra",
    "FRA": "Mónaco",
    "ITA": "San Marino y Santa Sede",
    "CHE": "Liechtenstein",
    "ISR": "Palestina",
    "SDN": "Sudán del Sur",
}


@dataclass(frozen=True)
class EdgarDato:
    anyo: int
    periodo_codigo: str        # 'A'
    periodo: str               # '2024'
    valor: float | None
    tipo_dato: str             # vacío
    fecha: date | None


@dataclass
class EdgarSerie:
    cod: str                   # '{serie_externa}.{ISO3}'
    nombre: str
    unidad: str
    nivel: str                 # 'pais'
    codigo_ine: str | None     # ISO-3 (Country_code_A3)
    metadata: dict[str, str]
    datos: list[EdgarDato] = field(default_factory=list)


def transcribir(filas: list[list[str | None]], *, url: str, sha256: str, bytes_zip: int) -> bytes:
    """Hoja → JSON estable byte a byte (misma captura ⇒ mismo `snapshot_hash`)."""
    i = next(
        (n for n, f in enumerate(filas)
         if tuple((c or "").strip() for c in f[:5]) == COLUMNAS_FIJAS),
        None,
    )
    if i is None:
        raise RuntimeError(
            f"EDGAR: la hoja {HOJA!r} no tiene la cabecera {COLUMNAS_FIJAS}. "
            "El fichero ha cambiado de forma: revisar antes de publicar."
        )
    cabecera = [(c or "").strip() for c in filas[i]]
    unidad = next(
        ((f[1] or "").strip() for f in filas[:i] if f and (f[0] or "").strip() == "Unit:"), ""
    )
    if unidad != "Gg":
        raise RuntimeError(f"EDGAR: unidad {unidad!r} en lugar de 'Gg' (= kt)")
    n = len(cabecera)
    doc = {
        "url": url, "hoja": HOJA, "sha256_zip": sha256, "bytes_zip": bytes_zip,
        "unidad": unidad, "columnas": cabecera,
        "filas": [([*f[:n], *[None] * (n - len(f))]) for f in filas[i + 1:] if f and f[COL_CODIGO]],
    }
    return json.dumps(
        doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def fetch_datos(session: PoliteSession) -> tuple[str, PoliteResponse, dict]:
    resp = session.get(URL)
    try:
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            libro = z.read(FICHERO)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise RuntimeError(f"EDGAR: el zip no es el esperado ({exc!r})") from exc
    content = transcribir(
        xlsx.leer_hoja(libro, nombre=HOJA), url=URL,
        sha256=hashlib.sha256(resp.content).hexdigest(), bytes_zip=len(resp.content),
    )
    sintetica = PoliteResponse(url=URL, status=resp.status, content=content, headers=resp.headers)
    return URL, sintetica, json.loads(content.decode("utf-8"))


def _num(texto: str | None) -> float | None:
    if texto is None or texto == "":
        return None
    try:
        return float(texto)
    except ValueError:
        return None


def parse_datos(
    payload: dict, serie_externa: str = "CH4", *, nombre: str = "", unidad: str = ""
) -> list[EdgarSerie]:
    """Una serie por país (kt de CH4 al año). Códigos de `DESCARTAR` fuera."""
    cols = payload["columnas"]
    anyos = {}
    for j, c in enumerate(cols):
        if j >= COL_PRIMER_ANYO:
            if not c.startswith("Y_"):
                raise RuntimeError(f"EDGAR: columna de año inesperada {c!r}")
            anyos[j] = int(c[2:])
    series: list[EdgarSerie] = []
    vistos: set[str] = set()
    for fila in payload["filas"]:
        codigo = (fila[COL_CODIGO] or "").strip().upper()
        if not codigo or codigo in DESCARTAR or codigo in vistos:
            continue
        vistos.add(codigo)
        datos = [
            EdgarDato(anyo=a, periodo_codigo="A", periodo=str(a), valor=v, tipo_dato="", fecha=None)
            for j, a in anyos.items()
            if (v := _num(fila[j])) is not None
        ]
        pais = (fila[COL_NOMBRE] or codigo).strip()
        etiqueta = f"{nombre}, {pais}" if nombre else pais
        if codigo in COMBINADOS:
            etiqueta += f" (incluye {COMBINADOS[codigo]})"
        series.append(
            EdgarSerie(cod=f"{serie_externa}.{codigo}", nombre=etiqueta, unidad=unidad,
                       nivel="pais", codigo_ine=codigo, metadata={}, datos=datos)
        )
    series.sort(key=lambda s: s.cod)
    return series
