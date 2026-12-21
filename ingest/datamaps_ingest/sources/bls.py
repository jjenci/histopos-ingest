"""Fuente BLS — Local Area Unemployment Statistics (LAUS): tasa de paro mensual por estado.

Serie por estado ``LASST{FIPS}0000000000003``: «ST» = estado, medida ``03`` = tasa de paro,
desestacionalizada (la «S» de ``LASST``). 50 estados + DC + Puerto Rico, 1976-01 → hoy.

POR LA API Y NO POR EL FICHERO PLANO. El plan (ficha 7) pedía
``download.bls.gov/pub/time.series/la/la.data.3.AllStatesS``, que el 2026-10-07 respondía 200.
El 2026-10-18 ``download.bls.gov`` devuelve 403 «Access Denied» a este servidor con CUALQUIER
User-Agent (el de la ingesta, uno de navegador, curl, ``requests``): es un bloqueo de su
anti-bots, no del UA. La API v2 sí responde, y es la vía automatizada que el BLS documenta.
Sin clave admite 25 consultas al día, 25 series y 10 años por consulta: las 52 series de
1976 a hoy son 3 lotes × 6 ventanas = 18 consultas, así que **una ingesta completa al día**.
Con ``BLS_API_KEY`` (registro gratuito) son 50 series y 20 años: 2 × 3 = 6 consultas.

El blob es la transcripción JSON estable de las respuestas (serie → periodo → valor), así que
dos capturas iguales dan el mismo ``snapshot_hash`` aunque la API cambie el orden.

LICENCIA: dominio público (obra del Gobierno de EE. UU.); el BLS pide citarlo.
"""

from __future__ import annotations

import json
import os
from datetime import date

from ..net import PoliteResponse, PoliteSession
from . import ficheros
from .estados_eeuu import ESTADOS, dato_mensual, iso_de_fips, numero, serie

URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
DESDE = 1976
MEDIDAS = {"03": "tasa de paro"}


def id_serie(fips: str, medida: str = "03") -> str:
    return f"LASST{fips}00000000000{medida}"


def _limites(con_clave: bool) -> tuple[int, int]:
    """(series por consulta, años por consulta) de la API v2."""
    return (50, 20) if con_clave else (25, 10)


def ventanas(desde: int, hasta: int, anyos: int) -> list[tuple[int, int]]:
    """Tramos de `anyos` años que cubren [desde, hasta], del más reciente al más antiguo."""
    out = []
    fin = hasta
    while fin >= desde:
        ini = max(desde, fin - anyos + 1)
        out.append((ini, fin))
        fin = ini - 1
    return out


def fetch_datos(
    session: PoliteSession, medida: str = "03", *, desde: int = DESDE, hasta: int | None = None,
    clave: str | None = None,
) -> tuple[str, PoliteResponse, dict]:
    if medida not in MEDIDAS:
        raise ValueError(f"BLS LAUS: medida {medida!r} desconocida; hay {sorted(MEDIDAS)}")
    clave = clave if clave is not None else os.environ.get("BLS_API_KEY") or None
    hasta = hasta or date.today().year
    por_lote, anyos = _limites(bool(clave))
    ids = [id_serie(f, medida) for f, _, _ in ESTADOS]
    datos: dict[str, dict[str, list]] = {i: {} for i in ids}
    ultima: PoliteResponse | None = None
    for ini, fin in ventanas(desde, hasta, anyos):
        for k in range(0, len(ids), por_lote):
            cuerpo: dict = {"seriesid": ids[k:k + por_lote],
                            "startyear": str(ini), "endyear": str(fin)}
            if clave:
                cuerpo["registrationkey"] = clave
            ultima = session.post(URL, json=cuerpo)
            respuesta = json.loads(ultima.content)
            if respuesta.get("status") != "REQUEST_SUCCEEDED":
                raise RuntimeError(f"BLS API {ini}-{fin}: {respuesta.get('status')} "
                                   f"{respuesta.get('message')}")
            for s in respuesta["Results"]["series"]:
                for d in s.get("data", []):
                    notas = sorted(
                        {n.get("code") for n in d.get("footnotes") or [] if n.get("code")})
                    clave_p = f"{d['year']}-{d['period']}"
                    datos[s["seriesID"]][clave_p] = [d.get("value"), "".join(notas)]
    assert ultima is not None
    doc = {"url": URL, "medida": medida, "desde": desde, "hasta": hasta,
           "series": {i: dict(sorted(v.items())) for i, v in datos.items()}}
    blob = ficheros.json_estable(doc)
    return URL, ficheros.sintetica(URL, ultima, blob), json.loads(blob)


def parse_datos(payload: dict, medida: str = "03", *, nombre: str = "", unidad: str = ""):
    """Una serie por estado. `M13` (media anual) se descarta: es un derivado del BLS y la
    expresión es mensual; los huecos (`-`, octubre de 2025 por el cierre federal) también."""
    if payload.get("medida") != medida:
        raise RuntimeError(
            f"BLS LAUS: el blob es de la medida {payload.get('medida')!r}, no {medida!r}")
    series = []
    for sid, por_periodo in payload["series"].items():
        iso = iso_de_fips(sid[5:7])
        if iso is None or not sid.startswith("LASST"):
            continue
        datos = []
        for clave_periodo, (valor, notas) in por_periodo.items():
            anyo, periodo = clave_periodo.split("-")
            if not periodo.startswith("M") or periodo == "M13":
                continue
            v = numero(valor)
            if v is not None:
                datos.append(
                    dato_mensual(int(anyo), int(periodo[1:]), v, "P" if "P" in notas else ""))
        if datos:
            series.append(serie(f"laus_{medida}", iso, datos, nombre=nombre, unidad=unidad))
    return sorted(series, key=lambda s: s.cod)
