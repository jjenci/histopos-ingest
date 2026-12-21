"""Fuente PNUD — Informe sobre Desarrollo Humano 2025 (series temporales de índices compuestos).

Fichero: ``HDR25_Composite_indices_complete_time_series.csv`` (hdr.undp.org, 2 MB, CSV ancho
con una fila por país y las columnas ``{indicador}_{año}``, 1990-2023). Licencia
**CC BY 3.0 IGO** (todos los materiales de hdr.undp.org), uso comercial permitido.

Cada fila del catálogo es una COLUMNA-PREFIJO del fichero y lleva ese prefijo como
``serie_externa``: ``hdi`` (IDH), ``hdi_f`` / ``hdi_m`` (IDH de mujeres / hombres), ``ihdi``
(IDH ajustado por desigualdad), ``gii`` (desigualdad de género), ``gdi`` (desarrollo de
género) y ``phdi`` (IDH ajustado por presiones planetarias).

FUERA, por licencia: ``co2_prod`` (CO2 per cápita por producción) es dato del Global Carbon
Project, no un índice del PNUD. Las columnas se quitan ANTES de guardar el blob, así que ni
siquiera quedan en el raw lake. El resto de columnas de componentes (esperanza de vida,
escolarización, RNB per cápita…) tampoco se publican: no son índices compuestos y los
componentes ya salen de sus propios proveedores.

Las filas de agregados regionales (``ZZA.VHHD``, ``ZZB.…``) las filtra `admitir`: no están
en ``world.country``.
"""

from __future__ import annotations

import csv
import io
import re

from ..net import PoliteResponse, PoliteSession
from . import ficheros
from .ficheros import AnualSerie

URL = (
    "https://hdr.undp.org/sites/default/files/2025_HDR/"
    "HDR25_Composite_indices_complete_time_series.csv"
)

# Prefijos de columna que NO se guardan (datos de terceros).
EXCLUIDOS = ("co2_prod",)

_COLUMNA = re.compile(r"^(?P<prefijo>[a-z0-9_]+)_(?P<anyo>\d{4})$")


def _excluida(columna: str) -> bool:
    return any(columna == p or columna.startswith(p + "_") for p in EXCLUIDOS)


def recortar(texto: str) -> str:
    """Quita del CSV las columnas excluidas y lo reescribe con saltos de línea ``\\n``."""
    filas = list(csv.reader(io.StringIO(texto)))
    if not filas or "iso3" not in filas[0]:
        raise RuntimeError(f"PNUD: cabecera inesperada {filas[0][:6] if filas else filas!r}")
    mantener = [i for i, c in enumerate(filas[0]) if not _excluida(c)]
    salida = io.StringIO()
    w = csv.writer(salida, lineterminator="\n")
    for f in filas:
        if f:
            w.writerow([f[i] if i < len(f) else "" for i in mantener])
    return salida.getvalue()


def fetch_datos(session: PoliteSession) -> tuple[str, PoliteResponse, str]:
    resp = ficheros.descargar_una_vez(session, URL)
    # El CSV del PNUD viene en Windows-1252 (p. ej. «Côte d'Ivoire»), no en UTF-8.
    texto = recortar(resp.content.decode("cp1252"))
    return URL, ficheros.sintetica(URL, resp, texto.encode("utf-8")), texto


def parse_datos(
    payload: str, prefijo: str, *, nombre: str = "", unidad: str = ""
) -> list[AnualSerie]:
    """Una serie por país para el prefijo pedido (``hdi``, ``hdi_f``, ``ihdi``…)."""
    lector = csv.reader(io.StringIO(payload))
    cabecera = next(lector)
    anyos: list[tuple[int, int]] = []
    for i, c in enumerate(cabecera):
        m = _COLUMNA.match(c)
        if m and m["prefijo"] == prefijo:
            anyos.append((int(m["anyo"]), i))
    if not anyos:
        raise RuntimeError(f"PNUD: el fichero no tiene columnas '{prefijo}_AAAA'")
    iso, pais = cabecera.index("iso3"), cabecera.index("country")
    series = []
    for fila in lector:
        codigo = (fila[iso] if iso < len(fila) else "").strip().upper()
        if not codigo:
            continue
        datos = [
            ficheros.dato_anual(anyo, v)
            for anyo, i in sorted(anyos)
            if i < len(fila) and (v := ficheros.numero(fila[i])) is not None
        ]
        if not datos:
            continue
        nombre_pais = fila[pais].strip() if pais < len(fila) else ""
        series.append(
            AnualSerie(cod=f"{prefijo}.{codigo}",
                       nombre=f"{nombre} · {nombre_pais}" if nombre_pais else nombre,
                       unidad=unidad, nivel="pais", codigo_ine=codigo, metadata={}, datos=datos)
        )
    return sorted(series, key=lambda s: s.cod)
