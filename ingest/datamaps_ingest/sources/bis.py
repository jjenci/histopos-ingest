"""Fuente BIS — tipos de interés oficiales de bancos centrales (`WS_CBPOL`, SDMX-CSV).

Endpoint: ``https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/M.?format=csv``

Datos abiertos: no requiere API key (HTTP 200 con el UA de `net.PoliteSession`,
comprobado el 2026-10-07). Licencia: «Terms of permitted use of BIS statistics»
(https://data.bis.org/help/legal) — uso sin restricción con atribución al BIS,
sin cargo adicional en productos comerciales, "no other use is permissible" (no
habla de prohibir derivar, a diferencia del BCE: ver `licencia_clasificacion` en
`catalogs/phase1_spain_sources.csv`).

Una sola petición trae TODAS las áreas y TODOS los meses desde 1945: no hay
paginación ni filtro por país en la URL (a diferencia del Banco Mundial y
Eurostat, que sí filtran). El CSV es tabular, con una fila por observación:

    FREQ,REF_AREA,UNIT_MEASURE,UNIT_MULT,TIME_FORMAT,COMPILATION,DECIMALS,
    SOURCE_REF,SUPP_INFO_BREAKS,TITLE,TIME_PERIOD,OBS_VALUE,OBS_STATUS,
    OBS_CONF,OBS_PRE_BREAK

`TIME_PERIOD` ya viene en la forma `'YYYY-MM'` que usa Eurostat, así que se
reutiliza `eurostat.periodo_de` en vez de duplicar el parseo de fecha.

── Zona euro (decisión D1 del plan) ───────────────────────────────────────────

`REF_AREA` incluye `XM` (zona euro, BCE) y 10 series nacionales DISCONTINUADAS
el mes en que su país entró en el euro (España: 1945-01 → 1998-12). `XM` no es
un país — no tiene fila en `world.country` y `admitir` lo filtraría solo— así
que `replicar_zona_euro` fabrica, a partir de la serie `XM`, una serie DERIVADA
por cada miembro de la zona euro desde su fecha de adhesión: España tiene así
una serie continua 1945-2026 (BdE hasta 1998 en `tipo_interes`, BCE después, vía
este indicador), que es lo que Datosmacro enseña. Antes de la fecha de adhesión
no se publica nada: el tipo de la zona euro no es el mismo instrumento que el
tipo nacional previo, y mezclarlos sin fecha de corte inventaría continuidad.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from .eurostat import periodo_de

BASE_URL = "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0"

REF_AREA_EURO = "XM"


@dataclass(frozen=True)
class BisDato:
    anyo: int
    periodo_codigo: str        # 'M01'…'M12'
    periodo: str               # '2026-M08'
    valor: float | None
    tipo_dato: str              # OBS_STATUS ('A'…)
    fecha: date | None


@dataclass
class BisSerie:
    cod: str                     # '{serie_externa}.{REF_AREA}'
    nombre: str
    unidad: str
    nivel: str                   # 'pais' siempre (XM se filtra o se replica)
    codigo_ine: str | None       # REF_AREA en ISO-2 hasta que `admitir` lo traduzca
    metadata: dict[str, str]     # vacío: no hay variantes en este dataset
    datos: list[BisDato] = field(default_factory=list)
    derivacion: dict[str, object] | None = None


# Miembros de la zona euro con su fecha de adhesión (primer día del mes en que
# el BCE pasa a fijar su tipo oficial). Bulgaria entra el 2026-01-01 según la
# decisión del Consejo Europeo recogida en el plan de la fase B; es la única
# fecha de este diccionario que no es ya historia cerrada al escribir esto.
EURO_MIEMBROS: dict[str, date] = {
    "AT": date(1999, 1, 1), "BE": date(1999, 1, 1), "DE": date(1999, 1, 1),
    "ES": date(1999, 1, 1), "FI": date(1999, 1, 1), "FR": date(1999, 1, 1),
    "IE": date(1999, 1, 1), "IT": date(1999, 1, 1), "LU": date(1999, 1, 1),
    "NL": date(1999, 1, 1), "PT": date(1999, 1, 1),
    "GR": date(2001, 1, 1),
    "SI": date(2007, 1, 1),
    "CY": date(2008, 1, 1), "MT": date(2008, 1, 1),
    "SK": date(2009, 1, 1),
    "EE": date(2011, 1, 1),
    "LV": date(2014, 1, 1),
    "LT": date(2015, 1, 1),
    "HR": date(2023, 1, 1),
    "BG": date(2026, 1, 1),
}


def dataset_url(freq: str = "M") -> str:
    return f"{BASE_URL}/{freq}.?format=csv"


def fetch_datos(
    session: PoliteSession, *, freq: str = "M"
) -> tuple[str, PoliteResponse, bytes]:
    """Descarga el CSV completo (todas las áreas, todos los periodos).

    No se parsea aquí (mismo reparto que `imf_sdmx.fetch_datos`): un parser roto
    no debe impedir guardar el snapshot.
    """
    url = dataset_url(freq)
    resp = session.get(url)
    if b"REF_AREA" not in resp.content[:200]:
        raise RuntimeError(f"BIS WS_CBPOL: respuesta inesperada {resp.content[:200]!r}")
    return url, resp, resp.content


def parse_datos(
    content: bytes, serie_externa: str, *, nombre: str = "", unidad: str = ""
) -> list[BisSerie]:
    """Convierte el CSV en una `BisSerie` por `REF_AREA`, incluida `XM`.

    `XM` sale con `nivel='pais'` y `codigo_ine='XM'` igual que cualquier otra
    área: no es un país de `world.country`, así que `admitir` la filtraría sola
    si no fuera porque `replicar_zona_euro` la consume antes para fabricar las
    series derivadas de sus miembros. La serie `XM` original NUNCA se publica
    (decisión D1): no hay ubicación «zona euro» en el mapa.
    """
    texto = content.decode("utf-8-sig")
    por_area: dict[str, list[BisDato]] = {}
    titulos: dict[str, str] = {}
    for fila in csv.DictReader(io.StringIO(texto)):
        area = (fila.get("REF_AREA") or "").strip().upper()
        tiempo = (fila.get("TIME_PERIOD") or "").strip()
        if not area or not tiempo:
            continue
        resuelto = periodo_de(tiempo)
        if resuelto is None:
            continue
        anyo, periodo_codigo, periodo, fecha = resuelto
        bruto = (fila.get("OBS_VALUE") or "").strip()
        try:
            valor = float(bruto) if bruto and bruto.lower() != "nan" else None
        except ValueError:
            valor = None
        por_area.setdefault(area, []).append(
            BisDato(anyo=anyo, periodo_codigo=periodo_codigo, periodo=periodo,
                    valor=valor, tipo_dato=(fila.get("OBS_STATUS") or "").strip(), fecha=fecha)
        )
        titulos.setdefault(area, (fila.get("TITLE") or "").strip())

    series = []
    for area, datos in por_area.items():
        datos.sort(key=lambda d: (d.anyo, d.periodo))
        etiqueta = titulos.get(area) or f"{nombre} ({area})" if nombre else area
        series.append(
            BisSerie(
                cod=f"{serie_externa}.{area}", nombre=etiqueta, unidad=unidad,
                nivel="pais", codigo_ine=area, metadata={}, datos=datos,
            )
        )
    series.sort(key=lambda s: s.cod)
    return series


def replicar_zona_euro(
    series: list[BisSerie], serie_externa: str, *, nombre: str = "", unidad: str = ""
) -> list[BisSerie]:
    """Una `BisSerie` derivada por miembro de la zona euro, a partir de `XM`.

    Solo se replican los periodos desde la fecha de adhesión del país (inclusive):
    antes de esa fecha el BCE no fijaba el tipo de ese país, así que no hay nada
    que replicar — y si el país tenía su propia serie nacional del BIS, esa serie
    (publicada aparte, como `observado`) ya cubre esos meses.
    """
    xm = next((s for s in series if s.codigo_ine == REF_AREA_EURO), None)
    if xm is None:
        return []
    derivacion_base = {
        "operacion": "replicacion",
        "operandos": ["tipo_interes_oficial.XM", "fecha_adhesion_euro"],
        "formula": (
            "tipo oficial de la zona euro (BCE, vía BIS WS_CBPOL) replicado al país "
            "desde su fecha de adhesión al euro; antes de esa fecha no se publica"
        ),
        "referencia": REF_AREA_EURO,
    }
    out: list[BisSerie] = []
    for iso2, adhesion in EURO_MIEMBROS.items():
        datos = [
            BisDato(anyo=d.anyo, periodo_codigo=d.periodo_codigo, periodo=d.periodo,
                    valor=d.valor, tipo_dato=d.tipo_dato, fecha=d.fecha)
            for d in xm.datos
            if d.fecha is not None and d.fecha >= adhesion
        ]
        if not datos:
            continue
        out.append(
            BisSerie(
                cod=f"{serie_externa}.{REF_AREA_EURO}-{iso2}",
                nombre=f"{nombre} ({iso2}, vía zona euro)" if nombre else f"{REF_AREA_EURO}-{iso2}",
                unidad=unidad, nivel="pais", codigo_ine=iso2, metadata={},
                datos=datos, derivacion=dict(derivacion_base, miembro=iso2,
                                              adhesion=adhesion.isoformat()),
            )
        )
    return out
