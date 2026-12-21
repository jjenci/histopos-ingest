"""La carga de una fuente con interpretación propia (160), contra Postgres de verdad.

Se salta sin `DATAMAPS_TEST_DB` (la CI no tiene BD). A diferencia de `test_hist_lindes_db.py`,
que vacía `hist.*` y por eso solo corre en una BD `t_*`, esta prueba no vacía nada ni confirma
nada: corre entera dentro de UNA transacción que acaba en ROLLBACK, así que no deja rastro ni
aunque se mate a medias, y vale en cualquier BD en la 160 cuya interpretación de juguete esté
vacía (si no lo está, falla y lo dice). `carga()` hace `commit()`/`rollback()`: `_Conexion`
los convierte en savepoints, y un `dry_run` sigue deshaciendo lo suyo de verdad.

La fuente es de juguete y el `Lote` se construye a mano (cajas en el Atlántico Sur, lejos de
toda linde real), sin adaptador: lo que se prueba es la tubería común sobre la interpretación
real `cliopatria` (o `historical_basemaps`, la de instantáneas).
"""
from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import psycopg
import pytest
from shapely.geometry import box, mapping

from datamaps_ingest import hist_fuentes as hf
from datamaps_ingest.hist_fuentes import (
    EvidenciaIdentidad,
    FilaInforme,
    Fuente,
    Linde,
    Lote,
    Nombre,
    Propuesta,
    Relacion,
    Unidad,
    Vigencia,
)

DSN = os.environ.get("DATAMAPS_TEST_DB")
pytestmark = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DB (integracion con BD)")

CLIO = Fuente(
    source_id="cliopatria", interpretacion="cliopatria", titulo="Juguete", autor="pruebas",
    url="https://example.org/juguete", licencia_spdx="CC-BY-4.0",
    atribucion="Juguete, CC BY 4.0", esquema="cliopatria", prefijo_src="cliopatria:",
)
HBM = replace(CLIO, source_id="historical_basemaps", interpretacion="historical_basemaps",
              licencia_spdx="GPL-3.0-only", atribucion="Juguete, GPL-3.0", esquema="hbm_name",
              prefijo_src="hbm:", casa_por_nombre=False)
SIGLO_XIX = Vigencia("1800-01-01", "1800-01-01", "1900-01-01", "1900-01-01")
#: Lo que dejaría rastro si la prueba confirmase algo.
TABLAS = ("hist.polity", "hist.territory", "hist.territory_shape", "hist.tie", "hist.entity_name",
          "hist.entity_code", "hist.relation", "hist.assertion", "hist.source",
          "hist.fuente_informe", "hist.equivalencia", "staging.hist_identidad_propuesta",
          "public.entities", "geo.entidad", "geo.entidad_codigo", "geo.entidad_frontera")


class _Conexion:
    """Una conexión cuyo `commit`/`rollback` son savepoints de una transacción exterior.

    `carga()` se comporta igual (confirma, o deshace lo suyo con `dry_run`), pero nada llega a
    confirmarse de verdad. `cursor().connection` es la conexión real: los SAVEPOINT por fila de
    `_escribe_lindes` se anidan como en producción.
    """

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
            for f in (CLIO, HBM):
                cur.execute("""SELECT count(*) FROM hist.interpretation_assertion ia
                                 JOIN hist.interpretation i ON i.id = ia.interpretation_id
                                WHERE i.key = %s""", (f.interpretacion,))
                if cur.fetchone()[0]:
                    pytest.fail(f"la interpretación {f.interpretacion} no está vacía en esta BD")
        try:
            yield _Conexion(real)
        finally:
            real.rollback()


# ── Materiales ────────────────────────────────────────────────────────────────


def caja(x: float, y: float = -40.0, lado: float = 2.0) -> bytes:
    ewkb, motivo = hf.normaliza_geometria(mapping(box(x, y, x + lado, y + lado)))
    assert ewkb is not None, motivo
    return ewkb


def vigencia(ini: int, fin: int, precision: str = "year") -> Vigencia:
    a, b = f"{ini:04d}-01-01", f"{fin:04d}-01-01"
    return Vigencia(a, a, b, b, precision)


def unidad(clave: str, *nombres: str, v: Vigencia = SIGLO_XIX, **kw: Any) -> Unidad:
    return Unidad(clave, [Nombre(n) for n in (nombres or (f"Juguete {clave}",))], v,
                  kind="dataset_unit", **kw)


def linde(clave: str, n: int, geom: bytes, v: Vigencia = SIGLO_XIX, prefijo: str = "cliopatria:",
          **kw: Any) -> Linde:
    return Linde(clave, f"{prefijo}{clave}:{n}", f"fila {clave} {n}", geom, v, **kw)


def lote(*unidades: Unidad, lindes: list[Linde] | None = None, **kw: Any) -> Lote:
    kw.setdefault("version", "v0")
    return Lote(unidades=list(unidades), lindes=lindes or [], **kw)


def lote_base() -> Lote:
    a, b = unidad("A", "Juguete Alfa"), unidad("B", "Juguete Beta")
    return lote(
        a, b,
        lindes=[linde("A", 1, caja(-30)), linde("B", 1, caja(-27))],
        relaciones=[Relacion("A", "B", "vassal_of", "r1", SIGLO_XIX)],
        informe=[FilaInforme("fila A 1", "cargada", nombre="Juguete Alfa", unidad="A"),
                 FilaInforme("fila B 1", "cargada", nombre="Juguete Beta", unidad="B"),
                 FilaInforme("fila C 1", "omitida", "fuera_de_rango", nombre="Juguete Gamma")],
    )


def uno(c: _Conexion, sql: str, *params: Any) -> Any:
    with c.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()[0]


def filas(c: _Conexion, sql: str, *params: Any) -> list[tuple]:
    with c.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def foto(c: _Conexion) -> dict[str, Any]:
    """Todo lo que la carga deja de la interpretación de juguete, sin ids generados."""
    return {
        "polities": sorted(filas(c, """SELECT p.polity_kind, p.start_earliest::text,
                p.end_latest::text, p.note
                                         FROM hist.v_polity_interp p WHERE p.interpretacion =
                                         'cliopatria'""")),
        "lindes": sorted(filas(c, """SELECT src_ref, md5(ST_AsEWKB(geom_core)),
                start_earliest::text,
                                            end_latest::text, certainty, locator
                                       FROM hist.v_shape_interp WHERE interpretacion =
                                       'cliopatria'""")),
        "nombres": sorted(filas(c, """SELECT name, lang, is_primary FROM hist.v_name_interp
                                       WHERE interpretacion = 'cliopatria'""")),
        "codigos": sorted(filas(c, """SELECT scheme, code, is_primary FROM hist.v_entity_code_interp
                                       WHERE interpretacion = 'cliopatria'""")),
        "ties": uno(c, """SELECT count(*) FROM hist.v_tie_interp WHERE interpretacion =
                'cliopatria'"""),
        "relaciones": sorted(filas(c, """SELECT r.src_ref, r.relation_type FROM hist.relation r
                                          JOIN hist.interpretation_assertion ia USING (assertion_id)
                                          JOIN hist.interpretation i ON i.id = ia.interpretation_id
                                         WHERE i.key = 'cliopatria'""")),
        "informe": sorted(filas(c, """SELECT locator, estado, motivo, version FROM
                hist.fuente_informe
                                       WHERE raw_source_id = 'cliopatria'""")),
        "afirmaciones": sorted(filas(c, """SELECT a.locator, a.confidence, a.note FROM
                hist.assertion a
                                             JOIN hist.interpretation_assertion ia ON
                                             ia.assertion_id = a.id
                                             JOIN hist.interpretation i ON i.id =
                                             ia.interpretation_id
                                            WHERE i.key = 'cliopatria'""")),
    }


def polity_defecto(c: _Conexion, nombre: str, qid: str | None, x: float | None,
                   v: Vigencia = SIGLO_XIX) -> str:
    """Una polity de la interpretación por defecto, como las de OHM, con su territorio y linde."""
    with c.cursor() as cur:
        cur.execute("""SELECT a.id FROM hist.assertion a WHERE a.locator = 'prueba: defecto'""")
        fila = cur.fetchone()
        if fila:
            asrt = fila[0]
        else:
            cur.execute("""INSERT INTO hist.assertion (locator, note) VALUES ('prueba: defecto',
                    'prueba')
                           RETURNING id""")
            asrt = cur.fetchone()[0]
            cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id,
                    assertion_id)
                           SELECT id, %s FROM hist.interpretation WHERE is_default""", (asrt,))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('polity') RETURNING id")
        pid = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO hist.polity (entity_id, start_earliest, start_latest, end_earliest,
                                        end_latest, assertion_id)
               VALUES (%s, %s::date, %s::date, %s::date, %s::date, %s)""",
            (pid, *v.puntos(), asrt))
        cur.execute("""INSERT INTO hist.entity_name (entity_id, name, lang, is_primary,
                assertion_id)
                       VALUES (%s, %s, 'en', true, %s)""", (pid, nombre, asrt))
        if qid:
            cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                    assertion_id)
                           VALUES (%s, 'wikidata', %s, true, %s)""", (pid, qid, asrt))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('territory') RETURNING id")
        ter = cur.fetchone()[0]
        cur.execute("INSERT INTO hist.territory (entity_id, territory_kind) VALUES (%s, 'country')",
                    (ter,))
        cur.execute(
            """INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                    start_latest,
                                     end_earliest, end_latest, assertion_id)
               VALUES (%s, %s, 'sovereign_of', %s::date, %s::date, %s::date, %s::date, %s)""",
            (pid, ter, *v.puntos(), asrt))
        if x is not None:
            cur.execute(
                """INSERT INTO hist.territory_shape (territory_id, geom_core, start_earliest,
                        start_latest, end_earliest, end_latest, src_ref, assertion_id)
                   VALUES (%s, ST_GeomFromEWKB(%s), %s::date, %s::date, %s::date, %s::date, %s,
                   %s)""",
                (ter, caja(x), *v.puntos(), f"ohm_relation:9{abs(int(x * 10))}", asrt))
    return str(pid)


def propuestas_todas(c: _Conexion, source: str = "cliopatria") -> list[tuple]:
    """(unidad, tipo, estado, motivo, candidatos): el uuid, o la referencia si no resuelve."""
    return sorted(((u, t, e, m, [x["polity_id"] or x["ref"] for x in cand]) for u, t, e, m, cand in
                   filas(c, """SELECT unidad_ref, tipo, estado, motivo, candidatos
                                 FROM staging.hist_identidad_propuesta
                                WHERE raw_source_id = %s""", source)), key=str)


def propuestas(c: _Conexion, source: str = "cliopatria") -> dict[tuple[str, str], tuple]:
    return {(u, t): (e, m, cand) for u, t, e, m, cand in propuestas_todas(c, source)}


def equivalencias(c: _Conexion) -> list[tuple]:
    return sorted(filas(c, """SELECT destino_id::text, relacion, metodo, confidence, iou
                                FROM hist.equivalencia q
                                JOIN hist.interpretation i ON i.id = q.interpretation_id
                               WHERE i.key = 'cliopatria'"""), key=str)


# ── El ciclo ──────────────────────────────────────────────────────────────────


def test_carga_y_segundo_run_sin_cambios(conn: _Conexion) -> None:
    c = hf.carga(conn, CLIO, lote_base())
    assert c["unidades_nuevas"] == 2
    assert c["lindes_nuevas"] == 2
    assert c["relaciones_escritas"] == 1
    assert c["informe_cargada"] == 2 and c["informe_omitida"] == 1

    f = foto(conn)
    assert [x[0] for x in f["lindes"]] == ["cliopatria:A:1", "cliopatria:B:1"]
    assert f["polities"] == [("dataset_unit", "1800-01-01", "1900-01-01", "")] * 2
    assert f["ties"] == 2
    assert ("cliopatria", "A", True) in f["codigos"]
    assert ("r1", "vassal_of") in f["relaciones"]
    assert ("fila C 1", "omitida", "fuera_de_rango", "v0") in f["informe"]
    # Cada unidad tiene SU territorio, y la fuente su hist.source con la licencia.
    assert uno(conn, """SELECT count(DISTINCT territory_id) FROM hist.v_shape_interp
                         WHERE interpretacion = 'cliopatria'""") == 2
    licencia = uno(conn, "SELECT license FROM hist.source WHERE raw_source_id = 'cliopatria'")
    assert licencia == "CC-BY-4.0"

    # Esto prueba de verdad que el md5 del EWKB de shapely coincide con el de PostGIS: si no
    # coincidiera, cada linde saldría como cambiada en cada carga.
    otra = hf.carga(conn, CLIO, lote_base())
    assert hf.cambios(otra) == {}
    assert otra["lindes_iguales"] == 2
    assert foto(conn) == f


def test_el_md5_de_shapely_es_el_de_postgis(conn: _Conexion) -> None:
    """También con varias partes, agujeros, y coordenadas que no caben justas en un double."""
    from shapely.geometry import Polygon

    donut = Polygon(box(-30.1234567, -40.7654321, -28, -38).exterior.coords,
                    [box(-29.5, -39.5, -29, -39).exterior.coords])
    geoms = [
        caja(-30),
        hf.normaliza_geometria(mapping(donut))[0],
        hf.une_geometrias([caja(-30), caja(-20), caja(-10)]),
    ]
    for g in geoms:
        assert g is not None
        hecho = uno(conn, "SELECT md5(ST_AsEWKB(ST_GeomFromEWKB(%s)))", g)
        assert hecho == hashlib.md5(g).hexdigest()  # noqa: S324


def test_cambio_de_geometria(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    antes = foto(conn)
    ids = dict(filas(conn, """SELECT src_ref, id FROM hist.v_shape_interp
                               WHERE interpretacion = 'cliopatria'"""))
    nuevo = lote_base()
    nuevo.lindes[0] = linde("A", 1, caja(-30, lado=1.5))

    c = hf.carga(conn, CLIO, nuevo)
    assert hf.cambios(c) == {"lindes_cambiadas": 1}
    assert c["lindes_iguales"] == 1
    despues = foto(conn)
    assert despues["lindes"] != antes["lindes"]
    assert [x for x in despues["lindes"] if x[0] == "cliopatria:B:1"] == \
           [x for x in antes["lindes"] if x[0] == "cliopatria:B:1"]
    # Se actualiza en su sitio: el id de la linde es estable.
    assert dict(filas(conn, """SELECT src_ref, id FROM hist.v_shape_interp
                                WHERE interpretacion = 'cliopatria'""")) == ids
    assert uno(conn, """SELECT round(ST_Area(geom_core)::numeric, 2) FROM hist.territory_shape
                         WHERE src_ref = 'cliopatria:A:1'""") == pytest.approx(2.25)
    assert hf.cambios(hf.carga(conn, CLIO, nuevo)) == {}


def test_cambio_de_vigencia_nombre_y_nota(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    nuevo = lote_base()
    nuevo.unidades[0] = unidad("A", "Juguete Alfa nuevo", v=vigencia(1810, 1890))
    nuevo.lindes[0] = replace(nuevo.lindes[0], vigencia=vigencia(1810, 1890), nota="nota nueva")
    c = hf.carga(conn, CLIO, nuevo)
    assert hf.cambios(c) == {"unidades_cambiadas": 1, "nombres_nuevos": 1, "nombres_borrados": 1,
                             "lindes_cambiadas": 1, "afirmaciones_cambiadas": 1}
    assert uno(conn, """SELECT count(*) FROM hist.v_tie_interp WHERE interpretacion = 'cliopatria'
                         AND start_earliest = DATE '1810-01-01'""") == 1
    assert ("fila A 1", "probable", "nota nueva") in foto(conn)["afirmaciones"]
    assert hf.cambios(hf.carga(conn, CLIO, nuevo)) == {}


def test_una_unidad_que_desaparece_se_va_con_todo_lo_suyo(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    a = uno(conn, """SELECT c.entity_id FROM hist.v_entity_code_interp c
                      WHERE c.interpretacion = 'cliopatria' AND c.scheme = 'cliopatria' AND
                      c.code = 'A'""")
    ter = uno(conn, """SELECT territory_id FROM hist.v_tie_interp
                        WHERE interpretacion = 'cliopatria' AND subject_id = %s""", a)
    nodos = uno(conn, "SELECT count(*) FROM public.entities")

    solo_b = lote(unidad("B", "Juguete Beta"), lindes=[linde("B", 1, caja(-27))],
                  informe=[FilaInforme("fila B 1", "cargada", unidad="B")])
    c = hf.carga(conn, CLIO, solo_b)
    assert hf.cambios(c) == {"unidades_borradas": 1, "afirmaciones_borradas": 1}  # la de su linde
    f = foto(conn)
    assert [x[0] for x in f["lindes"]] == ["cliopatria:B:1"]
    assert len(f["polities"]) == 1 and f["ties"] == 1
    assert f["relaciones"] == []
    assert not any(x[1] == "A" for x in f["codigos"])
    assert [x[0] for x in f["nombres"]] == ["Juguete Beta"]
    for tabla, col in (("hist.polity", "entity_id"), ("hist.territory", "entity_id"),
                       ("public.entities", "id")):
        assert uno(conn, f"SELECT count(*) FROM {tabla} WHERE {col} = %s", a) == 0
    assert uno(conn, "SELECT count(*) FROM public.entities WHERE id = %s", ter) == 0
    assert uno(conn, "SELECT count(*) FROM public.entities") == nodos - 2
    assert hf.cambios(hf.carga(conn, CLIO, solo_b)) == {}


def test_una_linde_que_desaparece(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    nuevo = lote_base()
    nuevo.lindes.pop()
    c = hf.carga(conn, CLIO, nuevo)
    assert hf.cambios(c) == {"lindes_borradas": 1, "afirmaciones_borradas": 1}
    assert [x[0] for x in foto(conn)["lindes"]] == ["cliopatria:A:1"]
    assert hf.cambios(hf.carga(conn, CLIO, nuevo)) == {}


def test_el_dry_run_cuenta_de_verdad_y_no_deja_rastro(conn: _Conexion) -> None:
    antes = _recuentos_en(conn)
    c = hf.carga(conn, CLIO, lote_base(), dry_run=True)
    assert c["unidades_nuevas"] == 2 and c["lindes_nuevas"] == 2
    assert _recuentos_en(conn) == antes
    assert foto(conn)["lindes"] == []
    assert uno(conn, "SELECT count(*) FROM hist.source WHERE raw_source_id = 'cliopatria'") == 0
    assert uno(conn, """SELECT count(*) FROM hist.fuente_informe
                         WHERE raw_source_id = 'cliopatria'""") == 0

    # Y sobre datos ya cargados: un dry-run que lo cambiaría todo no cambia nada.
    hf.carga(conn, CLIO, lote_base())
    f = foto(conn)
    c = hf.carga(conn, CLIO, lote(unidad("Z"), lindes=[linde("Z", 1, caja(-10))]), dry_run=True,
                 permitir_borrado=True)
    assert c["unidades_borradas"] == 2 and c["lindes_nuevas"] == 1
    assert foto(conn) == f


def _recuentos_en(c: _Conexion) -> dict[str, int]:
    return {t: uno(c, f"SELECT count(*) FROM {t}") for t in TABLAS}


def test_un_lote_invalido_no_escribe_nada(conn: _Conexion) -> None:
    antes = _recuentos_en(conn)
    malo = lote(unidad("A"), lindes=[linde("A", 1, caja(-30), prefijo="ohm_relation:")])
    with pytest.raises(ValueError, match="prefijo reservado"):
        hf.carga(conn, CLIO, malo)
    assert _recuentos_en(conn) == antes


def test_sin_politica_o_con_la_de_defecto_no_carga(conn: _Conexion) -> None:
    with pytest.raises(hf.SinMigracionError):
        hf.carga(conn, replace(CLIO, interpretacion="estandar"), lote_base())
    with pytest.raises(hf.SinMigracionError):
        hf.carga(conn, replace(CLIO, interpretacion="historical_basemaps"), lote_base())
    with pytest.raises(RuntimeError, match="no está en raw.raw_sources"):
        hf.carga(conn, replace(CLIO, source_id="no_existe"), lote_base())


def test_la_version_y_la_atribucion_quedan_en_la_politica(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote(unidad("A"), lindes=[linde("A", 1, caja(-30))], version="v9",
                              version_ref={"tag": "v9"}, atribucion="Juguete v9, CC BY 4.0"))
    fila = filas(conn, """SELECT version, version_ref, atribucion, cargado_en IS NOT NULL
                            FROM hist.v_interpretacion_licencia WHERE interpretacion =
                            'cliopatria'""")[0]
    assert fila == ("v9", {"tag": "v9"}, "Juguete v9, CC BY 4.0", True)


# ── El comando: captura, raw lake y carga ─────────────────────────────────────


class _AdaptadorDeJuguete:
    FUENTE = CLIO

    def __init__(self, contenido: bytes = b"juguete", error: Exception | None = None) -> None:
        self.contenido, self.error = contenido, error

    def capturar(self, _session: Any, _archivo: Any, _extra: Any = ()) -> hf.Captura:
        if self.error is not None:
            raise self.error
        return hf.Captura(self.contenido, "https://example.org/j.bin", "application/octet-stream",
                          "bin", hf.sha256(self.contenido))

    def normaliza(self, _captura: hf.Captura) -> Lote:
        return lote_base()


@pytest.fixture()
def fijado(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """El adaptador de juguete, con lo que captura fijado como versión de cliopatria."""
    ruta = tmp_path / "versiones.csv"
    ruta.write_text("source_id,version,ref,url,fichero,sha256,bytes,revisado,nota\n"
                    f"cliopatria,v0,r,https://x,j.bin,{hf.sha256(b'juguete')},,2026-11-04,n\n",
                    encoding="utf-8")
    monkeypatch.setattr(hf, "_CSV_VERSIONES", ruta)


def _capturas(c: _Conexion) -> int:
    return uno(c, """SELECT count(*) FROM raw.raw_snapshots s JOIN raw.raw_documents d ON d.id =
            s.document_id """
                  "WHERE d.source_id = 'cliopatria'")


def test_ejecuta_registra_la_captura_y_carga(conn: _Conexion, tmp_path: Any, fijado: None,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hf, "adaptador", lambda _s: _AdaptadorDeJuguete())
    guardar = tmp_path / "copia.bin"
    c = hf.ejecuta("cliopatria", conn, None, cache_dir=tmp_path, guardar=guardar)  # type: ignore[arg-type]
    assert c["lindes_nuevas"] == 2
    assert guardar.read_bytes() == b"juguete"
    assert _capturas(conn) == 1
    assert (tmp_path / "raw" / "cliopatria" / f"{hf.sha256(b'juguete')}.bin").is_file()
    # Lo mismo otra vez: ni otra captura ni cambios.
    c = hf.ejecuta("cliopatria", conn, None, cache_dir=tmp_path)  # type: ignore[arg-type]
    assert hf.cambios(c) == {}
    assert _capturas(conn) == 1


def test_ejecuta_en_simulacro_no_registra_la_descarga(conn: _Conexion, tmp_path: Any, fijado: None,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hf, "adaptador", lambda _s: _AdaptadorDeJuguete())
    c = hf.ejecuta("cliopatria", conn, None, cache_dir=tmp_path, dry_run=True)  # type: ignore[arg-type]
    assert c["lindes_nuevas"] == 2
    assert _capturas(conn) == 0
    assert foto(conn)["lindes"] == []
    assert not (tmp_path / "raw").exists()


def test_una_version_no_fijada_no_toca_nada(conn: _Conexion, tmp_path: Any,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    antes = _recuentos_en(conn)
    malo = _AdaptadorDeJuguete(error=hf.VersionNoFijada("sha256 distinto"))
    monkeypatch.setattr(hf, "adaptador", lambda _s: malo)
    with pytest.raises(hf.VersionNoFijada):
        hf.ejecuta("cliopatria", conn, None, cache_dir=tmp_path)  # type: ignore[arg-type]
    assert _recuentos_en(conn) == antes
    assert _capturas(conn) == 0


def test_lo_que_no_es_el_pin_no_se_ingiere_aunque_el_adaptador_no_lo_mire(
        conn: _Conexion, tmp_path: Any, fijado: None, monkeypatch: pytest.MonkeyPatch) -> None:
    antes = _recuentos_en(conn)
    monkeypatch.setattr(hf, "adaptador", lambda _s: _AdaptadorDeJuguete(b"NO FIJADO"))
    with pytest.raises(hf.VersionNoFijada, match="sha256 fijado"):
        hf.ejecuta("cliopatria", conn, None, cache_dir=tmp_path)  # type: ignore[arg-type]
    assert _recuentos_en(conn) == antes
    assert _capturas(conn) == 0
    assert not (tmp_path / "raw").exists()


def test_cada_anexo_entra_en_el_raw_lake_con_su_url_y_su_extension(
        conn: _Conexion, tmp_path: Any, fijado: None, monkeypatch: pytest.MonkeyPatch) -> None:
    class ConAnexo(_AdaptadorDeJuguete):
        def capturar(self, _session: Any, _archivo: Any, _extra: Any = ()) -> hf.Captura:
            k = super().capturar(_session, _archivo, _extra)
            k.extra = {"paquete": hf.Anexo(b"R", "https://example.org/cshapes.tar.gz",
                                           "application/gzip", "tar.gz", 200)}
            return k

    monkeypatch.setattr(hf, "adaptador", lambda _s: ConAnexo())
    hf.ejecuta("cliopatria", conn, None, cache_dir=tmp_path)  # type: ignore[arg-type]
    assert _capturas(conn) == 2
    assert (tmp_path / "raw" / "cliopatria" / f"{hf.sha256(b'R')}.tar.gz").read_bytes() == b"R"
    assert filas(conn, """SELECT document_url, content_type FROM raw.raw_documents
                           WHERE source_id = 'cliopatria' AND document_url LIKE '%%.tar.gz'""") == [
        ("https://example.org/cshapes.tar.gz", "application/gzip")]
    # Otra vez: ni otra captura ni cambios.
    c = hf.ejecuta("cliopatria", conn, None, cache_dir=tmp_path)  # type: ignore[arg-type]
    assert hf.cambios(c) == {}
    assert _capturas(conn) == 2


def test_un_freno_no_deja_la_captura_registrada(conn: _Conexion, tmp_path: Any, fijado: None,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    class Vacio(_AdaptadorDeJuguete):
        def normaliza(self, _captura: hf.Captura) -> Lote:
            return Lote(version="v0")

    monkeypatch.setattr(hf, "adaptador", lambda _s: Vacio())
    with pytest.raises(hf.FrenoDeSeguridad):
        hf.ejecuta("cliopatria", conn, None, cache_dir=tmp_path)  # type: ignore[arg-type]
    assert _capturas(conn) == 0


# ── El freno de seguridad ─────────────────────────────────────────────────────


def test_un_lote_vacio_no_toca_nada(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    f = foto(conn)
    with pytest.raises(hf.FrenoDeSeguridad, match="vacío"):
        hf.carga(conn, CLIO, Lote(version="v0"))
    assert foto(conn) == f


def test_un_lote_sin_nada_de_lo_que_habia_se_deshace(conn: _Conexion) -> None:
    """Otro parser, otras claves: se borraría toda la capa y se confirmaría."""
    hf.carga(conn, CLIO, lote_base())
    f = foto(conn)
    otro = lote(unidad("Z"), lindes=[linde("Z", 1, caja(-10))])
    with pytest.raises(hf.FrenoDeSeguridad, match="se borrarían") as e:
        hf.carga(conn, CLIO, otro)
    assert e.value.contadores["unidades_borradas"] == 2
    assert foto(conn) == f
    # El simulacro dice lo mismo que diría la carga.
    with pytest.raises(hf.FrenoDeSeguridad):
        hf.carga(conn, CLIO, otro, dry_run=True)
    assert foto(conn) == f


def test_con_el_flag_se_confirma_lo_que_se_iba_a_frenar(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    c = hf.carga(conn, CLIO, lote(unidad("Z"), lindes=[linde("Z", 1, caja(-10))]),
                 permitir_borrado=True)
    assert c["unidades_borradas"] == 2 and c["lindes_nuevas"] == 1
    assert [x[0] for x in foto(conn)["lindes"]] == ["cliopatria:Z:1"]
    c = hf.carga(conn, CLIO, Lote(version="v0"), permitir_borrado=True)
    assert c["unidades_borradas"] == 1
    assert foto(conn)["lindes"] == []


def test_un_rechazo_masivo_se_deshace(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    f = foto(conn)
    malo = lote_base()
    malo.lindes = [replace(x, geom=_linea()) for x in malo.lindes]
    with pytest.raises(hf.FrenoDeSeguridad, match="rechaza las 2 lindes"):
        hf.carga(conn, CLIO, malo)
    assert foto(conn) == f


def test_borrar_demasiado_de_una_capa_grande_se_deshace(conn: _Conexion) -> None:
    def de(n: int) -> Lote:
        return lote(unidad("A", "Juguete Alfa"), lindes=[
            linde("A", i, caja(-30 + i * 0.1, lado=0.05)) for i in range(n)])

    hf.carga(conn, CLIO, de(40))
    f = foto(conn)
    with pytest.raises(hf.FrenoDeSeguridad, match="se borrarían 25 de 40 lindes"):
        hf.carga(conn, CLIO, de(15))
    assert foto(conn) == f
    # Hasta el umbral es una versión nueva, sin más.
    assert hf.carga(conn, CLIO, de(20))["lindes_borradas"] == 20


def test_las_lindes_que_se_van_con_su_unidad_cuentan_para_el_freno(conn: _Conexion) -> None:
    def de(n: int) -> Lote:
        unidades = [unidad(f"U{i}", f"Juguete {i}") for i in range(n)]
        return lote(unidad("A", "Juguete Alfa"), *unidades, lindes=[
            linde("A", 0, caja(-30, lado=0.05)),
            *(linde(f"U{i}", 1, caja(-30 + i * 0.1, -35, lado=0.05)) for i in range(n))])

    hf.carga(conn, CLIO, de(25))
    with pytest.raises(hf.FrenoDeSeguridad, match="se borrarían"):
        hf.carga(conn, CLIO, de(0))


def test_un_error_que_no_es_de_geometria_aborta_la_carga(conn: _Conexion,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """Aunque se cuele una fecha que no pasa por `_valida_lote`: no es una linde rechazada."""
    hf.carga(conn, CLIO, lote_base())
    f = foto(conn)
    malo = lote_base()
    malo.lindes[0] = replace(malo.lindes[0],
                             vigencia=Vigencia("0000-01-01", "0000-01-01", None, None))
    monkeypatch.setattr(hf, "_valida_lote", lambda *_a: None)
    with pytest.raises(psycopg.DataError):
        hf.carga(conn, CLIO, malo)
    assert foto(conn) == f


def test_los_vocabularios_son_los_de_la_bd(conn: _Conexion) -> None:
    for kind, constante in (("certainty", hf.CERTEZAS), ("boundary_kind", hf.TIPOS_LINDE),
                            ("precision", hf.PRECISIONES), ("confidence", hf.CONFIANZAS),
                            ("evidence_kind", hf.EVIDENCIAS)):
        assert {r[0] for r in filas(conn, "SELECT key FROM hist.vocab WHERE kind = %s", kind)} \
            == constante, kind


def test_un_tipo_de_unidad_fuera_del_vocabulario_no_entra(conn: _Conexion) -> None:
    malo = lote(replace(unidad("A"), kind="reinote"))
    with pytest.raises(ValueError, match="reinote"):
        hf.carga(conn, CLIO, malo)


# ── Dos cargas a la vez ───────────────────────────────────────────────────────


@contextmanager
def _otra_conexion() -> Iterator[_Conexion]:
    """Otra sesión, sin confirmar nada de verdad: si el cerrojo fallara, esta prueba no deja rastro
    en la BD y la siguiente no se encuentra una interpretación llena."""
    assert DSN
    real = psycopg.connect(DSN)
    try:
        with real.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout = '300ms'")
        yield _Conexion(real)
    finally:
        real.rollback()
        real.close()


def _coge_cerrojo(c: _Conexion, source_id: str = "cliopatria") -> None:
    with c.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"hist_fuentes:{source_id}",))


def test_dos_cargas_de_la_misma_fuente_no_se_solapan(conn: _Conexion) -> None:
    """La segunda espera: aquí, hasta agotar `lock_timeout`, porque la primera no acaba."""
    _coge_cerrojo(conn)
    with _otra_conexion() as otra, pytest.raises(psycopg.errors.LockNotAvailable):
        hf.carga(otra, CLIO, lote_base())  # type: ignore[arg-type]


def test_dos_cargas_de_fuentes_distintas_si(conn: _Conexion) -> None:
    _coge_cerrojo(conn)
    x = lote(unidad("H"), lindes=[linde("H", 1, caja(-20), prefijo="hbm:")])
    with _otra_conexion() as otra:
        assert hf.carga(otra, HBM, x)["lindes_nuevas"] == 1  # type: ignore[arg-type]


def test_ejecuta_toma_el_cerrojo_antes_de_registrar_la_captura(
        conn: _Conexion, tmp_path: Any, fijado: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hf, "adaptador", lambda _s: _AdaptadorDeJuguete())
    _coge_cerrojo(conn)
    with _otra_conexion() as otra, pytest.raises(psycopg.errors.LockNotAvailable):
        hf.ejecuta("cliopatria", otra, None, cache_dir=tmp_path)  # type: ignore[arg-type]
    assert not (tmp_path / "raw").exists()


def test_la_bd_no_admite_dos_fuentes_ni_dos_unidades_con_el_mismo_codigo(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    otro = uno(conn, "INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
    with (
        pytest.raises(psycopg.errors.UniqueViolation),
        conn.real.transaction(),
        conn.cursor() as cur,
    ):
        cur.execute("""INSERT INTO hist.source (entity_id, title, license, raw_source_id)
                       VALUES (%s, 't', 'CC0-1.0', 'cliopatria')""", (otro,))
    fila = filas(conn, """SELECT entity_id, assertion_id FROM hist.entity_code
                           WHERE scheme = 'cliopatria' AND code = 'A'""")[0]
    with (
        pytest.raises(psycopg.errors.UniqueViolation),
        conn.real.transaction(),
        conn.cursor() as cur,
    ):
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                               assertion_id)
                       VALUES (%s, 'cliopatria', 'A', true, %s)""", fila)


# ── La guarda al borrar y las relaciones simétricas ───────────────────────────


def test_no_se_borra_una_unidad_con_filas_de_otra_interpretacion(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote_base())
    d = polity_defecto(conn, "Reino de Prueba", "Q90000001", 10)
    a = uno(conn, """SELECT entity_id FROM hist.v_entity_code_interp
                      WHERE interpretacion = 'cliopatria' AND scheme = 'cliopatria'
                        AND code = 'A'""")
    ajena = uno(conn, "SELECT id FROM hist.assertion WHERE locator = 'prueba: defecto'")
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO hist.relation (subject_id, object_id, relation_type, src_ref,
                               assertion_id) VALUES (%s, %s, 'vassal_of', 'defecto:r', %s)""",
                    (d, a, ajena))
    conn.commit()  # lo que hay en la BD antes de esta carga: su rollback no se lo lleva
    solo_b = lote(unidad("B", "Juguete Beta"), lindes=[linde("B", 1, caja(-27))])
    with pytest.raises(hf.InterpretacionAjenaError, match="1 relaciones"):
        hf.carga(conn, CLIO, solo_b)
    # Ni la unidad ni la relación se han ido.
    assert uno(conn, "SELECT count(*) FROM hist.relation WHERE assertion_id = %s", ajena) == 1
    assert uno(conn, "SELECT count(*) FROM hist.polity WHERE entity_id = %s", a) == 1


@pytest.mark.parametrize("que,sql", [
    ("vinculos", """INSERT INTO hist.tie (subject_id, territory_id, tie_type, assertion_id)
                    VALUES (%(d)s, %(ter)s, 'sovereign_of', %(asrt)s)"""),
    ("lindes", """INSERT INTO hist.territory_shape (territory_id, geom_core, src_ref, assertion_id,
                         start_earliest, end_latest)
                  VALUES (%(ter)s, ST_GeomFromEWKB(%(geom)s), 'ohm_relation:777', %(asrt)s,
                          '1800-01-01', '1900-01-01')"""),
    ("nombres", """INSERT INTO hist.entity_name (entity_id, name, assertion_id)
                   VALUES (%(a)s, 'ajeno', %(asrt)s)"""),
    ("codigos", """INSERT INTO hist.entity_code (entity_id, scheme, code, assertion_id)
                   VALUES (%(a)s, 'seshat', 'ajeno', %(asrt)s)"""),
])
def test_la_guarda_mira_todo_lo_que_se_borraria(conn: _Conexion, que: str, sql: str) -> None:
    hf.carga(conn, CLIO, lote_base())
    d = polity_defecto(conn, "Reino de Prueba", "Q90000001", 10)
    a = uno(conn, """SELECT entity_id FROM hist.v_entity_code_interp
                      WHERE interpretacion = 'cliopatria' AND scheme = 'cliopatria'
                        AND code = 'A'""")
    ter = uno(conn, """SELECT territory_id FROM hist.v_tie_interp
                        WHERE interpretacion = 'cliopatria' AND subject_id = %s""", a)
    asrt = uno(conn, "SELECT id FROM hist.assertion WHERE locator = 'prueba: defecto'")
    with conn.cursor() as cur:
        cur.execute(sql, {"d": d, "a": a, "ter": ter, "asrt": asrt, "geom": caja(-30)})
    solo_b = lote(unidad("B", "Juguete Beta"), lindes=[linde("B", 1, caja(-27))])
    with pytest.raises(hf.InterpretacionAjenaError, match=que):
        hf.carga(conn, CLIO, solo_b)


def test_una_relacion_simetrica_se_guarda_canonica(conn: _Conexion) -> None:
    """Los uuid son aleatorios: un sentido de los dos abortaba siempre la carga entera."""
    x = lote(unidad("A"), unidad("B"), lindes=[linde("A", 1, caja(-30)), linde("B", 1, caja(-27))],
             relaciones=[Relacion("A", "B", "allied_with", "r1", SIGLO_XIX),
                         Relacion("B", "A", "allied_with", "r2", SIGLO_XIX),
                         Relacion("A", "B", "vassal_of", "r3", SIGLO_XIX),
                         Relacion("B", "A", "vassal_of", "r4", SIGLO_XIX)])
    c = hf.carga(conn, CLIO, x)
    assert c["relaciones_escritas"] == 4
    for r in filas(conn, """SELECT subject_id < object_id FROM hist.relation
                             WHERE src_ref IN ('r1', 'r2')"""):
        assert r == (True,)
    # Una relación que no es simétrica conserva su sentido: A es vasallo de B, y B de A.
    assert uno(conn, """SELECT count(DISTINCT subject_id) FROM hist.relation
                         WHERE src_ref IN ('r3', 'r4')""") == 2
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


# ── Lo que rechaza la BD ──────────────────────────────────────────────────────


def _linea(srid: int = 4326) -> bytes:
    """EWKB bien formado que Python deja pasar y `geometry(MultiPolygon, 4326)` no admite."""
    from shapely import LineString, set_srid, to_wkb

    return to_wkb(set_srid(LineString([(-20, -40), (-18, -38)]), srid), include_srid=True)


def _otro_srid() -> bytes:
    from shapely import MultiPolygon, set_srid, to_wkb

    return to_wkb(set_srid(MultiPolygon([box(-20, -40, -18, -38)]), 3857), include_srid=True)


@pytest.mark.parametrize("geom", [_linea(), _otro_srid(), b"esto no es una geometria"],
                         ids=["linea", "otro srid", "basura"])
def test_una_geometria_rechazada_por_la_bd_no_se_lleva_la_carga(conn: _Conexion,
                                                                 geom: bytes) -> None:
    def con_mala() -> Lote:
        x = lote_base()
        x.unidades.append(unidad("C"))
        x.lindes.append(linde("C", 1, geom))
        x.informe.append(FilaInforme("fila C 1", "cargada", unidad="C"))
        x.informe.pop(2)  # la «omitida» usaba ese locator
        return x

    c = hf.carga(conn, CLIO, con_mala())
    assert c["lindes_nuevas"] == 2 and c["lindes_rechazadas_bd"] == 1
    assert [x[0] for x in foto(conn)["lindes"]] == ["cliopatria:A:1", "cliopatria:B:1"]
    estado, motivo = filas(conn, """SELECT estado, motivo FROM hist.fuente_informe
                                     WHERE raw_source_id = 'cliopatria' AND locator =
                                     'fila C 1'""")[0]
    assert estado == "rechazada" and motivo.startswith(hf.MOTIVO_GEOM_BD)
    assert c["informe_rechazada"] == 1
    # Ninguna afirmación sostiene una linde que no entró, y repetir no ve cambios.
    assert not any(x[0] == "fila C 1" for x in foto(conn)["afirmaciones"])
    assert hf.cambios(hf.carga(conn, CLIO, con_mala())) == {}


def test_un_rechazo_sin_fila_de_informe_consta_igual(conn: _Conexion) -> None:
    x = lote(unidad("A"), unidad("C"), lindes=[linde("A", 1, caja(-30)), linde("C", 1, _linea())])
    assert x.informe == []
    hf.carga(conn, CLIO, x)
    fila = filas(conn, """SELECT estado, polity_id IS NOT NULL, start_earliest::text
                            FROM hist.fuente_informe WHERE locator = 'fila C 1'""")[0]
    assert fila == ("rechazada", True, "1800-01-01")


def test_si_se_rechaza_la_version_nueva_la_vieja_no_se_queda(conn: _Conexion) -> None:
    """La capa no puede enseñar una linde de la versión anterior como si fuera de esta."""
    hf.carga(conn, CLIO, lote_base())
    nuevo = lote_base()
    nuevo.lindes[0] = linde("A", 1, _linea())
    c = hf.carga(conn, CLIO, nuevo)
    assert c["lindes_rechazadas_bd"] == 1 and c["lindes_borradas"] == 1
    assert [x[0] for x in foto(conn)["lindes"]] == ["cliopatria:B:1"]
    assert hf.cambios(hf.carga(conn, CLIO, nuevo)) == {}


# ── Identidad ─────────────────────────────────────────────────────────────────


def _con_evidencia(*evidencias: EvidenciaIdentidad, x: float = -30, v: Vigencia = SIGLO_XIX,
                   nombres: tuple[str, ...] = ("Juguete Alfa",), **kw: Any) -> Lote:
    return lote(unidad("A", *nombres, v=v), lindes=[linde("A", 1, caja(x), v=v)],
                identidad=list(evidencias), **kw)


def _qid(qid: str, relacion: str = "misma", v: Vigencia | None = None) -> EvidenciaIdentidad:
    return EvidenciaIdentidad("A", f"wikidata:{qid}", "qid_verificado", f"{qid} verificado",
                              relacion=relacion, vigencia=v)


def test_un_qid_verificado_da_una_equivalencia_sin_tocar_la_polity(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino de Prueba", "Q90000001", -30)
    nombres = filas(conn, "SELECT name FROM hist.entity_name WHERE entity_id = %s", d)
    x = _con_evidencia(_qid("Q90000001"))
    c = hf.carga(conn, CLIO, x)
    assert c["equivalencias_nuevas"] == 1 and c["unidades_casadas"] == 1
    fila = equivalencias(conn)
    assert len(fila) == 1
    assert fila[0][:4] == (d, "misma", "qid_verificado", "probable")
    assert float(fila[0][4]) == pytest.approx(1.0)
    # La unidad sigue siendo otra fila, y la polity no ha ganado nada.
    assert filas(conn, "SELECT name FROM hist.entity_name WHERE entity_id = %s", d) == nombres
    assert uno(conn, """SELECT count(*) FROM hist.v_entity_code WHERE entity_id = %s""", d) == 1
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_una_evidencia_que_se_va_se_lleva_su_equivalencia(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino de Prueba", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    assert len(equivalencias(conn)) == 1
    c = hf.carga(conn, CLIO, _con_evidencia())
    assert c["equivalencias_borradas"] == 1
    assert equivalencias(conn) == []


def test_un_destino_que_no_existe_es_una_unidad_sin_casar(conn: _Conexion) -> None:
    c = hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000009")))
    assert equivalencias(conn) == [] and propuestas(conn) == {}
    assert c["unidades_casadas"] == 0 and c["unidades_sin_casar"] == 1


def test_dos_destinos_solapados_son_una_propuesta_de_fusion(conn: _Conexion) -> None:
    d1 = polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    d2 = polity_defecto(conn, "Reino Dos", "Q90000002", -30)
    x = _con_evidencia(_qid("Q90000001"), _qid("Q90000002"))
    c = hf.carga(conn, CLIO, x)
    assert equivalencias(conn) == []
    assert c["propuestas:fusion"] == 1
    estado, motivo, candidatos = propuestas(conn)[("A", "fusion")]
    assert estado == "pendiente" and "2 polities" in motivo
    assert sorted(candidatos) == sorted([d1, d2])
    # Nunca se funde solo: las dos polities siguen ahí, sin `superseded_by`.
    assert uno(conn, """SELECT count(*) FROM hist.entity_code WHERE scheme = 'superseded_by' AND
            code = ANY(%s)""",
               [d1, d2]) == 0
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_dos_destinos_consecutivos_no_son_una_fusion(conn: _Conexion) -> None:
    """El gwcode de CShapes atraviesa regímenes: Qing y luego la República son dos `misma`."""
    polity_defecto(conn, "Reino Uno", "Q90000001", -30, vigencia(1800, 1850))
    polity_defecto(conn, "Reino Dos", "Q90000002", -30, vigencia(1850, 1900))
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001", v=vigencia(1800, 1850)),
                                        _qid("Q90000002", v=vigencia(1850, 1900))))
    assert propuestas(conn) == {}
    assert len(equivalencias(conn)) == 2


def test_vigencias_que_no_se_tocan_son_un_qid_sospechoso(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino Antiguo", "Q90000001", -30, vigencia(1000, 1100))
    x = _con_evidencia(_qid("Q90000001"))
    c = hf.carga(conn, CLIO, x)
    assert equivalencias(conn) == []
    assert c["propuestas:qid_sospechoso"] == 1
    estado, motivo, candidatos = propuestas(conn)[("A", "qid_sospechoso")]
    assert estado == "pendiente" and candidatos == [d] and "no se tocan" in motivo


def test_un_iou_casi_nulo_es_un_conflicto(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino Lejano", "Q90000001", -10)
    c = hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001"), x=-30))
    assert equivalencias(conn) == []
    assert c["propuestas:conflicto"] == 1
    estado, motivo, candidatos = propuestas(conn)[("A", "conflicto")]
    assert estado == "pendiente" and candidatos == [d] and "IoU 0.000" in motivo


def tramos(c: _Conexion) -> list[tuple]:
    return sorted(filas(c, """SELECT metodo, relacion, start_earliest::text, end_latest::text
                                FROM hist.equivalencia q
                                JOIN hist.interpretation i ON i.id = q.interpretation_id
                               WHERE i.key = 'cliopatria'"""), key=str)


def test_una_equivalencia_vale_para_lo_comun_de_unidad_y_destino(conn: _Conexion) -> None:
    """Sin esto, `shape_de` atribuía toda la vida de la unidad a quien coincidió un momento."""
    polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1850, 1950))
    x = _con_evidencia(_qid("Q90000001"))
    hf.carga(conn, CLIO, x)
    assert tramos(conn) == [("qid_verificado", "misma", "1850-01-01", "1900-01-01")]
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_y_si_la_evidencia_trae_vigencia_tambien_con_ella(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1850, 1950))
    x = _con_evidencia(_qid("Q90000001", v=vigencia(1860, 1990)))
    hf.carga(conn, CLIO, x)
    assert tramos(conn) == [("qid_verificado", "misma", "1860-01-01", "1900-01-01")]
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_una_equivalencia_antes_de_cristo(conn: _Conexion) -> None:
    v = Vigencia("0500-01-01 BC", "0500-01-01 BC", "0100-01-01 BC", "0100-01-01 BC")
    d = Vigencia("0300-01-01 BC", "0300-01-01 BC", "0050-01-01 BC", "0050-01-01 BC")
    polity_defecto(conn, "Reino", "Q90000001", None, d)
    x = _con_evidencia(_qid("Q90000001"), v=v)
    hf.carga(conn, CLIO, x)
    assert tramos(conn) == [("qid_verificado", "misma", "0300-01-01 BC", "0100-01-01 BC")]
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_shape_de_no_atribuye_el_destino_fuera_de_su_tramo(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1850, 1950))
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM geo.sincronizar_hist_polity()")
    entidad = uno(conn, """SELECT entidad_id FROM geo.entidad_codigo
                            WHERE esquema = 'hist_polity' AND codigo = %s""", d)
    sql = "SELECT destino_entidad_id FROM hist.shape_de('cliopatria', %s::date)"
    assert filas(conn, sql, "1825-07-01") == [(None,)]
    assert filas(conn, sql, "1875-07-01") == [(entidad,)]


def test_una_evidencia_que_no_toca_al_destino_es_sospechosa(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1800, 1850))
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001", v=vigencia(1860, 1900))))
    assert tramos(conn) == []
    estado, motivo, candidatos = propuestas(conn)[("A", "qid_sospechoso")]
    assert estado == "pendiente" and candidatos == [d] and "no se tocan" in motivo


def test_el_solape_se_exige_en_toda_relacion(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1000, 1100))
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001", relacion="dependencia_de")))
    assert tramos(conn) == []
    assert propuestas(conn)[("A", "qid_sospechoso")][2] == [d]


def test_sin_lindes_con_las_que_medir_baja_a_possible(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino", "Q90000001", None)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    fila = equivalencias(conn)[0]
    assert fila[2:] == ("qid_verificado", "possible", None)
    assert propuestas(conn) == {}


def test_si_geos_falla_tambien_baja_a_possible(conn: _Conexion,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    polity_defecto(conn, "Reino", "Q90000001", -10)
    monkeypatch.setattr(hf, "iou_geometrias", lambda _a, _b: None)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    assert equivalencias(conn)[0][2:] == ("qid_verificado", "possible", None)


def test_una_relacion_que_no_es_misma_conserva_su_confianza_sin_medida(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino", "Q90000001", None)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001", relacion="dependencia_de")))
    assert equivalencias(conn)[0][1:4] == ("dependencia_de", "qid_verificado", "probable")


def _por_tramos(orden: tuple[int, ...]) -> Lote:
    """La unidad coincide con el destino (x=-30) en 1500 y está en otro sitio en 1700."""
    fotos = {1500: caja(-30), 1700: caja(-10)}
    return lote(unidad("A", "Sin Casar", v=vigencia(1500, 1800)),
                lindes=[linde("A", a, fotos[a], vigencia(a, a + 100)) for a in orden],
                identidad=[EvidenciaIdentidad("A", "wikidata:Q90000001", "qid_verificado", "q")])


@pytest.mark.parametrize("orden", [(1500, 1700), (1700, 1500)])
def test_el_iou_no_depende_del_orden_fisico_de_las_filas(conn: _Conexion,
                                                         orden: tuple[int, ...]) -> None:
    """Con dos tramos iguales, cada orden daba `misma` o `conflicto`."""
    polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1400, 1900))
    hf.carga(conn, CLIO, _por_tramos(orden))
    fila = equivalencias(conn)
    assert len(fila) == 1 and propuestas(conn) == {}
    # Uno coincide del todo y otro nada, y duran igual.
    assert float(fila[0][4]) == pytest.approx(0.5, abs=0.01)


def test_cada_par_pesa_lo_que_dura(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1000, 2000))
    x = lote(unidad("A", "Sin Casar", v=vigencia(1500, 1800)),
             lindes=[linde("A", 1, caja(-30), vigencia(1500, 1530)),
                     linde("A", 2, caja(-10), vigencia(1530, 1800))],
             identidad=[EvidenciaIdentidad("A", "wikidata:Q90000001", "qid_verificado", "q")])
    hf.carga(conn, CLIO, x)
    assert float(equivalencias(conn)[0][4]) == pytest.approx(0.1, abs=0.005)


def test_la_evidencia_limita_los_pares_que_cuentan(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1400, 1900))
    x = _por_tramos((1500, 1700))
    x.identidad = [EvidenciaIdentidad("A", "wikidata:Q90000001", "qid_verificado", "q",
                                      vigencia=vigencia(1500, 1600))]
    hf.carga(conn, CLIO, x)
    assert float(equivalencias(conn)[0][4]) == pytest.approx(1.0)


def test_el_tope_se_queda_con_los_pares_de_mas_dias(conn: _Conexion,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hf, "TOPE_PARES_IOU", 1)
    polity_defecto(conn, "Reino", "Q90000001", -30, vigencia(1000, 2000))
    x = lote(unidad("A", "Sin Casar", v=vigencia(1500, 1800)),
             lindes=[linde("A", 1, caja(-30), vigencia(1500, 1530)),
                     linde("A", 2, caja(-10), vigencia(1530, 1800))],
             identidad=[EvidenciaIdentidad("A", "wikidata:Q90000001", "qid_verificado", "q")])
    hf.carga(conn, CLIO, x)
    # Solo mide el tramo largo, donde no coinciden.
    assert ("A", "conflicto") in propuestas(conn)
    assert equivalencias(conn) == []


def test_una_relacion_que_no_es_misma_no_exige_coincidir(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino Lejano", "Q90000001", -10)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001", relacion="dependencia_de"), x=-30))
    assert propuestas(conn) == {}
    assert [e[1] for e in equivalencias(conn)] == ["dependencia_de"]


def test_un_qid_de_varias_polities_es_dudoso(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    polity_defecto(conn, "Reino Dos", "Q90000001", -30)
    c = hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    assert equivalencias(conn) == []
    assert c["propuestas:casamiento_dudoso"] == 1


def test_dos_qid_sospechosos_de_una_unidad_son_una_duda_con_dos_candidatos(conn: _Conexion) -> None:
    d1 = polity_defecto(conn, "Reino Uno", "Q90000001", -30, vigencia(1000, 1100))
    d2 = polity_defecto(conn, "Reino Dos", "Q90000002", -30, vigencia(1100, 1200))
    x = _con_evidencia(_qid("Q90000001"), _qid("Q90000002"))
    hf.carga(conn, CLIO, x)
    estado, motivo, candidatos = propuestas(conn)[("A", "qid_sospechoso")]
    assert sorted(candidatos) == sorted([d1, d2])
    assert "Q90000001" in motivo and "Q90000002" in motivo
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_por_nombre_vigencia_e_iou(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Juguete Álfa", None, -30)
    x = _con_evidencia()
    c = hf.carga(conn, CLIO, x)
    assert c["equivalencias_nuevas"] == 1
    fila = equivalencias(conn)[0]
    assert fila[:4] == (d, "misma", "nombre_vigencia_iou", "possible")
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_por_nombre_hay_que_cubrir_la_mitad_de_la_vigencia_de_la_unidad(conn: _Conexion) -> None:
    """El Mali Federation de 1960-2025 no es un destino de tres meses."""
    d = polity_defecto(conn, "Juguete Alfa", None, -30, vigencia(1800, 1849))
    hf.carga(conn, CLIO, _con_evidencia())
    assert equivalencias(conn) == []
    estado, motivo, candidatos = propuestas(conn)[("A", "casamiento_dudoso")]
    assert estado == "pendiente" and candidatos == [d] and "50%" in motivo
    assert uno(conn, """SELECT evidencia->'solape_vigencia'->>%s
                          FROM staging.hist_identidad_propuesta""", d) == "0.49"


def test_justo_la_mitad_casa_y_guarda_solo_su_tramo(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Juguete Alfa", None, -30, vigencia(1800, 1851))
    hf.carga(conn, CLIO, _con_evidencia())
    assert equivalencias(conn)[0][0] == d
    assert tramos(conn) == [("nombre_vigencia_iou", "misma", "1800-01-01", "1851-01-01")]
    assert propuestas(conn) == {}


def test_la_que_cubre_casa_y_la_que_no_queda_como_duda(conn: _Conexion) -> None:
    larga = polity_defecto(conn, "Juguete Alfa", None, -30, vigencia(1800, 1880))
    corta = polity_defecto(conn, "Juguete Alfa", None, -30, vigencia(1880, 1900))
    x = _con_evidencia()
    hf.carga(conn, CLIO, x)
    assert [e[0] for e in equivalencias(conn)] == [larga]
    assert propuestas(conn)[("A", "casamiento_dudoso")][2] == [corta]
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_la_licencia_de_lo_casado_por_nombre_es_la_de_la_fuente(conn: _Conexion) -> None:
    """La evidencia sale de su nombre y de su geometría: un cruce de CShapes es CC BY-NC-SA."""
    cshapes = replace(CLIO, source_id="cshapes_2_0", interpretacion="cshapes_2_0",
                      licencia_spdx="CC-BY-NC-SA-4.0", esquema="cshapes_gw",
                      prefijo_src="cshapes:")
    polity_defecto(conn, "Juguete Alfa", None, -30, vigencia(1800, 1880))
    polity_defecto(conn, "Juguete Alfa", None, -30, vigencia(1880, 1900))
    hf.carga(conn, cshapes, lote(
        unidad("A", "Juguete Alfa"), lindes=[linde("A", 1, caja(-30), prefijo="cshapes:")],
        propuestas=[Propuesta("A", "qid_sospechoso", "lo dice el adaptador", ["Q1"])]))
    assert filas(conn, "SELECT metodo, licencia_evidencia FROM hist.equivalencia") == [
        ("nombre_vigencia_iou", "CC-BY-NC-SA-4.0")]
    assert sorted(filas(conn, """SELECT tipo, licencia_evidencia
                                   FROM staging.hist_identidad_propuesta""")) == [
        ("casamiento_dudoso", "CC-BY-NC-SA-4.0"), ("qid_sospechoso", "CC-BY-NC-SA-4.0")]


def test_una_propuesta_con_licencia_propia_la_conserva(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, _con_evidencia(propuestas=[
        Propuesta("A", "conflicto", "m", [], {}, "CC-BY-NC-SA-4.0")]))
    assert uno(conn, "SELECT licencia_evidencia FROM staging.hist_identidad_propuesta") == \
        "CC-BY-NC-SA-4.0"


def test_una_duda_frena_el_casamiento_por_nombre_con_ese_candidato(conn: _Conexion) -> None:
    """Se publicaba una `misma` con una de las polities mientras la duda seguía pendiente."""
    d1 = polity_defecto(conn, "Juguete Alfa", "Q90000001", -30)
    d2 = polity_defecto(conn, "Otro", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    assert equivalencias(conn) == []
    assert sorted(propuestas(conn)[("A", "casamiento_dudoso")][2]) == sorted([d1, d2])


def test_tambien_si_la_duda_la_trae_el_adaptador_por_su_qid(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Juguete Alfa", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia(propuestas=[
        Propuesta("A", "qid_sospechoso", "Q90000001 no parece", ["Q90000001"])]))
    assert equivalencias(conn) == []
    assert propuestas(conn)[("A", "qid_sospechoso")][2] == [d]


def test_casar_con_otro_rescata_la_unidad_y_queda_dicho_en_la_duda(conn: _Conexion) -> None:
    """El Q148 que Cliopatria da a la República de China no impide casarla por su nombre."""
    lejana = polity_defecto(conn, "Lejana", "Q90000001", 10)
    buena = polity_defecto(conn, "Juguete Alfa", None, -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    assert [e[0] for e in equivalencias(conn)] == [buena]
    assert propuestas(conn)[("A", "conflicto")][2] == [lejana]
    assert uno(conn, """SELECT evidencia->>'casada_por_nombre_con'
                          FROM staging.hist_identidad_propuesta""") == buena


def test_el_mismo_nombre_sin_solape_no_casa(conn: _Conexion) -> None:
    polity_defecto(conn, "Juguete Alfa", None, -10)                       # en otro sitio
    polity_defecto(conn, "Juguete Alfa", None, -30, vigencia(1000, 1100))   # en otro tiempo
    hf.carga(conn, CLIO, _con_evidencia(x=-30))
    assert equivalencias(conn) == [] and propuestas(conn) == {}


def test_el_nombre_que_casa_con_dos_coetaneas_va_a_revision(conn: _Conexion) -> None:
    polity_defecto(conn, "Juguete Alfa", None, -30)
    polity_defecto(conn, "Juguete Alfa", None, -30)
    c = hf.carga(conn, CLIO, _con_evidencia(x=-30))
    assert equivalencias(conn) == []
    assert c["propuestas:casamiento_dudoso"] == 1


def test_casar_por_nombre_se_puede_apagar_y_cede_ante_la_evidencia(conn: _Conexion) -> None:
    polity_defecto(conn, "Juguete Alfa", None, -30)
    hf.carga(conn, replace(CLIO, casa_por_nombre=False), _con_evidencia(x=-30))
    assert equivalencias(conn) == []
    d = polity_defecto(conn, "Otro nombre", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001"), x=-30))
    assert [(e[0], e[2]) for e in equivalencias(conn)] == [(d, "qid_verificado")]


def test_una_propuesta_revisada_no_se_pisa_y_una_pendiente_que_se_va(conn: _Conexion) -> None:
    prop = Propuesta("A", "qid_sospechoso", "Q148 es la Republica de China", ["Q148"],
                     {"qid": "Q148"})
    x = _con_evidencia(propuestas=[prop, Propuesta("B", "conflicto", "otra", [])])
    hf.carga(conn, CLIO, x)
    assert set(propuestas(conn)) == {("A", "qid_sospechoso"), ("B", "conflicto")}
    with conn.cursor() as cur:
        cur.execute("""UPDATE staging.hist_identidad_propuesta
                          SET estado = 'rechazada', revisado_por = 'alguien', revisado_en = now()
                        WHERE unidad_ref = 'A'""")
    # La siguiente carga trae otro texto para la revisada y ya no trae la pendiente.
    y = _con_evidencia(propuestas=[Propuesta("A", "qid_sospechoso", "otro motivo", ["Q148"])])
    hf.carga(conn, CLIO, y)
    assert propuestas(conn) == {
        ("A", "qid_sospechoso"): ("rechazada", "Q148 es la Republica de China",
                                  ["wikidata:Q148"])}
    assert uno(conn, """SELECT revisado_por FROM staging.hist_identidad_propuesta WHERE
            unidad_ref='A'""") == "alguien"
    # Una revisada que ya no sale tampoco se borra: es una decisión de una persona.
    hf.carga(conn, CLIO, _con_evidencia())
    assert ("A", "qid_sospechoso") in propuestas(conn)


def test_otros_candidatos_abren_otra_duda_sin_pisar_la_revisada(conn: _Conexion) -> None:
    """Que se rechazara un candidato no dice nada de otro: se perdía bajo un rechazo ajeno."""
    uno_ = _con_evidencia(propuestas=[Propuesta("A", "conflicto", "uno", ["x"])])
    dos = _con_evidencia(propuestas=[Propuesta("A", "conflicto", "dos", ["y"])])
    tres = _con_evidencia(propuestas=[Propuesta("A", "conflicto", "tres", ["z"])])
    hf.carga(conn, CLIO, uno_)
    with conn.cursor() as cur:
        cur.execute("UPDATE staging.hist_identidad_propuesta SET estado = 'rechazada'")
    hf.carga(conn, CLIO, dos)
    assert propuestas_todas(conn) == [("A", "conflicto", "pendiente", "dos", ["y"]),
                                      ("A", "conflicto", "rechazada", "uno", ["x"])]
    # La duda viva sigue siendo una: cambian sus candidatos, no se abre otra.
    hf.carga(conn, CLIO, tres)
    assert propuestas_todas(conn) == [("A", "conflicto", "pendiente", "tres", ["z"]),
                                      ("A", "conflicto", "rechazada", "uno", ["x"])]
    # Y si vuelven los que ya se revisaron, la pendiente sobra y la revisada no se repite.
    hf.carga(conn, CLIO, uno_)
    assert propuestas_todas(conn) == [("A", "conflicto", "rechazada", "uno", ["x"])]


def test_la_bd_admite_una_sola_duda_viva_por_unidad_y_tipo(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, _con_evidencia(propuestas=[Propuesta("A", "conflicto", "uno", ["x"])]))
    with (
        pytest.raises(psycopg.errors.UniqueViolation),
        conn.real.transaction(),
        conn.cursor() as cur,
    ):
        cur.execute("""INSERT INTO staging.hist_identidad_propuesta (raw_source_id, unidad_ref,
                               tipo, motivo, candidatos_clave)
                       VALUES ('cliopatria', 'A', 'conflicto', 'otra', 'y')""")


def test_una_propuesta_revisada_sigue_a_su_unidad(conn: _Conexion) -> None:
    """La unidad renace con otro uuid: `polity_id` no puede apuntar a una polity que no existe."""
    prop = Propuesta("A", "qid_sospechoso", "uno", ["x"])
    hf.carga(conn, CLIO, _con_evidencia(propuestas=[prop]))
    with conn.cursor() as cur:
        cur.execute("UPDATE staging.hist_identidad_propuesta SET estado = 'rechazada'")
    # Se va: queda sin polity, y la decisión sigue ahí.
    z = lote(unidad("Z"), lindes=[linde("Z", 1, caja(-10))])
    hf.carga(conn, CLIO, z, permitir_borrado=True)
    assert filas(conn, """SELECT unidad_ref, estado, polity_id
                            FROM staging.hist_identidad_propuesta""") == [
        ("A", "rechazada", None)]
    # Vuelve, con otra duda o con ninguna: apunta a la unidad nueva.
    hf.carga(conn, CLIO, _con_evidencia(), permitir_borrado=True)
    pid = uno(conn, """SELECT entity_id::text FROM hist.v_entity_code_interp
                        WHERE interpretacion = 'cliopatria' AND scheme = 'cliopatria'
                          AND code = 'A'""")
    assert uno(conn, "SELECT polity_id::text FROM staging.hist_identidad_propuesta") == pid
    assert hf.cambios(hf.carga(conn, CLIO, _con_evidencia())) == {}


def test_los_candidatos_guardan_la_referencia_estable_y_se_resuelven_otra_vez(
        conn: _Conexion) -> None:
    """El uuid de OHM cambia en una fusión o una reingesta; la referencia sobrevive."""
    d1 = polity_defecto(conn, "Reino Uno", "Q90000001", -30, vigencia(1000, 1100))
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    assert filas(conn, "SELECT candidatos, candidatos_clave FROM "
                       "staging.hist_identidad_propuesta") == [
        ([{"polity_id": d1, "ref": "wikidata:Q90000001"}], "wikidata:Q90000001")]
    # Una persona la rechaza. El uuid desaparece y el QID lo tiene ahora otra polity.
    with conn.cursor() as cur:
        cur.execute("UPDATE staging.hist_identidad_propuesta SET estado = 'rechazada'")
        cur.execute("DELETE FROM hist.entity_code WHERE entity_id = %s", (d1,))
    d2 = polity_defecto(conn, "Reino Otro", "Q90000001", -30, vigencia(1000, 1100))
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    # La misma duda, con su decisión, y el uuid al día.
    assert filas(conn, "SELECT estado, candidatos FROM staging.hist_identidad_propuesta") == [
        ("rechazada", [{"polity_id": d2, "ref": "wikidata:Q90000001"}])]


def test_una_propuesta_pendiente_se_actualiza(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, _con_evidencia(propuestas=[Propuesta("A", "conflicto", "uno", ["x"])]))
    hf.carga(conn, CLIO, _con_evidencia(propuestas=[Propuesta("A", "conflicto", "dos", ["y"])]))
    assert propuestas(conn)[("A", "conflicto")] == ("pendiente", "dos", ["y"])


def test_una_equivalencia_revision_humana_no_se_pisa(conn: _Conexion) -> None:
    d1 = polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    d2 = polity_defecto(conn, "Reino Dos", "Q90000002", -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    # Una persona decide que es el otro. La evidencia automática sigue diciendo el primero.
    with conn.cursor() as cur:
        cur.execute("""UPDATE hist.equivalencia SET destino_id = %s, metodo = 'revision_humana',
                              evidencia = 'lo he mirado', iou = NULL""", (d2,))
    c = hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    assert c["identidad_revisada_conservada"] == 1
    assert c["equivalencias_nuevas"] == c["equivalencias_borradas"] == 0
    fila = filas(conn, "SELECT destino_id::text, metodo, evidencia FROM hist.equivalencia")
    assert fila == [(d2, "revision_humana", "lo he mirado")]
    assert d1 not in [f[0] for f in fila]
    assert hf.cambios(hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))) == {}


def test_una_decision_humana_solo_salta_lo_que_contradice(conn: _Conexion) -> None:
    """Confirmar Qing en una unidad que cruza regímenes se llevaba por delante a la República."""
    d1 = polity_defecto(conn, "Qing", "Q90000001", -30, vigencia(1800, 1850))
    d2 = polity_defecto(conn, "Republica", "Q90000002", -30, vigencia(1850, 1900))
    x = _con_evidencia(_qid("Q90000001"), _qid("Q90000002"))
    hf.carga(conn, CLIO, x)
    with conn.cursor() as cur:
        cur.execute("""UPDATE hist.equivalencia SET metodo = 'revision_humana',
                              evidencia = 'lo he mirado' WHERE destino_id = %s""", (d1,))
    c = hf.carga(conn, CLIO, x)
    assert c["identidad_revisada_conservada"] == 1
    assert sorted(filas(conn, "SELECT destino_id::text, metodo FROM hist.equivalencia")) == sorted(
        [(d1, "revision_humana"), (d2, "qid_verificado")])
    assert hf.cambios(c) == {}


def test_una_decision_humana_no_deja_abierta_la_duda_que_resuelve(conn: _Conexion) -> None:
    """Dos `misma` solapadas pedían una fusión; una persona ya ha dicho cuál."""
    d1 = polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    d2 = polity_defecto(conn, "Reino Dos", "Q90000002", -30)
    x = _con_evidencia(_qid("Q90000001"), _qid("Q90000002"))
    hf.carga(conn, CLIO, x)
    assert ("A", "fusion") in propuestas(conn)
    a = uno(conn, "SELECT entity_id FROM hist.v_polity_interp WHERE interpretacion = 'cliopatria'")
    asrt = uno(conn, "SELECT id FROM hist.assertion WHERE locator = 'cliopatria: identidad'")
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id,
                               relacion, metodo, evidencia, assertion_id)
                       SELECT i.id, %s, %s, 'misma', 'revision_humana', 'es este', %s
                         FROM hist.interpretation i WHERE i.key = 'cliopatria'""", (a, d2, asrt))
    hf.carga(conn, CLIO, x)
    assert propuestas(conn) == {}
    assert filas(conn, "SELECT destino_id::text, metodo FROM hist.equivalencia") == [
        (d2, "revision_humana")]
    assert d1 not in [e[0] for e in equivalencias(conn)]


def test_ni_el_nombre_abre_una_duda_sobre_lo_ya_decidido(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Juguete Alfa", None, -30, vigencia(1800, 1849))
    x = _con_evidencia()
    hf.carga(conn, CLIO, x)
    assert ("A", "casamiento_dudoso") in propuestas(conn)
    a = uno(conn, "SELECT entity_id FROM hist.v_polity_interp WHERE interpretacion = 'cliopatria'")
    asrt = uno(conn, "SELECT id FROM hist.assertion WHERE locator = 'cliopatria: identidad'")
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id,
                               relacion, metodo, evidencia, assertion_id)
                       SELECT i.id, %s, %s, 'misma', 'revision_humana', 'es este', %s
                         FROM hist.interpretation i WHERE i.key = 'cliopatria'""", (a, d, asrt))
    hf.carga(conn, CLIO, x)
    assert propuestas(conn) == {}


def _catalogo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *filas_csv: str) -> None:
    ruta = tmp_path / "identidad.csv"
    ruta.write_text("fuente,unidad,destino,relacion,desde,hasta,nota,revisor,fecha\n"
                    + "".join(f"{f}\n" for f in filas_csv), encoding="utf-8")
    monkeypatch.setattr(hf, "_CSV_IDENTIDAD", ruta)


def _revisadas(c: _Conexion) -> list[tuple]:
    return sorted(filas(c, """SELECT destino_id::text, relacion, metodo, confidence,
                                     licencia_evidencia, evidencia, iou, start_earliest::text,
                                     end_latest::text
                                FROM hist.equivalencia WHERE metodo = 'revision_humana'"""),
                  key=str)


def test_el_catalogo_crea_la_decision_por_referencias_estables(
        conn: _Conexion, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = polity_defecto(conn, "Reino", "Q90000001", -30)
    _catalogo(monkeypatch, tmp_path,
              "cliopatria,A,wikidata:Q90000001,misma,1810-01-01,1890-01-01,es este,alguien,"
              "2026-11-04")
    x = _con_evidencia()
    c = hf.carga(conn, CLIO, x)
    assert c["identidad_revisada_escrita"] == 1
    assert _revisadas(conn) == [(d, "misma", "revision_humana", "certain", "CC0-1.0",
                                 "es este (alguien, 2026-11-04)", None, "1810-01-01",
                                 "1890-01-01")]
    assert c["unidades_casadas"] == 1
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_el_catalogo_sobrevive_a_que_la_unidad_renazca(
        conn: _Conexion, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Es para lo que está: la equivalencia apunta por uuid, y una reingesta los cambia."""
    d = polity_defecto(conn, "Reino", "Q90000001", -30)
    _catalogo(monkeypatch, tmp_path,
              "cliopatria,A,wikidata:Q90000001,misma,,,es este,alguien,2026-11-04")
    hf.carga(conn, CLIO, _con_evidencia())
    primera = uno(conn, "SELECT polity_id::text FROM hist.equivalencia")
    c = hf.carga(conn, CLIO, lote(unidad("Z"), lindes=[linde("Z", 1, caja(-10))]),
                 permitir_borrado=True)
    assert equivalencias(conn) == []
    assert c["identidad_revisada_sin_unidad"] == 1
    hf.carga(conn, CLIO, _con_evidencia(), permitir_borrado=True)
    assert uno(conn, "SELECT polity_id::text FROM hist.equivalencia") != primera
    assert [r[:3] for r in _revisadas(conn)] == [(d, "misma", "revision_humana")]


def test_el_catalogo_gana_a_lo_automatico(conn: _Conexion, tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    uno_ = polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    dos = polity_defecto(conn, "Reino Dos", "Q90000002", -30)
    x = _con_evidencia(_qid("Q90000001"))
    hf.carga(conn, CLIO, x)
    assert [e[0] for e in equivalencias(conn)] == [uno_]
    _catalogo(monkeypatch, tmp_path,
              "cliopatria,A,wikidata:Q90000002,misma,,,es el otro,alguien,2026-11-04")
    c = hf.carga(conn, CLIO, x)
    assert c["equivalencias_borradas"] == 1 and c["identidad_revisada_conservada"] == 1
    assert [e[0] for e in equivalencias(conn)] == [dos]
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_una_decision_sobre_lo_mismo_que_lo_automatico_lo_convierte(
        conn: _Conexion, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = polity_defecto(conn, "Reino", "Q90000001", -30)
    x = _con_evidencia(_qid("Q90000001"))
    hf.carga(conn, CLIO, x)
    _catalogo(monkeypatch, tmp_path,
              "cliopatria,A,wikidata:Q90000001,misma,1800-01-01,1900-01-01,mirado,alguien,"
              "2026-11-04")
    c = hf.carga(conn, CLIO, x)
    assert c["identidad_revisada_escrita"] == 1
    assert [r[:3] for r in _revisadas(conn)] == [(d, "misma", "revision_humana")]
    assert len(equivalencias(conn)) == 1
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_una_fila_que_se_quita_del_catalogo_se_retira(conn: _Conexion, tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    d = polity_defecto(conn, "Reino", "Q90000001", -30)
    _catalogo(monkeypatch, tmp_path,
              "cliopatria,A,wikidata:Q90000001,misma,,,es este,alguien,2026-11-04")
    x = _con_evidencia(_qid("Q90000001"))
    hf.carga(conn, CLIO, x)
    assert len(_revisadas(conn)) == 1
    _catalogo(monkeypatch, tmp_path)
    c = hf.carga(conn, CLIO, x)
    assert c["identidad_revisada_retirada"] == 1
    # Sin la decisión, lo automático vuelve a mandar.
    assert equivalencias(conn)[0][:3] == (d, "misma", "qid_verificado")
    assert _revisadas(conn) == []
    assert uno(conn, """SELECT count(*) FROM hist.assertion
                         WHERE locator = 'cliopatria: identidad revisada'""") == 0
    assert hf.cambios(hf.carga(conn, CLIO, x)) == {}


def test_el_catalogo_no_toca_una_decision_hecha_a_mano(conn: _Conexion, tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    uno_ = polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    dos = polity_defecto(conn, "Reino Dos", "Q90000002", -30, vigencia(1700, 1799))
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    with conn.cursor() as cur:
        cur.execute("UPDATE hist.equivalencia SET metodo = 'revision_humana'")
    _catalogo(monkeypatch, tmp_path,
              "cliopatria,A,wikidata:Q90000002,parte_de,,,otra cosa,alguien,2026-11-04")
    hf.carga(conn, CLIO, _con_evidencia())
    assert sorted(x[:3] for x in _revisadas(conn)) == sorted(
        [(uno_, "misma", "revision_humana"), (dos, "parte_de", "revision_humana")])
    _catalogo(monkeypatch, tmp_path)
    hf.carga(conn, CLIO, _con_evidencia())
    assert [x[:3] for x in _revisadas(conn)] == [(uno_, "misma", "revision_humana")]


def test_lo_que_el_catalogo_no_puede_aplicar_consta(conn: _Conexion, tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    polity_defecto(conn, "Reino Dos", "Q90000001", -30)
    _catalogo(monkeypatch, tmp_path,
              "cliopatria,A,wikidata:Q90000001,misma,,,dos polities,alguien,2026-11-04",
              "cliopatria,A,wikidata:Q90000009,parte_de,,,no existe,alguien,2026-11-04",
              "cliopatria,Z,wikidata:Q90000001,misma,,,sin unidad,alguien,2026-11-04",
              "cshapes_2_0,A,wikidata:Q90000001,misma,,,de otra fuente,alguien,2026-11-04")
    avisos: list[str] = []
    c = hf.carga(conn, CLIO, _con_evidencia(), progreso=avisos.append)
    assert c["identidad_revisada_sin_destino"] == 2
    assert c["identidad_revisada_sin_unidad"] == 1
    assert _revisadas(conn) == []
    assert sum("identidad revisada" in a for a in avisos) == 3


def test_si_la_unidad_se_va_la_decision_humana_se_pierde_pero_consta(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    with conn.cursor() as cur:
        cur.execute("UPDATE hist.equivalencia SET metodo = 'revision_humana'")
    c = hf.carga(conn, CLIO, lote(unidad("Z"), lindes=[linde("Z", 1, caja(-10))]),
                 permitir_borrado=True)
    assert c["equivalencias_humanas_perdidas"] == 1
    assert hf.cambios(c)["equivalencias_humanas_perdidas"] == 1
    assert equivalencias(conn) == []


def test_la_bd_no_admite_una_equivalencia_de_otra_interpretacion(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino Uno", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia())
    a = uno(conn, """SELECT entity_id FROM hist.v_polity_interp
                      WHERE interpretacion = 'cliopatria'""")
    asrt = uno(conn, "SELECT id FROM hist.assertion WHERE locator = 'cliopatria: identidad'")
    interp = uno(conn, "SELECT id FROM hist.interpretation WHERE key = %s", "cliopatria")
    otra = uno(conn, "SELECT id FROM hist.interpretation WHERE key = %s", "cshapes_2_0")
    defecto = uno(conn, "SELECT id FROM hist.interpretation WHERE is_default")
    sql = """INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id, relacion,
                                            metodo, evidencia, assertion_id)
             VALUES (%s, %s, %s, 'misma', 'revision_humana', 'x', %s)"""
    for i, polity, destino in ((defecto, a, d), (otra, a, d), (interp, a, a)):
        with (
            pytest.raises(psycopg.errors.CheckViolation),
            conn.real.transaction(),
            conn.cursor() as cur,
        ):
            cur.execute(sql, (i, polity, destino, asrt))


# ── Lo que pinta el mapa ──────────────────────────────────────────────────────


def _shape_de(c: _Conexion, interp: str, fecha: str) -> list[tuple]:
    return sorted(filas(c, """SELECT src_ref, nombre, codigo, fecha_efectiva::text, polity_kind,
                                     certainty, confidence, locator
                                FROM hist.shape_de(%s, %s::date)""", interp, fecha), key=str)


def test_shape_de_da_una_linde_por_territorio(conn: _Conexion) -> None:
    v = vigencia(1800, 1900)
    corta = Vigencia("1840-01-01", "1840-01-01", "1860-01-01", "1860-01-01")
    incierta = Vigencia("1830-01-01", "1845-01-01", "1848-01-01", "1848-01-01")
    x = lote(unidad("A", "Juguete Alfa"), unidad("B", "Juguete Beta"),
             lindes=[linde("A", 1, caja(-30), v), linde("A", 2, caja(-30, lado=1), corta),
                     linde("A", 3, caja(-30, lado=1.5), incierta), linde("B", 1, caja(-27), v)])
    hf.carga(conn, CLIO, x)
    # En 1850 valen la larga y la corta: la de vigencia más corta. Una por territorio.
    d = _shape_de(conn, "cliopatria", "1850-07-01")
    assert [r[0] for r in d] == ["cliopatria:A:2", "cliopatria:B:1"]
    assert d[0][1:4] == ("Juguete Alfa", "cliopatria:A", "1850-07-01")
    assert d[0][4] == "dataset_unit"
    # La cierta gana a la solo posible, aunque esta sea más corta.
    d = _shape_de(conn, "cliopatria", "1835-07-01")
    assert [r[0] for r in d] == ["cliopatria:A:1", "cliopatria:B:1"]
    # Fuera de la vigencia, nada.
    assert _shape_de(conn, "cliopatria", "1700-07-01") == []
    assert _shape_de(conn, "cliopatria", "1900-01-01") == []  # final exclusivo


def test_shape_de_desempata_por_id(conn: _Conexion) -> None:
    """Dos lindes con la misma duración: decidía el orden físico de las filas."""
    v = vigencia(1800, 1900)
    # Ocho territorios: que el azar de los uuid lo haga pasar sin desempate es 1 entre 256.
    x = lote(*(unidad(f"U{i}") for i in range(8)), lindes=[
        linde(f"U{i}", n, caja(-30 + i * 3, lado=1 + n / 10), v) for i in range(8) for n in (1, 2)])
    hf.carga(conn, CLIO, x)
    por_territorio: dict[Any, list[Any]] = {}
    for ter, i in filas(conn, """SELECT territory_id, id FROM hist.v_shape_interp
                                  WHERE interpretacion = 'cliopatria'"""):
        por_territorio.setdefault(ter, []).append(i)
    pintadas = dict(filas(conn, """SELECT territory_id, shape_id
                                     FROM hist.shape_de('cliopatria', DATE '1850-07-01')"""))
    assert pintadas == {t: min(ids) for t, ids in por_territorio.items()}


def test_lindes_en_desempata_por_id(conn: _Conexion) -> None:
    v = vigencia(1800, 1900)
    with conn.cursor() as cur:
        for i in range(8):
            d = polity_defecto(conn, f"Reino {i}", None, -30 + i * 3, v)
            cur.execute("""INSERT INTO hist.territory_shape (territory_id, geom_core,
                                   start_earliest, start_latest, end_earliest, end_latest, src_ref,
                                   assertion_id)
                           SELECT t.territory_id, ST_GeomFromEWKB(%s), %s::date, %s::date,
                                  %s::date, %s::date, %s, t.assertion_id
                             FROM hist.tie t WHERE t.subject_id = %s""",
                        (caja(-30 + i * 3, lado=1), *v.puntos(), f"ohm_relation:88{i}", d))
    minimas = dict(filas(conn, """SELECT sh.territory_id, min(sh.id::text)
                                    FROM hist.v_shape sh WHERE sh.src_ref LIKE 'ohm_relation:%%'
                                   GROUP BY 1"""))
    pintadas = dict(filas(conn, """SELECT territory_id, shape_id::text
                                     FROM hist.lindes_en(DATE '1850-07-01')"""))
    assert {t: pintadas[t] for t in minimas} == minimas


def test_una_linde_con_derivados_no_sale_de_la_interpretacion_por_defecto(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino", None, -30)
    shape = uno(conn, "SELECT id FROM hist.v_shape WHERE src_ref LIKE 'ohm_relation:%%' LIMIT 1")
    hf.carga(conn, CLIO, lote_base())
    ajena = uno(conn, "SELECT id FROM hist.assertion WHERE locator = 'fila A 1'")
    defecto2 = uno(conn, """WITH a AS (INSERT INTO hist.assertion (locator, note)
                                       VALUES ('prueba: otra', 'prueba') RETURNING id),
                                 x AS (INSERT INTO hist.interpretation_assertion
                                              (interpretation_id, assertion_id)
                                       SELECT i.id, a.id FROM hist.interpretation i, a
                                        WHERE i.is_default)
                            SELECT id FROM a""")
    sql = "UPDATE hist.territory_shape SET assertion_id = %s WHERE id = %s"
    with conn.real.transaction(force_rollback=True), conn.cursor() as cur:
        cur.execute(sql, (ajena, shape))  # sin derivados, se admite
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO hist.shape_tierra (shape_id, geom)
                       VALUES (%s, ST_GeomFromEWKB(%s))""", (shape, caja(-30)))
        cur.execute(sql, (defecto2, shape))  # dentro de la de defecto, también
    with (
        pytest.raises(psycopg.errors.CheckViolation, match="tiene derivados"),
        conn.real.transaction(),
        conn.cursor() as cur,
    ):
        cur.execute(sql, (ajena, shape))


def test_los_permisos_de_una_fuente_liberada_no_se_endurecen(conn: _Conexion) -> None:
    with conn.cursor() as cur:
        cur.execute("""UPDATE hist.interpretacion_fuente SET aislada = false
                        WHERE raw_source_id = 'cliopatria'""")
    for campo, valor in (("comercial", False), ("copyleft", True)):
        with (
            pytest.raises(psycopg.errors.CheckViolation, match="no esta aislada"),
            conn.real.transaction(),
            conn.cursor() as cur,
        ):
            cur.execute(f"UPDATE raw.raw_sources SET {campo} = %s WHERE source_id = 'cliopatria'",
                        (valor,))
    # Primero se aísla; después se puede.
    with conn.cursor() as cur:
        cur.execute("""UPDATE hist.interpretacion_fuente SET aislada = true
                        WHERE raw_source_id = 'cliopatria'""")
        cur.execute("UPDATE raw.raw_sources SET comercial = false WHERE source_id = 'cliopatria'")


def test_una_nota_nueva_de_una_afirmacion_recien_creada_no_tumba_la_carga(conn: _Conexion) -> None:
    """`carga_extra` puede pedir el mismo locator dos veces: `datos` estaba sin rellenar."""
    def extra(_cur: Any, _f: Any, _l: Any, afs: Any, _c: Any, _k: Any) -> None:
        primera = afs.de("cliopatria: evento 1", nota="uno")
        afs.descarta(primera)
        assert afs.de("cliopatria: evento 1", nota="dos") == primera

    hf.carga(conn, CLIO, lote_base(), extra=extra)


def test_shape_de_ignora_las_lindes_sin_fecha(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, lote(unidad("A"), lindes=[
        linde("A", 1, caja(-30), Vigencia(None, None, None, None, "unknown"))]))
    assert _shape_de(conn, "cliopatria", "1850-07-01") == []


def test_shape_de_con_instantaneas(conn: _Conexion) -> None:
    def foto_de(anio: int) -> Vigencia:
        return vigencia(anio, anio + 1)

    x = lote(
        unidad("Antigua", "Juguete Antigua", v=vigencia(1000, 1501)),
        unidad("Solo1500", "Juguete 1500", v=foto_de(1500)),
        lindes=[
            linde("Antigua", 1000, caja(-30), foto_de(1000), prefijo="hbm:"),
            linde("Antigua", 1500, caja(-30, lado=1), foto_de(1500), prefijo="hbm:"),
            linde("Solo1500", 1500, caja(-27), foto_de(1500), prefijo="hbm:"),
        ])
    hf.carga(conn, HBM, x)

    # Entre dos instantáneas, la más cercana anterior: solo lo que había en ella.
    d = _shape_de(conn, "historical_basemaps", "1300-07-01")
    assert [(r[0], r[3]) for r in d] == [("hbm:Antigua:1000", "1000-01-01")]
    # Igual: la suya, aunque se pida en cualquier punto del año.
    d = _shape_de(conn, "historical_basemaps", "1500-01-01")
    assert [(r[0], r[3]) for r in d] == [("hbm:Antigua:1500", "1500-01-01"),
                                         ("hbm:Solo1500:1500", "1500-01-01")]
    # Después de la última, sigue la última.
    assert {r[3] for r in _shape_de(conn, "historical_basemaps", "1900-07-01")} == {"1500-01-01"}
    # Antes de la primera, nada.
    assert _shape_de(conn, "historical_basemaps", "0999-12-31") == []
    assert uno(conn, "SELECT hist.instantanea_en('historical_basemaps', DATE '0999-12-31')") is None
    # Una interpretación de intervalo no elige instantánea, y la fecha se devuelve tal cual.
    assert uno(conn, """SELECT hist.instantanea_en('cliopatria', DATE
            '0999-12-31')""").isoformat() == "0999-12-31"


def test_shape_de_antes_de_cristo(conn: _Conexion) -> None:
    v = Vigencia("0500-01-01 BC", "0500-01-01 BC", "0100-01-01 BC", "0100-01-01 BC")
    hf.carga(conn, CLIO, lote(unidad("A", v=v), lindes=[linde("A", 1, caja(-30), v)]))
    assert [r[0] for r in _shape_de(conn, "cliopatria", "0300-07-01 BC")] == ["cliopatria:A:1"]
    assert _shape_de(conn, "cliopatria", "0050-07-01 BC") == []


def test_shape_de_no_mezcla_interpretaciones(conn: _Conexion) -> None:
    polity_defecto(conn, "Reino de Prueba", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    hf.carga(conn, HBM, lote(unidad("H"), lindes=[linde("H", 1, caja(-20), prefijo="hbm:")]))
    assert [r[0] for r in _shape_de(conn, "cliopatria", "1850-07-01")] == ["cliopatria:A:1"]
    assert [r[0] for r in _shape_de(conn, "historical_basemaps", "1850-07-01")] == ["hbm:H:1"]
    defecto = uno(conn, "SELECT key FROM hist.interpretation WHERE is_default")
    assert {r[0] for r in _shape_de(conn, defecto, "1850-07-01")}.isdisjoint(
        {"cliopatria:A:1", "hbm:H:1"})


def test_shape_de_dice_a_que_entidad_equivale(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino de Prueba", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM geo.sincronizar_hist_polity()")
    entidad = uno(conn, """SELECT entidad_id FROM geo.entidad_codigo
                            WHERE esquema = 'hist_polity' AND codigo = %s""", d)
    assert entidad is not None
    fila = filas(conn, """SELECT destino_entidad_id FROM hist.shape_de('cliopatria', DATE
            '1850-07-01')
                           WHERE src_ref = 'cliopatria:A:1'""")
    assert fila == [(entidad,)]


# ── El aislamiento ────────────────────────────────────────────────────────────


def test_las_lecturas_de_defecto_no_ven_nada_de_la_fuente(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Reino de Prueba", "Q90000001", -30)

    def defecto() -> dict[str, Any]:
        return {
            "v_shape": sorted(filas(conn, "SELECT id::text FROM hist.v_shape")),
            "v_shape_base": sorted(filas(conn, "SELECT id::text FROM hist.v_shape_base")),
            "lindes_en": sorted(filas(conn, """SELECT shape_id::text, polity_id::text, nombre
                                                 FROM hist.lindes_en(DATE '1850-07-01')""")),
            "v_polity": sorted(filas(conn, "SELECT entity_id::text FROM hist.v_polity")),
            "v_tie": sorted(filas(conn, "SELECT id::text FROM hist.v_tie")),
            "v_name": sorted(filas(conn, "SELECT id::text FROM hist.v_name")),
            "v_code": sorted(filas(conn, "SELECT id::text FROM hist.v_entity_code")),
        }

    antes = defecto()
    assert (d,) in antes["v_polity"]
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    hf.carga(conn, HBM, lote(unidad("H"), lindes=[linde("H", 1, caja(-20), prefijo="hbm:")]))
    assert uno(conn, "SELECT count(*) FROM hist.polity") >= len(antes["v_polity"]) + 2
    assert defecto() == antes


def test_el_espejo_no_crea_nada_de_la_fuente(conn: _Conexion) -> None:
    hf.carga(conn, CLIO, _con_evidencia())
    unidad_id = uno(conn, """SELECT entity_id::text FROM hist.v_polity_interp WHERE
            interpretacion = 'cliopatria'""")
    linde_id = uno(conn, """SELECT id::text FROM hist.v_shape_interp WHERE interpretacion =
            'cliopatria'""")
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM geo.sincronizar_hist_polity()")
    assert uno(conn, "SELECT count(*) FROM geo.entidad WHERE codigo_legacy = %s", unidad_id) == 0
    assert uno(conn, "SELECT count(*) FROM geo.entidad_codigo WHERE codigo = %s", unidad_id) == 0
    assert uno(conn, """SELECT count(*) FROM geo.entidad_frontera WHERE origen_id = %s""",
            linde_id) == 0


def test_una_fuente_no_toca_las_polities_de_defecto(conn: _Conexion) -> None:
    d = polity_defecto(conn, "Juguete Alfa", "Q90000001", -30)
    hf.carga(conn, CLIO, _con_evidencia(_qid("Q90000001")))
    # Ni sus nombres, códigos o vínculos cuelgan de la polity por defecto...
    assert uno(conn, """SELECT count(*) FROM hist.v_name_interp
                         WHERE interpretacion = 'cliopatria' AND entity_id = %s""", d) == 0
    assert uno(conn, """SELECT count(*) FROM hist.v_tie_interp
                         WHERE interpretacion = 'cliopatria' AND subject_id = %s""", d) == 0
    # ...ni usa los esquemas que `hist-ohm-sync` lee para fundir.
    assert uno(conn, """SELECT count(*) FROM hist.v_entity_code_interp
                         WHERE interpretacion = 'cliopatria' AND scheme = 'wikidata'""") == 0
