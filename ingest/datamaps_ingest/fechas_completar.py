"""Relleno de `indicadores.observacion.fecha` tras la migración 176: `fechas-completar`.

La 176 deja la fecha obligatoria para lo nuevo (trigger + `CHECK ... NOT VALID`) pero no toca
las filas de antes: en la BD del PC, 2.603.520 observaciones sin fecha (anuales). Rellenarlas
dentro de la migración retendría su ACCESS EXCLUSIVE mientras se reescriben millones de filas.
Aquí, aparte y por lotes:

* Recorre `observacion` por rangos de `id` (la clave primaria) de `lote` FILAS cada uno (el
  rango acaba en el id de la fila número `lote`), y en cada uno pone
  `fecha = indicadores.fecha_de_periodo(periodo)` donde es NULL. Un COMMIT por lote: lo hecho se
  queda aunque el comando se corte.
* Sin bloquear lecturas: un UPDATE toma ROW EXCLUSIVE sobre la tabla y el lock de cada fila que
  cambia; las lecturas no esperan. TODAS sus consultas (los límites de la tabla, el final de cada
  lote, el lote y el recuento final) van con `lock_timeout` corto, cada una en su transacción:
  si un ACCESS EXCLUSIVE ajeno tiene la tabla o una carga tiene bloqueadas filas del rango, se
  deshace y se reintenta tras una pausa; si no hay manera, el comando para y dice desde qué id
  relanzarlo. Nunca se queda en la cola de un lock.
* Idempotente y reanudable: solo toca `fecha IS NULL`, así que relanzarlo no reescribe nada; un
  lote sin nulas cuesta una lectura de su rango por la clave primaria. Para no releer lo ya hecho,
  `--desde-id` con el id que dio el último lote.
* Lo que `fecha_de_periodo` no sabe convertir (devuelve NULL) se queda NULL y sale en la lista
  final, con su recuento: arreglarlo es cosa de quien cargó esa etiqueta.

Al final cuenta las nulas que quedan en toda la tabla (una pasada secuencial de lectura): tienen
que ser 0 para la 177. No hace VACUUM: cada fila rellenada deja una versión muerta (y entradas
nuevas en los índices, porque `fecha` está en `ix_observacion_serie_fecha`), así que tras rellenar
millones conviene `VACUUM (ANALYZE) indicadores.observacion`.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

LOTE = 100_000
LOCK_TIMEOUT = "2s"
INTENTOS = 5
PAUSA = 2.0

FUNCION = "indicadores.fecha_de_periodo(text)"

# El final del lote: el id de la fila número `lote` a partir de `desde` (exclusive), por la
# clave primaria (sin leer el montón de las filas, salvo la comprobación de visibilidad).
FIN_DE_LOTE = """
    SELECT id FROM indicadores.observacion WHERE id > %s ORDER BY id OFFSET %s LIMIT 1
"""

# Un lote: las nulas del rango con su fecha calculada; se rellenan las que tienen fecha y se
# cuentan por etiqueta las que no. `o.fecha IS NULL` también en el UPDATE: si otra transacción
# la rellenó entre medias, no se pisa.
LOTE_SQL = """
    WITH c AS MATERIALIZED (
        SELECT id, periodo, indicadores.fecha_de_periodo(periodo) AS f
          FROM indicadores.observacion
         WHERE id > %(desde)s AND id <= %(hasta)s AND fecha IS NULL
    ), u AS (
        UPDATE indicadores.observacion o SET fecha = c.f
          FROM c
         WHERE o.id = c.id AND c.f IS NOT NULL AND o.fecha IS NULL
        RETURNING 1
    )
    SELECT (SELECT count(*) FROM u),
           (SELECT count(*) FROM c WHERE c.f IS NOT NULL),
           coalesce((SELECT jsonb_object_agg(periodo, n)
                       FROM (SELECT periodo, count(*) AS n FROM c WHERE c.f IS NULL
                              GROUP BY periodo) s), '{}'::jsonb)
"""

# Simulacro: lo mismo sin el UPDATE.
LOTE_SIMULACRO_SQL = """
    WITH c AS MATERIALIZED (
        SELECT periodo, indicadores.fecha_de_periodo(periodo) AS f
          FROM indicadores.observacion
         WHERE id > %(desde)s AND id <= %(hasta)s AND fecha IS NULL
    )
    SELECT 0::bigint,
           (SELECT count(*) FROM c WHERE c.f IS NOT NULL),
           coalesce((SELECT jsonb_object_agg(periodo, n)
                       FROM (SELECT periodo, count(*) AS n FROM c WHERE c.f IS NULL
                              GROUP BY periodo) s), '{}'::jsonb)
"""

# Las nulas que quedan en toda la tabla, por etiqueta (una pasada secuencial).
QUEDAN_SQL = """
    SELECT periodo, count(*) FROM indicadores.observacion WHERE fecha IS NULL
     GROUP BY periodo ORDER BY count(*) DESC, periodo
"""


class SinMigracionError(RuntimeError):
    """Falta la migración 176 (`indicadores.fecha_de_periodo`)."""


class TablaOcupadaError(RuntimeError):
    """Un lote no consiguió sus filas en ningún intento (una carga las tiene bloqueadas)."""


@dataclass
class Resultado:
    """Lo que hizo (o haría, en simulacro) `completar`."""

    rellenadas: int = 0
    # Nulas con fecha calculable (en simulacro, las que se rellenarían).
    convertibles: int = 0
    # Etiqueta -> filas que fecha_de_periodo no sabe convertir, de los lotes recorridos.
    sin_convertir: Counter[str] = field(default_factory=Counter)
    lotes: int = 0
    ultimo_id: int | None = None           # el último id recorrido
    quedan: int | None = None              # nulas en toda la tabla al acabar (None: sin recuento)
    quedan_por_etiqueta: Counter[str] = field(default_factory=Counter)
    segundos: float = 0.0
    segundos_por_lote: list[float] = field(default_factory=list)


def _es_lock(exc: BaseException) -> bool:
    return getattr(exc, "sqlstate", None) == "55P03"  # lock_not_available


def _con_reintento(
    conn: Any,
    paso: Callable[[Any], Any],
    *,
    confirmar: bool,
    confirmar_al_final: bool,
    lock_timeout: str,
    intentos: int,
    pausa: float,
    avisar: Callable[[str], None],
    que: str,
    relanzar: str,
) -> Any:
    """Una consulta (o varias) del comando en su propia transacción, con `lock_timeout`.

    `paso(cur)` hace el trabajo y devuelve su resultado. Si choca con un lock (55P03), deshace,
    espera `pausa` y repite, hasta `intentos` veces; agotados, `TablaOcupadaError` con `que` y
    `relanzar` (lo que hay que hacer para seguir). Al acabar, COMMIT si `confirmar_al_final`; si
    no, ROLLBACK (las lecturas). `confirmar=False` (los tests): ni COMMIT, ni ROLLBACK, ni
    reintento; todo en la transacción de quien llama.
    """
    n_intentos = 0
    while True:
        n_intentos += 1
        try:
            with conn.cursor() as cur:
                cur.execute(f"SET LOCAL lock_timeout = '{lock_timeout}'")
                resultado = paso(cur)
            if confirmar:
                if confirmar_al_final:
                    conn.commit()
                else:
                    conn.rollback()
            return resultado
        except Exception as exc:
            if not (confirmar and _es_lock(exc)):
                raise
            conn.rollback()
            if n_intentos >= intentos:
                raise TablaOcupadaError(
                    f"{que}: indicadores.observacion o sus filas siguen bloqueadas tras "
                    f"{intentos} intentos (un ACCESS EXCLUSIVE ajeno, una carga). {relanzar}"
                ) from exc
            avisar(f"{que}: tabla o filas ocupadas, reintento {n_intentos}/{intentos - 1} en "
                   f"{pausa:g} s")
            time.sleep(pausa)


def completar(
    conn: Any,
    *,
    lote: int = LOTE,
    desde_id: int | None = None,
    hasta_id: int | None = None,
    simulacro: bool = False,
    recontar: bool = True,
    confirmar: bool = True,
    intentos: int = INTENTOS,
    pausa: float = PAUSA,
    lock_timeout: str = LOCK_TIMEOUT,
    progreso: Callable[[str], None] | None = None,
) -> Resultado:
    """Rellena `fecha` donde es NULL, por lotes de `lote` filas en orden de `id`.

    `desde_id`: empezar por ese id (incluido); por defecto, el primero de la tabla.
    `hasta_id`: parar tras ese id (para probar; por defecto, hasta el final).
    `simulacro`: no escribe; cuenta lo que haría. `recontar`: al final, contar las nulas de TODA
    la tabla (no solo del rango recorrido). `confirmar=False` no hace COMMIT ni reintenta (todo
    queda en la transacción de quien llama: para los tests). Cada consulta lleva `lock_timeout`;
    sin el lock tras `intentos`, `TablaOcupadaError` con el `--desde-id` para seguir (lo hecho
    hasta el lote anterior queda confirmado).
    """
    if lote < 1:
        raise ValueError("el lote tiene que ser de al menos una fila")
    if intentos < 1:
        raise ValueError("hace falta al menos un intento")
    avisar = progreso or (lambda _texto: None)
    r = Resultado()
    t_inicio = time.monotonic()
    comun = {"confirmar": confirmar, "lock_timeout": lock_timeout, "intentos": intentos,
             "pausa": pausa, "avisar": avisar}

    def limites(cur: Any) -> tuple[Any, Any]:
        cur.execute("SELECT to_regprocedure(%s) IS NOT NULL", (FUNCION,))
        if not cur.fetchone()[0]:
            raise SinMigracionError("falta la migración 176: no está indicadores.fecha_de_periodo")
        cur.execute("SELECT min(id), max(id) FROM indicadores.observacion")
        return cur.fetchone()

    relanzar_igual = ("No se ha hecho nada: relanza el comando"
                      + (f" con --desde-id {desde_id}" if desde_id is not None else "") + ".")
    minimo, maximo = _con_reintento(conn, limites, confirmar_al_final=False,
                                    que="límites de la tabla", relanzar=relanzar_igual, **comun)
    if minimo is None:
        avisar("indicadores.observacion está vacía")
        desde = maximo = 0
    else:
        desde = (desde_id if desde_id is not None else minimo) - 1
        if hasta_id is not None:
            maximo = min(maximo, hasta_id)
    sql = LOTE_SIMULACRO_SQL if simulacro else LOTE_SQL

    while desde < maximo:
        relanzar = f"Lo anterior está confirmado: relanza con --desde-id {desde + 1}."

        def un_lote(cur: Any, desde: int = desde) -> tuple[int, int, int, Any]:
            # El final del lote y el lote, en la misma transacción y con el mismo lock_timeout.
            cur.execute(FIN_DE_LOTE, (desde, lote - 1))
            fila = cur.fetchone()
            hasta = min(fila[0] if fila else maximo, maximo)
            cur.execute(sql, {"desde": desde, "hasta": hasta})
            return (hasta, *cur.fetchone())

        t0 = time.monotonic()
        hasta, rellenadas, convertibles, sin = _con_reintento(
            conn, un_lote, confirmar_al_final=not simulacro,
            que=f"lote desde el id {desde + 1}", relanzar=relanzar, **comun)
        dt = time.monotonic() - t0
        r.lotes += 1
        r.rellenadas += rellenadas
        r.convertibles += convertibles
        r.sin_convertir.update(sin or {})
        r.ultimo_id = hasta
        r.segundos_por_lote.append(round(dt, 3))
        avisar(f"lote {r.lotes}: ids {desde + 1}–{hasta}, "
               + (f"se rellenarían {convertibles}" if simulacro else f"{rellenadas} rellenadas")
               + (f", {sum((sin or {}).values())} sin convertir" if sin else "")
               + f" ({dt:.2f} s; para reanudar después de este: --desde-id {hasta + 1})")
        desde = hasta

    if recontar:
        def quedan(cur: Any) -> list[tuple[str, int]]:
            cur.execute(QUEDAN_SQL)
            return cur.fetchall()

        filas = _con_reintento(
            conn, quedan, confirmar_al_final=False, que="recuento final",
            relanzar=(f"El relleno ha terminado; para solo recontar, relanza con --desde-id "
                      f"{maximo + 1}."), **comun)
        r.quedan_por_etiqueta = Counter({p: n for p, n in filas})
        r.quedan = sum(r.quedan_por_etiqueta.values())
    r.segundos = round(time.monotonic() - t_inicio, 2)
    return r
