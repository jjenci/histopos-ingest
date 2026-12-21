"""Migración 168 (clase de entidad, fase 3) y su relleno por lotes (`entidad-clase`).

Las guardas estáticas corren siempre (también en el CI sin BD): leen el SQL de
`db/migrations`.

* el up crea `geo.clase_entidad` con las nueve clases del plan y `geo.entidad.clase` con FK y
  `CHECK (clase IS NOT NULL)`, las dos NOT VALID;
* `geo.clase_por_origen` da a cada pareja (origen_modelo, tipo) de la BD del PC la clase de la
  tabla de la cabecera, es total para los tres tipos y solo devuelve clases del vocabulario
  (un evaluador mínimo del CASE, sin BD);
* el up no recorre una tabla grande: ADD COLUMN sin defecto, trigger, restricciones NOT VALID
  y solo rellena y valida en línea si caben en un lote (el de `entidad_clase.LOTE`); nada de
  COMMIT ni VACUUM dentro (el ensayo con BEGIN … ROLLBACK no confirma nada);
* el trigger salta con INSERT y con UPDATE; `app_web` lee el vocabulario; el down lo deshace;
* `rellenar_clase` hace un COMMIT (y un VACUUM, si se pide) por lote y valida al final
  (con una conexión doblada).

Las pruebas con BD se saltan sin `DATAMAPS_TEST_DSN`. Cada una va en UNA transacción que se
revierte al final; si la BD ya está en la 168, aplican el down dentro de ella. El up toma
ACCESS EXCLUSIVE sobre geo.entidad hasta el ROLLBACK y, con menos de un lote de filas, las
reescribe: úsalas con una BD desechable (baseline + migraciones), nunca con la que sirve a la
web.

    docker run --rm --network container:datamaps-db \\
        -e DATAMAPS_TEST_DSN=postgresql://datamaps@127.0.0.1:5432/<bd desechable> \\
        -v $WT/ingest:/app -v $WT/db:/db:ro -w /app datamaps-ingest:latest \\
        python -m pytest -q tests/test_clase_entidad.py
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import pytest

from datamaps_ingest import entidad_clase

CLASES = ["mundo", "region_estadistica", "pais", "division", "unidad_estadistica",
          "circunscripcion", "mesa", "asentamiento", "polity"]
TIPOS = ("territorio", "asentamiento", "agrupacion")

# Las 17 parejas distintas de la BD del PC (2026-11-10) y las dos que crea el código sin filas
# hoy, con la clase que les toca (la tabla de la cabecera de la 168).
PAREJAS = {
    ("world.admin_area", "territorio"): "division",
    ("geo.municipio", "territorio"): "division",
    ("geo.provincia", "territorio"): "division",
    ("geo.comunidad_autonoma", "territorio"): "division",
    ("indicadores.observacion", "territorio"): "division",
    ("geo.seccion_censal", "territorio"): "unidad_estadistica",
    ("geo.mesa_electoral", "territorio"): "mesa",
    ("world.country", "territorio"): "pais",
    ("world.subregion", "agrupacion"): "region_estadistica",
    ("world.region", "agrupacion"): "region_estadistica",
    ("indicadores.nivel_mundo", "territorio"): "mundo",
    ("hist.polity", "territorio"): "polity",
    ("hist.polity", "agrupacion"): "polity",
    ("geo.entidad_poblacion", "asentamiento"): "asentamiento",
    ("wikidata_asentamientos", "asentamiento"): "asentamiento",
    ("ohm_openhistoricalmap", "asentamiento"): "asentamiento",
    ("pleiades_places", "asentamiento"): "asentamiento",
    ("elections.circunscripcion", "territorio"): "circunscripcion",
    ("geo.nacion", "territorio"): "pais",
}
# Sin origen conocido (la gestión de territorios, un origen nuevo): decide el tipo.
POR_TIPO = {"territorio": "division", "asentamiento": "asentamiento",
            "agrupacion": "region_estadistica"}


def _raiz() -> Path:
    candidatos = [Path("/db"), Path(__file__).resolve().parents[2] / "db"]
    raiz = next((d for d in candidatos if (d / "migrations").is_dir()), None)
    assert raiz is not None, f"no encuentro las migraciones en {candidatos}"
    return raiz


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list((_raiz() / "migrations").glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _plano(sql: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", sql)).strip()


def _sentencias(sql: str) -> list[str]:
    """Las sentencias, sin comentarios y en una línea: parte por `;` fuera de '…' y $$…$$."""
    plano, trozos, inicio, i = _plano(sql), [], 0, 0
    while i < len(plano):
        if plano[i] == "'":
            i = re.compile(r"'(?:[^']|'')*'").match(plano, i).end()
            continue
        if m := re.compile(r"\$[A-Za-z_]*\$").match(plano, i):
            i = plano.index(m.group(0), m.end()) + len(m.group(0))
            continue
        if plano[i] == ";":
            trozos.append(plano[inicio: i + 1].strip())
            inicio = i + 1
        i += 1
    return trozos


def _sentencia(sql: str, inicio: str) -> str:
    encontradas = [s for s in _sentencias(sql) if s.startswith(inicio)]
    assert len(encontradas) == 1, f"esperaba una sentencia {inicio!r}, hay {len(encontradas)}"
    return encontradas[0]


def _indice(sentencias: list[str], inicio: str) -> int:
    posiciones = [i for i, s in enumerate(sentencias) if s.startswith(inicio)]
    assert len(posiciones) == 1, f"esperaba una sentencia {inicio!r}, hay {len(posiciones)}"
    return posiciones[0]


def _vocabulario() -> list[tuple[str, str, int]]:
    insercion = _sentencia(_migracion("168", "up"), "INSERT INTO geo.clase_entidad ")
    return [(c, n, int(o)) for c, n, o in
            re.findall(r"\('([a-z_]+)', '([^']+)', (\d+)\)", insercion)]


def _ramas() -> list[tuple[str, tuple[str, ...], str]]:
    """Las ramas del CASE de geo.clase_por_origen: (parámetro, valores, clase), en orden."""
    funcion = _sentencia(_migracion("168", "up"), "CREATE FUNCTION geo.clase_por_origen(")
    cuerpo = funcion[funcion.index("CASE") + 4: funcion.rindex("END")]
    ramas = []
    for cond, clase in re.findall(r"WHEN (.+?) THEN '([a-z_]+)'", cuerpo):
        if m := re.fullmatch(r"p_(origen|tipo) = '([^']+)'", cond):
            ramas.append((m.group(1), (m.group(2),), clase))
        elif m := re.fullmatch(r"p_(origen|tipo) IN \((.+)\)", cond):
            ramas.append((m.group(1), tuple(re.findall(r"'([^']+)'", m.group(2))), clase))
        else:
            pytest.fail(f"rama que el evaluador no entiende: {cond}")
    assert ramas and "ELSE" not in cuerpo
    return ramas


def _clase(origen: str | None, tipo: str) -> str | None:
    """Evalúa el CASE como lo haría Postgres (`NULL = 'x'` no es cierto)."""
    for parametro, valores, clase in _ramas():
        valor = origen if parametro == "origen" else tipo
        if valor is not None and valor in valores:
            return clase
    return None


def _en_linea() -> str:
    """El bloque DO que rellena y valida en la propia migración si la tabla cabe en un lote."""
    return _sentencia(_migracion("168", "up"), "DO $$")


# ── Guardas estáticas: el vocabulario y la correspondencia ────────────────────────────


def test_el_vocabulario_son_las_clases_del_plan_en_orden() -> None:
    vocabulario = _vocabulario()
    assert [c for c, _, _ in sorted(vocabulario, key=lambda f: f[2])] == CLASES
    assert len({o for _, _, o in vocabulario}) == len(CLASES)
    assert all(n.strip() for _, n, _ in vocabulario)
    tabla = _sentencia(_migracion("168", "up"), "CREATE TABLE geo.clase_entidad (")
    for columna in ("clase text PRIMARY KEY CHECK (clase ~ '^[a-z_]+$')",
                    "nombre text NOT NULL", "orden smallint NOT NULL UNIQUE"):
        assert columna in tabla, columna


def test_cada_pareja_tiene_la_clase_de_la_tabla() -> None:
    for (origen, tipo), clase in PAREJAS.items():
        assert _clase(origen, tipo) == clase, (origen, tipo)


def test_la_tabla_de_la_cabecera_es_la_del_test() -> None:
    cabecera = _migracion("168", "up").split("\n-- ── 1.")[0]
    filas = re.findall(r"^--\s+([a-z_.]+) · ([a-z]+)\s+[\d.]+\s+([a-z_]+)", cabecera, re.M)
    assert len(filas) == 17
    assert {(o, t): c for o, t, c in filas}.items() <= PAREJAS.items()


def test_sin_origen_conocido_decide_el_tipo() -> None:
    for tipo, clase in POR_TIPO.items():
        assert _clase(None, tipo) == clase, tipo
        assert _clase("origen_nuevo", tipo) == clase, tipo
    # Un asentamiento lo es venga de donde venga (cada fuente de lugares es un origen).
    assert all(_clase(o, "asentamiento") == "asentamiento" for o, _ in PAREJAS)


def test_solo_devuelve_clases_del_vocabulario() -> None:
    vocabulario = {c for c, _, _ in _vocabulario()}
    assert {clase for _, _, clase in _ramas()} <= vocabulario
    assert set(PAREJAS.values()) | set(POR_TIPO.values()) == vocabulario


def test_la_funcion_es_inmutable() -> None:
    funcion = _sentencia(_migracion("168", "up"), "CREATE FUNCTION geo.clase_por_origen(")
    assert funcion.startswith(
        "CREATE FUNCTION geo.clase_por_origen(p_origen text, p_tipo text) RETURNS text "
        "LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$")


def test_el_origen_de_las_circunscripciones_es_el_del_cargador() -> None:
    from datamaps_ingest import elecciones_load

    assert _clase(elecciones_load.ORIGEN_CIRCUNSCRIPCION, "territorio") == "circunscripcion"


# ── Guardas estáticas: la columna, el orden y el trigger ─────────────────────────────


def test_la_columna_sin_defecto_y_sus_restricciones_sin_validar() -> None:
    up = _plano(_migracion("168", "up"))
    assert "ALTER TABLE geo.entidad ADD COLUMN clase text;" in up
    assert ("ALTER TABLE geo.entidad ADD CONSTRAINT entidad_clase_fkey FOREIGN KEY (clase) "
            "REFERENCES geo.clase_entidad (clase) NOT VALID;") in up
    assert ("ALTER TABLE geo.entidad ADD CONSTRAINT entidad_clase_no_nula "
            "CHECK (clase IS NOT NULL) NOT VALID;") in up
    assert set(entidad_clase.RESTRICCIONES) == {"entidad_clase_fkey", "entidad_clase_no_nula"}


def test_el_up_no_recorre_una_tabla_grande() -> None:
    sentencias = _sentencias(_migracion("168", "up"))
    # Fuera del bloque DO, nada que lea o reescriba geo.entidad.
    for s in sentencias:
        if not s.startswith("DO $$"):
            assert not re.match(r"(UPDATE|DELETE|INSERT INTO geo\.entidad )", s), s
            assert "VALIDATE" not in s, s
    # El DO solo rellena y valida si las filas sin clase caben en un lote (el del comando).
    bloque = _en_linea()
    lote = entidad_clase.LOTE
    assert (f"IF (SELECT count(*) FROM (SELECT 1 FROM geo.entidad WHERE clase IS NULL "
            f"LIMIT {lote + 1}) x) <= {lote} THEN") in bloque
    assert ("UPDATE geo.entidad SET clase = geo.clase_por_origen(origen_modelo, tipo) "
            "WHERE clase IS NULL;") in bloque
    for nombre in entidad_clase.RESTRICCIONES:
        assert f"ALTER TABLE geo.entidad VALIDATE CONSTRAINT {nombre};" in bloque


def test_el_orden_de_las_sentencias() -> None:
    s = _sentencias(_migracion("168", "up"))
    # Lo que no toca geo.entidad, antes de su ACCESS EXCLUSIVE (el ADD COLUMN).
    columna = _indice(s, "ALTER TABLE geo.entidad ADD COLUMN clase")
    assert not [x for x in s[:columna] if re.match(
        r"(ALTER TABLE|UPDATE|DELETE FROM|INSERT INTO|LOCK|COMMENT ON COLUMN) geo\.entidad\b"
        r"|CREATE TRIGGER|DO ", x)]
    pasos = [_indice(s, "CREATE TABLE geo.clase_entidad"),
             _indice(s, "CREATE FUNCTION geo.clase_por_origen("),
             _indice(s, "CREATE FUNCTION geo.entidad_rellenar_clase("),
             _indice(s, "GRANT SELECT ON geo.clase_entidad TO app_web"),
             columna,
             _indice(s, "CREATE TRIGGER trg_entidad_clase"),
             _indice(s, "ALTER TABLE geo.entidad ADD CONSTRAINT entidad_clase_fkey"),
             _indice(s, "ALTER TABLE geo.entidad ADD CONSTRAINT entidad_clase_no_nula"),
             _indice(s, "DO $$")]
    assert pasos == sorted(pasos)


def test_nada_que_confirme_ni_vacie_dentro() -> None:
    # golang-migrate manda el fichero en un mensaje (una transacción implícita); un COMMIT
    # dentro confirmaría el ensayo `BEGIN; up; ROLLBACK;` y VACUUM no puede ir en transacción.
    for sentencia in _sentencias(_migracion("168", "up")):
        assert not re.match(r"(BEGIN|COMMIT|ROLLBACK|START|END|VACUUM|ANALYZE|CALL)\b",
                            sentencia), sentencia
    assert not re.search(r"\b(COMMIT|ROLLBACK)\b", _en_linea())


def test_el_trigger_rellena_en_el_alta_y_en_toda_fila_tocada() -> None:
    up = _plano(_migracion("168", "up"))
    assert ("CREATE TRIGGER trg_entidad_clase BEFORE INSERT OR UPDATE ON geo.entidad "
            "FOR EACH ROW EXECUTE FUNCTION geo.entidad_rellenar_clase();") in up
    funcion = _sentencia(_migracion("168", "up"), "CREATE FUNCTION geo.entidad_rellenar_clase(")
    assert "IF NEW.clase IS NULL OR (TG_OP = 'UPDATE'" in funcion
    assert "NEW.clase IS NOT DISTINCT FROM OLD.clase" in funcion
    assert "NEW.clase := geo.clase_por_origen(NEW.origen_modelo, NEW.tipo);" in funcion


def test_app_web_lee_el_vocabulario() -> None:
    assert "GRANT SELECT ON geo.clase_entidad TO app_web;" in _plano(_migracion("168", "up"))


def test_el_down_lo_deshace_en_orden() -> None:
    plano = _plano(_migracion("168", "down"))
    tabla = "ALTER TABLE geo.entidad DROP"
    pasos = [plano.index("DROP TRIGGER IF EXISTS trg_entidad_clase ON geo.entidad;"),
             plano.index("DROP FUNCTION IF EXISTS geo.entidad_rellenar_clase();"),
             plano.index(f"{tabla} CONSTRAINT IF EXISTS entidad_clase_no_nula;"),
             plano.index(f"{tabla} CONSTRAINT IF EXISTS entidad_clase_fkey;"),
             plano.index(f"{tabla} COLUMN IF EXISTS clase;"),
             plano.index("DROP FUNCTION IF EXISTS geo.clase_por_origen(text, text);"),
             plano.index("DROP TABLE IF EXISTS geo.clase_entidad;")]
    assert pasos == sorted(pasos)


# ── El relleno por lotes, con una conexión doblada ──────────────────────────────────


class _Cursor:
    def __init__(self, conn: _Conexion) -> None:
        self.conn = conn
        self.rowcount = 0
        self._fila: tuple | None = None

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        plano = " ".join(sql.split())
        self.conn.registro.append(("sql", plano, params))
        if plano.startswith("SELECT EXISTS"):
            self._fila = (self.conn.columna,)
        elif plano.startswith("SELECT min(id)"):
            self._fila = self.conn.rango
        elif plano.startswith("UPDATE geo.entidad"):
            desde, hasta = params
            self.rowcount = sum(1 for i in self.conn.nulas if desde <= i < hasta)
            self.conn.nulas = [i for i in self.conn.nulas if not desde <= i < hasta]
        elif plano.startswith("SELECT NOT convalidated"):
            self._fila = (params[0] not in self.conn.validadas,)
        elif plano.startswith("ALTER TABLE geo.entidad VALIDATE CONSTRAINT"):
            self.conn.validadas.add(plano.rsplit(" ", 1)[1])

    def fetchone(self) -> tuple | None:
        return self._fila


class _Conexion:
    def __init__(self, nulas: list[int], *, columna: bool = True) -> None:
        self.nulas = nulas
        self.rango = (min(nulas), max(nulas)) if nulas else (None, None)
        self.columna = columna
        self.validadas: set[str] = set()
        self.registro: list[tuple] = []
        self.autocommit = False

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        self.registro.append(("commit",))

    def execute(self, sql: str) -> None:
        self.registro.append(("autocommit" if self.autocommit else "en transacción", sql))


def test_rellenar_por_lotes_con_commit_y_vacuum() -> None:
    conn = _Conexion([3, 4, 10, 11, 12, 25])
    avisos: list[str] = []
    c = entidad_clase.rellenar_clase(conn, lote=10, vacuum=True, progreso=avisos.append)
    assert c == {"filas": 6, "lotes": 3, "validadas": 2}
    assert conn.nulas == []
    assert conn.validadas == set(entidad_clase.RESTRICCIONES)
    lotes = [r[2] for r in conn.registro if r[0] == "sql" and r[1].startswith("UPDATE")]
    assert lotes == [(3, 13), (13, 23), (23, 33)]
    # Tras cada UPDATE, su COMMIT y su VACUUM fuera de transacción; el VALIDATE, al final.
    pasos = [r[0] if r[0] != "sql" else r[1].split()[0] for r in conn.registro]
    assert pasos == ["SELECT", "SELECT", "commit",
                     "UPDATE", "commit", "autocommit",
                     "UPDATE", "commit", "autocommit",
                     "UPDATE", "commit", "autocommit",
                     "SELECT", "ALTER", "SELECT", "ALTER", "commit"]
    assert [r[1] for r in conn.registro if r[0] == "autocommit"] == ["VACUUM geo.entidad"] * 3
    assert conn.autocommit is False
    assert len(avisos) == 5


def test_rellenar_sin_confirmar_no_hace_commit_ni_vacuum() -> None:
    conn = _Conexion([1, 2])
    c = entidad_clase.rellenar_clase(conn, confirmar=False, vacuum=True)
    assert c == {"filas": 2, "lotes": 1, "validadas": 2}
    assert not [r for r in conn.registro if r[0] != "sql"]


def test_rellenar_ya_hecho_no_toca_nada() -> None:
    conn = _Conexion([])
    conn.validadas = set(entidad_clase.RESTRICCIONES)
    assert entidad_clase.rellenar_clase(conn) == {"filas": 0, "lotes": 0, "validadas": 0}
    assert not [r for r in conn.registro if r[0] == "sql" and not r[1].startswith("SELECT")]


def test_rellenar_sin_la_168_o_con_un_lote_vacio_falla() -> None:
    with pytest.raises(entidad_clase.SinMigracionError):
        entidad_clase.rellenar_clase(_Conexion([1], columna=False))
    with pytest.raises(ValueError):
        entidad_clase.rellenar_clase(_Conexion([1]), lote=0)


# ── Con BD: en una transacción que se revierte ──────────────────────────────────────

DSN = os.environ.get("DATAMAPS_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DSN (BD desechable)")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        try:
            # Si alguien tiene la tabla, mejor fallar que hacer cola delante de él.
            c.execute("SET LOCAL lock_timeout = '2s'")
            yield c
        finally:
            c.rollback()


def _aplicar(conn, sufijo: str) -> None:
    conn.execute(_migracion("168", sufijo))


def _aplicar_sin_rellenar(conn) -> None:
    """El up de una tabla grande: todo menos el bloque DO (restricciones sin validar).

    Sobre el texto del fichero, no sobre `_sentencias`: aplanadas, dos literales seguidos en
    líneas distintas (concatenación de SQL) quedarían en la misma y no serían SQL válido.
    """
    up, n = re.subn(r"^DO \$\$\n.*?^END \$\$;\n", "", _migracion("168", "up"),
                    flags=re.DOTALL | re.MULTILINE)
    assert n == 1
    conn.execute(up)


def _tiene_clase(conn) -> bool:
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = 'geo.entidad'::regclass"
        " AND attname = 'clase' AND NOT attisdropped)").fetchone()[0]


def _forma(conn) -> dict[str, object]:
    """Lo que la 168 toca: columnas, restricciones y triggers de geo.entidad y sus objetos."""
    return {
        "columnas": conn.execute(
            "SELECT array_agg(attname::text ORDER BY attnum) FROM pg_attribute"
            " WHERE attrelid = 'geo.entidad'::regclass AND attnum > 0 AND NOT attisdropped"
        ).fetchone()[0],
        "restricciones": conn.execute(
            "SELECT array_agg(conname::text ORDER BY conname) FROM pg_constraint"
            " WHERE conrelid = 'geo.entidad'::regclass").fetchone()[0],
        "triggers": conn.execute(
            "SELECT array_agg(tgname::text ORDER BY tgname) FROM pg_trigger"
            " WHERE tgrelid = 'geo.entidad'::regclass AND NOT tgisinternal").fetchone()[0],
        "objetos": conn.execute(
            "SELECT to_regclass('geo.clase_entidad'),"
            " to_regprocedure('geo.clase_por_origen(text, text)'),"
            " to_regprocedure('geo.entidad_rellenar_clase()')").fetchone(),
    }


def _validadas(conn) -> dict[str, bool]:
    return dict(conn.execute(
        "SELECT conname, convalidated FROM pg_constraint WHERE conrelid = 'geo.entidad'::regclass"
        " AND conname IN ('entidad_clase_fkey', 'entidad_clase_no_nula')").fetchall())


@pytest.fixture
def en_167(conn):
    """La BD como antes de la 168 (aplica el down dentro de la transacción si hace falta)."""
    if _tiene_clase(conn):
        _aplicar(conn, "down")
    return conn


def _alta(conn, origen: str | None = None, tipo: str = "territorio",
          clase: str | None = None) -> int:
    ent = uuid.uuid4()
    conn.execute("INSERT INTO public.entities (id, entity_type) VALUES (%s, %s)", (ent, tipo))
    columnas, valores = "entity_id, tipo, nombre, origen_modelo, codigo_legacy", [
        ent, tipo, f"prueba 168 · {origen}", origen, None if origen is None else str(ent)]
    if clase is not None:
        columnas, valores = columnas + ", clase", [*valores, clase]
    marcas = ", ".join(["%s"] * len(valores))
    return conn.execute(f"INSERT INTO geo.entidad ({columnas}) VALUES ({marcas}) RETURNING id",
                        valores).fetchone()[0]


def _altas_de_antes(conn) -> list[int]:
    """Una fila por pareja, dada de alta antes de la 168 (sin clase).

    Con la FK diferida de entity_id comprobada al momento: Postgres no admite un ALTER TABLE
    con eventos de trigger pendientes (en `migrate up` la 168 va en su propia transacción).
    """
    altas = [_alta(conn, o, t) for o, t in PAREJAS]
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    return altas


def _clase_de(conn, entidad: int) -> str | None:
    return conn.execute("SELECT clase FROM geo.entidad WHERE id = %s", (entidad,)).fetchone()[0]


def _comprobar_parejas(conn) -> None:
    parejas = conn.execute(
        "SELECT origen_modelo, tipo, clase, count(*) FROM geo.entidad GROUP BY 1, 2, 3"
    ).fetchall()
    for origen, tipo, clase, _ in parejas:
        # La de la tabla si la pareja está en ella; si no (un origen nuevo), la del tipo.
        assert clase is not None, (origen, tipo)
        assert clase == PAREJAS.get((origen, tipo), _clase(origen, tipo)), (origen, tipo)


@con_bd
def test_bd_el_up_en_una_tabla_pequena_rellena_y_valida(en_167) -> None:
    conn = en_167
    if conn.execute("SELECT count(*) FROM geo.entidad").fetchone()[0] > entidad_clase.LOTE - 10:
        pytest.skip("la tabla no cabe en un lote: el up la deja al comando")
    muestra = _altas_de_antes(conn)  # filas de antes, sin clase
    _aplicar(conn, "up")
    assert [r[0] for r in conn.execute(
        "SELECT clase FROM geo.clase_entidad ORDER BY orden").fetchall()] == CLASES
    assert [_clase_de(conn, e) for e in muestra] == list(PAREJAS.values())
    _comprobar_parejas(conn)
    assert _validadas(conn) == {"entidad_clase_fkey": True, "entidad_clase_no_nula": True}


@con_bd
def test_bd_tabla_grande_el_comando_rellena_por_lotes(en_167) -> None:
    conn = en_167
    muestra = _altas_de_antes(conn)
    _aplicar_sin_rellenar(conn)
    assert _validadas(conn) == {"entidad_clase_fkey": False, "entidad_clase_no_nula": False}
    assert {_clase_de(conn, e) for e in muestra} == {None}
    # Una fila de antes que alguien toca mientras tanto (un sincronizar_* renombra): el
    # trigger le pone la clase y el CHECK sin validar no salta.
    conn.execute("UPDATE geo.entidad SET nombre = nombre || ' (renombrada)' WHERE id = %s",
                 (muestra[0],))
    assert _clase_de(conn, muestra[0]) == PAREJAS[next(iter(PAREJAS))]
    c = entidad_clase.rellenar_clase(conn, lote=7, confirmar=False)
    assert c["filas"] >= len(muestra) - 1
    assert c["lotes"] >= 1 and c["validadas"] == 2
    assert [_clase_de(conn, e) for e in muestra] == list(PAREJAS.values())
    _comprobar_parejas(conn)
    assert _validadas(conn) == {"entidad_clase_fkey": True, "entidad_clase_no_nula": True}
    # Idempotente.
    assert entidad_clase.rellenar_clase(conn, confirmar=False) == {
        "filas": 0, "lotes": 0, "validadas": 0}


@con_bd
def test_bd_el_comando_sin_la_168(en_167) -> None:
    with pytest.raises(entidad_clase.SinMigracionError):
        entidad_clase.rellenar_clase(en_167, confirmar=False)


@con_bd
def test_bd_la_funcion_coincide_con_el_evaluador(en_167) -> None:
    conn = en_167
    _aplicar_sin_rellenar(conn)
    casos = [*PAREJAS, *((None, t) for t in TIPOS), *(("origen_nuevo", t) for t in TIPOS)]
    for origen, tipo in casos:
        assert conn.execute("SELECT geo.clase_por_origen(%s, %s)",
                            (origen, tipo)).fetchone()[0] == _clase(origen, tipo), (origen, tipo)


@con_bd
def test_bd_el_trigger(en_167) -> None:
    conn = en_167
    _aplicar_sin_rellenar(conn)
    # En el alta, desde el origen y el tipo; sin origen, por el tipo; la que venga, se respeta.
    assert _clase_de(conn, _alta(conn, "world.admin_area")) == "division"
    assert _clase_de(conn, _alta(conn, "hist.polity", "agrupacion")) == "polity"
    assert _clase_de(conn, _alta(conn, "pleiades_places", "asentamiento")) == "asentamiento"
    assert _clase_de(conn, _alta(conn, None, "agrupacion")) == "region_estadistica"
    assert _clase_de(conn, _alta(conn, "world.admin_area", clase="circunscripcion")) \
        == "circunscripcion"
    # La gestión da de alta sin origen y luego la pasa a world.country (132): la clase sigue.
    nueva = _alta(conn)
    assert _clase_de(conn, nueva) == "division"
    conn.execute("UPDATE geo.entidad SET nombre = 'otra', tipo = tipo WHERE id = %s", (nueva,))
    assert _clase_de(conn, nueva) == "division"
    conn.execute("UPDATE geo.entidad SET origen_modelo = 'world.country' WHERE id = %s", (nueva,))
    assert _clase_de(conn, nueva) == "pais"
    # Si la sentencia fija la clase, gana la suya.
    conn.execute("UPDATE geo.entidad SET origen_modelo = 'geo.municipio', clase = 'mesa'"
                 " WHERE id = %s", (nueva,))
    assert _clase_de(conn, nueva) == "mesa"


@con_bd
def test_bd_las_restricciones(en_167) -> None:
    import psycopg

    conn = en_167
    _aplicar_sin_rellenar(conn)  # sin validar ya valen para lo que se toca
    entidad = _alta(conn, "world.country")
    # Quitarle la clase no se puede: el trigger se la vuelve a poner.
    conn.execute("UPDATE geo.entidad SET clase = NULL WHERE id = %s", (entidad,))
    assert _clase_de(conn, entidad) == "pais"
    with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
        conn.execute("UPDATE geo.entidad SET clase = 'no_existe' WHERE id = %s", (entidad,))
    with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
        conn.execute("DELETE FROM geo.clase_entidad WHERE clase = 'pais'")
    # El CHECK guarda lo que se salta el trigger (una restauración con triggers apagados).
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")  # sin eventos pendientes antes del ALTER
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        conn.execute("ALTER TABLE geo.entidad DISABLE TRIGGER trg_entidad_clase")
        conn.execute("UPDATE geo.entidad SET clase = NULL WHERE id = %s", (entidad,))


@con_bd
def test_bd_permisos_de_app_web(en_167) -> None:
    conn = en_167
    _aplicar_sin_rellenar(conn)
    if not conn.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web')"
                        ).fetchone()[0]:
        pytest.skip("la BD no tiene el rol app_web (148)")
    assert conn.execute("SELECT has_table_privilege('app_web', 'geo.clase_entidad', 'SELECT')"
                        ).fetchone()[0]
    assert not conn.execute(
        "SELECT has_table_privilege('app_web', 'geo.clase_entidad', 'INSERT')").fetchone()[0]
    entidad = _alta(conn, "world.country")
    conn.execute("SET LOCAL ROLE app_web")
    try:
        assert conn.execute(
            "SELECT e.clase, c.nombre FROM geo.entidad e JOIN geo.clase_entidad c USING (clase)"
            " WHERE e.id = %s", (entidad,)).fetchone() == ("pais", "País")
    finally:
        conn.execute("RESET ROLE")


@con_bd
def test_bd_el_down_deja_la_forma_como_estaba(en_167) -> None:
    conn = en_167
    antes = _forma(conn)
    assert antes["objetos"] == (None, None, None)
    for aplicar in (_aplicar_sin_rellenar, lambda c: _aplicar(c, "up")):
        aplicar(conn)
        assert _forma(conn) != antes
        _aplicar(conn, "down")
        assert _forma(conn) == antes
    # Y las altas vuelven a no saber de clases.
    _alta(conn, "world.country")
