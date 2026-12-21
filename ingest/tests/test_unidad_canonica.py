"""Tests del invariante de unidad del catálogo de series.

Dos series de la misma CELDA `(indicador, dimensiones)` deben publicarse en la
misma unidad: es lo que sostiene los agregados (`agregar()` suma extensivos y
promedia intensivos). Si llegan en escalas distintas, el resultado no significa
nada y el frontend no tiene forma de detectarlo.

Desde la migración 084 el invariante es por celda y no por indicador: el PIB se
publica a propósito en varias monedas y bases de precios bajo un solo código.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from datamaps_ingest.pipeline import (
    CatalogEntry,
    conflictos_de_unidad,
    load_series_catalog,
)

CABECERA = (
    "source_id,serie_externa,tipo,indicador,nombre,periodicidad,"
    "unidad,nivel_filtro,unidad_canonica,factor_canonico,notes\n"
)


def _entry(indicador: str, unidad: str, canonica: str = "", factor: float = 1.0) -> CatalogEntry:
    return CatalogEntry(
        source_id="s", serie_externa=f"{indicador}-{unidad}", indicador=indicador,
        nombre="n", periodicidad="anual", unidad=unidad,
        unidad_canonica=canonica, factor_canonico=factor,
    )


def test_unidad_publicada_prefiere_la_canonica() -> None:
    assert _entry("poblacion", "millones", "personas", 1e6).unidad_publicada == "personas"
    assert _entry("poblacion", "personas").unidad_publicada == "personas"


def test_detecta_conflicto_entre_fuentes() -> None:
    rows = [_entry("poblacion", "personas"), _entry("poblacion", "millones de personas")]
    assert conflictos_de_unidad(rows) == {
        ("poblacion", ""): {"personas", "millones de personas"}
    }


def test_la_conversion_resuelve_el_conflicto() -> None:
    """Es justo el caso FMI (millones) vs INE (personas)."""
    rows = [
        _entry("poblacion", "personas"),
        _entry("poblacion", "millones de personas", canonica="personas", factor=1e6),
    ]
    assert conflictos_de_unidad(rows) == {}


def test_sin_conflicto_no_reporta_nada() -> None:
    rows = [_entry("pib", "US$"), _entry("poblacion", "personas")]
    assert conflictos_de_unidad(rows) == {}


def test_indicadores_distintos_no_colisionan() -> None:
    rows = [_entry("pib", "US$"), _entry("pib_ppp", "int$")]
    assert conflictos_de_unidad(rows) == {}


# ── Validación al cargar el catálogo ──────────────────────────────────────────


def test_factor_negativo_o_cero_se_rechaza(tmp_path: Path) -> None:
    csv = tmp_path / "c.csv"
    csv.write_text(CABECERA + "f,X1,,pib,PIB,anual,US$,,US$,0,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="factor_canonico debe ser > 0"):
        load_series_catalog(csv)


def test_factor_sin_unidad_canonica_se_rechaza(tmp_path: Path) -> None:
    """Convertir sin declarar la unidad destino deja el dato sin significado."""
    csv = tmp_path / "c.csv"
    csv.write_text(CABECERA + "f,X1,,poblacion,Pob,anual,millones,,,1000000,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="sin `unidad_canonica`"):
        load_series_catalog(csv)


def test_factor_ausente_es_uno(tmp_path: Path) -> None:
    csv = tmp_path / "c.csv"
    csv.write_text(
        "source_id,serie_externa,indicador,nombre,periodicidad,unidad\n"
        "f,X1,pib,PIB,anual,US$\n",
        encoding="utf-8",
    )
    assert load_series_catalog(csv)[0].factor_canonico == 1.0


# ── Catálogo real ─────────────────────────────────────────────────────────────


def test_poblacion_del_fmi_se_convierte_a_personas() -> None:
    """La unidad canónica es personas (INE). El DataMapper servía la población del
    WEO en millones (factor 1e6); la API SDMX, por la que entra desde la 095, la sirve
    ya en personas, así que el factor es 1 y la unidad publicada no cambia."""
    lp = next(
        r for r in load_series_catalog(source_id="imf_weo_2026_10")
        if r.serie_externa == "LP"
    )
    assert lp.factor_canonico == 1
    assert lp.unidad_publicada == "personas"


def test_totales_del_weo_por_sdmx_se_bajan_a_millones() -> None:
    """SDMX da el PIB en dólares (SCALE=9 es solo presentación): ×1e-6 a M US$."""
    por_codigo = {r.serie_externa: r for r in load_series_catalog(source_id="imf_weo_2026_10")}
    for codigo in ("NGDPD", "PPPGDP", "BCA"):
        assert por_codigo[codigo].factor_canonico == 1e-6, codigo
        assert por_codigo[codigo].unidad_publicada.startswith("M "), codigo


def test_poblacion_ya_no_tiene_conflicto_en_el_catalogo_real() -> None:
    assert not [c for c in conflictos_de_unidad(load_series_catalog()) if c[0] == "poblacion"]


# ── El invariante pasa a ser por CELDA, no por indicador (migración 084) ──────


def test_mismo_indicador_con_dimensiones_distintas_no_es_conflicto() -> None:
    """El PIB se publica a propósito en varias monedas bajo un solo código.

    Antes de la 084 esto habría sido un conflicto y habría obligado a acuñar
    `pib_eur`. Ahora son dos celdas distintas del mismo indicador, y cada una
    tiene su unidad: es exactamente lo que el modelo quiere permitir.
    """
    rows = [
        replace(_entry("pib", "M US$"), dimensiones="conversion=mercado;moneda=USD"),
        replace(_entry("pib", "M€"), dimensiones="conversion=ninguna;moneda=EUR"),
    ]
    assert conflictos_de_unidad(rows) == {}


def test_misma_celda_con_dos_unidades_sigue_siendo_conflicto() -> None:
    """Dos series intercambiables en escalas distintas: `preferencia_dato`
    elegiría entre ellas sin avisar. Es el bug de ×1000 que hay que impedir."""
    rows = [
        replace(_entry("pib", "M US$"), dimensiones="conversion=mercado;moneda=USD"),
        replace(_entry("pib", "miles de millones US$"),
                dimensiones="conversion=mercado;moneda=USD"),
    ]
    assert conflictos_de_unidad(rows) == {
        ("pib", "conversion=mercado;moneda=USD"): {"M US$", "miles de millones US$"}
    }


def test_clave_de_dimensiones_es_estable_ante_el_orden() -> None:
    a = replace(_entry("pib", "M US$"), dimensiones="moneda=USD;conversion=mercado")
    b = replace(_entry("pib", "M US$"), dimensiones="conversion=mercado;moneda=USD")
    assert a.clave_dimensiones == b.clave_dimensiones == "conversion=mercado;moneda=USD"
    assert a.dims == {"conversion": "mercado", "moneda": "USD"}


def test_dimensiones_mal_formadas_se_rechazan_al_cargar(tmp_path) -> None:
    csv_malo = tmp_path / "c.csv"
    csv_malo.write_text(
        "source_id,serie_externa,indicador,nombre,periodicidad,unidad,dimensiones\n"
        "s,x,pib,n,anual,M US$,moneda\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="dimensiones` mal formado"):
        load_series_catalog(csv_malo)


def test_el_catalogo_real_no_tiene_conflictos_por_celda() -> None:
    assert conflictos_de_unidad(load_series_catalog()) == {}


def test_todas_las_series_de_pib_declaran_su_expresion() -> None:
    """Sin `dimensiones` en el catálogo, la próxima carga las borraría.

    La migración 086 etiqueta lo que ya está en la BD; el catálogo tiene que
    decir lo mismo o `_upsert_serie` escribiría `{}` en el siguiente `ingest`.
    """
    pib = [r for r in load_series_catalog() if r.indicador.startswith("pib")]
    assert all(r.dims for r in pib), [r.serie_externa for r in pib if not r.dims]
    # Un solo código desde la 137: el índice de volumen es `pib` con
    # `normalizacion=indice`. No es un nivel monetario, así que no cuenta aquí.
    assert {r.indicador for r in pib} == {"pib"}
    # El recuento es el de las ediciones VIGENTES: el WEO de abril (histórico desde la
    # 139) repite las series del de octubre (`test_ediciones_del_weo_publican_lo_mismo`).
    absolutas = [r for r in pib if r.dims.get("normalizacion") != "indice"
                 and r.source_id != "imf_weo_2026_04"]
    # 18 celdas del cubo, servidas por 24 series: cuatro celdas tienen dos
    # proveedores (el FMI de titular y el Banco Mundial de alternativa), el PIB
    # en euros corrientes lo sirve Eurostat a nivel regional y a nivel país
    # (`nama_10_gdp`, 094), la celda 17 es su expresión TRIMESTRAL
    # (`namq_10_gdp`, `frecuencia=trimestral`) y la 18 el PIB real por estado de
    # EE. UU. en dólares encadenados de 2017 (BEA, 140). El nominal del BEA cae en
    # la celda del PIB en dólares corrientes del WDI, a otro nivel (`adm1`).
    celdas = {r.clave_dimensiones for r in absolutas}
    assert len(celdas) == 18, sorted(celdas)
    assert len(absolutas) == 24, [r.serie_externa for r in absolutas]
    trimestrales = [r.serie_externa for r in absolutas if r.dims.get("frecuencia")]
    assert trimestrales == ["namq_10_gdp:na_item=B1GQ:s_adj=NSA:unit=CP_MEUR"]
    # Los cinco años base que hacen que la dimensión no sea de adorno.
    bases = {r.dims.get("anyo_base") for r in absolutas if "anyo_base" in r.dims}
    assert bases == {"2011", "2015", "2017", "2021", "por_pais"}, bases


def test_maddison_se_publica_en_dolares_internacionales() -> None:
    """Su unidad decía «US$ de 2011 (PPA)», pero la conversión ES por PPA: el
    validador de la 084 rechaza `ppa` + `USD` y hace bien."""
    # Por `serie_externa` y no por indicador: desde la 088 las dos son `pib`.
    mad = {r.serie_externa: r for r in load_series_catalog(source_id="ggdc_mpd_2023")}
    assert mad["gdppc"].unidad_publicada == "int$ de 2011"
    assert mad["gdp"].unidad_publicada == "M int$ de 2011"
    assert mad["gdp"].dims["moneda"] == "int$"
