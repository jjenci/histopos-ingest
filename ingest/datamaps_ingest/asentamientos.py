"""Asentamientos del mundo y de la historia: la parte pura de su ingesta.

Tres fuentes alimentan el mapa de puntos además del Nomenclátor del IGN:

  * **Wikidata** (CC0): la espina dorsal. Ciudades actuales e históricas con
    coordenadas, población, país y, cuando las hay, fecha de fundación (P571) y de
    desaparición (P576). Es además quien enlaza con las otras: su P1584 es el id de
    Pleiades y su P772 el código INE del municipio.
  * **Pleiades** (CC-BY 3.0): el mundo antiguo, con periodos de ocupación.
  * **OpenHistoricalMap** (CC0): ciudades y pueblos con `start_date`/`end_date`.

Todo lo que DECIDE algo —qué fecha es un «-0752» de Wikidata, qué clase de lugar es
un `settlement-modern` de Pleiades, qué código canónico lleva cada uno— vive aquí,
sin red ni base de datos, para que los tests lo vean. Los adaptadores de
`sources/` solo descargan y llaman a estas funciones; `load.upsert_lugares` solo
escribe.

LAS FECHAS VAN COMO TEXTO, NO COMO `datetime.date`. Python no tiene años anteriores
al 1 y Postgres sí (`0753-04-21 BC`). Cada extremo es un texto ISO que Postgres lee
con `%s::text::date`: `1453-05-29` o `0753-04-21 BC`. Los años llegan en numeración
ASTRONÓMICA (el año 0 es el 1 a. C., -752 es el 753 a. C.), que es la de Wikidata en
SPARQL (Roma: `-0752-04-13`) y la de OHM; Pleiades da años sueltos con la misma
convención.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field

# ── Fuentes ───────────────────────────────────────────────────────────────────

FUENTE_WIKIDATA = "wikidata_asentamientos"
FUENTE_PLEIADES = "pleiades_places"
FUENTE_OHM = "ohm_openhistoricalmap"

#: La autoridad sobre las FECHAS de existencia (Pleiades, un gazetteer académico del mundo
#: antiguo; Wikidata, que fecha bien las ciudades modernas; OHM, colaborativo y desigual) es
#: dato desde la 186: `raw.fuente_autoridad` con `aspecto = 'fecha'` (`load.autoridad_fechas`).

# ── Fechas ────────────────────────────────────────────────────────────────────

ORDEN_PREC = {"day": 0, "month": 1, "year": 2, "decade": 3, "century": 4,
              "millennium": 5, "periodo": 6, "unknown": 7}

#: Precisión de un `wikibase:timePrecision`.
_PREC_WIKIDATA = {11: "day", 10: "month", 9: "year", 8: "decade", 7: "century", 6: "millennium"}

_RE_ISO = re.compile(r"^([+-]?)(\d{1,6})(?:-(\d{2}))?(?:-(\d{2}))?")


# `ANIO_MINIMO`, `fecha_pg` y `_ultimo_dia` viven en `fechas` (los usa tambien el
# cargador de OpenHistoricalMap); se reexportan aqui para no romper importaciones.
from .fechas import ANIO_MINIMO, _ultimo_dia, fecha_pg  # noqa: E402,F401


@dataclass(frozen=True)
class Intervalo:
    """Un instante incierto: el primer y el último día en que pudo ocurrir."""

    temprano: str
    tardio: str
    precision: str


def intervalo_anios(anio: int, precision: str, mes: int = 1, dia: int = 1) -> Intervalo:
    """El intervalo de un año, mes o día, o de la década/siglo/milenio que lo contiene."""
    if precision == "day":
        f = fecha_pg(anio, mes, dia)
        return Intervalo(f, f, "day")
    if precision == "month":
        ultimo = _ultimo_dia(anio, mes)
        return Intervalo(fecha_pg(anio, mes, 1), fecha_pg(anio, mes, ultimo), "month")
    if precision == "year":
        return Intervalo(fecha_pg(anio, 1, 1), fecha_pg(anio, 12, 31), "year")
    paso = {"decade": 10, "century": 100, "millennium": 1000}.get(precision)
    if paso is None:
        raise ValueError(f"precisión desconocida: {precision!r}")
    ini = (anio // paso) * paso
    return Intervalo(fecha_pg(ini, 1, 1), fecha_pg(ini + paso - 1, 12, 31), precision)


def intervalo_wikidata(valor: str | None, precision: int | str | None) -> Intervalo | None:
    """Un `wikibase:timeValue` de SPARQL (`-0752-04-13T00:00:00Z`) con su precisión.

    Precisión más gruesa que el milenio (millones de años) o un valor ilegible dan
    `None`: no se fecha un asentamiento con la edad de una roca.
    """
    if not valor or precision is None:
        return None
    try:
        prec = _PREC_WIKIDATA.get(int(precision))
    except (TypeError, ValueError):
        return None
    m = _RE_ISO.match(valor)
    if prec is None or not m:
        return None
    anio = int(m.group(2)) * (-1 if m.group(1) == "-" else 1)
    mes = int(m.group(3) or 1) or 1
    dia = int(m.group(4) or 1) or 1
    try:
        return intervalo_anios(anio, prec, mes, dia)
    except ValueError:
        return None


def intervalo_ohm(valor: str | None) -> Intervalo | None:
    """Un `start_date`/`end_date` de OHM: `YYYY`, `YYYY-MM` o `YYYY-MM-DD`, con signo.

    Es `ohm.intervalo` pero en texto, para que los años anteriores al 1 no se pierdan
    (`datetime.date` no los admite y aquel devuelve `unknown`).
    """
    if not valor:
        return None
    m = re.fullmatch(r"(-?)(\d{1,4})(?:-(\d{2}))?(?:-(\d{2}))?", valor.strip())
    if not m:
        return None
    anio = int(m.group(2)) * (-1 if m.group(1) else 1)
    try:
        if m.group(4):
            return intervalo_anios(anio, "day", int(m.group(3)), int(m.group(4)))
        if m.group(3):
            return intervalo_anios(anio, "month", int(m.group(3)))
        return intervalo_anios(anio, "year")
    except (ValueError, calendar.IllegalMonthError):
        return None


def precision_de(*intervalos: Intervalo | None) -> str:
    """La precisión de una vigencia: la más gruesa de los extremos que SE CONOCEN."""
    conocidas = [i.precision for i in intervalos if i is not None]
    if not conocidas:
        return "unknown"
    return max(conocidas, key=lambda p: ORDEN_PREC.get(p, 99))


# ── Relaciones entre lugares ──────────────────────────────────────────────────


@dataclass(frozen=True)
class Relacion:
    """Dos QID que Wikidata da por el MISMO lugar.

    `sucesion`: `a` es la etapa anterior de `b` (Bizancio → Constantinopla). El lugar
    es uno; lo que cambia es el nombre, y el de `a` vale hasta que empieza `b`.
    `mismo`: el mismo lugar con dos elementos a la vez (P460 «se dice que es lo mismo
    que», P1376 «capital de» un municipio que es la propia ciudad).
    """

    tipo: str  # 'sucesion' | 'mismo'
    a: str
    b: str


#: Distancia máxima, en metros, para dar por buena cada relación. P1365/P1366 también
#: unen un municipio con los que absorbió (Madrid sustituye a Chamartín de la Rosa,
#: a 6 km): por eso la sucesión exige que sea el mismo sitio, y no solo «sucesor».
DISTANCIA_RELACION = {"sucesion": 3000, "mismo": 10000}


def relaciones_wikidata(item: str, bindings: list[tuple[str, str]]) -> list[Relacion]:
    """Las relaciones de un QID desde pares (propiedad, QID destino).

    P1365 «sustituye a» X → X sucede… al revés: X es la etapa anterior. P1366
    «sustituido por» Y → Y es la siguiente. P460 y P1376 → el mismo lugar.
    """
    out: list[Relacion] = []
    for prop, otro in bindings:
        if not otro or otro == item:
            continue
        if prop == "P1365":
            out.append(Relacion("sucesion", otro, item))
        elif prop == "P1366":
            out.append(Relacion("sucesion", item, otro))
        elif prop in ("P460", "P1376"):
            out.append(Relacion("mismo", item, otro))
    return out


@dataclass(frozen=True)
class Candidato:
    """Lo que hace falta saber de una entidad para decidir quién sobrevive al fundir."""

    entidad_id: int
    fuente_id: str
    rango: int
    poblacion: int | None


#: Quién sobrevive cuando dos entidades son el mismo lugar: el Nomenclátor (es la
#: geografía oficial de España y lo que cuelga de un municipio), después Wikidata
#: (enlaza todo lo demás), OHM y Pleiades.
PRECEDENCIA_FUSION = {
    "ign_cnig_nomenclator": 0,
    FUENTE_WIKIDATA: 1,
    FUENTE_OHM: 2,
    FUENTE_PLEIADES: 3,
}
FUENTE_IGN = "ign_cnig_nomenclator"


def grupos_de_fusion(
    pares: list[tuple[int, int]],
    sucesiones: list[tuple[int, int]],
    candidatos: dict[int, Candidato],
) -> dict[int, int]:
    """Qué entidad se funde en cuál: `{origen: destino}`.

    Une los pares en grupos (union-find) con una regla: un grupo no puede tener dos
    entidades del Nomenclátor. Son núcleos distintos por definición, y unirlos a
    través de un tercero (dos pueblos homónimos cerca de una ciudad de Wikidata)
    borraría uno de verdad. El par que lo haría se descarta.

    En cada grupo sobrevive, por este orden: la del Nomenclátor; la que no tiene
    sucesora dentro del grupo (Estambul, no Bizancio: el lugar se llama como hoy);
    la de la fuente de más precedencia; la más importante (rango, población); la
    más antigua (id).
    """
    padre: dict[int, int] = {}
    ign: dict[int, bool] = {}

    def raiz(x: int) -> int:
        padre.setdefault(x, x)
        ign.setdefault(x, candidatos[x].fuente_id == FUENTE_IGN if x in candidatos else False)
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    for a, b in [*sucesiones, *pares]:
        if a not in candidatos or b not in candidatos or a == b:
            continue
        ra, rb = raiz(a), raiz(b)
        if ra == rb or (ign[ra] and ign[rb]):
            continue
        padre[rb] = ra
        ign[ra] = ign[ra] or ign[rb]

    # Etapa anterior DENTRO de su grupo: si su sucesora quedó fuera (un par
    # descartado), no hay razón para que ceda el sitio.
    predecesores = {a for a, b in sucesiones if a in padre and b in padre and raiz(a) == raiz(b)}
    grupos: dict[int, list[int]] = {}
    for x in list(padre):
        grupos.setdefault(raiz(x), []).append(x)

    def clave(e: int) -> tuple:
        c = candidatos[e]
        return (
            c.fuente_id != FUENTE_IGN,
            e in predecesores,
            PRECEDENCIA_FUSION.get(c.fuente_id, 9),
            c.rango,
            -(c.poblacion or 0),
            e,
        )

    destino: dict[int, int] = {}
    for miembros in grupos.values():
        if len(miembros) < 2:
            continue
        superviviente = min(miembros, key=clave)
        for e in miembros:
            if e != superviviente:
                destino[e] = superviviente
    return destino


# ── El lugar ──────────────────────────────────────────────────────────────────

#: Las de `geo.asentamiento.clase` que pueden dar estas fuentes. `yacimiento` es un
#: lugar desaparecido o arqueológico; `nucleo`, uno vivo sin rango de ciudad.
CLASES = {"capital_estado", "ciudad", "ciudad_historica", "yacimiento", "nucleo"}


@dataclass
class Lugar:
    """Un asentamiento tal como lo da una fuente, listo para `load.upsert_lugares`."""

    fuente_id: str
    #: Id dentro de la fuente: `Q220`, `423025`, `node/123`.
    origen_id: str
    nombre: str
    lon: float
    lat: float
    clase: str
    poblacion: int | None = None
    poblacion_anio: int | None = None
    #: Serie (año, población) de la fuente, una cifra por año: `geo.asentamiento_poblacion`.
    poblaciones: list[tuple[int, int]] = field(default_factory=list)
    inicio: Intervalo | None = None
    fin: Intervalo | None = None
    #: La fuente dice que SIGUE existiendo (`maxDate` 2100 en Pleiades, sin P576).
    #: Sin fin y sin esto, el final es desconocido y también queda abierto.
    vigente: bool = True
    qid: str | None = None
    pleiades: str | None = None
    #: ISO 3166-1 alfa-3 del país actual (Wikidata P17 → P298).
    pais_iso3: str | None = None
    #: Código INE de municipio (Wikidata P772): casa con la capital del Nomenclátor.
    ine_municipio: str | None = None
    #: (nombre, idioma) adicionales.
    nombres: list[tuple[str, str | None]] = field(default_factory=list)
    #: Relaciones de Wikidata con otros lugares (ver `relaciones_wikidata`).
    relaciones: list[Relacion] = field(default_factory=list)

    @property
    def codigo_canonico(self) -> str:
        """El código con que la app identifica al asentamiento si lo crea ESTA fuente.

        Inmutable: se acuña al crear la entidad. Si luego otra fuente aporta un QID,
        se añade como código secundario y este no cambia (las observaciones colgadas
        de él no se quedan huérfanas).

        Tiene la forma `<esquema>:<codigo>` de la convención de la migración 111
        (`wikidata:Q220`, `pleiades:423025`, `ohm_node:123`): cada prefijo es un esquema
        real de `geo.entidad_codigo`, así que `geo.entidad_por_referencia` lo resuelve
        sin saber nada de asentamientos.
        """
        if self.qid:
            return f"wikidata:{self.qid}"
        if self.fuente_id == FUENTE_PLEIADES:
            return f"pleiades:{self.origen_id}"
        if self.fuente_id == FUENTE_OHM and self.ohm_node:
            return f"ohm_node:{self.ohm_node}"
        return f"{self.fuente_id}:{self.origen_id}"

    @property
    def ohm_node(self) -> str | None:
        """El número de nodo de OHM (`node/123` → `123`), o `None` si no es de OHM."""
        if self.fuente_id != FUENTE_OHM or not self.origen_id.startswith("node/"):
            return None
        return self.origen_id.removeprefix("node/")

    @property
    def precision(self) -> str:
        return precision_de(self.inicio, self.fin)

    def vigencia(self) -> tuple[str | None, str | None]:
        """Extremos de la vigencia POSIBLE `[desde, hasta)`: `None` = sin límite.

        Desde el primer día en que pudo empezar hasta el día siguiente al último en
        que pudo acabar (el extremo superior de un daterange es exclusivo; lo cierra
        la base con `daterange(..., '[]')`).
        """
        return (self.inicio.temprano if self.inicio else None,
                self.fin.tardio if self.fin else None)

    def vigencia_cierta(self) -> tuple[str | None, str | None] | None:
        """Extremos del tramo en que la existencia es SEGURA, o `None` si no lo hay."""
        if self.inicio is None:
            return None
        return (self.inicio.tardio, self.fin.temprano if self.fin else None)


# ── Wikidata ──────────────────────────────────────────────────────────────────

#: Clases de Wikidata que se cargan, por `wdt:P31` directo (el cierre transitivo
#: `P31/P279*` sobre «asentamiento humano» agota el tiempo de WDQS).
CLASES_WIKIDATA = {
    "Q515": "ciudad",               # ciudad
    "Q1549591": "ciudad",           # gran ciudad
    "Q1637706": "ciudad",           # ciudad millonaria
    "Q200250": "ciudad",            # metrópoli
    "Q5119": "ciudad",              # capital
    "Q15661340": "ciudad_historica",  # ciudad antigua
}

_RE_QID = re.compile(r"Q\d+$")


def qid_de(uri: str | None) -> str | None:
    """`http://www.wikidata.org/entity/Q220` → `Q220`."""
    if not uri:
        return None
    m = _RE_QID.search(uri)
    return m.group(0) if m else None


def lugar_wikidata(fila: dict, capitales: set[str]) -> Lugar | None:
    """Un lugar desde la fila ya agregada del adaptador de Wikidata.

    `fila` trae: qid, nombre, lon, lat, clases (QIDs de P31), poblacion,
    poblacion_anio, poblaciones [(año, valor)], inicio (valor, precisión), fin (valor, precisión),
    pais_iso3, pleiades, ine_municipio, nombres. `capitales` son los QIDs que hoy son capital
    de un Estado soberano.
    """
    qid = fila.get("qid")
    if not qid or fila.get("lon") is None or fila.get("lat") is None:
        return None
    clases = {CLASES_WIKIDATA[c] for c in fila.get("clases", ()) if c in CLASES_WIKIDATA}
    if qid in capitales:
        clase = "capital_estado"
    elif "ciudad" in clases:
        clase = "ciudad"
    elif clases:
        clase = "ciudad_historica"
    else:
        return None
    inicio = intervalo_wikidata(*fila["inicio"]) if fila.get("inicio") else None
    fin = intervalo_wikidata(*fila["fin"]) if fila.get("fin") else None
    if fin is not None and clase == "ciudad":
        # Una «ciudad» con fecha de desaparición es, a efectos del mapa, histórica.
        clase = "ciudad_historica"
    return Lugar(
        fuente_id=FUENTE_WIKIDATA,
        origen_id=qid,
        nombre=fila.get("nombre") or qid,
        lon=float(fila["lon"]),
        lat=float(fila["lat"]),
        clase=clase,
        poblacion=fila.get("poblacion"),
        poblacion_anio=fila.get("poblacion_anio"),
        poblaciones=list(fila.get("poblaciones", ())),
        inicio=inicio,
        fin=fin,
        vigente=fin is None,
        qid=qid,
        pleiades=fila.get("pleiades"),
        pais_iso3=fila.get("pais_iso3"),
        ine_municipio=fila.get("ine_municipio"),
        nombres=list(fila.get("nombres", ())),
        relaciones=relaciones_wikidata(qid, list(fila.get("relaciones", ()))),
    )


# ── Pleiades ──────────────────────────────────────────────────────────────────

#: `featureTypes` que son un asentamiento. `settlement-modern` es un núcleo actual
#: sobre el antiguo; `urban` aparece en lugares urbanos sin más.
TIPOS_PLEIADES = {"settlement", "settlement-modern", "urban"}

#: Pleiades cierra los periodos que llegan a hoy en 2099/2100.
ANIO_ABIERTO_PLEIADES = 2050


def lugar_pleiades(fila: dict) -> Lugar | None:
    """Un lugar desde una fila de `pleiades-places-latest.csv`."""
    tipos = {t.strip() for t in (fila.get("featureTypes") or "").split(",") if t.strip()}
    if not tipos & TIPOS_PLEIADES:
        return None
    try:
        lat, lon = float(fila["reprLat"]), float(fila["reprLong"])
    except (KeyError, TypeError, ValueError):
        return None
    pid = (fila.get("id") or "").strip()
    titulo = (fila.get("title") or "").strip()
    if not pid or not titulo:
        return None

    def anio(v: str | None) -> int | None:
        try:
            return int(float(v)) if v not in (None, "") else None
        except ValueError:
            return None

    desde, hasta = anio(fila.get("minDate")), anio(fila.get("maxDate"))
    # Los extremos de Pleiades son los de un PERIODO (arcaico, romano…), no fechas:
    # se guardan como años con precisión «periodo».
    inicio = (Intervalo(fecha_pg(desde, 1, 1), fecha_pg(desde, 12, 31), "periodo")
              if desde is not None else None)
    abierto = hasta is None or hasta >= ANIO_ABIERTO_PLEIADES
    fin = (Intervalo(fecha_pg(hasta, 1, 1), fecha_pg(hasta, 12, 31), "periodo")
           if not abierto else None)
    # Un núcleo moderno sobre el antiguo es una ciudad que sigue viva.
    clase = "ciudad_historica" if tipos & {"urban", "settlement-modern"} else "yacimiento"
    return Lugar(
        fuente_id=FUENTE_PLEIADES,
        origen_id=pid,
        nombre=titulo,
        lon=lon,
        lat=lat,
        clase=clase,
        inicio=inicio,
        fin=fin,
        vigente=abierto,
        pleiades=pid,
    )


# ── OpenHistoricalMap ─────────────────────────────────────────────────────────


def lugar_ohm(elemento: dict) -> Lugar | None:
    """Un lugar desde un nodo de Overpass (`out tags`): `place=city|town` con fechas."""
    tags = elemento.get("tags") or {}
    if tags.get("place") not in ("city", "town"):
        return None
    if elemento.get("type") != "node" or "lat" not in elemento or "lon" not in elemento:
        return None
    nombre = tags.get("name:es") or tags.get("name") or tags.get("name:en")
    if not nombre:
        return None
    inicio = intervalo_ohm(tags.get("start_date"))
    fin = intervalo_ohm(tags.get("end_date"))
    nombres: list[tuple[str, str | None]] = []
    for clave, idioma in (("name", None), ("name:es", "es"), ("name:en", "en")):
        v = tags.get(clave)
        if v and (v, idioma) not in nombres:
            nombres.append((v, idioma))
    pob = tags.get("population")
    # Una ciudad que ya no existe es histórica; un pueblo que ya no existe es un lugar
    # desaparecido (`yacimiento`); uno vivo es un núcleo y lo ordena su población.
    if tags["place"] == "city":
        clase = "ciudad_historica" if fin is not None else "ciudad"
    else:
        clase = "yacimiento" if fin is not None else "nucleo"
    return Lugar(
        fuente_id=FUENTE_OHM,
        origen_id=f"node/{elemento['id']}",
        nombre=nombre,
        lon=float(elemento["lon"]),
        lat=float(elemento["lat"]),
        clase=clase,
        poblacion=int(pob) if pob and pob.isdigit() else None,
        inicio=inicio,
        fin=fin,
        vigente=fin is None,
        qid=qid_de(tags.get("wikidata")),
        nombres=nombres,
    )
