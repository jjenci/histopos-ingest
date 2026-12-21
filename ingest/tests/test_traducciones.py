"""Traducciones del catálogo (159): el CSV, la carga, la cobertura y los comandos."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from datamaps_ingest import traducciones as tr
from datamaps_ingest.cli import main

CABECERA = "ambito,clave,campo,hash_origen,texto\n"
MD5_X = tr.hash_origen("x")


def _csv(tmp_path: Path, cuerpo: str, cabecera: str = CABECERA) -> Path:
    ruta = tmp_path / "t.csv"
    ruta.write_text(cabecera + cuerpo, encoding="utf-8")
    return ruta


# ── El hash ───────────────────────────────────────────────────────────────────────


def test_el_hash_es_el_md5_de_postgres_en_utf8() -> None:
    # Valores leídos de `SELECT md5(...)` en la BD dev: con otra codificación saldrían otros.
    assert tr.hash_origen("Año") == "c55baca5e562cecdd18fb070c0ff8f80"
    assert tr.hash_origen("€ por 1.000 l") == "54195e20a43d8ac2b1564659234b90c8"


# ── El CSV real ───────────────────────────────────────────────────────────────────


def test_el_csv_del_repo_es_valido() -> None:
    filas = tr.load_traducciones()
    assert len(filas) > 1000
    assert {t.ambito for t in filas} == set(tr.ORIGENES)


def test_cada_ambito_trae_todos_sus_campos_en_el_csv() -> None:
    vistos: dict[str, set[str]] = {}
    for t in tr.load_traducciones():
        vistos.setdefault(t.ambito, set()).add(t.campo)
    for ambito, (campos, _sql) in tr.ORIGENES.items():
        assert vistos[ambito] == set(campos), ambito


def test_las_claves_del_csv_tienen_el_formato_del_contrato() -> None:
    claves = {(t.ambito, t.clave) for t in tr.load_traducciones()}
    assert ("indicador", "pib") in claves
    assert ("unidad", "% del PIB") in claves
    assert ("dimension", "moneda") in claves
    assert ("dimension_valor", "moneda/int$") in claves
    assert ("metadato", "Índices y Tasas") in claves
    assert ("nivel", "ccaa") in claves
    assert ("cartografia", "ign_es") in claves
    assert ("hist_vocab", "polity_kind/empire") in claves
    assert ("meta_objeto", "indicador") in claves
    assert ("meta_faceta", "entidad/ficha") in claves
    assert ("meta_tipo_relacion", "belongs_to") in claves
    assert ("eleccion", "generales-2023-07-23") in claves
    assert ("bloque", "izquierda") in claves
    assert ("dataset", "wb_wdi") in claves
    assert ("licencia", "wb_wdi_2026_07") in claves
    assert ("comando", "series-ingest") in claves
    assert ("comando_param", "series-ingest/nult") in claves
    assert ("meta_campo", "municipio/codigo_ine") in claves
    assert ("meta_campo_opcion", "entidad/tipo/territorio") in claves
    assert ("region", "Mundo") in claves


def test_el_mundo_se_traduce_y_las_zonas_de_world_no_se_repiten() -> None:
    """La web nombra una zona del mundo por su nombre en español en el ámbito `region`, que llena
    con `world.subregion` y con estas filas (fase 7, R37: «Mundo» salía sin traducir en /en)."""
    texto = {t.clave: t.texto for t in tr.load_traducciones() if t.ambito == "region"}
    assert texto == {"Mundo": "World"}
    sql = tr.ORIGENES["region"][1]
    assert "k.esquema = 'un_m49'" in sql and "world.subregion" in sql
    assert "region" in tr.CLAVE_ES_EL_TEXTO


def test_lo_que_se_teclea_sigue_literal_en_las_ayudas_de_comandos() -> None:
    # `metodo` es un campo de texto y el código compara el valor: traducirlo lo rompería.
    # Los flags tampoco se traducen: son comandos.
    filas = {(t.ambito, t.clave, t.campo): t.texto for t in tr.load_traducciones()}
    assert filas[("comando_param", "hist-reparto/metodo", "ayuda")].startswith("todos ")
    assert "ggdc_mpd" in filas[("comando_param", "hist-reparto/dataset", "ayuda")]
    assert "--forzar" in filas[("comando", "watch", "descripcion")]
    assert "--sin-cobertura" in filas[("comando", "hist-ohm-sync", "descripcion")]


def test_de_los_comandos_solo_se_traduce_lo_que_la_web_pinta() -> None:
    assert tr.ORIGENES["comando"][0] == ("label", "descripcion")
    assert tr.ORIGENES["comando_param"][0] == ("ayuda",)
    assert "t.activo" in tr.ORIGENES["comando"][1]
    assert "c.activo" in tr.ORIGENES["comando_param"][1]


def test_los_campos_inactivos_se_traducen_y_sus_opciones_no() -> None:
    # `CamposAdmin` lista los inactivos; las opciones solo salen en el formulario, que los quita.
    assert "activo" not in tr.ORIGENES["meta_campo"][1]
    assert "c.activo" in tr.ORIGENES["meta_campo_opcion"][1]


def test_unidades_del_encargo() -> None:
    texto = {t.clave: t.texto for t in tr.load_traducciones() if t.ambito == "unidad"}
    assert texto["% del PIB"] == "% of GDP"
    assert texto["US$ por tonelada métrica"] == "US$ per metric ton"
    assert texto["hijos por mujer"] == "children per woman"
    assert texto["M US$ constantes (escala SIPRI 2022)"] == "constant US$ M (SIPRI 2022 scale)"
    assert texto["índice 2016=100"] == "index 2016=100"
    assert texto["€"] == "€"
    assert texto["por 1.000 hab."] == "per 1,000 inhab."


def test_nada_queda_en_espanol_por_descuido() -> None:
    # Palabras que no existen en inglés. Los nombres propios y citas legítimos (Banco de
    # España, Ministerio de Hacienda, Central de Información, Orden FOM…) no llevan estas.
    resto = re.compile(r"\b(?:ano|anos|anio|anios|año|años|poblacion|también|según|segun|sobre|"
                       r"entre|desde|hasta|para|por|los|las|del|una|que|con|sin)\b", re.IGNORECASE)
    malas = []
    for t in tr.load_traducciones():
        # «Total nacional» es la cita de una columna; el ministerio, un nombre propio con «del».
        limpio = t.texto.replace("Total nacional", "").replace("Ministerio del Interior", "")
        # Los códigos entre comillas invertidas y los identificadores no son prosa.
        limpio = re.sub(r"`[^`]*`|\b\w+_\w+\b|--[\w-]+", "", limpio)
        if resto.search(limpio):
            malas.append((t.ambito, t.clave, t.campo, t.texto))
    assert not malas, malas


def test_los_nombres_propios_de_dataset_no_estan_en_el_csv() -> None:
    assert not [t for t in tr.load_traducciones()
                if t.ambito == "dataset" and t.campo == "nombre"
                and t.clave in tr.DATASET_NOMBRE_PROPIO]


# ── Validación del CSV ────────────────────────────────────────────────────────────


def test_carga_una_fila_buena(tmp_path: Path) -> None:
    ruta = _csv(tmp_path, f"indicador,pib,nombre,{MD5_X},GDP\n")
    assert tr.load_traducciones(ruta) == [tr.Traduccion("indicador", "pib", "nombre", MD5_X, "GDP")]


def test_conserva_comas_y_saltos_de_linea(tmp_path: Path) -> None:
    ruta = _csv(tmp_path, f'indicador,pib,descripcion,{MD5_X},"a, b\nc"\n')
    assert tr.load_traducciones(ruta)[0].texto == "a, b\nc"


@pytest.mark.parametrize(
    ("cuerpo", "error"),
    [
        (f"inventado,pib,nombre,{MD5_X},GDP\n", "ámbito desconocido"),
        (f"indicador,pib,inventado,{MD5_X},GDP\n", "campo desconocido"),
        (f"indicador,,nombre,{MD5_X},GDP\n", "clave vacía"),
        (f"indicador,pib,nombre,{MD5_X},   \n", "texto vacío"),
        ("indicador,pib,nombre,nohash,GDP\n", "no es un md5"),
        (f"indicador,pib,nombre,{MD5_X},GDP\nindicador,pib,nombre,{MD5_X},GDP\n", "duplicada"),
        (f"unidad,euros,etiqueta,{MD5_X},euros\n", "no es el md5 de la clave"),
        (f"dataset,wb_wdi,nombre,{MD5_X},WDI\n", "DATASET_NOMBRE_PROPIO"),
    ],
)
def test_filas_rechazadas(tmp_path: Path, cuerpo: str, error: str) -> None:
    with pytest.raises(tr.CatalogoTraduccionError, match=error):
        tr.load_traducciones(_csv(tmp_path, cuerpo))


def test_cabecera_equivocada(tmp_path: Path) -> None:
    with pytest.raises(tr.CatalogoTraduccionError, match="cabecera"):
        tr.load_traducciones(_csv(tmp_path, "", cabecera="ambito,clave,texto\n"))


# ── Cobertura ─────────────────────────────────────────────────────────────────────


def test_comparar_distingue_los_cuatro_casos() -> None:
    origen = [
        ("indicador", "pib", "nombre", "PIB"),               # al día
        ("indicador", "pib", "descripcion", "Producto"),     # falta
        ("indicador", "ipc", "nombre", "IPC renombrado"),    # obsoleta
    ]
    traducidas = [
        ("indicador", "pib", "nombre", tr.hash_origen("PIB")),
        ("indicador", "ipc", "nombre", tr.hash_origen("IPC")),
        ("indicador", "borrado", "nombre", tr.hash_origen("x")),  # huérfana
    ]
    c = tr.comparar(origen, traducidas)["indicador"]
    assert (c.total, c.al_dia) == (3, 1)
    assert c.faltan == [("pib", "descripcion", "Producto")]
    assert c.obsoletas == [("ipc", "nombre", "IPC renombrado")]
    assert c.huerfanas == [("borrado", "nombre")]


def test_comparar_lista_todos_los_ambitos_aunque_esten_vacios() -> None:
    assert set(tr.comparar([], [])) == set(tr.ORIGENES)


def test_comparar_salta_los_nombres_propios_de_dataset() -> None:
    c = tr.comparar([("dataset", "wb_wdi", "nombre", "World Development Indicators"),
                     ("dataset", "nuevo", "nombre", "Un dataset nuevo")], [])["dataset"]
    assert c.total == 1
    assert c.faltan == [("nuevo", "nombre", "Un dataset nuevo")]


def test_una_unidad_renombrada_sale_como_falta_y_huerfana() -> None:
    c = tr.comparar([("unidad", "euros nuevos", "etiqueta", "euros nuevos")],
                    [("unidad", "euros", "etiqueta", tr.hash_origen("euros"))])["unidad"]
    assert c.faltan == [("euros nuevos", "etiqueta", "euros nuevos")]
    assert c.huerfanas == [("euros", "etiqueta")]
    assert not c.obsoletas


def test_los_origenes_declaran_solo_columnas_de_su_lista_de_campos() -> None:
    for ambito, (campos, sql) in tr.ORIGENES.items():
        for campo in re.findall(r"\('([a-z_]+)', t\.", sql):
            assert campo in campos, (ambito, campo)


# ── La migración ──────────────────────────────────────────────────────────────────


def _migracion(sufijo: str) -> str:
    candidatos = [Path("/db/migrations"), Path(__file__).resolve().parents[2] / "db/migrations"]
    directorio = next(d for d in candidatos if d.is_dir())
    rutas = list(directorio.glob(f"*_traduccion_catalogo.{sufijo}.sql"))
    assert len(rutas) == 1
    return rutas[0].read_text(encoding="utf-8")


def test_la_migracion_acepta_los_idiomas_del_modulo_y_la_lee_la_web() -> None:
    sql = _migracion("up")
    assert all(f"'{i}'" in sql for i in tr.IDIOMAS)
    assert "PRIMARY KEY (ambito, clave, campo, idioma)" in sql
    assert re.search(r"GRANT\s+SELECT\s+ON\s+meta\.traduccion\s+TO\s+app_web", sql)
    assert "DROP TABLE meta.traduccion" in _migracion("down")


# ── La carga y los comandos, con la BD doblada ────────────────────────────────────


class _Cursor:
    """Basta para `cargar`: recuerda filas por PK y responde como el ON CONFLICT real."""

    def __init__(self, bd: dict, migrada: bool = True) -> None:
        self.bd = bd
        self.migrada = migrada
        self._resultado: tuple | None = None
        self.filas: list[tuple] = []

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, sql: str, args: tuple = ()) -> None:
        if "to_regclass" in sql:
            self._resultado = ("meta.traduccion" if self.migrada else None,)
        elif "INSERT INTO meta.traduccion" in sql:
            ambito, clave, campo, idioma, texto, h = args
            pk = (ambito, clave, campo, idioma)
            previo = self.bd.get(pk)
            self.bd[pk] = (texto, h)
            if previo is None:
                self._resultado = (True,)
            elif previo == (texto, h):
                self._resultado = None
            else:
                self._resultado = (False,)
        elif "FROM meta.traduccion" in sql:
            self.filas = [(a, c, k, v[1]) for (a, c, k, i), v in self.bd.items() if i == args[0]]
        else:
            self.filas = []

    def fetchone(self) -> tuple | None:
        return self._resultado

    def fetchall(self) -> list[tuple]:
        return self.filas


class _Conn:
    def __init__(self, bd: dict | None = None, migrada: bool = True) -> None:
        self.bd = bd if bd is not None else {}
        self.migrada = migrada
        self.commits = 0
        self.rollbacks = 0

    def cursor(self) -> _Cursor:
        return _Cursor(self.bd, self.migrada)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *_: object) -> None:
        return None


FILA = tr.Traduccion("indicador", "pib", "nombre", MD5_X, "GDP")


def test_cargar_es_idempotente() -> None:
    conn = _Conn()
    assert tr.cargar(conn, [FILA]) == {"nuevas": 1, "cambiadas": 0, "iguales": 0}
    assert tr.cargar(conn, [FILA]) == {"nuevas": 0, "cambiadas": 0, "iguales": 1}
    otra = tr.Traduccion("indicador", "pib", "nombre", MD5_X, "Gross domestic product")
    assert tr.cargar(conn, [otra]) == {"nuevas": 0, "cambiadas": 1, "iguales": 0}
    assert conn.bd[("indicador", "pib", "nombre", "en")] == ("Gross domestic product", MD5_X)


def test_cargar_sin_la_migracion_lo_dice() -> None:
    with pytest.raises(tr.SinMigracionError, match="159"):
        tr.cargar(_Conn(migrada=False), [FILA])


def _con_bd(monkeypatch: pytest.MonkeyPatch, conn: _Conn) -> None:
    monkeypatch.setattr("datamaps_ingest.cli.connection", lambda **_: conn)


def test_cli_load_confirma(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    conn = _Conn()
    _con_bd(monkeypatch, conn)
    ruta = _csv(tmp_path, f"indicador,pib,nombre,{MD5_X},GDP\n")
    r = CliRunner().invoke(main, ["traduccion-load", "--path", str(ruta)])
    assert r.exit_code == 0, r.output
    assert "1 nuevas" in r.output
    assert (conn.commits, conn.rollbacks) == (1, 0)


def test_cli_load_dry_run_deshace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    conn = _Conn()
    _con_bd(monkeypatch, conn)
    ruta = _csv(tmp_path, f"indicador,pib,nombre,{MD5_X},GDP\n")
    r = CliRunner().invoke(main, ["traduccion-load", "--path", str(ruta), "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "SIMULACRO" in r.output
    assert (conn.commits, conn.rollbacks) == (0, 1)


def test_cli_load_csv_roto_no_toca_la_bd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    conn = _Conn()
    _con_bd(monkeypatch, conn)
    r = CliRunner().invoke(main, ["traduccion-load", "--path",
                                  str(_csv(tmp_path, f"inventado,x,y,{MD5_X},z\n"))])
    assert r.exit_code != 0
    assert "ámbito desconocido" in r.output
    assert not conn.bd


def _cobertura_falsa(monkeypatch: pytest.MonkeyPatch, informe: dict) -> None:
    _con_bd(monkeypatch, _Conn())
    monkeypatch.setattr(tr, "cobertura", lambda _conn, _idioma="en": informe)


def test_cli_cobertura_al_dia_sale_0_tambien_en_estricto(monkeypatch: pytest.MonkeyPatch) -> None:
    _cobertura_falsa(monkeypatch, tr.comparar(
        [("bloque", "izquierda", "label", "Izquierda")],
        [("bloque", "izquierda", "label", tr.hash_origen("Izquierda"))]))
    r = CliRunner().invoke(main, ["traduccion-cobertura", "--estricto"])
    assert r.exit_code == 0, r.output
    assert "bloque" in r.output


def test_cli_cobertura_sin_estricto_no_falla(monkeypatch: pytest.MonkeyPatch) -> None:
    _cobertura_falsa(monkeypatch, tr.comparar([("bloque", "izquierda", "label", "Izquierda")], []))
    assert CliRunner().invoke(main, ["traduccion-cobertura"]).exit_code == 0


def test_cli_cobertura_estricto_falla_si_falta_u_obsoleta(monkeypatch: pytest.MonkeyPatch) -> None:
    _cobertura_falsa(monkeypatch, tr.comparar([("bloque", "izquierda", "label", "Izquierda")], []))
    assert CliRunner().invoke(main, ["traduccion-cobertura", "--estricto"]).exit_code == 1
    _cobertura_falsa(monkeypatch, tr.comparar(
        [("bloque", "izquierda", "label", "Izquierda")],
        [("bloque", "izquierda", "label", tr.hash_origen("Otra"))]))
    assert CliRunner().invoke(main, ["traduccion-cobertura", "--estricto"]).exit_code == 1


def test_cli_cobertura_estricto_tolera_huerfanas(monkeypatch: pytest.MonkeyPatch) -> None:
    _cobertura_falsa(monkeypatch, tr.comparar(
        [], [("bloque", "borrado", "label", tr.hash_origen("x"))]))
    r = CliRunner().invoke(main, ["traduccion-cobertura", "--estricto", "--detalle"])
    assert r.exit_code == 0, r.output
    assert "HUÉRFANA\tbloque\tborrado\tlabel" in r.output


def test_cli_cobertura_detalle_da_el_md5_para_el_csv(monkeypatch: pytest.MonkeyPatch) -> None:
    _cobertura_falsa(monkeypatch, tr.comparar([("bloque", "izquierda", "label", "Izquierda")], []))
    r = CliRunner().invoke(main, ["traduccion-cobertura", "--detalle"])
    assert f"FALTA\tbloque\tizquierda\tlabel\t{tr.hash_origen('Izquierda')}\tIzquierda" in r.output


def test_cli_cobertura_por_ambito(monkeypatch: pytest.MonkeyPatch) -> None:
    _cobertura_falsa(monkeypatch, tr.comparar([("bloque", "izquierda", "label", "Izquierda")], []))
    r = CliRunner().invoke(main, ["traduccion-cobertura", "--ambito", "unidad", "--estricto"])
    assert r.exit_code == 0, r.output
    assert "bloque" not in r.output


def test_cli_cobertura_sin_migracion(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_bd(monkeypatch, _Conn(migrada=False))
    r = CliRunner().invoke(main, ["traduccion-cobertura"])
    assert r.exit_code != 0
    assert "159" in r.output
