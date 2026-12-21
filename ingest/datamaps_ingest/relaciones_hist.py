"""Piezas puras de la ingesta de relaciones entre agentes (`hist.relation`, migracion 107).

POR QUE ESTAN AQUI Y NO EN `scripts/`. Mismo motivo que `ohm.py`: la CI solo prueba
`ingest/tests`, y aqui se decide QUE se afirma —que tipo de relacion, entre quien y con que
vigencia—. Los cargadores (`scripts/load_wikidata_relaciones.py`, `load_ohm_relaciones.py`,
`medir_relaciones_hist.py`) y el subcomando `hist-relaciones-load` se quedan con la parte que
habla con la red y con la BD.

LAS TRES DECISIONES QUE HAY QUE CONOCER

1. LA CLASE MAS ESPECIFICA GANA. En Wikidata las clases de dependencia estan anidadas
   (protectorado ⊂ Estado cliente ⊂ territorio dependiente), asi que una entidad con
   `P31 protectorado` alcanza por `P279*` tres raices a la vez. `CLASES` esta ORDENADA de mas
   especifica a mas generica y se toma la primera que case. Algunas clases se EXCLUYEN aunque
   alcancen una raiz (`EXCLUIDAS`): un territorio ocupado o un departamento de ultramar no
   son una dependencia politica, y una «union personal» en P31 dice que la entidad ES la union,
   no con quien esta unida.

2. EL PRINCIPAL SE PARTE POR FRAGMENTOS. Wikidata dice «colonia del Imperio britanico»; la BD
   no tiene ese objeto, tiene Gran Bretaña (1707-1800), el Reino Unido de GB e Irlanda
   (1801-1922) y el Reino Unido (1922-). El catalogo de alias (`hist_alias_principal.csv`)
   dice que fragmentos SON ese principal, y `parte_por_fragmentos` emite una fila por cada
   fragmento coetaneo, recortada a su vigencia. Asi la India britanica sale como DOS filas y
   `hist.principal_en` devuelve el fragmento correcto en cada fecha.

3. LAS FECHAS TIENEN PRIORIDAD EXPLICITA y se dice de donde salen (`attrs.fechas`):
   calificadores del enunciado del principal (P580/P582) > calificadores de la clase P31 >
   fundacion/disolucion del sujeto (P571/P576, ya cargadas en `hist.event`) > vigencia de la
   polity sujeto. Sin esto, dos filas con la misma vigencia podrian estar diciendo cosas de
   distinta solidez y no habria forma de verlo.
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from .ohm import ORDEN_PREC

# ── Vocabulario ──────────────────────────────────────────────────────────────────

TIPOS = (
    "colony_of", "dependency_of", "protectorate_of", "vassal_of", "tributary_to",
    "client_of", "personal_union_with", "allied_with", "member_of",
)
SIMETRICOS = frozenset({"personal_union_with", "allied_with"})
#: Los tipos que `hist.principal_en` sigue hacia arriba. `tributary_to` NO esta: pagar tributo
#: no cambia quien es el soberano (Joseon pagaba tributo a los Qing y seguia siendo Joseon).
DEPENDENCIA = ("colony_of", "dependency_of", "protectorate_of", "vassal_of", "client_of")

# ── Clases de Wikidata → tipo de relacion ───────────────────────────────────────
#
# QID fijados contra el endpoint real en la fase 0 (2026-10-05), no de memoria. ORDEN = prioridad.

CLASES: tuple[tuple[str, str], ...] = (
    ("Q133156", "colony_of"),          # colonia (incluye colonia de la corona Q1351282)
    ("Q164142", "protectorate_of"),    # protectorado (incluye protectorado britanico Q21479969)
    ("Q4381697", "protectorate_of"),   # estado protegido
    ("Q426759", "dependency_of"),      # mandato de la Sociedad de Naciones
    ("Q985073", "dependency_of"),      # territorio en fideicomiso de la ONU
    ("Q3241965", "tributary_to"),      # estado tributario
    ("Q208164", "client_of"),          # estado titere
    ("Q325261", "client_of"),          # estado satelite
    ("Q472538", "client_of"),          # republica hermana (Francia revolucionaria)
    ("Q26879763", "client_of"),        # estado cliente napoleonico
    ("Q1336152", "vassal_of"),         # estado principesco (India)
    ("Q1371288", "vassal_of"),         # estado vasallo
    ("Q1151405", "client_of"),         # estado cliente
    ("Q223832", "dependency_of"),      # dominio del Imperio britanico
    ("Q161243", "dependency_of"),      # territorio dependiente
)
RAICES = tuple(q for q, _ in CLASES)

#: Clases que alcanzan una raiz pero NO afirman una relacion politica entre dos agentes.
EXCLUIDAS: dict[str, str] = {
    "Q2577883": "territorio ocupado: es ocupacion militar, territorial (hist.tie occupies)",
    "Q236036": "republica de la URSS: parte constituyente, no dependencia",
    "Q190967": "estados cruzados: agrupacion historiografica, no un principal",
    "Q202216": "departamento y region de ultramar: parte integrante de Francia",
    "Q26934845": "territorio de ultramar integral: parte integrante",
    "Q719487": "colectividad de ultramar: parte integrante de Francia hoy",
    "Q543813": "Reichskommissariat: administracion de ocupacion",
    "Q179023": "imperio colonial frances: es un PRINCIPAL, no una dependencia",
    "Q200464": "imperio portugues: es un PRINCIPAL, no una dependencia",
    "Q734818": "condominio: soberania territorial compartida, va en hist.tie",
    "Q188800": "union personal en P31: la entidad ES la union, no dice con quien",
    "Q1102202": "union dinastica en P31: mismo motivo que la union personal",
}

#: Clases que ya dicen quien es el principal (y a veces fuerzan otro tipo).
PRINCIPAL_DE_CLASE: dict[str, tuple[str, str]] = {
    "Q2560551": ("Q12560", "vassal_of"),     # vasallo y tributario del Imperio otomano
    "Q26879769": ("Q154741", "member_of"),   # estado de la Confederacion del Rin
}

#: Propiedades que nombran al principal de una dependencia, por prioridad.
PROPS_PRINCIPAL = ("P17", "P361")

# ── Polities sin linde ───────────────────────────────────────────────────────────
#
# Sujetos de una relacion afirmada que OHM no dibuja y por eso no son polity. Se crean como
# las organizaciones: polity sin territorio, codigo wikidata y su geo.entidad. Solo con QID
# y fundacion/disolucion en Wikidata; la lista es corta a proposito (cada una se ha mirado).
SUJETOS_SIN_LINDE: dict[str, str] = {
    "Q389004": "principality",   # Principado de Valaquia (P571 1330, P576 1859)
}

# ── Organizaciones ───────────────────────────────────────────────────────────────

ALIANZA_MILITAR = "Q1127126"
#: Organizaciones con significado politico para un mapa historico, ademas de toda alianza
#: militar. Las ~290 restantes que salen por P463 (UNESCO, UIT, Interpol...) se cuentan pero
#: no se ingieren: no son una relacion de poder entre agentes.
ORGANIZACIONES: dict[str, str] = {
    "Q1065": "international_organization",    # Naciones Unidas
    "Q38130": "international_organization",   # Sociedad de Naciones
    "Q458": "international_organization",     # Union Europea
    "Q52847": "international_organization",   # Comunidad Economica Europea
    "Q7785": "international_organization",    # Commonwealth
    "Q42908": "league",                       # Liga Hanseatica
    "Q151624": "confederation",               # Confederacion Germanica
    "Q154741": "confederation",               # Confederacion del Rin
}
#: Alianzas con mas miembros cargados que esto se quedan en `member_of`: la OTAN daria ~500
#: pares `allied_with` que no dicen nada que `member_of` no diga ya.
MAX_MIEMBROS_PAREADOS = 6


def kind_de_organizacion(qid: str, es_alianza: bool) -> str:
    if qid in ORGANIZACIONES:
        return ORGANIZACIONES[qid]
    return "military_alliance" if es_alianza else "international_organization"


# ── Fechas ───────────────────────────────────────────────────────────────────────

_PREC_WD = {11: "day", 10: "month", 9: "year", 8: "decade", 7: "century"}
_RE_FECHA = re.compile(r"^([+-]?\d+)-(\d{2})-(\d{2})T")

Puntos = tuple  # (start_earliest, start_latest, end_earliest, end_latest, precision)


def puntos_wd(
    valor: str | None, prec: str | int | None
) -> tuple[dt.date | None, dt.date | None, str]:
    """Literal de tiempo de Wikidata + su precision -> (earliest, latest, precision).

    Mismo criterio que `load_wikidata_hist.wd_puntos`: un año es «algun dia de ese año», no
    su 1 de enero. Los años a. C. (y el año 0 de Wikidata) no caben en `datetime.date`: se
    devuelven como desconocidos en vez de inventar una fecha.
    """
    if not valor or prec is None:
        return None, None, "unknown"
    etiqueta = _PREC_WD.get(int(prec), "unknown")
    m = _RE_FECHA.match(valor)
    if not m or etiqueta == "unknown":
        return None, None, "unknown"
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        if etiqueta == "day":
            f = dt.date(y, mo or 1, d or 1)
            return f, f, "day"
        if etiqueta == "month":
            mo = mo or 1
            return dt.date(y, mo, 1), dt.date(y, mo, calendar.monthrange(y, mo)[1]), "month"
        if etiqueta == "year":
            return dt.date(y, 1, 1), dt.date(y, 12, 31), "year"
        if etiqueta == "decade":
            return dt.date(y, 1, 1), dt.date(y + 9, 12, 31), "decade"
        start = (y // 100) * 100
        return dt.date(start, 1, 1), dt.date(start + 99, 12, 31), "century"
    except ValueError:
        return None, None, "unknown"


def precision_comun(*precs: str) -> str:
    """La mas gruesa de las CONOCIDAS (mismo criterio que `ohm.cuatro_puntos`)."""
    conocidas = [p for p in precs if p and p != "unknown"]
    if not conocidas:
        return "unknown"
    return max(conocidas, key=lambda p: ORDEN_PREC.get(p, 5))


def puntos_de(inicio: tuple | None, fin: tuple | None) -> Puntos | None:
    """Dos (earliest, latest, prec) -> cuatro puntos. None si no hay ninguna fecha."""
    se, sl, ps = inicio if inicio else (None, None, "unknown")
    ee, el, pe = fin if fin else (None, None, "unknown")
    if se is None and ee is None:
        return None
    return se, sl, ee, el, precision_comun(ps, pe)


#: Origenes de fecha que no son de la relacion sino prestados de la vida de un extremo.
PRESTADAS = ("existencia_sujeto", "vigencia_sujeto", "existencia_org")


def fechas_prestadas(origen: str) -> bool:
    """¿Algun extremo de la vigencia viene de la vida del sujeto o de la organizacion?"""
    return any(p in origen for p in PRESTADAS)


def elige_fechas(candidatas: Iterable[tuple[str, Puntos | None]]) -> tuple[Puntos, str]:
    """Inicio y fin por separado, cada uno de la primera candidata que lo tenga.

    `candidatas` llega ya en orden de prioridad: [('calificador', ...), ('clase', ...),
    ('existencia_sujeto', ...), ('vigencia_sujeto', ...)]. POR LADO y no por candidata: un
    P17 con solo P580 (1858) no debe tirar el P582 que si trae la clase; sin esto, la mitad
    de las relaciones con calificador quedarian abiertas por el final sin que nadie lo dijera.
    Sin ninguna fecha, la relacion queda abierta por los dos lados con precision `unknown`.
    Devuelve los puntos y el origen, «inicio:X,fin:Y», que va a `attrs.fechas`.
    """
    candidatas = list(candidatas)
    inicio = fin = None
    o_ini = o_fin = "sin_fecha"
    for origen, p in candidatas:
        if p is None:
            continue
        if inicio is None and p[0] is not None:
            inicio, o_ini = (p[0], p[1], p[4]), origen
        if fin is None and p[2] is not None:
            fin, o_fin = (p[2], p[3], p[4]), origen
    se, sl, pi = inicio if inicio else (None, None, "unknown")
    ee, el, pf = fin if fin else (None, None, "unknown")
    if se is not None and el is not None and se > el:
        # Las dos mitades vienen de fuentes que no casan (fin anterior al inicio): se
        # queda la candidata de mas prioridad entera, sin mezclar.
        for origen, p in candidatas:
            if p is not None and (p[0] is not None or p[2] is not None):
                return p, f"inicio:{origen},fin:{origen}"
    return (se, sl, ee, el, precision_comun(pi, pf)), f"inicio:{o_ini},fin:{o_fin}"


def _max(a: dt.date | None, b: dt.date | None) -> dt.date | None:
    """Maximo con None = -infinito (limite inferior abierto)."""
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def _min(a: dt.date | None, b: dt.date | None) -> dt.date | None:
    """Minimo con None = +infinito (limite superior abierto)."""
    if a is None:
        return b
    if b is None:
        return a
    return min(a, b)


def solapan(a_lo, a_hi, b_lo, b_hi) -> bool:
    """¿Se tocan [a_lo, a_hi) y [b_lo, b_hi)? None = infinito por ese lado."""
    if a_hi is not None and b_lo is not None and a_hi <= b_lo:
        return False
    return not (b_hi is not None and a_lo is not None and b_hi <= a_lo)


def interseccion(p: Puntos, q: Puntos) -> Puntos | None:
    """Interseccion de dos vigencias de cuatro puntos; None si no se tocan."""
    se, sl = _max(p[0], q[0]), _max(p[1], q[1])
    ee, el = _min(p[2], q[2]), _min(p[3], q[3])
    if se is not None and el is not None and se >= el:
        return None
    return se, sl, ee, el, precision_comun(p[4], q[4])


# ── Clasificacion ────────────────────────────────────────────────────────────────


def tipo_de_clases(clases: Iterable[str], cierre: Mapping[str, Iterable[str]]) -> str | None:
    """Tipo de relacion que afirma un conjunto de clases P31, o None.

    `cierre[clase]` = raices de `RAICES` que alcanza esa clase por `P279*` (incluida ella
    misma si es raiz). Lo trae el cargador del endpoint; aqui solo se decide.
    """
    alcanzadas: set[str] = set()
    for c in clases:
        if c in EXCLUIDAS:
            continue
        alcanzadas |= set(cierre.get(c, ()))
        if c in RAICES:
            alcanzadas.add(c)
    for raiz, tipo in CLASES:
        if raiz in alcanzadas:
            return tipo
    return None


# ── Alias de principal ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Ref:
    """Referencia estable a una entidad: nunca un uuid (cambia entre BD)."""

    esquema: str  # 'wikidata' | 'ohm_relation'
    codigo: str


def lee_alias(ruta: Path) -> dict[str, list[Ref | str]]:
    """`hist_alias_principal.csv` -> {alias: [Ref | otro alias]}.

    `ref_esquema='alias'` apunta a otra clave del mismo fichero (los nombres de OHM «British
    Empire» y «Britain» apuntan los dos al grupo Q8680, que se define una vez).
    """
    out: dict[str, list[Ref | str]] = defaultdict(list)
    with ruta.open(encoding="utf-8", newline="") as fh:
        for fila in csv.DictReader(line for line in fh if not line.lstrip().startswith("#")):
            alias = fila["alias"].strip()
            esquema, codigo = fila["ref_esquema"].strip(), fila["ref_codigo"].strip()
            if not alias:
                continue
            out[alias].append(codigo if esquema == "alias" else Ref(esquema, codigo))
    return dict(out)


def expande_alias(
    clave: str, alias: Mapping[str, list[Ref | str]], _visto: frozenset = frozenset()
) -> list[Ref]:
    """Todas las referencias a las que apunta una clave, siguiendo alias encadenados."""
    if clave in _visto:
        return []
    refs: list[Ref] = []
    for r in alias.get(clave, ()):
        if isinstance(r, Ref):
            refs.append(r)
        else:
            refs.extend(expande_alias(r, alias, _visto | {clave}))
    return list(dict.fromkeys(refs))


# ── Principal por fragmentos ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class Candidato:
    entity_id: str
    lo: dt.date | None   # lower(possible)
    hi: dt.date | None   # upper(possible), exclusivo


def parte_por_fragmentos(puntos: Puntos, candidatos: Iterable[Candidato],
                         excluir: Iterable[str] = (),
                         recorta_siempre: bool = False) -> list[tuple[str, Puntos, bool]]:
    """Una fila por fragmento de principal que coexiste con la relacion.

    Solo se RECORTA cuando el principal esta partido en varios fragmentos coetaneos de la
    relacion (entonces cada fila dura lo que su fragmento), o con `recorta_siempre`: cuando
    las fechas no son de la relacion sino PRESTADAS de la existencia del sujeto, no pueden
    desbordar la del principal (el kanato de Kalat existe desde 1638; su vasallaje del Raj no
    puede empezar antes que el Raj, 1858).

    Devuelve [(entity_id, cuatro_puntos_recortados, recortada)]. Un candidato que no coexiste
    con la relacion se descarta: es como cae el «Marruecos» de 1973 que Wikidata pone como P17
    del protectorado frances (1912-1956). `excluir` quita los sucesores del sujeto, que
    Wikidata tambien suele poner en P17.
    """
    fuera = set(excluir)
    se, sl, ee, el, prec = puntos
    vivos: list[Candidato] = []
    for c in candidatos:
        if c.entity_id in fuera or any(v.entity_id == c.entity_id for v in vivos):
            continue
        if solapan(se, el, c.lo, c.hi):
            vivos.append(c)
    if len(vivos) == 1 and not recorta_siempre:
        # UN solo principal: la fila dice lo que dice la fuente, sin recortar. Recortar aqui
        # seria corregir la historia con los huecos de OHM (Castilla y Aragon acaban en OHM
        # el 1479-09-04, pero su union dinastica dura hasta la Nueva Planta).
        return [(vivos[0].entity_id, puntos, False)]
    out: list[tuple[str, Puntos, bool]] = []
    for c in vivos:
        n_se, n_sl = _max(se, c.lo), _max(sl, c.lo)
        n_ee, n_el = _min(ee, c.hi), _min(el, c.hi)
        if n_sl is not None and n_se is not None and n_sl < n_se:
            n_sl = n_se
        if n_ee is not None and n_el is not None and n_ee > n_el:
            n_ee = n_el
        recortada = (n_se, n_sl, n_ee, n_el) != (se, sl, ee, el)
        out.append((c.entity_id, (n_se, n_sl, n_ee, n_el, prec), recortada))
    out.sort(key=lambda t: (t[1][0] or dt.date.min, t[0]))
    return out


# ── Simetricas, alianzas y ciclos ────────────────────────────────────────────────


def canon(a: str, b: str, tipo: str) -> tuple[str, str]:
    """Las simetricas se guardan UNA vez con sujeto < objeto (orden de uuid de Postgres).

    El orden de `uuid` en Postgres es memcmp de los 16 bytes, que coincide con el orden
    lexicografico de su forma canonica en minusculas: por eso basta comparar cadenas.
    """
    if tipo in SIMETRICOS and b.lower() < a.lower():
        return b, a
    return a, b


def pares_alianza(
    miembros: Mapping[str, Puntos], maximo: int = MAX_MIEMBROS_PAREADOS
) -> list[tuple[str, str, Puntos]]:
    """`allied_with` derivado: un par por cada dos miembros, con la interseccion de vigencias.

    Solo si la alianza tiene entre 2 y `maximo` miembros. Cada par sale ya canonico.
    """
    ids = sorted(miembros, key=str.lower)
    if not 2 <= len(ids) <= maximo:
        return []
    out = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            p = interseccion(miembros[a], miembros[b])
            if p is not None:
                out.append((a, b, p))
    return out


def ciclos(aristas: Iterable[tuple[str, str]]) -> list[list[str]]:
    """Ciclos simples de un grafo dirigido (subordinado -> principal), cada uno una vez.

    Se usa para no cargar una dependencia que cierre un circulo coetaneo (A colonia de B y B
    parte de A), que dejaria a `hist.principal_en` dando vueltas hasta el tope de profundidad.
    """
    grafo: dict[str, set[str]] = defaultdict(set)
    for a, b in aristas:
        grafo[a].add(b)
    vistos: set[tuple[str, ...]] = set()
    out: list[list[str]] = []

    def dfs(inicio: str, nodo: str, camino: list[str]) -> None:
        for sig in sorted(grafo.get(nodo, ())):
            if sig == inicio:
                ciclo = camino[:]
                k = ciclo.index(min(ciclo))
                norm = tuple(ciclo[k:] + ciclo[:k])
                if norm not in vistos:
                    vistos.add(norm)
                    out.append(list(norm))
            elif sig not in camino and sig > inicio:
                dfs(inicio, sig, camino + [sig])

    for n in sorted(grafo):
        dfs(n, n, [n])
    return out


def ciclos_coetaneos(filas: Iterable[tuple[str, str, Puntos]]) -> set[tuple[str, str]]:
    """Aristas que participan en un ciclo cuyas vigencias se tocan todas a la vez.

    Prueba barata: un ciclo es coetaneo si la interseccion de las vigencias de sus aristas
    no es vacia. Devuelve las aristas a descartar.
    """
    vig: dict[tuple[str, str], list[Puntos]] = defaultdict(list)
    for a, b, p in filas:
        vig[(a, b)].append(p)
    malas: set[tuple[str, str]] = set()
    for ciclo in ciclos(vig):
        aristas = list(zip(ciclo, ciclo[1:] + ciclo[:1], strict=True))
        comun: Puntos | None = (None, None, None, None, "unknown")
        for ar in aristas:
            mejor = None
            for p in vig[ar]:
                x = interseccion(comun, p)
                if x is not None:
                    mejor = x
                    break
            comun = mejor
            if comun is None:
                break
        if comun is not None:
            malas.update(aristas)
    return malas


# ── Fila lista para insertar ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class Relacion:
    subject_id: str
    object_id: str
    relation_type: str
    puntos: Puntos
    src_ref: str
    attrs: dict = field(default_factory=dict)
    note: str = ""

    def canonica(self) -> Relacion:
        a, b = canon(self.subject_id, self.object_id, self.relation_type)
        if (a, b) == (self.subject_id, self.object_id):
            return self
        return replace(self, subject_id=a, object_id=b)


def _union(p: Puntos, q: Puntos) -> Puntos:
    """La vigencia que cubre las dos (None = abierto, y abierto gana)."""
    def lo(a, b):
        return None if a is None or b is None else min(a, b)

    def hi(a, b):
        return None if a is None or b is None else max(a, b)

    return (lo(p[0], q[0]), lo(p[1], q[1]), hi(p[2], q[2]), hi(p[3], q[3]),
            precision_comun(p[4], q[4]))


def _tocan(p: Puntos, q: Puntos) -> bool:
    """¿Solapan o se tocan las vigencias posibles? (dos fragmentos contiguos no se funden:
    tienen objeto distinto, asi que nunca llegan aqui juntos)."""
    a_lo, a_hi, b_lo, b_hi = p[0], p[3], q[0], q[3]
    if a_hi is not None and b_lo is not None and a_hi < b_lo:
        return False
    return not (b_hi is not None and a_lo is not None and b_hi < a_lo)


def fusiona(filas: Iterable[Relacion]) -> list[Relacion]:
    """Un HECHO, una fila: funde las relaciones con el mismo (sujeto, objeto, tipo) que se tocan.

    POR QUE. Wikidata repite el mismo hecho por caminos distintos: Costa de Marfil lleva P17
    Francia Y P17 imperio colonial frances, y por el catalogo de alias los dos acaban en los
    mismos cuatro fragmentos de Francia; Nauru trae dos P463 Commonwealth; un par de aliados
    sale de dos alianzas. Sin fundir, la ficha enseñaba cada relacion dos veces. La fila
    fundida lleva la union de las vigencias, el `src_ref` menor del grupo (estable mientras
    la fuente no cambie) y en `attrs.fuentes` todos los `src_ref` que la sostienen.
    """
    grupos: dict[tuple[str, str, str], list[Relacion]] = defaultdict(list)
    for r in filas:
        r = r.canonica()
        grupos[(r.subject_id, r.object_id, r.relation_type)].append(r)
    out: list[Relacion] = []
    for clave in sorted(grupos):
        pendientes = sorted(grupos[clave], key=lambda r: (r.puntos[0] or dt.date.min, r.src_ref))
        actual: list[Relacion] = []
        for r in pendientes:
            if actual and not any(_tocan(x.puntos, r.puntos) for x in actual):
                out.append(_funde(actual))
                actual = []
            actual.append(r)
        if actual:
            out.append(_funde(actual))
    return out


def _funde(rs: list[Relacion]) -> Relacion:
    if len(rs) == 1:
        return rs[0]
    rs = sorted(rs, key=lambda r: r.src_ref)
    puntos = rs[0].puntos
    for r in rs[1:]:
        puntos = _union(puntos, r.puntos)
    attrs = dict(rs[0].attrs)
    attrs["fuentes"] = [r.src_ref for r in rs]
    orgs = sorted({r.attrs["organizacion"] for r in rs if r.attrs.get("organizacion")})
    if len(orgs) > 1:
        attrs["organizaciones"] = orgs
    return replace(rs[0], puntos=puntos, attrs=attrs)


# ── Catalogo editorial ───────────────────────────────────────────────────────────

COLUMNAS_CSV = (
    "sujeto_esquema", "sujeto_codigo", "objeto_esquema", "objeto_codigo", "tipo",
    "start_earliest", "start_latest", "end_earliest", "end_latest", "precision",
    "confianza", "nota",
)
CONFIANZAS = ("certain", "probable", "possible", "doubtful")
ESQUEMAS_REF = ("wikidata", "ohm_relation", "alias")


@dataclass(frozen=True)
class FilaEditorial:
    sujeto: Ref
    objeto: Ref
    tipo: str
    puntos: Puntos
    confianza: str
    nota: str

    @property
    def clave(self) -> str:
        """Identidad estable de la fila para `src_ref`: lo que la fila AFIRMA, no su linea."""
        return (f"csv:{self.sujeto.esquema}:{self.sujeto.codigo}|{self.tipo}|"
                f"{self.objeto.esquema}:{self.objeto.codigo}|{self.puntos[0]}")


def _fecha_csv(v: str) -> dt.date | None:
    v = (v or "").strip()
    return dt.date.fromisoformat(v) if v else None


def lee_catalogo(ruta: Path) -> list[FilaEditorial]:
    """Lee y VALIDA `hist_relaciones.csv`. Una fila mala aborta la carga entera.

    Mismo principio que `catalog.py`: un catalogo editorial a medio validar es peor que
    ninguno, porque lo que entra lleva nuestra firma.
    """
    filas: list[FilaEditorial] = []
    with ruta.open(encoding="utf-8", newline="") as fh:
        lector = csv.DictReader(line for line in fh if not line.lstrip().startswith("#"))
        if tuple(lector.fieldnames or ()) != COLUMNAS_CSV:
            raise ValueError(f"{ruta}: columnas {lector.fieldnames}, se esperaban {COLUMNAS_CSV}")
        for n, f in enumerate(lector, start=2):
            donde = f"{ruta.name}:{n}"
            if f["tipo"] not in TIPOS:
                raise ValueError(f"{donde}: tipo desconocido {f['tipo']!r}")
            for lado in ("sujeto", "objeto"):
                if f[f"{lado}_esquema"] not in ESQUEMAS_REF or not f[f"{lado}_codigo"].strip():
                    raise ValueError(f"{donde}: referencia de {lado} invalida")
            if f["confianza"] not in CONFIANZAS:
                raise ValueError(f"{donde}: confianza {f['confianza']!r}")
            if f["precision"] not in ORDEN_PREC:
                raise ValueError(f"{donde}: precision {f['precision']!r}")
            if not f["nota"].strip():
                raise ValueError(f"{donde}: toda fila editorial necesita nota (fuente o razon)")
            se, sl = _fecha_csv(f["start_earliest"]), _fecha_csv(f["start_latest"])
            ee, el = _fecha_csv(f["end_earliest"]), _fecha_csv(f["end_latest"])
            for a, b in ((se, sl), (ee, el), (se, ee), (sl, el), (se, el)):
                if a and b and a > b:
                    raise ValueError(f"{donde}: fechas desordenadas ({a} > {b})")
            filas.append(FilaEditorial(
                Ref(f["sujeto_esquema"], f["sujeto_codigo"].strip()),
                Ref(f["objeto_esquema"], f["objeto_codigo"].strip()),
                f["tipo"], (se, sl, ee, el, f["precision"]), f["confianza"], f["nota"].strip()))
    claves = [x.clave for x in filas]
    if len(claves) != len(set(claves)):
        raise ValueError(f"{ruta}: filas duplicadas")
    return filas


# ── OpenHistoricalMap ────────────────────────────────────────────────────────────

ETIQUETAS_OHM = {"colony_of": "colony_of", "dependency_of": "dependency_of"}


def indicios_ohm(tags: Mapping[str, str]) -> list[tuple[str, str]]:
    """[(tipo, clave_alias)] que sugieren las etiquetas de una relacion de OHM.

    Los valores son NOMBRES («British Empire»), no identificadores: se devuelven como clave
    `ohm:<nombre>` del catalogo de alias. `part_of:empire` si trae un QID («Q200464»).
    """
    out: list[tuple[str, str]] = []
    for etiqueta, tipo in ETIQUETAS_OHM.items():
        v = (tags.get(etiqueta) or "").strip()
        if v:
            out.append((tipo, f"ohm:{v}"))
    v = (tags.get("part_of:empire") or "").strip()
    if re.fullmatch(r"Q\d+", v):
        out.append(("dependency_of", v))
    return out


# ── SPARQL: plantillas y aplanado ────────────────────────────────────────────────
#
# Las plantillas viven aqui y no en los scripts para que la medicion de la fase 0 y el
# cargador pregunten EXACTAMENTE lo mismo: si no, las cifras medidas y las de la
# BD no serian comparables. `{valores}` es una lista «wd:Q1 wd:Q2 ...».

_FECHA_PQ = """
  OPTIONAL {{ ?st pqv:P580 ?sv . ?sv wikibase:timeValue ?s ; wikibase:timePrecision ?sp . }}
  OPTIONAL {{ ?st pqv:P582 ?fv . ?fv wikibase:timeValue ?f ; wikibase:timePrecision ?fp . }}"""

SPARQL_P31 = """SELECT ?e ?c ?s ?sp ?f ?fp WHERE {{
  VALUES ?e {{ {valores} }}
  ?e p:P31 ?st . ?st ps:P31 ?c .""" + _FECHA_PQ + "\n}}"

SPARQL_CIERRE = """SELECT ?c ?r WHERE {{
  VALUES ?c {{ {valores} }}
  VALUES ?r {{ {raices} }}
  ?c wdt:P279* ?r .
}}"""

# Los enunciados con rango «deprecated» son los que la comunidad de Wikidata marca como
# erroneos: no se leen.
_NO_DEPRECADO = "\n  FILTER NOT EXISTS {{ ?st wikibase:rank wikibase:DeprecatedRank }}"

SPARQL_PRINCIPAL = """SELECT ?e ?p ?o ?st ?s ?sp ?f ?fp WHERE {{
  VALUES ?e {{ {valores} }}
  VALUES (?p ?claim ?ps) {{ ("P17" p:P17 ps:P17) ("P361" p:P361 ps:P361) }}
  ?e ?claim ?st . ?st ?ps ?o . FILTER(?o != ?e)""" + _NO_DEPRECADO + _FECHA_PQ + "\n}}"

SPARQL_P463 = """SELECT ?e ?o ?st ?s ?sp ?f ?fp WHERE {{
  VALUES ?e {{ {valores} }}
  ?e p:P463 ?st . ?st ps:P463 ?o .""" + _NO_DEPRECADO + _FECHA_PQ + "\n}}"

SPARQL_ALIANZAS = """SELECT ?a ?m ?st ?s ?sp ?f ?fp WHERE {{
  ?a wdt:P31/wdt:P279* wd:""" + ALIANZA_MILITAR + """ .
  ?a p:P527 ?st . ?st ps:P527 ?m .""" + _FECHA_PQ + "\n}}"

SPARQL_ORG = """SELECT ?o ?es ?en ?alianza ?i ?ip ?d ?dp ?ci ?cip ?cd ?cdp WHERE {{
  VALUES ?o {{ {valores} }}
  OPTIONAL {{ ?o rdfs:label ?es FILTER(lang(?es)="es") }}
  OPTIONAL {{ ?o rdfs:label ?en FILTER(lang(?en)="en") }}
  BIND(EXISTS {{ ?o wdt:P31/wdt:P279* wd:""" + ALIANZA_MILITAR + """ }} AS ?alianza)
  OPTIONAL {{ ?o p:P571/psv:P571 ?iv . ?iv wikibase:timeValue ?i ; wikibase:timePrecision ?ip . }}
  OPTIONAL {{ ?o p:P576/psv:P576 ?dv . ?dv wikibase:timeValue ?d ; wikibase:timePrecision ?dp . }}
  OPTIONAL {{ ?o p:P31 ?cst . ?cst ps:P31 wd:""" + ALIANZA_MILITAR + """ .
             OPTIONAL {{ ?cst pqv:P580 ?civ .
                        ?civ wikibase:timeValue ?ci ; wikibase:timePrecision ?cip . }}
             OPTIONAL {{ ?cst pqv:P582 ?cdv .
                        ?cdv wikibase:timeValue ?cd ; wikibase:timePrecision ?cdp . }} }}
}}"""


def valores(qids: Iterable[str]) -> str:
    return " ".join(f"wd:{q}" for q in qids if re.fullmatch(r"Q\d+", q))


def aplana(bindings: Iterable[Mapping]) -> list[dict[str, str]]:
    """Respuesta SPARQL -> dicts planos. Las URI se quedan con su ultimo tramo (Q123,
    Q123-abcd... para los enunciados); los literales, tal cual (una etiqueta puede llevar «/»)."""
    out = []
    for b in bindings:
        fila = {}
        for k, v in b.items():
            val = v["value"]
            fila[k] = val.rsplit("/", 1)[-1] if v.get("type") == "uri" else val
        out.append(fila)
    return out


def puntos_fila(f: Mapping[str, str], ini: str = "s", fin: str = "f") -> Puntos | None:
    """Cuatro puntos desde las columnas de calificador de una fila aplanada."""
    return puntos_de(puntos_wd(f.get(ini), f.get(ini + "p")) if f.get(ini) else None,
                     puntos_wd(f.get(fin), f.get(fin + "p")) if f.get(fin) else None)


def cierre_de(filas: Iterable[Mapping[str, str]]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for f in filas:
        out[f["c"]].add(f["r"])
    return dict(out)


@dataclass(frozen=True)
class Clasificacion:
    tipo: str
    puntos_clase: Puntos | None      # calificadores del P31 que decidio el tipo
    principal_fijo: str | None = None
    clase: str = ""


def clasifica(
    filas_p31: Iterable[Mapping[str, str]], cierre: Mapping[str, Iterable[str]]
) -> dict[str, Clasificacion]:
    """QID -> Clasificacion, para las entidades cuyo P31 afirma una dependencia.

    Una clase de `PRINCIPAL_DE_CLASE` gana a todo: dice el tipo Y el principal. Si no, decide
    `tipo_de_clases` sobre todas las clases, y las fechas salen del enunciado P31 cuya clase
    alcanza la raiz ganadora (si hay varios, el primero con fechas).
    """
    por_e: dict[str, list[Mapping[str, str]]] = defaultdict(list)
    for f in filas_p31:
        por_e[f["e"]].append(f)
    out: dict[str, Clasificacion] = {}
    for e, fs in por_e.items():
        fija = next((f for f in fs if f["c"] in PRINCIPAL_DE_CLASE), None)
        if fija:
            princ, tipo = PRINCIPAL_DE_CLASE[fija["c"]]
            out[e] = Clasificacion(tipo, puntos_fila(fija), princ, fija["c"])
            continue
        tipo = tipo_de_clases((f["c"] for f in fs), cierre)
        if tipo is None:
            continue
        raiz = next(r for r, t in CLASES if t == tipo and any(
            f["c"] not in EXCLUIDAS and (f["c"] == r or r in set(cierre.get(f["c"], ())))
            for f in fs))
        decisivas = [f for f in fs if f["c"] not in EXCLUIDAS
                     and (f["c"] == raiz or raiz in set(cierre.get(f["c"], ())))]
        con_fecha = next((f for f in decisivas if f.get("s") or f.get("f")), decisivas[0])
        out[e] = Clasificacion(tipo, puntos_fila(con_fecha), None, con_fecha["c"])
    return out


def principales(
    filas: Iterable[Mapping[str, str]]
) -> dict[str, list[tuple[str, str, Puntos | None, str]]]:
    """QID -> [(prop, objeto, puntos_calificador, id_enunciado)] en orden de `PROPS_PRINCIPAL`."""
    out: dict[str, list] = defaultdict(list)
    for f in filas:
        out[f["e"]].append((f["p"], f["o"], puntos_fila(f), f.get("st", "")))
    for e in out:
        out[e].sort(key=lambda t: (
            PROPS_PRINCIPAL.index(t[0]) if t[0] in PROPS_PRINCIPAL else 99, t[1]))
    return dict(out)


def con_fecha_ganan(
    enunciados: list[tuple[str, str, Puntos | None, str]]
) -> list[tuple[str, str, Puntos | None, str]]:
    """Dentro de cada propiedad, si algun enunciado esta fechado, se descartan los que no.

    Gibraltar trae P17 Imperio español (1492-1704, fechado), P17 Reino Unido (1713-, fechado)
    y P17 España SIN fecha. Sin esta regla el ultimo se leia como «dependencia de España
    desde 1704 hasta hoy». Un enunciado sin fecha junto a otros fechados de la misma
    propiedad es, casi siempre, una reclamacion o un resto sin depurar.
    """
    fechadas = {p for p, _, pq, _ in enunciados if pq is not None}
    return [e for e in enunciados if e[0] not in fechadas or e[2] is not None]


def candidatos_de(
    qid: str, alias: Mapping[str, list], por_ref: Mapping[Ref, Candidato]
) -> list[Candidato]:
    """Las polities cargadas que SON `qid`: la suya directa mas las de su grupo de alias."""
    refs = [Ref("wikidata", qid)] + expande_alias(qid, alias)
    out, vistos = [], set()
    for r in refs:
        c = por_ref.get(r)
        if c and c.entity_id not in vistos:
            vistos.add(c.entity_id)
            out.append(c)
    return out
