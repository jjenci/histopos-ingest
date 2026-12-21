"""Diagnostica una relacion de OHM que no se carga y deriva de OHM una linde editorial.

Trabaja solo sobre una instantanea ya descargada (`hist-ohm-sync --guardar`): sin red y
sin BD. La geometria que sale es CC0 (sale de OHM) y va a `ingest/catalogs/hist_lindes/`
para una fila de `hist_lindes_editoriales.csv` (procedimiento en docs/ingesta-ohm.md).

  --diagnostico REL   por que no cierra: tramos abiertos y sus extremos, el punto de la red
                      mas cercano a cada extremo, los WAYS QUE YA EXISTEN EN OHM y unen dos
                      extremos abiertos (el arreglo upstream suele ser añadir uno de ellos
                      a la relacion), y los ways que la diferencian de las versiones con
                      las que comparte ways.
  --cosido TOL REL    la linde de REL cosiendo huecos de hasta TOL grados con puentes
                      rectos (`ohm.ensambla(..., tolerancia_puente=TOL)`).
  --copia-de REL2     la linde de otra version (REL2) tal cual, para tapar un hueco de
                      cronologia con la version anterior o la siguiente.

Uso (contenedor sin red, instantanea montada en solo lectura):
  docker run --rm --network none -v <repo>/ingest:/app:ro -v <repo>/scripts:/scripts:ro \\
      -v /ruta/a/instantanea-ohm:/ohm:ro -v <salida>:/out -w /app \\
      --entrypoint python datamaps-ingest:latest /scripts/derivar_linde_ohm.py \\
      --archivo /ohm/ohm_fronteras.ndjson.gz --cosido 0.08 2936894 --salida /out/x.geojson
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from shapely import wkb
from shapely.geometry import LineString, Point, mapping
from shapely.ops import nearest_points, unary_union

from datamaps_ingest import ohm
from datamaps_ingest.sources import ohm_fronteras


def _ways(rel: dict) -> set[int]:
    return {m["ref"] for m in rel.get("members", []) if m.get("type") == "way"}


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat = math.radians((a[1] + b[1]) / 2)
    dx = (a[0] - b[0]) * 111.32 * math.cos(lat)
    dy = (a[1] - b[1]) * 110.57
    return math.hypot(dx, dy)


def vecinas(ins, rid: int) -> list[dict]:
    """Versiones de la misma entidad (mismo QID o mas de la mitad de ways compartidos),
    ordenadas por fecha de inicio."""
    rels = {r["id"]: r for r in ins.relaciones}
    r = rels[rid]
    qid, mios = ohm.qid_de(r), _ways(r)
    out = []
    for o in rels.values():
        if o["id"] == rid:
            continue
        comp = len(mios & _ways(o))
        if (qid and ohm.qid_de(o) == qid) or (mios and comp > len(mios) / 2):
            out.append(o)
    return sorted(out, key=lambda o: (ohm.puntos(o.get("tags", {})).ini_ord or -10**9, o["id"]))


def _candidatos(ins, rid: int, extremos, salida) -> None:
    """Ways de la instantanea con un extremo en un extremo abierto de la relacion."""
    abiertos = {(round(e[0], 7), round(e[1], 7)) for e in extremos}
    usan: dict[int, list[int]] = {}
    for o in ins.relaciones:
        for w in _ways(o):
            usan.setdefault(w, []).append(o["id"])
    mios = _ways(next(o for o in ins.relaciones if o["id"] == rid))
    for w, g in ins.ways.items():
        if w in mios or len(g) < 2:
            continue
        ext = {(round(float(g[0][0]), 7), round(float(g[0][1]), 7)),
               (round(float(g[-1][0]), 7), round(float(g[-1][1]), 7))}
        toca = ext & abiertos
        if not toca:
            continue
        une = len(toca) == 2
        print(f"   {'CANDIDATO ' if une else ''}way {w} ({len(g)} nodos) "
              f"{'une dos extremos abiertos' if une else 'toca un extremo abierto'}; "
              f"lo usan las relaciones {sorted(usan.get(w, []))[:8]}", file=salida)


def diagnostico(ins, rid: int, salida=sys.stdout) -> None:
    rels = {r["id"]: r for r in ins.relaciones}
    r = rels[rid]
    t = r.get("tags", {})
    p = ohm.puntos(t)
    x = ohm.ensambla(r, ins.ways)
    print(f"relacion {rid} «{t.get('name')}» {t.get('start_date')} → {t.get('end_date')} "
          f"(pg {p.pg()[0]} → {p.pg()[3]}, exclusivo) wikidata={t.get('wikidata')}", file=salida)
    for k in sorted(t):
        if k.lower().startswith("fixme") or k in ("source", "note", "start_event", "end_event"):
            print(f"   {k} = {t[k]}", file=salida)
    print(f"   ensambla: ok={x.ok} motivo={x.motivo!r} tramos={x.tramos} abiertos={x.abiertos} "
          f"hueco_max={x.hueco_max}", file=salida)
    if x.extremos:
        lineas = [LineString(ins.ways[w]) for w in _ways(r) if w in ins.ways
                  and len(ins.ways[w]) > 1]
        red = unary_union(lineas)
        for e in x.extremos:
            pt = Point(e)
            # El punto de la red mas cercano que no sea el propio extremo ni su tramo.
            otros = unary_union([ln for ln in lineas if ln.distance(pt) > 1e-9]) or red
            q = nearest_points(pt, otros)[1]
            print(f"   extremo abierto {e} → mas cercano {(round(q.x, 7), round(q.y, 7))} a "
                  f"{pt.distance(q):.4f}° (≈{_km(e, (q.x, q.y)):.1f} km)", file=salida)
        _candidatos(ins, rid, x.extremos, salida)
    mios = _ways(r)
    for o in vecinas(ins, rid):
        ot = o.get("tags", {})
        suyos = _ways(o)
        solo_mia, solo_suya = sorted(mios - suyos), sorted(suyos - mios)
        if len(solo_mia) + len(solo_suya) > 12:
            print(f"   vecina {o['id']} {ot.get('start_date')} → {ot.get('end_date')}: "
                  f"{len(mios & suyos)} ways comunes, {len(solo_mia)} solo aqui, "
                  f"{len(solo_suya)} solo alli", file=salida)
            continue
        print(f"   vecina {o['id']} {ot.get('start_date')} → {ot.get('end_date')}: "
              f"{len(mios & suyos)} comunes; solo aqui {solo_mia}; solo alli {solo_suya}",
              file=salida)
        for w in solo_mia + solo_suya:
            g = ins.ways.get(w)
            if g is not None:
                print(f"      way {w}: {len(g)} nodos, de {tuple(map(float, g[0]))} a "
                      f"{tuple(map(float, g[-1]))}", file=salida)


def _redondea(obj):
    if isinstance(obj, float):
        return round(obj, 7)
    if isinstance(obj, (list, tuple)):
        return [_redondea(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _redondea(v) for k, v in obj.items()}
    return obj


def geojson(geom_hex: str, props: dict) -> dict:
    g = wkb.loads(bytes.fromhex(geom_hex))
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": props, "geometry": _redondea(mapping(g))}]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archivo", required=True, type=Path, help="instantanea .ndjson.gz")
    modo = ap.add_mutually_exclusive_group(required=True)
    modo.add_argument("--diagnostico", type=int, metavar="REL")
    modo.add_argument("--cosido", nargs=2, metavar=("TOL", "REL"))
    modo.add_argument("--copia-de", type=int, metavar="REL2")
    ap.add_argument("--salida", type=Path, help="GeoJSON de salida (con --cosido/--copia-de)")
    args = ap.parse_args(argv)

    ins = ohm_fronteras.leer(args.archivo)
    base = ins.meta.get("timestamp_osm_base")
    if args.diagnostico:
        diagnostico(ins, args.diagnostico)
        return 0
    rels = {r["id"]: r for r in ins.relaciones}
    if args.cosido:
        tol, rid = float(args.cosido[0]), int(args.cosido[1])
        x = ohm.ensambla(rels[rid], ins.ways, tolerancia_puente=tol)
        props = {"metodo": "cosido", "tolerancia_grados": tol, "relacion": rid}
    else:
        rid = args.copia_de
        x = ohm.ensambla(rels[rid], ins.ways)
        props = {"metodo": "copia_ohm", "relacion": rid}
    if not x.ok:
        print(f"no se ensambla: {x.motivo} (hueco mayor {x.hueco_max})", file=sys.stderr)
        return 1
    props.update({"fuente": f"OpenHistoricalMap r{rid}", "licencia": "CC0-1.0",
                  "timestamp_osm_base": base, "puentes": x.puentes})
    texto = json.dumps(geojson(x.geom_hex, props), ensure_ascii=False, separators=(",", ":"))
    if args.salida:
        args.salida.write_text(texto + "\n", encoding="utf-8")
        g = wkb.loads(bytes.fromhex(x.geom_hex))
        print(f"{args.salida}: {len(texto)} bytes, {x.puentes} puentes, area {g.area:.6f} grados2")
    else:
        print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
