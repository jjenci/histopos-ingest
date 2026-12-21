"""La parte de las relaciones entre agentes que habla con la BD.

Lo comparten el subcomando `hist-relaciones-load` (catalogo editorial, lanzable desde la
cola) y los cargadores manuales de red (`scripts/load_wikidata_relaciones.py`,
`scripts/load_ohm_relaciones.py`). Lo que decide QUE se afirma esta en `relaciones_hist`, que
la CI prueba; aqui solo se resuelven codigos a entidades y se escribe.

IDEMPOTENCIA. Cada carga cuelga de afirmaciones que se REUTILIZAN por (fuente, locator) en
vez de crearse en cada pasada, y cada fila lleva un `src_ref` estable: `UNIQUE (assertion_id,
src_ref)` hace que relanzar no duplique nada, y `purga` borra las filas de ESA afirmacion que
la fuente ya no afirma. Nunca se tocan filas de otra afirmacion.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import Counter, defaultdict
from pathlib import Path

from psycopg.types.datetime import DateLoader

from .relaciones_hist import (
    Candidato,
    Puntos,
    Ref,
    Relacion,
    candidatos_de,
    canon,
    expande_alias,
    lee_alias,
    lee_catalogo,
    parte_por_fragmentos,
    precision_comun,
)

CATALOGOS = Path(__file__).resolve().parents[1] / "catalogs"
CSV_RELACIONES = CATALOGOS / "hist_relaciones.csv"
CSV_ALIAS = CATALOGOS / "hist_alias_principal.csv"
LOCATOR_CSV = "catalogs/hist_relaciones.csv"


# ── Lecturas ─────────────────────────────────────────────────────────────────────


class _FechaAcotada(DateLoader):
    """`date` de Postgres -> `datetime.date`, con lo anterior al año 1 como el 1-1-1.

    OHM trae polities a. C. (`0028-01-01 BC`) y `datetime.date` no baja del año 1: sin esto,
    leer cualquier vigencia revienta. Para comparar con fechas d. C. —las de las
    relaciones— el 1-1-1 da la misma respuesta."""

    def load(self, data):
        if bytes(data).endswith(b" BC"):
            return dt.date.min
        return super().load(data)


def admite_fechas_ac(ctx) -> None:
    """Registra `_FechaAcotada` en una conexión o cursor (también vale para los daterange)."""
    ctx.adapters.register_loader("date", _FechaAcotada)


def _cand(entity_id, rango) -> Candidato:
    if rango is None or rango.isempty:
        return Candidato(str(entity_id), None, None)
    return Candidato(str(entity_id), rango.lower, rango.upper)


def mapa_refs(cur) -> dict[Ref, Candidato]:
    """Codigo estable (wikidata / ohm_relation) -> polity cargada, con su vigencia posible.

    Solo la interpretacion por defecto (160): si no, con un QID repetido en otra fuente, las
    relaciones se colgarian de la unidad de esa fuente y desaparecerian de lo que se pinta.
    """
    cur.execute(
        """SELECT ec.scheme, ec.code, p.entity_id, p.possible
             FROM hist.v_entity_code ec
             JOIN hist.v_polity p ON p.entity_id = ec.entity_id
            WHERE ec.scheme IN ('wikidata','ohm_relation')""")
    return {Ref(s, c): _cand(e, r) for s, c, e, r in cur.fetchall()}


def sucesores(cur) -> dict[str, set[str]]:
    """entidad -> sus sucesores (hist.succession). Wikidata suele ponerlos en P17."""
    cur.execute("SELECT predecessor_id, successor_id FROM hist.v_succession")
    out: dict[str, set[str]] = defaultdict(set)
    for a, b in cur.fetchall():
        out[str(a)].add(str(b))
    return out


def existencia(cur) -> dict[str, Puntos]:
    """entidad -> cuatro puntos desde sus eventos inception/dissolution (P571/P576)."""
    cur.execute(
        """SELECT ep.participant_id, ev.event_kind, ev.start_earliest, ev.start_latest, ev.precision
             FROM hist.v_event ev
             JOIN hist.event_participant ep ON ep.event_id = ev.entity_id AND ep.role = 'subject'
            WHERE ev.event_kind IN ('inception','dissolution')""")
    ini: dict[str, tuple] = {}
    fin: dict[str, tuple] = {}
    for e, kind, a, b, prec in cur.fetchall():
        (ini if kind == "inception" else fin).setdefault(str(e), (a, b, prec))
    out = {}
    for e in set(ini) | set(fin):
        se, sl, ps = ini.get(e, (None, None, "unknown"))
        ee, el, pe = fin.get(e, (None, None, "unknown"))
        out[e] = (se, sl, ee, el, precision_comun(ps, pe))
    return out


def vigencia_polity(cur) -> dict[str, Puntos]:
    cur.execute("SELECT entity_id, start_earliest, start_latest, end_earliest, end_latest, "
                "precision FROM hist.v_polity")
    return {str(e): (a, b, c, d, p) for e, a, b, c, d, p in cur.fetchall()}


# ── Escrituras ───────────────────────────────────────────────────────────────────


def fuente(cur, titulo: str) -> str:
    cur.execute("SELECT entity_id FROM hist.source WHERE title = %s", (titulo,))
    r = cur.fetchone()
    if not r:
        raise RuntimeError(f"no hay hist.source {titulo!r}: lo crean los cargadores de la 051/052")
    return str(r[0])


def interpretacion(cur, clave: str, label: str, descripcion: str) -> str:
    cur.execute(
        """INSERT INTO hist.interpretation (key, label, description) VALUES (%s,%s,%s)
           ON CONFLICT (key) DO NOTHING""", (clave, label, descripcion))
    cur.execute("SELECT id FROM hist.interpretation WHERE key = %s", (clave,))
    return str(cur.fetchone()[0])


def afirmacion(cur, src: str | None, locator: str, note: str, *, confidence: str = "probable",
               evidence_kind: str = "known", interpretacion_key: str | None = None) -> str:
    """Get-or-create por (fuente, locator, confianza), enlazada a una interpretacion.

    Sin `interpretacion_key` va a la interpretacion por defecto. Reutilizar en vez de crear
    es lo que permite relanzar una carga sin acumular afirmaciones huerfanas.
    """
    cur.execute(
        """SELECT id FROM hist.assertion
            WHERE source_id IS NOT DISTINCT FROM %s AND locator = %s AND confidence = %s
            ORDER BY creado_en LIMIT 1""", (src, locator, confidence))
    r = cur.fetchone()
    if r:
        asrt = str(r[0])
        # La nota explica COMO se deduce: si la regla cambia, la nota cambia con ella.
        cur.execute("UPDATE hist.assertion SET note = %s, evidence_kind = %s WHERE id = %s "
                    "AND (note, evidence_kind) IS DISTINCT FROM (%s, %s)",
                    (note, evidence_kind, asrt, note, evidence_kind))
    else:
        cur.execute(
            """INSERT INTO hist.assertion (source_id, locator, evidence_kind, confidence, note)
               VALUES (%s,%s,%s,%s,%s) RETURNING id""",
            (src, locator, evidence_kind, confidence, note))
        asrt = str(cur.fetchone()[0])
    if interpretacion_key:
        cur.execute(
            """INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
               SELECT id, %s FROM hist.interpretation WHERE key = %s ON CONFLICT DO NOTHING""",
            (asrt, interpretacion_key))
    else:
        cur.execute(
            """INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
               SELECT id, %s FROM hist.interpretation WHERE is_default ON CONFLICT DO NOTHING""",
            (asrt,))
    return asrt


def _jsonable(attrs: dict) -> str:
    return json.dumps(attrs, ensure_ascii=False, sort_keys=True,
                      default=lambda o: o.isoformat() if isinstance(o, dt.date) else str(o))


_CONFLICTO = {
    False: "DO NOTHING",
    # Solo si algo cambia: asi `rowcount` cuenta filas corregidas, no filas tocadas.
    True: """DO UPDATE SET subject_id = EXCLUDED.subject_id, object_id = EXCLUDED.object_id,
               relation_type = EXCLUDED.relation_type, attrs = EXCLUDED.attrs,
               start_earliest = EXCLUDED.start_earliest, start_latest = EXCLUDED.start_latest,
               end_earliest = EXCLUDED.end_earliest, end_latest = EXCLUDED.end_latest,
               precision = EXCLUDED.precision, note = EXCLUDED.note
             WHERE (r.subject_id, r.object_id, r.relation_type, r.attrs, r.start_earliest,
                    r.start_latest, r.end_earliest, r.end_latest, r.precision, r.note)
                   IS DISTINCT FROM
                   (EXCLUDED.subject_id, EXCLUDED.object_id, EXCLUDED.relation_type, EXCLUDED.attrs,
                    EXCLUDED.start_earliest, EXCLUDED.start_latest, EXCLUDED.end_earliest,
                    EXCLUDED.end_latest, EXCLUDED.precision, EXCLUDED.note)""",
}


def inserta(cur, asrt: str, r: Relacion, *, actualiza: bool = False) -> int:
    """1 si la fila es nueva (o, con `actualiza`, si ha cambiado); 0 si ya estaba igual.

    Sin `actualiza` una fila ya cargada no se toca aunque la logica haya cambiado: es lo que
    hace barato relanzar. `--reprocesar` la pasa a True para reescribir lo que difiera.
    """
    r = r.canonica()
    se, sl, ee, el, prec = r.puntos
    cur.execute(
        """INSERT INTO hist.relation AS r
             (subject_id, object_id, relation_type, attrs, start_earliest, start_latest,
              end_earliest, end_latest, precision, src_ref, note, assertion_id)
           VALUES (%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT ON CONSTRAINT relation_src_ref_unica """ + _CONFLICTO[actualiza],
        (r.subject_id, r.object_id, r.relation_type, _jsonable(r.attrs), se, sl, ee, el,
         prec, r.src_ref, r.note, asrt))
    return cur.rowcount


def purga(cur, asrt: str, vivos: set[str]) -> int:
    """Borra las filas de ESTA afirmacion cuyo src_ref ya no se afirma."""
    cur.execute("SELECT src_ref FROM hist.relation WHERE assertion_id = %s", (asrt,))
    muertos = [s for (s,) in cur.fetchall() if s not in vivos]
    if muertos:
        cur.execute("DELETE FROM hist.relation WHERE assertion_id = %s AND src_ref = ANY(%s)",
                    (asrt, muertos))
    return len(muertos)


# ── Catalogo editorial ───────────────────────────────────────────────────────────


def _objetos(ref: Ref, alias, por_ref) -> list[Candidato]:
    if ref.esquema == "wikidata":
        return candidatos_de(ref.codigo, alias, por_ref)
    if ref.esquema == "alias":
        return [por_ref[r] for r in expande_alias(ref.codigo, alias) if r in por_ref]
    c = por_ref.get(ref)
    return [c] if c else []


def carga_editorial(conn, ruta: Path = CSV_RELACIONES, ruta_alias: Path = CSV_ALIAS) -> dict:
    """Carga `hist_relaciones.csv` como afirmacion editorial (source_id NULL).

    Una afirmacion por nivel de confianza (la confianza es de la afirmacion, no de la fila).
    Una referencia que no resuelve ABORTA la carga: una fila editorial que no entra es un
    error del catalogo, no un dato que falte.
    """
    filas = lee_catalogo(ruta)
    alias = lee_alias(ruta_alias)
    cuenta: Counter = Counter()
    with conn.cursor() as cur:
        admite_fechas_ac(cur)
        por_ref = mapa_refs(cur)
        vivos: dict[str, set[str]] = defaultdict(set)
        asrts: dict[str, str] = {}
        cur.execute(
            "SELECT DISTINCT confidence, id FROM hist.assertion "
            "WHERE source_id IS NULL AND locator = %s",
            (LOCATOR_CSV,))
        for conf, a in cur.fetchall():
            asrts[conf] = str(a)
        for f in filas:
            sujeto = por_ref.get(f.sujeto)
            if sujeto is None:
                raise ValueError(f"{f.clave}: el sujeto {f.sujeto} no es una polity cargada")
            objetos = _objetos(f.objeto, alias, por_ref)
            if not objetos:
                raise ValueError(f"{f.clave}: el objeto {f.objeto} no resuelve a ninguna polity")
            trozos = parte_por_fragmentos(f.puntos, objetos)
            if not trozos:
                raise ValueError(f"{f.clave}: ningun fragmento del objeto coexiste con la relacion")
            if f.confianza not in asrts:
                asrts[f.confianza] = afirmacion(
                    cur, None, LOCATOR_CSV,
                    "Catalogo editorial de relaciones entre agentes: hechos que ninguna fuente "
                    "abierta afirma (o fecha) bien. Cada fila lleva su nota.",
                    confidence=f.confianza, evidence_kind="interpretation")
            asrt = asrts[f.confianza]
            for obj, puntos, recortada in trozos:
                src_ref = f.clave if len(trozos) == 1 else f"{f.clave}|{obj}"
                attrs = {"fechas": "catalogo"}
                if recortada:
                    attrs["recortada"] = True
                a, b = canon(sujeto.entity_id, obj, f.tipo)
                r = Relacion(a, b, f.tipo, puntos, src_ref, attrs, f.nota)
                cuenta["nuevas"] += inserta(cur, asrt, r, actualiza=True)
                cuenta["afirmadas"] += 1
                vivos[asrt].add(src_ref)
        for asrt in asrts.values():
            cuenta["purgadas"] += purga(cur, asrt, vivos.get(asrt, set()))
    return dict(cuenta)


# ── Organizaciones ───────────────────────────────────────────────────────────────


def crea_organizacion(cur, qid: str, kind: str, nombre_es: str | None, nombre_en: str | None,
                      puntos: Puntos, asrt: str, *, tipo_entidad: str = "agrupacion",
                      nota: str | None = None) -> str:
    """Get-or-create de una polity-organizacion (OTAN, Triple Alianza, Liga Hanseatica).

    Con todo lo que necesita para ser un agente con ficha: `hist.polity`, nombre, codigo
    wikidata, su `geo.entidad` (origen 'hist.polity', como las 1.432 de la 081) y los codigos
    `hist_polity` y `wikidata` en `geo.entidad_codigo`. Si el QID ya existe como codigo de
    alguna entidad de la interpretacion por defecto, se devuelve esa y no se crea nada.
    """
    cur.execute(
        "SELECT entity_id FROM hist.v_entity_code WHERE scheme='wikidata' AND code=%s LIMIT 1",
        (qid,))
    r = cur.fetchone()
    if r:
        return str(r[0])
    cur.execute("SELECT e.entity_id FROM geo.entidad_codigo c "
                "JOIN geo.entidad e ON e.id=c.entidad_id "
                "WHERE c.esquema='wikidata' AND c.codigo=%s LIMIT 1", (qid,))
    r = cur.fetchone()
    if r:
        return str(r[0])
    se, sl, ee, el, prec = puntos
    nombre = nombre_es or nombre_en or f"Wikidata/{qid}"
    cur.execute("INSERT INTO public.entities (entity_type) VALUES ('polity') RETURNING id")
    ent = str(cur.fetchone()[0])
    cur.execute(
        """INSERT INTO hist.polity (entity_id, polity_kind, start_earliest, start_latest,
                                    end_earliest, end_latest, precision, note, assertion_id)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (ent, kind, se, sl, ee, el, prec,
         nota or f"Organizacion creada desde Wikidata {qid} como destino de member_of", asrt))
    cur.execute(
        """INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id)
           VALUES (%s,'wikidata',%s,true,%s)""", (ent, qid, asrt))
    for nom, lang, prim in ((nombre_es, "es", True), (nombre_en, "en", not nombre_es)):
        if nom:
            cur.execute(
                """INSERT INTO hist.entity_name
                     (entity_id, name, lang, name_kind, is_primary, assertion_id)
                   VALUES (%s,%s,%s,'common',%s,%s)""", (ent, nom, lang, prim, asrt))
    cur.execute(
        """INSERT INTO geo.entidad (entity_id, tipo, nombre, vigencia, origen_modelo, codigo_legacy)
           SELECT p.entity_id, %s, %s,
                  CASE WHEN p.possible IS NULL OR isempty(p.possible) THEN '(,)'::daterange
                       ELSE p.possible END,
                  'hist.polity', p.entity_id::text
             FROM hist.polity p WHERE p.entity_id = %s
           RETURNING id""", (tipo_entidad, nombre, ent))
    entidad = cur.fetchone()[0]
    cur.execute(
        """INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
           VALUES (%s,'hist_polity',%s,false,'(,)'), (%s,'wikidata',%s,false,'(,)')""",
        (entidad, ent, entidad, qid))
    return ent


# ── Wikidata (red) ───────────────────────────────────────────────────────────────

SPARQL_URL = "https://query.wikidata.org/sparql"
#: La fila de Wikidata en `raw.raw_sources` (186): toda `hist.source` de Wikidata cuelga de ella.
FUENTE_WIKIDATA = "wikidata"
UA = "DataMaps-hist/0.1 (relaciones entre agentes; contacto en el repositorio del proyecto)"


def consulta_sparql(q: str, clave: str | None = None, cache: Path | None = None,
                    espera: float = 2.0, reintentos: int = 5, ua: str = UA) -> list[dict]:
    """POST a WDQS con reintentos; la respuesta cruda (bindings) se guarda en `cache/clave.json`.

    La cache es lo que hace barato comprobar la idempotencia: la segunda pasada lee lo mismo
    que la primera sin volver a pedirlo, asi que si el recuento cambia es culpa del cargador
    y no de que Wikidata se haya editado entre medias.
    """
    import time
    import urllib.error
    import urllib.parse
    import urllib.request

    if cache and clave:
        f = cache / f"{clave}.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    datos = urllib.parse.urlencode({"query": q, "format": "json"}).encode()
    pausa = 30.0
    for intento in range(reintentos):
        req = urllib.request.Request(SPARQL_URL, data=datos, headers={
            "User-Agent": ua, "Accept": "application/sparql-results+json",
            "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=240) as fh:
                bindings = json.load(fh)["results"]["bindings"]
            break
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            codigo = getattr(exc, "code", None)
            definitivo = codigo is not None and codigo not in (429, 500, 502, 503, 504)
            if definitivo or intento == reintentos - 1:
                raise
            print(f"    WDQS {codigo or exc}; espero {pausa:.0f}s", flush=True)
            time.sleep(pausa)
            pausa *= 1.5
    if cache and clave:
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f"{clave}.json").write_text(json.dumps(bindings), encoding="utf-8")
    time.sleep(espera)
    return bindings


def por_lotes(qids: list[str], plantilla: str, clave: str, cache: Path | None,
              lote: int = 250, **extra) -> list[dict]:
    import hashlib

    from .relaciones_hist import aplana, valores

    filas: list[dict] = []
    for i in range(0, len(qids), lote):
        trozo = qids[i:i + lote]
        consulta = plantilla.format(valores=valores(trozo), **extra)
        # La clave de cache lleva la huella de la CONSULTA, no solo el numero de lote: con
        # solo el indice, al entrar Valaquia en el universo los lotes se desplazaban y se
        # reutilizaban respuestas de otro conjunto de QID.
        huella = hashlib.sha1(consulta.encode()).hexdigest()[:10]
        nombre = f"{clave}_{i // lote:03d}_{len(trozo)}_{huella}"
        filas += aplana(consulta_sparql(consulta, nombre, cache))
    return filas


def descarga_wikidata(qids: list[str], cache: Path | None) -> dict[str, list[dict]]:
    """Todo lo que la carga y la medicion preguntan a Wikidata, con las MISMAS plantillas."""
    from . import relaciones_hist as rh

    qids = sorted(set(qids))
    p31 = por_lotes(qids, rh.SPARQL_P31, "p31", cache)
    clases = sorted({f["c"] for f in p31})
    cierre = por_lotes(clases, rh.SPARQL_CIERRE, "cierre", cache, lote=200,
                       raices=rh.valores(rh.RAICES))
    clasif = rh.clasifica(p31, rh.cierre_de(cierre))
    principal = por_lotes(sorted(clasif), rh.SPARQL_PRINCIPAL, "principal", cache)
    p463 = por_lotes(qids, rh.SPARQL_P463, "p463", cache)
    alianzas = rh.aplana(consulta_sparql(rh.SPARQL_ALIANZAS.format(), "alianzas", cache))
    orgs = sorted({f["o"] for f in p463} | {f["a"] for f in alianzas} | set(rh.ORGANIZACIONES)
                  | {c.principal_fijo for c in clasif.values()
                     if c.tipo == "member_of" and c.principal_fijo})
    org = por_lotes(orgs, rh.SPARQL_ORG, "org", cache, lote=100)
    return {"p31": p31, "cierre": cierre, "principal": principal, "p463": p463,
            "alianzas": alianzas, "org": org}
