"""Carga idempotente de elecciones genéricas (migración 117).

Es la pareja de `sources/elecciones_base.py`: aquello define lo que un adaptador
devuelve; esto lo vuelca en `elections.jurisdiccion / eleccion / circunscripcion /
resultado` y en el modelo único de entidades (`geo.entidad*`, 080).

Vive aparte de `load.py` (1.500 líneas de España) a propósito: todo lo de aquí es
multi-país y no toca `resultado_provincia` ni `codigo_ine`.

Orden de llamada (todo en UNA transacción, el CLI confirma al final):
  upsert_eleccion_generica → upsert_circunscripciones → upsert_partidos_jurisdiccion
  → upsert_resultados_genericos → upsert_participacion_generica → enlazar_parlgov;
  y, aparte, upsert_fronteras.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from datetime import date
from typing import TYPE_CHECKING

import psycopg

from . import load
from .load import _copiar_a_temporal, _geom_to_wkb_hex
from .sources.elecciones_base import (
    Circunscripcion,
    EleccionMeta,
    Fila,
    Forma,
    Participacion,
    Partido,
)

if TYPE_CHECKING:
    from .sources.mir_es import CargaMir

#: `geo.entidad.origen_modelo` de las circunscripciones que crea este cargador.
ORIGEN_CIRCUNSCRIPCION = "elections.circunscripcion"


def upsert_eleccion_generica(
    conn: psycopg.Connection, meta: EleccionMeta, *, publicada: bool = True,
) -> None:
    """Alta/actualización de la elección y su partición dedicada en `resultado`.

    `publicada=False` la deja en **borrador** (`deleted_at = now()`): los datos se
    cargan, pero la app no la lista. Es lo que hace la puerta de licencia de
    `ingest-mir` mientras la evidencia del Ministerio no esté verificada."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO elections.eleccion
                (id, tipo, fecha, denominacion, source_id, jurisdiccion_id,
                 escanos_totales, vueltas, deleted_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN NULL ELSE now() END)
            ON CONFLICT (id) DO UPDATE
               SET tipo = EXCLUDED.tipo,
                   fecha = EXCLUDED.fecha,
                   denominacion = EXCLUDED.denominacion,
                   source_id = EXCLUDED.source_id,
                   jurisdiccion_id = EXCLUDED.jurisdiccion_id,
                   escanos_totales = EXCLUDED.escanos_totales,
                   vueltas = EXCLUDED.vueltas,
                   deleted_at = EXCLUDED.deleted_at
            """,
            (meta.slug, meta.tipo, meta.fecha, meta.denominacion, meta.source_id,
             meta.jurisdiccion_id, meta.escanos_totales, meta.vueltas, publicada),
        )
        cur.execute("SELECT elections.add_resultado_partition(%s)", (meta.slug,))


def _entidad_jurisdiccion(cur: psycopg.Cursor, jurisdiccion_id: str) -> int:
    cur.execute("SELECT entidad_id FROM elections.jurisdiccion WHERE id = %s", (jurisdiccion_id,))
    row = cur.fetchone()
    if row is None:
        raise RuntimeError(
            f"jurisdiccion {jurisdiccion_id!r} no existe: ¿falta la migración 117?"
        )
    return row[0]


def upsert_circunscripciones(
    conn: psycopg.Connection,
    meta: EleccionMeta,
    circunscripciones: Iterable[Circunscripcion],
) -> dict[tuple[str, int], int]:
    """Deja cada circunscripción como entidad del modelo único y como fila de
    `elections.circunscripcion`. Devuelve {(codigo, tier) → entidad_id}.

    - Con `esquema_existente` se REUTILIZA la entidad (un distrito PT, un Land DE):
      solo se le cuelga el código secundario en `meta.esquema_circ`.
    - Sin él se crea la entidad con `origen_modelo='elections.circunscripcion'` y
      `codigo_legacy='<esquema>:<codigo>'` (la UNIQUE de la 080 la hace idempotente),
      más su nodo en `public.entities` (FK diferida) y la arista 'contiene' desde
      la entidad de la jurisdicción (o desde la circunscripción padre si se dio).
    """
    circs = list(circunscripciones)
    ids: dict[tuple[str, int], int] = {}
    with conn.cursor() as cur:
        raiz = _entidad_jurisdiccion(cur, meta.jurisdiccion_id)
        # Primero las que ya existen y las nuevas; los padres se resuelven después,
        # cuando todas tienen id (un Wahlkreis cuelga de un Land del mismo lote).
        for c in circs:
            entidad_id: int | None = None
            if c.esquema_existente is not None:
                esquema, codigo = c.esquema_existente
                cur.execute(
                    "SELECT geo.entidad_por_codigo(%s, %s, %s)", (esquema, codigo, meta.fecha)
                )
                entidad_id = cur.fetchone()[0]
                if entidad_id is None:
                    raise RuntimeError(
                        f"{meta.slug}: no hay entidad con {esquema}={codigo!r} "
                        f"para la circunscripción {c.codigo!r} ({c.nombre})"
                    )
            else:
                legacy = f"{meta.esquema_circ}:{c.codigo}"
                cur.execute(
                    """
                    INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
                    VALUES (%s, 'territorio', %s, %s, %s)
                    ON CONFLICT (origen_modelo, codigo_legacy) DO UPDATE
                       SET nombre = EXCLUDED.nombre, actualizado_en = now()
                    RETURNING id, entity_id
                    """,
                    (str(uuid.uuid4()), c.nombre, ORIGEN_CIRCUNSCRIPCION, legacy),
                )
                entidad_id, entity_uuid = cur.fetchone()
                cur.execute(
                    """
                    INSERT INTO public.entities (id, entity_type)
                    SELECT %s, 'territorio'
                     WHERE NOT EXISTS (SELECT 1 FROM public.entities WHERE id = %s)
                    """,
                    (entity_uuid, entity_uuid),
                )
            # El código en el esquema de la elección, primario solo si la entidad es nuestra.
            cur.execute(
                """
                INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                """,
                (entidad_id, meta.esquema_circ, c.codigo, c.esquema_existente is None),
            )
            ids[(c.codigo, c.tier)] = entidad_id

        for c in circs:
            entidad_id = ids[(c.codigo, c.tier)]
            if c.esquema_existente is None:
                padre = raiz
                if c.codigo_padre is not None:
                    # El padre puede estar en cualquiera de los dos tiers.
                    padre = ids.get((c.codigo_padre, 2), ids.get((c.codigo_padre, 1), raiz))
                cur.execute(
                    """
                    INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
                    VALUES (%s, %s, 'contiene', %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (padre, entidad_id, meta.source_id),
                )
            cur.execute(
                """
                INSERT INTO elections.circunscripcion
                    (eleccion_id, entidad_id, tier, escanos, esquema)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (eleccion_id, entidad_id, tier) DO UPDATE
                   SET escanos = EXCLUDED.escanos, esquema = EXCLUDED.esquema
                """,
                (meta.slug, entidad_id, c.tier, c.escanos, meta.esquema_circ),
            )
    return ids


def upsert_partidos_jurisdiccion(
    conn: psycopg.Connection,
    meta: EleccionMeta,
    partidos: Iterable[Partido],
) -> dict[str, int]:
    """Un `partido` por (jurisdicción, sigla) con `canonico_id = id`, y su
    `candidatura` de ámbito nacional en esta elección. Devuelve {sigla → candidatura_id}."""
    mapa: dict[str, int] = {}
    with conn.cursor() as cur:
        for p in partidos:
            # `canonico_id` es NOT NULL y aquí cada partido es su propio canónico: se
            # reserva el id de la secuencia en el CTE para escribir ambos en el INSERT.
            # Si la fila ya existía, el id reservado se pierde (un hueco en la secuencia).
            cur.execute(
                """
                WITH s AS (SELECT nextval(pg_get_serial_sequence('elections.partido', 'id')) AS id)
                INSERT INTO elections.partido AS p
                    (id, sigla, nombre, color_hex, jurisdiccion_id, canonico_id)
                SELECT s.id, %s, %s, COALESCE(%s, '#888888'), %s, s.id FROM s
                ON CONFLICT (sigla, COALESCE(jurisdiccion_id, '')) DO UPDATE
                   SET nombre = EXCLUDED.nombre,
                       color_hex = COALESCE(%s, p.color_hex),
                       deleted_at = NULL
                RETURNING id
                """,
                (p.sigla[:200], p.nombre[:200], p.color_hex, meta.jurisdiccion_id, p.color_hex),
            )
            partido_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO elections.candidatura
                    (eleccion_id, partido_id, ambito_tipo, ambito_ref_id, sigla_local)
                VALUES (%s, %s, 'nacional', NULL, %s)
                ON CONFLICT (eleccion_id, partido_id, ambito_tipo)
                  WHERE ambito_ref_id IS NULL
                DO UPDATE SET sigla_local = EXCLUDED.sigla_local, deleted_at = NULL
                RETURNING id
                """,
                (meta.slug, partido_id, p.sigla[:200]),
            )
            mapa[p.sigla] = cur.fetchone()[0]
    return mapa


def upsert_resultados_genericos(
    conn: psycopg.Connection,
    meta: EleccionMeta,
    filas: Iterable[Fila],
    mapa_circ: Mapping[tuple[str, int], int],
    mapa_cand: Mapping[str, int],
) -> int:
    """Vuelca las filas en `elections.resultado` (COPY a temporal + un upsert).

    Dos filas de la misma (circunscripción, candidatura, vuelta, tier) se SUMAN
    (dos listas que el adaptador mapeó a la misma sigla); los escaños también,
    salvo que todos sean None, que queda None.
    """
    acc_v: dict[tuple[int, int, int, int], int] = {}
    acc_e: dict[tuple[int, int, int, int], int | None] = {}
    for f in filas:
        clave = (mapa_circ[(f.circ_codigo, f.tier)], mapa_cand[f.sigla], f.vuelta, f.tier)
        acc_v[clave] = acc_v.get(clave, 0) + f.votos
        if f.escanos is not None:
            acc_e[clave] = (acc_e.get(clave) or 0) + f.escanos
        else:
            acc_e.setdefault(clave, None)
    with conn.cursor() as cur:
        _copiar_a_temporal(
            cur, "tmp_resultado_generico",
            "ord integer, entidad_id bigint, candidatura_id integer, votos bigint, "
            "escanos smallint, vuelta smallint, tier smallint",
            ((i, ent, cand, votos, acc_e[(ent, cand, vuelta, tier)], vuelta, tier)
             for i, ((ent, cand, vuelta, tier), votos) in enumerate(acc_v.items())),
        )
        cur.execute(
            """
            INSERT INTO elections.resultado
                (eleccion_id, entidad_id, candidatura_id, votos, escanos, vuelta, tier)
            SELECT %s, t.entidad_id, t.candidatura_id, t.votos, t.escanos, t.vuelta, t.tier
              FROM tmp_resultado_generico t
             ORDER BY t.ord
            ON CONFLICT (eleccion_id, entidad_id, candidatura_id, vuelta, tier) DO UPDATE
               SET votos = EXCLUDED.votos, escanos = EXCLUDED.escanos
            """,
            (meta.slug,),
        )
        return cur.rowcount


def borrar_resultados_eleccion(conn: psycopg.Connection, eleccion_id: str) -> int:
    """Vacía los resultados de una elección antes de recargarla: una fuente que deja
    de listar una candidatura no debe dejar su fila vieja."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM elections.resultado WHERE eleccion_id = %s", (eleccion_id,))
        return cur.rowcount


def upsert_participacion_generica(
    conn: psycopg.Connection,
    meta: EleccionMeta,
    filas: Iterable[Participacion],
    mapa_circ: Mapping[tuple[str, int], int],
) -> tuple[int, int]:
    """Deja la participación de la elección en `elections.participacion` (178) tal y como
    la da la fuente: borra la que hubiera y vuelca la nueva (COPY a temporal + un INSERT).
    Una fuente que deja de darla no deja filas viejas. Dos filas de la misma
    (circunscripción, vuelta, tier) son un error del adaptador. Devuelve (borradas,
    escritas). La partición la crea `upsert_eleccion_generica`."""
    vistas: set[tuple[int, int, int]] = set()
    datos: list[tuple] = []
    for p in filas:
        clave = (mapa_circ[(p.circ_codigo, p.tier)], p.vuelta, p.tier)
        if clave in vistas:
            raise ValueError(f"{meta.slug}: participación repetida de {p.circ_codigo!r} "
                             f"(vuelta {p.vuelta}, tier {p.tier})")
        vistas.add(clave)
        datos.append((len(datos), *clave, p.censo, p.votantes, p.votos_validos,
                      p.votos_blancos, p.votos_nulos))
    with conn.cursor() as cur:
        cur.execute("DELETE FROM elections.participacion WHERE eleccion_id = %s", (meta.slug,))
        borradas = cur.rowcount
        if not datos:
            return borradas, 0
        _copiar_a_temporal(
            cur, "tmp_participacion_generica",
            "ord integer, entidad_id bigint, vuelta smallint, tier smallint, censo bigint, "
            "votantes bigint, votos_validos bigint, votos_blancos bigint, votos_nulos bigint",
            datos,
        )
        cur.execute(
            """
            INSERT INTO elections.participacion
                (eleccion_id, entidad_id, vuelta, tier,
                 censo, votantes, votos_validos, votos_blancos, votos_nulos)
            SELECT %s, t.entidad_id, t.vuelta, t.tier,
                   t.censo, t.votantes, t.votos_validos, t.votos_blancos, t.votos_nulos
              FROM tmp_participacion_generica t
             ORDER BY t.ord
            """,
            (meta.slug,),
        )
        return borradas, cur.rowcount


def upsert_fronteras_circunscripcion(
    conn: psycopg.Connection,
    meta: EleccionMeta,
    fuente_id: str,
    formas: Iterable[Forma],
    vigencia_hasta: date | None = None,
) -> tuple[int, list[str]]:
    """Una frontera por circunscripción nueva, con la fuente de la geometría.

    Se cuelga de la entidad que tenga el código en `meta.esquema_circ`; las que no
    casan se devuelven para que el CLI las liste (0 debería ser lo normal). Misma
    guarda `NOT ST_Equals` que `sincronizar_asentamientos`. Devuelve
    (filas escritas, códigos sin entidad).
    """
    escritas = 0
    sin_entidad: list[str] = []
    vigencia = f"[{meta.fecha.isoformat()},{vigencia_hasta.isoformat() if vigencia_hasta else ''})"
    with conn.cursor() as cur:
        for forma in formas:
            cur.execute(
                "SELECT geo.entidad_por_codigo(%s, %s, %s)",
                (meta.esquema_circ, forma.codigo, meta.fecha),
            )
            entidad_id = cur.fetchone()[0]
            if entidad_id is None:
                sin_entidad.append(forma.codigo)
                continue
            cur.execute(
                """
                INSERT INTO geo.entidad_frontera AS f
                       (entidad_id, fuente_id, vigencia, geom, geom_simple,
                        origen_modelo, origen_id)
                SELECT %s, %s, %s::daterange,
                       g.geom,
                       ST_SimplifyPreserveTopology(g.geom, 0.001),
                       %s, %s
                  FROM (SELECT ST_Multi(ST_CollectionExtract(
                               ST_MakeValid(ST_GeomFromEWKB(decode(%s, 'hex'))), 3)) AS geom) g
                ON CONFLICT (origen_modelo, origen_id) DO UPDATE
                   SET geom = EXCLUDED.geom, geom_simple = EXCLUDED.geom_simple,
                       vigencia = EXCLUDED.vigencia, fuente_id = EXCLUDED.fuente_id
                 WHERE NOT ST_Equals(f.geom, EXCLUDED.geom) OR f.vigencia <> EXCLUDED.vigencia
                """,
                (entidad_id, fuente_id, vigencia, ORIGEN_CIRCUNSCRIPCION,
                 f"{meta.esquema_circ}:{forma.codigo}", _geom_to_wkb_hex(forma.geom).decode()),
            )
            escritas += cur.rowcount
    return escritas, sin_entidad


def guardar_evidencia_licencia(
    conn: psycopg.Connection, source_id: str, url: str, texto: str, *, capturado_por: str,
) -> bool:
    """Guarda en `raw.raw_license_evidence` la cita literal de licencia que trae el
    propio fichero (la 2ª línea del kerg2 alemán). Mismo guardia `NOT EXISTS
    (source_id, evidence_url)` que `licencias_serie.cargar_evidencia`: la tabla no
    tiene UNIQUE y un ON CONFLICT no dispararía nunca. Devuelve si escribió."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO raw.raw_license_evidence
                (source_id, evidence_url, license_name, license_text, attribution_text, captured_by)
            SELECT %s, %s, s.license, %s, s.provider || ' — ' || s.name, %s
              FROM raw.raw_sources s
             WHERE s.source_id = %s
               AND NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence
                                WHERE source_id = %s AND evidence_url = %s)
            """,
            (source_id, url, texto[:4000], capturado_por, source_id, source_id, url),
        )
        return cur.rowcount > 0


def enlazar_parlgov(conn: psycopg.Connection, meta: EleccionMeta) -> dict[str, int]:
    """Enlace informativo con ParlGov si sus tablas (073, solo en la BD dev) existen:
    la elección por (país, fecha ± 1 día) y los partidos por `party_name_short`
    dentro del país. Si no existen, no hace nada. Devuelve conteos."""
    n = {"eleccion": 0, "partidos": 0}
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('elections.eleccion_mundo') IS NOT NULL")
        if not cur.fetchone()[0]:
            return n
        cur.execute(
            """
            UPDATE elections.eleccion e
               SET parlgov_election_id = m.election_id
              FROM elections.eleccion_mundo m, world.country wc,
                   elections.jurisdiccion j, geo.entidad_codigo c
             WHERE e.id = %s
               AND wc.id = m.pais_id
               AND j.id = e.jurisdiccion_id
               AND c.entidad_id = j.entidad_id AND c.esquema = 'iso_3166_1_alpha3'
               AND upper(wc.iso_a3) = c.codigo
               AND abs(m.fecha - e.fecha) <= 1
            """,
            (meta.slug,),
        )
        n["eleccion"] = cur.rowcount
        cur.execute(
            """
            UPDATE elections.partido p
               SET parlgov_party_id = x.party_id
              FROM (
                SELECT p2.id, min(pm.party_id) AS party_id
                  FROM elections.partido p2
                  JOIN elections.jurisdiccion j ON j.id = p2.jurisdiccion_id
                  JOIN geo.entidad_codigo c
                    ON c.entidad_id = j.entidad_id AND c.esquema = 'iso_3166_1_alpha3'
                  JOIN world.country wc ON upper(wc.iso_a3) = c.codigo
                  JOIN elections.partido_mundo pm
                    ON pm.pais_id = wc.id
                   AND upper(pm.party_name_short) = upper(p2.sigla)
                 WHERE p2.jurisdiccion_id = %s AND p2.parlgov_party_id IS NULL
                 GROUP BY p2.id
                HAVING count(DISTINCT pm.party_id) = 1
              ) x
             WHERE p.id = x.id
            """,
            (meta.jurisdiccion_id,),
        )
        n["partidos"] = cur.rowcount
    return n


# ── España fuera del Congreso (155-157, `ingest-mir`) ────────────────────────


def licencia_publicable(conn: psycopg.Connection, source_id: str) -> tuple[bool, str]:
    """La puerta de publicación de `ingest-mir`: ¿se puede publicar lo que se cargue?

    Se publica en dos casos:
    - `licencia_clasificacion = 'evidencia'`, con `licencia_evidencia_id` y esa
      evidencia **no** marcada `metadata.verificado = false`;
    - `licencia_clasificacion = 'manual'` (decisión del dueño registrada en el
      catálogo) con los cuatro flags no nulos y `redistribuible = true`.
    `inferida` y sin clasificar no publican: la elección se carga en borrador.
    Devuelve (publicable, motivo legible)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.licencia_clasificacion, s.licencia_evidencia_id,
                   e.metadata ->> 'verificado',
                   s.redistribuible, s.derivable, s.comercial, s.copyleft
              FROM raw.raw_sources s
              LEFT JOIN raw.raw_license_evidence e ON e.id = s.licencia_evidencia_id
             WHERE s.source_id = %s
            """,
            (source_id,),
        )
        row = cur.fetchone()
    if row is None:
        return False, f"{source_id} no está en raw.raw_sources"
    clasificacion, evidencia_id, verificado, *flags = row
    if clasificacion == "manual":
        if any(f is None for f in flags):
            return False, "licencia 'manual' con algún flag sin rellenar"
        if flags[0] is not True:
            return False, "licencia 'manual' con redistribuible = false"
        return True, "clasificada a mano por el dueño"
    if clasificacion != "evidencia":
        return False, (
            f"licencia_clasificacion={clasificacion!r} (hace falta 'evidencia' o 'manual')")
    if evidencia_id is None:
        return False, "sin licencia_evidencia_id"
    if verificado == "false":
        return False, f"la evidencia {evidencia_id} está marcada verificado=false"
    return True, f"evidencia {evidencia_id}"


def borrar_desglose_es(conn: psycopg.Connection, eleccion_id: str) -> int:
    """Vacía el desglose español de una elección (provincia, municipio, censo) antes
    de recargarlo. Solo para las elecciones de `ingest-mir`: el Congreso no pasa por aquí."""
    n = 0
    with conn.cursor() as cur:
        for tabla in ("resultado_provincia", "resultado_municipio", "censo_participacion"):
            cur.execute(f"DELETE FROM elections.{tabla} WHERE eleccion_id = %s", (eleccion_id,))
            n += cur.rowcount
    return n


def upsert_candidaturas_es(
    conn: psycopg.Connection,
    eleccion_id: str,
    reps: Mapping[str, str],
    nombres: Mapping[str, str],
    locales: Mapping[str, str],
) -> dict[str, int]:
    """Candidaturas de una elección española que no es el Congreso.

    `reps` = {código MIR representativo → sigla}. Los que no están en `locales` van al
    catálogo español (`jurisdiccion_id IS NULL`, la misma fila que en el Congreso, con
    su color y su canónico) con candidatura de ámbito nacional. Los de `locales`
    (listas de un solo municipio) van a un partido de ES-MU por sigla y a una
    candidatura de ámbito 'municipio' (`ambito_ref_id` = geo.municipio.id). Un
    partido nuevo nace con `canonico_id = id` (NOT NULL). Devuelve {rep → candidatura_id}."""
    mapa: dict[str, int] = {}
    with conn.cursor() as cur:
        municipio_id: dict[str, int] = {}
        if locales:
            cur.execute("SELECT codigo_ine, id FROM geo.municipio WHERE codigo_ine = ANY(%s)",
                        (sorted(set(locales.values())),))
            municipio_id = {c.strip(): i for c, i in cur.fetchall()}
            faltan = sorted(set(locales.values()) - set(municipio_id))
            if faltan:
                raise RuntimeError(f"{eleccion_id}: municipios sin geo.municipio: {faltan[:20]}")
        for rep, sigla in reps.items():
            local = rep in locales
            jurisdiccion = "ES-MU" if local else None
            cur.execute(
                """
                SELECT id FROM elections.partido
                 WHERE sigla = %s AND COALESCE(jurisdiccion_id, '') = COALESCE(%s, '')
                """,
                (sigla, jurisdiccion),
            )
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    """
                    WITH s AS (
                        SELECT nextval(pg_get_serial_sequence('elections.partido', 'id')) AS id)
                    INSERT INTO elections.partido (id, sigla, nombre, jurisdiccion_id, canonico_id)
                    SELECT s.id, %s, %s, %s, s.id FROM s
                    RETURNING id
                    """,
                    (sigla, (nombres.get(rep) or sigla)[:200], jurisdiccion),
                )
                row = cur.fetchone()
            partido_id = row[0]
            if local:
                # El ámbito también como entidad del modelo único (178, ING-52).
                cur.execute(
                    """
                    INSERT INTO elections.candidatura
                        (eleccion_id, partido_id, ambito_tipo, ambito_ref_id, sigla_local,
                         ambito_entidad_id)
                    VALUES (%s, %s, 'municipio', %s, %s,
                            (SELECT en.id FROM geo.entidad en
                              WHERE en.origen_modelo = 'geo.municipio'
                                AND en.codigo_legacy = %s::text))
                    ON CONFLICT (eleccion_id, partido_id, ambito_tipo, ambito_ref_id)
                    DO UPDATE SET sigla_local = EXCLUDED.sigla_local, deleted_at = NULL,
                                  ambito_entidad_id = EXCLUDED.ambito_entidad_id
                    RETURNING id
                    """,
                    (eleccion_id, partido_id, municipio_id[locales[rep]], sigla,
                     municipio_id[locales[rep]]),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO elections.candidatura
                        (eleccion_id, partido_id, ambito_tipo, ambito_ref_id, sigla_local)
                    VALUES (%s, %s, 'nacional', NULL, %s)
                    ON CONFLICT (eleccion_id, partido_id, ambito_tipo)
                      WHERE ambito_ref_id IS NULL
                    DO UPDATE SET sigla_local = EXCLUDED.sigla_local, deleted_at = NULL
                    RETURNING id
                    """,
                    (eleccion_id, partido_id, sigla),
                )
            mapa[rep] = cur.fetchone()[0]
    return mapa


def entidades_faltantes(
    conn: psycopg.Connection, meta: EleccionMeta, circunscripciones: Iterable[Circunscripcion],
) -> list[str]:
    """Las circunscripciones que dicen reutilizar una entidad (`esquema_existente`) y
    no la encuentran. Se comprueba todo de una vez antes de cargar, para abortar con
    la lista entera (un municipio histórico sin entidad) y no con el primero."""
    pares = [c.esquema_existente for c in circunscripciones if c.esquema_existente]
    if not pares:
        return []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT x.esquema, x.codigo
              FROM unnest(%s::text[], %s::text[]) AS x(esquema, codigo)
             WHERE geo.entidad_por_codigo(x.esquema, x.codigo, %s) IS NULL
            """,
            ([e for e, _ in pares], [c for _, c in pares], meta.fecha),
        )
        return [f"{e}:{c}" for e, c in cur.fetchall()]


def fijar_reglas_circunscripcion(
    conn: psycopg.Connection,
    meta: EleccionMeta,
    mapa_circ: Mapping[tuple[str, int], int],
    reglas: Mapping[tuple[str, int], tuple[str | None, int | None]],
) -> int:
    """`circunscripcion.metodo` y `votos_por_elector` (156) de cada circunscripción
    que los tenga. Un único UPDATE desde una temporal (COPY): en municipales son 8.000."""
    filas = [(mapa_circ[k], k[1], metodo, votos)
             for k, (metodo, votos) in reglas.items() if k in mapa_circ]
    if not filas:
        return 0
    with conn.cursor() as cur:
        _copiar_a_temporal(
            cur, "tmp_regla_circ",
            "entidad_id bigint, tier smallint, metodo text, votos_por_elector smallint",
            filas,
        )
        cur.execute(
            """
            UPDATE elections.circunscripcion ci
               SET metodo = t.metodo, votos_por_elector = t.votos_por_elector
              FROM tmp_regla_circ t
             WHERE ci.eleccion_id = %s AND ci.entidad_id = t.entidad_id AND ci.tier = t.tier
            """,
            (meta.slug,),
        )
        return cur.rowcount


def upsert_fronteras_union_municipios(
    conn: psycopg.Connection,
    meta: EleccionMeta,
    grupos: Mapping[str, Iterable[str]],
) -> tuple[int, list[str]]:
    """Frontera de las circunscripciones que son unión de municipios (las islas del
    Senado): `ST_Union` de `geo.municipio.geom`, con la fuente de la geometría
    municipal (`geo.nivel`). Sin vigencia: una isla no cambia de forma entre
    elecciones. Misma guarda `NOT ST_Equals` que `upsert_fronteras_circunscripcion`.
    Devuelve (filas escritas, códigos sin entidad o sin municipios con geometría)."""
    escritas = 0
    sin: list[str] = []
    with conn.cursor() as cur:
        for codigo, municipios in grupos.items():
            cur.execute(
                "SELECT geo.entidad_por_codigo(%s, %s, %s)", (meta.esquema_circ, codigo, meta.fecha)
            )
            entidad_id = cur.fetchone()[0]
            if entidad_id is None:
                sin.append(codigo)
                continue
            cur.execute(
                """
                INSERT INTO geo.entidad_frontera AS f
                       (entidad_id, fuente_id, geom, geom_simple, origen_modelo, origen_id)
                SELECT %s,
                       COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'municipio'),
                                'ign_cnig_lineas_limite'),
                       g.geom, ST_SimplifyPreserveTopology(g.geom, 0.001), %s, %s
                  FROM (SELECT ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_Union(m.geom)), 3))
                               AS geom
                          FROM geo.municipio m
                         WHERE m.codigo_ine = ANY(%s) AND m.deleted_at IS NULL) g
                 WHERE g.geom IS NOT NULL
                ON CONFLICT (origen_modelo, origen_id) DO UPDATE
                   SET geom = EXCLUDED.geom, geom_simple = EXCLUDED.geom_simple,
                       fuente_id = EXCLUDED.fuente_id
                 WHERE NOT ST_Equals(f.geom, EXCLUDED.geom)
                """,
                (entidad_id, ORIGEN_CIRCUNSCRIPCION, f"{meta.esquema_circ}:{codigo}",
                 sorted(municipios)),
            )
            n = cur.rowcount
            escritas += n
            if n == 0:
                # 0 filas: o ya estaba igual (bien) o no había geometría que unir.
                cur.execute(
                    "SELECT 1 FROM geo.entidad_frontera"
                    " WHERE origen_modelo = %s AND origen_id = %s",
                    (ORIGEN_CIRCUNSCRIPCION, f"{meta.esquema_circ}:{codigo}"),
                )
                if cur.fetchone() is None:
                    sin.append(codigo)
    return escritas, sin


def cargar_mir_es(
    conn: psycopg.Connection, carga: CargaMir, *, publicada: bool,
) -> dict[str, int]:
    """Vuelca una `CargaMir` (Senado, europeas o municipales) en UNA transacción que
    confirma quien llama: la elección (en borrador si no es `publicada`), sus
    candidaturas, el desglose español de siempre (resultado_provincia/municipio y
    censo, por `eleccion_id`) y la parte genérica (circunscripción con su regla y
    resultado). Aborta, sin escribir nada más, si alguna circunscripción no tiene
    entidad. Devuelve conteos."""
    meta = carga.meta
    faltan = entidades_faltantes(conn, meta, carga.circunscripciones)
    if faltan:
        raise RuntimeError(
            f"{meta.slug}: {len(faltan)} circunscripciones sin entidad en el modelo único: "
            f"{faltan[:20]}"
        )
    upsert_eleccion_generica(conn, meta, publicada=publicada)
    nombres = {r: carga.candidaturas[r].denominacion for r in carga.reps if r in carga.candidaturas}
    mapa_cand = upsert_candidaturas_es(conn, meta.slug, carga.reps, nombres, carga.locales)
    n: dict[str, int] = {"candidaturas": len(mapa_cand)}
    n["desglose_borrado"] = borrar_desglose_es(conn, meta.slug)
    with conn.cursor() as cur:
        cur.execute("SELECT elections.add_eleccion_partition(%s)", (meta.slug,))
    n["resultado_municipio"] = load.upsert_resultados_municipio(
        conn, meta.slug, carga.votos_municipio, mapa_cand)
    n["resultado_provincia"] = load.upsert_resultados_provincia(
        conn, meta.slug, carga.votos_provincia, carga.escanos_provincia, mapa_cand)
    n["censo_municipio"] = load.upsert_censo_municipio(conn, meta.slug, carga.totales_municipio)
    n["censo_provincia"] = load.upsert_censo_provincia(conn, meta.slug, carga.totales_provincia)
    mapa_circ = upsert_circunscripciones(conn, meta, carga.circunscripciones)
    n["circunscripciones"] = len(mapa_circ)
    n["reglas_circunscripcion"] = fijar_reglas_circunscripcion(
        conn, meta, mapa_circ, carga.reglas_circ)
    n["resultado_previo_borrado"] = borrar_resultados_eleccion(conn, meta.slug)
    n["resultado"] = upsert_resultados_genericos(conn, meta, carga.filas, mapa_circ, mapa_cand)
    return n
