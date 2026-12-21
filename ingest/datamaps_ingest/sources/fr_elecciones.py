"""Fuente data.gouv.fr — Elecciones legislativas francesas (Assemblée nationale).

Francia elige sus 577 diputados en 577 circonscriptions uninominales a doble
vuelta: gana en la primera quien supera el 50 % de los votos expresados y el 25 %
de los inscritos; si no, pasan a la segunda los que superan el 12,5 % de los
inscritos (al menos dos). Cada vuelta es un fichero distinto del Ministère de
l'Intérieur publicado en data.gouv.fr, y el adaptador la vuelca como `vuelta` 1 ó
2 de la misma elección. El découpage de 2010 (vigente desde 2012) no ha cambiado
entre 2017, 2022 y 2024, así que las tres elecciones comparten el esquema
`fr_circo_2012` y una circonscription es la MISMA entidad en las tres.

Módulo puro: descarga y parseo, sin Postgres. Cumple `elecciones_base.FuenteElecciones`.

── La descarga ──────────────────────────────────────────────────────────────

Las URL de los ficheros llevan un hash de fecha (`/20240701-162301/…`) que cambia
si el ministerio resube el recurso. No se graban: se resuelven en cada ejecución
por la API de data.gouv (`/api/1/datasets/<slug>/`), cuyos slugs sí son estables,
eligiendo el recurso por formato y título (`RECURSOS`). Lo bajado se cachea en
`<cache_dir>/elecciones_fr/legislatives_<año>_t<vuelta>.<ext>`.

Medido el 2026-10-07 (licencias según la API: 2024 T2 y contornos `lov2`, 2017
`fr-lo`, 2024 T1 y 2022 `notspecified`, aunque la página los declara Licence Ouverte):

    2024 T1  lg2024-resultats-circonscriptions-une-ligne-par-circo2.csv  (CSV ancho)
    2024 T2  resultats-definitifs-par-circonscription.csv                 (CSV ancho)
    2022 T1  resultats-par-niveau-cirlg-t1-france-entiere.txt             (';' ancho)
    2022 T2  resultats-par-niveau-cirlg-t2-france-entiere.txt             (';' ancho)
    2017 T1  Leg_2017_Resultats_T1_c.xlsx   hoja «Circo. leg. T1»         (xlsx ancho)
    2017 T2  Leg_2017_Resultats_T2_c.xlsx   hoja «Circo. leg. T2»         (xlsx ancho)
    contornos  circonscriptions-legislatives-p10.geojson  (559 polígonos, WGS84)

Todos son «anchos»: una fila por circonscription y los candidatos en bloques de
columnas repetidos. El adaptador los despivota y SUMA los votos por nuance
(etiqueta política que asigna el ministerio: RN, ENS, UG, LR, DVG…), que es el
«partido» de esta jurisdicción. Dos candidatos con la misma nuance en la misma
circo (frecuente: 4 REG en Corse-du-Sud) son una sola fila.

── Las trampas, todas silenciosas ───────────────────────────────────────────

1. **El CSV de 2024 T1 está en cp850 (la página de códigos de MS-DOS)**, no en
   UTF-8 ni cp1252: `1ère` es `31 8A 72 65`. En utf-8 peta; en latin-1 no peta y
   deja «1\\x8are». Se prueba utf-8-sig (por si lo resuben bien) y después cp850.
   El de 2024 T2 sí es UTF-8 (con BOM) y va con `;`; los de 2022 son cp1252.
2. **Cada año escribe el código de circonscription de una forma distinta.**
   2024: una sola columna `CodCirElec` = departamento + 2 dígitos (`0101`, `2A01`,
   `97101`, `ZX01`, `ZZ01`); 2022: departamento (`01`, `2A`, `ZA`…) y número
   (`01`) en columnas separadas; 2017: lo mismo pero el xlsx trae los numéricos
   como ENTEROS (`1`, no `01`). Y ultramar cambia de letras a INSEE: 2017 y 2022
   usan `ZA`…`ZW` (Guadeloupe = `ZA`), 2024 usa `971`…`988`. `codigo_circo`
   lo normaliza todo a la forma de 2024, que es la que usa el modelo:
   `{dept}{nn}` con dept de 2 cifras (o `2A`/`2B`), 3 cifras INSEE para ultramar,
   y las letras del ministerio solo donde ni él las traduce: `ZX` (la circo única
   de Saint-Barthélemy y Saint-Martin, dos códigos INSEE 977/978) y `ZZ`
   (Français établis hors de France).
3. **«Elegido» se escribe de tres maneras:** `OUI` (2024 T1, junto a `NON` y
   `QUALIF T2`), `élu` (2024 T2) y `Elu` (2017 y 2022, columna «Sièges»). Se
   compara en minúsculas y sin acentos. En la primera vuelta hay electos (76 en
   2024, 5 en 2022, 4 en 2017): el escaño va en la vuelta en que se gana, y la
   suma de escaños de las dos vueltas es 577.
4. **Los bloques de candidato de 2017 y 2022 no llevan número de columna.** La
   cabecera trae UN bloque (`N°Panneau;Sexe;Nom;Prénom;Nuance;Voix;…;Sièges`) y
   las filas tienen 19 + 9·k campos, con k variable (hasta 22 en 2022). Un
   `DictReader` tiraría todo menos el primer candidato: se lee por posición. En
   2024 los bloques sí van numerados (`Candidat_N_*`, `Voix N`), hasta 19 y 4.
5. **El xlsx de 2017 tiene dos filas antes de la cabecera** (un título y una
   vacía) y una hoja por nivel; la de circonscription se busca por nombre
   («Circo. leg. T1»). Los departamentos metropolitanos vienen como enteros.
   Necesita openpyxl, que se importa dentro del parser para que el módulo cargue
   sin él.
6. **El nombre de la circo no es único** («1ère circonscription» aparece 101
   veces) y el CSV de 2024 T1 ni siquiera trae el nombre del departamento. El
   nombre que se guarda es «<Departamento> – <libellé>» con el departamento de
   la tabla estática `DEPARTAMENTOS`, igual en los tres años.
7. **Hay candidatos con 0 votos** (retirados tras el cierre de candidaturas). Se
   agregan igual: una fila con 0 votos y 0 escaños. Y la nuance de 2024 T1 trae
   su nombre (`LibNuaCand`); los demás ficheros solo el código, que se completa
   con `NUANCES`.
8. **El GeoJSON de contornos tiene 559 polígonos, no 577:** faltan Nouvelle-
   Calédonie (2), Polynésie (3), Wallis-et-Futuna (1), Saint-Barthélemy/Saint-
   Martin (1) y las 11 del extranjero. Sus códigos van en letras (`ZA01`), como
   en 2022; se normalizan igual.
9. **Seis polígonos del GeoJSON son inválidos** (0205, 0607, 2905, 5002, 6006,
   ZM02): el anillo se toca a sí mismo en un punto. `make_valid` los parte en
   un MultiPolygon de la misma área; se aplica solo a los inválidos y se tiran
   las partes no poligonales (líneas de grosor cero) que pueda devolver.
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ..net import PoliteSession
from .elecciones_base import (
    Circunscripcion,
    Descarga,
    EleccionMeta,
    Fila,
    Forma,
    Parseado,
    Partido,
    decodificar,
    entero,
    slug_eleccion,
)

SOURCE_ID = "datagouv_legislatives_resultats"
AGENT_NAME = "fr_elecciones"
PARSER_VERSION = "1.0"
JURISDICCION = "FR-AN"
SOURCE_ID_GEOMETRIA = "datagouv_contours_circonscriptions"

#: Esquema de `geo.entidad_codigo` del tier 1: el découpage de 2010, vigente desde
#: las legislativas de 2012 y sin cambios en 2017, 2022 y 2024.
ESQUEMA_CIRC = "fr_circo_2012"
ESCANOS = 577
SUBDIR_CACHE = "elecciones_fr"

API_DATASET = "https://www.data.gouv.fr/api/1/datasets/{slug}/"

#: Fechas de la primera y segunda vuelta.
FECHAS: dict[int, tuple[date, date]] = {
    2017: (date(2017, 6, 11), date(2017, 6, 18)),
    2022: (date(2022, 6, 12), date(2022, 6, 19)),
    2024: (date(2024, 6, 30), date(2024, 7, 7)),
}


@dataclass(frozen=True)
class Recurso:
    """Cómo elegir UN recurso dentro de un dataset de data.gouv: por formato
    (campo `format` de la API, en minúsculas) y por trozos que debe contener su
    título (en minúsculas), excluyendo los que contengan `excluye`."""

    dataset: str
    formato: str
    contiene: tuple[str, ...] = ()
    excluye: tuple[str, ...] = ()
    extension: str = ""

    @property
    def ext(self) -> str:
        return self.extension or self.formato


RECURSOS: dict[tuple[int, int], Recurso] = {
    (2017, 1): Recurso(
        "elections-legislatives-des-11-et-18-juin-2017-resultats-du-1er-tour", "xlsx"
    ),
    (2017, 2): Recurso(
        "elections-legislatives-des-11-et-18-juin-2017-resultats-du-2nd-tour", "xlsx"
    ),
    (2022, 1): Recurso(
        "elections-legislatives-des-12-et-19-juin-2022-resultats-definitifs-du-premier-tour",
        "txt", ("cirlg", "t1"),
    ),
    (2022, 2): Recurso(
        "elections-legislatives-des-12-et-19-juin-2022-resultats-definitifs-du-second-tour",
        "txt", ("cirlg", "t2"),
    ),
    (2024, 1): Recurso(
        "resultats-du-1er-tour-des-elections-legislatives-2024-par-circonscription",
        "csv", ("une ligne par circonscription",), ("par candidat",),
    ),
    (2024, 2): Recurso(
        "elections-legislatives-des-30-juin-et-7-juillet-2024-resultats-definitifs-du-2nd-tour",
        "csv", ("par-circonscription",),
    ),
}

RECURSO_GEOMETRIA = Recurso(
    "contours-geographiques-des-circonscriptions-legislatives", "geojson", ("p10",)
)

CONTENT_TYPES = {
    "csv": "text/csv",
    "txt": "text/plain",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "geojson": "application/geo+json",
}

#: Letras del ministerio para ultramar (2017, 2022 y el GeoJSON) → código INSEE
#: (2024). `ZX` y `ZZ` no están a propósito: se conservan (trampa 2).
DEPT_LETRAS: dict[str, str] = {
    "ZA": "971", "ZB": "972", "ZC": "973", "ZD": "974", "ZS": "975",
    "ZM": "976", "ZN": "988", "ZP": "987", "ZW": "986",
}

#: Nombre del departamento por código normalizado. El CSV de 2024 T1 no lo trae
#: y el resto sí, pero el nombre de la entidad debe ser el mismo los tres años.
DEPARTAMENTOS: dict[str, str] = {
    "01": "Ain", "02": "Aisne", "03": "Allier", "04": "Alpes-de-Haute-Provence",
    "05": "Hautes-Alpes", "06": "Alpes-Maritimes", "07": "Ardèche", "08": "Ardennes",
    "09": "Ariège", "10": "Aube", "11": "Aude", "12": "Aveyron", "13": "Bouches-du-Rhône",
    "14": "Calvados", "15": "Cantal", "16": "Charente", "17": "Charente-Maritime",
    "18": "Cher", "19": "Corrèze", "2A": "Corse-du-Sud", "2B": "Haute-Corse",
    "21": "Côte-d'Or", "22": "Côtes-d'Armor", "23": "Creuse", "24": "Dordogne", "25": "Doubs",
    "26": "Drôme", "27": "Eure", "28": "Eure-et-Loir", "29": "Finistère", "30": "Gard",
    "31": "Haute-Garonne", "32": "Gers", "33": "Gironde", "34": "Hérault",
    "35": "Ille-et-Vilaine", "36": "Indre", "37": "Indre-et-Loire", "38": "Isère", "39": "Jura",
    "40": "Landes", "41": "Loir-et-Cher", "42": "Loire", "43": "Haute-Loire",
    "44": "Loire-Atlantique", "45": "Loiret", "46": "Lot", "47": "Lot-et-Garonne",
    "48": "Lozère", "49": "Maine-et-Loire", "50": "Manche", "51": "Marne", "52": "Haute-Marne",
    "53": "Mayenne", "54": "Meurthe-et-Moselle", "55": "Meuse", "56": "Morbihan",
    "57": "Moselle", "58": "Nièvre", "59": "Nord", "60": "Oise", "61": "Orne",
    "62": "Pas-de-Calais", "63": "Puy-de-Dôme", "64": "Pyrénées-Atlantiques",
    "65": "Hautes-Pyrénées", "66": "Pyrénées-Orientales", "67": "Bas-Rhin", "68": "Haut-Rhin",
    "69": "Rhône", "70": "Haute-Saône", "71": "Saône-et-Loire", "72": "Sarthe", "73": "Savoie",
    "74": "Haute-Savoie", "75": "Paris", "76": "Seine-Maritime", "77": "Seine-et-Marne",
    "78": "Yvelines", "79": "Deux-Sèvres", "80": "Somme", "81": "Tarn", "82": "Tarn-et-Garonne",
    "83": "Var", "84": "Vaucluse", "85": "Vendée", "86": "Vienne", "87": "Haute-Vienne",
    "88": "Vosges", "89": "Yonne", "90": "Territoire de Belfort", "91": "Essonne",
    "92": "Hauts-de-Seine", "93": "Seine-Saint-Denis", "94": "Val-de-Marne", "95": "Val-d'Oise",
    "971": "Guadeloupe", "972": "Martinique", "973": "Guyane", "974": "La Réunion",
    "975": "Saint-Pierre-et-Miquelon", "976": "Mayotte", "986": "Wallis-et-Futuna",
    "987": "Polynésie française", "988": "Nouvelle-Calédonie",
    "ZX": "Saint-Barthélemy et Saint-Martin", "ZZ": "Français établis hors de France",
}

#: Nuances políticas del ministerio (unión de 2017, 2022 y 2024). El CSV de
#: 2024 T1 trae el nombre (`LibNuaCand`) y prevalece; el resto solo el código.
NUANCES: dict[str, str] = {
    "COM": "Parti communiste français",
    "DIV": "Divers",
    "DLF": "Debout la France",
    "DSV": "Droite souverainiste",
    "DVC": "Divers centre",
    "DVD": "Divers droite",
    "DVG": "Divers gauche",
    "DXD": "Divers extrême droite",
    "DXG": "Divers extrême gauche",
    "ECO": "Ecologistes",
    "ENS": "Ensemble ! (Majorité présidentielle)",
    "EXD": "Extrême droite",
    "EXG": "Extrême gauche",
    "FI": "La France insoumise",
    "FN": "Front national",
    "HOR": "Horizons",
    "LR": "Les Républicains",
    "MDM": "Modem",
    "MODEM": "Modem",
    "NUP": "Nouvelle union populaire écologique et sociale",
    "RDG": "Parti radical de gauche",
    "REC": "Reconquête !",
    "REG": "Régionaliste",
    "REM": "La République en marche",
    "RN": "Rassemblement National",
    "SOC": "Parti socialiste",
    "UDI": "Union des Démocrates et Indépendants",
    "UG": "Union de la gauche",
    "UXD": "Union de l'extrême droite",
    "VEC": "Les Ecologistes",
}


# ── Metadatos ────────────────────────────────────────────────────────────────

def elecciones() -> dict[int, EleccionMeta]:
    return {
        anio: EleccionMeta(
            slug=slug_eleccion("fr", "legislativas", t1),
            jurisdiccion_id=JURISDICCION,
            fecha=t1,
            denominacion=f"Elecciones legislativas {anio} (Assemblée nationale)",
            escanos_totales=ESCANOS,
            source_id=SOURCE_ID,
            esquema_circ=ESQUEMA_CIRC,
            vueltas=2,
            tipo="generales",
            n_circunscripciones=ESCANOS,
            escanos_tier1=ESCANOS,
        )
        for anio, (t1, _t2) in FECHAS.items()
    }


# ── Códigos y nombres ────────────────────────────────────────────────────────

def codigo_circo(dept: str | int, numero: str | int) -> str:
    """Normaliza (departamento, nº de circo) a la forma de 2024: `0101`, `2A01`,
    `97101`, `ZX01`, `ZZ01`. Acepta `1`/`01`, `ZA`/`971`, `1`/`01` (trampa 2)."""
    d = str(dept).strip().upper()
    if d.isdigit():
        d = d.zfill(2)
    d = DEPT_LETRAS.get(d, d)
    n = str(numero).strip()
    if n.isdigit():
        n = n.zfill(2)
    if not re.fullmatch(r"(\d{2}|2A|2B|\d{3}|ZX|ZZ)\d{2}", d + n):
        raise ValueError(f"código de circonscription irreconocible: {dept!r} {numero!r}")
    return d + n


def partir_codigo(codigo: str) -> tuple[str, str]:
    """`'97101'` → `('971', '01')`; `'ZZ01'` → `('ZZ', '01')`. Los dos últimos
    caracteres son siempre el número de circo."""
    c = codigo.strip()
    return c[:-2], c[-2:]


def nombre_circo(codigo: str, libelle: str) -> str:
    dept, _ = partir_codigo(codigo)
    nombre_dept = DEPARTAMENTOS.get(dept, dept)
    return f"{nombre_dept} – {libelle.strip()}"


def _sin_acentos(s: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)
    )


def es_elegido(marca: object) -> bool:
    """`OUI` / `élu` / `Elu` (trampa 3). `NON`, `QUALIF T2`, vacío y None no."""
    if marca is None:
        return False
    return _sin_acentos(str(marca)).strip().lower() in {"oui", "elu"}


def vuelta_de_url(url: str) -> int:
    """Deduce la vuelta del nombre del recurso: `T1_c.xlsx`, `-t1-`, `1er-tour`,
    `premier-tour` → 1; `T2_c`, `-t2-`, `2nd-tour`, `second-tour` → 2."""
    u = url.lower()
    for vuelta, patrones in ((1, ("t1", "1er-tour", "premier-tour")),
                             (2, ("t2", "2nd-tour", "second-tour"))):
        for p in patrones:
            if re.search(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", u):
                return vuelta
    raise ValueError(f"no sé de qué vuelta es {url}")


# ── Resolución de recursos y descarga ────────────────────────────────────────

def resolver_recurso(session: PoliteSession, recurso: Recurso) -> str:
    """Devuelve la URL del recurso que casa con `recurso` en la API de data.gouv.
    Lanza si no hay exactamente uno: el ministerio añade ficheros a los datasets
    y una ambigüedad silenciosa cargaría el fichero equivocado."""
    resp = session.get(API_DATASET.format(slug=recurso.dataset))
    datos = json.loads(resp.content.decode("utf-8"))
    candidatos = []
    for r in datos.get("resources", []):
        titulo = (r.get("title") or "").lower()
        formato = (r.get("format") or "").lower()
        if formato != recurso.formato:
            continue
        if not all(t in titulo for t in recurso.contiene):
            continue
        if any(t in titulo for t in recurso.excluye):
            continue
        candidatos.append(r)
    if len(candidatos) != 1:
        titulos = [r.get("title") for r in datos.get("resources", [])]
        raise ValueError(
            f"{recurso.dataset}: {len(candidatos)} recursos {recurso.formato} casan con "
            f"{recurso.contiene} (excluyendo {recurso.excluye}); hay: {titulos}"
        )
    return candidatos[0]["url"]


def _descargar_recurso(
    session: PoliteSession, recurso: Recurso, cache: Path, nombre: str
) -> Descarga:
    """Baja (o lee de la caché) un recurso. Si el fichero ya está en la caché no se
    vuelve a bajar: los resultados definitivos no cambian. Una descarga de caché
    lleva `http_status=None` y sin cabeceras, que es lo que se sabe de ella."""
    url = resolver_recurso(session, recurso)
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"{nombre}.{recurso.ext}"
    if path.exists():
        return Descarga(
            url=url, content=path.read_bytes(), content_type=CONTENT_TYPES[recurso.ext],
            extension=recurso.ext, http_status=None, headers={},
        )
    resp = session.get(url)
    path.write_bytes(resp.content)
    content_type = resp.headers.get("Content-Type") or CONTENT_TYPES[recurso.ext]
    return Descarga(
        url=url, content=resp.content, content_type=content_type.split(";")[0].strip(),
        extension=recurso.ext, http_status=resp.status, headers=dict(resp.headers),
    )


def descargar(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    """Las dos vueltas de `anio`, en orden [T1, T2]."""
    if anio not in FECHAS:
        raise ValueError(f"no hay legislativas francesas configuradas para {anio}")
    cache = cache_dir / SUBDIR_CACHE
    return [
        _descargar_recurso(session, RECURSOS[(anio, vuelta)], cache,
                           f"legislatives_{anio}_t{vuelta}")
        for vuelta in (1, 2)
    ]


def descargar_geometria(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    """Los contornos no dependen del año (mismo découpage): un solo GeoJSON."""
    return [_descargar_recurso(session, RECURSO_GEOMETRIA, cache_dir / SUBDIR_CACHE,
                               "circonscriptions_legislatives_p10")]


# ── Parseo: cada año a un mismo intermedio ───────────────────────────────────

@dataclass(frozen=True)
class Candidatura:
    nuance: str
    votos: int
    elegido: bool
    nombre_nuance: str | None = None


@dataclass(frozen=True)
class Circo:
    codigo: str        # ya normalizado
    libelle: str       # «1ère circonscription»
    candidaturas: tuple[Candidatura, ...]


def _bloques_posicionales(
    campos: Sequence[object], inicio: int, tam: int
) -> Iterator[Sequence[object]]:
    """Trozos de `tam` campos a partir de `inicio` (trampa 4). El último bloque
    puede venir recortado si el exportador omitió celdas vacías del final (xlsx):
    se rellena con None."""
    for i in range(inicio, len(campos), tam):
        bloque = list(campos[i:i + tam])
        if not any(v not in (None, "") for v in bloque):
            continue
        bloque += [None] * (tam - len(bloque))
        yield bloque


def _candidatura_bloque(bloque: Sequence[object]) -> Candidatura | None:
    """Bloque `N°Panneau;Sexe;Nom;Prénom;Nuance;Voix;%;%;Sièges` (2017 y 2022)."""
    nuance = str(bloque[4] or "").strip()
    votos = entero(bloque[5])  # type: ignore[arg-type]
    if not nuance and votos is None:
        return None
    if not nuance:
        raise ValueError(f"candidato sin nuance: {bloque!r}")
    return Candidatura(nuance=nuance, votos=votos or 0, elegido=es_elegido(bloque[8]))


def parse_2022(content: bytes) -> list[Circo]:
    """TXT `;` cp1252: 19 columnas fijas (con «Etat saisie») + bloques de 9 sin
    numerar."""
    texto = decodificar(content, ("utf-8-sig", "cp1252", "latin-1"))
    filas = list(csv.reader(io.StringIO(texto), delimiter=";"))
    cabecera = [c.strip().lstrip("﻿") for c in filas[0]]
    inicio = cabecera.index("N°Panneau")
    tam = len(cabecera) - inicio
    if tam != 9:
        raise ValueError(f"esperaba bloques de 9 columnas, la cabecera trae {tam}")
    circos = []
    for f in filas[1:]:
        if not any(v.strip() for v in f):
            continue
        codigo = codigo_circo(f[0], f[2])
        cands = [c for c in map(_candidatura_bloque, _bloques_posicionales(f, inicio, tam)) if c]
        circos.append(Circo(codigo, f[3], tuple(cands)))
    return circos


def parse_2017(content: bytes) -> list[Circo]:
    """XLSX, hoja «Circo. leg. T<n>»: título, fila vacía, cabecera, 18 columnas
    fijas (sin «Etat saisie») + bloques de 9 sin numerar (trampa 5)."""
    import openpyxl  # perezoso: solo 2017 lo necesita

    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    hojas = [n for n in wb.sheetnames if "circo" in n.lower()]
    if len(hojas) != 1:
        raise ValueError(f"esperaba una hoja de circonscriptions, hay {wb.sheetnames}")
    filas = [list(r) for r in wb[hojas[0]].iter_rows(values_only=True)]
    i_cab = next(
        (i for i, r in enumerate(filas)
         if r and str(r[0] or "").strip().lower().startswith("code du d")),
        None,
    )
    if i_cab is None:
        raise ValueError("no encuentro la cabecera «Code du département» en la hoja")
    cabecera = [str(c or "").strip() for c in filas[i_cab]]
    inicio = cabecera.index("N°Panneau")
    tam = cabecera.index("N°Panneau", inicio + 1) - inicio
    if tam != 9:
        raise ValueError(f"esperaba bloques de 9 columnas, la cabecera trae {tam}")
    circos = []
    for f in filas[i_cab + 1:]:
        if not f or f[0] in (None, ""):
            continue
        codigo = codigo_circo(f[0], f[2])
        cands = [c for c in map(_candidatura_bloque, _bloques_posicionales(f, inicio, tam)) if c]
        circos.append(Circo(codigo, str(f[3] or ""), tuple(cands)))
    return circos


def _parse_2024(
    content: bytes, *, sep: str, encodings: tuple[str, ...], col_codigo: str, col_libelle: str,
    patron: dict[str, str],
) -> list[Circo]:
    """CSV ancho con bloques NUMERADOS. `patron` da el nombre de cada columna del
    bloque con `{n}` (`Candidat_{n}_NbVoix`, `Voix {n}`)."""
    texto = decodificar(content, encodings)
    lector = csv.DictReader(io.StringIO(texto), delimiter=sep)
    campos = [(c or "").strip().lstrip("﻿") for c in (lector.fieldnames or [])]
    numeros = []
    n = 1
    while patron["votos"].format(n=n) in campos:
        numeros.append(n)
        n += 1
    if not numeros:
        raise ValueError(f"no encuentro columnas {patron['votos']!r} en {campos[:12]}")
    circos = []
    for fila in lector:
        f = {(k or "").strip().lstrip("﻿"): (v or "").strip() for k, v in fila.items()}
        if not any(f.values()):
            continue
        dept, num = partir_codigo(f[col_codigo])
        cands = []
        for n in numeros:
            nuance = f.get(patron["nuance"].format(n=n), "")
            votos = entero(f.get(patron["votos"].format(n=n)))
            if not nuance and votos is None:
                continue
            if not nuance:
                raise ValueError(f"candidato {n} sin nuance en {f[col_codigo]}")
            lib = f.get(patron["lib"].format(n=n)) if "lib" in patron else None
            cands.append(Candidatura(
                nuance=nuance, votos=votos or 0,
                elegido=es_elegido(f.get(patron["elegido"].format(n=n))),
                nombre_nuance=lib or None,
            ))
        circos.append(Circo(codigo_circo(dept, num), f[col_libelle], tuple(cands)))
    return circos


def parse_2024(content: bytes) -> list[Circo]:
    """Detecta T1 (coma, `CodCirElec`, cp850) o T2 (`;`, UTF-8) por la cabecera."""
    primera = decodificar(content.split(b"\n", 1)[0], ("utf-8-sig", "cp850")).strip()
    if primera.startswith("Departement,"):
        return _parse_2024(
            content, sep=",", encodings=("utf-8-sig", "cp850"),
            col_codigo="CodCirElec", col_libelle="LibCirElec",
            patron={"nuance": "Candidat_{n}_CodNuaCand", "lib": "Candidat_{n}_LibNuaCand",
                    "votos": "Candidat_{n}_NbVoix", "elegido": "Candidat_{n}_Elu"},
        )
    if "Code circonscription législative" in primera:
        return _parse_2024(
            content, sep=";", encodings=("utf-8-sig", "cp1252"),
            col_codigo="Code circonscription législative",
            col_libelle="Libellé circonscription législative",
            patron={"nuance": "Nuance candidat {n}", "votos": "Voix {n}", "elegido": "Elu {n}"},
        )
    raise ValueError(f"cabecera de 2024 irreconocible: {primera[:120]!r}")


PARSERS = {2017: parse_2017, 2022: parse_2022, 2024: parse_2024}


def parse(descargas: Sequence[Descarga], anio: int) -> Parseado:
    """Despivota las dos vueltas y agrega votos (y escaños) por nuance y circo."""
    parser = PARSERS.get(anio)
    if parser is None:
        raise ValueError(f"no hay parser de legislativas francesas para {anio}")
    libelles: dict[str, str] = {}
    partidos: dict[str, str] = {}
    filas: list[Fila] = []
    vueltas_vistas: set[int] = set()
    for d in descargas:
        vuelta = vuelta_de_url(d.url)
        if vuelta in vueltas_vistas:
            raise ValueError(f"dos ficheros para la vuelta {vuelta} de {anio}")
        vueltas_vistas.add(vuelta)
        for circo in parser(d.content):
            # La T1 trae las 577 y es quien da nombre; la T2 solo repite las suyas.
            if vuelta == 1 or circo.codigo not in libelles:
                libelles[circo.codigo] = circo.libelle
            votos: dict[str, int] = defaultdict(int)
            escanos: dict[str, int] = defaultdict(int)
            for c in circo.candidaturas:
                votos[c.nuance] += c.votos
                escanos[c.nuance] += 1 if c.elegido else 0
                if c.nombre_nuance or c.nuance not in partidos:
                    partidos[c.nuance] = (
                        c.nombre_nuance or NUANCES.get(c.nuance) or c.nuance
                    )
            filas.extend(
                Fila(circo.codigo, nuance, votos[nuance], escanos[nuance], vuelta=vuelta)
                for nuance in votos
            )
    circunscripciones = [
        Circunscripcion(codigo=codigo, nombre=nombre_circo(codigo, lib), tier=1, escanos=1)
        for codigo, lib in sorted(libelles.items())
    ]
    return Parseado(
        circunscripciones=circunscripciones,
        partidos=[Partido(sigla, nombre) for sigla, nombre in sorted(partidos.items())],
        filas=filas,
    )


# ── Geometría ────────────────────────────────────────────────────────────────

def parse_geometria(descargas: Sequence[Descarga], anio: int) -> list[Forma]:
    """GeoJSON WGS84 con `codeCirconscription` (`0101`, `ZA01`) y
    `nomCirconscription`. 559 formas: las 18 que faltan se quedan sin geometría
    (trampa 8)."""
    from shapely.geometry import shape

    formas: list[Forma] = []
    for d in descargas:
        datos = json.loads(d.content.decode("utf-8"))
        for feature in datos.get("features", []):
            props = feature.get("properties") or {}
            bruto = props.get("codeCirconscription") or props.get("REF") or props.get("ID")
            if not bruto:
                raise ValueError(f"feature sin código de circonscription: {props!r}")
            codigo = codigo_circo(*partir_codigo(str(bruto)))
            libelle = props.get("nomCirconscription") or props.get("libelle") or codigo
            formas.append(Forma(codigo, nombre_circo(codigo, str(libelle)),
                                _poligono_valido(shape(feature["geometry"]), codigo)))
    return formas


def _poligono_valido(geom, codigo: str):
    """Repara los anillos que se tocan a sí mismos (trampa 9) sin tocar los
    polígonos válidos. Devuelve Polygon o MultiPolygon."""
    from shapely.geometry import MultiPolygon
    from shapely.validation import make_valid

    if geom.is_valid:
        return geom
    reparado = make_valid(geom)
    partes = [p for p in getattr(reparado, "geoms", [reparado])
              if p.geom_type in ("Polygon", "MultiPolygon")]
    poligonos = [q for p in partes for q in getattr(p, "geoms", [p])]
    if not poligonos:
        raise ValueError(f"{codigo}: la geometría no se puede reparar a polígono")
    return poligonos[0] if len(poligonos) == 1 else MultiPolygon(poligonos)
