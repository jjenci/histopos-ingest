"""Gobiernos (151-153): MEDIR la cobertura de Wikidata y grabar las fixtures de los tests.

No toca ninguna BD: solo pregunta a WDQS, con las MISMAS plantillas que el cargador
(`datamaps_ingest.gobiernos`), asi que sus cifras y las de la carga son comparables.

  1. Unidades con ISO 3166-2 de España (CCAA) y EE. UU. y su cargo (P1313): de aqui sale
     `catalogs/gobierno_unidades.csv` (`--catalogo` imprime las filas candidatas).
  2. Casos de prueba: titulares (P39) de los cargos de Cataluña, Extremadura, California y
     Virginia Occidental; P6/P35 de España y de Cataluña; P102 de esos titulares; nombre,
     sigla, color, posicion (P1387) e ideologia (P1142) de sus partidos.
  3. Las etiquetas de los QID de posicion, para fijar `gobiernos.POSICIONES` contra el
     endpoint y no de memoria.

Con `--grabar DIR` deja las respuestas crudas (bindings) en `DIR/<nombre>.json`: son las
fixtures de `ingest/tests/test_gobiernos.py`. Una peticion cada vez, con pausa y reintentos
(`relaciones_hist_db.consulta_sparql`), y `--cache` para no repetirlas.

Uso:  docker run --rm -e PYTHONPATH=/app -v <repo>/ingest:/app -v <repo>/scripts:/scripts \
          -v /tmp/wdcache:/cache -v <repo>/ingest/tests/fixtures/gobiernos:/fx -w /app \
          --entrypoint python datamaps-ingest:latest /scripts/medir_gobiernos.py \
          --cache /cache --grabar /fx [--catalogo]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from datamaps_ingest import gobiernos as gb
from datamaps_ingest import relaciones_hist as rh
from datamaps_ingest import relaciones_hist_db as db
from datamaps_ingest.gobiernos_db import UA

#: Cargos de prueba por ISO de la unidad. Extremadura no tiene P1313: su cargo sale de P1001
#: («ambito») del propio cargo, medido en la fase de plan.
CARGOS_FIJOS = {"ES-EX": "Q3049413", "ES-CN": "Q967418", "ES-CE": "Q6745827"}
PRUEBA_ISO = ("ES-CT", "ES-EX", "US-CA", "US-WV")
PRUEBA_UNIDADES = ("Q29",)  # + la QID de Cataluña, que sale de la consulta de unidades
#: Candidatos a posicion que se etiquetan siempre: los de `POSICIONES`, socialismo (mal puesto a
#: veces en P1387) y tres QID que se habian supuesto de memoria y resultaron ser otra cosa
#: (Q214503 bloque d, Q49768 SPD, Q194170 FC Aktobe): por eso se miden.
CANDIDATOS_POSICION = (
    "Q214503", "Q49768", "Q737014", "Q194170", "Q844072", "Q76074", "Q204481", "Q1030814",
    "Q1129409", "Q15141601", "Q164597", "Q6587194", "Q127869500", "Q23018230", "Q3289782",
    "Q7272",
)
SPARQL_ETIQUETAS = """SELECT ?v ?es ?en WHERE {{
  VALUES ?v {{ {valores} }}
  OPTIONAL {{ ?v rdfs:label ?es FILTER(lang(?es)="es") }}
  OPTIONAL {{ ?v rdfs:label ?en FILTER(lang(?en)="en") }}
}}"""
DESDE_PERSONAS = dt.date(1900, 1, 1)


def _crudo(q: str, nombre: str, cache: Path | None) -> list[dict]:
    huella = hashlib.sha1(q.encode()).hexdigest()[:10]
    return db.consulta_sparql(q, f"medir_{nombre}_{huella}", cache, ua=UA)


def _graba(dirn: Path | None, nombre: str, bindings: list[dict]) -> None:
    if dirn is None:
        return
    dirn.mkdir(parents=True, exist_ok=True)
    (dirn / f"{nombre}.json").write_text(
        json.dumps(bindings, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n",
        encoding="utf-8")


def _recorte_p39(bindings: list[dict], n_antiguos: int = 3) -> list[dict]:
    """Fixture de P39 recortada: los enunciados que acaban desde 1900 (o siguen abiertos) y,
    por cargo, los `n_antiguos` mas antiguos, que bastan para probar el recorte por `desde`
    (Cataluña trae 144 titulares desde 1359)."""
    por_st: dict[str, list[dict]] = {}
    for b in bindings:
        por_st.setdefault(b["st"]["value"], []).append(b)
    quedan, antiguos = set(), {}
    for st, bs in por_st.items():
        f = rh.aplana(bs[:1])[0]
        fin = f.get("f")
        if not fin or fin[:4] >= str(DESDE_PERSONAS.year):
            quedan.add(st)
        antiguos.setdefault(f["c"], []).append((f.get("s") or "~", st))
    for lista in antiguos.values():
        quedan |= {st for _, st in sorted(lista)[:n_antiguos]}
    return [b for b in bindings if b["st"]["value"] in quedan]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--grabar", type=Path, default=None, metavar="DIR")
    ap.add_argument("--catalogo", action="store_true",
                    help="imprime filas candidatas de gobierno_unidades.csv")
    args = ap.parse_args(argv)

    # ── 1. Unidades y cargos ─────────────────────────────────────────────────────
    uni = _crudo(gb.SPARQL_UNIDADES.format(), "unidades", args.cache)
    filas = rh.aplana(uni)
    por_iso: dict[str, dict] = {}
    for f in filas:
        d = por_iso.setdefault(f["iso"], {"u": set(), "c": set(), "es": f.get("es"),
                                          "en": f.get("en")})
        d["u"].add(f["u"])
        if f.get("c"):
            d["c"].add(f["c"])
    ccaa = {i: d for i, d in por_iso.items() if i in gb.ISO_A_INE_CCAA}
    eeuu = {i: d for i, d in por_iso.items() if i.startswith("US-")}
    print(f"CCAA con ISO: {len(ccaa)}/19, con P1313: {sum(bool(d['c']) for d in ccaa.values())}")
    print(f"EE. UU. con ISO: {len(eeuu)}, con P1313: {sum(bool(d['c']) for d in eeuu.values())}")
    for i, d in sorted(ccaa.items()) + sorted(eeuu.items()):
        cargos = sorted(d["c"]) or ([CARGOS_FIJOS[i]] if i in CARGOS_FIJOS else [])
        print(f"  {i:6} {'|'.join(sorted(d['u'])):12} cargo={'|'.join(cargos) or '-':24} "
              f"{d['es'] or d['en']}")
    # Recorte de la fixture: solo las unidades de prueba (la respuesta entera son ~5.000 filas).
    _graba(args.grabar, "unidades",
           [b for b in uni if b["iso"]["value"] in gb.ISO_A_INE_CCAA or
            b["iso"]["value"] in PRUEBA_ISO])
    if args.catalogo:
        print("unidad,qid,cargos,rol,desde,nota")
        for i, d in sorted(ccaa.items()):
            cargos = sorted(d["c"]) or ([CARGOS_FIJOS[i]] if i in CARGOS_FIJOS else [])
            print(f"ine_ccaa:{gb.ISO_A_INE_CCAA[i]},{min(d['u'])},{'|'.join(cargos)},"
                  f"head_of_government,1977-01-01,\"{d['es'] or d['en']}\"")
        for i, d in sorted(eeuu.items()):
            print(f"adm1:{i},{min(d['u'])},{'|'.join(sorted(d['c']))},head_of_government,,"
                  f"\"{d['en'] or d['es']}\"")

    # ── 2. Casos de prueba ───────────────────────────────────────────────────────
    cargos = []
    for i in PRUEBA_ISO:
        d = por_iso.get(i, {"c": set()})
        cargos += sorted(d["c"]) or ([CARGOS_FIJOS[i]] if i in CARGOS_FIJOS else [])
    cargos = sorted(set(cargos))
    unidades = sorted(set(PRUEBA_UNIDADES) | set(por_iso.get("ES-CT", {"u": set()})["u"]))
    print(f"cargos de prueba {cargos}; unidades {unidades}")
    p39 = _crudo(gb.SPARQL_CARGO.format(valores=rh.valores(cargos)), "p39", args.cache)
    man = _crudo(gb.SPARQL_MANDATO.format(valores=rh.valores(unidades)), "mandato", args.cache)
    _graba(args.grabar, "p39_cargos", _recorte_p39(p39))
    _graba(args.grabar, "mandato", man)

    c: Counter = Counter()
    m39 = gb.mandatos(rh.aplana(p39), "head_of_government", None, "P39", c)
    m6 = gb.mandatos(rh.aplana(man), None, None, "P6", c)
    for cargo in cargos:
        ms = [m for m in m39 if m.unidad == cargo]
        print(f"  P39 {cargo}: {len(ms)} mandatos fechados, "
              f"{sum(m.puntos[0] is not None for m in ms)} con inicio, "
              f"{sum(m.partido is not None for m in ms)} con pq:P102")
    print(f"  descartados: {dict(c)}")
    recientes = sorted({m.persona for m in m39 + m6
                        if m.puntos[3] is None or m.puntos[3] >= DESDE_PERSONAS})
    print(f"personas con mandato desde {DESDE_PERSONAS}: {len(recientes)}")
    p102 = []
    for i in range(0, len(recientes), 250):
        trozo = recientes[i:i + 250]
        p102 += _crudo(gb.SPARQL_P102.format(valores=rh.valores(trozo)), f"p102_{i}", args.cache)
    _graba(args.grabar, "p102", p102)
    afs = gb.afiliaciones(rh.aplana(p102))
    print(f"  con P102: {len(afs)}/{len(recientes)}; con algun P102 fechado: "
          f"{sum(any(a.fechada for a in v) for v in afs.values())}")

    partidos = sorted({a.partido for v in afs.values() for a in v}
                      | {m.partido for m in m39 + m6 if m.partido})
    info, pos, ide = [], [], []
    for i in range(0, len(partidos), 100):
        trozo = rh.valores(partidos[i:i + 100])
        info += _crudo(gb.SPARQL_PARTIDO.format(valores=trozo), f"partido_{i}", args.cache)
        pos += _crudo(gb.SPARQL_POSICION.format(valores=trozo), f"posicion_{i}", args.cache)
        ide += _crudo(gb.SPARQL_IDEOLOGIA.format(valores=trozo), f"ideologia_{i}", args.cache)
    _graba(args.grabar, "partidos", info)
    _graba(args.grabar, "posicion", pos)
    _graba(args.grabar, "ideologia", ide)
    ip = gb.info_partidos(rh.aplana(info))
    traducidas, no = gb.posiciones(rh.aplana(pos))
    print(f"partidos: {len(partidos)}; con color: {sum(bool(x.color_hex) for x in ip.values())}; "
          f"con sigla: {sum(bool(x.sigla) for x in ip.values())}; posiciones traducidas "
          f"{len(traducidas)}, sin traducir {sum(no.values())} {dict(no.most_common(8))}")

    # ── 3. Etiquetas de las posiciones ───────────────────────────────────────────
    vistos = sorted(set(CANDIDATOS_POSICION) | {f["v"] for f in rh.aplana(pos)})
    eti = _crudo(SPARQL_ETIQUETAS.format(valores=rh.valores(vistos)), "etiquetas", args.cache)
    _graba(args.grabar, "etiquetas_posicion", eti)
    usos = Counter(f["v"] for f in rh.aplana(pos))
    for f in sorted(rh.aplana(eti), key=lambda f: f["v"]):
        print(f"  {f['v']:11} {gb.posicion_de(f['v']) or '-':18} usos={usos.get(f['v'], 0):3} "
              f"{f.get('es')} / {f.get('en')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
