"""Historical Basemaps contra Postgres: fechas de verdad, `hist.shape_de`, identidad y segundo run.

Se salta sin `DATAMAPS_TEST_DB` (la CI no tiene BD). Como `test_hist_fuentes_db.py`, no vacía ni
confirma nada: corre dentro de UNA transacción que acaba en ROLLBACK, y vale en cualquier BD en la
160 cuya interpretación `historical_basemaps` esté vacía (si no lo está, falla y lo dice).
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from shapely.geometry import box, mapping

from datamaps_ingest import hist_fuentes as hf
from datamaps_ingest.hist_fuentes import Lote, Vigencia
from datamaps_ingest.sources import historical_basemaps as h

DSN = os.environ.get("DATAMAPS_TEST_DB")
pytestmark = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DB (integracion con BD)")

FIXTURE = Path(__file__).parent / "fixtures" / "historical_basemaps"
INTERP = "historical_basemaps"
#: Lo que dejaría rastro si la prueba confirmase algo.
TABLAS = ("hist.polity", "hist.territory", "hist.territory_shape", "hist.tie", "hist.entity_name",
          "hist.entity_code", "hist.relation", "hist.assertion", "hist.source",
          "hist.fuente_informe", "hist.equivalencia", "staging.hist_identidad_propuesta",
          "public.entities")


class _Conexion:
    """`commit`/`rollback` son savepoints de una transacción exterior: nada llega a confirmarse."""

    def __init__(self, real: psycopg.Connection) -> None:
        self.real = real
        with real.cursor() as cur:
            cur.execute("SAVEPOINT carga")

    def cursor(self, *a: Any, **k: Any) -> psycopg.Cursor:
        return self.real.cursor(*a, **k)

    def commit(self) -> None:
        with self.real.cursor() as cur:
            cur.execute("RELEASE SAVEPOINT carga")
            cur.execute("SAVEPOINT carga")

    def rollback(self) -> None:
        with self.real.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT carga")

    def transaction(self, *a: Any, **k: Any) -> Any:
        return self.real.transaction(*a, **k)


def _recuentos(c: psycopg.Connection) -> dict[str, int]:
    with c.cursor() as cur:
        out = {}
        for t in TABLAS:
            cur.execute(f"SELECT count(*) FROM {t}")
            out[t] = cur.fetchone()[0]
    c.rollback()
    return out


@pytest.fixture(scope="module")
def _antes() -> Iterator[None]:
    """Comprueba de verdad, con otra conexión, que el módulo entero no deja rastro."""
    with psycopg.connect(DSN) as c:
        antes = _recuentos(c)
    yield
    with psycopg.connect(DSN) as c:
        assert _recuentos(c) == antes


@pytest.fixture()
def conn(_antes: None) -> Iterator[_Conexion]:
    with psycopg.connect(DSN) as real:
        with real.cursor() as cur:
            cur.execute("""SELECT count(*) FROM hist.interpretation_assertion ia
                             JOIN hist.interpretation i ON i.id = ia.interpretation_id
                            WHERE i.key = %s""", (INTERP,))
            if cur.fetchone()[0]:
                pytest.fail(f"la interpretación {INTERP} no está vacía en esta BD")
        try:
            yield _Conexion(real)
        finally:
            real.rollback()


def _lote() -> Lote:
    ficheros = {f"geojson/{p.name}": p.read_bytes() for p in (FIXTURE / "geojson").iterdir()}
    return h.normaliza(h.captura_de(ficheros, "r", "https://example.org/arbol", None))


def uno(c: _Conexion, sql: str, *params: Any) -> Any:
    with c.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()[0]


def filas(c: _Conexion, sql: str, *params: Any) -> list[tuple]:
    with c.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _polity_defecto(c: _Conexion, nombre: str, x: float, ini: int, fin: int) -> str:
    """Una polity como las de OHM, con su territorio y una linde de una caja de 2 en (x, -40)."""
    geom, _ = hf.normaliza_geometria(mapping(box(x, -40.0, x + 2.0, -38.0)))
    a, b = f"{ini:04d}-01-01", f"{fin:04d}-01-01"
    v = Vigencia(a, a, b, b)
    with c.cursor() as cur:
        cur.execute("INSERT INTO hist.assertion (locator, note) VALUES (%s, 'prueba') RETURNING id",
                    (f"prueba: {nombre}",))
        asrt = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                       SELECT id, %s FROM hist.interpretation WHERE is_default""", (asrt,))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('polity') RETURNING id")
        pid = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.polity (entity_id, start_earliest, start_latest,
                            end_earliest, end_latest, assertion_id)
                       VALUES (%s, %s::date, %s::date, %s::date, %s::date, %s)""",
                    (pid, *v.puntos(), asrt))
        cur.execute("""INSERT INTO hist.entity_name (entity_id, name, lang, is_primary,
                            assertion_id)
                       VALUES (%s, %s, 'en', true, %s)""", (pid, nombre, asrt))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('territory') RETURNING id")
        ter = cur.fetchone()[0]
        cur.execute("INSERT INTO hist.territory (entity_id, territory_kind) VALUES (%s, 'country')",
                    (ter,))
        cur.execute("""INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                            start_latest, end_earliest, end_latest, assertion_id)
                       VALUES (%s, %s, 'sovereign_of', %s::date, %s::date, %s::date, %s::date,
                               %s)""",
                    (pid, ter, *v.puntos(), asrt))
        cur.execute("""INSERT INTO hist.territory_shape (territory_id, geom_core, start_earliest,
                            start_latest, end_earliest, end_latest, src_ref, assertion_id)
                       VALUES (%s, ST_GeomFromEWKB(%s), %s::date, %s::date, %s::date, %s::date, %s,
                               %s)""",
                    (ter, geom, *v.puntos(), f"ohm_relation:9{abs(int(x * 10))}", asrt))
    return str(pid)


def test_carga_y_segundo_run_sin_cambios(conn: _Conexion) -> None:
    lote = _lote()
    c = hf.carga(conn, h.FUENTE, lote)
    assert c["unidades_nuevas"] == len(lote.unidades) == 28
    assert c["lindes_nuevas"] == len(lote.lindes)
    assert c["relaciones_escritas"] == 5
    assert c["motivo:omitida:procedencia_sin_verificar"] == 10
    assert c["motivo:omitida:fuera_del_rango_de_date"] == 2
    assert c["motivo:rechazada:geometria_vacia_tras_reparar"] == 2

    # La segunda, sobre un lote leído otra vez: nada cambia, ni la nota ni la geometría.
    otra = hf.carga(conn, h.FUENTE, _lote())
    assert hf.cambios(otra) == {}
    assert otra["lindes_iguales"] == len(lote.lindes)

    # La política dice qué versión hay cargada.
    assert uno(conn, """SELECT version FROM hist.v_interpretacion_licencia
                         WHERE interpretacion = %s""", INTERP) == "4b5039e"


def test_las_fechas_llegan_a_postgres_sin_desfase(conn: _Conexion) -> None:
    hf.carga(conn, h.FUENTE, _lote())
    f = {r[0]: r[1:] for r in filas(
        conn, """SELECT sh.src_ref, sh.start_earliest::text, sh.end_latest::text,
                        sh.end_latest - sh.start_earliest, sh.possible @> %s::date, sh."precision"
                   FROM hist.v_shape_interp sh
                  WHERE sh.interpretacion = %s AND sh.src_ref LIKE 'hbm:world_%%:beta'""",
        "0001-01-01", INTERP)}
    # world_bc1: el 1 a. C. es bisiesto en el proléptico (año astronómico 0), y el final exclusivo
    # es el 1 de enero del año 1: ese día ya no vale.
    assert f["hbm:world_bc1:beta"][:4] == ("0001-01-01 BC", "0001-01-01", 366, False)
    assert f["hbm:world_100:beta"][:2] == ("0100-01-01", "0101-01-01")
    assert f["hbm:world_bc1:beta"][4] == "year"
    assert uno(conn, """SELECT extract(year FROM start_earliest)::int FROM hist.v_shape_interp
                         WHERE interpretacion = %s AND src_ref = 'hbm:world_bc1:beta'""",
               INTERP) == -1


def test_la_foto_la_elige_shape_de(conn: _Conexion) -> None:
    hf.carga(conn, h.FUENTE, _lote())

    def foto(fecha: str) -> tuple[list[str], set[str]]:
        d = filas(conn, "SELECT src_ref, fecha_efectiva::text FROM hist.shape_de(%s, %s::date)",
                  INTERP, fecha)
        return sorted(r[0] for r in d), {r[1] for r in d}

    # Entre dos fotos manda la anterior; y solo se pinta lo que está EN esa foto.
    refs, efectiva = foto("0050-07-01")
    assert efectiva == {"0001-01-01 BC"}
    assert refs == [f"hbm:world_bc1:{k}" for k in ("alfa", "beta", "han", "hän", "longa")]
    assert foto("0001-01-01 BC")[1] == {"0001-01-01 BC"}
    assert foto("0100-01-01")[1] == {"0100-01-01"}
    # 1492 no se carga: en 1492 sigue la foto anterior que haya, aquí la del año 100.
    assert foto("1492-06-01")[1] == {"0100-01-01"}
    # Antes de la primera foto que cabe, nada: bc5000 no se ha acotado a ninguna fecha.
    assert foto("3000-01-01 BC") == ([], set())
    # Una unidad en dos fotos separadas no se pinta entre medias.
    refs, _ = foto("1000-01-01")
    assert "hbm:world_1900:longa" not in refs and "hbm:world_bc1:longa" not in refs


def test_una_linde_por_territorio_y_el_antimeridiano(conn: _Conexion) -> None:
    hf.carga(conn, h.FUENTE, _lote())
    n, partes, xmin, xmax = filas(
        conn, """SELECT count(*), max(ST_NumGeometries(geom_core)), min(ST_XMin(geom_core)),
                        max(ST_XMax(geom_core))
                   FROM hist.v_shape_interp
                  WHERE interpretacion = %s AND src_ref = 'hbm:world_1900:fiji'""", INTERP)[0]
    assert (n, partes) == (1, 2)
    assert xmin < -170 and xmax > 170
    # La versión simplificada tampoco cose las dos partes.
    assert uno(conn, """SELECT ST_NumGeometries(geom_simple) FROM hist.v_shape_interp
                         WHERE interpretacion = %s AND src_ref = 'hbm:world_1900:fiji'""",
               INTERP) == 2


def test_las_relaciones_valen_el_anio_de_su_foto(conn: _Conexion) -> None:
    hf.carga(conn, h.FUENTE, _lote())
    d = filas(conn, """SELECT r.relation_type, r.start_earliest::text, r.end_latest::text, r.attrs
                         FROM hist.relation r
                         JOIN hist.interpretation_assertion ia ON ia.assertion_id = r.assertion_id
                         JOIN hist.interpretation i ON i.id = ia.interpretation_id
                        WHERE i.key = %s ORDER BY r.src_ref""", INTERP)
    assert sorted(x[0] for x in d) == ["dependency_of"] * 3 + ["member_of"] * 2
    assert {(x[1], x[2]) for x in d} == {("0100-01-01", "0101-01-01")}
    # La que apunta fuera de la vigencia del objeto se puede filtrar al leer.
    assert uno(conn, """SELECT count(*) FROM hist.relation
                         WHERE src_ref LIKE 'hbm:%%' AND attrs ? 'objeto_fuera_de_vigencia'""") == 1
    # Nada de esto se ve en la lectura por defecto, que es la que usa el mapa.
    assert uno(conn, """SELECT count(*) FROM hist.v_relation
                         WHERE src_ref LIKE 'hbm:%%'""") == 0


def test_el_informe_queda_por_fichero_y_feature(conn: _Conexion) -> None:
    hf.carga(conn, h.FUENTE, _lote())
    d = dict(filas(conn, """SELECT split_part(locator, '#', 1), count(*) FROM hist.fuente_informe
                             WHERE raw_source_id = %s AND estado = 'omitida'
                               AND motivo = 'fuera_del_rango_de_date' GROUP BY 1""", INTERP))
    assert d == {"world_bc5000.geojson": 2}
    fila = filas(conn, """SELECT estado, motivo, nombre, start_earliest::text, end_latest::text,
                                 polity_id IS NULL, detalle
                            FROM hist.fuente_informe
                           WHERE raw_source_id = %s AND locator = 'world_bc5000.geojson#0'""",
                 INTERP)[0]
    assert fila == ("omitida", "fuera_del_rango_de_date", "Neanderthal", None, None, True,
                    {"fichero": "world_bc5000.geojson", "feature": 0})
    # La parte rechazada de una unidad que sí entra por otras partes apunta a esa unidad.
    cargada = filas(conn, """SELECT estado, polity_id IS NOT NULL, detalle->'features'
                               FROM hist.fuente_informe
                              WHERE raw_source_id = %s AND locator = 'world_bc1.geojson: alfa'""",
                    INTERP)[0]
    assert cargada == ("cargada", True, [0, 5])
    # El indicio de procedencia se puede consultar, en una linde que sí está cargada.
    indicios = filas(conn, """SELECT locator, detalle->'parecida_a_world_1492'->>'nombre'
                               FROM hist.fuente_informe
                              WHERE raw_source_id = %s AND estado = 'cargada'
                                AND detalle ? 'parecida_a_world_1492' ORDER BY 1""", INTERP)
    assert ("world_1600.geojson: yankton", "Yankton") in indicios and len(indicios) == 7


def test_casar_por_nombre_vigencia_e_iou(conn: _Conexion) -> None:
    """La unidad se casa sola, con la licencia de la fuente, y nunca escribe sobre OHM."""
    # La misma caja, en toda la vigencia de `beta` (100 de sus 101 años): se casa.
    beta = _polity_defecto(conn, "Beta", -30.0, 1, 200)
    # Otro sitio: mismo nombre, sin solape. No llega ni a duda.
    _polity_defecto(conn, "Fiji", -40.0, 1890, 1910)
    # La misma caja, pero solo 20 de los 1901 años del casco de `longa`, que aparece en bc1 y 1900.
    longa = _polity_defecto(conn, "Longa", -20.0, 1890, 1910)
    antes = uno(conn, "SELECT count(*) FROM hist.v_polity")
    c = hf.carga(conn, h.FUENTE, _lote())

    d = filas(conn, """SELECT q.destino_id::text, q.relacion, q.metodo, q.licencia_evidencia,
                              q.confidence, q.iou::float, q.start_earliest::text,
                              q.end_latest::text, n.code
                         FROM hist.equivalencia q
                         JOIN hist.interpretation i ON i.id = q.interpretation_id
                         JOIN hist.entity_code n ON n.entity_id = q.polity_id
                                                AND n.scheme = 'hbm_name'
                        WHERE i.key = %s""", INTERP)
    assert d == [(beta, "misma", "nombre_vigencia_iou", "GPL-3.0-only", "possible", 1.0,
                  "0001-01-01", "0101-01-01", "beta")]
    assert c["unidades_casadas"] == 1

    dudas = filas(conn, """SELECT unidad_ref, tipo, licencia_evidencia, candidatos
                             FROM staging.hist_identidad_propuesta
                            WHERE raw_source_id = %s""", INTERP)
    assert [x[:3] for x in dudas] == [("longa", "casamiento_dudoso", "GPL-3.0-only")]
    assert dudas[0][3][0]["polity_id"] == longa

    # Lo que se casa sigue siendo otra fila: ni polities nuevas en la lectura por defecto, ni
    # códigos reservados, ni fusiones.
    assert uno(conn, "SELECT count(*) FROM hist.v_polity") == antes
    assert uno(conn, """SELECT count(*) FROM hist.v_entity_code_interp
                         WHERE interpretacion = %s
                           AND scheme IN ('wikidata', 'ohm_relation', 'wikidata_fuente')""",
               INTERP) == 0
    assert uno(conn, """SELECT codigo FROM hist.shape_de(%s, '1900-01-01')
                         WHERE src_ref = 'hbm:world_1900:fiji'""", INTERP) == "hbm_name:fiji"

    # El segundo run tampoco cambia nada de la identidad.
    assert hf.cambios(hf.carga(conn, h.FUENTE, _lote())) == {}
