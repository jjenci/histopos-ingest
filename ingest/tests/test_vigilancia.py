"""Watcher S1: la lógica de `vigilancia.py`, sin red y sin servidor.

El núcleo (`debidas`, `clasificar`, `decidir`) es puro. La pasada completa (`vigilar`)
se prueba contra un `RepoMemoria` que imita lo que hace Postgres con la cola: el índice
único parcial de dedupe sobre `ops.job`. El SQL de verdad (`RepoSQL`, `ops.encolar`) se
comprueba aparte con una conexión falsa que registra lo que se le manda.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import requests
from click.testing import CliRunner

from datamaps_ingest import ops, vigilancia
from datamaps_ingest.pipeline import CatalogEntry, Huella, SinSoporte
from datamaps_ingest.vigilancia import (
    Accion,
    Estado,
    Fila,
    FilaCalendario,
    RunInfo,
    clasificar,
    debidas,
    formas_distintas,
    proxima_tras_error,
    vigilar,
)

AHORA = datetime(2026, 10, 26, 9, 0, tzinfo=UTC)
DIA = timedelta(days=1)


def h(valor: str, forma: str = "", **kw: Any) -> Huella:
    return Huella(metodo="api_fecha", valor=valor, forma=forma, **kw)


# ── Dobles ────────────────────────────────────────────────────────────────────


class FuenteFalsa:
    """Adaptador con `huella()` que devuelve (o lanza) lo que se le encole."""

    def __init__(self, source_id: str, *respuestas: Huella | Exception, descubre: bool = False):
        self.source_id = source_id
        self.respuestas = list(respuestas)
        self.llamadas = 0
        if descubre:
            self.descubrir = lambda session: ("u", [])

    def huella(self, session: Any, entradas: Any) -> Huella:
        self.llamadas += 1
        r = self.respuestas.pop(0) if len(self.respuestas) > 1 else self.respuestas[0]
        if isinstance(r, Exception):
            raise r
        return r


class FuenteSinHuella:
    source_id = "sin_huella"


class RepoMemoria:
    """`Repo` en memoria, con la semántica de dedupe de `ux_job_dedupe`."""

    def __init__(self) -> None:
        self.calendario: dict[str, tuple[str, int, int]] = {}
        self.estados: dict[str, Estado] = {}
        self.jobs: dict[int, dict[str, Any]] = {}
        self.eventos: list[dict[str, Any]] = []
        self.runs: dict[str, RunInfo] = {}
        self.sin_capturas: set[str] = set()
        self.escrituras: list[str] = []
        self.commits = 0

    def añade(self, source_id: str, metodo: str = "api_fecha", intervalo: int = 7,
              gracia: int = 24, estado: Estado | None = None) -> None:
        self.calendario[source_id] = (metodo, intervalo, gracia)
        if estado is not None:
            self.estados[source_id] = estado

    # -- lecturas
    def filas(self, source: str | None) -> list[Fila]:
        out = []
        for sid, (metodo, intervalo, gracia) in sorted(self.calendario.items()):
            if source and sid != source:
                continue
            out.append(Fila(sid, metodo, intervalo, gracia, copy.deepcopy(self.estados.get(sid))))
        return out

    def tiene_capturas(self, source_id: str) -> bool:
        return source_id not in self.sin_capturas

    def ultimo_run(self, source_id: str) -> RunInfo | None:
        return self.runs.get(source_id)

    def estado_job(self, job_id: int) -> str | None:
        j = self.jobs.get(job_id)
        return j["estado"] if j else None

    # -- escrituras
    def guardar(self, estado: Estado) -> None:
        self.escrituras.append(f"guardar:{estado.source_id}")
        self.estados[estado.source_id] = copy.deepcopy(estado)

    def marcar_sin_cambio(self, estado: Estado) -> None:
        self.escrituras.append(f"sin_cambio:{estado.source_id}")
        e = self.estados[estado.source_id]
        e.ultima_comprobacion = estado.ultima_comprobacion
        e.proxima_comprobacion = estado.proxima_comprobacion
        e.ultimo_resultado = "sin_cambio"
        e.huella = estado.huella
        e.errores_consecutivos, e.ultimo_error = 0, None
        e.requiere_revision, e.motivo_revision = estado.requiere_revision, estado.motivo_revision

    def registrar_evento(self, source_id: str, **kw: Any) -> None:
        self.escrituras.append(f"evento:{source_id}")
        self.eventos.append({"source_id": source_id, **kw})

    def encolar(self, accion: Accion) -> tuple[int | None, bool]:
        self.escrituras.append(f"encolar:{accion.dedupe_key}")
        for jid, j in self.jobs.items():
            if j["dedupe_key"] == accion.dedupe_key and j["estado"] in ops.ESTADOS_VIVOS:
                return jid, False
        jid = len(self.jobs) + 1
        self.jobs[jid] = {
            "comando": accion.comando, "args": accion.args, "estado": "queued",
            "origen": vigilancia.ORIGEN_CRON, "solicitado_por": vigilancia.SOLICITADO_POR,
            "prioridad": vigilancia.PRIORIDAD_CRON, "dedupe_key": accion.dedupe_key,
        }
        return jid, True

    def commit(self) -> None:
        self.commits += 1

    def vivos(self, comando: str | None = None) -> list[dict[str, Any]]:
        return [
            j for j in self.jobs.values()
            if j["estado"] in ops.ESTADOS_VIVOS and (comando is None or j["comando"] == comando)
        ]


class SesionQueExplota:
    """Si alguien toca la red en un test que no debe, falla."""

    def get(self, *a: Any, **k: Any) -> Any:
        raise AssertionError("no debería haber red")

    head = get


def pasada(repo: RepoMemoria, fuentes: dict[str, Any], ahora: datetime = AHORA,
           **kw: Any) -> tuple[vigilancia.Informe, list[str]]:
    log: list[str] = []
    kw.setdefault("sesion", object())
    informe = vigilar(repo, ahora, fuentes=fuentes, catalogo=[], out=log.append, **kw)
    return informe, log


def estado_baseline(source_id: str = "f", huella: str = "H1", forma: str = "", **kw: Any) -> Estado:
    return Estado(source_id, ultima_comprobacion=AHORA - 8 * DIA,
                  proxima_comprobacion=AHORA - DIA, ultimo_resultado="baseline",
                  huella=huella, huella_ingerida=huella, forma=forma, **kw)


# ── debidas ───────────────────────────────────────────────────────────────────


def _fila(sid: str = "f", metodo: str = "api_fecha", estado: Estado | None = None) -> Fila:
    return Fila(sid, metodo, 7, 24, estado)


def test_debidas_nunca_comprobada() -> None:
    d = debidas([_fila()], AHORA, fuentes={"f": FuenteFalsa("f", h("x"))})
    assert [(x.source_id, x.motivo) for x in d] == [("f", "nunca comprobada")]
    # Con estado pero sin comprobación previa es lo mismo.
    d = debidas([_fila(estado=Estado("f"))], AHORA, fuentes={"f": FuenteFalsa("f", h("x"))})
    assert d[0].motivo == "nunca comprobada"


def test_debidas_vencida_hace_n_dias() -> None:
    e = estado_baseline()
    e.proxima_comprobacion = AHORA - 3 * DIA - timedelta(hours=2)
    d = debidas([_fila(estado=e)], AHORA, fuentes={"f": FuenteFalsa("f", h("x"))})
    assert d[0].motivo == "vencida hace 3d"


def test_debidas_no_toca_si_la_proxima_es_futura() -> None:
    e = estado_baseline()
    e.proxima_comprobacion = AHORA + DIA
    assert debidas([_fila(estado=e)], AHORA, fuentes={"f": FuenteFalsa("f", h("x"))}) == []


def test_debidas_forzada_ignora_la_fecha() -> None:
    e = estado_baseline()
    e.proxima_comprobacion = AHORA + 30 * DIA
    d = debidas([_fila(estado=e)], AHORA, forzar=True, fuentes={"f": FuenteFalsa("f", h("x"))})
    assert d[0].motivo == "forzada"


def test_debidas_excluye_manual_y_fuentes_sin_con_que_vigilarse() -> None:
    fuentes = {"a": FuenteFalsa("a", h("x")), "sin_huella": FuenteSinHuella(),
               "r": FuenteSinHuella()}
    filas = [
        _fila("a", "manual"),          # método manual: nadie lo comprueba
        _fila("sin_huella", "head"),   # método con huella, adaptador sin huella()
        _fila("fantasma", "head"),     # ni siquiera hay adaptador
        _fila("r", "reingesta"),       # la reingesta no necesita huella()
    ]
    assert [d.source_id for d in debidas(filas, AHORA, forzar=True, fuentes=fuentes)] == ["r"]


def test_debidas_orden_las_nunca_comprobadas_primero_y_luego_las_mas_vencidas() -> None:
    fuentes = {s: FuenteFalsa(s, h("x")) for s in "abc"}
    a = estado_baseline("a")
    a.proxima_comprobacion = AHORA - 2 * DIA
    b = estado_baseline("b")
    b.proxima_comprobacion = AHORA - 9 * DIA
    filas = [_fila("a", estado=a), _fila("b", estado=b), _fila("c")]
    assert [d.source_id for d in debidas(filas, AHORA, fuentes=fuentes)] == ["c", "b", "a"]


# ── clasificar ────────────────────────────────────────────────────────────────


def test_clasificar_baseline_con_capturas_y_sin_ellas() -> None:
    assert clasificar(None, h("A")) == "baseline"
    assert clasificar(Estado("f"), h("A")) == "baseline"
    assert clasificar(None, h("A"), tiene_capturas=False) == "nuevos_datos"
    assert clasificar(None, h("A"), forzar=True) == "nuevos_datos"


def test_clasificar_sin_cambio() -> None:
    assert clasificar(estado_baseline(huella="A"), h("A")) == "sin_cambio"


def test_clasificar_nuevos_datos() -> None:
    assert clasificar(estado_baseline(huella="A"), h("B")) == "nuevos_datos"


def test_clasificar_estructural_gana_a_nuevos_datos() -> None:
    prev = estado_baseline(huella="A", forma="dims:3")
    assert clasificar(prev, h("B", forma="dims:4")) == "estructural"
    assert clasificar(prev, h("B", forma="dims:3")) == "nuevos_datos"


def test_clasificar_posible_rotura_del_parser() -> None:
    prev = estado_baseline(huella="A")
    assert clasificar(prev, h("B"), RunInfo("failed", "parse")) == "posible_rotura_parser"
    # Un fallo de publicación no es del parser, y un run bueno tampoco.
    assert clasificar(prev, h("B"), RunInfo("failed", "publicacion")) == "nuevos_datos"
    assert clasificar(prev, h("B"), RunInfo("published", None)) == "nuevos_datos"
    # Sin contenido nuevo no hay nada que atribuir al parser.
    assert clasificar(prev, h("A"), RunInfo("failed", "parse")) == "sin_cambio"


def test_clasificar_un_recurso_no_catalogado_es_nuevos_datos_aunque_la_huella_no_cambie() -> None:
    prev = estado_baseline(huella="A")
    assert clasificar(prev, h("A", detalle={"no_catalogado": ["csv:2027"]})) == "nuevos_datos"


def test_clasificar_no_devuelve_menor_ni_correccion() -> None:
    """Reservados en el CHECK de la BD, pero esta fase no los distingue."""
    prev = estado_baseline(huella="A", forma="x")
    vistos = {
        clasificar(None, h("A")), clasificar(prev, h("A")), clasificar(prev, h("B")),
        clasificar(prev, h("B", forma="y")), clasificar(prev, h("B"), RunInfo("failed", "parse")),
    }
    assert vistos == {"baseline", "sin_cambio", "nuevos_datos", "estructural",
                      "posible_rotura_parser"}
    assert vistos <= set(vigilancia.RESULTADOS)


def test_formas_distintas() -> None:
    assert not formas_distintas(None, "x") and not formas_distintas("x", "")
    assert formas_distintas("a", "b") and not formas_distintas("a", "a")
    # JSON por recurso: solo cuentan los recursos presentes en las dos observaciones.
    def js(**formas: str) -> str:
        return json.dumps(formas)

    viejo = js(t1="A", t2="B")
    assert not formas_distintas(viejo, js(t1="A", t2="B", t3="C"))
    assert not formas_distintas(viejo, js(t1="A"))
    assert formas_distintas(viejo, js(t1="A", t2="otra"))


def test_backoff_de_errores() -> None:
    assert [proxima_tras_error(AHORA, 7, n) for n in (0, 1, 2, 3, 4, 10)] == [
        AHORA + timedelta(days=7 * k) for k in (1, 2, 4, 8, 8, 8)
    ]


# ── La pasada: baseline, sin cambios y dry-run ────────────────────────────────


def test_baseline_no_encola_y_toma_lo_publicado_como_ingerido() -> None:
    repo = RepoMemoria()
    repo.añade("f")
    informe, _ = pasada(repo, {"f": FuenteFalsa("f", h("H1", forma="F1"))})
    e = repo.estados["f"]
    assert (e.ultimo_resultado, e.huella, e.huella_ingerida, e.forma) == (
        "baseline", "H1", "H1", "F1")
    assert e.proxima_comprobacion == AHORA + 7 * DIA
    assert repo.jobs == {} and informe.resultados == {"baseline": 1}
    assert [ev["resultado"] for ev in repo.eventos] == ["baseline"]


def test_baseline_de_una_fuente_sin_capturas_encola_la_ingesta() -> None:
    repo = RepoMemoria()
    repo.añade("f")
    repo.sin_capturas.add("f")
    pasada(repo, {"f": FuenteFalsa("f", h("H1"))})
    assert [j["args"] for j in repo.vivos("series-ingest")] == [{"source": "f"}]


def test_baseline_forzado_encola_la_ingesta() -> None:
    repo = RepoMemoria()
    repo.añade("f")
    pasada(repo, {"f": FuenteFalsa("f", h("H1"))}, forzar=True)
    assert len(repo.vivos("series-ingest")) == 1


def test_sin_cambio_solo_actualiza_ultima_y_proxima_con_un_update() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    informe, log = pasada(repo, {"f": FuenteFalsa("f", h("H1"))})
    assert repo.escrituras == ["sin_cambio:f"]          # ni historial ni cola
    assert repo.eventos == [] and repo.jobs == {}
    e = repo.estados["f"]
    assert e.ultima_comprobacion == AHORA and e.proxima_comprobacion == AHORA + 7 * DIA
    assert informe.resultados == {"sin_cambio": 1}
    assert any("sin cambios" in linea for linea in log)


def test_dry_run_dice_que_toca_sin_red_ni_escrituras() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    repo.añade("g")
    informe, log = pasada(repo, {"f": FuenteFalsa("f", h("H1")), "g": FuenteFalsa("g", h("x"))},
                          dry_run=True)
    assert repo.escrituras == [] and repo.commits == 0
    assert informe.debidas == 2 and informe.sondeadas == 0
    salida = "\n".join(log)
    assert "f  método=api_fecha  próxima=" in salida and "motivo=vencida hace 1d" in salida
    assert "g  método=api_fecha  próxima=-  motivo=nunca comprobada" in salida


def test_dry_run_sondear_lee_y_dice_que_encolaria_sin_escribir() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    fuente = FuenteFalsa("f", h("H2"))
    informe, log = pasada(repo, {"f": fuente}, dry_run=True, sondear=True)
    assert fuente.llamadas == 1
    assert repo.escrituras == [] and repo.jobs == {} and repo.commits == 0
    assert any("encolaría series-ingest" in linea for linea in log)
    assert informe.encolados == [("series-ingest", None)]


class _Cursor:
    rowcount = 0

    def __init__(self, sink: list[str], filas: list[tuple], uno: Any) -> None:
        self.sink, self.filas, self.uno = sink, filas, uno
        self.ultimo = ""

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        self.ultimo = " ".join(sql.split())
        self.sink.append(self.ultimo)

    def fetchall(self) -> list[tuple]:
        return self.filas

    def fetchone(self) -> tuple | None:
        return self.uno(self.ultimo)


class ConexionQueGraba:
    """Registra el SQL; `filas` es lo que devuelve la lectura del calendario."""

    def __init__(self, filas: list[tuple] | None = None, uno: Any = None) -> None:
        self.sql: list[str] = []
        self.filas = filas or []
        # Por defecto: «la fuente tiene capturas» y nada más (sin runs, sin job).
        self.uno = uno or (lambda sql: (True,) if "SELECT EXISTS" in sql else None)
        self.commits = 0

    def cursor(self) -> _Cursor:
        return _Cursor(self.sql, self.filas, self.uno)

    def commit(self) -> None:
        self.commits += 1

    def escrituras(self) -> list[str]:
        return [s for s in self.sql if re.match(r"(INSERT|UPDATE|DELETE)", s)]


def test_dry_run_sobre_la_bd_real_no_emite_ningun_insert_update_ni_delete() -> None:
    estado = (None,) * 15
    fila = ("f", "api_fecha", 7, 24, False, *estado)
    conn = ConexionQueGraba([fila])
    repo = vigilancia.RepoSQL(conn)  # type: ignore[arg-type]
    vigilar(repo, AHORA, fuentes={"f": FuenteFalsa("f", h("H"))}, catalogo=[],
            sesion=object(), dry_run=True, sondear=True, out=lambda _: None)
    assert conn.sql and conn.escrituras() == [] and conn.commits == 0
    # Y la lectura del calendario solo mira fuentes activas con calendario activo.
    assert "ingestion_status = 'active'" in conn.sql[0] and "c.activo" in conn.sql[0]
    assert "c.metodo <> 'manual'" in conn.sql[0]


def test_la_pasada_de_verdad_si_escribe_por_la_misma_via() -> None:
    estado = (None,) * 15
    conn = ConexionQueGraba([("f", "api_fecha", 7, 24, False, *estado)])
    vigilar(vigilancia.RepoSQL(conn), AHORA,  # type: ignore[arg-type]
            fuentes={"f": FuenteFalsa("f", h("H"))}, catalogo=[], sesion=object(),
            out=lambda _: None)
    assert any(s.startswith("INSERT INTO ops.vigilancia (") for s in conn.escrituras())
    assert conn.commits == 1


def test_sin_cambio_en_la_bd_real_es_un_unico_update_ligero() -> None:
    conn = ConexionQueGraba()
    vigilancia.RepoSQL(conn).marcar_sin_cambio(  # type: ignore[arg-type]
        replace(estado_baseline(), ultima_comprobacion=AHORA))
    assert len(conn.escrituras()) == 1 and conn.escrituras()[0].startswith("UPDATE ops.vigilancia")


# ── Encolado, idempotencia y dedupe ───────────────────────────────────────────


def test_nuevos_datos_encola_series_ingest_con_origen_cron_y_deja_bitacora() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    pasada(repo, {"f": FuenteFalsa("f", h("H2"))})
    (job,) = repo.jobs.values()
    assert job["comando"] == "series-ingest" and job["args"] == {"source": "f"}
    assert job["origen"] == "cron" and job["solicitado_por"] == "watch" and job["prioridad"] == 7
    # La misma clave que usa la app, para que un clic y el watcher no se pisen.
    assert job["dedupe_key"] == "series-ingest:f"
    e = repo.estados["f"]
    assert (e.huella, e.huella_ingerida, e.huella_encolada, e.job_id) == ("H2", "H1", "H2", 1)
    (ev,) = repo.eventos
    assert ev["resultado"] == "nuevos_datos" and ev["job_id"] == 1
    assert (ev["huella_anterior"], ev["huella_nueva"]) == ("H1", "H2")


def test_dos_pasadas_seguidas_dejan_un_solo_encolado() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    fuentes = {"f": FuenteFalsa("f", h("H2"))}
    pasada(repo, fuentes)
    # Segunda pasada, forzada para que toque: el job sigue vivo, no se sondea ni se encola.
    informe, log = pasada(repo, fuentes, forzar=True)
    assert len(repo.jobs) == 1 and informe.omitidas == ["f"]
    assert any("ingesta en curso" in linea for linea in log)
    assert fuentes["f"].llamadas == 1


def test_si_la_app_ya_encolo_esa_ingesta_el_watcher_se_cuelga_de_ella() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    repo.jobs[1] = {"comando": "series-ingest", "args": {"source": "f"}, "estado": "queued",
                    "origen": "web", "dedupe_key": "series-ingest:f"}
    pasada(repo, {"f": FuenteFalsa("f", h("H2"))})
    assert len(repo.jobs) == 1 and repo.estados["f"].job_id == 1


def test_un_error_no_encola_nada_y_guarda_http_y_motivo() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    resp = requests.Response()
    resp.status_code = 403
    informe, _ = pasada(repo, {"f": FuenteFalsa("f", requests.HTTPError("403", response=resp))})
    e = repo.estados["f"]
    assert repo.jobs == {} and informe.resultados == {"error": 1}
    assert (e.ultimo_resultado, e.ultimo_http, e.errores_consecutivos) == ("error", 403, 1)
    assert "HTTPError" in (e.ultimo_error or "")
    assert e.huella_ingerida == "H1"                     # lo ingerido no se toca
    assert e.proxima_comprobacion == AHORA + 7 * DIA     # primer error: intervalo normal
    assert [ev["resultado"] for ev in repo.eventos] == ["error"]


def test_un_fallo_de_red_es_un_error_y_no_una_excepcion() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    pasada(repo, {"f": FuenteFalsa("f", requests.ConnectionError("000"))})
    e = repo.estados["f"]
    assert e.ultimo_resultado == "error" and e.ultimo_http is None and repo.jobs == {}


def test_errores_seguidos_retrasan_y_a_los_tres_piden_revision() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    fuentes = {"f": FuenteFalsa("f", RuntimeError("roto"))}
    esperas = []
    t = AHORA
    for _ in range(3):
        pasada(repo, fuentes, ahora=t)
        e = repo.estados["f"]
        esperas.append((e.proxima_comprobacion - t).days)
        t = e.proxima_comprobacion
    assert esperas == [7, 14, 28]
    assert repo.estados["f"].requiere_revision
    assert repo.estados["f"].motivo_revision.startswith("errores seguidos")
    # Cuando la fuente se recupera, la revisión que causaron los errores se cierra sola.
    fuentes["f"].respuestas = [h("H1")]
    pasada(repo, fuentes, ahora=t)
    e = repo.estados["f"]
    assert (e.errores_consecutivos, e.requiere_revision) == (0, False)


def test_sin_soporte_no_cuenta_como_error() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    pasada(repo, {"f": FuenteFalsa("f", SinSoporte("robots.txt lo prohíbe"))})
    e = repo.estados["f"]
    assert (e.ultimo_resultado, e.errores_consecutivos) == ("sin_soporte", 0)
    assert e.proxima_comprobacion == AHORA + 7 * DIA and repo.jobs == {}


# ── La huella ingerida solo avanza con un job que terminó bien ────────────────


def _con_job(estado_job: str) -> RepoMemoria:
    repo = RepoMemoria()
    e = estado_baseline(huella="H1")
    e.huella, e.huella_encolada, e.job_id = "H2", "H2", 1
    repo.añade("f", estado=e)
    repo.jobs[1] = {"comando": "series-ingest", "args": {"source": "f"}, "estado": estado_job,
                    "dedupe_key": "series-ingest:f"}
    return repo


def test_la_huella_ingerida_avanza_cuando_el_job_termino_bien() -> None:
    repo = _con_job("succeeded")
    pasada(repo, {"f": FuenteFalsa("f", h("H2"))})
    e = repo.estados["f"]
    assert (e.huella_ingerida, e.huella_encolada, e.job_id) == ("H2", None, None)
    assert e.ultimo_resultado == "sin_cambio" and repo.jobs[1]["estado"] == "succeeded"
    assert len(repo.jobs) == 1


@pytest.mark.parametrize("final", ["failed", "timeout"])
def test_si_el_job_fallo_no_se_promueve_y_se_reintenta_con_backoff(final: str) -> None:
    repo = _con_job(final)
    fuente = FuenteFalsa("f", h("H2"))
    pasada(repo, {"f": fuente})
    e = repo.estados["f"]
    assert e.huella_ingerida == "H1"                      # NO avanza
    assert (e.ultimo_resultado, e.errores_consecutivos, e.job_id) == ("error", 1, None)
    assert e.proxima_comprobacion == AHORA + 7 * DIA      # acotado por el backoff
    assert fuente.llamadas == 0 and len(repo.jobs) == 1   # esta pasada no sondea ni encola
    # Cuando vuelve a tocar, ve contenido sin ingerir y lo reencola.
    pasada(repo, {"f": fuente}, ahora=AHORA + 8 * DIA)
    assert len(repo.jobs) == 2 and repo.estados["f"].huella_ingerida == "H1"


def test_un_job_cancelado_a_proposito_no_cuenta_como_error() -> None:
    repo = _con_job("cancelled")
    pasada(repo, {"f": FuenteFalsa("f", h("H2"))})
    e = repo.estados["f"]
    assert e.errores_consecutivos == 0 and e.huella_ingerida == "H1"
    assert len(repo.jobs) == 2          # se vuelve a ver contenido sin ingerir y se reencola


def test_con_el_job_aun_vivo_no_se_sondea() -> None:
    repo = _con_job("running")
    fuente = FuenteFalsa("f", h("H3"))
    informe, _ = pasada(repo, {"f": fuente})
    assert fuente.llamadas == 0 and informe.omitidas == ["f"] and repo.escrituras == []


# ── Estructural y rotura de parser: revisión, nunca ingesta ───────────────────


def test_estructural_marca_revision_y_solo_encola_discover() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1", forma="dims:3"))
    pasada(repo, {"f": FuenteFalsa("f", h("H2", forma="dims:4"), descubre=True)})
    e = repo.estados["f"]
    assert e.requiere_revision and e.ultimo_resultado == "estructural"
    assert e.forma == "dims:3" and e.huella_ingerida == "H1"   # la referencia no se mueve sola
    assert [(j["comando"], j["args"]) for j in repo.jobs.values()] == [
        ("series-discover", {"source": "f", "solo_nuevas": True})
    ]
    assert repo.vivos("series-ingest") == []


def test_estructural_en_un_adaptador_sin_descubrir_solo_marca_revision() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1", forma="dims:3"))
    pasada(repo, {"f": FuenteFalsa("f", h("H2", forma="dims:4"))})
    assert repo.jobs == {} and repo.estados["f"].requiere_revision


def test_estructural_persistente_no_repite_discover_ni_evento() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1", forma="dims:3"))
    fuentes = {"f": FuenteFalsa("f", h("H2", forma="dims:4"), descubre=True)}
    pasada(repo, fuentes)
    repo.jobs[1]["estado"] = "succeeded"
    pasada(repo, fuentes, ahora=AHORA + 8 * DIA)
    assert len(repo.jobs) == 1 and len(repo.eventos) == 1
    assert repo.estados["f"].ultimo_resultado == "estructural"


def test_rotura_de_parser_marca_revision_sin_ingerir() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    repo.runs["f"] = RunInfo("failed", "parse")
    pasada(repo, {"f": FuenteFalsa("f", h("H2"))})
    e = repo.estados["f"]
    assert e.ultimo_resultado == "posible_rotura_parser" and e.requiere_revision
    assert repo.vivos("series-ingest") == []


def test_con_una_revision_abierta_los_datos_nuevos_no_se_ingieren_solos() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1", requiere_revision=True,
                                           motivo_revision="algo"))
    pasada(repo, {"f": FuenteFalsa("f", h("H2"))}, forzar=True)
    assert repo.jobs == {} and repo.estados["f"].requiere_revision


def test_un_recurso_no_catalogado_pide_revision_y_no_encola_si_no_hay_mas_cambios() -> None:
    repo = RepoMemoria()
    repo.añade("f", estado=estado_baseline(huella="H1"))
    pasada(repo, {"f": FuenteFalsa("f", h("H1", detalle={"no_catalogado": ["csv:2027"]}))})
    e = repo.estados["f"]
    assert e.requiere_revision and "csv:2027" in e.motivo_revision and repo.jobs == {}


def test_aceptar_cierra_la_revision_y_adopta_lo_observado() -> None:
    repo = RepoMemoria()
    e = estado_baseline(huella="H1", forma="dims:3", requiere_revision=True, motivo_revision="x")
    e.huella = "H2"
    e.huella_detalle = {"forma_observada": "dims:4"}
    repo.añade("f", estado=e)
    assert vigilancia.aceptar(repo, "f", AHORA)
    e = repo.estados["f"]
    assert (e.huella_ingerida, e.forma, e.requiere_revision) == ("H2", "dims:4", False)
    assert not vigilancia.aceptar(repo, "no_existe", AHORA)


# ── Ruido: topes ──────────────────────────────────────────────────────────────


def test_tope_de_encolados_aplaza_lo_que_no_cabe() -> None:
    repo = RepoMemoria()
    fuentes = {}
    for sid in "abc":
        repo.añade(sid, estado=estado_baseline(sid, "H1"))
        fuentes[sid] = FuenteFalsa(sid, h("H2"))
    informe, _ = pasada(repo, fuentes, max_encolados=2)
    assert len(repo.vivos("series-ingest")) == 2 and informe.diferidas == ["c"]
    c = repo.estados["c"]
    assert c.huella == "H2" and c.huella_encolada is None and c.proxima_comprobacion == AHORA
    # La siguiente pasada la recoge.
    repo.jobs[1]["estado"] = repo.jobs[2]["estado"] = "succeeded"
    pasada(repo, fuentes, max_encolados=2, ahora=AHORA + DIA)
    assert len(repo.jobs) == 3 and repo.jobs[3]["args"] == {"source": "c"}


def test_tope_de_sondas() -> None:
    repo = RepoMemoria()
    fuentes = {}
    for sid in "abc":
        repo.añade(sid, estado=estado_baseline(sid, "H1"))
        fuentes[sid] = FuenteFalsa(sid, h("H1"))
    informe, _ = pasada(repo, fuentes, max_sondas=2)
    assert informe.sondeadas == 2 and len(informe.diferidas) == 1


def test_reingesta_encola_en_cada_vencimiento_sin_sondear() -> None:
    repo = RepoMemoria()
    repo.añade("r", metodo="reingesta", intervalo=30,
               estado=Estado("r", ultima_comprobacion=AHORA - 31 * DIA,
                             proxima_comprobacion=AHORA - DIA))
    fuentes = {"r": FuenteSinHuella()}
    pasada(repo, fuentes)
    assert [j["args"] for j in repo.vivos("series-ingest")] == [{"source": "r"}]
    assert repo.estados["r"].proxima_comprobacion == AHORA + 30 * DIA
    # Antes del siguiente vencimiento no vuelve a tocar.
    informe, _ = pasada(repo, fuentes, ahora=AHORA + DIA)
    assert informe.debidas == 0 and len(repo.jobs) == 1


def test_una_pasada_sin_nada_que_hacer_no_escribe() -> None:
    repo = RepoMemoria()
    e = estado_baseline()
    e.proxima_comprobacion = AHORA + 3 * DIA
    repo.añade("f", estado=e)
    informe, log = pasada(repo, {"f": FuenteFalsa("f", h("H1"))}, sesion=SesionQueExplota())
    assert repo.escrituras == [] and informe.debidas == 0
    assert "ninguna fuente toca" in log[0]


# ── ops.encolar y el índice de dedupe ─────────────────────────────────────────


def test_encolar_usa_el_predicado_del_indice_ux_job_dedupe() -> None:
    """`ON CONFLICT` tiene que repetir el predicado del índice parcial de la 037 o
    Postgres no lo infiere. Se compara con el SQL de la migración, no con una copia."""
    raiz = Path(__file__).resolve().parents[2] / "db/migrations"
    ddl = " ".join((raiz / "037_ops_cola.up.sql").read_text(encoding="utf-8").split())
    indice = re.search(r"CREATE UNIQUE INDEX ux_job_dedupe ON ops.job \(dedupe_key\) WHERE (.+?);",
                       ddl)
    assert indice, "ya no existe ux_job_dedupe: ops.encolar tendría que cambiar"
    conn = ConexionQueGraba(uno=lambda sql: (7,) if sql.startswith("INSERT INTO ops.job") else None)
    ops.encolar(conn, "series-ingest", {"source": "x"}, dedupe_key="series-ingest:x")  # type: ignore[arg-type]
    insert = conn.sql[0]
    assert f"ON CONFLICT (dedupe_key) WHERE {indice.group(1)} DO NOTHING" in insert
    assert "'queued'" in insert and "origen" in insert


def test_encolar_comando_inexistente_falla_claro() -> None:
    with pytest.raises(RuntimeError, match="ops.comando"):
        ops.encolar(ConexionQueGraba(), "no-existe")  # type: ignore[arg-type]


# ── Calendario (CSV) ──────────────────────────────────────────────────────────


def _csv(tmp_path: Path, cuerpo: str) -> Path:
    ruta = tmp_path / "calendario.csv"
    ruta.write_text("source_id,metodo,intervalo_dias,periodo_dias,gracia_horas,nota\n" + cuerpo,
                    encoding="utf-8")
    return ruta


def test_carga_el_csv_con_vacios_y_valores_por_defecto(tmp_path: Path) -> None:
    ruta = _csv(tmp_path, 'a,head,7,31,,"con, coma"\nb,manual,30,,48,\n')
    a, b = vigilancia.load_calendario(ruta)
    assert (a.periodo_dias, a.gracia_horas, a.nota) == (31, 24, "con, coma")
    assert (b.periodo_dias, b.gracia_horas) == (None, 48)


def test_calendario_con_enteros_mal_escritos_los_lista_todos(tmp_path: Path) -> None:
    ruta = _csv(tmp_path, "a,head,siete,,,\nb,head,7,mensual,,\n")
    with pytest.raises(vigilancia.CalendarioError) as exc:
        vigilancia.load_calendario(ruta)
    assert "intervalo_dias='siete'" in str(exc.value) and "periodo_dias='mensual'" in str(exc.value)


def test_validar_calendario_detecta_cada_incoherencia() -> None:
    filas = [
        FilaCalendario("a", "head", 7), FilaCalendario("a", "head", 7),       # duplicada
        FilaCalendario("zzz", "head", 7),                                     # no catalogada
        FilaCalendario("b", "telepatia", 7),                                  # método
        FilaCalendario("b", "head", 0, periodo_dias=5000, gracia_horas=-1),   # rangos
    ]
    fuentes = {"a": FuenteFalsa("a", h("x")), "b": FuenteFalsa("b", h("x"))}
    texto = "\n".join(vigilancia.validar_calendario(filas, {"a", "b"}, adaptadores=fuentes))
    for esperado in ("a: aparece más de una vez", "zzz: no está en el catálogo",
                     "método 'telepatia'", "intervalo_dias=0", "periodo_dias=5000",
                     "gracia_horas=-1"):
        assert esperado in texto


def test_validar_calendario_exige_con_que_ejecutar_el_metodo() -> None:
    fuentes = {"sin_huella": FuenteSinHuella()}
    errores = vigilancia.validar_calendario(
        [FilaCalendario("sin_huella", "head", 7), FilaCalendario("sin_huella", "reingesta", 7),
         FilaCalendario("fantasma", "reingesta", 7)],
        {"sin_huella", "fantasma"}, adaptadores=fuentes)
    assert any("sin_huella: método 'head' pero su adaptador no tiene huella()" in e
               for e in errores)
    assert any("fantasma: 'reingesta' sin adaptador" in e for e in errores)
    assert not any("sin_huella: 'reingesta'" in e for e in errores)


def test_si_falta_el_csv_hay_un_mensaje_claro_y_no_se_escribe_nada(tmp_path: Path) -> None:
    conn = ConexionQueGraba()
    with pytest.raises(vigilancia.CalendarioError, match="no existe el calendario"):
        vigilancia.cargar_calendario(conn, tmp_path / "no_esta.csv")  # type: ignore[arg-type]
    assert conn.sql == []


def test_cargar_calendario_hace_upsert_sin_tocar_activo_y_retira_lo_que_no_esta(
    tmp_path: Path,
) -> None:
    conn = ConexionQueGraba()
    vigilancia.cargar_calendario(conn, _csv(tmp_path, "a,head,7,,,\n"))  # type: ignore[arg-type]
    upsert, retirar = conn.sql
    assert "ON CONFLICT (source_id) DO UPDATE" in upsert and "activo" not in upsert
    assert "EXISTS (SELECT 1 FROM raw.raw_sources" in upsert    # una fuente que no existe se salta
    assert retirar.startswith("DELETE FROM ops.calendario")


# ── Red: robots.txt y una sesión por dominio ──────────────────────────────────


class _Sesion:
    user_agent = "datamaps-ingest/0.1"

    def __init__(self, robots: str | Exception) -> None:
        self.robots, self.pedidas = robots, []

    def get(self, url: str, **kw: Any) -> Any:
        self.pedidas.append(("GET", url))
        if url.endswith("/robots.txt"):
            if isinstance(self.robots, Exception):
                raise self.robots
            return type("R", (), {"content": self.robots.encode()})()
        return type("R", (), {"content": b"{}", "status": 200})()

    def head(self, url: str, headers: dict | None = None) -> Any:
        self.pedidas.append(("HEAD", url))
        return type("R", (), {"content": b"", "status": 200})()


def test_robots_que_prohibe_da_sin_soporte_y_no_se_pide_el_recurso() -> None:
    ses = _Sesion("User-agent: *\nDisallow: /api/\n")
    vig = vigilancia.SesionVigilante(lambda: ses)  # type: ignore[arg-type,return-value]
    with pytest.raises(vigilancia.RobotsProhibido):
        vig.get("https://x.test/api/datos?a=1")
    assert ("GET", "https://x.test/api/datos?a=1") not in ses.pedidas
    vig.head("https://x.test/publico/f.csv")        # lo permitido sí pasa


def test_robots_se_pide_una_vez_por_dominio_y_cada_dominio_tiene_su_sesion() -> None:
    sesiones: list[_Sesion] = []

    def factoria() -> _Sesion:
        s = _Sesion("User-agent: *\nAllow: /\n")
        sesiones.append(s)
        return s

    vig = vigilancia.SesionVigilante(factoria)  # type: ignore[arg-type]
    vig.get("https://a.test/1")
    vig.get("https://a.test/2")
    vig.head("https://b.test/1")
    assert len(sesiones) == 2
    robots = [u for s in sesiones for (_, u) in s.pedidas if u.endswith("/robots.txt")]
    assert sorted(robots) == ["https://a.test/robots.txt", "https://b.test/robots.txt"]


def test_sin_robots_legible_no_se_bloquea() -> None:
    ses = _Sesion(requests.ConnectionError("sin red"))
    vig = vigilancia.SesionVigilante(lambda: ses)  # type: ignore[arg-type,return-value]
    assert vig.get("https://x.test/cualquier/cosa").status == 200


# ── CLI ───────────────────────────────────────────────────────────────────────


def test_el_comando_watch_existe_y_valida_sus_opciones() -> None:
    from datamaps_ingest.cli import main

    assert "watch" in main.commands
    r = CliRunner().invoke(main, ["watch", "--aceptar"])
    assert r.exit_code != 0 and "--aceptar necesita --source" in r.output
    r = CliRunner().invoke(main, ["watch", "--sondear"])
    assert r.exit_code != 0 and "--sondear solo tiene sentido con --dry-run" in r.output
    r = CliRunner().invoke(main, ["watch", "--source", "no_existe"])
    assert r.exit_code != 0 and "no es una fuente con adaptador" in r.output


def test_catalog_entry_compatible_con_los_dobles() -> None:
    """Guarda: `CatalogEntry` sigue siendo lo que reciben los adaptadores."""
    assert "source_id" in CatalogEntry.__dataclass_fields__
