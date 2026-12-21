"""`hist-lindes-load`: lindes editoriales que conviven con las de OpenHistoricalMap (154).

OHM es la fuente de las fronteras historicas y lo editorial es la EXCEPCION DOCUMENTADA:
una correccion propia (cerrar el contorno de Chile en 1898, dibujar una version que OHM no
tiene) es una fila de `catalogs/hist_lindes_editoriales.csv` con su GeoJSON en
`catalogs/hist_lindes/`, y nada entra sin nota, fuente, licencia y confianza.

COMO CONVIVE CON EL SYNC. La linde se escribe en `hist.territory_shape` con `src_ref =
'editorial:<clave>'` y una afirmacion editorial (`source_id` NULL), y su registro en
`hist.linde_editorial`. `hist-ohm-sync` solo toca lindes `ohm_relation:N`, y
`hist.v_shape` (lo que leen el mapa y `hist.lindes_en`) oculta cualquier linde no editorial
del territorio que se solape con una editorial. Por eso:

  * el sync siguiente no la pisa, y si funde la polity, la linde se va con el territorio;
  * una editorial que tape SOLO PARTE de la vigencia de una linde de OHM se rechaza aqui:
    la ocultaria entera y el mapa se quedaria sin esa parte;
  * cuando OHM trae la misma correccion, el sync avisa («redundante») y el editor pasa la
    fila a `ohm_estado=en_ohm` en una PR: este cargador borra la linde editorial y deja la
    fila del registro como constancia. La retirada nunca es automatica: cambiaria lo que se
    pinta sin que nadie lo revise.

IDEMPOTENTE. Upsert por `src_ref` comparando geometria (md5), vigencia, territorio y
afirmacion; una afirmacion por confianza reutilizada por (locator, confianza); el espejo
`geo.*` y `geo.entidad_cambio` solo si algo cambio. Relanzarlo no cambia nada.
"""
from __future__ import annotations

import csv
import gzip
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from shapely import wkb
from shapely.geometry import MultiPolygon, Polygon, shape

from .fechas import Fecha
from .ohm import ORDEN_PREC

CATALOGOS = Path(__file__).resolve().parents[1] / "catalogs"
CSV_LINDES = CATALOGOS / "hist_lindes_editoriales.csv"
DIR_GEOJSON = CATALOGOS / "hist_lindes"
CSV_ALIAS = CATALOGOS / "hist_alias_principal.csv"
LOCATOR = "catalogs/hist_lindes_editoriales.csv"
PREFIJO = "editorial:"

COLUMNAS = ("clave", "polity_ref", "start_earliest", "start_latest", "end_earliest",
            "end_latest", "precision", "geojson", "metodo", "fuente", "licencia_fuente",
            "confianza", "sustituye", "ohm_estado", "ohm_changeset", "ohm_relacion",
            "ohm_fecha", "ohm_motivo", "nota")
METODOS = ("cosido", "copia_ohm", "dibujo", "union", "recorte")
CONFIANZAS = ("certain", "probable", "possible", "doubtful")
ESTADOS = ("pendiente", "enviado", "en_ohm", "no_contribuible", "retirada")
SIN_LINDE = ("en_ohm", "retirada")
LICENCIAS_CONTRIBUIBLES = ("CC0-1.0", "PD")

_RE_CLAVE = re.compile(r"^[a-z0-9_]+$")
_RE_REF = re.compile(r"^(wikidata|ohm_relation|alias):(.+)$")
_RE_FECHA = re.compile(r"^(-?\d{1,4})-(\d{2})-(\d{2})$")
_SRC_OHM = "src_ref ~ '^(ohm_relation:|ohm:relation/)'"
_NORMALIZA = ("ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromEWKB(decode(%s,'hex'))),"
              " 3))")
NOTA_AFIRMACION = ("Lindes editoriales: correcciones propias de fronteras de OpenHistoricalMap "
                   "(contornos que no cierran, versiones que faltan). Cada linde lleva su nota, "
                   "fuente y licencia en hist.linde_editorial.")


class SinMigracionError(RuntimeError):
    """Falta la migracion 154 (hist.linde_editorial)."""


@dataclass(frozen=True)
class FilaLinde:
    clave: str
    polity_ref: str
    puntos: tuple[Fecha | None, Fecha | None, Fecha | None, Fecha | None]
    precision: str
    geojson: str
    metodo: str
    fuente: str
    licencia_fuente: str
    confianza: str
    sustituye: tuple[int, ...]
    ohm_estado: str
    ohm_changeset: int | None
    ohm_relacion: int | None
    ohm_fecha: str | None
    ohm_motivo: str | None
    nota: str
    geom_hex: str | None = None

    @property
    def src_ref(self) -> str:
        return PREFIJO + self.clave

    @property
    def viva(self) -> bool:
        return self.ohm_estado not in SIN_LINDE

    def pg(self) -> tuple[str | None, ...]:
        return tuple(f.pg() if f is not None else None for f in self.puntos)


# ── Lectura y validacion del catalogo ────────────────────────────────────────


def _fecha(v: str, donde: str) -> Fecha | None:
    """`YYYY-MM-DD`, con año astronomico (`-0027-03-15` = 15-3-28 a. C.) como en OHM."""
    v = (v or "").strip()
    if not v:
        return None
    m = _RE_FECHA.match(v)
    if not m:
        raise ValueError(f"{donde}: fecha {v!r} (se espera YYYY-MM-DD, año astronomico)")
    try:
        return Fecha(int(m[1]), int(m[2]), int(m[3]))
    except ValueError as exc:
        raise ValueError(f"{donde}: {exc}") from exc


def _entero(v: str, donde: str, campo: str) -> int | None:
    v = (v or "").strip()
    if not v:
        return None
    if not v.isdigit():
        raise ValueError(f"{donde}: {campo} {v!r} no es un entero")
    return int(v)


def lee_geojson(ruta: Path) -> str:
    """La geometria (Multi)Polygon de un GeoJSON (geometria, Feature o FeatureCollection de
    una sola Feature), valida y no vacia, como EWKB hex con SRID 4326."""
    if not ruta.is_file():
        raise ValueError(f"no existe {ruta}")
    abre = gzip.open if ruta.suffix == ".gz" else open
    with abre(ruta, "rt", encoding="utf-8") as fh:
        obj = json.load(fh)
    if obj.get("type") == "FeatureCollection":
        feats = obj.get("features") or []
        if len(feats) != 1:
            raise ValueError(f"{ruta.name}: la FeatureCollection debe tener UNA Feature")
        obj = feats[0]
    if obj.get("type") == "Feature":
        obj = obj.get("geometry") or {}
    try:
        g = shape(obj)
    except Exception as exc:
        raise ValueError(f"{ruta.name}: geometria ilegible ({type(exc).__name__})") from exc
    if not isinstance(g, (Polygon, MultiPolygon)):
        raise ValueError(f"{ruta.name}: se espera Polygon o MultiPolygon, no {g.geom_type}")
    if not g.is_valid:
        raise ValueError(f"{ruta.name}: geometria no valida (corrigela antes de catalogarla)")
    if g.is_empty or g.area <= 0:
        raise ValueError(f"{ruta.name}: geometria vacia")
    return wkb.dumps(g, hex=True, srid=4326)


def lee_catalogo(ruta: Path = CSV_LINDES, dir_geojson: Path | None = None) -> list[FilaLinde]:
    """Lee y VALIDA el catalogo. Una fila mala aborta la carga entera (como
    `hist_relaciones.csv`: lo que entra lleva nuestra firma)."""
    dir_geojson = dir_geojson or ruta.parent / "hist_lindes"
    filas: list[FilaLinde] = []
    with ruta.open(encoding="utf-8", newline="") as fh:
        lector = csv.DictReader(line for line in fh if not line.lstrip().startswith("#"))
        if tuple(lector.fieldnames or ()) != COLUMNAS:
            raise ValueError(f"{ruta}: columnas {lector.fieldnames}, se esperaban {COLUMNAS}")
        for n, f in enumerate(lector, start=2):
            f = {k: (v or "").strip() for k, v in f.items()}
            donde = f"{ruta.name}:{n} ({f['clave'] or '?'})"
            if not _RE_CLAVE.match(f["clave"]):
                raise ValueError(f"{donde}: clave invalida (solo a-z, 0-9 y _)")
            if not _RE_REF.match(f["polity_ref"]):
                raise ValueError(f"{donde}: polity_ref {f['polity_ref']!r} (wikidata:Q…, "
                                 "ohm_relation:N o alias:<clave>)")
            for campo, validos in (("metodo", METODOS), ("confianza", CONFIANZAS),
                                   ("ohm_estado", ESTADOS), ("precision", tuple(ORDEN_PREC))):
                if f[campo] not in validos:
                    raise ValueError(f"{donde}: {campo} {f[campo]!r} (validos: {validos})")
            for campo in ("nota", "fuente", "licencia_fuente"):
                if not f[campo]:
                    raise ValueError(f"{donde}: toda linde editorial necesita {campo}")
            estado = f["ohm_estado"]
            if estado == "enviado" and not f["ohm_changeset"]:
                raise ValueError(f"{donde}: ohm_estado=enviado sin ohm_changeset")
            if estado == "no_contribuible" and not f["ohm_motivo"]:
                raise ValueError(f"{donde}: ohm_estado=no_contribuible sin ohm_motivo")
            if (estado not in ("no_contribuible", "retirada")
                    and f["licencia_fuente"] not in LICENCIAS_CONTRIBUIBLES):
                raise ValueError(
                    f"{donde}: licencia {f['licencia_fuente']!r} no se puede contribuir a OHM "
                    f"(solo {LICENCIAS_CONTRIBUIBLES}): ohm_estado=no_contribuible con motivo")
            puntos = tuple(_fecha(f[c], donde) for c in COLUMNAS[2:6])
            se, sl, ee, el = puntos
            for a, b in ((se, sl), (ee, el), (se, ee), (sl, el)):
                if a and b and a > b:
                    raise ValueError(f"{donde}: fechas desordenadas ({a} > {b})")
            if se and el and se >= el:
                raise ValueError(f"{donde}: vigencia vacia (end_latest es exclusivo)")
            try:
                sustituye = tuple(int(x) for x in f["sustituye"].split())
            except ValueError as exc:
                raise ValueError(f"{donde}: sustituye son ids de relacion separados por "
                                 "espacios") from exc
            geom_hex = None
            if estado not in SIN_LINDE:
                if not f["geojson"]:
                    raise ValueError(f"{donde}: falta geojson")
                try:
                    geom_hex = lee_geojson(dir_geojson / f["geojson"])
                except ValueError as exc:
                    raise ValueError(f"{donde}: {exc}") from exc
            ohm_fecha = _fecha(f["ohm_fecha"], donde)
            filas.append(FilaLinde(
                f["clave"], f["polity_ref"], puntos, f["precision"], f["geojson"], f["metodo"],
                f["fuente"], f["licencia_fuente"], f["confianza"], sustituye, estado,
                _entero(f["ohm_changeset"], donde, "ohm_changeset"),
                _entero(f["ohm_relacion"], donde, "ohm_relacion"),
                ohm_fecha.pg() if ohm_fecha else None, f["ohm_motivo"] or None, f["nota"],
                geom_hex))
    claves = [x.clave for x in filas]
    if len(claves) != len(set(claves)):
        raise ValueError(f"{ruta}: claves duplicadas")
    return filas


# ── Estado frente a OHM (lo usan este cargador y hist-ohm-sync) ──────────────


@dataclass
class EstadoEditorial:
    #: clave -> lindes de OHM del mismo territorio que se solapan (ya carga lo corregido)
    redundantes: dict[str, list[str]] = field(default_factory=dict)
    #: clave -> lindes de OHM que la editorial tapa solo en parte
    parciales: dict[str, list[str]] = field(default_factory=dict)

    def avisos(self) -> list[str]:
        out = [f"linde editorial {k} redundante: {', '.join(v)} ya carga; compararla y, si "
               "vale, pasarla a ohm_estado=en_ohm" for k, v in sorted(self.redundantes.items())]
        out += [f"linde editorial {k} tapa solo en parte {', '.join(v)} (OHM cambio sus "
                "fechas): ajustar su vigencia" for k, v in sorted(self.parciales.items())]
        return out


def estado_editorial(cur) -> EstadoEditorial:
    """Solo lectura. Las editoriales vivas que OHM ya cubre y las que tapan en parte."""
    cur.execute(f"""
        SELECT le.clave, o.src_ref, (e.possible @> o.possible) AS entera
          FROM hist.linde_editorial le
          JOIN hist.v_shape_base e ON e.id = le.shape_id
          JOIN hist.v_shape_base o ON o.territory_id = e.territory_id AND o.{_SRC_OHM}
                                     AND o.possible && e.possible
         ORDER BY le.clave, o.src_ref""")
    est = EstadoEditorial()
    for clave, ref, entera in cur.fetchall():
        est.redundantes.setdefault(clave, []).append(ref)
        if not entera:
            est.parciales.setdefault(clave, []).append(ref)
    return est


# ── Carga ────────────────────────────────────────────────────────────────────


def _polity(cur, ref: str, fila: FilaLinde, alias_csv: Path) -> str:
    """La polity a la que apunta `polity_ref`, coetanea de la linde. Una y solo una.

    Solo de la interpretacion por defecto (160): las editoriales corrigen OHM, y el mismo
    codigo en una unidad de otra fuente no puede volver ambigua la referencia.
    """
    esquema, codigo = _RE_REF.match(ref).groups()
    if esquema == "alias":
        from .relaciones_hist import expande_alias, lee_alias

        refs = [(r.esquema, r.codigo) for r in expande_alias(codigo, lee_alias(alias_csv))]
    else:
        refs = [(esquema, codigo)]
    if not refs:
        raise ValueError(f"{fila.clave}: el alias {codigo!r} no existe")
    se, _sl, _ee, el = fila.pg()
    cur.execute(
        """SELECT DISTINCT p.entity_id::text
             FROM hist.v_entity_code ec
             JOIN hist.v_polity p ON p.entity_id = ec.entity_id
             JOIN unnest(%s::text[], %s::text[]) AS r(esq, cod)
               ON ec.scheme = r.esq AND ec.code = r.cod
            WHERE p.possible IS NULL OR p.possible && hist.rango(%s::date, %s::date)""",
        ([r[0] for r in refs], [r[1] for r in refs], se, el))
    pols = sorted(r[0] for r in cur.fetchall())
    if not pols:
        raise ValueError(f"{fila.clave}: {ref} no es una polity cargada coetanea de la linde")
    if len(pols) > 1:
        raise ValueError(f"{fila.clave}: {ref} resuelve a {len(pols)} polities coetaneas "
                         f"({', '.join(pols[:3])}…): precisa la referencia")
    return pols[0]


def _territorio(cur, polity: str, clave: str) -> str:
    cur.execute(
        """SELECT t.territory_id::text FROM hist.v_tie t
            WHERE t.subject_id = %s AND t.tie_type = 'sovereign_of'
            ORDER BY EXISTS (SELECT 1 FROM hist.v_shape_base s
                              WHERE s.territory_id = t.territory_id) DESC, t.territory_id
            LIMIT 1""", (polity,))
    fila = cur.fetchone()
    if fila is None:
        raise ValueError(f"{clave}: la polity {polity} no tiene territorio (sovereign_of)")
    return fila[0]


def _comprueba_solapes(cur, f: FilaLinde, territorio: str) -> None:
    """Rechaza la editorial que taparia en parte una linde de OHM u otra editorial."""
    se, _sl, _ee, el = f.pg()
    cur.execute(
        """SELECT o.src_ref, coalesce(o.src_ref, '') LIKE 'editorial:%%'
             FROM hist.v_shape_base o
            WHERE o.territory_id = %s AND o.possible && hist.rango(%s::date, %s::date)
              AND o.src_ref IS DISTINCT FROM %s
              AND (coalesce(o.src_ref, '') LIKE 'editorial:%%'
                   OR NOT hist.rango(%s::date, %s::date) @> o.possible)
            ORDER BY o.src_ref""", (territorio, se, el, f.src_ref, se, el))
    malas = cur.fetchall()
    otras = [r for r, ed in malas if ed]
    if otras:
        raise ValueError(f"{f.clave}: se solapa con otra linde editorial del territorio "
                         f"({', '.join(otras)}): el mapa pintaria las dos")
    if malas:
        raise ValueError(
            f"{f.clave}: tapa solo en parte {', '.join(str(r) for r, _ in malas)}: "
            "hist.v_shape la ocultaria entera. Ajusta la vigencia para cubrirla entera o para "
            "no tocarla")


def _registro(cur, f: FilaLinde, shape_id: str | None) -> int:
    cur.execute(
        """INSERT INTO hist.linde_editorial AS le
             (clave, shape_id, polity_ref, metodo, fuente, licencia_fuente, confianza, nota,
              sustituye, ohm_estado, ohm_changeset, ohm_relacion, ohm_fecha, ohm_motivo)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::date,%s)
           ON CONFLICT (clave) DO UPDATE SET
             shape_id = EXCLUDED.shape_id, polity_ref = EXCLUDED.polity_ref,
             metodo = EXCLUDED.metodo, fuente = EXCLUDED.fuente,
             licencia_fuente = EXCLUDED.licencia_fuente, confianza = EXCLUDED.confianza,
             nota = EXCLUDED.nota, sustituye = EXCLUDED.sustituye,
             ohm_estado = EXCLUDED.ohm_estado, ohm_changeset = EXCLUDED.ohm_changeset,
             ohm_relacion = EXCLUDED.ohm_relacion, ohm_fecha = EXCLUDED.ohm_fecha,
             ohm_motivo = EXCLUDED.ohm_motivo, actualizado_en = now()
           WHERE (le.shape_id, le.polity_ref, le.metodo, le.fuente, le.licencia_fuente,
                  le.confianza, le.nota, le.sustituye, le.ohm_estado, le.ohm_changeset,
                  le.ohm_relacion, le.ohm_fecha, le.ohm_motivo)
                 IS DISTINCT FROM
                 (EXCLUDED.shape_id, EXCLUDED.polity_ref, EXCLUDED.metodo, EXCLUDED.fuente,
                  EXCLUDED.licencia_fuente, EXCLUDED.confianza, EXCLUDED.nota,
                  EXCLUDED.sustituye, EXCLUDED.ohm_estado, EXCLUDED.ohm_changeset,
                  EXCLUDED.ohm_relacion, EXCLUDED.ohm_fecha, EXCLUDED.ohm_motivo)""",
        (f.clave, shape_id, f.polity_ref, f.metodo, f.fuente, f.licencia_fuente, f.confianza,
         f.nota, list(f.sustituye), f.ohm_estado, f.ohm_changeset, f.ohm_relacion, f.ohm_fecha,
         f.ohm_motivo))
    return cur.rowcount


def _escribe_linde(cur, f: FilaLinde, territorio: str, asrt: str,
                   existentes: list[str], c: Counter) -> str:
    se, sl, ee, el = f.pg()
    if existentes:
        sid = existentes[0]
        cur.execute(
            f"""UPDATE hist.territory_shape s
                   SET territory_id = %s, geom_core = n.nueva, start_earliest = %s::date,
                       start_latest = %s::date, end_earliest = %s::date, end_latest = %s::date,
                       "precision" = %s, assertion_id = %s
                  FROM (SELECT {_NORMALIZA} AS nueva) n
                 WHERE s.id = %s
                   AND (s.territory_id IS DISTINCT FROM %s::uuid
                        OR md5(ST_AsBinary(s.geom_core)) IS DISTINCT FROM md5(ST_AsBinary(n.nueva))
                        OR (s.start_earliest, s.start_latest, s.end_earliest, s.end_latest,
                            s."precision", s.assertion_id)
                           IS DISTINCT FROM
                           (%s::date, %s::date, %s::date, %s::date, %s, %s::uuid))""",
            (territorio, se, sl, ee, el, f.precision, asrt, f.geom_hex, sid,
             territorio, se, sl, ee, el, f.precision, asrt))
        c["lindes_actualizadas" if cur.rowcount else "lindes_iguales"] += 1
        return sid
    cur.execute(
        f"""INSERT INTO hist.territory_shape
              (territory_id, geom_core, certainty, boundary_kind, start_earliest, start_latest,
               end_earliest, end_latest, precision, src_ref, assertion_id)
            VALUES (%s, {_NORMALIZA}, 'approximate', 'linear', %s::date, %s::date, %s::date,
                    %s::date, %s, %s, %s)
            RETURNING id::text""",
        (territorio, f.geom_hex, se, sl, ee, el, f.precision, f.src_ref, asrt))
    c["lindes_nuevas"] += 1
    return cur.fetchone()[0]


def carga(conn, ruta: Path = CSV_LINDES, *, dir_geojson: Path | None = None,
          alias_csv: Path = CSV_ALIAS, dry_run: bool = False, commit: bool = True,
          progreso: Callable[[str], None] = print) -> tuple[Counter, EstadoEditorial]:
    """Deja `hist.territory_shape` (lindes `editorial:*`) y `hist.linde_editorial` como dice
    el catalogo. Una transaccion; `dry_run` la hace entera y la deshace."""
    from .relaciones_hist_db import afirmacion

    filas = lee_catalogo(ruta, dir_geojson)
    c: Counter = Counter()
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('hist.linde_editorial'), to_regclass('hist.v_polity')")
        editorial, por_defecto = cur.fetchone()
        if editorial is None:
            raise SinMigracionError("falta la migracion 154_lindes_editoriales: aplicala antes "
                                    "de hist-lindes-load")
        if por_defecto is None:
            raise SinMigracionError("falta la migracion 160_fronteras_historicas_fuentes: "
                                    "aplicala antes de hist-lindes-load")
        cur.execute("SELECT clave, shape_id::text FROM hist.linde_editorial")
        registro = dict(cur.fetchall())
        cur.execute("SELECT id::text, src_ref FROM hist.v_shape_base WHERE src_ref LIKE "
                    "'editorial:%' ORDER BY src_ref, id")
        shapes: dict[str, list[str]] = {}
        vivas = set(registro.values())
        for sid, ref in cur.fetchall():
            # La que apunta el registro, primero: es la que se conserva.
            lst = shapes.setdefault(ref, [])
            if sid in vivas:
                lst.insert(0, sid)
            else:
                lst.append(sid)
        asrts: dict[str, str] = {}
        cambios = 0
        for f in filas:
            existentes = shapes.pop(f.src_ref, [])
            if f.viva:
                polity = _polity(cur, f.polity_ref, f, alias_csv)
                territorio = _territorio(cur, polity, f.clave)
                _comprueba_solapes(cur, f, territorio)
                if f.confianza not in asrts:
                    asrts[f.confianza] = afirmacion(cur, None, LOCATOR, NOTA_AFIRMACION,
                                                    confidence=f.confianza,
                                                    evidence_kind="reconstructed")
                antes = c["lindes_actualizadas"] + c["lindes_nuevas"]
                sid = _escribe_linde(cur, f, territorio, asrts[f.confianza], existentes, c)
                cambios += c["lindes_actualizadas"] + c["lindes_nuevas"] - antes
                c["registro_cambiado"] += _registro(cur, f, sid)
                sobran = existentes[1:]
            else:
                c["registro_cambiado"] += _registro(cur, f, None)
                sobran = existentes
                c["lindes_retiradas"] += len(existentes)
                if f.clave not in registro and not existentes:
                    c["solo_registro"] += 1
            if sobran:
                cur.execute("DELETE FROM hist.territory_shape WHERE id = ANY(%s::uuid[])",
                            (sobran,))
                cambios += cur.rowcount
            c["filas"] += 1
        # Claves que ya no estan en el catalogo: su linde se retira y el registro se queda.
        en_csv = {f.clave for f in filas}
        for clave, sid in sorted(registro.items()):
            if clave in en_csv or sid is None:
                continue
            cur.execute("""UPDATE hist.linde_editorial SET ohm_estado = 'retirada',
                                  shape_id = NULL, actualizado_en = now(),
                                  ohm_motivo = coalesce(ohm_motivo, 'fuera del catalogo')
                            WHERE clave = %s""", (clave,))
            c["registro_cambiado"] += cur.rowcount
            fuera = shapes.pop(PREFIJO + clave, [])
            cur.execute("DELETE FROM hist.territory_shape WHERE id = ANY(%s::uuid[])", (fuera,))
            c["lindes_retiradas"] += cur.rowcount
            cambios += cur.rowcount
        # Lindes editoriales que no son de ninguna fila (ni del catalogo ni del registro).
        huerfanas = [sid for lst in shapes.values() for sid in lst]
        if huerfanas:
            cur.execute("DELETE FROM hist.territory_shape WHERE id = ANY(%s::uuid[])",
                        (huerfanas,))
        cambios += len(huerfanas)
        c["lindes_huerfanas_borradas"] = len(huerfanas)
        if cambios:
            progreso("→ geo.sincronizar_hist_polity() …")
            cur.execute("SELECT * FROM geo.sincronizar_hist_polity()")
            cols = [d.name for d in cur.description]
            for k, v in zip(cols, cur.fetchone(), strict=True):
                c[f"geo_{k}"] = int(v or 0)
            _anota_cambio(cur, c)
        est = estado_editorial(cur)
        c["editoriales_redundantes"] = len(est.redundantes)
        c["editoriales_tapan_parcial"] = len(est.parciales)
        if dry_run:
            conn.rollback()
        elif commit:
            conn.commit()
    return c, est


def _anota_cambio(cur, c: Counter) -> None:
    """Una fila en `geo.entidad_cambio` si el espejo cambio: la web invalida su cache."""
    cambios = {k: c[k] for k in ("geo_fronteras_escritas", "geo_fronteras_borradas",
                                 "geo_entidades_nuevas", "geo_entidades_borradas") if c[k]}
    if not cambios:
        return
    cur.execute("SELECT to_regclass('geo.entidad_cambio')")
    if cur.fetchone()[0] is None:
        return
    cur.execute("""INSERT INTO geo.entidad_cambio (operacion, params, resultado)
                   VALUES ('hist-lindes-load', '{}'::jsonb, %s::jsonb)""", (json.dumps(cambios),))
