"""Fuente Banco Mundial — World Development Indicators vía la API v2 (sin clave).

Endpoint de datos: ``https://api.worldbank.org/v2/country/all/indicator/{CODE}``
Endpoint de catálogo: ``https://api.worldbank.org/v2/source/2/indicator`` (2 = WDI)

Datos abiertos: **no** requiere API key ni proxy/scraping (HTTP 200 con el UA
identificable de `net.PoliteSession`). Licencia CC-BY 4.0 con atribución al World
Bank.

Cada (indicador, país) es una serie de valores **anuales**. El parser produce
`WorldBankSerie`/`WorldBankDato` con los MISMOS nombres de campo que
`ine.IneSerie`/`ine.IneDato` e `imf.ImfSerie`/`imf.ImfDato`, de modo que el
pipeline `indicadores` los publica sin cambios (protocolo `pipeline.Serie`).

── La diferencia real con el FMI: ESTA API PAGINA ────────────────────────────
El DataMapper del FMI devuelve un indicador entero en una sola petición. El Banco
Mundial devuelve **50 filas por página** por defecto (350 páginas para un
indicador con todos los países y todos los años), con `page`/`pages`/`per_page`/
`total` en el PRIMER elemento de la respuesta:

    [ {"page":1,"pages":350,"per_page":50,"total":17490,"lastupdated":"2026-07-13"},
      [ {"indicator":{"id":"SP.POP.TOTL",…}, "country":{…},
         "countryiso3code":"ESP", "date":"2023", "value":48352528,
         "unit":"", "obs_status":"", "decimal":0}, … ] ]

`fetch_indicator` recorre las páginas con `PoliteSession` (rate-limit + backoff) y
`per_page` alto — con `PER_PAGE_DEFAULT` son ~4 peticiones en vez de 350 — y
devuelve **un solo blob por indicador**, no una petición por país. Es lo que exige
el raw lake: un `raw_snapshots` = una captura completa y verificable del recurso,
no 200 fragmentos que haya que recomponer para saber qué se descargó.

El blob (`merge_paginas`) es un documento propio, no la respuesta cruda de una
página: lleva el indicador, los contadores declarados por la API y TODAS las filas
concatenadas. Se serializa con `sort_keys` para que sea **estable byte a byte**, de
modo que el hash del snapshot solo cambie si cambian los datos (idempotencia).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import requests

from ..net import PoliteResponse, PoliteSession

BASE_URL = "https://api.worldbank.org/v2"

# Id de la base World Development Indicators dentro de la API (hay 71 bases).
WDI_SOURCE = "2"

# Filas por página. La API sirve 50 por defecto; con este valor un indicador
# completo (≈17.500 filas) baja de 350 peticiones a ~4. No se pide "todo en una"
# a propósito: el tope de la API no está documentado y el bucle de paginación es
# el camino soportado.
PER_PAGE_DEFAULT = 5000

# Tope de seguridad del bucle de paginación. No es una expectativa (con
# `PER_PAGE_DEFAULT` sobran 10): es el freno ante una API que devolviera `pages`
# incoherente, para no quedarse descargando indefinidamente.
MAX_PAGINAS = 500

# Reintentos del 400 esporádico de esta API (ver `_get_pagina`).
REINTENTOS_400 = 3
ESPERA_400_SEGUNDOS = 2.0


@dataclass(frozen=True)
class WorldBankDato:
    anyo: int
    periodo_codigo: str        # 'A' (anual): el WDI solo publica series anuales
    periodo: str               # etiqueta canónica: str(anyo)
    valor: float | None        # None = dato no disponible para ese año
    tipo_dato: str             # `obs_status` de la fuente (casi siempre vacío)
    fecha: date | None         # None: dato anual sin fecha de referencia exacta


@dataclass
class WorldBankSerie:
    cod: str                     # serie_externa única en el proveedor: '{CODE}.{ISO3}'
    nombre: str
    unidad: str
    nivel: str                   # 'pais'
    codigo_ine: str | None       # ISO 3166-1 alpha-3 (join a world.country.iso_a3)
    metadata: dict[str, str]  # metadata (variante) — VACÍO, como en el FMI
    datos: list[WorldBankDato] = field(default_factory=list)


@dataclass(frozen=True)
class WorldBankIndicador:
    """Una entrada del catálogo de indicadores del WDI (`/source/2/indicator`)."""

    codigo: str          # código del proveedor: SP.POP.TOTL, SI.POV.GINI…
    label: str
    description: str
    unidad_fuente: str   # `unit`; el WDI lo deja vacío casi siempre (va en el nombre)
    fuente_label: str    # `source.value`, p.ej. 'World Development Indicators'


# ── Paginación (lo que de verdad distingue a esta fuente) ─────────────────────


def _leer_pagina(resp: PoliteResponse, etiqueta: str) -> tuple[dict, list]:
    """Valida la forma `[metadatos, filas]` y la parte en sus dos mitades.

    La API responde 200 incluso cuando el código no existe: en ese caso el primer
    elemento trae un `message` de error en vez de `page`/`pages`. Distinguirlo
    aquí evita tomar por vacío un indicador que en realidad está mal escrito.
    """
    try:
        payload = json.loads(resp.content.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Banco Mundial {etiqueta}: respuesta no es JSON ({exc})") from exc
    if not isinstance(payload, list) or len(payload) < 2:
        raise RuntimeError(
            f"Banco Mundial {etiqueta}: se esperaba [metadatos, filas], "
            f"llegó {str(payload)[:200]!r}"
        )
    meta, filas = payload[0], payload[1]
    if not isinstance(meta, dict) or "pages" not in meta:
        raise RuntimeError(
            f"Banco Mundial {etiqueta}: metadatos sin paginación (¿código inexistente?): "
            f"{str(meta)[:200]!r}"
        )
    return meta, list(filas or [])


def _get_pagina(session: PoliteSession, url: str, etiqueta: str) -> PoliteResponse:
    """`session.get` con reintento del **400 esporádico** de esta API.

    `PoliteSession` reintenta 429 y 5xx, que es lo correcto en general: un 400
    significa "tu petición está mal" y reintentarlo solo gasta cuota. Pero esta
    API concreta devuelve 400 de vez en cuando a peticiones perfectamente válidas
    — medido el 2026-08-12: **una** de ~160 peticiones idénticas falló así, y las
    104 siguientes (a 0 s y a 1 s de intervalo) fueron todas 200, con lo que no es
    ni el `per_page` ni el ritmo. Es un fallo del proveedor.

    Sin este reintento, ese 400 aislado aborta la captura del indicador entero. Y
    como el fallo ocurre en la CAPTURA, no queda ni `normalization_run` al que
    colgarlo (límite conocido de `pipeline.run_ingest`): solo el traceback del
    job. Se acota a esta fuente en vez de tocar `net.RETRY_STATUS`, que es
    compartida con el INE y el FMI, donde un 400 sí es un error real.
    """
    for intento in range(REINTENTOS_400 + 1):
        try:
            return session.get(url)
        except requests.HTTPError as exc:
            respuesta = getattr(exc, "response", None)
            codigo = getattr(respuesta, "status_code", None)
            if codigo != 400 or intento >= REINTENTOS_400:
                raise
            time.sleep(ESPERA_400_SEGUNDOS * (intento + 1))
    raise RuntimeError(f"Banco Mundial {etiqueta}: reintentos de 400 agotados")  # pragma: no cover


def merge_paginas(clave: str, meta: dict, filas: list, **extra: object) -> bytes:
    """Serializa el blob de un recurso paginado, de forma ESTABLE byte a byte.

    `sort_keys` + separadores sin espacios hacen que dos capturas de los mismos
    datos produzcan el mismo `snapshot_hash`, que es de lo que depende la
    idempotencia del raw lake. Los contadores que declara la API (`total`,
    `lastupdated`) viajan en el blob: son parte de la evidencia de la captura.
    """
    doc = {
        clave: filas,
        "paginas": meta.get("pages"),
        "total": meta.get("total"),
        "per_page": meta.get("per_page"),
        "lastupdated": meta.get("lastupdated", ""),
        **extra,
    }
    return json.dumps(
        doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _fetch_paginado(
    session: PoliteSession,
    url_de_pagina: Callable[[int], str],
    *,
    clave: str,
    etiqueta: str,
    **extra: object,
) -> tuple[str, PoliteResponse, dict]:
    """Recorre todas las páginas y devuelve (url de la 1ª, respuesta sintética, blob).

    La `PoliteResponse` devuelta NO es la de ninguna página concreta: su `content`
    es el blob combinado, que es justo lo que el pipeline guarda como snapshot.
    Conserva el `status` y las cabeceras de la primera página como contexto de
    captura.

    **Una captura incompleta no se publica.** Si el número de filas recibidas no
    coincide con el `total` que declara la API, se lanza: publicar la mitad de un
    indicador sin decirlo dejaría huecos indistinguibles de "este país no tiene
    dato", que es exactamente el error que la coropleta no sabe mostrar.
    """
    url = url_de_pagina(1)
    primera = _get_pagina(session, url, etiqueta)
    meta, filas = _leer_pagina(primera, etiqueta)

    total_paginas = int(meta.get("pages") or 1)
    if total_paginas > MAX_PAGINAS:
        raise RuntimeError(
            f"Banco Mundial {etiqueta}: {total_paginas} páginas supera el tope "
            f"MAX_PAGINAS={MAX_PAGINAS}. Sube `per_page` en vez de bajar el tope."
        )
    for page in range(2, total_paginas + 1):
        resp = _get_pagina(session, url_de_pagina(page), f"{etiqueta} p.{page}")
        _meta_pagina, filas_pagina = _leer_pagina(resp, f"{etiqueta} p.{page}")
        filas.extend(filas_pagina)

    declarado = int(meta.get("total") or 0)
    if declarado and len(filas) != declarado:
        raise RuntimeError(
            f"Banco Mundial {etiqueta}: la API declara {declarado} filas y se "
            f"recibieron {len(filas)}. Captura incompleta: no se publica."
        )

    content = merge_paginas(clave, meta, filas, **extra)
    combinada = PoliteResponse(
        url=url, status=primera.status, content=content, headers=primera.headers
    )
    return url, combinada, json.loads(content.decode("utf-8"))


# ── Catálogo (S0 · descubrimiento) ────────────────────────────────────────────


def indicators_url(*, page: int = 1, per_page: int = 2000) -> str:
    """URL del catálogo de indicadores del WDI (no requiere clave)."""
    return (
        f"{BASE_URL}/source/{WDI_SOURCE}/indicator"
        f"?format=json&per_page={per_page}&page={page}"
    )


def fetch_indicators(session: PoliteSession) -> tuple[str, PoliteResponse, dict]:
    """Descarga el catálogo de indicadores del WDI. Devuelve (url, resp, blob).

    Son ~1.500 entradas del WDI, no las ~29.500 de la API entera: se pide por
    base (`/source/2/indicator`) para no proponer series de otra base, que
    tendría otra licencia y otra atribución. Cabe en una página con `per_page`
    alto, pero pasa por el mismo bucle por si la base crece.
    """
    return _fetch_paginado(
        session,
        lambda page: indicators_url(page=page),
        clave="indicadores",
        etiqueta=f"catalogo WDI (source {WDI_SOURCE})",
    )


def parse_indicators(payload: dict) -> list[WorldBankIndicador]:
    """Convierte el blob del catálogo en entradas normalizadas.

    NO decide nada sobre la taxonomía: eso es la etapa de mapeo (S4).
    """
    out: list[WorldBankIndicador] = []
    for fila in payload.get("indicadores") or []:
        if not isinstance(fila, dict):
            continue
        codigo = (fila.get("id") or "").strip()
        if not codigo:
            continue
        fuente = fila.get("source") if isinstance(fila.get("source"), dict) else {}
        out.append(
            WorldBankIndicador(
                codigo=codigo,
                label=" ".join((fila.get("name") or "").split()),
                description=" ".join((fila.get("sourceNote") or "").split()),
                unidad_fuente=(fila.get("unit") or "").strip(),
                fuente_label=(fuente.get("value") or "").strip(),
            )
        )
    out.sort(key=lambda i: i.codigo)
    return out


# ── Datos ─────────────────────────────────────────────────────────────────────


def indicator_url(
    code: str,
    *,
    iso3s: list[str] | None = None,
    page: int = 1,
    per_page: int = PER_PAGE_DEFAULT,
) -> str:
    """URL de un indicador. Sin países = todos; con lista = filtrado (para pruebas)."""
    paises = ";".join(iso3s) if iso3s else "all"
    return (
        f"{BASE_URL}/country/{paises}/indicator/{code}"
        f"?format=json&per_page={per_page}&page={page}"
    )


def fetch_indicator(
    session: PoliteSession,
    code: str,
    *,
    iso3s: list[str] | None = None,
    per_page: int = PER_PAGE_DEFAULT,
) -> tuple[str, PoliteResponse, dict]:
    """Descarga (educadamente) un indicador COMPLETO, recorriendo sus páginas."""
    return _fetch_paginado(
        session,
        lambda page: indicator_url(code, iso3s=iso3s, page=page, per_page=per_page),
        clave="filas",
        etiqueta=code,
        indicador=code,
    )


def parse_rows(
    payload: dict,
    code: str,
    *,
    nombre: str = "",
    unidad: str = "",
) -> list[WorldBankSerie]:
    """Convierte el blob de un indicador en una `WorldBankSerie` por entidad.

    NO filtra agregados (World, Euro area, grupos de renta…): eso lo hace la
    política de admisión contra `world.country`, igual que con el FMI.

    Dos saneados propios de esta fuente:

      · Solo se toman las filas del indicador pedido (`indicator.id == code`).
        Es defensivo, como en el FMI: el blob es nuestro y ya viene por indicador.
      · Las filas **sin `countryiso3code`** se descartan. No son países: son los
        cinco agregados por nivel de renta (High income, Low income, Lower/Upper
        middle income, Not classified), que la API sirve con código de 2 letras y
        el ISO-3 vacío. Sin clave territorial no hay serie que publicar ni nada
        que investigar.
      · Los valores **nulos** no se emiten. La API devuelve el rectángulo país ×
        año completo desde 1960, y guardarlo entero eran 159.583 filas NULL (29 %
        del WDI; 92 % en alfabetización). La serie del país SÍ se emite aunque se
        quede sin datos: así la poda de la fuente (`poda_periodos`) puede borrar
        lo que el Banco haya retirado.
    """
    por_pais: dict[str, list[WorldBankDato]] = {}
    for fila in payload.get("filas") or []:
        if not isinstance(fila, dict):
            continue
        indicador = fila.get("indicator") if isinstance(fila.get("indicator"), dict) else {}
        if (indicador.get("id") or "").strip() != code:
            continue
        iso3 = (fila.get("countryiso3code") or "").strip().upper()
        if not iso3:
            continue
        try:
            anyo = int(str(fila.get("date") or "").strip())
        except ValueError:
            # El WDI es anual; una etiqueta no numérica (trimestre, rango) no
            # encaja en el periodo canónico y se descarta antes de inventarlo.
            continue
        valor = fila.get("value")
        datos = por_pais.setdefault(iso3, [])
        if valor is None:
            continue
        datos.append(
            WorldBankDato(
                anyo=anyo,
                periodo_codigo="A",
                periodo=str(anyo),
                valor=float(valor),
                tipo_dato=(fila.get("obs_status") or "").strip(),
                fecha=None,
            )
        )

    series: list[WorldBankSerie] = []
    for iso3, datos in por_pais.items():
        datos.sort(key=lambda d: d.anyo)
        series.append(
            WorldBankSerie(
                cod=f"{code}.{iso3}",
                nombre=f"{nombre} ({iso3})" if nombre else f"{code}.{iso3}",
                unidad=unidad,
                nivel="pais",
                codigo_ine=iso3,
                # Metadata VACÍO a propósito, igual que en el FMI: una única
                # "variante" (Total) por indicador, compartida por todos los
                # países. Un metadata no vacío rompe el modelo de variante de la
                # capa web (ya pasó con el WEO y obligó a reingerir).
                metadata={},
                datos=datos,
            )
        )
    series.sort(key=lambda s: s.cod)
    return series
