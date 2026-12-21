"""La lista blanca del worker: lo único que separa "encolar" de "ejecutar".

La app web no autentica a nadie (decisión consciente: corre en localhost tras un
túnel). Eso hace que estos tests sean la defensa real: mientras `construir_argv`
solo pueda producir argv de comandos declarados, con argumentos declarados y
valores tipados, una fila maliciosa en `ops.job` no puede ejecutar nada nuevo.
"""

from __future__ import annotations

import re

import pytest

from datamaps_ingest import indicadores, worker
from datamaps_ingest.worker import COMANDOS, ComandoNoPermitidoError, construir_argv

FUENTE = "imf_weo_2026_04"


# ── Camino normal ─────────────────────────────────────────────────────────────


def test_argv_minimo_no_lleva_flags_de_mas() -> None:
    argv = construir_argv("ping")
    assert argv[1:] == ["-m", "datamaps_ingest.cli", "ping"]


def test_argv_con_opciones() -> None:
    argv = construir_argv("series-ingest", {"source": FUENTE, "nult": 5})
    assert argv[3] == "series-ingest"
    assert "--source" in argv and FUENTE in argv
    assert argv[argv.index("--nult") + 1] == "5"


def test_bool_pareado_emite_la_forma_negativa() -> None:
    """`--mesas/--no-mesas` de click necesita el flag contrario, no la omisión:
    omitirlo dejaría el default `True` y cargaría 2 M de filas sin pedirlo."""
    assert "--no-mesas" in construir_argv("ingest-congreso",
                                          {"anio": 2019, "mes": 11, "mesas": False})
    assert "--mesas" in construir_argv("ingest-congreso",
                                       {"anio": 2019, "mes": 11, "mesas": True})


def test_flag_simple_se_omite_cuando_es_falso() -> None:
    argv = construir_argv("series-discover", {"source": FUENTE, "solo_nuevas": False})
    assert "--solo-nuevas" not in argv


def test_watch_argv_con_opciones() -> None:
    argv = construir_argv(
        "watch", {"source": FUENTE, "dry_run": True, "forzar": False, "max_encolados": 3}
    )
    assert argv[3] == "watch"
    assert argv[argv.index("--source") + 1] == FUENTE
    assert "--dry-run" in argv and "--forzar" not in argv
    assert argv[argv.index("--max-encolados") + 1] == "3"


def test_watch_no_expone_aceptar() -> None:
    """Dar por resuelta una revisión es decisión de una persona, no de la cola."""
    with pytest.raises(ComandoNoPermitidoError, match="no declarados"):
        construir_argv("watch", {"aceptar": True})


def test_watch_tope_de_encolados() -> None:
    with pytest.raises(ComandoNoPermitidoError, match="máximo"):
        construir_argv("watch", {"max_encolados": 500})


def test_ingest_mir_argv_y_sin_zip() -> None:
    """El Senado/europeas/municipales (157): tipo, año y mes desde la cola. `--zip` es
    una ruta dentro del contenedor y solo existe en la terminal."""
    argv = construir_argv("ingest-mir", {"tipo": "senado", "anio": 2019, "mes": 11})
    assert argv[3] == "ingest-mir"
    assert argv[argv.index("--tipo") + 1] == "senado"
    assert argv[argv.index("--anio") + 1] == "2019"
    assert argv[argv.index("--mes") + 1] == "11"
    with pytest.raises(ComandoNoPermitidoError, match="no declarados"):
        construir_argv("ingest-mir", {"tipo": "senado", "anio": 2019, "mes": 11,
                                      "zip": "/etc/passwd"})


# ── Rechazos ──────────────────────────────────────────────────────────────────


def test_comando_fuera_de_la_lista_blanca() -> None:
    with pytest.raises(ComandoNoPermitidoError, match="lista blanca"):
        construir_argv("rm")


def test_argumento_no_declarado() -> None:
    """Aunque el flag exista en el CLI real: si no está declarado aquí, no pasa.
    `--path` es el caso concreto — no exponerlo elimina el path traversal."""
    with pytest.raises(ComandoNoPermitidoError, match="no declarados"):
        construir_argv("catalog-load", {"path": "/etc/passwd"})


def test_falta_argumento_requerido() -> None:
    with pytest.raises(ComandoNoPermitidoError, match="requerido"):
        construir_argv("series-ingest", {})


@pytest.mark.parametrize("veneno", [
    "x; rm -rf /",
    "x && curl evil.test",
    "$(whoami)",
    "`id`",
    "../../etc/passwd",
    "x\nrm -rf /",
    "--otro-flag",
])
def test_valores_con_metacaracteres_se_rechazan(veneno: str) -> None:
    """No es que se escapen: es que no llegan a construirse.

    El argv es una lista y `shell=False`, así que ni siquiera habría shell que
    interpretara esto; el patrón está para fallar pronto y ruidosamente en vez de
    lanzar un comando con un argumento absurdo.
    """
    with pytest.raises(ComandoNoPermitidoError):
        construir_argv("series-ingest", {"source": FUENTE, "indicador": veneno})


def test_fuente_desconocida_se_rechaza() -> None:
    with pytest.raises(ComandoNoPermitidoError, match="no es una fuente"):
        construir_argv("series-ingest", {"source": "fuente_inventada"})


def test_entero_fuera_de_rango() -> None:
    with pytest.raises(ComandoNoPermitidoError, match="máximo"):
        construir_argv("ingest-congreso", {"anio": 9999, "mes": 1})


def test_tipos_equivocados() -> None:
    with pytest.raises(ComandoNoPermitidoError, match="entero"):
        construir_argv("series-ingest", {"source": FUENTE, "nult": "5"})
    with pytest.raises(ComandoNoPermitidoError, match="booleano"):
        construir_argv("ingest-all-congreso", {"mesas": "si"})


def test_booleano_no_cuela_como_entero() -> None:
    """`isinstance(True, int)` es cierto en Python; sin el guard explícito
    `nult: True` se convertiría en `--nult 1`."""
    with pytest.raises(ComandoNoPermitidoError, match="entero"):
        construir_argv("series-ingest", {"source": FUENTE, "nult": True})


# ── Coherencia con el resto del sistema ───────────────────────────────────────


def test_toda_fuente_con_adaptador_es_lanzable() -> None:
    for source_id in indicadores.SOURCES:
        assert construir_argv("series-ingest", {"source": source_id})


def test_el_catalogo_sql_declara_los_mismos_comandos() -> None:
    """`ops.comando` (sembrada por las migraciones) y `worker.COMANDOS` tienen que
    listar lo mismo: si divergen, la UI ofrece botones que el worker rechaza, o un
    comando queda sin poder registrar su ejecución —`ops.job.comando` tiene FK
    contra `ops.comando`, así que uno sin sembrar ni siquiera se puede encolar.

    Se miran TODAS las migraciones y no solo la 037: la semilla original vive allí,
    pero cada comando nuevo llega con la suya, y comprobar una sola dejaría de
    cubrir justo lo que se acaba de añadir."""
    en_sql = _comandos_sembrados()

    assert en_sql == set(COMANDOS), (
        f"solo en SQL: {sorted(en_sql - set(COMANDOS))} · "
        f"solo en COMANDOS: {sorted(set(COMANDOS) - en_sql)}"
    )


def test_el_argv_apunta_al_cli_del_paquete() -> None:
    """Nunca a un script suelto ni a una ruta del sistema."""
    for clave in COMANDOS:
        argv = _argv_minimo(clave)
        assert argv[1:3] == ["-m", "datamaps_ingest.cli"]
        assert argv[3] == COMANDOS[clave].subcomando


def _comandos_sembrados() -> set[str]:
    """Las claves que las migraciones insertan en `ops.comando`.

    Se buscan en `/db/migrations` (montado ro dentro del contenedor) o en el
    checkout. Que no aparezca ninguna es un FALLO y no un skip: este test existe
    justamente para que nadie toque un lado y olvide el otro, y un skip silencioso
    lo convertiría en decorado."""
    from pathlib import Path

    candidatos = [
        Path("/db/migrations"),
        Path(__file__).resolve().parents[2] / "db/migrations",
    ]
    directorio = next((d for d in candidatos if d.is_dir()), None)
    assert directorio is not None, f"no encuentro las migraciones en {candidatos}"

    claves: set[str] = set()
    for ruta in sorted(directorio.glob("*.up.sql")):
        sql = ruta.read_text(encoding="utf-8")
        # Cada INSERT por separado: una migración puede tener varios, y cortar solo
        # por el primero se dejaría fuera los demás.
        for bloque in sql.split("INSERT INTO ops.comando")[1:]:
            # Hasta el `;` que cierra ESE insert; más allá empieza otro DDL cuyas
            # tuplas no son comandos.
            bloque = bloque.split(";", 1)[0]
            claves |= set(re.findall(r"^\s*\('([a-z][a-z0-9-]*)',", bloque, re.MULTILINE))

    assert claves, f"ninguna migración de {directorio} siembra ops.comando"
    return claves


def _argv_minimo(clave: str) -> list[str]:
    spec = COMANDOS[clave]
    args = {}
    for nombre, p in spec.params.items():
        if not p.requerido:
            continue
        args[nombre] = {
            "enum_fuente": FUENTE,
            "str": "x",
            "int": p.minimo if p.minimo is not None else 1,
            "bool": True,
        }[p.tipo]
    return construir_argv(clave, args)


def test_patron_acepta_los_identificadores_reales() -> None:
    for valido in ["pib_per_capita", "NGDPD", "2852", "CNTR4865", "imf_gdd_2025_09"]:
        assert worker.PATRON_ID.match(valido), valido


# ── El tick del watcher (S1) ──────────────────────────────────────────────────


def test_el_tick_del_watcher_esta_apagado_sin_la_variable_de_entorno() -> None:
    assert worker.intervalo_watch_min({}) is None
    assert worker.intervalo_watch_min({worker.ENV_WATCH_EVERY_MIN: ""}) is None
    assert worker.intervalo_watch_min({worker.ENV_WATCH_EVERY_MIN: "0"}) is None
    assert worker.intervalo_watch_min({worker.ENV_WATCH_EVERY_MIN: "-5"}) is None
    assert worker.intervalo_watch_min({worker.ENV_WATCH_EVERY_MIN: "cada rato"}) is None
    assert worker.intervalo_watch_min({worker.ENV_WATCH_EVERY_MIN: " 360 "}) == 360
    assert not worker.toca_tick_watch(10_000.0, None, None)


def test_el_tick_toca_la_primera_vez_y_luego_cada_n_minutos() -> None:
    assert worker.toca_tick_watch(100.0, None, 5)
    assert not worker.toca_tick_watch(100.0 + 299, 100.0, 5)
    assert worker.toca_tick_watch(100.0 + 300, 100.0, 5)


class _ConnTick:
    """Conexión falsa de la cola: INSERT devuelve un id nuevo o choca con el índice."""

    def __init__(self, vivo: bool = False) -> None:
        self.vivo, self.sql, self.params = vivo, [], []

    def cursor(self) -> _ConnTick:
        return self

    def __enter__(self) -> _ConnTick:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        self.ultimo = " ".join(sql.split())
        self.sql.append(self.ultimo)
        self.params.append(params)

    def fetchone(self) -> tuple | None:
        if self.ultimo.startswith("INSERT INTO ops.job"):
            return None if self.vivo else (41,)
        if self.ultimo.startswith("SELECT id FROM ops.job"):
            return (40,) if self.vivo else None
        return (1,)


def test_el_tick_encola_un_watch_cron_con_la_clave_de_dedupe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(worker.ENV_WATCH_EVERY_MIN, "60")
    conn = _ConnTick()
    w = worker.Worker("w-test")
    assert w._tick_watch(conn)
    insert, params = conn.sql[0], conn.params[0]
    assert insert.startswith("INSERT INTO ops.job")
    comando, _args, origen, solicitado, prioridad, dedupe, _ = params[:7]
    assert (comando, origen, prioridad, dedupe) == ("watch", "cron", 7, "watch:")
    assert solicitado == "cron"


def test_el_tick_no_duplica_si_ya_hay_un_watch_vivo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(worker.ENV_WATCH_EVERY_MIN, "60")
    assert not worker.Worker("w-test")._tick_watch(_ConnTick(vivo=True))


def test_el_tick_no_hace_nada_si_esta_apagado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(worker.ENV_WATCH_EVERY_MIN, raising=False)
    conn = _ConnTick()
    assert not worker.Worker("w-test")._tick_watch(conn)
    assert conn.sql == []


def test_el_tick_no_se_repite_antes_de_tiempo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(worker.ENV_WATCH_EVERY_MIN, "60")
    conn = _ConnTick()
    w = worker.Worker("w-test")
    assert w._tick_watch(conn)
    n = len(conn.sql)
    assert not w._tick_watch(conn)
    assert len(conn.sql) == n


def test_un_fallo_de_la_cola_en_el_tick_no_tumba_el_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(worker.ENV_WATCH_EVERY_MIN, "60")

    class Rota(_ConnTick):
        def execute(self, sql: str, params: tuple = ()) -> None:
            raise RuntimeError("BD caída")

    assert not worker.Worker("w-test")._tick_watch(Rota())


def test_watch_esta_sembrado_con_los_mismos_parametros_que_la_lista_blanca() -> None:
    """La semilla de la 146 y `COMANDOS['watch']` declaran los mismos parámetros."""
    import json
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[2] / "db/migrations"
    sql = (raiz / "146_vigilancia_calendario.up.sql").read_text(encoding="utf-8")
    # El jsonb de `params` va partido en literales SQL adyacentes entre `'series',` y `true,`.
    entre = sql.split("INSERT INTO ops.comando")[1].split("'series',", 1)[1].split("true, 1800")[0]
    params = json.loads("".join(re.findall(r"'([^']*)'", entre)))
    assert {p["nombre"]: p["flag"] for p in params} == {
        n: p.flag for n, p in COMANDOS["watch"].params.items()
    }


# ── Latido (fase 7, A2) ───────────────────────────────────────────────────────


def test_la_ruta_del_latido_por_defecto_y_configurable() -> None:
    assert worker.ruta_latido({}) == "/tmp/worker-latido"
    assert worker.ruta_latido({worker.ENV_LATIDO: "  "}) == "/tmp/worker-latido"
    assert worker.ruta_latido({worker.ENV_LATIDO: "/run/latido"}) == "/run/latido"


def test_escribir_latido_deja_la_hora_y_no_lanza_si_falla(tmp_path) -> None:
    import time

    ruta = tmp_path / "latido"
    assert worker.escribir_latido(str(ruta))
    assert abs(int(ruta.read_text()) - time.time()) < 5
    # Un directorio que no existe: devuelve False, sin excepción.
    assert not worker.escribir_latido(str(tmp_path / "no-existe" / "latido"))


class _ConnNula:
    def __enter__(self) -> _ConnNula:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _worker_en_reposo(monkeypatch: pytest.MonkeyPatch, ruta: str) -> worker.Worker:
    """Un worker con la cola vacía: reaper, sincronización y reclamo de mentira."""
    monkeypatch.setenv(worker.ENV_LATIDO, ruta)
    monkeypatch.setattr(worker, "bitacora_connection", _ConnNula)
    monkeypatch.setattr(worker.ops, "reaper", lambda *a, **k: 0)
    monkeypatch.setattr(worker, "sincronizar_adaptadores", lambda conn: 0)
    monkeypatch.setattr(worker.ops, "reclamar", lambda conn, wid: None)
    return worker.Worker("w-test", once=True)


def test_el_worker_en_reposo_late_tras_cada_reclamo(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    ruta = tmp_path / "latido"
    assert _worker_en_reposo(monkeypatch, str(ruta)).run() == 0
    assert ruta.exists()


def test_un_latido_que_no_se_puede_escribir_no_tumba_el_worker(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    ruta = tmp_path / "no-existe" / "latido"
    assert _worker_en_reposo(monkeypatch, str(ruta)).run() == 0
    assert "no se pudo escribir el latido" in capsys.readouterr().err


def test_un_job_en_marcha_late_con_cada_heartbeat(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    import subprocess
    import sys

    ruta = tmp_path / "latido"
    monkeypatch.setenv(worker.ENV_LATIDO, str(ruta))
    monkeypatch.setattr(worker, "INTERVALO_CONTROL", 0.0)
    latidos: list[int] = []
    monkeypatch.setattr(worker.ops, "heartbeat", lambda conn, job_id: latidos.append(job_id))
    monkeypatch.setattr(worker.ops, "cancelacion_pedida", lambda conn, job_id: False)
    monkeypatch.setattr(worker.ops, "escribir_log", lambda conn, job_id, lineas: None)
    proc = subprocess.Popen(  # noqa: S603 - argv fijo del propio test
        [sys.executable, "-c", "import time; print('hola'); time.sleep(0.5)"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    estado, codigo, _ = worker.Worker("w-test")._bombear(object(), 7, proc, timeout_s=60)
    assert (estado, codigo) == ("succeeded", 0)
    assert latidos and ruta.exists()
