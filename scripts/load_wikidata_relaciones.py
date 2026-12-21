"""Puebla `hist.relation` (migracion 107) desde Wikidata: dependencias y pertenencias.

POR QUE WIKIDATA. Es la unica fuente abierta (CC0, ya en `hist.source`) que AFIRMA estas
relaciones con fechas: la clase de la entidad (colonia, protectorado, Estado titere...), su
principal (P17 pais / P361 parte de, con P580/P582) y la pertenencia (P463 en el miembro,
P527 en la alianza). OpenHistoricalMap solo da indicios (`load_ohm_relaciones.py`).

TRES PASADAS, mismo esqueleto que `load_wikidata_hist.py`:
  1. polity_kind: las polities que Wikidata clasifica como colonia o protectorado dejan de
     ser 'state'. Solo se corrigen las que siguen en 'state' (nunca se pisa otra correccion).
  2. dependencias: P31 -> tipo (`relaciones_hist.clasifica`), P17 > P361 -> principal,
     resuelto por el catalogo de alias y partido por fragmentos coetaneos.
  3. pertenencias: P463 + P527 de alianzas militares + organizaciones de la lista de
     `relaciones_hist.ORGANIZACIONES`, creando las organizaciones que falten como polity con
     su geo.entidad. Despues, `allied_with` derivado para alianzas de <= 6 miembros, como
     afirmacion aparte (`evidence_kind='reconstructed'`): lo deducimos nosotros.

IDEMPOTENTE. Afirmaciones reutilizadas por locator, `src_ref` estable por enunciado de
Wikidata, `ON CONFLICT DO NOTHING`. Con `--reprocesar` ademas se borran las filas de estas
afirmaciones que Wikidata ya no afirma. Con `--cache DIR` las respuestas de WDQS se guardan
y la segunda pasada no vuelve a pedirlas.

Uso:  docker run --rm --network datamaps_net -e DATABASE_URL -v <repo>/ingest:/app \
          -v <repo>/scripts:/scripts -v /tmp/wdcache:/cache -w /app \
          --entrypoint python datamaps-ingest:latest /scripts/load_wikidata_relaciones.py \
          --cache /cache [--solo N] [--dry-run] [--reprocesar]
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import psycopg

from datamaps_ingest import relaciones_hist as rh
from datamaps_ingest import relaciones_hist_db as db

KIND_DE_TIPO = {"colony_of": "colony", "protectorate_of": "protectorate"}
ORG_KINDS = ("league", "international_organization", "military_alliance", "confederation")


def _org_info(filas: list[dict]) -> dict[str, dict]:
    """Una fila por organizacion (WDQS repite filas por cada valor de P571/P576/etiqueta)."""
    out: dict[str, dict] = {}
    for f in filas:
        d = out.setdefault(f["o"], {})
        for k, v in f.items():
            d.setdefault(k, v)
    return out


def _vigencia_org(d: dict) -> rh.Puntos | None:
    return rh.puntos_fila(d, "i", "d") or rh.puntos_fila(d, "ci", "cd")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solo", type=int, default=0, metavar="N", help="ensayo con los N primeros QID")
    ap.add_argument("--cache", type=Path, default=None, help="directorio de cache de respuestas WDQS")
    ap.add_argument("--dry-run", action="store_true", help="calcula y cuenta, no escribe (ROLLBACK)")
    ap.add_argument("--reprocesar", action="store_true", help="ademas borra lo que Wikidata ya no afirma")
    args = ap.parse_args(argv)

    alias = rh.lee_alias(db.CSV_ALIAS)
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=False) as conn, conn.cursor() as cur:
        db.admite_fechas_ac(cur)
        src = db.fuente(cur, "Wikidata")
        # ── Pasada 0: polities sin linde (Valaquia) ──────────────────────────
        # Antes que nada, para que entren en el universo de QID de esta misma pasada y la
        # carga sea igual la primera vez que la segunda.
        asrt_sin = db.afirmacion(cur, src, "P571/P576 (polities sin linde)",
            "Polities que OHM no dibuja, creadas sin territorio para poder ser sujeto de una relacion "
            "(relaciones_hist.SUJETOS_SIN_LINDE). Fundacion y disolucion de Wikidata.")
        info_sin = _org_info(db.por_lotes(sorted(rh.SUJETOS_SIN_LINDE), rh.SPARQL_ORG, "sin_linde", args.cache))
        nuevas_sin = 0
        for q, kind in sorted(rh.SUJETOS_SIN_LINDE.items()):
            d = info_sin.get(q, {})
            vida = rh.puntos_fila(d, "i", "d")
            if vida is None:
                print(f"  {q}: sin P571/P576 en Wikidata; no se crea", flush=True)
                continue
            cur.execute("SELECT 1 FROM hist.v_entity_code WHERE scheme='wikidata' AND code=%s", (q,))
            if not cur.fetchone():
                db.crea_organizacion(cur, q, kind, d.get("es"), d.get("en"), vida, asrt_sin,
                                     tipo_entidad="territorio",
                                     nota=f"Polity sin linde creada desde Wikidata {q}: OHM no la dibuja")
                nuevas_sin += 1
        por_ref = db.mapa_refs(cur)
        # Las organizaciones (las que crea esta misma carga y las que ya fueran polity con un
        # kind de organizacion) no son sujeto de nada aqui ni principal de una dependencia:
        # sin este filtro la segunda pasada veria un universo distinto de la primera (la
        # Commonwealth como «principal» de Australia por P361) y la carga no seria idempotente.
        cur.execute("SELECT entity_id::text FROM hist.v_polity WHERE polity_kind = ANY(%s)", (list(ORG_KINDS),))
        es_org = {e for (e,) in cur.fetchall()}
        qid_de = {r.codigo: c for r, c in por_ref.items() if r.esquema == "wikidata" and c.entity_id not in es_org}
        succ = db.sucesores(cur)
        exist = db.existencia(cur)
        vig = db.vigencia_polity(cur)
        cur.execute("SELECT entity_id::text, polity_kind FROM hist.v_polity")
        kind_actual = dict(cur.fetchall())
        qids = sorted(qid_de)
        if args.solo:
            qids = qids[: args.solo]
        print(f"{len(qids)} polities con QID", flush=True)

        wd = db.descarga_wikidata(qids, args.cache)
        clasif = rh.clasifica(wd["p31"], rh.cierre_de(wd["cierre"]))
        princ = rh.principales(wd["principal"])
        orgs = _org_info(wd["org"])
        print(f"WDQS: p31={len(wd['p31'])} dependencias={len(clasif)} principal={len(wd['principal'])} "
              f"p463={len(wd['p463'])} alianzas_p527={len(wd['alianzas'])} orgs={len(orgs)}", flush=True)

        c: Counter = Counter(sin_linde_creadas=nuevas_sin)

        # ── Pasada 1: polity_kind ────────────────────────────────────────────
        for qid, cl in clasif.items():
            kind = KIND_DE_TIPO.get(cl.tipo)
            ent = qid_de.get(qid)
            if kind and ent and kind_actual.get(ent.entity_id) == "state":
                cur.execute("UPDATE hist.polity SET polity_kind=%s WHERE entity_id=%s AND polity_kind='state'",
                            (kind, ent.entity_id))
                c[f"kind_{kind}"] += cur.rowcount

        # ── Pasada 2: dependencias ───────────────────────────────────────────
        asrt_dep = db.afirmacion(cur, src, "P31 + P17/P361 (relaciones de dependencia)",
            "Tipo por la clase P31 (la mas especifica), principal por P17 y si no P361, con P580/P582. "
            "Principales tipo «imperio» resueltos por catalogs/hist_alias_principal.csv y partidos por fragmentos.")
        filas_dep: list[rh.Relacion] = []
        sin_principal: Counter = Counter()
        membresias_clase: list[tuple[str, str, rh.Puntos, str, str]] = []
        for qid, cl in sorted(clasif.items()):
            suj = qid_de.get(qid)
            if suj is None:
                continue
            s = suj.entity_id
            fallback = [("clase", cl.puntos_clase), ("existencia_sujeto", exist.get(s)),
                        ("vigencia_sujeto", vig.get(s))]
            if cl.principal_fijo:
                puntos, origen = rh.elige_fechas(fallback)
                if cl.tipo == "member_of":
                    membresias_clase.append((s, cl.principal_fijo, puntos, origen, f"wd:{qid}|P31|{cl.clase}"))
                    continue
                enunciados = [("P31", cl.principal_fijo, None, cl.clase)]
            else:
                enunciados = rh.con_fecha_ganan(princ.get(qid, []))
            resuelto = False
            for prop in rh.PROPS_PRINCIPAL + ("P31",):
                for p, o, pq, st in enunciados:
                    if p != prop:
                        continue
                    cands = [x for x in rh.candidatos_de(o, alias, por_ref)
                             if x.entity_id != s and x.entity_id not in es_org]
                    puntos, origen = rh.elige_fechas([("calificador", pq)] + fallback)
                    trozos = rh.parte_por_fragmentos(puntos, cands, excluir=succ.get(s, set()) | {s},
                                                     recorta_siempre=rh.fechas_prestadas(origen))
                    for obj, pts, rec in trozos:
                        base = f"wd:{qid}|{p}|{o}|{st}"
                        attrs = {"fechas": origen, "wikidata": {"prop": p, "principal": o, "clase": cl.clase}}
                        if rec:
                            attrs["recortada"] = True
                        filas_dep.append(rh.Relacion(s, obj, cl.tipo, pts,
                                                     base if len(trozos) == 1 else f"{base}|{obj}", attrs))
                        resuelto = True
                if resuelto:
                    break
            if not resuelto:
                sin_principal["sin_P17_P361" if not enunciados else "principal_no_cargado"] += 1

        malas = rh.ciclos_coetaneos((r.subject_id, r.object_id, r.puntos) for r in filas_dep)
        if malas:
            print(f"  descarto {len(malas)} aristas que cierran un ciclo coetaneo", flush=True)
        vivos_dep = set()
        for r in rh.fusiona(filas_dep):
            if (r.subject_id, r.object_id) in malas:
                c["dep_ciclo"] += 1
                continue
            c[f"dep_{r.relation_type}"] += db.inserta(cur, asrt_dep, r, actualiza=args.reprocesar)
            c["dep_afirmadas"] += 1
            vivos_dep.add(r.src_ref)
        if args.reprocesar:
            c["dep_purgadas"] += db.purga(cur, asrt_dep, vivos_dep)

        # ── Pasada 3: pertenencias y alianzas ────────────────────────────────
        asrt_mem = db.afirmacion(cur, src, "P463 + P527 (pertenencia a alianzas y organizaciones)",
            "Miembro de (P463, en el miembro) y tiene parte (P527, en la alianza militar), con P580/P582. "
            "Solo alianzas militares y la lista de relaciones_hist.ORGANIZACIONES.")
        asrt_org = db.afirmacion(cur, src, "P31/P571/P576 (organizaciones)",
            "Organizaciones creadas como polity para ser destino de member_of: clase, fundacion y disolucion.")

        def org_valida(o: str) -> bool:
            return o in rh.ORGANIZACIONES or orgs.get(o, {}).get("alianza") == "true"

        # (sujeto, org) -> [(puntuacion, Relacion-sin-objeto-resuelto)]
        candidatas: dict[tuple[str, str], list[tuple[int, str, rh.Puntos, str, dict]]] = defaultdict(list)
        for f in wd["p463"]:
            suj = qid_de.get(f["e"])
            if suj is None or not org_valida(f["o"]):
                continue
            pq = rh.puntos_fila(f)
            # Sin la vigencia del sujeto como ultimo recurso, a proposito: «Alemania miembro de
            # las Potencias Centrales 1871-1918» es lo que salia, y es falso. Sin fecha, la
            # fila queda abierta con precision `unknown`, que el mapa ya sabe tratar.
            puntos, origen = rh.elige_fechas([("calificador", pq), ("existencia_org", _vigencia_org(orgs.get(f["o"], {})))])
            if rh.fechas_prestadas(origen) and vig.get(suj.entity_id):
                # La vida de la organizacion no puede desbordar la del miembro.
                puntos = rh.interseccion(puntos, vig[suj.entity_id])
                if puntos is None:
                    continue
            candidatas[(suj.entity_id, f["o"])].append(
                (2 * bool(pq and pq[0]) + 1, f"wd:{f['e']}|P463|{f['o']}|{f['st']}", puntos, origen, {"prop": "P463"}))
        for f in wd["alianzas"]:
            if f["m"] not in qid_de and not rh.expande_alias(f["m"], alias):
                continue
            pq = rh.puntos_fila(f)
            puntos, origen = rh.elige_fechas([("calificador", pq), ("existencia_org", _vigencia_org(orgs.get(f["a"], {})))])
            cands = [x for x in rh.candidatos_de(f["m"], alias, por_ref) if x.entity_id not in es_org]
            trozos = rh.parte_por_fragmentos(puntos, cands, recorta_siempre=rh.fechas_prestadas(origen))
            for suj, pts, rec in trozos:
                attrs = {"prop": "P527", "miembro": f["m"]}
                if rec:
                    attrs["recortada"] = True
                base = f"wd:{f['a']}|P527|{f['m']}|{f['st']}"
                candidatas[(suj, f["a"])].append(
                    (2 * bool(pq and pq[0]), base if len(trozos) == 1 else f"{base}|{suj}", pts, origen, attrs))
        for s, o, puntos, origen, ref in membresias_clase:
            candidatas[(s, o)].append((0, ref, puntos, origen, {"prop": "P31", "clase": "Q26879769"}))

        # Por par, la propiedad mas solida y todas sus filas (un miembro puede entrar y salir).
        elegidas: list[tuple[str, str, int, str, rh.Puntos, str, dict]] = []
        for (s, o), lista in candidatas.items():
            mejor = max(p for p, *_ in lista)
            prop = next(a["prop"] for p, _, _, _, a in lista if p == mejor)
            for p, ref, pts, origen, attrs in lista:
                # Si el miembro tiene un enunciado propio fechado, los que no lo tienen (y
                # tomarian la fecha de la alianza) sobran.
                if attrs["prop"] == prop and (mejor < 2 or p >= 2):
                    elegidas.append((s, o, p, ref, pts, origen, attrs))

        org_ent: dict[str, str] = {}
        creadas = 0
        for o in sorted({o for _, o, *_ in elegidas}):
            d = orgs.get(o, {})
            existia = rh.Ref("wikidata", o) in por_ref
            kind = rh.kind_de_organizacion(o, d.get("alianza") == "true")
            org_ent[o] = db.crea_organizacion(cur, o, kind, d.get("es"), d.get("en"),
                                              _vigencia_org(d) or (None, None, None, None, "unknown"), asrt_org)
            if not existia and rh.Ref("wikidata", o) not in por_ref:
                por_ref[rh.Ref("wikidata", o)] = rh.Candidato(org_ent[o], None, None)
                creadas += 1
        cur.execute("SELECT count(*) FROM hist.polity WHERE assertion_id = %s", (asrt_org,))
        c["org_polities_total"] = cur.fetchone()[0]

        vivos_mem = set()
        miembros_de: dict[str, dict[str, rh.Puntos]] = defaultdict(dict)
        filas_mem: list[rh.Relacion] = []
        for s, o, _, ref, pts, origen, attrs in elegidas:
            obj = org_ent[o]
            if obj == s:
                continue
            attrs = dict(attrs, fechas=origen, organizacion_qid=o)
            filas_mem.append(rh.Relacion(s, obj, "member_of", pts, ref, attrs))
            # Solo se parea con la fecha PROPIA del miembro (calificador de su enunciado): con
            # la de la alianza, Italia salia «aliada» de Belgica desde 1914 cuando entro en 1915.
            if orgs.get(o, {}).get("alianza") == "true" and origen.startswith("inicio:calificador"):
                miembros_de[o].setdefault(s, pts)
        for r in rh.fusiona(filas_mem):
            c["mem_member_of"] += db.inserta(cur, asrt_mem, r, actualiza=args.reprocesar)
            c["mem_afirmadas"] += 1
            vivos_mem.add(r.src_ref)
        if args.reprocesar:
            c["mem_purgadas"] += db.purga(cur, asrt_mem, vivos_mem)

        asrt_ali = db.afirmacion(cur, src, "P463/P527 -> allied_with (derivada)",
            f"Pares de aliados deducidos de la pertenencia a una misma alianza militar de <= {rh.MAX_MIEMBROS_PAREADOS} "
            "miembros cargados, con la interseccion de sus vigencias. Deduccion nuestra sobre datos de Wikidata: "
            "si la fecha de un miembro es la de la alianza (no la suya), el par puede empezar antes de tiempo.",
            confidence="possible", evidence_kind="reconstructed")
        vivos_ali = set()
        pares: list[rh.Relacion] = []
        for o, miembros in sorted(miembros_de.items()):
            for a, b, pts in rh.pares_alianza(miembros):
                pares.append(rh.Relacion(a, b, "allied_with", pts, f"alianza:{o}|{a}|{b}",
                                         {"organizacion": org_ent[o], "organizacion_qid": o,
                                          "fechas": "interseccion_miembros"}))
        for r in rh.fusiona(pares):
            c["ali_allied_with"] += db.inserta(cur, asrt_ali, r, actualiza=args.reprocesar)
            c["ali_afirmadas"] += 1
            vivos_ali.add(r.src_ref)
        if args.reprocesar:
            c["ali_purgadas"] += db.purga(cur, asrt_ali, vivos_ali)

        c["org_creadas_ahora"] = creadas
        for k, v in sorted(sin_principal.items()):
            c[f"dep_no_resueltas_{k}"] = v
        if args.dry_run:
            conn.rollback()
            print("DRY-RUN: nada escrito", flush=True)
        else:
            conn.commit()
    print("OK  " + " ".join(f"{k}={v}" for k, v in sorted(c.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
