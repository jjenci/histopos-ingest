"""Descarga de asentamientos del mundo: Wikidata, Pleiades y OpenHistoricalMap.

Solo red y forma: lo que decide algo (fechas, clases, códigos) está en
`datamaps_ingest.asentamientos`, que se prueba sin red. Cada función devuelve los
bytes crudos (para el raw lake) y los `Lugar` ya traducidos.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
from collections import defaultdict
from collections.abc import Callable

from ..asentamientos import (
    CLASES_WIKIDATA,
    Lugar,
    lugar_ohm,
    lugar_pleiades,
    lugar_wikidata,
    qid_de,
)
from ..net import PoliteSession

URL_WDQS = "https://query.wikidata.org/sparql"
URL_PLEIADES = "https://atlantides.org/downloads/pleiades/dumps/pleiades-places-latest.csv.gz"
URL_OVERPASS_OHM = "https://overpass-api.openhistoricalmap.org/api/interpreter"

#: QIDs por consulta de detalle. WDQS corta a los 60 s; 250 entidades con tres
#: OPTIONAL pesados se quedan muy por debajo.
LOTE_WIKIDATA = 250


class FuenteNoDisponibleError(RuntimeError):
    """La fuente respondió, pero no con lo que se esperaba."""


def _json(resp, que: str) -> dict:
    if resp.status != 200:
        raise FuenteNoDisponibleError(f"{que}: HTTP {resp.status}")
    try:
        return json.loads(resp.content)
    except ValueError as exc:
        raise FuenteNoDisponibleError(f"{que}: la respuesta no es JSON") from exc


def _sparql(session: PoliteSession, consulta: str) -> list[dict]:
    resp = session.post(URL_WDQS, data={"query": consulta, "format": "json"})
    return _json(resp, "WDQS")["results"]["bindings"]


def _v(b: dict, k: str) -> str | None:
    return b[k]["value"] if k in b else None


# ── Wikidata ──────────────────────────────────────────────────────────────────


def consultar_wikidata(
    session: PoliteSession,
    *,
    limite: int | None = None,
    progreso: Callable[[str], None] = lambda _m: None,
) -> tuple[bytes, list[Lugar]]:
    """Las ciudades de Wikidata (`CLASES_WIKIDATA`) con su detalle.

    Cuatro pasadas: la lista (clase y coordenadas en la Tierra), las capitales de
    Estado, y por lotes el detalle (nombres, país, Pleiades, INE) y las fechas y la
    población. Partidas así porque juntas multiplican filas (cada censo por cada
    nombre) y WDQS corta.
    """
    clases = " ".join(f"wd:{q}" for q in CLASES_WIKIDATA)
    lista = _sparql(session, f"""
        SELECT ?item ?clase ?lat ?lon WHERE {{
          VALUES ?clase {{ {clases} }}
          ?item wdt:P31 ?clase ;
                p:P625/psv:P625 [ wikibase:geoLatitude ?lat ; wikibase:geoLongitude ?lon ;
                                  wikibase:geoGlobe wd:Q2 ] .
        }}""")
    filas: dict[str, dict] = {}
    for b in lista:
        qid = qid_de(_v(b, "item"))
        if not qid:
            continue
        f = filas.setdefault(qid, {"qid": qid, "clases": set(), "nombres": []})
        f["clases"].add(qid_de(_v(b, "clase")))
        # Varias coordenadas: la primera. Son el mismo sitio con más o menos decimales.
        if "lat" not in f:
            f["lat"], f["lon"] = float(_v(b, "lat")), float(_v(b, "lon"))
    qids = sorted(filas, key=lambda q: int(q[1:]))
    if limite:
        qids = qids[:limite]
    progreso(f"   {len(filas)} ciudades en Wikidata; detalle de {len(qids)}")

    capitales = {
        qid_de(_v(b, "cap"))
        for b in _sparql(session, """
            SELECT DISTINCT ?cap WHERE { ?pais wdt:P31 wd:Q3624078 ; wdt:P36 ?cap . }""")
    }

    crudo: dict[str, list] = {"lista": lista, "detalle": [], "fechas": [], "relaciones": []}
    for n, ini in enumerate(range(0, len(qids), LOTE_WIKIDATA)):
        lote = qids[ini:ini + LOTE_WIKIDATA]
        valores = " ".join(f"wd:{q}" for q in lote)
        detalle = _sparql(session, f"""
            SELECT ?item ?es ?en ?iso3 ?pleiades ?ine WHERE {{
              VALUES ?item {{ {valores} }}
              OPTIONAL {{ ?item rdfs:label ?es FILTER(lang(?es) = "es") }}
              OPTIONAL {{ ?item rdfs:label ?en FILTER(lang(?en) = "en") }}
              OPTIONAL {{ ?item wdt:P17/wdt:P298 ?iso3 }}
              OPTIONAL {{ ?item wdt:P1584 ?pleiades }}
              OPTIONAL {{ ?item wdt:P772 ?ine }}
            }}""")
        fechas = _sparql(session, f"""
            SELECT ?item ?ini ?iniPrec ?fin ?finPrec ?pob ?pobFecha WHERE {{
              VALUES ?item {{ {valores} }}
              {{ ?item p:P571/psv:P571 [ wikibase:timeValue ?ini ;
                                         wikibase:timePrecision ?iniPrec ] }}
              UNION {{ ?item p:P576/psv:P576 [ wikibase:timeValue ?fin ;
                                               wikibase:timePrecision ?finPrec ] }}
              UNION {{ ?item p:P1082 ?st . ?st ps:P1082 ?pob ; wikibase:rank ?rk .
                       FILTER(?rk != wikibase:DeprecatedRank)
                       OPTIONAL {{ ?st pq:P585 ?pobFecha }} }}
            }}""")
        # El mismo lugar con otro QID: etapas (Bizancio → Constantinopla → Estambul) y
        # duplicados (Madrid y «Ciudad de Madrid»). Aparte: con los OPTIONAL de arriba
        # multiplicaría las filas.
        relaciones = _sparql(session, f"""
            SELECT ?item ?prop ?otro WHERE {{
              VALUES ?item {{ {valores} }}
              VALUES (?p ?prop) {{ (wdt:P1365 "P1365") (wdt:P1366 "P1366")
                                  (wdt:P460 "P460") (wdt:P1376 "P1376") }}
              ?item ?p ?otro .
            }}""")
        crudo["detalle"].extend(detalle)
        crudo["fechas"].extend(fechas)
        crudo["relaciones"].extend(relaciones)
        _detalle_en(filas, detalle)
        _fechas_en(filas, fechas)
        _relaciones_en(filas, relaciones)
        if n % 10 == 0:
            progreso(f"   lote {n + 1}: {ini + len(lote)}/{len(qids)}")

    lugares = [lugar for q in qids if (lugar := lugar_wikidata(_cerrar(filas[q]), capitales))]
    return json.dumps(crudo).encode(), lugares


def _detalle_en(filas: dict[str, dict], bindings: list[dict]) -> None:
    for b in bindings:
        f = filas.get(qid_de(_v(b, "item")))
        if f is None:
            continue
        es, en = _v(b, "es"), _v(b, "en")
        if es and not f.get("nombre_es"):
            f["nombre_es"] = es
        if en and not f.get("nombre_en"):
            f["nombre_en"] = en
        for k in ("iso3", "pleiades", "ine"):
            if _v(b, k) and not f.get(k):
                f[k] = _v(b, k)


def _fechas_en(filas: dict[str, dict], bindings: list[dict]) -> None:
    for b in bindings:
        f = filas.get(qid_de(_v(b, "item")))
        if f is None:
            continue
        # De varias fechas de fundación, la más antigua; de varias de fin, la última.
        if _v(b, "ini"):
            cand = (_v(b, "ini"), _v(b, "iniPrec"))
            if "inicio" not in f or _anio(cand[0]) < _anio(f["inicio"][0]):
                f["inicio"] = cand
        if _v(b, "fin"):
            cand = (_v(b, "fin"), _v(b, "finPrec"))
            if "fin" not in f or _anio(cand[0]) > _anio(f["fin"][0]):
                f["fin"] = cand
        if _v(b, "pob"):
            f.setdefault("poblaciones", []).append((_v(b, "pobFecha"), _v(b, "pob")))


def _anio(valor: str) -> int:
    signo = -1 if valor.startswith("-") else 1
    return signo * int(valor.lstrip("+-").split("-", 1)[0])


def _relaciones_en(filas: dict[str, dict], bindings: list[dict]) -> None:
    for b in bindings:
        f = filas.get(qid_de(_v(b, "item")))
        otro = qid_de(_v(b, "otro"))
        if f is not None and otro:
            f.setdefault("relaciones", []).append((_v(b, "prop"), otro))


def _cerrar(f: dict) -> dict:
    """Del acumulado de un QID a la fila que espera `lugar_wikidata`."""
    pob, pob_anio = None, None
    # La población más reciente con fecha; sin fechas, la mayor.
    fechadas = [(fe, v) for fe, v in f.get("poblaciones", []) if fe]
    try:
        if fechadas:
            fe, v = max(fechadas, key=lambda x: x[0])
            pob, pob_anio = int(float(v)), _anio(fe)
        elif f.get("poblaciones"):
            pob = max(int(float(v)) for _fe, v in f["poblaciones"])
    except ValueError:
        pob, pob_anio = None, None
    # La serie: una cifra por año (de dos del mismo año, la mayor), para pintar cada año
    # con la suya. Las sin fecha no entran: no se sabe a qué año ponerlas. El año, sin
    # año 0 (el 0 astronómico es el 1 a. C.), que es como lo da `extract(year …)` de
    # Postgres sobre la fecha del mapa.
    serie: dict[int, int] = {}
    for fe, v in fechadas:
        try:
            anio, valor = _anio(fe), int(float(v))
        except ValueError:
            continue
        if anio < 1:
            anio -= 1
        if valor > 0 and -32768 < anio < 32768:
            serie[anio] = max(valor, serie.get(anio, 0))
    pares =((f.get("nombre_es"), "es"), (f.get("nombre_en"), "en"))
    nombres = [(n, lang) for n, lang in pares if n]
    return {
        "qid": f["qid"],
        "nombre": f.get("nombre_es") or f.get("nombre_en"),
        "lon": f.get("lon"),
        "lat": f.get("lat"),
        "clases": f["clases"],
        "poblacion": pob if pob and pob > 0 else None,
        "poblacion_anio": pob_anio if pob_anio and -32768 < pob_anio < 32768 else None,
        "poblaciones": sorted(serie.items()),
        "inicio": f.get("inicio"),
        "fin": f.get("fin"),
        "pais_iso3": f.get("iso3"),
        "pleiades": f.get("pleiades"),
        "ine_municipio": f.get("ine") if f.get("ine") and len(f["ine"]) == 5 else None,
        "nombres": nombres,
        "relaciones": f.get("relaciones", []),
    }


# ── Pleiades ──────────────────────────────────────────────────────────────────


def leer_pleiades(contenido_gz: bytes) -> list[Lugar]:
    """Los asentamientos del volcado CSV de Pleiades (gzip)."""
    texto = gzip.decompress(contenido_gz).decode("utf-8")
    return [lugar for fila in csv.DictReader(io.StringIO(texto)) if (lugar := lugar_pleiades(fila))]


def descargar_pleiades(session: PoliteSession) -> tuple[bytes, list[Lugar]]:
    resp = session.get(URL_PLEIADES)
    if resp.status != 200 or resp.content[:2] != b"\x1f\x8b":
        raise FuenteNoDisponibleError(f"Pleiades: HTTP {resp.status} o no es gzip")
    return resp.content, leer_pleiades(resp.content)


# ── OpenHistoricalMap ─────────────────────────────────────────────────────────

#: Solo los que tienen `start_date`: sin ella casarían con cualquier año (el mismo
#: criterio que excluye las lindes sin fecha del mapa histórico).
CONSULTA_OHM = """
[out:json][timeout:600];
node["place"~"^(city|town)$"]["start_date"];
out body;
"""


def leer_ohm(contenido: bytes) -> list[Lugar]:
    datos = json.loads(contenido)
    return [lugar for el in datos.get("elements", []) if (lugar := lugar_ohm(el))]


def descargar_ohm(session: PoliteSession) -> tuple[bytes, list[Lugar]]:
    resp = session.post(URL_OVERPASS_OHM, data={"data": CONSULTA_OHM})
    _json(resp, "Overpass de OHM")
    return resp.content, leer_ohm(resp.content)


def resumen_por_clase(lugares: list[Lugar]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for lugar in lugares:
        out[lugar.clase] += 1
    return dict(out)
