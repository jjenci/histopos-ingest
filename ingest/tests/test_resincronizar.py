"""divisiones-resincronizar (fase 7, R34): tras un empuje de worldgeo que cambia padres.

Sin BD: la consulta de desfase (la de `resync-desfase.sql`, por cartografía en vez de con la
cartografía y la fuente escritas), la llamada a `geo.sincronizar_admin_area` por tanda con un
COMMIT por tanda, y el comando: el simulacro solo lee, sin desfase no escribe nada y con desfase
encadena sincronizar → niveles de las cartografías de esas fuentes → resoluciones de esas
fuentes → recuento.

Con BD (se saltan sin `DATAMAPS_TEST_DSN`): la consulta y la función corren contra el esquema de
verdad, en una transacción que se revierte.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any

import pytest
from click.testing import CliRunner

from datamaps_ingest import cli, niveles, resincronizar, resoluciones
from datamaps_ingest.resincronizar import Tanda


class _Cursor:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn
        self._uno: tuple | None = None
        self._todas: list[tuple] = []

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self.conn.ejecutadas.append((sql, params))
        if "to_regprocedure" in sql:
            self._uno = (self.conn.migrada,)
        elif "sincronizar_admin_area(%s" in sql:
            self._uno = (10, 0, 0, 0, 3, 1, 0)
        elif "FROM geo.cartografia_fuente cf WHERE" in sql:
            self._todas = [("geoboundaries_cgaz",)]
        elif "FROM world.admin_area" in sql:
            self._todas = self.conn.desfase.pop(0) if self.conn.desfase else []

    def fetchone(self) -> tuple | None:
        return self._uno

    def fetchall(self) -> list[tuple]:
        return self._todas


class _Conn:
    def __init__(self, desfase: list[list[tuple]] | None = None, migrada: bool = True) -> None:
        self.desfase = desfase or []
        self.migrada = migrada
        self.ejecutadas: list[tuple[str, Any]] = []
        self.commits = 0
        self.rollbacks = 0
        self.read_only = False

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


# ── El módulo ─────────────────────────────────────────────────────────────────────


def test_la_consulta_es_la_del_desfase_sin_cartografia_ni_fuente_escritas() -> None:
    sql = resincronizar.DESFASE_SQL
    assert "geo.cartografia_fuente" in sql
    assert "n.padre_id IS DISTINCT FROM kp.entidad_id" in sql
    assert "a.level BETWEEN cf.profundidad_desde AND cf.profundidad_hasta" in sql
    assert "geoboundaries" not in sql and "natural_earth" not in sql
    assert sql.count(f"'{resincronizar.ESQUEMA_ADMIN_AREA}'") == 2


def test_desfasadas_devuelve_las_tandas_con_su_tope() -> None:
    conn = _Conn([[("geoboundaries_gbopen", "FRA", 3, 12), ("geoboundaries_cgaz", "ESP", 2, 1)]])
    tandas = resincronizar.desfasadas(conn)
    assert tandas == [Tanda("geoboundaries_gbopen", "FRA", 3, 12),
                      Tanda("geoboundaries_cgaz", "ESP", 2, 1)]
    assert any("SET LOCAL statement_timeout" in s for s, _ in conn.ejecutadas)
    assert conn.commits == 0


def test_sin_migracion_lo_dice() -> None:
    with pytest.raises(resincronizar.SinMigracionError, match="131"):
        resincronizar.desfasadas(_Conn(migrada=False))


def test_sincronizar_llama_a_la_funcion_por_tanda_con_un_commit_por_tanda() -> None:
    conn = _Conn()
    tandas = [Tanda("geoboundaries_gbopen", "FRA", 3, 12), Tanda("geoboundaries_cgaz", None, None)]
    r = resincronizar.sincronizar(conn, tandas)
    llamadas = [p for s, p in conn.ejecutadas if "sincronizar_admin_area(%s" in s]
    assert llamadas == [("geoboundaries_gbopen", "FRA", 3), ("geoboundaries_cgaz", None, None)]
    assert conn.commits == 2
    assert [f["aristas"] for f in r] == [3, 3] and r[0]["tanda"] == tandas[0]


def test_sincronizar_sin_confirmar_no_hace_commit() -> None:
    conn = _Conn()
    resincronizar.sincronizar(conn, [Tanda("x", "ZZZ", 1)], confirmar=False)
    assert conn.commits == 0


# ── El comando ────────────────────────────────────────────────────────────────────


@pytest.fixture
def comando(monkeypatch: pytest.MonkeyPatch):
    """La CLI con la BD doblada; anota lo que encadena."""
    pasos: list[tuple] = []

    def preparar(desfase: list[list[tuple]]) -> _Conn:
        conn = _Conn(desfase)

        @contextmanager
        def conexion(**_kw):
            yield conn

        def refrescar_niveles(c, cartografia=None, **_kw):
            pasos.append(("niveles", cartografia))
            return []

        def refrescar_resoluciones(c, fuentes=None, **_kw):
            pasos.append(("resoluciones", list(fuentes)))
            return [{"fronteras": 4, "fallidas": []}]

        monkeypatch.setattr(cli, "connection", conexion)
        monkeypatch.setattr(niveles, "refrescar", refrescar_niveles)
        monkeypatch.setattr(resoluciones, "refrescar", refrescar_resoluciones)
        return conn

    def invocar(*args: str):
        return CliRunner().invoke(cli.main, ["divisiones-resincronizar", *args])

    return preparar, invocar, pasos


def test_cli_simulacro_solo_lee(comando) -> None:
    preparar, invocar, pasos = comando
    conn = preparar([[("geoboundaries_gbopen", "FRA", 3, 12)]])
    r = invocar("--dry-run")
    assert r.exit_code == 0, r.output
    assert "Divisiones desfasadas: 12 en 1 tandas" in r.output
    assert "geoboundaries_gbopen FRA nivel 3: 12" in r.output and "SIMULACRO" in r.output
    assert conn.read_only and conn.commits == 0 and not pasos
    assert not [s for s, _ in conn.ejecutadas if "sincronizar_admin_area(%s" in s]


def test_cli_sin_desfase_no_hace_nada(comando) -> None:
    preparar, invocar, pasos = comando
    conn = preparar([[]])
    r = invocar()
    assert r.exit_code == 0, r.output
    assert "Divisiones desfasadas: 0 en 0 tandas" in r.output
    assert "Nada que resincronizar" in r.output
    assert conn.commits == 0 and not pasos


def test_cli_encadena_sincronizar_niveles_y_resoluciones(comando) -> None:
    preparar, invocar, pasos = comando
    conn = preparar([[("geoboundaries_gbopen", "FRA", 3, 12), ("geoboundaries_cgaz", "FRA", 2, 1)],
                     []])
    r = invocar()
    assert r.exit_code == 0, r.output
    llamadas = [p for s, p in conn.ejecutadas if "sincronizar_admin_area(%s" in s]
    assert llamadas == [("geoboundaries_gbopen", "FRA", 3), ("geoboundaries_cgaz", "FRA", 2)]
    assert pasos == [("niveles", "geoboundaries_cgaz"),
                     ("resoluciones", ["geoboundaries_cgaz", "geoboundaries_gbopen"])]
    assert "Divisiones desfasadas al acabar: 0" in r.output and "catalogo-refrescar" in r.output


def test_cli_falla_si_queda_desfase(comando) -> None:
    preparar, invocar, _pasos = comando
    preparar([[("geoboundaries_cgaz", "FRA", 2, 1)], [("geoboundaries_cgaz", "FRA", 2, 1)]])
    r = invocar()
    assert r.exit_code != 0 and "quedan 1 divisiones desfasadas" in r.output


def test_cli_fuente_fuerza_la_tanda(comando) -> None:
    preparar, invocar, pasos = comando
    conn = preparar([[], []])
    r = invocar("--fuente", "geoboundaries_gbopen", "--iso3", "fra", "--nivel", "4")
    assert r.exit_code == 0, r.output
    llamadas = [p for s, p in conn.ejecutadas if "sincronizar_admin_area(%s" in s]
    assert llamadas == [("geoboundaries_gbopen", "FRA", 4)]
    assert ("resoluciones", ["geoboundaries_gbopen"]) in pasos


def test_cli_iso3_sin_fuente_no_vale(comando) -> None:
    _preparar, invocar, _pasos = comando
    r = invocar("--iso3", "FRA")
    assert r.exit_code != 0 and "van con --fuente" in r.output


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")


@pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")
def test_bd_la_consulta_y_la_funcion_existen_en_el_esquema() -> None:
    """La consulta corre y la firma de la función es la que se llama (`_exige_migracion`). La
    función no se llama aquí: aun sin filas en la tanda simplifica la geometría de España (la
    casación por IoU de la 131), segundos o minutos según la BD."""
    import psycopg

    with psycopg.connect(DSN, options="-c lock_timeout=2s") as conn:
        try:
            conn.read_only = True
            tandas = resincronizar.desfasadas(conn)
            assert all(t.desfasadas > 0 and t.fuente for t in tandas)
            assert resincronizar.cartografias_de(conn, ["prueba_r34_sin_filas"]) == []
        finally:
            conn.rollback()
