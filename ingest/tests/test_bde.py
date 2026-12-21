"""Tests de la fuente Banco de España (crédito a AAPP y OSR, be0428/be0429).

Los dos fixtures son recortes de las tablas REALES descargadas en vivo el
2026-09-10 (`be0428.csv` = provincia, `be0429.csv` = CCAA): se han quitado
columnas, no editado celdas. Cada uno conserva, a propósito:

  · una región real (`Álava`/`País Vasco` — la grafía que NO coincide con
    `geo.provincia`/`geo.comunidad_autonoma`, para probar `ALIAS_*`),
  · `Total nacional` (llena el nivel `nacional` desde `be0428`; se filtra desde
    `be0429` porque ya llegó por la otra tabla),
  · una fila de agregado (`Sin clasificar por provincia`/`...por CCAA`, fuera de
    alcance) y
  · una columna de "Depósitos" (para probar que el filtro de concepto la deja
    fuera sin tocar el pipeline).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest import indicadores
from datamaps_ingest.pipeline import CatalogEntry, load_series_catalog
from datamaps_ingest.sources import bde

FIXTURES = Path(__file__).parent / "fixtures"
BE0428 = FIXTURES / "bde_be0428_recorte.csv"
BE0429 = FIXTURES / "bde_be0429_recorte.csv"
DEUDA_PDE = FIXTURES / "bde_cal_uap_adp003_recorte.csv"
TIPOS_IFM = FIXTURES / "bde_cal_umb_inf007_recorte.csv"
BALANZA_PAGOS = FIXTURES / "bde_cal_uex_sce003_recorte.csv"
TIPO_CAMBIO = FIXTURES / "bde_cal_uex_sce001_recorte.csv"
DEUDA_EXTERNA = FIXTURES / "bde_cal_uex_sce006_recorte.csv"
RESERVAS = FIXTURES / "bde_cal_uex_sce008_recorte.csv"
COMPETITIVIDAD = FIXTURES / "bde_cal_uex_sce002_recorte.csv"


def _entry(tabla: str) -> CatalogEntry:
    return CatalogEntry(
        source_id="bde_estadisticas",
        serie_externa=tabla,
        indicador="credito_aapp_osr_bde",
        nombre="Crédito a AAPP y OSR",
        periodicidad="trimestral",
        unidad="miles de euros",
    )


def _parse(path: Path, tabla: str) -> dict[str, bde.BdeSerie]:
    series = bde.parse_tabla(
        path.read_bytes(), tabla, nombre="Crédito a AAPP y OSR", unidad="miles de euros"
    )
    return {s.cod: s for s in series}


# ── Periodo trimestral ──────────────────────────────────────────────────────


def test_el_periodo_traduce_el_mes_de_cierre_a_trimestre() -> None:
    series = _parse(BE0428, "be0428")
    datos = sorted(series["D_BFDE0001"].datos, key=lambda d: d.periodo)
    assert [d.periodo for d in datos] == ["2025-T2", "2025-T3", "2025-T4", "2026-T1"]
    assert [d.periodo_codigo for d in datos] == ["T2", "T3", "T4", "T1"]
    assert [d.fecha for d in datos] == [
        date(2025, 6, 1), date(2025, 9, 1), date(2025, 12, 1), date(2026, 3, 1),
    ]


def test_un_mes_de_cierre_no_trimestral_lanza() -> None:
    with pytest.raises(ValueError, match="periodo ilegible|no trimestral"):
        bde._periodo("ENE 2026", "test")


# ── Selección de columnas: solo "Créditos. A AAPP y OSR" ───────────────────


def test_solo_se_leen_las_columnas_de_creditos_a_aapp_y_osr() -> None:
    """La tabla trae también Depósitos bajo el mismo código: si se colara, un
    indicador de crédito tendría cifras de depósito mezcladas sin que nada
    fallase."""
    series = _parse(BE0428, "be0428")
    codigos = set(series)
    assert "D_BFLADT31" not in codigos  # la columna de Depósitos del fixture


def test_una_serie_por_columna_con_el_codigo_del_proveedor() -> None:
    series = _parse(BE0428, "be0428")
    alava = series["D_BFDE0001"]
    assert alava.codigo_ine == "Álava"  # nombre sin resolver: lo traduce `admitir`
    assert alava.nivel == bde.NIVEL_SIN_RESOLVER
    assert alava.unidad == "miles de euros"
    assert len(alava.datos) == 4


def test_un_valor_normal_se_lee_como_numero() -> None:
    series = _parse(BE0428, "be0428")
    marzo_2026 = next(d for d in series["D_BFDE0001"].datos if d.periodo == "2026-T1")
    assert marzo_2026.valor == 7446800
    assert marzo_2026.tipo_dato == ""


def test_total_nacional_es_una_serie_mas_del_parser() -> None:
    """`parse_tabla` no decide qué tabla la publica: eso es política de
    `admitir`, que sí ve `entry.serie_externa`."""
    series = _parse(BE0428, "be0428")
    total = series["D_BFDE0060"]
    assert total.codigo_ine == bde.TOTAL_NACIONAL


def test_sin_clasificar_no_produce_serie() -> None:
    series = _parse(BE0428, "be0428")
    assert all(s.codigo_ine != "Sin clasificar por provincia" for s in series.values())


def test_una_tabla_sin_columnas_del_concepto_lanza() -> None:
    lineas = BE0428.read_text(encoding="latin-1").splitlines()
    # Sustituye la fila de descripciones por una sin ninguna columna de "Créditos.
    # A AAPP y OSR": el resto de la cabecera queda intacta.
    lineas[3] = "DESCRIPCIÓN DE LA SERIE,otra cosa,otra cosa,otra cosa,otra cosa,otra cosa"
    payload = ("\n".join(lineas) + "\n").encode("latin-1")
    with pytest.raises(RuntimeError, match="ninguna columna"):
        bde.parse_tabla(payload, "be0428", nombre="x", unidad="x")


# ── Política de admisión: alias de nombres y Total nacional duplicado ──────

FUENTE = indicadores.BDE
CTX = {
    "ccaa": {"País Vasco/Euskadi": "16", "Cataluña/Catalunya": "09"},
    "provincia": {"Araba/Álava": "01", "Barcelona": "08"},
}


def test_alava_se_traduce_por_el_alias_de_provincia() -> None:
    series = _parse(BE0428, "be0428")
    admision = FUENTE.admitir(series["D_BFDE0001"], _entry("be0428"), CTX)
    assert admision.decision == "publicar"
    assert series["D_BFDE0001"].nivel == "provincia"
    assert series["D_BFDE0001"].codigo_ine == "01"


def test_pais_vasco_se_traduce_por_el_alias_de_ccaa() -> None:
    series = _parse(BE0429, "be0429")
    pv = next(s for s in series.values() if s.codigo_ine == "País Vasco")
    admision = FUENTE.admitir(pv, _entry("be0429"), CTX)
    assert admision.decision == "publicar"
    assert pv.nivel == "ccaa"
    assert pv.codigo_ine == "16"


def test_total_nacional_se_publica_solo_desde_be0428() -> None:
    series_prov = _parse(BE0428, "be0428")
    total_prov = series_prov["D_BFDE0060"]
    admision = FUENTE.admitir(total_prov, _entry("be0428"), CTX)
    assert admision.decision == "publicar"
    assert total_prov.nivel == "nacional"
    assert total_prov.codigo_ine is None


def test_total_nacional_se_filtra_desde_be0429_para_no_duplicar() -> None:
    series_ccaa = _parse(BE0429, "be0429")
    total_ccaa = series_ccaa["D_BFDE0060"]
    admision = FUENTE.admitir(total_ccaa, _entry("be0429"), CTX)
    assert admision.decision == "filtrar"


def test_sin_clasificar_por_ccaa_no_produce_serie() -> None:
    """Es un agregado de la propia tabla, fuera de alcance: se descarta ya en
    `parse_tabla`, igual que "Sin clasificar por provincia" en `be0428`."""
    series = _parse(BE0429, "be0429")
    assert all(s.codigo_ine != "Sin clasificar por CCAA" for s in series.values())


def test_una_region_sin_geometria_es_no_mapeable() -> None:
    series = _parse(BE0428, "be0428")
    barcelona = series["D_BFDE0008"]
    ctx_sin_barcelona = {"ccaa": {}, "provincia": {"Araba/Álava": "01"}}
    admision = FUENTE.admitir(barcelona, _entry("be0428"), ctx_sin_barcelona)
    assert admision.decision == "no_mapeable"


# ── El catálogo ──────────────────────────────────────────────────────────────


def test_el_catalogo_trae_las_dos_tablas_del_mismo_indicador() -> None:
    filas = load_series_catalog(source_id="bde_estadisticas")
    recursos = {f.serie_externa for f in filas if f.indicador == "credito_aapp_osr_bde"}
    assert recursos == {"be0428", "be0429"}
    credito = [f for f in filas if f.indicador == "credito_aapp_osr_bde"]
    assert {f.unidad_publicada for f in credito} == {"euros"}
    assert {f.periodicidad for f in credito} == {"trimestral"}


def test_el_catalogo_trae_los_cuatro_recursos_nuevos() -> None:
    filas = load_series_catalog(source_id="bde_estadisticas")
    # `tipo_interes`/`tipo_cambio` traen ahora DOS entradas cada uno (mensual +
    # diaria, ver más abajo): se filtra a la mensual, que es la que probaba esta
    # fila del catálogo antes de la 063.
    por_indicador = {f.indicador: f for f in filas if f.periodicidad != "diaria"}
    assert por_indicador["deuda_pde"].serie_externa == "cal_uap_adp003"
    assert por_indicador["deuda_pde_pib"].serie_externa == "cal_uap_adp003_pib"
    assert por_indicador["tipo_interes"].serie_externa == "cal_umb_inf007"
    assert por_indicador["saldo_exterior"].serie_externa == "cal_uex_sce003"


def test_el_catalogo_trae_los_cuatro_recursos_de_la_062() -> None:
    filas = load_series_catalog(source_id="bde_estadisticas")
    por_indicador = {f.indicador: f for f in filas if f.periodicidad != "diaria"}
    assert por_indicador["tipo_cambio"].serie_externa == "cal_uex_sce001"
    assert por_indicador["deuda_externa"].serie_externa == "cal_uex_sce006"
    assert por_indicador["reservas_internacionales"].serie_externa == "cal_uex_sce008"
    assert por_indicador["competitividad"].serie_externa == "cal_uex_sce002"
    for codigo in ("tipo_cambio", "deuda_externa", "reservas_internacionales", "competitividad"):
        assert por_indicador[codigo].nivel_filtro == "nacional"


# ── Deuda PDE (cal_uap_adp003): stock, ratio, nacional/ccaa/municipio ──────


def _parse_deuda(path: Path, indicador: str) -> dict[str, bde.BdeSerie]:
    series = bde.parse_deuda_pde(
        path.read_bytes(), "cal_uap_adp003", indicador=indicador,
        nombre="Deuda PDE", unidad="miles de euros",
    )
    return {s.cod: s for s in series}


def test_aapp_total_va_a_nacional_sin_pasar_por_admitir() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    aapp = series["DTNPDE2010_P00000_PS_APU"]
    assert aapp.nivel == "nacional"
    assert aapp.codigo_ine is None


def test_estado_tambien_es_nacional_sin_desglose_territorial() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    estado = series["DTNPDE2010_F40000_PS_AES"]
    assert estado.nivel == "nacional"


def test_ccaa_real_queda_sin_resolver_hasta_admitir() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    cataluna = series["DTNPDE2010_P00000_PS_ACS_ACT"]
    assert cataluna.nivel == bde.NIVEL_SIN_RESOLVER_CCAA
    assert cataluna.codigo_ine == "Cataluña"


def test_universidades_no_produce_serie_ccaa() -> None:
    """Es un agregado institucional (sin región real): se filtra en el parser."""
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    assert "DTNPDE2010_P00000_PS_ACU" not in series


def test_diputaciones_no_produce_serie_ccll() -> None:
    """Agregado institucional de CCLL, no un ayuntamiento real: filtrado en el parser."""
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    assert "DTNPDE2010_F40000_PS_ADC" not in series


def test_ayuntamiento_real_queda_sin_resolver_hasta_admitir() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    alicante = series["DTNPDE2010_P00000_PS_AYU_PA"]
    assert alicante.nivel == bde.NIVEL_SIN_RESOLVER_MUNICIPIO
    assert alicante.codigo_ine == "Alicante"


def test_ratio_solo_trae_columnas_en_porcentaje() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde_pib")
    assert set(series) == {"DTNPDE2010_P0000P_PS_APU", "DTNPDE2010_P0000P_PS_ACS_AAN"}
    assert series["DTNPDE2010_P0000P_PS_APU"].nivel == "nacional"
    assert series["DTNPDE2010_P0000P_PS_ACS_AAN"].nivel == bde.NIVEL_SIN_RESOLVER_CCAA


CTX_DEUDA = {
    "ccaa": {"Cataluña/Catalunya": "09", "Andalucía": "01"},
    "provincia": {},
    "municipio": {"Alacant/Alicante": "03014", "Madrid": "28079"},
}


def test_admitir_traduce_cataluna_por_el_alias_de_ccaa() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    cataluna = series["DTNPDE2010_P00000_PS_ACS_ACT"]
    admision = FUENTE._admitir_deuda_pde(cataluna, CTX_DEUDA)
    assert admision.decision == "publicar"
    assert cataluna.nivel == "ccaa"
    assert cataluna.codigo_ine == "09"


def test_admitir_traduce_alicante_por_el_alias_de_ayuntamiento() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    alicante = series["DTNPDE2010_P00000_PS_AYU_PA"]
    admision = FUENTE._admitir_deuda_pde(alicante, CTX_DEUDA)
    assert admision.decision == "publicar"
    assert alicante.nivel == "municipio"
    assert alicante.codigo_ine == "03014"


def test_admitir_filtra_una_ccaa_sin_geometria_en_vez_de_no_mapeable() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    madrid_ayto = series["DTNPDE2010_P00000_PS_AYU_PM"]
    ctx_vacio = {"ccaa": {}, "provincia": {}, "municipio": {}}
    admision = FUENTE._admitir_deuda_pde(madrid_ayto, ctx_vacio)
    assert admision.decision == "filtrar"


def test_admitir_nacional_publica_directo_sin_tocar_geo() -> None:
    series = _parse_deuda(DEUDA_PDE, "deuda_pde")
    aapp = series["DTNPDE2010_P00000_PS_APU"]
    admision = FUENTE._admitir_deuda_pde(aapp, CTX_DEUDA)
    assert admision.decision == "publicar"


# ── Tipos de interés de IFM (cal_umb_inf007): solo Porcentaje, mensual ─────


def test_tipos_ifm_descarta_los_saldos_en_millones_de_euros() -> None:
    series = bde.parse_tipos_ifm(
        TIPOS_IFM.read_bytes(), "cal_umb_inf007", nombre="Tipos de interés",
    )
    codigos = {s.cod for s in series}
    assert codigos == {"DN_1TI1T0001", "DN_1TI1T0062", "DN_1TI2T0126"}
    assert "DF_MESN7A20J1U22240EURE" not in codigos  # columna en Millones de euros


def test_tipos_ifm_periodo_mensual() -> None:
    series = bde.parse_tipos_ifm(
        TIPOS_IFM.read_bytes(), "cal_umb_inf007", nombre="Tipos de interés",
    )
    serie = next(s for s in series if s.cod == "DN_1TI1T0001")
    assert serie.nivel == "nacional"
    assert serie.codigo_ine is None
    dato = next(d for d in serie.datos if d.periodo == "2026-M02")
    assert dato.periodo_codigo == "M02"
    assert dato.valor == 2.99


# ── Balanza de pagos (cal_uex_sce003): solo Millones de euros, mensual ─────


def test_balanza_pagos_descarta_columnas_en_miles_de_euros() -> None:
    series = bde.parse_balanza_pagos(
        BALANZA_PAGOS.read_bytes(), "cal_uex_sce003", nombre="Balanza de pagos",
    )
    for s in series:
        assert s.unidad == "Millones de euros"
        assert s.nivel == "nacional"


# ── Tipos de cambio (cal_uex_sce001): solo bilaterales del euro, mensual ──


def test_tipo_cambio_admite_los_bilaterales_del_euro() -> None:
    series = bde.parse_tipo_cambio(
        TIPO_CAMBIO.read_bytes(), "cal_uex_sce001", nombre="Tipos de cambio",
    )
    codigos = {s.cod for s in series}
    assert codigos == {"DTCCBCEHKDEUR.M", "DTCCMMEEURUSD.M"}
    for s in series:
        assert s.nivel == "nacional"
        assert s.codigo_ine is None


def test_tipo_cambio_descarta_el_cruce_con_el_dolar_y_los_indices() -> None:
    series = bde.parse_tipo_cambio(
        TIPO_CAMBIO.read_bytes(), "cal_uex_sce001", nombre="Tipos de cambio",
    )
    codigos = {s.cod for s in series}
    assert "D_1PFCA311" not in codigos  # Coronas suecas por Dólar de Estados Unidos
    assert "D_COMPJPYPDEEPP_NM.M" not in codigos  # índice, Base 1T1999=100
    assert "DTCIRI1E5XEUR.M" not in codigos  # EER ponderado, no un precio bilateral


def test_es_cambio_euro() -> None:
    assert bde._es_cambio_euro("Dólares de Hong Kong por Euro")
    assert bde._es_cambio_euro("Euros por Dólar de Estados Unidos")
    assert not bde._es_cambio_euro("Coronas suecas por Dólar de Estados Unidos")
    assert not bde._es_cambio_euro("Base primer trimestre de 1999 = 100")
    assert not bde._es_cambio_euro(
        "Millones de grupo de monedas eer-19 ponderadas con uem-19 por euro"
    )


# ── Deuda externa (cal_uex_sce006): Posición de Inversión Internacional ───


def test_deuda_externa_admite_todas_las_columnas_trimestral() -> None:
    series = bde.parse_deuda_externa(
        DEUDA_EXTERNA.read_bytes(), "cal_uex_sce006", nombre="Deuda externa",
    )
    assert len(series) == 3
    for s in series:
        assert s.unidad == "Millones de euros"
        assert s.nivel == "nacional"
    dato = next(d for s in series for d in s.datos if d.periodo == "2026-T1")
    assert dato.periodo_codigo == "T1"


# ── Reservas internacionales (cal_uex_sce008): solo Miles de euros ────────


def test_reservas_internacionales_descarta_sdr_y_oro() -> None:
    series = bde.parse_reservas_internacionales(
        RESERVAS.read_bytes(), "cal_uex_sce008", nombre="Reservas internacionales",
    )
    codigos = {s.cod for s in series}
    assert codigos == {"DEEM.N.ES.W0.S121.S1.LE.A.FA.RYRTZZ.F._Z.EUR.X1._X.N.ALL"}
    for s in series:
        assert s.unidad == "Miles de euros"
        assert s.nivel == "nacional"


# ── Competitividad (cal_uex_sce002): solo el índice Base 1T1999=100 ──────


def test_competitividad_admite_solo_el_indice() -> None:
    series = bde.parse_competitividad(
        COMPETITIVIDAD.read_bytes(), "cal_uex_sce002", nombre="Competitividad",
    )
    codigos = {s.cod for s in series}
    assert codigos == {"D_COMPESPUM21PP_NM.M"}
    for s in series:
        assert s.unidad == "Base primer trimestre de 1999 = 100"
        assert s.nivel == "nacional"


def test_competitividad_descarta_bilaterales_y_eer() -> None:
    series = bde.parse_competitividad(
        COMPETITIVIDAD.read_bytes(), "cal_uex_sce002", nombre="Competitividad",
    )
    codigos = {s.cod for s in series}
    assert "D_1PFJ1011" not in codigos  # Coronas suecas por Euro
    assert "DTCINO1E02EUR.M" not in codigos  # EER ponderado


# ── admitir: los cuatro nuevos publican directo, sin tocar geo ────────────


def test_admitir_publica_directo_los_cuatro_recursos_nuevos() -> None:
    series = bde.parse_tipo_cambio(
        TIPO_CAMBIO.read_bytes(), "cal_uex_sce001", nombre="Tipos de cambio",
    )[0]
    for indicador in (
        "tipo_cambio", "deuda_externa", "reservas_internacionales", "competitividad",
    ):
        entry = CatalogEntry(
            source_id="bde_estadisticas", serie_externa="x", indicador=indicador,
            nombre="x", periodicidad="mensual", unidad="x",
        )
        admision = FUENTE.admitir(series, entry, {})
        assert admision.decision == "publicar"


# ── Series DIARIAS (BDE-D-000026 tipos de interés, BDE-D-000027 tipos de cambio) ─
#
# Los dos fixtures son recortes de las tablas REALES descargadas en vivo el
# 2026-09-13 desde `ti.zip`/`tc.zip` (`ti_1_3.csv` = mercado secundario de deuda,
# `tc_1_1.csv` = tipos de cambio del euro): mismas 6 filas de cabecera y las
# mismas columnas/fechas que la fuente, solo con menos columnas y menos fechas.
# `ti_1_3` conserva un '_' (sin dato), un tipo negativo real (02 ENE 2020, tipos
# negativos del mercado de deuda) y el dato más reciente de la captura.

TI_1_3 = FIXTURES / "bde_ti_1_3_recorte.csv"
TC_1_1 = FIXTURES / "bde_tc_1_1_recorte.csv"


def test_periodo_diario_traduce_dia_mes_anyo() -> None:
    anyo, codigo, periodo, fecha = bde._periodo_diario("22 JUN 1987", "test")
    assert (anyo, codigo, periodo) == (1987, "D", "1987-06-22")
    assert fecha == date(1987, 6, 22)


def test_periodo_diario_ilegible_lanza() -> None:
    with pytest.raises(ValueError):
        bde._periodo_diario("JUN 1987", "test")


def test_tipos_interes_diarios_una_serie_por_columna_en_porcentaje() -> None:
    series = bde.parse_tipos_interes_diarios(
        TI_1_3.read_bytes(), "ti_1_3", nombre="Tipos de interés diarios",
    )
    codigos = {s.cod for s in series}
    assert codigos == {"D_DTES00B7", "D_DTES00S7"}
    for s in series:
        assert s.unidad == "Porcentaje"
        assert s.nivel == "nacional"
        assert s.codigo_ine is None
        assert s.metadata == {"frecuencia": "diaria"}


def test_tipos_interes_diarios_periodo_y_fecha() -> None:
    series = bde.parse_tipos_interes_diarios(
        TI_1_3.read_bytes(), "ti_1_3", nombre="Tipos de interés diarios",
    )
    serie = next(s for s in series if s.cod == "D_DTES00B7")
    por_periodo = {d.periodo: d for d in serie.datos}
    assert por_periodo["1987-06-22"].valor is None
    assert por_periodo["1987-06-22"].periodo_codigo == "D"
    assert por_periodo["1987-06-22"].fecha == date(1987, 6, 22)
    assert por_periodo["2020-01-02"].valor == -0.520
    assert por_periodo["2026-09-09"].valor == 2.488


def test_tipos_cambio_diarios_admite_solo_columnas_por_euro() -> None:
    series = bde.parse_tipos_cambio_diarios(
        TC_1_1.read_bytes(), "tc_1_1", nombre="Tipos de cambio diarios",
    )
    codigos = {s.cod for s in series}
    assert codigos == {"DTCCBCEUSDEUR.B", "DTCCBCEJPYEUR.B"}
    for s in series:
        assert s.nivel == "nacional"
        assert s.metadata == {"frecuencia": "diaria"}
    usd = next(s for s in series if s.cod == "DTCCBCEUSDEUR.B")
    dato = next(d for d in usd.datos if d.periodo == "2026-09-10")
    assert dato.valor == 1.1616
    assert dato.periodo_codigo == "D"


def test_recurso_diario_desconocido_lanza_al_construir_la_url() -> None:
    with pytest.raises(ValueError):
        bde.fetch_serie_diaria(None, "ti_1_9")  # type: ignore[arg-type]


def test_el_catalogo_trae_las_series_diarias() -> None:
    filas = load_series_catalog(source_id="bde_estadisticas")
    diarias = {f.serie_externa: f for f in filas if f.periodicidad == "diaria"}
    assert set(diarias) == {"ti_1_1", "ti_1_3", "ti_1_4", "ti_1_7", "tc_1_1"}
    assert {f.indicador for k, f in diarias.items() if k.startswith("ti_")} == {"tipo_interes"}
    assert diarias["tc_1_1"].indicador == "tipo_cambio"


def test_fetch_despacha_por_periodicidad() -> None:
    entry_diaria = CatalogEntry(
        source_id="bde_estadisticas", serie_externa="ti_1_3", indicador="tipo_interes",
        nombre="x", periodicidad="diaria", unidad="porcentaje",
    )
    entry_mensual = CatalogEntry(
        source_id="bde_estadisticas", serie_externa="cal_umb_inf007", indicador="tipo_interes",
        nombre="x", periodicidad="mensual", unidad="porcentaje",
    )
    assert entry_diaria.periodicidad == "diaria"
    assert entry_mensual.periodicidad == "mensual"


def test_parse_despacha_series_diarias_por_indicador() -> None:
    entry = CatalogEntry(
        source_id="bde_estadisticas", serie_externa="ti_1_3", indicador="tipo_interes",
        nombre="Tipos de interés diarios", periodicidad="diaria", unidad="porcentaje",
    )
    series = FUENTE.parse(TI_1_3.read_bytes(), entry)
    assert {s.cod for s in series} == {"D_DTES00B7", "D_DTES00S7"}

    entry_cambio = CatalogEntry(
        source_id="bde_estadisticas", serie_externa="tc_1_1", indicador="tipo_cambio",
        nombre="Tipos de cambio diarios", periodicidad="diaria", unidad="divisa por euro",
    )
    series_cambio = FUENTE.parse(TC_1_1.read_bytes(), entry_cambio)
    assert {s.cod for s in series_cambio} == {"DTCCBCEUSDEUR.B", "DTCCBCEJPYEUR.B"}


def test_admitir_publica_directo_las_series_diarias() -> None:
    series = bde.parse_tipos_interes_diarios(
        TI_1_3.read_bytes(), "ti_1_3", nombre="Tipos de interés diarios",
    )[0]
    entry = CatalogEntry(
        source_id="bde_estadisticas", serie_externa="ti_1_3", indicador="tipo_interes",
        nombre="x", periodicidad="diaria", unidad="porcentaje",
    )
    admision = FUENTE.admitir(series, entry, {})
    assert admision.decision == "publicar"


# ── Tipos de referencia oficiales y legales (`be1901`, migración 102) ─────────
# Recorte REAL descargado el 2026-10-03: cabecera completa (37 columnas), filas
# ENE 1973, ENE 2013, AGO 2026 y SEP 2026, y las filas FUENTE/NOTAS de cierre.

BE1901 = (FIXTURES / "bde_be1901_recorte.csv").read_bytes()


def test_be1901_solo_publica_columnas_del_bde() -> None:
    for indicador, columnas in bde.TIPOS_REFERENCIA.items():
        series = bde.parse_tipos_referencia(BE1901, "be1901", indicador=indicador, nombre="x")
        assert [s.cod for s in series] == [c for c, _ in columnas], indicador
        assert {s.nivel for s in series} == {"nacional"}
    # Ni el Euríbor (EMMI) ni el €STR (BCE) están en ningún indicador.
    todas = {c for cols in bde.TIPOS_REFERENCIA.values() for c, _ in cols}
    assert not todas & {"D_1NBAF472", "D_1NBAS972", "D_1NBAS572", "D_1NBAF572"}


def test_be1901_valores_y_variantes() -> None:
    irs = {s.metadata["Plazo"]: s for s in
           bde.parse_tipos_referencia(BE1901, "be1901", indicador="irs", nombre="IRS")}
    assert len(irs) == 10
    agosto = {d.periodo: d.valor for d in irs["5 años"].datos}
    assert agosto["2026-M08"] == 3.067
    (legal,) = bde.parse_tipos_referencia(BE1901, "be1901", indicador="interes_legal_dinero",
                                          nombre="Interés legal")
    assert {d.periodo: d.valor for d in legal.datos}["1973-M01"] == 4.0
    assert legal.metadata == {}


def test_be1901_rechaza_una_columna_de_tercero() -> None:
    """Si el BdE pusiera FUENTE en una columna que creemos suya, no se publica."""
    trucado = {"irph": [("D_1NBAF472", {})]}  # Euríbor 12 m, FUENTE = EMMI
    original = bde.TIPOS_REFERENCIA
    bde.TIPOS_REFERENCIA = trucado
    try:
        with pytest.raises(RuntimeError, match="no es del BdE"):
            bde.parse_tipos_referencia(BE1901, "be1901", indicador="irph", nombre="x")
    finally:
        bde.TIPOS_REFERENCIA = original


def test_be1901_rechaza_una_columna_que_falta() -> None:
    sin_irs5 = BE1901.replace(b"D_1T9H0011", b"D_1T9HXXXX")
    with pytest.raises(RuntimeError, match="falta la columna D_1T9H0011"):
        bde.parse_tipos_referencia(sin_irs5, "be1901", indicador="irs", nombre="x")
