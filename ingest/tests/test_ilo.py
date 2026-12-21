from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest.sources import ilo

FIXTURE = Path(__file__).parent / "fixtures" / "ilo_une_recorte.csv"
SE = "UNE_DEA1_SEX_AGE_RT_Q:sex=T:age=YGE15"


def test_dividir_serie_externa() -> None:
    assert ilo.dividir_serie_externa(SE) == (
        "UNE_DEA1_SEX_AGE_RT_Q", {"sex": "T", "age": "YGE15"})
    assert ilo.dividir_serie_externa("EAR_INEE_CUR_NB_A:cur=LCU")[1] == {"cur": "LCU"}
    with pytest.raises(ValueError):
        ilo.dividir_serie_externa("X:foo=1")


def test_parse_filtra_la_rebanada_y_traduce_el_trimestre() -> None:
    series = {s.cod: s for s in ilo.parse_datos(FIXTURE.read_bytes(), SE, unidad="%")}
    assert set(series) == {f"{SE}.ESP", f"{SE}.DEU"}
    esp = series[f"{SE}.ESP"]
    assert esp.nivel == "pais" and esp.codigo_ine == "ESP"
    assert [d.periodo for d in esp.datos] == ["2026-T1", "2026-T2"]
    assert esp.datos[-1].periodo_codigo == "T2" and esp.datos[-1].anyo == 2026
    assert esp.datos[-1].valor == pytest.approx(10.064)


def test_jovenes_y_mujeres_no_se_mezclan_con_el_total() -> None:
    jov = ilo.parse_datos(FIXTURE.read_bytes(), "UNE_DEA1_SEX_AGE_RT_Q:sex=T:age=Y15-24")
    esp = next(s for s in jov if s.codigo_ine == "ESP")
    assert esp.datos[-1].valor == pytest.approx(23.959)
    muj = ilo.parse_datos(FIXTURE.read_bytes(), "UNE_DEA1_SEX_AGE_RT_Q:sex=F:age=YGE15")
    assert next(s for s in muj if s.codigo_ine == "ESP").datos[-1].valor == pytest.approx(11.396)


def test_salario_anual() -> None:
    csv = (
        b'"ref_area","source","indicator","classif1","time","obs_value"\n'
        b'"ESP","FX:1","EAR_INEE_CUR_NB","CUR_TYPE_LCU","2024",1184\n'
        b'"ESP","FX:1","EAR_INEE_CUR_NB","CUR_TYPE_USD","2024",1280\n'
    )
    (s,) = ilo.parse_datos(csv, "EAR_INEE_CUR_NB_A:cur=LCU")
    d0 = s.datos[0]
    assert (d0.periodo, d0.periodo_codigo, d0.valor) == ("2024", "A", 1184.0)
