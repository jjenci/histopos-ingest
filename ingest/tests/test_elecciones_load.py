"""Tests del cargador genérico de elecciones (`elecciones_load`) y de los helpers
del contrato (`sources/elecciones_base`), sin base de datos.

Como en `test_pipeline.py`, la conexión es un doble que responde a cada consulta
según su SQL y guarda lo ejecutado: lo que se comprueba es la SECUENCIA (qué se
inserta, con qué claves, en qué orden), no Postgres.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pytest

from datamaps_ingest import elecciones_load
from datamaps_ingest.sources.elecciones_base import (
    Circunscripcion,
    EleccionMeta,
    Fila,
    Parseado,
    Partido,
    ValidacionError,
    entero,
    leer_csv,
    slug_eleccion,
    validar,
)

# ── Dobles ───────────────────────────────────────────────────────────────────


@dataclass
class _Copy:
    filas: list[tuple] = field(default_factory=list)

    def __enter__(self) -> _Copy:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def write_row(self, fila: tuple) -> None:
        self.filas.append(fila)


class FakeCursor:
    def __init__(self, conn: FakeConn) -> None:
        self.conn = conn
        self.rowcount = 1
        self._row: tuple | None = None

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        self.conn.log.append((" ".join(sql.split()), params))
        s = " ".join(sql.split())
        if "FROM elections.jurisdiccion WHERE id" in s:
            self._row = (281570,)
        elif "geo.entidad_por_codigo" in s:
            # ('iso_3166_2','PT-01') existe; todo lo demás no.
            self._row = (4001,) if params[:2] == ("iso_3166_2", "PT-01") else (None,)
        elif "INSERT INTO geo.entidad " in s:
            self.conn.entidades += 1
            self._row = (9000 + self.conn.entidades, f"uuid-{self.conn.entidades}")
        elif "INSERT INTO elections.partido " in s:
            self.conn.partidos += 1
            self._row = (100 + self.conn.partidos,)
        elif "INSERT INTO elections.candidatura" in s:
            self._row = (500 + self.conn.partidos,)
        elif "to_regclass" in s:
            self._row = (False,)
        else:
            self._row = None

    def fetchone(self) -> tuple | None:
        return self._row

    def copy(self, sql: str) -> _Copy:
        c = _Copy()
        self.conn.copias.append((sql, c))
        return c


class FakeConn:
    def __init__(self) -> None:
        self.log: list[tuple[str, tuple]] = []
        self.copias: list[tuple[str, _Copy]] = []
        self.entidades = 0
        self.partidos = 0

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def sqls(self) -> list[str]:
        return [s for s, _ in self.log]


META = EleccionMeta(
    slug="pt-legislativas-2011-06-05", jurisdiccion_id="PT-AR", fecha=date(2011, 6, 5),
    denominacion="Legislativas 2011", escanos_totales=230,
    source_id="centraldedados_legislativas_1975_2011", esquema_circ="pt_circulo",
    n_circunscripciones=2, escanos_tier1=18,
)
CIRCS = [
    Circunscripcion("10000", "Aveiro", escanos=16, esquema_existente=("iso_3166_2", "PT-01")),
    Circunscripcion("750040", "Europa", escanos=2),
]
PARTIDOS = [Partido("PS", "Partido Socialista"), Partido("PPD/PSD", "Partido Social Democrata")]
FILAS = [
    Fila("10000", "PS", 120000, 7), Fila("10000", "PPD/PSD", 150000, 9),
    Fila("750040", "PS", 20000, 1), Fila("750040", "PPD/PSD", 25000, 1),
]


# ── Helpers del contrato ─────────────────────────────────────────────────────


def test_entero_tolera_decimales_y_miles() -> None:
    assert entero("106983,00") == 106983
    assert entero("1.234") == 1234
    assert entero("1 234") == 1234
    assert entero("") is None
    assert entero("-") is None
    assert entero(7) == 7
    assert entero("0") == 0


def test_leer_csv_salta_el_preambulo_hasta_la_cabecera() -> None:
    contenido = ("﻿(c) Alguien;;\nLicencia;;\n;;\nWahlart;Gebietsart;Anzahl\n"
                 "BT;Wahlkreis;12\n;;\nBT;Land;34\n").encode()
    filas = leer_csv(contenido, cabecera_empieza_por="Wahlart")
    assert [f["Anzahl"] for f in filas] == ["12", "34"]
    assert filas[0]["Wahlart"] == "BT"


def test_leer_csv_prueba_codificaciones() -> None:
    contenido = "a;b\nÉvora;1\n".encode("cp1252")
    assert leer_csv(contenido)[0]["a"] == "Évora"


def test_validar_devuelve_conteos_y_detecta_lo_que_no_cuadra() -> None:
    conteos = validar(META, Parseado(CIRCS, PARTIDOS, FILAS))
    assert conteos["circunscripciones_tier1"] == 2
    assert conteos["escanos_tier1"] == 18
    assert conteos["votos"] == 315000

    with pytest.raises(ValidacionError, match="sigla sin partido"):
        validar(META, Parseado(CIRCS, PARTIDOS[:1], FILAS))
    with pytest.raises(ValidacionError, match="se esperaban 2"):
        validar(META, Parseado(CIRCS[:1], PARTIDOS, FILAS[:2]))
    with pytest.raises(ValidacionError, match="escaños"):
        validar(META, Parseado(CIRCS, PARTIDOS, FILAS[:-1]))


def test_slug() -> None:
    assert slug_eleccion("DE", "bundestag", date(2025, 2, 23)) == "de-bundestag-2025-02-23"


# ── Cargador ─────────────────────────────────────────────────────────────────


def test_upsert_eleccion_crea_su_particion() -> None:
    conn = FakeConn()
    elecciones_load.upsert_eleccion_generica(conn, META)
    sqls = conn.sqls()
    assert "INSERT INTO elections.eleccion" in sqls[0]
    assert conn.log[0][1][0] == META.slug
    assert conn.log[0][1][5:] == ("PT-AR", 230, 1, True)
    assert "add_resultado_partition" in sqls[1]


def test_upsert_eleccion_en_borrador_deja_deleted_at() -> None:
    """`publicada=False` (la puerta de licencia de ingest-mir): la elección se carga
    con `deleted_at = now()` y la app no la lista. Al publicarla se limpia."""
    conn = FakeConn()
    elecciones_load.upsert_eleccion_generica(conn, META, publicada=False)
    sql, params = conn.log[0]
    assert "CASE WHEN %s THEN NULL ELSE now() END" in sql
    assert "deleted_at = EXCLUDED.deleted_at" in sql
    assert params[-1] is False


def test_upsert_circunscripciones_reutiliza_las_existentes_y_crea_las_nuevas() -> None:
    conn = FakeConn()
    ids = elecciones_load.upsert_circunscripciones(conn, META, CIRCS)
    # Aveiro es el distrito PT-01 que ya existe; Europa es nueva.
    assert ids[("10000", 1)] == 4001
    assert ids[("750040", 1)] == 9001
    assert conn.entidades == 1
    sqls = conn.sqls()
    # La nueva lleva nodo en el grafo y arista desde la jurisdicción; la existente no.
    assert sum("INSERT INTO public.entities" in s for s in sqls) == 1
    aristas = [p for s, p in conn.log if "geo.entidad_jerarquia" in s]
    assert aristas == [(281570, 9001, META.source_id)]
    # Ambas reciben el código en el esquema de la elección; primario solo la nueva.
    codigos = [p for s, p in conn.log if "geo.entidad_codigo" in s]
    assert codigos == [(4001, "pt_circulo", "10000", False), (9001, "pt_circulo", "750040", True)]
    circ = [p for s, p in conn.log if "INSERT INTO elections.circunscripcion" in s]
    assert circ == [(META.slug, 4001, 1, 16, "pt_circulo"), (META.slug, 9001, 1, 2, "pt_circulo")]


def test_upsert_circunscripciones_falla_si_el_ancla_no_existe() -> None:
    conn = FakeConn()
    rota = [Circunscripcion("1", "X", esquema_existente=("iso_3166_2", "PT-99"))]
    with pytest.raises(RuntimeError, match="PT-99"):
        elecciones_load.upsert_circunscripciones(conn, META, rota)


def test_upsert_partidos_los_crea_en_su_jurisdiccion_con_canonico() -> None:
    conn = FakeConn()
    mapa = elecciones_load.upsert_partidos_jurisdiccion(conn, META, PARTIDOS)
    assert mapa == {"PS": 501, "PPD/PSD": 502}
    inserts = [(s, p) for s, p in conn.log if "INSERT INTO elections.partido " in s]
    assert inserts[0][1][:2] == ("PS", "Partido Socialista") and inserts[0][1][3] == "PT-AR"
    # El canónico es él mismo y va en el propio INSERT (la columna es NOT NULL).
    assert "canonico_id" in inserts[0][0] and "nextval" in inserts[0][0]
    cands = [p for s, p in conn.log if "INSERT INTO elections.candidatura" in s]
    assert cands[0] == (META.slug, 101, "PS")


def test_upsert_resultados_suma_duplicados_y_respeta_escanos_nulos() -> None:
    conn = FakeConn()
    mapa_circ = {("10000", 1): 4001, ("750040", 1): 9001}
    mapa_cand = {"PS": 501, "PPD/PSD": 502}
    filas = FILAS + [Fila("10000", "PS", 5, None)]  # misma clave: se suma; escaños quedan 7
    elecciones_load.upsert_resultados_genericos(conn, META, filas, mapa_circ, mapa_cand)
    (_sql, copia), = conn.copias
    por_clave = {(f[1], f[2], f[5], f[6]): (f[3], f[4]) for f in copia.filas}
    assert por_clave[(4001, 501, 1, 1)] == (120005, 7)
    assert por_clave[(9001, 502, 1, 1)] == (25000, 1)
    assert len(copia.filas) == 4
    assert "ON CONFLICT (eleccion_id, entidad_id, candidatura_id, vuelta, tier)" in conn.sqls()[-1]


def test_resultados_sin_escanos_en_ningun_sitio_quedan_null() -> None:
    conn = FakeConn()
    elecciones_load.upsert_resultados_genericos(
        conn, META, [Fila("10000", "PS", 1, None, tier=2)], {("10000", 2): 4001}, {"PS": 501})
    (_sql, copia), = conn.copias
    assert copia.filas[0][4] is None and copia.filas[0][6] == 2


def test_enlazar_parlgov_no_hace_nada_sin_las_tablas() -> None:
    conn = FakeConn()
    assert elecciones_load.enlazar_parlgov(conn, META) == {"eleccion": 0, "partidos": 0}
    assert len(conn.log) == 1


# ── España fuera del Congreso (ingest-mir) ───────────────────────────────────


class _Guion:
    """Conexión doble que contesta por orden lo que se le da, según el SQL."""

    def __init__(self, respuestas: list[tuple[str, object]]) -> None:
        self.respuestas = respuestas
        self.log: list[tuple[str, tuple]] = []

    def cursor(self) -> _Guion:
        return self

    def __enter__(self) -> _Guion:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        s = " ".join(sql.split())
        self.log.append((s, params))
        self._res = None
        for i, (trozo, res) in enumerate(self.respuestas):
            if trozo in s:
                self._res = res
                self.respuestas.pop(i)
                break

    def fetchone(self) -> tuple | None:
        return self._res  # type: ignore[return-value]

    def fetchall(self) -> list[tuple]:
        return self._res or []  # type: ignore[return-value]


# Fila: (clasificacion, evidencia_id, verificado, redistribuible, derivable, comercial, copyleft)
@pytest.mark.parametrize(("fila", "esperado"), [
    (None, False),
    (("inferida", None, None, True, True, True, False), False),
    ((None, None, None, None, None, None, None), False),
    (("evidencia", None, None, True, True, True, False), False),
    (("evidencia", 7, "false", True, True, True, False), False),
    (("evidencia", 7, None, True, True, True, False), True),
    (("evidencia", 7, "true", True, True, True, False), True),
    # manual: decisión del dueño, con los cuatro flags y redistribuible = true
    (("manual", None, None, True, True, True, False), True),
    (("manual", None, None, False, True, True, False), False),
    (("manual", None, None, True, True, None, False), False),
    (("manual", None, None, None, None, None, None), False),
])
def test_licencia_publicable(fila: tuple | None, esperado: bool) -> None:
    conn = _Guion([("FROM raw.raw_sources s", fila)])
    publicable, motivo = elecciones_load.licencia_publicable(conn, "mir_infoelectoral_resultados")
    assert publicable is esperado and motivo


def test_licencia_publicable_motivo_manual() -> None:
    conn = _Guion([("FROM raw.raw_sources s", ("manual", None, None, True, True, True, False))])
    assert elecciones_load.licencia_publicable(conn, "x") == (
        True, "clasificada a mano por el dueño")


def test_upsert_candidaturas_es_catalogo_espanol_y_listas_locales() -> None:
    """La raíz nacional va al catálogo español (jurisdicción NULL) con candidatura
    nacional; la lista local, a un partido de ES-MU con candidatura de su municipio."""
    conn = _Guion([
        ("FROM geo.municipio", [("42173", 900)]),
        ("SELECT id FROM elections.partido", (5,)),            # PSOE ya existe
        ("INSERT INTO elections.candidatura", (50,)),
        ("SELECT id FROM elections.partido", None),            # la local es nueva
        ("INSERT INTO elections.partido", (77,)),
        ("INSERT INTO elections.candidatura", (51,)),
    ])
    mapa = elecciones_load.upsert_candidaturas_es(
        conn, "municipales-2019-05-26", {"000001": "PSOE", "000002": "SORIA YA"},
        {"000002": "Soria Ya"}, {"000002": "42173"},
    )
    assert mapa == {"000001": 50, "000002": 51}
    sqls = [s for s, _ in conn.log]
    params = [p for _, p in conn.log]
    assert params[1] == ("PSOE", None)
    assert "'nacional', NULL" in sqls[2]
    assert params[3] == ("SORIA YA", "ES-MU")
    assert "canonico_id" in sqls[4] and params[4] == ("SORIA YA", "Soria Ya", "ES-MU")
    assert "'municipio'" in sqls[5] and params[5][2] == 900


def test_upsert_candidaturas_es_aborta_si_falta_el_municipio() -> None:
    conn = _Guion([("FROM geo.municipio", [])])
    with pytest.raises(RuntimeError, match="42999"):
        elecciones_load.upsert_candidaturas_es(
            conn, "municipales-2019-05-26", {"000002": "X"}, {}, {"000002": "42999"})
