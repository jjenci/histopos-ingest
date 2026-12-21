"""Expresiones destacadas de cada indicador (migración 163, `indicadores.expresion_destacada`).

Un atajo del selector («PIB PPA per cápita», «% 65 años o más», «RNB per cápita (Atlas)»):
un punto concreto del espacio de expresiones de un indicador, con rótulo y ayuda. El dueño es
`catalogs/expresiones_destacadas.csv`, que `destacadas-load` vuelca: upsert por `id` y borrado
de lo que ya no esté en el CSV. El inglés de `rotulo` y `ayuda` va en `traducciones_en.csv`
(ámbito `expresion_destacada`).

Columnas del CSV:
  id           global y estable: la app lo busca por id y lo guarda en vistas (`[a-z0-9_]+`)
  indicador    código de `indicadores.indicador`
  orden        entero > 0, único entre las destacadas del mismo indicador
  dimensiones  objeto JSON eje → valor (texto), no vacío; la BD lo valida contra el vocabulario
  rotulo       texto del botón, obligatorio
  ayuda        texto del `title`, opcional
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import psycopg

CSV_DESTACADAS = (Path(__file__).resolve().parent.parent / "catalogs"
                  / "expresiones_destacadas.csv")
COLUMNAS = ("id", "indicador", "orden", "dimensiones", "rotulo", "ayuda")
TABLA = "indicadores.expresion_destacada"

_ID = re.compile(r"[a-z0-9_]+")
_SMALLINT_MAX = 32767


class CatalogoDestacadasError(ValueError):
    """El CSV de expresiones destacadas no se puede cargar."""


class SinMigracionError(RuntimeError):
    """Falta la migración 163 (`indicadores.expresion_destacada`)."""


class CargaPeligrosaError(RuntimeError):
    """La carga vaciaría o casi vaciaría la tabla: casi siempre, un CSV truncado."""


@dataclass(frozen=True)
class Destacada:
    id: str
    indicador: str
    orden: int
    dimensiones: dict[str, str]
    rotulo: str
    ayuda: str | None

    def expresion(self) -> str:
        """Forma canónica de las dimensiones (claves ordenadas), para comparar."""
        return json.dumps(self.dimensiones, sort_keys=True, ensure_ascii=False)


def _dimensiones(texto: str, donde: str, errores: list[str]) -> dict[str, str] | None:
    try:
        valor = json.loads(texto)
    except json.JSONDecodeError as exc:
        errores.append(f"{donde}: dimensiones no es JSON ({exc.msg})")
        return None
    if not isinstance(valor, dict) or not valor:
        errores.append(f"{donde}: dimensiones tiene que ser un objeto no vacío")
        return None
    malos = [k for k, v in valor.items() if not k or not isinstance(v, str) or not v]
    if malos:
        errores.append(f"{donde}: dimensiones con eje vacío o valor que no es texto: {malos}")
        return None
    return valor


def _fila(r: dict[str, str | None], linea: int, errores: list[str]) -> Destacada | None:
    v = {c: (r.get(c) or "") for c in COLUMNAS}
    id_ = v["id"]
    donde = f"línea {linea} ({id_ or 'sin id'})"
    n = len(errores)
    if not _ID.fullmatch(id_):
        errores.append(f"{donde}: id vacío o con caracteres fuera de [a-z0-9_]")
    if not _ID.fullmatch(v["indicador"]):
        errores.append(f"{donde}: indicador vacío o mal formado")
    if not v["rotulo"].strip():
        errores.append(f"{donde}: rótulo vacío")
    if v["ayuda"] and not v["ayuda"].strip():
        errores.append(f"{donde}: ayuda en blanco (déjala vacía del todo)")
    orden = None
    try:
        orden = int(v["orden"])
    except ValueError:
        errores.append(f"{donde}: orden={v['orden']!r} no es un entero")
    else:
        if not 0 < orden <= _SMALLINT_MAX:
            errores.append(f"{donde}: orden={orden} fuera de 1..{_SMALLINT_MAX}")
    dims = _dimensiones(v["dimensiones"], donde, errores)
    if len(errores) > n or orden is None or dims is None:
        return None
    return Destacada(id_, v["indicador"], orden, dims, v["rotulo"], v["ayuda"] or None)


def load_destacadas(path: Path | None = None) -> list[Destacada]:
    """Lee y valida el CSV. Con cualquier error lanza `CatalogoDestacadasError` con todos."""
    ruta = path or CSV_DESTACADAS
    with ruta.open(newline="", encoding="utf-8") as fh:
        lector = csv.DictReader(fh)
        if tuple(lector.fieldnames or ()) != COLUMNAS:
            raise CatalogoDestacadasError(
                f"{ruta.name}: cabecera {lector.fieldnames}, se esperaba {list(COLUMNAS)}")
        errores: list[str] = []
        filas = [f for n, r in enumerate(lector, start=2) if (f := _fila(r, n, errores))]
    ids: set[str] = set()
    expresiones: dict[tuple[str, str], str] = {}
    ordenes: dict[tuple[str, int], str] = {}
    for f in filas:
        if f.id in ids:
            errores.append(f"{f.id}: id repetido")
        ids.add(f.id)
        if (otro := expresiones.setdefault((f.indicador, f.expresion()), f.id)) != f.id:
            errores.append(f"{f.id}: la misma expresión de {f.indicador} que {otro}")
        if (otro := ordenes.setdefault((f.indicador, f.orden), f.id)) != f.id:
            errores.append(f"{f.id}: el mismo orden {f.orden} en {f.indicador} que {otro}")
    if errores:
        raise CatalogoDestacadasError(f"{ruta.name}: " + "; ".join(errores))
    return filas


def _exige_migracion(cur: psycopg.Cursor) -> None:
    cur.execute(f"SELECT to_regclass('{TABLA}')")
    if cur.fetchone()[0] is None:
        raise SinMigracionError("falta la migración 163_expresion_destacada: aplícala antes")


def cargar(conn: psycopg.Connection, filas: Iterable[Destacada], *,
           permitir_vacio: bool = False, permitir_borrado: bool = False) -> dict[str, int]:
    """El CSV manda: borra lo que no está y hace upsert por `id` del resto.

    Dos guardas contra un CSV truncado, que borraría los atajos sin avisar: sin filas no se
    carga nada (salvo `permitir_vacio`), y tampoco si se borraría más de la mitad de las
    filas que hay (salvo `permitir_borrado`). Ninguna de las dos escribe antes de fallar.

    Una fila que no cambia no se escribe. Primero borra, para que un atajo renombrado (id
    nuevo, misma expresión) no choque con el viejo; la unicidad de la expresión se comprueba
    al final (DEFERRABLE en la 163), así dos ids pueden intercambiarse la expresión. Un
    indicador o un valor de eje desconocidos los rechaza la BD (FK y trigger de la 163).
    La transacción es de quien llama.
    """
    filas = list(filas)
    if not filas and not permitir_vacio:
        raise CargaPeligrosaError(
            "el CSV no trae ninguna destacada: borraría todas las de la BD. Si es lo que "
            "quieres, repite con --permitir-vacio")
    ids = [f.id for f in filas]
    cuenta = {"nuevas": 0, "cambiadas": 0, "iguales": 0, "borradas": 0}
    with conn.cursor() as cur:
        _exige_migracion(cur)
        cur.execute(f"SELECT count(*), count(*) FILTER (WHERE id <> ALL(%s)) FROM {TABLA}",
                    (ids,))
        hay, sobran = cur.fetchone()
        if filas and not permitir_borrado and sobran * 2 > hay:
            raise CargaPeligrosaError(
                f"la carga borraría {sobran} de las {hay} destacadas de la BD (más de la "
                "mitad): ¿CSV truncado? Si es lo que quieres, repite con --permitir-borrado")
        cur.execute("SET CONSTRAINTS indicadores.expresion_destacada_expresion_key DEFERRED")
        cur.execute(f"DELETE FROM {TABLA} WHERE id <> ALL(%s)", (ids,))
        cuenta["borradas"] = cur.rowcount
        for f in filas:
            cur.execute(
                f"""
                INSERT INTO {TABLA} AS d (id, indicador, dimensiones, rotulo, ayuda, orden)
                VALUES (%s, %s, %s::jsonb, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE
                   SET indicador = EXCLUDED.indicador,
                       dimensiones = EXCLUDED.dimensiones,
                       rotulo = EXCLUDED.rotulo,
                       ayuda = EXCLUDED.ayuda,
                       orden = EXCLUDED.orden
                 WHERE (d.indicador, d.dimensiones, d.rotulo, d.ayuda, d.orden)
                       IS DISTINCT FROM (EXCLUDED.indicador, EXCLUDED.dimensiones,
                                         EXCLUDED.rotulo, EXCLUDED.ayuda, EXCLUDED.orden)
                RETURNING xmax = 0
                """,
                (f.id, f.indicador, json.dumps(f.dimensiones, ensure_ascii=False),
                 f.rotulo, f.ayuda, f.orden),
            )
            fila = cur.fetchone()
            if fila is None:
                cuenta["iguales"] += 1
            elif fila[0]:
                cuenta["nuevas"] += 1
            else:
                cuenta["cambiadas"] += 1
    return cuenta
