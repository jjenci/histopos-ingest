"""Puebla `hist.event`, `hist.succession` y `hist.tenure` (migracion 053) desde Wikidata.

POR QUE. Las 1.633 entidades de `hist.polity` solo tienen, hasta ahora, su linde
(OpenHistoricalMap). Wikidata afirma ademas CUANDO nacieron y desaparecieron (P571/P576),
QUIEN sucedio a quien (P1365/P1366) y QUIEN goberno cada una con que vigencia (P35 jefe de
Estado, P6 jefe de gobierno, calificadores P580/P582). Solo se consulta sobre las ~1.219
entidades que SI tienen QID (`hist.entity_code` scheme='wikidata'); las 414 que solo tienen
id de OHM quedan fuera porque no hay QID que preguntar, y eso se informa, no se oculta.

TRES PASADAS, TRES AFIRMACIONES. Cada una cuelga de la misma fuente `hist.source` con
title='Wikidata' que ya crea `load_ohm_codes.py` (get-or-create, se reutiliza tal cual), pero
con SU PROPIA `hist.assertion`: existencia, sucesion y mandato son afirmaciones distintas
aunque compartan fuente. Nada de esto toca una fila de `hist.polity` ni de
`hist.territory_shape`: son afirmaciones NUEVAS en tablas NUEVAS.

IDEMPOTENCIA SIN UNIQUE. Igual que `hist.entity_code`, estas tablas no llevan UNIQUE (dos
fuentes pueden repetir la misma arista con distinto tipo). La comprobacion de duplicados es
por los campos naturales del hecho -no por `assertion_id`-, para que relanzar el script tras
un fallo a mitad de carga no duplique lo que ya entro. Y COMMITEA POR LOTE: el fallo conocido
anterior fue un `conn.commit()` unico que perdio 40 minutos de peticiones a WDQS cuando el
proceso murio a mitad. Aqui cada lote de cada pasada se commitea en cuanto se procesa.

DE_FACTO / DE_JURE SIEMPRE NULL. Wikidata (P35/P6) nunca dice si el cargo se ejercio de
verdad o fue solo titular. NULL es la unica respuesta honesta.

PARTIDO DE LOS MANDATOS. Este script no lo carga: el partido es otro hecho, con otra fuente y
otras fechas. Lo hace `load_wikidata_gobiernos.py` (151-153: hist.affiliation, P102), que
tambien carga los mandatos subnacionales con `src_ref`. Las filas de aqui quedan con
`src_ref` NULL.

Uso:  docker run --rm --network datamaps_net -e DATABASE_URL=... \
          --entrypoint python datamaps-ingest:latest /scripts/load_wikidata_hist.py
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

import psycopg

SPARQL = "https://query.wikidata.org/sparql"
UA = "DataMaps-hist/0.1 (contacto en el repositorio del proyecto)"
LOTE = 300
ESPERA = 65.0
REINTENTOS = 4

_PREC = {11: "day", 10: "month", 9: "year", 8: "decade", 7: "century"}
_RE_FECHA = re.compile(r"^([+-]?\d+)-(\d{2})-(\d{2})T")


def wd_puntos(valor: str | None, prec: str | None) -> tuple[date | None, date | None, str]:
    """Literal de tiempo de Wikidata + su precision -> (earliest, latest, precision)."""
    if not valor or prec is None:
        return None, None, "unknown"
    etiqueta = _PREC.get(int(prec), "unknown")
    m = _RE_FECHA.match(valor)
    if not m or etiqueta == "unknown":
        return None, None, "unknown"
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        if etiqueta == "day":
            f = date(y, mo or 1, d or 1)
            return f, f, "day"
        if etiqueta == "month":
            mo = mo or 1
            return date(y, mo, 1), date(y, mo, calendar.monthrange(y, mo)[1]), "month"
        if etiqueta == "year":
            return date(y, 1, 1), date(y, 12, 31), "year"
        if etiqueta == "decade":
            return date(y, 1, 1), date(y + 9, 12, 31), "decade"
        if etiqueta == "century":
            start = (y // 100) * 100
            return date(start, 1, 1), date(start + 99, 12, 31), "century"
    except ValueError:
        return None, None, "unknown"
    return None, None, "unknown"


def _consulta(q: str) -> list[dict]:
    url = SPARQL + "?" + urllib.parse.urlencode({"query": q, "format": "json"})
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
    espera = ESPERA
    for intento in range(REINTENTOS):
        try:
            with urllib.request.urlopen(req, timeout=180) as fh:
                return json.load(fh)["results"]["bindings"]
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 502, 503, 504) or intento == REINTENTOS - 1:
                raise
            print(f"    {exc.code}; espero {espera:.0f}s", flush=True)
            time.sleep(espera)
            espera *= 1.5
    raise RuntimeError("agotados los reintentos")


def consulta_existencia(qids: list[str]) -> dict[str, dict]:
    """QID -> {incep:(val,prec), dissol:(val,prec)} desde P571/P576."""
    valores = " ".join(f"wd:{q}" for q in qids)
    q = f"""SELECT ?e ?incep ?incepPrec ?dissol ?dissolPrec WHERE {{
      VALUES ?e {{ {valores} }}
      OPTIONAL {{ ?e p:P571/psv:P571 ?in . ?in wikibase:timeValue ?incep ; wikibase:timePrecision ?incepPrec . }}
      OPTIONAL {{ ?e p:P576/psv:P576 ?di . ?di wikibase:timeValue ?dissol ; wikibase:timePrecision ?dissolPrec . }}
    }}"""
    out: dict[str, dict] = {}
    for b in _consulta(q):
        qid = b["e"]["value"].rsplit("/", 1)[-1]
        d = out.setdefault(qid, {})
        if "incep" in b:
            d["incep"] = (b["incep"]["value"], b["incepPrec"]["value"])
        if "dissol" in b:
            d["dissol"] = (b["dissol"]["value"], b["dissolPrec"]["value"])
    return out


def consulta_sucesion(qids: list[str]) -> list[tuple[str, str]]:
    """Lista de aristas (predecesor_qid, sucesor_qid), de P1365 y P1366 combinados."""
    valores = " ".join(f"wd:{q}" for q in qids)
    q = f"""SELECT ?e ?pred ?succ WHERE {{
      VALUES ?e {{ {valores} }}
      OPTIONAL {{ ?e wdt:P1365 ?pred }}
      OPTIONAL {{ ?e wdt:P1366 ?succ }}
    }}"""
    aristas: set[tuple[str, str]] = set()
    for b in _consulta(q):
        qid = b["e"]["value"].rsplit("/", 1)[-1]
        if "pred" in b:
            pred = b["pred"]["value"].rsplit("/", 1)[-1]
            aristas.add((pred, qid))
        if "succ" in b:
            succ = b["succ"]["value"].rsplit("/", 1)[-1]
            aristas.add((qid, succ))
    return sorted(aristas)


def consulta_mandato(qids: list[str]) -> list[dict]:
    """Filas crudas {e, role, holder, holderLabel, start/startPrec, end/endPrec} de P35+P6."""
    valores = " ".join(f"wd:{q}" for q in qids)
    q = f"""SELECT ?e ?role ?holder ?holderLabel ?start ?startPrec ?end ?endPrec WHERE {{
      VALUES ?e {{ {valores} }}
      {{ ?e p:P35 ?stmt . BIND("head_of_state" AS ?role) }}
      UNION
      {{ ?e p:P6 ?stmt . BIND("head_of_government" AS ?role) }}
      ?stmt (ps:P35|ps:P6) ?holder .
      OPTIONAL {{ ?stmt pqv:P580 ?sn . ?sn wikibase:timeValue ?start ; wikibase:timePrecision ?startPrec . }}
      OPTIONAL {{ ?stmt pqv:P582 ?en . ?en wikibase:timeValue ?end ; wikibase:timePrecision ?endPrec . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "es,en". ?holder rdfs:label ?holderLabel. }}
    }}"""
    filas = []
    for b in _consulta(q):
        filas.append({
            "e": b["e"]["value"].rsplit("/", 1)[-1],
            "role": b["role"]["value"],
            "holder": b["holder"]["value"].rsplit("/", 1)[-1],
            "label": b.get("holderLabel", {}).get("value"),
            "start": b.get("start", {}).get("value"), "startPrec": b.get("startPrec", {}).get("value"),
            "end": b.get("end", {}).get("value"), "endPrec": b.get("endPrec", {}).get("value"),
        })
    return filas


def get_or_create_fuente_wikidata(cur) -> str:
    # Su fila del registro (186): «wikidata» en raw.raw_sources.
    cur.execute("SELECT entity_id FROM hist.source WHERE source_kind='dataset' AND raw_source_id='wikidata'")
    r = cur.fetchone()
    if r:
        return r[0]
    cur.execute("INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
    src = cur.fetchone()[0]
    cur.execute(
        """INSERT INTO hist.source
             (entity_id, source_kind, title, url, license, attribution, raw_source_id, note)
           VALUES (%s,'dataset','Wikidata','https://www.wikidata.org','CC0-1.0',
                   'Wikidata contributors', 'wikidata',
                   'Existencia (P571/P576), sucesion (P1365/P1366) y mandatos (P35/P6, P580/P582).')""",
        (src,))
    return src


def nueva_afirmacion(cur, src: str, locator: str, note: str) -> str:
    cur.execute(
        """INSERT INTO hist.assertion (source_id, locator, evidence_kind, confidence, note)
           VALUES (%s,%s,'known','probable',%s) RETURNING id""",
        (src, locator, note))
    asrt = cur.fetchone()[0]
    cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                   SELECT id, %s FROM hist.interpretation WHERE is_default""", (asrt,))
    return asrt


def get_or_create_persona(cur, qid: str, label: str | None, asrt: str) -> str:
    cur.execute("SELECT entity_id FROM hist.v_entity_code WHERE scheme='wikidata' AND code=%s", (qid,))
    r = cur.fetchone()
    if r:
        cur.execute("SELECT 1 FROM hist.person WHERE entity_id=%s", (r[0],))
        if cur.fetchone():
            return r[0]
        ent = r[0]
    else:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('person') RETURNING id")
        ent = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id)
               VALUES (%s,'wikidata',%s,true,%s)""",
            (ent, qid, asrt))
    cur.execute(
        "INSERT INTO hist.person (entity_id, note, assertion_id) VALUES (%s,%s,%s)",
        (ent, label or f"Wikidata/{qid}", asrt))
    if label:
        cur.execute(
            """INSERT INTO hist.entity_name (entity_id, name, name_kind, is_primary, assertion_id)
               VALUES (%s,%s,'common',true,%s)""",
            (ent, label, asrt))
    return ent


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--solo", type=int, default=0, metavar="N",
                    help="ensayo: consulta solo los N primeros QID (para probar el SPARQL "
                         "sin gastar hora y media de peticiones a 1 req/min)")
    args = ap.parse_args(argv)

    dsn = os.environ["DATABASE_URL"]
    with psycopg.connect(dsn, autocommit=False) as conn, conn.cursor() as cur:
        # Solo la interpretacion por defecto (160), aqui y en los «ya esta» de abajo: lo que
        # afirme otra fuente ni recibe estos hechos ni impide escribirlos.
        cur.execute("SELECT code, entity_id FROM hist.v_entity_code WHERE scheme='wikidata'")
        qid_de = dict(cur.fetchall())
        conn.commit()
        qids = sorted(qid_de)
        cur.execute("SELECT count(*) FROM hist.v_polity")
        n_polities = cur.fetchone()[0]
        if args.solo:
            qids = qids[: args.solo]
            print(f"ENSAYO: solo {len(qids)} QID", flush=True)
        print(f"{len(qids)} entidades con QID (de {n_polities} totales en hist.polity)", flush=True)

        src = get_or_create_fuente_wikidata(cur)
        conn.commit()

        # ── Pasada 1: existencia (P571/P576) ────────────────────────────────
        asrt_exist = nueva_afirmacion(cur, src, "P571/P576",
            "Fecha de fundacion (P571) y disolucion (P576) por QID.")
        conn.commit()
        n_incep = n_dissol = 0
        for i in range(0, len(qids), LOTE):
            if i:
                time.sleep(ESPERA)
            trozo = qids[i:i + LOTE]
            try:
                res = consulta_existencia(trozo)
            except Exception as exc:
                print(f"  existencia lote {i//LOTE}: fallo ({exc}); se omite", flush=True)
                continue
            for qid, d in res.items():
                ent = qid_de.get(qid)
                if not ent:
                    continue
                for clave, kind in (("incep", "inception"), ("dissol", "dissolution")):
                    if clave not in d:
                        continue
                    se, sl, prec = wd_puntos(*d[clave])
                    if se is None:
                        continue
                    cur.execute(
                        """SELECT 1 FROM hist.v_event ev
                             JOIN hist.event_participant ep
                               ON ep.event_id=ev.entity_id AND ep.participant_id=%s
                            WHERE ev.event_kind=%s""",
                        (ent, kind))
                    if cur.fetchone():
                        continue
                    cur.execute("INSERT INTO public.entities (entity_type) VALUES ('event') RETURNING id")
                    ev = cur.fetchone()[0]
                    cur.execute(
                        """INSERT INTO hist.event
                             (entity_id, event_kind, start_earliest, start_latest,
                              end_earliest, end_latest, precision, note, assertion_id)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (ev, kind, se, sl, se, sl, prec, f"Wikidata {'P571' if kind=='inception' else 'P576'}", asrt_exist))
                    cur.execute(
                        """INSERT INTO hist.event_participant (event_id, participant_id, role)
                           VALUES (%s,%s,'subject')""",
                        (ev, ent))
                    if kind == "inception":
                        n_incep += 1
                    else:
                        n_dissol += 1
            conn.commit()
            print(f"  existencia lote {i//LOTE+1}/{(len(qids)+LOTE-1)//LOTE}: inception={n_incep} dissolution={n_dissol}", flush=True)

        # ── Pasada 2: sucesiones (P1365/P1366) ──────────────────────────────
        asrt_succ = nueva_afirmacion(cur, src, "P1365/P1366",
            "Sustituye a / sustituido por. Wikidata no afirma el TIPO de discontinuidad: succession_kind='unspecified'.")
        conn.commit()
        n_succ = 0
        for i in range(0, len(qids), LOTE):
            if i:
                time.sleep(ESPERA)
            trozo = qids[i:i + LOTE]
            try:
                aristas = consulta_sucesion(trozo)
            except Exception as exc:
                print(f"  sucesion lote {i//LOTE}: fallo ({exc}); se omite", flush=True)
                continue
            for pred_qid, succ_qid in aristas:
                pred = qid_de.get(pred_qid)
                succ = qid_de.get(succ_qid)
                if not pred or not succ:
                    continue  # el otro extremo no tiene QID cargado: fuera de alcance
                cur.execute(
                    """SELECT 1 FROM hist.v_succession
                        WHERE predecessor_id=%s AND successor_id=%s AND succession_kind='unspecified'""",
                    (pred, succ))
                if cur.fetchone():
                    continue
                cur.execute(
                    """INSERT INTO hist.succession
                         (predecessor_id, successor_id, succession_kind, continuity, assertion_id)
                       VALUES (%s,%s,'unspecified','unknown',%s)""",
                    (pred, succ, asrt_succ))
                n_succ += 1
            conn.commit()
            print(f"  sucesion lote {i//LOTE+1}/{(len(qids)+LOTE-1)//LOTE}: acumulado={n_succ}", flush=True)

        # ── Pasada 3: mandatos (P35/P6 + P580/P582) ─────────────────────────
        asrt_tenure = nueva_afirmacion(cur, src, "P35/P6 + P580/P582",
            "Jefe de Estado (P35) y jefe de gobierno (P6), con vigencia por calificadores. de_facto/de_jure quedan NULL: Wikidata no se pronuncia.")
        conn.commit()
        n_tenure = n_personas = 0
        for i in range(0, len(qids), LOTE):
            if i:
                time.sleep(ESPERA)
            trozo = qids[i:i + LOTE]
            try:
                filas = consulta_mandato(trozo)
            except Exception as exc:
                print(f"  mandato lote {i//LOTE}: fallo ({exc}); se omite", flush=True)
                continue
            for f in filas:
                polity = qid_de.get(f["e"])
                if not polity:
                    continue
                # `get_or_create_persona` ya hace el get-or-create por QID; lo que habia
                # aqui era un intento de contar personas nuevas que no contaba nada
                # (`cur.execute` devuelve el cursor, siempre verdadero) y ademas dejaba un
                # resultset sin consumir. El conteo real se saca al final con un COUNT.
                persona = get_or_create_persona(cur, f["holder"], f["label"], asrt_tenure)
                se, sl, _ = wd_puntos(f["start"], f["startPrec"])
                ee, el, prec_e = wd_puntos(f["end"], f["endPrec"])
                prec = prec_e if ee else ("year" if se else "unknown")
                cur.execute(
                    """SELECT 1 FROM hist.v_tenure
                        WHERE person_id=%s AND polity_id=%s AND role=%s
                          AND start_earliest IS NOT DISTINCT FROM %s
                          AND end_earliest IS NOT DISTINCT FROM %s""",
                    (persona, polity, f["role"], se, ee))
                if cur.fetchone():
                    continue
                cur.execute(
                    """INSERT INTO hist.tenure
                         (person_id, polity_id, role, start_earliest, start_latest,
                          end_earliest, end_latest, precision, note, assertion_id)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (persona, polity, f["role"], se, sl, ee, el, prec,
                     f"Wikidata {'P35' if f['role']=='head_of_state' else 'P6'}", asrt_tenure))
                n_tenure += 1
            conn.commit()
            print(f"  mandato lote {i//LOTE+1}/{(len(qids)+LOTE-1)//LOTE}: acumulado={n_tenure}", flush=True)

        cur.execute("SELECT count(*) FROM hist.person")
        n_personas = cur.fetchone()[0]
        conn.commit()

    print(f"OK  inception={n_incep} dissolution={n_dissol} succession={n_succ} tenure={n_tenure} hist.person={n_personas}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
