"""La participación genérica (178, ING-51): `elections.participacion` desde el cargador común.

Sin BD: el contrato (`Parseado.participacion`, vacío por defecto: los adaptadores que no la dan
siguen igual), el volcado de `elecciones_load.upsert_participacion_generica` (borra la de la
elección, COPY a temporal y un INSERT; repetida = error del adaptador) y que `ingest-elecciones`
lo llama dentro de su transacción.

Con BD (se saltan sin `DATAMAPS_TEST_DSN`; en el CI, job `bd-desde-cero`): una elección de una
jurisdicción sintética por el camino del cargador (`upsert_eleccion_generica`,
`upsert_circunscripciones`, `upsert_participacion_generica`) en una transacción que se revierte:
la partición dedicada, la recarga que sustituye y los CHECK. Con una BD desechable (se saltan con
más de 100.000 observaciones), como `test_congreso_generico.py`.
"""

from __future__ import annotations

import inspect
import os
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest import cli, elecciones_load
from datamaps_ingest.sources.elecciones_base import (
    Circunscripcion,
    EleccionMeta,
    Parseado,
    Participacion,
)

META = EleccionMeta(
    slug="yy-prueba-2031-05-04", jurisdiccion_id="YY-PR", fecha=date(2031, 5, 4),
    denominacion="Prueba 178", escanos_totales=8, source_id="mir_infoelectoral_resultados",
    esquema_circ="yy_prueba_circ",
)


# ── Sin BD ────────────────────────────────────────────────────────────────────────────


@dataclass
class _Copy:
    filas: list[tuple] = field(default_factory=list)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def write_row(self, fila: tuple) -> None:
        self.filas.append(fila)


class _Cur:
    def __init__(self, conn: _Conn) -> None:
        self.conn, self.rowcount = conn, 7

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        self.conn.log.append((" ".join(sql.split()), params))

    def copy(self, sql: str) -> _Copy:
        c = _Copy()
        self.conn.copias.append(c)
        return c


class _Conn:
    def __init__(self) -> None:
        self.log: list[tuple[str, tuple]] = []
        self.copias: list[_Copy] = []

    def cursor(self) -> _Cur:
        return _Cur(self)


def test_el_contrato_trae_la_participacion_vacia_por_defecto() -> None:
    assert Parseado([], [], []).participacion == []
    p = Participacion("01", censo=10)
    assert (p.votantes, p.vuelta, p.tier) == (None, 1, 1)


def test_vuelca_la_participacion_mapeada_a_su_entidad() -> None:
    conn = _Conn()
    filas = [Participacion("01", 300, 200, 160, 10, 5),
             Participacion("02", censo=50, votantes=40, vuelta=2),
             Participacion("01", votos_nulos=1, tier=2)]
    mapa = {("01", 1): 9001, ("02", 1): 9002, ("01", 2): 9003}
    assert elecciones_load.upsert_participacion_generica(conn, META, filas, mapa) == (7, 7)
    sqls = [s for s, _ in conn.log]
    assert sqls[0] == "DELETE FROM elections.participacion WHERE eleccion_id = %s"
    assert conn.log[0][1] == (META.slug,)
    assert sqls[-1].startswith("INSERT INTO elections.participacion")
    (copia,) = conn.copias
    assert copia.filas == [
        (0, 9001, 1, 1, 300, 200, 160, 10, 5),
        (1, 9002, 2, 1, 50, 40, None, None, None),
        (2, 9003, 1, 2, None, None, None, None, 1),
    ]


def test_sin_participacion_solo_borra_la_vieja() -> None:
    conn = _Conn()
    assert elecciones_load.upsert_participacion_generica(conn, META, [], {}) == (7, 0)
    assert len(conn.log) == 1 and not conn.copias


def test_una_participacion_repetida_es_un_error_del_adaptador() -> None:
    with pytest.raises(ValueError, match="repetida"):
        elecciones_load.upsert_participacion_generica(
            _Conn(), META, [Participacion("01", 1), Participacion("01", 2)], {("01", 1): 9001})


def test_ingest_elecciones_la_escribe_en_su_transaccion() -> None:
    src = inspect.getsource(cli)
    i = src.index("elecciones_load.upsert_resultados_genericos(")
    j = src.index("elecciones_load.upsert_participacion_generica(", i)
    k = src.index("conn.commit()", j)
    assert i < j < k
    assert "parseado.participacion, mapa_circ)" in src[j:k]


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")
UMBRAL_BD_DESECHABLE = 100_000


def _up_178() -> str:
    candidatos = [Path("/db"), Path(__file__).resolve().parents[2] / "db"]
    raiz = next(d for d in candidatos if (d / "migrations").is_dir())
    (ruta,) = (raiz / "migrations").glob("178_*.up.sql")
    return ruta.read_text(encoding="utf-8")


def _es_bd_con_datos(c) -> bool:
    estimadas = c.execute("SELECT reltuples FROM pg_class"
                          " WHERE oid = 'indicadores.observacion'::regclass").fetchone()[0]
    if estimadas is not None and estimadas > UMBRAL_BD_DESECHABLE:
        return True
    return c.execute("SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT %s) x",
                     (UMBRAL_BD_DESECHABLE + 1,)).fetchone()[0] > UMBRAL_BD_DESECHABLE


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            if _es_bd_con_datos(c):
                pytest.skip(f"BD con datos (más de {UMBRAL_BD_DESECHABLE} observaciones): solo en "
                            "una BD desechable")
            if not c.execute("SELECT to_regclass('elections.participacion') IS NOT NULL"
                             ).fetchone()[0]:
                c.execute(_up_178())
            ent = str(uuid.uuid4())
            c.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')",
                      (ent,))
            pais = c.execute(
                "INSERT INTO geo.entidad (entity_id, tipo, nombre, clase)"
                " VALUES (%s, 'territorio', 'Prueba 178 · país', 'pais') RETURNING id",
                (ent,)).fetchone()[0]
            c.execute("INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema,"
                      " nombre_camara) VALUES (%s, %s, 'congreso', 'lista_pr', 'Prueba')",
                      (META.jurisdiccion_id, pais))
            yield c
        finally:
            c.rollback()


def _cargar(c, filas: list[Participacion]) -> tuple[int, int]:
    elecciones_load.upsert_eleccion_generica(c, META)
    mapa = elecciones_load.upsert_circunscripciones(
        c, META, [Circunscripcion("A", "Prueba A", escanos=3),
                  Circunscripcion("B", "Prueba B", escanos=5)])
    return elecciones_load.upsert_participacion_generica(c, META, filas, mapa)


@con_bd
def test_la_participacion_va_a_su_particion_y_se_sustituye(conn) -> None:
    assert _cargar(conn, [Participacion("A", 300, 200, 160, 10, 5),
                          Participacion("B", 50, 40)]) == (0, 2)
    particion = "elections.participacion_yy_prueba_2031_05_04"
    assert conn.execute("SELECT count(*), sum(censo), sum(votantes)"
                        f" FROM {particion}").fetchone() == (2, 350, 240)
    assert conn.execute("SELECT count(*) FROM elections.participacion_default"
                        " WHERE eleccion_id = %s", (META.slug,)).fetchone()[0] == 0
    # Recargar con una sola: la otra no se queda.
    assert _cargar(conn, [Participacion("B", 60, 41)]) == (2, 1)
    assert conn.execute("SELECT censo, votantes FROM elections.participacion"
                        " WHERE eleccion_id = %s", (META.slug,)).fetchall() == [(60, 41)]


@con_bd
@pytest.mark.parametrize("fila", [Participacion("A"), Participacion("A", censo=-1)])
def test_los_check_de_la_participacion(conn, fila) -> None:
    import psycopg

    with pytest.raises(psycopg.errors.CheckViolation):
        _cargar(conn, [fila])
