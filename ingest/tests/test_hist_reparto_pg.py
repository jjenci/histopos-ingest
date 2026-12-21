"""Reparto por proxy contra una BD de verdad (149): solo con DATAMAPS_TEST_DSN.

Pensado para una COPIA desechable (desde una plantilla con la 146 y la
149 aplicadas), nunca para la BD dev: la siembra se confirma y se borra al final.

    docker run --rm --network datamaps_net \\
        -e DATAMAPS_TEST_DSN=postgresql://<usuario>:<clave>@<host>/<bd_desechable> \\
        -v $PWD/ingest:/app -v $PWD/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_hist_reparto_pg.py

Dos casos, con la siembra minima:
  · proxy de nivel `destino` (sintetico, 5/4/1 por polity en 1510, `cercano:20`, fuente
    V-Dem para probar el copyleft): Castilla, Aragon y Navarra en 1500, pesos de area
    0,70/0,25/0,05 escritos a mano.
  · el proxy del repo (poblacion de Eurostat de 2014 por provincia) con geometria de
    verdad: las tres polities se pintan con la union de provincias reales de geo.provincia,
    y el reparto mide las piezas, las cruza y prorratea.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Json

from datamaps_ingest import hist_reparto as hr

DSN = os.environ.get("DATAMAPS_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")

# ids fijos (geo.entidad admite id explicito); el resto se busca por clave natural.
ESP, PRT = 970_001, 970_002
CASTILLA, ARAGON, NAVARRA, PORTUGAL = 970_011, 970_012, 970_013, 970_014
POLITIES = {CASTILLA: ("Corona de Castilla", ("28", "45")),
            # Baleares (07) no tiene dato de Eurostat: se rellena y lo declara.
            ARAGON: ("Corona de Aragon", ("50", "22", "07")),
            NAVARRA: ("Reino de Navarra", ("31",))}
PREFIJO = "test07."
POB_ESP_1500 = 6_800_000.0
PC_ESP_1500 = 661.0          # int$ de 2011
PC_PRT_1500 = 606.0
POB_PRT_1500 = 1_000_000.0

CAB_SERIES = ("source_id,indicador,dimensiones_origen,serie_externa,nombre,metodo,"
              "proxy_serie,cociente,factor,notes\n")
DIM_POP = "normalizacion=total;metodo=estimacion_historica"
DIM_GDP = "normalizacion=total;conversion=ppa;precios=constantes;anyo_base=2011;moneda=int$"
DIM_PC = "normalizacion=per_capita;conversion=ppa;precios=constantes;anyo_base=2011;moneda=int$"


def _conn():
    return psycopg.connect(DSN)


def _limpia(cur) -> None:
    cur.execute("DELETE FROM indicadores.fuente_serie WHERE serie_externa LIKE %s "
                "OR (calculo = 'repartido' AND serie_externa LIKE 'reparto.%%')", (PREFIJO + "%",))
    cur.execute("DELETE FROM hist.reparto_peso WHERE origen_entidad_id IN (%s, %s)", (ESP, PRT))
    cur.execute("DELETE FROM hist.reparto_pieza WHERE pais_entidad_id = %s", (ESP,))
    cur.execute("SELECT entity_id FROM geo.entidad WHERE id = ANY(%s)",
                ([ESP, PRT, CASTILLA, ARAGON, NAVARRA, PORTUGAL],))
    ents = [r[0] for r in cur.fetchall()]
    cur.execute("DELETE FROM geo.entidad WHERE id = ANY(%s)",
                ([ESP, PRT, CASTILLA, ARAGON, NAVARRA, PORTUGAL],))
    cur.execute("SELECT entity_id FROM hist.territory WHERE note = 'test07'")
    terr = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT id FROM hist.assertion WHERE note = 'test07'")
    asr = [r[0] for r in cur.fetchall()]
    cur.execute("DELETE FROM hist.tie WHERE assertion_id = ANY(%s)", (asr,))
    cur.execute("DELETE FROM hist.territory WHERE entity_id = ANY(%s)", (terr,))
    cur.execute("DELETE FROM hist.polity WHERE assertion_id = ANY(%s)", (asr,))
    cur.execute("DELETE FROM hist.interpretation_assertion WHERE assertion_id = ANY(%s)", (asr,))
    cur.execute("DELETE FROM hist.assertion WHERE id = ANY(%s)", (asr,))
    cur.execute("DELETE FROM public.entities WHERE id = ANY(%s)", (ents + terr,))


def _serie(cur, source_id, serie_externa, indicador, dims, unidad, nivel="pais") -> int:
    cur.execute(
        """INSERT INTO indicadores.fuente_serie
               (source_id, serie_externa, indicador, nombre, unidad, periodicidad, nivel,
                licencia, atribucion, dimensiones)
           VALUES (%s, %s, %s, %s, %s, 'anual', %s, 'test', %s, %s::jsonb) RETURNING id""",
        (source_id, PREFIJO + serie_externa, indicador, serie_externa, unidad, nivel,
         f"atribucion {source_id}", Json(dict(p.split("=", 1) for p in dims.split(";") if p))))
    return cur.fetchone()[0]


def _obs(cur, serie_id, nivel, codigo, anyo, valor, snap) -> None:
    cur.execute(
        """INSERT INTO indicadores.observacion
               (serie_id, nivel, codigo_ine, periodo, anyo, periodo_codigo, valor, snapshot_id)
           VALUES (%s, %s, %s, %s, %s, 'A', %s, %s)""",
        (serie_id, nivel, codigo, str(anyo), anyo, valor, snap))


def _entidad(cur, id_, nombre, *, pais_iso=None) -> uuid.UUID:
    ent = uuid.uuid4()
    cur.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    if pais_iso:
        cur.execute(
            """INSERT INTO geo.entidad (id, entity_id, tipo, nombre, origen_modelo, codigo_legacy)
               SELECT %s, %s, 'territorio', %s, 'world.country', wc.id::text
                 FROM world.country wc WHERE wc.iso_a3 = %s""", (id_, ent, nombre, pais_iso))
    else:
        cur.execute("INSERT INTO geo.entidad (id, entity_id, tipo, nombre) "
                    "VALUES (%s, %s, 'territorio', %s)", (id_, ent, nombre))
    return ent


def siembra(conn) -> None:
    """La siembra minima (idempotente: limpia antes). La usa tambien el humo de la CLI."""
    with conn.cursor() as cur:
        _limpia(cur)
        cur.execute("SELECT id FROM raw.raw_snapshots ORDER BY id LIMIT 1")
        snap = cur.fetchone()[0]
        _entidad(cur, ESP, "España", pais_iso="ESP")
        _entidad(cur, PRT, "Portugal", pais_iso="PRT")
        _entidad(cur, PORTUGAL, "Reino de Portugal")
        # Polities pintadas en 1500 con la union de provincias reales.
        cur.execute("INSERT INTO hist.assertion (note) VALUES ('test07') RETURNING id")
        asr = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                       SELECT id, %s FROM hist.interpretation WHERE is_default""", (asr,))
        for eid, (nombre, provs) in POLITIES.items():
            pol = _entidad(cur, eid, nombre)
            cur.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario) "
                        "VALUES (%s, 'hist_polity', %s, true)", (eid, str(pol)))
            cur.execute("INSERT INTO hist.polity (entity_id, assertion_id) VALUES (%s, %s)",
                        (pol, asr))
            terr = uuid.uuid4()
            cur.execute("INSERT INTO public.entities (id, entity_type) "
                        "VALUES (%s, 'territorio')", (terr,))
            cur.execute("INSERT INTO hist.territory (entity_id, note) VALUES (%s, 'test07')",
                        (terr,))
            cur.execute(
                """INSERT INTO hist.territory_shape
                       (territory_id, geom_core, start_earliest, start_latest, end_earliest,
                        end_latest, assertion_id)
                   SELECT %s, ST_Multi(ST_Union(geom)), DATE '1400-01-01', DATE '1400-01-01',
                          DATE '1600-01-01', DATE '1600-01-01', %s
                     FROM geo.provincia WHERE codigo_ine = ANY(%s) RETURNING id""",
                (terr, asr, list(provs)))
            shape = cur.fetchone()[0]
            cur.execute("INSERT INTO hist.shape_tierra (shape_id, geom) "
                        "SELECT id, geom_core FROM hist.territory_shape WHERE id = %s", (shape,))
            cur.execute("INSERT INTO hist.reparto_area (shape_id, pais_entidad_id, area_km2) "
                        "VALUES (%s, %s, 1000)", (shape, ESP))
            cur.execute(
                """INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                                         start_latest, end_earliest, end_latest, assertion_id)
                   VALUES (%s, %s, 'sovereign_of', DATE '1400-01-01', DATE '1400-01-01',
                           DATE '1600-01-01', DATE '1600-01-01', %s)""", (pol, terr, asr))
        # Pesos de area de 1500 a mano: ESP -> 0,70/0,25/0,05; PRT -> todo Portugal.
        for o, d, po, pd in ((ESP, CASTILLA, 0.70, 1.0), (ESP, ARAGON, 0.25, 1.0),
                             (ESP, NAVARRA, 0.05, 1.0), (PRT, PORTUGAL, 1.0, 1.0)):
            cur.execute(
                """INSERT INTO hist.reparto_peso (anio, origen_entidad_id, destino_entidad_id,
                       metodo, area_km2, peso_origen, peso_destino, detalles)
                   VALUES (1500, %s, %s, 'area', %s, %s, %s,
                           '{"solape_km2": 0, "n_lindes": 1}')""", (o, d, po * 1000, po, pd))
        # Maddison: poblacion, PIB (= pob x pc / 1e6) y per capita de ESP y PRT en 1500.
        pop = _serie(cur, "ggdc_mpd_2023", "pop", "poblacion", DIM_POP, "personas")
        gdp = _serie(cur, "ggdc_mpd_2023", "gdp", "pib", DIM_GDP, "M int$ de 2011")
        pc = _serie(cur, "ggdc_mpd_2023", "gdppc", "pib", DIM_PC, "int$ de 2011")
        for ent, pob, pcv in ((ESP, POB_ESP_1500, PC_ESP_1500), (PRT, POB_PRT_1500, PC_PRT_1500)):
            cod = f"entidad:id:{ent}"
            _obs(cur, pop, "pais", cod, 1500, pob, snap)
            _obs(cur, gdp, "pais", cod, 1500, pob * pcv / 1e6, snap)
            _obs(cur, pc, "pais", cod, 1500, pcv, snap)
        # Proxy sintetico de nivel destino: 5/4/1 en 1510 (V-Dem: copyleft).
        vd = _serie(cur, "vdem_cy_core_v16", "pob", "poblacion", "normalizacion=total", "personas")
        for ent, v in ((CASTILLA, 5.0), (ARAGON, 4.0), (NAVARRA, 1.0)):
            _obs(cur, vd, "pais", f"entidad:id:{ent}", 1510, v, snap)
        # Eurostat por provincia en 2014: 1000 x codigo, salvo las que Eurostat no da.
        cur.execute("SELECT codigo_ine FROM geo.provincia ORDER BY 1")
        for (cod,) in cur.fetchall():
            if cod in ("07", "35", "38"):
                continue
            s = _serie(cur, "eurostat_dissemination", f"pob.{cod}", "poblacion",
                       "normalizacion=total", "personas", nivel="provincia")
            _obs(cur, s, "provincia", cod, 2014, 1000.0 * int(cod), snap)
    conn.commit()


@pytest.fixture(scope="module")
def bd():
    with _conn() as conn:
        siembra(conn)
        yield conn
        conn.rollback()
        with conn.cursor() as cur:
            _limpia(cur)
        conn.commit()


@pytest.fixture
def csv_destino(tmp_path: Path) -> tuple[Path, Path]:
    s = tmp_path / "series.csv"
    s.write_text(CAB_SERIES
                 + f"ggdc_mpd_2023,poblacion,{DIM_POP},reparto.pop,P,proxy,pob_vdem,,,\n"
                 + f"ggdc_mpd_2023,pib,{DIM_GDP},reparto.gdp,G,proxy,pob_vdem,,,\n"
                 + f"ggdc_mpd_2023,pib,{DIM_PC},reparto.gdppc,PC,cociente,,"
                   "reparto.gdp/reparto.pop,1000000,\n",
                 encoding="utf-8")
    p = tmp_path / "proxies.csv"
    p.write_text("clave,rotulo,source_id,indicador,dimensiones,nivel,paises,periodo,notes\n"
                 "pob_vdem,población sintética (V-Dem),vdem_cy_core_v16,poblacion,"
                 "normalizacion=total,destino,ESP,cercano:20,\n", encoding="utf-8")
    return s, p


def _repartir(conn, rutas=None, **kw) -> hr.Informe:
    extra = {"ruta_series": rutas[0], "ruta_proxies": rutas[1]} if rutas else {}
    kw.setdefault("sin_areas", True)
    return hr.repartir(conn, "ggdc_mpd", commit=False, solo_anios=[1500],
                       progreso=lambda _m: None, **extra, **kw)


def _valores(cur, serie_externa: str) -> dict[int, tuple]:
    cur.execute(
        """SELECT o.entidad_id, o.valor, r.metodo, r.proxy, r.cobertura::float8, r.origenes
             FROM indicadores.observacion o
             JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
             JOIN indicadores.observacion_reparto r ON r.observacion_id = o.id
            WHERE fs.serie_externa = %s AND fs.calculo = 'repartido' AND o.anyo = 1500""",
        (serie_externa,))
    return {r[0]: r[1:] for r in cur.fetchall()}


def test_proxy_destino_5_4_1_materializa_con_procedencia(bd, csv_destino):
    inf = _repartir(bd, csv_destino, metodo="proxy")
    assert inf.errores == [], inf.errores
    with bd.cursor() as cur:
        cur.execute("""SELECT destino_entidad_id, peso_origen::float8, detalles
                         FROM hist.reparto_peso WHERE proxy = 'pob_vdem' AND anio = 1500""")
        pesos = {d: (w, det) for d, w, det in cur.fetchall()}
        assert {d: w for d, (w, _det) in pesos.items()} == {CASTILLA: 0.5, ARAGON: 0.4,
                                                            NAVARRA: 0.1}
        assert pesos[CASTILLA][1]["anio_proxy"] == 1510  # cercano:20
        v = _valores(cur, "reparto.pop")
        assert v[CASTILLA][0] == pytest.approx(3_400_000)
        assert v[ARAGON][0] == pytest.approx(2_720_000)
        assert v[NAVARRA][0] == pytest.approx(680_000)
        assert v[PORTUGAL][0] == pytest.approx(POB_PRT_1500)
        assert v[CASTILLA][1] == "proxy" and v[PORTUGAL][1] == "area"
        assert v[CASTILLA][2] == {"clave": "pob_vdem", "rotulo": "población sintética (V-Dem)",
                                  "periodo": "cercano:20", "source_id": "vdem_cy_core_v16"}
        assert v[PORTUGAL][2] is None
        (o,) = v[CASTILLA][4]
        assert o["metodo"] == "proxy" and o["bloque"] == 1.0 and o["anio_proxy"] == 1510
        # Licencia: V-Dem es copyleft y la repartida lo hereda; nombra el proxy.
        cur.execute("""SELECT copyleft, derivable, derivacion, atribucion
                         FROM indicadores.fuente_serie
                        WHERE serie_externa = 'reparto.pop' AND calculo = 'repartido'""")
        copyleft, derivable, derivacion, atribucion = cur.fetchone()
        assert copyleft is True and derivable is True
        assert derivacion["proxy"]["clave"] == "pob_vdem"
        assert derivacion["pesos"] == "hist.reparto_peso_de('pob_vdem')"
        assert "proxy: atribucion vdem_cy_core_v16" in atribucion
        # La observada de ESP no se toca.
        cur.execute("""SELECT o.valor FROM indicadores.observacion o
                         JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
                        WHERE fs.serie_externa = %s AND o.entidad_id = %s""",
                    (PREFIJO + "pop", ESP))
        assert cur.fetchone()[0] == POB_ESP_1500
        # Fase 2: el per capita de cada polity es el de su pais actual (mismo proxy en
        # numerador y denominador), y la serie es repartida con su procedencia.
        pc = _valores(cur, "reparto.gdppc")
        for d in POLITIES:
            assert pc[d][0] == pytest.approx(PC_ESP_1500)
            assert pc[d][1] == "proxy" and pc[d][2]["clave"] == "pob_vdem"
            assert pc[d][4][0]["valor"] == pytest.approx(PC_ESP_1500)
        assert pc[PORTUGAL][0] == pytest.approx(PC_PRT_1500) and pc[PORTUGAL][1] == "area"
        cur.execute("""SELECT unidad, copyleft, derivacion, dimensiones
                         FROM indicadores.fuente_serie
                        WHERE serie_externa = 'reparto.gdppc' AND calculo = 'repartido'""")
        unidad, copyleft, derivacion, dims = cur.fetchone()
        assert unidad == "int$ de 2011" and copyleft is True
        assert derivacion["cociente"]["numerador"] == "reparto.gdp"
        assert dims["normalizacion"] == "per_capita" and dims["referencia"] == "epoca"
        # La vista sin proxy sigue dando el area.
        cur.execute("""SELECT destino_entidad_id, peso_origen::float8 FROM hist.v_reparto_peso
                        WHERE anio = 1500 AND origen_entidad_id = %s""", (ESP,))
        assert dict(cur.fetchall()) == {CASTILLA: 0.70, ARAGON: 0.25, NAVARRA: 0.05}
    bd.commit()


def test_segunda_ejecucion_no_escribe_nada(bd, csv_destino):
    _repartir(bd, csv_destino, metodo="proxy")
    bd.commit()
    inf = _repartir(bd, csv_destino, metodo="proxy")
    assert inf.c["pesos_proxy_escritos.pob_vdem"] == 0
    assert inf.c["pesos_proxy_purgados.pob_vdem"] == 0
    assert inf.c["observaciones_escritas"] == 0
    assert inf.c["procedencias_escritas"] == 0
    assert inf.c["observaciones_podadas"] == 0
    bd.commit()


def test_dry_run_no_deja_nada(bd, csv_destino):
    with bd.cursor() as cur:
        cur.execute("DELETE FROM indicadores.fuente_serie WHERE calculo = 'repartido'")
        cur.execute("DELETE FROM hist.reparto_peso WHERE metodo = 'proxy'")
    bd.commit()
    hr.repartir(bd, "ggdc_mpd", dry_run=True, sin_areas=True, metodo="proxy",
                ruta_series=csv_destino[0], ruta_proxies=csv_destino[1],
                progreso=lambda _m: None)
    with bd.cursor() as cur:
        cur.execute("SELECT count(*) FROM indicadores.fuente_serie WHERE calculo = 'repartido'")
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT count(*) FROM hist.reparto_peso WHERE metodo = 'proxy'")
        assert cur.fetchone()[0] == 0


def test_proxy_no_derivable_se_queda_por_area(bd, csv_destino):
    with bd.cursor() as cur:
        cur.execute("UPDATE indicadores.fuente_serie SET derivable = false "
                    "WHERE serie_externa = %s", (PREFIJO + "pob",))
    try:
        inf = _repartir(bd, csv_destino, metodo="proxy")
        assert any("no permite derivar" in a for a in inf.avisos)
        with bd.cursor() as cur:
            v = _valores(cur, "reparto.pop")
            assert v[CASTILLA][0] == pytest.approx(0.70 * POB_ESP_1500)
            assert v[CASTILLA][1] == "area" and v[CASTILLA][2] is None
    finally:
        bd.rollback()


def test_proxy_de_piezas_eurostat_con_geometria(bd):
    """El proxy del repo: las piezas se miden contra geo.provincia, cada polity se lleva la
    poblacion de sus provincias (1000 x codigo) y el bloque (1,0) se reparte en esa
    proporcion. Las provincias sin dato (07, 35, 38) se rellenan a densidad media y no
    cuentan aqui (ninguna polity las pinta)."""
    inf = _repartir(bd, metodo="proxy", sin_areas=False)
    assert inf.errores == [], inf.errores
    clave = "pob_eurostat_prov_2014"
    assert inf.c["piezas.provincia"] == 52
    assert inf.c[f"piezas_rellenadas.{clave}"] == 3
    with bd.cursor() as cur:
        cur.execute("""SELECT destino_entidad_id, peso_origen::float8
                         FROM hist.reparto_peso WHERE proxy = %s AND anio = 1500""", (clave,))
        w = dict(cur.fetchall())
        # La 07 vale la densidad media de las provincias con dato por su area.
        cur.execute("SELECT pieza, area_km2 FROM hist.reparto_pieza WHERE nivel = 'provincia'")
        areas = dict(cur.fetchall())
        con = {k: a for k, a in areas.items() if k not in ("07", "35", "38")}
        v07 = sum(1000.0 * int(k) for k in con) / sum(con.values()) * areas["07"]
        masas = {CASTILLA: 28_000 + 45_000, ARAGON: 50_000 + 22_000 + v07, NAVARRA: 31_000}
        total = sum(masas.values())
        # Las provincias de es-atlas se solapan unos km2 en sus bordes (Navarra toca 7 km2
        # de sus vecinas): de ahi la tolerancia, que con lindes de OHM no aplica.
        assert w == pytest.approx({d: m / total for d, m in masas.items()}, abs=5e-4)
        cur.execute("""SELECT count(*), count(*) FILTER (WHERE area_km2 > 0)
                         FROM hist.reparto_area_pieza WHERE nivel = 'provincia'""")
        n, n_pos = cur.fetchone()
        assert n_pos >= 5
        cur.execute("""SELECT destino_entidad_id, detalles FROM hist.reparto_peso
                        WHERE proxy = %s AND anio = 1500""", (clave,))
        det = dict(cur.fetchall())
        assert det[ARAGON]["piezas_rellenadas"] == ["07"]
        assert det[ARAGON]["relleno"] == "densidad_media"
        assert "piezas_rellenadas" not in det[CASTILLA]
        assert det[CASTILLA]["piezas_rellenadas_bloque"] == ["07"]
        v = _valores(cur, "reparto.pop")
        assert v[CASTILLA][2]["rotulo"] == "población de 2014 (Eurostat)"
        # La procedencia de Aragon declara la imputacion; la de Castilla y Navarra no.
        assert v[ARAGON][2]["imputacion"] == {"metodo": "densidad_media", "piezas": ["07"]}
        (o_ar,) = v[ARAGON][4]
        assert o_ar["piezas_rellenadas"] == ["07"] and o_ar["relleno"] == "densidad_media"
        for d in (CASTILLA, NAVARRA):
            assert "imputacion" not in v[d][2]
            assert "piezas_rellenadas" not in v[d][4][0]
        # El per capita tambien lo declara (cociente de dos repartidas con relleno).
        assert _valores(cur, "reparto.gdppc")[ARAGON][2]["imputacion"]["piezas"] == ["07"]
        assert sum(v[d][0] for d in POLITIES) == pytest.approx(POB_ESP_1500)
        pc = _valores(cur, "reparto.gdppc")
        assert {d: pc[d][0] for d in POLITIES} == pytest.approx(dict.fromkeys(POLITIES,
                                                                               PC_ESP_1500))
    # Idempotente tambien con piezas: la segunda pasada no mide ni escribe.
    bd.commit()
    inf2 = hr.repartir(bd, "ggdc_mpd", commit=False, metodo="proxy", solo_anios=[1500],
                       progreso=lambda _m: None)
    assert inf2.c["lindes_pieza_a_medir"] == 0
    assert inf2.c[f"pesos_proxy_escritos.{clave}"] == 0
    assert inf2.c["observaciones_escritas"] == 0
    bd.rollback()


def test_un_factor_equivocado_no_escribe_el_cociente(bd, csv_destino):
    ruta = csv_destino[0]
    ruta.write_text(ruta.read_text(encoding="utf-8").replace(",1000000,", ",1000,"),
                    encoding="utf-8")
    try:
        with bd.cursor() as cur:
            cur.execute("DELETE FROM indicadores.fuente_serie WHERE calculo = 'repartido'")
        inf = _repartir(bd, csv_destino, metodo="proxy")
        assert any("reparto.gdppc" in e and "no reproduce" in e for e in inf.errores)
        assert inf.c["obs.reparto.pop"] > 0  # lo demas si se escribe
        with bd.cursor() as cur:
            cur.execute("SELECT count(*) FROM indicadores.fuente_serie "
                        "WHERE serie_externa = 'reparto.gdppc' AND calculo = 'repartido'")
            assert cur.fetchone()[0] == 0
    finally:
        bd.rollback()
