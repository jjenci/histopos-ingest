"""Cliopatria (Seshat Global History Databank): lindes de 3400 a. C. a 2024, CC BY 4.0.

La captura es el zip de un tag fijado (`catalogs/hist_fuentes_versiones.csv`); dentro hay un solo
GeoJSON cuyo nombre cambia entre versiones, así que se busca en la lista del zip. `normaliza` es
pura: sin BD ni red. Lo que no se ve en el código está en `docs/ingesta-cliopatria.md`.

AÑOS. `FromYear` y `ToYear` son enteros inclusivos y astronómicos: el año 0 existe y las filas lo
usan como cualquier otro (Roman Empire -14..0 y luego 1..5). Una fila vale
`[FromYear-01-01, (ToYear+1)-01-01)`, con precisión `year`. `ToYear=2024` es el último año de los
datos, no el final del Estado: se guarda igual y la nota de la unidad lo dice.

TRES CLASES DE FILA:
- Polity base: se carga como linde de su unidad.
- `Type=RELATION`: no se carga, y va al informe. Su geometría es la unión de sus miembros.
- Agrupación (`Components` no vacío, «(British Empire)»): sus filas tampoco son lindes, porque
  dibujarían dos veces lo que ya dibujan sus miembros. Pero `MemberOf` siempre apunta a una de
  ellas, de modo que sí son UNIDADES, sin ninguna linde: es lo que hace falta para guardar
  `member_of` entre unidades. Nunca se casan: sin lindes no hay IoU, y su QID es casi siempre el
  de un miembro.

LOS QID NO SE DAN POR BUENOS. Cliopatria da Q148 a la República de China, Q423 a Corea del Sur y
Q12544 (Bizancio) al Imperio romano. El QID se guarda como `wikidata_fuente` y solo es evidencia si
pasa `valida_qids`, contra un catálogo reducido de Wikidata que está en git
(`catalogs/cliopatria_wikidata.csv`), para que normalizar sea reproducible sin red. Pasar significa
«coherente con Wikipedia y Wikidata», no «es esta polity»: si el campo Wikipedia está igual de mal
que el QID, lo que queda para detectarlo es la clase, las fechas y luego el IoU. Regenerarlo:

    python -m datamaps_ingest.sources.cliopatria catalogo-wikidata <dir con wd_qchunk_*.json> \\
        catalogs/cliopatria_wikidata.csv <AAAA-MM-DD de la descarga>
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import unicodedata
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry import shape

from .. import hist_fuentes as hf
from ..fechas import fecha_pg
from ..hist_fuentes import (
    Captura,
    Codigo,
    EvidenciaIdentidad,
    FilaInforme,
    Fuente,
    Linde,
    Lote,
    Nombre,
    Propuesta,
    Relacion,
    Unidad,
    Vigencia,
)

SOURCE_ID = "cliopatria"
LICENCIA = "CC-BY-4.0"
#: El texto de la semilla de la 160 (un test lo compara), con la versión que se carga de verdad.
ATRIBUCION = ("Cliopatria, Seshat Global History Databank, {version}, CC BY 4.0 — "
              "modificado: simplificado y fechas convertidas")
_VERSION_SEMILLA = "v0.2.1"

FUENTE = Fuente(
    source_id=SOURCE_ID,
    interpretacion="cliopatria",
    titulo="Cliopatria",
    autor="Seshat Global History Databank (Bennett, J. S. et al.)",
    url="https://doi.org/10.5281/zenodo.23128623",
    licencia_spdx=LICENCIA,
    atribucion=ATRIBUCION.format(version=_VERSION_SEMILLA),
    esquema="cliopatria",
    prefijo_src="cliopatria:",
    nota=("Bennett et al., Scientific Data 12, 247 (2025), doi:10.1038/s41597-025-04516-9. Años "
          "astronómicos: los «frame years» de la fuente, no fechas de acontecimientos. El README "
          "llama 3400BCE al -3400: antes del año 1 la cuenta puede ir un año desplazada, menos que "
          "la resolución de los datos."),
    published_year=2025,
)

ESQUEMA_QID = "wikidata_fuente"
ESQUEMA_SESHAT = "seshat"

#: Motivos propios del informe.
MOTIVO_RELATION = "fila_relation"
MOTIVO_AGRUPACION = "agrupacion_con_components"
MOTIVO_SIN_NOMBRE = "sin_nombre"
MOTIVO_FECHAS = "fechas_ilegibles"
MOTIVO_INVERTIDAS = "fechas_invertidas"
MOTIVO_FUERA_DE_RANGO = "fuera_del_rango_de_date"
MOTIVO_SOLAPE = "solape_con_otra_fila_del_mismo_nombre"
MOTIVO_TIPO = "tipo_desconocido"

TIPOS = frozenset({"POLITY", "RELATION"})
#: `date` de Postgres no llega más atrás (4713 a. C., año astronómico -4712). `fecha_pg` acota al
#: 4700 a. C. en silencio: lo anterior no se acota, va al informe.
ANIO_MINIMO = -4699
#: Distancia máxima, en años, entre la vigencia de una unidad y [P571, P576] de su QID: la «frame
#: year» de la fuente y el año de diferencia de su cuenta antes de Cristo. Medido en la v0.2.1: de
#: las 15 unidades que no comparten ningún año con su QID, las que están a 14 años o menos son el
#: mismo Estado (Palmyrene Empire, Cispadane Republic) y las que están a 41 o más son otra cosa
#: (Southern Liang con la dinastía Liang de 502, Republic of Baden con la de 1918). Lo que solo
#: entra por la tolerancia se rebaja a `possible`.
TOLERANCIA_ANIOS = 25
#: Wikidata: ser humano; familia y familia noble. «Dinastía» (Q164950) NO está: son 111 QID, y la
#: mayoría son justo los Estados de los que habla Cliopatria (Lodi, Ghaznávidas, Tughlaq...).
P31_PERSONA = frozenset({"Q5"})
P31_FAMILIA = frozenset({"Q8436", "Q13417114"})


def _clases(texto: str) -> frozenset[str]:
    return frozenset(texto.split())


#: Clases de Wikidata que dicen que el QID no es una unidad política: si el campo Wikipedia está
#: tan mal como el QID, es lo único que delata a Barghawata Conference con Casablanca. No están los
#: yacimientos (Teotihuacan), las regiones históricas (Wallachia) ni los pueblos (Goths): ahí el
#: QID suele ser lo que Cliopatria quiere decir. La lista sale de mirar todas las clases de los QID
#: de la v0.2.1; una clase nueva pasa sin más, así que esto reduce los falsos positivos, no los
#: elimina.
P31_NO_POLITICA = _clases(
    # Asentamientos y municipios.
    "Q515 Q3957 Q532 Q1549591 Q486972 Q7930989 Q51929311 Q2264924 Q702492 Q902814 Q245260 "
    "Q200250 Q208511 Q1306755 Q15284 Q33146843 Q6784672 Q97660032 Q79323854 Q79324274 Q748149 "
    "Q9383952 Q15141632 Q257391 Q15974307 Q85636199 Q42744322 Q21855250 Q108178728 Q3299260 "
    "Q15243209 "
    # Subdivisiones administrativas de un Estado actual.
    "Q5098 Q12479773 Q10742 Q104117291 Q43263 Q41162 Q193556 Q108847708 Q36784 Q937876 Q5283521 "
    "Q10864048 "
    # Guerras, rebeliones, conquistas, tratados y otros sucesos.
    "Q198 Q8465 Q21994376 Q124734 Q6107280 Q467011 Q13418847 Q131569 Q558566 Q815962 Q518554 "
    "Q1361229 "
    # Partidos, facciones, ideologías, organizaciones y unidades militares.
    "Q7278 Q233591 Q1393724 Q12909644 Q2738074 Q7210356 Q43229 Q20642011 Q138796 Q15627509 "
    "Q176799 Q37726 Q781132 Q1543015 Q17127659 Q1530022 "
    # Accidentes geográficos, lenguas y religiones.
    "Q4022 Q47053 Q573344 Q23442 Q572995 Q34770 Q45762 Q1288568 Q33742 Q1192063 Q13414953 "
    "Q111252415 Q19097 Q816321 Q4592997 "
    # Periodos y artículos de historia.
    "Q17524420 Q17544377 Q63313685 Q11514315 Q186081 Q6428674 Q24457356 Q816829 Q15401699 "
    "Q15401633 "
    # Desambiguaciones, listas, apellidos, títulos, cargos, oficios, mitos: nada que pueda serlo.
    "Q4167410 Q17362920 Q80096233 Q13406463 Q101352 Q125258812 Q1326966 Q12552047 Q355567 "
    "Q4164871 Q1052942 Q12827256 Q12737077"
)
#: Pero Wikidata acumula clases: Hamburgo es ciudad y ciudad-Estado, el Imperio aqueménida es
#: periodo y país histórico. Cualquiera de estas salva a las de arriba, no a persona ni a familia.
P31_UNIDAD_POLITICA = _clases(
    "Q3024240 Q3624078 Q6256 Q7275 Q48349 Q417175 Q133442 Q7270 Q1250464 Q1063239 Q164950 "
    "Q12857432 Q50068795 Q836688 Q11876947 Q331644 Q12759805 Q217177 Q189898 Q131401 Q154547 "
    "Q208500 Q353344 Q165116 Q1336152 Q846025 Q133156 Q164142 Q1371288 Q1151405 Q26830017 Q8432 "
    "Q2718886 Q28171280 Q170156 Q43702 Q3932025 Q10711424 Q99541706 Q161243"
)

FALLO_ENWIKI = "enwiki_distinto"
FALLO_PERSONA = "p31_persona"
FALLO_FAMILIA = "p31_familia"
FALLO_NO_POLITICA = "p31_no_politica"
FALLO_VIGENCIA = "vigencia_incompatible"
FALLO_COMPARTIDO = "qid_compartido"
FALLO_SIN_CATALOGO = "sin_datos_de_wikidata"

CATALOGO_WIKIDATA = Path(__file__).resolve().parents[2] / "catalogs" / "cliopatria_wikidata.csv"
COLUMNAS_CATALOGO = ("qid", "enwiki", "p31", "p571", "p576")

_RE_QID = re.compile(r"Q[1-9]\d*")
_RE_GUIONES = re.compile(r"[‐-―−-]")
_RE_ANIO_WD = re.compile(r"([+-]\d+)-")
_RE_FECHA_CRUCE = re.compile(r"(-?\d{1,4})(?:-(\d{2})(?:-(\d{2}))?)?")
#: El `kind` de los cruces de ChronoAtlas → la relación de `hist.equivalencia`.
RELACION_DE_CRUCE = {"same-state": "misma", "dependency": "dependencia_de"}


# ── Captura ───────────────────────────────────────────────────────────────────


def capturar(session: Any, archivo: Path | None, extra: Sequence[Path] = ()) -> Captura:
    """El zip del tag fijado, de disco o de la red. Si el sha256 no coincide, no se ingiere."""
    p = hf.pin(SOURCE_ID)
    status: int | None = None
    if archivo is not None:
        contenido = Path(archivo).read_bytes()
    else:
        r = session.get(p.url)
        contenido, status = r.content, r.status
    return Captura(contenido, p.url, "application/zip", "zip", hf.exige_sha256(contenido, p),
                   http_status=status)


def lee_zip(contenido: bytes) -> list[dict[str, Any]]:
    """Las features del único GeoJSON del zip. Su nombre interno cambia de una versión a otra."""
    with zipfile.ZipFile(io.BytesIO(contenido)) as z:
        nombres = [n for n in z.namelist()
                   if n.lower().endswith(".geojson") and not n.startswith("__MACOSX/")]
        if len(nombres) != 1:
            raise ValueError(f"cliopatria: se espera un GeoJSON en el zip y hay {nombres}")
        return json.loads(z.read(nombres[0]))["features"]


# ── El catálogo reducido de Wikidata ──────────────────────────────────────────


_P31_RELEVANTES = P31_PERSONA | P31_FAMILIA | P31_NO_POLITICA | P31_UNIDAD_POLITICA


@dataclass(frozen=True)
class EntradaWikidata:
    qid: str
    enwiki: str = ""
    #: Solo las clases que deciden algo (`_P31_RELEVANTES`).
    p31: frozenset[str] = frozenset()
    p571: int | None = None    # el año de inicio más antiguo
    p576: int | None = None    # el año de fin más reciente


def catalogo_wikidata(path: Path | None = None) -> dict[str, EntradaWikidata]:
    with (path or CATALOGO_WIKIDATA).open(newline="", encoding="utf-8") as fh:
        lector = csv.DictReader(line for line in fh if not line.startswith("#"))
        if tuple(lector.fieldnames or ()) != COLUMNAS_CATALOGO:
            raise ValueError(f"{CATALOGO_WIKIDATA.name}: cabecera {lector.fieldnames}")
        return {r["qid"]: EntradaWikidata(
            r["qid"], r["enwiki"], frozenset(x for x in r["p31"].split(";") if x),
            int(r["p571"]) if r["p571"] else None, int(r["p576"]) if r["p576"] else None)
            for r in lector}


def _valores(entidad: Mapping[str, Any], propiedad: str) -> list[Any]:
    """Los valores de una propiedad, sin los rechazados por Wikidata ni los «desconocido»."""
    return [s["mainsnak"]["datavalue"]["value"]
            for s in entidad.get("claims", {}).get(propiedad, [])
            if s.get("rank") != "deprecated" and s["mainsnak"].get("snaktype") == "value"]


def _anios(entidad: Mapping[str, Any], propiedad: str) -> list[int]:
    return [int(m[1]) for v in _valores(entidad, propiedad)
            if (m := _RE_ANIO_WD.match(v.get("time", "")))]


def reduce_entidades(entidades: Iterable[Mapping[str, Any]]) -> list[EntradaWikidata]:
    """De las entidades de `wbgetentities` a lo que `valida_qids` necesita, por QID."""
    out = []
    for e in entidades:
        ini, fin = _anios(e, "P571"), _anios(e, "P576")
        out.append(EntradaWikidata(
            e["id"], e.get("sitelinks", {}).get("enwiki", {}).get("title", ""),
            frozenset(v["id"] for v in _valores(e, "P31")) & _P31_RELEVANTES,
            min(ini) if ini else None, max(fin) if fin else None))
    return sorted(out, key=lambda x: int(x.qid[1:]))


def escribe_catalogo(entradas: Iterable[EntradaWikidata], destino: Path, fecha: str) -> int:
    filas = list(entradas)
    with destino.open("w", newline="", encoding="utf-8") as fh:
        fh.write(
            f"# Wikidata (CC0), reducido a lo que comprueba sources/cliopatria.py. Descargado el "
            f"{fecha} con wbgetentities, para los QID de Cliopatria.\n"
            "# p31: solo las clases que deciden algo (persona, familia, lo que no es una unidad "
            "política y lo que sí). p571 y p576: el año más antiguo y el más reciente, sin los "
            "valores rechazados.\n"
            "# No se edita a mano: regenerarlo con `python -m datamaps_ingest.sources.cliopatria "
            "catalogo-wikidata` (docs/ingesta-cliopatria.md).\n")
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLUMNAS_CATALOGO)
        for x in filas:
            w.writerow((x.qid, x.enwiki, ";".join(sorted(x.p31)),
                        "" if x.p571 is None else x.p571, "" if x.p576 is None else x.p576))
    return len(filas)


def regenera_catalogo(directorio: Path, destino: Path, fecha: str) -> int:
    entidades: dict[str, Mapping[str, Any]] = {}
    for f in sorted(directorio.glob("wd_qchunk_*.json")):
        entidades.update(json.loads(f.read_text(encoding="utf-8"))["entities"])
    return escribe_catalogo(reduce_entidades(entidades.values()), destino, fecha)


# ── Filas ─────────────────────────────────────────────────────────────────────


@dataclass
class Fila:
    """Una fila de la fuente, ya leída: lo que el resto del módulo usa de ella."""

    locator: str
    nombre: str
    desde: int
    hasta: int
    tipo: str
    wikipedia: str
    qid: str
    seshat: list[str]
    components: list[str]
    member_of: list[str]
    area: float | None
    geometria: Mapping[str, Any] | None = None

    @property
    def agrupacion(self) -> bool:
        return bool(self.components)


def _lista(valor: Any) -> list[str]:
    """Una lista con `;`, sin vacíos ni repetidos."""
    return list(dict.fromkeys(x for x in (hf.limpia_texto(t) for t in str(valor or "").split(";"))
                              if x))


def _anio(valor: Any) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int | float):
        return None
    return int(valor) if float(valor).is_integer() else None


def vigencia_filas(desde: int, hasta: int) -> Vigencia:
    """[desde-01-01, (hasta+1)-01-01): años inclusivos de la fuente, final exclusivo aquí."""
    a, b = fecha_pg(desde), fecha_pg(hasta + 1)
    return Vigencia(a, a, b, b, "year")


def _detalle(f: Fila) -> dict[str, Any]:
    d: dict[str, Any] = {"tipo": f.tipo, "area_km2": f.area}
    for clave, valor in (("wikipedia", f.wikipedia), ("wikidata_fuente", f.qid),
                         ("seshat", f.seshat), ("components", f.components),
                         ("member_of", f.member_of)):
        if valor:
            d[clave] = valor
    return d


def _lee_filas(features: list[dict[str, Any]]) -> tuple[list[Fila], list[FilaInforme], Counter]:
    """Lo legible, en orden de la fuente; lo que no se puede leer ya va al informe. Consume
    `features`: les quita la geometría."""
    filas: list[Fila] = []
    informe: list[FilaInforme] = []
    c: Counter = Counter()
    vistos: Counter = Counter()

    def locator_unico(base: str) -> str:
        vistos[base] += 1
        return base if vistos[base] == 1 else f"{base}#{vistos[base]}"

    for i, feat in enumerate(features):
        p = feat.get("properties") or {}
        c["filas_leidas"] += 1
        nombre = hf.limpia_texto(p.get("Name"))
        desde, hasta = _anio(p.get("FromYear")), _anio(p.get("ToYear"))
        motivo = ""
        if not nombre:
            motivo = MOTIVO_SIN_NOMBRE
        elif desde is None or hasta is None:
            motivo = MOTIVO_FECHAS
        elif desde > hasta:
            motivo = MOTIVO_INVERTIDAS
        elif desde < ANIO_MINIMO:
            motivo = MOTIVO_FUERA_DE_RANGO
        elif hf.limpia_texto(p.get("Type")) not in TIPOS:
            motivo = MOTIVO_TIPO
        locator = locator_unico(f"{nombre or f'fila {i}'}|{p.get('FromYear')}|{p.get('ToYear')}")
        if motivo:
            c[f"omitidas:{motivo}"] += 1
            informe.append(FilaInforme(locator, "omitida", motivo, nombre=nombre or None,
                                       detalle={"fila": i}))
            continue
        qid = hf.limpia_texto(p.get("Wikidata"))
        if qid and not _RE_QID.fullmatch(qid):
            c["qid_con_forma_rara"] += 1
            qid = ""
        area = p.get("Area")
        tipo, components = hf.limpia_texto(p.get("Type")), _lista(p.get("Components"))
        # Se saca de la feature y no se copia: es lo que más pesa, y sin esto seguiría en memoria
        # hasta el final. Las agrupaciones y las RELATION no la necesitan.
        geometria = feat.pop("geometry", None)
        filas.append(Fila(
            locator, nombre, desde, hasta, tipo, hf.limpia_texto(p.get("Wikipedia")), qid,
            _lista(p.get("SeshatID")), components, _lista(p.get("MemberOf")),
            float(area) if isinstance(area, int | float) else None,
            None if tipo == "RELATION" or components else geometria))
    return filas, informe, c


def _quita_solapes(filas: list[Fila], informe: list[FilaInforme], c: Counter) -> list[Fila]:
    """Dos filas del mismo Name a la vez se pintarían las dos. Se queda la primera y se cuenta.

    La v0.2.1 no tiene ninguna: el README promete una fila por Name y año, y esto lo vigila.
    """
    out: list[Fila] = []
    fin_de: dict[str, int] = {}
    for f in sorted(filas, key=lambda x: (x.nombre, x.desde, x.hasta, x.locator)):
        if f.nombre in fin_de and f.desde <= fin_de[f.nombre]:
            c[f"omitidas:{MOTIVO_SOLAPE}"] += 1
            v = vigencia_filas(f.desde, f.hasta)
            informe.append(FilaInforme(f.locator, "omitida", MOTIVO_SOLAPE, nombre=f.nombre,
                                       start_earliest=v.start_earliest, end_latest=v.end_latest,
                                       detalle=_detalle(f)))
            continue
        fin_de[f.nombre] = f.hasta
        out.append(f)
    return out


def _huecos(filas: Sequence[Fila]) -> list[tuple[int, int]]:
    """Los años (inclusivos) en que el Name desaparece entre dos filas suyas."""
    out = []
    fin: int | None = None
    for f in sorted(filas, key=lambda x: x.desde):
        if fin is not None and f.desde > fin + 1:
            out.append((fin + 1, f.desde - 1))
        fin = f.hasta if fin is None else max(fin, f.hasta)
    return out


# ── Identidad: los QID ────────────────────────────────────────────────────────


def normaliza_titulo(t: str) -> str:
    """Un título de enwiki para compararlo: `_` y espacio, cualquier guion, mayúsculas."""
    return " ".join(_RE_GUIONES.sub("-", t.replace("_", " ")).split()).casefold()


def _anios_de_distancia(desde: int, hasta: int, e: EntradaWikidata) -> int:
    """Lo que separa la unidad de [P571, P576] de su QID: 0 si se tocan. Sin fechas, 0."""
    return max(desde - e.p576 if e.p576 is not None else 0,
               e.p571 - hasta if e.p571 is not None else 0, 0)


def _vigencia_compatible(desde: int, hasta: int, e: EntradaWikidata) -> bool:
    return _anios_de_distancia(desde, hasta, e) <= TOLERANCIA_ANIOS


def _clases_no_politicas(e: EntradaWikidata) -> frozenset[str]:
    return frozenset() if e.p31 & P31_UNIDAD_POLITICA else e.p31 & P31_NO_POLITICA


def valida_qids(
    filas: Sequence[Fila], catalogo: Mapping[str, EntradaWikidata],
) -> tuple[list[EvidenciaIdentidad], list[Propuesta], Counter]:
    """Un QID por cada (Name, QID) de las polities base: evidencia si pasa todo, duda si no.

    Comprueba, en este orden: (a) el enwiki del QID es el campo Wikipedia de alguna de sus filas,
    (b) P31 no es persona ni familia, ni algo que no sea una unidad política, (c) la vigencia es
    compatible con P571/P576, y (d) ningún otro Name base declara ese QID. La evidencia vale para
    las filas que pasan (a), y (c) se mide en esas: el Spanish Empire de 1808 a 1874, con
    Wikipedia=«History of Spain (1808–1874)», no entra en la suya.

    Lo que pasa es «coherente», no «es esta polity»: Hashemite Arab Federation con Arab Iraq pasa.
    Quien decide al final es `resuelve_identidad`, con la geometría.

    Solo van en `candidatos` el QID declarado: una duda bloquea casar por nombre con lo que nombra,
    y lo que `qid_por_wikipedia` sugiere suele ser justo el destino bueno.
    """
    pares: dict[tuple[str, str], list[Fila]] = defaultdict(list)
    nombres_de: dict[str, set[str]] = defaultdict(set)
    for f in filas:
        if f.qid:
            pares[(f.nombre, f.qid)].append(f)
            nombres_de[f.qid].add(f.nombre)
    por_titulo = {normaliza_titulo(e.enwiki): e.qid for e in catalogo.values() if e.enwiki}

    evidencias: list[EvidenciaIdentidad] = []
    propuestas: list[Propuesta] = []
    c: Counter = Counter()
    c["qid_pares"] = len(pares)
    for (nombre, qid), lista in sorted(pares.items()):
        e = catalogo.get(qid)
        desde, hasta = min(x.desde for x in lista), max(x.hasta for x in lista)
        wikipedias = sorted({x.wikipedia for x in lista if x.wikipedia})
        fallos: list[str] = []
        coinciden: list[Fila] = []
        if e is None:
            fallos.append(FALLO_SIN_CATALOGO)
        else:
            titulo = normaliza_titulo(e.enwiki)
            coinciden = [x for x in lista if titulo and normaliza_titulo(x.wikipedia) == titulo]
            if not coinciden:
                fallos.append(FALLO_ENWIKI)
            if e.p31 & P31_PERSONA:
                fallos.append(FALLO_PERSONA)
            if e.p31 & P31_FAMILIA:
                fallos.append(FALLO_FAMILIA)
            if _clases_no_politicas(e):
                fallos.append(FALLO_NO_POLITICA)
            filas_vigencia = coinciden or lista
            desde_v = min(x.desde for x in filas_vigencia)
            hasta_v = max(x.hasta for x in filas_vigencia)
            if not _vigencia_compatible(desde_v, hasta_v, e):
                fallos.append(FALLO_VIGENCIA)
        otros = sorted(nombres_de[qid] - {nombre})
        if otros:
            fallos.append(FALLO_COMPARTIDO)
        if not fallos:
            c["qid_verificados"] += 1
            distancia = _anios_de_distancia(desde_v, hasta_v, e)
            vigencia_txt = (f"a {distancia} años de P571/P576, dentro de la tolerancia" if distancia
                            else "vigencia que toca P571/P576")
            evidencias.append(EvidenciaIdentidad(
                nombre, f"wikidata:{qid}", "qid_verificado",
                f"QID declarado por Cliopatria y coherente con Wikipedia y Wikidata: enwiki "
                f"«{e.enwiki}» igual a su campo Wikipedia, clase compatible con una unidad "
                f"política, {vigencia_txt}, y ningún otro Name lo usa.",
                licencia=LICENCIA,
                vigencia=vigencia_filas(desde_v, hasta_v),
                confidence="possible" if distancia else "probable"))
            continue
        c["qid_sospechosos"] += 1
        for x in fallos:
            c[f"qid_fallo:{x}"] += 1
        evidencia: dict[str, Any] = {"qid": qid, "fallos": fallos, "wikipedia": wikipedias,
                                     "anios": [desde, hasta]}
        if e is not None:
            evidencia.update(enwiki=e.enwiki, p31=sorted(e.p31), p571=e.p571, p576=e.p576)
        if otros:
            evidencia["compartido_con"] = otros
            # El dueño probable: el único de los que lo comparten cuyo Wikipedia coincide. Para
            # quien revise: la regla no lo acepta sola, pero así se sabe de un vistazo.
            if fallos == [FALLO_COMPARTIDO] and not any(
                    normaliza_titulo(x.wikipedia) == titulo
                    for x in filas if x.qid == qid and x.nombre != nombre):
                evidencia["unico_cuyo_wikipedia_coincide"] = True
                c["qid_compartido_con_dueno_claro"] += 1
        sugeridos = sorted({por_titulo[t] for w in wikipedias
                            if (t := normaliza_titulo(w)) in por_titulo} - {qid})
        if sugeridos:
            evidencia["qid_por_wikipedia"] = sugeridos
        propuestas.append(Propuesta(nombre, "qid_sospechoso", _motivo_qid(qid, fallos, e, otros),
                                    [qid], evidencia))
    return evidencias, propuestas, c


def _motivo_qid(qid: str, fallos: Sequence[str], e: EntradaWikidata | None,
                otros: Sequence[str]) -> str:
    textos = {
        FALLO_ENWIKI: f"su enwiki es «{e.enwiki}» y no el campo Wikipedia" if e else "",
        FALLO_PERSONA: "Wikidata dice que es una persona",
        FALLO_FAMILIA: "Wikidata dice que es una familia",
        FALLO_NO_POLITICA: ("Wikidata dice que no es una unidad política ("
                            + ", ".join(sorted(_clases_no_politicas(e))) + ")") if e else "",
        FALLO_VIGENCIA: (f"P571/P576 ({e.p571}, {e.p576}) a más de {TOLERANCIA_ANIOS} años de la "
                         "unidad") if e else "",
        FALLO_COMPARTIDO: f"lo usan también otros {len(otros)} Name",
        FALLO_SIN_CATALOGO: "no está en el catálogo de Wikidata",
    }
    return f"{qid}: " + "; ".join(textos[x] for x in fallos)


# ── Normalización ─────────────────────────────────────────────────────────────


def _unidad(nombre: str, filas: Sequence[Fila], ultimo_anio: int,
            sin_destino: Sequence[str]) -> Unidad:
    """La vigencia es el casco de sus filas; los huecos solo se ven en sus lindes y en la nota."""
    v = vigencia_filas(min(f.desde for f in filas), max(f.hasta for f in filas))
    notas: list[str] = []
    if filas[0].agrupacion:
        notas.append("Agrupación de Cliopatria: unidad sin lindes propias, sus filas son la unión "
                     "de sus miembros.")
    huecos = _huecos(filas)
    if huecos:
        notas.append("Sin filas en los años " + ", ".join(f"{a}..{b}" for a, b in huecos) + ".")
    if max(f.hasta for f in filas) == ultimo_anio:
        notas.append(f"{ultimo_anio} es el último año de los datos, no el final del Estado.")
    if sin_destino:
        notas.append("MemberOf sin unidad en esta versión: " + "; ".join(sin_destino) + ".")
    codigos: dict[tuple[str, str], Codigo] = {}
    for f in filas:
        if f.qid:
            codigos[(ESQUEMA_QID, f.qid)] = Codigo(
                ESQUEMA_QID, f.qid, nota="Lo que declara Cliopatria, sin verificar.")
        for s in f.seshat:
            codigos[(ESQUEMA_SESHAT, s)] = Codigo(ESQUEMA_SESHAT, s)
    return Unidad(nombre, [Nombre(nombre, primario=True)], v, kind="dataset_unit",
                  codigos=[codigos[k] for k in sorted(codigos)], nota=" ".join(notas))


def _relaciones(filas: Sequence[Fila], unidades: set[str]) -> tuple[list[Relacion],
                                                                    dict[str, list[str]], Counter]:
    """`member_of` entre unidades. Filas contiguas con el mismo destino son un solo tramo.

    Lo que no apunta a una unidad queda en la nota de la que lo declara (`MemberOf` de la v0.2.1
    resuelve siempre, pero una versión nueva no tiene por qué).
    """
    tramos: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    sin_destino: dict[str, set[str]] = defaultdict(set)
    c: Counter = Counter()
    for f in sorted(filas, key=lambda x: (x.nombre, x.desde)):
        for g in f.member_of:
            if g not in unidades:
                c["member_of_sin_destino"] += 1
                sin_destino[f.nombre].add(g)
            elif g == f.nombre:
                c["member_of_reflexivo"] += 1
            else:
                lista = tramos[(f.nombre, g)]
                if lista and lista[-1][1] + 1 == f.desde:
                    lista[-1] = (lista[-1][0], f.hasta)
                else:
                    lista.append((f.desde, f.hasta))
    out = [Relacion(s, o, "member_of", f"cliopatria:member_of:{s}|{o}|{a}", vigencia_filas(a, b))
           for (s, o), lista in sorted(tramos.items()) for a, b in lista]
    c["relaciones_member_of"] = len(out)
    return out, {k: sorted(v) for k, v in sin_destino.items()}, c


def _components_sin_member_of(filas: Sequence[Fila]) -> int:
    """Referencias de `Components` que no tienen su `MemberOf` en ninguna fila coetánea.

    Solo se cuentan: el encargo guarda `MemberOf`, y las pocas que faltan son de la v0.2.1 misma
    («(Warring States China)» de -480 con Xu, Wey, Yue...).
    """
    por_nombre: dict[str, list[Fila]] = defaultdict(list)
    for f in filas:
        por_nombre[f.nombre].append(f)
    n = 0
    for g in (f for f in filas if f.agrupacion):
        for m in g.components:
            if not any(g.nombre in r.member_of and r.desde <= g.hasta and r.hasta >= g.desde
                       for r in por_nombre.get(m, ())):
                n += 1
    return n


def slug_chronoatlas(nombre: str) -> str:
    """El `slugify` de scripts/import-cliopatria.ts de ChronoAtlas, sin el prefijo."""
    t = re.sub(r"[̀-ͯ]", "", unicodedata.normalize("NFKD", nombre)).lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def _reparada(geometria: Mapping[str, Any] | None) -> bool:
    try:
        return bool(geometria) and not shapely.is_valid(shape(geometria))
    except Exception:  # shapely: lo que no se puede ni construir ya lo rechaza normaliza_geometria
        return False


def normaliza(captura: Captura) -> Lote:
    """Puro, sin BD ni red (el catálogo de Wikidata está en git)."""
    return normaliza_features(lee_zip(captura.contenido), captura.sha256)


def normaliza_features(features: list[dict[str, Any]], sha: str = "",
                       catalogo: Mapping[str, EntradaWikidata] | None = None) -> Lote:
    filas, informe, c = _lee_filas(features)
    filas = _quita_solapes(filas, informe, c)
    ultimo_anio = max((f.hasta for f in filas), default=0)

    con_lindes = [f for f in filas if f.tipo != "RELATION" and not f.agrupacion]
    agrupaciones = [f for f in filas if f.tipo != "RELATION" and f.agrupacion]
    relaciones_fuente = [f for f in filas if f.tipo == "RELATION"]
    c["filas_polity_base"] = len(con_lindes)
    c["filas_agrupacion"] = len(agrupaciones)
    c["filas_relation"] = len(relaciones_fuente)

    por_unidad: dict[str, list[Fila]] = defaultdict(list)
    for f in con_lindes + agrupaciones:
        por_unidad[f.nombre].append(f)
    nombres_agrupacion = {f.nombre for f in agrupaciones}
    c["unidades_agrupacion"] = len(nombres_agrupacion)
    c["unidades_base"] = len(por_unidad) - len(nombres_agrupacion)

    relaciones, sin_destino, c_rel = _relaciones(con_lindes + agrupaciones, set(por_unidad))
    c.update(c_rel)
    c["components_sin_member_of"] = _components_sin_member_of(con_lindes + agrupaciones)

    p = hf.pin(SOURCE_ID)
    lote = Lote(version=p.version, relaciones=relaciones, informe=informe, contadores=c,
                atribucion=ATRIBUCION.format(version=p.version),
                version_ref={"tag": p.version, "commit": p.ref, "sha256": sha or p.sha256})
    for nombre, lista in sorted(por_unidad.items()):
        lote.unidades.append(_unidad(nombre, lista, ultimo_anio, sin_destino.get(nombre, ())))
        huecos = len(_huecos(lista))
        c["huecos_mismo_nombre"] += huecos
        c["unidades_con_huecos"] += huecos > 0

    con_linde: set[str] = set()
    for f in sorted(con_lindes, key=lambda x: (x.nombre, x.desde)):
        v = vigencia_filas(f.desde, f.hasta)
        if _reparada(f.geometria):
            c["geometrias_reparadas"] += 1
        ewkb, motivo = hf.normaliza_geometria(f.geometria)
        f.geometria = None
        if ewkb is None:
            c["filas_rechazadas"] += 1
            informe.append(FilaInforme(f.locator, "rechazada", motivo, nombre=f.nombre,
                                       unidad=f.nombre, start_earliest=v.start_earliest,
                                       end_latest=v.end_latest, detalle=_detalle(f)))
            continue
        con_linde.add(f.nombre)
        lote.lindes.append(Linde(f.nombre, f"cliopatria:{f.locator}", f.locator, ewkb, v,
                                 certainty="approximate", boundary_kind="linear",
                                 confidence="probable", evidence_kind="reconstructed"))
        informe.append(FilaInforme(f.locator, "cargada", nombre=f.nombre, unidad=f.nombre,
                                   start_earliest=v.start_earliest, end_latest=v.end_latest,
                                   detalle=_detalle(f)))
    c["unidades_base_sin_linde"] = c["unidades_base"] - len(con_linde)

    for f in agrupaciones + relaciones_fuente:
        v = vigencia_filas(f.desde, f.hasta)
        es_relation = f.tipo == "RELATION"
        motivo = MOTIVO_RELATION if es_relation else MOTIVO_AGRUPACION
        c[f"omitidas:{motivo}"] += 1
        informe.append(FilaInforme(f.locator, "omitida", motivo, nombre=f.nombre,
                                   unidad=None if es_relation else f.nombre,
                                   start_earliest=v.start_earliest, end_latest=v.end_latest,
                                   detalle=_detalle(f)))

    catalogo = catalogo_wikidata() if catalogo is None else catalogo
    evidencias, propuestas, c_qid = valida_qids(con_lindes, catalogo)
    lote.identidad, lote.propuestas = evidencias, propuestas
    c.update(c_qid)

    # Como su import: solo los Name base, sin prefijo. Dos Name con el mismo slug (Han y Hán) son
    # una colisión que allí se fundió: aquí no se adivina, y `carga_extra` lo cuenta.
    slugs: dict[str, list[str]] = defaultdict(list)
    for nombre in sorted({f.nombre for f in con_lindes}):
        slugs[slug_chronoatlas(nombre)].append(nombre)
    # Solo si hay algo: `extra` cuenta para `_lote_vacio`, y un fichero que ya no se entiende tiene
    # que hacer saltar el freno, no pasar por un lote con contenido.
    if slugs:
        lote.extra["slugs"] = dict(slugs)
    return lote


# ── Los cruces de ChronoAtlas ─────────────────────────────────────────────────


@dataclass(frozen=True)
class Cruce:
    ref_origen: str
    ref_destino: str
    tipo: str
    por_que: str = ""
    desde: str = ""
    hasta: str = ""
    revisado: bool = False
    licencia: str = LICENCIA
    version: str = ""


@dataclass
class ResultadoCruces:
    evidencias: list[EvidenciaIdentidad] = field(default_factory=list)
    contadores: Counter = field(default_factory=Counter)


def _fecha_cruce(t: str) -> str | None:
    """Un año o una fecha de su YAML (`1919-05-01`, `-0040`) en texto de Postgres, o `None`."""
    m = _RE_FECHA_CRUCE.fullmatch(t)
    if m is None:
        return None
    return fecha_pg(int(m[1]), int(m[2] or 1), int(m[3] or 1))


def evidencias_de_cruces(cruces: Iterable[Cruce],
                         slugs: Mapping[str, Sequence[str]]) -> ResultadoCruces:
    """De las filas de `staging.hist_cruce` a evidencias. Puro.

    Sus cruces son de la v0.2.0: un slug que ya no existe se cuenta y no se usa, y uno que ahora
    nombra a dos Name (Han y Hán) tampoco.
    """
    r = ResultadoCruces()
    c = r.contadores
    for x in cruces:
        c["cruces_leidos"] += 1
        slug = x.ref_origen.removeprefix("cliopatria-")
        nombres = slugs.get(slug, ())
        if not nombres:
            c["cruces_slug_perdido"] += 1
            continue
        if len(nombres) > 1:
            c["cruces_slug_ambiguo"] += 1
            continue
        if not hf.RE_DESTINO.fullmatch(x.ref_destino):
            c["cruces_destino_sin_resolver"] += 1
            continue
        relacion = RELACION_DE_CRUCE.get(x.tipo)
        if relacion is None:
            c["cruces_tipo_desconocido"] += 1
            continue
        a, b = _fecha_cruce(x.desde), _fecha_cruce(x.hasta)
        if (x.desde and a is None) or (x.hasta and b is None):
            c["cruces_fecha_ilegible"] += 1
            continue
        vigencia = None if a is None and b is None else Vigencia(a, a, b, b, "day")
        c["cruces_usados"] += 1
        r.evidencias.append(EvidenciaIdentidad(
            nombres[0], x.ref_destino, "cruce_chronoatlas",
            f"ChronoAtlas {x.version}: {x.por_que}".strip(), relacion=relacion,
            licencia=x.licencia, vigencia=vigencia,
            confidence="probable" if x.revisado else "possible"))
    return r


def _quita_contradicciones(lote: Lote, por_codigo: Mapping[str, list[str]],
                           tramo_de: Callable[[EvidenciaIdentidad, str], hf._Tramo],
                           c: Counter) -> None:
    """Un cruce `misma` y un QID verificado que nombran polities distintas a la vez: lo decide una
    persona.

    Sin esto, `resuelve_identidad` lo presentaría como una fusión de dos polities de OHM, y lo que
    hay en duda es a cuál se refiere la unidad. Ninguna de las dos se acepta: el nombre todavía
    puede casarla con otra, y la duda bloquea estas dos. «A la vez» lo dice `tramo_de`, donde
    coinciden unidad, polity y evidencia, porque los cruces no traen fechas: una polity y su
    sucesora, en tiempos distintos, son dos tramos, como en French Indochina.
    """
    def chocan(q: EvidenciaIdentidad, x: EvidenciaIdentidad) -> bool:
        a, b = por_codigo.get(q.destino, []), por_codigo.get(x.destino, [])
        return (bool(a and b) and not set(a) & set(b)
                and any(tramo_de(q, d).solapa(tramo_de(x, e)) for d in a for e in b))

    por_unidad: dict[str, list[EvidenciaIdentidad]] = defaultdict(list)
    for ev in lote.identidad:
        if ev.relacion == "misma":
            por_unidad[ev.unidad].append(ev)
    fuera: set[int] = set()
    for unidad, lista in sorted(por_unidad.items()):
        qids = [e for e in lista if e.metodo == "qid_verificado"]
        cruces = [e for e in lista if e.metodo == "cruce_chronoatlas"]
        malos = [(q, x) for q in qids for x in cruces if chocan(q, x)]
        if not malos:
            continue
        for q, x in malos:
            fuera.update((id(q), id(x)))
        c["cruces_contradictorios"] += 1
        evidencias = sorted({e.destino for par in malos for e in par})
        lote.propuestas.append(Propuesta(
            unidad, "cruce_contradictorio",
            "el cruce de ChronoAtlas y el QID verificado nombran polities distintas",
            evidencias, {"textos": sorted({e.texto for par in malos for e in par})}))
    lote.identidad = [e for e in lote.identidad if id(e) not in fuera]


def _anota_dudas_con_cruce(lote: Lote, por_codigo: Mapping[str, list[str]], c: Counter) -> None:
    """Un QID en duda que nombra la polity a la que también llega un cruce `misma` de esa unidad.

    La duda sigue ahí (el QID lo comparten dos Name, y el cruce no cambia eso), pero quien revise
    tiene que verlo: si no, ve el QID en duda y la equivalencia a ese destino sin nada que los una.
    """
    cruces: dict[str, list[EvidenciaIdentidad]] = defaultdict(list)
    for ev in lote.identidad:
        if ev.metodo == "cruce_chronoatlas" and ev.relacion == "misma":
            cruces[ev.unidad].append(ev)
    for p in lote.propuestas:
        if p.tipo != "qid_sospechoso":
            continue
        polities = {d for q in p.candidatos for d in por_codigo.get(f"wikidata:{q}", [])}
        destinos = sorted({x.destino for x in cruces.get(p.unidad, ())
                           if polities & set(por_codigo.get(x.destino, []))})
        if destinos:
            p.evidencia["cruce_al_mismo_destino"] = destinos
            c["qid_en_duda_con_cruce_al_mismo_destino"] += 1


def carga_extra(cur, f: Fuente, lote: Lote, afs: Any, claves: Mapping[str, str],
                c: Counter) -> None:
    """Los cruces que ChronoAtlas publicó en staging. Tabla vacía: se carga igual, sin ellos."""
    cur.execute(
        """SELECT ref_origen, ref_destino, tipo, por_que, desde, hasta, revisado, licencia, version
             FROM staging.hist_cruce WHERE dataset = %s
            ORDER BY ref_origen, ref_destino, tipo, desde, hasta""", (SOURCE_ID,))
    r = evidencias_de_cruces((Cruce(*fila) for fila in cur.fetchall()), lote.extra.get("slugs", {}))
    c.update(r.contadores)
    if not r.evidencias:
        return
    lote.identidad = [*lote.identidad, *r.evidencias]
    por_codigo = hf._destinos_por_codigo(cur)
    tramos = hf._tramos_polities(cur)

    def tramo_de(ev: EvidenciaIdentidad, destino: str) -> hf._Tramo:
        tramo = tramos[claves[ev.unidad]].corta(tramos[destino])
        if ev.vigencia is None:
            return tramo
        return tramo.corta(hf._tramo_de_vigencia(cur, ev.vigencia))

    _quita_contradicciones(lote, por_codigo, tramo_de, c)
    _anota_dudas_con_cruce(lote, por_codigo, c)


def _main(args: Sequence[str]) -> int:
    if len(args) != 4 or args[0] != "catalogo-wikidata":
        print("uso: python -m datamaps_ingest.sources.cliopatria catalogo-wikidata "
              "<dir con wd_qchunk_*.json> <destino.csv> <AAAA-MM-DD>", file=sys.stderr)
        return 2
    n = regenera_catalogo(Path(args[1]), Path(args[2]), args[3])
    print(f"{n} QID en {args[2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
