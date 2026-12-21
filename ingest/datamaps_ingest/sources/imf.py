"""Fuente FMI — World Economic Outlook vía IMF DataMapper API (sin clave).

Endpoint: https://www.imf.org/external/datamapper/api/v1/{INDICADOR}[/{ISO3,ISO3,…}]

Datos abiertos: **no** requiere API key ni proxy/scraping. El FMI devuelve 403 al
User-Agent por defecto de algunas librerías, pero un UA identificable (el de
`net.PoliteSession`) basta para obtener 200 — no hace falta IP residencial ni un
servicio tipo Decodo. La estrategia anti-bloqueo es la misma que con el INE:
`PoliteSession` (rate-limit + backoff) y una sola petición por indicador (que trae
todos los países de golpe), en lugar de una llamada por país.

Cada (indicador, país) es una serie de valores **anuales** 1980→proyección a 5 años.
El parser produce `ImfSerie`/`ImfDato` con los MISMOS nombres de campo que
`ine.IneSerie`/`ine.IneDato`, de modo que el pipeline `indicadores` los publica sin
cambios (duck typing en `_upsert_serie`/`_upsert_observaciones`).

Forma de la respuesta JSON:
    {"values": {"NGDPD": {"ESP": {"1980": 231.048, "2024": 1731.5, "2025": null}, …}},
     "api": {"version": "1"}}
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from ..pipeline import CatalogEntry, Huella, SinSoporte, forma_json, hash_huella

BASE_URL = "https://www.imf.org/external/datamapper/api/v1"


@dataclass(frozen=True)
class ImfDato:
    anyo: int
    periodo_codigo: str        # 'A' (anual) — homogéneo con el proveedor
    periodo: str               # etiqueta canónica: str(anyo)
    valor: float | None        # None = dato no disponible para ese año
    tipo_dato: str             # '' (el WEO/DataMapper no distingue definitivo/provisional)
    fecha: date | None         # None: dato anual sin fecha de referencia exacta


@dataclass
class ImfSerie:
    cod: str                     # serie_externa única en el proveedor: '{CODE}.{ISO3}'
    nombre: str
    unidad: str
    nivel: str                   # 'pais'
    codigo_ine: str | None       # ISO 3166-1 alpha-3 (join a world.country.iso_a3)
    metadata: dict[str, str]  # metadata (variante) de la serie — vacío para el FMI
    datos: list[ImfDato] = field(default_factory=list)


@dataclass(frozen=True)
class ImfIndicador:
    """Una entrada del catálogo de indicadores del DataMapper (`/indicators`)."""

    codigo: str          # código del proveedor: NGDPD, LP, PPPGDP…
    label: str
    description: str
    unidad_fuente: str   # `unit` tal cual lo da el FMI (viene inconsistente)
    dataset: str         # WEO, AFRREO, CF, CL, SPRLU… — 13 datasets distintos
    fuente_label: str    # `source`, p.ej. 'World Economic Outlook (April 2026)'
    last_modified: str


def indicators_url() -> str:
    """URL del catálogo de indicadores disponibles (no requiere clave)."""
    return f"{BASE_URL}/indicators"


def fetch_indicators(session: PoliteSession) -> tuple[str, PoliteResponse, dict]:
    """Descarga el catálogo completo de indicadores. Devuelve (url, resp, json)."""
    url = indicators_url()
    resp = session.get(url)
    payload = json.loads(resp.content.decode("utf-8"))
    if not isinstance(payload, dict) or "indicators" not in payload:
        raise RuntimeError(f"FMI /indicators: respuesta inesperada {str(payload)[:200]!r}")
    return url, resp, payload


def parse_indicators(payload: dict) -> list[ImfIndicador]:
    """Convierte `payload['indicators']` en entradas de catálogo normalizadas.

    Sanea la suciedad conocida de la fuente: etiquetas con espacios y saltos de
    línea sobrantes (p.ej. NGDPDPC) y campos ausentes o nulos (hay entradas sin
    `unit`). NO decide nada sobre la taxonomía: eso es la etapa de mapeo (S4).
    """
    entradas = payload.get("indicators") or {}
    out: list[ImfIndicador] = []
    for codigo, meta in entradas.items():
        codigo = (codigo or "").strip()
        if not codigo or not isinstance(meta, dict):
            continue
        out.append(
            ImfIndicador(
                codigo=codigo,
                label=(meta.get("label") or "").strip(),
                description=" ".join((meta.get("description") or "").split()),
                unidad_fuente=(meta.get("unit") or "").strip(),
                dataset=(meta.get("dataset") or "").strip(),
                fuente_label=(meta.get("source") or "").strip(),
                last_modified=(meta.get("last-modified") or "").strip(),
            )
        )
    out.sort(key=lambda i: (i.dataset, i.codigo))
    return out


def indicator_url(code: str, *, iso3s: list[str] | None = None) -> str:
    """URL DataMapper de un indicador. Sin países = todos; con lista = filtrado."""
    url = f"{BASE_URL}/{code}"
    if iso3s:
        url += "/" + ",".join(iso3s)
    return url


def fetch_indicator(
    session: PoliteSession,
    code: str,
    *,
    iso3s: list[str] | None = None,
) -> tuple[str, PoliteResponse, dict]:
    """Descarga (educadamente) un indicador del WEO. Devuelve (url, resp, json)."""
    url = indicator_url(code, iso3s=iso3s)
    resp = session.get(url)
    payload = json.loads(resp.content.decode("utf-8"))
    if not isinstance(payload, dict) or "values" not in payload:
        raise RuntimeError(f"FMI {code}: respuesta inesperada {str(payload)[:200]!r}")
    return url, resp, payload


def parse_values(
    payload: dict,
    code: str,
    *,
    nombre: str = "",
    unidad: str = "",
) -> list[ImfSerie]:
    """Convierte `payload['values'][code]` en una `ImfSerie` por entidad (país o grupo).

    NO filtra agregados (World, Euro area…): eso lo hace el pipeline contra
    world.country. Toma solo el indicador pedido (`code`), ignorando claves hermanas
    espurias que la API a veces incluye bajo `values` (p.ej. la clave vacía '').
    """
    por_entidad = (payload.get("values") or {}).get(code) or {}
    series: list[ImfSerie] = []
    for entidad, serie_anual in por_entidad.items():
        iso3 = (entidad or "").strip().upper()
        if not iso3 or not isinstance(serie_anual, dict):
            continue
        datos: list[ImfDato] = []
        for anyo_str, valor in serie_anual.items():
            try:
                anyo = int(anyo_str)
            except (TypeError, ValueError):
                continue
            datos.append(
                ImfDato(
                    anyo=anyo,
                    periodo_codigo="A",
                    periodo=str(anyo),
                    valor=float(valor) if valor is not None else None,
                    tipo_dato="",
                    fecha=None,
                )
            )
        datos.sort(key=lambda d: d.anyo)
        series.append(
            ImfSerie(
                cod=f"{code}.{iso3}",
                nombre=f"{nombre} ({iso3})" if nombre else f"{code}.{iso3}",
                unidad=unidad,
                nivel="pais",
                codigo_ine=iso3,
                # Sin variables no territoriales: el territorio (país) es codigo_ine y
                # el indicador identifica la serie. Metadata vacío = una única "variante"
                # ("Total") por indicador, compartida por todos los países — así el
                # catálogo/variante de la capa web devuelve todos los países de golpe.
                metadata={},
                datos=datos,
            )
        )
    return series


# ── Vigilancia (S1): ¿ha tocado el FMI sus indicadores? ───────────────────────


def huella_indicadores(
    session: PoliteSession, entradas: Sequence[CatalogEntry], *, dataset: str
) -> Huella:
    """Una sola petición (`/indicators`) y, por indicador del catálogo, su `last-modified`.

    Límite conocido: el DataMapper sirve SIEMPRE el vintage vigente. Cuando sale un WEO
    nuevo, el `source` de cada indicador pasa a decir el informe nuevo; ese texto va en la
    forma, así que el watcher lo ve como cambio ESTRUCTURAL (revisión), no como datos
    nuevos de esta fuente: reingerirla traería los datos del vintage nuevo bajo el
    `source_id` del viejo. La respuesta correcta es dar de alta la fuente del vintage nuevo.
    """
    codigos = sorted({e.serie_externa for e in entradas})
    if not codigos:
        raise SinSoporte("el FMI no tiene entradas en series_catalog.csv para esta fuente")
    _, resp, payload = fetch_indicators(session)
    publicados = {i.codigo: i for i in parse_indicators(payload) if i.dataset == dataset}

    por_serie: dict[str, str] = {}
    formas: dict[str, str] = {}
    for codigo in codigos:
        ind = publicados.get(codigo)
        por_serie[codigo] = (
            hash_huella(ind.last_modified, ind.fuente_label) if ind else hash_huella("ausente")
        )
        formas[codigo] = ind.fuente_label if ind else "AUSENTE"
    valor = hash_huella(*(f"{k}={v}" for k, v in sorted(por_serie.items())))
    return Huella(
        metodo="api_fecha", valor=valor, por_serie=por_serie, forma=forma_json(formas),
        http_status=resp.status,
        detalle={"indicadores": len(codigos),
                 "ausentes": [c for c in codigos if c not in publicados]},
    )
