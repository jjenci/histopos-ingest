"""Índice de procedencia de las elecciones del mundo (migración 119).

`elections.jurisdiccion_fuente` guarda, por jurisdicción, enlaces a las fuentes
primarias de sus resultados (autoridades electorales, oficinas de estadística,
archivos académicos, ficheros de fronteras) en cuatro categorías. El índice que
el proyecto usa como referencia es el que Poliwave publica en
https://www.poliwave.com/about/sources (68 jurisdicciones, 1.552 enlaces). Es
una compilación de un tercero con «all rights reserved»: **este repositorio no
la redistribuye**. Quien quiera cargarla deja su propia copia en
`catalogs/elecciones_fuentes_indice.csv` (ignorada por git) respetando las
condiciones de su autor; el formato está en `COLUMNAS` y hay un ejemplo
sintético en `tests/fixtures/elecciones_indice/`.

Las columnas del CSV son las del índice original (en inglés); aquí se traducen a
las de `elections.jurisdiccion_fuente`. Dos cruces se hacen al cargar:

  · `MAPA_JUR`: la clave del índice de cada jurisdicción que modelamos → nuestro
    `elections.jurisdiccion.id`.
  · `ADOPTADAS`: los enlaces que SÍ hemos adoptado como fuente propia (prefijo de
    URL → `raw.raw_sources.source_id`), para que el índice diga "este dato ya lo
    traemos de aquí".
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import psycopg

from .load import _copiar_a_temporal

#: Fuente (raw_sources) que acredita el índice como tal. La siembra la 119.
INDICE_SOURCE_ID = "poliwave_sources_index"

COLUMNAS = ("jur", "name", "n_elections", "years", "system", "category",
            "url", "domain", "cited_by", "link_years", "label")

CATEGORIAS = ("Results & vote data", "Constituency / district",
              "Boundaries / shapefiles", "Cross-checks & misc")

#: Clave del índice → elections.jurisdiccion.id (117).
MAPA_JUR = {
    "ES-GEN": "ES-CD",
    "DE-FED": "DE-BT",
    "FR-GEN": "FR-AN",
    "IT-GEN": "IT-CD",
    "PT-GEN": "PT-AR",
    "CZ-GEN": "CZ-PS",
}

#: Prefijo de URL → source_id de la fuente que adoptamos. El orden importa: el
#: primero que casa gana, así que los prefijos más largos van antes.
ADOPTADAS: tuple[tuple[str, str], ...] = (
    ("https://www.bundeswahlleiterin.de/bundestagswahlen/2025/wahlkreiseinteilung/",
     "bundeswahlleiterin_wahlkreise_geometrie"),
    ("https://www.bundeswahlleiterin.de/dam/jcr/", "bundeswahlleiterin_kerg"),
    ("https://www.bundeswahlleiterin.de/bundestagswahlen/", "bundeswahlleiterin_kerg"),
    ("https://www.bundeswahlleiterin.de", "bundeswahlleiterin_kerg"),
    ("https://raw.githubusercontent.com/centraldedados/", "centraldedados_legislativas_1975_2011"),
    ("https://github.com/centraldedados/", "centraldedados_legislativas_1975_2011"),
    ("https://www.eleicoes.mai.gov.pt/", "sgmai_eleicoes_legislativas"),
    ("https://elezionistorico.interno.gov.it/", "interno_eligendo_camera"),
    ("https://www.istat.it/", "istat_collegi_elettorali"),
    ("https://www.data.gouv.fr/", "datagouv_legislatives_resultats"),
    ("https://www.volby.cz/", "csu_volby_ps"),
    ("https://volby.gov.cz/", "csu_volby_ps"),
    ("https://infoelectoral.interior.gob.es/", "mir_infoelectoral_resultados"),
)


@dataclass(frozen=True)
class FuenteIndice:
    jurisdiccion_codigo: str
    jurisdiccion_nombre: str
    n_elecciones: int | None
    anios: str
    sistema: str
    categoria: str
    url: str
    dominio: str
    citado_por: int | None
    anios_enlace: str
    etiqueta: str

    @property
    def jurisdiccion_id(self) -> str | None:
        return MAPA_JUR.get(self.jurisdiccion_codigo)

    @property
    def source_id(self) -> str | None:
        return source_id_adoptado(self.url)


def source_id_adoptado(url: str) -> str | None:
    for prefijo, source_id in ADOPTADAS:
        if url.startswith(prefijo):
            return source_id
    return None


def ruta_indice() -> Path:
    return Path(__file__).resolve().parents[1] / "catalogs" / "elecciones_fuentes_indice.csv"


def _entero(s: str) -> int | None:
    s = (s or "").strip()
    return int(s) if s.isdigit() else None


def load_indice(path: Path | None = None) -> list[FuenteIndice]:
    """Lee el CSV y valida lo mínimo: cabecera, URL http(s), categoría conocida y
    que ningún enlace apunte a poliwave.com (el índice referencia fuentes primarias,
    no se referencia a sí mismo). Deduplica por (jurisdicción, categoría, url): un
    mismo enlace puede ser resultado Y contraste de la misma jurisdicción."""
    path = path or ruta_indice()
    if not path.exists():
        raise FileNotFoundError(
            f"{path}: el índice de procedencia no se distribuye con el repositorio "
            "(compilación de un tercero); ver docs/ingesta-elecciones.md"
        )
    filas: list[FuenteIndice] = []
    vistas: set[tuple[str, str, str]] = set()
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != COLUMNAS:
            raise ValueError(f"{path}: cabecera esperada {list(COLUMNAS)}, hay {reader.fieldnames}")
        for n, fila in enumerate(reader, start=2):
            url = fila["url"].strip()
            if not url.lower().startswith(("http://", "https://")):
                raise ValueError(f"{path}:{n}: url no http(s): {url!r}")
            if "poliwave.com" in url.lower():
                raise ValueError(f"{path}:{n}: el índice no puede apuntar a poliwave.com")
            if fila["category"] not in CATEGORIAS:
                raise ValueError(f"{path}:{n}: categoría desconocida {fila['category']!r}")
            clave = (fila["jur"].strip(), fila["category"], url)
            if clave in vistas:
                continue
            vistas.add(clave)
            filas.append(FuenteIndice(
                jurisdiccion_codigo=fila["jur"].strip(),
                jurisdiccion_nombre=fila["name"].strip(),
                n_elecciones=_entero(fila["n_elections"]),
                anios=fila["years"].strip(),
                sistema=fila["system"].strip(),
                categoria=fila["category"],
                url=url,
                dominio=fila["domain"].strip(),
                citado_por=_entero(fila["cited_by"]),
                anios_enlace=fila["link_years"].strip(),
                etiqueta=fila["label"].strip(),
            ))
    return filas


def upsert_indice(conn: psycopg.Connection, filas: Iterable[FuenteIndice]) -> int:
    """Vuelca el índice en `elections.jurisdiccion_fuente` (COPY a temporal + upsert
    por (jurisdiccion_codigo, categoria, url)). Las fuentes adoptadas que aún no estén
    en `raw.raw_sources` se dejan a NULL en vez de romper la FK: `catalog-load` va antes."""
    filas = list(filas)
    with conn.cursor() as cur:
        _copiar_a_temporal(
            cur, "tmp_jurisdiccion_fuente",
            "ord integer, jurisdiccion_codigo text, jurisdiccion_nombre text, "
            "n_elecciones smallint, anios text, sistema text, categoria text, url text, "
            "dominio text, citado_por smallint, anios_enlace text, etiqueta text, "
            "source_id text, jurisdiccion_id text",
            ((i, f.jurisdiccion_codigo, f.jurisdiccion_nombre, f.n_elecciones, f.anios,
              f.sistema, f.categoria, f.url, f.dominio, f.citado_por, f.anios_enlace,
              f.etiqueta, f.source_id, f.jurisdiccion_id)
             for i, f in enumerate(filas)),
        )
        cur.execute(
            """
            INSERT INTO elections.jurisdiccion_fuente AS jf
                (jurisdiccion_codigo, jurisdiccion_nombre, n_elecciones, anios, sistema, categoria,
                 url, dominio, citado_por, anios_enlace, etiqueta, source_id, indice_source_id,
                 jurisdiccion_id)
            SELECT t.jurisdiccion_codigo, t.jurisdiccion_nombre, t.n_elecciones, t.anios,
                   t.sistema, t.categoria, t.url, t.dominio, t.citado_por, t.anios_enlace,
                   t.etiqueta,
                   CASE WHEN EXISTS (SELECT 1 FROM raw.raw_sources s
                                      WHERE s.source_id = t.source_id)
                        THEN t.source_id END,
                   %s,
                   CASE WHEN EXISTS (SELECT 1 FROM elections.jurisdiccion j
                                      WHERE j.id = t.jurisdiccion_id)
                        THEN t.jurisdiccion_id END
              FROM tmp_jurisdiccion_fuente t
             ORDER BY t.ord
            ON CONFLICT (jurisdiccion_codigo, categoria, url) DO UPDATE
               SET jurisdiccion_nombre = EXCLUDED.jurisdiccion_nombre,
                   n_elecciones = EXCLUDED.n_elecciones,
                   anios = EXCLUDED.anios,
                   sistema = EXCLUDED.sistema,
                   dominio = EXCLUDED.dominio,
                   citado_por = EXCLUDED.citado_por,
                   anios_enlace = EXCLUDED.anios_enlace,
                   etiqueta = EXCLUDED.etiqueta,
                   source_id = COALESCE(EXCLUDED.source_id, jf.source_id),
                   jurisdiccion_id = COALESCE(EXCLUDED.jurisdiccion_id, jf.jurisdiccion_id)
            """,
            (INDICE_SOURCE_ID,),
        )
        return cur.rowcount


def resumen(filas: Iterable[FuenteIndice]) -> dict[str, int]:
    filas = list(filas)
    return {
        "enlaces": len(filas),
        "jurisdicciones": len({f.jurisdiccion_codigo for f in filas}),
        "adoptados": sum(1 for f in filas if f.source_id),
        "modeladas": len({f.jurisdiccion_codigo for f in filas if f.jurisdiccion_id}),
    }
