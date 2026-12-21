"""Rol `app_web` (migración 148): guardas estáticas y, con BD, la matriz y el 42501.

Las guardas estáticas corren siempre (también en el CI sin BD) y vigilan que una
migración futura no deshaga en silencio lo que la 148 garantiza:

* ninguna migración desde la 148 da contraseña ni LOGIN (eso va fuera, ver
  `docs/rol-app-web.md`), ni atributos peligrosos al rol;
* la 148 crea el rol con `IF NOT EXISTS` (es global del clúster);
* un `CREATE OR REPLACE FUNCTION` posterior sobre las funciones `geo.gestion_*`
  que la app llama repite `SECURITY DEFINER` y `search_path`;
* un `CREATE SCHEMA` posterior da `USAGE` a `app_web` o dice por qué no
  (comentario `app_web: sin acceso`);
* las listas de funciones de la 148 (up y down) y del verify coinciden.

Las pruebas con BD se saltan sin `DATAMAPS_APP_WEB_TEST_DSN` (un DSN que conecte
COMO `app_web`, p. ej. `postgres://app_web:...@host:5432/bd`).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
PRIMERA = 148


def _directorio_migraciones() -> Path:
    # Fallo, no skip, si no aparecen: un skip silencioso dejaría la guarda en decorado.
    candidatos = [Path("/db/migrations"), RAIZ / "db/migrations"]
    directorio = next((d for d in candidatos if d.is_dir()), None)
    assert directorio is not None, f"no encuentro las migraciones en {candidatos}"
    return directorio


def _migraciones_desde(n: int) -> list[Path]:
    rutas = []
    for ruta in sorted(_directorio_migraciones().glob("*.sql")):
        m = re.match(r"(\d+)_", ruta.name)
        if m and int(m.group(1)) >= n:
            rutas.append(ruta)
    return rutas


def _sin_comentarios(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", "", sql)


def _leer(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")


def _funciones_148(sql: str) -> list[str]:
    """Firmas de la lista `ARRAY['geo.gestion_...(...)', ...]` de la 148."""
    return re.findall(r"'(geo\.gestion_[a-z_]+\([^']*\))'", _sin_comentarios(sql))


# ── Comprobadores (puros, para poder probarlos con SQL inventado) ─────────────────


def problemas_login(nombre: str, sql: str) -> list[str]:
    """Contraseñas, LOGIN o atributos peligrosos en una migración."""
    limpio = _sin_comentarios(sql)
    out = []
    if re.search(r"\bPASSWORD\b", limpio, re.IGNORECASE):
        out.append(f"{nombre}: PASSWORD en una migración")
    if re.search(r"(?<![A-Za-z_])LOGIN\b", limpio, re.IGNORECASE):
        out.append(f"{nombre}: LOGIN en una migración (solo vale NOLOGIN)")
    for m in re.finditer(r"\b(?:ALTER|CREATE)\s+ROLE\s+app_web\b([^;]*)", limpio, re.IGNORECASE):
        attrs = m.group(1)
        for peligroso in ("SUPERUSER", "BYPASSRLS", "CREATEROLE", "CREATEDB", "REPLICATION"):
            if re.search(rf"(?<![A-Za-z_]){peligroso}\b", attrs, re.IGNORECASE):
                out.append(f"{nombre}: app_web con {peligroso}")
    return out


def problemas_definer(nombre: str, sql: str, funciones: list[str]) -> list[str]:
    """Una redefinición de una de las funciones de la app que pierde SECURITY DEFINER."""
    limpio = _sin_comentarios(sql)
    out = []
    nombres = {f.split("(")[0] for f in funciones}
    # Trozos que empiezan en cada CREATE [OR REPLACE] FUNCTION / ALTER FUNCTION.
    trozos = re.split(r"(?=\b(?:CREATE(?:\s+OR\s+REPLACE)?|ALTER)\s+FUNCTION\b)", limpio,
                      flags=re.IGNORECASE)
    for trozo in trozos:
        m = re.match(r"(CREATE(?:\s+OR\s+REPLACE)?|ALTER)\s+FUNCTION\s+([a-z_.]+)\s*\(",
                     trozo, re.IGNORECASE)
        if not m or m.group(2).lower() not in nombres:
            continue
        funcion = m.group(2).lower()
        if m.group(1).upper().startswith("ALTER"):
            sentencia = trozo.split(";", 1)[0]
            if re.search(r"SECURITY\s+INVOKER|RESET\s+(search_path|ALL)", sentencia, re.IGNORECASE):
                out.append(f"{nombre}: ALTER FUNCTION {funcion} le quita SECURITY DEFINER")
            continue
        if not re.search(r"SECURITY\s+DEFINER", trozo, re.IGNORECASE):
            out.append(f"{nombre}: {funcion} se redefine sin SECURITY DEFINER")
        if not re.search(r"SET\s+search_path", trozo, re.IGNORECASE):
            out.append(f"{nombre}: {funcion} se redefine sin SET search_path")
    return out


def problemas_esquema(nombre: str, sql: str) -> list[str]:
    """Un esquema nuevo sin USAGE para app_web y sin decir por qué."""
    limpio = _sin_comentarios(sql)
    out = []
    for m in re.finditer(r"\bCREATE\s+SCHEMA\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_][a-z0-9_]*)",
                         limpio, re.IGNORECASE):
        esquema = m.group(1).lower()
        if re.search(r"app_web\s*:\s*sin acceso", sql, re.IGNORECASE):
            continue
        concede = any(
            re.search(rf"\b{esquema}\b", g.group(1), re.IGNORECASE)
            for g in re.finditer(r"GRANT\s+USAGE\s+ON\s+SCHEMA\s+([^;]*?)\s+TO\s+[^;]*\bapp_web\b",
                                 limpio, re.IGNORECASE)
        )
        if not concede:
            out.append(f"{nombre}: CREATE SCHEMA {esquema} sin GRANT USAGE a app_web "
                       "(o comentario «app_web: sin acceso»)")
    return out


# ── Las guardas sobre las migraciones reales ──────────────────────────────────────


def _ruta_148(sufijo: str) -> Path:
    rutas = list(_directorio_migraciones().glob(f"148_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una 148 .{sufijo}.sql, hay {rutas}"
    return rutas[0]


def test_148_existe_con_up_y_down() -> None:
    assert _ruta_148("up").exists() and _ruta_148("down").exists()


def test_147_no_existe() -> None:
    # Número saltado a propósito: reutilizarlo desordenaría las BD que ya están en 148.
    assert not list(_directorio_migraciones().glob("147_*.sql"))


def test_ninguna_migracion_da_login_ni_password() -> None:
    problemas = [p for r in _migraciones_desde(PRIMERA) for p in problemas_login(r.name, _leer(r))]
    assert not problemas, problemas


def test_148_crea_el_rol_si_no_existe() -> None:
    sql = _sin_comentarios(_leer(_ruta_148("up")))
    patron = (r"IF\s+NOT\s+EXISTS\s*\(\s*SELECT\s+1\s+FROM\s+pg_roles\s+WHERE\s+rolname\s*=\s*"
              r"'app_web'\s*\)\s*THEN\s+CREATE\s+ROLE\s+app_web\s+NOLOGIN\s*;")
    m = re.search(patron, sql, re.IGNORECASE)
    assert m, "la 148 debe crear app_web dentro de IF NOT EXISTS (el rol es global del clúster)"
    # Fuera de ese bloque no puede haber otro CREATE ROLE.
    assert len(re.findall(r"\bCREATE\s+ROLE\b", sql, re.IGNORECASE)) == 1


def test_148_down_no_borra_el_rol_si_otra_bd_lo_usa() -> None:
    sql = _sin_comentarios(_leer(_ruta_148("down")))
    assert "pg_shdepend" in sql
    assert re.search(r"DROP\s+OWNED\s+BY\s+app_web", sql, re.IGNORECASE)


def test_las_listas_de_funciones_coinciden() -> None:
    up = _funciones_148(_leer(_ruta_148("up")))
    down = _funciones_148(_leer(_ruta_148("down")))
    assert len(up) == 14, up
    assert sorted(up) == sorted(down)
    verify = RAIZ / "scripts/verify_app_web.sql"
    if verify.exists():  # en el contenedor de check solo se monta ingest/ y db/
        assert sorted(up) == sorted(_funciones_148(_leer(verify)))


def test_redefiniciones_conservan_security_definer() -> None:
    funciones = _funciones_148(_leer(_ruta_148("up")))
    posteriores = [r for r in _migraciones_desde(PRIMERA + 1) if r.name.endswith(".up.sql")]
    problemas = [p for r in posteriores for p in problemas_definer(r.name, _leer(r), funciones)]
    assert not problemas, problemas


def test_esquemas_nuevos_dan_usage_a_app_web() -> None:
    posteriores = [r for r in _migraciones_desde(PRIMERA + 1) if r.name.endswith(".up.sql")]
    problemas = [p for r in posteriores for p in problemas_esquema(r.name, _leer(r))]
    assert not problemas, problemas


# ── Los comprobadores detectan lo que dicen detectar ──────────────────────────────


@pytest.mark.parametrize(
    ("sql", "malo"),
    [
        ("ALTER ROLE app_web LOGIN PASSWORD 'x';", True),
        ("CREATE ROLE app_web LOGIN;", True),
        ("ALTER ROLE app_web BYPASSRLS;", True),
        ("CREATE ROLE app_web NOLOGIN;", False),
        ("ALTER ROLE app_web NOSUPERUSER NOBYPASSRLS NOCREATEROLE;", False),
        ("-- ALTER ROLE app_web LOGIN PASSWORD ... va en la doc\nSELECT 1;", False),
    ],
)
def test_problemas_login(sql: str, malo: bool) -> None:
    assert bool(problemas_login("x.sql", sql)) is malo


FUNCS = ["geo.gestion_mover(bigint,bigint,text[],date,boolean)"]


@pytest.mark.parametrize(
    ("sql", "malo"),
    [
        ("CREATE OR REPLACE FUNCTION geo.gestion_mover(p bigint) RETURNS jsonb "
         "LANGUAGE plpgsql AS $$ BEGIN END $$;", True),
        ("CREATE OR REPLACE FUNCTION geo.gestion_mover(p bigint) RETURNS jsonb LANGUAGE plpgsql "
         "SECURITY DEFINER SET search_path = geo, world, public, pg_temp "
         "AS $$ BEGIN END $$;", False),
        ("ALTER FUNCTION geo.gestion_mover(bigint,bigint,text[],date,boolean) "
         "SECURITY INVOKER;", True),
        ("CREATE OR REPLACE FUNCTION geo.gestion_otra(p bigint) RETURNS void "
         "LANGUAGE sql AS $$ SELECT $$;", False),
    ],
)
def test_problemas_definer(sql: str, malo: bool) -> None:
    assert bool(problemas_definer("x.sql", sql, FUNCS)) is malo


@pytest.mark.parametrize(
    ("sql", "malo"),
    [
        ("CREATE SCHEMA nuevo;", True),
        ("CREATE SCHEMA nuevo;\nGRANT USAGE ON SCHEMA nuevo TO app_web;", False),
        ("CREATE SCHEMA IF NOT EXISTS nuevo;\n"
         "GRANT USAGE ON SCHEMA otro, nuevo TO app_web;", False),
        ("-- app_web: sin acceso, es interno de la ingesta\nCREATE SCHEMA interno;", False),
    ],
)
def test_problemas_esquema(sql: str, malo: bool) -> None:
    assert bool(problemas_esquema("x.sql", sql)) is malo


# ── Con BD: conectado COMO app_web ────────────────────────────────────────────────

DSN = os.environ.get("DATAMAPS_APP_WEB_TEST_DSN")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_APP_WEB_TEST_DSN")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DSN) as c:
        yield c
        c.rollback()


@con_bd
def test_bd_conecta_como_app_web(conn) -> None:
    cur = conn.execute("SELECT current_user, session_user, rolsuper, rolbypassrls "
                       "FROM pg_roles WHERE rolname = current_user")
    assert cur.fetchone() == ("app_web", "app_web", False, False)


@con_bd
@pytest.mark.parametrize(
    ("objeto", "columna", "priv", "esperado"),
    [
        ("analysis.saved_view", None, "INSERT", True),
        ("meta.registro", None, "DELETE", True),
        ("ops.job", "comando", "INSERT", True),
        ("ops.job", "cancel_solicitado", "UPDATE", True),
        ("ops.job", "estado", "UPDATE", False),
        ("raw.raw_sources", "ingestion_status", "UPDATE", True),
        ("raw.raw_sources", "name", "UPDATE", False),
        ("staging.unmapped_raw_records", "reviewed", "UPDATE", True),
        ("indicadores.observacion", None, "INSERT", False),
        ("indicadores.observacion", None, "SELECT", True),
        ("geo.entidad", None, "UPDATE", False),
        ("geo.municipio", "nombre", "UPDATE", True),
        ("geo.municipio", "geom", "UPDATE", False),
        ("world.country", None, "UPDATE", False),
    ],
)
def test_bd_matriz(conn, objeto: str, columna: str | None, priv: str, esperado: bool) -> None:
    if columna is None:
        sql, args = "SELECT has_table_privilege(%s, %s)", (objeto, priv)
    else:
        sql, args = "SELECT has_column_privilege(%s, %s, %s)", (objeto, columna, priv)
    assert conn.execute(sql, args).fetchone()[0] is esperado


@con_bd
def test_bd_insert_en_observacion_da_42501(conn) -> None:
    import psycopg

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("INSERT INTO indicadores.observacion "
                     "(serie_id, nivel, codigo_ine, periodo, valor) VALUES (1, 'x', 'x', 'x', 1)")
    conn.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("REFRESH MATERIALIZED VIEW world.subregion_boundary")
    conn.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE ops.job SET estado = 'failed' WHERE false")


@con_bd
def test_bd_verify_completo_como_app_web(conn) -> None:
    """El verify entero, ejecutado desde la propia conexión de la app."""
    ruta = RAIZ / "scripts/verify_app_web.sql"
    if not ruta.exists():
        pytest.skip("scripts/ no está montado")
    # Sin los meta-comandos de psql ni el BEGIN/ROLLBACK: la transacción la pone psycopg.
    lineas = [ln for ln in _leer(ruta).splitlines() if not ln.startswith("\\")]
    cuerpo = "\n".join(lineas).replace("BEGIN;\n", "", 1)
    cuerpo = cuerpo[: cuerpo.rindex("ROLLBACK;")]
    conn.execute(cuerpo)
