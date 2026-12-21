"""La parte de los gobiernos que habla con la BD (y con WDQS, por la cache de `relaciones_hist_db`).

La comparten el subcomando `hist-gobiernos-load` (catalogos editoriales, lanzable desde la
cola) y el cargador manual de red `scripts/load_wikidata_gobiernos.py`. Lo que decide QUE se
afirma esta en `gobiernos`, que la CI prueba; aqui solo se resuelven codigos y se escribe.

IDEMPOTENCIA, como en `relaciones_hist_db`: afirmaciones reutilizadas por (fuente, locator),
`src_ref` estable por enunciado de Wikidata o por fila del CSV y `UNIQUE (assertion_id,
src_ref)` en `hist.tenure` (152), `hist.affiliation`, `hist.party_position` y
`hist.party_ideology` (151). Personas y partidos se reutilizan por su QID (`hist.entity_code`).
Cada funcion que escribe cuenta las filas NUEVAS: relanzar una carga con la misma cache tiene
que sumar 0.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import gobiernos as gb
from .relaciones_hist import Puntos, aplana, valores
from .relaciones_hist_db import (
    FUENTE_WIKIDATA,
    admite_fechas_ac,
    afirmacion,
    consulta_sparql,
)

UA = ("DataMaps-hist/0.1 (gobiernos: partido e ideologia de los mandatos; "
      "contacto en el repositorio del proyecto)")
LOCATOR_CSV = "catalogs/hist_gobiernos.csv"

# ── Wikidata (red) ───────────────────────────────────────────────────────────────


def por_lotes(qids: list[str], plantilla: str, clave: str, cache: Path | None,
              lote: int = 250) -> list[dict]:
    """Una consulta por lote, cacheada por la huella de la consulta (como
    `relaciones_hist_db.por_lotes`, con el User-Agent de esta carga). Un lote que agota los
    reintentos lanza: quien llama termina con codigo 1."""
    filas: list[dict] = []
    qids = sorted(set(qids))
    for i in range(0, len(qids), lote):
        consulta = plantilla.format(valores=valores(qids[i:i + lote]))
        huella = hashlib.sha1(consulta.encode()).hexdigest()[:10]
        nombre = f"gob_{clave}_{i // lote:03d}_{len(qids[i:i + lote])}_{huella}"
        filas += aplana(consulta_sparql(consulta, nombre, cache, ua=UA))
    return filas


# ── Lecturas ─────────────────────────────────────────────────────────────────────


def entidad_de_qid(cur, qid: str) -> str | None:
    # Solo la interpretacion por defecto (160): un mandato colgado de la unidad de otra fuente
    # no saldria en ningun sitio.
    cur.execute("SELECT entity_id FROM hist.v_entity_code WHERE scheme = 'wikidata' AND code = %s "
                "ORDER BY is_primary DESC, entity_id LIMIT 1", (qid,))
    r = cur.fetchone()
    return str(r[0]) if r else None


def resuelve_unidad(cur, ref: str) -> tuple[int | None, str] | None:
    """'ine_ccaa:09' / 'adm1:US-CA' / 'wikidata:Q29' -> (geo.entidad.id, entity_id del agente).

    `wikidata:` es una polity por su QID: su agente es la polity (`hist.tenure.polity_id`), no
    la geo.entidad del pais en que vive (081). Si no, un prefijo que es un nivel de
    `indicadores.nivel_esquema` se resuelve con `indicadores.resolver_entidad` (adm1 acepta el
    ISO 3166-2 de un estado) y cualquier otro como esquema de `geo.entidad_codigo`.
    """
    esquema, codigo = ref.split(":", 1)
    if esquema == "wikidata":
        ent = entidad_de_qid(cur, codigo)
        if not ent:
            return None
        cur.execute("""SELECT entidad_id FROM geo.entidad_codigo
                        WHERE esquema = 'hist_polity' AND codigo = %s
                       UNION ALL SELECT id FROM geo.entidad WHERE entity_id = %s LIMIT 1""",
                    (ent, ent))
        r = cur.fetchone()
        return (int(r[0]) if r else None), ent
    cur.execute(
        """SELECT e.id, e.entity_id FROM geo.entidad e
            WHERE e.id = COALESCE(
                CASE WHEN EXISTS (SELECT 1 FROM indicadores.nivel_esquema WHERE nivel = %(e)s)
                     THEN indicadores.resolver_entidad(%(e)s, %(c)s) END,
                geo.entidad_por_codigo(%(e)s, %(c)s))""", {"e": esquema, "c": codigo})
    r = cur.fetchone()
    return (int(r[0]), str(r[1])) if r else None


# ── Escrituras: agentes ──────────────────────────────────────────────────────────


def fuente_wikidata(cur) -> str:
    """La `hist.source` 'Wikidata' (la crean los cargadores de la 051-053); get-or-create para
    que una BD desde cero tambien pueda cargar."""
    cur.execute("SELECT entity_id FROM hist.source"
                " WHERE source_kind = 'dataset' AND raw_source_id = %s", (FUENTE_WIKIDATA,))
    r = cur.fetchone()
    if r:
        return str(r[0])
    cur.execute("INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
    src = str(cur.fetchone()[0])
    cur.execute(
        """INSERT INTO hist.source (entity_id, source_kind, title, url, license, attribution,
                                    raw_source_id, note)
           VALUES (%s, 'dataset', 'Wikidata', 'https://www.wikidata.org', 'CC0-1.0',
                   'Wikidata contributors', %s, 'Afirmaciones de Wikidata (CC0) por QID.')""",
        (src, FUENTE_WIKIDATA))
    return src


def persona(cur, qid: str, nombre: str | None, asrt: str, cuenta: Counter) -> str:
    """Get-or-create de una persona por QID (mismo criterio que `load_wikidata_hist`)."""
    ent = entidad_de_qid(cur, qid)
    if ent:
        cur.execute("SELECT 1 FROM hist.person WHERE entity_id = %s", (ent,))
        if cur.fetchone():
            return ent
    else:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('person') RETURNING id")
        ent = str(cur.fetchone()[0])
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                                                     assertion_id)
                       VALUES (%s, 'wikidata', %s, true, %s)""", (ent, qid, asrt))
    cur.execute("INSERT INTO hist.person (entity_id, note, assertion_id) VALUES (%s, %s, %s)",
                (ent, nombre or f"Wikidata/{qid}", asrt))
    if nombre:
        cur.execute("""INSERT INTO hist.entity_name (entity_id, name, lang, name_kind, is_primary,
                                                     assertion_id)
                       VALUES (%s, %s, 'es', 'common', true, %s)""", (ent, nombre, asrt))
    cuenta["personas"] += 1
    return ent


def partido(cur, info: gb.InfoPartido, asrt: str, cuenta: Counter, *,
            actualiza: bool = False) -> str:
    """Get-or-create de un `hist.party` por QID, con nombres (es/en), sigla y color.

    Un partido ya cargado no se toca salvo con `actualiza` (color y fechas que difieran): asi
    lo que creo el catalogo editorial no lo pisa Wikidata sin pedirlo, y relanzar cuenta 0.
    """
    se, sl, ee, el, prec = info.puntos or (None, None, None, None, "unknown")
    ent = entidad_de_qid(cur, info.qid)
    if ent:
        cur.execute("SELECT 1 FROM hist.party WHERE entity_id = %s", (ent,))
        if cur.fetchone():
            if actualiza:
                cur.execute(
                    """UPDATE hist.party SET color_hex = %s, start_earliest = %s,
                              start_latest = %s, end_earliest = %s, end_latest = %s,
                              precision = %s
                        WHERE entity_id = %s
                          AND (color_hex, start_earliest, start_latest, end_earliest,
                               end_latest, precision) IS DISTINCT FROM (%s, %s, %s, %s, %s, %s)""",
                    (info.color_hex, se, sl, ee, el, prec, ent,
                     info.color_hex, se, sl, ee, el, prec))
                cuenta["partidos_actualizados"] += cur.rowcount
            return ent
    else:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('party') RETURNING id")
        ent = str(cur.fetchone()[0])
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                                                     assertion_id)
                       VALUES (%s, 'wikidata', %s, true, %s)""", (ent, info.qid, asrt))
    cur.execute(
        """INSERT INTO hist.party (entity_id, color_hex, start_earliest, start_latest,
                                   end_earliest, end_latest, precision, note, assertion_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (ent, info.color_hex, se, sl, ee, el, prec, f"Wikidata {info.qid}", asrt))
    nombres = [(info.nombre_es, "es", "common", True),
               (info.nombre_en, "en", "common", not info.nombre_es),
               (info.sigla, None, "short", True)]
    if not info.nombre_es and not info.nombre_en:
        nombres[0] = (info.nombre, None, "common", True)
    for nom, lang, kind, prim in nombres:
        if nom:
            cur.execute("""INSERT INTO hist.entity_name (entity_id, name, lang, name_kind,
                                                         is_primary, assertion_id)
                           VALUES (%s, %s, %s, %s, %s, %s)""", (ent, nom, lang, kind, prim, asrt))
    cuenta["partidos"] += 1
    return ent


def escribe_qid_unidad(cur, entidad_id: int, qid: str) -> int:
    """El QID de la unidad en `geo.entidad_codigo` ('wikidata', no primario). Si otra entidad
    ya lo tiene, el EXCLUDE de la tabla lo impide y no se escribe: quien llama lo cuenta."""
    cur.execute("SELECT 1 FROM geo.entidad_codigo WHERE entidad_id = %s AND esquema = 'wikidata' "
                "AND codigo = %s", (entidad_id, qid))
    if cur.fetchone():
        return 0
    cur.execute(
        """INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
           VALUES (%s, 'wikidata', %s, false, '(,)') ON CONFLICT DO NOTHING""", (entidad_id, qid))
    return cur.rowcount if cur.rowcount > 0 else -1


# ── Escrituras: hechos ───────────────────────────────────────────────────────────


def _jsonable(attrs: dict) -> str:
    return json.dumps(attrs, ensure_ascii=False, sort_keys=True)


def _upsert(cur, tabla: str, restriccion: str, cols: dict, actualiza: bool) -> tuple[str, int]:
    """INSERT ... ON CONFLICT (assertion_id, src_ref): DO NOTHING, o con `actualiza` DO UPDATE
    solo si algo cambia. Devuelve (id, 1 si la fila es nueva o ha cambiado; 0 si ya estaba)."""
    nombres = list(cols)
    marcas = ", ".join(f"%({n})s" + ("::jsonb" if n == "attrs" else "") for n in nombres)
    cambiables = [n for n in nombres if n not in ("assertion_id", "src_ref")]
    if actualiza:
        conflicto = ("DO UPDATE SET " + ", ".join(f"{n} = EXCLUDED.{n}" for n in cambiables)
                     + " WHERE (" + ", ".join(f"x.{n}" for n in cambiables)
                     + ") IS DISTINCT FROM (" + ", ".join(f"EXCLUDED.{n}" for n in cambiables)
                     + ")")
    else:
        conflicto = "DO NOTHING"
    cur.execute(f"INSERT INTO {tabla} AS x ({', '.join(nombres)}) VALUES ({marcas}) "
                f"ON CONFLICT ON CONSTRAINT {restriccion} {conflicto} RETURNING id", cols)
    r = cur.fetchone()
    if r:
        return str(r[0]), 1
    cur.execute(f"SELECT id FROM {tabla} WHERE assertion_id = %s AND src_ref = %s",
                (cols["assertion_id"], cols["src_ref"]))
    return str(cur.fetchone()[0]), 0


def _puntos(p: Puntos | None) -> dict:
    se, sl, ee, el, prec = p or (None, None, None, None, "unknown")
    return {"start_earliest": se, "start_latest": sl, "end_earliest": ee, "end_latest": el,
            "precision": prec}


def inserta_mandato(cur, asrt: str, polity_id: str, persona_id: str, rol: str,
                    puntos: Puntos, src_ref: str, attrs: dict, note: str,
                    actualiza: bool = False) -> tuple[str, int]:
    return _upsert(cur, "hist.tenure", "tenure_src_ref_unica", {
        "person_id": persona_id, "polity_id": polity_id, "role": rol, **_puntos(puntos),
        "attrs": _jsonable(attrs), "note": note, "src_ref": src_ref, "assertion_id": asrt,
    }, actualiza)


def inserta_afiliacion(cur, asrt: str, persona_id: str, party_id: str, puntos: Puntos | None,
                       src_ref: str, attrs: dict, note: str = "",
                       actualiza: bool = False) -> int:
    return _upsert(cur, "hist.affiliation", "affiliation_src_ref_unica", {
        "person_id": persona_id, "party_id": party_id, **_puntos(puntos),
        "attrs": _jsonable(attrs), "note": note, "src_ref": src_ref, "assertion_id": asrt,
    }, actualiza)[1]


def inserta_posicion(cur, asrt: str, party_id: str, posicion: str, qid: str | None,
                     puntos: Puntos | None, src_ref: str, note: str = "",
                     actualiza: bool = False) -> int:
    return _upsert(cur, "hist.party_position", "party_position_src_ref_unica", {
        "party_id": party_id, "posicion": posicion, "posicion_qid": qid, **_puntos(puntos),
        "note": note, "src_ref": src_ref, "assertion_id": asrt,
    }, actualiza)[1]


def inserta_ideologia(cur, asrt: str, party_id: str, qid: str, etiqueta: str | None,
                      puntos: Puntos | None, src_ref: str, actualiza: bool = False) -> int:
    return _upsert(cur, "hist.party_ideology", "party_ideology_src_ref_unica", {
        "party_id": party_id, "ideologia_qid": qid, "etiqueta": etiqueta, **_puntos(puntos),
        "src_ref": src_ref, "assertion_id": asrt,
    }, actualiza)[1]


#: Tabla -> columna por la que se acota una purga parcial (--unidad, --solo-qid).
_AMBITO = {"hist.tenure": "polity_id", "hist.affiliation": "person_id",
           "hist.party_position": "party_id", "hist.party_ideology": "party_id"}


def purga(cur, tabla: str, asrt: str, vivos: set[str], ambito: set[str] | None = None) -> int:
    """Borra las filas de ESTA afirmacion cuyo src_ref ya no se afirma. Con `ambito`, solo las
    de esos sujetos: una carga parcial no borra lo que no ha mirado."""
    col = _AMBITO[tabla]
    sql = f"SELECT src_ref FROM {tabla} WHERE assertion_id = %s"
    params: list = [asrt]
    if ambito is not None:
        sql += f" AND {col}::text = ANY(%s)"
        params.append(sorted(ambito))
    cur.execute(sql, params)
    muertos = [s for (s,) in cur.fetchall() if s is not None and s not in vivos]
    if muertos:
        cur.execute(f"DELETE FROM {tabla} WHERE assertion_id = %s AND src_ref = ANY(%s)",
                    (asrt, muertos))
    return len(muertos)


# ── Casamiento con elections.partido ─────────────────────────────────────────────


def casa_partidos(cur, casamientos: list[gb.Casamiento]) -> Counter:
    """Aplica `hist_partidos.csv`: `hist.party.partido_entity_id` es lo que dice el catalogo y
    nada mas. Un partido aun no cargado o una sigla que no existe en `elections.partido` (una BD
    sin elecciones) se cuentan y se saltan: no es un error del catalogo."""
    c: Counter = Counter()
    deseado: dict[str, str] = {}
    for x in casamientos:
        cur.execute("""SELECT hp.entity_id FROM hist.party hp
                         JOIN hist.entity_code ec ON ec.entity_id = hp.entity_id
                        WHERE ec.scheme = 'wikidata' AND ec.code = %s LIMIT 1""", (x.qid,))
        r = cur.fetchone()
        if not r:
            c["casamiento_sin_partido_hist"] += 1
            continue
        ent = str(r[0])
        cur.execute("""SELECT entity_id FROM elections.partido
                        WHERE sigla = %s AND jurisdiccion_id IS NOT DISTINCT FROM %s
                          AND deleted_at IS NULL""", (x.sigla, x.jurisdiccion))
        r = cur.fetchone()
        if not r:
            c["casamiento_sin_partido_electoral"] += 1
            continue
        deseado[ent] = str(r[0])
    cur.execute("SELECT entity_id::text, partido_entity_id::text FROM hist.party "
                "WHERE partido_entity_id IS NOT NULL")
    for ent, actual in cur.fetchall():
        if deseado.get(ent) != actual:
            cur.execute("UPDATE hist.party SET partido_entity_id = NULL WHERE entity_id = %s",
                        (ent,))
            c["casamiento_deshecho"] += 1
    for ent, pe in sorted(deseado.items()):
        cur.execute("""UPDATE hist.party SET partido_entity_id = %s
                        WHERE entity_id = %s AND partido_entity_id IS DISTINCT FROM %s""",
                    (pe, ent, pe))
        c["casamiento_nuevo"] += cur.rowcount
    c["casados"] = len(deseado)
    return c


def sugerencias_casamiento(cur, limite: int = 30) -> list[tuple[str, str, str, int]]:
    """(QID, sigla de Wikidata, sigla electoral, id) de partidos sin casar cuya sigla tiene la
    misma familia (`elections.fam_sigla`) que un partido canonico. Solo lo imprime el
    --dry-run: decidir el casamiento es cosa del catalogo."""
    cur.execute(
        """SELECT ec.code, n.name, ep.sigla, ep.id
             FROM hist.party hp
             JOIN hist.entity_code ec ON ec.entity_id = hp.entity_id AND ec.scheme = 'wikidata'
             JOIN hist.entity_name n ON n.entity_id = hp.entity_id AND n.name_kind = 'short'
             JOIN elections.partido ep
               ON ep.id = ep.canonico_id AND ep.deleted_at IS NULL
              AND elections.fam_sigla(ep.sigla) = elections.fam_sigla(n.name)
            WHERE hp.partido_entity_id IS NULL
            ORDER BY ec.code, ep.id LIMIT %s""", (limite,))
    return [(a, b, c, d) for a, b, c, d in cur.fetchall()]


# ── Catalogo editorial ───────────────────────────────────────────────────────────


def carga_editorial(conn, ruta: Path = gb.CSV_GOBIERNOS,
                    ruta_partidos: Path = gb.CSV_PARTIDOS) -> dict:
    """Carga `hist_gobiernos.csv` como afirmacion editorial (source_id NULL) y aplica el
    casamiento de `hist_partidos.csv`.

    Una afirmacion por nivel de confianza, como `relaciones_hist_db.carga_editorial`. Una
    unidad que no resuelve ABORTA: una fila editorial que no entra es un error del catalogo.
    Personas y partidos que aun no existan se crean con el nombre del CSV (la carga de Wikidata
    los reutiliza despues por su QID).
    """
    filas = gb.lee_gobiernos(ruta)
    casamientos = gb.lee_partidos(ruta_partidos)
    c: Counter = Counter()
    with conn.cursor() as cur:
        admite_fechas_ac(cur)
        asrts: dict[str, str] = {}
        cur.execute("SELECT DISTINCT confidence, id FROM hist.assertion "
                    "WHERE source_id IS NULL AND locator = %s", (LOCATOR_CSV,))
        for conf, a in cur.fetchall():
            asrts[conf] = str(a)
        vivos: dict[tuple[str, str], set[str]] = defaultdict(set)
        for f in filas:
            if f.confianza not in asrts:
                asrts[f.confianza] = afirmacion(
                    cur, None, LOCATOR_CSV,
                    "Catalogo editorial de gobiernos: mandatos, afiliaciones y posiciones que "
                    "Wikidata no afirma (o no fecha) bien. Cada fila lleva su nota y su fuente.",
                    confidence=f.confianza, evidence_kind="interpretation")
            asrt = asrts[f.confianza]
            if f.tipo == "posicion":
                info = gb.InfoPartido(f.sujeto, f.sujeto_nombre or None, None, None, None, None)
                party = partido(cur, info, asrt, c)
                c["nuevas"] += inserta_posicion(cur, asrt, party, f.objeto, None, f.puntos,
                                                f.clave, f.nota, actualiza=True)
                vivos[("hist.party_position", asrt)].add(f.clave)
                continue
            per = persona(cur, f.sujeto, f.sujeto_nombre or None, asrt, c)
            if f.tipo == "afiliacion":
                info = gb.InfoPartido(f.objeto, f.objeto_nombre or None, None, None, None, None)
                party = partido(cur, info, asrt, c)
                c["nuevas"] += inserta_afiliacion(cur, asrt, per, party, f.puntos, f.clave,
                                                  {"origen": "editorial"}, f.nota,
                                                  actualiza=True)
                vivos[("hist.affiliation", asrt)].add(f.clave)
                continue
            unidad = resuelve_unidad(cur, f.objeto)
            if unidad is None:
                raise ValueError(f"{f.clave}: la unidad {f.objeto} no resuelve a ninguna entidad")
            _, nuevo = inserta_mandato(cur, asrt, unidad[1], per, f.rol, f.puntos, f.clave,
                                       {"fechas": "catalogo"}, f.nota, actualiza=True)
            c["nuevas"] += nuevo
            vivos[("hist.tenure", asrt)].add(f.clave)
        c["afirmadas"] = len(filas)
        for asrt in asrts.values():
            for tabla in ("hist.tenure", "hist.affiliation", "hist.party_position"):
                c["purgadas"] += purga(cur, tabla, asrt, vivos.get((tabla, asrt), set()))
        c.update(casa_partidos(cur, casamientos))
    return dict(c)
