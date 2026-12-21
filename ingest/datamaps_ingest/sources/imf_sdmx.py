"""Fuente FMI vía la API SDMX 2.1 del portal de datos (sin clave).

Endpoint base: https://api.imf.org/external/sdmx/2.1

Es la puerta GRANDE del FMI: el DataMapper (`sources/imf.py`) solo expone 132
indicadores de 14 datasets, mientras que el portal SDMX publica ~90 datasets
(WEO completo, IPC, tipos de cambio, GFS, FAS, PCPS…) con sus vintages. Medido
el 2026-10-02: 200 sin clave desde el VPS con el UA de `net.PoliteSession`
(data.imf.org e imf.org siguen dando 403 — la API vive en otro host).

Tres operaciones, todas GET y XML:

  · `dataflow/{agency}/{flow}/latest?references=all` → dimensiones del DSD y
    nombres de cada código (vía concept scheme → codelist).
  · `availableconstraint/{agency},{flow}/{key}/all/all` → qué códigos tienen dato
    de verdad, nº de series y rango temporal (anotaciones `sdmx_metrics`).
  · `data/{agency},{flow}/{key}` → observaciones (StructureSpecificData).

**Forma de la clave.** Todos los flows que usamos tienen `COUNTRY` como primera
dimensión y `FREQUENCY` como última, así que la clave de un indicador para
todos los países es `.{resto}.A`, donde `resto` son las dimensiones intermedias
unidas por `.` (p.ej. `LUR` en el WEO, `XDC_USD.PA_RT` en ER). Ese `resto` es lo
que el catálogo guarda como `serie_externa`, y la serie de un país es
`{serie_externa}.{ISO3}` — el MISMO `cod` que producía el DataMapper para el
WEO, de modo que pasar el WEO de un adaptador a otro no duplica series.

**Escala — OJO, al revés que el DataMapper.** `OBS_VALUE` viene en UNIDADES
(el PIB de España 2024 es `1725152074000` US$, la población `49077984`
personas); `SCALE` (9, 6…) es solo la escala en que el FMI lo *muestra*. El
DataMapper, en cambio, sirve ya escalado (1725,15 miles de millones; 49,08
millones). Así que un mismo código cambia de `factor_canonico` según la vía:
`NGDPD`→`M US$` es ×1000 por DataMapper y ×1e-6 por SDMX. No se aplica nada
aquí; `escala_de()` existe para que el adaptador compruebe que la fila del
catálogo se escribió para la serie que de verdad llega.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from .imf import ImfDato, ImfSerie

BASE_URL = "https://api.imf.org/external/sdmx/2.1"

_S = "{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure}"
_C = "{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common}"
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

DIMS_PAIS = ("COUNTRY", "JURISDICTION", "REF_AREA")
DIMS_FRECUENCIA = ("FREQUENCY", "FREQ")

# Periodos anuales: '2024'. Otras frecuencias ('2024-M01', '2024-Q1') no entran
# en este adaptador, que solo publica series anuales.
_ANYO = re.compile(r"^\d{1,4}$")


# ── Estructura ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Dataflow:
    agency: str
    id: str
    version: str
    nombre: str
    descripcion: str

    @property
    def es_vintage(self) -> bool:
        """`WEO_2025_OCT_VINTAGE`, `CPI_2026_MAY_VINTAGE`…: copias congeladas."""
        return self.id.endswith("_VINTAGE")


@dataclass
class Dimension:
    id: str
    posicion: int
    codelist: str | None
    codigos: dict[str, str] = field(default_factory=dict)  # código → nombre (en)


@dataclass
class Estructura:
    flow: Dataflow
    dimensiones: list[Dimension]

    def dimension(self, dim_id: str) -> Dimension | None:
        return next((d for d in self.dimensiones if d.id == dim_id), None)

    @property
    def dim_pais(self) -> str | None:
        """La dimensión territorial. Casi todos los flows la llaman `COUNTRY`, pero ISORA
        usa `JURISDICTION` y los de formato SDMX estándar (NA_MAIN, SDG) `REF_AREA`."""
        ids = [d.id for d in self.dimensiones]
        return next((c for c in DIMS_PAIS if c in ids), None)

    @property
    def intermedias(self) -> list[Dimension]:
        """Dimensiones que no son ni el territorio ni la frecuencia: las que forman
        `serie_externa` en los flows con forma `COUNTRY.….FREQUENCY`."""
        fuera = {self.dim_pais, *DIMS_FRECUENCIA}
        return [d for d in self.dimensiones if d.id not in fuera]


def _texto_en(elem: ET.Element, tag: str) -> str:
    """Primer `tag` en inglés (o el primero que haya) de `elem`."""
    candidatos = elem.findall(tag)
    for c in candidatos:
        if c.get(_XML_LANG) == "en":
            return " ".join((c.text or "").split())
    return " ".join((candidatos[0].text or "").split()) if candidatos else ""


def dataflows_url() -> str:
    return f"{BASE_URL}/dataflow"


def fetch_dataflows(session: PoliteSession) -> tuple[str, PoliteResponse, list[Dataflow]]:
    url = dataflows_url()
    resp = session.get(url)
    return url, resp, parse_dataflows(resp.content)


def parse_dataflows(content: bytes) -> list[Dataflow]:
    root = ET.fromstring(content)
    out = [
        Dataflow(
            agency=df.get("agencyID") or "",
            id=df.get("id") or "",
            version=df.get("version") or "",
            nombre=_texto_en(df, f"{_C}Name"),
            descripcion=_texto_en(df, f"{_C}Description"),
        )
        for df in root.iter(f"{_S}Dataflow")
    ]
    out.sort(key=lambda f: (f.agency, f.id))
    return out


def estructura_url(agency: str, flow: str) -> str:
    return f"{BASE_URL}/dataflow/{agency}/{flow}/latest?references=all"


def fetch_estructura(
    session: PoliteSession, agency: str, flow: str
) -> tuple[str, PoliteResponse, Estructura]:
    url = estructura_url(agency, flow)
    resp = session.get(url)
    return url, resp, parse_estructura(resp.content, agency, flow)


def parse_estructura(content: bytes, agency: str, flow: str) -> Estructura:
    """DSD del flow con el nombre de cada código de cada dimensión.

    La dimensión apunta a un concepto (`ConceptIdentity`) y el concepto a su
    codelist (`CoreRepresentation`); una `LocalRepresentation` en la propia
    dimensión, si existe, manda sobre la del concepto.
    """
    root = ET.fromstring(content)
    df = next(
        (d for d in root.iter(f"{_S}Dataflow") if d.get("id") == flow),
        None,
    )
    if df is None:
        raise RuntimeError(f"FMI SDMX {agency},{flow}: el dataflow no viene en la respuesta")
    flujo = Dataflow(
        agency=df.get("agencyID") or agency,
        id=flow,
        version=df.get("version") or "",
        nombre=_texto_en(df, f"{_C}Name"),
        descripcion=_texto_en(df, f"{_C}Description"),
    )

    codelists: dict[str, dict[str, str]] = {}
    for cl in root.iter(f"{_S}Codelist"):
        codelists[cl.get("id") or ""] = {
            c.get("id") or "": _texto_en(c, f"{_C}Name") for c in cl.iter(f"{_S}Code")
        }

    conceptos: dict[tuple[str, str], str] = {}
    for cs in root.iter(f"{_S}ConceptScheme"):
        for concepto in cs.iter(f"{_S}Concept"):
            ref = concepto.find(f"{_S}CoreRepresentation/{_S}Enumeration/Ref")
            if ref is not None:
                conceptos[(cs.get("id") or "", concepto.get("id") or "")] = ref.get("id") or ""

    dims: list[Dimension] = []
    # Solo las dimensiones del DSD (las que llevan `position`); el resto de
    # elementos `Dimension` del documento son de restricciones y otros DSD.
    dsd_ref = df.find(f"{_S}Structure/Ref")
    dsd_id = dsd_ref.get("id") if dsd_ref is not None else None
    for dsd in root.iter(f"{_S}DataStructure"):
        if dsd_id and dsd.get("id") != dsd_id:
            continue
        for d in dsd.iter(f"{_S}Dimension"):
            if d.get("position") is None:
                continue
            local = d.find(f"{_S}LocalRepresentation/{_S}Enumeration/Ref")
            cl_id = local.get("id") if local is not None else None
            if cl_id is None:
                ident = d.find(f"{_S}ConceptIdentity/Ref")
                if ident is not None:
                    cl_id = conceptos.get(
                        (ident.get("maintainableParentID") or "", ident.get("id") or "")
                    )
            dims.append(
                Dimension(
                    id=d.get("id") or "",
                    posicion=int(d.get("position") or 0),
                    codelist=cl_id,
                    codigos=dict(codelists.get(cl_id or "", {})),
                )
            )
        break
    dims.sort(key=lambda x: x.posicion)
    if not dims:
        raise RuntimeError(f"FMI SDMX {agency},{flow}: DSD sin dimensiones")
    return Estructura(flow=flujo, dimensiones=dims)


# ── Disponibilidad ────────────────────────────────────────────────────────────


@dataclass
class Disponibilidad:
    """Lo que de verdad tiene dato bajo una clave (no lo que el DSD permite)."""

    n_series: int | None
    inicio: str | None          # 'YYYY-MM-DD' del primer periodo
    fin: str | None
    valores: dict[str, list[str]]   # dimensión → códigos con dato

    @property
    def anyo_inicio(self) -> int | None:
        return int(self.inicio[:4]) if self.inicio else None

    @property
    def anyo_fin(self) -> int | None:
        return int(self.fin[:4]) if self.fin else None


def disponibilidad_url(agency: str, flow: str, key: str = "all") -> str:
    return f"{BASE_URL}/availableconstraint/{agency},{flow}/{key}/all/all"


def fetch_disponibilidad(
    session: PoliteSession, agency: str, flow: str, key: str = "all"
) -> tuple[str, PoliteResponse, Disponibilidad]:
    url = disponibilidad_url(agency, flow, key)
    resp = session.get(url)
    return url, resp, parse_disponibilidad(resp.content)


def parse_disponibilidad(content: bytes) -> Disponibilidad:
    root = ET.fromstring(content)
    metricas: dict[str, str] = {}
    for ann in root.iter(f"{_C}Annotation"):
        tipo = (ann.findtext(f"{_C}AnnotationType") or "").strip()
        if tipo == "sdmx_metrics":
            metricas[ann.get("id") or ""] = (ann.findtext(f"{_C}AnnotationTitle") or "").strip()
    valores: dict[str, list[str]] = {}
    for kv in root.iter(f"{_C}KeyValue"):
        valores[kv.get("id") or ""] = [
            (v.text or "").strip() for v in kv.findall(f"{_C}Value")
        ]
    n = metricas.get("series_count")
    return Disponibilidad(
        n_series=int(n) if n and n.isdigit() else None,
        inicio=metricas.get("time_period_start") or None,
        fin=metricas.get("time_period_end") or None,
        valores=valores,
    )


# ── Datos ─────────────────────────────────────────────────────────────────────


@dataclass
class SerieSdmx:
    dimensiones: dict[str, str]      # COUNTRY, INDICATOR, … → código
    atributos: dict[str, str]        # SCALE, DECIMALS_DISPLAYED, … (los no dimensión)
    observaciones: list[tuple[str, float | None]]


@dataclass
class DatosSdmx:
    atributos: dict[str, str]        # del DataSet: PUBLICATION_DATE, SHORT_SOURCE_CITATION…
    series: list[SerieSdmx]

    @property
    def publicacion(self) -> date | None:
        """Fecha de publicación del dataset (`PUBLICATION_DATE`, ISO con hora)."""
        valor = self.atributos.get("PUBLICATION_DATE") or ""
        try:
            return date.fromisoformat(valor[:10])
        except ValueError:
            return None


def clave(serie_externa: str, *, pais: str = "", frecuencia: str = "A") -> str:
    """Clave SDMX `{pais}.{serie_externa}.{frecuencia}`; país vacío = todos."""
    return f"{pais}.{serie_externa}.{frecuencia}"


def datos_url(agency: str, flow: str, key: str) -> str:
    return f"{BASE_URL}/data/{agency},{flow}/{key}"


def fetch_datos(
    session: PoliteSession, agency: str, flow: str, key: str
) -> tuple[str, PoliteResponse, bytes]:
    """Descarga las observaciones de una clave. El payload es el XML crudo:
    se parsea en `parse`, no aquí, para que un parser roto no impida guardar
    el snapshot (mismo reparto que el resto de fuentes)."""
    url = datos_url(agency, flow, key)
    resp = session.get(url)
    if b"StructureSpecificData" not in resp.content[:2000]:
        raise RuntimeError(f"FMI SDMX {flow} {key}: respuesta inesperada {resp.content[:200]!r}")
    return url, resp, resp.content


def parse_datos(content: bytes) -> DatosSdmx:
    """Lee StructureSpecificData: `<Series DIM=… ATTR=…><Obs TIME_PERIOD OBS_VALUE/>`.

    No distingue dimensión de atributo en `<Series>` (el XML no lo hace): el
    llamador sabe qué ids son dimensiones (`Estructura`) y separa lo que
    necesita. Valores vacíos o 'NaN' son None.
    """
    root = ET.fromstring(content)
    ds = next((e for e in root.iter() if e.tag.endswith("}DataSet") or e.tag == "DataSet"), None)
    if ds is None:
        return DatosSdmx(atributos={}, series=[])
    atributos_ds = {k: v for k, v in ds.attrib.items() if not k.startswith("{")}
    series: list[SerieSdmx] = []
    for s in ds:
        if not (s.tag == "Series" or s.tag.endswith("}Series")):
            continue
        obs: list[tuple[str, float | None]] = []
        for o in s:
            periodo = o.get("TIME_PERIOD")
            if periodo is None:
                continue
            bruto = (o.get("OBS_VALUE") or "").strip()
            try:
                valor = float(bruto) if bruto and bruto.lower() != "nan" else None
            except ValueError:
                valor = None
            obs.append((periodo, valor))
        series.append(SerieSdmx(dimensiones=dict(s.attrib), atributos=dict(s.attrib),
                                observaciones=obs))
    return DatosSdmx(atributos=atributos_ds, series=series)


def escala_de(serie: SerieSdmx) -> int | None:
    """Potencia de 10 declarada por la serie (`SCALE`); None si no la declara."""
    bruto = serie.atributos.get("SCALE") or serie.atributos.get("UNIT_MULT")
    try:
        return int(bruto) if bruto not in (None, "") else None
    except ValueError:
        return None


def es_de(serie: SerieSdmx, serie_externa: str) -> bool:
    """¿La serie es del indicador pedido? Si la respuesta trae otros (una clave
    con `+`), no se cuelan bajo el `cod` de este: serían la misma serie."""
    indicador = serie.dimensiones.get("INDICATOR")
    return not indicador or indicador in serie_externa.split(".")


def a_series(
    datos: DatosSdmx,
    serie_externa: str,
    *,
    nombre: str = "",
    unidad: str = "",
    pais_mundo: dict[str, str] | None = None,
) -> list[ImfSerie]:
    """Convierte las series SDMX en `ImfSerie` (una por país), solo anuales.

    `pais_mundo` traduce códigos de agregado a la ubicación de nuestro modelo
    (`{'G001': 'WLD'}`): con él, el agregado «World» del FMI sale como serie de
    nivel `mundo`; sin él, todo es `pais` y los agregados los filtra `admitir`.
    """
    traduccion = pais_mundo or {}
    out: list[ImfSerie] = []
    for s in datos.series:
        codigo = (s.dimensiones.get("COUNTRY") or "").strip().upper()
        if not codigo:
            continue
        if (s.dimensiones.get("FREQUENCY") or "A") != "A":
            continue
        if not es_de(s, serie_externa):
            continue
        nivel, ubicacion = ("pais", codigo)
        if codigo in traduccion:
            nivel, ubicacion = ("mundo", traduccion[codigo])
        puntos: list[ImfDato] = []
        for periodo, valor in s.observaciones:
            if not _ANYO.match(periodo):
                continue
            anyo = int(periodo)
            puntos.append(ImfDato(anyo=anyo, periodo_codigo="A", periodo=str(anyo),
                                  valor=valor, tipo_dato="", fecha=None))
        puntos.sort(key=lambda d: d.anyo)
        out.append(
            ImfSerie(
                cod=f"{serie_externa}.{ubicacion}",
                nombre=f"{nombre} ({ubicacion})" if nombre else f"{serie_externa}.{ubicacion}",
                unidad=unidad,
                nivel=nivel,
                codigo_ine=ubicacion,
                metadata={},
                datos=puntos,
            )
        )
    return out
