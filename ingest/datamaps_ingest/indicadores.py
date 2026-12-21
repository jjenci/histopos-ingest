"""Registro de fuentes de series para el esquema canónico `indicadores`.

Cada fuente implementa el protocolo `pipeline.SeriesSource` aportando SOLO lo
que de verdad cambia entre proveedores:

  · `fetch`       — cómo se descarga el recurso
  · `parse`       — cómo se lee el payload
  · `admitir`     — qué series se publican, cuáles quedan fuera de alcance y
                    cuáles son no-mapeables (rastro en staging.unmapped_raw_records)
  · `preparar_ctx`— datos de BD que la política de admisión necesita (una vez por run)

El resto de la tubería (gate de licencia, blob inmutable, raw_documents,
raw_snapshots, normalization_runs, upserts idempotentes y cierre del run) vive
una sola vez en `pipeline.run_ingest`.

Añadir una fuente nueva = una clase aquí + filas en `catalogs/series_catalog.csv`
y en `catalogs/phase1_spain_sources.csv` (con su licencia). Cero cambios en el
pipeline y cero en el CLI.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

import psycopg

from . import asentamientos_publicar
from .net import PoliteResponse, PoliteSession
from .pipeline import (
    PUBLICAR,
    Admision,
    CatalogEntry,
    DiscoveredSeries,
    Huella,
    Serie,
    SeriesSource,
    SinSoporte,
)
from .sources import (
    bde,
    bea,
    bis,
    bls,
    cdc_nchs,
    census_pobreza,
    ecb,
    edgar,
    eia,
    ember,
    estados_eeuu,
    eurostat,
    hacienda,
    hacienda_deuda,
    ilo,
    imf,
    imf_sdmx,
    ine,
    maddison,
    oilbulletin,
    sepe,
    ti,
    undesa,
    undp,
    wipo,
    worldbank,
)

# ── INE — datos.ine.es (tablas y series) ──────────────────────────────────────


class IneSource:
    """Fuente INE: tablas (`DATOS_TABLA`) y series sueltas (`DATOS_SERIE`).

    El nivel territorial se deduce de los metadatos de cada serie; las que no se
    pueden resolver son NO-MAPEABLES (queremos investigarlas), mientras que las
    de un nivel que no nos interesa (`nivel_filtro`) solo se filtran.
    """

    source_id = "ine_datos_abiertos"
    parser_version = "ine-tabla-1"
    mapping_version = "ine-indicadores-1"
    agent_name = "capturer/ine"
    blob_subdir = "ine"
    content_type = "application/json"

    def preparar_ctx(self, conn: psycopg.Connection) -> None:
        return None

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        nult = opciones.get("nult")
        recurso, _ = ine.parse_serie_externa(entry.serie_externa)
        if entry.tipo == "serie":
            return ine.fetch_serie(session, recurso, nult=nult)
        return ine.fetch_tabla(session, recurso, nult=nult)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return ine.parse_tabla(payload)

    # S1 · vigilancia: el último dato de cada tabla o serie del catálogo.
    def huella(self, session: Any, entradas: Sequence[CatalogEntry]) -> Huella:
        return ine.huella_recursos(session, entradas)

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: None) -> Admision:
        # Nivel fuera de alcance (p.ej. secciones censales del ADRH cuando solo
        # queremos municipios): bien clasificada, simplemente no la queremos.
        if entry.nivel_filtro and serie.nivel != entry.nivel_filtro:
            return Admision("filtrar", f"nivel {serie.nivel!r} ≠ {entry.nivel_filtro!r}")
        # Filtro por metadato (`70177|Índices y Tasas=Índice`): una tabla del INE
        # mezcla conceptos que no son variantes del mismo dato (el índice y sus
        # tasas de variación; los divorcios y las separaciones), y la variante
        # por defecto de la app podría acabar siendo el que no es.
        _, filtros = ine.parse_serie_externa(entry.serie_externa)
        for clave, valor in filtros.items():
            if (serie.metadata or {}).get(clave) != valor:
                return Admision("filtrar", f"{clave} ≠ {valor!r}")
        if serie.nivel == "desconocido":
            return Admision("no_mapeable", "territorio no resoluble desde MetaData")
        return PUBLICAR


# ── FMI — World Economic Outlook (por país, vía IMF DataMapper API) ───────────
# El source_id lleva el vintage: cada informe del WEO es una fuente distinta
# (id + fecha + licencia propios).


class ImfSource:
    """Fuente FMI vía IMF DataMapper: un indicador trae todos los países de una vez.

    Sirve para CUALQUIER dataset del DataMapper (WEO, AFRREO, Fiscal Monitor,
    ARA, GDD, FPP…): el endpoint de datos es el mismo (`/api/v1/{INDICADOR}`) y
    qué indicador pertenece a qué dataset lo dice el catálogo de series. Por eso
    el dataset se parametriza en vez de duplicar la clase.

    Cada dataset es una **fuente distinta** (`source_id` con vintage) porque
    tiene su propia fecha, su propia licencia y su propia atribución.

    Solo se publican países soberanos con frontera en `world.country`; los
    agregados (World, Euro area, Advanced economies…) se filtran — son entidades
    válidas del proveedor, pero no son ubicaciones de nuestro modelo.
    """

    parser_version = "imf-datamapper-1"
    mapping_version = "imf-indicadores-1"
    agent_name = "capturer/imf"
    blob_subdir = "imf"
    content_type = "application/json"

    def __init__(self, source_id: str, *, dataset: str) -> None:
        self.source_id = source_id
        self.dataset = dataset  # código del dataset en el DataMapper (WEO, GDD…)

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"ImfSource({self.source_id!r}, dataset={self.dataset!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        """Códigos ISO alpha-3 de países soberanos con frontera, cargados una vez."""
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country")
            return {(row[0] or "").strip().upper() for row in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return imf.fetch_indicator(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return imf.parse_values(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if not serie.codigo_ine or serie.codigo_ine not in ctx:
            return Admision("filtrar", "no es país soberano con frontera en world.country")
        return PUBLICAR

    # S1 · vigilancia: `last-modified` de cada indicador, en una sola petición.
    def huella(self, session: Any, entradas: Sequence[CatalogEntry]) -> Huella:
        return imf.huella_indicadores(session, entradas, dataset=self.dataset)

    # S0 · descubrimiento: el DataMapper publica su catálogo completo sin clave.
    def descubrir(self, session: PoliteSession) -> tuple[str, list[DiscoveredSeries]]:
        """Enumera los indicadores del DataMapper que pertenecen a ESTE dataset.

        El endpoint devuelve los 132 de golpe; cada fuente se queda con los suyos
        para que `series-discover --source <id>` no proponga series de otro
        dataset (que tendría otra licencia y otra atribución).
        """
        url, _resp, payload = imf.fetch_indicators(session)
        series = [
            DiscoveredSeries(
                serie_externa=i.codigo,
                label=i.label,
                description=i.description,
                unidad_fuente=i.unidad_fuente,
                grupo=i.dataset,
                fuente_label=i.fuente_label,
                last_modified=i.last_modified,
            )
            for i in imf.parse_indicators(payload)
            if i.dataset == self.dataset
        ]
        return url, series


# ── FMI — portal SDMX (api.imf.org): WEO completo, IPC, cambio, GFS, FAS… ─────

_VINTAGE = re.compile(r"_(\d{4})_(\d{2})$")
_ESCALA = re.compile(r"(?:^|[;\s])escala=(-?\d+)")


class ImfSdmxSource:
    """Fuente FMI vía la API SDMX: una petición = un indicador para todos los países.

    `serie_externa` del catálogo son las dimensiones intermedias de la clave
    (`LUR`, `XDC_USD.PA_RT`…; ver `sources/imf_sdmx.py`), y la serie de cada país
    es `{serie_externa}.{ISO3}`: el mismo `cod` que daba `ImfSource`, así que el
    WEO cambia de adaptador sin duplicar `fuente_serie`.

    Dos guardias que el DataMapper no necesitaba:

      · **Vintage.** El flow `WEO` (o `CPI`…) es siempre «el último»: cuando salga
        el WEO de octubre, la misma URL dará otro informe. El `source_id` lleva el
        mes (`imf_weo_2026_04`) y `PUBLICATION_DATE` del dataset tiene que caer en
        ese mes; si no, se aborta en vez de mezclar dos informes bajo una fuente.
      · **Escala.** SDMX da los valores en unidades y `SCALE` es solo cómo los
        muestra el FMI (ver `sources/imf_sdmx.py`). Si la fila del catálogo
        declara `escala=N` en `notes`, toda serie debe traer `SCALE=N`: es la
        prueba de que el `factor_canonico` se calculó para esa serie y no se
        copió de la fila del DataMapper (que viene ya escalada).

    `nivel_filtro=mundo` en la fila convierte el agregado «World» (`G001`) en la
    ubicación `WLD` de nivel `mundo` y descarta todo lo demás: es como entran los
    precios de materias primas, que no tienen país.
    """

    parser_version = "imf-sdmx-1"
    mapping_version = "imf-indicadores-1"
    agent_name = "capturer/imf-sdmx"
    blob_subdir = "imf_sdmx"
    content_type = "application/xml"

    MUNDO = {"G001": "WLD"}

    def __init__(self, source_id: str, *, agency: str, flow: str) -> None:
        self.source_id = source_id
        self.agency = agency
        self.flow = flow
        self.dataset = flow  # mismo atributo que `ImfSource`: código del dataset en el FMI
        m = _VINTAGE.search(source_id)
        self.vintage = (int(m.group(1)), int(m.group(2))) if m else None

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"ImfSdmxSource({self.source_id!r}, {self.agency},{self.flow})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country")
            return {(row[0] or "").strip().upper() for row in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        key = imf_sdmx.clave(entry.serie_externa)
        return imf_sdmx.fetch_datos(session, self.agency, self.flow, key)

    def comprobar_vintage(self, datos: imf_sdmx.DatosSdmx) -> None:
        if self.vintage is None:
            return
        pub = datos.publicacion
        if pub is None:
            raise RuntimeError(f"{self.source_id}: el dataset no declara PUBLICATION_DATE")
        if (pub.year, pub.month) != self.vintage:
            raise RuntimeError(
                f"{self.source_id}: el FMI sirve ahora la edición publicada el {pub} — "
                f"no es el vintage {self.vintage[0]}-{self.vintage[1]:02d}. Da de alta "
                f"una fuente nueva para ese vintage en vez de reingerir esta."
            )

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        datos = imf_sdmx.parse_datos(payload)
        self.comprobar_vintage(datos)
        mundo = self.MUNDO if entry.nivel_filtro == "mundo" else None
        # La escala de cada serie se guarda para `admitir`, que es quien sabe qué se
        # publica: los agregados (`G110`, `GX123`…) pueden venir en otra escala (el
        # empleo de un grupo es un índice, no personas) y no deben tumbar la ingesta.
        self._escalas = {
            f"{entry.serie_externa}.{(mundo or {}).get(cod, cod)}": imf_sdmx.escala_de(s)
            for s in datos.series
            if imf_sdmx.es_de(s, entry.serie_externa)
            for cod in [(s.dimensiones.get("COUNTRY") or "").strip().upper()]
        }
        return imf_sdmx.a_series(
            datos, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad,
            pais_mundo=mundo,
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if entry.nivel_filtro == "mundo":
            if serie.nivel != "mundo":
                return Admision("filtrar", "fila de nivel mundo: solo el agregado World")
        elif not serie.codigo_ine or serie.codigo_ine not in ctx:
            return Admision("filtrar", "no es país soberano con frontera en world.country")
        self._comprobar_escala(serie, entry)
        return PUBLICAR

    def _comprobar_escala(self, serie: Serie, entry: CatalogEntry) -> None:
        m = _ESCALA.search(entry.notes or "")
        escala = getattr(self, "_escalas", {}).get(serie.cod)
        if m and escala is not None and escala != int(m.group(1)):
            raise RuntimeError(
                f"{self.source_id} {entry.serie_externa}: SCALE={escala} en {serie.codigo_ine} "
                f"y el catálogo declara escala={m.group(1)}: revisa el factor_canonico"
            )

    # S1 · vigilancia. El WEO se vigila con el catálogo del DataMapper (`/indicators`, una
    # petición, con `last-modified` por indicador): la API SDMX no publica una fecha
    # barata de consultar y su dato tarda en bajar. Los demás flows (IPC, tipos de
    # cambio, GFS…) no tienen equivalente: sin soporte, que se vigilen por `reingesta`.
    def huella(self, session: Any, entradas: Sequence[CatalogEntry]) -> Huella:
        if self.flow != "WEO":
            raise SinSoporte(f"{self.source_id}: solo el flow WEO tiene huella (DataMapper)")
        return imf.huella_indicadores(session, entradas, dataset=self.dataset)

    def descubrir(self, session: PoliteSession) -> tuple[str, list[DiscoveredSeries]]:
        """Indicadores con dato del flow (dimensión `INDICATOR`), con su nombre."""
        url, _r, est = imf_sdmx.fetch_estructura(session, self.agency, self.flow)
        _u, _r2, disp = imf_sdmx.fetch_disponibilidad(session, self.agency, self.flow)
        dim = est.dimension("INDICATOR")
        codigos = disp.valores.get("INDICATOR", []) if dim else []
        series = [
            DiscoveredSeries(
                serie_externa=c, label=dim.codigos.get(c, c), description="",
                unidad_fuente="", grupo=self.flow, fuente_label=est.flow.nombre,
                last_modified="",
            )
            for c in codigos
        ]
        return url, series


# ── Banco Mundial — World Development Indicators (por país, API v2) ───────────
# Misma clave territorial que el FMI (ISO alpha-3 → world.country.iso_a3) y el
# mismo `source_id` con vintage: el WDI declara `lastupdated` por base, así que
# cada actualización de la base es una edición distinta.


class WorldBankSource:
    """Fuente Banco Mundial (WDI): un indicador trae todos los países de una vez.

    Estructuralmente es la hermana de `ImfSource` — mismo nivel (`pais`), misma
    clave (ISO-3), misma política de admisión — con UNA diferencia que sí cambia
    el código: **la API pagina**. `worldbank.fetch_indicator` recorre las páginas
    y devuelve un único blob por indicador, de modo que el pipeline sigue viendo
    una captura = un snapshot, sin enterarse de la paginación.

    Solo se publican países soberanos con frontera en `world.country`; los
    agregados (World, Euro area, grupos de renta, regiones…) se filtran — son
    entidades válidas del proveedor, pero no son ubicaciones de nuestro modelo.
    """

    parser_version = "worldbank-wdi-2"
    mapping_version = "worldbank-indicadores-1"
    agent_name = "capturer/worldbank"
    #: El parser ya no emite los años sin dato, así que una observación guardada
    #: que no venga en la captura es un valor que el Banco RETIRÓ: el pipeline la
    #: borra en vez de dejarla rancia (antes la pisaba con un NULL).
    poda_periodos = True
    blob_subdir = "worldbank"
    content_type = "application/json"

    def __init__(self, source_id: str) -> None:
        self.source_id = source_id

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"WorldBankSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        """Códigos ISO alpha-3 de países soberanos con frontera, cargados una vez."""
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country")
            return {(row[0] or "").strip().upper() for row in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return worldbank.fetch_indicator(
            session,
            entry.serie_externa,
            per_page=int(opciones.get("per_page") or worldbank.PER_PAGE_DEFAULT),
        )

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return worldbank.parse_rows(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if not serie.codigo_ine or serie.codigo_ine not in ctx:
            return Admision("filtrar", "no es país soberano con frontera en world.country")
        return PUBLICAR

    # S0 · descubrimiento: la API publica el catálogo de cada base sin clave.
    def descubrir(self, session: PoliteSession) -> tuple[str, list[DiscoveredSeries]]:
        """Enumera los ~1.500 indicadores de la base WDI.

        Se pide por base (`/source/2/indicator`) en vez del catálogo completo
        (~29.500 entradas de 71 bases): las otras bases tendrían otra licencia y
        otra atribución, así que proponerlas aquí sería proponer publicar algo
        cuyo permiso no se ha comprobado.
        """
        url, _resp, payload = worldbank.fetch_indicators(session)
        series = [
            DiscoveredSeries(
                serie_externa=i.codigo,
                label=i.label,
                description=i.description,
                unidad_fuente=i.unidad_fuente,
                grupo="WDI",
                fuente_label=i.fuente_label,
            )
            for i in worldbank.parse_indicators(payload)
        ]
        return url, series


# ── Eurostat — datos regionales por NUTS (API de diseminación) ────────────────
# Primera fuente cuya clave territorial NO es directamente una de las nuestras: el
# proveedor habla NUTS y el modelo habla códigos INE, así que hay una traducción
# real por medio, cargada de BD como cualquier otra identidad territorial.


class EurostatSource:
    """Fuente Eurostat: un dataset filtrado trae todas las regiones de una vez.

    Es la fuente que llena `ccaa` y `provincia`, los dos niveles que el mapa de
    España tenía con geometría y casi sin datos.

    Dos cosas la separan del FMI y del Banco Mundial:

    · **La clave territorial hay que traducirla.** El FMI y el WDI ya hablan
      ISO-3, que es la clave de `world.country`; Eurostat habla NUTS, que no es
      clave de nada nuestro. El mapa NUTS → (nivel, codigo_ine) vive en la BD
      (`geo.nuts_region`) porque es identidad territorial, no configuración de
      ingesta — igual que `world.country.iso_a3` para las otras dos.

    · **Un dataset sirve DOS niveles a la vez.** `nama_10r_3gdp` y
      `demo_r_pjangrp3` traen NUTS 1, 2 y 3 en la misma respuesta: una captura,
      19 CCAA y 49 provincias. El nivel sale del mapa, no de la URL, así que no
      se pide el mismo dataset dos veces.

    Se publica lo que esté en el mapa y se FILTRA todo lo demás (no `no_mapeable`):
    los ~2.080 códigos de otros países, los NUTS 1, los agregados (`EU27_2020`),
    los `Extra-Regio` (`ESZZ`/`ESZZZ`) y las islas de Baleares y Canarias son
    entidades válidas del proveedor que no son ubicaciones de nuestro modelo —
    exactamente el caso de los agregados del FMI.
    """

    source_id = "eurostat_dissemination"
    parser_version = "eurostat-jsonstat-1"
    mapping_version = "eurostat-nuts-1"
    agent_name = "capturer/eurostat"
    blob_subdir = "eurostat"
    content_type = "application/json"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"EurostatSource({self.source_id!r})"

    # Prefijo de las claves de PAÍS dentro del contexto. Van en el mismo dict que
    # los NUTS pero en otro espacio de nombres: el código de país de Eurostat es
    # también el NUTS 0 ('ES'), y sin prefijo un dataset regional empezaría a
    # publicar a nivel `pais` en cuanto alguien añadiera ese NUTS 0 al mapa.
    PREFIJO_PAIS = "PAIS:"

    # Los dos códigos de país en que Eurostat NO sigue ISO 3166-1 alfa-2.
    GEO_A_ISO2 = {"EL": "GR", "UK": "GB"}

    def preparar_ctx(self, conn: psycopg.Connection) -> dict[str, tuple[str, str]]:
        """Mapa `{clave: (nivel, codigo)}`, cargado una vez por run.

        Dos familias de claves: el código NUTS tal cual → (ccaa|provincia,
        codigo_ine), desde `geo.nuts_region`; y `PAIS:<ISO-2>` → ('pais', ISO-3),
        desde `world.country`, que es la misma clave territorial que usan el FMI
        y el Banco Mundial.
        """
        with conn.cursor() as cur:
            cur.execute("SELECT nuts_code, nivel, codigo_ine FROM geo.nuts_region")
            ctx = {
                (row[0] or "").strip().upper(): ((row[1] or "").strip(), (row[2] or "").strip())
                for row in cur.fetchall()
            }
            cur.execute(
                "SELECT iso_a2, iso_a3 FROM world.country "
                "WHERE iso_a2 IS NOT NULL AND iso_a3 IS NOT NULL"
            )
            for iso2, iso3 in cur.fetchall():
                ctx[f"{self.PREFIJO_PAIS}{iso2.strip().upper()}"] = ("pais", iso3.strip().upper())
            return ctx

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return eurostat.fetch_dataset(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return eurostat.parse_dataset(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    # S1 · vigilancia: `updated` y último periodo de cada dataset filtrado.
    def huella(self, session: Any, entradas: Sequence[CatalogEntry]) -> Huella:
        return eurostat.huella_datasets(session, entradas)

    def admitir(
        self, serie: Serie, entry: CatalogEntry, ctx: dict[str, tuple[str, str]]
    ) -> Admision:
        """Resuelve el código NUTS y, de paso, decide si la serie se publica.

        Además de filtrar, ASIGNA `nivel` y `codigo_ine`: el parser deja la serie
        en el espacio de claves del proveedor (`nivel='nuts'`, `codigo_ine` = el
        código NUTS) porque es puro y no toca la BD, y aquí es donde el contexto
        territorial está cargado. Es el único punto del pipeline que ve las dos
        cosas a la vez.
        """
        nuts = (serie.codigo_ine or "").strip().upper()
        if entry.nivel_filtro == "pais":
            # Series por PAÍS: solo cuando la fila del catálogo lo pide. Las filas
            # regionales (sin `nivel_filtro`) siguen filtrando los países, que es
            # lo que hacían antes de que existiera este camino.
            iso2 = self.GEO_A_ISO2.get(nuts, nuts)
            destino = ctx.get(f"{self.PREFIJO_PAIS}{iso2}")
            if destino is None:
                return Admision("filtrar", f"geo {nuts!r} no es un país de world.country")
            serie.nivel, serie.codigo_ine = destino
            return PUBLICAR
        destino = ctx.get(nuts)
        if destino is None:
            return Admision("filtrar", f"NUTS {nuts!r} sin ubicación en geo.nuts_region")
        nivel, codigo_ine = destino
        if entry.nivel_filtro and nivel != entry.nivel_filtro:
            return Admision("filtrar", f"nivel {nivel!r} ≠ {entry.nivel_filtro!r}")
        serie.nivel = nivel
        serie.codigo_ine = codigo_ine
        return PUBLICAR


# ── BIS — tipos de interés oficiales de bancos centrales (WS_CBPOL, SDMX-CSV) ─
# Misma clave territorial que el FMI y el Banco Mundial en la forma (ISO → world.country),
# pero el proveedor habla ISO-2 (como Eurostat) y no ISO-3: se traduce con el mismo mapa
# `iso_a2 → iso_a3` que usa `EurostatSource.preparar_ctx`.


class BisSource:
    """Fuente BIS: una petición trae TODAS las áreas y TODOS los meses desde 1945.

    Lo específico de esta fuente (ver `sources/bis.py`): `REF_AREA` incluye `XM`
    (zona euro), que no es un país y nunca se publica tal cual — `parse` la
    consume para fabricar, vía `bis.replicar_zona_euro`, una serie DERIVADA por
    cada miembro desde su fecha de adhesión (decisión D1 del plan de fase B:
    España tiene así tipo continuo 1945-2026, Banco de España hasta 1998 y BCE
    después). `admitir` no necesita saber nada de esto: trata las series
    derivadas igual que las observadas, traduciendo su `codigo_ine` ISO-2 a
    ISO-3 como cualquier otro país.
    """

    source_id = "bis_data_portal"
    parser_version = "bis-cbpol-1"
    mapping_version = "bis-cbpol-indicadores-1"
    agent_name = "capturer/bis"
    blob_subdir = "bis"
    content_type = "text/csv"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"BisSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> dict[str, str]:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT iso_a2, iso_a3 FROM world.country "
                "WHERE iso_a2 IS NOT NULL AND iso_a3 IS NOT NULL"
            )
            return {(iso2 or "").strip().upper(): (iso3 or "").strip().upper()
                    for iso2, iso3 in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return bis.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        series = bis.parse_datos(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )
        derivadas = bis.replicar_zona_euro(
            series, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )
        # `XM` misma nunca se publica (decisión D1): no es país, y sin esto se
        # filtraría de todos modos al no estar en `world.country` — se quita
        # explícitamente para que quede claro que es deliberado, no un efecto
        # colateral del filtro.
        return [s for s in series if s.codigo_ine != bis.REF_AREA_EURO] + derivadas

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: dict[str, str]) -> Admision:
        iso3 = ctx.get((serie.codigo_ine or "").strip().upper())
        if iso3 is None:
            return Admision("filtrar", f"área {serie.codigo_ine!r} no es país de world.country")
        serie.codigo_ine = iso3
        return PUBLICAR


# ── BCE — tipos de cambio de referencia (EXR, SDMX-CSV) ───────────────────────
# Una petición trae las 44 divisas y todos los meses desde 1999. La divisa se
# traduce a su país emisor en el parser (`ecb.DIVISA_PAIS`, ISO-3); aquí solo se
# comprueba que ese país exista en `world.country`. Fuente `derivable=false`
# (los términos del BCE prohíben modificar): el valor se guarda sin invertir.


class EcbSource:
    source_id = "ecb_data_portal"
    parser_version = "ecb-exr-1"
    mapping_version = "ecb-exr-indicadores-1"
    agent_name = "capturer/ecb"
    blob_subdir = "ecb"
    content_type = "text/csv"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"EcbSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country WHERE iso_a3 IS NOT NULL")
            return {(r[0] or "").strip().upper() for r in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return ecb.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return ecb.parse_datos(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if (serie.codigo_ine or "") not in ctx:
            return Admision("filtrar", f"país {serie.codigo_ine!r} no está en world.country")
        return PUBLICAR


# ── OIT / ILOSTAT — paro trimestral desestacionalizado y salario mínimo ───────
# CSV bulk por indicador con `ref_area` ya en ISO-3: igual que el FMI y el Banco
# Mundial, solo se comprueba que el país exista en `world.country`. Cada fila del
# catálogo es una rebanada (sexo/edad/moneda) filtrada en el `serie_externa`.


class IloSource:
    source_id = "ilo_ilostat"
    parser_version = "ilo-bulk-1"
    mapping_version = "ilo-indicadores-1"
    agent_name = "capturer/ilo"
    blob_subdir = "ilo"
    content_type = "text/csv"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"IloSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country WHERE iso_a3 IS NOT NULL")
            return {(r[0] or "").strip().upper() for r in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return ilo.fetch_datos(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return ilo.parse_datos(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if (serie.codigo_ine or "") not in ctx:
            return Admision("filtrar", f"país {serie.codigo_ine!r} no está en world.country")
        return PUBLICAR


# ── EIA — International Energy Statistics (bulk INTL.zip) ─────────────────────
# Un ZIP con todas las series; cada fila del catálogo es una rebanada
# `producto-actividad-UNIDAD.frecuencia` leída en streaming. Los agregados (WORL,
# OECD…) y los históricos (SUN, YUG…) se descartan ya en el parser; aquí solo se
# comprueba que el país exista en `world.country`.


class EiaSource:
    source_id = "eia_opendata"
    parser_version = "eia-intl-1"
    mapping_version = "eia-intl-indicadores-1"
    agent_name = "capturer/eia"
    blob_subdir = "eia"
    content_type = "application/x-ndjson"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"EiaSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country WHERE iso_a3 IS NOT NULL")
            return {(r[0] or "").strip().upper() for r in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return eia.fetch_datos(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return eia.parse_datos(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if (serie.codigo_ine or "") not in ctx:
            return Admision("filtrar", f"país {serie.codigo_ine!r} no está en world.country")
        return PUBLICAR


# ── Ember — Monthly Electricity Data (CSV largo) ──────────────────────────────
# Generación mensual por fuente (TWh). Las filas `Area type=Region` se quedan
# fuera en el parser; aquí se comprueba el ISO-3 contra `world.country`.


class EmberSource:
    source_id = "ember_electricity"
    parser_version = "ember-monthly-1"
    mapping_version = "ember-monthly-indicadores-1"
    agent_name = "capturer/ember"
    blob_subdir = "ember"
    content_type = "text/csv"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"EmberSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country WHERE iso_a3 IS NOT NULL")
            return {(r[0] or "").strip().upper() for r in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return ember.fetch_datos(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return ember.parse_datos(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if (serie.codigo_ine or "") not in ctx:
            return Admision("filtrar", f"país {serie.codigo_ine!r} no está en world.country")
        return PUBLICAR


class OilBulletinSource:
    """Weekly Oil Bulletin de la Comisión: precios semanales de carburantes por país.

    Un xlsx histórico trae las seis rebanadas del catálogo (3 productos × con/sin
    impuestos). El código de país del boletín (ISO-2, con `EL`/`UK` de Eurostat) se
    traduce a ISO-3 con `world.country`, como el camino por país de Eurostat.
    """

    source_id = "ec_weekly_oil_bulletin"
    parser_version = "oilbulletin-xlsx-1"
    mapping_version = "oilbulletin-indicadores-1"
    agent_name = "capturer/oilbulletin"
    blob_subdir = "oilbulletin"
    content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"OilBulletinSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> dict[str, str]:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT iso_a2, iso_a3 FROM world.country "
                "WHERE iso_a2 IS NOT NULL AND iso_a3 IS NOT NULL"
            )
            return {(a or "").strip().upper(): (b or "").strip().upper() for a, b in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return oilbulletin.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return oilbulletin.parse_datos(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: dict[str, str]) -> Admision:
        iso3 = ctx.get((serie.codigo_ine or "").upper())
        if iso3 is None:
            return Admision("filtrar", f"país {serie.codigo_ine!r} no está en world.country")
        serie.codigo_ine = iso3
        return PUBLICAR


# ── EDGAR (JRC) — emisiones de metano por país ───────────────────────────────
# Zip con un .xlsx; hoja `TOTALS BY COUNTRY`. Clave ISO-3 casi directa: lo que no
# es país (AIR, SEA, EU27…) lo descarta el parser; aquí se exige estar en
# `world.country`. Solo CH4: el CO2 y los GEI totales llevan datos de la IEA.


class EdgarSource:
    source_id = "edgar_2025"
    parser_version = "edgar-xlsx-1"
    mapping_version = "edgar-indicadores-1"
    agent_name = "capturer/edgar"
    blob_subdir = "edgar"
    content_type = "application/json"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"EdgarSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country WHERE iso_a3 IS NOT NULL")
            return {(r[0] or "").strip().upper() for r in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return edgar.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return edgar.parse_datos(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if (serie.codigo_ine or "") not in ctx:
            return Admision("filtrar", f"país {serie.codigo_ine!r} no está en world.country")
        return PUBLICAR


# ── Maddison Project Database — series históricas por país (fichero en Dataverse) ─
# Misma clave territorial que el FMI y el Banco Mundial (ISO-3 → world.country),
# pero el recurso no es una API: es un Excel publicado en un repositorio de datos
# con DOI. Lo específico de eso está en `sources/maddison.py`.


class MaddisonSource:
    """Fuente Maddison Project Database (GGDC): un fichero trae las dos variables.

    Es la fuente con MÁS PROFUNDIDAD HISTÓRICA de todo el catálogo: del año 1 d.C.
    a 2022, donde la más larga hasta ahora (el Fiscal Policy Panel del FMI)
    empezaba en 1800.

    Estructuralmente se parece al FMI y al Banco Mundial —nivel `pais`, clave
    ISO-3, una captura que trae todos los países— con dos diferencias:

    · **Un solo recurso para las dos variables.** El Excel trae `gdppc` y `pop` en
      la misma hoja, así que las dos entradas de catálogo descargan el mismo
      fichero y `parse` proyecta la columna que toca. Las dos capturas producen el
      mismo blob y, por tanto, el mismo snapshot: `_insert_snapshot` deduplica por
      `(document_id, snapshot_hash)`, así que la segunda entrada reutiliza la
      captura de la primera en vez de duplicarla.

    · **Estados que ya no existen.** El MPD publica Checoslovaquia (`CSK`), la URSS
      (`SUN`) y Yugoslavia (`YUG`), que son entidades históricas legítimas del
      proveedor pero no tienen frontera en `world.country` y por tanto no son
      ubicaciones de nuestro modelo. Se FILTRAN, como los agregados del FMI: no
      son un fallo de mapeo que haya que investigar.
    """

    parser_version = "maddison-xlsx-1"
    mapping_version = "maddison-indicadores-1"
    agent_name = "capturer/maddison"
    blob_subdir = "maddison"
    content_type = "application/json"

    def __init__(self, source_id: str, *, doi: str) -> None:
        self.source_id = source_id
        self.doi = doi  # DOI del dataset en Dataverse: identifica la EDICIÓN

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"MaddisonSource({self.source_id!r}, doi={self.doi!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        """Códigos ISO alpha-3 de países soberanos con frontera, cargados una vez."""
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country")
            return {(row[0] or "").strip().upper() for row in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return maddison.fetch_full_data(session, doi=self.doi)

    # S1 · vigilancia: metadatos del release en Dataverse, sin bajar el Excel.
    def huella(self, session: Any, entradas: Sequence[CatalogEntry]) -> Huella:
        return maddison.huella_release(session, doi=self.doi)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        # La tercera entrada de catálogo no es una columna del fichero: es el PIB
        # total, que el MPD no publica y que sale del producto de las otras dos
        # (migración 048). Se marca como derivada, no se cuela como observada.
        if entry.serie_externa == maddison.DERIVADA_PIB:
            return maddison.parse_producto(
                payload,
                nombre=entry.nombre,
                unidad=entry.unidad,
                factor=entry.factor_canonico,
            )
        return maddison.parse_variable(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if not serie.codigo_ine or serie.codigo_ine not in ctx:
            return Admision(
                "filtrar", "estado histórico o territorio sin frontera en world.country"
            )
        return PUBLICAR


# ── Índices anuales en fichero por país: PNUD, ONU DESA, WIPO GII, Transparencia Int. ──
# Cada edición es una fuente (`source_id` con su año). Tres de ellas vienen con ISO-3 y solo
# hace falta que el país exista en `world.country`; ONU DESA trae el código M49 numérico y
# `admitir` lo traduce con `world.country.iso_num`. Lo específico está en `sources/<x>.py`.


class _IndiceAnualPais:
    """Base común: país con ISO-3 en `world.country`, un fichero por edición."""

    mapping_version = "indices-anuales-indicadores-1"
    blob_subdir = ""
    content_type = "text/csv"
    agent_name = ""
    parser_version = ""
    source_id = ""

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"{type(self).__name__}({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> Any:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_a3 FROM world.country WHERE iso_a3 IS NOT NULL")
            return {(r[0] or "").strip().upper() for r in cur.fetchall()}

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: Any) -> Admision:
        if (serie.codigo_ine or "") not in ctx:
            return Admision("filtrar", f"{serie.codigo_ine!r} no está en world.country "
                            "(agregado regional o territorio sin frontera)")
        return PUBLICAR


class UndpSource(_IndiceAnualPais):
    source_id = "undp_hdr_2025"
    parser_version = "undp-hdr-csv-1"
    agent_name = "capturer/undp"
    blob_subdir = "undp"

    def fetch(self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]):
        return undp.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return undp.parse_datos(payload, entry.serie_externa, nombre=entry.nombre,
                                unidad=entry.unidad)


class WipoSource(_IndiceAnualPais):
    source_id = "wipo_gii_2025"
    parser_version = "wipo-gii-csv-1"
    agent_name = "capturer/wipo"
    blob_subdir = "wipo"

    def fetch(self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]):
        return wipo.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return wipo.parse_datos(payload, entry.serie_externa, nombre=entry.nombre,
                                unidad=entry.unidad)


class TiSource(_IndiceAnualPais):
    source_id = "ti_cpi_2025"
    parser_version = "ti-cpi-xlsx-1"
    agent_name = "capturer/ti"
    blob_subdir = "ti"
    content_type = "application/json"

    def fetch(self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]):
        return ti.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return ti.parse_datos(payload, entry.serie_externa, nombre=entry.nombre,
                              unidad=entry.unidad)


class UndesaSource(_IndiceAnualPais):
    """ONU DESA: la clave es M49; `admitir` la sustituye por el ISO-3 (muta `codigo_ine`)."""

    source_id = "undesa_migrant_stock_2024"
    parser_version = "undesa-ims-xlsx-2"
    agent_name = "capturer/undesa"
    blob_subdir = "undesa"
    content_type = "application/json"

    def preparar_ctx(self, conn: psycopg.Connection) -> Any:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_num, iso_a3 FROM world.country WHERE iso_num IS NOT NULL")
            return {
                (n or "").strip().zfill(3): (a or "").strip().upper() for n, a in cur.fetchall()
            }

    def fetch(self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]):
        return undesa.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return undesa.parse_datos(payload, entry.serie_externa, nombre=entry.nombre,
                                  unidad=entry.unidad)

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: Any) -> Admision:
        iso = ctx.get(serie.codigo_ine or "")
        if iso is None:
            return Admision("filtrar", f"M49 {serie.codigo_ine!r} no es un país de world.country "
                            "(agregado regional o territorio sin frontera)")
        serie.codigo_ine = iso
        return PUBLICAR


# ── EE. UU. por estado: BLS, BEA, CDC y Census (ficha 7 del plan de fase B) ──────
# Nivel `adm1` con el ISO 3166-2 (`US-CA`) como código (migración 136). Cada parser traduce
# FIPS o nombre a ISO con la misma tabla (`sources/estados_eeuu.py`) y descarta lo que no es
# un estado (el total del país, las regiones del BEA); aquí solo se comprueba el código.


class _EstadoUsa:
    """Base común: serie de un estado de EE. UU. a nivel `adm1`."""

    mapping_version = "estados-eeuu-indicadores-1"
    blob_subdir = ""
    content_type = "application/json"
    agent_name = ""
    parser_version = ""
    source_id = ""

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"{type(self).__name__}({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> Any:
        return estados_eeuu.ISO_TODOS

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: Any) -> Admision:
        if serie.nivel != "adm1" or (serie.codigo_ine or "") not in ctx:
            return Admision("filtrar", f"{serie.codigo_ine!r} no es un estado de EE. UU.")
        return PUBLICAR


class BlsSource(_EstadoUsa):
    """BLS LAUS por la API v2 (el fichero plano da 403 a este servidor: ver `sources/bls.py`).
    Una ingesta completa son 18 de las 25 consultas diarias sin clave."""

    source_id = "bls_timeseries"
    parser_version = "bls-laus-api-1"
    agent_name = "capturer/bls"
    blob_subdir = "bls"

    def fetch(self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]):
        return bls.fetch_datos(session, entry.serie_externa,
                               desde=int(opciones.get("desde") or bls.DESDE))

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return bls.parse_datos(payload, entry.serie_externa, nombre=entry.nombre,
                               unidad=entry.unidad)


class BeaSource(_EstadoUsa):
    source_id = "bea_regional"
    parser_version = "bea-regional-csv-1"
    agent_name = "capturer/bea"
    blob_subdir = "bea"

    def fetch(self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]):
        return bea.fetch_datos(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return bea.parse_datos(payload, entry.serie_externa, nombre=entry.nombre,
                               unidad=entry.unidad)


class CdcNchsSource(_EstadoUsa):
    source_id = "cdc_nchs_marriage_divorce"
    parser_version = "cdc-nchs-xlsx-1"
    agent_name = "capturer/cdc"
    blob_subdir = "cdc"

    def fetch(self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]):
        return cdc_nchs.fetch_datos(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return cdc_nchs.parse_datos(payload, entry.serie_externa, nombre=entry.nombre,
                                    unidad=entry.unidad)


class CensusPobrezaSource(_EstadoUsa):
    source_id = "census_poverty"
    parser_version = "census-hstpov19-xlsx-1"
    agent_name = "capturer/census"
    blob_subdir = "census"

    def fetch(self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]):
        return census_pobreza.fetch_datos(session)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return census_pobreza.parse_datos(payload, entry.serie_externa, nombre=entry.nombre,
                                          unidad=entry.unidad)


# ── SEPE — paro registrado por municipio (portal de datos abiertos) ───────────
# La primera fuente MUNICIPAL de series del proyecto, la primera MENSUAL fuera de
# `nacional` y la primera cuyo recurso es un fichero por AÑO.


class SepeSource:
    """Fuente SEPE: un fichero anual trae todos los municipios y todos los meses.

    Llena el nivel `municipio`, que tenía geometría completa (8.119 ubicaciones) y
    un solo indicador, y estrena el eje mensual fuera de `nacional`.

    Tres cosas la separan de las fuentes anteriores:

    · **No llega en JSON.** Es CSV (Windows-1252, `;`) y, para dos recursos, XLS
      legacy, que se transcribe en la captura por el mismo motivo que el .xlsx del
      Maddison: su cabecera OLE2 lleva NUL y `raw_snapshots.content_sample` es
      `text` (ver `sources/sepe.py`).

    · **Una serie = un municipio, no un fichero.** El recurso capturado es un AÑO,
      pero la serie publicada es el municipio, con `cod` = código INE. Los 23
      recursos van llenando las mismas ~8.100 series mensuales en vez de trocear
      cada municipio en 23 pedazos. Es lo que hace continua la línea temporal.

    · **La política de admisión encuentra huecos de GEOMETRÍA, no de datos.** Los
      municipios que la fuente publica y `geo.municipio` no tiene (17 medidos:
      Emperador, Llocnou de la Corona, Usansolo…) son NO-MAPEABLES, no filtrados:
      son municipios españoles de verdad y deberíamos saber colocarlos. El rastro
      en `staging.unmapped_raw_records` es justamente el inventario de lo que le
      falta a la capa geográfica.
    """

    source_id = "sepe_paro_municipios"
    parser_version = "sepe-paro-municipios-1"
    mapping_version = "sepe-municipio-1"
    agent_name = "capturer/sepe"
    blob_subdir = "sepe"
    content_type = "text/csv"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"SepeSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        """Códigos INE de municipio con ubicación, cargados una vez por run."""
        with conn.cursor() as cur:
            cur.execute("SELECT codigo_ine FROM geo.municipio WHERE deleted_at IS NULL")
            return {(row[0] or "").strip() for row in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        return sepe.fetch_recurso(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        return sepe.parse_recurso(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    # S1 · vigilancia: HEAD de los CSV anuales más recientes y sonda del año siguiente.
    def huella(self, session: Any, entradas: Sequence[CatalogEntry]) -> Huella:
        return sepe.huella_head(session, entradas)

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if entry.nivel_filtro and serie.nivel != entry.nivel_filtro:
            return Admision("filtrar", f"nivel {serie.nivel!r} ≠ {entry.nivel_filtro!r}")
        if not serie.codigo_ine or serie.codigo_ine not in ctx:
            return Admision(
                "no_mapeable",
                f"municipio {serie.codigo_ine!r} sin ubicación en geo.municipio",
            )
        return PUBLICAR


# ── Hacienda — presupuestos municipales (CONPREL, CDI de la SGFAL) ────────────
# La primera fuente de FINANZAS PÚBLICAS del catálogo, y la primera que llena
# `presupuesto` — dado de alta desde la taxonomía inicial, clasificado como
# `suma` en la app y con cero observaciones hasta ahora.


class HaciendaSource:
    """Fuente Hacienda (CONPREL): un fichero por (CCAA, ejercicio) trae todos los
    ayuntamientos de esa comunidad.

    Estructuralmente es la hermana del SEPE —nivel `municipio`, clave el código
    INE compuesto de provincia + correlativo, política de admisión que busca
    huecos de GEOMETRÍA— con una diferencia: el recurso no es un fichero por
    año con todo el país, sino un fichero por (CCAA, año), porque la descarga
    de CONPREL exige el parámetro `CCAA`. Ver `sources/hacienda.py` para las
    cuatro trampas de parseo (tipo de entidad, `Estado Inf.='N'`, columnas de
    total que se desplazan entre ejercicios, y el cambio de BIFF a XLSX en
    2025).

    Como el SEPE, no ingiere ni CCAA ni provincia ni nacional: esos tres
    niveles los llena el rollup de abajo a arriba a partir de los municipios,
    que es la única cifra que la fuente observa.
    """

    source_id = "hacienda_central_informacion"
    parser_version = "hacienda-conprel-1"
    mapping_version = "hacienda-municipio-1"
    agent_name = "capturer/hacienda"
    blob_subdir = "hacienda"
    content_type = "application/json"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"HaciendaSource({self.source_id!r})"

    def preparar_ctx(self, conn: psycopg.Connection) -> set[str]:
        """Códigos INE de municipio con ubicación, cargados una vez por run."""
        with conn.cursor() as cur:
            cur.execute("SELECT codigo_ine FROM geo.municipio WHERE deleted_at IS NULL")
            return {(row[0] or "").strip() for row in cur.fetchall()}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        if hacienda_deuda.es_recurso(entry.serie_externa):
            return hacienda_deuda.fetch(session, entry.serie_externa)
        return hacienda.fetch_recurso(session, entry.serie_externa)

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        if hacienda_deuda.es_recurso(entry.serie_externa):
            return hacienda_deuda.parse(
                payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
            )
        return hacienda.parse_recurso(
            payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
        )

    def admitir(self, serie: Serie, entry: CatalogEntry, ctx: set[str]) -> Admision:
        if entry.nivel_filtro and serie.nivel != entry.nivel_filtro:
            return Admision("filtrar", f"nivel {serie.nivel!r} ≠ {entry.nivel_filtro!r}")
        if not serie.codigo_ine or serie.codigo_ine not in ctx:
            return Admision(
                "no_mapeable",
                f"municipio {serie.codigo_ine!r} sin ubicación en geo.municipio",
            )
        return PUBLICAR


# ── Banco de España — crédito a AAPP y OSR, por provincia/CCAA/nacional (be04) ─


class BdeSource:
    """Fuente Banco de España: una tabla del Boletín Estadístico trae de una vez
    todas las provincias (`be0428`) o todas las CCAA (`be0429`) de un concepto.

    Estructuralmente se parece a Eurostat: la clave territorial que da la fuente
    (un nombre de región en vez de un código NUTS) no es directamente la nuestra,
    así que `parse` la deja sin resolver (`nivel=NIVEL_SIN_RESOLVER`,
    `codigo_ine` = el nombre tal cual lo da el BdE) y es aquí, con el contexto de
    `geo.provincia`/`geo.comunidad_autonoma` cargado, donde se traduce.

    Una diferencia real con Eurostat: **una misma columna (`Total nacional`)
    aparece en las dos tablas**, porque el BdE la repite como referencia en cada
    desglose. Publicarla desde las dos duplicaría la misma cifra con `cod`
    distinto, así que solo se admite desde `be0428` (ver `entry.serie_externa`
    en `admitir`); desde `be0429` se filtra.

    **Ampliada (2026-09-10) con tres recursos más**, todos bajo el mismo
    `source_id` (misma licencia, ya evidenciada): `cal_uap_adp003` (Deuda PDE,
    BDE-D-000033) aporta DOS indicadores de la misma captura —`deuda_pde`
    (stock) y `deuda_pde_pib` (% del PIB)— en `nacional`+`ccaa`+`municipio`;
    `cal_umb_inf007` (tipos de interés de IFM) y `cal_uex_sce003` (balanza de
    pagos) son series ya nacionales sin resolver. El despacho es por
    `entry.indicador`, igual que `entry.serie_externa` para `be0428`/`be0429`.

    **Ampliada de nuevo (2026-09-13)** con los cuatro códigos que la 061 dejó
    catalogados y sin fuente: `cal_uex_sce001` (tipo_cambio), `cal_uex_sce006`
    (deuda_externa), `cal_uex_sce008` (reservas_internacionales) y
    `cal_uex_sce002` (competitividad). Los cuatro son series ya nacionales sin
    resolver, igual que `tipo_interes`/`saldo_exterior`.

    **Ampliada de nuevo (2026-09-13) con series DIARIAS**: `ti_1_1`/`ti_1_3`/
    `ti_1_4`/`ti_1_7` (BDE-D-000026, tipos de interés) y `tc_1_1` (BDE-D-000027,
    tipos de cambio) — `entry.periodicidad == "diaria"` las despacha a
    `bde.fetch_serie_diaria`/`bde.parse_tipos_interes_diarios`/
    `bde.parse_tipos_cambio_diarios` en vez del camino mensual/trimestral. Se
    publican bajo los MISMOS indicadores `tipo_interes`/`tipo_cambio` que ya
    existían en mensual, distinguidas solo por `metadata={'frecuencia':
    'diaria'}` (ver comentario en `sources/bde.py` sobre por qué eso es
    obligatorio para `indicadores.catalogo_variante`, migración 050).
    """

    source_id = "bde_estadisticas"
    parser_version = "bde-credito-aapp-osr-1"
    mapping_version = "bde-provincia-ccaa-1"
    agent_name = "capturer/bde"
    blob_subdir = "bde"
    content_type = "text/csv"

    def __repr__(self) -> str:  # pragma: no cover - ayuda al depurar
        return f"BdeSource({self.source_id!r})"

    # Recursos de deuda PDE (`cal_uap_adp003`): un mismo fichero aporta los dos
    # indicadores; `entry.serie_externa` distingue la entrada de catálogo pero
    # el recurso real a descargar es siempre el mismo (quitar el sufijo).
    _SUFIJO_DEUDA_PDE_PIB = "_pib"

    def preparar_ctx(self, conn: psycopg.Connection) -> dict[str, dict[str, str]]:
        """Mapas `{nombre: codigo_ine}` de provincia, CCAA y municipio, por run."""
        with conn.cursor() as cur:
            cur.execute("SELECT nombre, codigo FROM geo.comunidad_autonoma")
            ccaa = {row[0]: row[1] for row in cur.fetchall()}
            cur.execute("SELECT nombre, codigo_ine FROM geo.provincia")
            provincia = {row[0]: row[1] for row in cur.fetchall()}
            cur.execute("SELECT nombre, codigo_ine FROM geo.municipio WHERE deleted_at IS NULL")
            municipio = {row[0]: row[1] for row in cur.fetchall()}
        return {"ccaa": ccaa, "provincia": provincia, "municipio": municipio}

    def fetch(
        self, session: PoliteSession, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        if entry.periodicidad == "diaria":
            return bde.fetch_serie_diaria(session, entry.serie_externa)
        tabla = entry.serie_externa.removesuffix(self._SUFIJO_DEUDA_PDE_PIB)
        # `be1901:irph` → `be1901`: varios conceptos salen de la misma tabla y el
        # catálogo exige un `serie_externa` distinto por indicador.
        return bde.fetch_tabla(session, tabla.split(":", 1)[0])

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Serie]:
        if entry.periodicidad == "diaria":
            if entry.indicador == "tipo_interes":
                return bde.parse_tipos_interes_diarios(
                    payload, entry.serie_externa, nombre=entry.nombre
                )
            if entry.indicador == "tipo_cambio":
                return bde.parse_tipos_cambio_diarios(
                    payload, entry.serie_externa, nombre=entry.nombre
                )
            raise ValueError(f"BdeSource: indicador diario {entry.indicador!r} sin parser")
        if entry.indicador in bde.TIPOS_REFERENCIA:
            tabla = entry.serie_externa.split(":", 1)[0]
            return bde.parse_tipos_referencia(
                payload, tabla, indicador=entry.indicador, nombre=entry.nombre
            )
        if entry.indicador == "credito_aapp_osr_bde":
            return bde.parse_tabla(
                payload, entry.serie_externa, nombre=entry.nombre, unidad=entry.unidad
            )
        if entry.indicador in ("deuda_pde", "deuda_pde_pib"):
            tabla = entry.serie_externa.removesuffix(self._SUFIJO_DEUDA_PDE_PIB)
            return bde.parse_deuda_pde(
                payload, tabla, indicador=entry.indicador, nombre=entry.nombre,
                unidad=entry.unidad,
            )
        if entry.indicador == "tipo_interes":
            return bde.parse_tipos_ifm(payload, entry.serie_externa, nombre=entry.nombre)
        if entry.indicador == "saldo_exterior":
            return bde.parse_balanza_pagos(payload, entry.serie_externa, nombre=entry.nombre)
        if entry.indicador == "tipo_cambio":
            return bde.parse_tipo_cambio(payload, entry.serie_externa, nombre=entry.nombre)
        if entry.indicador == "deuda_externa":
            return bde.parse_deuda_externa(payload, entry.serie_externa, nombre=entry.nombre)
        if entry.indicador == "reservas_internacionales":
            return bde.parse_reservas_internacionales(
                payload, entry.serie_externa, nombre=entry.nombre
            )
        if entry.indicador == "competitividad":
            return bde.parse_competitividad(payload, entry.serie_externa, nombre=entry.nombre)
        raise ValueError(f"BdeSource: indicador {entry.indicador!r} sin parser")

    def admitir(
        self, serie: Serie, entry: CatalogEntry, ctx: dict[str, dict[str, str]]
    ) -> Admision:
        """Resuelve la región del BdE contra `geo` y, de paso, decide si se publica."""
        if entry.indicador in (
            "tipo_interes", "saldo_exterior", "tipo_cambio", "deuda_externa",
            "reservas_internacionales", "competitividad",
        ) or entry.indicador in bde.TIPOS_REFERENCIA:
            # Ya nacen resueltas a `nacional` en el parser: no hay territorio que
            # traducir.
            return PUBLICAR

        if entry.indicador in ("deuda_pde", "deuda_pde_pib"):
            return self._admitir_deuda_pde(serie, ctx)

        # credito_aapp_osr_bde (be0428/be0429)
        region = (serie.codigo_ine or "").strip()

        if region == bde.TOTAL_NACIONAL:
            if entry.serie_externa != "be0428":
                return Admision("filtrar", "Total nacional ya se publica desde be0428")
            serie.nivel = "nacional"
            serie.codigo_ine = None
            return PUBLICAR

        if entry.serie_externa == "be0428":
            nivel, tabla_ctx = "provincia", ctx["provincia"]
        else:
            nivel, tabla_ctx = "ccaa", ctx["ccaa"]

        nombre_geo = bde.ALIAS_PROVINCIA.get(region, region) if nivel == "provincia" \
            else bde.ALIAS_CCAA.get(region, region)
        codigo = tabla_ctx.get(nombre_geo)
        if codigo is None:
            return Admision("no_mapeable", f"región {region!r} sin ubicación en geo.{nivel}")

        if entry.nivel_filtro and nivel != entry.nivel_filtro:
            return Admision("filtrar", f"nivel {nivel!r} ≠ {entry.nivel_filtro!r}")

        serie.nivel = nivel
        serie.codigo_ine = codigo
        return PUBLICAR

    def _admitir_deuda_pde(self, serie: Serie, ctx: dict[str, dict[str, str]]) -> Admision:
        """Traduce el eje sin resolver que deja `bde.parse_deuda_pde`.

        `nacional` ya viene resuelto desde el parser (subsectores AAPP/Estado/
        Admón. Central/Seg. Social, sin desglose territorial). Lo demás son
        nombres de región/ciudad reales por construcción (`CCAA_NOMBRES_PDE`/
        `AYUNTAMIENTOS_PDE` en `sources/bde.py`); si no resuelven contra `geo`
        se FILTRAN (no son no-mapeables: la política de admisión ya solo deja
        pasar del parser nombres que se sabía de antemano que son reales).
        """
        if serie.nivel == "nacional":
            return PUBLICAR

        if serie.nivel == bde.NIVEL_SIN_RESOLVER_CCAA:
            nombre = bde.ALIAS_CCAA.get(serie.codigo_ine, serie.codigo_ine)
            codigo = ctx["ccaa"].get(nombre)
            if codigo is None:
                return Admision("filtrar", f"CCAA {serie.codigo_ine!r} sin geo.comunidad_autonoma")
            serie.nivel = "ccaa"
            serie.codigo_ine = codigo
            return PUBLICAR

        if serie.nivel == bde.NIVEL_SIN_RESOLVER_MUNICIPIO:
            nombre = bde.ALIAS_AYUNTAMIENTO.get(serie.codigo_ine, serie.codigo_ine)
            codigo = ctx["municipio"].get(nombre)
            if codigo is None:
                return Admision("filtrar", f"ayuntamiento {serie.codigo_ine!r} sin geo.municipio")
            serie.nivel = "municipio"
            serie.codigo_ine = codigo
            return PUBLICAR

        return Admision("filtrar", f"nivel {serie.nivel!r} inesperado en deuda_pde")


# ── Registro ──────────────────────────────────────────────────────────────────

INE = IneSource()

# Datasets del FMI dados de alta. Cada uno es una fuente propia, con su vintage
# en el `source_id` y su fila (con licencia) en `phase1_spain_sources.csv`.
# Añadir otro dataset del DataMapper = una línea aquí + su fila de catálogo.
# El WEO entra por la API SDMX desde la migración 095: el DataMapper solo daba 15 de sus
# 145 indicadores. Mismo `source_id` (es el mismo informe, abril de 2026) y mismo `cod`
# por serie, pero OTROS factores en el catálogo: SDMX da unidades, no miles de millones.
#
# Cada edición del WEO es una fuente propia (migración 139). La vigente es la de octubre
# de 2026; abril queda como `historico` en `dataset_version` y su adaptador se conserva:
# sus series y observaciones siguen en la BD, y `ops.adaptador` borra el adaptador que
# desaparece de `SOURCES`. Reingerirla ya no es posible —el flow `WEO` sirve octubre y
# la guardia de vintage aborta—, que es justo lo que se quiere.
IMF_WEO_2026_04 = ImfSdmxSource("imf_weo_2026_04", agency="IMF.RES", flow="WEO")
IMF_WEO = ImfSdmxSource("imf_weo_2026_10", agency="IMF.RES", flow="WEO")
# AFRREO (outlook regional de Africa) se RETIRO del catalogo el 2026-08-14 sin llegar a
# ingerirse: sus 26 indicadores repiten conceptos que ya publican el WEO y el Fiscal
# Monitor (deuda, gasto, ingresos, saldo fiscal, inflacion...) pero solo para 45 paises
# africanos. Y `resolverFuente` elige UN dataset por (indicador, nivel): un dataset
# regional o no gana nunca —y entonces es peso muerto en el Gestor— o gana y deja sin
# dato al resto del mundo. Si algun dia se quiere, hay que resolver antes ese conflicto.
IMF_FM = ImfSource("imf_fm_2026_04", dataset="FM")
IMF_ARA = ImfSource("imf_ara_2026_05", dataset="ARA")
IMF_GDD = ImfSource("imf_gdd_2025_09", dataset="GDD")
IMF_FPP = ImfSource("imf_fpp_2025_12", dataset="FPP")

IMF = IMF_WEO  # alias histórico: los comandos `imf-*` apuntan al WEO vigente

# Portal SDMX del FMI, SIN vintage en el `source_id`: IPC, tipos de cambio, COFOG y FAS
# se republican casi a diario (`PUBLICATION_DATE` del día), así que son flujos
# continuos como Eurostat o el BdE, no informes fechados como el WEO (migración 095).
IMF_CPI = ImfSdmxSource("imf_cpi", agency="IMF.STA", flow="CPI")
IMF_ER = ImfSdmxSource("imf_er", agency="IMF.STA", flow="ER")
IMF_GFS_COFOG = ImfSdmxSource("imf_gfs_cofog", agency="IMF.STA", flow="GFS_COFOG")
IMF_FAS = ImfSdmxSource("imf_fas", agency="IMF.STA", flow="FAS")

# Banco Mundial. El vintage sale del `lastupdated` que declara la propia base
# (2026-07-13): una actualización de la base es una edición nueva, con su fila
# propia en `phase1_spain_sources.csv` y su `dataset_version`.
WB_WDI = WorldBankSource("wb_wdi_2026_07")

# Eurostat, SIN vintage en el `source_id`. Aquí la regla "una fuente por vintage"
# del FMI y el WDI no aplica: Eurostat no publica ediciones: cada dataset tiene su
# propio `updated` (cinco fechas distintas entre los cinco que ingerimos), así que
# un source_id por dataset y vintage darían decenas de fuentes caducando cada pocos
# meses. Es un flujo continuo, como la API del INE, y la 043 ya contempla ese caso:
# sin sufijo `_YYYY_MM`, el vintage es 'continuo'. La trazabilidad por dataset no se
# pierde — el `updated` viaja dentro del snapshot.
EUROSTAT = EurostatSource()

# Maddison Project Database, edición 2023 (DOI 10.34894/INZBF2). El vintage es el
# nombre de la RELEASE, no un mes: el MPD se publica cada pocos años con su propio
# DOI, así que la edición siguiente será otro DOI, otro `source_id` y otra fila en
# `dataset_version` — la misma regla que el WEO y el WDI, con otro calendario.
MADDISON = MaddisonSource("ggdc_mpd_2023", doi=maddison.DOI)

# SEPE, SIN vintage en el `source_id`, por el mismo motivo que Eurostat: no hay
# ediciones. La fuente reescribe el fichero del año en curso cada mes y republica
# los anteriores sin renombrarlos, así que es un flujo continuo, no una serie de
# informes fechados. La trazabilidad de cada captura vive en su snapshot.
SEPE = SepeSource()

# Hacienda, SIN vintage en el `source_id`, por el mismo motivo que el SEPE y
# Eurostat: CONPREL republica cada ejercicio sin fecha de edición propia — es
# un flujo continuo, no una serie de informes fechados.
HACIENDA = HaciendaSource()

# Banco de España, SIN vintage en el `source_id`: el Boletín Estadístico
# reescribe cada tabla con la observación nueva cada trimestre y no publica
# ediciones fechadas, igual que el SEPE, Eurostat y Hacienda.
BDE = BdeSource()

# BIS, SIN vintage en el `source_id`: WS_CBPOL es un flujo continuo (se republica
# cada mes con el tipo del mes en curso), como Eurostat o el BdE.
BIS = BisSource()

# BCE, flujo continuo (sin vintage en el `source_id`).
ECB = EcbSource()

# Weekly Oil Bulletin de la Comisión, flujo continuo.
OIL_BULLETIN = OilBulletinSource()

# EDGAR 2025 (JRC): una edición = un `source_id`.
EDGAR = EdgarSource()

# OIT (ILOSTAT), flujo continuo (sin vintage en el `source_id`).
ILO = IloSource()

# Índices anuales en fichero: una fuente por EDICIÓN (el año va en el `source_id`; la
# siguiente edición será otra fuente y otra fila en `dataset_version`).
UNDP_HDR = UndpSource()
UNDESA_MIGRANT_STOCK = UndesaSource()
WIPO_GII = WipoSource()
TI_CPI = TiSource()
# EIA y Ember, flujos continuos (sin vintage en el `source_id`).
EIA = EiaSource()
EMBER = EmberSource()
# EE. UU. por estado (nivel adm1), flujos continuos.
BLS = BlsSource()
BEA = BeaSource()
CDC_NCHS = CdcNchsSource()
CENSUS_POVERTY = CensusPobrezaSource()
# Fuentes cuyas series NO se publican con `series-ingest` sino con su propio comando (que hace
# lo que el pipeline no: crear la edición, comprobar, podar). No están en SOURCES, así que ni el
# worker ni la pantalla de procesos las ofrecen; `get_source` manda a su comando.
COMANDO_PROPIO: dict[str, str] = {
    asentamientos_publicar.FUENTE: asentamientos_publicar.COMANDO,
}

SOURCES: dict[str, SeriesSource] = {
    s.source_id: s
    for s in (
        INE, IMF_WEO, IMF_WEO_2026_04, IMF_FM, IMF_ARA, IMF_GDD, IMF_FPP,
        IMF_CPI, IMF_ER, IMF_GFS_COFOG, IMF_FAS,
        WB_WDI, EUROSTAT, MADDISON, SEPE,
        HACIENDA, BDE, BIS, ECB, ILO, UNDP_HDR, UNDESA_MIGRANT_STOCK, WIPO_GII, TI_CPI,
        EIA, EMBER, OIL_BULLETIN, EDGAR, BLS, BEA, CDC_NCHS, CENSUS_POVERTY,
    )
}


def get_source(source_id: str) -> SeriesSource:
    """Devuelve el adaptador de una fuente, con error legible si no existe."""
    try:
        return SOURCES[source_id]
    except KeyError:
        if source_id in COMANDO_PROPIO:
            raise KeyError(
                f"Fuente {source_id!r} sin adaptador de series-ingest: se publica con "
                f"`{COMANDO_PROPIO[source_id]}`") from None
        conocidas = ", ".join(sorted(SOURCES)) or "(ninguna)"
        raise KeyError(
            f"Fuente {source_id!r} sin adaptador. Fuentes con adaptador: {conocidas}"
        ) from None
