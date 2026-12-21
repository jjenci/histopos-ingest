"""Paridad de `indicadores.orden_fuentes` (migración 175) con el orden de la app de hoy.

La app ordena las ediciones de una celda del catálogo (indicador × nivel × variante × expresión)
en `getIndicadoresDisponibles` (web/lib/queries.ts): el dataset titular de
`datasetPreferido` (web/lib/core/resolucionFuente.ts), la prioridad del dataset, la edición
vigente, la más reciente y el `source_id`. `resolverFuente`/`candidatosFuente` usan lo mismo en
SQL (`ctePreferencia` + `ORDEN_FUENTE`) con la edición fijada (`fijar_version`) detrás del
titular. Aquí se reescribe ese orden en Python, letra a letra, y se compara con lo que devuelve
`orden_fuentes(indicador, nivel, dimensiones)` con `p_camino` vacío en TODAS las filas de
`indicadores.catalogo_cobertura`:

* por grupo del catálogo (indicador, nivel, variante, expresión), el orden de la función
  restringido a las ediciones del grupo tiene que ser el de la app, entero (y con él el primer
  puesto);
* lo que la función añade por celda (indicador, nivel, expresión) solo puede ser de un nivel que
  es alias del pedido (`nivel_esquema.alias_de`: el INE de `nacional` al pedir `pais`), y nunca
  en primer puesto sin una preferencia por ámbito;
* en TODAS las combinaciones (indicador, nivel con alias, expresión) que el catálogo tiene al
  nivel o a un alias suyo (también las que solo están en el alias: deuda_pde, ipc… solo en
  `nacional`), una edición de un alias nunca sale sin ediciones propias del nivel ni va delante
  de una propia (con `p_camino` vacío no aplica ninguna preferencia con ámbito).

Con `--catalogo <json>` (la respuesta de `GET /api/indicadores` de la web, sin parámetros)
compara además la reescritura con el orden que sirve la app de verdad (`cobertura[].orden`):
así la referencia no es solo una copia en Python.

Solo lee (SELECT). Sirve contra una BD con la 175 aplicada, o contra una copia:

    docker run --rm --network datamaps_net -e DATAMAPS_TEST_DSN=postgresql://… \\
        -v $WT/ingest:/app -w /app datamaps-ingest:latest \\
        python scripts/orden_fuentes_paridad.py [--catalogo catalogo.json] [--json salida.json]

Sale con 1 si hay alguna diferencia sin explicar.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cmp_to_key
from typing import Any

# La traducción de niveles de la app de hoy (web/lib/queries.ts, NIVEL_IND_A_WEB; IND-39): solo
# para leer el JSON de la web, que nombra el nivel con la clave del mapa.
NIVEL_WEB_DEFECTO = {"nacion": "nacional"}


@dataclass(frozen=True)
class Edicion:
    source_id: str
    dataset: str
    estado: str
    prioridad: int
    vigente_desde: str | None
    id: int


@dataclass(frozen=True)
class Preferencia:
    nivel: str
    dataset: str
    prioridad: int
    dimensiones: dict[str, str]
    fijar_version: int | None


def clave_expresion(d: dict[str, str] | None) -> str:
    """`claveExpresion` de queries.ts: JSON con las claves ordenadas, '' sin ejes."""
    d = d or {}
    return "" if not d else json.dumps({k: d[k] for k in sorted(d)}, ensure_ascii=False,
                                       separators=(",", ":"))


def clave_variante(md: dict[str, str]) -> str:
    """`claveVariante` de queries.ts: JSON.stringify con las claves ordenadas."""
    return json.dumps({k: md[k] for k in sorted(md)}, ensure_ascii=False, separators=(",", ":"))


def _cmp(a: Any, b: Any) -> int:
    return (a > b) - (a < b)


def titular(prefs: list[Preferencia], nivel: str, dims: dict[str, str]) -> Preferencia | None:
    """`datasetPreferido` (resolucionFuente.ts) = el CTE `pref` de `ctePreferencia`."""
    def coincidencias(p: Preferencia) -> int:
        return sum(1 for k, v in p.dimensiones.items() if dims.get(k) == v)

    validas = [p for p in prefs
               if p.nivel in (nivel, "*")
               and all(dims.get(k) is None or dims.get(k) == v for k, v in p.dimensiones.items())]
    validas.sort(key=lambda p: (-(p.nivel != "*"), -coincidencias(p), p.prioridad,
                                len(p.dimensiones), p.dataset))
    return validas[0] if validas else None


def orden_app(ediciones: list[Edicion], pref: Preferencia | None, *,
              con_fijada: bool) -> tuple[list[str], int]:
    """El sort del catálogo (queries.ts) o, con `con_fijada`, `ORDEN_FUENTE`. Devuelve el
    orden y cuántas comparaciones llegaron al desempate por `source_id` (donde la colación de
    la app, `localeCompare`, y la de la BD podrían discrepar)."""
    tit = pref.dataset if pref else None
    fija = pref.fijar_version if pref else None
    empates = 0

    def cmp(a: Edicion, b: Edicion) -> int:
        nonlocal empates
        r = (int(b.dataset == tit) - int(a.dataset == tit)
             or (int(b.id == fija) - int(a.id == fija) if con_fijada and fija is not None else 0)
             or a.prioridad - b.prioridad
             or int(b.estado == "vigente") - int(a.estado == "vigente")
             or _cmp(b.vigente_desde or "", a.vigente_desde or ""))
        if r:
            return r
        empates += 1
        return _cmp(a.source_id, b.source_id)

    return [e.source_id for e in sorted(ediciones, key=cmp_to_key(cmp))], empates


@dataclass
class Informe:
    filas: int = 0
    grupos: int = 0
    celdas: int = 0
    iguales: int = 0
    distintos: list[dict[str, Any]] = field(default_factory=list)
    distintos_sql: list[dict[str, Any]] = field(default_factory=list)
    extras: list[dict[str, Any]] = field(default_factory=list)
    extras_sin_explicar: list[dict[str, Any]] = field(default_factory=list)
    primero_alias: list[dict[str, Any]] = field(default_factory=list)
    combinaciones_alias: int = 0
    alias_sin_propias: list[dict[str, Any]] = field(default_factory=list)
    alias_delante: list[dict[str, Any]] = field(default_factory=list)
    desempates_source_id: int = 0
    preferencias_con_ambito: int = 0
    ms: list[float] = field(default_factory=list)
    ms_total: float = 0.0
    web: dict[str, Any] | None = None

    @property
    def sin_explicar(self) -> int:
        return (len(self.distintos) + len(self.distintos_sql) + len(self.extras_sin_explicar)
                + len(self.primero_alias) + len(self.alias_sin_propias)
                + len(self.alias_delante))

    def resumen(self) -> dict[str, Any]:
        ms = sorted(self.ms)
        return {
            "filas_catalogo_cobertura": self.filas,
            "grupos_app": self.grupos,
            "celdas_funcion": self.celdas,
            "grupos_iguales": self.iguales,
            "grupos_distintos_catalogo": self.distintos,
            "grupos_distintos_resolverFuente": self.distintos_sql,
            "celdas_con_ediciones_de_alias": self.extras,
            "extras_sin_explicar": self.extras_sin_explicar,
            "primer_puesto_de_alias": self.primero_alias,
            "combinaciones_con_alias": self.combinaciones_alias,
            "alias_sin_ediciones_propias": self.alias_sin_propias,
            "alias_delante_de_una_propia": self.alias_delante,
            "desempates_por_source_id": self.desempates_source_id,
            "preferencias_con_ambito": self.preferencias_con_ambito,
            "ms_por_llamada": {
                "n": len(ms), "p50": round(statistics.median(ms), 3) if ms else None,
                "p95": round(ms[int(0.95 * (len(ms) - 1))], 3) if ms else None,
                "max": round(ms[-1], 3) if ms else None,
            },
            "ms_todas_las_celdas": round(self.ms_total, 1),
            "web": self.web,
            "sin_explicar": self.sin_explicar,
        }


def comparar(conn: Any, catalogo: dict[str, Any] | None = None,
             nivel_web: dict[str, str] | None = None) -> Informe:
    inf = Informe()
    filas = conn.execute(
        "SELECT c.indicador, c.nivel, c.metadata, c.dimensiones, c.source_id, dv.dataset,"
        "       dv.estado, d.prioridad, dv.vigente_desde::text, dv.id"
        "  FROM indicadores.catalogo_cobertura c"
        "  JOIN indicadores.dataset_version dv ON dv.source_id = c.source_id"
        "  JOIN indicadores.dataset d ON d.codigo = dv.dataset"
        " WHERE dv.estado <> 'retirado'").fetchall()
    inf.filas = conn.execute("SELECT count(*) FROM indicadores.catalogo_cobertura").fetchone()[0]
    prefs: dict[str, list[Preferencia]] = defaultdict(list)
    # Todas, como la app de hoy (que no sabe de ámbitos): con alguna por ámbito, la app y la
    # función con p_camino vacío ya no tienen por qué coincidir (lo dice el informe).
    for ind, nivel, dataset, prioridad, dims, fija in conn.execute(
            "SELECT indicador, nivel, dataset, prioridad, dimensiones, fijar_version"
            "  FROM indicadores.preferencia_dato").fetchall():
        prefs[ind].append(Preferencia(nivel, dataset, prioridad, dims or {}, fija))
    inf.preferencias_con_ambito = conn.execute(
        "SELECT count(*) FROM indicadores.preferencia_dato WHERE ambito_entidad_id IS NOT NULL"
    ).fetchone()[0]
    alias = dict(conn.execute(
        "SELECT nivel, alias_de FROM indicadores.nivel_esquema WHERE alias_de IS NOT NULL"
    ).fetchall())

    grupos: dict[tuple[str, str, str, str], list[Edicion]] = defaultdict(list)
    dims_de: dict[tuple[str, str, str], dict[str, str]] = {}
    for ind, nivel, md, dims, sid, ds, estado, prio, vd, dvid in filas:
        ce = clave_expresion(dims)
        grupos[(ind, nivel, clave_variante(md or {}), ce)].append(
            Edicion(sid, ds, estado, prio, vd, dvid))
        dims_de[(ind, nivel, ce)] = dims or {}
    inf.grupos = len(grupos)

    # Una llamada por celda de la función (indicador, nivel, expresión).
    funcion: dict[tuple[str, str, str], list[str]] = {}
    t0 = time.perf_counter()
    for (ind, nivel, ce), dims in sorted(dims_de.items()):
        t = time.perf_counter()
        funcion[(ind, nivel, ce)] = [r[0] for r in conn.execute(
            "SELECT source_id FROM indicadores.orden_fuentes(%s, %s, %s::jsonb) ORDER BY orden",
            (ind, nivel, json.dumps(dims))).fetchall()]
        inf.ms.append((time.perf_counter() - t) * 1000)
    inf.ms_total = (time.perf_counter() - t0) * 1000
    inf.celdas = len(funcion)

    miembros: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for (ind, nivel, cv, ce), eds in sorted(grupos.items()):
        miembros[(ind, nivel, ce)] |= {e.source_id for e in eds}
        pref = titular(prefs[ind], nivel, dims_de[(ind, nivel, ce)])
        app, empates = orden_app(eds, pref, con_fijada=False)
        sql_app, _ = orden_app(eds, pref, con_fijada=True)
        inf.desempates_source_id += empates
        suyas = {e.source_id for e in eds}
        fn = [s for s in funcion[(ind, nivel, ce)] if s in suyas]
        caso = {"indicador": ind, "nivel": nivel, "variante": cv, "expresion": ce,
                "titular": pref.dataset if pref else None, "app": app, "funcion": fn}
        if fn == app and fn == sql_app:
            inf.iguales += 1
        if fn != app:
            inf.distintos.append(caso)
        if fn != sql_app:
            inf.distintos_sql.append({**caso, "app": sql_app})

    # Lo que la función añade a una celda: ediciones de un nivel alias del pedido.
    for (ind, nivel, ce), lista in sorted(funcion.items()):
        extra = [s for s in lista if s not in miembros[(ind, nivel, ce)]]
        if not extra:
            continue
        de_alias = {s for s in extra
                    if any((ind, n, ce) in miembros and s in miembros[(ind, n, ce)]
                           for n, canon in alias.items() if canon == nivel)}
        caso = {"indicador": ind, "nivel": nivel, "expresion": ce, "extra": extra,
                "posiciones": [lista.index(s) for s in extra]}
        (inf.extras if de_alias == set(extra) else inf.extras_sin_explicar).append(caso)
        if lista[0] in extra and not inf.preferencias_con_ambito:
            inf.primero_alias.append(caso)

    # Todas las combinaciones de un nivel con alias, estén en el catálogo al nivel o solo al alias.
    canonicos = defaultdict(set)
    for n, canon in alias.items():
        canonicos[n].add(canon)
    combos = {(ind, canon, ce): dims for (ind, nivel, ce), dims in dims_de.items()
              for canon in ({nivel} if nivel in alias.values() else set()) | canonicos[nivel]}
    inf.combinaciones_alias = len(combos)
    for (ind, canon, ce), dims in sorted(combos.items()):
        lista = funcion.get((ind, canon, ce))
        if lista is None:
            lista = [r[0] for r in conn.execute(
                "SELECT source_id FROM indicadores.orden_fuentes(%s, %s, %s::jsonb)"
                " ORDER BY orden", (ind, canon, json.dumps(dims))).fetchall()]
        propias = miembros.get((ind, canon, ce), set())
        caso = {"indicador": ind, "nivel": canon, "expresion": ce, "funcion": lista}
        if not propias:
            if lista:
                inf.alias_sin_propias.append(caso)
            continue
        pos_propias = [i for i, s in enumerate(lista) if s in propias]
        pos_alias = [i for i, s in enumerate(lista) if s not in propias]
        if pos_alias and pos_propias and min(pos_alias) < max(pos_propias):
            inf.alias_delante.append(caso)

    if catalogo is not None:
        inf.web = comparar_web(catalogo, grupos, prefs, dims_de, nivel_web or NIVEL_WEB_DEFECTO)
    return inf


def comparar_web(catalogo: dict[str, Any], grupos: dict, prefs: dict, dims_de: dict,
                 nivel_web: dict[str, str]) -> dict[str, Any]:
    """La reescritura frente al orden que sirve la web (`cobertura[].orden` del catálogo)."""
    web: dict[tuple[str, str, str, str], list[tuple[int, str]]] = defaultdict(list)
    for ind in catalogo["indicadores"]:
        for c in ind.get("cobertura", []):
            nivel = nivel_web.get(c["nivel"], c["nivel"])
            web[(ind["codigo"], nivel, c["variante"], c["expresion"])].append(
                (c["orden"], c["sourceId"]))
    iguales, distintos = 0, []
    solo_web = sorted(set(web) - set(grupos))
    solo_bd = sorted(set(grupos) - set(web))
    for k in sorted(set(web) & set(grupos)):
        ind, nivel, _cv, ce = k
        app, _ = orden_app(grupos[k], titular(prefs[ind], nivel, dims_de[(ind, nivel, ce)]),
                           con_fijada=False)
        servido = [s for _o, s in sorted(web[k])]
        if servido == app:
            iguales += 1
        else:
            distintos.append({"grupo": list(k), "web": servido, "reescritura": app})
    return {"grupos_web": len(web), "iguales": iguales, "distintos": distintos,
            "solo_en_la_web": [list(k) for k in solo_web],
            "solo_en_la_bd": [list(k) for k in solo_bd]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dsn", default=os.environ.get("DATAMAPS_TEST_DSN"),
                    help="BD (por defecto DATAMAPS_TEST_DSN)")
    ap.add_argument("--catalogo", help="JSON de GET /api/indicadores de la web")
    ap.add_argument("--json", help="escribe aquí el informe entero")
    args = ap.parse_args(argv)
    if not args.dsn:
        ap.error("falta --dsn o DATAMAPS_TEST_DSN")
    import psycopg

    catalogo = None
    if args.catalogo:
        with open(args.catalogo, encoding="utf-8") as fh:
            catalogo = json.load(fh)
    with psycopg.connect(args.dsn) as conn:
        conn.read_only = True
        inf = comparar(conn, catalogo)
        conn.rollback()
    res = inf.resumen()
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    corto = {k: (len(v) if isinstance(v, list) else v) for k, v in res.items() if k != "web"}
    if res["web"] is not None:
        corto["web"] = {k: (len(v) if isinstance(v, list) else v) for k, v in res["web"].items()}
    print(json.dumps(corto, ensure_ascii=False, indent=1))
    for caso in res["celdas_con_ediciones_de_alias"]:
        print("alias:", json.dumps(caso, ensure_ascii=False))
    for clave in ("grupos_distintos_catalogo", "grupos_distintos_resolverFuente",
                  "extras_sin_explicar", "primer_puesto_de_alias",
                  "alias_sin_ediciones_propias", "alias_delante_de_una_propia"):
        for caso in res[clave]:
            print(f"{clave}:", json.dumps(caso, ensure_ascii=False))
    return 1 if inf.sin_explicar else 0


if __name__ == "__main__":
    sys.exit(main())
