"""`hist-ohm-sync`: OpenHistoricalMap -> `hist.*` y el modelo de entidades, idempotente.

Sustituye a `scripts/load_ohm_countries.py` (carga inicial que no se podia repetir +
`--reprocesar` que no creaba entidades nuevas). Un solo comando que:

  1. ensambla cada relacion `admin_level=2` de la instantanea (`ohm.ensambla`, y
     `ohm.ensambla_compuesta` para las que son suma de otras) y deja el motivo de cada
     rechazo en `hist.ohm_relacion_informe`;
  2. agrupa las versiones en entidades (`ohm.agrupa`: QID; sin QID, nombre + fechas
     contiguas + solape);
  3. casa cada grupo con la polity que ya existe POR SU IDENTIDAD (`hist.entity_code`
     wikidata / ohm_relation, o el `src_ref` de sus lindes), nunca por la nota. Los
     `entity_id` existentes se conservan; si dos polities resultan ser la misma entidad
     se FUNDEN (todo pasa a la superviviente y la absorbida queda como redireccion:
     `hist.entity_code (scheme 'superseded_by', code = uuid de la superviviente)`);
  4. escribe lindes (por `src_ref` canonico `ohm_relation:N`), vigencias, nombres,
     codigos y tipo de entidad;
  5. trae de Wikidata ISO 3166 (P298/P297/P773) y la clase (P31), con reintentos;
  6. enlaza con el pais actual por cruce espacial (IoU >= 0,7 con natural_earth) a las
     entidades vigentes sin alpha-3;
  7. llama a `geo.sincronizar_hist_polity()` (134) para dejar `geo.entidad*` al dia;
  8. refresca `hist.cobertura_anual` (fuera de la transaccion; opcional).

LO EDITORIAL (154) NO SE TOCA. Solo se leen y escriben lindes `ohm_relation:N`; las
`editorial:<clave>` (`hist-lindes-load`) prevalecen en `hist.v_shape` y el sync solo
avisa cuando OHM ya trae lo que una editorial corrige (redundante) o cuando una
editorial tapa solo parte de una linde de OHM.

LAS OTRAS FUENTES (160) TAMPOCO. Cliopatria, CShapes y compania viven en `hist.*` con su
interpretacion, y este sync solo lee y escribe la de defecto (`hist.v_polity`,
`hist.v_shape_base`, `hist.v_tie`, `hist.v_name`, `hist.v_entity_code`): casar por un QID
compartido fundiria sus unidades con las de OHM y los derivados mezclarian licencias. Lo
unico que les afecta es `hist.equivalencia.destino_id`, que sigue a la polity de OHM cuando
esta se funde. Si una polity ajena llega a candidata, o la que se funde tiene filas ajenas,
es un error: `InterpretacionAjenaError`, nunca una fusion.

Todo lo de los puntos 1-7 va en UNA transaccion: `--dry-run` la hace entera y la deshace.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

import psycopg
from shapely import wkb
from shapely.geometry import MultiPoint, box

from . import ohm
from .ohm import ESQUEMA_OHM, ESQUEMA_WIKIDATA, Puntos, Resultado
from .relaciones_hist_db import FUENTE_WIKIDATA
from .sources.ohm_fronteras import Instantanea

SOURCE_ID = "ohm_openhistoricalmap"
LOCATOR_CARGA = "overpass rel[boundary=administrative][admin_level=2]"
LOCATOR_CRUCE = "cruce espacial con world.country_boundary natural_earth (IoU>=0.7 en tierra)"
LOCATOR_WIKIDATA = "SPARQL P298/P297/P773"
IOU_PAIS = 0.7
SIMPLIFICA_AGRUPA = 0.01
LOTE_WD = 250
LOTE_SHAPE_TIERRA = 200

_SRC_OHM = "src_ref ~ '^(ohm_relation:|ohm:relation/)'"
_NORMALIZA = "ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromEWKB(decode(%s,'hex'))), 3))"


def _de_defecto(columna: str) -> str:
    """La afirmacion de `columna` es de la interpretacion por defecto: para ESCRIBIR, donde no
    hay vista. Siempre con la columna cualificada: sin alias, `assertion_id` se resolveria
    contra `ia` y la condicion seria siempre cierta."""
    return (f"EXISTS (SELECT 1 FROM hist.interpretation_assertion ia "
            f"JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default "
            f"WHERE ia.assertion_id = {columna})")


SPARQL_CODIGOS = """SELECT ?e ?a3 ?a2 ?i3 ?c WHERE {{
  VALUES ?e {{ {valores} }}
  OPTIONAL {{ ?e wdt:P298 ?a3 }}
  OPTIONAL {{ ?e wdt:P297 ?a2 }}
  OPTIONAL {{ ?e wdt:P773 ?i3 }}
  OPTIONAL {{ ?e wdt:P31 ?c }}
}}"""


# La union de dos vigencias, fila `q` y fila `o`: un extremo NULL (abierto) gana.
_UNION_VIGENCIA = ", ".join(
    f"{col} = CASE WHEN q.{col} IS NULL OR o.{col} IS NULL THEN NULL "
    f"ELSE {fn}(q.{col}, o.{col}) END"
    for col, fn in (("start_earliest", "LEAST"), ("start_latest", "LEAST"),
                    ("end_earliest", "GREATEST"), ("end_latest", "GREATEST")))


class SinMigracionError(RuntimeError):
    """Falta la migracion 134 (geo.sincronizar_hist_polity, hist.ohm_relacion_informe), la
    154 (hist.linde_editorial y las columnas nuevas del informe) o la 160 (hist.v_polity,
    hist.v_shape_base y hist.equivalencia)."""


class InterpretacionAjenaError(RuntimeError):
    """El sync iba a fundir algo de una interpretacion que no es la de defecto (160)."""


@dataclass
class Grupo:
    clave: tuple[str, str]
    rels: list[dict]
    polity: str | None = None
    territorio: str | None = None
    nueva: bool = False


@dataclass
class Informe:
    c: Counter = field(default_factory=Counter)
    motivos: Counter = field(default_factory=Counter)
    filas: dict[int, dict] = field(default_factory=dict)
    fusiones: list[tuple[str, str]] = field(default_factory=list)
    nombres_fusion: list[tuple[str | None, str | None]] = field(default_factory=list)
    errores: list[str] = field(default_factory=list)
    cronologia: dict = field(default_factory=dict)
    ambiguos: list = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


# ── Ensamblado de la instantanea entera ──────────────────────────────────────

def ensambla_todo(ins: Instantanea,
                  progreso: Callable[[str], None] = print) -> dict[int, Resultado]:
    """Resultado por relacion (las del pais y sus miembros). Compuestas al final."""
    res: dict[int, Resultado] = {}
    todas = {r["id"]: r for r in [*ins.miembros, *ins.relaciones]}
    for i, (rid, r) in enumerate(todas.items()):
        if ohm.tiene_ways(r):
            res[rid] = ohm.ensambla(r, ins.ways)
        if i and i % 1000 == 0:
            progreso(f"   ...{i} relaciones ensambladas")
    # Compuestas: hasta tres niveles de anidamiento.
    for _ in range(3):
        cambio = False
        for rid, r in todas.items():
            if ohm.tiene_ways(r) or (rid in res and res[rid].ok):
                continue
            nuevo = ohm.ensambla_compuesta(r, {k: v.geom_hex for k, v in res.items()})
            if rid not in res or nuevo.ok != res[rid].ok or nuevo.motivo != res[rid].motivo:
                res[rid] = nuevo
                cambio = True
        if not cambio:
            break
    return res


def _geom_simple(hexwkb: str | None):
    if not hexwkb:
        return None
    g = wkb.loads(bytes.fromhex(hexwkb))
    try:
        return g.simplify(SIMPLIFICA_AGRUPA, preserve_topology=True)
    except Exception:
        return g


# ── Lectura del estado actual ─────────────────────────────────────────────────

def _fuente_y_afirmacion(cur) -> tuple[str, str]:
    cur.execute("SELECT entity_id FROM hist.source WHERE raw_source_id = %s", (SOURCE_ID,))
    fila = cur.fetchone()
    if fila:
        src = str(fila[0])
    else:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
        src = str(cur.fetchone()[0])
        cur.execute(
            """INSERT INTO hist.source
                 (entity_id, source_kind, title, url, license, attribution, raw_source_id, note)
               VALUES (%s,'dataset','OpenHistoricalMap','https://www.openhistoricalmap.org',
                       'CC0-1.0','OpenHistoricalMap contributors', %s,
                       'Lindes admin_level=2 con vigencia, via Overpass.')""", (src, SOURCE_ID))
    # La afirmacion de la CARGA es la primera por creado_en (la fuente tiene mas: las
    # etiquetas colony_of/part_of de load_ohm_relaciones, el cruce espacial).
    # Solo una de la interpretacion por defecto: la mas antigua sin filtrar podria ser la de
    # `ohm_indicios`, y entonces nada de lo que escribe el sync saldria en el mapa.
    defecto = _de_defecto("a.id")
    cur.execute(f"SELECT a.id FROM hist.assertion a WHERE a.source_id = %s AND a.locator = %s "
                f"AND {defecto} ORDER BY a.creado_en, a.id LIMIT 1", (src, LOCATOR_CARGA))
    fila = cur.fetchone()
    if fila is None:
        cur.execute(f"SELECT a.id FROM hist.assertion a WHERE a.source_id = %s AND {defecto} "
                    "ORDER BY a.creado_en, a.id LIMIT 1", (src,))
        fila = cur.fetchone()
    if fila is None:
        cur.execute(
            """INSERT INTO hist.assertion (source_id, locator, evidence_kind, confidence, note)
               VALUES (%s, %s, 'known', 'probable',
                       'Cobertura irregular por ser colaborativa: la URSS tiene 18 versiones.')
               RETURNING id""", (src, LOCATOR_CARGA))
        fila = cur.fetchone()
        cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                       SELECT id, %s FROM hist.interpretation WHERE is_default""", (fila[0],))
    return src, str(fila[0])


def _afirmacion(cur, src: str | None, locator: str, note: str, *, confidence: str = "probable",
                evidence_kind: str = "known") -> str:
    from .relaciones_hist_db import afirmacion
    return afirmacion(cur, src, locator, note, confidence=confidence, evidence_kind=evidence_kind)


@dataclass
class Estado:
    codigos: dict[tuple[str, str], set[str]]          # (esquema, codigo) -> polities
    primario: dict[str, tuple[str, str]]              # polity -> su codigo primario OHM/QID
    territorio: dict[str, str]                        # polity -> territorio OHM
    polity_de_terr: dict[str, str]                    # territorio -> polity
    shapes: dict[int, list[tuple[str, str]]]          # rel id -> [(shape id, territorio)]
    n_shapes: Counter                                 # polity -> lindes
    kind: dict[str, str]
    inicio: dict[str, str]                            # polity -> start_earliest (texto)
    es_pais: set[str]                                 # polities con alpha-3 de un pais actual
    ajenas: set[str]                                  # polities de otra interpretacion (160)


def _estado(cur, asrt: str) -> Estado:
    """Lo que hay de la interpretacion por defecto (160): lo de otra fuente no existe aqui.

    Los codigos y los vinculos se leen por SU afirmacion y sobre cualquier polity, a
    proposito: un codigo de defecto colgado de una polity ajena es un dato roto que debe
    saltar como candidata en `sincroniza` (`ajenas`), no quedar oculto por el filtro.
    """
    cur.execute("""SELECT ec.scheme, ec.code, ec.entity_id::text, ec.is_primary
                     FROM hist.v_entity_code ec JOIN hist.polity p ON p.entity_id = ec.entity_id
                    WHERE ec.scheme IN ('wikidata', 'ohm_relation')""")
    codigos: dict[tuple[str, str], set[str]] = defaultdict(set)
    primario: dict[str, tuple[str, str]] = {}
    for esq, cod, pol, prim in cur.fetchall():
        codigos[(esq, cod)].add(pol)
        if prim or (esq == ESQUEMA_WIKIDATA and pol not in primario):
            primario[pol] = (esq, cod)
    cur.execute("""SELECT t.subject_id::text, t.territory_id::text
                     FROM hist.tie t JOIN hist.polity p ON p.entity_id = t.subject_id
                    WHERE t.tie_type = 'sovereign_of' AND t.assertion_id = %s
                    ORDER BY t.subject_id, t.territory_id""", (asrt,))
    territorio: dict[str, str] = {}
    polity_de_terr: dict[str, str] = {}
    for pol, terr in cur.fetchall():
        territorio.setdefault(pol, terr)
        polity_de_terr.setdefault(terr, pol)
    cur.execute(f"SELECT id::text, territory_id::text, src_ref FROM hist.v_shape_base WHERE "
                 f"{_SRC_OHM}")
    shapes: dict[int, list[tuple[str, str]]] = defaultdict(list)
    n_shapes: Counter = Counter()
    for sid, terr, src in cur.fetchall():
        par = ohm.parsea_ref(src)
        if par and par[0] == ESQUEMA_OHM:
            shapes[int(par[1])].append((sid, terr))
            if terr in polity_de_terr:
                n_shapes[polity_de_terr[terr]] += 1
    cur.execute("SELECT entity_id::text, polity_kind, start_earliest::text FROM hist.v_polity")
    kind, inicio = {}, {}
    for pol, k, ini in cur.fetchall():
        kind[pol] = k
        inicio[pol] = ini or ""
    cur.execute("""SELECT DISTINCT ec.entity_id::text FROM hist.v_entity_code ec
                     JOIN world.country c ON c.iso_a3::text = ec.code
                    WHERE ec.scheme = 'iso_3166_1_alpha3'""")
    es_pais = {r[0] for r in cur.fetchall()}
    cur.execute("""SELECT p.entity_id::text FROM hist.polity p
                    WHERE NOT EXISTS (SELECT 1 FROM hist.v_polity d
                                       WHERE d.entity_id = p.entity_id)""")
    ajenas = {r[0] for r in cur.fetchall()}
    return Estado(codigos, primario, territorio, polity_de_terr, shapes, n_shapes, kind, inicio,
                  es_pais, ajenas)


# ── Fusion de dos polities ────────────────────────────────────────────────────

_SQL_FILAS_AJENAS = f"""
    SELECT f.que, count(*)
      FROM (SELECT 'vinculos' AS que, x.assertion_id FROM hist.tie x
             WHERE x.subject_id = %(per)s::uuid OR x.via_polity_id = %(per)s::uuid
                OR x.territory_id = %(ter)s::uuid
            UNION ALL
            SELECT 'lindes', x.assertion_id FROM hist.territory_shape x
             WHERE x.territory_id = %(ter)s::uuid
            UNION ALL
            SELECT 'codigos', x.assertion_id FROM hist.entity_code x
             WHERE x.entity_id = %(per)s::uuid
            UNION ALL
            SELECT 'nombres', x.assertion_id FROM hist.entity_name x
             WHERE x.entity_id = %(per)s::uuid) f
     WHERE NOT {_de_defecto("f.assertion_id")}
     GROUP BY f.que ORDER BY f.que
"""


def _exige_sin_filas_ajenas(cur, per: str, t_per: str | None) -> None:
    """La absorbida no lleva lindes, vinculos, codigos ni nombres de otra interpretacion.

    `hist.territory` y los nombres no se pueden filtrar: la fusion borra el territorio
    absorbido (y sus lindes en cascada) o las reapunta y las mezcla con las de OHM. Las
    fuentes no escriben sobre OHM (160, regla 2), asi que esto no deberia pasar nunca; si
    pasa, se aborta sin haber tocado nada. Las relaciones, sucesiones, mandatos y eventos no
    cuentan: son referencias a la entidad, con su propia afirmacion (los indicios de OHM
    cuelgan de estas polities), y se reapuntan.
    """
    cur.execute(_SQL_FILAS_AJENAS, {"per": per, "ter": t_per})
    filas = cur.fetchall()
    if filas:
        detalle = ", ".join(f"{n} {que}" for que, n in filas)
        raise InterpretacionAjenaError(
            f"la polity {per} (territorio {t_per}) tiene filas de otra interpretacion "
            f"({detalle}): no se funde. Una fuente no escribe sobre polities de OHM: su identidad "
            "va en hist.equivalencia")


def fusiona(cur, perdedora: str, superviviente: str, est: Estado, asrt: str, inf: Informe) -> None:
    """Todo lo de `perdedora` pasa a `superviviente`; la perdedora queda como redireccion.

    No es un borrado a ciegas: lindes, nombres, codigos, vinculos, relaciones,
    sucesiones, mandatos y participaciones se REAPUNTAN. Lo unico que se borra es lo que
    dejaria de tener sentido: la relacion de una entidad consigo misma (una «sucesion»
    entre dos versiones de la misma entidad) y las filas hist.polity / hist.territory de
    la absorbida, cuyo nodo en public.entities sigue y resuelve via `superseded_by`.
    """
    per, sup = perdedora, superviviente
    t_per, t_sup = est.territorio.get(per), est.territorio.get(sup)
    c = inf.c
    _exige_sin_filas_ajenas(cur, per, t_per)
    cur.execute("""SELECT (SELECT name FROM hist.v_name WHERE entity_id = %s
                            ORDER BY is_primary DESC, lang NULLS FIRST, name LIMIT 1),
                          (SELECT name FROM hist.v_name WHERE entity_id = %s
                            ORDER BY is_primary DESC, lang NULLS FIRST, name LIMIT 1)""", (per,
                                sup))
    inf.nombres_fusion.append(cur.fetchone())
    if t_per and t_sup and t_per != t_sup:
        cur.execute("UPDATE hist.territory_shape SET territory_id = %s WHERE territory_id = "
                    "%s", (t_sup, t_per))
        c["fusion_lindes_movidas"] += cur.rowcount
        cur.execute("UPDATE hist.event SET place_id = %s WHERE place_id = %s", (t_sup, t_per))
        cur.execute("DELETE FROM hist.tie WHERE subject_id = %s AND territory_id = %s "
                    "AND tie_type = 'sovereign_of' AND assertion_id = %s", (per, t_per, asrt))
        cur.execute("UPDATE hist.tie SET territory_id = %s WHERE territory_id = %s", (t_sup, t_per))
        cur.execute("UPDATE hist.territory t SET modern_country_id = "
                    "COALESCE(t.modern_country_id, l.modern_country_id) "
                    "FROM hist.territory l WHERE t.entity_id = %s AND l.entity_id = %s",
                    (t_sup, t_per))
        cur.execute("DELETE FROM hist.territory WHERE entity_id = %s", (t_per,))
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
            assertion_id, note)
                       VALUES (%s, 'superseded_by', %s, false, %s,
                           'territorio fundido por hist-ohm-sync')""",
                    (t_per, t_sup, asrt))
        est.polity_de_terr.pop(t_per, None)
    elif t_per and not t_sup:
        est.territorio[sup] = t_per
        est.polity_de_terr[t_per] = sup
    est.territorio.pop(per, None)
    # Vinculos de la absorbida (OHM y de otras fuentes).
    cur.execute("UPDATE hist.tie SET subject_id = %s WHERE subject_id = %s", (sup, per))
    cur.execute("UPDATE hist.tie SET via_polity_id = %s WHERE via_polity_id = %s", (sup, per))
    # Relaciones: las que quedarian reflexivas se borran; las simetricas se reordenan.
    cur.execute("""DELETE FROM hist.relation
                    WHERE (subject_id = %s AND object_id = %s) OR (subject_id = %s AND object_id =
                        %s)""",
                (per, sup, sup, per))
    c["fusion_relaciones_reflexivas_borradas"] += cur.rowcount
    cur.execute("""UPDATE hist.relation r
                      SET subject_id = CASE WHEN v.simetrica AND x.o < x.s THEN x.o ELSE x.s END,
                          object_id  = CASE WHEN v.simetrica AND x.o < x.s THEN x.s ELSE x.o END
                     FROM (SELECT id,
                                  CASE WHEN subject_id = %(per)s THEN %(sup)s::uuid ELSE
                                      subject_id END AS s,
                                  CASE WHEN object_id = %(per)s THEN %(sup)s::uuid ELSE object_id
                                      END AS o
                             FROM hist.relation WHERE subject_id = %(per)s OR object_id = %(per)s)
                                 x,
                          hist.vocab v
                    WHERE r.id = x.id AND v.kind = 'relation_type' AND v.key = r.relation_type""",
                {"per": per, "sup": sup})
    c["fusion_relaciones_reapuntadas"] += cur.rowcount
    # Dos filas de la MISMA afirmacion que ahora dicen lo mismo (mismo sujeto, objeto y
    # tipo, vigencias que se solapan: la «colonia de Gran Bretaña» de dos versiones que
    # eran dos polities) son un hecho: se queda una con la vigencia union.
    for _ in range(10):
        cur.execute("""SELECT DISTINCT ON (b.id) a.id::text, b.id::text
                         FROM hist.relation a
                         JOIN hist.relation b
                           ON b.assertion_id = a.assertion_id AND b.relation_type = a.relation_type
                          AND b.subject_id = a.subject_id AND b.object_id = a.object_id
                          AND a.id < b.id AND a.possible && b.possible
                        WHERE %s IN (a.subject_id, a.object_id)
                        ORDER BY b.id, a.id""", (sup,))
        vistos: set[str] = set()
        pares = []
        for queda, sobra in cur.fetchall():  # una fila solo en un par por vuelta
            if queda not in vistos and sobra not in vistos:
                pares.append((queda, sobra))
                vistos.update((queda, sobra))
        if not pares:
            break
        for queda, sobra in pares:
            cur.execute(f"""UPDATE hist.relation q SET {_UNION_VIGENCIA}
                             FROM hist.relation o
                            WHERE q.id = %s AND o.id = %s""", (queda, sobra))
            cur.execute("DELETE FROM hist.relation WHERE id = %s", (sobra,))
            c["fusion_relaciones_duplicadas_unidas"] += 1
    cur.execute("""DELETE FROM hist.succession
                    WHERE (predecessor_id = %s AND successor_id = %s) OR (predecessor_id = %s AND
                        successor_id = %s)""",
                (per, sup, sup, per))
    c["fusion_sucesiones_internas_borradas"] += cur.rowcount
    cur.execute("UPDATE hist.succession SET predecessor_id = %s WHERE predecessor_id = "
                "%s", (sup, per))
    cur.execute("UPDATE hist.succession SET successor_id = %s WHERE successor_id = %s", (sup, per))
    for col in ("polity_id", "dynasty_id", "on_behalf_of"):
        cur.execute(f"UPDATE hist.tenure SET {col} = %s WHERE {col} = %s", (sup, per))
    cur.execute("""DELETE FROM hist.event_participant l USING hist.event_participant s
                    WHERE l.participant_id = %s AND s.participant_id = %s
                      AND s.event_id = l.event_id AND s.role = l.role""", (per, sup))
    cur.execute("UPDATE hist.event_participant SET participant_id = %s WHERE participant_id = "
                "%s", (sup, per))
    cur.execute("UPDATE public.relationships SET from_entity_id = %s WHERE from_entity_id = "
                "%s", (sup, per))
    cur.execute("UPDATE public.relationships SET to_entity_id = %s WHERE to_entity_id = "
                "%s", (sup, per))
    for tabla in ("meta.registro", "analysis.saved_view", "analysis.escenario"):
        cur.execute(f"UPDATE {tabla} SET entity_id = %s WHERE entity_id = %s", (sup, per))
    # Codigos y nombres.
    cur.execute("""UPDATE hist.entity_code SET entity_id = %s, is_primary = false
                    WHERE entity_id = %s AND scheme <> 'superseded_by'""", (sup, per))
    # Dedupe solo entre codigos de defecto: la superviviente puede llevar uno ajeno.
    cur.execute(f"""DELETE FROM hist.entity_code a USING hist.entity_code b
                    WHERE a.entity_id = %s AND b.entity_id = a.entity_id AND a.scheme = b.scheme
                      AND a.code = b.code AND a.id > b.id
                      AND {_de_defecto("a.assertion_id")} AND {_de_defecto("b.assertion_id")}""",
                (sup,))
    cur.execute("UPDATE hist.entity_name SET entity_id = %s WHERE entity_id = %s", (sup, per))
    # Lo que otra fuente casaba con la absorbida pasa a la superviviente (160). Si ya estaba
    # casada con las dos, la absorbida sobra: `equivalencia_unica` no admitiria el UPDATE.
    cur.execute("""DELETE FROM hist.equivalencia q USING hist.equivalencia s
                    WHERE q.destino_id = %s AND s.destino_id = %s AND s.polity_id = q.polity_id
                      AND s.relacion = q.relacion
                      AND s.start_earliest IS NOT DISTINCT FROM q.start_earliest
                      AND s.end_latest IS NOT DISTINCT FROM q.end_latest""", (per, sup))
    cur.execute("UPDATE hist.equivalencia SET destino_id = %s, actualizado_en = now() "
                "WHERE destino_id = %s", (sup, per))
    c["fusion_equivalencias_reapuntadas"] += cur.rowcount
    cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
        assertion_id, note)
                   VALUES (%s, 'superseded_by', %s, false, %s,
                       'polity fundida por hist-ohm-sync')""",
                (per, sup, asrt))
    cur.execute("DELETE FROM hist.polity WHERE entity_id = %s", (per,))
    for pols in est.codigos.values():
        if per in pols:
            pols.discard(per)
            pols.add(sup)
    est.n_shapes[sup] += est.n_shapes.pop(per, 0)
    est.primario.pop(per, None)
    est.kind.pop(per, None)
    est.inicio.pop(per, None)
    inf.fusiones.append((per, sup))
    c["fusiones"] += 1


def _superviviente(cands: set[str], grupo: Grupo, est: Estado) -> str:
    qid = grupo.clave[1] if grupo.clave[0] == ESQUEMA_WIKIDATA else None

    def orden(p: str):
        return (
            p not in est.es_pais,
            not (qid and p in est.codigos.get((ESQUEMA_WIKIDATA, qid), ())),
            -est.n_shapes.get(p, 0),
            est.inicio.get(p) or "9999",
            p,
        )
    return min(cands, key=orden)


# ── La sincronizacion ─────────────────────────────────────────────────────────

def _comprueba_migracion(cur) -> None:
    cur.execute("SELECT to_regproc('geo.sincronizar_hist_polity'), "
                "to_regclass('hist.ohm_relacion_informe'), to_regclass('hist.linde_editorial'), "
                "to_regclass('hist.equivalencia'), to_regclass('hist.v_shape_base')")
    a, b, e, q, v = cur.fetchone()
    if a is None or b is None:
        raise SinMigracionError(
            "falta la migracion 134_hist_ohm_sync (geo.sincronizar_hist_polity y "
            "hist.ohm_relacion_informe): aplicala antes de hist-ohm-sync")
    if e is None:
        raise SinMigracionError(
            "falta la migracion 154_lindes_editoriales (hist.linde_editorial y el informe "
            "con vigencia y extension): aplicala antes de hist-ohm-sync")
    if q is None or v is None:
        raise SinMigracionError(
            "falta la migracion 160_fronteras_historicas_fuentes (hist.equivalencia y las vistas "
            "de la interpretacion por defecto): aplicala antes de hist-ohm-sync")


def sincroniza(conn: psycopg.Connection, ins: Instantanea, *, dry_run: bool = False,
               commit: bool = True, wikidata: bool = True,
               progreso: Callable[[str], None] = print) -> Informe:
    """Deja hist.* y geo.entidad* como dice la instantanea. Una transaccion.

    `dry_run` hace TODO y deshace. `commit=False` no confirma ni deshace (para pruebas
    que envuelven la llamada en su propia transaccion).
    """
    inf = Informe()
    c = inf.c
    with conn.cursor() as cur:
        _comprueba_migracion(cur)
        cur.execute("SET LOCAL work_mem = '128MB'")
        src, asrt = _fuente_y_afirmacion(cur)

        progreso(f"→ ensamblando {len(ins.relaciones)} relaciones ({len(ins.miembros)} miembro) …")
        res = ensambla_todo(ins, progreso)
        faltan = [rid for rid, r in res.items() if r.ways_faltan]
        if faltan:
            raise RuntimeError(f"{len(faltan)} relaciones con ways que no estan en la instantanea "
                               f"(p. ej. {faltan[:5]}): descarga incompleta, no se carga nada")
        rels = {r["id"]: r for r in ins.relaciones}
        pts = {rid: ohm.puntos(r.get("tags", {})) for rid, r in rels.items()}

        # Agrupacion.
        versiones = []
        for rid, r in rels.items():
            p = pts[rid]
            versiones.append(ohm.Version(
                rel_id=rid, qid=ohm.qid_de(r), nombre=ohm.nombre_de_version(r.get("tags", {})),
                ini=p.ini_ord, fin=p.fin_ord, con_fecha=not p.sin_fechas,
                geom=_geom_simple(res[rid].geom_hex) if rid in res and res[rid].ok else None))
        agr = ohm.agrupa(versiones)
        unidas = {u[0] for u in agr.uniones}
        inf.ambiguos = agr.ambiguos
        inf.cronologia = ohm.sugerencias_cronologia(agr.grupos, ins.cronologias)
        c["grupos"] = len(agr.grupos)
        c["uniones_heuristicas"] = len(unidas)
        c["componentes_ambiguos"] = len(agr.ambiguos)

        # Versiones inverosimiles (bache entre dos versiones mucho mayores).
        geo_ok = {rid: wkb.loads(bytes.fromhex(r.geom_hex))
                  for rid, r in res.items() if r.ok and rid in rels}
        inverosimil: set[int] = set()
        for miembros in agr.grupos.values():
            con = [m for m in miembros if m in geo_ok]
            for i in ohm.inverosimiles([geo_ok[m].area for m in con]):
                inverosimil.add(con[i])
        c["inverosimiles"] = len(inverosimil)

        # Estado y casado grupo <-> polity.
        est = _estado(cur, asrt)
        grupos = [Grupo(k, [rels[m] for m in ms]) for k, ms in agr.grupos.items()]
        reclamos: dict[str, list[int]] = defaultdict(list)
        cands_de: list[set[str]] = []
        for gi, g in enumerate(grupos):
            cands: set[str] = set()
            if g.clave[0] == ESQUEMA_WIKIDATA:
                cands |= est.codigos.get(g.clave, set())
            for r in g.rels:
                cands |= est.codigos.get((ESQUEMA_OHM, str(r["id"])), set())
                for _sid, terr in est.shapes.get(r["id"], []):
                    if terr in est.polity_de_terr:
                        cands.add(est.polity_de_terr[terr])
            if cands & est.ajenas:
                raise InterpretacionAjenaError(
                    f"el grupo {ohm.ref(*g.clave)} casa con polities de otra interpretacion "
                    f"({', '.join(sorted(cands & est.ajenas))}): no se funden. Una fuente no usa "
                    "codigos de la interpretacion por defecto")
            cands_de.append(cands)
            for p in cands:
                reclamos[p].append(gi)
        # Una polity reclamada por varios grupos (la «none exists» fundia cuatro) se queda
        # con el grupo que lleva su codigo primario; si no, con el que mas lindes suyas tiene.
        for p, gis in reclamos.items():
            if len(gis) < 2:
                continue
            prim = est.primario.get(p)

            def peso(gi: int, p: str = p, prim: tuple[str, str] | None = prim) -> tuple:
                g = grupos[gi]
                tiene_prim = prim is not None and (
                    prim == g.clave
                    or (prim[0] == ESQUEMA_OHM and any(str(r["id"]) == prim[1] for r in g.rels)))
                mias = sum(1 for r in g.rels for _s, t in est.shapes.get(r["id"], [])
                           if est.polity_de_terr.get(t) == p)
                return (tiene_prim, mias, len(g.rels), -gi)
            ganador = max(gis, key=peso)
            for gi in gis:
                if gi != ganador:
                    cands_de[gi].discard(p)
            c["polities_partidas"] += 1

        for g, cands in zip(grupos, cands_de, strict=True):
            cands = {p for p in cands if p in est.kind}  # solo polities vivas
            if not cands:
                continue
            s = _superviviente(cands, g, est)
            for p in sorted(cands - {s}):
                fusiona(cur, p, s, est, asrt, inf)
            g.polity = s
            g.territorio = est.territorio.get(s)
        progreso(f"   {len(grupos)} entidades · {c['fusiones']} fusiones · "
                 f"{c['uniones_heuristicas']} versiones sin QID unidas por nombre+fechas+solape")

        # Codigos basura (`wikidata=none exists`): no son identidad de nada.
        cur.execute(f"""DELETE FROM hist.entity_code ec USING hist.v_polity p
                        WHERE p.entity_id = ec.entity_id AND ec.scheme = 'wikidata'
                          AND ec.code !~ '^Q[1-9][0-9]*$'
                          AND {_de_defecto("ec.assertion_id")}""")
        c["codigos_basura_borrados"] = cur.rowcount

        # Escritura por grupo.
        vivas_shape: set[int] = set()
        for g in grupos:
            _escribe_grupo(cur, g, est, asrt, res, pts, inverosimil, vivas_shape, inf)
        # Lindes de relaciones que ya no estan en OHM.
        desaparecidas = [sid for rid, lst in est.shapes.items() if rid not in rels
                         for sid, _t in lst]
        if desaparecidas:
            cur.execute("DELETE FROM hist.territory_shape WHERE id = "
                        "ANY(%s::uuid[])", (desaparecidas,))
        c["lindes_de_relaciones_desaparecidas"] = len(desaparecidas)

        # Wikidata (ISO y clase) y cruce espacial con los paises de hoy.
        p31: dict[str, set[str]] = {}
        if wikidata:
            p31 = _wikidata(cur, inf, progreso)
        _clasifica(cur, grupos, est, p31, inf)
        _cruce_pais(cur, src, inf)

        progreso("→ geo.sincronizar_hist_polity() …")
        cur.execute("SELECT * FROM geo.sincronizar_hist_polity()")
        cols = [d.name for d in cur.description]
        for k, v in zip(cols, cur.fetchone(), strict=True):
            c[f"geo_{k}"] = int(v or 0)
        _anota_cambio(cur, ins, c)

        _escribe_informe(cur, ins, rels, res, pts, grupos, unidas, inverosimil, inf)
        _anota(cur, asrt, inf)
        _avisa_editoriales(cur, inf)

        if dry_run:
            conn.rollback()
        elif commit:
            conn.commit()
    return inf


def _anota_cambio(cur, ins: Instantanea, c: Counter) -> None:
    """Una fila en `geo.entidad_cambio` (132) si cambiaron entidades o fronteras.

    Su max(id) es la version con la que la web invalida las geometrias que tiene en
    cache: sin esta fila, el mapa seguiria sirviendo las fronteras de antes de la sync.
    """
    cambios = {k: c[k] for k in ("geo_entidades_nuevas", "geo_entidades_borradas",
                                 "geo_fronteras_escritas", "geo_fronteras_borradas") if c[k]}
    if not cambios:
        return
    cur.execute("SELECT to_regclass('geo.entidad_cambio')")
    if cur.fetchone()[0] is None:
        return
    cur.execute("""INSERT INTO geo.entidad_cambio (operacion, params, resultado)
                   VALUES ('hist-ohm-sync', %s::jsonb, %s::jsonb)""",
                (json.dumps({"timestamp_osm_base": ins.meta.get("timestamp_osm_base")}),
                 json.dumps(cambios)))


def _escribe_grupo(cur, g: Grupo, est: Estado, asrt: str, res: dict[int, Resultado],
                   pts: dict[int, Puntos], inverosimil: set[int], vivas: set[int],
                   inf: Informe) -> None:
    c = inf.c
    def _orden(r: dict) -> tuple[int, int]:
        ini = pts[r["id"]].ini_ord
        return (ini if ini is not None else -10**9, r["id"])

    versiones = sorted(g.rels, key=_orden)
    cosidas, n_cos = ohm.cose_huecos_de_un_dia([pts[r["id"]] for r in versiones])
    pv = {r["id"]: p for r, p in zip(versiones, cosidas, strict=True)}
    c["huecos_de_un_dia_cosidos"] += n_cos
    vida = ohm.vigencia_puntos(list(pv.values()))
    v = vida.pg()
    esquema, codigo = g.clave
    nota = ohm.ref(esquema, codigo)

    if g.polity is None:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('polity') RETURNING id")
        g.polity = str(cur.fetchone()[0])
        cur.execute(
            """INSERT INTO hist.polity (entity_id, polity_kind, start_earliest, start_latest,
                                        end_earliest, end_latest, precision, note, assertion_id)
               VALUES (%s,'state',%s::date,%s::date,%s::date,%s::date,%s,%s,%s)""",
            (g.polity, *v, vida.precision, nota, asrt))
        g.nueva = True
        est.kind[g.polity] = "state"
        c["polities_nuevas"] += 1
    else:
        cur.execute(
            """UPDATE hist.polity SET start_earliest=%s::date, start_latest=%s::date,
                      end_earliest=%s::date, end_latest=%s::date, "precision"=%s
                WHERE entity_id = %s
                  AND (start_earliest, start_latest, end_earliest, end_latest, "precision")
                      IS DISTINCT FROM (%s::date, %s::date, %s::date, %s::date, %s)""",
            (*v, vida.precision, g.polity, *v, vida.precision))
        c["polities_vigencia_cambiada"] += cur.rowcount
    # Una nota en grafia vieja que la 133 no pudo reescribir (`OHM/none exists`) pasa a la
    # referencia del grupo. La nota es procedencia: el resto no se toca.
    cur.execute("UPDATE hist.polity SET note = %s WHERE entity_id = %s AND note ~ "
                "'^OHM/'", (nota, g.polity))
    if g.territorio is not None:
        cur.execute("UPDATE hist.territory SET note = %s WHERE entity_id = %s AND note ~ '^OHM/'",
                    (nota, g.territorio))
    if g.territorio is None:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('territory') RETURNING id")
        g.territorio = str(cur.fetchone()[0])
        cur.execute("INSERT INTO hist.territory (entity_id, territory_kind, note) VALUES "
                    "(%s,'country',%s)",
                    (g.territorio, nota))
        cur.execute(
            """INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                start_latest,
                                     end_earliest, end_latest, precision, assertion_id)
               VALUES (%s,%s,'sovereign_of',%s::date,%s::date,%s::date,%s::date,%s,%s)""",
            (g.polity, g.territorio, *v, vida.precision, asrt))
        est.territorio[g.polity] = g.territorio
        est.polity_de_terr[g.territorio] = g.polity
        c["territorios_nuevos"] += 1
    else:
        cur.execute(
            f"""UPDATE hist.tie t SET start_earliest=%s::date, start_latest=%s::date,
                      end_earliest=%s::date, end_latest=%s::date, "precision"=%s
                WHERE territory_id = %s AND subject_id = %s AND tie_type = 'sovereign_of'
                  AND {_de_defecto("t.assertion_id")}
                  AND (start_earliest, start_latest, end_earliest, end_latest, "precision")
                      IS DISTINCT FROM (%s::date, %s::date, %s::date, %s::date, %s)""",
            (*v, vida.precision, g.territorio, g.polity, *v, vida.precision))

    # Codigos: el QID primario; sin QID, un ohm_relation primario (el que ya tenia la
    # polity si sigue en el grupo; si no, la relacion mas antigua). Y ohm_relation:N para
    # CADA version, para que cualquier id de relacion resuelva a su entidad.
    ids = [str(r["id"]) for r in versiones]
    if esquema == ESQUEMA_WIKIDATA:
        prim = (ESQUEMA_WIKIDATA, codigo)
    else:
        actual = est.primario.get(g.polity)
        sigue = actual and actual[0] == ESQUEMA_OHM and actual[1] in ids
        prim = actual if sigue else (ESQUEMA_OHM, min(ids, key=int))
    # ohm_relation de estas versiones que esten en OTRA polity (se movieron de grupo).
    cur.execute(f"""DELETE FROM hist.entity_code ec
                     WHERE ec.scheme = 'ohm_relation' AND ec.code = ANY(%s)
                       AND ec.entity_id <> %s AND {_de_defecto("ec.assertion_id")}""",
                (ids, g.polity))
    c["codigos_ohm_movidos"] += cur.rowcount
    deseados = [(ESQUEMA_OHM, i) for i in ids]
    if esquema == ESQUEMA_WIKIDATA:
        deseados.append(prim)
    for esq, cod in deseados:
        es_prim = (esq, cod) == prim
        # Mira solo la interpretacion por defecto: el mismo codigo en otra no lo sustituye.
        cur.execute(
            """INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id)
               SELECT %s,%s,%s,%s,%s
                WHERE NOT EXISTS (SELECT 1 FROM hist.v_entity_code
                                   WHERE entity_id=%s AND scheme=%s AND code=%s)""",
            (g.polity, esq, cod, es_prim, asrt, g.polity, esq, cod))
        c["codigos_nuevos"] += cur.rowcount
    cur.execute(f"""UPDATE hist.entity_code ec SET is_primary = (scheme = %s AND code = %s)
                    WHERE entity_id = %s AND scheme IN ('wikidata', 'ohm_relation')
                      AND is_primary IS DISTINCT FROM (scheme = %s AND code = %s)
                      AND {_de_defecto("ec.assertion_id")}""",
                (*prim, g.polity, *prim))
    # ohm_relation de la polity que ya no son versiones suyas (y sin otra polity).
    cur.execute("""DELETE FROM hist.entity_code WHERE entity_id = %s AND scheme = 'ohm_relation'
                     AND NOT (code = ANY(%s)) AND assertion_id = %s""", (g.polity, ids, asrt))
    est.primario[g.polity] = prim

    # Lindes.
    for r in versiones:
        rid = r["id"]
        resultado = res.get(rid)
        existentes = est.shapes.get(rid, [])
        if resultado is None or not resultado.ok or rid in inverosimil:
            if existentes:
                cur.execute("DELETE FROM hist.territory_shape WHERE id = ANY(%s::uuid[])",
                            ([s for s, _t in existentes],))
                c["lindes_borradas_por_rechazo"] += cur.rowcount
            continue
        p = pv[rid]
        q = p.pg()
        src = ohm.ref_de_relacion(r)
        if existentes:
            sid = existentes[0][0]
            if len(existentes) > 1:
                cur.execute("DELETE FROM hist.territory_shape WHERE id = ANY(%s::uuid[])",
                            ([s for s, _t in existentes[1:]],))
                c["lindes_duplicadas_borradas"] += cur.rowcount
            cur.execute(
                f"""UPDATE hist.territory_shape s
                       SET territory_id = %s, geom_core = n.nueva,
                           start_earliest = %s::date, start_latest = %s::date,
                           end_earliest = %s::date, end_latest = %s::date,
                           "precision" = %s, src_ref = %s
                      FROM (SELECT {_NORMALIZA} AS nueva) n
                     WHERE s.id = %s
                       AND (s.territory_id IS DISTINCT FROM %s::uuid
                            OR md5(ST_AsBinary(s.geom_core))
                               IS DISTINCT FROM md5(ST_AsBinary(n.nueva))
                            OR (s.start_earliest, s.start_latest, s.end_earliest,
                                s.end_latest, s."precision")
                               IS DISTINCT FROM (%s::date, %s::date, %s::date, %s::date, %s)
                            OR s.src_ref IS DISTINCT FROM %s)""",
                (g.territorio, *q, p.precision, src, resultado.geom_hex, sid,
                 g.territorio, *q, p.precision, src))
            c["lindes_actualizadas" if cur.rowcount else "lindes_iguales"] += 1
        else:
            cur.execute(
                f"""INSERT INTO hist.territory_shape
                      (territory_id, geom_core, certainty, boundary_kind,
                       start_earliest, start_latest,
                       end_earliest, end_latest, precision, src_ref, assertion_id)
                    VALUES (%s, {_NORMALIZA}, 'approximate', 'linear',
                            %s::date, %s::date, %s::date, %s::date, %s, %s, %s)""",
                (g.territorio, resultado.geom_hex, *q, p.precision, src, asrt))
            c["lindes_nuevas"] += 1
        vivas.add(rid)

    # Nombres (solo los de la afirmacion de OHM: los de otras fuentes no se tocan).
    deseados_n = ohm.nombres([(r.get("tags", {}), pv[r["id"]]) for r in versiones])
    cur.execute("""SELECT id::text, name, lang, name_kind, is_primary, start_earliest::text,
        end_latest::text
                     FROM hist.entity_name WHERE entity_id = %s AND assertion_id = %s""",
                         (g.polity, asrt))
    actuales: dict[tuple, list] = defaultdict(list)
    for nid, nm, lang, kind, prim_n, ini, fin in cur.fetchall():
        actuales[(nm, lang, kind)].append((nid, prim_n, ini, fin))
    borrar: list[str] = []
    for n in deseados_n:
        ini = n.ini.pg() if n.ini else None
        fin = n.fin.pg() if n.fin else None
        filas = actuales.pop((n.nombre, n.lang, n.kind), [])
        if filas:
            nid = filas[0][0]
            borrar += [f[0] for f in filas[1:]]
            cur.execute(
                """UPDATE hist.entity_name SET is_primary=%s, start_earliest=%s::date,
                    end_latest=%s::date,
                          "precision"=%s
                    WHERE id = %s AND (is_primary, start_earliest, end_latest, "precision")
                          IS DISTINCT FROM (%s, %s::date, %s::date, %s)""",
                (n.primario, ini, fin, vida.precision, nid, n.primario, ini, fin, vida.precision))
            c["nombres_actualizados"] += cur.rowcount
        else:
            cur.execute(
                """INSERT INTO hist.entity_name (entity_id, name, lang, name_kind, is_primary,
                                                 start_earliest, end_latest, precision,
                                                     assertion_id)
                   VALUES (%s,%s,%s,%s,%s,%s::date,%s::date,%s,%s)""",
                (g.polity, n.nombre, n.lang, n.kind, n.primario, ini, fin, vida.precision, asrt))
            c["nombres_nuevos"] += 1
    borrar += [f[0] for filas in actuales.values() for f in filas]
    if borrar:
        cur.execute("DELETE FROM hist.entity_name WHERE id = ANY(%s::uuid[])", (borrar,))
        c["nombres_borrados"] += len(borrar)


def _wikidata(cur, inf: Informe, progreso) -> dict[str, set[str]]:
    """ISO 3166 (P298/P297/P773) y clases P31 de los QID de las polities, con reintentos.

    Un lote que falla despues de los reintentos NO se salta en silencio: queda en
    `inf.errores` y el comando sale con codigo 1 (el resto de la carga sigue valiendo).
    """
    from .relaciones_hist import aplana, valores
    from .relaciones_hist_db import consulta_sparql

    cur.execute("""SELECT ec.code, ec.entity_id::text FROM hist.v_entity_code ec
                     JOIN hist.v_polity p ON p.entity_id = ec.entity_id
                    WHERE ec.scheme = 'wikidata' AND ec.code ~ '^Q[1-9][0-9]*$'""")
    qid_de: dict[str, str] = {}
    for q, e in cur.fetchall():
        qid_de.setdefault(q, e)
    cur.execute("SELECT entity_id FROM hist.source"
                " WHERE source_kind = 'dataset' AND raw_source_id = %s", (FUENTE_WIKIDATA,))
    fila = cur.fetchone()
    if fila:
        src_wd = str(fila[0])
    else:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
        src_wd = str(cur.fetchone()[0])
        cur.execute("""INSERT INTO hist.source (entity_id, source_kind, title, url, license,
            attribution, raw_source_id, note)
                       VALUES (%s,'dataset','Wikidata','https://www.wikidata.org','CC0-1.0',
                               'Wikidata contributors', %s,
                               'Codigos ISO 3166-1 (P298/P297) y ISO 3166-3 (P773) por QID.')""",
                    (src_wd, FUENTE_WIKIDATA))
    asrt_wd = _afirmacion(cur, src_wd, LOCATOR_WIKIDATA,
                          "Codigos ISO afirmados por Wikidata para el QID de cada entidad.",
                          confidence="certain")
    qids = sorted(qid_de)
    p31: dict[str, set[str]] = defaultdict(set)
    progreso(f"→ Wikidata: {len(qids)} QID en lotes de {LOTE_WD} …")
    for i in range(0, len(qids), LOTE_WD):
        trozo = qids[i:i + LOTE_WD]
        try:
            consulta = SPARQL_CODIGOS.format(valores=valores(trozo))
            filas = aplana(consulta_sparql(consulta, reintentos=6))
        except Exception as exc:  # agotados los reintentos
            inf.errores.append(f"Wikidata lote {i // LOTE_WD}: {type(exc).__name__}: {exc}")
            continue
        for f in filas:
            ent = qid_de.get(f.get("e"))
            if not ent:
                continue
            if f.get("c"):
                p31[f["e"]].add(f["c"])
            for clave, scheme in (("a3", "iso_3166_1_alpha3"), ("a2", "iso_3166_1_alpha2"),
                                  ("i3", "iso_3166_3")):
                val = f.get(clave)
                if not val:
                    continue
                cur.execute(
                    """INSERT INTO hist.entity_code (entity_id, scheme, code, assertion_id)
                       SELECT %s,%s,%s,%s
                        WHERE NOT EXISTS (SELECT 1 FROM hist.v_entity_code
                                           WHERE entity_id=%s AND scheme=%s AND code=%s)""",
                    (ent, scheme, val, asrt_wd, ent, scheme, val))
                inf.c[f"wikidata_{scheme}_nuevos"] += cur.rowcount
    inf.c["wikidata_lotes_fallidos"] = len(inf.errores)
    return {q: p31.get(q, set()) for q in qid_de}


def _clasifica(cur, grupos: list[Grupo], est: Estado, p31: dict[str, set[str]],
               inf: Informe) -> None:
    """polity_kind no estatal (cultura, ocupacion, reserva…), solo si sigue en 'state'."""
    for g in grupos:
        if g.polity is None or est.kind.get(g.polity, "state") != "state":
            continue
        qid = g.clave[1] if g.clave[0] == ESQUEMA_WIKIDATA else None
        tags = [r.get("tags", {}) for r in g.rels]
        kind = ohm.clasifica_kind(tags, p31.get(qid) if qid else None)
        if kind:
            cur.execute("UPDATE hist.polity SET polity_kind = %s WHERE entity_id = %s AND "
                        "polity_kind = 'state'",
                        (kind, g.polity))
            if cur.rowcount:
                est.kind[g.polity] = kind
                inf.c[f"kind_{kind}"] += 1


_SQL_CRUCE = """
WITH actuales AS (
    SELECT DISTINCT ON (t.subject_id) t.subject_id AS polity_id, ST_MakeValid(s.geom_simple) AS g
      FROM hist.v_shape_base s
      JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of'
      JOIN hist.v_polity p ON p.entity_id = t.subject_id
     WHERE upper_inf(s.possible) AND s."precision" <> 'unknown'
       AND s.src_ref LIKE 'ohm_relation:%%' AND s.geom_simple IS NOT NULL
     ORDER BY t.subject_id, lower(s.possible) DESC NULLS LAST
), cruce AS (
    SELECT a.polity_id, c.id AS country_id, c.iso_a3::text AS iso3,
           ST_Area(ST_Intersection(a.g, ST_MakeValid(cb.geom_simple))::geography) AS inter,
           ST_Area(ST_MakeValid(cb.geom_simple)::geography) AS pais
      FROM actuales a
      JOIN world.country_boundary cb ON cb.source_id = 'natural_earth' AND cb.geom_simple && a.g
      JOIN world.country c ON c.id = cb.country_id
), tierra AS (
    SELECT polity_id, sum(inter) AS tierra FROM cruce GROUP BY polity_id
), iou AS (
    -- IoU entre el pais y la PARTE EN TIERRA de la linde: las lindes de OHM incluyen las
    -- aguas territoriales y un pais isla (Japon) no pasaba nunca de 0,5 contra la tierra.
    SELECT c.polity_id, c.country_id, c.iso3,
           c.inter / NULLIF(c.pais + t.tierra - c.inter, 0) AS iou
      FROM cruce c JOIN tierra t ON t.polity_id = c.polity_id
), rank AS (
    SELECT *, row_number() OVER (PARTITION BY polity_id ORDER BY iou DESC) AS n
      FROM iou WHERE iou IS NOT NULL
)
SELECT r1.polity_id::text, r1.country_id, r1.iso3, r1.iou, r2.iou AS segunda
  FROM rank r1 LEFT JOIN rank r2 ON r2.polity_id = r1.polity_id AND r2.n = 2
 WHERE r1.n = 1
"""


def _cruce_pais(cur, src: str, inf: Informe) -> None:
    """Las entidades vigentes sin alpha-3 se enlazan con el pais de hoy que ocupan.

    Japon, Pakistan, Afganistan, Etiopia, Mongolia… no tienen QID en OHM o Wikidata no
    les da P298 a ese QID: sin alpha-3 no comparten entidad con su pais y ningun
    indicador se pinta sobre ellas. IoU >= 0,7 con UN pais (y el segundo por debajo) y
    sin otra polity vigente que ya tenga ese alpha-3. Se afirma aparte
    (`evidence_kind='reconstructed'`): lo deducimos nosotros, no lo dice OHM.
    """
    asrt = _afirmacion(cur, src, LOCATOR_CRUCE,
                       "Alpha-3 deducido por solape (IoU >= 0,7 entre el pais de natural_earth "
                       "y la parte EN TIERRA de la linde vigente de OHM, sobre geom_simple y "
                       "area geografica); solo para entidades vigentes sin alpha-3 propio.",
                       evidence_kind="reconstructed")
    cur.execute(_SQL_CRUCE)
    filas = cur.fetchall()
    cur.execute("""SELECT ec.entity_id::text, ec.code, ec.assertion_id::text
                     FROM hist.v_entity_code ec
                     JOIN hist.v_polity p ON p.entity_id = ec.entity_id
                    WHERE ec.scheme = 'iso_3166_1_alpha3'""")
    alpha: dict[str, dict[str, str]] = defaultdict(dict)
    for e, code, a in cur.fetchall():
        alpha[e][code] = a
    cur.execute("""SELECT ec.code, p.entity_id::text FROM hist.v_entity_code ec
                     JOIN hist.v_polity p ON p.entity_id = ec.entity_id
                    WHERE ec.scheme = 'iso_3166_1_alpha3' AND upper_inf(p.possible)
                      AND ec.assertion_id <> %s""", (asrt,))
    vigente_con: dict[str, set[str]] = defaultdict(set)
    for code, e in cur.fetchall():
        vigente_con[code].add(e)
    deseados: set[tuple[str, str]] = set()
    for pol, _cid, iso3, iou, segunda in filas:
        propios = {k for k, a in alpha.get(pol, {}).items() if a != asrt}
        if propios:
            if iou >= IOU_PAIS and iso3 not in propios:
                inf.c["cruce_discrepa_de_wikidata"] += 1
            continue
        if iou < IOU_PAIS or (segunda is not None and segunda >= IOU_PAIS):
            continue
        if vigente_con.get(iso3, set()) - {pol}:
            inf.c["cruce_pais_ya_enlazado"] += 1
            continue
        deseados.add((pol, iso3))
    # Idempotente: lo que ya no casa se retira, lo nuevo entra.
    previos = {(e, code) for e, cods in alpha.items() for code, a in cods.items() if a == asrt}
    for e, code in previos - deseados:
        cur.execute("DELETE FROM hist.entity_code WHERE entity_id = %s AND scheme = "
                    "'iso_3166_1_alpha3' "
                    "AND code = %s AND assertion_id = %s", (e, code, asrt))
    for e, code in deseados - previos:
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
            assertion_id, note)
                       VALUES (%s, 'iso_3166_1_alpha3', %s, false, %s,
                           'cruce espacial con natural_earth')""",
                    (e, code, asrt))
    inf.c["cruce_alpha3"] = len(deseados)
    inf.c["cruce_alpha3_nuevos"] = len(deseados - previos)
    # modern_country_id del territorio de cada polity vigente con alpha-3 de un pais.
    cur.execute("""
        WITH d AS (
            SELECT DISTINCT ON (t.territory_id) t.territory_id, c.id AS country_id
              FROM hist.v_tie t
              JOIN hist.v_polity p ON p.entity_id = t.subject_id
              JOIN hist.v_entity_code ec ON ec.entity_id = p.entity_id AND ec.scheme =
                  'iso_3166_1_alpha3'
              JOIN world.country c ON c.iso_a3::text = ec.code
             WHERE t.tie_type = 'sovereign_of' AND upper_inf(p.possible)
             ORDER BY t.territory_id, (ec.assertion_id = %s), c.id
        )
        UPDATE hist.territory tr SET modern_country_id = d.country_id
          FROM d WHERE tr.entity_id = d.territory_id
           AND tr.modern_country_id IS DISTINCT FROM d.country_id""", (asrt,))
    inf.c["modern_country_id_fijados"] = cur.rowcount


def _escribe_informe(cur, ins: Instantanea, rels: dict, res: dict[int, Resultado],
                     pts: dict[int, Puntos], grupos: list[Grupo], unidas: set[int],
                     inverosimil: set[int], inf: Informe) -> None:
    cur.execute("DELETE FROM hist.ohm_relacion_informe")
    grupo_de = {r["id"]: g for g in grupos for r in g.rels}
    base = ins.meta.get("timestamp_osm_base")
    filas = []
    for rid, r in rels.items():
        x = res.get(rid) or Resultado(None, motivo="sin ways outer")
        g = grupo_de.get(rid)
        if rid in inverosimil:
            estado = "inverosimil"
            motivo = "menos del 20 % de la mediana entre dos versiones 5 veces mayores"
        elif x.ok:
            estado, motivo = "cargada", ""
        else:
            estado, motivo = "rechazada", x.motivo
        inf.motivos[motivo if estado != "cargada" else "cargada"] += 1
        tags = r.get("tags", {})
        se, _sl, _ee, el = pts[rid].pg()
        # Donde esta lo que no se cargo: la caja de sus ways y los extremos sin cerrar.
        ext = extremos = None
        if estado != "cargada":
            caja = ohm.extension_de_ways(r, ins.ways)
            if caja is not None:
                ext = wkb.dumps(box(*caja), hex=True, srid=4326)
            if x.extremos:
                extremos = wkb.dumps(MultiPoint(x.extremos), hex=True, srid=4326)
        filas.append((rid, estado, motivo, (tags.get("name") or None), x.tramos,
                      x.abiertos,
                      x.hueco_max, x.puentes, x.roles_corregidos, list(pts[rid].avisos),
                      ohm.ref(*g.clave) if g else None, g.polity if g else None, rid in unidas,
                      base, se, el, ext, extremos, fixme_de(tags)))
    with cur.copy("""COPY hist.ohm_relacion_informe (relation_id, estado, motivo, nombre, tramos,
        abiertos,
                      hueco_max_grados, puentes, roles_corregidos, avisos_fecha, grupo_ref,
                          polity_id,
                      union_heuristica, timestamp_osm_base, start_earliest, end_latest,
                      extension, extremos_abiertos, fixme) FROM STDIN""") as cp:
        for f in filas:
            cp.write_row(f)
    inf.c["relaciones"] = len(rels)
    inf.c["relaciones_cargadas"] = sum(1 for f in filas if f[1] == "cargada")
    inf.c["relaciones_rechazadas"] = sum(1 for f in filas if f[1] != "cargada")


def fixme_de(tags: dict) -> str | None:
    """`fixme`, `fixme:*` y `FIXME` de una relacion, unidos con « | » (orden de clave)."""
    vals = [str(tags[k]).strip() for k in sorted(tags)
            if k.lower() == "fixme" or k.lower().startswith("fixme:")]
    vals = [v for v in vals if v]
    return " | ".join(vals) if vals else None


def _avisa_editoriales(cur, inf: Informe) -> None:
    """Solo lectura: las lindes editoriales que OHM ya cubre o que tapan solo en parte."""
    from .hist_lindes import estado_editorial

    est = estado_editorial(cur)
    inf.c["editoriales_redundantes"] = len(est.redundantes)
    inf.c["editoriales_tapan_parcial"] = len(est.parciales)
    inf.avisos += est.avisos()


def _anota(cur, asrt: str, inf: Informe) -> None:
    detalle = "; ".join(f"{n} {m}" for m, n in inf.motivos.most_common(5) if m != "cargada")
    cur.execute("UPDATE hist.assertion SET note = %s WHERE id = %s", (
        "Cobertura irregular por ser colaborativa. Ultima sincronizacion (hist-ohm-sync): "
        f"{inf.c['relaciones_cargadas']} de {inf.c['relaciones']} relaciones con linde; "
        f"rechazadas: {detalle}. Detalle por relacion en hist.ohm_relacion_informe.", asrt))


# ── Cobertura ─────────────────────────────────────────────────────────────────

_SQL_RECORTE = """
    INSERT INTO hist.shape_tierra (shape_id, geom)
    SELECT s.id, ST_Multi(ST_CollectionExtract(ST_Union(x.g), 3))
      FROM hist.territory_shape s
      JOIN world.country_boundary cb
        ON cb.source_id = 'geoboundaries_cgaz'
       AND s.geom_simple && cb.geom_simple
      CROSS JOIN LATERAL (
        SELECT ST_Intersection(ST_MakeValid(s.geom_simple), ST_MakeValid(cb.geom_simple)) AS g
      ) x
     WHERE s.id = ANY(%s)
       AND NOT ST_IsEmpty(x.g)
     GROUP BY s.id
    HAVING NOT ST_IsEmpty(ST_CollectionExtract(ST_Union(x.g), 3))
    ON CONFLICT (shape_id) DO NOTHING
"""


def _llena_shape_tierra(conn, cur, progreso) -> None:
    """Recorta cada linde a la tierra firme de hoy, POR LOTES (de una vez mato a Postgres).

    Solo las de la interpretacion por defecto (160): el trigger de `hist.shape_tierra` rechaza
    las demas, que no deben mezclarse con CGAZ ni contar en la cobertura. Es la tabla y no
    `hist.v_shape` a proposito: la cobertura cuenta tambien las tapadas por una editorial.
    """
    cur.execute("SELECT id FROM hist.v_shape_base ORDER BY id")
    ids = [r[0] for r in cur.fetchall()]
    progreso(f"recortando {len(ids)} lindes contra la tierra de hoy...")
    cur.execute("TRUNCATE hist.shape_tierra")
    conn.commit()
    hechas = rotas = 0
    for i in range(0, len(ids), LOTE_SHAPE_TIERRA):
        trozo = ids[i:i + LOTE_SHAPE_TIERRA]
        try:
            cur.execute(_SQL_RECORTE, (trozo,))
            hechas += cur.rowcount
            conn.commit()
        except psycopg.Error:
            # Una geometria invalida tumba el lote entero: se reintenta una a una.
            conn.rollback()
            for uno in trozo:
                try:
                    cur.execute(_SQL_RECORTE, ([uno],))
                    hechas += cur.rowcount
                    conn.commit()
                except psycopg.Error:
                    conn.rollback()
                    rotas += 1
    progreso(f"  {hechas} lindes con tierra firme; {rotas} no se pudieron recortar")


def refresca_cobertura(conn, progreso: Callable[[str], None] = print) -> None:
    """Repuebla `hist.cobertura_anual`: `shape_tierra` primero (de ahi salen las areas)."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('hist.cobertura_anual')")
        if cur.fetchone()[0] is None:
            progreso("  (sin hist.cobertura_anual: no se refresca)")
            return
        cur.execute("SELECT to_regclass('hist.shape_tierra')")
        if cur.fetchone()[0] is not None:
            _llena_shape_tierra(conn, cur, progreso)
        progreso("refrescando hist.cobertura_anual (unos 30 min)...")
        cur.execute("REFRESH MATERIALIZED VIEW hist.cobertura_anual")
        conn.commit()
        cur.execute("SELECT pct_2020, n_lindes FROM hist.cobertura_anual WHERE anio = 1700")
        fila = cur.fetchone()
        if fila:
            progreso(f"  cobertura 1700: {fila[0]} % con {fila[1]} territorios")


# ── Medidas ───────────────────────────────────────────────────────────────────

# Todo de la interpretacion por defecto (160), para que las cifras comparen con las de antes
# aunque haya otras fuentes cargadas. `v_shape_base` y no `v_shape`: se miden lindes de OHM,
# tambien las que tapa una editorial.
METRICAS = {
    "polities_ohm": """SELECT count(*) FROM hist.polity p JOIN hist.assertion a ON a.id =
        p.assertion_id
                        JOIN hist.source s ON s.entity_id = a.source_id
                       WHERE s.raw_source_id = 'ohm_openhistoricalmap'""",
    "lindes_ohm": f"SELECT count(*) FROM hist.territory_shape WHERE {_SRC_OHM}",
    "entidades_sin_linde": """SELECT count(*) FROM hist.polity p JOIN hist.assertion a ON a.id =
        p.assertion_id
                        JOIN hist.source s ON s.entity_id = a.source_id
                       WHERE s.raw_source_id = 'ohm_openhistoricalmap'
                         AND NOT EXISTS (SELECT 1 FROM hist.v_tie t JOIN hist.v_shape_base sh ON
                             sh.territory_id = t.territory_id
                                          WHERE t.subject_id = p.entity_id AND t.tie_type =
                                              'sovereign_of')""",
    "lindes_unknown": "SELECT count(*) FROM hist.v_shape_base WHERE precision = 'unknown'",
    "polities_con_huecos": """WITH s AS (
        SELECT territory_id, possible,
               max(upper(possible)) OVER (PARTITION BY territory_id ORDER BY lower(possible)
                                          ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS
                                              maxup,
               bool_or(upper_inf(possible)) OVER (PARTITION BY territory_id ORDER BY lower(possible)
                                          ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS
                                              abierta
          FROM hist.v_shape_base WHERE precision <> 'unknown' AND NOT isempty(possible))
        SELECT count(DISTINCT territory_id) FROM s
         WHERE maxup IS NOT NULL AND NOT coalesce(abierta, false) AND lower(possible) > maxup""",
    "polities_con_huecos_lag": """WITH s AS (
        SELECT territory_id, lower(possible) lo,
               lag(upper(possible)) OVER (PARTITION BY territory_id
                                         ORDER BY lower(possible), upper(possible) NULLS LAST, id)
                   AS prev
          FROM hist.v_shape_base WHERE precision <> 'unknown' AND NOT isempty(possible))
        SELECT count(DISTINCT territory_id) FROM s WHERE prev IS NOT NULL AND lo > prev""",
    "nombres_primarios_duplicados": """SELECT count(*) FROM (SELECT n.name FROM hist.v_name n
                        JOIN hist.v_polity p ON p.entity_id = n.entity_id WHERE n.is_primary
                       GROUP BY n.name HAVING count(DISTINCT n.entity_id) > 1) x""",
    "lindes_vigentes_sin_alpha3": """SELECT count(*) FROM hist.v_shape_base sh
                        JOIN hist.v_tie t ON t.territory_id = sh.territory_id AND t.tie_type =
                            'sovereign_of'
                       WHERE upper_inf(sh.possible) AND sh.precision <> 'unknown'
                         AND NOT EXISTS (SELECT 1 FROM hist.v_entity_code c
                                          WHERE c.entity_id = t.subject_id AND c.scheme =
                                              'iso_3166_1_alpha3')""",
    # hist.territory no tiene afirmacion: es de defecto el que tiene un vinculo de defecto.
    "modern_country_id": """SELECT count(*) FROM hist.territory tr
                       WHERE tr.modern_country_id IS NOT NULL
                         AND EXISTS (SELECT 1 FROM hist.v_tie t
                                      WHERE t.territory_id = tr.entity_id)""",
    "fronteras_hist_en_geo": """SELECT count(*) FROM geo.entidad_frontera
                                 WHERE origen_modelo = 'hist.territory_shape'""",
    "polities_no_estado": """SELECT count(*) FROM hist.v_polity WHERE polity_kind IN
                        ('culture', 'occupation', 'reservation', 'condominium',
                         'disputed_territory')""",
    # Lindes editoriales (154).
    "lindes_editoriales": "SELECT count(*) FROM hist.v_shape_base WHERE src_ref LIKE "
                          "'editorial:%'",
    "lindes_tapadas_por_editorial": """SELECT count(*) FROM hist.v_shape_base sh
                       WHERE coalesce(sh.src_ref, '') NOT LIKE 'editorial:%'
                         AND EXISTS (SELECT 1 FROM hist.v_shape_base e
                                      WHERE e.territory_id = sh.territory_id
                                        AND e.src_ref LIKE 'editorial:%'
                                        AND e.possible && sh.possible)""",
    "editoriales_redundantes": f"""SELECT count(*) FROM hist.v_shape_base e
                       WHERE e.src_ref LIKE 'editorial:%'
                         AND EXISTS (SELECT 1 FROM hist.v_shape_base o
                                      WHERE o.territory_id = e.territory_id AND o.{_SRC_OHM}
                                        AND o.possible && e.possible)""",
    "editoriales_tapan_parcial": f"""SELECT count(*) FROM hist.v_shape_base e
                       WHERE e.src_ref LIKE 'editorial:%'
                         AND EXISTS (SELECT 1 FROM hist.v_shape_base o
                                      WHERE o.territory_id = e.territory_id AND o.{_SRC_OHM}
                                        AND o.possible && e.possible
                                        AND NOT e.possible @> o.possible)""",
    "editoriales_sin_contribuir": """SELECT count(*) FROM hist.linde_editorial
                       WHERE ohm_estado = 'pendiente'""",
}

COMPROBACIONES = {
    "francia_1500": """SELECT string_agg(DISTINCT n.name, ' / ') FROM hist.v_shape_base s
        JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of'
        JOIN hist.v_name n ON n.entity_id = t.subject_id AND n.is_primary
       WHERE s.possible @> '1500-07-01'::date AND s.\"precision\" <> 'unknown' AND n.name ~*
           '(reaume|royaume) de france'""",
    "francia_1648": """SELECT string_agg(DISTINCT n.name, ' / ') FROM hist.v_shape_base s
        JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of'
        JOIN hist.v_name n ON n.entity_id = t.subject_id AND n.is_primary
       WHERE s.possible @> '1648-07-01'::date AND s.\"precision\" <> 'unknown' AND n.name ~*
           '(reaume|royaume) de france'""",
    "otomano_1880_12_31": """SELECT count(*) FROM hist.v_shape_base s
        JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of'
        JOIN hist.v_entity_code c ON c.entity_id = t.subject_id AND c.scheme = 'wikidata' AND c.code
            = 'Q12560'
       WHERE s.possible @> '1880-12-31'::date AND s.\"precision\" <> 'unknown'""",
    "japon_polities_jpn": """SELECT count(DISTINCT c.entity_id) FROM hist.v_entity_code c
        JOIN hist.v_polity p ON p.entity_id = c.entity_id
       WHERE c.scheme = 'iso_3166_1_alpha3' AND c.code = 'JPN'""",
    "japon_versiones": """SELECT count(*) FROM hist.v_shape_base s
        JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of'
        JOIN hist.v_entity_code c ON c.entity_id = t.subject_id AND c.scheme = 'iso_3166_1_alpha3'
            AND c.code = 'JPN'""",
    "japon_comparte_entidad_pais": """SELECT count(*) FROM geo.entidad_codigo k
        JOIN geo.entidad e ON e.id = k.entidad_id AND e.origen_modelo = 'world.country'
        JOIN hist.v_entity_code c ON c.entity_id::text = k.codigo
            AND c.scheme = 'iso_3166_1_alpha3' AND c.code = 'JPN'
       WHERE k.esquema = 'hist_polity'""",
    "roma_republica_100ac": """SELECT count(*) FROM hist.v_shape_base s
        JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of'
        JOIN hist.v_entity_code c ON c.entity_id = t.subject_id AND c.scheme = 'wikidata' AND c.code
            = 'Q17167'
       WHERE s.possible @> '0100-07-01 BC'::date AND s.\"precision\" <> 'unknown'""",
    "ayutthaya_entidades": """SELECT count(DISTINCT p.entity_id) FROM hist.v_polity p
        JOIN hist.v_name n ON n.entity_id = p.entity_id AND n.is_primary AND n.name =
            'อาณาจักรอยุธยา'""",
    "imperio_japon_entidades": """SELECT count(DISTINCT p.entity_id) FROM hist.v_polity p
        JOIN hist.v_name n ON n.entity_id = p.entity_id AND n.is_primary AND n.name =
            '大日本帝国'""",
}


def medidas(cur, consultas: dict[str, str] = METRICAS) -> dict[str, object]:
    out = {}
    for k, q in consultas.items():
        cur.execute(q)
        out[k] = cur.fetchone()[0]
    return out


def imprime_informe(inf: Informe, salida=sys.stdout) -> None:
    print("✓ " + ", ".join(f"{k}={v}" for k, v in sorted(inf.c.items())), file=salida)
    for m, n in inf.motivos.most_common(12):
        print(f"   {n:5d}  {m}", file=salida)
    if inf.cronologia:
        texto = ", ".join(f"{k}={v}" for k, v in inf.cronologia.items())
        print("   cronologias de OHM (no aplicadas): " + texto,
              file=salida)
    for a in inf.avisos:
        print(f"   AVISO {a}", file=salida)
    for e in inf.errores:
        print(f"   ERROR {e}", file=salida)


CABECERA_METRICAS = """\
-- Medidas del mapa historico de OHM (las mismas que imprime hist-ohm-sync y su e2e).
-- Uso: docker exec -i datamaps-db psql -U datamaps -d datamaps < scripts/metricas_ohm.sql
-- Generado desde datamaps_ingest.hist_ohm.METRICAS y COMPROBACIONES: si cambian alli, regenerar.
"""


def sql_metricas() -> str:
    """El texto de `scripts/metricas_ohm.sql`: METRICAS y COMPROBACIONES, una por bloque.

    Un test compara el fichero con esto, asi que no puede quedarse atras.
    Regenerar: `python -c "from datamaps_ingest.hist_ohm import sql_metricas as s;
    print(s(), end='')" > ../scripts/metricas_ohm.sql`.
    """
    bloques = [f"\\echo {k}\n{' '.join(q.split())};\n"
               for k, q in {**METRICAS, **COMPROBACIONES}.items()]
    return CABECERA_METRICAS + "\n" + "\n".join(bloques)
