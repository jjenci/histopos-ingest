"""Candidatas de una entidad por territorio (migración 171), fuera de la migración.

La 171 crea `geo.entidad_equivalencia` y `geo.entidad.canonica_id` y deja la FK y el CHECK de
`canonica_id` `NOT VALID`; no calcula ni acepta nada (bajo su ACCESS EXCLUSIVE de `geo.entidad`
solo hay catálogo y un índice). El cálculo va aquí, con `geo.calcular_equivalencias`:

* `iso_3166_2` de todo el mundo, en una transacción (recorre `world.admin_area`);
* `iou` país a país (`geo.paises_a_comparar()`: los que tienen unidades de dos cartografías a una
  profundidad), un COMMIT por país: cada transacción solo escribe filas de
  `geo.entidad_equivalencia` y lee contornos, y la web sigue leyendo;
* los dos VALIDATE de la 171 (SHARE UPDATE EXCLUSIVE: no bloquea lecturas ni escrituras).

`calcular` nunca acepta nada: aceptar es decisión del usuario, con `aceptar` (comando
`equivalencias-aceptar`: las de un criterio en un país; la del plan, EE. UU. por ISO 3166-2) o con
`UPDATE geo.entidad_equivalencia SET aceptada = true …`; el trigger de la 171 pone la canónica.
Aceptar solo bloquea las filas que escribe (las de EE. UU.: 52 de `geo.entidad`). Por diferencia e
idempotente: una segunda pasada no da de alta ni de baja nada.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

CRITERIOS = ("iso_3166_2", "iou")
UMBRAL = 0.95
RESTRICCIONES = ("entidad_canonica_fkey", "entidad_canonica_distinta")
COLUMNAS = ("criterio", "pais_id", "pares", "candidatas", "altas", "bajas", "fallidas")


class SinMigracionError(RuntimeError):
    """Falta la migración 171 (`geo.entidad_equivalencia`)."""


def _exige_migracion(cur: Any) -> None:
    cur.execute("SELECT to_regclass('geo.entidad_equivalencia') IS NOT NULL")
    if not cur.fetchone()[0]:
        raise SinMigracionError("falta la migración 171_entidad_canonica: aplícala antes")


def _pais(cur: Any, token: str) -> int:
    cur.execute("SELECT geo.ubicacion_de(%s)", (token,))
    fila = cur.fetchone()
    if fila is None or fila[0] is None:
        raise ValueError(f"el país {token!r} no resuelve a ninguna entidad")
    return int(fila[0])


def calcular(
    conn: Any,
    criterios: Iterable[str] = CRITERIOS,
    *,
    pais: str | None = None,
    umbral: float = UMBRAL,
    confirmar: bool = True,
    progreso: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Las candidatas de cada criterio y, al final, los VALIDATE de la 171.

    `pais` es un token de `geo.ubicacion_de` (`iso_3166_1_alpha3:ESP`, `id:281531`): solo ese
    país (con iso_3166_2 no se borra ninguna, ver la 171). `confirmar=False` no hace COMMIT
    (todo queda en la transacción de quien llama: tests y simulacro).
    """
    criterios = list(criterios)
    for c in criterios:
        if c not in CRITERIOS:
            raise ValueError(f"criterio desconocido: {c} ({', '.join(CRITERIOS)})")
    if not 0 < umbral <= 1:
        raise ValueError(f"umbral fuera de (0, 1]: {umbral}")
    avisar = progreso or (lambda _texto: None)
    resultado: list[dict[str, Any]] = []
    with conn.cursor() as cur:
        _exige_migracion(cur)
        pais_id = _pais(cur, pais) if pais is not None else None
        for criterio in criterios:
            if criterio == "iou" and pais_id is None:
                cur.execute("SELECT x FROM geo.paises_a_comparar() AS x")
                paises: list[int | None] = [r[0] for r in cur.fetchall()]
            else:
                paises = [pais_id]
            if confirmar:
                conn.commit()
            for p in paises:
                cur.execute("SELECT * FROM geo.calcular_equivalencias(%s, %s, %s)",
                            (criterio, p, umbral))
                fila = dict(zip(COLUMNAS, cur.fetchone(), strict=True))
                resultado.append(fila)
                if confirmar:
                    conn.commit()
                if fila["candidatas"] or fila["bajas"] or fila["fallidas"]:
                    avisar(f"{criterio} país {fila['pais_id'] or 'todos'}: {fila['pares']} pares, "
                           f"{fila['candidatas']} candidatas (+{fila['altas']} −{fila['bajas']}), "
                           f"{fila['fallidas']} fallos de GEOS")
        for nombre in RESTRICCIONES:
            cur.execute(
                "SELECT NOT convalidated FROM pg_constraint"
                " WHERE conrelid = 'geo.entidad'::regclass AND conname = %s", (nombre,))
            fila_r = cur.fetchone()
            if fila_r is None:
                raise SinMigracionError(f"falta la restricción {nombre} de la migración 171")
            if fila_r[0]:
                cur.execute(f"ALTER TABLE geo.entidad VALIDATE CONSTRAINT {nombre}")
                avisar(f"validada {nombre}")
        if confirmar:
            conn.commit()
    return resultado


def aceptar(conn: Any, criterio: str, pais: str, *, confirmar: bool = True) -> int:
    """Acepta las candidatas de un criterio con un lado en un país (`geo.aceptar_equivalencias`):
    la decisión del usuario. De cada entidad, la de mayor medida, si aún no tiene una aceptada;
    el trigger de la 171 pone la canónica (y rechaza cadenas). Devuelve cuántas acepta."""
    if criterio not in CRITERIOS:
        raise ValueError(f"criterio desconocido: {criterio} ({', '.join(CRITERIOS)})")
    with conn.cursor() as cur:
        _exige_migracion(cur)
        cur.execute("SELECT geo.aceptar_equivalencias(%s, %s)", (criterio, _pais(cur, pais)))
        n = int(cur.fetchone()[0])
    if confirmar:
        conn.commit()
    return n


def resumen(conn: Any) -> list[tuple[str, str | None, int, int]]:
    """Candidatas por criterio y país (ISO-3): (criterio, país, total, aceptadas)."""
    with conn.cursor() as cur:
        _exige_migracion(cur)
        cur.execute(
            "SELECT criterio, pais_iso3, count(*)::int, count(*) FILTER (WHERE aceptada)::int"
            "  FROM geo.v_entidad_equivalencia GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2")
        return [tuple(r) for r in cur.fetchall()]
