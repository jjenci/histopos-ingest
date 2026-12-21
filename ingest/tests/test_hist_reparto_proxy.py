"""Tests del reparto por proxy (149): catalogo, validacion, pesos, licencias y cociente.

Sin BD. La parte en BD (pesos proxy escritos, series materializadas, idempotencia y
dry-run) va en `test_hist_reparto_pg.py`, que solo corre con DATAMAPS_TEST_DSN.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from datamaps_ingest import hist_reparto as hr
from datamaps_ingest.hist_reparto import (
    FilaReparto,
    Peso,
    combina_flags,
    completa_piezas,
    elige_periodo,
    lee_proxies,
    lee_series,
    masas_proxy,
    parse_periodo,
    pesos_proxy,
    valida_catalogo,
    valida_estructura,
)

CAB_SERIES = ("source_id,indicador,dimensiones_origen,serie_externa,nombre,metodo,"
              "proxy_serie,cociente,factor,notes\n")
CAB_PROXIES = "clave,rotulo,source_id,indicador,dimensiones,nivel,paises,periodo,notes\n"
PROXY_OK = ("pob,población de 2014 (Eurostat),eurostat_dissemination,poblacion,"
            "normalizacion=total,provincia,ESP,fijo:2014,\n")
POP = ("ggdc_mpd_2023,poblacion,normalizacion=total;metodo=estimacion_historica,"
       "reparto.pop,P,proxy,pob,,,\n")
GDP = ("ggdc_mpd_2023,pib,normalizacion=total;conversion=ppa;precios=constantes;"
       "anyo_base=2011;moneda=int$,reparto.gdp,G,proxy,pob,,,\n")
GDPPC = ("ggdc_mpd_2023,pib,normalizacion=per_capita;conversion=ppa;precios=constantes;"
         "anyo_base=2011;moneda=int$,reparto.gdppc,PC,cociente,,reparto.gdp/reparto.pop,1000000,\n")


def _csvs(tmp_path: Path, series: str, proxies: str = PROXY_OK) -> tuple[Path, Path]:
    s = tmp_path / "series.csv"
    p = tmp_path / "proxies.csv"
    s.write_text(CAB_SERIES + series, encoding="utf-8")
    p.write_text(CAB_PROXIES + proxies, encoding="utf-8")
    return s, p


# ── Catalogo ──────────────────────────────────────────────────────────────────


def test_el_catalogo_del_repo_sale_limpio():
    errores, avisos = valida_catalogo()
    assert errores == []
    assert avisos == []


def test_las_filas_del_repo_declaran_metodo_y_proxy():
    filas = {f.serie_externa: f for f in lee_series()}
    proxies = lee_proxies()
    for k in ("reparto.pop", "reparto.gdp"):
        assert filas[k].metodo == "proxy"
        assert filas[k].proxy_serie == "pob_eurostat_prov_2014"
    p = proxies["pob_eurostat_prov_2014"]
    assert p.de_piezas and p.nivel == "provincia" and p.paises == ("ESP",)
    assert p.regla == ("fijo", 2014)
    assert "Eurostat" in p.rotulo and "2014" in p.rotulo
    assert p.resumen() == {"clave": "pob_eurostat_prov_2014", "rotulo": p.rotulo,
                           "periodo": "fijo:2014", "source_id": "eurostat_dissemination"}


def test_un_csv_sin_las_columnas_nuevas_sigue_siendo_area(tmp_path: Path):
    ruta = tmp_path / "r.csv"
    ruta.write_text("source_id,indicador,dimensiones_origen,serie_externa,nombre,notes\n"
                    "s,poblacion,normalizacion=total,reparto.x,X,\n", encoding="utf-8")
    (f,) = lee_series(ruta)
    assert (f.metodo, f.proxy_serie, f.cociente, f.factor) == ("area", "", "", None)


def test_el_cociente_se_lee_con_sus_operandos(tmp_path: Path):
    s, p = _csvs(tmp_path, POP + GDP + GDPPC)
    filas = {f.serie_externa: f for f in lee_series(s)}
    pc = filas["reparto.gdppc"]
    assert pc.metodo == "cociente" and pc.operandos == ("reparto.gdp", "reparto.pop")
    assert pc.factor == 1_000_000
    assert valida_estructura(list(filas.values()), lee_proxies(p)) == ([], [])


@pytest.mark.parametrize("regla, esperado", [
    ("cercano:20", ("cercano", 20)), ("cercano:0", ("cercano", 0)),
    ("fijo:2014", ("fijo", 2014)), ("fijo:-500", ("fijo", -500)),
])
def test_periodo_valido(regla, esperado):
    assert parse_periodo(regla) == esperado


@pytest.mark.parametrize("regla", ["", "cercano", "cercano:-1", "cercano:x", "fijo:0",
                                   "mismo:3", "fijo:"])
def test_periodo_invalido(regla):
    with pytest.raises(ValueError):
        parse_periodo(regla)


def _errores(tmp_path: Path, series: str, proxies: str = PROXY_OK) -> list[str]:
    s, p = _csvs(tmp_path, series, proxies)
    return valida_catalogo(s, p)[0]


@pytest.mark.parametrize("series, proxies, trozo", [
    # metodo desconocido
    (POP.replace(",proxy,pob,", ",peso,,"), PROXY_OK, "metodo 'peso' desconocido"),
    # proxy que no existe
    (POP.replace(",pob,", ",nadie,"), PROXY_OK, "'nadie' no esta"),
    # metodo proxy sin proxy
    (POP.replace(",proxy,pob,", ",proxy,,"), PROXY_OK, "sin proxy_serie"),
    # proxy_serie con metodo area
    (POP.replace(",proxy,pob,", ",area,pob,"), PROXY_OK, "solo vale con metodo proxy"),
    # destino intensivo
    (POP.replace("normalizacion=total", "normalizacion=per_capita"), PROXY_OK,
     "solo se reparten extensivas"),
    # proxy intensivo
    (POP, PROXY_OK.replace("normalizacion=total", "normalizacion=per_capita"),
     "tiene que ser extensivo"),
    # periodo mal escrito
    (POP, PROXY_OK.replace("fijo:2014", "2014"), "periodo '2014'"),
    # nivel de piezas desconocido
    (POP, PROXY_OK.replace(",provincia,", ",comarca,"), "nivel 'comarca' desconocido"),
    # provincias fuera de ESP
    (POP, PROXY_OK.replace(",ESP,", ",ESP;PRT,"), "solo cubren ESP"),
    # celda del proxy que no esta en series_catalog.csv
    (POP, PROXY_OK.replace("poblacion,", "poblacion_inventada,"), "no esta en series_catalog"),
    # fuente del proxy que no esta en phase1_spain_sources.csv
    (POP, PROXY_OK.replace("eurostat_dissemination", "fuente_x"), "no esta en phase1_spain"),
    # fuente del proxy que no permite derivar (BCE)
    (POP, PROXY_OK.replace("eurostat_dissemination", "ecb_data_portal"), "no permite derivar"),
    # cociente con un operando que no existe o va despues
    (GDPPC + POP + GDP, PROXY_OK, "no es una fila ANTERIOR"),
    # cociente sin factor
    (POP + GDP + GDPPC.replace(",1000000,", ",,"), PROXY_OK, "factor > 0"),
    # cociente mal escrito
    (POP + GDP + GDPPC.replace("reparto.gdp/reparto.pop", "reparto.gdp"), PROXY_OK,
     "no es numerador/denominador"),
    # cociente de un cociente
    (POP + GDP + GDPPC + GDPPC.replace("reparto.gdppc", "reparto.x")
     .replace("reparto.gdp/reparto.pop", "reparto.gdppc/reparto.pop"), PROXY_OK,
     "es a su vez un cociente"),
    # factor en una fila que no es cociente
    (POP.replace(",,,\n", ",,3,\n"), PROXY_OK, "solo valen con metodo cociente"),
])
def test_cada_regla_tiene_su_error(tmp_path: Path, series, proxies, trozo):
    errores = _errores(tmp_path, series, proxies)
    assert any(trozo in e for e in errores), errores


def test_proxy_copyleft_es_aviso_y_no_error(tmp_path: Path):
    s, p = _csvs(tmp_path, POP, PROXY_OK.replace("eurostat_dissemination", "cnmc_data"))
    errores, avisos = valida_catalogo(s, p)
    assert any("copyleft" in a for a in avisos)
    assert not any("derivar" in e for e in errores)


def test_operandos_con_proxies_distintos_avisan(tmp_path: Path):
    otro = PROXY_OK.replace("pob,", "otro,", 1)
    s, p = _csvs(tmp_path, POP + GDP.replace(",pob,", ",otro,") + GDPPC, PROXY_OK + otro)
    errores, avisos = valida_estructura(lee_series(s), lee_proxies(p))
    assert errores == []
    assert any("mezcla supuestos" in a for a in avisos)


def test_csv_de_proxies_con_clave_repetida_falla(tmp_path: Path):
    _s, p = _csvs(tmp_path, POP, PROXY_OK + PROXY_OK)
    with pytest.raises(hr.RepartoError):
        lee_proxies(p)


def test_fila_operandos():
    f = FilaReparto("s", "pib", "normalizacion=per_capita", "x", "X", metodo="cociente",
                    cociente="a / b", factor=1.0)
    assert f.operandos == ("a", "b")
    assert FilaReparto("s", "pib", "", "x", "X").operandos is None


# ── Pesos por proxy ───────────────────────────────────────────────────────────

ESP, PRT = 281531, 281539
CASTILLA, ARAGON, NAVARRA, PORTUGAL = 900001, 900002, 900003, 900004


def _area(origen, destino, po, pd=1.0, km2=1000.0, solape=0.0):
    return Peso(origen, destino, km2, po, pd, solape, 1)


def _de(r, origen=ESP):
    return {p.destino: p.peso_origen for p, _d in r.filas if p.origen == origen}


def test_castilla_aragon_navarra_1500_con_proxy_5_4_1():
    """Por area 0,70/0,25/0,05; el proxy (5/4/1 por polity) da 0,5/0,4/0,1, y los 6,8 M
    de ESP se reparten 3,4/2,72/0,68 M sin perder ni ganar nadie."""
    area = [_area(ESP, CASTILLA, 0.70), _area(ESP, ARAGON, 0.25), _area(ESP, NAVARRA, 0.05)]
    valores = {CASTILLA: 5.0, ARAGON: 4.0, NAVARRA: 1.0}
    fr = {(ESP, p.destino): {p.destino: p.peso_destino} for p in area}
    r = pesos_proxy(area, masas_proxy(valores, fr), anio_proxy=1510)
    w = _de(r)
    assert w == {CASTILLA: 0.5, ARAGON: 0.4, NAVARRA: 0.1}
    pob = 6_800_000
    assert {d: pob * x for d, x in w.items()} == pytest.approx(
        {CASTILLA: 3_400_000, ARAGON: 2_720_000, NAVARRA: 680_000})
    assert sum(pob * x for x in w.values()) == pytest.approx(pob)
    det = {p.destino: d for p, d in r.filas}
    assert det[CASTILLA]["bloque"] == 1.0 and det[CASTILLA]["anio_proxy"] == 1510
    assert det[CASTILLA]["peso_area"] == 0.70 and det[ARAGON]["masa"] == 4.0
    # peso_destino sigue siendo el de area (la cobertura es territorial).
    assert all(p.peso_destino == 1.0 for p, _d in r.filas)
    assert r.origenes_con_proxy == 1 and not r.negativos


def test_cobertura_parcial_portugal_conserva_su_peso_de_area():
    """Un trozo de Portugal sin proxy: no entra en el bloque y conserva su 0,01; el
    bloque (0,97) se reparte 5/4/1 y la suma sigue en 0,98 (el resto, sin agente)."""
    area = [_area(ESP, CASTILLA, 0.68), _area(ESP, ARAGON, 0.25), _area(ESP, NAVARRA, 0.04),
            _area(ESP, PORTUGAL, 0.01, pd=0.008)]
    masas = {(ESP, CASTILLA): 5.0, (ESP, ARAGON): 4.0, (ESP, NAVARRA): 1.0}
    r = pesos_proxy(area, masas)
    w = _de(r)
    assert PORTUGAL not in w  # lo rellena hist.reparto_peso_de con su peso de area
    assert w == pytest.approx({CASTILLA: 0.485, ARAGON: 0.388, NAVARRA: 0.097})
    assert sum(w.values()) + 0.01 == pytest.approx(0.98)
    assert {d["bloque"] for _p, d in r.filas} == {0.989796}


def test_un_solo_destino_con_proxy_da_exactamente_el_area():
    area = [_area(ESP, CASTILLA, 0.7), _area(ESP, ARAGON, 0.3)]
    r = pesos_proxy(area, {(ESP, CASTILLA): 5.0})
    assert r.filas == [] and r.origenes_sin_bloque == 1


def test_masa_cero_da_peso_cero_y_se_escribe():
    area = [_area(ESP, CASTILLA, 0.6), _area(ESP, ARAGON, 0.3), _area(ESP, NAVARRA, 0.1)]
    r = pesos_proxy(area, {(ESP, CASTILLA): 3.0, (ESP, ARAGON): 1.0, (ESP, NAVARRA): 0.0})
    assert _de(r) == {CASTILLA: 0.75, ARAGON: 0.25, NAVARRA: 0.0}


def test_masa_total_cero_se_queda_por_area():
    area = [_area(ESP, CASTILLA, 0.6), _area(ESP, ARAGON, 0.4)]
    r = pesos_proxy(area, {(ESP, CASTILLA): 0.0, (ESP, ARAGON): 0.0})
    assert r.filas == [] and r.origenes_sin_bloque == 1


def test_un_proxy_negativo_invalida_el_origen():
    area = [_area(ESP, CASTILLA, 0.6), _area(ESP, ARAGON, 0.4),
            _area(PRT, PORTUGAL, 0.5), _area(PRT, CASTILLA, 0.5)]
    masas = {(ESP, CASTILLA): 3.0, (ESP, ARAGON): -1.0,
             (PRT, PORTUGAL): 1.0, (PRT, CASTILLA): 1.0}
    r = pesos_proxy(area, masas)
    assert r.negativos == [ESP]
    assert _de(r, ESP) == {} and _de(r, PRT) == {PORTUGAL: 0.5, CASTILLA: 0.5}


def test_redondeo_a_seis_decimales_sin_pasar_del_bloque():
    area = [_area(ESP, d, 1 / 3) for d in (CASTILLA, ARAGON, NAVARRA)]
    masas = {(ESP, d): 1.0 for d in (CASTILLA, ARAGON, NAVARRA)}
    r = pesos_proxy(area, masas)
    w = _de(r)
    assert all(x == 0.333333 for x in w.values())
    assert sum(w.values()) <= 1 + hr.TOLERANCIA_SUMA and not r.corregidos


def test_masas_de_clase_destino_con_peso_destino_menor_que_uno():
    """Portugal 1500 cae casi todo en PRT: su proxy (1 M para toda la polity) solo
    aporta a ESP la parte que cae alli (peso_destino 700/89.700)."""
    pd_esp = 700 / 89_700
    fr = {(ESP, PORTUGAL): {PORTUGAL: pd_esp}, (PRT, PORTUGAL): {PORTUGAL: 1 - pd_esp},
          (ESP, CASTILLA): {CASTILLA: 1.0}}
    m = masas_proxy({PORTUGAL: 1_000_000.0, CASTILLA: 6_000_000.0}, fr)
    assert m[(ESP, PORTUGAL)] == pytest.approx(7803.79, abs=0.01)
    assert m[(ESP, PORTUGAL)] + m[(PRT, PORTUGAL)] == pytest.approx(1_000_000)
    assert m[(ESP, CASTILLA)] == 6_000_000


def test_masas_de_piezas_con_provincia_partida_y_exclusividad():
    """La provincia 31 (Navarra actual, 100 km2, 600 hab) la parten dos polities: 80 km2
    de Navarra y 20 de Castilla. Castilla tiene ademas la 28 entera (1000 hab) y cede
    un 10 % de su area bruta en ESP a lindes mas pequeñas (k = 0,9)."""
    fr = {(ESP, NAVARRA): {"31": 80 / 100},
          (ESP, CASTILLA): {"31": 20 / 100 * 0.9, "28": 1.0 * 0.9}}
    m = masas_proxy({"31": 600.0, "28": 1000.0}, fr)
    assert m[(ESP, NAVARRA)] == pytest.approx(480.0)
    assert m[(ESP, CASTILLA)] == pytest.approx(108.0 + 900.0)


def test_masa_desconocida_si_falta_una_pieza_con_fraccion():
    fr = {(ESP, CASTILLA): {"28": 1.0, "07": 0.5}, (ESP, ARAGON): {"22": 1.0, "07": 0.0}}
    m = masas_proxy({"28": 10.0, "22": 3.0}, fr)
    assert (ESP, CASTILLA) not in m
    assert m[(ESP, ARAGON)] == 3.0


def test_par_sin_piezas_tiene_masa_cero():
    assert masas_proxy({}, {(ESP, CASTILLA): {}}) == {(ESP, CASTILLA): 0.0}


def test_piezas_sin_dato_se_rellenan_con_la_densidad_media():
    areas = {"28": 8000.0, "07": 5000.0, "22": 15000.0}
    vals, rellenadas = completa_piezas({"28": 6_400_000.0, "22": 225_000.0}, areas)
    assert rellenadas == ["07"]
    assert vals["07"] == pytest.approx(5000 * (6_625_000 / 23_000))
    assert vals["28"] == 6_400_000.0
    # Sin piezas por rellenar, la lista va vacia.
    assert completa_piezas({"28": 1.0, "07": 1.0, "22": 1.0}, areas)[1] == []
    # Si las piezas con dato no cubren la mitad del pais, no hay proxy.
    assert completa_piezas({"07": 1.0}, areas) == (None, [])


def test_el_relleno_consta_en_los_detalles_del_peso():
    det = {"bloque": 1.0}
    # Aragon pinta Baleares (07, rellenada): la declara como propia y del bloque.
    aragon = hr.declara_relleno(det, {"50": 1.0, "07": 1.0}, ["07", "35"], {"07"})
    assert aragon["piezas_rellenadas"] == ["07"]
    assert aragon["piezas_rellenadas_bloque"] == ["07"]
    assert aragon["relleno"] == "densidad_media"
    # Castilla no toca ninguna rellenada, pero su bloque si (el total la incluye).
    castilla = hr.declara_relleno(det, {"28": 1.0, "35": 0.0}, ["07", "35"], {"07"})
    assert "piezas_rellenadas" not in castilla
    assert castilla["piezas_rellenadas_bloque"] == ["07"]
    # Sin rellenadas en el bloque, los detalles no cambian.
    assert hr.declara_relleno(det, {"28": 1.0}, ["35"], set()) == det


@pytest.mark.parametrize("anios, anio, esperado", [
    ({1500, 1510}, 1500, 1500),        # mismo año
    ({1490, 1510}, 1505, 1510),        # el mas cercano
    ({1490, 1510}, 1500, 1490),        # empate: el anterior
    ({1450, 1560}, 1500, None),        # fuera de tolerancia: area
    (set(), 1500, None),
])
def test_periodo_cercano(anios, anio, esperado):
    assert elige_periodo(("cercano", 20), anios, anio) == esperado


def test_periodo_fijo():
    assert elige_periodo(("fijo", 2014), {2014, 2020}, 1500) == 2014
    assert elige_periodo(("fijo", 2014), {2020}, 2014) is None


# ── Casos dorados compartidos con la app ──────────────────────────────────────
# La app porta pesos_proxy y elige_periodo a TypeScript (web/lib/core/repartoProxy.ts)
# para aproximar en el escenario, y recorre una copia identica de esta fixture: si el
# algoritmo cambia aqui, este test falla hasta regenerar la fixture y copiarla a la app.

CASOS_DORADOS = json.loads(
    (Path(__file__).parent / "fixtures" / "reparto_proxy_casos.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("c", CASOS_DORADOS["pesos_proxy"], ids=lambda c: c["caso"])
def test_casos_dorados_pesos_proxy(c):
    pesos = [Peso(o, d, 0.0, float(w), 0.0, 0.0, 1) for o, d, w in c["pesos_area"]]
    masas = {(o, d): float(m) for o, d, m in c["masas"]}
    r = pesos_proxy(pesos, masas, anio_proxy=c["anio_proxy"])
    esperado = c["esperado"]
    assert [[p.origen, p.destino, p.peso_origen, det] for p, det in r.filas] == esperado["filas"]
    assert r.origenes_con_proxy == esperado["origenes_con_proxy"]
    assert r.origenes_sin_bloque == esperado["origenes_sin_bloque"]
    assert r.negativos == esperado["negativos"]
    assert [[o, s] for o, s in r.corregidos] == esperado["corregidos"]


@pytest.mark.parametrize("p", CASOS_DORADOS["elige_periodo"], ids=lambda p: p["nota"])
def test_casos_dorados_elige_periodo(p):
    assert elige_periodo(tuple(p["regla"]), p["anios"], p["anio"]) == p["esperado"]


# ── Licencias ─────────────────────────────────────────────────────────────────

ABIERTA = {"redistribuible": True, "derivable": True, "comercial": True, "copyleft": False}


def test_combina_flags_y_de_permisos_o_de_copyleft():
    assert combina_flags(ABIERTA, ABIERTA) == ABIERTA
    sa = {**ABIERTA, "copyleft": True}
    assert combina_flags(ABIERTA, sa)["copyleft"] is True
    nc = {**ABIERTA, "comercial": False}
    assert combina_flags(ABIERTA, nc) == {**ABIERTA, "comercial": False}


def test_combina_flags_lo_que_no_consta_cierra():
    dudosa = dict.fromkeys(ABIERTA)
    assert combina_flags(ABIERTA, dudosa) == {"redistribuible": False, "derivable": False,
                                              "comercial": False, "copyleft": True}


# ── Fase 2: el per capita como cociente ───────────────────────────────────────


def test_cociente_solo_con_los_origenes_comunes():
    """Una polity que recibe de ESP (pob y PIB) y de PRT (solo pob): PRT no cuenta, o el
    per capita bajaria por una poblacion sin PIB."""
    pob = {ESP: 6_800_000.0, PRT: 1_000_000.0}
    pib = {ESP: 6_800_000.0 * 661 / 1e6}
    w = {ESP: 0.5, PRT: 0.2}
    assert hr.cociente_de(pib, pob, w, w, 1e6) == pytest.approx(661.0)
    # Con los dos origenes es la media de sus per capita ponderada por poblacion.
    pib[PRT] = 1_000_000.0 * 606 / 1e6
    esperado = (3_400_000 * 661 + 200_000 * 606) / 3_600_000
    assert hr.cociente_de(pib, pob, w, w, 1e6) == pytest.approx(esperado)
    assert hr.cociente_de({}, {}, {}, {}, 1e6) is None


def test_un_factor_equivocado_se_detecta():
    pares = [(6_800_000 * 661 / 1e6, 6_800_000.0, 661.0), (1_000.0 * 606 / 1e6, 1_000.0, 606.0)]
    assert hr.comprueba_factor(pares, 1e6)[:2] == (2, 0)
    n, malos, peor = hr.comprueba_factor(pares, 1e3)
    assert (n, malos) == (2, 2) and peor == pytest.approx(0.999)


def test_que_filas_toca_cada_metodo():
    pop = FilaReparto("s", "poblacion", "normalizacion=total", "p", "P", metodo="proxy",
                      proxy_serie="x")
    area = FilaReparto("s", "pib", "normalizacion=total", "g", "G")
    pc_mixto = FilaReparto("s", "pib", "normalizacion=per_capita", "pc", "PC",
                           metodo="cociente", cociente="g/p", factor=1.0)
    pc_area = FilaReparto("s", "pib", "normalizacion=per_capita", "pc2", "PC",
                          metodo="cociente", cociente="g/g2", factor=1.0)
    g2 = FilaReparto("s", "pib", "normalizacion=total", "g2", "G2")
    por = {f.serie_externa: f for f in (pop, area, pc_mixto, pc_area, g2)}
    toca = {m: {k for k, f in por.items() if hr.fila_toca(f, m, por)}
            for m in hr.METODOS_REPARTO}
    assert toca["todos"] == set(por)
    assert toca["proxy"] == {"p", "pc"}
    assert toca["area"] == {"g", "g2", "pc2"}


def test_la_derivacion_con_proxy_cumple_el_check_de_la_143():
    fila = next(f for f in lee_series() if f.serie_externa == "reparto.pop")
    proxy = lee_proxies()[fila.proxy_serie]
    d = hr.derivacion_de(fila, proxy=proxy)
    assert d["operacion"] == "reparto" and isinstance(d["origen"], dict)
    assert d["metodos"] == ["proxy", "area"] and "formula" in d
    assert d["pesos"] == "hist.reparto_peso_de('pob_eurostat_prov_2014')"
    assert d["proxy"]["rotulo"] == proxy.rotulo and d["proxy"]["nivel"] == "provincia"


def test_el_resumen_del_proxy_de_un_cociente():
    p = lee_proxies()["pob_eurostat_prov_2014"]
    info = hr.ProxyBD(p, [1], {"derivable": True}, "Eurostat")
    assert hr._resumen_cociente(info, info) == p.resumen()
    assert hr._resumen_cociente(None, info) == p.resumen()
    assert hr._resumen_cociente(None, None) is None
