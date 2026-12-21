"""Migración 169 (niveles por ámbito y cartografía, fase 3) y su catálogo (`niveles-load`).

Las guardas estáticas corren siempre (también en el CI sin BD), como las de la 167: leen el SQL
de `db/migrations` y el CSV de `ingest/catalogs`.

* `geo.ubicacion_nivel` con las columnas, la exclusión y los índices del plan; sin FK a
  `geo.entidad` (es derivada y la llena `refrescar_niveles`);
* `geo.nivel_local` pasa a (ámbito, cartografía, profundidad) con recuentos, zoom y nivel del
  dato (FK a `indicadores.nivel_esquema`);
* las cinco funciones del plan y `geo.profundidad_de`, con `EXECUTE` para `app_web`;
* `geo.etiqueta_nivel` sube igual que en la 167 y solo cambia cómo busca la etiqueta; el down
  la devuelve letra a letra;
* la migración no llena nada en una BD grande (lo hace `niveles-refrescar`) ni confirma;
* la gramática de `geo.ubicacion_de` es la de `web/lib/core/peticionGobierno.ts`;
* el CSV trae lo mínimo del plan y cada etiqueta tiene su inglés.

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final; si la BD ya está en la 169, aplican el down dentro de ella. Toman ACCESS
EXCLUSIVE sobre `geo.nivel_local` hasta el ROLLBACK y siembran entidades: úsalas con una BD
desechable (baseline + migraciones), no con la que sirve a la web.

    docker run --rm --network <red> -e DATAMAPS_TEST_DSN=postgresql://datamaps:...@<pg>/<bd> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_niveles_ambito.py
"""

from __future__ import annotations

import csv
import os
import re
import uuid
from pathlib import Path

import pytest
from click.testing import CliRunner

from datamaps_ingest import niveles
from datamaps_ingest import traducciones as tr
from datamaps_ingest.cli import main

# Lo que la app rotula hoy para España (geo.nivel, /api/hierarchy): el catálogo lo repite.
ESPANA_IGN = {
    1: ("Comunidad autónoma", "Comunidades autónomas", "ccaa"),
    2: ("Provincia", "Provincias", "provincia"),
    3: ("Municipio", "Municipios", "municipio"),
    4: ("Sección censal", "Secciones censales", "seccion"),
}
# Los zooms de web/lib/core/zoomNav.ts (provincias desde 5, municipios desde 7,2, secciones
# desde 10).
ZOOM_ESPANA = {2: 5.0, 3: 7.2, 4: 10.0}


def _raiz() -> Path:
    candidatos = [Path("/db"), Path(__file__).resolve().parents[2] / "db"]
    raiz = next((d for d in candidatos if (d / "migrations").is_dir()), None)
    assert raiz is not None, f"no encuentro las migraciones en {candidatos}"
    return raiz


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list((_raiz() / "migrations").glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _sin_comentarios(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", _sin_comentarios(sql)).strip()


def _funcion(sql: str, nombre: str) -> str:
    """El bloque `CREATE [OR REPLACE] FUNCTION <nombre>( … $$;` tal cual está en el fichero."""
    m = re.search(rf"^CREATE (?:OR REPLACE )?FUNCTION {re.escape(nombre)}\(.*?^(?:END )?\$\$;$",
                  sql, re.DOTALL | re.MULTILINE)
    assert m, f"no encuentro {nombre}"
    return m.group(0)


UP = _migracion("169", "up")
DOWN = _migracion("169", "down")


# ── La tabla ──────────────────────────────────────────────────────────────────────────


def test_ubicacion_nivel_tiene_lo_del_plan() -> None:
    plano = _plano(UP)
    tabla = re.search(r"CREATE TABLE geo\.ubicacion_nivel \((.*?)\);", plano).group(1)
    for columna in ("cartografia_id text NOT NULL", "entidad_id bigint NOT NULL",
                    "padre_id bigint", "pais_id bigint", "profundidad smallint NOT NULL",
                    "camino bigint[] NOT NULL", "vigencia daterange NOT NULL"):
        assert columna in tabla, columna
    assert ("EXCLUDE USING gist ( cartografia_id WITH =, entidad_id WITH =, vigencia WITH &&)"
            in tabla)
    # Derivada: sin FK a geo.entidad (comprobaría 1 M filas en cada relleno).
    assert "REFERENCES geo.entidad" not in tabla
    assert "REFERENCES geo.cartografia(id)" in tabla
    for indice in ("ON geo.ubicacion_nivel (cartografia_id, padre_id)",
                   "ON geo.ubicacion_nivel (cartografia_id, pais_id, profundidad)",
                   "ON geo.ubicacion_nivel USING gin (camino)"):
        assert indice in plano, indice


def test_nivel_local_pasa_a_ser_por_cartografia() -> None:
    plano = _plano(UP)
    alter = re.search(r"ALTER TABLE geo\.nivel_local ADD COLUMN cartografia_id.*?;", plano).group(0)
    for columna in ("cartografia_id text REFERENCES geo.cartografia(id)",
                    "ADD COLUMN n_unidades integer", "ADD COLUMN con_frontera boolean",
                    "ADD COLUMN area_km2 double precision", "ADD COLUMN zoom_min real",
                    "ADD COLUMN nivel_dato text REFERENCES indicadores.nivel_esquema(nivel)",
                    "ALTER COLUMN label_sing DROP NOT NULL"):
        assert columna in alter, columna
    assert "ADD PRIMARY KEY (ambito_id, cartografia_id, profundidad_rel)" in plano
    # La cartografía se pone antes de cambiar la clave, y las filas que chocan se funden antes.
    assert (plano.index("SET cartografia_id = geo.cartografia_de_fuente")
            < plano.index("DELETE FROM geo.nivel_local n USING")
            < plano.index("ADD PRIMARY KEY (ambito_id, cartografia_id, profundidad_rel)"))
    # Las altas por fuente (131/144) siguen entrando: el trigger les pone la cartografía.
    assert "BEFORE INSERT ON geo.nivel_local" in plano


def test_las_funciones_del_plan_y_sus_permisos() -> None:
    plano = _plano(UP)
    firmas = {
        "geo.niveles_de": "(bigint, text, date)",
        "geo.hijas_de": "(bigint, text, integer, date)",
        "geo.cartografia_de": "(bigint, text)",
        "geo.ubicacion_de": "(text, date)",
        "geo.profundidad_de": "(bigint, text, date)",
    }
    for nombre, firma in firmas.items():
        assert f"CREATE FUNCTION {nombre}(" in plano, nombre
        assert f"{nombre}{firma}" in plano, f"{nombre}: falta el GRANT"
    assert "CREATE FUNCTION geo.refrescar_niveles(p_cartografia text DEFAULT NULL)" in plano
    grant = re.search(r"GRANT EXECUTE ON FUNCTION (.*?) TO app_web;", plano).group(1)
    assert all(f"{n}{f}" in grant for n, f in firmas.items())
    assert "refrescar_niveles" not in grant  # escribe: es de la ingesta
    assert re.search(r"GRANT SELECT ON geo\.ubicacion_nivel, geo\.v_cartografia_cobertura "
                     r"TO app_web;", plano)
    # Las lecturas no escriben.
    for nombre in ("geo.niveles_de", "geo.hijas_de", "geo.cartografia_de", "geo.ubicacion_de",
                   "geo.profundidad_de"):
        cuerpo = _plano(_funcion(UP, nombre))
        assert " STABLE " in cuerpo, nombre
        assert not re.search(r"\b(INSERT|UPDATE|DELETE)\b", cuerpo), nombre


def test_la_raiz_del_mundo_es_el_esqueleto_sin_padre() -> None:
    """Las raíces: las unidades de las fuentes de profundidad negativa sin padre (un_m49)."""
    refrescar = _plano(_funcion(UP, "geo.refrescar_niveles"))
    assert "f.profundidad_hasta < 0" in refrescar
    assert ("NOT EXISTS (SELECT 1 FROM tmp_un_arista b WHERE b.arriba AND b.hijo_id = a.padre_id)"
            in refrescar)
    # Sin literales de fuente ni de cartografía: el esqueleto sale del catálogo.
    for literal in ("'un_m49'", "'geoboundaries", "'ign_es'", "'natural_earth'"):
        assert literal not in refrescar, literal


def test_etiqueta_nivel_sube_como_en_la_167() -> None:
    vieja = _plano(_funcion(_migracion("167", "up"), "geo.etiqueta_nivel"))
    nueva = _plano(_funcion(UP, "geo.etiqueta_nivel"))
    # La subida (las condiciones del JOIN recursivo) es la misma, letra a letra.
    subida = re.search(r"JOIN geo\.entidad_jerarquia j ON j\.hijo_id = s\.actual.*?s\.prof < 16",
                       vieja).group(0)
    assert subida in nueva
    # Solo cambia dónde se busca la etiqueta: por cartografía y no por fuente.
    assert "nl.fuente_id IN (s.fuente_id, '')" in vieja
    assert "nl.fuente_id" not in nueva
    assert "nl.cartografia_id = ANY (s.cartografias)" in nueva
    assert vieja.split("ORDER BY")[-1] == nueva.split("ORDER BY")[-1]


def test_el_relleno_va_fuera_en_una_bd_grande() -> None:
    plano = _plano(UP)
    bloque = re.search(r"DO \$\$ BEGIN (.*?) END \$\$;", plano).group(1)
    assert "LIMIT 100001" in bloque and "<= 100000" in bloque
    assert "PERFORM geo.refrescar_niveles()" in bloque
    assert plano.count("PERFORM geo.refrescar_niveles") == 1
    for prohibido in ("COMMIT", "VACUUM", "TRUNCATE"):
        assert prohibido not in plano, prohibido
    # Solo se tiran las tablas temporales del relleno.
    tiradas = re.findall(r"DROP TABLE (?:IF EXISTS )?([\w., ]+);", plano)
    assert tiradas and all(t.startswith("tmp_un_") for x in tiradas for t in x.split(", "))


def test_ubicacion_de_tiene_la_gramatica_de_gobierno() -> None:
    """Los mismos patrones que `leerTokenGobierno` (peticionGobierno.ts:21-22, 28-30)."""
    cuerpo = _funcion(UP, "geo.ubicacion_de")
    assert "'^[a-z][a-z0-9_]{0,31}$'" in cuerpo          # NIVEL
    assert "'^[A-Za-z0-9_.:-]{1,64}$'" in cuerpo         # CODIGO (el - al final, sin \)
    assert "'^[0-9]{1,15}$'" in cuerpo                   # id:N
    assert "strpos(x, ':') > 1 AND strpos(x, ':') < length(x)" in cuerpo  # partirNivelCodigo
    # Orden: id, nivel de nivel_esquema (resolver_entidad, como /api/gobierno), esquema.
    plano = _plano(cuerpo)
    assert (plano.index("t.prefijo = 'id'") < plano.index("indicadores.resolver_entidad")
            < plano.index("geo.entidad_por_codigo"))


def test_el_down_lo_deshace() -> None:
    vieja = _funcion(_migracion("167", "up"), "geo.etiqueta_nivel")
    assert vieja in DOWN, "el down tiene que traer la función de la 167 letra a letra"
    plano = _plano(DOWN)
    pasos = [plano.index(_plano(vieja)),
             plano.index("DROP VIEW IF EXISTS geo.v_cartografia_cobertura;"),
             plano.index("DROP FUNCTION IF EXISTS geo.refrescar_niveles(text);"),
             plano.index("DROP TABLE IF EXISTS geo.ubicacion_nivel;"),
             plano.index("DROP TRIGGER IF EXISTS trg_nivel_local_por_fuente"),
             plano.index("ADD PRIMARY KEY (ambito_id, fuente_id, profundidad_rel);"),
             plano.index("DROP FUNCTION IF EXISTS geo.cartografia_de_fuente(text, bigint);")]
    assert pasos == sorted(pasos)
    for objeto in ("geo.hijas_de(bigint, text, integer, date)",
                   "geo.niveles_de(bigint, text, date)", "geo.ubicacion_de(text, date)",
                   "geo.profundidad_de(bigint, text, date)", "geo.cartografia_de(bigint, text)",
                   "geo.v_profundidad_fuente"):
        assert objeto in plano, objeto
    for columna in ("cartografia_id", "n_unidades", "con_frontera", "area_km2", "zoom_min",
                    "nivel_dato"):
        assert f"DROP COLUMN {columna}," in plano or f"DROP COLUMN {columna};" in plano


# ── El catálogo ───────────────────────────────────────────────────────────────────────


def _catalogo() -> dict[tuple[str, str, int], niveles.Nivel]:
    return {(f.ambito, f.cartografia, f.profundidad): f for f in niveles.load_niveles()}


def test_el_csv_trae_lo_minimo_del_plan() -> None:
    cat = _catalogo()
    for prof, (sing, plur, dato) in ESPANA_IGN.items():
        f = cat[("iso_3166_1_alpha3:ESP", "ign_es", prof)]
        assert (f.label_sing, f.label_plur, f.nivel_dato) == (sing, plur, dato)
        assert f.zoom_min == ZOOM_ESPANA.get(prof)
    fra = {p: (cat[("iso_3166_1_alpha3:FRA", "geoboundaries_cgaz", p)].label_sing,
               cat[("iso_3166_1_alpha3:FRA", "geoboundaries_cgaz", p)].label_plur) for p in (1, 2)}
    assert fra == {1: ("Región", "Regiones"), 2: ("Departamento", "Departamentos")}
    assert all(("iso_3166_1_alpha3:USA", "geoboundaries_cgaz", p) in cat for p in (1, 2))
    # El mundo: el esqueleto rotulado y el nivel del dato por defecto de las divisiones.
    assert cat[("un_m49:001", "un_m49", 0)].nivel_dato == "pais"
    assert {cat[("un_m49:001", "geoboundaries_cgaz", p)].nivel_dato for p in range(1, 6)} == {
        f"adm{p}" for p in range(1, 6)}


def test_cada_etiqueta_del_csv_tiene_su_ingles() -> None:
    ingles = {t.clave: t.texto for t in tr.load_traducciones() if t.ambito == "nivel_local"}
    etiquetas = {e for f in niveles.load_niveles() for e in (f.label_sing, f.label_plur) if e}
    # Las genéricas de España de la 081 (fuente '') también salen en la cobertura.
    etiquetas |= {"Mesa electoral", "Mesas electorales"}
    assert etiquetas <= set(ingles), etiquetas - set(ingles)
    assert ingles["Regiones"] == "Regions"
    assert ingles["Comunidad autónoma"] == "Autonomous community"


def test_nivel_local_traduce_solo_lo_del_catalogo() -> None:
    campos, sql = tr.ORIGENES["nivel_local"]
    assert campos == ("etiqueta",)
    assert "n.fuente_id = ''" in sql
    assert "nivel_local" in tr.CLAVE_ES_EL_TEXTO


def _csv(tmp_path: Path, filas: list[str]) -> Path:
    p = tmp_path / "niveles.csv"
    p.write_text(",".join(niveles.COLUMNAS) + "\n" + "\n".join(filas) + "\n", encoding="utf-8")
    return p


@pytest.mark.parametrize(("fila", "error"), [
    ("ESP,ign_es,1,A,As,,", "no es un token"),
    ("iso_3166_1_alpha3:ESP,IGN,1,A,As,,", "no es un id"),
    ("iso_3166_1_alpha3:ESP,ign_es,uno,A,As,,", "no es un entero"),
    ("iso_3166_1_alpha3:ESP,ign_es,1,A,,,", "las dos o ninguna"),
    ("iso_3166_1_alpha3:ESP,ign_es,1,A,As,25,", "fuera de 0-24"),
    ("iso_3166_1_alpha3:ESP,ign_es,1,A,As,x,", "no es un número"),
    ("iso_3166_1_alpha3:ESP,ign_es,1,A,As,,Ccaa", "no es una clave"),
    ("iso_3166_1_alpha3:ESP,ign_es,1,,,,", "no fija nada"),
])
def test_el_csv_rechaza(tmp_path: Path, fila: str, error: str) -> None:
    with pytest.raises(niveles.CatalogoNivelesError, match=error):
        niveles.load_niveles(_csv(tmp_path, [fila]))


def test_el_csv_rechaza_duplicadas_y_otra_cabecera(tmp_path: Path) -> None:
    fila = "iso_3166_1_alpha3:ESP,ign_es,1,A,As,,"
    with pytest.raises(niveles.CatalogoNivelesError, match="duplicada"):
        niveles.load_niveles(_csv(tmp_path, [fila, fila]))
    mala = tmp_path / "mala.csv"
    mala.write_text("ambito,cartografia\n", encoding="utf-8")
    with pytest.raises(niveles.CatalogoNivelesError, match="cabecera"):
        niveles.load_niveles(mala)


def test_el_csv_del_repo_tiene_la_cabecera_y_el_orden() -> None:
    with niveles.CSV_NIVELES.open(encoding="utf-8") as fh:
        assert tuple(next(csv.reader(fh))) == niveles.COLUMNAS


def test_los_comandos_estan_registrados() -> None:
    for comando in ("niveles-load", "niveles-refrescar"):
        r = CliRunner().invoke(main, [comando, "--help"])
        assert r.exit_code == 0, r.output


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            c.execute("SET LOCAL lock_timeout = '2s'")
            yield c
        finally:
            c.rollback()


def _hay_169(conn) -> bool:
    return conn.execute("SELECT to_regclass('geo.ubicacion_nivel') IS NOT NULL").fetchone()[0]


def _forma(conn) -> dict[str, object]:
    return {
        "etiqueta_nivel": conn.execute(
            "SELECT pg_get_functiondef('geo.etiqueta_nivel(bigint, text)'::regprocedure)"
        ).fetchone()[0],
        "columnas": conn.execute(
            "SELECT array_agg(attname || ' ' || format_type(atttypid, atttypmod) || ' '"
            " || attnotnull ORDER BY attnum) FROM pg_attribute"
            " WHERE attrelid = 'geo.nivel_local'::regclass AND attnum > 0 AND NOT attisdropped"
        ).fetchone()[0],
        "restricciones": conn.execute(
            "SELECT array_agg(pg_get_constraintdef(oid) ORDER BY conname) FROM pg_constraint"
            " WHERE conrelid = 'geo.nivel_local'::regclass").fetchone()[0],
        "objetos": conn.execute(
            "SELECT to_regclass('geo.ubicacion_nivel'), to_regclass('geo.v_cartografia_cobertura'),"
            " to_regprocedure('geo.niveles_de(bigint, text, date)')").fetchone(),
    }


@pytest.fixture
def en_168(conn):
    """La BD como antes de la 169 (aplica el down dentro de la transacción si hace falta)."""
    if _hay_169(conn):
        conn.execute(DOWN)
    return conn


def _sin_llenar(conn) -> None:
    """El up sin el bloque DO del final (el de una BD grande: no llena nada)."""
    up, n = re.subn(r"^DO \$\$\n.*?^END \$\$;\n", "", UP, flags=re.DOTALL | re.MULTILINE)
    assert n == 1
    conn.execute(up)


def _entidad(conn, nombre: str, origen: str = "world.admin_area") -> int:
    """Una entidad de prueba; la clase la pone el trigger de la 168 por su origen."""
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, 'territorio')", (ent,))
    return conn.execute(
        "INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)"
        " VALUES (%s, 'territorio', %s, %s, %s) RETURNING id",
        (ent, f"prueba 169 · {nombre}", origen, str(ent))).fetchone()[0]


def _arista(conn, padre: int, hijo: int, fuente: str, vigencia: str = "(,)") -> None:
    conn.execute("INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, fuente_id, vigencia)"
                 " VALUES (%s, %s, %s, %s::daterange)", (padre, hijo, fuente, vigencia))


CARTO = "prueba_169"
DIV, BAJO = "prueba_169_div", "prueba_169_bajo"


def _arbol(conn) -> dict[str, int]:
    """Un país con tres niveles por una fuente (1-2) y uno colgado del país por otra (3-3).

    pais ─ r1 ─ d1 ─ m1, m2          (DIV: r 1, d 2; BAJO: m 3)
         ├ r2 ─ d2                   d2 con la arista partida en dos tramos (mismo padre)
         └ suelto                    (BAJO, colgado del país: profundidad 3, no 1)
    d3 cuelga de r1 y de r2 a la vez (dudosa: gana una).
    m3 solo hasta 2000 bajo d1.
    """
    conn.execute("INSERT INTO geo.cartografia (id, nombre, proveedor, orden)"
                 " VALUES (%s, 'prueba', 'prueba', 999)", (CARTO,))
    conn.execute("INSERT INTO geo.cartografia_fuente VALUES (%s, %s, 1, 2), (%s, %s, 3, 3)",
                 (CARTO, DIV, CARTO, BAJO))
    e = {"pais": _entidad(conn, "país", "world.country")}
    for n in ("r1", "r2", "d1", "d2", "d3", "m1", "m2", "m3", "suelto"):
        e[n] = _entidad(conn, n)
    for padre, hijo in (("pais", "r1"), ("pais", "r2"), ("r1", "d1"), ("r1", "d3"), ("r2", "d3")):
        _arista(conn, e[padre], e[hijo], DIV)
    _arista(conn, e["r2"], e["d2"], DIV, "(,2010-01-01)")
    _arista(conn, e["r2"], e["d2"], DIV, "[2010-01-01,)")
    for padre, hijo in (("d1", "m1"), ("d1", "m2"), ("pais", "suelto")):
        _arista(conn, e[padre], e[hijo], BAJO)
    _arista(conn, e["d1"], e["m3"], BAJO, "(,2000-01-01)")
    return e


def _filas(conn) -> dict[int, tuple]:
    return {r[0]: r[1:] for r in conn.execute(
        "SELECT entidad_id, padre_id, pais_id, profundidad, camino, vigencia::text"
        "  FROM geo.ubicacion_nivel WHERE cartografia_id = %s", (CARTO,)).fetchall()}


@con_bd
def test_bd_up_y_down_dejan_la_forma(en_168) -> None:
    conn = en_168
    antes = _forma(conn)
    filas_antes = conn.execute(
        "SELECT ambito_id, fuente_id, profundidad_rel, label_sing, label_plur"
        "  FROM geo.nivel_local ORDER BY 1, 2, 3").fetchall()
    assert antes["objetos"] == (None, None, None)
    _sin_llenar(conn)
    assert _forma(conn) != antes
    pk = conn.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                      " WHERE conrelid = 'geo.nivel_local'::regclass AND contype = 'p'").fetchone()
    assert pk == ("PRIMARY KEY (ambito_id, cartografia_id, profundidad_rel)",)
    assert conn.execute("SELECT count(*) FROM geo.nivel_local WHERE cartografia_id IS NULL"
                        ).fetchone()[0] == 0
    conn.execute(DOWN)
    assert _forma(conn) == antes
    # Las filas fundidas vuelven (las deriva el down como la 083 y la 144, de world.dataset_unit
    # y de geo.nacion/meta.objeto); si una BD no tiene esas tablas llenas, al menos su etiqueta
    # sigue en otra fila del mismo ámbito y profundidad: no se pierde ninguna.
    despues = conn.execute(
        "SELECT ambito_id, fuente_id, profundidad_rel, label_sing, label_plur"
        "  FROM geo.nivel_local ORDER BY 1, 2, 3").fetchall()
    quedan = {(a, p, s, pl) for a, _f, p, s, pl in despues}
    for a, f, p, s, pl in set(filas_antes) - set(despues):
        assert (a, p, s, pl) in quedan, (a, f, p, s, pl)


@con_bd
def test_bd_refrescar_niveles(en_168) -> None:
    conn = en_168
    _sin_llenar(conn)
    e = _arbol(conn)
    r = conn.execute("SELECT * FROM geo.refrescar_niveles(%s)", (CARTO,)).fetchall()
    assert len(r) == 1 and r[0][0] == CARTO and r[0][5] == 1  # d3: una posición dudosa
    filas = _filas(conn)
    p = e["pais"]
    assert filas[p][:3] == (None, p, 0)
    assert filas[e["r1"]][:4] == (p, p, 1, [p])
    assert filas[e["d1"]][:4] == (e["r1"], p, 2, [p, e["r1"]])
    assert filas[e["m1"]][:4] == (e["d1"], p, 3, [p, e["r1"], e["d1"]])
    # Colgado del país por una fuente que aporta la 3: profundidad 3, padre el país.
    assert filas[e["suelto"]][:4] == (p, p, 3, [p])
    # Dos tramos con el mismo padre: una fila; una arista con fecha: su vigencia.
    assert filas[e["d2"]][4] == "(,)"
    assert filas[e["m3"]][4] == "(,2000-01-01)"
    # Dos padres a la vez: una sola posición (la de camino menor, a igual longitud).
    assert filas[e["d3"]][0] == min(e["r1"], e["r2"])
    # Una cartografía que solo subdivide un país pasa a ser la suya.
    assert conn.execute("SELECT cartografia_id, defecto FROM geo.ambito_cartografia"
                        " WHERE ambito_id = %s", (p,)).fetchall() == [(CARTO, True)]
    # Recuentos en nivel_local, por país y profundidad (lo vigente hoy).
    recuento = dict(((d, n) for d, n in conn.execute(
        "SELECT profundidad_rel, n_unidades FROM geo.nivel_local"
        " WHERE ambito_id = %s AND cartografia_id = %s", (p, CARTO)).fetchall()))
    assert recuento == {1: 2, 2: 3, 3: 3}
    # Por diferencia: una segunda pasada no toca nada; mover una unidad, dos filas.
    assert conn.execute("SELECT altas, bajas FROM geo.refrescar_niveles(%s)", (CARTO,)
                        ).fetchone() == (0, 0)
    conn.execute("UPDATE geo.entidad_jerarquia SET padre_id = %s WHERE hijo_id = %s",
                 (e["d2"], e["m2"]))
    assert conn.execute("SELECT altas, bajas FROM geo.refrescar_niveles(%s)", (CARTO,)
                        ).fetchone() == (1, 1)


@con_bd
def test_bd_lecturas(en_168) -> None:
    conn = en_168
    _sin_llenar(conn)
    e = _arbol(conn)
    conn.execute("SELECT * FROM geo.refrescar_niveles(%s)", (CARTO,))
    p = e["pais"]
    # El país solo admite la suya (la deduce refrescar): pida la que pida.
    assert conn.execute("SELECT geo.cartografia_de(%s, 'geoboundaries_cgaz')", (p,)
                        ).fetchone()[0] == CARTO
    # Y la hereda lo que cuelga de él.
    assert conn.execute("SELECT geo.cartografia_de(%s, 'natural_earth')", (e["d1"],)
                        ).fetchone()[0] == CARTO
    # El mundo: la elegida, o la de defecto.
    assert conn.execute("SELECT geo.cartografia_de(NULL, 'natural_earth'),"
                        " geo.cartografia_de(NULL, 'no_existe')").fetchone() == (
        "natural_earth", "geoboundaries_cgaz")
    conn.execute("INSERT INTO geo.nivel_local (ambito_id, cartografia_id, profundidad_rel,"
                 " label_sing, label_plur, zoom_min, nivel_dato)"
                 " VALUES (%s, %s, 1, 'Región', 'Regiones', NULL, 'adm1')"
                 " ON CONFLICT (ambito_id, cartografia_id, profundidad_rel) DO UPDATE"
                 " SET label_sing = EXCLUDED.label_sing, label_plur = EXCLUDED.label_plur,"
                 " nivel_dato = EXCLUDED.nivel_dato", (p, CARTO))
    niv = conn.execute("SELECT profundidad, label_plur, n_unidades, nivel_dato"
                       "  FROM geo.niveles_de(%s, 'geoboundaries_cgaz')", (p,)).fetchall()
    assert niv == [(1, "Regiones", 2, "adm1"), (2, None, 3, None), (3, None, 3, None)]
    # En una fecha pasada, m3 aún estaba.
    assert conn.execute("SELECT n_unidades FROM geo.niveles_de(%s, NULL, '1999-06-01')"
                        " WHERE profundidad = 3", (p,)).fetchone() == (4,)
    # Bajo una región: la etiqueta, la del país a esa profundidad.
    assert conn.execute("SELECT profundidad, n_unidades FROM geo.niveles_de(%s)", (e["r1"],)
                        ).fetchall() == [(2, 2), (3, 2)]
    # Hijas: por defecto el siguiente nivel; por profundidad, también lo que cuelga suelto.
    hijas = conn.execute("SELECT entidad_id, profundidad, n_hijos FROM geo.hijas_de(%s)",
                         (p,)).fetchall()
    assert {(h[0], h[1]) for h in hijas} == {(e["r1"], 1), (e["r2"], 1)}
    assert dict((h[0], h[2]) for h in hijas)[e["r1"]] == 2
    nivel3 = {h[0] for h in conn.execute("SELECT entidad_id FROM geo.hijas_de(%s, NULL, 3)",
                                         (p,)).fetchall()}
    assert nivel3 == {e["m1"], e["m2"], e["suelto"]}
    assert {h[0] for h in conn.execute("SELECT entidad_id FROM geo.hijas_de(%s, NULL, 3)",
                                       (e["r1"],)).fetchall()} == {e["m1"], e["m2"]}
    assert conn.execute("SELECT count(*) FROM geo.hijas_de(%s, NULL, 1)", (e["r1"],)
                        ).fetchone() == (0,)  # por encima del ámbito: nada


@con_bd
def test_bd_ubicacion_de(en_168) -> None:
    conn = en_168
    _sin_llenar(conn)
    ent = _entidad(conn, "con código", "world.country")
    conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo) VALUES"
                 " (%s, 'prueba_169', 'X-1.a:b'), (%s, 'iso_3166_1_alpha3', 'QZQ')", (ent, ent))

    def de(token: str) -> int | None:
        return conn.execute("SELECT geo.ubicacion_de(%s)", (token,)).fetchone()[0]

    assert de(f"id:{ent}") == ent
    assert de(f" id:{ent} ") == ent
    assert de("prueba_169:X-1.a:b") == ent      # esquema:código, el código con «:»
    assert de("iso_3166_1_alpha3:QZQ") == ent
    assert de("pais:QZQ") == ent                # nivel de nivel_esquema (alpha-3)
    for malo in ("", "id:", ":1", "id", "ID:1", "id:x1", "id:1234567890123456", "pais:Q Z",
                 "pais:" + "Q" * 65, "1pais:QZQ", "no_existe:QZQ", "id:999999999999999"):
        assert de(malo) is None, malo


@con_bd
def test_bd_las_altas_por_fuente_siguen_entrando(en_168) -> None:
    """geo.sincronizar_admin_area (144) da de alta etiquetas con su fuente y sin cartografía."""
    conn = en_168
    _sin_llenar(conn)
    e = _arbol(conn)
    conn.execute("SELECT * FROM geo.refrescar_niveles(%s)", (CARTO,))
    alta = ("INSERT INTO geo.nivel_local (ambito_id, fuente_id, profundidad_rel, label_sing,"
            " label_plur) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING")
    # La fila de recuento de la 2 queda etiquetada; una fuente fuera del catálogo no entra.
    conn.execute(alta, (e["pais"], DIV, 2, "Distrito", "Distritos"))
    conn.execute(alta, (e["pais"], "no_esta_en_el_catalogo", 2, "x", "x"))
    assert conn.execute(
        "SELECT cartografia_id, fuente_id, label_sing, n_unidades FROM geo.nivel_local"
        " WHERE ambito_id = %s AND profundidad_rel = 2", (e["pais"],)).fetchall() == [
        (CARTO, DIV, "Distrito", 3)]
    # Una etiqueta que ya está no se pisa.
    conn.execute(alta, (e["pais"], BAJO, 2, "Otra", "Otras"))
    assert conn.execute("SELECT label_sing FROM geo.nivel_local WHERE ambito_id = %s"
                        " AND profundidad_rel = 2", (e["pais"],)).fetchone() == ("Distrito",)


@con_bd
def test_bd_niveles_load(en_168, tmp_path: Path) -> None:
    conn = en_168
    _sin_llenar(conn)
    e = _arbol(conn)
    conn.execute("INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo)"
                 " VALUES (%s, 'iso_3166_1_alpha3', 'QZQ')", (e["pais"],))
    conn.execute("INSERT INTO indicadores.nivel_esquema (nivel, esquema) VALUES"
                 " ('prueba_169', 'prueba_169') ON CONFLICT DO NOTHING")
    filas = niveles.load_niveles(_csv(tmp_path, [
        f"iso_3166_1_alpha3:QZQ,{CARTO},1,Comarca,Comarcas,6.5,prueba_169",
        f"iso_3166_1_alpha3:QZQ,{CARTO},2,,,,prueba_169",
        f"iso_3166_1_alpha3:QQQ,{CARTO},1,Nada,Nadas,,",
    ]))
    assert niveles.cargar(conn, filas) == {"nuevas": 2, "cambiadas": 0, "iguales": 0,
                                           "sin_ambito": 1}
    assert niveles.cargar(conn, filas)["iguales"] == 2
    assert conn.execute(
        "SELECT profundidad_rel, fuente_id, label_sing, zoom_min, nivel_dato FROM geo.nivel_local"
        " WHERE ambito_id = %s AND cartografia_id = %s ORDER BY 1", (e["pais"], CARTO)
    ).fetchall() == [(1, "", "Comarca", 6.5, "prueba_169"), (2, "", None, None, "prueba_169")]
    # El recuento de refrescar se pone en la misma fila y no la borra.
    conn.execute("SELECT * FROM geo.refrescar_niveles(%s)", (CARTO,))
    assert conn.execute("SELECT label_sing, n_unidades FROM geo.nivel_local WHERE ambito_id = %s"
                        " AND cartografia_id = %s AND profundidad_rel = 1", (e["pais"], CARTO)
                        ).fetchone() == ("Comarca", 2)
    # Una división no es ámbito del catálogo.
    with pytest.raises(niveles.CatalogoNivelesError, match="solo etiqueta países"):
        niveles.cargar(conn, niveles.load_niveles(_csv(tmp_path, [
            f"id:{e['r1']},{CARTO},2,A,As,,"])))


@con_bd
def test_bd_etiqueta_nivel_igual_en_una_muestra(conn) -> None:
    """Con datos de verdad (España, Francia, EE. UU.), la misma etiqueta antes y después.

    Sin lo que traiga niveles-load: si la BD ya está en la 169 con etiquetas del catálogo, el
    down no devuelve el estado de antes (las deja como de su fuente) y no hay con qué comparar."""
    if _hay_169(conn):
        if conn.execute(
                "SELECT count(*) FROM geo.nivel_local n WHERE n.fuente_id = ''"
                " AND n.label_sing IS NOT NULL AND n.cartografia_id IS DISTINCT FROM"
                " (SELECT a.cartografia_id FROM geo.ambito_cartografia a"
                "   WHERE a.ambito_id = n.ambito_id AND a.defecto)").fetchone()[0]:
            pytest.skip("la BD ya está en la 169 con etiquetas de niveles-load")
        conn.execute(DOWN)
    muestra = [r[0] for r in conn.execute(
        """WITH RECURSIVE baja AS (
               SELECT p.id AS pais, p.id AS ent, 0 AS prof, NULL::text AS fuente
                 FROM (SELECT geo.entidad_por_codigo('iso_3166_1_alpha3', c) AS id
                         FROM unnest(ARRAY['ESP', 'FRA', 'USA']) AS c) p
                WHERE p.id IS NOT NULL
               UNION
               SELECT b.pais, j.hijo_id, b.prof + 1, j.fuente_id
                 FROM baja b JOIN geo.entidad_jerarquia j ON j.padre_id = b.ent
                  AND j.tipo = 'contiene'
                WHERE b.prof < 6)
           SELECT DISTINCT ent FROM (
               SELECT ent, row_number() OVER (PARTITION BY pais, prof, fuente
                                              ORDER BY md5(ent::text)) AS n
                 FROM baja) x
            WHERE n <= 3 ORDER BY ent""").fetchall()]
    if len(muestra) < 10:
        pytest.skip("la BD no tiene la jerarquía de España, Francia y EE. UU.")

    def etiquetas() -> dict[int, list[tuple]]:
        return {ent: conn.execute("SELECT * FROM geo.etiqueta_nivel(%s) ORDER BY fuente_id",
                                  (ent,)).fetchall() for ent in muestra}

    antes = etiquetas()
    _sin_llenar(conn)
    assert etiquetas() == antes


@con_bd
def test_bd_permisos_de_app_web(en_168) -> None:
    conn = en_168
    _sin_llenar(conn)
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web')"
                        ).fetchone()[0]:
        pytest.skip("la BD no tiene el rol app_web (148)")
    e = _arbol(conn)
    conn.execute("SELECT * FROM geo.refrescar_niveles(%s)", (CARTO,))
    for tabla in ("geo.ubicacion_nivel", "geo.v_cartografia_cobertura", "geo.nivel_local"):
        assert conn.execute("SELECT has_table_privilege('app_web', %s, 'SELECT')",
                            (tabla,)).fetchone()[0], tabla
    assert not conn.execute("SELECT has_table_privilege('app_web', 'geo.ubicacion_nivel',"
                            " 'INSERT')").fetchone()[0]
    conn.execute("SET LOCAL ROLE app_web")
    try:
        assert conn.execute("SELECT count(*) FROM geo.niveles_de(%s)", (e["pais"],)
                            ).fetchone()[0] == 3
        assert conn.execute("SELECT count(*) FROM geo.hijas_de(%s)", (e["pais"],)
                            ).fetchone()[0] == 2
        assert conn.execute("SELECT geo.ubicacion_de(%s)", (f"id:{e['pais']}",)
                            ).fetchone()[0] == e["pais"]
        assert conn.execute("SELECT count(*) FROM geo.v_cartografia_cobertura"
                            " WHERE cartografia_id = %s", (CARTO,)).fetchone()[0] == 3
    finally:
        conn.execute("RESET ROLE")
