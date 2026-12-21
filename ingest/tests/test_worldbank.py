"""Tests de la fuente Banco Mundial (WDI).

El fixture `worldbank_wdi_gini_paginas.json` son DOS PÁGINAS crudas de la API
real (`SI.POV.GINI`, filas recortadas a unas pocas entidades y años), con sus
metadatos de paginación. Se eligió el Gini porque trae de fábrica los cuatro
casos que hay que cubrir: valores reales, valores nulos, agregados (World, EU) y
los grupos de renta que la API sirve SIN `countryiso3code`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests

from datamaps_ingest import indicadores
from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.pipeline import CatalogEntry, load_series_catalog
from datamaps_ingest.sources import worldbank

FIXTURE = Path(__file__).parent / "fixtures" / "worldbank_wdi_gini_paginas.json"
CODE = "SI.POV.GINI"


def _paginas() -> list:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class SessionDePaginas:
    """Doble de `PoliteSession` que sirve las páginas del fixture.

    Registra las URLs pedidas: es lo que permite comprobar que el cliente RECORRE
    la paginación en vez de quedarse con la primera página (el fallo silencioso
    más probable de esta fuente, que publicaría un mapa medio vacío).
    """

    def __init__(self, paginas: list, *, romper_en: int | None = None) -> None:
        self.paginas = paginas
        self.urls: list[str] = []
        self.romper_en = romper_en

    def get(self, url: str, *, params: dict | None = None) -> PoliteResponse:
        self.urls.append(url)
        page = int(url.split("page=")[-1])
        cuerpo = self.paginas[page - 1]
        if self.romper_en == page:
            # Página truncada: la API declara N filas y devuelve menos.
            cuerpo = [cuerpo[0], cuerpo[1][:-1]]
        return PoliteResponse(
            url=url,
            status=200,
            content=json.dumps(cuerpo, ensure_ascii=False).encode("utf-8"),
            headers={"content-type": "application/json"},
        )


# ── Paginación ────────────────────────────────────────────────────────────────


def test_fetch_recorre_todas_las_paginas() -> None:
    session = SessionDePaginas(_paginas())
    url, resp, payload = worldbank.fetch_indicator(session, CODE)

    assert len(session.urls) == 2, "no recorrió la paginación"
    assert "page=1" in session.urls[0] and "page=2" in session.urls[1]
    assert url == session.urls[0]
    # El blob combinado trae TODAS las filas de las dos páginas, no solo la 1ª.
    assert len(payload["filas"]) == 14
    assert payload["total"] == 14
    assert payload["paginas"] == 2
    assert payload["indicador"] == CODE
    assert payload["lastupdated"] == "2026-07-13"
    # La respuesta que ve el pipeline (y que acaba en el snapshot) es el blob.
    assert json.loads(resp.content.decode("utf-8")) == payload


def test_una_sola_peticion_por_pagina_no_por_pais() -> None:
    """El coste es por página, no por país: es la razón de usar `per_page` alto."""
    session = SessionDePaginas(_paginas())
    _url, _resp, payload = worldbank.fetch_indicator(session, CODE)
    paises = {f["countryiso3code"] for f in payload["filas"] if f["countryiso3code"]}
    assert len(paises) == 4
    assert len(session.urls) < len(paises)


def test_url_por_defecto_pide_todos_los_paises_con_per_page_alto() -> None:
    url = worldbank.indicator_url(CODE)
    assert url.startswith("https://api.worldbank.org/v2/country/all/indicator/SI.POV.GINI")
    assert f"per_page={worldbank.PER_PAGE_DEFAULT}" in url
    assert "format=json" in url
    assert "page=1" in url
    assert "ESP;FRA" in worldbank.indicator_url(CODE, iso3s=["ESP", "FRA"])


def test_captura_incompleta_no_se_publica() -> None:
    """Si faltan filas respecto al `total` declarado, se lanza en vez de publicar.

    Un indicador a medias es indistinguible de «estos países no tienen dato»
    mirando la coropleta, así que el fallo tiene que ser ruidoso.
    """
    session = SessionDePaginas(_paginas(), romper_en=2)
    with pytest.raises(RuntimeError, match="Captura incompleta"):
        worldbank.fetch_indicator(session, CODE)


def test_respuesta_sin_paginacion_es_error() -> None:
    """La API responde 200 con un `message` cuando el código no existe."""
    session = SessionDePaginas([[{"message": [{"key": "Invalid value"}]}, []]])
    with pytest.raises(RuntimeError, match="metadatos sin paginación"):
        worldbank.fetch_indicator(session, "NO.EXISTE")


class SessionCon400:
    """Doble que devuelve 400 las `n` primeras veces y luego sirve la página.

    Reproduce el 400 esporádico medido contra la API real (1 de ~160 peticiones
    idénticas), que sin reintento aborta la captura del indicador entero.
    """

    def __init__(self, paginas: list, *, fallos: int) -> None:
        self.paginas = paginas
        self.restantes = fallos
        self.llamadas = 0

    def get(self, url: str, *, params: dict | None = None) -> PoliteResponse:
        self.llamadas += 1
        if self.restantes > 0:
            self.restantes -= 1
            respuesta = requests.Response()
            respuesta.status_code = 400
            raise requests.HTTPError("400 Client Error", response=respuesta)
        page = int(url.split("page=")[-1])
        return PoliteResponse(
            url=url, status=200,
            content=json.dumps(self.paginas[page - 1], ensure_ascii=False).encode("utf-8"),
            headers={},
        )


def test_reintenta_el_400_esporadico(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worldbank.time, "sleep", lambda _s: None)
    session = SessionCon400(_paginas(), fallos=2)
    _url, _resp, payload = worldbank.fetch_indicator(session, CODE)
    assert len(payload["filas"]) == 14
    assert session.llamadas == 4          # 2 fallos + página 1 + página 2


def test_400_persistente_acaba_lanzando(monkeypatch: pytest.MonkeyPatch) -> None:
    """El reintento es para un fallo esporádico, no para tapar una URL mala."""
    monkeypatch.setattr(worldbank.time, "sleep", lambda _s: None)
    session = SessionCon400(_paginas(), fallos=99)
    with pytest.raises(requests.HTTPError):
        worldbank.fetch_indicator(session, CODE)
    assert session.llamadas == worldbank.REINTENTOS_400 + 1


def test_blob_estable_byte_a_byte() -> None:
    """Mismos datos → mismo hash de snapshot → la reingesta es idempotente."""
    meta = {"pages": 1, "total": 2, "per_page": 50, "lastupdated": "2026-07-13"}
    filas = [{"b": 2, "a": 1}, {"a": 3}]
    assert worldbank.merge_paginas("filas", meta, filas, indicador=CODE) == (
        worldbank.merge_paginas("filas", dict(meta), list(filas), indicador=CODE)
    )


# ── Parseo ────────────────────────────────────────────────────────────────────


def _series() -> dict[str, worldbank.WorldBankSerie]:
    session = SessionDePaginas(_paginas())
    _url, _resp, payload = worldbank.fetch_indicator(session, CODE)
    return {
        s.cod: s
        for s in worldbank.parse_rows(payload, CODE, nombre="Índice de Gini", unidad="índice 0-100")
    }


def test_parse_una_serie_por_pais_con_iso3() -> None:
    series = _series()
    assert "SI.POV.GINI.ESP" in series
    esp = series["SI.POV.GINI.ESP"]
    assert esp.nivel == "pais"
    assert esp.codigo_ine == "ESP"          # ISO 3166-1 alpha-3 = join a world.country
    assert esp.unidad == "índice 0-100"
    assert esp.metadata == {}            # metadata VACÍO, como en el FMI


def test_valores_reales_de_espana() -> None:
    esp = _series()["SI.POV.GINI.ESP"]
    por_anyo = {d.anyo: d.valor for d in esp.datos}
    assert por_anyo == {2021: 33.9, 2022: 33.6, 2023: 33.4}


def test_valor_null_no_se_emite_pero_la_serie_si() -> None:
    """Un dato no disponible no es un cero, y tampoco una fila: el rectángulo de
    nulos eran 159.583 filas del WDI. La serie del país se emite igual, vacía, para
    que la poda (`poda_periodos`) pueda borrar lo que el Banco haya retirado."""
    eu = _series()["SI.POV.GINI.EUU"]
    assert eu.datos == []
    assert all(d.valor is not None for s in _series().values() for d in s.datos)


def test_la_fuente_wdi_pide_poda_de_periodos() -> None:
    assert indicadores.WB_WDI.poda_periodos is True


def test_datos_ordenados_por_anyo_y_periodo_canonico() -> None:
    esp = _series()["SI.POV.GINI.ESP"]
    anyos = [d.anyo for d in esp.datos]
    assert anyos == sorted(anyos)
    d0 = esp.datos[0]
    assert d0.periodo == str(d0.anyo)
    assert d0.periodo_codigo == "A"
    assert d0.fecha is None


def test_filas_sin_iso3_se_descartan() -> None:
    """Los grupos de renta llegan con `countryiso3code` vacío: no son ubicaciones."""
    series = _series()
    assert all(s.codigo_ine for s in series.values())
    assert not any(cod.endswith(".") for cod in series)
    # Las dos filas de grupo de renta del fixture no generan serie alguna.
    assert len(series) == 4


def test_agregados_se_parsean_y_los_filtra_la_politica_no_el_parser() -> None:
    """Igual que en el FMI: el parser no decide qué es país, lo decide `admitir`."""
    series = _series()
    assert "SI.POV.GINI.WLD" in series and "SI.POV.GINI.EUU" in series

    fuente = indicadores.WB_WDI
    entry = CatalogEntry(
        source_id=fuente.source_id, serie_externa=CODE, indicador="gini",
        nombre="Gini", periodicidad="anual", unidad="índice 0-100",
    )
    paises = {"ESP", "FRA"}   # lo que devolvería world.country
    admitidas = {cod: fuente.admitir(s, entry, paises) for cod, s in series.items()}
    assert admitidas["SI.POV.GINI.ESP"].decision == "publicar"
    assert admitidas["SI.POV.GINI.FRA"].decision == "publicar"
    # Agregados: FILTRADOS (fuera de alcance), no «no mapeables» — no inundan el
    # bucket de revisión de staging.unmapped_raw_records.
    assert admitidas["SI.POV.GINI.WLD"].decision == "filtrar"
    assert admitidas["SI.POV.GINI.EUU"].decision == "filtrar"


def test_solo_toma_el_indicador_pedido() -> None:
    payload = {"filas": [
        {"indicator": {"id": "OTRO"}, "countryiso3code": "ESP", "date": "2023", "value": 1},
        {"indicator": {"id": CODE}, "countryiso3code": "ESP", "date": "2023", "value": 33.4},
    ]}
    series = worldbank.parse_rows(payload, CODE)
    assert len(series) == 1
    assert [d.valor for d in series[0].datos] == [33.4]


def test_fecha_no_numerica_se_descarta() -> None:
    payload = {"filas": [
        {"indicator": {"id": CODE}, "countryiso3code": "ESP", "date": "2023Q1", "value": 1},
        {"indicator": {"id": CODE}, "countryiso3code": "ESP", "date": "2023", "value": 33.4},
    ]}
    (serie,) = worldbank.parse_rows(payload, CODE)
    assert [(d.anyo, d.valor) for d in serie.datos] == [(2023, 33.4)]


def test_obs_status_viaja_como_tipo_dato() -> None:
    payload = {"filas": [
        {"indicator": {"id": CODE}, "countryiso3code": "ESP", "date": "2023",
         "value": 33.4, "obs_status": "P"},
    ]}
    (serie,) = worldbank.parse_rows(payload, CODE)
    assert serie.datos[0].tipo_dato == "P"


# ── Catálogo de series (S0 y coherencia del CSV) ──────────────────────────────


def test_parse_indicators_del_catalogo_wdi() -> None:
    payload = {"indicadores": [
        {"id": "SP.POP.TOTL", "name": "Population,\n total", "unit": "",
         "sourceNote": "Total population is\n  based on the de facto definition.",
         "source": {"id": "2", "value": "World Development Indicators"}},
        {"id": "", "name": "sin id"},          # se ignora
        "no es un objeto",                      # se ignora
    ]}
    (ind,) = worldbank.parse_indicators(payload)
    assert ind.codigo == "SP.POP.TOTL"
    assert ind.label == "Population, total"     # saneado de saltos de línea
    assert "\n" not in ind.description
    assert ind.fuente_label == "World Development Indicators"


def test_catalogo_wdi_esta_completo_y_apunta_al_adaptador() -> None:
    filas = load_series_catalog(source_id=indicadores.WB_WDI.source_id)
    # 14 de la migración 044 + las 12 NY.GDP.* de la 089 + las 9 de la 091 + las 4
    # por sexo de la 093 + los 4 recuentos por tramo de la 098 + las 21 de la tanda
    # A (100).
    assert len(filas) == 64
    # Tanda A: conceptos con dimensiones desde el primer día, ningún código plano.
    tanda_a = {f.serie_externa: f for f in filas if "(100)" in f.notes}
    assert len(tanda_a) == 21
    assert {f.indicador for f in tanda_a.values()} == {
        "tasa_pobreza", "cuota_renta_decil_superior", "rnb", "exportaciones",
        "importaciones", "apertura_comercial", "valor_anadido",
        "formacion_bruta_capital", "ahorro_nacional_bruto", "acceso_electricidad"}
    umbrales = {f.dims["umbral_pobreza"] for f in tanda_a.values() if f.indicador == "tasa_pobreza"}
    assert umbrales == {"3_00_ppa2021", "4_20_ppa2021", "8_30_ppa2021", "nacional"}
    assert tanda_a["NY.GNP.PCAP.CD"].dims["conversion"] == "atlas"
    # Los totales en dólares se publican en millones, como el PIB.
    assert {f.unidad_publicada for f in tanda_a.values()
            if f.dims.get("normalizacion") == "total"} == {"M US$", "M int$"}
    # Ningún código plano sobrevive a la 098: cada uno es una expresión de su concepto.
    planos = {"poblacion_0_14_pct", "poblacion_15_64_pct", "poblacion_65_mas_pct",
              "poblacion_urbana_pct", "densidad", "alfabetizacion_adultos_pct",
              "alfabetizacion_jovenes_pct", "co2_per_capita", "gasto_educacion_pct_pib",
              "gasto_sanitario_pct_pib"}
    assert not {f.indicador for f in filas} & planos
    expr = {f.serie_externa: (f.indicador, f.dims) for f in filas}
    assert expr["EN.POP.DNST"] == ("poblacion", {"normalizacion": "por_km2"})
    assert expr["SP.POP.0014.TO.ZS"] == (
        "poblacion", {"normalizacion": "pct_de_poblacion", "grupo_edad": "0_14"})
    assert expr["SP.POP.0014.TO"] == ("poblacion", {"normalizacion": "total", "grupo_edad": "0_14"})
    assert expr["SE.ADT.LITR.ZS"] == (
        "alfabetizacion", {"normalizacion": "pct_de_poblacion", "grupo_edad": "15_mas"})
    # Por sexo: el MISMO indicador con la dimension, no un codigo suelto (093).
    por_sexo = {f.serie_externa: (f.indicador, f.dimensiones) for f in filas
                if "sexo=" in f.dimensiones}
    assert por_sexo == {
        "SP.DYN.LE00.FE.IN": ("esperanza_vida", "sexo=mujeres"),
        "SP.DYN.LE00.MA.IN": ("esperanza_vida", "sexo=hombres"),
        "SP.POP.TOTL.FE.IN": ("poblacion", "normalizacion=total;sexo=mujeres"),
        "SP.POP.TOTL.MA.IN": ("poblacion", "normalizacion=total;sexo=hombres"),
    }
    codigos = {f.serie_externa for f in filas}
    assert "EN.GHG.CO2.PC.CE.AR5" in codigos
    # Las doce combinaciones del PIB: un concepto por tres dimensiones, que es
    # como el propio Banco Mundial lo codifica en el sufijo. El crecimiento
    # (`.KD.ZG`, migración 091) es una TASA y va a su propio indicador.
    crecimiento = "NY.GDP.MKTP.KD.ZG"
    de_crecimiento = {f.indicador for f in filas if f.serie_externa == crecimiento}
    assert de_crecimiento == {"crecimiento_pib_real"}
    gdp = {c for c in codigos if c.startswith("NY.GDP.") and c != crecimiento}
    assert len(gdp) == 12, sorted(gdp)
    assert {f.indicador for f in filas if f.serie_externa in gdp} == {"pib"}
    # Muertes en combate: su origen es UCDP y no SIPRI, así que no arrastra la
    # licencia que bloquea a las demás `MS.MIL.*`.
    assert "VC.BTL.DETH" in codigos
    # El código clásico de CO2 está muerto (devuelve sin datos): no debe volver.
    assert "EN.ATM.CO2E.PC" not in codigos
    # Fuera a proposito en la 091: origen con licencia restrictiva o sin leer
    # (OMS, UN Tourism, UNODC), que el CC BY del WDI no extingue.
    assert not codigos & {"SH.STA.SUIC.P5", "SH.XPD.GHED.GD.ZS", "ST.INT.ARVL", "VC.IHR.PSRC.P5"}
    # `tasa_paro_oit` no reutiliza `epa_tasa_paro` (EPA del INE, otra metodología).
    indicadores_wdi = {f.indicador for f in filas}
    assert "tasa_paro_oit" in indicadores_wdi
    assert "epa_tasa_paro" not in indicadores_wdi


def test_poblacion_del_wdi_comparte_unidad_publicada_con_el_fmi() -> None:
    """Si no compartieran unidad, agregar mezclaría escalas (el bug de `pib`).

    Desde la 098 `poblacion` tiene más expresiones (densidad, cuotas), cada una con
    su unidad; la que tiene que coincidir entre proveedores es la del TOTAL."""
    todas = load_series_catalog()
    unidades = {f.unidad_publicada for f in todas
                if f.indicador == "poblacion" and f.dims.get("normalizacion", "total") == "total"}
    assert unidades == {"personas"}
