"""Indicios de dependencia de OpenHistoricalMap -> `hist.relation`, FUERA de la vision estandar.

QUE TRAE OHM. Contra lo que suponia el plan, OHM SI etiqueta dependencias en sus lindes de
nivel pais: `colony_of` (381 relaciones), `dependency_of` (53) y `part_of:empire` (33), medido
en la fase 0. Pero los valores son NOMBRES («British Empire», «French Empire»), no
identificadores, y la etiqueta va en cada VERSION de la linde, no en la entidad. Son
indicios, no afirmaciones: se cargan con `confidence='doubtful'` en una interpretacion propia
(`ohm_indicios`), nunca en la estandar. Sirven para contrastar con Wikidata (cuantos
coinciden, cuantos contradicen) y para priorizar la curacion del catalogo editorial.

COMO SE RESUELVE. Sujeto: la polity soberana de la linde (`hist.territory_shape.src_ref =
'ohm_relation:<id>'`, o la grafia vieja `ohm:relation/<id>`) -> territorio -> `hist.tie sovereign_of`). Objeto: el nombre por el
catalogo de alias (`ohm:British Empire` -> grupo Q8680) y, como con Wikidata, partido por
fragmentos coetaneos. Fechas: las de esa version de la linde (`ohm.cuatro_puntos`).

Idempotente (afirmacion reutilizada, `src_ref` por relacion de OHM). `--reprocesar`
reescribe lo que haya cambiado y borra lo que OHM ya no etiqueta.

Uso:  docker run --rm --network datamaps_net -e DATABASE_URL -e PYTHONPATH=/app \
          -v <repo>/ingest:/app -v <repo>/scripts:/scripts -v /ruta/a/datos-ohm:/data \
          -w /app --entrypoint python datamaps-ingest:latest /scripts/load_ohm_relaciones.py \
          [--cache /data/relaciones_tags.json] [--dry-run] [--reprocesar]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

import psycopg

from datamaps_ingest import relaciones_hist as rh
from datamaps_ingest import relaciones_hist_db as db
from datamaps_ingest.ohm import ESQUEMA_OHM, cuatro_puntos, parsea_ref

OVERPASS = "https://overpass-api.openhistoricalmap.org/api/interpreter"
CONSULTA = '[out:json][timeout:300];relation["boundary"="administrative"]["admin_level"="2"];out tags;'
LOCATOR = "etiquetas colony_of / dependency_of / part_of:empire (admin_level=2, Overpass)"


def descarga(cache: Path | None) -> list[dict]:
    """Etiquetas de todas las relaciones admin_level=2. La consulta va urlencodeada en el
    cuerpo: sin eso Overpass de OHM responde vacio (anotado en raw.raw_sources)."""
    if cache and cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": CONSULTA}).encode(),
                                 headers={"User-Agent": db.UA})
    with urllib.request.urlopen(req, timeout=360) as fh:
        elementos = json.load(fh)["elements"]
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(elementos), encoding="utf-8")
    return elementos


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", type=Path, default=None, help="fichero JSON con la respuesta de Overpass")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reprocesar", action="store_true")
    args = ap.parse_args(argv)

    elementos = descarga(args.cache)
    alias = rh.lee_alias(db.CSV_ALIAS)
    c: Counter = Counter(relaciones_ohm=len(elementos))
    sin_alias: Counter = Counter()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=False) as conn, conn.cursor() as cur:
        db.admite_fechas_ac(cur)
        por_ref = db.mapa_refs(cur)
        # El sujeto, por el `src_ref` de la linde en CUALQUIERA de sus dos grafias: la
        # canonica `ohm_relation:N` (133 y hist-ohm-sync) y la vieja `ohm:relation/N`. Con
        # solo la vieja, despues de la 133 no se encontraria ningun sujeto.
        cur.execute(
            """SELECT DISTINCT ON (s.src_ref) s.src_ref, t.subject_id::text
                 FROM hist.v_shape_base s
                 JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of'
                WHERE s.src_ref ~ '^(ohm_relation:|ohm:relation/)'
                ORDER BY s.src_ref, t.subject_id""")
        sujeto_de = {}
        for src_ref, sujeto in cur.fetchall():
            par = parsea_ref(src_ref)
            if par and par[0] == ESQUEMA_OHM:
                sujeto_de.setdefault(int(par[1]), sujeto)
        src = db.fuente(cur, "OpenHistoricalMap")
        db.interpretacion(cur, "ohm_indicios", "Indicios de OpenHistoricalMap",
                          "Etiquetas de dependencia de las lindes de OHM (colony_of, dependency_of, "
                          "part_of:empire). Dudosas: nombres libres, no identificadores. Fuera de la vision estandar.")
        asrt = db.afirmacion(cur, src, LOCATOR,
                             "Indicio, no afirmacion: el valor es un nombre libre resuelto por "
                             "catalogs/hist_alias_principal.csv, fechado con la version de la linde.",
                             confidence="doubtful", evidence_kind="interpretation",
                             interpretacion_key="ohm_indicios")
        vivos: set[str] = set()
        for el in elementos:
            tags = el.get("tags", {})
            indicios = rh.indicios_ohm(tags)
            if not indicios:
                continue
            c["con_etiqueta"] += 1
            s = sujeto_de.get(el["id"])
            if s is None:
                c["sin_linde_cargada"] += 1
                continue
            puntos = cuatro_puntos(tags)
            for tipo, clave in indicios:
                if clave.startswith("ohm:"):
                    cands = [por_ref[r] for r in rh.expande_alias(clave, alias) if r in por_ref]
                else:
                    cands = rh.candidatos_de(clave, alias, por_ref)
                cands = [x for x in cands if x.entity_id != s]
                if not cands:
                    sin_alias[clave] += 1
                    continue
                trozos = rh.parte_por_fragmentos(puntos, cands)
                if not trozos:
                    c["sin_principal_coetaneo"] += 1
                for obj, pts, rec in trozos:
                    base = f"ohm:r{el['id']}|{tipo}|{clave}"
                    ref = base if len(trozos) == 1 else f"{base}|{obj}"
                    attrs = {"fechas": "version_linde", "ohm": {"relation": el["id"], "valor": clave}}
                    if rec:
                        attrs["recortada"] = True
                    c[f"nuevas_{tipo}"] += db.inserta(cur, asrt, rh.Relacion(s, obj, tipo, pts, ref, attrs),
                                                      actualiza=args.reprocesar)
                    c["afirmadas"] += 1
                    vivos.add(ref)
        if args.reprocesar:
            c["purgadas"] = db.purga(cur, asrt, vivos)

        # Contraste con la vision estandar: ¿Wikidata/editorial dice lo mismo para ese sujeto?
        cur.execute(
            """SELECT count(*) FILTER (WHERE EXISTS (
                        SELECT 1 FROM hist.v_relation v
                         WHERE v.direccion = 'directa' AND v.subject_id = o.subject_id
                           AND v.object_id = o.object_id AND v.possible && o.possible)),
                      count(*) FILTER (WHERE EXISTS (
                        SELECT 1 FROM hist.v_relation v
                         WHERE v.direccion = 'directa' AND v.subject_id = o.subject_id
                           AND v.relation_type IN ('colony_of','dependency_of','protectorate_of','vassal_of','client_of')
                           AND v.possible && o.possible) ),
                      count(*)
                 FROM hist.relation o WHERE o.assertion_id = %s""", (asrt,))
        coincide, con_estandar, total = cur.fetchone()
        c["contraste_mismo_principal"] = coincide
        c["contraste_sujeto_con_dependencia_estandar"] = con_estandar
        c["contraste_total"] = total
        if args.dry_run:
            conn.rollback()
            print("DRY-RUN: nada escrito")
        else:
            conn.commit()
    if sin_alias:
        print("valores sin alias: " + ", ".join(f"{k}={v}" for k, v in sin_alias.most_common()))
    print("OK  " + " ".join(f"{k}={v}" for k, v in sorted(c.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
