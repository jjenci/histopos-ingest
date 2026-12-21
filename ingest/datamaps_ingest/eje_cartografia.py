"""El eje de años de cada cartografía con fecha (`geo.eje_cartografia`, migración 187).

Es una vista materializada que nace vacía: poblarla recorre las lindes de todas las cartografías
con fecha en los ~700 años de la rejilla (`geo.rejilla_anios()`): segundos que dependen de los
datos ingeridos y no van en una migración. La puebla `eje-cartografia-refresh` y la ponen al
día los `hist-*-sync` al terminar. La primera vez es un `REFRESH` normal (bloquea la lectura de
la vista, que aún no se lee porque está vacía); después, `CONCURRENTLY`, que no la bloquea.

La parte de la interpretación por defecto toma el porcentaje de superficie de
`hist.cobertura_anual`: si esa vista no está poblada, el refresco falla con el error de Postgres
y hay que poblarla antes (`hist-ohm-sync` lo hace al terminar).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

VISTA = "geo.eje_cartografia"


def refrescar(conn: Any, progreso: Callable[[str], None] = print) -> dict[str, int] | None:
    """Repuebla `geo.eje_cartografia` y confirma. Devuelve años por cartografía.

    `None` si la BD no tiene la vista (sin la 187): no hay nada que refrescar.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (VISTA,))
        if cur.fetchone()[0] is None:
            progreso(f"  (sin {VISTA}: no se refresca)")
            return None
        cur.execute("SELECT ispopulated FROM pg_matviews "
                    "WHERE schemaname = 'geo' AND matviewname = 'eje_cartografia'")
        poblada = bool(cur.fetchone()[0])
        progreso(f"refrescando {VISTA}{' (concurrente)' if poblada else ''}...")
        cur.execute(f"REFRESH MATERIALIZED VIEW {'CONCURRENTLY ' if poblada else ''}{VISTA}")
        conn.commit()
        cur.execute(f"SELECT cartografia_id, count(*) FROM {VISTA} GROUP BY 1 ORDER BY 1")
        anios = {c: int(n) for c, n in cur.fetchall()}
    for c, n in anios.items():
        progreso(f"  {c}: {n} años")
    return anios
