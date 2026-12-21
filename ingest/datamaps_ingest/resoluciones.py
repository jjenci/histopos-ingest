"""Geometría a varias resoluciones (migración 170): el relleno de `geo.frontera_resolucion`.

La 170 crea la tabla vacía (en una BD grande) y el trigger que mantiene al día lo ya calculado;
calcular ~60 M puntos crudos a doce tolerancias dentro de la migración la tendría abierta muchos
minutos. Así que el relleno va aquí, fuente a fuente, en lotes de ~2 M puntos crudos con un
COMMIT por lote: cada lote es una transacción de segundos que escribe en
`geo.frontera_resolucion` y solo bloquea (FOR KEY SHARE, por la FK) las filas de
`geo.entidad_frontera` del lote; la web sigue leyendo.

Por diferencia: un lote solo toma fronteras poligonales sin fila nativa (las nuevas desde el
último refresco) o en geo.frontera_resolucion_cola (las que cambiaron en una sentencia de más de
50 fronteras, o mientras otro refresco las calculaba), así que una segunda pasada no calcula nada
(segundos: un antijoin por índices). Con `rehacer=True` recalcula
todas (tras cambiar `geo.resolucion`). Si un lote falla (una geometría que GEOS no sabe
simplificar), se repite frontera a frontera y las que fallan se cuentan y se saltan: quedan
pendientes para el siguiente refresco. Antes de empezar se rehace la copia de las subregiones
(`geo.sincronizar_subregion_boundary`). Después de la primera pasada,
`VACUUM ANALYZE geo.frontera_resolucion`.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from typing import Any

LOTE_PUNTOS = 2_000_000


class SinMigracionError(RuntimeError):
    """Falta la migración 170 (`geo.frontera_resolucion`)."""


def _exige_migracion(cur: Any) -> None:
    cur.execute("SELECT to_regclass('geo.frontera_resolucion') IS NOT NULL")
    if not cur.fetchone()[0]:
        raise SinMigracionError("falta la migración 170_frontera_resoluciones: aplícala antes")


def fuentes_por_defecto(cur: Any) -> list[str]:
    """Las de las cartografías sin fecha (`geo.fuentes_resoluciones()`)."""
    cur.execute("SELECT f FROM geo.fuentes_resoluciones() AS f")
    return [r[0] for r in cur.fetchall()]


def _calcular(cur: Any, ids: list[int]) -> tuple[int, int, int]:
    cur.execute("SELECT fronteras, filas, puntos FROM geo.calcular_resoluciones(%s::bigint[])",
                (ids,))
    f, n, p = cur.fetchone()
    return int(f or 0), int(n or 0), int(p or 0)


# Candado consultivo de sesión: dos refrescos a la vez calcularían las mismas fronteras pendientes
# y chocarían en la PK. Lo toma la conexión principal y lo suelta al cerrarse.
CANDADO = 170_0001


# GEOS con el fallo de TopologyPreservingSimplifier::simplifyRingEndpoint (GH-1107): la quita de
# extremos de anillo llegó en la 3.12.0 (GH-784) y la arregló la 3.12.3 (GH-1110); la 3.13.0 ya
# salió con el arreglo.
GEOS_CON_FALLO = ((3, 12, 0), (3, 12, 3))


class GeosConFalloError(RuntimeError):
    """La GEOS del servidor tumba backends al simplificar (ver GEOS_CON_FALLO)."""


def version_geos(texto: str) -> tuple[int, int, int]:
    """`3.12.2-CAPI-1.18.2` → (3, 12, 2); `3.12.1dev` → (3, 12, 1); `3.12` → (3, 12, 0). Como
    geo.geos_con_fallo (170): las cifras del principio de cada parte, y ceros hasta tres."""
    partes = [re.match(r"\d*", n).group() or "0" for n in texto.split("-", 1)[0].split(".")[:3]]
    a, b, c = (tuple(int(x) for x in partes) + (0, 0, 0))[:3]
    return a, b, c


def geos_con_fallo(texto: str) -> bool:
    desde, hasta = GEOS_CON_FALLO
    return desde <= version_geos(texto) < hasta


class EnMarchaError(RuntimeError):
    """Ya hay otro resoluciones-refrescar en marcha contra esta BD."""


class ServidorCaidoError(RuntimeError):
    """El servidor cortó la conexión a mitad de un lote (un backend que muere: señal 11)."""


def _conexion_viva(conn: Any) -> bool:
    return not getattr(conn, "closed", False) and not getattr(conn, "broken", False)


def refrescar(
    conn: Any,
    fuentes: Iterable[str] | None = None,
    *,
    lote_puntos: int | None = LOTE_PUNTOS,
    rehacer: bool = False,
    confirmar: bool = True,
    conectar: Callable[[], AbstractContextManager[Any]] | None = None,
    permitir_geos_con_fallo: bool = False,
    progreso: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Llena `geo.frontera_resolucion` de unas fuentes (por defecto, `fuentes_por_defecto`).

    `conectar` (el comando la pasa) abre una conexión nueva para cada lote: cada lote empieza en
    un backend recién creado. GEOS 3.12.0-3.12.2 (la de datamaps-db hasta el 2026-11-11) lee un
    segmento ya liberado al quitar extremos de anillo en ST_SimplifyPreserveTopology (GH-1107,
    corregido en 3.12.3 por GH-1110): el resultado de algunas fronteras depende de la memoria del
    backend y a veces el backend muere (señal 11), lo que en la BD de la web reinicia Postgres
    entero. Si aun así cae, se para aquí (ServidorCaidoError) y no se reintenta nada: lo hecho
    queda confirmado y el siguiente refresco sigue donde se quedó. Sin `conectar`, todo va por
    `conn`.

    Medido en una copia de la BD del PC (2026-11-11) con GEOS 3.12.2: el relleno de CGAZ, del
    seccionado y de gbOpen tumbó el backend más de veinte veces, algunas de forma reproducible
    (la sección 0800501003 por TCP, siempre en simplifyRingEndpoint); con GEOS 3.14.1
    (postgis/postgis:16-3.5-alpine, la de datamaps-db desde ese día), ninguna. Así que con una
    GEOS de GEOS_CON_FALLO no empieza (GeosConFalloError) salvo con `permitir_geos_con_fallo`,
    que es para una BD desechable; la misma regla está en SQL (geo.geos_con_fallo, la usa el
    trigger de la 170).

    `confirmar=False` no hace COMMIT ni repite lotes fallidos frontera a frontera (todo queda
    en la transacción de quien llama: tests y simulacro). Devuelve, por fuente: fronteras,
    filas y puntos escritos, lotes, fronteras fallidas y segundos.
    """
    avisar = progreso or (lambda _texto: None)
    resultado: list[dict[str, Any]] = []

    def lote(c: Any, cuenta: dict[str, Any], fuente: str, desde: int | None) -> int | None:
        with c.cursor() as cur:
            cur.execute("SELECT fronteras, hasta FROM geo.lote_resoluciones(%s, %s, %s, %s)",
                        (fuente, desde, lote_puntos, rehacer))
            ids, hasta = cur.fetchone()
            ids = list(ids or [])
            if not ids:
                return hasta
            try:
                f, n, p = _calcular(cur, ids)
                if confirmar:
                    c.commit()
            except Exception as exc:
                if not confirmar:
                    raise
                if not _conexion_viva(c):
                    raise ServidorCaidoError(
                        f"{fuente}: el servidor cortó la conexión simplificando el lote de "
                        f"{len(ids)} fronteras con entidad_id > {desde} (fronteras {min(ids)} a "
                        f"{max(ids)}). No se reintenta: si es la BD de la web, se ha reiniciado. "
                        "Ver la cabecera de resoluciones.py (GEOS 3.12.0-3.12.2, GH-1107)."
                    ) from exc
                c.rollback()
                f = n = p = 0
                for una in ids:
                    try:
                        f1, n1, p1 = _calcular(cur, [una])
                        c.commit()
                        f, n, p = f + f1, n + n1, p + p1
                    except Exception as exc1:  # se informa y se salta
                        if not _conexion_viva(c):
                            raise ServidorCaidoError(
                                f"{fuente}: el servidor cortó la conexión simplificando la "
                                f"frontera {una}. No se reintenta.") from exc1
                        c.rollback()
                        cuenta["fallidas"].append(una)
                        avisar(f"{fuente}: la frontera {una} no se pudo simplificar: "
                               f"{str(exc1).splitlines()[0]}")
            cuenta["fronteras"] += f
            cuenta["filas"] += n
            cuenta["puntos"] += p
            cuenta["lotes"] += 1
            if cuenta["lotes"] % 25 == 0:
                avisar(f"{fuente}: {cuenta['lotes']} lotes, {cuenta['fronteras']} "
                       f"fronteras, {cuenta['filas']} filas")
            return hasta

    with conn.cursor() as cur:
        _exige_migracion(cur)
        cur.execute("SELECT postgis_geos_version()")
        geos = cur.fetchone()[0] or ""
        if geos_con_fallo(geos) and not permitir_geos_con_fallo:
            raise GeosConFalloError(
                f"la GEOS del servidor ({geos}) tumba backends al simplificar (GH-1107, corregido "
                "en 3.12.3): con esta GEOS, en la BD que sirve a la web, cada caída reinicia "
                "Postgres. Actualiza la imagen o rellena en una copia (ver resoluciones.py).")
        if confirmar:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (CANDADO,))
            if not cur.fetchone()[0]:
                raise EnMarchaError("ya hay otro resoluciones-refrescar en marcha contra esta BD")
        lista = list(fuentes) if fuentes is not None else fuentes_por_defecto(cur)
        cur.execute("SELECT geo.sincronizar_subregion_boundary()"
                    " WHERE (SELECT ispopulated FROM pg_catalog.pg_matviews"
                    "         WHERE schemaname = 'world' AND matviewname = 'subregion_boundary')")
        fila = cur.fetchone()
        if fila and fila[0]:
            avisar(f"subregiones: {fila[0]} fronteras copiadas o puestas al día")
    if confirmar:
        conn.commit()
    for fuente in lista:
        t0 = time.monotonic()
        cuenta: dict[str, Any] = {"fuente": fuente, "fronteras": 0, "filas": 0, "puntos": 0,
                                  "lotes": 0, "fallidas": []}
        desde: int | None = None
        while True:
            if conectar is None:
                hasta = lote(conn, cuenta, fuente, desde)
            else:
                with conectar() as nueva:
                    hasta = lote(nueva, cuenta, fuente, desde)
            if hasta is None:
                break
            desde = hasta
        cuenta["segundos"] = round(time.monotonic() - t0, 1)
        resultado.append(cuenta)
        avisar(f"{fuente}: {cuenta['fronteras']} fronteras, {cuenta['filas']} filas, "
               f"{cuenta['puntos']} puntos en {cuenta['lotes']} lotes "
               f"({cuenta['segundos']} s), {len(cuenta['fallidas'])} fallidas")
    return resultado
