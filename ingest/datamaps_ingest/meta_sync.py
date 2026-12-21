"""Mantiene `meta.campo` al día por introspección del esquema.

La semilla de la migración 041 da de alta los objetos y los campos del núcleo —
lo que hace falta para que un `migrate up` a secas deje una UI utilizable. Este
comando rellena el resto y detecta la deriva que produce cada migración futura
que añade o quita columnas.

Dos reglas que gobiernan el módulo:

1. **Nunca borra.** Una columna que desaparece marca su campo `activo = false`.
   Borrarlo perdería también la curación humana (el label, la ayuda, el orden) y
   la información de que ese campo existió.
2. **No pisa lo curado a mano.** En un campo que ya existe solo se corrige lo que
   se deduce del esquema (tipo, obligatoriedad, unicidad). El `label`, la
   `ayuda`, el `orden` y `en_listado` son decisiones de presentación y se
   respetan; si `meta-sync` los reescribiera, cada ejecución desharía el trabajo
   de quien afinó la pantalla.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg

# information_schema.data_type → meta.campo.tipo
TIPOS: dict[str, str] = {
    "text": "texto",
    "character varying": "texto",
    "character": "texto",
    "citext": "texto",
    "smallint": "entero",
    "integer": "entero",
    "bigint": "entero",
    "numeric": "numero",
    "real": "numero",
    "double precision": "numero",
    "boolean": "booleano",
    "date": "fecha",
    "timestamp with time zone": "fecha_hora",
    "timestamp without time zone": "fecha_hora",
    "uuid": "uuid",
    "jsonb": "json",
    "json": "json",
}

# Columnas que nunca interesan en un formulario: son fontanería del esquema.
IGNORADAS = frozenset({"creado_en", "created_at", "actualizado_en", "updated_at"})


@dataclass
class Cambio:
    objeto: str
    campo: str
    accion: str  # alta | actualiza | desactiva
    detalle: str = ""

    def __str__(self) -> str:
        base = f"{self.accion:10} {self.objeto}.{self.campo}"
        return f"{base}  {self.detalle}" if self.detalle else base


def tipo_de(data_type: str, udt_name: str) -> str:
    """Traduce el tipo de Postgres al vocabulario del metamodelo.

    PostGIS llega como `USER-DEFINED` con `udt_name='geometry'`; sin este caso
    especial, las geometrías caerían en el cajón de sastre y la UI intentaría
    pintar un campo de texto con un MultiPolygon dentro.
    """
    if udt_name == "geometry":
        return "geometria"
    if data_type == "ARRAY":
        return "json"
    return TIPOS.get(data_type, "texto")


def _columnas(
    conn: psycopg.Connection, esquema: str, tabla: str
) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name, data_type, udt_name, is_nullable, ordinal_position
              FROM information_schema.columns
             WHERE table_schema = %s AND table_name = %s
             ORDER BY ordinal_position
            """,
            (esquema, tabla),
        )
        return [
            {
                "nombre": r[0],
                "tipo": tipo_de(r[1], r[2]),
                "requerido": r[3] == "NO",
                "orden": r[4] * 10,
            }
            for r in cur.fetchall()
        ]


def _unicas(conn: psycopg.Connection, esquema: str, tabla: str) -> set[str]:
    """Columnas con restricción de unicidad de una sola columna. Las compuestas
    no se marcan: 'único' en un formulario de un campo no significaría lo mismo."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.attname
              FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
              JOIN pg_namespace n ON n.oid = t.relnamespace
              JOIN unnest(c.conkey) AS k(attnum) ON true
              JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
             WHERE n.nspname = %s AND t.relname = %s
               AND c.contype IN ('p','u')
               AND array_length(c.conkey, 1) = 1
            """,
            (esquema, tabla),
        )
        return {r[0] for r in cur.fetchall()}


def sincronizar(
    conn: psycopg.Connection,
    *,
    solo_objeto: str | None = None,
    dry_run: bool = False,
) -> list[Cambio]:
    """Recorre los objetos mapeados y cuadra `meta.campo` con el esquema real."""
    with conn.cursor() as cur:
        cur.execute(
            """
            -- Se introspecciona la relación por la que se LEE. Si el objeto
            -- declara `vista_lectura`, es esa: los campos alimentan el SELECT
            -- del grid, y pedirle a una vista las columnas de su tabla base
            -- falla con `undefined_column` (la vista de observaciones, por
            -- ejemplo, no expone `run_id` ni `periodo_codigo`).
            SELECT id, clave,
                   coalesce(split_part(vista_lectura, '.', 1), esquema_fisico),
                   coalesce(nullif(split_part(vista_lectura, '.', 2), ''), tabla_fisica)
              FROM meta.objeto
             WHERE clase = 'mapeado' AND activo
               AND (%s::text IS NULL OR clave = %s)
             ORDER BY orden, clave
            """,
            (solo_objeto, solo_objeto),
        )
        objetos = cur.fetchall()

    if solo_objeto and not objetos:
        raise RuntimeError(f"El objeto {solo_objeto!r} no existe o no es mapeado")

    cambios: list[Cambio] = []
    for objeto_id, clave, esquema, tabla in objetos:
        columnas = _columnas(conn, esquema, tabla)
        if not columnas:
            cambios.append(
                Cambio(clave, "*", "desactiva", f"la tabla {esquema}.{tabla} no existe")
            )
            continue

        unicas = _unicas(conn, esquema, tabla)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT clave, columna_fisica, tipo, activo FROM meta.campo WHERE objeto_id = %s",
                (objeto_id,),
            )
            existentes = {r[0]: {"columna": r[1], "tipo": r[2], "activo": r[3]}
                          for r in cur.fetchall()}

        vistas: set[str] = set()
        for col in columnas:
            nombre = col["nombre"]
            if nombre in IGNORADAS:
                continue
            vistas.add(nombre)
            actual = existentes.get(nombre)

            if actual is None:
                cambios.append(Cambio(clave, nombre, "alta", col["tipo"]))
                if not dry_run:
                    _insertar(conn, objeto_id, col, nombre in unicas)
            elif actual["tipo"] != col["tipo"] or not actual["activo"]:
                cambios.append(
                    Cambio(clave, nombre, "actualiza", f"{actual['tipo']} → {col['tipo']}")
                )
                if not dry_run:
                    _actualizar(conn, objeto_id, nombre, col, nombre in unicas)

        for nombre, datos in existentes.items():
            if nombre not in vistas and datos["activo"] and datos["columna"] is not None:
                cambios.append(Cambio(clave, nombre, "desactiva", "la columna ya no existe"))
                if not dry_run:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE meta.campo SET activo = false "
                            "WHERE objeto_id = %s AND clave = %s",
                            (objeto_id, nombre),
                        )

    if not dry_run:
        _refrescar_estimaciones(conn)
    return cambios


def _insertar(
    conn: psycopg.Connection, objeto_id: int, col: dict[str, Any], unico: bool
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO meta.campo
                (objeto_id, clave, label, tipo, columna_fisica, requerido, unico,
                 solo_lectura, orden, en_listado)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (objeto_id, clave) DO NOTHING
            """,
            (
                objeto_id, col["nombre"], _etiqueta(col["nombre"]), col["tipo"],
                col["nombre"], col["requerido"], unico,
                # Las geometrías nunca se editan desde la web: hace falta editor
                # de mapa, SRID y validación PostGIS, y su dueño es el pipeline.
                col["tipo"] == "geometria",
                col["orden"],
                # Los campos que solo estorban en una tabla ancha entran ocultos.
                col["tipo"] not in ("geometria", "json", "texto_largo"),
            ),
        )


def _actualizar(
    conn: psycopg.Connection, objeto_id: int, nombre: str, col: dict[str, Any], unico: bool
) -> None:
    # Ojo: NO se tocan label, ayuda, orden ni en_listado. Son curación humana.
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE meta.campo
               SET tipo = %s, requerido = %s, unico = %s, activo = true
             WHERE objeto_id = %s AND clave = %s
            """,
            (col["tipo"], col["requerido"], unico, objeto_id, nombre),
        )


def _refrescar_estimaciones(conn: psycopg.Connection) -> None:
    """`pg_class.reltuples` en vez de `count(*)`: el navegador de datos muestra
    un total aproximado y no puede permitirse contar millones de filas.

    `reltuples` vale **-1** en una tabla que nunca ha pasado por ANALYZE. Eso se
    guarda como NULL, no como 0: decir "0 filas" de una tabla que tiene treinta
    es peor que decir "no lo sé", porque invita a pensar que la ingesta falló.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE meta.objeto o
               SET filas_estimadas = CASE WHEN c.reltuples < 0 THEN NULL
                                          ELSE c.reltuples::bigint END,
                   actualizado_en = now()
              FROM pg_class c
              JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE o.clase = 'mapeado'
               AND n.nspname = o.esquema_fisico
               AND c.relname = o.tabla_fisica
            """
        )


def _etiqueta(nombre: str) -> str:
    """`codigo_ine` → `Codigo ine`. Un punto de partida razonable que un humano
    afina después; `meta-sync` ya no lo volverá a tocar."""
    return nombre.replace("_", " ").capitalize()
