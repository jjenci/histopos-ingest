"""Fuente Ember — Monthly Electricity Data (CSV en formato largo).

Fichero: ``https://storage.googleapis.com/emb-prod-bkt-publicdata/public-downloads/monthly_full_release_long_format.csv``
(70 MB, sin clave, HTTP 200, comprobado el 2026-10-07; es el enlace de descarga de
https://ember-energy.org/data/monthly-electricity-data/). Licencia CC BY 4.0.

Una fila por área, mes y variable::

    Area,ISO 3 code,Date,Area type,Continent,Ember region,EU,OECD,G20,G7,ASEAN,
    Category,Subcategory,Variable,Unit,Value,YoY absolute change,YoY % change

Cada fila del catálogo es una REBANADA ``Category/Subcategory/Variable`` (p. ej.
``Electricity generation/Fuel/Coal``), siempre en TWh. ``Area type`` = ``Region``
(agregados de Ember: UE, mundo, continentes…) queda FUERA: solo ``Country or economy``.
Las filas en ``%`` no se leen: son derivables del total y el desglose.

``fetch`` descarga el CSV una vez por proceso (el catálogo pide una docena de rebanadas)
y devuelve al pipeline SOLO las filas de la rebanada.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession

URL = (
    "https://storage.googleapis.com/emb-prod-bkt-publicdata/public-downloads/"
    "monthly_full_release_long_format.csv"
)
UNIDAD = "TWh"
TIPO_AREA = "Country or economy"

_CACHE: dict[str, PoliteResponse] = {}


@dataclass(frozen=True)
class EmberDato:
    anyo: int
    periodo_codigo: str        # 'M01'…'M12'
    periodo: str               # '2026-M05'
    valor: float | None
    tipo_dato: str
    fecha: date | None


@dataclass
class EmberSerie:
    cod: str                   # '{serie_externa}.{ISO-3}'
    nombre: str
    unidad: str
    nivel: str                 # 'pais'
    codigo_ine: str | None     # ISO-3
    metadata: dict[str, str]
    datos: list[EmberDato] = field(default_factory=list)


def dividir_serie_externa(serie_externa: str) -> tuple[str, str, str]:
    """``'Electricity generation/Fuel/Coal'`` → ``('Electricity generation', 'Fuel', 'Coal')``."""
    partes = [p.strip() for p in serie_externa.split("/")]
    if len(partes) != 3 or not all(partes):
        raise ValueError(f"Ember: serie_externa mal formada {serie_externa!r} "
                         "(esperado Category/Subcategory/Variable)")
    return partes[0], partes[1], partes[2]


def _es_de_la_rebanada(fila: dict[str, str], rebanada: tuple[str, str, str]) -> bool:
    return (
        fila.get("Area type") == TIPO_AREA
        and fila.get("Unit") == UNIDAD
        and (fila.get("Category"), fila.get("Subcategory"), fila.get("Variable")) == rebanada
    )


def fetch_datos(session: PoliteSession, serie_externa: str) -> tuple[str, PoliteResponse, bytes]:
    rebanada = dividir_serie_externa(serie_externa)
    resp = _CACHE.get(URL)
    if resp is None:
        resp = session.get(URL)
        if b"ISO 3 code" not in resp.content[:400]:
            raise RuntimeError(f"Ember: respuesta inesperada {resp.content[:200]!r}")
        _CACHE[URL] = resp
    lector = csv.DictReader(io.TextIOWrapper(io.BytesIO(resp.content), encoding="utf-8-sig",
                                             newline=""))
    filas = [f for f in lector if _es_de_la_rebanada(f, rebanada)]
    if not filas:
        raise RuntimeError(f"Ember {serie_externa}: la rebanada no tiene filas")
    salida = io.StringIO()
    w = csv.DictWriter(salida, fieldnames=list(filas[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(filas)
    recorte = PoliteResponse(
        url=resp.url, status=resp.status, content=salida.getvalue().encode("utf-8"),
        headers=resp.headers,
    )
    return URL, recorte, recorte.content


def _mes(texto: str) -> tuple[int, str, str, date] | None:
    """``'2026-05-01'`` → ``(2026, 'M05', '2026-M05', date(2026, 5, 1))``."""
    t = texto.strip()
    if len(t) < 7 or t[4] != "-" or not (t[:4].isdigit() and t[5:7].isdigit()):
        return None
    anyo, mes = int(t[:4]), int(t[5:7])
    if not 1 <= mes <= 12:
        return None
    return anyo, f"M{mes:02d}", f"{anyo}-M{mes:02d}", date(anyo, mes, 1)


def parse_datos(
    content: bytes, serie_externa: str, *, nombre: str = "", unidad: str = ""
) -> list[EmberSerie]:
    """Una `EmberSerie` por país. Reaplica el filtro (rebanada, TWh, sin regiones)."""
    rebanada = dividir_serie_externa(serie_externa)
    por_area: dict[str, list[EmberDato]] = {}
    for fila in csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")):
        if not _es_de_la_rebanada(fila, rebanada):
            continue
        iso = (fila.get("ISO 3 code") or "").strip().upper()
        mes = _mes(fila.get("Date") or "")
        bruto = (fila.get("Value") or "").strip()
        if not iso or mes is None or not bruto:
            continue
        try:
            valor = float(bruto)
        except ValueError:
            continue
        anyo, periodo_codigo, periodo, fecha = mes
        por_area.setdefault(iso, []).append(
            EmberDato(anyo=anyo, periodo_codigo=periodo_codigo, periodo=periodo, valor=valor,
                      tipo_dato="", fecha=fecha)
        )
    series = []
    for iso, datos in por_area.items():
        datos.sort(key=lambda d: d.periodo)
        series.append(
            EmberSerie(cod=f"{serie_externa}.{iso}", nombre=nombre or iso, unidad=unidad,
                       nivel="pais", codigo_ine=iso, metadata={}, datos=datos)
        )
    series.sort(key=lambda s: s.cod)
    return series
