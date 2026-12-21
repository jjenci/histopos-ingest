"""Fuente BCE — tipos de cambio de referencia (`EXR/M..EUR.SP00.A`, SDMX-CSV).

Endpoint: ``https://data-api.ecb.europa.eu/service/data/EXR/M..EUR.SP00.A?format=csvdata``

Datos abiertos, sin clave (HTTP 200 con el UA de `net.PoliteSession`, comprobado
el 2026-10-07). Una petición trae las 44 divisas y todos los meses desde 1999.
Cada fila del CSV es una observación: ``CURRENCY`` (divisa), ``TIME_PERIOD``
(``AAAA-MM``), ``OBS_VALUE`` (unidades de divisa por 1 euro, media del mes) y
``OBS_STATUS``.

El valor se guarda TAL CUAL, moneda nacional por euro, sin invertir ni
convertir: los términos del BCE exigen que las estadísticas «are not modified»
(decisión D2 del plan de fase B: `derivable=false`).

La divisa se traduce al PAÍS EMISOR (`DIVISA_PAIS`, ISO-3). Las divisas
retiradas por la entrada en el euro (GRD, CYP, EEK…) conservan su serie
histórica en el país que las emitía. El euro no es divisa de este flujo (es el
denominador) y no hay entrada para él.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from .eurostat import periodo_de

URL = "https://data-api.ecb.europa.eu/service/data/EXR/M..EUR.SP00.A?format=csvdata"

# Divisa → ISO-3 del país emisor. Las 44 divisas del flujo.
DIVISA_PAIS: dict[str, str] = {
    "ARS": "ARG", "AUD": "AUS", "BGN": "BGR", "BRL": "BRA", "CAD": "CAN",
    "CHF": "CHE", "CNY": "CHN", "CYP": "CYP", "CZK": "CZE", "DKK": "DNK",
    "DZD": "DZA", "EEK": "EST", "GBP": "GBR", "GRD": "GRC", "HKD": "HKG",
    "HRK": "HRV", "HUF": "HUN", "IDR": "IDN", "ILS": "ISR", "INR": "IND",
    "ISK": "ISL", "JPY": "JPN", "KRW": "KOR", "LTL": "LTU", "LVL": "LVA",
    "MAD": "MAR", "MTL": "MLT", "MXN": "MEX", "MYR": "MYS", "NOK": "NOR",
    "NZD": "NZL", "PHP": "PHL", "PLN": "POL", "RON": "ROU", "RUB": "RUS",
    "SEK": "SWE", "SGD": "SGP", "SIT": "SVN", "SKK": "SVK", "THB": "THA",
    "TRY": "TUR", "TWD": "TWN", "USD": "USA", "ZAR": "ZAF",
}


@dataclass(frozen=True)
class EcbDato:
    anyo: int
    periodo_codigo: str        # 'M01'…'M12'
    periodo: str               # '2026-M08'
    valor: float | None
    tipo_dato: str             # OBS_STATUS ('A'…)
    fecha: date | None


@dataclass
class EcbSerie:
    cod: str                   # '{serie_externa}.{divisa}'
    nombre: str
    unidad: str
    nivel: str                 # 'pais'
    codigo_ine: str | None     # ISO-3 del país emisor (ya resuelto, sin BD)
    metadata: dict[str, str]
    datos: list[EcbDato] = field(default_factory=list)


def fetch_datos(session: PoliteSession) -> tuple[str, PoliteResponse, bytes]:
    """Descarga el CSV completo. No se parsea aquí: un parser roto no debe
    impedir guardar el snapshot (mismo reparto que `bis.fetch_datos`)."""
    resp = session.get(URL)
    if b"CURRENCY" not in resp.content[:400]:
        raise RuntimeError(f"BCE EXR: respuesta inesperada {resp.content[:200]!r}")
    return URL, resp, resp.content


def parse_datos(
    content: bytes, serie_externa: str, *, nombre: str = "", unidad: str = ""
) -> list[EcbSerie]:
    """Una `EcbSerie` por divisa conocida. Las divisas que no están en
    `DIVISA_PAIS` se descartan (una divisa nueva en el flujo no debe colarse
    sin país emisor verificado)."""
    por_divisa: dict[str, list[EcbDato]] = {}
    for fila in csv.DictReader(io.StringIO(content.decode("utf-8-sig"))):
        divisa = (fila.get("CURRENCY") or "").strip().upper()
        if divisa not in DIVISA_PAIS:
            continue
        resuelto = periodo_de((fila.get("TIME_PERIOD") or "").strip())
        if resuelto is None:
            continue
        anyo, periodo_codigo, periodo, fecha = resuelto
        bruto = (fila.get("OBS_VALUE") or "").strip()
        try:
            valor = float(bruto) if bruto and bruto.lower() != "nan" else None
        except ValueError:
            valor = None
        por_divisa.setdefault(divisa, []).append(
            EcbDato(anyo=anyo, periodo_codigo=periodo_codigo, periodo=periodo, valor=valor,
                    tipo_dato=(fila.get("OBS_STATUS") or "").strip(), fecha=fecha)
        )
    series = []
    for divisa, datos in por_divisa.items():
        datos.sort(key=lambda d: (d.anyo, d.periodo))
        series.append(
            EcbSerie(
                cod=f"{serie_externa}.{divisa}",
                nombre=f"{nombre} ({divisa})" if nombre else divisa,
                unidad=unidad, nivel="pais", codigo_ine=DIVISA_PAIS[divisa],
                metadata={}, datos=datos,
            )
        )
    series.sort(key=lambda s: s.cod)
    return series
