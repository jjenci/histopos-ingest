"""Migración 161 (regla de agregación y tipo de magnitud): guardas estáticas.

Sin BD, como `test_rol_app_web.py` y `test_traducciones.py`: leen el SQL de
`db/migrations`. La prueba con BD (CHECK, triggers, up+down+up) va dentro de una
transacción con ROLLBACK, fuera de la suite.

* el up añade las cinco columnas de la regla a `indicador` y a `dimension_valor`,
  anulables (el NOT NULL llega en la 164), y crea `regla_agregacion_expresion`;
* el down deshace cada objeto que crea el up y devuelve la función de la 097
  exactamente como estaba (su cuerpo, letra a letra);
* el up conserva los mensajes de la 097 al factorizarla en `validar_expresion`;
* los GRANT a `app_web` son explícitos (como la 159).
"""

from __future__ import annotations

import re
from pathlib import Path

COLUMNAS = ("magnitud", "agregacion", "peso_indicador", "peso_dimensiones", "peso_hereda")


def _directorio() -> Path:
    candidatos = [Path("/db/migrations"), Path(__file__).resolve().parents[2] / "db/migrations"]
    directorio = next((d for d in candidatos if d.is_dir()), None)
    assert directorio is not None, f"no encuentro las migraciones en {candidatos}"
    return directorio


def _migracion(numero: str, sufijo: str) -> str:
    rutas = list(_directorio().glob(f"{numero}_*.{sufijo}.sql"))
    assert len(rutas) == 1, f"esperaba una {numero} .{sufijo}.sql, hay {rutas}"
    return rutas[0].read_text(encoding="utf-8")


def _sin_comentarios(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _cuerpo(sql: str, funcion: str) -> str:
    """Cuerpo `$fn$ … $fn$` de `CREATE [OR REPLACE] FUNCTION <funcion>(`."""
    m = re.search(
        rf"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+{re.escape(funcion)}\s*\([^$]*?\$fn\$(.*?)\$fn\$",
        sql,
        re.DOTALL | re.IGNORECASE,
    )
    assert m, f"no encuentro {funcion}"
    return m.group(1)


def _alter(sql: str, tabla: str) -> str:
    m = re.search(rf"ALTER\s+TABLE\s+{re.escape(tabla)}\b(.*?);", _sin_comentarios(sql),
                  re.DOTALL | re.IGNORECASE)
    assert m, f"no encuentro ALTER TABLE {tabla}"
    return m.group(1)


def test_el_up_anade_la_regla_anulable_a_indicador_y_a_dimension_valor() -> None:
    up = _migracion("161", "up")
    for tabla in ("indicadores.indicador", "indicadores.dimension_valor"):
        alter = _alter(up, tabla)
        for col in COLUMNAS:
            m = re.search(rf"ADD\s+COLUMN\s+{col}\s+([^,]*)", alter, re.IGNORECASE)
            assert m, (tabla, col)
            if col in ("magnitud", "agregacion", "peso_indicador"):
                assert "NOT NULL" not in m.group(1).upper(), f"{tabla}.{col}: NOT NULL en la 164"
        assert re.search(r"peso_indicador\s+text\s+REFERENCES\s+indicadores\.indicador\(codigo\)"
                         r"\s+ON\s+UPDATE\s+CASCADE", alter, re.IGNORECASE), tabla
        # Las cuatro reglas del plan, también en el eje.
        for regla in ("_peso_check", "_peso_vacio_check", "_media_ponderada_intensiva_check",
                      "_indice_no_agregable_check", "_magnitud_check", "_agregacion_check"):
            assert regla in alter, (tabla, regla)


def test_el_up_crea_la_tabla_de_reglas_por_expresion() -> None:
    up = _sin_comentarios(_migracion("161", "up"))
    m = re.search(r"CREATE\s+TABLE\s+indicadores\.regla_agregacion_expresion\s*\((.*?)\n\);", up,
                  re.DOTALL)
    assert m
    cuerpo = m.group(1)
    assert "PRIMARY KEY (indicador, cuando)" in cuerpo
    assert re.search(r"cuando\s+jsonb\s+NOT\s+NULL", cuerpo)
    assert "cuando <> '{}'::jsonb" in cuerpo
    for col in ("orden", "agregacion", "peso_indicador", "peso_dimensiones", "peso_hereda"):
        assert re.search(rf"^\s+{col}\s", cuerpo, re.MULTILINE), col
    # Sin auto-peso, como `indicador_peso_propio_check`.
    assert re.search(r"CONSTRAINT\s+regla_agregacion_expresion_peso_propio_check\s+"
                     r"CHECK\s*\(\s*peso_indicador\s+IS\s+DISTINCT\s+FROM\s+indicador\s*\)",
                     cuerpo)


def test_los_grant_a_app_web_son_explicitos() -> None:
    up = _sin_comentarios(_migracion("161", "up"))
    assert re.search(
        r"GRANT\s+SELECT\s+ON\s+indicadores\.regla_agregacion_expresion\s+TO\s+app_web", up
    )
    for priv in ("INSERT", "UPDATE"):
        m = re.search(rf"GRANT\s+{priv}\s*\(([^)]*)\)\s*ON\s+indicadores\.indicador\s+TO\s+app_web",
                      up)
        assert m, priv
        assert {c.strip() for c in m.group(1).split(",")} == set(COLUMNAS), priv


def test_el_up_conserva_los_mensajes_de_la_097() -> None:
    original = _cuerpo(_migracion("097", "up"), "indicadores.validar_expresion_defecto")
    nueva = _cuerpo(_migracion("161", "up"), "indicadores.validar_expresion_defecto")
    comun = _cuerpo(_migracion("161", "up"), "indicadores.validar_expresion")
    tipo = "'indicador.expresion_defecto debe ser un objeto jsonb (indicador %)'"
    assert tipo in original and tipo in nueva
    # 097: 'dimension desconocida %=% en la expresion por defecto de %' = común + contexto.
    assert "'dimension desconocida %=% en la expresion por defecto de %'" in original
    assert "'dimension desconocida %=% en %'" in comun
    assert "'la expresion por defecto de ' || NEW.codigo" in nueva


def test_el_down_devuelve_la_funcion_de_la_097_tal_cual() -> None:
    original = _cuerpo(_migracion("097", "up"), "indicadores.validar_expresion_defecto")
    restaurada = _cuerpo(_migracion("161", "down"), "indicadores.validar_expresion_defecto")
    assert restaurada == original


def test_el_down_deshace_todo_lo_que_crea_el_up() -> None:
    up = _sin_comentarios(_migracion("161", "up"))
    down = _sin_comentarios(_migracion("161", "down"))
    for funcion in re.findall(r"CREATE\s+FUNCTION\s+([a-z_.]+)\s*\(", up):
        drop = rf"DROP\s+FUNCTION\s+IF\s+EXISTS\s+{re.escape(funcion)}\s*\("
        assert re.search(drop, down), funcion
    for tabla in re.findall(r"CREATE\s+TABLE\s+([a-z_.]+)", up):
        assert re.search(rf"DROP\s+TABLE\s+IF\s+EXISTS\s+{re.escape(tabla)}\s*;", down), tabla
    for trigger, tabla in re.findall(r"CREATE\s+TRIGGER\s+([a-z_]+)\s.*?\sON\s+([a-z_.]+)", up,
                                     re.DOTALL):
        if tabla == "indicadores.regla_agregacion_expresion":
            continue  # se va con la tabla
        assert re.search(rf"DROP\s+TRIGGER\s+IF\s+EXISTS\s+{trigger}\s+ON\s+{re.escape(tabla)}",
                         down), trigger
    for tabla in ("indicadores.indicador", "indicadores.dimension_valor"):
        alter = _alter(down, tabla)
        for col in COLUMNAS:
            assert re.search(rf"DROP\s+COLUMN\s+IF\s+EXISTS\s+{col}\b", alter), (tabla, col)
