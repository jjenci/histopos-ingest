"""Descarga reproducible de las lindes de pais de OpenHistoricalMap (Overpass).

POR QUE TRES CONSULTAS Y NO `out geom` POR RELACION. Las 4.191 relaciones
`admin_level=2` (2026-10-11) suman 753.173 pertenencias de ways pero solo 38.148 ways
distintos: cada way es frontera de ~20 versiones. `rel(id:…); out geom;` repetiria la
geometria de cada way en cada version (~5 GB). Se pide:

  1. `rel[boundary=administrative][admin_level=2]; out body;` — miembros y etiquetas;
  2. los ways DISTINTOS, por lotes, con `way(id:…); out skel geom;` — solo coordenadas;
  3. las relaciones `type=chronology` que agrupan esas lindes (solo para el informe);
  4. las relaciones MIEMBRO de las lindes que no tienen ways propios (el Sacro Imperio
     de 1512 es la suma de 19 `subarea`; los Estados Confederados, de 11 estados), con
     sus ways: sin ellas esas lindes no tienen geometria.

Ningun way se pierde en silencio: si un lote no devuelve todos los pedidos, se pide
otra vez lo que falta, y si sigue faltando la descarga FALLA. La version anterior del
cargador saltaba los ways ausentes y la relacion salia con el contorno abierto.

LA INSTANTANEA es un NDJSON comprimido (gzip), una linea por parte:
  {"formato": "ohm_fronteras/1", "timestamp_osm_base": …, "consultas": …, …}
  {"relaciones": [...]}
  {"cronologias": [...]}
  {"miembros": [...]}                                 (relaciones del punto 4)
  {"ways": [{"id": 1, "g": [[lon, lat], …]}, …]}   (una linea por lote)
Se lee linea a linea (`leer`), con las coordenadas en numpy (16 bytes por punto): los
ways son ~7 millones de puntos y como dicts de Python no caben en la maquina.
"""
from __future__ import annotations

import gzip
import io
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..net import PoliteSession
from .asentamientos_mundo import URL_OVERPASS_OHM

FORMATO = "ohm_fronteras/1"
CONSULTA_RELACIONES = (
    "[out:json][timeout:900];rel[boundary=administrative][admin_level=2];out body;"
)
CONSULTA_CRONOLOGIAS = (
    "[out:json][timeout:600];rel[boundary=administrative][admin_level=2]->.b;"
    "rel(br.b)[type=chronology];out body;"
)
PLANTILLA_RELS = "[out:json][timeout:600];rel(id:{ids});out body;"
PLANTILLA_WAYS = "[out:json][timeout:900];way(id:{ids});out skel geom;"
LOTE_WAYS = 2000
REINTENTOS = 4


class DescargaIncompletaError(RuntimeError):
    """Overpass no devolvio todo lo pedido: cargar con huecos dejaria lindes abiertas."""


def _overpass(session: PoliteSession, consulta: str, que: str) -> dict:
    """Una consulta a Overpass con reintentos ante sus fallos «200 pero mal».

    `PoliteSession` ya reintenta los 429/5xx. Overpass ademas responde 200 con un JSON
    truncado o con `remark: runtime error` (timeout o memoria) cuando va cargado: eso
    tambien se reintenta, con espera creciente.
    """
    espera = 30.0
    ultimo = ""
    for intento in range(REINTENTOS):
        resp = session.post(URL_OVERPASS_OHM, data={"data": consulta})
        try:
            datos = json.loads(resp.content)
        except ValueError:
            ultimo = "respuesta no JSON"
        else:
            remark = str(datos.get("remark") or "")
            if "error" not in remark.lower():
                return datos
            ultimo = remark[:200]
        if intento < REINTENTOS - 1:
            time.sleep(espera)
            espera *= 2
    raise DescargaIncompletaError(f"{que}: Overpass fallo {REINTENTOS} veces ({ultimo})")


def ids_de_ways(relaciones: list[dict]) -> list[int]:
    return sorted({m["ref"] for r in relaciones for m in r.get("members", [])
                   if m.get("type") == "way"})


def _ways_compactos(elementos: list[dict]) -> list[dict]:
    out = []
    for w in elementos:
        if w.get("type") != "way":
            continue
        g = w.get("geometry") or []
        out.append({"id": w["id"], "g": [[p["lon"], p["lat"]] for p in g if p]})
    return out


def descargar(session: PoliteSession, *, progreso: Callable[[str], None] = print,
              lote: int = LOTE_WAYS) -> bytes:
    """Descarga la instantanea completa y la devuelve como bytes (NDJSON gzip)."""
    progreso("→ OHM: relaciones admin_level=2 …")
    d_rel = _overpass(session, CONSULTA_RELACIONES, "relaciones")
    rels = [e for e in d_rel.get("elements", []) if e.get("type") == "relation"]
    base = (d_rel.get("osm3s") or {}).get("timestamp_osm_base")
    progreso(f"   {len(rels)} relaciones (base {base})")

    progreso("→ OHM: cronologias …")
    d_cro = _overpass(session, CONSULTA_CRONOLOGIAS, "cronologias")
    cronos = [e for e in d_cro.get("elements", []) if e.get("type") == "relation"]
    progreso(f"   {len(cronos)} cronologias")

    en_set = {r["id"] for r in rels}
    sin_ways = [r for r in rels if not any(m.get("type") == "way" for m in r.get("members", []))]
    pedir = sorted({m["ref"] for r in sin_ways for m in r.get("members", [])
                    if m.get("type") == "relation" and m["ref"] not in en_set})
    miembros: list[dict] = []
    if pedir:
        progreso(f"→ OHM: {len(pedir)} relaciones miembro de {len(sin_ways)} lindes sin ways …")
        d_m = _overpass(session, PLANTILLA_RELS.format(ids=",".join(map(str, pedir))), "miembros")
        miembros = [e for e in d_m.get("elements", []) if e.get("type") == "relation"]
        progreso(f"   {len(miembros)} relaciones miembro")

    ids = ids_de_ways(rels + miembros)
    progreso(f"→ OHM: {len(ids)} ways distintos en lotes de {lote} …")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6) as gz:
        def linea(obj: dict) -> None:
            gz.write(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode())
            gz.write(b"\n")

        linea({"formato": FORMATO, "timestamp_osm_base": base, "n_relaciones": len(rels),
               "n_cronologias": len(cronos), "n_miembros": len(miembros), "n_ways": len(ids),
               "consultas": {"relaciones": CONSULTA_RELACIONES,
                             "cronologias": CONSULTA_CRONOLOGIAS,
                             "miembros": PLANTILLA_RELS,
                             "ways": PLANTILLA_WAYS}})
        linea({"relaciones": rels})
        linea({"cronologias": cronos})
        linea({"miembros": miembros})
        recibidos = 0
        for i in range(0, len(ids), lote):
            trozo = ids[i:i + lote]
            d = _overpass(session, PLANTILLA_WAYS.format(ids=",".join(map(str, trozo))),
                          f"ways lote {i // lote}")
            ways = _ways_compactos(d.get("elements", []))
            faltan = set(trozo) - {w["id"] for w in ways}
            if faltan:
                otra = PLANTILLA_WAYS.format(ids=",".join(map(str, sorted(faltan))))
                d2 = _overpass(session, otra,
                               f"ways que faltaban del lote {i // lote}")
                ways += _ways_compactos(d2.get("elements", []))
                faltan = set(trozo) - {w["id"] for w in ways}
            if faltan:
                raise DescargaIncompletaError(
                    f"{len(faltan)} ways no llegan de Overpass (p. ej. {sorted(faltan)[:5]})")
            linea({"ways": ways})
            recibidos += len(ways)
            progreso(f"   lote {i // lote + 1}/{(len(ids) + lote - 1) // lote}: {recibidos} ways")
    return buf.getvalue()


@dataclass
class Instantanea:
    meta: dict
    relaciones: list[dict]
    cronologias: list[dict]
    miembros: list[dict] = field(default_factory=list)
    ways: dict[int, np.ndarray] = field(default_factory=dict)


def leer(fuente: bytes | Path | str) -> Instantanea:
    """Lee una instantanea linea a linea; los ways quedan como arrays de numpy."""
    if isinstance(fuente, bytes):
        fh = gzip.GzipFile(fileobj=io.BytesIO(fuente), mode="rb")
    else:
        fh = gzip.open(Path(fuente), "rb")  # noqa: SIM115 - se cierra en el `with fh` de abajo
    meta: dict = {}
    rels: list[dict] = []
    cronos: list[dict] = []
    miembros: list[dict] = []
    ways: dict[int, np.ndarray] = {}
    with fh:
        for n, raw in enumerate(fh):
            if not raw.strip():
                continue
            obj = json.loads(raw)
            if n == 0:
                if obj.get("formato") != FORMATO:
                    raise ValueError(f"instantanea con formato {obj.get('formato')!r}, "
                                     f"se esperaba {FORMATO}")
                meta = obj
            elif "relaciones" in obj:
                rels = obj["relaciones"]
            elif "cronologias" in obj:
                cronos = obj["cronologias"]
            elif "miembros" in obj:
                miembros = obj["miembros"]
            elif "ways" in obj:
                for w in obj["ways"]:
                    g = w.get("g") or []
                    if len(g) >= 2:
                        ways[w["id"]] = np.asarray(g, dtype="f8")
    return Instantanea(meta, rels, cronos, miembros, ways)
