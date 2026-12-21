"""Fuente Comisión Europea — Weekly Oil Bulletin, histórico de precios desde 2005 (xlsx).

Página: ``https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en``. El
enlace al xlsx histórico (``Weekly_Oil_Bulletin_Prices_History_*.xlsx``, 4,5 MB) lleva
un UUID que cambia al reeditarlo: se resuelve leyendo la página y ``URL_RESPALDO`` es
solo la última conocida (comprobada el 2026-10-07). Licencia: aviso legal de la
Comisión (reutilización con cita; Decisión 2011/833/UE).

Solo se leen dos hojas: ``Prices with taxes`` y ``Prices wo taxes``. Cada una trae en
la fila 1 una cabecera por columna con el patrón ``{PAIS}_price_with_tax_{producto}``
(``…wo_tax_…`` en la otra) y en la columna de la fecha, desde la fila 4, un serial de
Excel (el lunes de la semana). **Se localizan las columnas por NOMBRE de cabecera**:
cada bloque de país tiene un ancho distinto (el Reino Unido o Irlanda traen menos
productos) y una posición fija correría los datos de un país a otro. Los agregados
``EU`` y ``EUR`` no son países y no se leen.

Productos: ``euro95`` (gasolina 95), ``diesel`` (gasóleo de automoción) y
``heating_oil`` (gasóleo de calefacción), en € por 1.000 l. Fuelóleos y GLP quedan
fuera de alcance.

Periodo: como el diario del BdE — ``periodo`` = ``AAAA-MM-DD`` (el lunes),
``periodo_codigo`` = ``'W'`` y ``fecha`` = ese día.

País: el código de dos letras del boletín sigue a Eurostat (``GR`` en el fichero, pero
se acepta ``EL``; ``UK`` es Reino Unido): se traduce a ISO-2 con los mismos dos casos
especiales y ``admitir`` lo pasa a ISO-3 con ``world.country``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from ..net import PoliteResponse, PoliteSession
from . import xlsx

PAGINA = "https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en"
URL_RESPALDO = (
    "https://energy.ec.europa.eu/document/download/906e60ca-8b6a-44e7-8589-652854d2fd3f_en"
    "?filename=Weekly_Oil_Bulletin_Prices_History_maticni_4web.xlsx"
)
_ENLACE = re.compile(r'href="(/document/download/[^"]*Prices_History[^"]*\.xlsx)"')

# serie_externa del catálogo → (hoja, infijo de la cabecera)
HOJAS: dict[str, tuple[str, str]] = {
    "with_tax": ("Prices with taxes", "price_with_tax"),
    "wo_tax": ("Prices wo taxes", "price_wo_tax"),
}
# sufijo de la cabecera → valor de la dimensión `carburante`
PRODUCTOS: dict[str, str] = {
    "euro95": "gasolina_95",
    "diesel": "gasoleo_auto",
    "heating_oil": "gasoleo_calefaccion",
}
# Código del boletín → ISO-2. Solo los dos en que no coincide con ISO 3166-1.
A_ISO2 = {"EL": "GR", "UK": "GB"}
AGREGADOS = {"EU", "EUR"}

_EPOCA_EXCEL = date(1899, 12, 30)
_CACHE: dict[str, PoliteResponse] = {}


@dataclass(frozen=True)
class OilDato:
    anyo: int
    periodo_codigo: str        # 'W'
    periodo: str               # '2026-09-28'
    valor: float | None
    tipo_dato: str
    fecha: date | None


@dataclass
class OilSerie:
    cod: str                   # '{serie_externa}.{ISO-2}'
    nombre: str
    unidad: str
    nivel: str                 # 'pais'
    codigo_ine: str | None     # ISO-2 (admitir lo pasa a ISO-3)
    metadata: dict[str, str]
    datos: list[OilDato] = field(default_factory=list)


def dividir_serie_externa(serie_externa: str) -> tuple[str, str]:
    """``'with_tax:euro95'`` → ``('with_tax', 'euro95')``."""
    hoja, sep, producto = serie_externa.partition(":")
    if not sep or hoja not in HOJAS or producto not in PRODUCTOS:
        raise ValueError(f"Oil Bulletin: serie_externa mal formada {serie_externa!r}")
    return hoja, producto


def fetch_datos(session: PoliteSession) -> tuple[str, PoliteResponse, bytes]:
    """Descarga el xlsx histórico (una vez por proceso: el catálogo pide 6 rebanadas)."""
    resp = _CACHE.get("xlsx")
    if resp is None:
        url = URL_RESPALDO
        try:
            m = _ENLACE.search(session.get(PAGINA).content.decode("utf-8", "replace"))
            if m:
                url = "https://energy.ec.europa.eu" + m.group(1).replace("&amp;", "&")
        except Exception:  # noqa: BLE001 — la página es solo un atajo; hay enlace de respaldo
            pass
        resp = session.get(url)
        if resp.content[:2] != b"PK":
            raise RuntimeError(f"Oil Bulletin: la respuesta no es un xlsx ({resp.content[:120]!r})")
        _CACHE["xlsx"] = resp
    return resp.url, resp, resp.content


def _fecha(serial: str | None) -> date | None:
    try:
        return _EPOCA_EXCEL + timedelta(days=int(float(serial or "")))
    except ValueError:
        return None


def parse_datos(
    content: bytes, serie_externa: str, *, nombre: str = "", unidad: str = ""
) -> list[OilSerie]:
    """Una `OilSerie` por país con el producto pedido, localizada por cabecera."""
    clave_hoja, producto = dividir_serie_externa(serie_externa)
    hoja, infijo = HOJAS[clave_hoja]
    filas = xlsx.leer_hoja(content, nombre=hoja)
    if not filas:
        raise RuntimeError(f"Oil Bulletin: la hoja {hoja!r} está vacía")

    patron = re.compile(rf"^([A-Z]{{2,3}})_{infijo}_{re.escape(producto)}$")
    columnas: dict[str, int] = {}
    for i, cab in enumerate(filas[0]):
        m = patron.match((cab or "").strip())
        if m and m.group(1) not in AGREGADOS:
            columnas[m.group(1)] = i
    if not columnas:
        raise RuntimeError(f"Oil Bulletin: ninguna cabecera {infijo}_{producto} en {hoja!r}")

    col_fecha = next(
        (i for i, c in enumerate(filas[2] if len(filas) > 2 else [])
         if (c or "").strip() == "Date"),
        0,
    )
    por_pais: dict[str, list[OilDato]] = {p: [] for p in columnas}
    for fila in filas[3:]:
        f = _fecha(fila[col_fecha] if col_fecha < len(fila) else None)
        if f is None:
            continue
        for pais, i in columnas.items():
            bruto = fila[i] if i < len(fila) else None
            try:
                valor = float(bruto) if bruto not in (None, "") else None
            except ValueError:
                valor = None
            if valor is None:
                continue
            por_pais[pais].append(
                OilDato(anyo=f.year, periodo_codigo="W", periodo=f.isoformat(), valor=valor,
                        tipo_dato="", fecha=f)
            )
    series = []
    for pais, datos in por_pais.items():
        if not datos:
            continue
        datos.sort(key=lambda d: d.periodo)
        iso2 = A_ISO2.get(pais, pais)
        series.append(
            OilSerie(cod=f"{serie_externa}.{iso2}", nombre=nombre or iso2, unidad=unidad,
                     nivel="pais", codigo_ine=iso2, metadata={}, datos=datos)
        )
    series.sort(key=lambda s: s.cod)
    return series
