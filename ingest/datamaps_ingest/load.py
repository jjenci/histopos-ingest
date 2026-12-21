"""Funciones idempotentes de carga a Postgres.

Todas usan ON CONFLICT … DO UPDATE para poder re-ejecutar el bootstrap
sin duplicar datos.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field

import psycopg
from shapely.geometry.base import BaseGeometry
from shapely.wkb import dumps as wkb_dumps

from . import asentamientos_publicar
from .asentamientos import (
    DISTANCIA_RELACION,
    FUENTE_OHM,
    Candidato,
    Lugar,
    grupos_de_fusion,
)
from .seats import ESCANOS_CONGRESO_POR_PROVINCIA
from .sources.esatlas import Feature
from .sources.ign_nomenclator import SOURCE_ID as NGMEP_SOURCE_ID
from .sources.ign_nomenclator import TIPO_MUNICIPIO, Entidad, MunicipioNgmep
from .sources.mir import SOURCE_ID as MIR_SOURCE_ID
from .sources.mir import Candidatura, TotalesMesa

# ── Geo ──────────────────────────────────────────────────────────────────────

def _geom_to_wkb_hex(geom: BaseGeometry) -> bytes:
    # MultiPolygon en SRID 4326. Usamos EWKB con SRID embebido.
    return wkb_dumps(geom, srid=4326, hex=True).encode()


def _copiar_a_temporal(
    cur: psycopg.Cursor, tabla: str, columnas: str, filas: Iterable[tuple]
) -> None:
    """Crea la tabla temporal `tabla` (`columnas` es su DDL) y la llena por COPY.

    Cada fila trae TODAS las columnas, en el orden del DDL. Es para las cargas de
    miles de filas que iban sentencia a sentencia: una ida y vuelta al servidor por
    fila era lo que las hacía lentas. Se borra al confirmar la transacción (ON COMMIT
    DROP) y se rehace si ya existía en la misma.
    """
    cur.execute(f"DROP TABLE IF EXISTS {tabla}")
    cur.execute(f"CREATE TEMP TABLE {tabla} ({columnas}) ON COMMIT DROP")
    with cur.copy(f"COPY {tabla} FROM STDIN") as copy:
        for fila in filas:
            copy.write_row(fila)


def upsert_ccaa(conn: psycopg.Connection, feats: Iterable[Feature]) -> int:
    sql = """
        INSERT INTO geo.comunidad_autonoma (codigo, nombre, geom)
        VALUES (%s, %s, ST_GeomFromEWKB(decode(%s, 'hex')))
        ON CONFLICT (codigo) DO UPDATE
        SET nombre = EXCLUDED.nombre,
            geom   = EXCLUDED.geom
    """
    n = 0
    with conn.cursor() as cur:
        for f in feats:
            cur.execute(sql, (f.codigo, f.nombre, _geom_to_wkb_hex(f.geom).decode()))
            n += 1
    return n


def upsert_provincias(
    conn: psycopg.Connection,
    feats: Iterable[Feature],
    ca_codigo_por_provincia: dict[str, str],
) -> int:
    sql_prov = """
        INSERT INTO geo.provincia (codigo_ine, nombre, ca_id, escanos_congreso, geom)
        SELECT %s, %s, ca.id, %s, ST_GeomFromEWKB(decode(%s, 'hex'))
        FROM geo.comunidad_autonoma ca WHERE ca.codigo = %s
        ON CONFLICT (codigo_ine) DO UPDATE
        SET nombre = EXCLUDED.nombre,
            ca_id  = EXCLUDED.ca_id,
            escanos_congreso = EXCLUDED.escanos_congreso,
            geom   = EXCLUDED.geom
    """
    # `escanos_congreso` es solo la magnitud vigente. El historial por elección
    # (`elections.escanos_circunscripcion`) lo escribe la ingesta del Congreso desde el
    # 07 del MIR (`upsert_escanos_circunscripcion`): escribirlo aquí con la tabla
    # vigente machacaba el de 2004 con el reparto de hoy.
    n = 0
    with conn.cursor() as cur:
        for f in feats:
            ca_cod = ca_codigo_por_provincia.get(f.codigo)
            if not ca_cod:
                continue
            escanos = ESCANOS_CONGRESO_POR_PROVINCIA.get(f.codigo, 0)
            cur.execute(sql_prov, (
                f.codigo, f.nombre, escanos,
                _geom_to_wkb_hex(f.geom).decode(), ca_cod,
            ))
            n += 1
    return n


def upsert_municipios(conn: psycopg.Connection, feats: Iterable[Feature]) -> int:
    sql = """
        INSERT INTO geo.municipio (codigo_ine, nombre, provincia_id, geom)
        SELECT %s, %s, p.id, ST_GeomFromEWKB(decode(%s, 'hex'))
        FROM geo.provincia p WHERE p.codigo_ine = %s
        ON CONFLICT (codigo_ine) DO UPDATE
        SET nombre       = EXCLUDED.nombre,
            provincia_id = EXCLUDED.provincia_id,
            geom         = EXCLUDED.geom
    """
    n = 0
    with conn.cursor() as cur:
        for f in feats:
            # municipio: codigo_ine = prov(2) + mun(3) = 5 dígitos
            cod = f.codigo.zfill(5)
            prov_cod = cod[:2]
            cur.execute(sql, (
                cod, f.nombre, _geom_to_wkb_hex(f.geom).decode(), prov_cod,
            ))
            n += 1
    return n


def upsert_secciones(conn: psycopg.Connection, feats: Iterable[Feature]) -> int:
    """Carga geo.seccion_censal desde el seccionado INE.

    `codigo_ine` = CUSEC (10 díg.); el municipio se resuelve por CUSEC[:5]. Las secciones
    cuyo municipio no exista en geo.municipio no insertan (rowcount 0).

    Va por COPY a una tabla temporal y un único upsert. Queda igual que el upsert
    fila a fila que sustituye: si un código se repite gana su última aparición, las
    filas nuevas entran en el orden de la fuente y la cuenta devuelta suma cada
    aparición cuyo municipio existe.
    """
    with conn.cursor() as cur:
        _copiar_a_temporal(
            cur, "tmp_seccion",
            "ord integer, codigo_ine bpchar, nombre text, wkb text, municipio bpchar",
            ((i, f.codigo, f.nombre, _geom_to_wkb_hex(f.geom).decode(), f.codigo[:5])
             for i, f in enumerate(feats)),
        )
        cur.execute("""
            SELECT count(*) FROM tmp_seccion t
              JOIN geo.municipio m ON m.codigo_ine = t.municipio
        """)
        n = cur.fetchone()[0]
        cur.execute("""
            WITH u AS (
                SELECT DISTINCT ON (t.codigo_ine)
                       t.codigo_ine, t.nombre, t.wkb, t.municipio,
                       min(t.ord) OVER (PARTITION BY t.codigo_ine) AS ord
                  FROM tmp_seccion t
                 ORDER BY t.codigo_ine, t.ord DESC
            )
            INSERT INTO geo.seccion_censal (codigo_ine, nombre, municipio_id, geom)
            SELECT u.codigo_ine, u.nombre, m.id,
                   ST_Multi(ST_CollectionExtract(ST_MakeValid(
                       ST_GeomFromEWKB(decode(u.wkb, 'hex'))), 3))::geometry(MultiPolygon, 4326)
              FROM u JOIN geo.municipio m ON m.codigo_ine = u.municipio
             ORDER BY u.ord
            ON CONFLICT (codigo_ine) DO UPDATE
            SET nombre       = EXCLUDED.nombre,
                municipio_id = EXCLUDED.municipio_id,
                geom         = EXCLUDED.geom
        """)
    return n


# ── Nomenclátor del IGN: entidades de población ──────────────────────────────

@dataclass(frozen=True)
class CargaEntidades:
    """Lo que hizo `upsert_entidades_poblacion` con las entidades leídas."""

    #: Entidades que casaron con un municipio y están en la tabla tras la carga.
    cargadas: int
    #: De ellas, las que se insertaron o cambiaron (0 al repetir la misma vintage).
    escritas: int
    #: Códigos INE de municipio que el NGMEP trae y `geo.municipio` no tiene,
    #: con cuántas entidades se quedan fuera por cada uno.
    sin_municipio: dict[str, int] = field(default_factory=dict)
    #: Entidades sin coordenadas en la fuente (`geom` es NOT NULL: no entran).
    sin_coordenadas: int = 0

    @property
    def descartadas(self) -> int:
        return sum(self.sin_municipio.values()) + self.sin_coordenadas


def upsert_entidades_poblacion(
    conn: psycopg.Connection, entidades: Iterable[Entidad]
) -> CargaEntidades:
    """Carga `geo.entidad_poblacion` desde ENTIDADES.csv del Nomenclátor.

    El municipio se resuelve por `INEMUNI` contra `geo.municipio.codigo_ine`,
    nunca por posición ni por nombre. Una entidad cuyo municipio no exista NO
    inserta y se cuenta: es un descarte esperado (el NGMEP y la cartografía de
    municipios son productos distintos), no un error. `tipo` se copia tal cual.

    Idempotente por `codigo_ine`: el upsert conserva el `id` de la fila, que es
    la clave con la que el modelo único (`geo.entidad.codigo_legacy`) y
    `geo.municipio.entidad_capital_id` apuntan a la entidad. Las filas que ya
    están iguales no se reescriben.

    Va por una tabla temporal y COPY: son ~154.000 filas y, fila a fila, la
    carga tarda minutos.
    """
    # Por código: si la fuente repitiera uno (hoy, cero duplicados), gana el último.
    filas: dict[str, tuple] = {}
    sin_coordenadas = 0
    for e in entidades:
        if e.lon is None or e.lat is None:
            sin_coordenadas += 1
            continue
        filas[e.codigo_ine] = (e.codigo_ine, e.nombre, e.tipo, e.codigo_municipio,
                               e.poblacion, e.altitud_m, e.lon, e.lat)

    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS tmp_ngmep_entidad")
        cur.execute("""
            CREATE TEMP TABLE tmp_ngmep_entidad (
                codigo_ine       text PRIMARY KEY,
                nombre           text NOT NULL,
                tipo             text NOT NULL,
                codigo_municipio text NOT NULL,
                poblacion        integer,
                altitud          integer,
                lon              double precision NOT NULL,
                lat              double precision NOT NULL
            ) ON COMMIT DROP
        """)
        with cur.copy(
            "COPY tmp_ngmep_entidad (codigo_ine, nombre, tipo, codigo_municipio, "
            "poblacion, altitud, lon, lat) FROM STDIN"
        ) as copy:
            for fila in filas.values():
                copy.write_row(fila)

        cur.execute("""
            SELECT t.codigo_municipio, count(*)
              FROM tmp_ngmep_entidad t
             WHERE NOT EXISTS (SELECT 1 FROM geo.municipio m
                                WHERE m.codigo_ine = t.codigo_municipio)
             GROUP BY 1 ORDER BY 1
        """)
        sin_municipio = dict(cur.fetchall())

        cur.execute("""
            INSERT INTO geo.entidad_poblacion AS d
                   (codigo_ine, nombre, tipo, municipio_id, poblacion, altitud, geom)
            SELECT t.codigo_ine, t.nombre, t.tipo, m.id, t.poblacion, t.altitud,
                   ST_SetSRID(ST_MakePoint(t.lon, t.lat), 4326)
              FROM tmp_ngmep_entidad t
              JOIN geo.municipio m ON m.codigo_ine = t.codigo_municipio
            ON CONFLICT (codigo_ine) DO UPDATE
               SET nombre       = EXCLUDED.nombre,
                   tipo         = EXCLUDED.tipo,
                   municipio_id = EXCLUDED.municipio_id,
                   poblacion    = EXCLUDED.poblacion,
                   altitud      = EXCLUDED.altitud,
                   geom         = EXCLUDED.geom
             WHERE (d.nombre, d.tipo, d.municipio_id, d.poblacion, d.altitud)
                   IS DISTINCT FROM
                   (EXCLUDED.nombre, EXCLUDED.tipo, EXCLUDED.municipio_id,
                    EXCLUDED.poblacion, EXCLUDED.altitud)
                OR NOT ST_Equals(d.geom, EXCLUDED.geom)
        """)
        escritas = cur.rowcount

    return CargaEntidades(
        cargadas=len(filas) - sum(sin_municipio.values()),
        escritas=escritas,
        sin_municipio=sin_municipio,
        sin_coordenadas=sin_coordenadas,
    )


def upsert_poblacion_y_capital_municipio(
    conn: psycopg.Connection, municipios: Iterable[MunicipioNgmep]
) -> tuple[int, int]:
    """Rellena `geo.municipio.poblacion` y `.entidad_capital_id` desde MUNICIPIOS.csv.

    Va DESPUÉS de `upsert_entidades_poblacion`: la capital se resuelve por
    `COD_INE_CAPITAL` contra `geo.entidad_poblacion.codigo_ine` (no es la entidad
    `…000101`). **No toca `geo.municipio.nombre`**: ese campo es de las Líneas
    Límite, que no escriben los topónimos igual que el Nomenclátor.

    Una capital que no resuelve no borra la que hubiera. Devuelve
    `(municipios casados, de ellos sin capital resuelta)`.
    """
    filas = {m.codigo_ine: (m.codigo_ine, m.poblacion, m.codigo_capital) for m in municipios}
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS tmp_ngmep_municipio")
        cur.execute("""
            CREATE TEMP TABLE tmp_ngmep_municipio (
                codigo_ine     text PRIMARY KEY,
                poblacion      integer,
                codigo_capital text
            ) ON COMMIT DROP
        """)
        with cur.copy(
            "COPY tmp_ngmep_municipio (codigo_ine, poblacion, codigo_capital) FROM STDIN"
        ) as copy:
            for fila in filas.values():
                copy.write_row(fila)

        cur.execute("""
            SELECT count(*), count(*) FILTER (WHERE e.id IS NULL)
              FROM tmp_ngmep_municipio t
              JOIN geo.municipio m ON m.codigo_ine = t.codigo_ine
              LEFT JOIN geo.entidad_poblacion e ON e.codigo_ine = t.codigo_capital
        """)
        casados, sin_capital = cur.fetchone()

        cur.execute("""
            UPDATE geo.municipio m
               SET poblacion          = t.poblacion,
                   entidad_capital_id = COALESCE(e.id, m.entidad_capital_id)
              FROM tmp_ngmep_municipio t
              LEFT JOIN geo.entidad_poblacion e ON e.codigo_ine = t.codigo_capital
             WHERE m.codigo_ine = t.codigo_ine
               AND (m.poblacion, m.entidad_capital_id)
                   IS DISTINCT FROM (t.poblacion, COALESCE(e.id, m.entidad_capital_id))
        """)
    return casados, sin_capital


def sincronizar_asentamientos(conn: psycopg.Connection) -> dict[str, int]:
    """Vuelca `geo.entidad_poblacion` al modelo único de entidades.

    Deja, por cada entidad de población que no sea de tipo «Municipio» (esa es el
    municipio repetido como punto, y el municipio ya es una entidad):

      geo.entidad            tipo 'asentamiento', origen 'geo.entidad_poblacion'
      geo.entidad_codigo     esquema 'ine_entidad_poblacion', primario
      geo.entidad_jerarquia  municipio → asentamiento, 'contiene'
      geo.entidad_frontera   su punto
      public.entities        el nodo del grafo (la FK de geo.entidad es diferida)

    Son las MISMAS sentencias que `081_backfill_entidad.up.sql` (secciones 4, 6 y
    8), restringidas a los asentamientos: la 081 corrió una vez, y lo que el
    Nomenclátor cargue después de ella tiene que acabar igual. Idempotente, con
    tres añadidos sobre la 081 para que también valga al RECARGAR una vintage: el
    nombre y el punto se actualizan si cambiaron, y la arista al municipio se
    sustituye si la entidad cambió de municipio.

    La fuente de la arista y de la frontera es la que declara
    `geo.nivel.geom_source_id` para el nivel `entidad`, como en la 081.
    Devuelve cuántas filas tocó cada paso (y cuántos asentamientos quedan sin
    municipio padre en el modelo único, que debería ser 0).
    """
    params = {
        "origen": "geo.entidad_poblacion",
        "tipo_municipio": TIPO_MUNICIPIO,
        "respaldo": NGMEP_SOURCE_ID,
    }
    n: dict[str, int] = {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'entidad'), "
            "%(respaldo)s)", params,
        )
        params["fuente"] = cur.fetchone()[0]

        cur.execute("""
            INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
            SELECT gen_random_uuid(), 'asentamiento', g.nombre, %(origen)s, g.id::text
              FROM geo.entidad_poblacion g
             WHERE g.tipo IS DISTINCT FROM %(tipo_municipio)s
            ON CONFLICT DO NOTHING
        """, params)
        n["entidades_nuevas"] = cur.rowcount

        cur.execute("""
            UPDATE geo.entidad e
               SET nombre = g.nombre, actualizado_en = now()
              FROM geo.entidad_poblacion g
             WHERE e.origen_modelo = %(origen)s AND e.codigo_legacy = g.id::text
               AND e.nombre IS DISTINCT FROM g.nombre
        """, params)
        n["entidades_renombradas"] = cur.rowcount

        cur.execute("""
            INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
            SELECT e.id, 'ine_entidad_poblacion', g.codigo_ine::text, true
              FROM geo.entidad e
              JOIN geo.entidad_poblacion g
                ON e.origen_modelo = %(origen)s AND e.codigo_legacy = g.id::text
            ON CONFLICT DO NOTHING
        """, params)
        n["codigos_nuevos"] = cur.rowcount

        # La entidad cambió de municipio entre vintages: su arista vieja sobra.
        cur.execute("""
            DELETE FROM geo.entidad_jerarquia j
             USING geo.entidad he, geo.entidad_poblacion g, geo.entidad pe
             WHERE j.hijo_id = he.id AND j.tipo = 'contiene' AND j.fuente_id = %(fuente)s
               AND he.origen_modelo = %(origen)s AND he.codigo_legacy = g.id::text
               AND pe.origen_modelo = 'geo.municipio' AND pe.codigo_legacy = g.municipio_id::text
               AND j.padre_id <> pe.id
        """, params)
        n["aristas_retiradas"] = cur.rowcount

        cur.execute("""
            INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
            SELECT pe.id, he.id, 'contiene', %(fuente)s
              FROM geo.entidad_poblacion g
              JOIN geo.entidad he
                ON he.origen_modelo = %(origen)s AND he.codigo_legacy = g.id::text
              JOIN geo.entidad pe
                ON pe.origen_modelo = 'geo.municipio' AND pe.codigo_legacy = g.municipio_id::text
            ON CONFLICT DO NOTHING
        """, params)
        n["aristas_nuevas"] = cur.rowcount

        # Un municipio dado de alta después de la 081 no tiene fila en geo.entidad
        # (nadie la crea todavía): sus asentamientos se quedan sin padre. Se cuenta
        # para que se vea, no se inventa el municipio aquí.
        cur.execute("""
            SELECT count(*)
              FROM geo.entidad he
             WHERE he.origen_modelo = %(origen)s
               AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j
                                WHERE j.hijo_id = he.id AND j.tipo = 'contiene'
                                  AND j.fuente_id = %(fuente)s)
        """, params)
        n["asentamientos_sin_padre"] = cur.fetchone()[0]

        cur.execute("""
            INSERT INTO geo.entidad_frontera AS f
                   (entidad_id, fuente_id, geom, origen_modelo, origen_id)
            SELECT e.id, %(fuente)s, g.geom, %(origen)s, g.id::text
              FROM geo.entidad_poblacion g
              JOIN geo.entidad e
                ON e.origen_modelo = %(origen)s AND e.codigo_legacy = g.id::text
             WHERE g.geom IS NOT NULL
            ON CONFLICT (origen_modelo, origen_id) DO UPDATE
               SET geom = EXCLUDED.geom
             WHERE NOT ST_Equals(f.geom, EXCLUDED.geom)
        """, params)
        n["fronteras_escritas"] = cur.rowcount

        cur.execute("""
            INSERT INTO public.entities (id, entity_type)
            SELECT e.entity_id, e.tipo
              FROM geo.entidad e
             WHERE e.origen_modelo = %(origen)s
               AND NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id)
        """, params)
        n["nodos_nuevos"] = cur.rowcount
    return n


# ── Elections ────────────────────────────────────────────────────────────────

def upsert_eleccion(
    conn: psycopg.Connection, eleccion_id: str, tipo: str, fecha: str, denom: str,
    source_id: str = MIR_SOURCE_ID, *, jurisdiccion_id: str,
) -> None:
    """Alta o actualización de una elección, con la fuente de la que salió y quién
    la convoca (`jurisdiccion_id`, obligatoria desde la 178).

    `source_id` cuelga de `raw.raw_sources`: de ahí saca la interfaz la licencia y
    la atribución de todos los resultados de esta elección. Por defecto es el
    dataset del Ministerio del Interior, único cargador que existe hoy.
    """
    sql = """
        INSERT INTO elections.eleccion (id, tipo, fecha, denominacion, jurisdiccion_id, source_id)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET tipo = EXCLUDED.tipo,
            fecha = EXCLUDED.fecha,
            denominacion = EXCLUDED.denominacion,
            jurisdiccion_id = EXCLUDED.jurisdiccion_id,
            source_id = EXCLUDED.source_id
    """
    with conn.cursor() as cur:
        cur.execute(sql, (eleccion_id, tipo, fecha, denom, jurisdiccion_id, source_id))


def sincronizar_provincias_genericas(conn: psycopg.Connection, eleccion_id: str) -> dict[str, int]:
    """Copia una elección cuyas circunscripciones son las provincias (el Congreso) a las
    tablas genéricas con `elections.sincronizar_provincias_genericas` (178): circunscripción
    con su magnitud, resultado por candidatura y participación. Idempotente; va en la
    transacción de quien llama, después de escribir resultado_provincia, el censo y la
    magnitud. Devuelve las filas escritas o retiradas de cada cosa."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT circunscripciones, resultados, participaciones, retiradas"
            "  FROM elections.sincronizar_provincias_genericas(%s)",
            (eleccion_id,),
        )
        circ, res, part, ret = cur.fetchone()
    return {"circunscripciones": circ, "resultados": res, "participaciones": part,
            "retiradas": ret}


def _normalizar_sigla(sigla: str) -> str:
    """Limpia y mapea variantes locales a la sigla canónica de la semilla."""
    s = sigla.strip().upper()
    # Mapeo manual de variantes conocidas → siglas canónicas seedeadas.
    aliases = {
        "PSOE-PSC": "PSOE", "PSC-PSOE": "PSOE",
        "PP-FORO": "PP", "PPC": "PP",
        "B.N.G.": "BNG", "BNG-NÓS": "BNG",
        "CCA": "CCa", "CCa-PNC-NC": "CCa", "CCa-NC": "CCa",
        "U.P.N.": "UPN",
        "JXCAT - JUNTS": "JUNTS", "JXCAT-JUNTS": "JUNTS",
        "EH BILDU": "EH-BILDU",
        "ERC-SOBIRANISTES": "ERC", "ERC SOBIRANISTES": "ERC",
    }
    return aliases.get(s, s)


def _raiz_nacional(
    codigo: str, candidaturas: dict[str, Candidatura], _visitado: set[str] | None = None,
) -> str:
    """Sigue cabecera_nacional hasta llegar a la raíz (candidatura padre nacional)."""
    if _visitado is None:
        _visitado = set()
    if codigo in _visitado:
        return codigo  # ciclo: corta
    _visitado.add(codigo)
    c = candidaturas.get(codigo)
    if c is None:
        return codigo
    padre = c.cabecera_nacional
    if not padre or padre == codigo or padre not in candidaturas:
        return codigo
    return _raiz_nacional(padre, candidaturas, _visitado)


def upsert_candidaturas(
    conn: psycopg.Connection,
    eleccion_id: str,
    candidaturas: dict[str, Candidatura],
) -> tuple[dict[str, int], set[str]]:
    """Agrupa las candidaturas del MIR usando `cabecera_nacional` (las federaciones
    territoriales PSC/PSE-EE/PSDEG cuelgan de la candidatura PSOE nacional).

    Para cada raíz nacional crea (o reutiliza) un `partido` por su sigla canónica
    y una única `candidatura` con ámbito 'nacional'. Todas las variantes locales
    se mapean a la misma candidatura.

    Devuelve:
      - mapping {codigo_MIR → candidatura.id (db)}
      - set de siglas nuevas creadas (info de logs)
    """
    nuevas: set[str] = set()
    map_codigo_id: dict[str, int] = {}
    # Calculamos primero la raíz nacional de cada candidatura.
    raiz_de = {cod: _raiz_nacional(cod, candidaturas) for cod in candidaturas}
    # Procesamos primero las raíces para asegurarnos de que existen.
    raices = sorted(set(raiz_de.values()))
    cand_id_de_raiz: dict[str, int] = {}
    with conn.cursor() as cur:
        for cod_raiz in raices:
            c = candidaturas[cod_raiz]
            sigla_canon = _normalizar_sigla(c.sigla) or "OTROS"
            # Solo el catalogo espanol (jurisdiccion NULL): desde la 117 la sigla es
            # unica POR jurisdiccion y 'PS' tambien existe en Portugal.
            cur.execute(
                "SELECT id FROM elections.partido WHERE sigla = %s AND jurisdiccion_id IS NULL",
                (sigla_canon,),
            )
            row = cur.fetchone()
            if row:
                partido_id = row[0]
            else:
                cur.execute(
                    "INSERT INTO elections.partido (sigla, nombre) "
                    "VALUES (%s, %s) RETURNING id",
                    (sigla_canon, (c.denominacion or sigla_canon)[:200]),
                )
                partido_id = cur.fetchone()[0]
                nuevas.add(sigla_canon)
            cur.execute(
                """
                INSERT INTO elections.candidatura
                    (eleccion_id, partido_id, ambito_tipo, ambito_ref_id, sigla_local)
                VALUES (%s, %s, 'nacional', NULL, %s)
                ON CONFLICT (eleccion_id, partido_id, ambito_tipo)
                  WHERE ambito_ref_id IS NULL
                DO UPDATE SET sigla_local = EXCLUDED.sigla_local
                RETURNING id
                """,
                (eleccion_id, partido_id, (c.sigla.strip() or sigla_canon)[:200]),
            )
            cand_id_de_raiz[cod_raiz] = cur.fetchone()[0]
    # Mapeamos cada código original a la candidatura de su raíz.
    for cod, raiz in raiz_de.items():
        map_codigo_id[cod] = cand_id_de_raiz[raiz]
    return map_codigo_id, nuevas


def upsert_resultados_municipio(
    conn: psycopg.Connection,
    eleccion_id: str,
    # (provincia, municipio, codigo_mir) → votos
    votos_mun: dict[tuple[str, str, str], int],
    map_codigo_id: dict[str, int],
) -> int:
    """Inserta agregado por (eleccion, municipio, candidatura). Si dos candidaturas
    MIR mapean al mismo partido (caso coaliciones provinciales) → sumamos."""
    # Agregamos por (prov, muni, candidatura_db_id)
    acc: dict[tuple[str, str, int], int] = {}
    for (prov, muni, cod_mir), v in votos_mun.items():
        cand_id = map_codigo_id.get(cod_mir)
        if cand_id is None:
            continue
        key = (prov, muni, cand_id)
        acc[key] = acc.get(key, 0) + v

    # Un único upsert desde una tabla temporal (COPY): las claves de `acc` son
    # únicas, así que cada fila de destino se toca una sola vez, como antes.
    with conn.cursor() as cur:
        _copiar_a_temporal(
            cur, "tmp_resultado_municipio",
            "ord integer, codigo_ine bpchar, candidatura_id integer, votos integer",
            ((i, f"{prov}{muni}", cand_id, votos)
             for i, ((prov, muni, cand_id), votos) in enumerate(acc.items())),
        )
        cur.execute("""
            INSERT INTO elections.resultado_municipio
                (eleccion_id, municipio_id, candidatura_id, votos)
            SELECT %s, m.id, t.candidatura_id, t.votos
              FROM tmp_resultado_municipio t
              JOIN geo.municipio m ON m.codigo_ine = t.codigo_ine
             ORDER BY t.ord
            ON CONFLICT (eleccion_id, municipio_id, candidatura_id) DO UPDATE
            SET votos = EXCLUDED.votos
        """, (eleccion_id,))
        return cur.rowcount


def upsert_resultados_provincia(
    conn: psycopg.Connection,
    eleccion_id: str,
    votos_prov: dict[tuple[str, str], int],   # (prov, cod_mir) → votos
    escanos_prov: dict[tuple[str, str], int], # (prov, cod_mir) → escaños
    map_codigo_id: dict[str, int],
) -> int:
    # Agregamos por (prov, candidatura_db_id)
    acc_v: dict[tuple[str, int], int] = {}
    acc_e: dict[tuple[str, int], int] = {}
    for (prov, cod_mir), v in votos_prov.items():
        cid = map_codigo_id.get(cod_mir)
        if cid is None:
            continue
        acc_v[(prov, cid)] = acc_v.get((prov, cid), 0) + v
    for (prov, cod_mir), e in escanos_prov.items():
        cid = map_codigo_id.get(cod_mir)
        if cid is None:
            continue
        acc_e[(prov, cid)] = acc_e.get((prov, cid), 0) + e

    sql = """
        INSERT INTO elections.resultado_provincia
            (eleccion_id, provincia_id, candidatura_id, votos, escanos)
        SELECT %s, p.id, %s, %s, %s
        FROM geo.provincia p
        WHERE p.codigo_ine = %s
        ON CONFLICT (eleccion_id, provincia_id, candidatura_id) DO UPDATE
        SET votos = EXCLUDED.votos, escanos = EXCLUDED.escanos
    """
    n = 0
    with conn.cursor() as cur:
        for (prov, cid), votos in acc_v.items():
            escanos = acc_e.get((prov, cid), 0)
            cur.execute(sql, (eleccion_id, cid, votos, escanos, prov))
            n += cur.rowcount
    return n


def upsert_escanos_circunscripcion(
    conn: psycopg.Connection,
    fecha: str,
    magnitud: dict[str, int],          # provincia INE → escaños a elegir (07 del MIR)
    eleccion_tipo: str = "generales",
) -> int:
    """Magnitud de cada provincia en la elección de `fecha`: una fila por provincia con
    `valid_from` = fecha, y `valid_to` de todas las filas del tipo rehecho como la
    fecha de la fila siguiente de la misma provincia (NULL en la última).

    Así `escanos_vigentes` da la de la última elección cargada y cualquier elección
    encuentra la suya con `valid_from <= fecha < valid_to`."""
    with conn.cursor() as cur:
        n = 0
        for prov, escanos in sorted(magnitud.items()):
            if escanos <= 0:
                continue
            cur.execute("""
                INSERT INTO elections.escanos_circunscripcion
                    (provincia_id, eleccion_tipo, valid_from, escanos)
                SELECT p.id, %s, %s, %s FROM geo.provincia p WHERE p.codigo_ine = %s
                ON CONFLICT (provincia_id, eleccion_tipo, valid_from) DO UPDATE
                SET escanos = EXCLUDED.escanos
            """, (eleccion_tipo, fecha, escanos, prov))
            n += cur.rowcount
        cur.execute("""
            UPDATE elections.escanos_circunscripcion ec
               SET valid_to = s.siguiente
              FROM (SELECT provincia_id, valid_from,
                           lead(valid_from) OVER (PARTITION BY provincia_id
                                                  ORDER BY valid_from) AS siguiente
                      FROM elections.escanos_circunscripcion
                     WHERE eleccion_tipo = %s) s
             WHERE ec.eleccion_tipo = %s
               AND ec.provincia_id = s.provincia_id AND ec.valid_from = s.valid_from
               AND ec.valid_to IS DISTINCT FROM s.siguiente
        """, (eleccion_tipo, eleccion_tipo))
    return n


def upsert_censo_municipio(
    conn: psycopg.Connection,
    eleccion_id: str,
    totales_mun: dict[tuple[str, str], TotalesMesa],
) -> int:
    # Un único upsert desde una tabla temporal (COPY); las claves (prov, muni) son únicas.
    with conn.cursor() as cur:
        _copiar_a_temporal(
            cur, "tmp_censo_municipio",
            "ord integer, codigo_ine bpchar, censo integer, votantes integer, "
            "votos_validos integer, votos_blancos integer, votos_nulos integer",
            ((i, f"{prov}{muni}", t.censo, t.votantes, t.votos_validos,
              t.votos_blancos, t.votos_nulos)
             for i, ((prov, muni), t) in enumerate(totales_mun.items())),
        )
        cur.execute("""
            INSERT INTO elections.censo_participacion
                (eleccion_id, ambito_tipo, ambito_ref_id, municipio_id,
                 censo, votantes, votos_validos, votos_blancos, votos_nulos)
            SELECT %s, 'municipio', m.id, m.id, t.censo, t.votantes, t.votos_validos,
                   t.votos_blancos, t.votos_nulos
              FROM tmp_censo_municipio t
              JOIN geo.municipio m ON m.codigo_ine = t.codigo_ine
             ORDER BY t.ord
            ON CONFLICT (eleccion_id, ambito_tipo, ambito_ref_id) DO UPDATE
            SET censo         = EXCLUDED.censo,
                votantes      = EXCLUDED.votantes,
                votos_validos = EXCLUDED.votos_validos,
                votos_blancos = EXCLUDED.votos_blancos,
                votos_nulos   = EXCLUDED.votos_nulos,
                municipio_id  = EXCLUDED.municipio_id
        """, (eleccion_id,))
        return cur.rowcount


def upsert_censo_provincia(
    conn: psycopg.Connection,
    eleccion_id: str,
    totales_mun: dict[tuple[str, str], TotalesMesa],
) -> int:
    """Agrega censos municipales a nivel provincial."""
    acc: dict[str, list[int]] = {}
    for (prov, _muni), t in totales_mun.items():
        if prov not in acc:
            acc[prov] = [0, 0, 0, 0, 0]
        acc[prov][0] += t.censo
        acc[prov][1] += t.votantes
        acc[prov][2] += t.votos_validos
        acc[prov][3] += t.votos_blancos
        acc[prov][4] += t.votos_nulos
    sql = """
        INSERT INTO elections.censo_participacion
            (eleccion_id, ambito_tipo, ambito_ref_id, provincia_id,
             censo, votantes, votos_validos, votos_blancos, votos_nulos)
        SELECT %s, 'provincia', p.id, p.id, %s, %s, %s, %s, %s
        FROM geo.provincia p
        WHERE p.codigo_ine = %s
        ON CONFLICT (eleccion_id, ambito_tipo, ambito_ref_id) DO UPDATE
        SET censo         = EXCLUDED.censo,
            votantes      = EXCLUDED.votantes,
            votos_validos = EXCLUDED.votos_validos,
            votos_blancos = EXCLUDED.votos_blancos,
            votos_nulos   = EXCLUDED.votos_nulos,
            provincia_id  = EXCLUDED.provincia_id
    """
    n = 0
    with conn.cursor() as cur:
        for prov, (c, vt, vv, vb, vn) in acc.items():
            cur.execute(sql, (eleccion_id, c, vt, vv, vb, vn, prov))
            n += cur.rowcount
    return n


def autoridad_fechas(cur) -> dict[str, int]:
    """Fuente → su autoridad sobre las fechas de un asentamiento (más alto manda; sin fila, 0).

    Sale de `raw.fuente_autoridad` (186), donde un orden menor es más autoridad.
    """
    cur.execute(
        "SELECT source_id, 100 - orden FROM raw.fuente_autoridad WHERE aspecto = 'fecha'"
    )
    return {s: int(a) for s, a in cur.fetchall()}


def upsert_lugares(
    conn: psycopg.Connection, lugares: list[Lugar], fuente_id: str
) -> dict[str, int]:
    """Escribe los asentamientos de una fuente en el modelo único, sin duplicar lugares.

    Cada lugar se CASA antes de crear nada, en este orden:

      1. su propio punto de una carga anterior (`origen_modelo`/`origen_id`): recargar
         no duplica;
      2. su QID (`entidad_codigo` esquema `wikidata`) sobre un asentamiento;
      3. su id de Pleiades (esquema `pleiades`);
      4. su código INE de municipio (Wikidata P772): la capital del Nomenclátor;
      5. solo OHM, que no siempre trae QID: el mismo nombre plegado a menos de ~5 km
         (sobre `geo.asentamiento_mapa`, que tiene índice espacial).

    Lo que no casa se crea (un solo lugar por QID aunque la fuente lo repita) con su
    código canónico (`Lugar.codigo_canonico`), inmutable. Después, para todos:
    códigos secundarios, su punto en `geo.entidad_frontera` (uno por fuente), sus
    nombres, sus atributos y el país que lo contiene.

    LAS FECHAS de una entidad las pone la fuente con más autoridad que las tenga
    (`raw.fuente_autoridad`, `autoridad_fechas`): Pleiades sustituye a Wikidata,
    Wikidata a OHM, y ninguna toca unas fechas que ya puso otra más fiable. Los
    atributos (clase, población) los pone quien creó la entidad; las demás solo
    rellenan lo que falta.

    No hace commit. Devuelve cuántas filas tocó cada paso.
    """
    filas = []
    for i, lugar in enumerate(lugares):
        desde, hasta = lugar.vigencia()
        cierta = lugar.vigencia_cierta()
        filas.append((
            i, lugar.origen_id, lugar.codigo_canonico, lugar.nombre, lugar.lon, lugar.lat,
            lugar.clase, lugar.poblacion, lugar.poblacion_anio,
            desde, hasta, cierta[0] if cierta else None, cierta[1] if cierta else None,
            lugar.precision, lugar.inicio is not None or lugar.fin is not None,
            lugar.qid, lugar.pleiades, lugar.pais_iso3, lugar.ine_municipio,
        ))
    nombres = [
        (i, nombre, idioma)
        for i, lugar in enumerate(lugares)
        for nombre, idioma in [(lugar.nombre, None), *lugar.nombres]
        if nombre and nombre.strip()
    ]
    poblaciones = [
        (i, anio, valor)
        for i, lugar in enumerate(lugares)
        for anio, valor in lugar.poblaciones
    ]
    n: dict[str, int] = {"lugares": len(lugares)}
    with conn.cursor() as cur:
        autoridades = autoridad_fechas(cur)
        p = {"fuente": fuente_id, "autoridad": autoridades.get(fuente_id, 0),
             "autoridades": json.dumps(autoridades), "ohm": fuente_id == FUENTE_OHM}
        # `ON COMMIT DROP` solo las borra al confirmar: dos cargas en la misma
        # transacción chocarían con las de la primera.
        cur.execute(
            "DROP TABLE IF EXISTS "
            "pg_temp.tmp_lugar, pg_temp.tmp_lugar_nombre, pg_temp.tmp_lugar_poblacion, "
            "pg_temp.tmp_pais_trozo"
        )
        cur.execute("""
            CREATE TEMP TABLE tmp_lugar (
                i int PRIMARY KEY, origen_id text NOT NULL, codigo text NOT NULL,
                nombre text NOT NULL, lon float8 NOT NULL, lat float8 NOT NULL,
                clase text NOT NULL, poblacion int, poblacion_anio smallint,
                desde text, hasta text, cierto_desde text, cierto_hasta text,
                precision text, con_fechas boolean NOT NULL,
                qid text, pleiades text, pais_iso3 text, ine_municipio text,
                entidad_id bigint, nueva boolean NOT NULL DEFAULT false,
                geom geometry(Point, 4326), posible daterange, cierta daterange
            ) ON COMMIT DROP
        """)
        with cur.copy(
            "COPY tmp_lugar (i, origen_id, codigo, nombre, lon, lat, clase, poblacion, "
            "poblacion_anio, desde, hasta, cierto_desde, cierto_hasta, precision, "
            "con_fechas, qid, pleiades, pais_iso3, ine_municipio) FROM STDIN"
        ) as cp:
            for fila in filas:
                cp.write_row(fila)
        cur.execute("""
            CREATE TEMP TABLE tmp_lugar_nombre (i int, nombre text, lang text) ON COMMIT DROP
        """)
        with cur.copy("COPY tmp_lugar_nombre (i, nombre, lang) FROM STDIN") as cp:
            for fila in nombres:
                cp.write_row(fila)
        cur.execute("""
            CREATE TEMP TABLE tmp_lugar_poblacion (i int, anyo smallint, valor int) ON COMMIT DROP
        """)
        with cur.copy("COPY tmp_lugar_poblacion (i, anyo, valor) FROM STDIN") as cp:
            for fila in poblaciones:
                cp.write_row(fila)

        # Geometría y rangos. Unas fechas al revés (fin antes que inicio) no se
        # inventan: la vigencia queda abierta y se cuenta.
        cur.execute("""
            UPDATE tmp_lugar t SET
                geom = ST_SetSRID(ST_MakePoint(t.lon, t.lat), 4326),
                posible = CASE
                    WHEN t.desde IS NULL OR t.hasta IS NULL
                      OR t.desde::text::date <= t.hasta::text::date
                    THEN daterange(t.desde::text::date, t.hasta::text::date + 1, '[)')
                    ELSE '(,)'::daterange END,
                cierta = CASE
                    WHEN t.cierto_desde IS NULL THEN NULL
                    WHEN t.cierto_hasta IS NULL
                      OR t.cierto_desde::text::date <= t.cierto_hasta::text::date
                    THEN daterange(t.cierto_desde::text::date, t.cierto_hasta::text::date, '[]')
                    END
        """)
        cur.execute("""
            SELECT count(*) FROM tmp_lugar
             WHERE desde IS NOT NULL AND hasta IS NOT NULL AND desde::text::date > hasta::text::date
        """)
        n["fechas_incoherentes"] = cur.fetchone()[0]

        # 1. Recarga: el punto que esta misma fuente ya dejó.
        cur.execute("""
            UPDATE tmp_lugar t SET entidad_id = f.entidad_id
              FROM geo.entidad_frontera f
             WHERE f.origen_modelo = %(fuente)s AND f.origen_id = t.origen_id
        """, p)
        n["casados_recarga"] = cur.rowcount
        # 2-3. Por QID y por id de Pleiades, solo contra asentamientos: los QID de
        # `hist.polity` también están en `entidad_codigo` y son Estados, no ciudades.
        for esquema, columna in (("wikidata", "qid"), ("pleiades", "pleiades")):
            cur.execute(f"""
                UPDATE tmp_lugar t SET entidad_id = c.entidad_id
                  FROM geo.entidad_codigo c
                  JOIN geo.entidad e ON e.id = c.entidad_id AND e.tipo = 'asentamiento'
                 WHERE t.entidad_id IS NULL AND c.esquema = %(esquema)s
                   AND c.codigo = t.{columna}
            """, {**p, "esquema": esquema})
            n[f"casados_{esquema}"] = cur.rowcount
        # 4. La capital del municipio del Nomenclátor.
        cur.execute("""
            UPDATE tmp_lugar t SET entidad_id = e.id
              FROM geo.municipio m
              JOIN geo.entidad e ON e.origen_modelo = 'geo.entidad_poblacion'
                                AND e.codigo_legacy = m.entidad_capital_id::text
             WHERE t.entidad_id IS NULL AND t.ine_municipio IS NOT NULL
               AND btrim(m.codigo_ine) = t.ine_municipio AND m.deleted_at IS NULL
        """, p)
        n["casados_ine"] = cur.rowcount
        # 5. OHM sin QID: mismo nombre, muy cerca.
        if p["ohm"]:
            cur.execute("""
                UPDATE tmp_lugar t SET entidad_id = am.entidad_id
                  FROM geo.asentamiento_mapa am
                 WHERE t.entidad_id IS NULL
                   AND am.geom && ST_Expand(t.geom, 0.05)
                   AND ST_DWithin(am.geom::geography, t.geom::geography, 5000)
                   AND geo.plegar(am.nombre) = geo.plegar(t.nombre)
            """, p)
            n["casados_nombre"] = cur.rowcount

        # Lo que no casó: una entidad nueva, una sola por QID.
        cur.execute("""
            WITH nuevas AS (
                SELECT DISTINCT ON (COALESCE(t.qid, t.origen_id)) t.*
                  FROM tmp_lugar t
                 WHERE t.entidad_id IS NULL
                 ORDER BY COALESCE(t.qid, t.origen_id), t.i
            )
            INSERT INTO geo.entidad
                   (entity_id, tipo, nombre, vigencia, origen_modelo, codigo_legacy)
            SELECT gen_random_uuid(), 'asentamiento', t.nombre, t.posible, %(fuente)s,
                   t.origen_id
              FROM nuevas t
            ON CONFLICT (origen_modelo, codigo_legacy) DO NOTHING
        """, p)
        n["entidades_nuevas"] = cur.rowcount
        cur.execute("""
            UPDATE tmp_lugar t SET entidad_id = e.id, nueva = true
              FROM geo.entidad e
             WHERE t.entidad_id IS NULL
               AND e.origen_modelo = %(fuente)s AND e.codigo_legacy = t.origen_id
        """, p)
        cur.execute("""
            INSERT INTO public.entities (id, entity_type)
            SELECT e.entity_id, e.tipo FROM geo.entidad e
              JOIN tmp_lugar t ON t.entidad_id = e.id AND t.nueva
             WHERE NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id)
        """)
        # Códigos: el canónico solo en las que crea esta fuente; QID y Pleiades en todas.
        cur.execute("""
            INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
            SELECT t.entidad_id, 'asentamiento', t.codigo, false FROM tmp_lugar t WHERE t.nueva
            ON CONFLICT DO NOTHING
        """)
        cur.execute("""
            INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
            SELECT DISTINCT t.entidad_id, 'wikidata', t.qid, false
              FROM tmp_lugar t WHERE t.qid IS NOT NULL AND t.nueva
            UNION
            SELECT DISTINCT t.entidad_id, 'pleiades', t.pleiades, false
              FROM tmp_lugar t WHERE t.pleiades IS NOT NULL AND t.nueva
            ON CONFLICT DO NOTHING
        """)
        # Los repetidos de un QID recién creado: casan ahora con el código. Solo contra
        # asentamientos, como el casado por QID de arriba: el QID de una ciudad-estado
        # (Mónaco) es también el de su país, y casarla con él la colgaba de sí misma.
        cur.execute("""
            UPDATE tmp_lugar t SET entidad_id = c.entidad_id
              FROM geo.entidad_codigo c
              JOIN geo.entidad e ON e.id = c.entidad_id AND e.tipo = 'asentamiento'
             WHERE t.entidad_id IS NULL AND t.qid IS NOT NULL
               AND ((c.esquema = 'wikidata' AND c.codigo = t.qid)
                    -- El canónico también: si el QID ya era de un país, el código
                    -- `wikidata` no se pudo poner (es único) y solo lo lleva el canónico.
                    OR (c.esquema = 'asentamiento' AND c.codigo = 'wikidata:' || t.qid))
        """)
        # Y los que casaron con una entidad de otra fuente se llevan sus códigos.
        cur.execute("""
            INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
            SELECT DISTINCT t.entidad_id, 'wikidata', t.qid, false
              FROM tmp_lugar t
             WHERE t.qid IS NOT NULL AND NOT t.nueva AND t.entidad_id IS NOT NULL
            UNION
            SELECT DISTINCT t.entidad_id, 'pleiades', t.pleiades, false
              FROM tmp_lugar t
             WHERE t.pleiades IS NOT NULL AND NOT t.nueva AND t.entidad_id IS NOT NULL
            ON CONFLICT DO NOTHING
        """)
        # El nodo de OHM, en todas: es el `ohm_node` del canónico `ohm_node:123` y lo
        # que permite resolver esa referencia (convención de la 111).
        if p["ohm"]:
            cur.execute("""
                INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
                SELECT DISTINCT t.entidad_id, 'ohm_node', split_part(t.origen_id, '/', 2), false
                  FROM tmp_lugar t
                 WHERE t.entidad_id IS NOT NULL AND t.origen_id LIKE 'node/%'
                ON CONFLICT DO NOTHING
            """)
        cur.execute("SELECT count(*) FROM tmp_lugar WHERE entidad_id IS NULL")
        n["sin_entidad"] = cur.fetchone()[0]

        # Su punto: uno por fuente y lugar de origen.
        cur.execute("""
            INSERT INTO geo.entidad_frontera AS f
                   (entidad_id, fuente_id, vigencia, vigencia_cierta, certeza, geom,
                    origen_modelo, origen_id)
            SELECT t.entidad_id, %(fuente)s, t.posible, t.cierta, t.precision, t.geom,
                   %(fuente)s, t.origen_id
              FROM tmp_lugar t WHERE t.entidad_id IS NOT NULL
            ON CONFLICT (origen_modelo, origen_id) DO UPDATE
               SET entidad_id = EXCLUDED.entidad_id, geom = EXCLUDED.geom,
                   vigencia = EXCLUDED.vigencia, vigencia_cierta = EXCLUDED.vigencia_cierta,
                   certeza = EXCLUDED.certeza
             WHERE (f.entidad_id, f.vigencia, f.vigencia_cierta, f.certeza)
                   IS DISTINCT FROM
                   (EXCLUDED.entidad_id, EXCLUDED.vigencia, EXCLUDED.vigencia_cierta,
                    EXCLUDED.certeza)
                OR NOT ST_Equals(f.geom, EXCLUDED.geom)
        """, p)
        n["puntos_escritos"] = cur.rowcount

        # Nombres. Los de OHM llevan la vigencia de su nodo: OHM pone un nodo por época,
        # y así Bizancio y Constantinopla se rotulan cada uno en la suya.
        cur.execute("""
            INSERT INTO geo.entidad_nombre (entidad_id, nombre, lang, primario, vigencia, fuente_id)
            SELECT DISTINCT t.entidad_id, btrim(nm.nombre), nm.lang, nm.lang IS NULL,
                   CASE WHEN %(ohm)s THEN t.posible ELSE '(,)'::daterange END, %(fuente)s
              FROM tmp_lugar_nombre nm JOIN tmp_lugar t USING (i)
             WHERE t.entidad_id IS NOT NULL
               -- Un nombre que la fusión ya fechó (Constantinopla, 330-1453) no vuelve
               -- a entrar sin fecha al recargar: deshacería esa fecha.
               AND NOT EXISTS (
                   SELECT 1 FROM geo.entidad_nombre x
                    WHERE x.entidad_id = t.entidad_id AND x.nombre = btrim(nm.nombre)
                      AND x.lang IS NOT DISTINCT FROM nm.lang AND x.fuente_id = %(fuente)s)
            ON CONFLICT ON CONSTRAINT entidad_nombre_unico DO NOTHING
        """, p)
        n["nombres_nuevos"] = cur.rowcount

        # Atributos de las que crea esta fuente (recargar los actualiza).
        cur.execute("""
            INSERT INTO geo.asentamiento AS a
                   (entidad_id, clase, poblacion_ref, poblacion_anyo, dibujable,
                    vigencia_cierta, certeza, fuente_fechas, fuente_id)
            SELECT DISTINCT ON (t.entidad_id)
                   t.entidad_id, t.clase, t.poblacion, t.poblacion_anio, true,
                   t.cierta, t.precision, CASE WHEN t.con_fechas THEN %(fuente)s END, %(fuente)s
              FROM tmp_lugar t WHERE t.nueva
             ORDER BY t.entidad_id, t.i
            ON CONFLICT (entidad_id) DO UPDATE
               SET clase = EXCLUDED.clase, poblacion_ref = EXCLUDED.poblacion_ref,
                   poblacion_anyo = EXCLUDED.poblacion_anyo, actualizado_en = now()
             WHERE a.fuente_id = %(fuente)s
               AND (a.clase, a.poblacion_ref, a.poblacion_anyo)
                   IS DISTINCT FROM
                   (EXCLUDED.clase, EXCLUDED.poblacion_ref, EXCLUDED.poblacion_anyo)
        """, p)
        n["atributos_nuevos"] = cur.rowcount
        # De las que casaron con otra fuente, solo se rellena lo que falta.
        cur.execute("""
            UPDATE geo.asentamiento a
               SET poblacion_ref = t.poblacion, poblacion_anyo = t.poblacion_anio,
                   actualizado_en = now()
              FROM tmp_lugar t
             WHERE a.entidad_id = t.entidad_id AND NOT t.nueva
               AND a.poblacion_ref IS NULL AND t.poblacion IS NOT NULL
        """)
        n["poblaciones_rellenadas"] = cur.rowcount
        # La serie por año, también de las que casaron con otra fuente (Madrid del
        # Nomenclátor recibe los censos de Wikidata). Se reescribe entera la de cada
        # entidad de la carga: lo que la fuente ya no da, se va. Dos lugares de la
        # fuente en la misma entidad (tras una fusión): de cada año, la cifra mayor.
        cur.execute("""
            DELETE FROM geo.asentamiento_poblacion ap
             USING (SELECT DISTINCT entidad_id FROM tmp_lugar
                     WHERE entidad_id IS NOT NULL) t
             WHERE ap.entidad_id = t.entidad_id AND ap.fuente_id = %(fuente)s
        """, p)
        cur.execute("""
            INSERT INTO geo.asentamiento_poblacion (entidad_id, anyo, valor, fuente_id)
            SELECT t.entidad_id, tp.anyo, max(tp.valor), %(fuente)s
              FROM tmp_lugar_poblacion tp JOIN tmp_lugar t USING (i)
             WHERE t.entidad_id IS NOT NULL
             GROUP BY t.entidad_id, tp.anyo
        """, p)
        n["poblaciones_serie"] = cur.rowcount

        # Las fechas: las pone la fuente con más autoridad que las tenga.
        cur.execute("""
            WITH mejor AS (
                -- Varios lugares de la fuente para la misma entidad (OHM pone un nodo por
                -- época): su existencia es la UNIÓN de todas, el tramo cierto el primero.
                SELECT t.entidad_id,
                       range_merge(range_agg(t.posible)) AS posible,
                       (array_agg(t.cierta ORDER BY t.i))[1] AS cierta,
                       (array_agg(t.precision ORDER BY t.i))[1] AS precision
                  FROM tmp_lugar t
                 WHERE t.entidad_id IS NOT NULL AND t.con_fechas
                 GROUP BY t.entidad_id
            ), aplicables AS (
                SELECT m.* FROM mejor m
                  JOIN geo.asentamiento a ON a.entidad_id = m.entidad_id
                 WHERE a.fuente_fechas IS NULL
                    OR a.fuente_fechas = %(fuente)s
                    OR COALESCE((%(autoridades)s::jsonb ->> a.fuente_fechas)::int, 0)
                       < %(autoridad)s
            ), entidades AS (
                UPDATE geo.entidad e SET vigencia = ap.posible, actualizado_en = now()
                  FROM aplicables ap
                 WHERE e.id = ap.entidad_id AND e.vigencia IS DISTINCT FROM ap.posible
                RETURNING e.id
            )
            UPDATE geo.asentamiento a
               SET vigencia_cierta = ap.cierta, certeza = ap.precision,
                   fuente_fechas = %(fuente)s, actualizado_en = now()
              FROM aplicables ap
             WHERE a.entidad_id = ap.entidad_id
               AND (a.vigencia_cierta, a.certeza, a.fuente_fechas)
                   IS DISTINCT FROM (ap.cierta, ap.precision, %(fuente)s)
        """, p)
        n["fechas_aplicadas"] = cur.rowcount

        # El país que lo contiene: el que dice la fuente (P17) y, si no dice ninguno,
        # el de hoy por posición (geoBoundaries). Solo para lo que no cuelga ya de un
        # municipio del Nomenclátor, que lleva su propia cadena hasta España.
        #
        # Las fronteras se trocean antes (`ST_Subdivide`): un punto contra Rusia o
        # Canadá enteros recorre cientos de miles de vértices, y 22.000 lugares de OHM
        # pasaban de 15 minutos. Contra trozos de 255 vértices con índice, segundos.
        cur.execute("""
            CREATE TEMP TABLE IF NOT EXISTS tmp_pais_trozo ON COMMIT DROP AS
            SELECT c.iso_a3 AS iso3, ST_Subdivide(cb.geom, 255) AS geom
              FROM world.country_boundary cb
              JOIN world.country c ON c.id = cb.country_id
             WHERE cb.source_id = 'geoboundaries_cgaz'
        """)
        cur.execute(
            "CREATE INDEX IF NOT EXISTS tmp_pais_trozo_geom ON tmp_pais_trozo USING gist (geom)"
        )
        cur.execute("ANALYZE tmp_pais_trozo")
        cur.execute("""
            WITH sin_pais AS (
                SELECT DISTINCT ON (t.entidad_id) t.entidad_id, t.pais_iso3, t.geom
                  FROM tmp_lugar t
                 WHERE t.entidad_id IS NOT NULL
                   AND NOT EXISTS (
                       SELECT 1 FROM geo.entidad_jerarquia j
                         JOIN geo.entidad pe ON pe.id = j.padre_id AND pe.tipo = 'territorio'
                        WHERE j.hijo_id = t.entidad_id AND j.tipo = 'contiene')
                 ORDER BY t.entidad_id, t.i
            ), iso AS (
                SELECT s.entidad_id,
                       COALESCE(s.pais_iso3, (
                           SELECT tp.iso3 FROM tmp_pais_trozo tp
                            WHERE tp.geom && s.geom AND ST_Intersects(tp.geom, s.geom)
                            LIMIT 1)) AS iso3
                  FROM sin_pais s
            )
            INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
            SELECT DISTINCT ON (iso.entidad_id) c.entidad_id, iso.entidad_id, 'contiene', %(fuente)s
              FROM iso
              JOIN geo.entidad_codigo c ON c.esquema = 'iso_3166_1_alpha3' AND c.codigo = iso.iso3
              JOIN geo.entidad pe ON pe.id = c.entidad_id AND pe.tipo = 'territorio'
             WHERE c.entidad_id <> iso.entidad_id
             ORDER BY iso.entidad_id, upper_inf(c.vigencia) DESC
            ON CONFLICT DO NOTHING
        """, p)
        n["aristas_pais"] = cur.rowcount
    return n


def relaciones_resueltas(
    conn: psycopg.Connection, lugares: list[Lugar]
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Las relaciones de Wikidata de `lugares`, como pares de entidades.

    Devuelve `(mismos, sucesiones)`. Solo cuentan las que unen dos ASENTAMIENTOS (el
    QID de destino de «capital de» suele ser un país o un imperio, y se ignora) y que
    están cerca (`DISTANCIA_RELACION`): «sustituye a» también une un municipio con
    los que absorbió, a kilómetros.
    """
    filas = [(r.tipo, r.a, r.b) for lugar in lugares for r in lugar.relaciones]
    if not filas:
        return [], []
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS pg_temp.tmp_rel")
        cur.execute("CREATE TEMP TABLE tmp_rel (tipo text, a text, b text) ON COMMIT DROP")
        with cur.copy("COPY tmp_rel (tipo, a, b) FROM STDIN") as cp:
            for fila in filas:
                cp.write_row(fila)
        cur.execute("""
            WITH ent AS (
                SELECT c.codigo AS qid, c.entidad_id
                  FROM geo.entidad_codigo c
                  JOIN geo.entidad e ON e.id = c.entidad_id AND e.tipo = 'asentamiento'
                 WHERE c.esquema = 'wikidata'
            ), punto AS (
                SELECT DISTINCT ON (f.entidad_id) f.entidad_id, f.geom
                  FROM geo.entidad_frontera f
                 WHERE geometrytype(f.geom) = 'POINT'
                 ORDER BY f.entidad_id, f.id
            )
            SELECT DISTINCT r.tipo, ea.entidad_id, eb.entidad_id
              FROM tmp_rel r
              JOIN ent ea ON ea.qid = r.a
              JOIN ent eb ON eb.qid = r.b
              JOIN punto pa ON pa.entidad_id = ea.entidad_id
              JOIN punto pb ON pb.entidad_id = eb.entidad_id
             WHERE ea.entidad_id <> eb.entidad_id
               AND ST_DWithin(pa.geom::geography, pb.geom::geography,
                              CASE r.tipo WHEN 'sucesion' THEN %(suc)s ELSE %(mismo)s END)
        """, {"suc": DISTANCIA_RELACION["sucesion"], "mismo": DISTANCIA_RELACION["mismo"]})
        mismos: list[tuple[int, int]] = []
        sucesiones: list[tuple[int, int]] = []
        for tipo, a, b in cur.fetchall():
            (sucesiones if tipo == "sucesion" else mismos).append((a, b))
    return mismos, sucesiones


def fusionar_asentamientos(
    conn: psycopg.Connection,
    mismos: list[tuple[int, int]] | None = None,
    sucesiones: list[tuple[int, int]] | None = None,
    _pasada: int = 0,
) -> dict[str, int]:
    """Funde en una sola entidad los asentamientos que son el mismo lugar.

    Además de los pares que llegan (relaciones de Wikidata), busca por NOMBRE: dos
    asentamientos que comparten alguno de sus nombres plegados (cualquier idioma:
    «Dhaka» casa con «Daca» porque esta tiene también la etiqueta inglesa) y están a
    menos de 2 km, o de 10 km si uno es una ciudad grande (rango <= 5). Se excluyen
    los pares de una misma fuente salvo OHM y Wikidata: el Nomenclátor tiene núcleo y
    diseminado homónimos que son dos sitios, y Pleiades separa adrede lugares
    contiguos con el mismo nombre.

    Quién sobrevive y la regla de no unir dos núcleos del Nomenclátor: ver
    `grupos_de_fusion`. Al fundir, el superviviente se queda con todo (códigos,
    puntos, nombres) y la existencia se une. En una SUCESIÓN, los nombres sin fecha de
    la etapa anterior se fechan con la vigencia que le da Wikidata, cortada donde
    empieza la siguiente: Bizancio vale hasta el 330 y Constantinopla del 330 al 1453.
    El código canónico de la absorbida pasa a `asentamiento_alias`.

    Idempotente: sin pares nuevos no hace nada. No hace commit.
    """
    mismos = list(mismos or [])
    sucesiones = list(sucesiones or [])
    n: dict[str, int] = {}
    with conn.cursor() as cur:
        cur.execute(
            "DROP TABLE IF EXISTS pg_temp.tmp_fus_punto, pg_temp.tmp_fus_nombre, "
            "pg_temp.tmp_fusion, pg_temp.tmp_fus_cod"
        )
        cur.execute("""
            CREATE TEMP TABLE tmp_fus_punto ON COMMIT DROP AS
            SELECT DISTINCT ON (a.entidad_id)
                   a.entidad_id, a.fuente_id, a.poblacion_ref,
                   geo.rango_asentamiento(a.clase, a.poblacion_ref) AS rango, f.geom
              FROM geo.asentamiento a
              JOIN geo.entidad_frontera f ON f.entidad_id = a.entidad_id
             WHERE a.dibujable AND geometrytype(f.geom) = 'POINT'
             ORDER BY a.entidad_id, f.id
        """)
        cur.execute("CREATE INDEX ON tmp_fus_punto USING gist (geom)")
        cur.execute("CREATE INDEX ON tmp_fus_punto (entidad_id)")
        cur.execute("""
            CREATE TEMP TABLE tmp_fus_nombre ON COMMIT DROP AS
            SELECT DISTINCT x.entidad_id, geo.plegar(x.nombre) AS n
              FROM (SELECT e.id AS entidad_id, e.nombre FROM geo.entidad e
                      JOIN tmp_fus_punto p ON p.entidad_id = e.id
                    UNION ALL
                    SELECT en.entidad_id, en.nombre FROM geo.entidad_nombre en
                      JOIN tmp_fus_punto p ON p.entidad_id = en.entidad_id) x
             WHERE btrim(x.nombre) <> ''
        """)
        cur.execute("CREATE INDEX ON tmp_fus_nombre (n)")
        cur.execute("ANALYZE tmp_fus_punto")
        cur.execute("ANALYZE tmp_fus_nombre")
        # Mismo nombre y cerca. El lado `a` nunca es del Nomenclátor: todo par válido
        # tiene al menos un miembro de otra fuente, y así el cruce no recorre las
        # decenas de miles de homónimos del NGMEP entre sí.
        cur.execute("""
            SELECT DISTINCT pa.entidad_id, pb.entidad_id
              FROM tmp_fus_nombre na
              JOIN tmp_fus_punto pa ON pa.entidad_id = na.entidad_id
                                   AND pa.fuente_id <> 'ign_cnig_nomenclator'
              JOIN tmp_fus_nombre nb ON nb.n = na.n AND nb.entidad_id <> na.entidad_id
              JOIN tmp_fus_punto pb ON pb.entidad_id = nb.entidad_id
             WHERE (pa.fuente_id <> pb.fuente_id
                    OR pa.fuente_id IN ('ohm_openhistoricalmap', 'wikidata_asentamientos'))
               AND pb.geom && ST_Expand(pa.geom, 0.1)
               AND ST_DWithin(pa.geom::geography, pb.geom::geography,
                              CASE WHEN least(pa.rango, pb.rango) <= 5 THEN 10000 ELSE 2000 END)
        """)
        por_nombre = cur.fetchall()
        n["pares_nombre"] = len(por_nombre)
        n["pares_relacion"] = len(mismos) + len(sucesiones)

        ids = {e for par in [*por_nombre, *mismos, *sucesiones] for e in par}
        if not ids:
            n["fusionadas"] = 0
            return n
        cur.execute("""
            SELECT a.entidad_id, a.fuente_id, geo.rango_asentamiento(a.clase, a.poblacion_ref),
                   a.poblacion_ref
              FROM geo.asentamiento a WHERE a.entidad_id = ANY(%s)
        """, (list(ids),))
        candidatos = {r[0]: Candidato(r[0], r[1], r[2], r[3]) for r in cur.fetchall()}
        destino = grupos_de_fusion([*por_nombre, *mismos], sucesiones, candidatos)

        # Una entidad con datos propios en `indicadores.observacion` no se borra: su
        # FK no es en cascada y el dato se quedaría sin sujeto. Lo que publica
        # `asentamientos-publicar` no cuenta: es una copia de asentamiento_poblacion, que
        # pasa a la superviviente aquí abajo (y lo publicado de la absorbida se borra con ella).
        con_datos = asentamientos_publicar.entidades_con_datos_propios(cur, list(destino))
        destino = {o: d for o, d in destino.items() if o not in con_datos}
        n["fusionadas"] = len(destino)
        n["con_datos_propios"] = len(con_datos)
        if not destino:
            return n

        cur.execute("CREATE TEMP TABLE tmp_fusion (origen bigint PRIMARY KEY, destino bigint) "
                    "ON COMMIT DROP")
        with cur.copy("COPY tmp_fusion (origen, destino) FROM STDIN") as cp:
            for o, d in destino.items():
                cp.write_row((o, d))

        # 1. Nombres de las etapas anteriores, fechados con su vigencia de Wikidata y
        #    cortados donde empieza la siguiente.
        if sucesiones:
            cur.execute("DROP TABLE IF EXISTS pg_temp.tmp_suc")
            cur.execute("CREATE TEMP TABLE tmp_suc (pred bigint, suc bigint) ON COMMIT DROP")
            with cur.copy("COPY tmp_suc (pred, suc) FROM STDIN") as cp:
                for a, b in sucesiones:
                    cp.write_row((a, b))
            # Los bordes primero: `daterange(a, b)` con a > b no da un rango vacío, aborta.
            # LEAST ignora los NULL: sin fin propio, el corte es el inicio de la siguiente.
            cur.execute("""
                WITH bordes AS (
                    SELECT s.pred, lower(fp.vigencia) AS desde,
                           LEAST(upper(fp.vigencia), lower(fs.vigencia)) AS hasta
                      FROM tmp_suc s
                      JOIN tmp_fusion m ON m.origen = s.pred
                      JOIN geo.entidad_frontera fp
                        ON fp.entidad_id = s.pred AND fp.fuente_id = 'wikidata_asentamientos'
                      JOIN geo.entidad_frontera fs
                        ON fs.entidad_id = s.suc AND fs.fuente_id = 'wikidata_asentamientos'
                     WHERE NOT lower_inf(fp.vigencia)
                ), etapa AS (
                    SELECT DISTINCT ON (pred) pred, daterange(desde, hasta) AS rango
                      FROM bordes
                     WHERE hasta IS NULL OR desde < hasta
                     ORDER BY pred, hasta NULLS LAST
                )
                UPDATE geo.entidad_nombre nm SET vigencia = et.rango
                  FROM etapa et
                 WHERE nm.entidad_id = et.pred
                   AND lower_inf(nm.vigencia) AND upper_inf(nm.vigencia)
            """)
            n["nombres_fechados"] = cur.rowcount

        # 2. Códigos: se borran de la absorbida y se ponen en la superviviente (un
        #    código es único en el tiempo, no puede estar en las dos a la vez). Su
        #    canónico pasa a alias.
        cur.execute("""
            CREATE TEMP TABLE tmp_fus_cod ON COMMIT DROP AS
            SELECT m.destino, c.esquema, c.codigo, c.vigencia
              FROM geo.entidad_codigo c JOIN tmp_fusion m ON m.origen = c.entidad_id
        """)
        cur.execute("""
            DELETE FROM geo.entidad_codigo c USING tmp_fusion m WHERE c.entidad_id = m.origen
        """)
        cur.execute("""
            INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
            SELECT destino,
                   CASE WHEN esquema = 'asentamiento' THEN 'asentamiento_alias' ELSE esquema END,
                   codigo, false, vigencia
              FROM tmp_fus_cod
            ON CONFLICT DO NOTHING
        """)
        # 3. Puntos y nombres.
        cur.execute("""
            UPDATE geo.entidad_frontera f SET entidad_id = m.destino
              FROM tmp_fusion m WHERE f.entidad_id = m.origen
        """)
        # Copiar sin duplicar y borrar: dos absorbidas por la misma superviviente pueden
        # traer el mismo nombre (dos nodos de OHM de Haifa con la misma época).
        cur.execute("""
            INSERT INTO geo.entidad_nombre (entidad_id, nombre, lang, primario, vigencia, fuente_id)
            SELECT m.destino, nm.nombre, nm.lang, false, nm.vigencia, nm.fuente_id
              FROM geo.entidad_nombre nm JOIN tmp_fusion m ON m.origen = nm.entidad_id
            ON CONFLICT ON CONSTRAINT entidad_nombre_unico DO NOTHING
        """)
        cur.execute("""
            DELETE FROM geo.entidad_nombre nm USING tmp_fusion m WHERE nm.entidad_id = m.origen
        """)
        # 4. Existencia: si la superviviente no tenía fechas, las de las absorbidas; si
        #    las tenía, la unión. Población, si le faltaba.
        cur.execute("""
            WITH agg AS (
                SELECT m.destino,
                       -- Solo las que tienen fechas: una vigencia abierta `(,)` de una
                       -- absorbida sin fechas taparía las buenas en la unión.
                       range_merge(range_agg(eo.vigencia)
                                   FILTER (WHERE ao.fuente_fechas IS NOT NULL)) AS vig,
                       (array_agg(ao.fuente_fechas ORDER BY ao.fuente_fechas)
                          FILTER (WHERE ao.fuente_fechas IS NOT NULL))[1] AS fuente_fechas,
                       max(ao.poblacion_ref) AS poblacion
                  FROM tmp_fusion m
                  JOIN geo.entidad eo ON eo.id = m.origen
                  JOIN geo.asentamiento ao ON ao.entidad_id = m.origen
                 WHERE ao.fuente_fechas IS NOT NULL OR ao.poblacion_ref IS NOT NULL
                 GROUP BY m.destino
            ), fechas AS (
                UPDATE geo.entidad e
                   SET vigencia = CASE WHEN ad.fuente_fechas IS NULL THEN agg.vig
                                       ELSE range_merge(e.vigencia, agg.vig) END,
                       actualizado_en = now()
                  FROM agg JOIN geo.asentamiento ad ON ad.entidad_id = agg.destino
                 WHERE e.id = agg.destino AND agg.fuente_fechas IS NOT NULL
                RETURNING e.id
            )
            UPDATE geo.asentamiento a
               SET fuente_fechas = COALESCE(a.fuente_fechas, agg.fuente_fechas),
                   poblacion_ref = COALESCE(a.poblacion_ref, agg.poblacion),
                   actualizado_en = now()
              FROM agg WHERE a.entidad_id = agg.destino
        """)
        # La serie de población: un año que ya tenga la superviviente se queda con el
        # suyo; el resto pasa (Bizancio aporta sus cifras antiguas a Estambul).
        cur.execute("""
            INSERT INTO geo.asentamiento_poblacion (entidad_id, anyo, valor, fuente_id)
            SELECT m.destino, ap.anyo, max(ap.valor), ap.fuente_id
              FROM geo.asentamiento_poblacion ap JOIN tmp_fusion m ON m.origen = ap.entidad_id
             GROUP BY m.destino, ap.anyo, ap.fuente_id
            ON CONFLICT DO NOTHING
        """)
        # Lo que `asentamientos-publicar` publicó de la absorbida sigue la suerte de sus filas
        # de asentamiento_poblacion: se va con ella (observacion.entidad_id no cascadea) y la
        # siguiente `asentamientos-publicar` publica en la superviviente lo que le ha llegado.
        n["observaciones_borradas"] = asentamientos_publicar.borrar_de_absorbidas(cur)
        # 5. La absorbida desaparece (en cascada: atributos, aristas, lo que quede).
        cur.execute("""
            DELETE FROM geo.entidad_jerarquia j USING tmp_fusion m WHERE j.hijo_id = m.origen
        """)
        cur.execute("DELETE FROM geo.entidad e USING tmp_fusion m WHERE e.id = m.origen")
        n["borradas"] = cur.rowcount
    # Una fusión destapa otras: la superviviente hereda nombres y puede casar ahora con
    # un vecino que antes no compartía ninguno. Se repite hasta que no quede nada.
    if _pasada < 4:
        siguiente = fusionar_asentamientos(conn, _pasada=_pasada + 1)
        for k in ("fusionadas", "borradas", "observaciones_borradas"):
            n[k] = n.get(k, 0) + siguiente.get(k, 0)
        n["pasadas"] = siguiente.get("pasadas", 1) + 1
    return n


def refrescar_mapa_asentamientos(conn: psycopg.Connection) -> int | None:
    """Refresca lo que lee el mapa de puntos (`geo.asentamiento_mapa`, 110).

    Lo llama toda ingesta que toque asentamientos al terminar: la matview no se
    refresca sola y, sin esto, el mapa seguiría pintando la carga anterior. Devuelve
    cuántos asentamientos quedan dibujables, o `None` si la base aún no tiene la 110
    (el comando sigue valiendo en una base a medio migrar).
    """
    with conn.cursor() as cur:
        cur.execute("SELECT to_regprocedure('geo.refrescar_asentamientos(boolean)') IS NOT NULL")
        if not cur.fetchone()[0]:
            return None
        cur.execute("SELECT geo.refrescar_asentamientos()")
        return cur.fetchone()[0]


# ── Mesa electoral (detalle) ───────────────────────────────────────────────────

def upsert_mesas(
    conn: psycopg.Connection,
    mesas: Iterable[tuple[str, str]],
) -> dict[str, int]:
    """Puebla geo.mesa_electoral y devuelve {mesa_codigo → mesa_id}.

    `mesas` = iterable de (mesa_codigo, cusec). El municipio se resuelve por cusec[:5] y
    la sección por su CUSEC. El trigger trg_mesa_entity crea la entidad. Las mesas cuyo
    municipio no exista en geo.municipio se omiten (no insertan).

    Va por COPY a una tabla temporal y un único upsert. Queda igual que el upsert
    fila a fila que sustituye: si una mesa se repite gana su última aparición y las
    nuevas entran (y toman `id`) en el orden de la fuente.
    """
    with conn.cursor() as cur:
        _copiar_a_temporal(
            cur, "tmp_mesa",
            "ord integer, codigo_ine text, cusec text, municipio bpchar",
            ((i, mesa_cod, cusec, cusec[:5]) for i, (mesa_cod, cusec) in enumerate(mesas)),
        )
        cur.execute("""
            WITH u AS (
                SELECT DISTINCT ON (t.codigo_ine)
                       t.codigo_ine, t.cusec, t.municipio,
                       min(t.ord) OVER (PARTITION BY t.codigo_ine) AS ord
                  FROM tmp_mesa t
                 ORDER BY t.codigo_ine, t.ord DESC
            )
            INSERT INTO geo.mesa_electoral
                (codigo_ine, municipio_id, seccion_id, seccion_censal, entity_id)
            SELECT u.codigo_ine, m.id, s.id, u.cusec, me.entity_id
              FROM u
              JOIN geo.municipio m ON m.codigo_ine = u.municipio
              LEFT JOIN geo.seccion_censal s ON s.codigo_ine = u.cusec::bpchar
              -- La entidad de la mesa que ya existe: el trigger BEFORE INSERT
              -- (trg_mesa_entity) salta aunque la fila acabe en el ON CONFLICT, y
              -- sin esto cada recarga dejaba una entidad 'mesa' huérfana por mesa.
              LEFT JOIN geo.mesa_electoral me ON me.codigo_ine = u.codigo_ine
             ORDER BY u.ord
            ON CONFLICT (codigo_ine) DO UPDATE
            SET municipio_id   = EXCLUDED.municipio_id,
                seccion_id     = EXCLUDED.seccion_id,
                seccion_censal = EXCLUDED.seccion_censal
            RETURNING codigo_ine, id
        """)
        return dict(cur.fetchall())


def upsert_resultados_mesa(
    conn: psycopg.Connection,
    eleccion_id: str,
    votos_mesa: dict[tuple[str, str], int],   # (mesa_codigo, codigo_mir) → votos
    map_codigo_id: dict[str, int],
    mesa_id_map: dict[str, int],
) -> int:
    """Inserta votos por (eleccion, mesa, candidatura). Suma si dos candidaturas MIR
    mapean al mismo partido (coaliciones)."""
    acc: dict[tuple[int, int], int] = {}
    for (mesa_cod, cod_mir), v in votos_mesa.items():
        mesa_id = mesa_id_map.get(mesa_cod)
        cand_id = map_codigo_id.get(cod_mir)
        if mesa_id is None or cand_id is None:
            continue
        key = (mesa_id, cand_id)
        acc[key] = acc.get(key, 0) + v
    sql = """
        INSERT INTO elections.resultado_mesa (eleccion_id, mesa_id, candidatura_id, votos)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (eleccion_id, mesa_id, candidatura_id) DO UPDATE
        SET votos = EXCLUDED.votos
    """
    with conn.cursor() as cur:
        cur.executemany(sql, [
            (eleccion_id, mid, cid, votos) for (mid, cid), votos in acc.items()
        ])
    return len(acc)


def upsert_censo_mesa(
    conn: psycopg.Connection,
    eleccion_id: str,
    totales_mesa: dict[str, TotalesMesa],     # mesa_codigo → TotalesMesa
    mesa_id_map: dict[str, int],
) -> int:
    sql = """
        INSERT INTO elections.censo_mesa
            (eleccion_id, mesa_id, censo, votantes, votos_validos, votos_blancos, votos_nulos)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (eleccion_id, mesa_id) DO UPDATE
        SET censo         = EXCLUDED.censo,
            votantes      = EXCLUDED.votantes,
            votos_validos = EXCLUDED.votos_validos,
            votos_blancos = EXCLUDED.votos_blancos,
            votos_nulos   = EXCLUDED.votos_nulos
    """
    rows = []
    for mesa_cod, t in totales_mesa.items():
        mid = mesa_id_map.get(mesa_cod)
        if mid is None:
            continue
        rows.append((eleccion_id, mid, t.censo, t.votantes,
                     t.votos_validos, t.votos_blancos, t.votos_nulos))
    with conn.cursor() as cur:
        cur.executemany(sql, rows)
    return len(rows)
