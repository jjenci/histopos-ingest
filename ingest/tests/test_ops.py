"""La bitácora de ejecuciones (`ops.job`) y el decorador `@con_job`.

La regla que gobierna todo este módulo: **la bitácora observa el trabajo, nunca
lo impide**. Si la BD de control no responde, el comando tiene que seguir
adelante — perder la traza de una ingesta es malo, perder la ingesta es peor.
"""

from __future__ import annotations

import contextlib
import threading
import time

import pytest

from datamaps_ingest import ops


class FakeCursor:
    def __init__(self, sink: list[tuple[str, tuple]], previo: str | None = None) -> None:
        self._sink = sink
        self._previo = previo
        self._row: tuple | None = None

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        self._sink.append((sql, params))
        if "INSERT INTO ops.job" in sql and "RETURNING id" in sql:
            self._row = (7,)
        elif "FROM staging.normalization_runs" in sql:
            self._row = (2, 1, 3, 1200, 5, 1, 40)
        elif "RETURNING CASE WHEN a.estado" in sql:
            # cerrar_job: el estado final que ya tenía (el reaper), o nada.
            self._row = (self._previo,)
        else:
            self._row = None

    def executemany(self, sql: str, seq: list) -> None:
        for params in seq:
            self._sink.append((sql, params))

    def fetchone(self) -> tuple | None:
        return self._row


class FakeConn:
    def __init__(self) -> None:
        self.sql: list[tuple[str, tuple]] = []
        self.previo: str | None = None

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.sql, self.previo)

    def latidos(self) -> int:
        return sum(1 for s, _ in self.sql if "SET heartbeat_en = now() WHERE id" in s)

    def textos(self) -> str:
        return " ".join(s for s, _ in self.sql)


@pytest.fixture
def conn_falsa(monkeypatch: pytest.MonkeyPatch) -> FakeConn:
    conn = FakeConn()

    @contextlib.contextmanager
    def _fake():
        yield conn

    monkeypatch.setattr(ops, "bitacora_connection", _fake)
    return conn


@pytest.fixture(autouse=True)
def sin_job_heredado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ops.JOB_ENV, raising=False)


# ── job_actual ────────────────────────────────────────────────────────────────


def test_job_actual_lee_el_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ops.job_actual() is None
    monkeypatch.setenv(ops.JOB_ENV, "42")
    assert ops.job_actual() == 42


def test_job_actual_tolera_basura(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un valor corrupto no debe reventar una ingesta de dos horas."""
    monkeypatch.setenv(ops.JOB_ENV, "no-es-un-numero")
    assert ops.job_actual() is None


# ── El decorador ──────────────────────────────────────────────────────────────


def test_crea_y_cierra_un_job_propio(conn_falsa: FakeConn) -> None:
    @ops.con_job("series-validate")
    def comando(**kwargs):
        # Dentro del comando, el job ya está publicado en el entorno para que el
        # pipeline pueda etiquetar sus runs con él.
        assert ops.job_actual() == 7
        return "hecho"

    assert comando() == "hecho"
    texto = conn_falsa.textos()
    assert "INSERT INTO ops.job" in texto
    assert "UPDATE ops.job" in texto
    estados = [p[0] for s, p in conn_falsa.sql if s.strip().startswith("UPDATE ops.job")]
    assert "succeeded" in estados
    assert ops.job_actual() is None, "el entorno queda limpio al terminar"


def test_un_fallo_cierra_el_job_y_propaga(conn_falsa: FakeConn) -> None:
    @ops.con_job("series-validate")
    def comando():
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        comando()

    estados = [p[0] for s, p in conn_falsa.sql if s.strip().startswith("UPDATE ops.job")]
    assert "failed" in estados


def test_adopta_el_job_del_worker_sin_crear_otro(
    conn_falsa: FakeConn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si lo lanzó el worker, la fila ya existe y el dueño del ciclo de vida es
    él: crear otra aquí duplicaría la ejecución en la pantalla de procesos."""
    monkeypatch.setenv(ops.JOB_ENV, "99")

    @ops.con_job("series-validate")
    def comando():
        assert ops.job_actual() == 99
        return "ok"

    assert comando() == "ok"
    assert conn_falsa.sql == [], "no debe tocar ops.job"


def test_la_bitacora_caida_no_bloquea_el_comando(monkeypatch: pytest.MonkeyPatch) -> None:
    @contextlib.contextmanager
    def _rota():
        raise RuntimeError("no hay BD de control")
        yield  # pragma: no cover

    monkeypatch.setattr(ops, "bitacora_connection", _rota)

    @ops.con_job("series-validate")
    def comando():
        return "el trabajo sale igual"

    assert comando() == "el trabajo sale igual"


# ── El latido de los jobs de CLI ──────────────────────────────────────────────


def _hilos_de_latido() -> list[threading.Thread]:
    return [h for h in threading.enumerate() if h.name.startswith("latido-job-")]


def test_un_job_de_cli_late_mientras_corre_y_deja_de_latir_al_acabar(
    conn_falsa: FakeConn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin latido, el reaper de rutina (2 min sin heartbeat) marcaba `failed` una
    ingesta de CLI larga mientras seguía corriendo (job 187)."""
    monkeypatch.setattr(ops, "LATIDO_S", 0.02)

    @ops.con_job("series-validate")
    def comando():
        time.sleep(0.2)
        return "hecho"

    assert comando() == "hecho"
    assert conn_falsa.latidos() >= 3, "tiene que latir varias veces durante el trabajo"
    assert _hilos_de_latido() == [], "el hilo se para al terminar"
    antes = conn_falsa.latidos()
    time.sleep(0.1)
    assert conn_falsa.latidos() == antes, "ni un latido después del cierre"


def test_el_latido_tambien_se_para_si_el_comando_falla(
    conn_falsa: FakeConn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ops, "LATIDO_S", 0.01)

    @ops.con_job("series-validate")
    def comando():
        time.sleep(0.05)
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        comando()
    assert _hilos_de_latido() == []


def test_un_latido_que_falla_no_tumba_el_comando(
    conn_falsa: FakeConn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ops, "LATIDO_S", 0.01)
    llamadas = []

    def _roto(conn, job_id):
        llamadas.append(job_id)
        raise RuntimeError("BD caída a mitad")

    monkeypatch.setattr(ops, "heartbeat", _roto)

    @ops.con_job("series-validate")
    def comando():
        time.sleep(0.1)
        return "el trabajo sale igual"

    assert comando() == "el trabajo sale igual"
    assert len(llamadas) >= 2, "un latido fallido no para los siguientes"
    estados = [p[0] for s, p in conn_falsa.sql if s.strip().startswith("UPDATE ops.job")]
    assert "succeeded" in estados


def test_el_cierre_avisa_si_el_reaper_ya_lo_habia_cerrado(
    conn_falsa: FakeConn, capsys: pytest.CaptureFixture[str]
) -> None:
    """El cierre del dueño manda, pero no pisa en silencio: avisa por stderr y la
    SQL anota el cierre anterior en error_resumen."""
    conn_falsa.previo = "failed"

    @ops.con_job("series-validate")
    def comando():
        return "hecho"

    assert comando() == "hecho"
    assert "ya estaba 'failed'" in capsys.readouterr().err
    cierre = next(s for s, _ in conn_falsa.sql if "RETURNING CASE WHEN a.estado" in s)
    assert "ya estaba %%s desde %%s" in cierre


def test_un_cierre_normal_no_avisa(
    conn_falsa: FakeConn, capsys: pytest.CaptureFixture[str]
) -> None:
    @ops.con_job("series-validate")
    def comando():
        return "hecho"

    comando()
    assert "ya estaba" not in capsys.readouterr().err


def test_solo_se_guardan_argumentos_serializables() -> None:
    from pathlib import Path

    args = ops._args_de_click(
        {"source_id": "imf_weo_2026_04", "nult": 5, "mesas": True,
         "vacio": None, "ruta": Path("/tmp/x"), "objeto": object()}
    )
    assert args == {"source_id": "imf_weo_2026_04", "nult": 5, "mesas": True}


# ── Helpers de la cola ────────────────────────────────────────────────────────


def test_escribir_log_agrupa_y_actualiza_los_desnormalizados(conn_falsa: FakeConn) -> None:
    ops.escribir_log(conn_falsa, 7, [("stdout", "uno"), ("stdout", "dos")])
    inserts = [s for s, _ in conn_falsa.sql if "INSERT INTO ops.job_log" in s]
    updates = [(s, p) for s, p in conn_falsa.sql if "UPDATE ops.job" in s]
    assert len(inserts) == 2, "las líneas van en un executemany, no una a una"
    assert len(updates) == 1, "un solo UPDATE por lote, no uno por línea"
    assert updates[0][1][0] == "dos", "ultima_linea es la última del lote"
    assert updates[0][1][1] == 2, "lineas_log suma el tamaño del lote"


def test_escribir_log_vacio_no_hace_nada(conn_falsa: FakeConn) -> None:
    ops.escribir_log(conn_falsa, 7, [])
    assert conn_falsa.sql == []


def test_resumen_sale_de_validations_no_de_la_tabla_de_hechos(conn_falsa: FakeConn) -> None:
    resumen = ops.resumen_de_runs(conn_falsa, 7)
    assert resumen == {
        "runs_total": 3, "runs_publicados": 2, "runs_fallidos": 1,
        "observaciones": 1200, "series_publicadas": 5,
        "series_no_mapeadas": 1, "series_filtradas": 40,
    }
    sql = conn_falsa.textos()
    assert "indicadores.observacion" not in sql, (
        "el resumen no debe tocar la tabla de hechos: se pinta en cada refresco"
    )


def test_cerrar_job_exige_un_estado_final(conn_falsa: FakeConn) -> None:
    with pytest.raises(ValueError, match="estado final"):
        ops.cerrar_job(conn_falsa, 7, estado="running")
