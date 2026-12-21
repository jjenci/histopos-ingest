"""Niveles por ámbito y cartografía (migración 169): el catálogo y el relleno.

`geo.nivel_local` dice, para un ámbito y una cartografía, cómo se llama cada nivel por debajo
(«Comunidades autónomas», «Regiones»…), desde qué zoom se enseña y con qué nivel de
`indicadores.nivel_esquema` se piden sus datos. Lo curado vive en
`catalogs/niveles_locales.csv`, que `niveles-load` vuelca (upsert por ámbito, cartografía y
profundidad; no borra: el resto de filas las ponen la 131/144 y `refrescar_niveles`). El
inglés de las etiquetas va en `traducciones_en.csv`, ámbito `nivel_local` (la clave es el
texto en español).

Columnas del CSV:
  ambito       token de `geo.ubicacion_de` (`iso_3166_1_alpha3:ESP`, `un_m49:001` = el mundo):
               un país o el mundo. Lo del mundo vale para todo país que no diga otra cosa
               (el nivel del dato de las divisiones de CGAZ, p. ej.).
  cartografia  id de `geo.cartografia`
  profundidad  declarada (país 0, subregión -1, región -2, primer nivel bajo el país 1)
  label_sing, label_plur  las dos o ninguna; vacías = no las fija el catálogo
  zoom_min     zoom del mapa desde el que se enseña el nivel (0-24), opcional
  nivel_dato   nivel de `indicadores.nivel_esquema`, opcional

`refrescar()` llama a `geo.refrescar_niveles` cartografía a cartografía, con un COMMIT por
cartografía: cada una es una transacción de segundos a un par de minutos que solo bloquea
filas de `geo.ubicacion_nivel` y `geo.nivel_local` (la web sigue leyendo).
"""

from __future__ import annotations

import csv
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CSV_NIVELES = Path(__file__).resolve().parent.parent / "catalogs" / "niveles_locales.csv"
COLUMNAS = ("ambito", "cartografia", "profundidad", "label_sing", "label_plur", "zoom_min",
            "nivel_dato")

# La gramática de `geo.ubicacion_de` (y de /api/gobierno): prefijo:código.
_TOKEN = re.compile(r"[a-z][a-z0-9_]{0,31}:[A-Za-z0-9_.:\-]{1,64}")
_ID = re.compile(r"[a-z0-9_]+")


class CatalogoNivelesError(ValueError):
    """El CSV de niveles no se puede cargar."""


class SinMigracionError(RuntimeError):
    """Falta la migración 169 (`geo.ubicacion_nivel`, `geo.nivel_local` por cartografía)."""


@dataclass(frozen=True)
class Nivel:
    ambito: str
    cartografia: str
    profundidad: int
    label_sing: str | None
    label_plur: str | None
    zoom_min: float | None
    nivel_dato: str | None


def _opcional(valor: str | None) -> str | None:
    v = (valor or "").strip()
    return v or None


def _fila(r: dict[str, str | None], linea: int, errores: list[str]) -> Nivel | None:
    donde = f"línea {linea}"
    ambito = (r.get("ambito") or "").strip()
    cartografia = (r.get("cartografia") or "").strip()
    malos = len(errores)
    if not _TOKEN.fullmatch(ambito):
        errores.append(f"{donde}: ámbito {ambito!r} no es un token esquema:código")
    if not _ID.fullmatch(cartografia):
        errores.append(f"{donde}: cartografía {cartografia!r} no es un id")
    try:
        profundidad = int((r.get("profundidad") or "").strip())
    except ValueError:
        errores.append(f"{donde}: profundidad no es un entero")
        profundidad = 0
    sing, plur = _opcional(r.get("label_sing")), _opcional(r.get("label_plur"))
    if (sing is None) != (plur is None):
        errores.append(f"{donde}: label_sing y label_plur van las dos o ninguna")
    zoom: float | None = None
    if (texto := _opcional(r.get("zoom_min"))) is not None:
        try:
            zoom = float(texto)
        except ValueError:
            errores.append(f"{donde}: zoom_min no es un número")
        else:
            if not 0 <= zoom <= 24:
                errores.append(f"{donde}: zoom_min fuera de 0-24")
    nivel_dato = _opcional(r.get("nivel_dato"))
    if nivel_dato is not None and not _ID.fullmatch(nivel_dato):
        errores.append(f"{donde}: nivel_dato {nivel_dato!r} no es una clave")
    if sing is None and zoom is None and nivel_dato is None:
        errores.append(f"{donde}: la fila no fija nada (ni etiqueta, ni zoom, ni nivel del dato)")
    if len(errores) > malos:
        return None
    return Nivel(ambito, cartografia, profundidad, sing, plur, zoom, nivel_dato)


def load_niveles(path: Path | None = None) -> list[Nivel]:
    with (path or CSV_NIVELES).open(newline="", encoding="utf-8") as fh:
        lector = csv.DictReader(fh)
        if tuple(lector.fieldnames or ()) != COLUMNAS:
            raise CatalogoNivelesError(
                f"cabecera {lector.fieldnames}, se esperaba {list(COLUMNAS)}")
        errores: list[str] = []
        filas = [f for i, r in enumerate(lector, start=2)
                 if (f := _fila(r, i, errores)) is not None]
    vistas: set[tuple[str, str, int]] = set()
    for f in filas:
        clave = (f.ambito, f.cartografia, f.profundidad)
        if clave in vistas:
            errores.append(f"{f.ambito}|{f.cartografia}|{f.profundidad}: fila duplicada")
        vistas.add(clave)
    if errores:
        resto = f" … y {len(errores) - 20} más" if len(errores) > 20 else ""
        raise CatalogoNivelesError("; ".join(errores[:20]) + resto)
    return filas


def _exige_migracion(cur: Any) -> None:
    cur.execute("SELECT to_regclass('geo.ubicacion_nivel') IS NOT NULL")
    if not cur.fetchone()[0]:
        raise SinMigracionError("falta la migración 169_niveles_ambito_cartografia: aplícala antes")


def cargar(conn: Any, filas: Iterable[Nivel]) -> dict[str, int]:
    """Upsert en `geo.nivel_local`. La transacción es de quien llama.

    El ámbito se resuelve con `geo.ubicacion_de`; uno que aún no existe (una BD sin el mundo
    cargado) se cuenta y se salta. La profundidad del CSV es la declarada: la fila guarda la
    relativa al ámbito (`geo.profundidad_de`). Lo que el CSV deja vacío no se toca; lo que fija
    pasa a ser del catálogo (`fuente_id = ''`).
    """
    cuenta = {"nuevas": 0, "cambiadas": 0, "iguales": 0, "sin_ambito": 0}
    with conn.cursor() as cur:
        _exige_migracion(cur)
        for f in filas:
            cur.execute(
                "SELECT x.id, geo.profundidad_de(x.id, %s), e.clase"
                "  FROM (SELECT geo.ubicacion_de(%s) AS id) x"
                "  LEFT JOIN geo.entidad e ON e.id = x.id",
                (f.cartografia, f.ambito))
            ambito, base, clase = cur.fetchone()
            if ambito is None:
                cuenta["sin_ambito"] += 1
                continue
            if clase not in ("pais", "mundo"):
                raise CatalogoNivelesError(
                    f"{f.ambito}: el catálogo solo etiqueta países y el mundo (es {clase})")
            rel = f.profundidad - base
            if rel < 1:
                raise CatalogoNivelesError(
                    f"{f.ambito}|{f.cartografia}|{f.profundidad}: no está por debajo del ámbito")
            cur.execute(
                """
                INSERT INTO geo.nivel_local AS l
                       (ambito_id, cartografia_id, profundidad_rel, fuente_id,
                        label_sing, label_plur, zoom_min, nivel_dato)
                VALUES (%s, %s, %s, '', %s, %s, %s, %s)
                ON CONFLICT (ambito_id, cartografia_id, profundidad_rel) DO UPDATE
                   SET label_sing = coalesce(EXCLUDED.label_sing, l.label_sing),
                       label_plur = coalesce(EXCLUDED.label_plur, l.label_plur),
                       fuente_id = CASE WHEN EXCLUDED.label_sing IS NULL THEN l.fuente_id
                                        ELSE '' END,
                       zoom_min = coalesce(EXCLUDED.zoom_min, l.zoom_min),
                       nivel_dato = coalesce(EXCLUDED.nivel_dato, l.nivel_dato)
                 WHERE (l.label_sing, l.label_plur, l.fuente_id, l.zoom_min, l.nivel_dato)
                       IS DISTINCT FROM
                       (coalesce(EXCLUDED.label_sing, l.label_sing),
                        coalesce(EXCLUDED.label_plur, l.label_plur),
                        CASE WHEN EXCLUDED.label_sing IS NULL THEN l.fuente_id ELSE '' END,
                        coalesce(EXCLUDED.zoom_min, l.zoom_min),
                        coalesce(EXCLUDED.nivel_dato, l.nivel_dato))
                RETURNING xmax = 0
                """,
                (ambito, f.cartografia, rel, f.label_sing, f.label_plur, f.zoom_min,
                 f.nivel_dato))
            fila = cur.fetchone()
            if fila is None:
                cuenta["iguales"] += 1
            elif fila[0]:
                cuenta["nuevas"] += 1
            else:
                cuenta["cambiadas"] += 1
    return cuenta


def refrescar(
    conn: Any,
    cartografia: str | None = None,
    *,
    confirmar: bool = True,
    progreso: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """`geo.refrescar_niveles` por cartografía, con un COMMIT por cartografía.

    `confirmar=False` no hace COMMIT (todo queda en la transacción de quien llama: tests y
    simulacro).
    """
    avisar = progreso or (lambda _texto: None)
    with conn.cursor() as cur:
        _exige_migracion(cur)
        if cartografia is None:
            cur.execute(
                "SELECT c.id FROM geo.cartografia c"
                " WHERE EXISTS (SELECT 1 FROM geo.cartografia_fuente f"
                "                WHERE f.cartografia_id = c.id)"
                " ORDER BY c.orden, c.id")
            ids = [r[0] for r in cur.fetchall()]
        else:
            ids = [cartografia]
        if confirmar:
            conn.commit()
        resultado = []
        for c in ids:
            cur.execute("SELECT * FROM geo.refrescar_niveles(%s)", (c,))
            for r in cur.fetchall():
                fila = dict(zip(("cartografia", "ubicaciones", "altas", "bajas", "niveles",
                                 "dudosas"), r, strict=True))
                resultado.append(fila)
                avisar(f"{fila['cartografia']}: {fila['ubicaciones']} ubicaciones "
                       f"(+{fila['altas']} −{fila['bajas']}), {fila['niveles']} niveles, "
                       f"{fila['dudosas']} posiciones dudosas descartadas")
            if confirmar:
                conn.commit()
    return resultado
