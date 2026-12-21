"""Tests del driver genérico de ingesta de series (`pipeline.run_ingest`).

Cubren lo que antes no tenía red de seguridad: el enrutado de cada serie según
la política de admisión de la fuente y los contadores del run. La BD se sustituye
por un doble que responde a las consultas del pipeline y registra el SQL emitido,
de modo que el test no necesita Postgres.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from datamaps_ingest import pipeline
from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.pipeline import PUBLICAR, Admision, CatalogEntry

# ── Dobles de prueba ──────────────────────────────────────────────────────────


@dataclass
class FakeDato:
    anyo: int = 2024
    periodo_codigo: str = "A"
    periodo: str = "2024"
    valor: float | None = 1.0
    tipo_dato: str = ""
    fecha: Any = None


@dataclass
class FakeSerie:
    cod: str
    nivel: str = "pais"
    codigo_ine: str | None = "ESP"
    nombre: str = "serie"
    unidad: str = "u"
    metadata: dict[str, str] = field(default_factory=dict)
    datos: list[Any] = field(default_factory=lambda: [FakeDato()])


#: Fila de `raw.raw_sources` que devuelve el doble por defecto: permisiva, inferida.
LICENCIA_FILA = ("CC BY 4.0", "Proveedor", "Fuente", True, True, True, True, False, "inferida")

#: Las frecuencias de `indicadores.frecuencia` (176) que devuelve el doble.
FRECUENCIAS = ["anual", "semestral", "trimestral", "mensual", "semanal", "diaria"]

#: Códigos que el doble de `indicadores.resolver_entidad` no resuelve (ING-66).
SIN_ENTIDAD = {"XXX", "YYY"}


def entidad_doble(nivel: str, codigo: str | None) -> int | None:
    """La entidad que «resuelve» el doble: estable por (nivel, código), None si no resuelve."""
    if codigo in SIN_ENTIDAD:
        return None
    return 1000 + sum(map(ord, f"{nivel}:{codigo}"))


class FakeCursor:
    """Responde a las consultas del pipeline según el SQL, y guarda lo ejecutado."""

    def __init__(self, log: list[str], lotes: list[tuple[str, list[tuple]]]) -> None:
        self._log = log
        self.lotes = lotes
        self._last = ""
        self._rows: list[tuple] = []
        self.rowcount = 0  # el DELETE de la poda devuelve cuántas filas borró

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def executemany(self, sql: str, seq: list[tuple]) -> None:
        """Las observaciones se publican por lotes (pipeline mode de psycopg3)."""
        self.lotes.append((sql, list(seq)))
        self.execute(sql, seq[0] if seq else ())

    def execute(self, sql: str, params: tuple = ()) -> None:
        self._last = sql
        self._log.append(sql.strip().split("\n")[0].strip() or sql.strip()[:60])
        self._rows = []
        if "indicadores.resolver_entidad" in sql:
            # (nivel, código, entidad, esquema, esquema alterno) por par pedido.
            niveles, codigos = params
            self._rows = [(n, c, entidad_doble(n, c), f"esquema_{n}", None)
                          for n, c in zip(niveles, codigos, strict=True)]
            self._row = None
        elif "FROM indicadores.frecuencia" in sql:
            self._rows = [(f,) for f in FRECUENCIAS]
            self._row = None
        elif "raw.raw_sources" in sql:
            # (license, provider, name, attribution_required, redistribuible,
            #  derivable, comercial, copyleft, licencia_clasificacion) — la fila
            # que lee `read_source_license` desde la 078.
            self._row = LICENCIA_FILA
        elif "raw.raw_documents" in sql:
            self._row = ("doc-1",)
        elif "raw.raw_snapshots" in sql:
            self._row = ("snap-1",)
        elif "staging.normalization_runs" in sql and "INSERT" in sql:
            self._row = ("run-1",)
        elif "indicadores.fuente_serie" in sql:
            self._row = (42,)
        elif "indicadores.codigo_raiz()" in sql:
            self._row = ("ES",)
        else:
            self._row = None

    def fetchone(self) -> tuple | None:
        return self._row

    def fetchall(self) -> list[tuple]:
        return self._rows


class FakeConn:
    def __init__(self) -> None:
        self.log: list[str] = []
        self.lotes: list[tuple[str, list[tuple]]] = []
        self.commits = 0
        self.rollbacks = 0

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.log, self.lotes)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def observaciones_escritas(self) -> list[tuple]:
        return [fila for sql, filas in self.lotes
                if "indicadores.observacion" in sql for fila in filas]


class FakeBitacora:
    """Doble del `RunLogger`, que en producción escribe por una conexión aparte.

    Los tests lo inyectan para no necesitar una segunda conexión real, y de paso
    para poder afirmar sobre cómo se cerró el run — que es justo lo que antes no
    se podía observar.
    """

    def __init__(self) -> None:
        self.abiertos: list[dict] = []
        self.cerrados: list[tuple[str, str, dict]] = []
        self.fallados: list[tuple[str, str, dict]] = []

    def open_run(self, source_id, snapshot_id, input_hash, **kwargs) -> str:
        self.abiertos.append({"source_id": source_id, "snapshot_id": snapshot_id, **kwargs})
        return "run-1"

    def close_run(self, run_id: str, *, status: str, validations: dict) -> None:
        self.cerrados.append((run_id, status, validations))

    def fail_run(self, run_id: str, *, decision_reason: str, validations: dict) -> None:
        self.fallados.append((run_id, decision_reason, validations))


class FakeSource:
    """Fuente de prueba: admite según un mapa cod → decisión."""

    source_id = "fuente_test"
    parser_version = "test-1"
    mapping_version = "test-1"
    agent_name = "capturer/test"
    blob_subdir = "test"
    content_type = "application/json"

    def __init__(self, series: list[FakeSerie], decisiones: dict[str, Admision]) -> None:
        self.series = series
        self.decisiones = decisiones
        self.ctx_preparado = False
        self.opciones_vistas: dict[str, Any] = {}

    def preparar_ctx(self, conn: Any) -> str:
        self.ctx_preparado = True
        return "ctx"

    def fetch(
        self, session: Any, entry: CatalogEntry, opciones: dict[str, Any]
    ) -> tuple[str, PoliteResponse, Any]:
        self.opciones_vistas = opciones
        resp = PoliteResponse(
            url="https://example.test/x", status=200, content=b'{"ok":1}', headers={}
        )
        return resp.url, resp, {"ok": 1}

    def parse(self, payload: Any, entry: CatalogEntry) -> list[Any]:
        return list(self.series)

    def admitir(self, serie: Any, entry: CatalogEntry, ctx: Any) -> Admision:
        assert ctx == "ctx"  # el driver debe pasar el ctx preparado
        return self.decisiones.get(serie.cod, PUBLICAR)


ENTRY = CatalogEntry(
    source_id="fuente_test",
    serie_externa="X1",
    indicador="pib",
    nombre="PIB",
    periodicidad="anual",
    unidad="US$",
)


def _run(
    tmp_path: Path,
    series: list[FakeSerie],
    decisiones: dict[str, Admision],
    entry: CatalogEntry = ENTRY,
):
    source = FakeSource(series, decisiones)
    conn = FakeConn()
    res = pipeline.run_ingest(
        conn, None, source, entry, tmp_path,
        opciones={"nult": 5}, bitacora=FakeBitacora(),
    )
    return res, conn, source


# ── Enrutado por política de admisión ─────────────────────────────────────────


def test_publica_filtra_y_registra_no_mapeables(tmp_path: Path) -> None:
    res, conn, _ = _run(
        tmp_path,
        [FakeSerie("A"), FakeSerie("B"), FakeSerie("C")],
        {
            "B": Admision("filtrar", "fuera de alcance"),
            "C": Admision("no_mapeable", "territorio no resoluble"),
        },
    )
    assert res.series_total == 3
    assert res.series_publicadas == 1
    assert res.series_filtradas == 1
    assert res.series_no_mapeadas == 1
    assert res.observaciones == 1  # solo la serie publicada aporta observaciones

    sql = " ".join(conn.log)
    assert "indicadores.fuente_serie" in sql
    assert "staging.unmapped_raw_records" in sql   # la no-mapeable deja rastro


def test_filtrada_no_toca_canonica_ni_staging(tmp_path: Path) -> None:
    _, conn, _ = _run(tmp_path, [FakeSerie("B")], {"B": Admision("filtrar", "x")})
    sql = " ".join(conn.log)
    assert "indicadores.fuente_serie" not in sql
    assert "indicadores.observacion" not in sql
    assert "staging.unmapped_raw_records" not in sql  # filtrar ≠ no-mapeable


def test_serie_sin_codigo_se_contabiliza_como_filtrada(tmp_path: Path) -> None:
    # Antes se descartaba con `continue` sin contarla en ningún bucket.
    res, _, _ = _run(tmp_path, [FakeSerie(""), FakeSerie("A")], {})
    assert res.series_publicadas == 1
    assert res.series_filtradas == 1
    assert res.series_total == 2


def test_observaciones_suman_por_serie_publicada(tmp_path: Path) -> None:
    res, _, _ = _run(
        tmp_path,
        [
            FakeSerie("A", datos=[FakeDato(anyo=2023), FakeDato(anyo=2024)]),
            FakeSerie("B", datos=[FakeDato(anyo=2024)]),
        ],
        {},
    )
    assert res.series_publicadas == 2
    assert res.observaciones == 3


# ── Poda de periodos (WDI sin rectángulo de nulos) ────────────────────────────


def test_sin_poda_no_se_borra_ninguna_observacion(tmp_path: Path) -> None:
    # Para casi todas las fuentes un periodo ausente puede ser una captura parcial.
    res, conn, _ = _run(tmp_path, [FakeSerie("A")], {})
    assert not any("DELETE FROM indicadores.observacion" in sql for sql in conn.log)
    assert res.observaciones == 1


def test_con_poda_se_borran_los_periodos_que_no_vienen(tmp_path: Path) -> None:
    source = FakeSource([FakeSerie("A", datos=[FakeDato(periodo="2023"), FakeDato()])], {})
    source.poda_periodos = True
    conn = FakeConn()
    bitacora = FakeBitacora()
    pipeline.run_ingest(conn, None, source, ENTRY, tmp_path, opciones={}, bitacora=bitacora)
    assert any("DELETE FROM indicadores.observacion" in sql for sql in conn.log)
    # El contador viaja a normalization_runs.validations.
    (_, _, validations), = bitacora.cerrados
    assert "observaciones_podadas" in validations


# ── Contrato del driver con la fuente ─────────────────────────────────────────


def test_nacional_sin_codigo_se_publica_con_el_de_la_raiz(tmp_path: Path) -> None:
    # Migración 105: `codigo_ine` es NOT NULL también en `nacional`. Los parsers
    # siguen diciendo «nacional» sin territorio; el driver pone el código de la raíz
    # (leído de la BD una vez por run) antes de escribir.
    _, conn, _ = _run(
        tmp_path,
        [FakeSerie("A", nivel="nacional", codigo_ine=None),
         FakeSerie("B", nivel="nacional", codigo_ine=None),
         FakeSerie("C")],
        {},
    )
    filas = conn.observaciones_escritas()
    assert [(f[1], f[2]) for f in filas] == [
        ("nacional", "ES"), ("nacional", "ES"), ("pais", "ESP")]
    assert sum("codigo_raiz" in ln for ln in conn.log) == 1


def test_con_poda_nacional_filtra_por_el_codigo_de_la_raiz(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # La poda filtra por código: si el upsert escribiera `ES` y la poda buscase
    # NULL, no borraría nunca nada de una serie nacional.
    source = FakeSource([FakeSerie("A", nivel="nacional", codigo_ine=None)], {})
    source.poda_periodos = True
    borrados: list[tuple] = []
    original = FakeCursor.execute

    def espia(self: FakeCursor, sql: str, params: tuple = ()) -> None:
        if "DELETE FROM indicadores.observacion" in sql:
            borrados.append(params)
        original(self, sql, params)

    monkeypatch.setattr(FakeCursor, "execute", espia)
    pipeline.run_ingest(FakeConn(), None, source, ENTRY, tmp_path, bitacora=FakeBitacora())
    assert [p[1:3] for p in borrados] == [("nacional", "ES")]


def test_ctx_se_prepara_una_vez_y_llega_a_admitir(tmp_path: Path) -> None:
    _, _, source = _run(tmp_path, [FakeSerie("A"), FakeSerie("B")], {})
    assert source.ctx_preparado is True  # el assert de ctx vive en FakeSource.admitir


def test_opciones_se_pasan_al_fetch(tmp_path: Path) -> None:
    _, _, source = _run(tmp_path, [FakeSerie("A")], {})
    assert source.opciones_vistas == {"nult": 5}


def test_gate_de_licencia_aborta_sin_escribir(tmp_path: Path) -> None:
    class SinLicencia(FakeCursor):
        def execute(self, sql: str, params: tuple = ()) -> None:
            super().execute(sql, params)
            if "raw.raw_sources" in sql:
                self._row = ("", "Proveedor", "Fuente", True) + LICENCIA_FILA[4:]  # licencia vacía

    class ConnSinLicencia(FakeConn):
        def cursor(self) -> FakeCursor:
            return SinLicencia(self.log, self.lotes)

    source = FakeSource([FakeSerie("A")], {})
    conn = ConnSinLicencia()
    with pytest.raises(RuntimeError, match="sin licencia"):
        pipeline.run_ingest(conn, None, source, ENTRY, tmp_path)
    assert "indicadores.fuente_serie" not in " ".join(conn.log)


def test_read_source_license_devuelve_el_dataclass() -> None:
    lic = pipeline.read_source_license(FakeConn(), "fuente_test")
    assert isinstance(lic, pipeline.LicenciaFuente)
    assert lic.licencia == "CC BY 4.0"
    assert lic.atribucion == "Proveedor — Fuente"
    assert lic.atribucion_requerida is True
    flags = (lic.redistribuible, lic.derivable, lic.comercial, lic.copyleft)
    assert flags == (True, True, True, False)
    assert lic.clasificacion == "inferida"


def test_flags_a_null_no_abortan_la_ingesta(tmp_path: Path) -> None:
    """Sin clasificar se puede ingerir: quien cierra es el CHECK al activar y la app
    al servir (NULL cierra), no el pipeline."""
    class SinClasificar(FakeCursor):
        def execute(self, sql: str, params: tuple = ()) -> None:
            super().execute(sql, params)
            if "raw.raw_sources" in sql:
                self._row = LICENCIA_FILA[:4] + (None, None, None, None, None)

    class ConnSinClasificar(FakeConn):
        def cursor(self) -> FakeCursor:
            return SinClasificar(self.log, self.lotes)

    conn = ConnSinClasificar()
    res = pipeline.run_ingest(
        conn, None, FakeSource([FakeSerie("A")], {}), ENTRY, tmp_path, bitacora=FakeBitacora(),
    )
    assert res.series_publicadas == 1


def test_no_redistribuible_aborta_sin_escribir(tmp_path: Path) -> None:
    """`redistribuible=false` es la unica de las cuatro que corta en la ingesta: lo
    que no se puede republicar no debe entrar en canonica."""
    class NoRedistribuible(FakeCursor):
        def execute(self, sql: str, params: tuple = ()) -> None:
            super().execute(sql, params)
            if "raw.raw_sources" in sql:
                self._row = LICENCIA_FILA[:4] + (False, True, False, False, "evidencia")

    class ConnNoRedistribuible(FakeConn):
        def cursor(self) -> FakeCursor:
            return NoRedistribuible(self.log, self.lotes)

    conn = ConnNoRedistribuible()
    with pytest.raises(RuntimeError, match="no permite redistribuir"):
        pipeline.run_ingest(conn, None, FakeSource([FakeSerie("A")], {}), ENTRY, tmp_path)
    assert "indicadores.fuente_serie" not in " ".join(conn.log)
    assert "raw.raw_documents" not in " ".join(conn.log)


def test_upsert_serie_no_copia_los_flags(tmp_path: Path) -> None:
    """`fuente_serie` guarda solo la EXCEPCION por serie (NULL = hereda): copiar los
    flags de la fuente dejaria 76.000 filas desfasadas al cambiar una clasificacion."""
    _, conn, _ = _run(tmp_path, [FakeSerie("A")], {})
    sql_serie = [s for s in conn.log if "indicadores.fuente_serie" in s]
    assert sql_serie
    for campo in ("redistribuible", "derivable", "comercial", "copyleft"):
        assert campo not in " ".join(sql_serie)


# ── Unidad canónica y escritura por lotes ─────────────────────────────────────

VALOR_IDX = 7  # posición de `valor` en la fila de indicadores.observacion


def _entry(**kw) -> CatalogEntry:
    campos = {
        "source_id": "fuente_test", "serie_externa": "X1", "indicador": "poblacion",
        "nombre": "Población", "periodicidad": "anual", "unidad": "millones de personas",
    }
    return CatalogEntry(**{**campos, **kw})


def test_factor_canonico_escala_los_valores(tmp_path: Path) -> None:
    entry = _entry(unidad_canonica="personas", factor_canonico=1_000_000)
    _, conn, _ = _run(
        tmp_path, [FakeSerie("A", datos=[FakeDato(valor=48.5)])], {}, entry
    )
    valores = [f[VALOR_IDX] for f in conn.observaciones_escritas()]
    assert valores == [48_500_000.0]


def test_factor_canonico_conserva_los_none(tmp_path: Path) -> None:
    """Un dato no disponible no es un cero, y escalarlo no debe inventarlo."""
    entry = _entry(unidad_canonica="personas", factor_canonico=1_000_000)
    _, conn, _ = _run(
        tmp_path,
        [FakeSerie("A", datos=[FakeDato(valor=None), FakeDato(anyo=2025, valor=1.0)])],
        {}, entry,
    )
    assert [f[VALOR_IDX] for f in conn.observaciones_escritas()] == [None, 1_000_000.0]


def test_sin_factor_los_valores_no_se_tocan(tmp_path: Path) -> None:
    _, conn, _ = _run(tmp_path, [FakeSerie("A", datos=[FakeDato(valor=3.5)])], {})
    assert [f[VALOR_IDX] for f in conn.observaciones_escritas()] == [3.5]


def test_observaciones_se_escriben_en_un_solo_lote_por_serie(tmp_path: Path) -> None:
    """Un `executemany` por serie, no un INSERT por observación."""
    datos = [FakeDato(anyo=a) for a in range(2000, 2010)]
    _, conn, _ = _run(tmp_path, [FakeSerie("A", datos=datos)], {})
    lotes_obs = [filas for sql, filas in conn.lotes if "indicadores.observacion" in sql]
    assert len(lotes_obs) == 1
    assert len(lotes_obs[0]) == 10


def test_serie_sin_datos_no_emite_lote(tmp_path: Path) -> None:
    res, conn, _ = _run(tmp_path, [FakeSerie("A", datos=[])], {})
    assert res.observaciones == 0
    assert not [f for sql, f in conn.lotes if "indicadores.observacion" in sql]


def test_blob_inmutable_se_escribe_en_disco(tmp_path: Path) -> None:
    _run(tmp_path, [FakeSerie("A")], {})
    blobs = list((tmp_path / "raw" / "test" / "X1").glob("*.json"))
    assert len(blobs) == 1
    assert blobs[0].read_bytes() == b'{"ok":1}'


# ── Frecuencia (176) y entidades por lotes (ING-66) ───────────────────────────


ENTIDAD_IDX = 11  # posición de `entidad_id` en la fila de indicadores.observacion


def test_upsert_serie_escribe_la_frecuencia_igual_que_la_periodicidad(tmp_path: Path) -> None:
    """`fuente_serie.frecuencia` (FK de la 176) va con la periodicidad del catálogo, en el alta
    y en el ON CONFLICT."""
    sql_visto: list[tuple[str, tuple]] = []
    original = FakeCursor.execute

    def espia(self: FakeCursor, sql: str, params: tuple = ()) -> None:
        if "INSERT INTO indicadores.fuente_serie" in sql:
            sql_visto.append((sql, params))
        original(self, sql, params)

    mp = pytest.MonkeyPatch()
    mp.setattr(FakeCursor, "execute", espia)
    try:
        _run(tmp_path, [FakeSerie("A")], {}, _entry(periodicidad="trimestral"))
    finally:
        mp.undo()
    [(sql, params)] = sql_visto
    columnas = [c.strip() for c in sql.split("(", 1)[1].split(")", 1)[0].split(",")]
    assert params[columnas.index("periodicidad")] == "trimestral"
    assert params[columnas.index("frecuencia")] == "trimestral"
    assert len(params) == sql.split("VALUES", 1)[1].split("ON CONFLICT")[0].count("%s")
    assert "frecuencia = EXCLUDED.frecuencia" in sql


def test_periodicidad_desconocida_falla_antes_de_descargar(tmp_path: Path) -> None:
    source = FakeSource([FakeSerie("A")], {})
    conn = FakeConn()
    with pytest.raises(pipeline.FrecuenciaDesconocidaError, match="'quincenal'") as e:
        pipeline.run_ingest(conn, None, source, _entry(periodicidad="quincenal"), tmp_path,
                            opciones={"nult": 1}, bitacora=FakeBitacora())
    assert "anual, semestral, trimestral, mensual, semanal, diaria" in str(e.value)
    assert source.opciones_vistas == {}  # no llegó a descargar
    assert "raw.raw_documents" not in " ".join(conn.log)
    assert not conn.lotes


def test_exigir_frecuencias_lista_todas_las_malas() -> None:
    malas = [_entry(serie_externa=f"S{i}", periodicidad="bienal") for i in range(25)]
    with pytest.raises(pipeline.FrecuenciaDesconocidaError) as e:
        pipeline.exigir_frecuencias(FakeConn(), [_entry(), *malas])
    texto = str(e.value)
    assert texto.startswith("25 entrada(s)")
    assert "fuente_test/S0: 'bienal'" in texto and " y 5 más" in texto
    pipeline.exigir_frecuencias(FakeConn(), [_entry(periodicidad=f) for f in FRECUENCIAS])


def test_las_entidades_se_resuelven_en_una_consulta_y_viajan_en_cada_fila(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pedidos: list[tuple] = []
    original = FakeCursor.execute

    def espia(self: FakeCursor, sql: str, params: tuple = ()) -> None:
        if "indicadores.resolver_entidad" in sql:
            pedidos.append(params)
        original(self, sql, params)

    monkeypatch.setattr(FakeCursor, "execute", espia)
    _, conn, _ = _run(
        tmp_path,
        [FakeSerie("A", datos=[FakeDato(anyo=2023), FakeDato()]),
         FakeSerie("B"),                                         # mismo (pais, ESP) que A
         FakeSerie("C", nivel="municipio", codigo_ine="28079"),
         FakeSerie("D", nivel="nacional", codigo_ine=None)],     # el de la raíz, ya puesto
        {},
    )
    # Una consulta para toda la carga, con cada par distinto una vez.
    [(niveles, codigos)] = pedidos
    assert sorted(zip(niveles, codigos, strict=True)) == [
        ("municipio", "28079"), ("nacional", "ES"), ("pais", "ESP")]
    filas = conn.observaciones_escritas()
    assert [(f[1], f[2], f[ENTIDAD_IDX]) for f in filas] == [
        (f[1], f[2], entidad_doble(f[1], f[2])) for f in filas]
    assert len(filas) == 5


def test_codigos_sin_entidad_fallan_antes_de_escribir(tmp_path: Path) -> None:
    source = FakeSource(
        [FakeSerie("A"), FakeSerie("B", codigo_ine="XXX"),
         FakeSerie("C", nivel="provincia", codigo_ine="YYY"),
         FakeSerie("D", codigo_ine="XXX"),
         FakeSerie("E", codigo_ine="ZZZ")],
        {"E": Admision("no_mapeable", "sin territorio")},
    )
    conn = FakeConn()
    bitacora = FakeBitacora()
    with pytest.raises(pipeline.CodigosSinEntidadError) as e:
        pipeline.run_ingest(conn, None, source, ENTRY, tmp_path, bitacora=bitacora)
    texto = str(e.value)
    assert texto.startswith("fuente_test/X1: 2 código(s) de 2 nivel(es) no resuelven")
    assert "  pais (esquema_pais; 1): 'XXX'" in texto
    assert "  provincia (esquema_provincia; 1): 'YYY'" in texto
    assert e.value.sin_entidad == {"pais": ["XXX"], "provincia": ["YYY"]}
    # Nada escrito: ni series, ni observaciones, ni el registro de la no mapeable.
    escrito = " ".join(conn.log)
    assert "indicadores.fuente_serie" not in escrito
    assert "staging.unmapped_raw_records" not in escrito
    assert not conn.observaciones_escritas()
    # El run queda fallado con el motivo.
    [(_, motivo, validations)] = bitacora.fallados
    assert motivo.startswith("CodigosSinEntidadError: fuente_test/X1")
    assert validations["series_publicadas"] == 0


def test_el_mensaje_nombra_hasta_el_tope_y_cuenta_todos() -> None:
    codigos = [f"C{i:02d}" for i in range(pipeline.TOPE_CODIGOS + 7)]
    exc = pipeline.CodigosSinEntidadError("f/x", {"municipio": list(reversed(codigos))},
                                          {"municipio": "ine_municipio"})
    texto = str(exc)
    assert f"  municipio (ine_municipio; {len(codigos)}): 'C00', 'C01'" in texto
    assert f"'C{pipeline.TOPE_CODIGOS - 1:02d}' y 7 más" in texto
    assert f"'C{pipeline.TOPE_CODIGOS:02d}'" not in texto
    assert texto.startswith(f"f/x: {len(codigos)} código(s) de 1 nivel(es)")


def test_una_serie_sin_datos_no_necesita_entidad(tmp_path: Path) -> None:
    """Como antes: sin observaciones no hay nada que localizar (la serie se da de alta)."""
    res, conn, _ = _run(tmp_path, [FakeSerie("A", codigo_ine="XXX", datos=[]), FakeSerie("B")],
                        {})
    assert res.series_publicadas == 2
    assert res.observaciones == 1


def test_la_no_mapeable_se_registra_tras_resolver(tmp_path: Path) -> None:
    res, conn, _ = _run(tmp_path, [FakeSerie("A"), FakeSerie("C", codigo_ine="XXX")],
                        {"C": Admision("no_mapeable", "territorio no resoluble")})
    assert res.series_no_mapeadas == 1 and res.series_publicadas == 1
    orden = [ln for ln in conn.log if "resolver_entidad" in ln or "unmapped" in ln]
    assert "resolver_entidad" in orden[0] and "unmapped" in orden[1]
