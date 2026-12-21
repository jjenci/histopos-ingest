"""Tests del reparto por area (143): exclusividad de solapes, pesos y catalogo.

Sin BD: la parte con geometria (medir areas) es SQL y se prueba en el e2e contra la BD
dev; aqui va la aritmetica que decide cuanto de cada pais actual va a cada polity.
Los numeros de España 1500 son los medidos (CGAZ + OHM) redondeados.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from datamaps_ingest import hist_reparto as hr
from datamaps_ingest import pipeline
from datamaps_ingest.hist_reparto import (
    FilaReparto,
    SerieRepartida,
    areas_exclusivas,
    derivacion_de,
    lee_series,
    pesos_de,
)

# ── Exclusividad ──────────────────────────────────────────────────────────────


def test_imperio_y_constituyente_el_pequeno_se_queda_el_solape():
    """El imperio (100 km2 en el pais 1) contiene a su provincia (30): el imperio se
    queda 70 y la provincia 30; la suma vuelve a ser el area pintada, no 130."""
    areas = {("imperio", 1): 100.0, ("provincia", 1): 30.0}
    solapes = [("imperio", "provincia", 1, 30.0)]
    excl = areas_exclusivas(areas, solapes, {"imperio", "provincia"})
    assert excl == {("imperio", 1): 70.0, ("provincia", 1): 30.0}
    r = pesos_de(excl, areas, {"imperio": 10, "provincia": 11}, {1: 100.0})
    assert sum(p.peso_origen for p in r.pesos) <= 1
    por_destino = {p.destino: p for p in r.pesos}
    assert por_destino[10].peso_origen == 0.7
    assert por_destino[11].peso_origen == 0.3
    assert por_destino[10].solape_km2 == 30.0
    assert por_destino[11].solape_km2 == 0.0


def test_el_solape_solo_cuenta_si_las_dos_coexisten_ese_anio():
    areas = {("imperio", 1): 100.0, ("provincia", 1): 30.0}
    solapes = [("imperio", "provincia", 1, 30.0)]
    assert areas_exclusivas(areas, solapes, {"imperio"}) == {("imperio", 1): 100.0}


def test_mas_pequena_es_por_area_total_en_todos_los_paises_y_empate_por_id():
    # "a" es mas pequeña en el pais 1 pero mas grande en total: pierde ella.
    areas = {("a", 1): 50.0, ("a", 2): 500.0, ("b", 1): 80.0}
    excl = areas_exclusivas(areas, [("a", "b", 1, 40.0)], {"a", "b"})
    assert excl[("a", 1)] == 10.0 and excl[("b", 1)] == 80.0
    # Empate exacto: gana (se queda el solape) el shape_id menor.
    areas = {("x", 1): 50.0, ("y", 1): 50.0}
    excl = areas_exclusivas(areas, [("x", "y", 1, 20.0)], {"x", "y"})
    assert excl == {("x", 1): 50.0, ("y", 1): 30.0}


def test_tres_lindes_anidadas_suman_como_mucho_el_pais():
    """Imperio ⊃ reino ⊃ ducado, todo en un pais de 1000 km2. El imperio pierde lo del
    reino y lo del ducado (que esta dentro del reino: lo pierde dos veces y se acota en
    0 si hiciera falta); el reino pierde lo del ducado. Σ <= area de la union."""
    areas = {("imperio", 1): 1000.0, ("reino", 1): 400.0, ("ducado", 1): 100.0}
    solapes = [("imperio", "reino", 1, 400.0), ("imperio", "ducado", 1, 100.0),
               ("ducado", "reino", 1, 100.0)]
    excl = areas_exclusivas(areas, solapes, {"imperio", "reino", "ducado"})
    assert excl == {("imperio", 1): 500.0, ("reino", 1): 300.0, ("ducado", 1): 100.0}
    r = pesos_de(excl, areas, {"imperio": 1, "reino": 2, "ducado": 3}, {1: 1000.0})
    assert sum(p.peso_origen for p in r.pesos) == pytest.approx(0.9)
    assert not r.corregidos


def test_triple_solape_se_acota_en_cero():
    # La grande queda cubierta dos veces por dos pequeñas que se solapan entre si.
    areas = {("g", 1): 10.0, ("p1", 1): 8.0, ("p2", 1): 9.0}
    solapes = [("g", "p1", 1, 8.0), ("g", "p2", 1, 9.0), ("p1", "p2", 1, 7.0)]
    excl = areas_exclusivas(areas, solapes, {"g", "p1", "p2"})
    assert excl[("g", 1)] == 0.0
    assert sum(excl.values()) <= 10.0


# ── Pesos ─────────────────────────────────────────────────────────────────────

ESP, PRT = 281531, 281539
ESPANA, NAVARRA, PORTUGAL = 281531, 282565, 282113


def test_espana_1500_sintetico():
    """ESP (505.000 km2 de tierra): España 492.000, Navarra 10.700, Reino de Portugal 700
    (Olivenza y alrededores). Portugal tiene ademas 89.000 km2 en PRT."""
    areas = {("s_espana", ESP): 492_000.0, ("s_navarra", ESP): 10_700.0,
             ("s_portugal", ESP): 700.0, ("s_portugal", PRT): 89_000.0}
    destino = {"s_espana": ESPANA, "s_navarra": NAVARRA, "s_portugal": PORTUGAL}
    excl = areas_exclusivas(areas, [], set(destino))
    r = pesos_de(excl, areas, destino, {ESP: 505_000.0, PRT: 89_100.0})
    de_esp = {p.destino: p.peso_origen for p in r.pesos if p.origen == ESP}
    assert de_esp[ESPANA] == pytest.approx(0.974257, abs=1e-6)
    assert de_esp[NAVARRA] == pytest.approx(0.021188, abs=1e-6)
    assert de_esp[PORTUGAL] == pytest.approx(0.001386, abs=1e-6)
    assert sum(de_esp.values()) <= 1
    # peso_destino: que parte de la polity cae en cada pais (Portugal casi todo en PRT).
    pd = {(p.origen, p.destino): p.peso_destino for p in r.pesos}
    assert pd[(ESP, ESPANA)] == 1.0
    assert pd[(ESP, PORTUGAL)] + pd[(PRT, PORTUGAL)] == pytest.approx(1.0, abs=1e-6)
    assert pd[(ESP, PORTUGAL)] == pytest.approx(700 / 89_700, abs=1e-6)


def test_varias_lindes_de_la_misma_polity_se_suman():
    areas = {("a", 1): 30.0, ("b", 1): 20.0}
    r = pesos_de(areas, areas, {"a": 5, "b": 5}, {1: 100.0})
    assert len(r.pesos) == 1
    assert r.pesos[0].peso_origen == 0.5 and r.pesos[0].n_lindes == 2


def test_linde_sin_entidad_se_cuenta_y_se_salta():
    areas = {("a", 1): 30.0, ("huerfana", 1): 20.0}
    r = pesos_de(areas, areas, {"a": 5, "huerfana": None}, {1: 100.0})
    assert [p.destino for p in r.pesos] == [5]
    assert r.sin_entidad == {"huerfana"}


def test_suma_que_pasa_de_uno_por_redondeo_se_normaliza():
    """Areas medidas por separado pueden sumar algo mas que el pais (simplificacion,
    MakeValid). Por encima de la tolerancia se normaliza y se anota; Σ queda <= 1."""
    areas = {("a", 1): 60.0, ("b", 1): 40.05}
    r = pesos_de(areas, areas, {"a": 1, "b": 2}, {1: 100.0})
    assert r.corregidos and r.corregidos[0][0] == 1
    assert r.corregidos[0][1] == pytest.approx(1.0005)
    assert sum(p.peso_origen for p in r.pesos) <= 1
    assert all(0 <= p.peso_origen <= 1 for p in r.pesos)


def test_dentro_de_la_tolerancia_no_se_toca():
    areas = {("a", 1): 60.0, ("b", 1): 40.00004}
    r = pesos_de(areas, areas, {"a": 1, "b": 2}, {1: 100.0})
    assert not r.corregidos


def test_peso_que_redondea_a_cero_no_se_escribe():
    areas = {("ciudad", 1): 0.02}
    r = pesos_de(areas, areas, {"ciudad": 9}, {1: 17_000_000.0})
    assert r.pesos == [] and r.nulos == 1


def test_pais_sin_area_no_se_reparte():
    r = pesos_de({("a", 1): 5.0}, {("a", 1): 5.0}, {"a": 9}, {})
    assert r.pesos == [] and r.sin_pais == 1


# ── Catalogo y derivacion ─────────────────────────────────────────────────────


def test_el_csv_del_repo_se_lee_y_solo_reparte_extensivas():
    filas = lee_series()
    assert {f.serie_externa for f in filas} >= {"reparto.pop", "reparto.gdp", "reparto.gdppc"}
    for f in filas:
        # Lo que se reparte es extensivo; el per capita es un cociente, no un reparto.
        if f.metodo == "cociente":
            assert f.dims_origen.get("normalizacion") == "per_capita", f
        else:
            assert f.dims_origen.get("normalizacion") == "total", f
        assert "referencia" not in f.dims_origen
        assert f.dimensiones_destino.endswith(";referencia=epoca")
    pop = next(f for f in filas if f.serie_externa == "reparto.pop")
    assert pop.dims_origen == {"normalizacion": "total", "metodo": "estimacion_historica"}


def test_csv_con_serie_repetida_falla(tmp_path: Path):
    ruta = tmp_path / "r.csv"
    ruta.write_text("source_id,indicador,dimensiones_origen,serie_externa,nombre,notes\n"
                    "s,poblacion,normalizacion=total,reparto.x,X,\n"
                    "s,pib,normalizacion=total,reparto.x,Y,\n", encoding="utf-8")
    with pytest.raises(hr.RepartoError):
        lee_series(ruta)


def test_la_derivacion_cumple_el_check_de_la_143():
    """Las claves que exige la rama `repartido` de fuente_serie_derivacion_check."""
    fila = FilaReparto("ggdc_mpd_2023", "poblacion",
                       "normalizacion=total;metodo=estimacion_historica", "reparto.pop", "P")
    d = derivacion_de(fila)
    assert d["operacion"] == "reparto"
    assert isinstance(d["origen"], dict)
    assert isinstance(d["metodos"], list) and d["metodos"] == ["area"]
    assert "formula" in d
    assert d["origen"]["dimensiones"] == {"normalizacion": "total",
                                          "metodo": "estimacion_historica"}
    # Y la migracion de verdad pide exactamente esas claves.
    sql = _migracion_143()
    rama = sql[sql.index("calculo = 'repartido'"):]
    for clave in ("'operacion' = 'reparto'", "'origen') = 'object'", "'metodos') = 'array'",
                  "? 'formula'"):
        assert clave in rama


def test_la_serie_repartida_cumple_el_protocolo_y_declara_su_calculo():
    s = SerieRepartida(cod="reparto.pop", nombre="P", unidad="personas",
                       derivacion=derivacion_de(lee_series()[0]))
    assert isinstance(s, pipeline.Serie)
    assert s.calculo == "repartido" and s.nivel == "pais" and s.datos == []


def test_la_clausula_de_conflicto_es_la_del_pipeline():
    conflicto = hr._CONFLICTO_OBS.lstrip()
    assert conflicto.startswith("ON CONFLICT (serie_id, nivel, codigo_ine, periodo)")
    assert "IS DISTINCT FROM" in hr._CONFLICTO_OBS


def _migracion_143() -> str:
    for base in (Path("/db/migrations"), Path(__file__).resolve().parents[2] / "db/migrations"):
        for f in sorted(base.glob("143_*.up.sql")) if base.is_dir() else []:
            return f.read_text(encoding="utf-8")
    pytest.skip("no se encuentra la migracion 143")
    return ""


def _ultima_semilla_hist_reparto() -> str:
    """Los params de hist-reparto de la ULTIMA migracion que los siembra o los cambia
    (143: INSERT; 149: UPDATE ... WHERE clave = 'hist-reparto')."""
    for base in (Path("/db/migrations"), Path(__file__).resolve().parents[2] / "db/migrations"):
        if not base.is_dir():
            continue
        ultima = ""
        for f in sorted(base.glob("*.up.sql")):
            sql = f.read_text(encoding="utf-8")
            for bloque in re.split(r"(?=INSERT INTO ops\.comando|UPDATE ops\.comando)", sql)[1:]:
                bloque = bloque.split(";", 1)[0]
                if "'hist-reparto'" in bloque and '"nombre":' in bloque:
                    ultima = bloque
        if ultima:
            return ultima
    pytest.skip("no se encuentran las migraciones")
    return ""


def test_la_semilla_declara_los_mismos_params_que_el_worker():
    from datamaps_ingest.worker import COMANDOS

    semilla = _ultima_semilla_hist_reparto()
    assert "UPDATE ops.comando" in semilla  # la de la 149, no la de la 143
    nombres = set(re.findall(r'"nombre":"([a-z_]+)"', semilla))
    assert nombres == set(COMANDOS["hist-reparto"].params)
    assert "metodo" in nombres
