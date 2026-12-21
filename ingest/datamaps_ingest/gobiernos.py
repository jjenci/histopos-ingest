"""Piezas puras de los gobiernos: partido e ideologia de los mandatos y gobiernos subnacionales.

Migraciones 151 (`hist.party`, `hist.affiliation`, posicion e ideologia), 152 (`hist.tenure`
con `src_ref`/`attrs` y `hist.v_mandato`) y 153 (`hist.partido_de`, `hist.gobierno_en`).

POR QUE ESTAN AQUI Y NO EN `scripts/`. Mismo motivo que `relaciones_hist`: la CI solo prueba
`ingest/tests`, y aqui se decide QUE se afirma (que partido tenia un titular en una fecha, que
mandatos de un cargo son de la unidad y cuales no). El cargador de red
(`scripts/load_wikidata_gobiernos.py`), la medicion (`scripts/medir_gobiernos.py`) y el
subcomando `hist-gobiernos-load` se quedan con la red y la BD (`gobiernos_db`).

LAS DECISIONES QUE HAY QUE CONOCER

1. EL PARTIDO ES OTRO HECHO, NO UNA COLUMNA DEL MANDATO. La afiliacion (P102) es de la
   persona, con sus fechas y su fuente; el partido «del mandato» se CALCULA en la fecha
   consultada con un orden fijo (`partido_en`, espejo de `hist.partido_de` de la 153):
   editorial > P102 calificador del propio enunciado del mandato > P102 fechado que contiene
   la fecha > el unico P102 sin fecha > nulo con motivo. Rajoy trae PP fechado desde 1989 y
   tres P102 mas sin fecha: en 2012 sale PP. Dos P102 sin fecha y ninguno fechado = ambiguo,
   no se elige al azar.

2. LA POSICION SE TRADUCE A UN EJE PROPIO, LA IDEOLOGIA NO. P1387 (posicion en el espectro)
   tiene una docena de valores en Wikidata: se traducen a las 8 claves de
   `hist.posicion_politica` (eje -3..3, transversal sin eje). Un valor que no es una posicion
   (socialismo puesto en P1387) no se traduce y se cuenta. P1142 (ideologia) va tal cual, con
   su QID y su etiqueta, solo para la ficha: no hay eje autoritario-liberal que inventar.

3. LOS GOBIERNOS SUBNACIONALES SALEN DEL CARGO, NO DE LA UNIDAD. P6 de una comunidad autonoma
   trae casi siempre solo al titular actual; el historico esta en P39 («cargo ocupado») de
   las personas, sobre el cargo de la unidad (`catalogs/gobierno_unidades.csv`). El cargo de
   Cataluña trae 144 titulares desde 1359: lo anterior a `desde` se descarta o se recorta. Un
   P6 de la unidad que dice lo mismo que un P39 (misma persona, inicio a <= 31 dias) sobra.
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from .ohm import ORDEN_PREC
from .relaciones_hist import (
    _FECHA_PQ,
    _NO_DEPRECADO,
    Puntos,
    aplana,  # noqa: F401  (reexportado: los cargadores aplanan con el mismo criterio)
    puntos_fila,
    valores,  # noqa: F401
)

ROLES = ("head_of_government", "head_of_state")
CONFIANZAS = ("certain", "probable", "possible", "doubtful")
TOLERANCIA_DIAS = 31

# ── Posicion en el espectro (P1387) ──────────────────────────────────────────────
#
# Clave -> (etiqueta, eje, QID de Wikidata que la dicen). QID fijados contra WDQS el 2026-10-25
# (`scripts/medir_gobiernos.py`), no de memoria. La 151 siembra la misma tabla: un test
# comprueba que no se separen.

POSICIONES: dict[str, tuple[str, int | None, tuple[str, ...]]] = {
    "extrema_izquierda": ("Extrema izquierda", -3, ("Q1129409", "Q15141601")),
    "izquierda": ("Izquierda", -2, ("Q164597",)),
    "centroizquierda": ("Centroizquierda", -1, ("Q737014",)),
    "centro": ("Centro", 0, ("Q6587194",)),
    "centroderecha": ("Centroderecha", 1, ("Q844072",)),
    "derecha": ("Derecha", 2, ("Q76074",)),
    "extrema_derecha": ("Extrema derecha", 3, ("Q204481", "Q127869500", "Q23018230")),
    "transversal": ("Transversal", None, ("Q1030814", "Q3289782")),
}
_POSICION_DE_QID = {q: k for k, (_, _, qs) in POSICIONES.items() for q in qs}


def posicion_de(qid: str | None) -> str | None:
    """QID de P1387 -> clave de `hist.posicion_politica`, o None si no es una posicion."""
    return _POSICION_DE_QID.get(qid or "")


def bloque_de_eje(eje: int | None) -> str | None:
    """Respaldo del bloque cuando el partido no esta casado con `elections.partido`."""
    if eje is None:
        return None
    return "izquierda" if eje < 0 else "derecha" if eje > 0 else "centro"


# ── SPARQL ───────────────────────────────────────────────────────────────────────
#
# Mismo esquema que `relaciones_hist`: `?st` enunciado, `?s ?sp ?f ?fp` calificadores de inicio
# y fin, sin rango «deprecated». Las usan el cargador y la medicion: preguntan lo mismo.

def _etiquetas(v: str) -> str:
    """Etiquetas es/en de `?v`, con las llaves dobladas: la plantilla se formatea despues."""
    return (f'\n  OPTIONAL {{{{ ?{v} rdfs:label ?es FILTER(lang(?es)="es") }}}}'
            f'\n  OPTIONAL {{{{ ?{v} rdfs:label ?en FILTER(lang(?en)="en") }}}}')


SPARQL_P102 = """SELECT ?e ?o ?st ?s ?sp ?f ?fp WHERE {{
  VALUES ?e {{ {valores} }}
  ?e p:P102 ?st . ?st ps:P102 ?o .""" + _NO_DEPRECADO + _FECHA_PQ + "\n}}"

SPARQL_PARTIDO = """SELECT ?o ?es ?en ?sigla ?sl ?color ?i ?ip ?d ?dp WHERE {{
  VALUES ?o {{ {valores} }}""" + _etiquetas("o") + """
  OPTIONAL {{ ?o wdt:P1813 ?sigla . BIND(lang(?sigla) AS ?sl) }}
  OPTIONAL {{ ?o wdt:P465 ?color }}
  OPTIONAL {{ ?o p:P571/psv:P571 ?iv . ?iv wikibase:timeValue ?i ; wikibase:timePrecision ?ip . }}
  OPTIONAL {{ ?o p:P576/psv:P576 ?dv . ?dv wikibase:timeValue ?d ; wikibase:timePrecision ?dp . }}
}}"""

SPARQL_POSICION = """SELECT ?o ?v ?st ?s ?sp ?f ?fp ?es ?en WHERE {{
  VALUES ?o {{ {valores} }}
  ?o p:P1387 ?st . ?st ps:P1387 ?v .""" + _NO_DEPRECADO + _FECHA_PQ + _etiquetas("v") + """
}}"""

SPARQL_IDEOLOGIA = """SELECT ?o ?v ?st ?s ?sp ?f ?fp ?es ?en WHERE {{
  VALUES ?o {{ {valores} }}
  ?o p:P1142 ?st . ?st ps:P1142 ?v .""" + _NO_DEPRECADO + _FECHA_PQ + _etiquetas("v") + """
}}"""

#: Titulares de un cargo (P39 en la persona), con el partido si el enunciado lo califica.
SPARQL_CARGO = """SELECT ?c ?e ?st ?s ?sp ?f ?fp ?pt ?es ?en WHERE {{
  VALUES ?c {{ {valores} }}
  ?e p:P39 ?st . ?st ps:P39 ?c .""" + _NO_DEPRECADO + _FECHA_PQ + """
  OPTIONAL {{ ?st pq:P102 ?pt }}""" + _etiquetas("e") + """
}}"""

#: P6/P35 de una unidad (polity nacional o CCAA), con `pq:P102`. En las nacionales sirve para
#: el partido del enunciado; en las subnacionales, para el titular actual que no tenga P39.
SPARQL_MANDATO = """SELECT ?u ?rol ?e ?st ?s ?sp ?f ?fp ?pt ?es ?en WHERE {{
  VALUES ?u {{ {valores} }}
  {{ ?u p:P6 ?st . ?st ps:P6 ?e . BIND("head_of_government" AS ?rol) }}
  UNION
  {{ ?u p:P35 ?st . ?st ps:P35 ?e . BIND("head_of_state" AS ?rol) }}""" + _NO_DEPRECADO \
    + _FECHA_PQ + """
  OPTIONAL {{ ?st pq:P102 ?pt }}""" + _etiquetas("e") + """
}}"""

#: Solo la medicion: unidades con ISO 3166-2 de España (CCAA) y EE. UU. y su cargo (P1313).
SPARQL_UNIDADES = """SELECT ?u ?iso ?c ?es ?en WHERE {{
  ?u wdt:P300 ?iso . FILTER(REGEX(?iso, "^(ES|US)-[A-Z]{{2}}$"))
  OPTIONAL {{ ?u wdt:P1313 ?c }}""" + _etiquetas("u") + """
}}"""


#: ISO 3166-2 de cada comunidad o ciudad autonoma -> su codigo INE (`ine_ccaa` de geo.entidad).
ISO_A_INE_CCAA = {
    "ES-AN": "01", "ES-AR": "02", "ES-AS": "03", "ES-IB": "04", "ES-CN": "05", "ES-CB": "06",
    "ES-CL": "07", "ES-CM": "08", "ES-CT": "09", "ES-VC": "10", "ES-EX": "11", "ES-GA": "12",
    "ES-MD": "13", "ES-MC": "14", "ES-NC": "15", "ES-PV": "16", "ES-RI": "17", "ES-CE": "18",
    "ES-ML": "19",
}


# ── Fechas ───────────────────────────────────────────────────────────────────────


def contiene(p: Puntos | None, fecha: dt.date) -> bool:
    """¿`fecha` cae en la vigencia POSIBLE [start_earliest, end_latest)? Igual que `possible`
    (`hist.rango`) en SQL. Sin puntos = sin fecha = abierto por los dos lados."""
    if p is None:
        return True
    se, _, _, el, _ = p
    if se is not None and el is not None and se > el:
        return False  # 'empty' en hist.rango
    return (se is None or se <= fecha) and (el is None or fecha < el)


def _clave_puntos(p: Puntos | None) -> tuple:
    if p is None:
        return (dt.date.min, dt.date.max)
    return (p[0] or dt.date.min, p[3] or dt.date.max)


def _por_enunciado(filas: Iterable[Mapping[str, str]]) -> dict[str, list[Mapping[str, str]]]:
    """WDQS repite un enunciado por cada valor de sus calificadores y etiquetas: se agrupan."""
    out: dict[str, list[Mapping[str, str]]] = defaultdict(list)
    for f in filas:
        out[f["st"]].append(f)
    return out


def _primera(fs: list[Mapping[str, str]]) -> Mapping[str, str]:
    """La fila representativa de un enunciado, determinista: la de inicio mas antiguo."""
    return sorted(fs, key=lambda f: (f.get("s") or "~", f.get("f") or "~", f.get("pt") or ""))[0]


def _etiqueta(fs: Iterable[Mapping[str, str]]) -> str | None:
    fs = list(fs)
    return (min((f["es"] for f in fs if f.get("es")), default=None)
            or min((f["en"] for f in fs if f.get("en")), default=None))


# ── Afiliaciones (P102) ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Afiliacion:
    persona: str            # QID
    partido: str            # QID
    puntos: Puntos | None   # None = P102 sin fecha
    src_ref: str
    origen: str = "P102"    # 'P102' | 'calificador' | 'editorial'
    mandato: str | None = None  # src_ref del mandato, solo en las de origen 'calificador'

    @property
    def fechada(self) -> bool:
        return self.puntos is not None


def afiliaciones(filas_p102: Iterable[Mapping[str, str]]) -> dict[str, list[Afiliacion]]:
    """Filas aplanadas de `SPARQL_P102` -> {persona: [Afiliacion]}, una por enunciado."""
    out: dict[str, list[Afiliacion]] = defaultdict(list)
    for st, fs in sorted(_por_enunciado(filas_p102).items()):
        f = _primera(fs)
        out[f["e"]].append(Afiliacion(f["e"], f["o"], puntos_fila(f), f"wd:{st}"))
    for e in out:
        out[e].sort(key=lambda a: (_clave_puntos(a.puntos), a.partido, a.src_ref))
    return dict(out)


def partido_en(afs: Iterable[Afiliacion], fecha: dt.date,
               mandato: str | None = None) -> tuple[str | None, str]:
    """Partido de una persona en una fecha -> (QID o None, motivo).

    ESPEJO de `hist.partido_de` (153): si cambia una, cambia la otra (lo prueba
    `test_gobiernos.py` con los mismos casos que `verify_gobiernos.sql`). Orden:
      1. editorial que contiene la fecha;
      2. P102 calificador del enunciado del mandato (`mandato`, o cualquiera si es None);
      3. P102 fechado que contiene la fecha;
      4. el UNICO P102 sin fecha de la persona;
      5. None, con motivo 'ambiguo' (varios sin fecha) o 'sin_afiliacion'.
    Dentro de un nivel gana el inicio mas reciente y despues el QID menor.
    """
    afs = list(afs)
    niveles = (
        ("editorial", [a for a in afs if a.origen == "editorial" and contiene(a.puntos, fecha)]),
        ("calificador", [a for a in afs if a.origen == "calificador" and contiene(a.puntos, fecha)
                         and (mandato is None or a.mandato == mandato)]),
        ("fechado", [a for a in afs if a.origen == "P102" and a.fechada
                     and contiene(a.puntos, fecha)]),
    )
    for motivo, cands in niveles:
        if cands:
            mejor = sorted(cands, key=lambda a: (-(a.puntos[0] or dt.date.min).toordinal()
                                                 if a.puntos else 0, a.partido))[0]
            return mejor.partido, motivo
    sin_fecha = [a for a in afs if a.origen == "P102" and not a.fechada]
    if len(sin_fecha) == 1:
        return sin_fecha[0].partido, "unico_sin_fecha"
    return None, "ambiguo" if sin_fecha else "sin_afiliacion"


# ── Partidos ─────────────────────────────────────────────────────────────────────

_RE_COLOR = re.compile(r"^[0-9A-Fa-f]{6}$")
#: Una sigla de verdad (PP, PSOE, GOP) gana a un nombre corto («populares» es el P1813 en
#: español del PP; «PP» viene en catalan y en sueco).
_RE_SIGLA = re.compile(r"^[A-Z0-9][A-Z0-9.+&·-]*$")
#: Preferencia de idioma de la sigla (P1813 es monolingüe y suele venir en varios).
_LENGUAS_SIGLA = ("es", "ca", "eu", "gl", "en", "mul", "")


@dataclass(frozen=True)
class InfoPartido:
    qid: str
    nombre_es: str | None
    nombre_en: str | None
    sigla: str | None
    color_hex: str | None
    puntos: Puntos | None

    @property
    def nombre(self) -> str:
        return self.nombre_es or self.nombre_en or f"Wikidata/{self.qid}"


def info_partidos(filas: Iterable[Mapping[str, str]]) -> dict[str, InfoPartido]:
    """Filas de `SPARQL_PARTIDO` -> {QID: InfoPartido}. Valores repetidos: el menor, siempre
    el mismo (la carga tiene que dar lo mismo la segunda vez)."""
    por_o: dict[str, list[Mapping[str, str]]] = defaultdict(list)
    for f in filas:
        por_o[f["o"]].append(f)
    out = {}
    for o, fs in por_o.items():
        siglas = sorted({(f.get("sl") or "", f["sigla"]) for f in fs if f.get("sigla")},
                        key=lambda t: (not _RE_SIGLA.match(t[1]),
                                       _LENGUAS_SIGLA.index(t[0]) if t[0] in _LENGUAS_SIGLA
                                       else len(_LENGUAS_SIGLA), t[1]))
        colores = sorted({f["color"].upper() for f in fs if _RE_COLOR.match(f.get("color", ""))})
        ini = sorted((f for f in fs if f.get("i")), key=lambda f: (f["i"], f.get("ip", "")))
        fin = sorted((f for f in fs if f.get("d")), key=lambda f: (f["d"], f.get("dp", "")))
        puntos = puntos_fila({**(ini[0] if ini else {}), **(fin[0] if fin else {})}, "i", "d")
        out[o] = InfoPartido(
            o, min((f["es"] for f in fs if f.get("es")), default=None),
            min((f["en"] for f in fs if f.get("en")), default=None),
            siglas[0][1] if siglas else None,
            f"#{colores[0]}" if colores else None, puntos)
    return out


@dataclass(frozen=True)
class Clase:
    """Una posicion (P1387) o ideologia (P1142) de un partido, por enunciado."""

    partido: str
    valor: str               # QID del valor
    etiqueta: str | None
    puntos: Puntos | None
    src_ref: str
    posicion: str | None = None  # clave de hist.posicion_politica (solo P1387)


def clases_de(filas: Iterable[Mapping[str, str]]) -> list[Clase]:
    out = []
    for st, fs in sorted(_por_enunciado(filas).items()):
        f = _primera(fs)
        out.append(Clase(f["o"], f["v"], _etiqueta(fs), puntos_fila(f), f"wd:{st}",
                         posicion_de(f["v"])))
    return out


def posiciones(filas: Iterable[Mapping[str, str]]) -> tuple[list[Clase], Counter]:
    """P1387 -> (las traducibles, recuento de las que no son una posicion por QID)."""
    todas = clases_de(filas)
    no = Counter(c.valor for c in todas if c.posicion is None)
    return [c for c in todas if c.posicion is not None], no


# ── Mandatos ─────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Mandato:
    unidad: str              # QID de la unidad (P6) o del cargo (P39)
    persona: str             # QID
    nombre: str | None
    rol: str
    puntos: Puntos
    src_ref: str
    partido: str | None = None  # pq:P102 del enunciado
    attrs: dict = field(default_factory=dict)


def _recorta(p: Puntos, desde: dt.date | None) -> tuple[Puntos | None, bool]:
    """Vigencia recortada a `desde`: None si acaba antes; (p, True) si empezaba antes."""
    if desde is None:
        return p, False
    se, sl, ee, el, prec = p
    if el is not None and el <= desde:
        return None, False
    if se is None or se < desde:
        n_sl = sl if sl is not None and sl >= desde else desde
        if ee is not None and n_sl > ee:
            n_sl = ee
        return (desde, n_sl, ee, el, prec), True
    return p, False


def mandatos(filas: Iterable[Mapping[str, str]], rol: str | None, desde: dt.date | None,
             prop: str, cuenta: Counter | None = None) -> list[Mandato]:
    """Filas de `SPARQL_CARGO` (prop='P39') o `SPARQL_MANDATO` (prop='P6') -> mandatos.

    Sin ninguna fecha el mandato no se puede situar en la cinta (abierto por los dos lados
    pintaria a la persona en todos los años): se descarta y se cuenta. Lo que acaba antes de
    `desde` tambien; lo que empieza antes se recorta (`attrs.recortada`).
    """
    cuenta = cuenta if cuenta is not None else Counter()
    out = []
    for st, fs in sorted(_por_enunciado(filas).items()):
        f = _primera(fs)
        r = rol or f.get("rol")
        if r not in ROLES:
            continue
        p = puntos_fila(f)
        if p is None:
            cuenta[f"{prop}_sin_fecha"] += 1
            continue
        p, recortada = _recorta(p, desde)
        if p is None:
            cuenta[f"{prop}_antes_de_desde"] += 1
            continue
        attrs = {"prop": prop, "unidad_wd": f.get("c") or f.get("u")}
        if recortada:
            attrs["recortada"] = True
        partidos = sorted({x["pt"] for x in fs if x.get("pt")})
        out.append(Mandato(f.get("c") or f["u"], f["e"], _etiqueta(fs), r, p, f"wd:{st}",
                           partidos[0] if len(partidos) == 1 else None, attrs))
    out.sort(key=lambda m: (_clave_puntos(m.puntos), m.persona, m.src_ref))
    return out


def deduplica(p39: list[Mandato], p6: list[Mandato],
              tolerancia: int = TOLERANCIA_DIAS) -> tuple[list[Mandato], int]:
    """P39 + los P6 que no repiten un P39 (misma persona, inicio a <= `tolerancia` dias).

    Devuelve la lista y cuantos P6 sobraban. El P39 gana porque es el que trae el historico
    completo; el P6 de la unidad solo aporta al titular actual que aun no tiene P39.
    """
    def igual(a: Mandato, b: Mandato) -> bool:
        if a.persona != b.persona or a.rol != b.rol:
            return False
        if a.puntos[0] is None or b.puntos[0] is None:
            return a.puntos[0] is None and b.puntos[0] is None
        return abs((a.puntos[0] - b.puntos[0]).days) <= tolerancia

    p39 = list(p39)
    quedan = []
    for m in p6:
        iguales = [i for i, x in enumerate(p39) if igual(m, x)]
        if not iguales:
            quedan.append(m)
        for i in iguales:
            # El partido calificado en el P6 no se pierde con el P6: pasa al P39 que lo repite.
            if p39[i].partido is None and m.partido:
                p39[i] = replace(p39[i], partido=m.partido,
                                 attrs={**p39[i].attrs, "partido_de": m.src_ref})
    out = sorted(p39 + quedan, key=lambda m: (_clave_puntos(m.puntos), m.persona, m.src_ref))
    return out, len(p6) - len(quedan)


def vigente(ms: Iterable[Mandato], fecha: dt.date, rol: str = "head_of_government"
            ) -> Mandato | None:
    """El mandato que `hist.gobierno_en` elegiria en una fecha (sin lo editorial): el de
    inicio mas reciente que la contiene."""
    cands = [m for m in ms if m.rol == rol and contiene(m.puntos, fecha)]
    if not cands:
        return None
    return sorted(cands, key=lambda m: (-(m.puntos[0] or dt.date.min).toordinal(), m.src_ref))[0]


# ── Catalogos ────────────────────────────────────────────────────────────────────

CATALOGOS = Path(__file__).resolve().parents[1] / "catalogs"
CSV_UNIDADES = CATALOGOS / "gobierno_unidades.csv"
CSV_GOBIERNOS = CATALOGOS / "hist_gobiernos.csv"
CSV_PARTIDOS = CATALOGOS / "hist_partidos.csv"

_RE_QID = re.compile(r"^Q[0-9]+$")
_RE_UNIDAD = re.compile(r"^[a-z][a-z0-9_]*:[A-Za-z0-9_-]+$")


def _lector(ruta: Path, columnas: tuple[str, ...]):
    fh = ruta.open(encoding="utf-8", newline="")
    lector = csv.DictReader(line for line in fh if not line.lstrip().startswith("#"))
    if tuple(lector.fieldnames or ()) != columnas:
        fh.close()
        raise ValueError(f"{ruta}: columnas {lector.fieldnames}, se esperaban {columnas}")
    return fh, lector


def _fecha(v: str | None, donde: str) -> dt.date | None:
    v = (v or "").strip()
    if not v:
        return None
    try:
        return dt.date.fromisoformat(v)
    except ValueError as exc:
        raise ValueError(f"{donde}: fecha invalida {v!r}") from exc


@dataclass(frozen=True)
class Unidad:
    unidad: str              # referencia a geo.entidad: 'ine_ccaa:09', 'adm1:US-CA'
    qid: str                 # QID de la unidad (su P6)
    cargos: tuple[str, ...]  # QID del cargo o cargos (P39)
    rol: str
    desde: dt.date | None
    nota: str


COLUMNAS_UNIDADES = ("unidad", "qid", "cargos", "rol", "desde", "nota")


def lee_unidades(ruta: Path = CSV_UNIDADES) -> list[Unidad]:
    """`gobierno_unidades.csv`: que cargo gobierna cada unidad subnacional y desde cuando."""
    fh, lector = _lector(ruta, COLUMNAS_UNIDADES)
    out = []
    with fh:
        for n, f in enumerate(lector, start=2):
            donde = f"{ruta.name}:{n}"
            if not _RE_UNIDAD.match(f["unidad"].strip()):
                raise ValueError(f"{donde}: unidad {f['unidad']!r} no es <esquema>:<codigo>")
            cargos = tuple(c.strip() for c in f["cargos"].split("|") if c.strip())
            if not _RE_QID.match(f["qid"].strip()) or not cargos or not all(
                    _RE_QID.match(c) for c in cargos):
                raise ValueError(f"{donde}: QID de unidad o de cargo invalido")
            if f["rol"] not in ROLES:
                raise ValueError(f"{donde}: rol {f['rol']!r}")
            if not f["nota"].strip():
                raise ValueError(f"{donde}: toda unidad necesita nota")
            out.append(Unidad(f["unidad"].strip(), f["qid"].strip(), cargos, f["rol"],
                              _fecha(f["desde"], donde), f["nota"].strip()))
    for campo in ("unidad", "qid"):
        vistos = [getattr(u, campo) for u in out]
        if len(vistos) != len(set(vistos)):
            raise ValueError(f"{ruta}: {campo} repetido")
    return out


COLUMNAS_GOBIERNOS = (
    "tipo", "sujeto", "sujeto_nombre", "objeto", "objeto_nombre", "rol",
    "start_earliest", "start_latest", "end_earliest", "end_latest", "precision",
    "confianza", "nota",
)
TIPOS_EDITORIAL = ("mandato", "afiliacion", "posicion")


@dataclass(frozen=True)
class FilaGobierno:
    tipo: str
    sujeto: str              # QID de la persona (mandato, afiliacion) o del partido (posicion)
    sujeto_nombre: str
    objeto: str              # unidad ('wikidata:Q29', 'ine_ccaa:09'), QID de partido o clave
    objeto_nombre: str
    rol: str
    puntos: Puntos
    confianza: str
    nota: str

    @property
    def clave(self) -> str:
        """Identidad estable para `src_ref`: lo que la fila AFIRMA, no su linea."""
        return f"csv:{self.tipo}|{self.sujeto}|{self.objeto}|{self.rol}|{self.puntos[0]}"


def lee_gobiernos(ruta: Path = CSV_GOBIERNOS) -> list[FilaGobierno]:
    """Lee y VALIDA `hist_gobiernos.csv`. Una fila mala aborta la carga entera (mismo
    principio que `relaciones_hist.lee_catalogo`: lo que entra lleva nuestra firma)."""
    fh, lector = _lector(ruta, COLUMNAS_GOBIERNOS)
    out = []
    with fh:
        for n, f in enumerate(lector, start=2):
            donde = f"{ruta.name}:{n}"
            tipo = f["tipo"].strip()
            if tipo not in TIPOS_EDITORIAL:
                raise ValueError(f"{donde}: tipo {tipo!r}")
            sujeto, objeto, rol = f["sujeto"].strip(), f["objeto"].strip(), f["rol"].strip()
            if not _RE_QID.match(sujeto):
                raise ValueError(f"{donde}: sujeto {sujeto!r} no es un QID")
            if tipo == "mandato" and (not _RE_UNIDAD.match(objeto) or rol not in ROLES):
                raise ValueError(f"{donde}: un mandato necesita unidad <esquema>:<codigo> y rol")
            if tipo == "afiliacion" and not _RE_QID.match(objeto):
                raise ValueError(f"{donde}: el objeto de una afiliacion es el QID del partido")
            if tipo == "posicion" and objeto not in POSICIONES:
                raise ValueError(f"{donde}: posicion {objeto!r} fuera de hist.posicion_politica")
            if tipo != "mandato" and rol:
                raise ValueError(f"{donde}: rol solo en los mandatos")
            if f["confianza"] not in CONFIANZAS:
                raise ValueError(f"{donde}: confianza {f['confianza']!r}")
            if f["precision"] not in ORDEN_PREC:
                raise ValueError(f"{donde}: precision {f['precision']!r}")
            if not f["nota"].strip():
                raise ValueError(f"{donde}: toda fila editorial necesita nota (fuente o razon)")
            se, sl = _fecha(f["start_earliest"], donde), _fecha(f["start_latest"], donde)
            ee, el = _fecha(f["end_earliest"], donde), _fecha(f["end_latest"], donde)
            if se is None and el is None:
                raise ValueError(f"{donde}: una fila editorial sin fecha no se puede situar")
            for a, b in ((se, sl), (ee, el), (se, ee), (sl, el), (se, el)):
                if a and b and a > b:
                    raise ValueError(f"{donde}: fechas desordenadas ({a} > {b})")
            out.append(FilaGobierno(tipo, sujeto, f["sujeto_nombre"].strip(), objeto,
                                    f["objeto_nombre"].strip(), rol,
                                    (se, sl, ee, el, f["precision"]), f["confianza"],
                                    f["nota"].strip()))
    claves = [x.clave for x in out]
    if len(claves) != len(set(claves)):
        raise ValueError(f"{ruta}: filas duplicadas")
    return out


COLUMNAS_PARTIDOS = ("qid", "sigla", "jurisdiccion", "nota")


@dataclass(frozen=True)
class Casamiento:
    qid: str
    sigla: str
    jurisdiccion: str | None
    nota: str


def lee_partidos(ruta: Path = CSV_PARTIDOS) -> list[Casamiento]:
    """`hist_partidos.csv`: que partido de Wikidata ES que `elections.partido` (sigla +
    jurisdiccion, vacia = la de siempre de España). Uno a uno en los dos sentidos."""
    fh, lector = _lector(ruta, COLUMNAS_PARTIDOS)
    out = []
    with fh:
        for n, f in enumerate(lector, start=2):
            donde = f"{ruta.name}:{n}"
            if not _RE_QID.match(f["qid"].strip()) or not f["sigla"].strip():
                raise ValueError(f"{donde}: QID o sigla invalidos")
            if not f["nota"].strip():
                raise ValueError(f"{donde}: todo casamiento necesita nota")
            out.append(Casamiento(f["qid"].strip(), f["sigla"].strip(),
                                  f["jurisdiccion"].strip() or None, f["nota"].strip()))
    for clave in (lambda c: c.qid, lambda c: (c.sigla, c.jurisdiccion)):
        vistos = [clave(c) for c in out]
        if len(vistos) != len(set(vistos)):
            raise ValueError(f"{ruta}: casamiento repetido (QID o sigla+jurisdiccion)")
    return out
