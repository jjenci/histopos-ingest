"""Soberanía de hoy y país actual (189): `catalogs/soberania.csv` → `geo.entidad_jerarquia`.

Dos tipos de fila, cada una una arista de `fuente_id='datamaps_editorial'` sin fecha:

* `soberania`: un territorio dependiente de hoy (Groenlandia, Puerto Rico…) y su soberano. La lee
  `geo.soberano_en` cuando `hist.principal_en` no da nada (`relacion='dependencia'`).
* `pais_actual`: una entidad histórica (por un código retirado, `SUN`, o por su QID) y el país de
  hoy que es. La lee `geo.v_pais_actual` (métodos `codigo_antiguo` y `qid`).

Columnas: `tipo`, `esquema` (`iso_3166_1_alpha3` o `wikidata`), `codigo` (el de la hija en
`geo.entidad_codigo`), `alpha3` (el país de hoy, padre de la arista) y `nota`. La hija son TODAS las
entidades con ese código (dos `YUG`, dos aristas); el padre, la entidad del país con ese alfa-3
vigente hoy. Lo que no resuelve se cuenta y se lista; no es un error.

Idempotente: deja en la tabla exactamente las aristas del CSV de esos dos tipos y esa fuente (añade
las que faltan y quita las que sobran; no toca ninguna otra arista).
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CSV_SOBERANIA = Path(__file__).resolve().parent.parent / "catalogs" / "soberania.csv"
FUENTE = "datamaps_editorial"
TIPOS = ("soberania", "pais_actual")
ESQUEMAS = ("iso_3166_1_alpha3", "wikidata")
COLUMNAS = ("tipo", "esquema", "codigo", "alpha3", "nota")
_RE_ALFA3 = re.compile(r"^[A-Z]{3}$")
_RE_QID = re.compile(r"^Q[1-9][0-9]*$")


class CatalogoSoberaniaError(ValueError):
    """El CSV no tiene la forma esperada."""


class SinMigracionError(RuntimeError):
    """La BD no tiene la 189 (geo.v_pais_actual)."""


@dataclass(frozen=True)
class Fila:
    tipo: str
    esquema: str
    codigo: str
    alpha3: str
    nota: str


def load_soberania(path: Path | None = None) -> list[Fila]:
    """Lee y valida el CSV (por defecto `catalogs/soberania.csv`)."""
    ruta = path or CSV_SOBERANIA
    with ruta.open(newline="", encoding="utf-8") as f:
        lector = csv.DictReader(f)
        if tuple(lector.fieldnames or ()) != COLUMNAS:
            raise CatalogoSoberaniaError(
                f"columnas {lector.fieldnames}; se esperaban {list(COLUMNAS)}")
        filas: list[Fila] = []
        vistas: set[tuple[str, str, str]] = set()
        for n, r in enumerate(lector, start=2):
            fila = Fila(*(str(r[c] or "").strip() for c in COLUMNAS))
            if fila.tipo not in TIPOS:
                raise CatalogoSoberaniaError(
                    f"línea {n}: tipo {fila.tipo!r} (vale {', '.join(TIPOS)})")
            if fila.esquema not in ESQUEMAS:
                raise CatalogoSoberaniaError(f"línea {n}: esquema {fila.esquema!r}")
            patron = _RE_ALFA3 if fila.esquema == "iso_3166_1_alpha3" else _RE_QID
            if not patron.match(fila.codigo):
                raise CatalogoSoberaniaError(
                    f"línea {n}: código {fila.codigo!r} no es de {fila.esquema}")
            if not _RE_ALFA3.match(fila.alpha3):
                raise CatalogoSoberaniaError(f"línea {n}: alpha3 {fila.alpha3!r}")
            if fila.tipo == "soberania" and fila.esquema != "iso_3166_1_alpha3":
                raise CatalogoSoberaniaError(f"línea {n}: una fila de soberanía va por alfa-3")
            clave = (fila.tipo, fila.esquema, fila.codigo)
            if clave in vistas:
                raise CatalogoSoberaniaError(f"línea {n}: {clave} repetida")
            vistas.add(clave)
            filas.append(fila)
    return filas


# El país de hoy de un alfa-3: la misma regla que `geo.v_pais_actual` (189).
_SQL_PAIS = """
    SELECT DISTINCT ON (k.codigo) k.codigo AS alpha3, k.entidad_id AS pais_id
      FROM geo.entidad_codigo k
      JOIN geo.entidad e ON e.id = k.entidad_id
     WHERE k.esquema = 'iso_3166_1_alpha3' AND e.origen_modelo = 'world.country'
       AND k.vigencia @> current_date
     ORDER BY k.codigo, k.primario DESC, k.entidad_id
"""


def cargar(conn: Any, filas: list[Fila]) -> dict[str, Any]:
    """Deja las aristas del CSV en `geo.entidad_jerarquia`. No confirma: lo hace quien llama.

    Devuelve los recuentos por tipo (`filas`, `resueltas`, `aristas`), `nuevas`, `borradas` y
    `sin_resolver` (lista de `(tipo, esquema, codigo, alpha3, motivo)`).
    """
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('geo.v_pais_actual')")
        if cur.fetchone()[0] is None:
            raise SinMigracionError("la BD no tiene geo.v_pais_actual: falta la migración 189")
        cur.execute("DROP TABLE IF EXISTS tmp_soberania, tmp_soberania_res, tmp_soberania_aristas")
        cur.execute("""CREATE TEMP TABLE tmp_soberania (
                           tipo text, esquema text, codigo text, alpha3 text) ON COMMIT DROP""")
        cur.executemany("INSERT INTO tmp_soberania VALUES (%s, %s, %s, %s)",
                        [(f.tipo, f.esquema, f.codigo, f.alpha3) for f in filas])
        cur.execute(f"""
            CREATE TEMP TABLE tmp_soberania_res ON COMMIT DROP AS
            WITH pais AS ({_SQL_PAIS})
            SELECT s.tipo, s.esquema, s.codigo, s.alpha3, p.pais_id, k.entidad_id AS hijo_id
              FROM tmp_soberania s
              LEFT JOIN pais p ON p.alpha3 = s.alpha3
              LEFT JOIN LATERAL (
                  SELECT DISTINCT c.entidad_id FROM geo.entidad_codigo c
                   WHERE c.esquema = s.esquema AND c.codigo = s.codigo) k ON true""")
        cur.execute("""
            SELECT tipo, esquema, codigo, alpha3,
                   CASE WHEN bool_and(pais_id IS NULL) THEN 'sin país de hoy con ese alfa-3'
                        WHEN bool_and(hijo_id IS NULL) THEN 'ninguna entidad con ese código'
                        ELSE 'es el propio país' END
              FROM tmp_soberania_res
             GROUP BY 1, 2, 3, 4
            HAVING NOT bool_or(pais_id IS NOT NULL AND hijo_id IS NOT NULL AND pais_id <> hijo_id)
             ORDER BY 1, 2, 3""")
        sin_resolver = [tuple(r) for r in cur.fetchall()]
        cur.execute("""
            CREATE TEMP TABLE tmp_soberania_aristas ON COMMIT DROP AS
            SELECT DISTINCT tipo, pais_id AS padre_id, hijo_id
              FROM tmp_soberania_res
             WHERE pais_id IS NOT NULL AND hijo_id IS NOT NULL AND pais_id <> hijo_id""")
        cur.execute("""
            DELETE FROM geo.entidad_jerarquia j
             WHERE j.fuente_id = %s AND j.tipo = ANY (%s)
               AND NOT EXISTS (SELECT 1 FROM tmp_soberania_aristas a
                                WHERE a.tipo = j.tipo AND a.padre_id = j.padre_id
                                  AND a.hijo_id = j.hijo_id AND j.vigencia = '(,)'::daterange)""",
                    (FUENTE, list(TIPOS)))
        borradas = cur.rowcount
        cur.execute("""
            INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id, vigencia)
            SELECT a.padre_id, a.hijo_id, a.tipo, %s, '(,)'::daterange
              FROM tmp_soberania_aristas a
             WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j
                                WHERE j.padre_id = a.padre_id AND j.hijo_id = a.hijo_id
                                  AND j.tipo = a.tipo AND j.fuente_id = %s)""", (FUENTE, FUENTE))
        nuevas = cur.rowcount
        cur.execute("""
            SELECT r.tipo, count(DISTINCT (r.esquema, r.codigo)),
                   count(DISTINCT (r.esquema, r.codigo)) FILTER (
                       WHERE r.pais_id IS NOT NULL AND r.hijo_id IS NOT NULL
                         AND r.pais_id <> r.hijo_id),
                   (SELECT count(*) FROM tmp_soberania_aristas a WHERE a.tipo = r.tipo)
              FROM tmp_soberania_res r GROUP BY r.tipo ORDER BY 1""")
        por_tipo = {t: {"filas": int(f), "resueltas": int(r), "aristas": int(a)}
                    for t, f, r, a in cur.fetchall()}
    return {"por_tipo": por_tipo, "nuevas": nuevas, "borradas": borradas,
            "sin_resolver": sin_resolver}
