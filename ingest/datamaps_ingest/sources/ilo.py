"""Fuente OIT/ILOSTAT — paro trimestral desestacionalizado y salario mínimo (SDMX-CSV bulk).

Endpoint: ``https://rplumber.ilo.org/data/indicator/?id={ID}&format=.csv``

Datos abiertos, sin clave (HTTP 200 con el UA de `net.PoliteSession`, comprobado
el 2026-10-07). Licencia CC BY 4.0 desde el 3 de mayo de 2023. Un indicador entero
va en un CSV (``UNE_DEA1_SEX_AGE_RT_Q``: 10,5 MB, 71 áreas, 1953Q1-2026Q2;
``EAR_INEE_CUR_NB_A``: 1 MB, 175 áreas, 1980-2026), con ``ref_area`` ya en ISO-3.

Cada fila del catálogo es una REBANADA del indicador y lleva su filtro en el
``serie_externa`` (mismo reparto que Eurostat): ``ID:clave=valor:clave=valor``.

  · ``sex``  → columna ``sex``      con prefijo ``SEX_``           (T, M, F)
  · ``age``  → columna ``classif1`` con prefijo ``AGE_YTHADULT_``  (YGE15, Y15-24)
  · ``cur``  → columna ``classif1`` con prefijo ``CUR_TYPE_``      (LCU, USD, PPP)

``fetch`` descarga el CSV completo una sola vez por proceso (el catálogo pide seis
rebanadas del mismo) y devuelve al pipeline SOLO las filas de la rebanada: el
snapshot del raw lake es lo que de verdad se ingiere, no 10 MB por cada fila.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from .eurostat import periodo_de

URL = "https://rplumber.ilo.org/data/indicator/?id={id}&format=.csv"

# clave del filtro → (columna del CSV, prefijo del valor)
FILTROS: dict[str, tuple[str, str]] = {
    "sex": ("sex", "SEX_"),
    "age": ("classif1", "AGE_YTHADULT_"),
    "cur": ("classif1", "CUR_TYPE_"),
}

_CACHE: dict[str, PoliteResponse] = {}


@dataclass(frozen=True)
class IloDato:
    anyo: int
    periodo_codigo: str        # 'T1'…'T4' | 'A'
    periodo: str               # '2026-T2' | '2024'
    valor: float | None
    tipo_dato: str             # obs_status: '' | 'B' (ruptura) | 'U' (poco fiable)
    fecha: date | None


@dataclass
class IloSerie:
    cod: str                   # '{serie_externa}.{ref_area}'
    nombre: str
    unidad: str
    nivel: str                 # 'pais'
    codigo_ine: str | None     # ISO-3 (ref_area)
    metadata: dict[str, str]
    datos: list[IloDato] = field(default_factory=list)


def dividir_serie_externa(serie_externa: str) -> tuple[str, dict[str, str]]:
    """``'ID:sex=T:age=YGE15'`` → ``('ID', {'sex': 'T', 'age': 'YGE15'})``."""
    id_, *pares = serie_externa.split(":")
    filtros: dict[str, str] = {}
    for par in pares:
        k, sep, v = par.partition("=")
        if not sep or k not in FILTROS or not v:
            raise ValueError(f"ILOSTAT: filtro mal formado {par!r} en {serie_externa!r}")
        filtros[k] = v
    return id_, filtros


def _seleccionar(texto: str, filtros: dict[str, str]) -> list[dict[str, str]]:
    exigidos = [(FILTROS[k][0], FILTROS[k][1] + v) for k, v in filtros.items()]
    return [
        f for f in csv.DictReader(io.StringIO(texto))
        if all(f.get(col) == val for col, val in exigidos)
    ]


def fetch_datos(session: PoliteSession, serie_externa: str) -> tuple[str, PoliteResponse, bytes]:
    """Descarga el indicador (una vez por proceso) y devuelve solo la rebanada."""
    id_, filtros = dividir_serie_externa(serie_externa)
    url = URL.format(id=id_)
    resp = _CACHE.get(url)
    if resp is None:
        resp = session.get(url)
        if b"ref_area" not in resp.content[:400]:
            raise RuntimeError(f"ILOSTAT {id_}: respuesta inesperada {resp.content[:200]!r}")
        _CACHE[url] = resp
    texto = resp.content.decode("utf-8-sig")
    filas = _seleccionar(texto, filtros)
    if not filas:
        raise RuntimeError(f"ILOSTAT {serie_externa}: la rebanada no tiene filas")
    salida = io.StringIO()
    w = csv.DictWriter(salida, fieldnames=list(filas[0]), quoting=csv.QUOTE_NONNUMERIC)
    w.writeheader()
    w.writerows(filas)
    recorte = PoliteResponse(
        url=resp.url, status=resp.status, content=salida.getvalue().encode("utf-8"),
        headers=resp.headers,
    )
    return url, recorte, recorte.content


def _periodo(tiempo: str) -> tuple[int, str, str, date | None] | None:
    t = tiempo.strip()
    if len(t) == 6 and t[4] == "Q":      # '2026Q2' → '2026-Q2'
        t = f"{t[:4]}-{t[4:]}"
    return periodo_de(t)


def parse_datos(
    content: bytes, serie_externa: str, *, nombre: str = "", unidad: str = ""
) -> list[IloSerie]:
    """Una `IloSerie` por `ref_area`. Reaplica el filtro de la rebanada (el payload
    ya viene recortado, pero un parser que se fía del recorte mezclaría variantes
    si alguien le pasa el CSV entero)."""
    _, filtros = dividir_serie_externa(serie_externa)
    por_area: dict[str, list[IloDato]] = {}
    for fila in _seleccionar(content.decode("utf-8-sig"), filtros):
        area = (fila.get("ref_area") or "").strip().upper()
        resuelto = _periodo(fila.get("time") or "")
        if not area or resuelto is None:
            continue
        anyo, periodo_codigo, periodo, fecha = resuelto
        bruto = (fila.get("obs_value") or "").strip()
        try:
            valor = float(bruto) if bruto and bruto.lower() != "nan" else None
        except ValueError:
            valor = None
        por_area.setdefault(area, []).append(
            IloDato(anyo=anyo, periodo_codigo=periodo_codigo, periodo=periodo, valor=valor,
                    tipo_dato=(fila.get("obs_status") or "").strip(), fecha=fecha)
        )
    series = []
    for area, datos in por_area.items():
        datos.sort(key=lambda d: (d.anyo, d.periodo))
        series.append(
            IloSerie(cod=f"{serie_externa}.{area}", nombre=nombre or area, unidad=unidad,
                     nivel="pais", codigo_ine=area, metadata={}, datos=datos)
        )
    series.sort(key=lambda s: s.cod)
    return series
