"""Piezas puras del cargador de OpenHistoricalMap: identidad, fechas y ensamblado de geometrias.

POR QUE ESTAN AQUI Y NO EN `scripts/`. Vivian dentro de `scripts/load_ohm_countries.py`,
que la CI no prueba (`pytest -q` corre sobre `ingest/tests`). El bug que produjo una
Francia de 2.131 km2 en 1697 estaba justo ahi y nadie lo vio porque no habia test que
pudiera verlo. Todo lo que decide QUE geometria entra en la BD vive ahora en este modulo
importable; el script se queda con la parte que habla con la BD.

EL BUG QUE ESTE MODULO EXISTE PARA EVITAR. `polygonize()` descarta en silencio los anillos
que no cierran y devuelve solo los que si cierran. Una relacion de OHM cuyo contorno
continental esta partido en dos tramos abiertos, pero que ademas lleva 48 islotes bien
cerrados, salia de `polygonize()` como un multipoligono perfectamente valido... de 48
islotes. La guarda `if not polis` solo veia el caso de CERO poligonos. Por eso la Francia
de 1697 media 2.131 km2 en vez de ~540.000: no falto la geometria, sobro la confianza.

La regla nueva: si algun tramo `outer` no cierra, la relacion NO se carga. Media linde es
peor que ninguna, porque ninguna se ve en la cobertura y media se cree.

LA IDENTIDAD TAMBIEN SE DECIDE AQUI (migracion 111). Que relaciones son la misma entidad
(`clave_de_relacion`) y como se escribe una referencia como texto (`ref`, `parsea_ref`):
`wikidata:Q123` u `ohm_relation:4567`, el mismo par (esquema, codigo) que guardan
`hist.entity_code` y `geo.entidad_codigo`.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from shapely import STRtree, make_valid, set_precision, wkb
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import linemerge, polygonize_full, unary_union

from .fechas import Fecha, ultimo_dia

# ── Identificadores ───────────────────────────────────────────────────────────
# La identidad de una entidad de OHM vive SOLO en las tablas de codigos, como par
# (esquema, codigo): ('wikidata', 'Q123') o ('ohm_relation', '4567'), con el numero pelado.
# Donde haga falta escribirla como texto (`hist.polity.note`, `hist.territory.note`,
# `hist.territory_shape.src_ref`) va como `<esquema>:<codigo>`. Antes habia cuatro grafias
# (`OHM/Q123`, `OHM/ohm:4567`, `ohm:relation/4567`, `ohm:relation:4567`) y la web tenia que
# adivinar cual tocaba en cada sitio.

ESQUEMA_WIKIDATA = "wikidata"
ESQUEMA_OHM = "ohm_relation"

_QID = r"Q[1-9]\d*"
_RE_QID = re.compile(_QID)
_ID = r"[1-9]\d*"

# Grafia canonica y las viejas, cada una con su esquema. Ninguna acepta un numero pelado:
# `4567` no dice de que sistema es.
_RE_REFS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(rf"wikidata:({_QID})"), ESQUEMA_WIKIDATA),
    (re.compile(rf"ohm_relation:({_ID})"), ESQUEMA_OHM),
    (re.compile(rf"OHM/({_QID})"), ESQUEMA_WIKIDATA),
    (re.compile(rf"OHM/ohm:({_ID})"), ESQUEMA_OHM),
    (re.compile(rf"ohm:relation[/:]({_ID})"), ESQUEMA_OHM),
    (re.compile(rf"ohm:({_ID})"), ESQUEMA_OHM),
    (re.compile(rf"({_QID})"), ESQUEMA_WIKIDATA),
)


def clave_de_relacion(rel: dict) -> tuple[str, str]:
    """Identidad del grupo al que pertenece una relacion: su QID, o la propia relacion.

    EL QID SE VALIDA. Una relacion de OHM llevaba `wikidata=none exists`; el cargador lo
    tomo por QID y fundio en UNA entidad cuatro relaciones que no tenian nada que ver (la
    polity `OHM/none exists`). Un tag que no es un QID se trata como si no estuviera:
    la relacion es su propia entidad, que es lo prudente — fusionar luego es facil,
    separar lo fundido no.
    """
    qid = (rel.get("tags", {}).get("wikidata") or "").strip()
    if _RE_QID.fullmatch(qid):
        return ESQUEMA_WIKIDATA, qid
    return ESQUEMA_OHM, str(rel["id"])


def ref(esquema: str, codigo: str) -> str:
    """El par (esquema, codigo) como texto: `wikidata:Q123`, `ohm_relation:4567`."""
    return f"{esquema}:{codigo}"


def ref_de_relacion(rel: dict) -> str:
    """El `src_ref` de una linde: la relacion de OHM de la que sale."""
    return ref(ESQUEMA_OHM, str(rel["id"]))


def parsea_ref(texto: str | None) -> tuple[str, str] | None:
    """Lee una referencia en la grafia canonica o en cualquiera de las viejas.

    Devuelve (esquema, codigo) o None si el texto no es una referencia (texto libre,
    `OHM/none exists`, un numero sin esquema).
    """
    if not isinstance(texto, str):
        return None
    t = texto.strip()
    for patron, esquema in _RE_REFS:
        m = patron.fullmatch(t)
        if m:
            return esquema, m.group(1)
    return None


# ── Fechas ────────────────────────────────────────────────────────────────────
# OHM escribe `start_date`/`end_date` como YYYY, YYYY-MM o YYYY-MM-DD, con signo, y
# matiza con `start_date:edtf`/`end_date:edtf` (aproximadas, inciertas, rangos). Cada
# valor es un INTERVALO, no un punto: «1951» es «algun dia de 1951».
#
# AÑO ASTRONOMICO. La wiki de OHM (Tags/Key/start_date) lo dice literal: «records the
# year 1 BCE as 0000, 2 BCE as -0001». `-0027` es el 28 a. C. Hay mapeadores que
# escriben el año historico (la Republica romana va de `-0509`, que guardamos como el
# 510 a. C.); el desfase es el mismo para todas las versiones de una entidad, asi que no
# abre huecos. Ver `datamaps_ingest.fechas`.
#
# FIN EXCLUSIVO. `hist.rango` es `[)`. Un final de dia (`1526-08-28`) ya es, por convenio
# de OHM, el dia en que empieza la version siguiente: se guarda tal cual. Un final de mes
# o año (`1880`) es «algun dia de 1880», y su ultimo dia posible es el 31 de diciembre:
# guardarlo como `end_latest` dejaba fuera ese dia y abria un hueco de un dia entre
# versiones (el Imperio otomano desaparecia el 1880-12-31). Para las precisiones gruesas
# `end_latest` es el dia SIGUIENTE al ultimo posible.

_RE_DIA = re.compile(r"^(-?\d{1,4})-(\d{2})-(\d{2})$")
_RE_MES = re.compile(r"^(-?\d{1,4})-(\d{2})$")
_RE_ANYO = re.compile(r"^(-?\d{1,4})$")

ORDEN_PREC = {"day": 0, "month": 1, "year": 2, "decade": 3, "century": 4, "unknown": 5}


def intervalo(valor: str | None) -> tuple[dt.date | None, dt.date | None, str]:
    """LEGADO: (primer_dia, ultimo_dia, precision) con `datetime.date`.

    No admite años < 1 (devuelve `unknown`). El cargador usa `intervalo_txt`.
    """
    iv = intervalo_txt(valor)
    if iv is None:
        return None, None, "unknown"
    a, b = iv.ini.a_date(), iv.fin.a_date()
    if a is None or b is None:
        return None, None, "unknown"
    return a, b, iv.precision


@dataclass(frozen=True)
class Intervalo:
    """Un instante incierto: el primer y el ultimo dia en que pudo ocurrir (inclusivos).

    `ini` o `fin` a None: ese lado no lo acota el valor (EDTF `/1510`, `[..-0325]`).
    """

    ini: Fecha | None
    fin: Fecha | None
    precision: str


_RE_PLANO = re.compile(r"^(-?)(\d{1,4})(?:-(\d{2}))?(?:-(\d{2}))?$")
_RE_EDTF_DIA = re.compile(r"^(-?)([0-9X]{1,4})(?:-([0-9X]{2}))?(?:-([0-9X]{2}))?$")


def _precision_por_dias(dias: int) -> str:
    if dias <= 1:
        return "day"
    if dias <= 31:
        return "month"
    if dias <= 366:
        return "year"
    if dias <= 3660:
        return "decade"
    return "century"


def _intervalo_de(signo: str, y: str, m: str | None, d: str | None) -> Intervalo | None:
    """Un valor YYYY[-MM[-DD]] (con `X` de EDTF permitidas) como intervalo."""
    neg = signo == "-"
    try:
        if "X" in y:
            # 19XX = 1900..1999. Con signo, los extremos se invierten.
            lo, hi = int(y.replace("X", "0")), int(y.replace("X", "9"))
            if neg:
                lo, hi = -hi, -lo
            return Intervalo(Fecha(lo, 1, 1), Fecha(hi, 12, 31),
                             _precision_por_dias((hi - lo + 1) * 365))
        anio = -int(y) if neg else int(y)
        if m is None or "X" in m or int(m) > 12:  # mes sin especificar o estacion EDTF
            return Intervalo(Fecha(anio, 1, 1), Fecha(anio, 12, 31), "year")
        mes = int(m)
        if d is None or "X" in d:
            return Intervalo(Fecha(anio, mes, 1), Fecha(anio, mes, ultimo_dia(anio, mes)), "month")
        f = Fecha(anio, mes, int(d))
        return Intervalo(f, f, "day")
    except ValueError:
        return None


def intervalo_txt(valor: str | None) -> Intervalo | None:
    """`start_date`/`end_date` plano: YYYY, YYYY-MM o YYYY-MM-DD, con signo; 1-4 cifras."""
    if not valor:
        return None
    m = _RE_PLANO.match(valor.strip())
    if not m:
        return None
    return _intervalo_de(m.group(1), m.group(2), m.group(3), m.group(4))


def _un_valor_edtf(txt: str) -> Intervalo | None:
    t = txt.strip()
    if not t:
        return None
    if "T" in t:  # fecha y hora: solo cuenta la fecha
        t = t.split("T", 1)[0]
    t = t.strip("~?%").lstrip("~?%")
    m = _RE_EDTF_DIA.match(t)
    if not m:
        return None
    return _intervalo_de(m.group(1), m.group(2), m.group(3), m.group(4))


def _combina(partes: list[Intervalo | None], abierto_ini: bool,
             abierto_fin: bool) -> Intervalo | None:
    buenas = [p for p in partes if p is not None]
    if not buenas:
        return None
    ini = None if abierto_ini else min(p.ini for p in buenas)
    fin = None if abierto_fin else max(p.fin for p in buenas)
    if ini is not None and fin is not None:
        prec = _precision_por_dias(fin.ordinal() - ini.ordinal() + 1)
        prec = max([prec, *(p.precision for p in buenas)], key=lambda p: ORDEN_PREC[p])
    else:
        prec = max((p.precision for p in buenas), key=lambda p: ORDEN_PREC[p])
    return Intervalo(ini, fin, prec)


def intervalo_edtf(valor: str | None) -> Intervalo | None:
    """Un valor EDTF de `start_date:edtf`/`end_date:edtf` como intervalo, o None si no se lee.

    Admite lo que aparece en OHM (medido 2026-10-11): `1500~`, `~1500`, `1500?`, `1500%`,
    `a/b`, `/b`, `a/`, `a/..`, `[a..b]`, `[..b]`, `[a..]`, `[a,b]`, `19XX`, y fechas con
    hora (`1950-01-01T00:00:00+01:00`). La aproximacion (`~`) no ensancha el intervalo:
    no inventamos cuanto de aproximada es; el valor sigue siendo «ese año».
    """
    if not valor:
        return None
    v = valor.strip()
    if v.startswith("[") and v.endswith("]") or v.startswith("{") and v.endswith("}"):
        dentro = v[1:-1]
        partes: list[Intervalo | None] = []
        abierto_ini = abierto_fin = False
        for trozo in dentro.split(","):
            trozo = trozo.strip()
            if ".." in trozo:
                a, _, b = trozo.partition("..")
                if not a.strip():
                    abierto_ini = True
                else:
                    partes.append(_un_valor_edtf(a))
                if not b.strip():
                    abierto_fin = True
                else:
                    partes.append(_un_valor_edtf(b))
            else:
                partes.append(_un_valor_edtf(trozo))
        if any(p is None for p in partes):
            return None
        return _combina(partes, abierto_ini, abierto_fin)
    if "/" in v:
        a, _, b = v.partition("/")
        a, b = a.strip(), b.strip()
        pa = None if a in ("", "..") else _un_valor_edtf(a)
        pb = None if b in ("", "..") else _un_valor_edtf(b)
        if (a not in ("", "..") and pa is None) or (b not in ("", "..") and pb is None):
            return None
        return _combina([pa, pb], a in ("", ".."), b in ("", ".."))
    return _un_valor_edtf(v)


@dataclass(frozen=True)
class Puntos:
    """Los cuatro puntos de una vigencia, en `Fecha`, con `el` YA EXCLUSIVO."""

    se: Fecha | None
    sl: Fecha | None
    ee: Fecha | None
    el: Fecha | None
    precision: str
    avisos: tuple[str, ...] = ()

    def pg(self) -> tuple[str | None, str | None, str | None, str | None]:
        return tuple(f.pg() if f is not None else None
                     for f in (self.se, self.sl, self.ee, self.el))

    @property
    def ini_ord(self) -> int | None:
        return self.se.ordinal() if self.se is not None else None

    @property
    def fin_ord(self) -> int | None:
        return self.el.ordinal() if self.el is not None else None

    @property
    def sin_fechas(self) -> bool:
        return self.se is None and self.el is None and self.ee is None and self.sl is None


def _extremo(tags: dict, clave: str, avisos: list[str]) -> Intervalo | None:
    """El intervalo de un extremo: el EDTF si se lee, completado con el plano."""
    plano_txt = tags.get(clave)
    plano = intervalo_txt(plano_txt)
    if plano_txt and plano is None:
        avisos.append(f"{clave}_ilegible")
    edtf_txt = tags.get(f"{clave}:edtf")
    if not edtf_txt:
        return plano
    edtf = intervalo_edtf(edtf_txt)
    if edtf is None:
        avisos.append(f"{clave}:edtf_ilegible")
        return plano
    ini = edtf.ini if edtf.ini is not None else (plano.ini if plano else None)
    fin = edtf.fin if edtf.fin is not None else (plano.fin if plano else None)
    if ini is None and fin is None:
        return plano
    prec = edtf.precision
    if ini is not None and fin is not None and fin < ini:
        avisos.append(f"{clave}:edtf_incoherente")
        return plano
    return Intervalo(ini, fin, prec)


def puntos(tags: dict) -> Puntos:
    """start_earliest, start_latest, end_earliest, end_latest (EXCLUSIVO), precision.

    LA PRECISION SE MIDE SOBRE LOS EXTREMOS QUE HAY. Una linde sin fecha de fin no es
    una linde sin fecha: es una que SIGUE VIGENTE (el mapa moderno se quedaba en 8 lindes
    cuando esto se medía sobre los dos extremos).
    """
    avisos: list[str] = []
    s = _extremo(tags, "start_date", avisos)
    e = _extremo(tags, "end_date", avisos)
    se = s.ini if s else None
    sl = s.fin if s else None
    ee = e.ini if e else None
    el = None
    if e is not None and e.fin is not None:
        el = e.fin if e.precision == "day" else e.fin.mas(1)
    conocidas = [i.precision for i in (s, e) if i is not None]
    prec = max(conocidas, key=lambda p: ORDEN_PREC[p]) if conocidas else "unknown"
    if any(f is not None and f.recortada for f in (se, sl, ee, el)):
        avisos.append("fecha_recortada")
    if se is not None and el is not None and se >= el:
        avisos.append("fechas_invertidas")
    return Puntos(se, sl, ee, el, prec, tuple(avisos))


def cuatro_puntos(tags: dict) -> tuple:
    """LEGADO (`load_ohm_relaciones`, `relaciones_hist`): `puntos` en `datetime.date`.

    Los extremos anteriores al año 1 salen None. `end_latest` es exclusivo, como en BD.
    """
    p = puntos(tags)
    return (*(f.a_date() if f is not None else None for f in (p.se, p.sl, p.ee, p.el)), p.precision)


def vigencia_puntos(lista: list[Puntos]) -> Puntos:
    """La existencia de una ENTIDAD = union de las vigencias de sus versiones de linde.

    UNA VERSION ABIERTA ABRE LA ENTIDAD: si alguna linde empieza y no termina, la entidad
    sigue vigente (España salia «1479 -> 1977» ignorando su linde actual, sin final).
    LA PRECISION ES LA MAS GRUESA DE LAS CONOCIDAS: una version sin fechar no degrada a
    `unknown` (lo que el mapa no pinta) una entidad fechada al dia.
    """
    if not lista:
        return Puntos(None, None, None, None, "unknown")
    se = min((p.se for p in lista if p.se is not None), default=None)
    sl = min((p.sl for p in lista if p.sl is not None), default=None)
    abierta = any(p.se is not None and p.el is None for p in lista)
    ee = None if abierta else max((p.ee for p in lista if p.ee is not None), default=None)
    el = None if abierta else max((p.el for p in lista if p.el is not None), default=None)
    conocidas = [p.precision for p in lista if p.precision != "unknown"]
    prec = max(conocidas, key=lambda p: ORDEN_PREC[p]) if conocidas else "unknown"
    return Puntos(se, sl, ee, el, prec)


def vigencia_del_grupo(tags_por_version: list[dict]) -> tuple:
    """LEGADO: `vigencia_puntos` desde tags, en `datetime.date`."""
    p = vigencia_puntos([puntos(t) for t in tags_por_version])
    if not tags_por_version:
        return None, None, None, None, "unknown"
    return (*(f.a_date() if f is not None else None for f in (p.se, p.sl, p.ee, p.el)), p.precision)


def cose_huecos_de_un_dia(versiones: list[Puntos]) -> tuple[list[Puntos], int]:
    """Cierra el hueco de UN dia entre versiones consecutivas de una misma entidad.

    Pasa cuando el mapeador escribio el final de dia como inclusivo (Imperio otomano:
    una version acaba el 1526-08-28 y la siguiente empieza el 1526-08-29): con `[)` el
    28 no lo cubre ninguna. Si ninguna version empieza en el `end_latest` de A pero otra
    empieza el dia siguiente, A pasa a acabar donde empieza esa. Huecos mayores no se
    tocan: son del dato, no del convenio. Devuelve las versiones (mismo orden) y cuantas
    se cosieron.
    """
    inicios = {p.se.ordinal() for p in versiones if p.se is not None}
    out, n = [], 0
    for p in versiones:
        if p.el is not None and p.precision != "unknown":
            fin = p.el.ordinal()
            if fin not in inicios and (fin + 1) in inicios:
                out.append(Puntos(p.se, p.sl, p.ee, p.el.mas(1), p.precision,
                                  (*p.avisos, "cosido_1_dia")))
                n += 1
                continue
        out.append(p)
    return out, n


# ── Geometria ─────────────────────────────────────────────────────────────────

#: Una linde que mide menos de esta fraccion de la mediana de su propia entidad, en
#: medio de dos versiones mucho mayores, es lo que quedo de una que no cerro.
UMBRAL_PLAUSIBLE = 0.2
#: Las dos vecinas deben medir al menos esto veces mas para considerarla un «bache».
FACTOR_BACHE = 5.0

#: Rejilla a la que se ajustan las coordenadas antes de unir tramos (~1 cm).
PRECISION_REJILLA = 1e-7
#: Distancia maxima (grados, ~1,1 km) a la que se cosen dos extremos sueltos con un
#: segmento recto. Medido sobre la descarga del 2026-10-11 (4.191 relaciones): con 1e-5,
#: 1e-4 o 1e-3 no se recupera NINGUNA (los huecos reales son de 0,009-0,08 grados: el
#: Reino de Polonia, Bohemia, el Sacro Imperio de 1003, Finlandia 1917); con 1e-2 se
#: recuperan 9 sin tocar las que tienen huecos de verdad (0,2-6,5 grados). A escala de
#: pais un segmento de un kilometro no se ve; media frontera si.
TOL_PUENTE = 1e-2

_ROLES_EXTERIOR = ("outer", "")
_ROLES = ("outer", "inner", "")


@dataclass(frozen=True)
class Resultado:
    """Lo que sale de ensamblar una relacion. `geom_hex=None` significa rechazo."""

    geom_hex: str | None
    tramos: int = 0
    abiertos: int = 0
    motivo: str = ""
    hueco_max: float | None = None
    puentes: int = 0
    roles_corregidos: int = 0
    ways_faltan: int = 0
    #: Extremos (lon, lat) de los tramos del contorno que siguen abiertos tras coser: por
    #: donde habria que cerrarla. Solo en los rechazos por contorno abierto.
    extremos: tuple[tuple[float, float], ...] = ()

    @property
    def ok(self) -> bool:
        return self.geom_hex is not None


def _lineas(rel: dict, ways: dict, roles: tuple[str, ...]) -> tuple[list[LineString], int]:
    """Los tramos de la relacion con esos roles, y cuantos ways faltan en `ways`.

    `ways` puede traer listas de tuplas (los tests) o arrays de numpy (el cargador). De
    ahi el `is None` explicito: `if g` sobre un array de numpy lanza ValueError.
    """
    out, faltan = [], 0
    for m in rel.get("members", []):
        if m.get("type") != "way" or (m.get("role") or "") not in roles:
            continue
        g = ways.get(m["ref"])
        if g is None:
            faltan += 1
            continue
        if len(g) > 1:
            out.append(LineString(g))
    return out, faltan


def _partes(geom) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, MultiLineString):
        return list(geom.geoms)
    if isinstance(geom, LineString):
        return [geom]
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, LineString)]


def _funde(lineas: list[LineString]):
    """Une los tramos en el menor numero de lineas posible, en la rejilla comun.

    `set_precision` ajusta los extremos que casi coinciden (dos ways que se tocan con
    1e-9 de diferencia no son dos tramos sueltos). `linemerge` no admite una LineString
    suelta, y una relacion de un solo way cerrado es el caso mas comun.
    """
    if not lineas:
        return None
    unido = unary_union([set_precision(x, PRECISION_REJILLA) for x in lineas])
    if len(_partes(unido)) <= 1:
        return unido
    return linemerge(unido)


def _empareja(abiertos: list[LineString],
              tol: float | None) -> tuple[list[LineString], float | None]:
    """Segmentos que cosen extremos sueltos, por pares mas cercanos (voraz), y el hueco mayor.

    Con `tol=None` empareja todos y solo mide: el hueco mayor es la tolerancia que habria
    hecho falta para cerrar la relacion entera (va al informe).
    """
    ext = []
    for i, ln in enumerate(abiertos):
        c = ln.coords
        ext.append((i, Point(c[0])))
        ext.append((i, Point(c[-1])))
    pares = []
    for a in range(len(ext)):
        for b in range(a + 1, len(ext)):
            pares.append((ext[a][1].distance(ext[b][1]), a, b))
    pares.sort()
    usados: set[int] = set()
    segs, mayor = [], None
    for dist, a, b in pares:
        if a in usados or b in usados:
            continue
        if tol is not None and dist > tol:
            continue
        usados.update((a, b))
        mayor = dist if mayor is None else max(mayor, dist)
        if dist > 0:
            segs.append(LineString([ext[a][1], ext[b][1]]))
    return segs, mayor


def _cierra(lineas: list[LineString],
            tol: float) -> tuple[list[LineString], int, int, float | None]:
    """(partes, abiertas, puentes, hueco_max) tras fundir y coser huecos <= tol."""
    unido = _funde(lineas)
    partes = _partes(unido)
    abiertas = [p for p in partes if not p.is_ring]
    if not abiertas:
        return partes, 0, 0, None
    _, hueco = _empareja(abiertas, None)
    segs, _ = _empareja(abiertas, tol)
    if not segs:
        return partes, len(abiertas), 0, hueco
    partes2 = _partes(_funde([*partes, *segs]))
    abiertas2 = [p for p in partes2 if not p.is_ring]
    return partes2, len(abiertas2), len(segs), hueco


def extremos_abiertos(partes: list[LineString]) -> tuple[tuple[float, float], ...]:
    """Los dos extremos de cada tramo que no cierra, en orden y sin repetir."""
    out: list[tuple[float, float]] = []
    for p in partes:
        if p.is_ring:
            continue
        for c in (p.coords[0], p.coords[-1]):
            xy = (float(c[0]), float(c[1]))
            if xy not in out:
                out.append(xy)
    return tuple(out)


def extension_de_ways(rel: dict, ways: dict) -> tuple[float, float, float, float] | None:
    """(minx, miny, maxx, maxy) de los ways de la relacion, cierren o no. None sin ways."""
    cajas = []
    for m in rel.get("members", []):
        if m.get("type") != "way":
            continue
        g = ways.get(m["ref"])
        if g is None or len(g) == 0:
            continue
        a = np.asarray(g, dtype="f8")
        cajas.append((*a.min(axis=0)[:2], *a.max(axis=0)[:2]))
    if not cajas:
        return None
    c = np.asarray(cajas)
    return (float(c[:, 0].min()), float(c[:, 1].min()), float(c[:, 2].max()),
            float(c[:, 3].max()))


def _poligonos(anillos: list[LineString]) -> list[Polygon]:
    out = []
    for r in anillos:
        try:
            p = Polygon(r)
        except Exception:  # anillo degenerado
            continue
        if not p.is_valid:
            p = make_valid(p)
            out.extend(g for g in getattr(p, "geoms", [p])
                       if isinstance(g, Polygon) and not g.is_empty)
        elif not p.is_empty and p.area > 0:
            out.append(p)
    return out


def _par_impar(exteriores: list[Polygon], interiores: list[Polygon]) -> tuple[object, int]:
    """Construye el multipoligono por PROFUNDIDAD DE ANIDAMIENTO, no por rol.

    Profundidad par = contorno, impar = hueco. Asi un way sin rol (73 relaciones en OHM) o
    un hueco mal etiquetado se colocan donde estan. Devuelve la geometria y cuantos
    anillos contradicen su rol declarado.
    """
    todos = [(p, "e") for p in exteriores] + [(p, "i") for p in interiores]
    todos.sort(key=lambda t: -t[0].area)
    arbol = STRtree([t[0] for t in todos])
    prof = []
    for i, (p, _) in enumerate(todos):
        rp = p.representative_point()
        n = 0
        for j in arbol.query(p, predicate="within"):
            j = int(j)
            if j != i and todos[j][0].area > p.area and todos[j][0].contains(rp):
                n += 1
        prof.append(n)
    contradicen = sum(
        1 for (p, rol), d in zip(todos, prof, strict=True)
        if (rol == "e" and d % 2 == 1) or (rol == "i" and d % 2 == 0)
    )
    impares = [j for j in range(len(todos)) if prof[j] % 2]
    if not impares:  # el caso comun: islas sin huecos
        return unary_union([t[0] for t in todos]), contradicen
    arbol_h = STRtree([todos[j][0] for j in impares])
    piezas = []
    for i, (p, _) in enumerate(todos):
        if prof[i] % 2:
            continue
        huecos = [todos[impares[int(k)]][0] for k in arbol_h.query(p, predicate="contains")
                  if prof[impares[int(k)]] == prof[i] + 1]
        piezas.append(p.difference(unary_union(huecos)) if huecos else p)
    return unary_union(piezas) if piezas else None, contradicen


def _caras_si_cerrada(lineas: list[LineString]):
    """La union de las caras de la red de tramos, solo si la red esta TODA cerrada."""
    try:
        red = unary_union([set_precision(x, PRECISION_REJILLA) for x in lineas])
        caras, cortes, colgando, invalidos = polygonize_full(red)
    except Exception:
        return None
    if not caras.geoms or colgando.geoms or cortes.geoms or invalidos.geoms:
        return None
    return unary_union(list(caras.geoms))


def _con_huecos(geom, dentro: list[LineString], tramos: int, puentes: int,
                hueco: float | None, corregidos: int) -> Resultado:
    if dentro:
        try:
            huecos = _poligonos([p for p in _partes(_funde(dentro)) if p.is_ring])
            if huecos:
                geom = geom.difference(unary_union(huecos))
        except Exception:
            pass
    if geom is None or geom.is_empty:
        return Resultado(None, tramos=tramos, motivo="vacia tras restar huecos")
    if not geom.is_valid:
        geom = make_valid(geom)
    return Resultado(wkb.dumps(geom, hex=True, srid=4326), tramos=tramos, hueco_max=hueco,
                     puentes=puentes, roles_corregidos=corregidos)


def miembros_relacion(rel: dict) -> list[int]:
    """Las relaciones miembro (rol vacio, `subarea` u `outer`) de una relacion sin ways."""
    return [m["ref"] for m in rel.get("members", [])
            if m.get("type") == "relation" and (m.get("role") or "") in ("", "subarea", "outer")]


def tiene_ways(rel: dict) -> bool:
    return any(m.get("type") == "way" for m in rel.get("members", []))


def ensambla_compuesta(rel: dict, geoms: dict[int, str | None]) -> Resultado:
    """Una linde SIN ways propios hecha de relaciones miembro (Sacro Imperio, Imperio
    austriaco, Estados Confederados): la union de sus miembros.

    Solo si TODOS los miembros se ensamblaron: con uno que falte, la union seria media
    linde. `geoms` va de id de relacion a su `geom_hex` (None si se rechazo).
    """
    ids = miembros_relacion(rel)
    if not ids:
        return Resultado(None, motivo="sin ways outer")
    faltan = [i for i in ids if not geoms.get(i)]
    if faltan:
        return Resultado(None, tramos=len(ids),
                         motivo=f"compuesta: {len(faltan)} de {len(ids)} relaciones miembro "
                                "sin linde")
    try:
        geom = unary_union([wkb.loads(bytes.fromhex(geoms[i])) for i in ids])
    except Exception as exc:
        return Resultado(None, tramos=len(ids),
                         motivo=f"union de miembros fallo: {type(exc).__name__}")
    if not geom.is_valid:
        geom = make_valid(geom)
    if geom.is_empty:
        return Resultado(None, tramos=len(ids), motivo="compuesta vacia")
    return Resultado(wkb.dumps(geom, hex=True, srid=4326), tramos=len(ids))


def ensambla(rel: dict, ways: dict, *, tolerancia_puente: float = TOL_PUENTE) -> Resultado:
    """Monta el multipoligono de una relacion a partir de sus ways.

    EL BUG QUE ESTA FUNCION EXISTE PARA EVITAR: `polygonize()` descarta en silencio los
    anillos que no cierran (Francia 1697 entro midiendo 2.131 km2: solo sus islotes).
    Regla: si algun tramo del CONTORNO (rol `outer` o vacio) sigue abierto despues de
    ajustar a la rejilla y coser huecos <= `tolerancia_puente`, la relacion NO se carga.
    Media linde es peor que ninguna. Un hueco (`inner`) que no cierra solo se ignora.

    Los anillos se colocan por anidamiento (par = contorno, impar = hueco), no por rol.
    """
    fuera, faltan_e = _lineas(rel, ways, _ROLES_EXTERIOR)
    dentro, faltan_i = _lineas(rel, ways, ("inner",))
    faltan = faltan_e + faltan_i
    if faltan:
        return Resultado(None, motivo=f"faltan {faltan} ways en la descarga", ways_faltan=faltan)
    if not fuera:
        return Resultado(None, motivo="sin ways outer")

    try:
        partes, abiertas, puentes, hueco = _cierra(fuera, tolerancia_puente)
    except Exception as exc:  # geometria de entrada corrupta
        return Resultado(None, motivo=f"linemerge fallo: {type(exc).__name__}")
    corregidos = 0
    if abiertas and dentro:
        # ¿Lo cierra un way etiquetado `inner` por error? Se prueba con todos juntos.
        try:
            p2, ab2, pu2, _ = _cierra([*fuera, *dentro], tolerancia_puente)
        except Exception:
            p2, ab2, pu2 = partes, abiertas, puentes
        if ab2 == 0:
            partes, abiertas, puentes, dentro = p2, 0, pu2, []
            corregidos += 1
    if not partes:
        return Resultado(None, motivo="contorno vacio")
    if abiertas:
        # RED CERRADA CON CRUCES. `linemerge` no une a traves de un nodo donde se juntan
        # tres o mas tramos (la frontera interior que OHM comparte entre dos versiones del
        # Imperio ruso): quedan «abiertos» tramos que en realidad cierran. Si al nodar la
        # red no queda NINGUN tramo colgando (`dangles`) ni cortado (`cuts`), todo esta
        # cerrado y las caras de `polygonize` son el territorio.
        geom_red = _caras_si_cerrada(fuera)
        if geom_red is not None:
            return _con_huecos(geom_red, dentro, len(partes), puentes, hueco, corregidos)
        return Resultado(
            None, tramos=len(partes), abiertos=abiertas, hueco_max=hueco, puentes=puentes,
            motivo=f"{abiertas} de {len(partes)} tramos outer no cierran",
            extremos=extremos_abiertos(partes),
        )

    exteriores = _poligonos([p for p in partes if p.is_ring])
    interiores: list[Polygon] = []
    if dentro:
        try:
            interiores = _poligonos([p for p in _partes(_funde(dentro)) if p.is_ring])
        except Exception:
            interiores = []
    if not exteriores:
        return Resultado(None, tramos=len(partes), motivo="ningun poligono")
    try:
        geom, contradicen = _par_impar(exteriores, interiores)
    except Exception as exc:
        return Resultado(None, tramos=len(partes),
                         motivo=f"anidamiento fallo: {type(exc).__name__}")
    if geom is None or geom.is_empty:
        return Resultado(None, tramos=len(partes), motivo="vacia tras restar huecos")
    if not geom.is_valid:
        geom = make_valid(geom)
    return Resultado(
        wkb.dumps(geom, hex=True, srid=4326), tramos=len(partes), hueco_max=hueco,
        puentes=puentes, roles_corregidos=corregidos + contradicen,
    )


def plausible(area: float | None, mediana: float | None) -> bool:
    """¿Es creible que esta linde mida `area` sabiendo que su entidad mide `mediana`?"""
    if area is None or area <= 0:
        return False
    if not mediana or mediana <= 0:
        return True
    return area >= UMBRAL_PLAUSIBLE * mediana


def inverosimiles(areas: list[float]) -> set[int]:
    """Indices (en orden temporal) de las versiones que son un «bache» imposible.

    Sustituye a la regla del 20 % de la mediana aplicada a ciegas, que se llevaba por
    delante versiones legitimas de paises que encogen. Solo cae una version que NO es la
    primera ni la ultima, mide menos del 20 % de la mediana de su entidad, y cuyas dos
    vecinas miden al menos `FACTOR_BACHE` veces mas: un pais no encoge al 20 % y recupera
    su tamaño entre dos versiones consecutivas.
    """
    n = len(areas)
    if n < 3:
        return set()
    orden = sorted(a for a in areas if a and a > 0)
    if not orden:
        return set()
    mitad = len(orden) // 2
    mediana = orden[mitad] if len(orden) % 2 else (orden[mitad - 1] + orden[mitad]) / 2
    out = set()
    for i in range(1, n - 1):
        a = areas[i] or 0.0
        if plausible(a, mediana):
            continue
        umbral = FACTOR_BACHE * max(a, 1e-12)
        if (areas[i - 1] or 0) >= umbral and (areas[i + 1] or 0) >= umbral:
            out.add(i)
    return out


# ── Agrupacion de versiones en entidades ─────────────────────────────────────
# Con QID, el QID manda (y dos QID distintos NUNCA se funden). Sin QID (431 de 4.191
# relaciones en 2026-10), cada relacion era su propia entidad: el Imperio del Japon eran
# 15 y Ayutthaya 20. Una version sin QID se une a otra si, Y SOLO SI:
#   - comparten el `name` normalizado (no `name:en`: «Kingdom of France» casa con dos
#     QID distintos, el de 987-1791 y el de 1659-1792),
#   - sus vigencias se tocan o solapan con un hueco <= 1 año,
#   - y sus geometrias se solapan (IoU > 0,3).
# Un falso negativo deja dos entidades que deberian ser una (como antes); una fusion
# erronea mezcla dos paises. Por eso, si un componente sin QID toca DOS QID, no se une a
# ninguno.

HUECO_MAX_DIAS = 366
IOU_MIN = 0.3

_RE_PARENTESIS_FECHA = re.compile(r"\s*\([^)]*\d[^)]*\)\s*$")


def normaliza_nombre(nombre: str | None) -> str:
    """Pliega un nombre: sin acentos, minusculas, sin puntuacion ni «(1947-1952)» final."""
    if not nombre:
        return ""
    t = _RE_PARENTESIS_FECHA.sub("", nombre.strip())
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c)).casefold()
    t = re.sub(r"[^\w]+", " ", t)
    return " ".join(t.split())


def nombre_de_version(tags: dict) -> str:
    return normaliza_nombre(tags.get("name") or tags.get("name:en"))


def qid_de(rel: dict) -> str | None:
    esquema, codigo = clave_de_relacion(rel)
    return codigo if esquema == ESQUEMA_WIKIDATA else None


@dataclass
class Version:
    """Lo que la agrupacion necesita saber de una relacion."""

    rel_id: int
    qid: str | None
    nombre: str
    ini: int | None  # ordinal del primer dia posible
    fin: int | None  # ordinal exclusivo del final; None = sigue vigente o desconocido
    con_fecha: bool
    geom: object | None = None  # shapely, simplificada; None si no se pudo ensamblar


def _contiguas(a: Version, b: Version, hueco: int) -> bool:
    if not (a.con_fecha and b.con_fecha):
        return False
    inf = float("inf")
    a_ini = a.ini if a.ini is not None else -inf
    b_ini = b.ini if b.ini is not None else -inf
    a_fin = a.fin if a.fin is not None else inf
    b_fin = b.fin if b.fin is not None else inf
    separacion = max(b_ini - a_fin, a_ini - b_fin)
    return separacion <= hueco


def iou(a, b) -> float:
    if a is None or b is None or a.is_empty or b.is_empty:
        return 0.0
    if not a.intersects(b):
        return 0.0
    try:
        inter = a.intersection(b).area
    except Exception:
        inter = make_valid(a).intersection(make_valid(b)).area
    union = a.area + b.area - inter
    return inter / union if union > 0 else 0.0


@dataclass
class Agrupacion:
    grupos: dict[tuple[str, str], list[int]]
    uniones: list[tuple[int, int, float]]  # (version sin QID, version con la que casa, IoU)
    ambiguos: list[tuple[list[int], list[str]]]  # (componente, QID que toca)


def agrupa(versiones: list[Version], *, hueco_dias: int = HUECO_MAX_DIAS,
           iou_min: float = IOU_MIN) -> Agrupacion:
    """Reparte las versiones en entidades. Ver el comentario de la seccion."""
    por_id = {v.rel_id: v for v in versiones}
    padre = {v.rel_id: v.rel_id for v in versiones if v.qid is None}

    def raiz(x: int) -> int:
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    por_nombre: dict[str, list[Version]] = defaultdict(list)
    for v in versiones:
        if v.nombre:
            por_nombre[v.nombre].append(v)

    uniones: list[tuple[int, int, float]] = []
    toca_qid: dict[int, set[str]] = defaultdict(set)  # version sin QID -> QIDs con que casa
    for v in versiones:
        if v.qid is not None or not v.nombre or v.geom is None:
            continue
        for u in por_nombre[v.nombre]:
            if u.rel_id == v.rel_id or u.geom is None:
                continue
            if not _contiguas(v, u, hueco_dias):
                continue
            x = iou(v.geom, u.geom)
            if x <= iou_min:
                continue
            uniones.append((v.rel_id, u.rel_id, round(x, 3)))
            if u.qid is None:
                ra, rb = raiz(v.rel_id), raiz(u.rel_id)
                if ra != rb:
                    padre[max(ra, rb)] = min(ra, rb)
            else:
                toca_qid[v.rel_id].add(u.qid)

    componentes: dict[int, list[int]] = defaultdict(list)
    for rid in padre:
        componentes[raiz(rid)].append(rid)

    grupos: dict[tuple[str, str], list[int]] = defaultdict(list)
    for v in versiones:
        if v.qid is not None:
            grupos[(ESQUEMA_WIKIDATA, v.qid)].append(v.rel_id)
    ambiguos = []
    for miembros in componentes.values():
        qids = sorted({q for m in miembros for q in toca_qid.get(m, ())})
        if len(qids) == 1:
            grupos[(ESQUEMA_WIKIDATA, qids[0])].extend(miembros)
        else:
            if len(qids) > 1:
                ambiguos.append((sorted(miembros), qids))
            grupos[(ESQUEMA_OHM, str(min(miembros)))].extend(miembros)
    for k in grupos:
        grupos[k].sort(key=lambda r: (por_id[r].ini if por_id[r].ini is not None else -10**9, r))
    return Agrupacion(dict(grupos), uniones, ambiguos)


def sugerencias_cronologia(grupos: dict[tuple[str, str], list[int]],
                           cronologias: list[dict]) -> dict[str, int]:
    """Cuanto fundirian ademas las relaciones `type=chronology` de OHM. SOLO SE MIDE.

    Una cronologia agrupa versiones que el mapeador considera la misma entidad. No se
    aplica (la decision aprobada es nombre + fechas + solape), pero se cuenta para que
    se pueda decidir: `fusiones_seguras` son las que no juntan dos QID distintos.
    """
    grupo_de = {r: k for k, rs in grupos.items() for r in rs}
    seguras = con_qids = 0
    for c in cronologias:
        claves = {grupo_de[m["ref"]] for m in c.get("members", [])
                  if m.get("type") == "relation" and m.get("ref") in grupo_de}
        if len(claves) < 2:
            continue
        qids = {k for k in claves if k[0] == ESQUEMA_WIKIDATA}
        if len(qids) <= 1:
            seguras += len(claves) - 1
        else:
            con_qids += len(claves) - 1
    return {"cronologias": len(cronologias), "fusiones_seguras": seguras,
            "fusiones_entre_qids": con_qids}


# ── Tipo de entidad ───────────────────────────────────────────────────────────
# Solo se clasifican las entidades que NO son estados (decision del usuario: se
# clasifican y se dibujan igual; el tipo es informativo). Y solo sobre polities que
# siguen en 'state': colonia/protectorado los pone `load_wikidata_relaciones` y no se pisan.

#: Clase P31 de Wikidata -> polity_kind. Comprobadas contra WDQS el 2026-10-11.
KIND_P31 = {
    "Q465299": "culture",        # archaeological culture
    "Q188686": "occupation",     # military occupation
    "Q2577883": "occupation",    # occupied territory
    "Q8731159": "occupation",    # occupation zone
    "Q2889084": "occupation",    # Military Administration (regimen militar en zona ocupada)
    "Q20203616": "reservation",  # Indian reservation
    "Q155239": "reservation",    # Indian reservation of Canada
    "Q5398059": "reservation",   # Indian reservation of the United States
    "Q734818": "condominium",    # condominium (soberania compartida)
    "Q15239622": "disputed_territory",  # disputed territory
}
KIND_BORDER_TYPE = {"occupation": "occupation", "culture": "culture", "condominium": "condominium"}
KIND_PLACE = {"condominium": "condominium"}
_KIND_NOMBRE = (
    ("culture", re.compile(r"\bcultur|文化|kultur", re.I)),
    ("occupation", re.compile(
        r"\boccupation\b|\boccupied\b|military administration|militärverwaltung|besatzung|"
        r"occupation zone|占領|ocupaci[oó]n|occupazione", re.I)),
    ("reservation", re.compile(r"\breservation\b|\brancheria\b", re.I)),
    ("condominium", re.compile(r"\bcondominium\b", re.I)),
    ("disputed_territory", re.compile(r"\bdisputed\b|neutral ground|joint .* claim", re.I)),
)
KINDS_NO_ESTADO = frozenset({"culture", "occupation", "reservation", "condominium",
                             "disputed_territory"})


def clasifica_kind(tags_por_version: list[dict], p31: set[str] | None = None) -> str | None:
    """El polity_kind no-estado de una entidad, o None si es (o puede ser) un estado.

    Orden: P31 de Wikidata > `border_type` > `place` > nombre. Vale con que lo diga UNA
    de sus versiones (la mas reciente manda si dicen cosas distintas).
    """
    for q in sorted(p31 or ()):
        if q in KIND_P31:
            return KIND_P31[q]
    for tags in reversed(tags_por_version):
        k = KIND_BORDER_TYPE.get((tags.get("border_type") or "").strip().lower())
        if k:
            return k
    for tags in reversed(tags_por_version):
        k = KIND_PLACE.get((tags.get("place") or "").strip().lower())
        if k:
            return k
    for tags in reversed(tags_por_version):
        texto = f"{tags.get('name', '')} | {tags.get('name:en', '')}"
        for kind, patron in _KIND_NOMBRE:
            if patron.search(texto):
                return kind
    return None


# ── Nombres ───────────────────────────────────────────────────────────────────

_RE_LANG = re.compile(r"^[a-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*$")
_KIND_CLAVE = {
    "name": "common", "official_name": "official", "int_name": "official",
    "alt_name": "alternative", "old_name": "old", "short_name": "short",
}


@dataclass
class Nombre:
    nombre: str
    lang: str | None
    kind: str
    primario: bool
    ini: Fecha | None
    fin: Fecha | None


def _nombres_de_tags(tags: dict):
    for k, v in tags.items():
        base, _, lang = k.partition(":")
        kind = _KIND_CLAVE.get(base)
        if kind is None or not isinstance(v, str):
            continue
        if lang and not _RE_LANG.match(lang):
            continue  # name:etymology, name:prefix… no son idiomas
        if base == "int_name" and lang:
            continue
        valores = v.split(";") if base in ("alt_name", "old_name", "short_name") else [v]
        for val in valores:
            val = val.strip()
            if val:
                yield val, (lang or None), kind


def nombres(versiones: list[tuple[dict, Puntos]]) -> list[Nombre]:
    """Los nombres de una entidad, deduplicados por (nombre, idioma, tipo).

    Cada nombre vale la UNION de las versiones que lo llevan (la URSS meteria ~60
    idiomas x 18 versiones). Una version abierta deja el nombre abierto. Primario: el
    `name` sin idioma.
    """
    acc: dict[tuple, list[Puntos]] = defaultdict(list)
    for tags, p in versiones:
        for val, lang, kind in _nombres_de_tags(tags):
            acc[(val, lang, kind)].append(p)
    out = []
    for (val, lang, kind), ps in acc.items():
        fechadas = [p for p in ps if not p.sin_fechas]
        ini = min((p.se for p in fechadas if p.se is not None), default=None)
        abierta = any(p.el is None for p in fechadas)
        fin = None if abierta else max((p.el for p in fechadas if p.el is not None), default=None)
        out.append(Nombre(val, lang, kind, kind == "common" and lang is None, ini, fin))
    return sorted(out, key=lambda n: (not n.primario, n.lang or "", n.kind, n.nombre))
