"""Resincronizar las divisiones del mundo cuando worldgeo cambia padres.

worldgeo (proyecto aparte, `push_a_datamaps.sh`) reescribe `world.admin_area`, con
su `parent_id`, pero no toca `geo.*`: la entidad de cada división, su arista al padre
(`geo.entidad_jerarquia`) y su frontera las pone `geo.sincronizar_admin_area` (131/144), y la
posición en cada cartografía (`geo.ubicacion_nivel`) la deriva `geo.refrescar_niveles` de esas
aristas. Si nadie encadena los tres pasos tras un empuje que cambia padres, las divisiones se
quedan colgando del padre viejo (pasó con 426 el 2026-11-12).

**Desfasada** es una división de `world.admin_area` con padre cuya posición en una cartografía
que sirve su fuente y su nivel (`geo.cartografia_fuente`) no cuelga de la entidad de ese padre.
`desfasadas()` las cuenta por (fuente, país, nivel), que es la tanda de
`geo.sincronizar_admin_area`; `sincronizar()` llama a la función por tanda, con un COMMIT por
tanda (idempotente: una segunda pasada no cambia nada). Lo que va después (niveles y
resoluciones) lo encadena el comando `divisiones-resincronizar`.

La consulta recorre `world.admin_area` entera (~1 M filas): 20-120 s según la carga, solo
lectura.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

#: El esquema de `geo.entidad_codigo` cuyo código es el id de `world.admin_area` (131).
ESQUEMA_ADMIN_AREA = "world_admin_area"

#: Tope de la consulta de desfase (recorre `world.admin_area` entera).
TIEMPO_CONSULTA = "300s"

DESFASE_SQL = f"""
SELECT a.source_id, trim(c.iso_a3) AS iso3, a.level, count(DISTINCT a.id) AS desfasadas
  FROM world.admin_area a
  JOIN world.country c ON c.id = a.country_id
  JOIN geo.cartografia_fuente cf ON cf.fuente_id = a.source_id
   AND a.level BETWEEN cf.profundidad_desde AND cf.profundidad_hasta
  JOIN geo.entidad_codigo ke ON ke.esquema = '{ESQUEMA_ADMIN_AREA}' AND ke.codigo = a.id::text
  JOIN geo.entidad_codigo kp ON kp.esquema = '{ESQUEMA_ADMIN_AREA}'
   AND kp.codigo = a.parent_id::text
  JOIN geo.ubicacion_nivel n ON n.entidad_id = ke.entidad_id
   AND n.cartografia_id = cf.cartografia_id
 WHERE n.padre_id IS DISTINCT FROM kp.entidad_id
 GROUP BY 1, 2, 3
 ORDER BY 1, 2, 3
"""

COLUMNAS_SYNC = ("divisiones", "entidades_nuevas", "casadas_geo", "codigos", "aristas",
                 "fronteras", "etiquetas")


class SinMigracionError(RuntimeError):
    """Faltan la 131 (`geo.sincronizar_admin_area`) o la 169 (`geo.ubicacion_nivel`)."""


@dataclass(frozen=True)
class Tanda:
    """Los argumentos de `geo.sincronizar_admin_area`: `None` = todos."""

    fuente: str | None
    iso3: str | None
    nivel: int | None
    desfasadas: int = 0

    def __str__(self) -> str:
        return f"{self.fuente or '*'} {self.iso3 or '*'} nivel {self.nivel or '*'}"


def _exige_migracion(cur: Any) -> None:
    cur.execute("SELECT to_regprocedure('geo.sincronizar_admin_area(text, text, integer)')"
                " IS NOT NULL AND to_regclass('geo.ubicacion_nivel') IS NOT NULL")
    if not cur.fetchone()[0]:
        raise SinMigracionError("faltan las migraciones 131 (geo.sincronizar_admin_area) y 169 "
                                "(geo.ubicacion_nivel): aplícalas antes")


def desfasadas(conn: Any) -> list[Tanda]:
    """Las tandas con divisiones desfasadas y cuántas. Solo lee; la transacción es de quien
    llama (el tope de tiempo es local a ella)."""
    with conn.cursor() as cur:
        _exige_migracion(cur)
        cur.execute(f"SET LOCAL statement_timeout = '{TIEMPO_CONSULTA}'")
        cur.execute(DESFASE_SQL)
        return [Tanda(f, i, int(n), int(d)) for f, i, n, d in cur.fetchall()]


def cartografias_de(conn: Any, fuentes: Iterable[str]) -> list[str]:
    """Las cartografías que sirven alguna de estas fuentes: las que hay que refrescar."""
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT cf.cartografia_id FROM geo.cartografia_fuente cf"
                    " WHERE cf.fuente_id = ANY(%s) ORDER BY 1", (sorted(set(fuentes)),))
        return [r[0] for r in cur.fetchall()]


def sincronizar(
    conn: Any,
    tandas: Iterable[Tanda],
    *,
    confirmar: bool = True,
    progreso: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """`geo.sincronizar_admin_area` por tanda, con un COMMIT por tanda.

    `confirmar=False` no hace COMMIT (todo queda en la transacción de quien llama: tests).
    """
    avisar = progreso or (lambda _texto: None)
    resultado: list[dict[str, Any]] = []
    with conn.cursor() as cur:
        _exige_migracion(cur)
        for t in tandas:
            cur.execute("SELECT * FROM geo.sincronizar_admin_area(%s, %s, %s)",
                        (t.fuente, t.iso3, t.nivel))
            fila = dict(zip(COLUMNAS_SYNC, cur.fetchone(), strict=True))
            if confirmar:
                conn.commit()
            resultado.append({"tanda": t, **fila})
            avisar(f"{t}: {fila['divisiones']} divisiones, {fila['aristas']} aristas nuevas, "
                   f"{fila['entidades_nuevas']} entidades nuevas, {fila['fronteras']} fronteras")
    return resultado
