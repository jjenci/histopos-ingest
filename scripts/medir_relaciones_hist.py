"""Fase 0 de las relaciones entre agentes: MEDIR antes de construir. Solo lectura.

No escribe en la BD (solo SELECT; la conexion se abre en modo solo lectura). Pregunta a
Wikidata con las MISMAS plantillas y la MISMA clasificacion que el cargador
(`relaciones_hist`, `relaciones_hist_db.descarga_wikidata`), asi que sus cifras y las de la
carga son comparables. Lo que mide:

  1. Wikidata sobre los QID de las polities: cuantas tienen clase de dependencia, cuantas un
     principal resoluble (directo o por el catalogo de alias), cuantas con fechas en el
     calificador; P463 y P527 de alianzas; organizaciones que no estan como polity.
  2. Los casos de prueba cerrados del plan, uno a uno, SOLO con Wikidata (la puerta del 60 %).
  3. OpenHistoricalMap: etiquetas distintas de nombre/fecha en las relaciones admin_level=2.
  4. Contencion geometrica: pares de lindes coetaneas en las que una cae dentro de otra de
     otro soberano, por año.
  5. Contraste con Historical Basemaps (GPL-3.0, solo contraste: se descarga a /tmp y no se
     ingiere): cuantos poligonos traen SUBJECTO distinto de su nombre, por potencia.

Uso:  docker run --rm --network datamaps_net -e DATABASE_URL -e PYTHONPATH=/app \
          -v <repo>/ingest:/app -v <repo>/scripts:/scripts -v /tmp/wdcache:/cache \
          -v /ruta/a/datos-ohm:/data -w /app --entrypoint python datamaps-ingest:latest \
          /scripts/medir_relaciones_hist.py --cache /cache --ohm /data/relaciones_tags.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import psycopg

from datamaps_ingest import relaciones_hist as rh
from datamaps_ingest import relaciones_hist_db as db

HB = "https://raw.githubusercontent.com/aourednik/historical-basemaps/master/geojson/world_{}.geojson"
AÑOS_CONTENCION = (1700, 1800, 1850, 1900, 1950)
AÑOS_HB = (1880, 1900, 1938)

#: Los casos cerrados del plan: (nombre, sujeto, tipo esperado, principal(es) aceptable(s) por
#: QID o alias). Tipo y principal se comprueban contra lo que Wikidata da por si sola.
CASOS = (
    ("Cuba -> España colony_of", "Q2039931", "colony_of", "Q29"),
    ("India britanica -> Reino Unido", "Q129286", "colony_of", "Q8680"),
    ("Marruecos frances -> Francia protectorate_of", "Q907234", "protectorate_of", "Q142"),
    ("Valaquia -> Imperio otomano vassal_of", "Q389004", "vassal_of", "Q12560"),
    ("Joseon -> Qing tributary_to", "Q28179", "tributary_to", "Q8733"),
    ("Manchukuo -> Japon client_of", "Q30623", "client_of", "Q188712"),
    ("Castilla <-> Aragon personal_union_with", "Q217196", "personal_union_with", "Q204920"),
)
CASOS_MIEMBRO = (
    ("Francia member_of OTAN", "Q142", "Q7184"),
    ("Triple Alianza 1882", "Q43287", "Q153867"),
)


def _abre(dsn: str):
    conn = psycopg.connect(dsn, autocommit=True)
    conn.execute("SET default_transaction_read_only = on")
    return conn


def mide_wikidata(cur, cache: Path | None) -> dict:
    alias = rh.lee_alias(db.CSV_ALIAS)
    por_ref = db.mapa_refs(cur)
    cur.execute("SELECT entity_id::text FROM hist.v_polity WHERE polity_kind IN "
                "('league','international_organization','military_alliance','confederation')")
    es_org = {e for (e,) in cur.fetchall()}
    qid_de = {r.codigo: c for r, c in por_ref.items() if r.esquema == "wikidata" and c.entity_id not in es_org}
    wd = db.descarga_wikidata(sorted(qid_de), cache)
    cierre = rh.cierre_de(wd["cierre"])
    con_raiz = {f["e"] for f in wd["p31"] if f["c"] not in rh.EXCLUIDAS and (f["c"] in rh.RAICES or cierre.get(f["c"]))}
    clasif = rh.clasifica(wd["p31"], cierre)
    princ = rh.principales(wd["principal"])
    m: Counter = Counter(qids=len(qid_de), p31_filas=len(wd["p31"]), con_clase_dependencia=len(con_raiz),
                         clasificadas=len(clasif))
    m.update(f"tipo_{c.tipo}" for c in clasif.values())
    for qid, cl in clasif.items():
        objs = [cl.principal_fijo] if cl.principal_fijo else [o for _, o, _, _ in princ.get(qid, [])]
        if not objs:
            m["sin_P17_P361"] += 1
            continue
        directo = any(rh.Ref("wikidata", o) in por_ref and por_ref[rh.Ref("wikidata", o)].entity_id not in es_org
                      for o in objs if o != qid)
        por_alias = any(rh.expande_alias(o, alias) for o in objs)
        m["principal_directo" if directo else ("principal_por_alias" if por_alias else "principal_no_cargado")] += 1
        if any(pq for _, _, pq, _ in princ.get(qid, []) if pq) or cl.puntos_clase:
            m["con_fecha_en_calificador"] += 1
    org_info: dict[str, dict] = {}
    for f in wd["org"]:
        org_info.setdefault(f["o"], {}).update({k: v for k, v in f.items() if k not in org_info.get(f["o"], {})})
    alianzas = {o for o, d in org_info.items() if d.get("alianza") == "true"}
    m["p463_filas"] = len(wd["p463"])
    m["p463_con_P580"] = sum(1 for f in wd["p463"] if f.get("s"))
    m["p463_organizaciones"] = len({f["o"] for f in wd["p463"]})
    m["p463_organizaciones_validas"] = len({f["o"] for f in wd["p463"] if f["o"] in rh.ORGANIZACIONES or f["o"] in alianzas})
    m["p527_alianzas"] = len({f["a"] for f in wd["alianzas"]})
    m["p527_miembro_cargado"] = sum(1 for f in wd["alianzas"] if f["m"] in qid_de or rh.expande_alias(f["m"], alias))
    validas = {f["o"] for f in wd["p463"] if f["o"] in rh.ORGANIZACIONES or f["o"] in alianzas} | {f["a"] for f in wd["alianzas"]}
    # Antes de la carga ninguna organizacion era polity (las 1.633 eran 'state'): las que hoy
    # tienen kind de organizacion las creo el cargador, asi que cuentan como «no estaban».
    m["organizaciones_validas"] = len(validas)
    m["organizaciones_no_polity_antes"] = len({o for o in validas if rh.Ref("wikidata", o) not in por_ref
                                               or por_ref[rh.Ref("wikidata", o)].entity_id in es_org})

    # Casos cerrados, solo con Wikidata (sin el catalogo editorial).
    casos = []
    for nombre, suj, tipo, princ_ok in CASOS:
        cl = clasif.get(suj)
        en_bd = suj in qid_de
        objs = ([cl.principal_fijo] if cl and cl.principal_fijo else [o for _, o, _, _ in princ.get(suj, [])])
        acepta = {princ_ok} | {r.codigo for r in rh.expande_alias(princ_ok, alias)}
        principal_ok = any(o == princ_ok or o in acepta or {r.codigo for r in rh.expande_alias(o, alias)} & acepta
                           for o in objs)
        ok = bool(en_bd and cl and cl.tipo == tipo and principal_ok)
        casos.append((nombre, en_bd, cl.tipo if cl else None, principal_ok, ok))
    for nombre, miembro, org in CASOS_MIEMBRO:
        ok = (any(f["e"] == miembro and f["o"] == org for f in wd["p463"])
              or any(f["a"] == org and f["m"] == miembro for f in wd["alianzas"]))
        casos.append((nombre, miembro in qid_de, "member_of", ok, ok))
    return {"cifras": dict(m), "casos": casos}


def mide_ohm(ruta: Path | None) -> dict:
    if not ruta or not ruta.exists():
        return {"aviso": "sin volcado de Overpass (lanza load_ohm_relaciones.py --cache primero)"}
    elementos = json.loads(ruta.read_text(encoding="utf-8"))
    ignora = ("name", "official_name", "alt_name", "old_name", "short_name", "int_name", "loc_name",
              "start_date", "end_date", "source", "wikipedia", "wikidata", "note", "description", "fixme",
              "boundary", "admin_level", "type", "ref", "ISO", "flag", "url", "website", "border_type",
              "timezone", "full_name", "nat_name", "label", "abbr", "edtf", "date")
    claves = Counter(k for e in elementos for k in e.get("tags", {}) if not k.startswith(ignora))
    valores = {k: Counter(e["tags"][k] for e in elementos if k in e.get("tags", {}))
               for k in ("colony_of", "dependency_of", "part_of:empire", "place")}
    return {"relaciones": len(elementos), "claves": claves.most_common(12),
            "valores": {k: v.most_common(8) for k, v in valores.items()},
            "con_indicio": sum(1 for e in elementos if rh.indicios_ohm(e.get("tags", {})))}


def mide_contencion(cur) -> list[tuple[int, int, int]]:
    """(año, lindes coetaneas, pares contenidos de distinto soberano) por año."""
    out = []
    for año in AÑOS_CONTENCION:
        cur.execute(
            """WITH s AS (
                   SELECT sh.id, sh.geom_simple AS g, t.subject_id, ST_Area(sh.geom_simple) AS area
                     FROM hist.v_shape_base sh
                     JOIN hist.v_tie t ON t.territory_id = sh.territory_id AND t.tie_type = 'sovereign_of'
                    WHERE sh.possible @> make_date(%s, 7, 1) AND NOT ST_IsEmpty(sh.geom_simple)
                      -- Sin limite inferior (fechas a. C. que no caben en `date`) la linde
                      -- «existe» en todos los años: la Republica romana contenia 312 lindes de 1900.
                      AND NOT lower_inf(sh.possible))
               SELECT (SELECT count(*) FROM s),
                      (SELECT count(*) FROM s a JOIN s b
                          ON a.id <> b.id AND a.subject_id <> b.subject_id AND a.area < b.area
                         AND a.g && b.g AND ST_Within(ST_PointOnSurface(a.g), b.g))""", (año,))
        n, pares = cur.fetchone()
        out.append((año, n, pares))
    return out


def mide_hb() -> list[tuple[int, int, int, list]]:
    out = []
    for año in AÑOS_HB:
        destino = Path(f"/tmp/hb_{año}.geojson")
        if not destino.exists():
            urllib.request.urlretrieve(HB.format(año), destino)
        props = [f["properties"] for f in json.loads(destino.read_text(encoding="utf-8"))["features"]]
        sub = [p for p in props if p.get("SUBJECTO") and p["SUBJECTO"] != p.get("NAME")]
        out.append((año, len(props), len(sub), Counter(p["SUBJECTO"] for p in sub).most_common(6)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--ohm", type=Path, default=None)
    ap.add_argument("--sin-hb", action="store_true")
    args = ap.parse_args(argv)

    with _abre(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
        wd = mide_wikidata(cur, args.cache)
        contencion = mide_contencion(cur)
    print("== Wikidata")
    for k, v in sorted(wd["cifras"].items()):
        print(f"  {k:32s} {v}")
    print("== Casos cerrados (solo Wikidata)")
    for nombre, en_bd, tipo, principal_ok, ok in wd["casos"]:
        print(f"  {'SI' if ok else 'no':2s}  {nombre:45s} en_bd={en_bd} tipo={tipo} principal={principal_ok}")
    resueltos = sum(1 for *_, ok in wd["casos"] if ok)
    print(f"  -> {resueltos}/{len(wd['casos'])} = {100 * resueltos / len(wd['casos']):.0f} % (puerta: 60 %)")
    print("== OpenHistoricalMap")
    print(json.dumps(mide_ohm(args.ohm), ensure_ascii=False, indent=1))
    print("== Contencion (año, lindes coetaneas, pares contenidos de distinto soberano)")
    for fila in contencion:
        print("  ", fila)
    if not args.sin_hb:
        print("== Historical Basemaps (solo contraste, GPL-3.0, no se ingiere)")
        for fila in mide_hb():
            print("  ", fila)
    return 0


if __name__ == "__main__":
    sys.exit(main())
