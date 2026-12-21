"""Fuente EIA — International Energy Statistics, bulk `INTL.zip` (JSON-lines en un ZIP).

Endpoint: ``https://www.eia.gov/opendata/bulk/INTL.zip`` (24 MB, sin clave, HTTP 200,
comprobado el 2026-10-07; ``api.eia.gov/bulk/INTL.zip`` redirige aquí). Dominio
público (obra del Gobierno de EE. UU.; ``copyright: None`` en cada serie). Dentro
va un solo ``INTL.txt`` con una línea JSON por categoría o serie (~70 000 líneas):

    {"series_id":"INTL.2-12-ESP-BKWH.A","name":"Electricity net generation, Spain, Annual",
     "units":"billion kilowatthours","f":"A","geography":"ESP","start":"1980","end":"2024",
     "data":[["2024",267.18],["2023",266.15],…]}

El ``series_id`` es ``INTL.{producto}-{actividad}-{geografía}-{unidad}.{frecuencia}``.
Cada fila del catálogo es una REBANADA ``{producto}-{actividad}-{unidad}.{frecuencia}``
(p. ej. ``2-12-BKWH.A`` = generación eléctrica neta anual en TWh) y el resultado es una
serie por geografía.

``fetch`` lee el ZIP en STREAMING (línea a línea, sin descomprimirlo entero) una vez por
proceso, descarta de un vistazo toda línea cuyo ``series_id`` no sea de la rebanada
pedida y devuelve al pipeline SOLO esas líneas: el snapshot del raw lake es lo que de
verdad se ingiere, no 24 MB por cada fila del catálogo.

AGREGADOS E HISTÓRICOS FUERA. El bulk mezcla países con regiones (``WORL``, ``OECD``,
``OPEC``, ``EU27``, ``AFRC``…, y los ``WPnn`` de la OPEP/OCDE) y con estados
desaparecidos (``SUN``, ``YUG``, ``CSK``, ``DDR``, ``DEUW``, ``SCG``). Se descartan en
el parser, no solo en la admisión: un agregado nunca debe llegar a `observacion`.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field

from ..net import PoliteResponse, PoliteSession
from .eurostat import periodo_de

URL = "https://www.eia.gov/opendata/bulk/INTL.zip"
MIEMBRO = "INTL.txt"

# Regiones y agrupaciones de la EIA (no son países).
AGREGADOS = frozenset({
    "WORL", "OECD", "OPEC", "AFRC", "ASOC", "CSAM", "EURA", "EURO", "EU27", "MIDE",
    "NOAM", "NOEC", "OEAO", "OEEU", "OENA", "OPAF", "OPNO", "OPSA", "PERG", "HITZ",
    "WAK", "USOH", "USIQ", "NLDA",
})
# Estados desaparecidos o divisiones históricas.
HISTORICOS = frozenset({"SUN", "YUG", "CSK", "DDR", "DEUW", "SCG"})

_WP = re.compile(r"^WP\d{2}$")          # grupos de producción de la OPEP/OCDE
_ID = re.compile(r"^INTL\.(\d+)-(\d+)-([A-Z0-9]+)-([A-Z]+)\.([AMQ])$")
_REBANADA = re.compile(r"^(\d+)-(\d+)-([A-Z]+)\.([AMQ])$")

# Valores no numéricos de la EIA: '--' (sin dato), 'NA', 'W' (reservado), '(s)'…
_SIN_DATO = frozenset({"--", "NA", "W", "(s)", "(D)", "*"})

_CACHE: dict[str, PoliteResponse] = {}


@dataclass(frozen=True)
class EiaDato:
    anyo: int
    periodo_codigo: str        # 'A' | 'M01'…'M12'
    periodo: str               # '2024' | '2026-M05'
    valor: float | None
    tipo_dato: str
    fecha: object | None


@dataclass
class EiaSerie:
    cod: str                   # '{serie_externa}.{geografía}'
    nombre: str
    unidad: str
    nivel: str                 # 'pais'
    codigo_ine: str | None     # ISO-3 (geography)
    metadata: dict[str, str]
    datos: list[EiaDato] = field(default_factory=list)


def es_pais(geografia: str) -> bool:
    """False para agregados, históricos y los grupos ``WPnn``."""
    g = geografia.strip().upper()
    return bool(g) and g not in AGREGADOS and g not in HISTORICOS and not _WP.match(g)


def dividir_serie_externa(serie_externa: str) -> tuple[str, str, str, str]:
    """``'2-12-BKWH.A'`` → ``('2', '12', 'BKWH', 'A')``."""
    m = _REBANADA.match(serie_externa.strip())
    if not m:
        raise ValueError(f"EIA: serie_externa mal formada {serie_externa!r} "
                         "(esperado producto-actividad-UNIDAD.A|M|Q)")
    return m.group(1), m.group(2), m.group(3), m.group(4)


def _de_la_rebanada(serie_id: str, rebanada: tuple[str, str, str, str]) -> str | None:
    """Geografía si el ``series_id`` pertenece a la rebanada y es un país; si no, None."""
    m = _ID.match(serie_id)
    if not m:
        return None
    prod, act, geo, unidad, frec = m.groups()
    if (prod, act, unidad, frec) != rebanada or not es_pais(geo):
        return None
    return geo


def fetch_datos(session: PoliteSession, serie_externa: str) -> tuple[str, PoliteResponse, bytes]:
    """Descarga el ZIP (una vez por proceso), lo lee en streaming y devuelve la rebanada."""
    rebanada = dividir_serie_externa(serie_externa)
    prefijo = f"INTL.{rebanada[0]}-{rebanada[1]}-"
    resp = _CACHE.get(URL)
    if resp is None:
        resp = session.get(URL)
        if resp.content[:2] != b"PK":
            raise RuntimeError(f"EIA INTL.zip: respuesta inesperada {resp.content[:200]!r}")
        _CACHE[URL] = resp
    lineas: list[bytes] = []
    with zipfile.ZipFile(io.BytesIO(resp.content)) as z, z.open(MIEMBRO) as fh:
        for linea in fh:
            if prefijo.encode() not in linea[:96]:
                continue
            serie_id = json.loads(linea).get("series_id", "")
            if _de_la_rebanada(serie_id, rebanada):
                lineas.append(linea.rstrip(b"\r\n"))
    if not lineas:
        raise RuntimeError(f"EIA {serie_externa}: la rebanada no tiene series")
    recorte = PoliteResponse(
        url=resp.url, status=resp.status, content=b"\n".join(lineas) + b"\n",
        headers=resp.headers,
    )
    return URL, recorte, recorte.content


def _valor(bruto: object) -> float | None:
    if bruto is None:
        return None
    if isinstance(bruto, str):
        if bruto.strip() in _SIN_DATO:
            return None
        try:
            return float(bruto)
        except ValueError:
            return None
    return float(bruto)


def _periodo(tiempo: str) -> tuple[int, str, str, object | None] | None:
    t = tiempo.strip()
    if len(t) == 6 and t.isdigit():      # '202605' → '2026-05'
        t = f"{t[:4]}-{t[4:]}"
    return periodo_de(t)


def parse_datos(
    content: bytes, serie_externa: str, *, nombre: str = "", unidad: str = ""
) -> list[EiaSerie]:
    """Una `EiaSerie` por país. Reaplica el filtro de rebanada y de agregados (el payload
    ya viene recortado, pero un parser que se fía del recorte mezclaría variantes)."""
    rebanada = dividir_serie_externa(serie_externa)
    series: list[EiaSerie] = []
    for linea in content.splitlines():
        if not linea.strip():
            continue
        fila = json.loads(linea)
        geo = _de_la_rebanada(fila.get("series_id", ""), rebanada)
        if geo is None:
            continue
        datos: list[EiaDato] = []
        for tiempo, bruto in fila.get("data") or []:
            resuelto = _periodo(str(tiempo))
            valor = _valor(bruto)
            if resuelto is None or valor is None:
                continue
            anyo, periodo_codigo, periodo, fecha = resuelto
            datos.append(EiaDato(anyo=anyo, periodo_codigo=periodo_codigo, periodo=periodo,
                                 valor=valor, tipo_dato="", fecha=fecha))
        if not datos:
            continue
        datos.sort(key=lambda d: (d.anyo, d.periodo))
        series.append(
            EiaSerie(cod=f"{serie_externa}.{geo}", nombre=nombre or fila.get("name", geo),
                     unidad=unidad, nivel="pais", codigo_ine=geo, metadata={}, datos=datos)
        )
    series.sort(key=lambda s: s.cod)
    return series
