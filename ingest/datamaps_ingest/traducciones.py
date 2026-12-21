"""Traducciones de los textos del catálogo de la BD (migración 159, `meta.traduccion`).

El español sigue siendo la fuente: vive en cada tabla (`indicadores.indicador`,
`geo.nivel`…) y aquí no se toca. Las traducciones viven en `catalogs/traducciones_en.csv`,
que es el dueño de `meta.traduccion`: `traduccion-load` lo vuelca con un upsert.

Cada fila dice qué texto traduce con tres piezas (`ambito`, `clave`, `campo`) y a qué
español corresponde con `hash_origen`, el md5 de ese español al traducirlo:

  · falta     hay un valor en español y ninguna fila;
  · obsoleta  hay fila, pero `md5(español) <> hash_origen`: alguien cambió el español.

Una ingesta puede traer unidades nuevas y `/admin` puede renombrar cualquier cosa, y nada
de eso falla: la web caería al español sin avisar. `traduccion-cobertura` es como nos
enteramos. Las claves de `unidad`, `metadato`, `nivel_local` y `region` son el propio texto, así
que no pueden quedar obsoletas: si cambia, sale como falta la nueva y como huérfana la vieja.

`ORIGENES` es la definición única de qué se traduce: de ahí lee la cobertura, y lo que no
esté ahí no se admite en el CSV. No se traducen nombres de partidos, de fuentes ni de
territorios (salvo las zonas del mundo que `world.*` no traduce, como el Mundo: ámbito
`region`), ni contenido de usuario. Las cartografías (`geo.cartografia`) sí tienen fila: su
nombre puede llevar palabras que se traducen («IGN (España)», «ONU M49»), y los nombres propios
llevan la suya con el mismo texto, para que una cartografía nueva salga como falta.
"""

from __future__ import annotations

import csv
import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import psycopg

CSV_TRADUCCIONES = Path(__file__).resolve().parent.parent / "catalogs" / "traducciones_en.csv"
COLUMNAS = ("ambito", "clave", "campo", "hash_origen", "texto")

#: Idiomas que admite el CHECK de la 159. El español no está: es el origen.
IDIOMAS = ("en",)


def _sql_columnas(clave: str, desde: str, *campos: str) -> str:
    """SELECT (clave, campo, texto) de una tabla aliada `t`, una fila por columna rellena."""
    valores = ", ".join(f"('{c}', t.{c})" for c in campos)
    return (f"SELECT {clave}, c.campo, c.texto FROM {desde} "
            f"CROSS JOIN LATERAL (VALUES {valores}) AS c(campo, texto) "
            "WHERE c.texto IS NOT NULL AND btrim(c.texto) <> ''")


#: ambito → (campos, SQL que devuelve clave, campo y texto en español).
ORIGENES: dict[str, tuple[tuple[str, ...], str]] = {
    "indicador": (
        ("nombre", "descripcion"),
        _sql_columnas("t.codigo", "indicadores.indicador t", "nombre", "descripcion"),
    ),
    # Los atajos del selector (163). Su español es de `catalogs/expresiones_destacadas.csv`.
    "expresion_destacada": (
        ("rotulo", "ayuda"),
        _sql_columnas("t.id", "indicadores.expresion_destacada t", "rotulo", "ayuda"),
    ),
    # Sin código propio: la clave es la cadena exacta, y `€` y `euros` son dos filas.
    "unidad": (
        ("etiqueta",),
        "SELECT DISTINCT u, 'etiqueta', u FROM ("
        "SELECT unidad_defecto AS u FROM indicadores.indicador "
        "UNION SELECT unidad FROM indicadores.fuente_serie) x "
        "WHERE u IS NOT NULL AND btrim(u) <> ''",
    ),
    "dimension": (
        ("nombre", "ausencia_abrev", "descripcion", "ausencia"),
        _sql_columnas("t.clave", "indicadores.dimension t",
                      "nombre", "ausencia_abrev", "descripcion", "ausencia"),
    ),
    "dimension_valor": (
        ("nombre", "abrev", "descripcion"),
        _sql_columnas("t.dimension || '/' || t.valor", "indicadores.dimension_valor t",
                      "nombre", "abrev", "descripcion"),
    ),
    # Lo que rotula las variantes del selector. La misma cadena puede ser clave y valor
    # de varias claves (`Total`): una sola fila, porque se traduce igual.
    "metadato": (
        ("etiqueta",),
        "SELECT DISTINCT s, 'etiqueta', s FROM indicadores.catalogo_variante cv "
        "CROSS JOIN LATERAL jsonb_each_text(cv.metadata) AS e(k, v) "
        "CROSS JOIN LATERAL (VALUES (e.k), (e.v)) AS x(s) "
        "WHERE s IS NOT NULL AND btrim(s) <> ''",
    ),
    "nivel": (
        ("label_sing", "label_plur"),
        _sql_columnas("t.key", "geo.nivel t", "label_sing", "label_plur"),
    ),
    # Las etiquetas del catálogo de niveles por ámbito y cartografía (169): las que fija
    # `niveles_locales.csv` (y las genéricas de España de la 081), `fuente_id = ''`. Las que
    # vienen de una fuente (level_name de gbOpen: «Region», «Länder») no se traducen. La clave
    # es el texto: «Provincia» se traduce igual en todos los países.
    "nivel_local": (
        ("etiqueta",),
        "SELECT DISTINCT x, 'etiqueta', x FROM geo.nivel_local n "
        "CROSS JOIN LATERAL (VALUES (n.label_sing), (n.label_plur)) AS v(x) "
        "WHERE n.fuente_id = '' AND x IS NOT NULL AND btrim(x) <> ''",
    ),
    # Las zonas del mundo (esquema `un_m49`: el Mundo, regiones, subregiones) cuyo nombre no
    # traduce ya `world.subregion` (`name_en`, `region_en`): la web lee las dos cosas en el mismo
    # ámbito `region`, por el nombre en español (`nombreDeZona`). Hoy solo queda el Mundo.
    "region": (
        ("nombre",),
        "SELECT DISTINCT e.nombre, 'nombre', e.nombre FROM geo.entidad e "
        "JOIN geo.entidad_codigo k ON k.entidad_id = e.id AND k.esquema = 'un_m49' "
        "WHERE btrim(e.nombre) <> '' AND NOT EXISTS (SELECT 1 FROM world.subregion s "
        "WHERE e.nombre IN (s.name_es, s.region_es))",
    ),
    # El catálogo de cartografías (167): lo que nombra las fuentes en /admin/territorios.
    "cartografia": (("nombre",), _sql_columnas("t.id", "geo.cartografia t", "nombre")),
    # Las clases de asentamiento (188): lo que rotula la ficha de un punto.
    "clase_asentamiento": (
        ("etiqueta",),
        _sql_columnas("t.clave", "geo.clase_asentamiento t", "etiqueta"),
    ),
    "hist_vocab": (
        ("label", "label_inversa", "descripcion"),
        _sql_columnas("t.kind || '/' || t.key", "hist.vocab t",
                      "label", "label_inversa", "descripcion"),
    ),
    "meta_objeto": (
        ("label_sing", "label_plur", "descripcion"),
        _sql_columnas("t.clave", "meta.objeto t", "label_sing", "label_plur", "descripcion"),
    ),
    "meta_faceta": (
        ("label", "descripcion"),
        _sql_columnas("o.clave || '/' || t.clave",
                      "meta.faceta t JOIN meta.objeto o ON o.id = t.objeto_id",
                      "label", "descripcion"),
    ),
    "meta_tipo_relacion": (
        ("label", "label_inversa", "descripcion"),
        _sql_columnas("t.clave", "meta.tipo_relacion t", "label", "label_inversa", "descripcion"),
    ),
    "eleccion": (
        ("denominacion",),
        _sql_columnas("t.id", "elections.eleccion t", "denominacion")
        + " AND t.deleted_at IS NULL",
    ),
    "bloque": (("label",), _sql_columnas("t.id", "elections.bloque t", "label")),
    # El vocabulario electoral (181). Solo las jurisdicciones con rótulo propio (las demás enseñan
    # `nombre_camara`, que no se traduce); los nombres de método que son apellidos llevan fila con
    # el mismo texto, para que uno nuevo salga como falta.
    "jurisdiccion": (("rotulo_camara",),
                     _sql_columnas("t.id", "elections.jurisdiccion t", "rotulo_camara")),
    "jurisdiccion_tier": (("rotulo",),
                          _sql_columnas("t.jurisdiccion_id || '/' || t.tier",
                                        "elections.jurisdiccion_tier t", "rotulo")),
    "vocabulario": (("rotulo",),
                    _sql_columnas("t.tipo || '/' || t.clave", "elections.vocabulario t", "rotulo")),
    "dataset": (
        ("nombre", "descripcion"),
        _sql_columnas("t.codigo", "indicadores.dataset t", "nombre", "descripcion"),
    ),
    "licencia": (("license",), _sql_columnas("t.source_id", "raw.raw_sources t", "license")),
    # Solo los activos: `listarComandos` de la web es el único sitio que los enseña y los
    # filtra. `categoria` no está: la web la lee, pero no la pinta.
    "comando": (
        ("label", "descripcion"),
        _sql_columnas("t.clave", "ops.comando t", "label", "descripcion") + " AND t.activo",
    ),
    # Del JSON `params` solo `ayuda` es texto: `nombre` se pinta como código, y `opciones` y
    # `default` son valores que el worker compara.
    "comando_param": (
        ("ayuda",),
        "SELECT c.clave || '/' || (p->>'nombre'), 'ayuda', p->>'ayuda' FROM ops.comando c "
        "CROSS JOIN LATERAL jsonb_array_elements(c.params) AS p "
        "WHERE c.activo AND btrim(COALESCE(p->>'ayuda', '')) <> ''",
    ),
    # Con los inactivos: `CamposAdmin` los lista atenuados, con su rótulo. `meta-sync` da de
    # alta campos nuevos con el rótulo que saca de la columna: salen aquí como falta.
    "meta_campo": (
        ("label", "ayuda"),
        _sql_columnas("o.clave || '/' || t.clave",
                      "meta.campo t JOIN meta.objeto o ON o.id = t.objeto_id",
                      "label", "ayuda"),
    ),
    # Sin los inactivos: las opciones solo salen en el formulario, que los filtra. El `valor`
    # puede llevar `/`; los dos primeros trozos de la clave, no.
    "meta_campo_opcion": (
        ("label",),
        "SELECT o.clave || '/' || c.clave || '/' || (v->>'valor'), 'label', v->>'label' "
        "FROM meta.campo c JOIN meta.objeto o ON o.id = c.objeto_id "
        "CROSS JOIN LATERAL jsonb_array_elements(CASE "
        "WHEN jsonb_typeof(c.opciones->'valores') = 'array' THEN c.opciones->'valores' "
        "ELSE '[]'::jsonb END) AS v "
        "WHERE c.activo AND btrim(COALESCE(v->>'label', '')) <> ''",
    ),
}

#: Ámbitos cuya clave es el propio texto en español: su `hash_origen` es el md5 de la clave.
CLAVE_ES_EL_TEXTO = frozenset({"unidad", "metadato", "nivel_local", "region"})

#: Datasets cuyo `nombre` es un nombre propio y se queda como está. Un dataset nuevo que no
#: esté aquí sale como falta: o se traduce su nombre, o se añade a esta lista.
DATASET_NOMBRE_PROPIO = frozenset({
    "bea_regional", "bis_data_portal", "bls_timeseries", "cdc_nchs_marriage_divorce",
    "census_poverty", "ec_weekly_oil_bulletin", "ecb_data_portal", "eia_opendata",
    "ember_electricity", "ggdc_mpd", "gmsd", "imf_ara", "imf_cpi", "imf_er", "imf_fas",
    "imf_fm", "imf_fpp", "imf_gdd", "imf_gfs_cofog", "imf_weo", "oecd_data_explorer",
    "ti_cpi", "ucdp", "un_wpp", "undesa_migrant_stock", "vdem", "wb_wdi", "wipo_gii", "wmeat",
})


class CatalogoTraduccionError(ValueError):
    """El CSV de traducciones no se puede cargar."""


class SinMigracionError(RuntimeError):
    """Falta la migración 159 (`meta.traduccion`)."""


@dataclass(frozen=True)
class Traduccion:
    ambito: str
    clave: str
    campo: str
    hash_origen: str
    texto: str


def hash_origen(texto: str) -> str:
    """Lo mismo que `md5(texto)` en Postgres sobre una BD en UTF-8."""
    return hashlib.md5(texto.encode("utf-8"), usedforsecurity=False).hexdigest()


def se_traduce(ambito: str, clave: str, campo: str) -> bool:
    return not (ambito == "dataset" and campo == "nombre" and clave in DATASET_NOMBRE_PROPIO)


def validar_fila(t: Traduccion) -> list[str]:
    """Errores de una fila del CSV. Las claves no se recortan: son cadenas exactas."""
    donde = f"{t.ambito}|{t.clave}|{t.campo}"
    errores = []
    if t.ambito not in ORIGENES:
        return [f"{donde}: ámbito desconocido"]
    if t.campo not in ORIGENES[t.ambito][0]:
        errores.append(f"{donde}: campo desconocido en {t.ambito}")
    if not t.clave:
        errores.append(f"{donde}: clave vacía")
    if not t.texto.strip():
        errores.append(f"{donde}: texto vacío")
    if not re.fullmatch(r"[0-9a-f]{32}", t.hash_origen):
        errores.append(f"{donde}: hash_origen no es un md5")
    elif t.ambito in CLAVE_ES_EL_TEXTO and t.hash_origen != hash_origen(t.clave):
        # Su clave ES el texto en español: un hash distinto solo puede ser un error.
        errores.append(f"{donde}: hash_origen no es el md5 de la clave")
    if not se_traduce(t.ambito, t.clave, t.campo):
        errores.append(f"{donde}: está en DATASET_NOMBRE_PROPIO y a la vez traducido")
    return errores


def load_traducciones(path: Path | None = None) -> list[Traduccion]:
    with (path or CSV_TRADUCCIONES).open(newline="", encoding="utf-8") as fh:
        lector = csv.DictReader(fh)
        if tuple(lector.fieldnames or ()) != COLUMNAS:
            raise CatalogoTraduccionError(
                f"cabecera {lector.fieldnames}, se esperaba {list(COLUMNAS)}")
        filas = [Traduccion(*(r[c] if r[c] is not None else "" for c in COLUMNAS)) for r in lector]
    errores = [e for t in filas for e in validar_fila(t)]
    vistas: set[tuple[str, str, str]] = set()
    for t in filas:
        pk = (t.ambito, t.clave, t.campo)
        if pk in vistas:
            errores.append(f"{t.ambito}|{t.clave}|{t.campo}: fila duplicada")
        vistas.add(pk)
    if errores:
        resto = f" … y {len(errores) - 20} más" if len(errores) > 20 else ""
        raise CatalogoTraduccionError("; ".join(errores[:20]) + resto)
    return filas


def _exige_migracion(cur: psycopg.Cursor) -> None:
    cur.execute("SELECT to_regclass('meta.traduccion')")
    if cur.fetchone()[0] is None:
        raise SinMigracionError("falta la migración 159_traduccion_catalogo: aplícala antes")


def cargar(conn: psycopg.Connection, filas: Iterable[Traduccion],
           idioma: str = "en") -> dict[str, int]:
    """Upsert por PK. Una fila que no cambia no se escribe ni mueve `actualizado`.

    No borra: una fila de más no hace daño a la web y la cobertura la cuenta como huérfana.
    La transacción es de quien llama.
    """
    cuenta = {"nuevas": 0, "cambiadas": 0, "iguales": 0}
    with conn.cursor() as cur:
        _exige_migracion(cur)
        for t in filas:
            cur.execute(
                """
                INSERT INTO meta.traduccion AS d (ambito, clave, campo, idioma, texto, hash_origen)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (ambito, clave, campo, idioma) DO UPDATE
                   SET texto = EXCLUDED.texto,
                       hash_origen = EXCLUDED.hash_origen,
                       actualizado = now()
                 WHERE (d.texto, d.hash_origen)
                       IS DISTINCT FROM (EXCLUDED.texto, EXCLUDED.hash_origen)
                RETURNING xmax = 0
                """,
                (t.ambito, t.clave, t.campo, idioma, t.texto, t.hash_origen),
            )
            fila = cur.fetchone()
            if fila is None:
                cuenta["iguales"] += 1
            elif fila[0]:
                cuenta["nuevas"] += 1
            else:
                cuenta["cambiadas"] += 1
    return cuenta


# ── Cobertura ───────────────────────────────────────────────────────────────────


@dataclass
class CoberturaAmbito:
    """(clave, campo, español) en `faltan` y `obsoletas`; (clave, campo) en `huerfanas`."""

    total: int = 0
    al_dia: int = 0
    faltan: list[tuple[str, str, str]] = field(default_factory=list)
    obsoletas: list[tuple[str, str, str]] = field(default_factory=list)
    huerfanas: list[tuple[str, str]] = field(default_factory=list)


def comparar(
    origen: Iterable[tuple[str, str, str, str]],
    traducidas: Iterable[tuple[str, str, str, str]],
) -> dict[str, CoberturaAmbito]:
    """Cruza (ambito, clave, campo, español) con (ambito, clave, campo, hash_origen)."""
    hashes = {(a, c, k): h for a, c, k, h in traducidas}
    informe: dict[str, CoberturaAmbito] = {a: CoberturaAmbito() for a in ORIGENES}
    vistas: set[tuple[str, str, str]] = set()
    for ambito, clave, campo, espanol in origen:
        if not se_traduce(ambito, clave, campo):
            continue
        pk = (ambito, clave, campo)
        vistas.add(pk)
        c = informe.setdefault(ambito, CoberturaAmbito())
        c.total += 1
        h = hashes.get(pk)
        if h is None:
            c.faltan.append((clave, campo, espanol))
        elif h != hash_origen(espanol):
            c.obsoletas.append((clave, campo, espanol))
        else:
            c.al_dia += 1
    for pk in hashes.keys() - vistas:
        informe.setdefault(pk[0], CoberturaAmbito()).huerfanas.append((pk[1], pk[2]))
    for c in informe.values():
        c.faltan.sort()
        c.obsoletas.sort()
        c.huerfanas.sort()
    return informe


def leer_origen(conn: psycopg.Connection) -> list[tuple[str, str, str, str]]:
    """Los textos en español de todos los ámbitos. Solo lee."""
    filas: list[tuple[str, str, str, str]] = []
    with conn.cursor() as cur:
        for ambito, (_campos, sql) in ORIGENES.items():
            cur.execute(sql)
            filas.extend((ambito, c, k, t) for c, k, t in cur.fetchall())
    return filas


def leer_traducidas(conn: psycopg.Connection,
                    idioma: str = "en") -> list[tuple[str, str, str, str]]:
    with conn.cursor() as cur:
        _exige_migracion(cur)
        cur.execute("SELECT ambito, clave, campo, hash_origen FROM meta.traduccion "
                    "WHERE idioma = %s", (idioma,))
        return list(cur.fetchall())


def cobertura(conn: psycopg.Connection, idioma: str = "en") -> dict[str, CoberturaAmbito]:
    return comparar(leer_origen(conn), leer_traducidas(conn, idioma))
