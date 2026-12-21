"""Gobiernos desde Wikidata: partido e ideologia de los mandatos y gobiernos subnacionales.

Migraciones 151-153. Dos fases, que por defecto van juntas (`--fase todo`):

  * SUBNACIONAL. Presidentes de las CCAA y gobernadores de EE. UU.: titulares (P39) del cargo
    de cada unidad de `catalogs/gobierno_unidades.csv`, mas el P6 de la unidad cuando no repite
    un P39 (`gobiernos.deduplica`). Cuelgan de la `geo.entidad` de la unidad
    (`hist.tenure.polity_id` = su entity_id), resuelta por `ine_ccaa:NN` / `adm1:US-XX`; el QID
    de la unidad se apunta en `geo.entidad_codigo` ('wikidata').
  * PARTIDOS. Para las personas de los mandatos en alcance (los nacionales de
    `load_wikidata_hist.py` y los subnacionales): afiliaciones P102 con sus fechas, el P102
    calificador de los enunciados P6/P35/P39 (`attrs.origen = 'calificador'`), y de cada
    partido su nombre, sigla, color (P465), fundacion/disolucion, posicion (P1387, traducida a
    `hist.posicion_politica`) e ideologia (P1142). Al final, el casamiento con
    `elections.partido` de `catalogs/hist_partidos.csv`.

PRIMERO SE DESCARGA, LUEGO SE ESCRIBE. Todas las consultas a WDQS (una cada vez, con pausa y
reintentos; `--cache DIR` las guarda por la huella de la consulta) van antes de abrir las
escrituras, que se hacen en UNA transaccion: un lote que falla termina con codigo 1 sin haber
escrito nada. `--dry-run` lo hace todo y lo deshace (ROLLBACK), e imprime candidatos de
casamiento por familia de sigla.

IDEMPOTENTE. Afirmaciones reutilizadas por locator, `src_ref` por enunciado de Wikidata y
`ON CONFLICT DO NOTHING`: con la misma cache la segunda pasada da `nuevas=0`. `--reprocesar`
reescribe lo que difiera y borra lo que Wikidata ya no afirma (solo en el alcance pedido).

ALCANCE. `--solo-qid Q29` (repetible) limita las polities nacionales; `--unidad ine_ccaa:09`
(repetible) las unidades subnacionales. Si se da uno solo, el otro alcance queda vacio. Sin
ninguno, todo. `--solo N`: las N primeras polities nacionales (ensayo).

Uso:  docker run --rm --network datamaps_net -e DATABASE_URL -e PYTHONPATH=/app \
          -v <repo>/ingest:/app -v <repo>/scripts:/scripts -v /tmp/wdcache:/cache -w /app \
          --entrypoint python datamaps-ingest:latest /scripts/load_wikidata_gobiernos.py \
          --cache /cache [--solo-qid Q29] [--unidad ine_ccaa:09] [--dry-run] [--reprocesar]
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import psycopg

from datamaps_ingest import gobiernos as gb
from datamaps_ingest import gobiernos_db as db
from datamaps_ingest.relaciones_hist_db import admite_fechas_ac, afirmacion

NOTA_PARTIDO = ("Partidos (P31 partido politico por P102): nombre, sigla (P1813), color (P465), "
                "fundacion (P571) y disolucion (P576).")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", type=Path, default=None, help="cache de respuestas de WDQS")
    ap.add_argument("--dry-run", action="store_true", help="todo y ROLLBACK")
    ap.add_argument("--reprocesar", action="store_true",
                    help="reescribe lo que difiera y borra lo que Wikidata ya no afirma")
    ap.add_argument("--solo", type=int, default=0, metavar="N",
                    help="ensayo con las N primeras polities nacionales")
    ap.add_argument("--solo-qid", action="append", default=[], metavar="QID",
                    help="polity nacional por QID (repetible)")
    ap.add_argument("--unidad", action="append", default=[], metavar="REF",
                    help="unidad subnacional de gobierno_unidades.csv (repetible)")
    ap.add_argument("--fase", choices=("partidos", "subnacional", "todo"), default="todo")
    args = ap.parse_args(argv)

    unidades = gb.lee_unidades()
    casamientos = gb.lee_partidos()
    filtrado = bool(args.solo_qid or args.unidad)
    if args.unidad:
        pedidas = set(args.unidad)
        desconocidas = pedidas - {u.unidad for u in unidades}
        if desconocidas:
            print(f"unidades que no estan en gobierno_unidades.csv: {sorted(desconocidas)}")
            return 2
        unidades = [u for u in unidades if u.unidad in pedidas]
    elif filtrado:
        unidades = []
    if args.fase == "partidos":
        unidades_sub = []
    else:
        unidades_sub = unidades
    c: Counter = Counter()

    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=False) as conn, \
            conn.cursor() as cur:
        admite_fechas_ac(cur)
        # ── Alcance ─────────────────────────────────────────────────────────────
        cur.execute("""SELECT ec.code, p.entity_id::text FROM hist.v_entity_code ec
                         JOIN hist.v_polity p ON p.entity_id = ec.entity_id
                        WHERE ec.scheme = 'wikidata' ORDER BY ec.code""")
        polities = dict(cur.fetchall())
        if args.solo_qid:
            polities = {q: e for q, e in polities.items() if q in set(args.solo_qid)}
        elif filtrado:
            polities = {}
        if args.solo:
            polities = dict(sorted(polities.items())[: args.solo])
        resueltas: dict[str, tuple[int, str]] = {}
        for u in unidades:
            r = db.resuelve_unidad(cur, u.unidad)
            if r is None:
                c["unidades_sin_entidad"] += 1
                print(f"  {u.unidad} ({u.qid}): no hay geo.entidad; se salta", flush=True)
            else:
                resueltas[u.unidad] = r
        cur.execute(
            """SELECT DISTINCT ec.code FROM hist.tenure t
                 JOIN hist.v_entity_code ec ON ec.entity_id = t.person_id AND ec.scheme = 'wikidata'
                WHERE t.polity_id::text = ANY(%s)""",
            (sorted(polities.values()) + sorted(e for _, e in resueltas.values()),))
        personas_bd = {q for (q,) in cur.fetchall()}
        conn.rollback()  # nada abierto mientras se habla con WDQS
        print(f"alcance: {len(polities)} polities nacionales, {len(resueltas)}/{len(unidades)} "
              f"unidades, {len(personas_bd)} personas con mandato en la BD", flush=True)

        # ── Descarga ────────────────────────────────────────────────────────────
        subs = [u for u in unidades_sub if u.unidad in resueltas]
        cargos = sorted({cg for u in subs for cg in u.cargos})
        p39 = db.por_lotes(cargos, gb.SPARQL_CARGO, "p39", args.cache, lote=20) if cargos else []
        p6u = (db.por_lotes([u.qid for u in subs], gb.SPARQL_MANDATO, "p6u", args.cache)
               if subs else [])
        mandatos_sub: dict[str, list[gb.Mandato]] = {}
        for u in subs:
            m39 = gb.mandatos([f for f in p39 if f["c"] in u.cargos], u.rol, u.desde, "P39", c)
            m6 = gb.mandatos([f for f in p6u if f["u"] == u.qid and f["rol"] == u.rol], u.rol,
                             u.desde, "P6", c)
            mandatos_sub[u.unidad], dup = gb.deduplica(m39, m6)
            c["p6_repetidos"] += dup
        nacionales: list[gb.Mandato] = []
        partidos_wd: dict[str, gb.InfoPartido] = {}
        afs: dict[str, list[gb.Afiliacion]] = {}
        posiciones: list[gb.Clase] = []
        ideologias: list[gb.Clase] = []
        if args.fase != "subnacional":
            if polities:
                filas = db.por_lotes(sorted(polities), gb.SPARQL_MANDATO, "p6n", args.cache)
                nacionales = [m for m in gb.mandatos(filas, None, None, "P6", Counter())
                              if m.partido]
            personas = sorted(personas_bd | {m.persona for ms in mandatos_sub.values() for m in ms})
            afs = gb.afiliaciones(db.por_lotes(personas, gb.SPARQL_P102, "p102", args.cache))
            qids_p = sorted({a.partido for v in afs.values() for a in v}
                            | {m.partido for ms in mandatos_sub.values() for m in ms if m.partido}
                            | {m.partido for m in nacionales})
            partidos_wd = gb.info_partidos(
                db.por_lotes(qids_p, gb.SPARQL_PARTIDO, "partido", args.cache, lote=100))
            posiciones, no_pos = gb.posiciones(
                db.por_lotes(qids_p, gb.SPARQL_POSICION, "posicion", args.cache, lote=100))
            ideologias = gb.clases_de(
                db.por_lotes(qids_p, gb.SPARQL_IDEOLOGIA, "ideologia", args.cache, lote=100))
            c["posiciones_sin_traducir"] = sum(no_pos.values())
            print(f"WDQS: {len(personas)} personas, {sum(map(len, afs.values()))} P102, "
                  f"{len(qids_p)} partidos, {len(posiciones)} posiciones "
                  f"(+{c['posiciones_sin_traducir']} sin traducir: {dict(no_pos.most_common(5))}), "
                  f"{len(ideologias)} ideologias, {len(nacionales)} P6/P35 con pq:P102",
                  flush=True)
        print(f"WDQS: {len(p39)} filas P39, {len(p6u)} P6 de unidad, "
              f"{sum(map(len, mandatos_sub.values()))} mandatos subnacionales", flush=True)

        # ── Escritura (una transaccion) ─────────────────────────────────────────
        src = db.fuente_wikidata(cur)
        asrt_sub = afirmacion(cur, src, "P39 + P6 (mandatos subnacionales)",
            "Titulares (P39 con P580/P582) del cargo de cada unidad de "
            "catalogs/gobierno_unidades.csv, recortados a su fecha desde, mas el P6 de la unidad "
            "que no repite un P39 (misma persona, inicio a <= 31 dias).")
        asrt_p102 = afirmacion(cur, src, "P102 (afiliacion a partido)",
            "Miembro del partido politico (P102) con P580/P582. Sin fecha no se sabe cuando: "
            "hist.partido_de solo lo usa si es el unico de la persona.")
        asrt_calif = afirmacion(cur, src, "P6/P35/P39 + pq:P102 (partido en el mandato)",
            "Partido como calificador P102 del enunciado del mandato: dura lo que el mandato.")
        asrt_par = afirmacion(cur, src, "P571/P576/P465/P1813 (partidos)", NOTA_PARTIDO)
        asrt_pos = afirmacion(cur, src, "P1387 (posicion politica)",
            "Posicion en el espectro (P1387) traducida a hist.posicion_politica; los valores que "
            "no son una posicion no se cargan.")
        asrt_ide = afirmacion(cur, src, "P1142 (ideologia)", "Ideologia (P1142) tal cual.")
        cmp = {"actualiza": args.reprocesar}

        def ent_persona(qid: str, nombre: str | None, asrt: str) -> str:
            return db.persona(cur, qid, nombre, asrt, c)

        tenure_de: dict[str, str] = {}
        vivos_sub: set[str] = set()
        for u in subs:
            ident, polity = resueltas[u.unidad]
            r = db.escribe_qid_unidad(cur, ident, u.qid)
            if r > 0:
                c["unidad_qid_escrito"] += 1
            elif r < 0:
                c["unidad_qid_ocupado"] += 1
            for m in mandatos_sub[u.unidad]:
                per = ent_persona(m.persona, m.nombre, asrt_sub)
                attrs = dict(m.attrs, unidad=u.unidad)
                tid, nuevo = db.inserta_mandato(
                    cur, asrt_sub, polity, per, m.rol, m.puntos, m.src_ref, attrs,
                    f"Wikidata {m.attrs['prop']} {m.unidad}", **cmp)
                c["mandatos"] += nuevo
                tenure_de[m.src_ref] = tid
                vivos_sub.add(m.src_ref)
        if args.reprocesar and subs:
            c["mandatos_purgados"] += db.purga(cur, "hist.tenure", asrt_sub, vivos_sub,
                                               {resueltas[u.unidad][1] for u in subs})

        if args.fase != "subnacional":
            ent_partido: dict[str, str] = {}

            def partido_ent(qid: str) -> str:
                if qid not in ent_partido:
                    info = partidos_wd.get(qid) or gb.InfoPartido(qid, None, None, None, None,
                                                                  None)
                    ent_partido[qid] = db.partido(cur, info, asrt_par, c, **cmp)
                return ent_partido[qid]

            vivos: dict[str, set[str]] = defaultdict(set)
            personas_ent: set[str] = set()
            for qid, lista in sorted(afs.items()):
                per = ent_persona(qid, None, asrt_p102)
                personas_ent.add(per)
                for a in lista:
                    c["afiliaciones"] += db.inserta_afiliacion(
                        cur, asrt_p102, per, partido_ent(a.partido), a.puntos, a.src_ref,
                        {"origen": "P102"}, **cmp)
                    vivos["p102"].add(a.src_ref)
            # Calificadores: subnacionales (mandato recien escrito) y nacionales (el mandato de
            # load_wikidata_hist con la misma persona, rol e inicio).
            califs: list[tuple[str, gb.Mandato]] = []
            for ms in mandatos_sub.values():
                califs += [(tenure_de[m.src_ref], m) for m in ms if m.partido]
            for m in nacionales:
                per = db.entidad_de_qid(cur, m.persona)
                cur.execute(
                    """SELECT id::text FROM hist.tenure
                        WHERE polity_id = %s AND role = %s AND person_id = %s
                          AND start_earliest IS NOT DISTINCT FROM %s ORDER BY id LIMIT 1""",
                    (polities[m.unidad], m.rol, per, m.puntos[0]))
                r = cur.fetchone()
                if r is None:
                    c["calificador_sin_mandato"] += 1
                    continue
                califs.append((r[0], m))
            for tid, m in califs:
                per = ent_persona(m.persona, m.nombre, asrt_calif)
                personas_ent.add(per)
                ref = f"{m.src_ref}|pq:P102|{m.partido}"
                c["afiliaciones_calificador"] += db.inserta_afiliacion(
                    cur, asrt_calif, per, partido_ent(m.partido), m.puntos, ref,
                    {"origen": "calificador", "tenure_id": tid}, **cmp)
                vivos["calif"].add(ref)
            for p in posiciones:
                c["posiciones"] += db.inserta_posicion(
                    cur, asrt_pos, partido_ent(p.partido), p.posicion, p.valor, p.puntos,
                    p.src_ref, p.etiqueta or "", **cmp)
                vivos["pos"].add(p.src_ref)
            for p in ideologias:
                c["ideologias"] += db.inserta_ideologia(
                    cur, asrt_ide, partido_ent(p.partido), p.valor, p.etiqueta, p.puntos,
                    p.src_ref, **cmp)
                vivos["ide"].add(p.src_ref)
            if args.reprocesar:
                partidos_ent = set(ent_partido.values())
                c["purgadas"] += db.purga(cur, "hist.affiliation", asrt_p102, vivos["p102"],
                                          personas_ent)
                c["purgadas"] += db.purga(cur, "hist.affiliation", asrt_calif, vivos["calif"],
                                          personas_ent)
                c["purgadas"] += db.purga(cur, "hist.party_position", asrt_pos, vivos["pos"],
                                          partidos_ent)
                c["purgadas"] += db.purga(cur, "hist.party_ideology", asrt_ide, vivos["ide"],
                                          partidos_ent)
            c.update(db.casa_partidos(cur, casamientos))

        nuevas = sum(c[k] for k in ("personas", "partidos", "mandatos", "afiliaciones",
                                    "afiliaciones_calificador", "posiciones", "ideologias",
                                    "unidad_qid_escrito", "casamiento_nuevo"))
        c["nuevas"] = nuevas
        if args.dry_run:
            for qid, sig, sig_e, pid in db.sugerencias_casamiento(cur):
                print(f"  sugerencia de casamiento: {qid} {sig} -> elections.partido {pid} {sig_e}")
            conn.rollback()
            print("DRY-RUN: nada escrito", flush=True)
        else:
            conn.commit()
    print("OK  " + " ".join(f"{k}={v}" for k, v in sorted(c.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
