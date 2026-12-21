"""asentamientos-publicar (fase 4, I5): la población de los asentamientos como serie del catálogo.

Sin BD: la fila del catálogo (indicador, frecuencia, unidad y expresión, coherentes con las demás
poblaciones totales), el adaptador registrado, el documento estable, una serie por asentamiento
con los años a. C. en negativo, la admisión, la CLI y el orden de la fusión.

Con BD (se saltan sin `DATAMAPS_TEST_DSN`): de punta a punta por `pipeline.run_ingest` sobre la
BD de verdad, cada prueba en una transacción que se revierte (los COMMIT de la carga no confirman
nada: `_SinCommit`) y con `lock_timeout`. Siembran asentamientos y su población (y vacían en la
transacción la de la fuente, para no publicar la de verdad), así que solo corren en una BD
desechable (baseline + migraciones; se saltan con más de 100.000 observaciones). En el CI van en
el job `bd-desde-cero`:

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_asentamientos_publicar.py
"""

from __future__ import annotations

import inspect
import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from datamaps_ingest import asentamientos_publicar as ap
from datamaps_ingest import cli, indicadores, load, pipeline

# ── Sin BD ──────────────────────────────────────────────────────────────────────────


def test_la_fila_del_catalogo() -> None:
    e = ap.entrada_catalogo()
    assert (e.source_id, e.serie_externa) == (ap.FUENTE, ap.RECURSO)
    assert e.indicador == "poblacion"
    assert e.periodicidad == "anual"
    assert e.unidad_publicada == "personas"
    assert e.dims == {"normalizacion": "total"}
    assert e.factor_canonico == 1.0
    assert not e.nivel_filtro


def test_misma_unidad_que_las_demas_poblaciones_de_su_celda() -> None:
    """La app mezcla en el selector las series de una celda (indicador, expresión): todas en
    personas, y ningún conflicto de unidad en el catálogo por esta fila."""
    e = ap.entrada_catalogo()
    filas = pipeline.load_series_catalog()
    otras = [r for r in filas if r.indicador == e.indicador
             and r.clave_dimensiones == e.clave_dimensiones and r.source_id != e.source_id]
    assert otras, "debería haber otras poblaciones totales en el catálogo"
    assert {r.unidad_publicada for r in otras} == {e.unidad_publicada}
    assert (e.indicador, e.clave_dimensiones) not in pipeline.conflictos_de_unidad([*filas, e])


def test_solo_la_publica_su_comando() -> None:
    """Ni en SOURCES (adapters-sync, el worker, la pantalla de procesos) ni en series_catalog.csv
    (series-ingest): `series-ingest --source wikidata_asentamientos` manda a su comando."""
    assert ap.FUENTE not in indicadores.SOURCES
    assert not any(isinstance(f, ap.AsentamientosPoblacionSource)
                   for f in indicadores.SOURCES.values())
    assert ap.FUENTE not in {r.source_id for r in pipeline.load_series_catalog()}
    with pytest.raises(KeyError, match=ap.COMANDO):
        indicadores.get_source(ap.FUENTE)
    r = CliRunner().invoke(cli.main, ["series-ingest", "--source", ap.FUENTE])
    assert r.exit_code != 0 and ap.COMANDO in r.output
    assert ap.AsentamientosPoblacionSource.poda_periodos is False


FILAS = [
    ap.Fila("wikidata:Q1", 11, "Uruk", -4501, 40000),
    ap.Fila("wikidata:Q1", 11, "Uruk", -100, 1000),
    ap.Fila("ine_entidad_poblacion:28079000101", 12, "Madrid", 1900, 539835),
    ap.Fila("ine_entidad_poblacion:28079000101", 12, "Madrid", 2020, 3334730),
    ap.Fila(None, 13, "Sin código", 2000, 7),
]


def test_el_documento_es_estable() -> None:
    a, b = ap.documento(FILAS), ap.documento(list(FILAS))
    assert a == b
    cuerpo = json.loads(a)
    assert cuerpo["origen"] == ap.ORIGEN and cuerpo["fuente_id"] == ap.FUENTE
    assert cuerpo["nivel"] == ap.NIVEL
    assert cuerpo["filas"][0] == ["wikidata:Q1", 11, "Uruk", -4501, 40000]
    assert ap.documento(FILAS[:-1]) != a


def test_una_serie_por_asentamiento_con_sus_anios() -> None:
    e = ap.entrada_catalogo()
    series = ap.series_de(json.loads(ap.documento(FILAS)), e)
    assert [s.cod for s in series] == ["P1082.wikidata:Q1",
                                       "P1082.ine_entidad_poblacion:28079000101",
                                       "P1082.entidad:id:13"]
    uruk = series[0]
    assert uruk.nombre == f"{e.nombre} · Uruk"
    assert (uruk.nivel, uruk.codigo_ine, uruk.metadata, uruk.unidad) == (
        ap.NIVEL, "wikidata:Q1", {}, "personas")
    assert [(d.anyo, d.periodo, d.periodo_codigo, d.valor, d.fecha) for d in uruk.datos] == [
        (-4501, "-4501", "A", 40000.0, None), (-100, "-100", "A", 1000.0, None)]
    assert series[2].codigo_ine is None


def test_sin_codigo_no_se_publica_y_queda_para_revisar() -> None:
    fuente = ap.AsentamientosPoblacionSource()
    e = ap.entrada_catalogo()
    con, sin = ap.series_de(json.loads(ap.documento(FILAS)), e)[1:]
    assert fuente.admitir(con, e, None) is pipeline.PUBLICAR
    adm = fuente.admitir(sin, e, None)
    assert adm.decision == "no_mapeable" and ap.NIVEL in adm.motivo


class _Cursor:
    def __init__(self, filas: list[tuple]) -> None:
        self.filas, self.ejecutadas = filas, []

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self.ejecutadas.append((sql, params))

    def fetchall(self) -> list[tuple]:
        return self.filas


class _Conn:
    def __init__(self, filas: list[tuple]) -> None:
        self.cur = _Cursor(filas)

    def cursor(self) -> _Cursor:
        return self.cur


def test_fetch_serializa_lo_que_leyo_preparar_ctx() -> None:
    fuente = ap.AsentamientosPoblacionSource()
    e = ap.entrada_catalogo()
    with pytest.raises(RuntimeError, match="sin preparar_ctx"):
        fuente.fetch(None, e, {})
    conn = _Conn([(f.codigo, f.entidad_id, f.nombre, f.anyo, f.valor) for f in FILAS])
    assert fuente.preparar_ctx(conn) is None
    sql, params = conn.cur.ejecutadas[0]
    assert "geo.asentamiento_poblacion" in sql and params == {"fuente": ap.FUENTE,
                                                              "nivel": ap.NIVEL}
    url, resp, payload = fuente.fetch(None, e, {})
    assert url == ap.URL and resp.content == ap.documento(FILAS) and resp.status is None
    assert payload == json.loads(ap.documento(FILAS))
    # Lo leído se consume: una segunda descarga sin leer otra vez falla.
    with pytest.raises(RuntimeError, match="sin preparar_ctx"):
        fuente.fetch(None, e, {})
    fuente.preparar_ctx(_Conn([]))
    with pytest.raises(RuntimeError, match="nada que publicar"):
        fuente.fetch(None, e, {})


def test_la_cli_no_admite_dry_run_y_podar() -> None:
    r = CliRunner().invoke(cli.main, ["asentamientos-publicar", "--dry-run", "--podar"])
    assert r.exit_code != 0 and "se excluyen" in r.output


class _ConnAnalizar(_Conn):
    def __init__(self) -> None:
        super().__init__([])
        self.momentos: list[str] = []
        self.cur.execute = lambda sql, params=None: self.momentos.append(sql)  # type: ignore

    def commit(self) -> None:
        self.momentos.append("COMMIT")


def test_analizar_hace_analyze_de_las_dos_tablas_con_un_commit_cada_una() -> None:
    conn = _ConnAnalizar()
    ap.analizar(conn)
    assert set(ap.TABLAS_ANALIZAR) == {"indicadores.fuente_serie", "indicadores.observacion"}
    assert [m for m in conn.momentos if not m.startswith("SET LOCAL lock_timeout")] == [
        "ANALYZE indicadores.fuente_serie", "COMMIT", "ANALYZE indicadores.observacion", "COMMIT"]
    assert conn.momentos[0].startswith("SET LOCAL lock_timeout")


def test_la_cli_analiza_tras_publicar_y_antes_del_catalogo() -> None:
    """Tras soltar el candado (fuera de la transacción de la pasada), siempre que se publique
    (el simulacro sale antes), y antes de refrescar el catálogo, que también lo aprovecha."""
    fuente = inspect.getsource(cli.asentamientos_publicar_cmd.callback)
    i = fuente.index("ap.analizar(conn)")
    assert fuente.index("ap.soltar_candado(conn)") < i < fuente.index("pipeline.refrescar_catalogo")
    assert fuente.index("SIMULACRO") < i
    assert i < fuente.index("if sin_refrescar")


def test_la_fusion_usa_el_criterio_de_la_publicacion() -> None:
    """La fusión no nombra la fuente: pregunta a este módulo qué es dato propio y qué es lo
    publicado, y borra lo publicado de la absorbida antes que la entidad."""
    fuente = inspect.getsource(load.fusionar_asentamientos)
    assert "asentamientos_publicar.entidades_con_datos_propios(cur, list(destino))" in fuente
    assert "asentamientos_publicar.borrar_de_absorbidas(cur)" in fuente
    assert fuente.index("borrar_de_absorbidas") < fuente.index("DELETE FROM geo.entidad e")
    assert ap.FUENTE not in fuente.split("con_datos =")[1].split("\n")[0]


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")
UMBRAL_BD_DESECHABLE = 100_000
PREFIJO = "prueba_i5"


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN, options="-c lock_timeout=2s") as c:
        try:
            yield c
        finally:
            c.rollback()


def _es_bd_con_datos(conn) -> bool:
    estimadas = conn.execute(
        "SELECT reltuples FROM pg_class WHERE oid = 'indicadores.observacion'::regclass"
    ).fetchone()[0]
    if estimadas is not None and estimadas > UMBRAL_BD_DESECHABLE:
        return True
    return conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT %s) x",
        (UMBRAL_BD_DESECHABLE + 1,)).fetchone()[0] > UMBRAL_BD_DESECHABLE


@pytest.fixture
def bd(conn):
    """Una BD desechable con la 172 (nivel asentamiento) y la 176, sin la población de la fuente
    ni lo publicado de ella (se vacían dentro de la transacción)."""
    if _es_bd_con_datos(conn):
        pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): solo en una BD "
                    "desechable")
    if not conn.execute("SELECT to_regclass('indicadores.frecuencia') IS NOT NULL AND EXISTS ("
                        "SELECT 1 FROM indicadores.nivel_esquema WHERE nivel = %s)",
                        (ap.NIVEL,)).fetchone()[0]:
        pytest.skip("la BD no está en la 176 (o le falta el nivel asentamiento de la 172)")
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM raw.raw_sources WHERE source_id = %s)",
                        (ap.FUENTE,)).fetchone()[0]:
        pytest.skip(f"{ap.FUENTE} no está en raw.raw_sources (falta catalog-load)")
    conn.execute(
        "DELETE FROM indicadores.observacion o USING indicadores.fuente_serie fs"
        " WHERE fs.id = o.serie_id AND fs.source_id = %s", (ap.FUENTE,))
    conn.execute("DELETE FROM geo.asentamiento_poblacion WHERE fuente_id = %s", (ap.FUENTE,))
    return conn


@dataclass
class Siembra:
    ent: dict[str, int] = field(default_factory=dict)
    cod: dict[str, str] = field(default_factory=dict)


def _asentamiento(conn, s: Siembra, clave: str, con_codigo: bool = True,
                  poblacion_ref: int = 1000) -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'asentamiento')",
                 (ent,))
    eid = conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'asentamiento', %s, %s, %s) RETURNING id",
        (ent, f"{PREFIJO} · {clave}", PREFIJO, str(ent))).fetchone()[0]
    esquema = conn.execute("SELECT esquema FROM indicadores.nivel_esquema WHERE nivel = %s",
                           (ap.NIVEL,)).fetchone()[0]
    if con_codigo:
        s.cod[clave] = f"{PREFIJO}:{uuid.uuid4().hex[:12]}"
        conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)"
                     " VALUES (%s, %s, %s, false)", (eid, esquema, s.cod[clave]))
    # Lo que la fusión necesita del asentamiento (sin punto dibujable: no casa por nombre).
    conn.execute("INSERT INTO geo.asentamiento (entidad_id, clase, poblacion_ref, dibujable,"
                 " fuente_id) VALUES (%s, 'ciudad', %s, false, %s)",
                 (eid, poblacion_ref, ap.FUENTE))
    s.ent[clave] = eid
    return eid


def _poblacion(conn, entidad: int, anyo: int, valor: int) -> None:
    conn.execute("INSERT INTO geo.asentamiento_poblacion (entidad_id, anyo, valor, fuente_id)"
                 " VALUES (%s, %s, %s, %s)", (entidad, anyo, valor, ap.FUENTE))


def _siembra(conn) -> Siembra:
    s = Siembra()
    a = _asentamiento(conn, s, "uruk", poblacion_ref=10)
    b = _asentamiento(conn, s, "madrid", poblacion_ref=3_000_000)
    c = _asentamiento(conn, s, "sin_codigo", con_codigo=False)
    for anyo, valor in ((-4501, 40000), (-1, 100), (1, 120), (2020, 3)):
        _poblacion(conn, a, anyo, valor)
    _poblacion(conn, b, 1900, 539835)
    _poblacion(conn, c, 2000, 7)
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    return s


class _SinCommit:
    """La conexión de la prueba para run_ingest: sus COMMIT no confirman nada y su ROLLBACK
    vuelve al punto de guardado de antes de la carga (como en test_frecuencia_fecha)."""

    def __init__(self, conn: Any) -> None:
        self._c = conn
        conn.execute("SAVEPOINT antes_de_cargar")

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        self._c.execute("ROLLBACK TO SAVEPOINT antes_de_cargar")

    def __getattr__(self, nombre: str) -> Any:
        return getattr(self._c, nombre)


def _publicar(conn, tmp_path: Path) -> pipeline.IngestResult:
    ap.asegurar_edicion(conn)
    return pipeline.run_ingest(_SinCommit(conn), None, ap.AsentamientosPoblacionSource(),
                               ap.entrada_catalogo(), tmp_path,
                               bitacora=pipeline.RunLogger(conn))


def _publicadas(conn) -> dict[tuple[str, str], tuple]:
    """(código, periodo) → (valor, entidad, fecha, anyo, ctid) de lo publicado."""
    return {(c, p): (v, e, f, a, t) for c, p, v, e, f, a, t in conn.execute(
        "SELECT o.codigo_ine, o.periodo, o.valor, o.entidad_id, o.fecha::text, o.anyo,"
        "       o.ctid::text"
        "  FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id"
        " WHERE fs.source_id = %s", (ap.FUENTE,))}


@con_bd
def test_bd_publica_como_cualquier_serie(bd, tmp_path: Path) -> None:
    conn = bd
    s = _siembra(conn)
    res = _publicar(conn, tmp_path)
    assert (res.series_total, res.series_publicadas, res.series_no_mapeadas) == (3, 2, 1)
    assert res.observaciones == 5 and res.snapshot_nuevo
    pub = _publicadas(conn)
    u, m = s.cod["uruk"], s.cod["madrid"]
    # Una por (asentamiento, año), con su entidad, su fecha (el 1 de enero, también a. C.; sin
    # año 0: el 1 a. C. es el -1) y su valor.
    assert {k: v[:4] for k, v in pub.items()} == {
        (u, "-4501"): (40000.0, s.ent["uruk"], "4501-01-01 BC", -4501),
        (u, "-1"): (100.0, s.ent["uruk"], "0001-01-01 BC", -1),
        (u, "1"): (120.0, s.ent["uruk"], "0001-01-01", 1),
        (u, "2020"): (3.0, s.ent["uruk"], "2020-01-01", 2020),
        (m, "1900"): (539835.0, s.ent["madrid"], "1900-01-01", 1900),
    }
    # La serie: la del catálogo, con la licencia de la fuente tal como está registrada.
    serie = conn.execute(
        "SELECT fs.indicador, fs.nivel, fs.unidad, fs.periodicidad, fs.frecuencia,"
        "       fs.dimensiones, fs.metadata, fs.calculo, fs.url, fs.nombre, fs.licencia,"
        "       fs.atribucion, fs.atribucion_requerida, rs.license,"
        "       rs.provider || ' — ' || rs.name,"
        "       rs.attribution_required,"
        "       (fs.redistribuible, fs.derivable, fs.comercial, fs.copyleft) IS NULL"
        "  FROM indicadores.fuente_serie fs JOIN raw.raw_sources rs ON rs.source_id = fs.source_id"
        " WHERE fs.source_id = %s AND fs.serie_externa = %s",
        (ap.FUENTE, f"{ap.RECURSO}.{u}")).fetchone()
    assert serie[:10] == ("poblacion", ap.NIVEL, "personas", "anual", "anual",
                          {"normalizacion": "total"}, {}, "observado", ap.URL,
                          f"{ap.entrada_catalogo().nombre} · {PREFIJO} · uruk")
    assert serie[10:13] == serie[13:16]
    assert serie[16] is True  # sin excepciones: hereda los flags de la fuente
    # La procedencia: cada observación, del snapshot del documento del origen y de un run
    # publicado de la fuente.
    proc = conn.execute(
        "SELECT DISTINCT d.source_id, d.document_url, r.status, r.source_id, s.content_size_bytes"
        "  FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id"
        "  JOIN raw.raw_snapshots s ON s.id = o.snapshot_id"
        "  JOIN raw.raw_documents d ON d.id = s.document_id"
        "  JOIN staging.normalization_runs r ON r.id = o.run_id"
        " WHERE fs.source_id = %s", (ap.FUENTE,)).fetchall()
    assert len(proc) == 1
    assert proc[0][:4] == (ap.FUENTE, ap.URL, "published", ap.FUENTE)
    assert conn.execute("SELECT count(*) FROM staging.unmapped_raw_records"
                        " WHERE source_id = %s AND raw_pointer->>'serie' LIKE %s",
                        (ap.FUENTE, f"{ap.RECURSO}.entidad:id:%")).fetchone()[0] == 1
    # La edición: dataset y dataset_version de la fuente, una sola vez.
    assert conn.execute("SELECT dv.dataset, dv.vintage, dv.estado"
                        "  FROM indicadores.dataset_version dv WHERE dv.source_id = %s",
                        (ap.FUENTE,)).fetchall() == [
        (ap.EDICION.dataset, ap.EDICION.vintage, "vigente")]
    c = ap.comprobar(conn, ap.entrada_catalogo())
    assert (c.publicadas, c.origen, c.sin_publicar, c.series, c.entidades) == (5, 6, 1, 2, 2)
    assert (c.sin_fila, c.valor_distinto, c.entidad_distinta, c.sin_fecha, c.fecha_mal,
            c.anyo_cero, c.anyo_min, c.anyo_max) == (0, 0, 0, 0, 0, 0, -4501, 2020)
    assert not c.ok  # la del asentamiento sin código no está


@con_bd
def test_bd_dos_pasadas_no_cambian_nada(bd, tmp_path: Path) -> None:
    conn = bd
    _siembra(conn)
    _publicar(conn, tmp_path)
    antes = _publicadas(conn)
    series = conn.execute("SELECT count(*) FROM indicadores.fuente_serie WHERE source_id = %s",
                          (ap.FUENTE,)).fetchone()[0]
    assert ap.asegurar_edicion(conn) == {"dataset": False, "edicion": False}
    d = ap.diferencias(conn, ap.entrada_catalogo())
    # La del asentamiento sin código no cuenta como nueva: nunca se publica.
    assert (d.nuevas, d.corregidas, d.iguales, d.sobrantes, d.sin_codigo, d.edicion) == (
        0, 0, 5, 0, 1, True)
    res = _publicar(conn, tmp_path)
    assert not res.snapshot_nuevo and res.observaciones == 5
    # Ni una observación reescrita (mismo ctid) y ninguna serie más.
    assert _publicadas(conn) == antes
    assert conn.execute("SELECT count(*) FROM indicadores.fuente_serie WHERE source_id = %s",
                        (ap.FUENTE,)).fetchone()[0] == series


@con_bd
def test_bd_fila_nueva_corregida_y_borrada(bd, tmp_path: Path) -> None:
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    antes = _publicadas(conn)
    u, m = s.cod["uruk"], s.cod["madrid"]
    _poblacion(conn, s.ent["madrid"], 2020, 3334730)                        # nueva
    conn.execute("UPDATE geo.asentamiento_poblacion SET valor = 541000 WHERE entidad_id = %s"
                 " AND anyo = 1900", (s.ent["madrid"],))                    # corregida
    conn.execute("DELETE FROM geo.asentamiento_poblacion WHERE entidad_id = %s AND anyo = 2020",
                 (s.ent["uruk"],))                                           # borrada
    nuevo = _asentamiento(conn, s, "nueva")                                  # asentamiento nuevo
    _poblacion(conn, nuevo, 1500, 10)
    e = ap.entrada_catalogo()
    d = ap.diferencias(conn, e)
    assert (d.nuevas, d.corregidas, d.iguales, d.sobrantes) == (2, 1, 3, 1)
    res = _publicar(conn, tmp_path)
    assert res.snapshot_nuevo and res.series_publicadas == 3
    pub = _publicadas(conn)
    assert pub[(m, "2020")][0] == 3334730.0
    assert pub[(m, "1900")][0] == 541000.0
    assert pub[(s.cod["nueva"], "1500")][:2] == (10.0, nuevo)
    # La que ya no está en el origen NO se borra sola: se lista.
    assert pub[(u, "2020")][0] == antes[(u, "2020")][0]
    assert ap.sobrantes(conn, e) == (1, [(u, "2020", 3.0)])
    c = ap.comprobar(conn, e)
    assert (c.sin_fila, c.valor_distinto, c.sin_publicar) == (1, 0, 1)
    assert not c.ok  # por la del asentamiento sin código, no por la que sobra:
    conn.execute("DELETE FROM geo.asentamiento_poblacion WHERE entidad_id = %s",
                 (s.ent["sin_codigo"],))
    assert ap.comprobar(conn, e).ok
    assert ap.podar(conn, e) == (1, 0)
    assert (u, "2020") not in _publicadas(conn)
    assert ap.sobrantes(conn, e) == (0, [])
    assert ap.comprobar(conn, e).sin_fila == 0


@con_bd
def test_bd_un_corte_no_deja_nada_a_medias(bd, tmp_path: Path, monkeypatch) -> None:
    """Si la carga se corta a mitad (aquí, al escribir la segunda serie), no queda nada publicado
    de esa pasada (una transacción); la pasada siguiente lo publica todo. (El run `failed` lo
    escribe la bitácora por su conexión lateral: aquí va por la de la prueba y se revierte con
    el resto.)"""
    conn = bd
    _siembra(conn)
    real = pipeline._upsert_observaciones
    llamadas = {"n": 0}

    def cortar(*a: Any, **kw: Any) -> int:
        llamadas["n"] += 1
        if llamadas["n"] == 2:
            raise KeyboardInterrupt("corte")
        return real(*a, **kw)

    monkeypatch.setattr(pipeline, "_upsert_observaciones", cortar)
    with pytest.raises(KeyboardInterrupt):
        _publicar(conn, tmp_path)
    assert _publicadas(conn) == {}
    monkeypatch.setattr(pipeline, "_upsert_observaciones", real)
    res = _publicar(conn, tmp_path)
    assert res.observaciones == 5 and len(_publicadas(conn)) == 5


def _serie_de_otra_fuente(conn, entidad: int, codigo: str) -> int:
    """Una serie de OTRA fuente al nivel asentamiento con una observación de `entidad`, con el
    mismo recurso en su `serie_externa` (solo la fuente la distingue de lo publicado)."""
    fuente = conn.execute(
        "SELECT source_id FROM raw.raw_sources WHERE source_id <> %s"
        " AND coalesce(btrim(license), '') <> '' ORDER BY 1 LIMIT 1", (ap.FUENTE,)).fetchone()[0]
    sid = conn.execute(
        "INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
        " licencia, nivel, periodicidad) VALUES (%s, %s, 'poblacion', 'otra', 'CC BY 4.0',"
        " %s, 'anual') RETURNING id",
        (fuente, f"{ap.RECURSO}.{PREFIJO}.otra", ap.NIVEL)).fetchone()[0]
    snap = conn.execute("SELECT snapshot_id FROM indicadores.observacion WHERE entidad_id = %s"
                        " LIMIT 1", (entidad,)).fetchone()[0]
    conn.execute("INSERT INTO indicadores.observacion (serie_id, nivel, codigo_ine, periodo, anyo,"
                 " periodo_codigo, valor, snapshot_id, entidad_id)"
                 " VALUES (%s, %s, %s, '1999', 1999, 'A', 5, %s, %s)",
                 (sid, ap.NIVEL, codigo, snap, entidad))
    return sid


def _de_otras_fuentes(conn, entidad: int) -> int:
    return conn.execute(
        "SELECT count(*) FROM indicadores.observacion o JOIN indicadores.fuente_serie fs"
        " ON fs.id = o.serie_id WHERE o.entidad_id = %s AND fs.source_id <> %s",
        (entidad, ap.FUENTE)).fetchone()[0]


@con_bd
def test_bd_la_fusion_sigue_funcionando_tras_publicar(bd, tmp_path: Path) -> None:
    """Por `fusionar_asentamientos` de verdad, con los dos asentamientos publicados: la absorbida
    (Uruk) se funde en la superviviente (Madrid), lo publicado de la absorbida se va con ella y
    la pasada siguiente deja el catálogo igual que la tabla (sus años, en la superviviente)."""
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    n = load.fusionar_asentamientos(conn, mismos=[(s.ent["uruk"], s.ent["madrid"])])
    assert (n["fusionadas"], n["con_datos_propios"], n["observaciones_borradas"]) == (1, 0, 4)
    assert conn.execute("SELECT count(*) FROM geo.entidad WHERE id = %s",
                        (s.ent["uruk"],)).fetchone()[0] == 0
    assert set(_publicadas(conn)) == {(s.cod["madrid"], "1900")}
    e = ap.entrada_catalogo()
    d = ap.diferencias(conn, e)
    assert (d.nuevas, d.iguales, d.sobrantes) == (4, 1, 0)  # los años de Uruk, ya en Madrid
    _publicar(conn, tmp_path)
    m = s.cod["madrid"]
    assert {k: v[:2] for k, v in _publicadas(conn).items()} == {
        (m, "-4501"): (40000.0, s.ent["madrid"]), (m, "-1"): (100.0, s.ent["madrid"]),
        (m, "1"): (120.0, s.ent["madrid"]), (m, "2020"): (3.0, s.ent["madrid"]),
        (m, "1900"): (539835.0, s.ent["madrid"])}
    c = ap.comprobar(conn, e)
    assert (c.sin_fila, c.valor_distinto, c.sin_publicar, c.sin_codigo) == (0, 0, 1, 1)
    # La serie de Uruk se ha quedado vacía: la poda la quita.
    assert ap.podar(conn, e) == (0, 1)


@con_bd
def test_bd_la_fusion_se_sigue_negando_con_datos_de_otra_fuente(bd, tmp_path: Path) -> None:
    """Una absorbida con observaciones de OTRA fuente no se funde (como hoy) y no se toca nada."""
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    _serie_de_otra_fuente(conn, s.ent["uruk"], s.cod["uruk"])
    antes = _publicadas(conn)
    n = load.fusionar_asentamientos(conn, mismos=[(s.ent["uruk"], s.ent["madrid"])])
    assert (n["fusionadas"], n["con_datos_propios"]) == (0, 1)
    assert _publicadas(conn) == antes
    assert _de_otras_fuentes(conn, s.ent["uruk"]) == 1


@con_bd
def test_bd_borrar_de_absorbidas_no_toca_otras_fuentes(bd, tmp_path: Path) -> None:
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    _serie_de_otra_fuente(conn, s.ent["uruk"], s.cod["uruk"])
    with conn.cursor() as cur:
        assert ap.entidades_con_datos_propios(cur, [s.ent["uruk"], s.ent["madrid"]]) == {
            s.ent["uruk"]}
        cur.execute("CREATE TEMP TABLE tmp_fusion (origen bigint, destino bigint) ON COMMIT DROP")
        cur.execute("INSERT INTO tmp_fusion VALUES (%s, %s)", (s.ent["uruk"], s.ent["madrid"]))
        assert ap.borrar_de_absorbidas(cur) == 4
    assert _de_otras_fuentes(conn, s.ent["uruk"]) == 1
    assert set(_publicadas(conn)) == {(s.cod["madrid"], "1900")}


def _esquema(conn) -> str:
    return conn.execute("SELECT esquema FROM indicadores.nivel_esquema WHERE nivel = %s",
                        (ap.NIVEL,)).fetchone()[0]


@con_bd
def test_bd_un_codigo_nuevo_que_ordena_antes(bd, tmp_path: Path) -> None:
    """Dos códigos vigentes: la serie es la del primero (primario y luego el menor). El simulacro
    anuncia lo que se reemplaza; tras publicar con el nuevo, lo del viejo es REEMPLAZADO (no
    sobrante): mientras siga, la comprobación es falsa (duplicados), y quitarlo no pierde nada."""
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    conn.execute("DELETE FROM geo.asentamiento_poblacion WHERE entidad_id = %s",
                 (s.ent["sin_codigo"],))  # que la comprobación dependa solo de los duplicados
    viejo, nuevo = s.cod["uruk"], "aaa_prueba_i5:1"
    conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)"
                 " VALUES (%s, %s, %s, false)", (s.ent["uruk"], _esquema(conn), nuevo))
    e = ap.entrada_catalogo()
    d = ap.diferencias(conn, e)
    assert (d.nuevas, d.iguales, d.por_reemplazar, d.sobrantes) == (4, 1, 4, 0)
    _publicar(conn, tmp_path)
    pub = _publicadas(conn)
    assert {p for c, p in pub if c == nuevo} == {"-4501", "-1", "1", "2020"}
    assert ap.sobrantes(conn, e) == (0, [])
    c = ap.comprobar(conn, e)
    assert (c.duplicados, c.reemplazadas, c.sin_fila, c.sin_publicar) == (4, 4, 0, 0)
    assert not c.ok
    assert ap.quitar_reemplazadas(conn, e) == (4, 1)
    assert {c for c, _p in _publicadas(conn)} == {nuevo, s.cod["madrid"]}
    assert conn.execute("SELECT count(*) FROM indicadores.fuente_serie WHERE source_id = %s"
                        " AND serie_externa = %s", (ap.FUENTE, f"{ap.RECURSO}.{viejo}")
                        ).fetchone()[0] == 0
    c = ap.comprobar(conn, e)
    assert (c.duplicados, c.reemplazadas) == (0, 0) and c.ok
    d = ap.diferencias(conn, e)
    assert (d.nuevas, d.corregidas, d.sobrantes, d.por_reemplazar) == (0, 0, 0, 0)


@con_bd
def test_bd_duplicados_hacen_falsa_la_comprobacion(bd, tmp_path: Path) -> None:
    """Pase lo que pase, dos observaciones publicadas del mismo (entidad, año) hacen falsa la
    comprobación, aunque la otra no la explique el origen (una segunda serie a mano)."""
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    conn.execute("DELETE FROM geo.asentamiento_poblacion WHERE entidad_id = %s",
                 (s.ent["sin_codigo"],))
    e = ap.entrada_catalogo()
    assert ap.comprobar(conn, e).ok
    sid = conn.execute(
        "INSERT INTO indicadores.fuente_serie (source_id, serie_externa, indicador, nombre,"
        " licencia, nivel, periodicidad) VALUES (%s, %s, 'poblacion', 'copia', 'CC0-1.0', %s,"
        " 'anual') RETURNING id",
        (ap.FUENTE, f"{ap.RECURSO}.copia_{PREFIJO}", ap.NIVEL)).fetchone()[0]
    conn.execute("INSERT INTO indicadores.observacion (serie_id, nivel, codigo_ine, periodo, anyo,"
                 " periodo_codigo, valor, snapshot_id, entidad_id)"
                 " SELECT %s, nivel, codigo_ine, periodo, anyo, 'A', valor, snapshot_id, entidad_id"
                 "   FROM indicadores.observacion WHERE codigo_ine = %s AND periodo = '1900'",
                 (sid, s.cod["madrid"]))
    c = ap.comprobar(conn, e)
    assert c.duplicados == 1 and not c.ok


@con_bd
def test_bd_un_codigo_cerrado(bd, tmp_path: Path) -> None:
    """El código deja de estar vigente: sus filas van a «sin código» y lo publicado con él sobra."""
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    conn.execute("UPDATE geo.entidad_codigo SET vigencia = '[,2020-01-01)' WHERE entidad_id = %s"
                 " AND codigo = %s", (s.ent["uruk"], s.cod["uruk"]))
    e = ap.entrada_catalogo()
    d = ap.diferencias(conn, e)
    assert (d.sin_codigo, d.nuevas, d.sobrantes) == (5, 0, 4)
    assert ap.sin_codigo(conn)[:2] == (5, 2)
    res = _publicar(conn, tmp_path)
    assert res.series_no_mapeadas == 2
    c = ap.comprobar(conn, e)
    assert (c.sin_fila, c.sin_codigo, c.sin_publicar) == (4, 5, 5)
    assert ap.podar(conn, e) == (4, 1)


@con_bd
def test_bd_la_comprobacion_mira_la_fecha(bd, tmp_path: Path) -> None:
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    e = ap.entrada_catalogo()
    assert ap.comprobar(conn, e).fecha_mal == 0
    conn.execute("UPDATE indicadores.observacion SET fecha = '1999-01-01' WHERE codigo_ine = %s"
                 " AND periodo = '-4501'", (s.cod["uruk"],))
    assert ap.comprobar(conn, e).fecha_mal == 1


@con_bd
def test_bd_la_comprobacion_mira_la_entidad(bd, tmp_path: Path) -> None:
    conn = bd
    s = _siembra(conn)
    _publicar(conn, tmp_path)
    e = ap.entrada_catalogo()
    assert ap.comprobar(conn, e).entidad_distinta == 0
    conn.execute("UPDATE indicadores.observacion SET entidad_id = %s WHERE codigo_ine = %s"
                 " AND periodo = '1900'", (s.ent["uruk"], s.cod["madrid"]))
    c = ap.comprobar(conn, e)
    assert c.entidad_distinta == 1 and not c.ok


# ── La CLI, con BD ──────────────────────────────────────────────────────────────────


class _Transaccion:
    """La conexión de la prueba para la CLI: COMMIT = soltar y volver a tomar un punto de
    guardado (lo confirmado sigue visible en la prueba), ROLLBACK = volver a él. Todo se revierte
    al final de la prueba."""

    def __init__(self, conn: Any) -> None:
        object.__setattr__(self, "_c", conn)
        conn.execute("SAVEPOINT cli")

    def commit(self) -> None:
        self._c.execute("RELEASE SAVEPOINT cli")
        self._c.execute("SAVEPOINT cli")

    def rollback(self) -> None:
        self._c.execute("ROLLBACK TO SAVEPOINT cli")

    def __getattr__(self, nombre: str) -> Any:
        return getattr(self._c, nombre)

    def __setattr__(self, nombre: str, valor: Any) -> None:
        object.__setattr__(self, nombre, valor)


@pytest.fixture
def cli_en_bd(bd, tmp_path: Path, monkeypatch):
    """La CLI sobre la transacción de la prueba (y su bitácora y su caché)."""
    from contextlib import contextmanager

    @contextmanager
    def conexion(**_kw):
        # El punto de guardado, al abrir: después de lo que haya sembrado la prueba.
        yield _Transaccion(bd)

    @contextmanager
    def bitacora():
        yield pipeline.RunLogger(bd)

    monkeypatch.setattr(cli, "connection", conexion)
    monkeypatch.setattr(pipeline, "run_logger", bitacora)
    monkeypatch.setattr(cli, "CACHE", tmp_path)

    def invocar(*args: str):
        return CliRunner().invoke(cli.main, ["asentamientos-publicar", "--sin-refrescar", *args])
    return invocar


@con_bd
def test_bd_cli_sin_podar_no_borra_nada(bd, cli_en_bd) -> None:
    conn = bd
    s = _siembra(conn)
    r = cli_en_bd()
    assert r.exit_code == 1, r.output  # el asentamiento sin código: se publica el resto y se dice
    assert "⚠ 1 asentamientos (1 filas) sin código vigente del nivel 'asentamiento'" in r.output
    assert f"{s.ent['sin_codigo']} '{PREFIJO} · sin_codigo'" in r.output
    assert "sin código 1" in r.output
    assert "✓ ANALYZE de indicadores.fuente_serie y indicadores.observacion" in r.output
    assert len(_publicadas(conn)) == 5
    conn.execute("DELETE FROM geo.asentamiento_poblacion WHERE entidad_id = %s AND anyo = 2020",
                 (s.ent["uruk"],))
    r = cli_en_bd()
    assert f"sobra {s.cod['uruk']} 2020 = 3" in r.output and "Podadas" not in r.output
    assert (s.cod["uruk"], "2020") in _publicadas(conn)
    r = cli_en_bd("--podar")
    assert "✓ Podadas 1 observaciones" in r.output
    assert (s.cod["uruk"], "2020") not in _publicadas(conn)


@con_bd
def test_bd_cli_reemplaza_sin_podar_lo_del_codigo_viejo(bd, cli_en_bd) -> None:
    conn = bd
    s = _siembra(conn)
    cli_en_bd()
    nuevo = "aaa_prueba_i5:1"
    conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)"
                 " VALUES (%s, %s, %s, false)", (s.ent["uruk"], _esquema(conn), nuevo))
    r = cli_en_bd("--dry-run")
    assert "4 se reemplazan por el código nuevo" in r.output and "0 sobrantes" in r.output
    r = cli_en_bd()
    assert "✓ 4 observaciones reemplazadas por el código nuevo de su asentamiento, borradas (1" \
        in r.output
    assert "duplicadas 0, reemplazadas sin borrar 0, sobran 0" in r.output
    assert {c for c, _p in _publicadas(conn)} == {nuevo, s.cod["madrid"]}


@con_bd
def test_bd_cli_cierra_el_run_de_una_pasada_cortada(bd, cli_en_bd) -> None:
    conn = bd
    _siembra(conn)
    cli_en_bd()
    snap = conn.execute("SELECT o.snapshot_id FROM indicadores.observacion o"
                        " JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id"
                        " WHERE fs.source_id = %s LIMIT 1", (ap.FUENTE,)).fetchone()[0]
    run = conn.execute(
        "INSERT INTO staging.normalization_runs (source_id, snapshot_id, run_kind, agent_name,"
        " parser_version, mapping_version, input_hash, status) VALUES (%s, %s, 'parser', %s,"
        " 'x', 'x', %s, 'running') RETURNING id",
        (ap.FUENTE, snap, ap.AsentamientosPoblacionSource.agent_name, "0" * 64)).fetchone()[0]
    r = cli_en_bd()
    assert "✓ 1 run(s) de una pasada cortada cerrados como fallidos" in r.output
    assert conn.execute("SELECT status FROM staging.normalization_runs WHERE id = %s",
                        (run,)).fetchone()[0] == "failed"
    # Con otra pasada en curso (el candado tomado por otra sesión), no entra.
    import psycopg

    with psycopg.connect(DSN) as otra:
        otra.execute("SELECT pg_advisory_lock(hashtext(%s))", (ap.CANDADO,))
        r = cli_en_bd()
        assert r.exit_code != 0 and "otra asentamientos-publicar está en curso" in r.output


@con_bd
def test_bd_cli_dry_run_es_de_solo_lectura(bd, monkeypatch) -> None:
    """El simulacro lee en una transacción de solo lectura: una escritura dentro falla."""
    from contextlib import contextmanager

    import psycopg

    @contextmanager
    def conexion(**_kw):
        with psycopg.connect(DSN, options="-c lock_timeout=2s") as c:
            yield c

    visto: dict[str, Any] = {}

    def diferencias(conn, entry):
        try:
            conn.execute("UPDATE raw.raw_sources SET updated_at = updated_at WHERE false")
        except psycopg.Error as exc:
            visto["error"] = type(exc).__name__
            conn.rollback()
        return ap.Diferencias()

    monkeypatch.setattr(cli, "connection", conexion)
    monkeypatch.setattr(ap, "diferencias", diferencias)
    r = CliRunner().invoke(cli.main, ["asentamientos-publicar", "--dry-run"])
    assert r.exit_code == 0, r.output
    assert visto == {"error": "ReadOnlySqlTransaction"}


@con_bd
def test_bd_el_cuadre_no_degenera_con_muchas_filas(bd, tmp_path: Path) -> None:
    """Con 2.000 asentamientos y 20.000 filas publicadas, simulacro, sobrantes y comprobación
    tardan segundos (un cruce que recorra el origen por cada observación publicada son minutos:
    lo que pasó en la ronda 2 con la copia del PC)."""
    import time

    conn = bd
    esquema = _esquema(conn)
    conn.execute(f"""
        WITH e AS (
            INSERT INTO public.entities (id, entity_type)
            SELECT gen_random_uuid(), 'asentamiento' FROM generate_series(1, 2000)
            RETURNING id
        ), g AS (
            INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
            SELECT id, 'asentamiento', '{PREFIJO} · masivo', '{PREFIJO}', id::text FROM e
            RETURNING id
        ), k AS (
            INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
            SELECT id, %s, '{PREFIJO}_masivo:' || id, false FROM g RETURNING entidad_id
        )
        INSERT INTO geo.asentamiento_poblacion (entidad_id, anyo, valor, fuente_id)
        SELECT k.entidad_id, a, 1000 + a, %s FROM k, generate_series(1901, 1910) a
    """, (esquema, ap.FUENTE))
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    _publicar(conn, tmp_path)
    conn.execute("ANALYZE indicadores.observacion")
    conn.execute("ANALYZE indicadores.fuente_serie")
    conn.execute("ANALYZE geo.asentamiento_poblacion")
    e = ap.entrada_catalogo()
    t0 = time.monotonic()
    d = ap.diferencias(conn, e)
    n, _ = ap.sobrantes(conn, e)
    c = ap.comprobar(conn, e)
    segundos = time.monotonic() - t0
    assert (d.filas, d.iguales, n, c.publicadas, c.duplicados) == (20000, 20000, 0, 20000, 0)
    assert segundos < 20, f"simulacro + sobrantes + comprobación: {segundos:.1f} s"
