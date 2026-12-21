"""Colores curados de partido (migración 181, `elections.color_partido_curado`).

Los adaptadores de las elecciones de fuera no traen color: el partido se guarda con el gris de
relleno (`#888888`). Para que el mapa del ganador no salga gris, las jurisdicciones con
`jurisdiccion.color_partido = 'curado'` pintan, cuando el partido no tiene color propio, el de un
catálogo corto y curado por jurisdicción y sigla (la sigla publicada dentro de su jurisdicción:
«CDU» en Alemania no es nada en Portugal). Era `CATALOGO_COLORES` de la app
(`web/lib/core/coloresPartido.ts`); el dueño es ahora `catalogs/colores_partido.csv`, que
`colores-partido-load` vuelca: upsert por (jurisdicción, sigla) y borrado de lo que ya no esté.
`elections.v_partido` aplica la regla.

Nunca escribe `elections.partido.color_hex` (ni de las generales ni de nadie), y no admite filas de
una jurisdicción que pinta el color de la BD tal cual (`color_partido = 'bd'`, el Congreso): no
pintarían nada. Dar color a los partidos grises del Congreso es una decisión del dueño (D-6).

Columnas del CSV:
  jurisdiccion_id  id de `elections.jurisdiccion` (`DE-BT`)
  sigla            la sigla exacta de `elections.partido` en esa jurisdicción, sin recortar
  color_hex        `#RRGGBB`
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import psycopg

CSV_COLORES = Path(__file__).resolve().parent.parent / "catalogs" / "colores_partido.csv"
COLUMNAS = ("jurisdiccion_id", "sigla", "color_hex")
TABLA = "elections.color_partido_curado"

_JURISDICCION = re.compile(r"[A-Z]{2}-[A-Z]{2,4}")
_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")


class CatalogoColoresError(ValueError):
    """El CSV de colores de partido no se puede cargar."""


class SinMigracionError(RuntimeError):
    """Falta la migración 181 (`elections.color_partido_curado`)."""


class CargaPeligrosaError(RuntimeError):
    """La carga no se puede hacer tal cual: vaciaría la tabla o tocaría lo que no debe."""


@dataclass(frozen=True)
class ColorCurado:
    jurisdiccion_id: str
    sigla: str
    color_hex: str


def load_colores(path: Path | None = None) -> list[ColorCurado]:
    """Lee y valida el CSV. Con cualquier error lanza `CatalogoColoresError` con todos."""
    ruta = path or CSV_COLORES
    with ruta.open(newline="", encoding="utf-8") as fh:
        lector = csv.DictReader(fh)
        if tuple(lector.fieldnames or ()) != COLUMNAS:
            raise CatalogoColoresError(
                f"{ruta.name}: cabecera {lector.fieldnames}, se esperaba {list(COLUMNAS)}")
        errores: list[str] = []
        filas: list[ColorCurado] = []
        vistas: set[tuple[str, str]] = set()
        for n, r in enumerate(lector, start=2):
            j, sigla, color = (r.get(c) or "" for c in COLUMNAS)
            donde = f"línea {n} ({j}·{sigla})"
            if not _JURISDICCION.fullmatch(j):
                errores.append(f"{donde}: jurisdiccion_id mal formada")
            if not sigla or sigla != sigla.strip():
                errores.append(f"{donde}: sigla vacía o con espacios en los bordes")
            if not _COLOR.fullmatch(color):
                errores.append(f"{donde}: color_hex={color!r} no es #RRGGBB")
            if (j, sigla) in vistas:
                errores.append(f"{donde}: fila repetida")
            vistas.add((j, sigla))
            filas.append(ColorCurado(j, sigla, color))
    if errores:
        raise CatalogoColoresError(f"{ruta.name}: " + "; ".join(errores))
    return filas


def _exige_migracion(cur: psycopg.Cursor) -> None:
    cur.execute(f"SELECT to_regclass('{TABLA}')")
    if cur.fetchone()[0] is None:
        raise SinMigracionError("falta la migración 181_elecciones_periodos_vocabulario: "
                                "aplícala antes")


def cargar(conn: psycopg.Connection, filas: Iterable[ColorCurado], *,
           permitir_vacio: bool = False, permitir_borrado: bool = False) -> dict[str, int]:
    """El CSV manda: borra lo que no está y hace upsert del resto por (jurisdicción, sigla).

    Antes de escribir nada comprueba que todas las jurisdicciones existen y pintan con la regla
    `curado`, y dos guardas contra un CSV truncado: sin filas no carga (salvo `permitir_vacio`),
    ni si borraría más de la mitad de lo que hay (salvo `permitir_borrado`). Una fila que no
    cambia no se escribe. La transacción es de quien llama.
    """
    filas = list(filas)
    if not filas and not permitir_vacio:
        raise CargaPeligrosaError(
            "el CSV no trae ningún color: borraría todos los de la BD. Si es lo que quieres, "
            "repite con --permitir-vacio")
    cuenta = {"nuevas": 0, "cambiadas": 0, "iguales": 0, "borradas": 0}
    jurs = sorted({f.jurisdiccion_id for f in filas})
    with conn.cursor() as cur:
        _exige_migracion(cur)
        cur.execute("SELECT id, color_partido FROM elections.jurisdiccion"
                    " WHERE id = ANY(%s::text[])", (jurs,))
        regla = dict(cur.fetchall())
        faltan = [j for j in jurs if j not in regla]
        if faltan:
            raise CargaPeligrosaError(
                f"jurisdicciones que no existen en la BD: {', '.join(faltan)} (siémbralas antes: "
                "scripts/sembrar_jurisdicciones.sql)")
        en_bd = [j for j in jurs if regla[j] != "curado"]
        if en_bd:
            raise CargaPeligrosaError(
                f"{', '.join(en_bd)} pinta el color de la BD tal cual (color_partido = 'bd'): un "
                "color curado no pintaría nada. Cambiar esa regla es una decisión del dueño")
        claves = [f"{f.jurisdiccion_id}\x1f{f.sigla}" for f in filas]
        cur.execute(
            f"SELECT count(*), count(*) FILTER (WHERE jurisdiccion_id || chr(31) || sigla"
            f" <> ALL(%s::text[])) FROM {TABLA}", (claves,))
        hay, sobran = cur.fetchone()
        if filas and not permitir_borrado and sobran * 2 > hay:
            raise CargaPeligrosaError(
                f"la carga borraría {sobran} de los {hay} colores de la BD (más de la mitad): "
                "¿CSV truncado? Si es lo que quieres, repite con --permitir-borrado")
        cur.execute(f"DELETE FROM {TABLA}"
                    " WHERE jurisdiccion_id || chr(31) || sigla <> ALL(%s::text[])", (claves,))
        cuenta["borradas"] = cur.rowcount
        for f in filas:
            cur.execute(
                f"""
                INSERT INTO {TABLA} AS d (jurisdiccion_id, sigla, color_hex)
                VALUES (%s, %s, %s)
                ON CONFLICT (jurisdiccion_id, sigla) DO UPDATE
                   SET color_hex = EXCLUDED.color_hex
                 WHERE d.color_hex IS DISTINCT FROM EXCLUDED.color_hex
                RETURNING xmax = 0
                """,
                (f.jurisdiccion_id, f.sigla, f.color_hex),
            )
            fila = cur.fetchone()
            if fila is None:
                cuenta["iguales"] += 1
            elif fila[0]:
                cuenta["nuevas"] += 1
            else:
                cuenta["cambiadas"] += 1
    return cuenta
