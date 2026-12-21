"""`hist-reparto`: datos por pais ACTUAL -> polities historicas, por area (143) o proxy (149).

Maddison (y el Banco Mundial, el FMI, la ONU...) publica sus cifras por pais con las
fronteras de HOY aunque el dato sea del año 1500: «poblacion de ESP en 1500 = 6,8 M»
es la gente que vivia en lo que hoy es España. En el mapa historico de 1500 ese
territorio lo ocupan la Corona de Castilla y Aragon («España» en OHM), Navarra y un
pico del Reino de Portugal; colgar los 6,8 M de la polity «España» es mentir un poco,
y no darle nada a Navarra es mentir otro poco. Este modulo reparte cada valor entre
las polities que ocupan ese pais ese año, en proporcion al area que cada una tiene
dentro (o a otra serie, el PROXY), y publica el resultado como una serie APARTE
(`referencia=epoca`, `calculo='repartido'`) que nunca se confunde con la observada.

Pasos, todos idempotentes:

  1. `refresca_pais`: area de tierra de cada pais actual (CGAZ). Denominador.
  2. `refresca_areas` + `refresca_solapes`: cuanto de cada linde historica cae dentro
     de cada pais actual, y cuanto comparten dos lindes que pueden coexistir. Es una
     CACHE POR LINDE (la geometria no depende del año): solo se mide lo que falta, y
     `hist-ohm-sync`, al reemplazar lindes, la invalida en cascada.
  2b. `refresca_pieza` + `refresca_areas_pieza` (149): para un proxy con dato por PIEZA
     subnacional (la poblacion de Eurostat por provincia), el area de cada pieza y de
     cada linde dentro de cada pieza. Misma cache por linde.
  3. `pesos_area`: por año, las lindes que el mapa pinta (`hist.lindes_en`), el area
     EXCLUSIVA de cada una dentro de cada pais (el solape va a la mas pequeña) y de ahi
     los pesos `hist.reparto_peso` (metodo `area`).
  3b. `pesos_proxy_bd` (149): por año y pais, los destinos con dato del proxy (el
     BLOQUE) se reparten la parte del pais que suman por area en proporcion a la masa
     del proxy (`pesos_proxy`); el resto conserva su peso de area. Metodo `proxy`,
     columna `proxy` = la clave del CSV de proxies.
  4. `materializa`: valor de la polity = Σ valor(pais) × peso, en SQL, con los pesos
     efectivos de la serie (`hist.reparto_peso_de(<su proxy>)`) y su procedencia
     (`indicadores.observacion_reparto`: cobertura, origenes y proxy).
  4b. Los COCIENTES (fase 2): el per capita no se reparte, se divide PIB repartido entre
     poblacion repartida sobre los paises con los dos datos, comprobando el factor.

Todo va en UNA transaccion salvo la medicion de areas, que con `commit=True` confirma
por lotes (es una cache cara de rehacer: si algo revienta despues, lo medido se queda).
`dry_run` lo hace todo y deshace; `commit=False` no confirma nada ni deshace (para
pruebas que envuelven la llamada en su propia transaccion). `metodo` (`todos`, `area`,
`proxy`) elige los pasos: ver `repartir`.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Json

from . import ops, pipeline

FUENTE_CGAZ = "geoboundaries_cgaz"
CATALOGOS = Path(__file__).resolve().parent.parent / "catalogs"
CSV_SERIES = CATALOGOS / "hist_reparto_series.csv"
CSV_PROXIES = CATALOGOS / "hist_reparto_proxies.csv"
DATASET_POR_DEFECTO = "ggdc_mpd"
AGENTE = "hist-reparto"
VERSION = "hist_reparto-1"

# Por debajo de esto (km2) un trozo de linde dentro de un pais es ruido de digitalizacion:
# dos lindes dibujadas por separado nunca casan al metro en la costa o en la frontera.
AREA_MIN_KM2 = 0.01
# Las intersecciones se hacen en el plano (lon/lat) y el area en el elipsoide. Un lado
# largo (el paralelo 49 entre Canada y EE. UU., las rectas del Sahara) es una recta en
# el plano pero una geodesica en `::geography`, que se curva hacia el polo: la linde que
# corta ese lado en trozos y el pais que lo tiene entero miden cosas distintas, y la
# suma de los pesos de Canada en 1863 llegaba a 1,008. Densificar cada geometria a
# 0,1 grados antes de medir hace que plano y elipsoide describan el mismo poligono.
SEGMENTO_GRADOS = 0.1
LOTE_AREAS = 200
LOTE_SOLAPES = 200
DECIMALES_PESO = 6
# Σ peso_origen por (año, origen) es <= 1 por construccion; el redondeo a 6 decimales
# puede pasarlo por muy poco. Solo por encima de esta tolerancia se normaliza el grupo.
TOLERANCIA_SUMA = 1e-4
ATRIBUCION_REPARTO = (" · lindes: OpenHistoricalMap contributors (CC0-1.0)"
                      " · tierra actual: geoBoundaries CGAZ (CC-BY 4.0)")
FORMULA = "Σ valor(país actual) × peso(país → polity)"
FORMULA_COCIENTE = ("factor × Σ num(país) × peso_num(país → polity) / "
                    "Σ den(país) × peso_den(país → polity), sobre los países con los dos datos")
# Error relativo admitido entre factor × num / den de cada pais y el per capita que
# publica la fuente: comprueba que `factor` lleva bien las unidades.
TOLERANCIA_COCIENTE = 1e-6


class SinMigracionError(RuntimeError):
    """Falta la migracion 143 (hist.reparto_peso, hist.lindes_en), la 149 o la 160
    (hist.v_shape_base: el reparto solo mide lindes de la interpretacion por defecto)."""


class RepartoError(RuntimeError):
    """El dataset pedido no se puede repartir (no existe, no hay filas en el CSV...)."""


@dataclass
class Informe:
    c: Counter = field(default_factory=Counter)
    # serie_externa -> año -> (origenes con dato, Σ peso_origen medio, polities con valor)
    anios: dict[str, dict[int, tuple[int, float, int]]] = field(default_factory=dict)
    # (año, origen, Σ antes de normalizar)
    corregidos: list[tuple[int, int, float]] = field(default_factory=list)
    # nombre de la polity (o codigo) -> años en que su linde se pinta sin geo.entidad
    sin_entidad: Counter = field(default_factory=Counter)
    comprobaciones: dict[str, Any] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    errores: list[str] = field(default_factory=list)


# ── El catalogo de series a repartir ─────────────────────────────────────────

# Metodo de una fila de `hist_reparto_series.csv`. `area` y `proxy` reparten una
# magnitud EXTENSIVA; `cociente` no reparte nada: divide dos filas repartidas (fase 2,
# el per capita).
METODOS_FILA = ("area", "proxy", "cociente")
# `nivel` de un proxy: `destino` = la serie tiene dato por la polity misma; un nivel de
# PIEZAS = la serie tiene dato por pieza subnacional con geometria (hist.reparto_pieza).
NIVEL_DESTINO = "destino"
# Piezas que se saben medir: el nivel, de donde sale su geometria (clave `pieza`) y el
# unico pais actual al que pertenecen. Añadir un nivel = una entrada aqui.
NIVELES_PIEZA: dict[str, tuple[str, str]] = {
    "provincia": ("SELECT codigo_ine::text AS pieza, geom FROM geo.provincia "
                  "WHERE deleted_at IS NULL", "ESP"),
}
ATRIBUCION_PIEZAS = {
    "provincia": " · piezas: provincias (es-atlas, derivado de IGN CNIG, CC-BY 4.0)",
}


@dataclass(frozen=True)
class FilaReparto:
    """Una fila de `catalogs/hist_reparto_series.csv`: que serie repartir y como llamarla.

    Solo magnitudes EXTENSIVAS (poblacion, PIB total) se reparten (`metodo` `area` o
    `proxy`): se reparten sumando. Una intensiva (per capita, tasa) no se reparte: el
    per capita de la polity es el COCIENTE de dos extensivas repartidas (`metodo =
    cociente`, `cociente = num/den`, `factor` lleva las unidades), fase 2.
    """

    source_id: str
    indicador: str
    dimensiones_origen: str
    serie_externa: str
    nombre: str
    notes: str = ""
    metodo: str = "area"
    proxy_serie: str = ""
    cociente: str = ""
    factor: float | None = None

    @property
    def dims_origen(self) -> dict[str, str]:
        return dict(p.split("=", 1) for p in self.dimensiones_origen.split(";") if p.strip())

    @property
    def dimensiones_destino(self) -> str:
        """Las del origen + `referencia=epoca`: la misma magnitud, otra referencia."""
        return ";".join(p for p in (self.dimensiones_origen.strip(";"), "referencia=epoca") if p)

    @property
    def operandos(self) -> tuple[str, str] | None:
        """(numerador, denominador) de un cociente; None si no lo es o esta mal escrito."""
        partes = [p.strip() for p in self.cociente.split("/")]
        return (partes[0], partes[1]) if len(partes) == 2 and all(partes) else None


def lee_series(ruta: Path = CSV_SERIES) -> list[FilaReparto]:
    with ruta.open(newline="", encoding="utf-8") as f:
        filas = []
        for r in csv.DictReader(f):
            if not (r.get("source_id") or "").strip():
                continue
            factor = (r.get("factor") or "").strip()
            try:
                factor_f = float(factor) if factor else None
            except ValueError as exc:
                raise RepartoError(f"{ruta.name}: factor no numerico {factor!r}") from exc
            filas.append(FilaReparto(
                source_id=r["source_id"].strip(), indicador=r["indicador"].strip(),
                dimensiones_origen=r["dimensiones_origen"].strip(),
                serie_externa=r["serie_externa"].strip(), nombre=r["nombre"].strip(),
                notes=(r.get("notes") or "").strip(),
                metodo=(r.get("metodo") or "").strip() or "area",
                proxy_serie=(r.get("proxy_serie") or "").strip(),
                cociente=(r.get("cociente") or "").strip(), factor=factor_f))
    vistas = Counter((f.source_id, f.serie_externa) for f in filas)
    dup = [k for k, n in vistas.items() if n > 1]
    if dup:
        raise RepartoError(f"{ruta.name}: serie_externa repetida {dup}")
    return filas


# ── El catalogo de proxies ────────────────────────────────────────────────────

def parse_periodo(regla: str) -> tuple[str, int]:
    """`cercano:N` (el mismo año o el mas cercano a N años como mucho) o `fijo:AAAA`."""
    tipo, _, n = (regla or "").strip().partition(":")
    try:
        valor = int(n)
    except ValueError:
        valor = None
    if tipo == "cercano" and valor is not None and valor >= 0:
        return ("cercano", valor)
    if tipo == "fijo" and valor is not None and valor != 0:
        return ("fijo", valor)
    raise ValueError(f"periodo {regla!r}: se espera cercano:N (N >= 0) o fijo:AAAA")


@dataclass(frozen=True)
class Proxy:
    """Una fila de `catalogs/hist_reparto_proxies.csv`: la serie con que se prorratea.

    La celda (`source_id`, `indicador`, `dimensiones`) es la serie; `nivel` dice de que
    cuelga el dato (`destino` = de la polity; `provincia`... = de piezas con geometria,
    ver NIVELES_PIEZA); `paises` (ISO-3 separados por `;`) acota los paises actuales
    cuyo dato se reparte con el; `periodo` que año del proxy se usa (`parse_periodo`).
    `rotulo` es lo que ensena la ficha: «≈ repartido por <rotulo>».
    """

    clave: str
    rotulo: str
    source_id: str
    indicador: str
    dimensiones: str
    nivel: str
    paises: tuple[str, ...]
    periodo: str
    notes: str = ""

    @property
    def dims(self) -> dict[str, str]:
        return dict(p.split("=", 1) for p in self.dimensiones.split(";") if p.strip())

    @property
    def de_piezas(self) -> bool:
        return self.nivel != NIVEL_DESTINO

    @property
    def regla(self) -> tuple[str, int]:
        return parse_periodo(self.periodo)

    def resumen(self) -> dict[str, str]:
        """Lo que va a `observacion_reparto.proxy`."""
        return {"clave": self.clave, "rotulo": self.rotulo, "periodo": self.periodo,
                "source_id": self.source_id}


def lee_proxies(ruta: Path = CSV_PROXIES) -> dict[str, Proxy]:
    out: dict[str, Proxy] = {}
    if not ruta.exists():
        return out
    with ruta.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            clave = (r.get("clave") or "").strip()
            if not clave:
                continue
            if clave in out:
                raise RepartoError(f"{ruta.name}: clave repetida {clave!r}")
            out[clave] = Proxy(
                clave=clave, rotulo=(r.get("rotulo") or "").strip(),
                source_id=(r.get("source_id") or "").strip(),
                indicador=(r.get("indicador") or "").strip(),
                dimensiones=(r.get("dimensiones") or "").strip(),
                nivel=(r.get("nivel") or "").strip(),
                paises=tuple(p.strip().upper() for p in (r.get("paises") or "").split(";")
                             if p.strip()),
                periodo=(r.get("periodo") or "").strip(),
                notes=(r.get("notes") or "").strip())
    return out


def _clave_dims(d: Mapping[str, str]) -> str:
    return ";".join(f"{k}={d[k]}" for k in sorted(d))


def valida_estructura(filas: list[FilaReparto],
                      proxies: Mapping[str, Proxy]) -> tuple[list[str], list[str]]:
    """Lo que se comprueba sin mas catalogos: metodos, claves, cocientes y periodos.

    `repartir` lo exige antes de tocar la BD; `valida_catalogo` lo amplia con el
    catalogo de series y el de fuentes (licencias).
    """
    errores: list[str] = []
    avisos: list[str] = []
    vistas: dict[str, FilaReparto] = {}
    for f in filas:
        nombre = f"{f.serie_externa}"
        if f.metodo not in METODOS_FILA:
            errores.append(f"{nombre}: metodo {f.metodo!r} desconocido ({'|'.join(METODOS_FILA)})")
        if f.metodo == "proxy":
            if not f.proxy_serie:
                errores.append(f"{nombre}: metodo proxy sin proxy_serie")
            elif f.proxy_serie not in proxies:
                errores.append(f"{nombre}: proxy_serie {f.proxy_serie!r} no esta en "
                               f"{CSV_PROXIES.name}")
        elif f.proxy_serie:
            errores.append(f"{nombre}: proxy_serie solo vale con metodo proxy")
        if f.metodo == "cociente":
            ops_ = f.operandos
            if ops_ is None:
                errores.append(f"{nombre}: cociente {f.cociente!r} no es numerador/denominador")
            else:
                for op in ops_:
                    previa = vistas.get(op)
                    if previa is None:
                        errores.append(f"{nombre}: el operando {op!r} no es una fila ANTERIOR "
                                       f"del CSV (orden topologico)")
                    elif previa.metodo == "cociente":
                        errores.append(f"{nombre}: el operando {op!r} es a su vez un cociente")
                    elif previa.source_id != f.source_id:
                        errores.append(f"{nombre}: el operando {op!r} es de otra fuente "
                                       f"({previa.source_id})")
                if ops_[0] == ops_[1]:
                    errores.append(f"{nombre}: numerador y denominador son la misma fila")
                num, den = (vistas.get(op) for op in ops_)
                if num and den and (num.metodo, num.proxy_serie) != (den.metodo, den.proxy_serie):
                    avisos.append(f"{nombre}: numerador y denominador se reparten distinto "
                                  f"({num.metodo} {num.proxy_serie or ''} / {den.metodo} "
                                  f"{den.proxy_serie or ''}): el cociente mezcla supuestos")
            if f.factor is None or not f.factor > 0:
                errores.append(f"{nombre}: un cociente necesita factor > 0")
            if f.dims_origen.get("normalizacion") == "total":
                errores.append(f"{nombre}: un cociente no es extensivo (normalizacion=total)")
        else:
            if f.cociente or f.factor is not None:
                errores.append(f"{nombre}: cociente y factor solo valen con metodo cociente")
            if f.dims_origen.get("normalizacion") != "total":
                errores.append(f"{nombre}: solo se reparten extensivas (normalizacion=total)")
        if "referencia" in f.dims_origen:
            errores.append(f"{nombre}: el origen no puede declarar referencia")
        vistas[f.serie_externa] = f
    usados = {f.proxy_serie for f in filas if f.metodo == "proxy"}
    for clave, p in sorted(proxies.items()):
        donde = f"proxy {clave}"
        if not p.rotulo:
            errores.append(f"{donde}: sin rotulo (es lo que ensena la ficha)")
        if not (p.source_id and p.indicador):
            errores.append(f"{donde}: sin source_id o indicador")
        if p.dims.get("normalizacion") != "total":
            errores.append(f"{donde}: el proxy tiene que ser extensivo (normalizacion=total)")
        try:
            parse_periodo(p.periodo)
        except ValueError as exc:
            errores.append(f"{donde}: {exc}")
        if p.nivel != NIVEL_DESTINO:
            if p.nivel not in NIVELES_PIEZA:
                errores.append(f"{donde}: nivel {p.nivel!r} desconocido "
                               f"({NIVEL_DESTINO}|{'|'.join(NIVELES_PIEZA)})")
            elif p.paises != (NIVELES_PIEZA[p.nivel][1],):
                errores.append(f"{donde}: las piezas {p.nivel} solo cubren "
                               f"{NIVELES_PIEZA[p.nivel][1]} (paises={';'.join(p.paises)})")
        if clave not in usados:
            avisos.append(f"{donde}: ninguna fila de {CSV_SERIES.name} lo usa")
    return errores, avisos


def valida_catalogo(ruta_series: Path = CSV_SERIES, ruta_proxies: Path = CSV_PROXIES, *,
                    ruta_catalogo: Path | None = None,
                    ruta_fuentes: Path | None = None) -> tuple[list[str], list[str]]:
    """`valida_estructura` + que cada celda exista en `series_catalog.csv` y que la
    licencia de la fuente del proxy permita derivar (`series-validate`).

    Un proxy cuya fuente no es `derivable=true` es un ERROR (el dato repartido es una
    obra derivada del proxy); uno `copyleft=true` es un AVISO: la serie repartida se
    marcara copyleft (flags 078).
    """
    from .catalog import load_source_catalog

    try:
        filas = lee_series(ruta_series)
        proxies = lee_proxies(ruta_proxies)
    except RepartoError as exc:
        return [str(exc)], []
    errores, avisos = valida_estructura(filas, proxies)
    celdas = {(r.source_id, r.indicador, r.clave_dimensiones)
              for r in pipeline.load_series_catalog(ruta_catalogo)}
    fuentes = {r.source_id: r for r in load_source_catalog(ruta_fuentes)}
    for f in filas:
        if (f.source_id, f.indicador, _clave_dims(f.dims_origen)) not in celdas:
            errores.append(f"{f.serie_externa}: la celda origen ({f.source_id}, {f.indicador}, "
                           f"{f.dimensiones_origen}) no esta en series_catalog.csv")
    for clave, p in sorted(proxies.items()):
        donde = f"proxy {clave}"
        if (p.source_id, p.indicador, _clave_dims(p.dims)) not in celdas:
            errores.append(f"{donde}: la celda ({p.source_id}, {p.indicador}, {p.dimensiones}) "
                           f"no esta en series_catalog.csv")
        fuente = fuentes.get(p.source_id)
        if fuente is None:
            errores.append(f"{donde}: la fuente {p.source_id!r} no esta en "
                           f"phase1_spain_sources.csv")
            continue
        if fuente.derivable is not True:
            errores.append(f"{donde}: la licencia de {p.source_id} no permite derivar "
                           f"(derivable={fuente.derivable})")
        if fuente.copyleft is True:
            avisos.append(f"{donde}: {p.source_id} es copyleft; la serie repartida se marcara "
                          f"copyleft")
    return errores, avisos


def derivacion_de(fila: FilaReparto, metodos: Iterable[str] = ("area",),
                  proxy: Proxy | None = None) -> dict:
    """Lo que va a `fuente_serie.derivacion` (rama `repartido` del CHECK de la 143).

    Con proxy, `metodos` es ["proxy", "area"] (los destinos sin proxy y los paises
    fuera de su alcance siguen por area), `pesos` nombra la funcion con su clave y
    `proxy` describe la serie con que se prorrateo.
    """
    d: dict[str, Any] = {
        "operacion": "reparto",
        "metodos": list(metodos),
        "origen": {"source_id": fila.source_id, "indicador": fila.indicador,
                   "dimensiones": fila.dims_origen},
        "formula": FORMULA,
        "pesos": "hist.v_reparto_peso",
    }
    if proxy is not None:
        d["metodos"] = ["proxy", "area"]
        d["pesos"] = f"hist.reparto_peso_de('{proxy.clave}')"
        d["proxy"] = {"clave": proxy.clave, "rotulo": proxy.rotulo,
                      "source_id": proxy.source_id, "indicador": proxy.indicador,
                      "dimensiones": proxy.dims, "nivel": proxy.nivel,
                      "paises": list(proxy.paises), "periodo": proxy.periodo}
    return d


@dataclass
class SerieRepartida:
    """Lo minimo que `pipeline._upsert_serie` lee de una serie (protocolo `Serie`).

    `datos` va vacio: las observaciones no pasan por Python, se escriben con un
    INSERT ... SELECT. `calculo` y `derivacion` los lee `_upsert_serie` con getattr.
    """

    cod: str
    nombre: str
    unidad: str
    derivacion: dict
    nivel: str = "pais"
    codigo_ine: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    datos: list[Any] = field(default_factory=list)
    calculo: str = "repartido"
    # Flags 078 efectivos (origen + proxy, `combina_flags`); None = los de
    # series_licencias.csv, como cualquier serie (hereda de la fuente).
    licencias: dict[str, bool] | None = None


# ── Exclusividad y pesos (puro, sin BD) ──────────────────────────────────────

def areas_exclusivas(areas: Mapping[tuple[str, int], float],
                     solapes: Iterable[tuple[str, str, int, float]],
                     coexisten: Collection[str]) -> dict[tuple[str, int], float]:
    """Area de cada (linde, pais) que no comparte con otra linde MAS PEQUEÑA ese año.

    OHM dibuja a la vez el imperio y sus partes (Tawantinsuyu y sus suyos, España y
    Napoles). Si cada linde se quedara con todo su area, la suma por pais pasaria de 1
    (Italia 1500 daba 1,018) y un mismo habitante contaria dos veces. Regla: el solape
    es de la linde mas pequeña (la mas concreta sabe mas de ese sitio) y la grande lo
    pierde. «Mas pequeña» = menos area total en todos los paises; empate, el shape_id.

    `areas` debe traer TODOS los paises de cada linde (el tamaño se calcula de ahi).
    Solo cuentan los solapes entre lindes de `coexisten`. Con tres lindes que se
    solapan en el mismo sitio la grande pierde ese trozo dos veces: se acota en 0 y la
    suma por pais sigue siendo <= area del pais (es la union menos el triple solape).
    """
    tamano: dict[str, float] = defaultdict(float)
    for (s, _p), km2 in areas.items():
        tamano[s] += km2
    excl = {k: v for k, v in areas.items() if k[0] in coexisten}
    for a, b, pais, km2 in solapes:
        if km2 <= 0 or a not in coexisten or b not in coexisten:
            continue
        grande = b if (tamano[a], a) < (tamano[b], b) else a
        if (grande, pais) in excl:
            excl[(grande, pais)] -= km2
    return {k: max(0.0, v) for k, v in excl.items()}


@dataclass(frozen=True)
class Peso:
    origen: int          # geo.entidad del pais actual
    destino: int         # geo.entidad de la polity
    area_km2: float      # area exclusiva de la polity dentro del pais
    peso_origen: float   # fraccion del pais que va a la polity
    peso_destino: float  # fraccion de la polity que cae en el pais
    solape_km2: float    # area que la polity cede a lindes mas pequeñas en ese pais
    n_lindes: int        # lindes de la polity que caen en el pais


@dataclass
class ResultadoPesos:
    pesos: list[Peso] = field(default_factory=list)
    sin_entidad: set[str] = field(default_factory=set)   # lindes sin geo.entidad
    corregidos: list[tuple[int, float]] = field(default_factory=list)  # (origen, Σ)
    nulos: int = 0       # pares con area pero peso_origen 0 al redondear
    sin_pais: int = 0    # pares cuyo pais no esta en reparto_pais


def _trunca(x: float, decimales: int) -> float:
    f = 10 ** decimales
    return math.floor(x * f) / f


def pesos_de(excl: Mapping[tuple[str, int], float],
             brutas: Mapping[tuple[str, int], float],
             destino_de: Mapping[str, int | None],
             area_pais: Mapping[int, float],
             *, decimales: int = DECIMALES_PESO,
             tolerancia: float = TOLERANCIA_SUMA,
             area_min: float = AREA_MIN_KM2) -> ResultadoPesos:
    """Pesos de un año a partir de las areas exclusivas de sus lindes.

    Se agrupa por polity (`destino_de[shape]`): una polity puede pintarse con varias
    lindes el mismo año. Una linde sin entidad se cuenta y se salta (no hay de que
    colgar el dato); su area sigue restando a las lindes mayores, como en el mapa.

    `peso_origen` = area exclusiva / area del pais (lo que multiplica el valor).
    `peso_destino` = area exclusiva / area exclusiva TOTAL de la polity: la fraccion
    de lo que el mapa le atribuye que cae en ese pais. Sumado sobre los origenes con
    dato da la cobertura del valor repartido (1 = todo su territorio tiene fuente).
    """
    r = ResultadoPesos()
    grupo: dict[tuple[int, int], list[float]] = defaultdict(lambda: [0.0, 0.0, 0])
    for (shape, pais), km2 in excl.items():
        destino = destino_de.get(shape)
        if destino is None:
            r.sin_entidad.add(shape)
            continue
        g = grupo[(destino, pais)]
        g[0] += km2
        g[1] += brutas.get((shape, pais), km2)
        g[2] += 1
    total_destino: dict[int, float] = defaultdict(float)
    for (destino, _pais), (km2, _b, _n) in grupo.items():
        total_destino[destino] += km2

    por_origen: dict[int, list[Peso]] = defaultdict(list)
    for (destino, pais), (km2, bruta, n) in sorted(grupo.items()):
        if km2 < area_min:
            continue
        if pais not in area_pais or area_pais[pais] <= 0:
            r.sin_pais += 1
            continue
        po = round(min(1.0, km2 / area_pais[pais]), decimales)
        if po <= 0:
            r.nulos += 1
            continue
        pd = round(min(1.0, km2 / total_destino[destino]), decimales)
        por_origen[pais].append(Peso(pais, destino, round(km2, 3), po, pd,
                                     round(max(0.0, bruta - km2), 3), n))
    for pais, lista in sorted(por_origen.items()):
        suma = sum(p.peso_origen for p in lista)
        if suma > 1 + tolerancia:
            # No deberia pasar (ver areas_exclusivas): si pasa, se reparte el pais entero
            # en proporcion y se anota. Truncar (no redondear) garantiza Σ <= 1.
            r.corregidos.append((pais, suma))
            lista = [Peso(p.origen, p.destino, p.area_km2,
                          _trunca(p.peso_origen / suma, decimales), p.peso_destino,
                          p.solape_km2, p.n_lindes) for p in lista]
        r.pesos.extend(lista)
    return r


# ── Pesos por proxy (puro, sin BD) ───────────────────────────────────────────

# Una pieza sin dato del proxy se rellena con la densidad media de las que si lo tienen
# en ese pais; si las que tienen dato no cubren al menos esta fraccion de su area, el
# proxy no sabe lo bastante de ese pais ese año y se queda por area.
COBERTURA_MIN_PIEZAS = 0.5
FLAGS_Y = ("redistribuible", "derivable", "comercial")


def elige_periodo(regla: tuple[str, int], anios_con_dato: Collection[int],
                  anio: int) -> int | None:
    """El año del proxy que se usa para repartir `anio` (None = no hay ninguno valido).

    `fijo:AAAA` usa siempre AAAA (si tiene dato). `cercano:N`: el mismo año o el mas
    cercano a como mucho N años; en empate, el ANTERIOR (lo que ya se sabia ese año).
    """
    tipo, n = regla
    if tipo == "fijo":
        return n if n in anios_con_dato else None
    candidatos = [a for a in anios_con_dato if abs(a - anio) <= n]
    return min(candidatos, key=lambda a: (abs(a - anio), a)) if candidatos else None


def masas_proxy(valores: Mapping[Any, float],
                fracciones: Mapping[tuple[int, int], Mapping[Any, float]],
                ) -> dict[tuple[int, int], float]:
    """Masa del proxy de cada (origen, destino): Σ fraccion(unidad) × valor(unidad).

    `unidad` es el destino mismo (proxy de nivel `destino`: fraccion = peso_destino,
    la parte de la polity que cae en el pais) o una pieza (fraccion = area de la pieza
    dentro de la polity / area de la pieza, escalada por la exclusividad). Un par con
    alguna unidad de fraccion > 0 SIN valor no tiene masa conocida y no se devuelve;
    un par sin unidades tiene masa 0.
    """
    out: dict[tuple[int, int], float] = {}
    for par, fr in fracciones.items():
        if any(f > 0 and u not in valores for u, f in fr.items()):
            continue
        out[par] = sum(f * valores[u] for u, f in fr.items() if f > 0)
    return out


# Como se rellena una pieza sin dato; consta en la procedencia (`relleno`).
RELLENO_PIEZAS = "densidad_media"


def completa_piezas(valores: Mapping[str, float], areas: Mapping[str, float], *,
                    minimo: float = COBERTURA_MIN_PIEZAS,
                    ) -> tuple[dict[str, float] | None, list[str]]:
    """Valores de TODAS las piezas de un pais: las que no tienen dato, a densidad media.

    Devuelve (valores, codigos de las piezas rellenadas, ordenados), o (None, []) si las
    piezas con dato cubren menos de `minimo` del area del pais (entonces no se usa el
    proxy). Las rellenadas se declaran en la procedencia de los pesos y valores que
    dependen de ellas (`piezas_rellenadas`).
    """
    total = sum(areas.values())
    con = {k: v for k, v in valores.items() if k in areas}
    area_con = sum(areas[k] for k in con)
    if total <= 0 or area_con / total < minimo or area_con <= 0:
        return None, []
    densidad = sum(con.values()) / area_con
    faltan = sorted(k for k in areas if k not in con)
    return {**con, **{k: densidad * areas[k] for k in faltan}}, faltan


def declara_relleno(det: dict, fraccion: Mapping[str, float],
                    rellenadas: Collection[str], bloque: Collection[str]) -> dict:
    """Añade a los `detalles` de un peso proxy las piezas rellenadas de las que depende.

    `piezas_rellenadas`: las que entran en la masa de ESE destino (fraccion > 0): su
    valor lleva una estimacion. `piezas_rellenadas_bloque`: las de cualquier destino del
    bloque (mueven el total con que se divide). `relleno` dice como se estimaron.
    """
    propias = sorted(k for k in rellenadas if fraccion.get(k, 0) > 0)
    out = dict(det)
    if propias:
        out["piezas_rellenadas"] = propias
    if bloque:
        out["piezas_rellenadas_bloque"] = sorted(bloque)
    if propias or bloque:
        out["relleno"] = RELLENO_PIEZAS
    return out


@dataclass
class ResultadoProxy:
    # (peso con metodo proxy, detalles) por cada destino del bloque
    filas: list[tuple[Peso, dict]] = field(default_factory=list)
    origenes_con_proxy: int = 0
    origenes_sin_bloque: int = 0    # menos de 2 destinos con masa: se quedan por area
    negativos: list[int] = field(default_factory=list)  # origenes con un proxy < 0
    corregidos: list[tuple[int, float]] = field(default_factory=list)


def pesos_proxy(pesos_area: Iterable[Peso], masas: Mapping[tuple[int, int], float], *,
                anio_proxy: int | None = None, decimales: int = DECIMALES_PESO,
                tolerancia: float = TOLERANCIA_SUMA) -> ResultadoProxy:
    """Pesos proxy de un año a partir de los de area y de la masa del proxy por destino.

    Por origen o: D = sus destinos por area, S = Σ peso_area; P = los de D con masa
    conocida y >= 0, S_P = Σ_{P} peso_area. Para d en P:

        peso(o, d) = S_P × masa(o, d) / Σ_{P} masa

    Es decir: el proxy decide como se reparte el BLOQUE que cubre, y el bloque pesa lo
    mismo que por area (el resto del pais sin agente sigue sin repartirse, y los
    destinos sin proxy conservan su peso de area: los rellena hist.reparto_peso_de).
    Con |P| < 2 o Σ masa = 0 el resultado seria el de area y no se escribe nada. Un
    proxy negativo invalida el origen entero (se queda por area). `peso_destino` es el
    de area: la cobertura de un valor es territorial, no depende del metodo.
    """
    r = ResultadoProxy()
    por_origen: dict[int, list[Peso]] = defaultdict(list)
    for p in pesos_area:
        por_origen[p.origen].append(p)
    for o, lista in sorted(por_origen.items()):
        con = [(p, masas[(o, p.destino)]) for p in lista if (o, p.destino) in masas]
        if any(m < 0 for _p, m in con):
            r.negativos.append(o)
            continue
        total = sum(m for _p, m in con)
        if len(con) < 2 or total <= 0:
            r.origenes_sin_bloque += 1
            continue
        s_o = sum(p.peso_origen for p in lista)
        s_p = sum(p.peso_origen for p, _m in con)
        nuevos = [(p, m, round(s_p * m / total, decimales)) for p, m in con]
        suma = sum(w for _p, _m, w in nuevos) + (s_o - s_p)
        if suma > 1 + tolerancia:
            r.corregidos.append((o, suma))
            nuevos = [(p, m, _trunca(s_p * m / total, decimales)) for p, m in con]
        r.origenes_con_proxy += 1
        for p, m, w in nuevos:
            r.filas.append((
                Peso(o, p.destino, p.area_km2, min(1.0, w), p.peso_destino, p.solape_km2,
                     p.n_lindes),
                {"bloque": round(s_p / s_o, decimales) if s_o > 0 else None,
                 "masa": round(m, 3), "masa_bloque": round(total, 3),
                 "peso_area": p.peso_origen, "anio_proxy": anio_proxy}))
    return r


def combina_flags(*partes: Mapping[str, bool | None]) -> dict[str, bool]:
    """Licencia efectiva de un dato que sale de varias series (origen, proxy...).

    `redistribuible`, `derivable` y `comercial`: Y de todas; `copyleft`: O de todas.
    Lo que no consta (None) CIERRA: cuenta como no permitido y como copyleft, la
    lectura restrictiva (en `fuente_serie` un NULL significaria «hereda de la fuente»
    y la fuente de una repartida es la del origen, que podria ser mas abierta).
    """
    out = {f: all(p.get(f) is True for p in partes) for f in FLAGS_Y}
    out["copyleft"] = any(p.get("copyleft") is not False for p in partes)
    return out


def cociente_de(num: Mapping[int, float], den: Mapping[int, float],
                w_num: Mapping[int, float], w_den: Mapping[int, float],
                factor: float) -> float | None:
    """El per capita de una polity (fase 2): factor × Σ num·w_num / Σ den·w_den.

    Solo cuentan los origenes con LOS DOS datos (y peso en alguno de los dos): un pais
    con poblacion pero sin PIB no puede bajar el per capita. None si el denominador es 0.
    """
    comunes = [o for o in num if o in den and (o in w_num or o in w_den)]
    d = sum(den[o] * w_den.get(o, 0.0) for o in comunes)
    if d <= 0:
        return None
    return factor * sum(num[o] * w_num.get(o, 0.0) for o in comunes) / d


def comprueba_factor(pares: Iterable[tuple[float, float, float]], factor: float,
                     tolerancia: float = TOLERANCIA_COCIENTE) -> tuple[int, int, float]:
    """(pares, malos, error relativo maximo) de factor × num / den frente al cociente
    observado. Un factor equivocado (PIB en millones y no en miles) sale en todos."""
    n = malos = 0
    peor = 0.0
    for vn, vd, obs in pares:
        if not vd or not obs:
            continue
        n += 1
        err = abs(factor * vn / vd - obs) / abs(obs)
        peor = max(peor, err)
        malos += err > tolerancia
    return n, malos, peor


# ── BD: comprobaciones y utilidades ──────────────────────────────────────────

def _comprueba_migracion(cur) -> None:
    cur.execute("SELECT to_regclass('hist.reparto_peso'), to_regproc('hist.lindes_en'), "
                "to_regproc('hist.reparto_peso_de'), to_regclass('hist.v_shape_base')")
    a, b, c, v = cur.fetchone()
    if a is None or b is None:
        raise SinMigracionError(
            "falta la migracion 143_referencia_territorial_reparto (hist.reparto_peso y "
            "hist.lindes_en): aplicala antes de hist-reparto")
    if c is None:
        raise SinMigracionError(
            "falta la migracion 149_reparto_proxy (hist.reparto_peso_de y la columna proxy "
            "de hist.reparto_peso): aplicala antes de hist-reparto")
    if v is None:
        raise SinMigracionError(
            "falta la migracion 160_fronteras_historicas_fuentes (hist.v_shape_base): aplicala "
            "antes de hist-reparto")


def _work_mem(cur) -> None:
    # SET LOCAL muere con cada COMMIT: se repite tras cada lote confirmado.
    cur.execute("SET LOCAL work_mem = '128MB'")


def _confirma(conn, cur, confirma: bool) -> None:
    if confirma:
        conn.commit()
        _work_mem(cur)


def _cgaz_temporal(cur) -> None:
    """Las fronteras actuales ya validas, una vez, en una tabla temporal con indice.

    `ST_MakeValid` sobre un pais de 10.000 vertices, repetido por cada linde que lo
    toca (65.000 cruces), era el grueso del coste. La tabla es de sesion (no ON COMMIT
    DROP) porque la medicion confirma por lotes y la necesita entre lotes.
    """
    cur.execute("DROP TABLE IF EXISTS pg_temp._reparto_cgaz")
    cur.execute("CREATE TEMP TABLE _reparto_cgaz (pais bigint PRIMARY KEY, "
                "geom geometry(MultiPolygon, 4326) NOT NULL)")
    cur.execute(
        """INSERT INTO _reparto_cgaz (pais, geom)
           SELECT rp.pais_entidad_id AS pais,
                  ST_Multi(ST_CollectionExtract(ST_MakeValid(cb.geom_simple), 3)) AS geom
             FROM hist.reparto_pais rp
             JOIN world.country_boundary cb
               ON cb.country_id = rp.country_id AND cb.source_id = %s""", (FUENTE_CGAZ,))
    cur.execute("CREATE INDEX ON _reparto_cgaz USING gist (geom)")
    cur.execute("ANALYZE _reparto_cgaz")


def _por_lotes(conn, cur, sql: str, lotes: list[dict], *, confirma: bool,
               progreso: Callable[[str], None], etiqueta: str) -> tuple[int, int, int]:
    """Ejecuta `sql` lote a lote; si un lote falla, lo reintenta elemento a elemento.

    El patron de `hist_ohm._llena_shape_tierra` (una geometria invalida tumba el lote
    entero), pero con SAVEPOINT en vez de ROLLBACK: asi el mismo bucle sirve cuando
    todo va en una sola transaccion (`dry_run`, `commit=False`), donde un ROLLBACK se
    llevaria por delante todo lo anterior. Con `confirma` se confirma tras cada lote.

    Cada lote es un dict de parametros cuyas listas (mismas longitudes) se parten
    elemento a elemento en el reintento. Devuelve (filas, elementos medidos, rotos).
    """
    filas = medidos = rotos = 0
    for i, params in enumerate(lotes):
        n = len(next(v for v in params.values() if isinstance(v, list)))
        try:
            cur.execute("SAVEPOINT reparto_lote")
            cur.execute(sql, params)
            filas += max(cur.rowcount, 0)
            cur.execute("RELEASE SAVEPOINT reparto_lote")
            medidos += n
        except psycopg.Error:
            cur.execute("ROLLBACK TO SAVEPOINT reparto_lote")
            cur.execute("RELEASE SAVEPOINT reparto_lote")
            for j in range(n):
                uno = {k: ([v[j]] if isinstance(v, list) else v) for k, v in params.items()}
                try:
                    cur.execute("SAVEPOINT reparto_uno")
                    cur.execute(sql, uno)
                    filas += max(cur.rowcount, 0)
                    cur.execute("RELEASE SAVEPOINT reparto_uno")
                    medidos += 1
                except psycopg.Error:
                    cur.execute("ROLLBACK TO SAVEPOINT reparto_uno")
                    cur.execute("RELEASE SAVEPOINT reparto_uno")
                    rotos += 1
        _confirma(conn, cur, confirma)
        if (i + 1) % 10 == 0 or i + 1 == len(lotes):
            progreso(f"   {etiqueta}: lote {i + 1}/{len(lotes)} ({medidos} medidos, {rotos} rotos)")
    return filas, medidos, rotos


def lindes_de_anios(cur, anios: Iterable[int]) -> set[str]:
    """Las lindes que el mapa pinta en alguno de esos años (para `solo_anios`)."""
    out: set[str] = set()
    for a in anios:
        if a == 0:
            continue
        cur.execute("SELECT shape_id::text FROM hist.lindes_en(make_date(%s, 7, 1))", (a,))
        out.update(r[0] for r in cur.fetchall())
    return out


# ── 1. Area de cada pais actual ──────────────────────────────────────────────

def refresca_pais(cur) -> int:
    """`hist.reparto_pais` desde CGAZ: el area de tierra de cada pais (denominador)."""
    cur.execute(
        """WITH m AS (
               SELECT e.id AS pais, cb.country_id,
                      ST_Area(ST_Segmentize(ST_MakeValid(cb.geom_simple), %(seg)s)::geography)
                          / 1e6 AS km2
                 FROM world.country_boundary cb
                 JOIN geo.entidad e
                   ON e.origen_modelo = 'world.country' AND e.codigo_legacy = cb.country_id::text
                WHERE cb.source_id = %(f)s AND cb.geom_simple IS NOT NULL)
           INSERT INTO hist.reparto_pais (pais_entidad_id, country_id, area_km2)
           SELECT pais, country_id, km2 FROM m WHERE km2 > 0
           ON CONFLICT (pais_entidad_id) DO UPDATE
              SET country_id = EXCLUDED.country_id, area_km2 = EXCLUDED.area_km2,
                  actualizado_en = now()
            WHERE (reparto_pais.country_id, reparto_pais.area_km2)
                  IS DISTINCT FROM (EXCLUDED.country_id, EXCLUDED.area_km2)""",
        {"f": FUENTE_CGAZ, "seg": SEGMENTO_GRADOS})
    cur.execute(
        """DELETE FROM hist.reparto_pais rp
            WHERE NOT EXISTS (SELECT 1 FROM world.country_boundary cb
                               WHERE cb.country_id = rp.country_id AND cb.source_id = %s)""",
        (FUENTE_CGAZ,))
    cur.execute("SELECT count(*) FROM hist.reparto_pais")
    return cur.fetchone()[0]


# ── 2. Areas de cada linde dentro de cada pais, y solapes ────────────────────

_SQL_AREAS = """
    INSERT INTO hist.reparto_area (shape_id, pais_entidad_id, area_km2)
    SELECT t.shape_id, c.pais, x.km2
      FROM hist.shape_tierra t
      JOIN _reparto_cgaz c ON t.geom && c.geom
      CROSS JOIN LATERAL (
        SELECT ST_Area(ST_Segmentize(ST_CollectionExtract(
                   ST_Intersection(ST_MakeValid(t.geom), c.geom), 3), %(seg)s)::geography)
               / 1e6 AS km2
      ) x
     WHERE t.shape_id = ANY(%(ids)s::uuid[])
       AND x.km2 >= %(min)s
    ON CONFLICT (shape_id, pais_entidad_id) DO UPDATE SET area_km2 = EXCLUDED.area_km2
"""


def refresca_areas(conn, cur, progreso: Callable[[str], None] = print, rehacer: bool = False,
                   *, confirma: bool = False, solo_shapes: Collection[str] | None = None,
                   inf: Informe | None = None) -> Counter:
    """Mide en `hist.reparto_area` las lindes que aun no tienen fila (todas si `rehacer`).

    Se miden las que tienen tierra firme (`hist.shape_tierra`) y fecha conocida: las de
    `precision = 'unknown'` nunca las pinta `hist.lindes_en`. Una linde cuyo trozo en
    todos los paises es < 0,01 km2 se queda sin fila y se vuelve a medir la proxima vez
    (son contadas; se ven en el informe como «sin area»).
    """
    c = Counter()
    if rehacer:
        if solo_shapes is None:
            cur.execute("DELETE FROM hist.reparto_area")
        else:
            cur.execute("DELETE FROM hist.reparto_area WHERE shape_id = ANY(%s::uuid[])",
                        (list(solo_shapes),))
        c["areas_borradas"] = cur.rowcount
    cur.execute(
        # Solo la interpretacion por defecto (160): `hist.lindes_en` no pinta otra y los
        # triggers de `hist.reparto_*` la rechazan.
        """SELECT s.id::text FROM hist.v_shape_base s
             JOIN hist.shape_tierra t ON t.shape_id = s.id
            WHERE s."precision" <> 'unknown'
              AND NOT EXISTS (SELECT 1 FROM hist.reparto_area ra WHERE ra.shape_id = s.id)
            ORDER BY s.id""")
    ids = [r[0] for r in cur.fetchall()]
    if solo_shapes is not None:
        solo = set(solo_shapes)
        ids = [i for i in ids if i in solo]
    progreso(f"→ midiendo {len(ids)} lindes dentro de los paises actuales …")
    lotes = [{"ids": ids[i:i + LOTE_AREAS], "min": AREA_MIN_KM2, "seg": SEGMENTO_GRADOS}
             for i in range(0, len(ids), LOTE_AREAS)]
    filas, medidas, rotas = _por_lotes(conn, cur, _SQL_AREAS, lotes, confirma=confirma,
                                       progreso=progreso, etiqueta="areas")
    c["lindes_a_medir"] = len(ids)
    c["lindes_medidas"] = medidas
    c["lindes_rotas"] = rotas
    c["areas_escritas"] = filas
    if ids:
        cur.execute("SELECT count(*) FROM unnest(%s::uuid[]) u(id) WHERE NOT EXISTS "
                    "(SELECT 1 FROM hist.reparto_area ra WHERE ra.shape_id = u.id)", (ids,))
        c["lindes_sin_area"] = cur.fetchone()[0] - rotas
    progreso(f"   {medidas} lindes medidas ({filas} pares linde-pais), {rotas} rotas")
    if inf is not None:
        inf.c.update(c)
        if rotas:
            inf.errores.append(f"{rotas} lindes no se pudieron medir (geometria invalida)")
    return c


# Los pares se pasan como dos listas paralelas. `marcas`: un par medido SIN solape
# apreciable deja una fila de 0 km2 (en uno de sus paises comunes) para no volver a
# medirlo en cada pasada: la cache de solapes es «un par sin fila esta por medir».
_SQL_SOLAPES = """
    WITH pares AS (
        SELECT * FROM unnest(%(a)s::uuid[], %(b)s::uuid[]) AS p(a, b)
    ), inter AS (
        SELECT p.a, p.b,
               ST_CollectionExtract(ST_Intersection(ST_MakeValid(ta.geom),
                                                    ST_MakeValid(tb.geom)), 3) AS g
          FROM pares p
          JOIN hist.shape_tierra ta ON ta.shape_id = p.a
          JOIN hist.shape_tierra tb ON tb.shape_id = p.b
    ), medidas AS (
        SELECT i.a, i.b, ra.pais_entidad_id AS pais,
               ST_Area(ST_Segmentize(ST_CollectionExtract(ST_Intersection(i.g, c.geom), 3),
                                     %(seg)s)::geography)
                   / 1e6 AS km2
          FROM inter i
          JOIN hist.reparto_area ra ON ra.shape_id = i.a
          JOIN hist.reparto_area rb ON rb.shape_id = i.b AND rb.pais_entidad_id = ra.pais_entidad_id
          JOIN _reparto_cgaz c ON c.pais = ra.pais_entidad_id
         WHERE NOT ST_IsEmpty(i.g) AND i.g && c.geom
    ), validas AS (
        SELECT a, b, pais, km2 FROM medidas WHERE km2 >= %(min)s
    ), marcas AS (
        SELECT DISTINCT ON (p.a, p.b) p.a, p.b, ra.pais_entidad_id AS pais, 0::float8 AS km2
          FROM pares p
          JOIN hist.reparto_area ra ON ra.shape_id = p.a
          JOIN hist.reparto_area rb ON rb.shape_id = p.b AND rb.pais_entidad_id = ra.pais_entidad_id
         WHERE NOT EXISTS (SELECT 1 FROM validas v WHERE v.a = p.a AND v.b = p.b)
         ORDER BY p.a, p.b, ra.pais_entidad_id
    )
    INSERT INTO hist.reparto_solape (shape_a, shape_b, pais_entidad_id, area_km2)
    SELECT a, b, pais, km2 FROM validas
    UNION ALL
    SELECT a, b, pais, km2 FROM marcas
    ON CONFLICT (shape_a, shape_b, pais_entidad_id) DO UPDATE SET area_km2 = EXCLUDED.area_km2
"""


def refresca_solapes(conn, cur, progreso: Callable[[str], None] = print, rehacer: bool = False,
                     *, confirma: bool = False, solo_shapes: Collection[str] | None = None,
                     inf: Informe | None = None) -> Counter:
    """Mide el area comun de cada par de lindes que PUEDEN coexistir, por pais compartido.

    Candidatos: vigencias posibles que se cruzan, territorios distintos (`lindes_en` pinta
    una linde por territorio: dos versiones del mismo nunca coexisten), cajas que se
    cruzan y al menos un pais actual en comun en `reparto_area`. Solo los pares que aun
    no tienen fila (todos si `rehacer`), y solo de la interpretacion por defecto (160): los
    pares con otras fuentes no los pinta nadie y mezclarian licencias.
    """
    c = Counter()
    solo = list(solo_shapes) if solo_shapes is not None else None
    if rehacer:
        if solo is None:
            cur.execute("DELETE FROM hist.reparto_solape")
        else:
            cur.execute("DELETE FROM hist.reparto_solape WHERE shape_a = ANY(%(s)s::uuid[]) "
                        "OR shape_b = ANY(%(s)s::uuid[])", {"s": solo})
        c["solapes_borrados"] = cur.rowcount
    filtro = ("AND a.id = ANY(%(s)s::uuid[]) AND b.id = ANY(%(s)s::uuid[])"
              if solo is not None else "")
    params = {"s": solo} if solo is not None else None
    cur.execute(
        f"""SELECT a.id::text, b.id::text
              FROM hist.v_shape_base a
              JOIN hist.shape_tierra ta ON ta.shape_id = a.id
              JOIN hist.v_shape_base b
                ON a.id < b.id AND a.territory_id <> b.territory_id AND a.possible && b.possible
              JOIN hist.shape_tierra tb ON tb.shape_id = b.id AND ta.geom && tb.geom
             WHERE a."precision" <> 'unknown' AND b."precision" <> 'unknown' {filtro}
               AND EXISTS (SELECT 1 FROM hist.reparto_area ra
                             JOIN hist.reparto_area rb ON rb.pais_entidad_id = ra.pais_entidad_id
                            WHERE ra.shape_id = a.id AND rb.shape_id = b.id)
               AND NOT EXISTS (SELECT 1 FROM hist.reparto_solape s
                                WHERE s.shape_a = a.id AND s.shape_b = b.id)
             ORDER BY 1, 2""", params)
    pares = cur.fetchall()
    progreso(f"→ midiendo {len(pares)} pares de lindes que pueden coexistir …")
    lotes = []
    for i in range(0, len(pares), LOTE_SOLAPES):
        trozo = pares[i:i + LOTE_SOLAPES]
        lotes.append({"a": [p[0] for p in trozo], "b": [p[1] for p in trozo],
                      "min": AREA_MIN_KM2, "seg": SEGMENTO_GRADOS})
    filas, medidos, rotos = _por_lotes(conn, cur, _SQL_SOLAPES, lotes, confirma=confirma,
                                       progreso=progreso, etiqueta="solapes")
    c["pares_a_medir"] = len(pares)
    c["pares_medidos"] = medidos
    c["pares_rotos"] = rotos
    c["solapes_escritos"] = filas
    progreso(f"   {medidos} pares medidos ({filas} filas), {rotos} rotos")
    if inf is not None:
        inf.c.update(c)
        if rotos:
            inf.errores.append(f"{rotos} pares de lindes no se pudieron medir")
    return c


# ── 2b. Piezas de los proxies con geometria (149) ────────────────────────────

def _pais_de_iso(cur, iso: str) -> int | None:
    """geo.entidad del pais actual con ese ISO-3 (origen world.country)."""
    cur.execute("""SELECT pe.id FROM geo.entidad pe
                     JOIN world.country wc
                       ON pe.origen_modelo = 'world.country' AND pe.codigo_legacy = wc.id::text
                    WHERE wc.iso_a3 = %s ORDER BY pe.id LIMIT 1""", (iso,))
    r = cur.fetchone()
    return r[0] if r else None


def refresca_pieza(cur, proxy: Proxy, inf: Informe | None = None) -> int:
    """`hist.reparto_pieza` del nivel del proxy: area de cada pieza (el denominador de la
    fraccion de pieza que cae en cada polity). Purga las piezas que ya no existen.
    Devuelve cuantas piezas hay."""
    sql_piezas, iso = NIVELES_PIEZA[proxy.nivel]
    pais = _pais_de_iso(cur, iso)
    if pais is None:
        if inf is not None:
            inf.avisos.append(f"proxy {proxy.clave}: {iso} no tiene geo.entidad; sin piezas")
        return 0
    cur.execute(
        f"""WITH m AS (
                SELECT pz.pieza,
                       ST_Area(ST_Segmentize(ST_MakeValid(pz.geom), %(seg)s)::geography)
                           / 1e6 AS km2
                  FROM ({sql_piezas}) pz
                 WHERE pz.geom IS NOT NULL)
            INSERT INTO hist.reparto_pieza (nivel, pieza, pais_entidad_id, area_km2)
            SELECT %(nivel)s, pieza, %(pais)s, km2 FROM m WHERE km2 > 0
            ON CONFLICT (nivel, pieza) DO UPDATE
               SET pais_entidad_id = EXCLUDED.pais_entidad_id, area_km2 = EXCLUDED.area_km2,
                   actualizado_en = now()
             WHERE (reparto_pieza.pais_entidad_id, reparto_pieza.area_km2)
                   IS DISTINCT FROM (EXCLUDED.pais_entidad_id, EXCLUDED.area_km2)""",
        {"seg": SEGMENTO_GRADOS, "nivel": proxy.nivel, "pais": pais})
    escritas = cur.rowcount
    cur.execute(
        f"""DELETE FROM hist.reparto_pieza rp
             WHERE rp.nivel = %s
               AND NOT EXISTS (SELECT 1 FROM ({sql_piezas}) pz WHERE pz.pieza = rp.pieza)""",
        (proxy.nivel,))
    purgadas = cur.rowcount
    cur.execute("SELECT count(*) FROM hist.reparto_pieza WHERE nivel = %s", (proxy.nivel,))
    n = cur.fetchone()[0]
    if inf is not None:
        inf.c[f"piezas.{proxy.nivel}"] = n
        inf.c["piezas_escritas"] += escritas
        inf.c["piezas_purgadas"] += purgadas
    return n


def _piezas_temporal(cur, nivel: str) -> None:
    """Las piezas ya validas, una vez, en una tabla temporal con indice (como CGAZ)."""
    sql_piezas, _iso = NIVELES_PIEZA[nivel]
    cur.execute("DROP TABLE IF EXISTS pg_temp._reparto_pieza_geom")
    cur.execute("CREATE TEMP TABLE _reparto_pieza_geom (pieza text PRIMARY KEY, "
                "geom geometry(MultiPolygon, 4326) NOT NULL)")
    cur.execute(
        f"""INSERT INTO _reparto_pieza_geom (pieza, geom)
            SELECT pz.pieza, ST_Multi(ST_CollectionExtract(ST_MakeValid(pz.geom), 3))
              FROM ({sql_piezas}) pz
              JOIN hist.reparto_pieza rp ON rp.nivel = %s AND rp.pieza = pz.pieza""", (nivel,))
    cur.execute("CREATE INDEX ON _reparto_pieza_geom USING gist (geom)")
    cur.execute("ANALYZE _reparto_pieza_geom")


# Como _SQL_AREAS, contra las piezas. Una linde medida que no toca ninguna pieza deja
# una fila de 0 km2 (en la pieza de codigo menor): «medida, sin interseccion».
_SQL_AREAS_PIEZA = """
    WITH ids AS (
        SELECT unnest(%(ids)s::uuid[]) AS id
    ), medidas AS (
        SELECT t.shape_id, g.pieza, x.km2
          FROM hist.shape_tierra t
          JOIN ids ON ids.id = t.shape_id
          JOIN _reparto_pieza_geom g ON t.geom && g.geom
          CROSS JOIN LATERAL (
            SELECT ST_Area(ST_Segmentize(ST_CollectionExtract(
                       ST_Intersection(ST_MakeValid(t.geom), g.geom), 3), %(seg)s)::geography)
                   / 1e6 AS km2
          ) x
         WHERE x.km2 >= %(min)s
    ), marcas AS (
        SELECT ids.id AS shape_id, (SELECT min(pieza) FROM _reparto_pieza_geom) AS pieza,
               0::float8 AS km2
          FROM ids
         WHERE NOT EXISTS (SELECT 1 FROM medidas m WHERE m.shape_id = ids.id)
    )
    INSERT INTO hist.reparto_area_pieza (shape_id, nivel, pieza, area_km2)
    SELECT shape_id, %(nivel)s, pieza, km2 FROM medidas
    UNION ALL
    SELECT shape_id, %(nivel)s, pieza, km2 FROM marcas WHERE pieza IS NOT NULL
    ON CONFLICT (shape_id, nivel, pieza) DO UPDATE SET area_km2 = EXCLUDED.area_km2
"""


def refresca_areas_pieza(conn, cur, proxy: Proxy, progreso: Callable[[str], None] = print,
                         rehacer: bool = False, *, confirma: bool = False,
                         solo_shapes: Collection[str] | None = None,
                         inf: Informe | None = None) -> Counter:
    """Mide en `hist.reparto_area_pieza` las lindes que tocan el pais de las piezas y aun
    no tienen fila de ese nivel (todas si `rehacer`). Necesita `_piezas_temporal`."""
    nivel = proxy.nivel
    c = Counter()
    if rehacer:
        if solo_shapes is None:
            cur.execute("DELETE FROM hist.reparto_area_pieza WHERE nivel = %s", (nivel,))
        else:
            cur.execute("DELETE FROM hist.reparto_area_pieza WHERE nivel = %s "
                        "AND shape_id = ANY(%s::uuid[])", (nivel, list(solo_shapes)))
        c["areas_pieza_borradas"] = cur.rowcount
    cur.execute(
        """SELECT DISTINCT s.id::text FROM hist.v_shape_base s
             JOIN hist.shape_tierra t ON t.shape_id = s.id
             JOIN hist.reparto_area ra ON ra.shape_id = s.id
            WHERE s."precision" <> 'unknown'
              AND ra.pais_entidad_id IN (SELECT pais_entidad_id FROM hist.reparto_pieza
                                          WHERE nivel = %(n)s)
              AND NOT EXISTS (SELECT 1 FROM hist.reparto_area_pieza x
                               WHERE x.shape_id = s.id AND x.nivel = %(n)s)
            ORDER BY 1""", {"n": nivel})
    ids = [r[0] for r in cur.fetchall()]
    if solo_shapes is not None:
        solo = set(solo_shapes)
        ids = [i for i in ids if i in solo]
    progreso(f"→ midiendo {len(ids)} lindes dentro de las piezas {nivel} …")
    lotes = [{"ids": ids[i:i + LOTE_AREAS], "min": AREA_MIN_KM2, "seg": SEGMENTO_GRADOS,
              "nivel": nivel} for i in range(0, len(ids), LOTE_AREAS)]
    filas, medidas, rotas = _por_lotes(conn, cur, _SQL_AREAS_PIEZA, lotes, confirma=confirma,
                                       progreso=progreso, etiqueta=f"piezas {nivel}")
    c["lindes_pieza_a_medir"] = len(ids)
    c["lindes_pieza_medidas"] = medidas
    c["lindes_pieza_rotas"] = rotas
    c["areas_pieza_escritas"] = filas
    progreso(f"   {medidas} lindes medidas ({filas} pares linde-pieza), {rotas} rotas")
    if inf is not None:
        inf.c.update(c)
        if rotas:
            inf.errores.append(f"{rotas} lindes no se pudieron medir contra las piezas {nivel}")
    return c


# ── 3. Pesos por año ─────────────────────────────────────────────────────────

def pesos_area(cur, anios: list[int], inf: Informe | None = None,
               progreso: Callable[[str], None] = print) -> dict:
    """Escribe `hist.reparto_peso` (metodo `area`) para esos años y purga lo que sobra.

    El area y los solapes se leen una vez; por año solo se pregunta a `hist.lindes_en`
    que lindes pinta el mapa ese 1 de julio (la misma regla que la web), y la
    exclusividad y los pesos se calculan en Python (`areas_exclusivas`, `pesos_de`).
    El año 0 no existe (del 1 a. C. se pasa al 1 d. C.); los negativos van como
    `make_date`, igual que `hist.cobertura_anual` (134).
    """
    inf = inf if inf is not None else Informe()
    anios = sorted({a for a in anios if a != 0})
    cur.execute("SELECT pais_entidad_id, area_km2 FROM hist.reparto_pais")
    area_pais = dict(cur.fetchall())
    cur.execute("SELECT shape_id::text, pais_entidad_id, area_km2 FROM hist.reparto_area")
    areas_de: dict[str, dict[int, float]] = defaultdict(dict)
    for s, p, km2 in cur.fetchall():
        areas_de[s][p] = km2
    cur.execute("SELECT shape_a::text, shape_b::text, pais_entidad_id, area_km2 "
                "FROM hist.reparto_solape WHERE area_km2 > 0")
    solapes_de: dict[str, list[tuple[str, str, int, float]]] = defaultdict(list)
    for a, b, p, km2 in cur.fetchall():
        solapes_de[a].append((a, b, p, km2))
    progreso(f"→ pesos por area para {len(anios)} años ({len(areas_de)} lindes medidas, "
             f"{sum(map(len, solapes_de.values()))} solapes) …")

    filas: list[tuple] = []
    c = Counter()
    for a in anios:
        cur.execute("SELECT shape_id::text, entidad_id, nombre "
                    "FROM hist.lindes_en(make_date(%s, 7, 1))", (a,))
        lindes = cur.fetchall()
        coexisten = {s for s, _e, _n in lindes}
        destino_de = {s: e for s, e, _n in lindes}
        nombre_de = {s: n for s, _e, n in lindes}
        areas = {(s, p): km2 for s in coexisten for p, km2 in areas_de.get(s, {}).items()}
        solapes = [t for s in coexisten for t in solapes_de.get(s, ()) if t[1] in coexisten]
        excl = areas_exclusivas(areas, solapes, coexisten)
        r = pesos_de(excl, areas, destino_de, area_pais)
        c["lindes_pintadas"] += len(lindes)
        c["lindes_anio_sin_area"] += sum(1 for s in coexisten if s not in areas_de)
        c["lindes_sin_entidad"] += len(r.sin_entidad)
        c["pesos_nulos_por_redondeo"] += r.nulos
        c["pesos_sin_pais"] += r.sin_pais
        for s in r.sin_entidad:
            inf.sin_entidad[nombre_de.get(s) or s] += 1
        for origen, suma in r.corregidos:
            inf.corregidos.append((a, origen, suma))
        for p in r.pesos:
            filas.append((a, p.origen, p.destino, p.area_km2, p.peso_origen, p.peso_destino,
                          json.dumps({"solape_km2": p.solape_km2, "n_lindes": p.n_lindes})))
    c["anios"] = len(anios)
    c["pesos_calculados"] = len(filas)

    cur.execute("DROP TABLE IF EXISTS pg_temp._reparto_peso_nuevo")
    cur.execute("""CREATE TEMP TABLE _reparto_peso_nuevo (
                       anio int, origen bigint, destino bigint, area_km2 float8,
                       peso_origen numeric, peso_destino numeric, detalles jsonb,
                       PRIMARY KEY (anio, origen, destino)) ON COMMIT DROP""")
    with cur.copy("COPY _reparto_peso_nuevo FROM STDIN") as cp:
        for f in filas:
            cp.write_row(f)
    cur.execute(
        """INSERT INTO hist.reparto_peso
               (anio, origen_entidad_id, destino_entidad_id, metodo, area_km2,
                peso_origen, peso_destino, detalles)
           SELECT anio, origen, destino, 'area', area_km2, peso_origen, peso_destino, detalles
             FROM _reparto_peso_nuevo
           ON CONFLICT (anio, origen_entidad_id, destino_entidad_id, metodo, proxy) DO UPDATE
              SET area_km2 = EXCLUDED.area_km2, peso_origen = EXCLUDED.peso_origen,
                  peso_destino = EXCLUDED.peso_destino, detalles = EXCLUDED.detalles,
                  actualizado_en = now()
            WHERE (reparto_peso.area_km2, reparto_peso.peso_origen, reparto_peso.peso_destino,
                   reparto_peso.detalles)
                  IS DISTINCT FROM
                  (EXCLUDED.area_km2, EXCLUDED.peso_origen, EXCLUDED.peso_destino,
                   EXCLUDED.detalles)""")
    c["pesos_escritos"] = cur.rowcount
    # Purga (patron de relaciones_hist_db.purga): lo que este metodo ya no afirma para
    # esos años sobra. Los pesos `manual` y `proxy` no se tocan.
    cur.execute(
        """DELETE FROM hist.reparto_peso p
            WHERE p.metodo = 'area' AND p.anio = ANY(%s)
              AND NOT EXISTS (SELECT 1 FROM _reparto_peso_nuevo n
                               WHERE n.anio = p.anio AND n.origen = p.origen_entidad_id
                                 AND n.destino = p.destino_entidad_id)""", (anios,))
    c["pesos_purgados"] = cur.rowcount
    cur.execute("DROP TABLE _reparto_peso_nuevo")
    c["grupos_corregidos"] = sum(1 for x in inf.corregidos if x[0] in set(anios))
    progreso(f"   {c['pesos_calculados']} pesos ({c['pesos_escritos']} escritos, "
             f"{c['pesos_purgados']} purgados), {c['grupos_corregidos']} grupos con Σ>1 "
             f"normalizados, {c['lindes_sin_entidad']} lindes-año sin entidad")
    inf.c.update(c)
    return dict(c)


# ── 3b. Pesos por proxy (149) ────────────────────────────────────────────────

@dataclass
class ProxyBD:
    """Un proxy del CSV con lo que dice la BD de el: sus series, licencia y atribucion."""

    proxy: Proxy
    ids: list[int]
    flags: dict[str, bool]
    atribucion: str

    @property
    def usable(self) -> bool:
        """Con series y con licencia que permite derivar (si no, se reparte por area)."""
        return bool(self.ids) and self.flags.get("derivable") is True


def info_proxy(cur, proxy: Proxy) -> ProxyBD:
    cur.execute(
        """SELECT fs.id, COALESCE(NULLIF(fs.atribucion, ''), rs.name, fs.source_id),
                  COALESCE(fs.redistribuible, rs.redistribuible),
                  COALESCE(fs.derivable, rs.derivable),
                  COALESCE(fs.comercial, rs.comercial),
                  COALESCE(fs.copyleft, rs.copyleft)
             FROM indicadores.fuente_serie fs
             JOIN raw.raw_sources rs ON rs.source_id = fs.source_id
            WHERE fs.source_id = %s AND fs.indicador = %s AND fs.dimensiones = %s::jsonb
            ORDER BY fs.id""", (proxy.source_id, proxy.indicador, Json(proxy.dims)))
    rows = cur.fetchall()
    flags = combina_flags(*({"redistribuible": r[2], "derivable": r[3], "comercial": r[4],
                             "copyleft": r[5]} for r in rows)) if rows else \
        combina_flags(dict.fromkeys(("redistribuible", "derivable", "comercial", "copyleft")))
    comun = Counter(r[1] for r in rows).most_common(1)
    return ProxyBD(proxy=proxy, ids=[r[0] for r in rows], flags=flags,
                   atribucion=comun[0][0] if comun else proxy.source_id)


def _valores_proxy(cur, info: ProxyBD) -> dict[int, dict[Any, float]]:
    """año -> unidad -> valor: por geo.entidad (nivel destino) o por pieza."""
    if info.proxy.de_piezas:
        cur.execute(
            """SELECT DISTINCT ON (o.anyo, o.codigo_ine) o.anyo, o.codigo_ine, o.valor
                 FROM indicadores.observacion o
                 JOIN hist.reparto_pieza rp ON rp.nivel = %(n)s AND rp.pieza = o.codigo_ine
                WHERE o.serie_id = ANY(%(s)s) AND o.nivel = %(n)s AND o.valor IS NOT NULL
                ORDER BY o.anyo, o.codigo_ine, o.serie_id""",
            {"s": info.ids, "n": info.proxy.nivel})
    else:
        cur.execute(
            """SELECT DISTINCT ON (o.anyo, o.entidad_id) o.anyo, o.entidad_id, o.valor
                 FROM indicadores.observacion o
                WHERE o.serie_id = ANY(%s) AND o.valor IS NOT NULL AND o.entidad_id IS NOT NULL
                ORDER BY o.anyo, o.entidad_id, o.serie_id""", (info.ids,))
    out: dict[int, dict[Any, float]] = defaultdict(dict)
    for a, u, v in cur.fetchall():
        out[a][u] = v
    return out


def _fracciones_piezas(lista: list[Peso], shapes_de: Mapping[int, list[str]],
                       area_pieza: Mapping[str, Mapping[str, float]],
                       piezas: Mapping[str, tuple[int, float]],
                       ) -> dict[tuple[int, int], dict[str, float]]:
    """fraccion(pieza) de cada (origen, destino): Σ_lindes A(linde ∩ pieza) / A(pieza),
    escalada por k = area exclusiva / area bruta del destino en el origen (lo que cede a
    lindes mas pequeñas se le quita a todas sus piezas por igual: aproximado). Un
    destino con alguna linde sin medir contra las piezas no tiene fraccion (masa
    desconocida: se queda por area)."""
    fr: dict[tuple[int, int], dict[str, float]] = {}
    for p in lista:
        shapes = shapes_de.get(p.destino, [])
        if not shapes or any(s not in area_pieza for s in shapes):
            continue
        bruta = p.area_km2 + p.solape_km2
        k = p.area_km2 / bruta if bruta > 0 else 1.0
        f: dict[str, float] = defaultdict(float)
        for s in shapes:
            for pieza, km2 in area_pieza[s].items():
                pz = piezas.get(pieza)
                if pz is None or pz[0] != p.origen or km2 <= 0:
                    continue
                f[pieza] += km2 / pz[1] * k
        fr[(p.origen, p.destino)] = dict(f)
    return fr


def _calcula_pesos_proxy(cur, info: ProxyBD, anios: list[int], inf: Informe,
                         c: Counter) -> list[tuple]:
    proxy = info.proxy
    alcance = None
    if proxy.paises:
        alcance = [i for i in (_pais_de_iso(cur, iso) for iso in proxy.paises) if i is not None]
    cur.execute(
        """SELECT anio, origen_entidad_id, destino_entidad_id, coalesce(area_km2, 0),
                  peso_origen::float8, coalesce(peso_destino, 0)::float8, detalles
             FROM hist.reparto_peso
            WHERE metodo = 'area' AND anio = ANY(%(a)s)
              AND (%(o)s::bigint[] IS NULL OR origen_entidad_id = ANY(%(o)s::bigint[]))""",
        {"a": anios, "o": alcance})
    por_anio: dict[int, list[Peso]] = defaultdict(list)
    for a, o, d, km2, po, pd, det in cur.fetchall():
        det = det or {}
        por_anio[a].append(Peso(o, d, km2, po, pd, float(det.get("solape_km2") or 0.0),
                                int(det.get("n_lindes") or 1)))
    # Un origen con un solo destino ese año no tiene nada que prorratear.
    utiles = sorted(a for a, lista in por_anio.items()
                    if max(Counter(p.origen for p in lista).values()) >= 2)
    valores = _valores_proxy(cur, info)
    anios_proxy = set(valores)
    piezas: dict[str, tuple[int, float]] = {}
    area_pieza: dict[str, dict[str, float]] = defaultdict(dict)
    if proxy.de_piezas:
        cur.execute("SELECT pieza, pais_entidad_id, area_km2 FROM hist.reparto_pieza "
                    "WHERE nivel = %s", (proxy.nivel,))
        piezas = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
        cur.execute("SELECT shape_id::text, pieza, area_km2 FROM hist.reparto_area_pieza "
                    "WHERE nivel = %s", (proxy.nivel,))
        for s, pieza, km2 in cur.fetchall():
            area_pieza[s][pieza] = km2
    regla = proxy.regla
    filas: list[tuple] = []
    for a in utiles:
        ap = elige_periodo(regla, anios_proxy, a)
        if ap is None:
            c["anios_sin_proxy"] += 1
            continue
        lista = por_anio[a]
        if proxy.de_piezas:
            cur.execute("SELECT shape_id::text, entidad_id "
                        "FROM hist.lindes_en(make_date(%s, 7, 1)) "
                        "WHERE entidad_id IS NOT NULL", (a,))
            shapes_de: dict[int, list[str]] = defaultdict(list)
            for s, e in cur.fetchall():
                shapes_de[e].append(s)
            fr = _fracciones_piezas(lista, shapes_de, area_pieza, piezas)
            vals: dict[Any, float] = {}
            rellenadas: dict[int, list[str]] = {}
            for o in sorted({p.origen for p in lista}):
                areas_o = {k: ar for k, (pais, ar) in piezas.items() if pais == o}
                comp, rellenas = completa_piezas(
                    {k: v for k, v in valores[ap].items() if k in areas_o}, areas_o)
                if comp is None:
                    c["origenes_proxy_insuficiente"] += 1
                    continue
                c["piezas_rellenadas"] += len(rellenas)
                rellenadas[o] = rellenas
                vals.update(comp)
        else:
            fr = {(p.origen, p.destino): {p.destino: p.peso_destino} for p in lista}
            vals = valores[ap]
        c["destinos_sin_masa"] += sum(1 for p in lista if (p.origen, p.destino) not in fr)
        r = pesos_proxy(lista, masas_proxy(vals, fr), anio_proxy=ap)
        c["anios_con_proxy"] += 1 if r.filas else 0
        c["origenes_con_proxy"] += r.origenes_con_proxy
        c["origenes_sin_bloque"] += r.origenes_sin_bloque
        for o in r.negativos:
            inf.avisos.append(f"proxy {proxy.clave}: valor negativo en {a} (año del proxy {ap}) "
                              f"para el origen {o}; ese origen se reparte por area")
        for o, suma in r.corregidos:
            inf.corregidos.append((a, o, suma))
        if proxy.de_piezas:
            # Las piezas rellenadas que tocan el bloque de cada origen, y las de cada destino.
            bloque: dict[int, set[str]] = defaultdict(set)
            for peso, _det in r.filas:
                f = fr.get((peso.origen, peso.destino), {})
                bloque[peso.origen].update(k for k in rellenadas.get(peso.origen, ())
                                           if f.get(k, 0) > 0)
            r.filas = [(peso, declara_relleno(det, fr.get((peso.origen, peso.destino), {}),
                                              rellenadas.get(peso.origen, ()),
                                              bloque[peso.origen]))
                       for peso, det in r.filas]
            c["pesos_con_relleno"] += sum(1 for _p, d in r.filas if "piezas_rellenadas" in d)
        for peso, det in r.filas:
            filas.append((a, peso.origen, peso.destino, peso.area_km2, peso.peso_origen,
                          peso.peso_destino, json.dumps(det)))
    return filas


def pesos_proxy_bd(cur, info: ProxyBD, anios: list[int], inf: Informe | None = None,
                   progreso: Callable[[str], None] = print) -> dict:
    """Escribe `hist.reparto_peso` (metodo `proxy`, proxy = la clave) para esos años y
    purga las de esa clave que sobran. Parte de los pesos de AREA ya escritos.

    Un proxy no usable (sin series, o con licencia que no permite derivar) no escribe
    nada y purga lo que hubiera: sus series se reparten por area.
    """
    inf = inf if inf is not None else Informe()
    clave = info.proxy.clave
    anios = sorted({a for a in anios if a != 0})
    c = Counter()
    filas: list[tuple] = []
    if info.usable:
        filas = _calcula_pesos_proxy(cur, info, anios, inf, c)
    elif not info.ids:
        inf.avisos.append(f"proxy {clave}: no hay series ({info.proxy.source_id}, "
                          f"{info.proxy.indicador}, {info.proxy.dimensiones}); se reparte por area")
    else:
        inf.avisos.append(f"proxy {clave}: la licencia de {info.proxy.source_id} no permite "
                          f"derivar; se reparte por area")
    c["pesos_proxy_calculados"] = len(filas)
    cur.execute("DROP TABLE IF EXISTS pg_temp._reparto_proxy_nuevo")
    cur.execute("""CREATE TEMP TABLE _reparto_proxy_nuevo (
                       anio int, origen bigint, destino bigint, area_km2 float8,
                       peso_origen numeric, peso_destino numeric, detalles jsonb,
                       PRIMARY KEY (anio, origen, destino)) ON COMMIT DROP""")
    with cur.copy("COPY _reparto_proxy_nuevo FROM STDIN") as cp:
        for f in filas:
            cp.write_row(f)
    cur.execute(
        """INSERT INTO hist.reparto_peso
               (anio, origen_entidad_id, destino_entidad_id, metodo, proxy, area_km2,
                peso_origen, peso_destino, detalles)
           SELECT anio, origen, destino, 'proxy', %(clave)s, area_km2, peso_origen,
                  peso_destino, detalles
             FROM _reparto_proxy_nuevo
           ON CONFLICT (anio, origen_entidad_id, destino_entidad_id, metodo, proxy) DO UPDATE
              SET area_km2 = EXCLUDED.area_km2, peso_origen = EXCLUDED.peso_origen,
                  peso_destino = EXCLUDED.peso_destino, detalles = EXCLUDED.detalles,
                  actualizado_en = now()
            WHERE (reparto_peso.area_km2, reparto_peso.peso_origen, reparto_peso.peso_destino,
                   reparto_peso.detalles)
                  IS DISTINCT FROM
                  (EXCLUDED.area_km2, EXCLUDED.peso_origen, EXCLUDED.peso_destino,
                   EXCLUDED.detalles)""", {"clave": clave})
    c["pesos_proxy_escritos"] = cur.rowcount
    cur.execute(
        """DELETE FROM hist.reparto_peso p
            WHERE p.metodo = 'proxy' AND p.proxy = %s AND p.anio = ANY(%s)
              AND NOT EXISTS (SELECT 1 FROM _reparto_proxy_nuevo n
                               WHERE n.anio = p.anio AND n.origen = p.origen_entidad_id
                                 AND n.destino = p.destino_entidad_id)""", (clave, anios))
    c["pesos_proxy_purgados"] = cur.rowcount
    cur.execute("DROP TABLE _reparto_proxy_nuevo")
    progreso(f"   proxy {clave}: {c['pesos_proxy_calculados']} pesos "
             f"({c['pesos_proxy_escritos']} escritos, {c['pesos_proxy_purgados']} purgados) "
             f"en {c['anios_con_proxy']} años, {c['origenes_sin_bloque']} origenes-año sin bloque")
    inf.c.update({f"{k}.{clave}" if k.startswith(("pesos_proxy", "anios_", "origenes_",
                                                    "destinos_", "piezas_rell")) else k: v
                  for k, v in c.items()})
    return dict(c)


# ── 4. Las series repartidas ─────────────────────────────────────────────────

METODOS_REPARTO = ("todos", "area", "proxy")


@dataclass
class Origen:
    """Las series de una fila del CSV (Maddison publica una serie por pais)."""

    ids: list[int]
    unidades: list[str]
    url: str | None
    licencia: str
    atribucion: str | None
    no_derivables: int
    flags: dict[str, bool] = field(default_factory=dict)


def filas_del_dataset(cur, dataset: str, ruta: Path = CSV_SERIES) -> list[FilaReparto]:
    """Las filas del CSV cuyo source_id es una version del dataset pedido."""
    cur.execute("SELECT DISTINCT source_id FROM indicadores.dataset_version WHERE dataset = %s",
                (dataset,))
    fuentes = {r[0] for r in cur.fetchall()}
    if not fuentes:
        raise RepartoError(f"el dataset {dataset!r} no esta en indicadores.dataset_version")
    filas = [f for f in lee_series(ruta) if f.source_id in fuentes]
    if not filas:
        raise RepartoError(f"{ruta.name} no tiene filas de {dataset!r} "
                           f"(source_id {sorted(fuentes)})")
    return filas


def fila_toca(fila: FilaReparto, metodo: str, por_externa: Mapping[str, FilaReparto]) -> bool:
    """Si `hist-reparto --metodo <metodo>` materializa esa fila.

    `todos`: todas. `area`: las de area y los cocientes cuyos operandos son todos de
    area. `proxy`: las de proxy y los cocientes con algun operando de proxy.
    """
    if metodo == "todos":
        return True
    if fila.metodo == "cociente":
        ops_ = [por_externa.get(o) for o in (fila.operandos or ())]
        metodos = {o.metodo for o in ops_ if o is not None}
        return ("proxy" in metodos) if metodo == "proxy" else metodos == {"area"}
    return fila.metodo == metodo


def series_origen(cur, fila: FilaReparto) -> Origen:
    cur.execute(
        """SELECT fs.id, fs.unidad, fs.url, fs.licencia, fs.atribucion,
                  COALESCE(fs.derivable, rs.derivable) IS TRUE AS derivable,
                  COALESCE(fs.redistribuible, rs.redistribuible),
                  COALESCE(fs.comercial, rs.comercial),
                  COALESCE(fs.copyleft, rs.copyleft),
                  COALESCE(fs.derivable, rs.derivable)
             FROM indicadores.fuente_serie fs
             JOIN raw.raw_sources rs ON rs.source_id = fs.source_id
            WHERE fs.source_id = %s AND fs.indicador = %s AND fs.nivel = 'pais'
              AND fs.dimensiones = %s::jsonb AND fs.calculo <> 'repartido'
            ORDER BY fs.id""",
        (fila.source_id, fila.indicador, Json(fila.dims_origen)))
    rows = cur.fetchall()
    comun = Counter((r[2], r[3], r[4]) for r in rows).most_common(1)
    url, licencia, atribucion = comun[0][0] if comun else (None, "", None)
    flags = combina_flags(*({"redistribuible": r[6], "derivable": r[9], "comercial": r[7],
                             "copyleft": r[8]} for r in rows)) if rows else {}
    return Origen(ids=[r[0] for r in rows], unidades=sorted({r[1] for r in rows}), url=url,
                  licencia=licencia, atribucion=atribucion,
                  no_derivables=sum(1 for r in rows if not r[5]), flags=flags)


def anios_con_dato(cur, serie_ids: list[int]) -> list[int]:
    cur.execute("SELECT DISTINCT anyo FROM indicadores.observacion "
                "WHERE serie_id = ANY(%s) AND valor IS NOT NULL ORDER BY 1", (serie_ids,))
    return [r[0] for r in cur.fetchall()]


# Tabla temporal + INSERT ... SELECT (no CREATE TABLE AS: es una orden de utilidad y
# no admite parametros enlazados en el servidor, que es como los pasa psycopg 3).
_SQL_TABLA_OBS = """
    CREATE TEMP TABLE _reparto_obs (
        anyo smallint, destino bigint, valor float8, cobertura numeric, n_origenes int,
        metodo text, origenes jsonb, tipo_dato text, snapshot_id uuid, n_snapshots int,
        proxy jsonb,
        PRIMARY KEY (anyo, destino)) ON COMMIT DROP
"""

# Lo que cada origen cuenta en la procedencia: ademas del peso y el valor, el metodo
# con que se repartio y, si fue por proxy, que parte del pais cubre el bloque del proxy
# y que año del proxy se uso. `w` = pesos, `o` = la observacion origen (o su cociente).
_ORIGEN_JSON = """jsonb_strip_nulls(jsonb_build_object(
               'entidad_id', {o}.entidad_id, 'codigo', {o}.codigo_ine, 'nombre', e.nombre,
               'peso', w.peso_origen, 'valor', {valor}, 'metodo', w.metodo,
               'bloque', CASE WHEN w.metodo = 'proxy' THEN w.detalles -> 'bloque' END,
               'anio_proxy', CASE WHEN w.metodo = 'proxy' THEN w.detalles -> 'anio_proxy' END,
               'piezas_rellenadas',
                   CASE WHEN w.metodo = 'proxy' THEN w.detalles -> 'piezas_rellenadas' END,
               'relleno', CASE WHEN w.metodo = 'proxy' THEN w.detalles -> 'relleno' END))"""

_SQL_AGREGA = f"""
    INSERT INTO _reparto_obs
    SELECT o.anyo, w.destino_entidad_id AS destino,
           sum(o.valor * w.peso_origen::float8) AS valor,
           least(1, sum(coalesce(w.peso_destino, 0))) AS cobertura,
           count(*)::int AS n_origenes,
           CASE WHEN count(DISTINCT w.metodo) = 1 THEN min(w.metodo) ELSE 'mixto' END AS metodo,
           jsonb_agg({_ORIGEN_JSON.format(o="o", valor="o.valor")}
                     ORDER BY w.peso_origen DESC, o.entidad_id) AS origenes,
           CASE WHEN count(DISTINCT coalesce(o.tipo_dato, '')) = 1
                THEN min(coalesce(o.tipo_dato, '')) ELSE '' END AS tipo_dato,
           max(o.snapshot_id::text)::uuid AS snapshot_id,
           count(DISTINCT o.snapshot_id)::int AS n_snapshots,
           CASE WHEN bool_or(w.metodo = 'proxy') THEN %(proxy_json)s::jsonb END AS proxy
      FROM indicadores.observacion o
      JOIN hist.reparto_peso_de(%(proxy)s) w
        ON w.anio = o.anyo AND w.origen_entidad_id = o.entidad_id
      JOIN geo.entidad e ON e.id = o.entidad_id
     WHERE o.serie_id = ANY(%(series)s) AND o.nivel = 'pais' AND o.valor IS NOT NULL
       AND o.anyo = ANY(%(anios)s)
     GROUP BY o.anyo, w.destino_entidad_id
"""

# La clausula de conflicto de pipeline.OBSERVACION_SQL, tal cual: misma regla de «no
# reescribir lo que ya esta igual» para las observaciones repartidas.
_CONFLICTO_OBS = pipeline.OBSERVACION_SQL[pipeline.OBSERVACION_SQL.index("ON CONFLICT"):]

# El cociente (fase 2): numerador y denominador de los paises con LOS DOS datos, cada
# uno con sus pesos efectivos (su proxy), sumados por polity y divididos.
_SQL_COCIENTE_BASE = """
    WITH n AS (
        SELECT DISTINCT ON (o.anyo, o.entidad_id) o.anyo, o.entidad_id, o.valor,
               o.tipo_dato, o.snapshot_id
          FROM indicadores.observacion o
         WHERE o.serie_id = ANY(%(num)s) AND o.nivel = 'pais' AND o.valor IS NOT NULL
           AND o.entidad_id IS NOT NULL AND o.anyo = ANY(%(anios)s)
         ORDER BY o.anyo, o.entidad_id, o.serie_id
    ), d AS (
        SELECT DISTINCT ON (o.anyo, o.entidad_id) o.anyo, o.entidad_id, o.codigo_ine,
               o.valor, o.tipo_dato, o.snapshot_id
          FROM indicadores.observacion o
         WHERE o.serie_id = ANY(%(den)s) AND o.nivel = 'pais' AND o.valor IS NOT NULL
           AND o.entidad_id IS NOT NULL AND o.anyo = ANY(%(anios)s)
         ORDER BY o.anyo, o.entidad_id, o.serie_id
    ), c AS (
        SELECT d.anyo, d.entidad_id, d.codigo_ine, n.valor AS vn, d.valor AS vd,
               coalesce(d.tipo_dato, '') AS tipo_dato,
               greatest(n.snapshot_id::text, d.snapshot_id::text) AS snap
          FROM n JOIN d ON d.anyo = n.anyo AND d.entidad_id = n.entidad_id
         WHERE d.valor > 0
    )"""

_SQL_COCIENTE = _SQL_COCIENTE_BASE + f""", sn AS (
        SELECT c.anyo, w.destino_entidad_id AS destino,
               sum(c.vn * w.peso_origen::float8) AS s, array_agg(w.metodo) AS metodos
          FROM c
          JOIN hist.reparto_peso_de(%(proxy_num)s) w
            ON w.anio = c.anyo AND w.origen_entidad_id = c.entidad_id
         GROUP BY 1, 2
    ), sd AS (
        SELECT c.anyo, w.destino_entidad_id AS destino,
               sum(c.vd * w.peso_origen::float8) AS s,
               least(1, sum(coalesce(w.peso_destino, 0))) AS cobertura,
               count(*)::int AS n_origenes, array_agg(w.metodo) AS metodos,
               jsonb_agg({_ORIGEN_JSON.format(o="c", valor="%(factor)s * c.vn / c.vd")}
                         ORDER BY w.peso_origen DESC, c.entidad_id) AS origenes,
               CASE WHEN count(DISTINCT c.tipo_dato) = 1 THEN min(c.tipo_dato) ELSE '' END
                   AS tipo_dato,
               max(c.snap)::uuid AS snapshot_id, count(DISTINCT c.snap)::int AS n_snapshots
          FROM c
          JOIN hist.reparto_peso_de(%(proxy_den)s) w
            ON w.anio = c.anyo AND w.origen_entidad_id = c.entidad_id
          JOIN geo.entidad e ON e.id = c.entidad_id
         GROUP BY 1, 2
    )
    INSERT INTO _reparto_obs
    SELECT sd.anyo, sd.destino, %(factor)s * sn.s / sd.s, sd.cobertura, sd.n_origenes,
           (SELECT CASE WHEN count(DISTINCT m) = 1 THEN min(m) ELSE 'mixto' END
              FROM unnest(sn.metodos || sd.metodos) m),
           sd.origenes, sd.tipo_dato, sd.snapshot_id, sd.n_snapshots,
           CASE WHEN 'proxy' = ANY(sn.metodos || sd.metodos) THEN %(proxy_json)s::jsonb END
      FROM sd JOIN sn ON sn.anyo = sd.anyo AND sn.destino = sd.destino
     WHERE sd.s > 0
"""

# La autocomprobacion: factor × num / den de cada pais frente al cociente publicado.
_SQL_COMPRUEBA_FACTOR = _SQL_COCIENTE_BASE + """, pc AS (
        SELECT DISTINCT ON (o.anyo, o.entidad_id) o.anyo, o.entidad_id, o.valor
          FROM indicadores.observacion o
         WHERE o.serie_id = ANY(%(pc)s) AND o.nivel = 'pais' AND o.valor IS NOT NULL
           AND o.entidad_id IS NOT NULL AND o.anyo = ANY(%(anios)s)
         ORDER BY o.anyo, o.entidad_id, o.serie_id
    )
    SELECT c.vn, c.vd, pc.valor
      FROM c JOIN pc ON pc.anyo = c.anyo AND pc.entidad_id = c.entidad_id
"""


def _abre_run(cur, bitacora, fila: FilaReparto, runs: list[str]) -> str | None:
    """Un run de `staging.normalization_runs` colgado del snapshot mas alto (o None)."""
    cur.execute("SELECT max(snapshot_id::text) FROM _reparto_obs")
    snap = cur.fetchone()[0]
    if bitacora is None or not snap:
        return None
    cur.execute("SELECT snapshot_hash FROM raw.raw_snapshots WHERE id = %s", (snap,))
    run_id = str(bitacora.open_run(
        fila.source_id, snap, cur.fetchone()[0].strip(), agent_name=AGENTE,
        parser_version=VERSION, mapping_version=VERSION, job_id=ops.job_actual(),
        run_kind="publisher"))
    runs.append(run_id)
    return run_id


def _escribe_obs(cur, fila: FilaReparto, serie_id: int, run_id: str | None,
                 inf: Informe) -> tuple[int, int, int, int]:
    """De `_reparto_obs` a observacion + observacion_reparto, con poda. Devuelve
    (escritas, procedencias, podadas, entidad_discrepa)."""
    # Si algun origen del valor depende de piezas rellenadas, el proxy lo declara:
    # {"imputacion": {"metodo": "densidad_media", "piezas": [...]}} (la ficha puede
    # decir «… (3 provincias estimadas por densidad media)»).
    cur.execute(
        """UPDATE _reparto_obs r
              SET proxy = r.proxy || jsonb_build_object('imputacion', jsonb_build_object(
                              'metodo', x.metodo, 'piezas', x.piezas))
             FROM (SELECT r2.anyo, r2.destino, min(o ->> 'relleno') AS metodo,
                          jsonb_agg(DISTINCT p.pieza ORDER BY p.pieza) AS piezas
                     FROM _reparto_obs r2
                     CROSS JOIN LATERAL jsonb_array_elements(r2.origenes) o
                     CROSS JOIN LATERAL jsonb_array_elements_text(o -> 'piezas_rellenadas')
                                        AS p(pieza)
                    WHERE r2.proxy IS NOT NULL AND o ? 'piezas_rellenadas'
                    GROUP BY 1, 2) x
            WHERE x.anyo = r.anyo AND x.destino = r.destino""")
    cur.execute(
        f"""INSERT INTO indicadores.observacion
                (serie_id, nivel, codigo_ine, periodo, anyo, periodo_codigo,
                 fecha, valor, tipo_dato, snapshot_id, run_id, actualizado_en)
            SELECT %(serie)s, 'pais', 'entidad:id:' || destino, anyo::text, anyo, 'A',
                   NULL, valor, tipo_dato, snapshot_id, %(run)s, now()
              FROM _reparto_obs
            {_CONFLICTO_OBS}""", {"serie": serie_id, "run": run_id})
    escritas = cur.rowcount
    cur.execute(
        """INSERT INTO indicadores.observacion_reparto
               (observacion_id, metodo, cobertura, n_origenes, origenes, proxy)
           SELECT o.id, r.metodo, round(r.cobertura, 6), r.n_origenes, r.origenes, r.proxy
             FROM _reparto_obs r
             JOIN indicadores.observacion o
               ON o.serie_id = %(serie)s AND o.nivel = 'pais'
              AND o.codigo_ine = 'entidad:id:' || r.destino AND o.periodo = r.anyo::text
           ON CONFLICT (observacion_id) DO UPDATE
              SET metodo = EXCLUDED.metodo, cobertura = EXCLUDED.cobertura,
                  n_origenes = EXCLUDED.n_origenes, origenes = EXCLUDED.origenes,
                  proxy = EXCLUDED.proxy, actualizado_en = now()
            WHERE (observacion_reparto.metodo, observacion_reparto.cobertura,
                   observacion_reparto.n_origenes, observacion_reparto.origenes,
                   observacion_reparto.proxy)
                  IS DISTINCT FROM
                  (EXCLUDED.metodo, EXCLUDED.cobertura, EXCLUDED.n_origenes,
                   EXCLUDED.origenes, EXCLUDED.proxy)""", {"serie": serie_id})
    procedencias = cur.rowcount
    # Poda: lo que el reparto ya no produce (un peso purgado, un dato retirado)
    # sobra; su procedencia cae en cascada.
    cur.execute(
        """DELETE FROM indicadores.observacion o
            WHERE o.serie_id = %s
              AND NOT EXISTS (SELECT 1 FROM _reparto_obs r
                               WHERE o.codigo_ine = 'entidad:id:' || r.destino
                                 AND o.periodo = r.anyo::text)""", (serie_id,))
    podadas = cur.rowcount
    # El trigger (133) resuelve entidad_id desde `entidad:id:N`: tiene que dar N.
    cur.execute(
        """SELECT count(*) FROM _reparto_obs r
             JOIN indicadores.observacion o
               ON o.serie_id = %s AND o.nivel = 'pais'
              AND o.codigo_ine = 'entidad:id:' || r.destino AND o.periodo = r.anyo::text
            WHERE o.entidad_id IS DISTINCT FROM r.destino""", (serie_id,))
    discrepa = cur.fetchone()[0]
    if discrepa:
        inf.errores.append(f"{fila.serie_externa}: {discrepa} observaciones con entidad_id "
                           f"distinto del de su codigo entidad:id:N")
    return escritas, procedencias, podadas, discrepa


def _cobertura_anual(cur, series: list[int], anios: list[int], proxy: str) -> dict:
    """Por año: paises con dato, Σ peso_origen medio de esos paises y polities con valor."""
    cur.execute(
        """WITH con_dato AS (
               SELECT DISTINCT o.anyo, o.entidad_id FROM indicadores.observacion o
                WHERE o.serie_id = ANY(%(series)s) AND o.valor IS NOT NULL
                  AND o.entidad_id IS NOT NULL AND o.anyo = ANY(%(anios)s)
           ), suma AS (
               SELECT anio, origen_entidad_id, sum(peso_origen) AS s
                 FROM hist.reparto_peso_de(%(proxy)s) WHERE anio = ANY(%(anios)s) GROUP BY 1, 2
           ), pol AS (SELECT anyo, count(*) AS n FROM _reparto_obs GROUP BY 1)
           SELECT d.anyo, count(*), avg(coalesce(s.s, 0))::float8, coalesce(max(pol.n), 0)
             FROM con_dato d
             LEFT JOIN suma s ON s.anio = d.anyo AND s.origen_entidad_id = d.entidad_id
             LEFT JOIN pol ON pol.anyo = d.anyo
            GROUP BY d.anyo ORDER BY 1""", {"series": series, "anios": anios, "proxy": proxy})
    return {a: (n_o, cob, n_p) for a, n_o, cob, n_p in cur.fetchall()}


def _proxy_de(fila: FilaReparto, proxies: Mapping[str, ProxyBD]) -> ProxyBD | None:
    """El proxy usable de una fila (None si es de area o si su proxy no se puede usar)."""
    if fila.metodo != "proxy":
        return None
    info = proxies.get(fila.proxy_serie)
    return info if info is not None and info.usable else None


def _atribucion_proxy(info: ProxyBD | None) -> str:
    if info is None:
        return ""
    return f" · proxy: {info.atribucion}" + ATRIBUCION_PIEZAS.get(info.proxy.nivel, "")


def materializa(conn, cur, dataset: str, progreso: Callable[[str], None] = print,
                dry_run: bool = False, *, bitacora: pipeline.RunLogger | None = None,
                anios: list[int] | None = None, inf: Informe | None = None,
                runs: list[str] | None = None, metodo: str = "todos",
                ruta_series: Path = CSV_SERIES,
                proxies: Mapping[str, ProxyBD] | None = None) -> dict:
    """Escribe las series repartidas del dataset: fuente_serie, observacion y procedencia.

    El valor de la polity es Σ valor(pais) × peso_origen sobre los paises con dato ese
    año, en SQL (`hist.reparto_peso_de(<proxy de la fila>)`, que ya aplica manual >
    proxy > area y el relleno por area). El `entidad_id` de la observacion origen (lo
    resolvio el trigger al pais actual) es el origen: no se vuelve a resolver por codigo.

    `metodo` elige las filas (`fila_toca`). `proxies` = clave -> ProxyBD (lo calcula
    `repartir`); una fila cuyo proxy no es usable se reparte por area con un aviso.

    `bitacora` None -> `run_id` NULL (dry_run y pruebas: no se deja ni un run en
    `staging.normalization_runs`, que va por una conexion lateral en autocommit y no
    se desharia). Los runs abiertos se añaden a `runs` (los cierra `repartir`, despues
    del COMMIT; si algo revienta antes, los marca `failed`). `dry_run` no cambia nada
    aqui: quien deshace es `repartir`.
    """
    inf = inf if inf is not None else Informe()
    c = Counter()
    runs = runs if runs is not None else []
    filas = filas_del_dataset(cur, dataset, ruta_series)
    por_externa = {f.serie_externa: f for f in filas}
    if proxies is None:
        csv_proxies = lee_proxies()
        proxies = {f.proxy_serie: info_proxy(cur, csv_proxies[f.proxy_serie])
                   for f in filas if f.metodo == "proxy" and f.proxy_serie in csv_proxies}
    for fila in filas:
        if not fila_toca(fila, metodo, por_externa):
            continue
        if fila.metodo == "cociente":
            _materializa_cociente(conn, cur, fila, por_externa, proxies, anios=anios,
                                  bitacora=bitacora, runs=runs, inf=inf, c=c,
                                  progreso=progreso)
            continue
        org = series_origen(cur, fila)
        if not org.ids:
            inf.avisos.append(f"{fila.serie_externa}: no hay series origen "
                              f"({fila.source_id}, {fila.indicador}, {fila.dimensiones_origen})")
            continue
        if org.no_derivables:
            inf.avisos.append(f"{fila.serie_externa}: {org.no_derivables} series origen sin "
                              f"licencia que permita derivar; no se reparte")
            continue
        if len(org.unidades) != 1:
            inf.errores.append(f"{fila.serie_externa}: las series origen mezclan unidades "
                               f"{org.unidades}; no se reparte")
            continue
        info = _proxy_de(fila, proxies)
        if fila.metodo == "proxy" and info is None:
            inf.avisos.append(f"{fila.serie_externa}: su proxy {fila.proxy_serie} no se puede "
                              f"usar; se reparte por area")
        clave = info.proxy.clave if info else ""
        unidad = org.unidades[0]
        entry = pipeline.CatalogEntry(
            source_id=fila.source_id, serie_externa=fila.serie_externa,
            indicador=fila.indicador, nombre=fila.nombre, periodicidad="anual",
            unidad=unidad, unidad_canonica=unidad, dimensiones=fila.dimensiones_destino,
            notes=fila.notes)
        serie = SerieRepartida(
            cod=fila.serie_externa, nombre=fila.nombre, unidad=unidad,
            derivacion=derivacion_de(fila, proxy=info.proxy if info else None),
            licencias=combina_flags(org.flags, info.flags) if info else None)
        serie_id = pipeline._upsert_serie(
            conn, source_id=fila.source_id, serie=serie, entry=entry, url=org.url,
            licencia=org.licencia,
            atribucion=(org.atribucion or "") + ATRIBUCION_REPARTO + _atribucion_proxy(info),
            atribucion_requerida=True)

        anios_fila = anios_con_dato(cur, org.ids)
        if anios is not None:
            anios_fila = sorted(set(anios_fila) & set(anios))
        cur.execute("DROP TABLE IF EXISTS pg_temp._reparto_obs")
        cur.execute(_SQL_TABLA_OBS)
        cur.execute(_SQL_AGREGA, {"series": org.ids, "anios": anios_fila, "proxy": clave,
                                  "proxy_json": Json(info.proxy.resumen()) if info else None})
        cur.execute("SELECT count(*), count(DISTINCT snapshot_id), max(n_snapshots), "
                    "count(*) FILTER (WHERE proxy IS NOT NULL) FROM _reparto_obs")
        n, n_snap, max_snap, n_proxy = cur.fetchone()
        if n_snap and (n_snap > 1 or (max_snap or 0) > 1):
            inf.avisos.append(f"{fila.serie_externa}: las series origen vienen de varios "
                              f"snapshots; cada valor cuelga del mas alto (max)")
        run_id = _abre_run(cur, bitacora, fila, runs)
        escritas, procedencias, podadas, discrepa = _escribe_obs(cur, fila, serie_id, run_id, inf)
        inf.anios[fila.serie_externa] = _cobertura_anual(cur, org.ids, anios_fila, clave)
        cur.execute("DROP TABLE _reparto_obs")

        c["series_repartidas"] += 1
        c[f"obs.{fila.serie_externa}"] = n
        c[f"obs_con_proxy.{fila.serie_externa}"] = n_proxy
        c["observaciones"] += n
        c["observaciones_escritas"] += escritas
        c["procedencias_escritas"] += procedencias
        c["observaciones_podadas"] += podadas
        c["entidad_discrepa"] += discrepa
        progreso(f"   {fila.serie_externa}: {n} valores en {len(anios_fila)} años "
                 f"({escritas} escritos, {podadas} podados, {n_proxy} con proxy) desde "
                 f"{len(org.ids)} series")
    inf.c.update(c)
    return {**c, "runs": runs}


def _resumen_cociente(pn: ProxyBD | None, pd: ProxyBD | None) -> dict | None:
    """El `observacion_reparto.proxy` de un cociente: el proxy comun, o los dos."""
    if pn is None and pd is None:
        return None
    if pn is None or pd is None or pn.proxy.clave == pd.proxy.clave:
        return (pn or pd).proxy.resumen()
    a, b = pn.proxy.resumen(), pd.proxy.resumen()
    return {"clave": f"{a['clave']}/{b['clave']}", "rotulo": f"{a['rotulo']} / {b['rotulo']}",
            "periodo": f"{a['periodo']}/{b['periodo']}",
            "source_id": f"{a['source_id']}/{b['source_id']}"}


def _materializa_cociente(conn, cur, fila: FilaReparto, por_externa: Mapping[str, FilaReparto],
                          proxies: Mapping[str, ProxyBD], *, anios: list[int] | None,
                          bitacora, runs: list[str], inf: Informe, c: Counter,
                          progreso: Callable[[str], None]) -> None:
    """Fase 2: el per capita de la polity como cociente de dos series repartidas.

    No se reparte el per capita (es intensivo): se divide Σ PIB(o)·w_pib(o,d) entre
    Σ pob(o)·w_pob(o,d) sobre los paises con LOS DOS datos ese año, cada operando con
    sus pesos efectivos (su proxy). Antes de escribir se comprueba que factor × PIB /
    pob de cada pais reproduce el per capita que publica la fuente (la celda origen de
    la fila): si no, el factor esta mal y la serie no se escribe.
    """
    num_f, den_f = (por_externa[o] for o in fila.operandos)  # valida_estructura lo garantiza
    num, den, pc = series_origen(cur, num_f), series_origen(cur, den_f), series_origen(cur, fila)
    for nombre, org in (("numerador", num), ("denominador", den), ("origen", pc)):
        if not org.ids:
            inf.avisos.append(f"{fila.serie_externa}: sin series del {nombre}; no se calcula")
            return
        if org.no_derivables:
            inf.avisos.append(f"{fila.serie_externa}: el {nombre} no permite derivar; "
                              f"no se calcula")
            return
    if len(pc.unidades) != 1:
        inf.errores.append(f"{fila.serie_externa}: el origen mezcla unidades {pc.unidades}")
        return
    pn, pd = _proxy_de(num_f, proxies), _proxy_de(den_f, proxies)
    anios_fila = sorted(set(anios_con_dato(cur, num.ids)) & set(anios_con_dato(cur, den.ids)))
    if anios is not None:
        anios_fila = sorted(set(anios_fila) & set(anios))
    params = {"num": num.ids, "den": den.ids, "pc": pc.ids, "anios": anios_fila,
              "factor": fila.factor, "proxy_num": pn.proxy.clave if pn else "",
              "proxy_den": pd.proxy.clave if pd else "",
              "proxy_json": Json(_resumen_cociente(pn, pd)) if (pn or pd) else None}
    cur.execute(_SQL_COMPRUEBA_FACTOR, params)
    n_pares, malos, peor = comprueba_factor(cur.fetchall(), fila.factor)
    c[f"cociente_pares.{fila.serie_externa}"] = n_pares
    if n_pares == 0 or malos:
        inf.errores.append(
            f"{fila.serie_externa}: factor {fila.factor:g} × {num_f.serie_externa} / "
            f"{den_f.serie_externa} no reproduce el per capita publicado ({malos} de {n_pares} "
            f"paises-año fuera de {TOLERANCIA_COCIENTE:g}, error maximo {peor:.3g}); "
            f"no se escribe")
        return
    unidad = pc.unidades[0]
    entry = pipeline.CatalogEntry(
        source_id=fila.source_id, serie_externa=fila.serie_externa, indicador=fila.indicador,
        nombre=fila.nombre, periodicidad="anual", unidad=unidad, unidad_canonica=unidad,
        dimensiones=fila.dimensiones_destino, notes=fila.notes)
    metodos = ["proxy", "area"] if (pn or pd) else ["area"]
    derivacion = {
        "operacion": "reparto", "metodos": metodos,
        "origen": {"source_id": fila.source_id, "indicador": fila.indicador,
                   "dimensiones": fila.dims_origen},
        "formula": FORMULA_COCIENTE,
        "cociente": {"numerador": num_f.serie_externa, "denominador": den_f.serie_externa,
                     "factor": fila.factor, "origenes": "comunes"},
        "pesos": {"numerador": f"hist.reparto_peso_de('{params['proxy_num']}')",
                  "denominador": f"hist.reparto_peso_de('{params['proxy_den']}')"},
    }
    flags = [num.flags, den.flags, pc.flags] + [p.flags for p in (pn, pd) if p is not None]
    serie = SerieRepartida(cod=fila.serie_externa, nombre=fila.nombre, unidad=unidad,
                           derivacion=derivacion, licencias=combina_flags(*flags))
    atrib_proxy = "".join(dict.fromkeys(_atribucion_proxy(p) for p in (pn, pd)))
    serie_id = pipeline._upsert_serie(
        conn, source_id=fila.source_id, serie=serie, entry=entry, url=pc.url,
        licencia=pc.licencia,
        atribucion=(pc.atribucion or "") + ATRIBUCION_REPARTO + atrib_proxy,
        atribucion_requerida=True)
    cur.execute("DROP TABLE IF EXISTS pg_temp._reparto_obs")
    cur.execute(_SQL_TABLA_OBS)
    cur.execute(_SQL_COCIENTE, params)
    cur.execute("SELECT count(*), count(*) FILTER (WHERE proxy IS NOT NULL) FROM _reparto_obs")
    n, n_proxy = cur.fetchone()
    run_id = _abre_run(cur, bitacora, fila, runs)
    escritas, procedencias, podadas, discrepa = _escribe_obs(cur, fila, serie_id, run_id, inf)
    inf.anios[fila.serie_externa] = _cobertura_anual(cur, den.ids, anios_fila,
                                                     params["proxy_den"])
    cur.execute("DROP TABLE _reparto_obs")
    c["series_repartidas"] += 1
    c[f"obs.{fila.serie_externa}"] = n
    c[f"obs_con_proxy.{fila.serie_externa}"] = n_proxy
    c["observaciones"] += n
    c["observaciones_escritas"] += escritas
    c["procedencias_escritas"] += procedencias
    c["observaciones_podadas"] += podadas
    c["entidad_discrepa"] += discrepa
    progreso(f"   {fila.serie_externa}: {n} valores (cociente {num_f.serie_externa}/"
             f"{den_f.serie_externa}, {n_pares} paises-año comprobados) ({escritas} escritos, "
             f"{podadas} podados)")


# ── Comprobaciones para el informe ───────────────────────────────────────────

def comprobaciones(cur, inf: Informe, anio: int = 1500,
                   paises: Iterable[str] = ("ESP", "ITA"),
                   proxies: Iterable[Proxy] = ()) -> None:
    """Las cifras que dicen de un vistazo si el reparto tiene sentido.

    Por area (`hist.v_reparto_peso`) y, por cada proxy usado, sus pesos efectivos en los
    paises de su alcance (`pesos_ESP_1500_<clave>`).
    """
    cur.execute("SELECT count(*) FROM hist.lindes_en(make_date(%s, 7, 1))", (anio,))
    inf.comprobaciones[f"lindes_{anio}"] = cur.fetchone()[0]
    casos = [("", tuple(paises))] + [(p.clave, p.paises or tuple(paises)) for p in proxies]
    for clave, isos in casos:
        sufijo = f"_{clave}" if clave else ""
        cur.execute("""SELECT max(s)::float8 FROM (
                           SELECT sum(peso_origen) AS s FROM hist.reparto_peso_de(%s)
                            GROUP BY anio, origen_entidad_id) x""", (clave,))
        inf.comprobaciones[f"max_suma_peso_origen{sufijo}"] = cur.fetchone()[0]
        for iso in isos:
            cur.execute(
                """SELECT e.nombre, p.peso_origen::float8, p.peso_destino::float8, p.area_km2
                     FROM hist.reparto_peso_de(%s) p
                     JOIN geo.entidad e ON e.id = p.destino_entidad_id
                    WHERE p.anio = %s AND p.origen_entidad_id = (
                          SELECT pe.id FROM geo.entidad pe
                            JOIN world.country wc ON pe.origen_modelo = 'world.country'
                             AND pe.codigo_legacy = wc.id::text
                           WHERE wc.iso_a3 = %s ORDER BY pe.id LIMIT 1)
                    ORDER BY p.peso_origen DESC""", (clave, anio, iso))
            inf.comprobaciones[f"pesos_{iso}_{anio}{sufijo}"] = cur.fetchall()


# ── Orquestacion ─────────────────────────────────────────────────────────────

def repartir(conn: psycopg.Connection, dataset: str = DATASET_POR_DEFECTO, *,
             dry_run: bool = False, sin_areas: bool = False, rehacer_areas: bool = False,
             commit: bool = True, solo_anios: Iterable[int] | None = None,
             metodo: str = "todos", ruta_series: Path = CSV_SERIES,
             ruta_proxies: Path = CSV_PROXIES,
             progreso: Callable[[str], None] = print) -> Informe:
    """Areas -> pesos -> series repartidas de un dataset. Ver el docstring del modulo.

    `metodo`: `todos` (por defecto) hace todos los pasos; `area` solo las areas, los
    pesos por area y las series de area (los pesos proxy NO se recalculan: si los hay,
    queda un aviso para lanzar `--metodo proxy`); `proxy` parte de los pesos de area ya
    escritos y solo mide las piezas, recalcula los pesos proxy y materializa las series
    que los usan (y los cocientes que dependen de ellas).

    `solo_anios` es PARA PRUEBAS: limita la medicion a las lindes que el mapa pinta en
    esos años y los pesos y las series a esos años. Como la serie repartida se poda,
    confirmado borraria el resto de años: usalo con `dry_run` o `commit=False`.
    """
    if metodo not in METODOS_REPARTO:
        raise RepartoError(f"metodo {metodo!r} desconocido ({'|'.join(METODOS_REPARTO)})")
    inf = Informe()
    confirma = commit and not dry_run
    runs: list[str] = []
    with ExitStack() as pila, conn.cursor() as cur:
        bitacora = pila.enter_context(pipeline.run_logger()) if confirma else None
        try:
            _comprueba_migracion(cur)
            _work_mem(cur)
            filas = filas_del_dataset(cur, dataset, ruta_series)
            csv_proxies = lee_proxies(ruta_proxies)
            usados = sorted({f.proxy_serie for f in filas if f.metodo == "proxy"})
            errores, avisos = valida_estructura(
                filas, {k: v for k, v in csv_proxies.items() if k in usados})
            if errores:
                raise RepartoError("catalogo del reparto: " + "; ".join(errores))
            inf.avisos.extend(avisos)
            infos = {k: info_proxy(cur, csv_proxies[k]) for k in usados}
            progreso(f"→ hist-reparto {dataset} ({metodo}): "
                     f"{', '.join(f.serie_externa for f in filas)}"
                     + (f" · proxies {', '.join(usados)}" if usados else ""))
            ids = [i for f in filas if f.metodo != "cociente" for i in series_origen(cur, f).ids]
            anios = anios_con_dato(cur, ids)
            if solo_anios is not None:
                anios = sorted(set(anios) & set(solo_anios))
            solo = lindes_de_anios(cur, anios) if solo_anios is not None else None
            if metodo != "proxy":
                inf.c["paises"] = refresca_pais(cur)
                _confirma(conn, cur, confirma)
                if not sin_areas:
                    _cgaz_temporal(cur)
                    refresca_areas(conn, cur, progreso, rehacer_areas, confirma=confirma,
                                   solo_shapes=solo, inf=inf)
                    refresca_solapes(conn, cur, progreso, rehacer_areas, confirma=confirma,
                                     solo_shapes=solo, inf=inf)
                    cur.execute("DROP TABLE IF EXISTS pg_temp._reparto_cgaz")
                pesos_area(cur, anios, inf, progreso)
            if metodo != "area":
                for clave, info in infos.items():
                    if info.usable and info.proxy.de_piezas:
                        refresca_pieza(cur, info.proxy, inf)
                        _confirma(conn, cur, confirma)
                        if not sin_areas:
                            _piezas_temporal(cur, info.proxy.nivel)
                            refresca_areas_pieza(conn, cur, info.proxy, progreso, rehacer_areas,
                                                 confirma=confirma, solo_shapes=solo, inf=inf)
                            cur.execute("DROP TABLE IF EXISTS pg_temp._reparto_pieza_geom")
                    progreso(f"→ pesos por proxy {clave} …")
                    pesos_proxy_bd(cur, info, anios, inf, progreso)
            elif infos:
                inf.avisos.append("--metodo area no recalcula los pesos proxy "
                                  f"({', '.join(infos)}): lanza --metodo proxy despues")
            materializa(conn, cur, dataset, progreso, dry_run, bitacora=bitacora,
                        anios=anios if solo_anios is not None else None, inf=inf, runs=runs,
                        metodo=metodo, ruta_series=ruta_series, proxies=infos)
            comprobaciones(cur, inf, proxies=[i.proxy for i in infos.values() if i.usable])
            if dry_run:
                conn.rollback()
            elif commit:
                conn.commit()
        except BaseException as exc:
            if bitacora is not None:
                for r in runs:
                    bitacora.fail_run(r, decision_reason=f"{type(exc).__name__}: {exc}",
                                      validations=dict(inf.c))
            raise
        if bitacora is not None:
            for r in runs:
                bitacora.close_run(r, status="published", validations=dict(inf.c))
    if confirma and inf.c["series_repartidas"]:
        try:
            ref = pipeline.refrescar_catalogo(conn)
            progreso(f"✓ catalogo refrescado en {ref.ms / 1000:.1f}s")
        except Exception as exc:  # noqa: BLE001 - los datos ya estan publicados
            conn.rollback()
            inf.avisos.append(f"catalogo NO refrescado ({type(exc).__name__}: {exc}); "
                              f"ejecuta catalogo-refrescar")
    return inf


ANIOS_INFORME = (1, 1000, 1500, 1600, 1700, 1820, 1870, 1913, 1950, 2000, 2022)


def imprime_informe(inf: Informe, salida=sys.stdout) -> None:
    print("✓ " + ", ".join(f"{k}={v}" for k, v in sorted(inf.c.items())), file=salida)
    for serie, por_anio in inf.anios.items():
        if not por_anio:
            continue
        coberturas = [cob for _n, cob, _p in por_anio.values()]
        print(f"   {serie}: {len(por_anio)} años, Σ peso_origen medio de los paises con dato "
              f"{sum(coberturas) / len(coberturas):.3f} (min {min(coberturas):.3f})", file=salida)
        for a in ANIOS_INFORME:
            if a in por_anio:
                n_o, cob, n_p = por_anio[a]
                print(f"      {a:>5}: {n_o:3d} paises con dato, Σ peso medio {cob:.3f}, "
                      f"{n_p} polities con valor", file=salida)
    if inf.corregidos:
        print(f"   {len(inf.corregidos)} grupos (año, origen) con Σ peso_origen > 1 normalizados:",
              file=salida)
        for a, o, s in inf.corregidos[:20]:
            print(f"      {a} origen {o}: Σ {s:.6f}", file=salida)
    if inf.sin_entidad:
        print(f"   {len(inf.sin_entidad)} polities pintadas sin geo.entidad (años):", file=salida)
        for n, k in inf.sin_entidad.most_common(15):
            print(f"      {k:4d}  {n}", file=salida)
    for k, v in inf.comprobaciones.items():
        if isinstance(v, list):
            print(f"   {k}:", file=salida)
            for nombre, po, pd, km2 in v:
                print(f"      {po:.6f}  {nombre}  (peso_destino {pd:.4f}, {km2:,.0f} km2)",
                      file=salida)
        else:
            print(f"   {k}: {v}", file=salida)
    for a in inf.avisos:
        print(f"   AVISO {a}", file=salida)
    for e in inf.errores:
        print(f"   ERROR {e}", file=salida)
