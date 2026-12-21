"""Congreso de los Diputados: escaños oficiales y cuadre de los DAT del MIR.

Los escaños de cada provincia NO se recalculan con una tabla fija: salen de los
ficheros del propio proceso (spec FICHEROS.rtf del ZIP del Ministerio, con las
posiciones de `sources.mir_es`):

  07xxaamm  totales de ámbito superior al municipio: por provincia (distrito 9), la
            magnitud de la circunscripción (escaños a elegir) y los votos con el CERA.
  08xxaamm  por candidatura y provincia, los votos (CERA incluido) y los «candidatos
            obtenidos»: los diputados electos según el escrutinio general.

La magnitud cambia de una elección a otra (art. 162 LOREG: 2 por provincia y el resto
por población, fijado en el Real Decreto de convocatoria), así que una tabla única daba
Madrid 37 en 1996 (fueron 34) o Asturias 7 (fueron 9).

El detalle por mesa (09 totales, 10 votos por candidatura) tiene dos defectos de la
propia fuente, que `conciliar_mesas` corrige con el 06 (votos por municipio):

* 1996 y 2000: en la primera mesa de algunas provincias (municipio 001, distrito 01,
  sección 001) faltan en el 10 los registros de candidaturas de ámbito autonómico
  (CiU, ERC, PNV, BNG, CC…). El 09 y el 06 sí los cuentan; la diferencia municipal
  06 − Σ10 es exactamente lo que falta en esa mesa.
* 2015-12-20: el campo «votos a candidaturas» del 09 (y del 05) se queda corto en
  26.356 mesas (1-4 votos casi siempre, 43.291 en total); el 10, el 06, el 07 y el 08
  cuadran entre sí y con el resultado oficial (25.023.181 votos a candidaturas). Se
  rehace con Σ10.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from .dhondt import dhondt
from .seats import TOTAL_ESCANOS_CONGRESO
from .sources import mir, mir_es

#: Distrito electoral del 07/08 que es la provincia entera (en el Senado 1-7 son islas).
DISTRITO_PROVINCIA = "9"

#: La jurisdicción del Congreso de los Diputados (`elections.jurisdiccion`, 117): la de toda
#: elección que carga `ingest-congreso` (obligatoria desde la 178).
JURISDICCION = "ES-CD"


class CuadreError(ValueError):
    """Los escaños de la fuente no cuadran (provincia ≠ magnitud o total ≠ 350)."""


# ── Circunscripciones (07/08) ────────────────────────────────────────────────


@dataclass
class Circunscripciones:
    """Lo que el 07 y el 08 dicen de cada provincia en una elección al Congreso."""

    magnitud: dict[str, int]                     # provincia → escaños a elegir (07)
    totales: dict[str, mir_es.Totales]           # provincia → totales con CERA (07)
    votos: dict[tuple[str, str], int]            # (provincia, candidatura) → votos (08)
    escanos: dict[tuple[str, str], int]          # (provincia, candidatura) → electos (08)
    total_nacional: int                          # escaños del total nacional del 07


def leer_circunscripciones(b07: bytes, b08: bytes) -> Circunscripciones:
    """Provincias (distrito 9, provincia ≠ 99) del 07 y del 08 de un Congreso."""
    magnitud: dict[str, int] = {}
    totales: dict[str, mir_es.Totales] = {}
    total_nacional = 0
    for t in mir_es.parse_07(b07):
        if t.ca == "99" and t.provincia == "99":
            total_nacional = t.escanos
        elif t.provincia != "99" and t.distrito == DISTRITO_PROVINCIA:
            magnitud[t.provincia] = t.escanos
            totales[t.provincia] = t
    votos: dict[tuple[str, str], int] = defaultdict(int)
    escanos: dict[tuple[str, str], int] = defaultdict(int)
    for v in mir_es.parse_08(b08):
        if v.provincia == "99" or v.distrito != DISTRITO_PROVINCIA:
            continue
        votos[(v.provincia, v.codigo)] += v.votos
        if v.obtenidos:
            escanos[(v.provincia, v.codigo)] += v.obtenidos
    return Circunscripciones(
        magnitud=magnitud, totales=totales, votos=dict(votos), escanos=dict(escanos),
        total_nacional=total_nacional,
    )


def comprobar_escanos(circ: Circunscripciones) -> tuple[list[str], list[str]]:
    """(problemas, avisos) del reparto de la fuente.

    Problemas (la carga debe parar): una provincia cuyos electos del 08 no suman su
    magnitud del 07, o un total distinto de 350. Aviso: D'Hondt con la barrera del 3 %
    sobre los votos del 08 y los válidos del 07 no reproduce el 08 (empates o
    correcciones de la Junta Electoral; no se ha dado en 1996-2023)."""
    problemas: list[str] = []
    avisos: list[str] = []
    por_prov: dict[str, int] = defaultdict(int)
    for (prov, _cod), e in circ.escanos.items():
        por_prov[prov] += e
    for prov in sorted(set(circ.magnitud) | set(por_prov)):
        if por_prov.get(prov, 0) != circ.magnitud.get(prov, 0):
            problemas.append(
                f"provincia {prov}: {por_prov.get(prov, 0)} electos en el 08 y "
                f"magnitud {circ.magnitud.get(prov, 0)} en el 07"
            )
    total_mag = sum(circ.magnitud.values())
    total_esc = sum(circ.escanos.values())
    if not (total_mag == total_esc == TOTAL_ESCANOS_CONGRESO):
        problemas.append(
            f"total: magnitudes {total_mag}, electos {total_esc}, "
            f"debe ser {TOTAL_ESCANOS_CONGRESO}"
        )
    if circ.total_nacional and circ.total_nacional != total_mag:
        problemas.append(
            f"el total nacional del 07 da {circ.total_nacional} y las provincias {total_mag}"
        )
    for prov, mag in sorted(circ.magnitud.items()):
        votos = {c: v for (p, c), v in circ.votos.items() if p == prov}
        validos = circ.totales[prov].validos
        calc = {c: e for c, e in dhondt(votos, mag, validos).items() if e}
        oficial = {c: e for (p, c), e in circ.escanos.items() if p == prov}
        if calc != oficial:
            avisos.append(f"provincia {prov}: D'Hondt da {calc} y el 08 {oficial}")
    return problemas, avisos


def magnitudes_por_eleccion(b07: bytes) -> dict[str, int]:
    """provincia → escaños del 07 (atajo para tests y para `escanos_circunscripcion`)."""
    return {
        t.provincia: t.escanos for t in mir_es.parse_07(b07)
        if t.provincia != "99" and t.distrito == DISTRITO_PROVINCIA
    }


# ── Cuadre por mesa (09/10 contra 06) ────────────────────────────────────────


def votos_municipio_06(b06: bytes) -> dict[tuple[str, str, str], int]:
    """(provincia, municipio, candidatura) → votos del total municipal (distrito 99) del 06."""
    out: dict[tuple[str, str, str], int] = defaultdict(int)
    for v in mir_es.parse_06(b06):
        if v.distrito == "99":
            out[(v.provincia, v.municipio, v.codigo)] += v.votos
    return dict(out)


def suma_candidaturas_mesa(votos_mesa: Mapping[tuple[str, str], int]) -> dict[str, int]:
    """mesa → Σ votos de sus candidaturas (10)."""
    out: dict[str, int] = defaultdict(int)
    for (mc, _c), v in votos_mesa.items():
        out[mc] += v
    return dict(out)


def mesas_descuadradas(
    totales_mesa: Mapping[str, mir.TotalesMesa],
    votos_mesa: Mapping[tuple[str, str], int],
) -> dict[str, int]:
    """mesa → Σ candidaturas − (válidos − blancos), solo las que no dan 0."""
    suma = suma_candidaturas_mesa(votos_mesa)
    out: dict[str, int] = {}
    for mc, t in totales_mesa.items():
        d = suma.get(mc, 0) - (t.votos_validos - t.votos_blancos)
        if d:
            out[mc] = d
    return out


@dataclass
class Conciliacion:
    totales_mesa: dict[str, mir.TotalesMesa]
    votos_mesa: dict[tuple[str, str], int]
    #: mesas a las que se añadieron los registros del 10 que faltaban (del 06).
    completadas: dict[str, int] = field(default_factory=dict)
    #: mesas cuyo «votos a candidaturas» del 09 se rehizo con Σ10 (mesa → corrección).
    recontadas: dict[str, int] = field(default_factory=dict)
    #: municipios con un hueco 06 − Σ10 que no se pudo atribuir a una sola mesa.
    sin_resolver: list[str] = field(default_factory=list)


def conciliar_mesas(
    totales_mesa: Mapping[str, mir.TotalesMesa],
    votos_mesa: Mapping[tuple[str, str], int],
    votos_06: Mapping[tuple[str, str, str], int] | None,
) -> Conciliacion:
    """Corrige los dos defectos de la fuente descritos en el docstring del módulo.

    1. Registros que faltan en el 10: si en un municipio el 06 da más votos a alguna
       candidatura que Σ10 y hay UNA sola mesa con Σ10 < candidaturas del 09 por
       exactamente esa diferencia, se le añaden. Si hay hueco pero no se puede
       atribuir, el municipio va a `sin_resolver` y no se toca. Si no hay hueco (el 06
       da lo mismo que Σ10), sobra el 09 y la mesa pasa al paso 2.
    2. Lo que siga sin cuadrar (fuera de `sin_resolver`) se resuelve a favor del 10,
       que cuadra con el 06, el 07 y el 08: válidos = Σ10 + blancos y votantes =
       válidos + nulos.
    """
    votos = dict(votos_mesa)
    totales = dict(totales_mesa)
    res = Conciliacion(totales_mesa=totales, votos_mesa=votos)

    # Solo se mira el 06 en los municipios con alguna mesa a la que le faltan votos en
    # el 10: en otros años (2004) el 06 difiere de las mesas aunque estas cuadren entre
    # sí, y eso no es un registro perdido.
    deficit: dict[tuple[str, str], list[tuple[str, int]]] = defaultdict(list)
    for mc, d in mesas_descuadradas(totales, votos).items():
        if d < 0:
            deficit[(mc[:2], mc[2:5])].append((mc, -d))
    if votos_06 and deficit:
        suma10_mun: dict[tuple[str, str, str], int] = defaultdict(int)
        for (mc, c), v in votos.items():
            if (mc[:2], mc[2:5]) in deficit:
                suma10_mun[(mc[:2], mc[2:5], c)] += v
        falta_mun: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
        for (p, m, c), v in votos_06.items():
            if (p, m) not in deficit:
                continue
            hueco = v - suma10_mun.get((p, m, c), 0)
            if hueco > 0:
                falta_mun[(p, m)][c] = hueco
        for (p, m), mesas in sorted(deficit.items()):
            faltan = falta_mun.get((p, m), {})
            if not faltan:
                continue  # el 10 da lo mismo que el 06: el que sobra es el 09 (paso 2)
            if len(mesas) == 1 and mesas[0][1] == sum(faltan.values()):
                mc = mesas[0][0]
                for c, v in faltan.items():
                    votos[(mc, c)] = votos.get((mc, c), 0) + v
                res.completadas[mc] = sum(faltan.values())
            else:
                res.sin_resolver.append(f"{p}{m}")

    pendientes = set(res.sin_resolver)
    for mc, d in mesas_descuadradas(totales, votos).items():
        if mc[:5] in pendientes:
            continue  # se queda descuadrada: `comprobar_carga` la da como problema
        t = totales[mc]
        validos = t.votos_validos + d
        totales[mc] = replace(t, votos_validos=validos, votantes=validos + t.votos_nulos)
        res.recontadas[mc] = d
    return res


# ── Agregados y cuadre final ─────────────────────────────────────────────────


def comprobar_carga(
    circ: Circunscripciones,
    totales_mesa: Mapping[str, mir.TotalesMesa],
    votos_mesa: Mapping[tuple[str, str], int],
) -> tuple[list[str], list[str]]:
    """(problemas, avisos) de lo que se va a cargar.

    Problemas: los de `comprobar_escanos` y cualquier mesa con Σ candidaturas ≠
    válidos − blancos. Avisos: provincias donde Σ mesas (con su CERA, municipio 999)
    no da los votos del 08; la provincia se carga con el 08, que es el oficial."""
    problemas, avisos = comprobar_escanos(circ)
    malas = mesas_descuadradas(totales_mesa, votos_mesa)
    if malas:
        problemas.append(
            f"{len(malas)} mesas con Σ candidaturas ≠ válidos − blancos "
            f"(Σ diferencias {sum(malas.values()):+d}; p. ej. {sorted(malas)[:5]})"
        )
    por_prov_mesa: dict[str, int] = defaultdict(int)
    for (mc, _c), v in votos_mesa.items():
        por_prov_mesa[mc[:2]] += v
    por_prov_08: dict[str, int] = defaultdict(int)
    for (p, _c), v in circ.votos.items():
        por_prov_08[p] += v
    difs = {p: por_prov_mesa.get(p, 0) - v for p, v in sorted(por_prov_08.items())}
    difs = {p: d for p, d in difs.items() if d}
    if difs:
        avisos.append(
            f"{len(difs)} provincias con Σ mesas ≠ votos del 08 (se carga el 08): "
            + ", ".join(f"{p} {d:+d}" for p, d in difs.items())
        )
    return problemas, avisos


def totales_provincia(circ: Circunscripciones) -> dict[tuple[str, str], mir.TotalesMesa]:
    """{(provincia, '') → totales del 07} en la forma de `load.upsert_censo_provincia`."""
    return {(p, ""): t.como_totales_mesa() for p, t in circ.totales.items()}
