"""Expresiones destacadas (163): el CSV, su vocabulario, la migración, la carga y el comando.

Sin BD, como `test_traducciones.py`: el indicador y los ejes se comprueban contra el catálogo
que reconstruye `test_catalogo_agregacion.py` (semillas del baseline + migraciones), y la
carga con una BD doblada. La prueba con BD va dentro de una transacción con ROLLBACK, fuera
de la suite.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest
from click.testing import CliRunner
from test_catalogo_agregacion import Catalogo, _db, _migraciones, _version, reconstruir

from datamaps_ingest import destacadas as de
from datamaps_ingest import traducciones as tr
from datamaps_ingest.cli import main

CABECERA = ",".join(de.COLUMNAS) + "\n"

# Los nueve atajos de web/lib/core/presetsIndicador.ts: mismos ids y mismas expresiones,
# porque la app los busca por id (inspectorFields.ts, vistasDefecto.ts) y los guarda en vistas.
ATAJOS_DE_LA_APP = {
    "pib": ("pib", {"normalizacion": "total", "conversion": "mercado", "precios": "corrientes",
                    "moneda": "USD"}),
    "pib_ppa": ("pib", {"normalizacion": "total", "conversion": "ppa", "precios": "corrientes",
                        "moneda": "int$"}),
    "pib_pc": ("pib", {"normalizacion": "per_capita", "conversion": "mercado",
                       "precios": "corrientes", "moneda": "USD"}),
    "pib_ppa_pc": ("pib", {"normalizacion": "per_capita", "conversion": "ppa",
                           "precios": "corrientes", "moneda": "int$"}),
    "poblacion": ("poblacion", {"normalizacion": "total"}),
    "densidad": ("poblacion", {"normalizacion": "por_km2"}),
    "poblacion_0_14": ("poblacion", {"normalizacion": "pct_de_poblacion", "grupo_edad": "0_14"}),
    "poblacion_65_mas": ("poblacion", {"normalizacion": "pct_de_poblacion",
                                       "grupo_edad": "65_mas"}),
    "poblacion_urbana": ("poblacion", {"normalizacion": "pct_de_poblacion", "zona": "urbana"}),
}


def _csv(tmp_path: Path, cuerpo: str, cabecera: str = CABECERA) -> Path:
    ruta = tmp_path / "d.csv"
    ruta.write_text(cabecera + cuerpo, encoding="utf-8")
    return ruta


@pytest.fixture(scope="module")
def filas() -> list[de.Destacada]:
    return de.load_destacadas()


@pytest.fixture(scope="module")
def catalogo() -> Catalogo:
    db = _db()
    return reconstruir(db / "baseline/semillas.sql", _version(db), _migraciones(db))


# ── El CSV del repo ───────────────────────────────────────────────────────────────


def test_los_atajos_de_la_app_siguen_con_su_id_y_su_expresion(filas: list[de.Destacada]) -> None:
    por_id = {f.id: f for f in filas}
    for id_, (indicador, dims) in ATAJOS_DE_LA_APP.items():
        assert id_ in por_id, id_
        assert (por_id[id_].indicador, por_id[id_].dimensiones) == (indicador, dims), id_


def test_el_pib_deja_de_ser_el_unico_con_atajos(filas: list[de.Destacada]) -> None:
    def de_(codigo: str) -> list[dict[str, str]]:
        return [f.dimensiones for f in sorted(filas, key=lambda f: f.orden)
                if f.indicador == codigo]

    usd, ppa = {"moneda": "USD", "conversion": "atlas"}, {"moneda": "int$", "conversion": "ppa"}
    assert de_("rnb") == [
        {"normalizacion": "per_capita", "precios": "corrientes", **usd},
        {"normalizacion": "per_capita", "precios": "corrientes", **ppa},
        {"normalizacion": "total", "precios": "corrientes", **usd},
        {"normalizacion": "total", "precios": "corrientes", **ppa},
    ]
    assert de_("migrantes_internacionales") == [
        {"normalizacion": "total"}, {"normalizacion": "pct_de_poblacion"},
    ]


def test_ids_unicos_y_orden_sin_repetir_por_indicador(filas: list[de.Destacada]) -> None:
    assert len({f.id for f in filas}) == len(filas)
    assert len({(f.indicador, f.orden) for f in filas}) == len(filas)
    assert len({(f.indicador, f.expresion()) for f in filas}) == len(filas)


def test_rotulo_y_ayuda_rellenos(filas: list[de.Destacada]) -> None:
    assert all(f.rotulo.strip() and f.rotulo == f.rotulo.strip() for f in filas)
    # Hoy todos llevan ayuda (el `title` del botón); la columna admite vacío.
    assert all(f.ayuda and f.ayuda.strip() for f in filas)


def test_indicador_conocido(filas: list[de.Destacada], catalogo: Catalogo) -> None:
    desconocidos = sorted({f.indicador for f in filas} - set(catalogo.indicadores))
    assert not desconocidos


def test_dimensiones_del_vocabulario(filas: list[de.Destacada], catalogo: Catalogo) -> None:
    malas = [f"{f.id}: {eje}={valor}" for f in filas for eje, valor in f.dimensiones.items()
             if (eje, valor) not in catalogo.valores]
    assert not malas, malas


# ── Validación del CSV ────────────────────────────────────────────────────────────

BUENA = 'x_pc,pib,1,"{""normalizacion"": ""per_capita""}",PIB pc,"Ayuda, con coma"\n'


def test_carga_una_fila_buena(tmp_path: Path) -> None:
    [f] = de.load_destacadas(_csv(tmp_path, BUENA))
    assert f == de.Destacada("x_pc", "pib", 1, {"normalizacion": "per_capita"}, "PIB pc",
                             "Ayuda, con coma")


def test_ayuda_vacia_es_none(tmp_path: Path) -> None:
    [f] = de.load_destacadas(_csv(tmp_path, BUENA.replace('"Ayuda, con coma"', "")))
    assert f.ayuda is None


@pytest.mark.parametrize(
    ("cuerpo", "error"),
    [
        (BUENA.replace("x_pc", "X-pc"), "id vacío o con caracteres"),
        (BUENA.replace("x_pc,", ","), "id vacío"),
        (BUENA.replace(",pib,", ",,"), "indicador vacío"),
        (BUENA.replace("PIB pc", " "), "rótulo vacío"),
        (BUENA.replace(",1,", ",cero,"), "no es un entero"),
        (BUENA.replace(",1,", ",0,"), "fuera de 1.."),
        (BUENA.replace('"{""normalizacion"": ""per_capita""}"', "{}"), "objeto no vacío"),
        (BUENA.replace('"{""normalizacion"": ""per_capita""}"', '"[1]"'), "objeto no vacío"),
        (BUENA.replace('"{""normalizacion"": ""per_capita""}"', "normalizacion=total"),
         "no es JSON"),
        (BUENA.replace('""per_capita""', "null"), "valor que no es texto"),
        (BUENA.replace('""per_capita""', '""""'), "valor que no es texto"),
        (BUENA + BUENA.replace(",1,", ",2,"), "id repetido"),
        (BUENA + BUENA.replace("x_pc", "y_pc").replace(",1,", ",2,"), "la misma expresión"),
        (BUENA + BUENA.replace("x_pc", "y").replace("per_capita", "total"), "el mismo orden 1"),
    ],
)
def test_filas_rechazadas(tmp_path: Path, cuerpo: str, error: str) -> None:
    with pytest.raises(de.CatalogoDestacadasError, match=re.escape(error)):
        de.load_destacadas(_csv(tmp_path, cuerpo))


def test_la_misma_expresion_con_otro_orden_de_claves_se_detecta(tmp_path: Path) -> None:
    a = 'a,pib,1,"{""normalizacion"": ""total"", ""moneda"": ""USD""}",A,\n'
    b = 'b,pib,2,"{""moneda"": ""USD"", ""normalizacion"": ""total""}",B,\n'
    with pytest.raises(de.CatalogoDestacadasError, match="la misma expresión"):
        de.load_destacadas(_csv(tmp_path, a + b))


def test_cabecera_equivocada(tmp_path: Path) -> None:
    with pytest.raises(de.CatalogoDestacadasError, match="cabecera"):
        de.load_destacadas(_csv(tmp_path, BUENA, cabecera="id,indicador,dimensiones\n"))


# ── El inglés ─────────────────────────────────────────────────────────────────────


def test_cada_destacada_tiene_su_ingles_al_dia(filas: list[de.Destacada]) -> None:
    ingles = {(t.clave, t.campo): t for t in tr.load_traducciones()
              if t.ambito == "expresion_destacada"}
    espanol = {(f.id, "rotulo"): f.rotulo for f in filas}
    espanol |= {(f.id, "ayuda"): f.ayuda for f in filas if f.ayuda}
    assert set(ingles) == set(espanol), "filas de más o de menos en traducciones_en.csv"
    obsoletas = [k for k, t in ingles.items() if t.hash_origen != tr.hash_origen(espanol[k])]
    assert not obsoletas, f"el español cambió: actualiza hash_origen y el texto de {obsoletas}"


def test_el_ingles_de_los_atajos_de_la_app() -> None:
    texto = {(t.clave, t.campo): t.texto for t in tr.load_traducciones()
             if t.ambito == "expresion_destacada"}
    assert texto[("pib_ppa_pc", "rotulo")] == "GDP PPP per capita"
    assert texto[("densidad", "ayuda")] == "Inhabitants per km² of land area."
    assert texto[("poblacion_65_mas", "rotulo")] == "% aged 65 or over"


def test_el_ambito_lee_la_tabla_de_la_163() -> None:
    campos, sql = tr.ORIGENES["expresion_destacada"]
    assert campos == ("rotulo", "ayuda")
    assert "indicadores.expresion_destacada" in sql and "t.id" in sql


# ── La migración y bootstrap ──────────────────────────────────────────────────────


def _migracion(sufijo: str) -> str:
    rutas = list((_db() / "migrations").glob(f"163_*.{sufijo}.sql"))
    assert len(rutas) == 1, rutas
    return rutas[0].read_text(encoding="utf-8")


def _sin_comentarios(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def test_la_migracion_crea_la_tabla_con_sus_garantias() -> None:
    up = _sin_comentarios(_migracion("up"))
    m = re.search(r"CREATE\s+TABLE\s+indicadores\.expresion_destacada\s*\((.*?)\n\);", up,
                  re.DOTALL)
    assert m
    cuerpo = re.sub(r"\s+", " ", m.group(1))
    assert "id text PRIMARY KEY" in cuerpo
    assert ("REFERENCES indicadores.indicador(codigo) ON UPDATE CASCADE ON DELETE CASCADE"
            in cuerpo)
    assert "UNIQUE (indicador, dimensiones)" in cuerpo
    assert "rotulo text NOT NULL" in cuerpo and "orden smallint NOT NULL" in cuerpo
    # El nombre que usa `cargar` para diferir la unicidad.
    assert "CONSTRAINT expresion_destacada_expresion_key UNIQUE" in cuerpo
    assert re.search(r"validar_expresion\(NEW\.dimensiones", up)
    assert re.search(r"GRANT\s+SELECT\s+ON\s+indicadores\.expresion_destacada\s+TO\s+app_web",
                     up)


def test_la_migracion_no_siembra_destacadas_y_si_el_orden() -> None:
    # El CSV es el único dueño de las filas: una semilla aquí sería una segunda copia.
    up = _sin_comentarios(_migracion("up"))
    assert not re.search(r"INSERT\s+INTO\s+indicadores\.expresion_destacada", up, re.I)
    assert re.search(r"ADD\s+COLUMN\s+orden_destacado\s+smallint", up)
    assert re.findall(r"\('(\w+)', (\d+)\)", up) == [("poblacion", "1"), ("pib", "2"),
                                                       ("ipc", "3")]


def test_el_down_deshace_todo_lo_del_up() -> None:
    down = _sin_comentarios(_migracion("down"))
    assert "DROP TABLE IF EXISTS indicadores.expresion_destacada" in down
    assert "DROP FUNCTION IF EXISTS indicadores.validar_expresion_destacada()" in down
    assert re.search(r"DROP\s+COLUMN\s+IF\s+EXISTS\s+orden_destacado", down)


def test_bootstrap_carga_las_destacadas_en_el_paso_5() -> None:
    sh = (_db() / "bootstrap.sh").read_text(encoding="utf-8")
    paso5 = sh[sh.index("# ── 5.") : sh.index("# ── 6.")]
    assert "$INGEST destacadas-load < /dev/null" in paso5


def test_catalog_validate_revisa_el_csv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    roto = _csv(tmp_path, BUENA + BUENA)
    monkeypatch.setattr(de, "CSV_DESTACADAS", roto)
    r = CliRunner().invoke(main, ["catalog-validate"])
    assert r.exit_code != 0
    assert "id repetido" in r.output


# ── La carga y el comando, con la BD doblada ──────────────────────────────────────


class _Cursor:
    """Basta para `cargar`: una tabla por id que responde como el ON CONFLICT real."""

    def __init__(self, conn: _Conn) -> None:
        self.conn = conn
        self._resultado: tuple | None = None
        self.rowcount = -1

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, sql: str, args: tuple = ()) -> None:
        self.conn.sentencias.append(" ".join(sql.split()))
        if "to_regclass" in sql:
            self._resultado = ("x" if self.conn.migrada else None,)
        elif sql.startswith("SELECT count(*), count(*) FILTER"):
            self._resultado = (len(self.conn.bd),
                               sum(1 for k in self.conn.bd if k not in args[0]))
        elif sql.startswith("DELETE FROM indicadores.expresion_destacada"):
            fuera = [k for k in self.conn.bd if k not in args[0]]
            for k in fuera:
                del self.conn.bd[k]
            self.rowcount = len(fuera)
        elif "INSERT INTO indicadores.expresion_destacada" in sql:
            id_, indicador, dims, rotulo, ayuda, orden = args
            fila = (indicador, json.loads(dims), rotulo, ayuda, orden)
            previo = self.conn.bd.get(id_)
            self.conn.bd[id_] = fila
            self._resultado = (True,) if previo is None else None if previo == fila else (False,)

    def fetchone(self) -> tuple | None:
        return self._resultado


class _Conn:
    def __init__(self, migrada: bool = True) -> None:
        self.bd: dict[str, tuple] = {}
        self.migrada = migrada
        self.sentencias: list[str] = []
        self.commits = 0
        self.rollbacks = 0

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *_: object) -> None:
        return None


A = de.Destacada("a", "pib", 1, {"normalizacion": "total"}, "A", None)
B = de.Destacada("b", "pib", 2, {"normalizacion": "per_capita"}, "B", "ayuda")


def test_cargar_es_idempotente_y_borra_lo_que_falta() -> None:
    conn = _Conn()
    assert de.cargar(conn, [A, B]) == {"nuevas": 2, "cambiadas": 0, "iguales": 0, "borradas": 0}
    assert de.cargar(conn, [A, B]) == {"nuevas": 0, "cambiadas": 0, "iguales": 2, "borradas": 0}
    b2 = de.Destacada("b", "pib", 2, {"normalizacion": "per_capita"}, "B'", "ayuda")
    # Borra 1 de 2: justo la mitad, no más; pasa sin permiso.
    assert de.cargar(conn, [b2]) == {"nuevas": 0, "cambiadas": 1, "iguales": 0, "borradas": 1}
    assert conn.bd == {"b": ("pib", {"normalizacion": "per_capita"}, "B'", "ayuda", 2)}


def test_cargar_difiere_la_unicidad_y_borra_antes_de_escribir() -> None:
    # Un atajo renombrado (id nuevo, misma expresión) no choca con el viejo.
    conn = _Conn()
    de.cargar(conn, [A, B])
    a2 = de.Destacada("a2", "pib", 1, {"normalizacion": "total"}, "A", None)
    de.cargar(conn, [a2, B])
    assert sorted(conn.bd) == ["a2", "b"]
    orden = [s.split()[0] for s in conn.sentencias if not s.startswith("SELECT")]
    assert orden[-4:] == ["SET", "DELETE", "INSERT", "INSERT"]
    assert ("SET CONSTRAINTS indicadores.expresion_destacada_expresion_key DEFERRED"
            in conn.sentencias)


def test_un_csv_vacio_no_borra_nada_sin_permiso() -> None:
    conn = _Conn()
    de.cargar(conn, [A, B])
    with pytest.raises(de.CargaPeligrosaError, match="--permitir-vacio"):
        de.cargar(conn, [])
    assert set(conn.bd) == {"a", "b"}
    assert de.cargar(conn, [], permitir_vacio=True)["borradas"] == 2
    assert conn.bd == {}


def test_borrar_mas_de_la_mitad_no_se_hace_sin_permiso() -> None:
    c = de.Destacada("c", "pib", 3, {"normalizacion": "indice"}, "C", None)
    conn = _Conn()
    de.cargar(conn, [A, B, c])
    antes = len(conn.sentencias)
    with pytest.raises(de.CargaPeligrosaError, match="borraría 2 de las 3"):
        de.cargar(conn, [A])
    assert set(conn.bd) == {"a", "b", "c"}
    assert not [s for s in conn.sentencias[antes:] if s.split()[0] in ("DELETE", "INSERT")]
    assert de.cargar(conn, [A], permitir_borrado=True)["borradas"] == 2
    assert set(conn.bd) == {"a"}


def test_la_primera_carga_no_cuenta_como_borrado() -> None:
    # Con la tabla vacía no hay nada que proteger: bootstrap no necesita permisos.
    assert de.cargar(_Conn(), [A])["nuevas"] == 1


def test_cargar_sin_la_migracion_lo_dice() -> None:
    with pytest.raises(de.SinMigracionError, match="163"):
        de.cargar(_Conn(migrada=False), [A])


def _con_bd(monkeypatch: pytest.MonkeyPatch, conn: _Conn) -> None:
    monkeypatch.setattr("datamaps_ingest.cli.connection", lambda **_: conn)


def test_cli_load_confirma(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    conn = _Conn()
    _con_bd(monkeypatch, conn)
    r = CliRunner().invoke(main, ["destacadas-load", "--path", str(_csv(tmp_path, BUENA))])
    assert r.exit_code == 0, r.output
    assert "1 nuevas" in r.output and "0 borradas" in r.output
    assert (conn.commits, conn.rollbacks) == (1, 0)


def test_cli_load_del_repo(monkeypatch: pytest.MonkeyPatch, filas: list[de.Destacada]) -> None:
    conn = _Conn()
    _con_bd(monkeypatch, conn)
    r = CliRunner().invoke(main, ["destacadas-load"])
    assert r.exit_code == 0, r.output
    assert set(conn.bd) == {f.id for f in filas}


def test_cli_load_dry_run_deshace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    conn = _Conn()
    _con_bd(monkeypatch, conn)
    r = CliRunner().invoke(main, ["destacadas-load", "--path", str(_csv(tmp_path, BUENA)),
                                  "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "SIMULACRO" in r.output
    assert (conn.commits, conn.rollbacks) == (0, 1)


def test_cli_load_csv_roto_no_toca_la_bd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    conn = _Conn()
    _con_bd(monkeypatch, conn)
    r = CliRunner().invoke(main, ["destacadas-load", "--path",
                                  str(_csv(tmp_path, BUENA + BUENA))])
    assert r.exit_code != 0
    assert "id repetido" in r.output
    assert not conn.sentencias


def test_cli_load_csv_vacio(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    conn = _Conn()
    conn.bd["a"] = ("pib", {"normalizacion": "total"}, "A", None, 1)
    _con_bd(monkeypatch, conn)
    vacio = str(_csv(tmp_path, ""))
    for extra in ([], ["--dry-run"]):
        r = CliRunner().invoke(main, ["destacadas-load", "--path", vacio, *extra])
        assert r.exit_code != 0
        assert "--permitir-vacio" in r.output
    assert "a" in conn.bd and conn.commits == 0
    r = CliRunner().invoke(main, ["destacadas-load", "--path", vacio, "--permitir-vacio"])
    assert r.exit_code == 0, r.output
    assert "1 borradas" in r.output and conn.bd == {}


def test_cli_load_borrado_masivo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    conn = _Conn()
    for id_ in ("a", "b", "c"):
        conn.bd[id_] = ("pib", {"normalizacion": id_}, id_, None, 1)
    _con_bd(monkeypatch, conn)
    ruta = str(_csv(tmp_path, BUENA))
    r = CliRunner().invoke(main, ["destacadas-load", "--path", ruta, "--dry-run"])
    assert r.exit_code != 0
    assert "borraría 3 de las 3" in r.output and "--permitir-borrado" in r.output
    assert set(conn.bd) == {"a", "b", "c"} and conn.commits == 0
    r = CliRunner().invoke(main, ["destacadas-load", "--path", ruta, "--permitir-borrado"])
    assert r.exit_code == 0, r.output
    assert "3 borradas" in r.output and set(conn.bd) == {"x_pc"}


def test_cli_load_sin_migracion(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _con_bd(monkeypatch, _Conn(migrada=False))
    r = CliRunner().invoke(main, ["destacadas-load", "--path", str(_csv(tmp_path, BUENA))])
    assert r.exit_code != 0
    assert "163" in r.output


def test_el_csv_se_lee_con_el_modulo_csv() -> None:
    # Cordura del fichero a mano: ninguna fila con columnas de más (una coma sin comillas).
    with de.CSV_DESTACADAS.open(newline="", encoding="utf-8") as fh:
        assert all(len(fila) == len(de.COLUMNAS) for fila in csv.reader(fh))
