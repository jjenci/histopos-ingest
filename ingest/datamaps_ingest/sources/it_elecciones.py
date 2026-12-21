"""Fuente Ministero dell'Interno (Eligendo / Archivio storico) — Camera dei deputati.

Italia vota la Camera con el «Rosatellum» (ley 165/2017): un sistema mixto con
dos niveles que aquí son los dos `tier` del contrato de `elecciones_base`:

- **tier 1, collegi uninominali**: un diputado por colegio, a mayoría simple. El
  candidato puede ir apoyado por una lista o por varias (coalición); sus votos
  son los de todas sus listas más los votos «solo candidato».
- **tier 2, collegi plurinominali**: reparto proporcional entre listas. Cada
  plurinominale agrupa varios uninominali (`codigo_padre`). La circunscripción
  Estero (4 ripartizioni) solo tiene nivel de lista.

Elecciones cubiertas: 2018-03-04 (630 escaños = 232 uninominali + 386 de lista +
12 Estero) y 2022-09-25 (400 = 147 + 245 + 8), tras el recorte constitucional de
2020. Como el mapa de colegios cambió entre ambas, cada elección tiene su propio
esquema de códigos (`it_collegio_uni_<año>`); los códigos de los dos tiers viven
en el mismo esquema, así que llevan prefijo: `U:PIEMONTE 1-06` (uninominale),
`P:PIEMONTE 1-01` (plurinominale), `P:ESTERO-EUROPA`.

Módulo puro: descarga y parseo, sin Postgres. La carga la hace `elecciones_load`
a través del CLI `ingest-elecciones --pais IT`.

── La descarga ──────────────────────────────────────────────────────────────

Un ZIP por elección en el open data del Archivio storico (GET, sin cookies):

    https://elezionistorico.interno.gov.it/daithome/documenti/opendata/camera/camera-20180304.zip
    https://elezionistorico.interno.gov.it/daithome/documenti/opendata/camera/camera-20220925.zip

Medido el 2026-10-07: 1,5 MB y 1,2 MB, `application/zip`. El 2018 trae TXT y el
2022 CSV; ambos separados por `;`, UTF-8 con BOM (salvo `livComune` 2018, en
cp1252: `leer_csv` prueba las dos). Se usan estos miembros:

    2018  Camera2018_Liste_Italia_CollPlurinom.txt  votos y escaños por lista y pluri (tier 2)
          Camera2018_Liste&CandidCollUninom.txt     una fila por (candidato, lista que lo apoya)
          Camera2018_VAosta_CandidCollUninom.txt    el uninominale de Valle d'Aosta, aparte
          Camera2018_Liste_Estero_Liv_Ripart.txt    votos y escaños por lista y ripartizione
    2022  camera2022_Italia_LivComune.csv           una fila por (comune, lista, candidato)
          camera2022_VAosta_LivComune.csv           Valle d'Aosta, aparte y con otras columnas
          camera2022_candidatilista.csv             candidatos de lista con su flag de electo
          camera2022_EsteroListe_livNaz.xlsx        Estero: NO se lee (xlsx; sin openpyxl)

La geometría es de ISTAT («Basi geografiche dei collegi elettorali»), shapefiles
en WGS84/UTM 32N:

    2018  https://www.istat.it/storage/COLLEGI_ELETTORALI_2017.zip   (161 MB)
            CAMERA_UNI_2017.shp (CAM17U_DEN «Piemonte 1 - 06»), CAMERA_PLURI_2017.shp (CAM17P_DEN)
    2022  https://www.istat.it/storage/Basi%20Geografiche%202022/
                                      Collegi_Elettorali_BasiGeografiche.zip   (90 MB)
            CAMERA_CollegiUNINOMINALI_2020.shp (CU20_DEN «Piemonte 1 - U01»),
            CAMERA_CollegiPLURINOMINALI_2020.shp (CP20_DEN)

Medido el 2026-10-07 (`Last-Modified` 2018-01-15 y 2022-09-12). Los nombres casan
con los del Interno uno a uno tras normalizar (ver `codigo_colegio`): no hace
falta crosswalk.

── Las trampas, todas silenciosas ───────────────────────────────────────────

1. **Los votos del candidato uninominale vienen repetidos por cada lista que lo
   apoya** (`VOTICAND` en 2018, `VOTICANDIDATO` en 2022). Sumar la columna
   cuadruplica a los candidatos de coalición. Se cuenta UNA vez por candidato
   (2018) o por (comune, candidato) (2022); el módulo comprueba que las copias
   coinciden y aborta si no.
2. **En 2018 los uninominali se numeran por circoscrizione, no por
   plurinominale**, y la etiqueta es inconsistente («06 COLLEGNO» en Piemonte 1 -
   01, «05 - IVREA» en Piemonte 1 - 02). La clave estable es (circoscrizione,
   número), que es exactamente `CAM17U_DEN` de ISTAT: `U:PIEMONTE 1-06`.
3. **La cabecera de 2018 dice `CIRCOCRIZIONE`** (sic). Se lee con ese nombre.
4. **Los enteros de 2018 traen `,00`** (`106983,00`): `entero` los trunca. Los
   escaños de lista sin escaño vienen vacíos, no `0,00`.
5. **En 2022 ningún fichero da los escaños de lista por pluri.** Se cuentan los
   `CODTIPOELETTO = 'E'` de `candidatilista` por (pluri, lista). Salen 244 de los
   245 teóricos: la fuente deja uno sin marcar. Los uninominali tampoco traen
   flag: gana la pluralidad (no hay empates en 2022).
6. **Una etiqueta de 2022 está truncada** («PIEMONTE 1 - U02 (TORINO: … -
   BORGATA», sin cerrar el paréntesis). El paréntesis se corta por ` (`, no por
   `(…)`.
7. **Valle d'Aosta va aparte y distinta cada año.** En 2018 su fichero trae
   `CODTIPOELETTO`; en 2022 no, y su colegio se llama ` U01 (AOSTA)` (sin región,
   con espacio inicial). Su `CONTRASSEGNO` 2022 llega con `?` donde había
   acentos: es corrupción de la fuente y se guarda tal cual.
8. **Un comune puede estar en varios uninominali** (Torino, Roma… y homónimos
   como Castro o Samone). Las claves llevan siempre el uninominale.
9. **ISTAT escribe «Südtirol» y «Valle d'Aosta/Vallée d'Aoste»**; el Interno
   «SUDTIROL» y «VALLE D'AOSTA». Los códigos se forman sin acentos y con alias.
   La capa de pluri 2017 trae una fila fantasma `99999999` (Valle d'Aosta, que no
   tiene pluri) y la de 2020 una con `CP20_DEN` vacío: se saltan.
10. **El Estero 2022 solo viene en xlsx.** Se omite con aviso: el tier 2 de 2022
    suma 244 escaños italianos y `escanos_totales` sigue siendo 400.
"""

from __future__ import annotations

import io
import logging
import re
import tempfile
import unicodedata
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Sequence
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
    entero,
    leer_csv,
    slug_eleccion,
)

log = logging.getLogger(__name__)

SOURCE_ID = "interno_eligendo_camera"
AGENT_NAME = "it_elecciones"
PARSER_VERSION = "1.0"
JURISDICCION = "IT-CD"
SOURCE_ID_GEOMETRIA = "istat_collegi_elettorali"

#: Subcarpeta de `cache_dir` donde se guardan los ZIP bajados.
SUBDIR_CACHE = "elecciones_it"

_URL_BASE = "https://elezionistorico.interno.gov.it/daithome/documenti/opendata/camera/"
URLS: dict[int, str] = {
    2018: _URL_BASE + "camera-20180304.zip",
    2022: _URL_BASE + "camera-20220925.zip",
}
URLS_GEOMETRIA: dict[int, str] = {
    2018: "https://www.istat.it/storage/COLLEGI_ELETTORALI_2017.zip",
    2022: "https://www.istat.it/storage/Basi%20Geografiche%202022/"
          "Collegi_Elettorali_BasiGeografiche.zip",
}
#: Por año: (prefijo del código, fichero .shp dentro del ZIP, columna con el nombre).
CAPAS_GEOMETRIA: dict[int, tuple[tuple[str, str, str], ...]] = {
    2018: (("U", "CAMERA_UNI_2017.shp", "CAM17U_DEN"),
           ("P", "CAMERA_PLURI_2017.shp", "CAM17P_DEN")),
    2022: (("U", "CAMERA_CollegiUNINOMINALI_2020.shp", "CU20_DEN"),
           ("P", "CAMERA_CollegiPLURINOMINALI_2020.shp", "CP20_DEN")),
}
#: El .prj de ISTAT es WGS84/UTM 32N; se usa solo si geopandas no lo lee.
CRS_ISTAT = "EPSG:32632"

#: Longitud máxima de la sigla de una coalición antes de abreviar sus listas.
MAX_SIGLA = 60

#: ISTAT escribe la región bilingüe; el Interno no.
ALIAS_REGION = {"VALLE D'AOSTA/VALLEE D'AOSTE": "VALLE D'AOSTA"}

_ESPACIOS = re.compile(r"\s+")
_NUMERO_INICIAL = re.compile(r"^(\d{2})\b")
_PALABRAS = re.compile(r"[A-Z0-9+]+")


# ── Elecciones ───────────────────────────────────────────────────────────────

def elecciones() -> dict[int, EleccionMeta]:
    f18, f22 = date(2018, 3, 4), date(2022, 9, 25)
    return {
        2018: EleccionMeta(
            slug=slug_eleccion("IT", "camera", f18), jurisdiccion_id=JURISDICCION, fecha=f18,
            denominacion="Elezioni della Camera dei deputati 2018",
            escanos_totales=630, source_id=SOURCE_ID, esquema_circ="it_collegio_uni_2018",
            n_circunscripciones=232, escanos_tier1=232,
        ),
        2022: EleccionMeta(
            slug=slug_eleccion("IT", "camera", f22), jurisdiccion_id=JURISDICCION, fecha=f22,
            denominacion="Elezioni della Camera dei deputati 2022",
            escanos_totales=400, source_id=SOURCE_ID, esquema_circ="it_collegio_uni_2022",
            n_circunscripciones=147, escanos_tier1=147,
        ),
    }


# ── Descarga ─────────────────────────────────────────────────────────────────

def _url(urls: dict[int, str], anio: int, que: str) -> str:
    if anio not in urls:
        raise ValueError(f"IT: no conozco {que} de {anio}; hay {sorted(urls)}")
    return urls[anio]


def _descargar_zip(session: PoliteSession, url: str, cache_dir: Path) -> Descarga:
    """Baja (o lee de la caché) un ZIP y comprueba que lo es: una página HTML con
    200 (mantenimiento, captcha…) no debe llegar al parser."""
    destino = cache_dir / SUBDIR_CACHE / url.rsplit("/", 1)[1]
    if destino.exists():
        return Descarga(url=url, content=destino.read_bytes(), content_type="application/zip",
                        extension="zip", http_status=None, headers={"origen": "cache"})
    resp = session.get(url)
    if not resp.content.startswith(b"PK"):
        raise RuntimeError(
            f"{url}: la respuesta ({resp.status}, {len(resp.content)} bytes) no es un ZIP"
        )
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(resp.content)
    return Descarga(url=url, content=resp.content,
                    content_type=resp.headers.get("Content-Type", "application/zip"),
                    extension="zip", http_status=resp.status, headers=resp.headers)


def descargar(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    return [_descargar_zip(session, _url(URLS, anio, "la elección"), cache_dir)]


def descargar_geometria(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    if anio not in URLS_GEOMETRIA:
        raise RuntimeError(f"geometria ISTAT: no hay capa de colegios para {anio}")
    return [_descargar_zip(session, URLS_GEOMETRIA[anio], cache_dir)]


# ── Normalización de nombres y códigos ───────────────────────────────────────

def _norm(s: str) -> str:
    return _ESPACIOS.sub(" ", s).strip().upper()


def _sin_acentos(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _sin_parentesis(s: str) -> str:
    """Quita la coletilla «(COLLEGNO)». Se corta por ` (` porque una etiqueta de
    2022 viene truncada y no cierra el paréntesis (trampa 6)."""
    return s.split(" (", 1)[0].strip()


def codigo_colegio(prefijo: str, etiqueta: str) -> str:
    """Código estable de un colegio a partir de su etiqueta oficial, igual para el
    Interno y para ISTAT:

        'PIEMONTE 1 - U03 (COLLEGNO)'        → 'U:PIEMONTE 1-U03'
        'Piemonte 1 - 06'                    → 'U:PIEMONTE 1-06'
        'TRENTINO-ALTO ADIGE/SÜDTIROL - P01' → 'P:TRENTINO-ALTO ADIGE/SUDTIROL-P01'
        "Valle d'Aosta/Vallée d'Aoste - 01"  → "U:VALLE D'AOSTA-01"
    """
    e = _norm(_sin_acentos(_sin_parentesis(etiqueta)))
    region, sep, numero = e.rpartition(" - ")
    if not sep or not numero:
        raise ValueError(f"etiqueta de colegio sin «REGIÓN - NN»: {etiqueta!r}")
    return f"{prefijo}:{ALIAS_REGION.get(region, region)}-{numero}"


def codigo_uninominale_2018(circoscrizione: str, etiqueta: str) -> str:
    """'PIEMONTE 1' + '06 COLLEGNO' → 'U:PIEMONTE 1-06' (trampa 2)."""
    m = _NUMERO_INICIAL.match(etiqueta.strip())
    if not m:
        raise ValueError(f"uninominale 2018 sin número inicial: {etiqueta!r}")
    return codigo_colegio("U", f"{circoscrizione} - {m.group(1)}")


def _abreviar(lista: str) -> str:
    """Iniciales de una lista larga: 'FRATELLI D'ITALIA CON GIORGIA MELONI' → 'FDICGM'.
    Las cortas (≤ 12) se dejan: 'LEGA', '+EUROPA', 'FORZA ITALIA'."""
    if len(lista) <= 12:
        return lista
    return "".join(p[0] for p in _PALABRAS.findall(_sin_acentos(lista)))


def sigla_candidatura(listas: Iterable[str]) -> tuple[str, str]:
    """(sigla, nombre) del «partido» de un candidato uninominale: la lista si es
    una; si son varias, `COAL:` + las listas ordenadas y unidas por `+`, abreviadas
    si no caben en `MAX_SIGLA`. El nombre lleva siempre las listas completas."""
    ls = sorted({_norm(x) for x in listas if x.strip()})
    if not ls:
        raise ValueError("candidato sin lista")
    if len(ls) == 1:
        return ls[0], ls[0]
    nombre = " + ".join(ls)
    sigla = "COAL:" + "+".join(ls)
    if len(sigla) > MAX_SIGLA:
        sigla = "COAL:" + "+".join(_abreviar(x) for x in ls)
    return sigla, nombre


# ── Acumulador común a los dos años ──────────────────────────────────────────

class _Acumulador:
    """Recoge circunscripciones, filas y partidos y los ordena al final. Los escaños
    de cada circunscripción son la suma de los de sus filas."""

    def __init__(self) -> None:
        self._circs: dict[tuple[str, int], dict] = {}
        self._partidos: dict[str, str] = {}
        self.filas: list[Fila] = []

    def circ(self, codigo: str, nombre: str, tier: int, padre: str | None = None) -> None:
        self._circs.setdefault((codigo, tier), {"nombre": nombre, "padre": padre, "escanos": 0})

    def fila(self, codigo: str, tier: int, sigla: str, nombre_partido: str,
             votos: int, escanos: int) -> None:
        if (codigo, tier) not in self._circs:
            raise ValueError(f"fila de una circunscripción no declarada: {codigo!r} tier {tier}")
        self._circs[(codigo, tier)]["escanos"] += escanos
        self._partidos.setdefault(sigla, nombre_partido)
        self.filas.append(Fila(circ_codigo=codigo, sigla=sigla, votos=votos,
                               escanos=escanos, tier=tier))

    def parseado(self) -> Parseado:
        circs = [
            Circunscripcion(codigo=cod, nombre=d["nombre"], tier=tier, escanos=d["escanos"],
                            codigo_padre=d["padre"])
            for (cod, tier), d in sorted(self._circs.items(), key=lambda kv: (kv[0][1], kv[0][0]))
        ]
        partidos = [Partido(sigla=s, nombre=n) for s, n in sorted(self._partidos.items())]
        return Parseado(circunscripciones=circs, partidos=partidos, filas=self.filas)


def _zip(descargas: Sequence[Descarga]) -> zipfile.ZipFile:
    for d in descargas:
        if d.content.startswith(b"PK"):
            return zipfile.ZipFile(io.BytesIO(d.content))
    raise ValueError("ninguna descarga es un ZIP")


def _miembro(zf: zipfile.ZipFile, fichero: str) -> str:
    """Nombre real del miembro `fichero` (sin distinguir mayúsculas ni carpetas)."""
    objetivo = fichero.lower()
    for nombre in zf.namelist():
        if nombre.lower() == objetivo or nombre.lower().endswith("/" + objetivo):
            return nombre
    raise KeyError(f"el ZIP no trae {fichero!r}; trae {zf.namelist()[:12]}")


def _leer(zf: zipfile.ZipFile, fichero: str) -> list[dict[str, str]]:
    return leer_csv(zf.read(_miembro(zf, fichero)))


def _votos(s: str) -> int:
    return entero(s) or 0


def _un_valor(valores: set[str], que: str) -> int:
    """Las copias de los votos de un candidato deben coincidir (trampa 1)."""
    if len(valores) != 1:
        raise ValueError(f"votos inconsistentes entre las listas de {que}: {sorted(valores)}")
    return _votos(next(iter(valores)))


# ── 2018 ─────────────────────────────────────────────────────────────────────

def _parse_2018(zf: zipfile.ZipFile) -> Parseado:
    acc = _Acumulador()

    # Tier 2 Italia: votos y escaños de cada lista por plurinominale.
    for r in _leer(zf, "Camera2018_Liste_Italia_CollPlurinom.txt"):
        cod = codigo_colegio("P", r["COLLPLURINOM"])
        acc.circ(cod, r["COLLPLURINOM"], 2)
        lista = _norm(r["LISTA"])
        acc.fila(cod, 2, lista, lista, _votos(r["TOTVOTI"]), _votos(r["SEGGILISTA"]))

    # Tier 2 Estero: las cuatro ripartizioni, sin geometría.
    for r in _leer(zf, "Camera2018_Liste_Estero_Liv_Ripart.txt"):
        rip = _norm(r["RIPARTIZIONE"])
        cod = f"P:ESTERO-{rip}"
        acc.circ(cod, f"ESTERO - {r['RIPARTIZIONE'].strip()}", 2)
        lista = _norm(r["LISTA"])
        acc.fila(cod, 2, lista, lista, _votos(r["TOTVOTI"]), _votos(r["SEGGI"]))

    # Tier 1 Italia: una fila por (candidato, lista); se agrupa por candidato.
    candidatos: dict[tuple, dict] = {}
    for r in _leer(zf, "Camera2018_Liste&CandidCollUninom.txt"):
        circo = r.get("CIRCOCRIZIONE") or r["CIRCOSCRIZIONE"]  # sic (trampa 3)
        cod = codigo_uninominale_2018(circo, r["COLLEGIOUNINOM"])
        padre = codigo_colegio("P", r["COLLEGIOPLURINOM"])
        acc.circ(cod, r["COLLEGIOUNINOM"], 1, padre)
        clave = (cod, r["COGNOME"], r["NOME"], r["DATANASCITA"])
        c = candidatos.setdefault(clave, {"votos": set(), "listas": set(), "electo": False})
        c["votos"].add(r["VOTICAND"])
        c["listas"].add(r["LISTA"])
        c["electo"] = c["electo"] or r["CODTIPOELETTO"].strip().upper() == "E"
    for clave, c in candidatos.items():
        sigla, nombre = sigla_candidatura(c["listas"])
        votos = _un_valor(c["votos"], f"{clave[1]} {clave[2]} ({clave[0]})")
        acc.fila(clave[0], 1, sigla, nombre, votos, 1 if c["electo"] else 0)

    # Tier 1 Valle d'Aosta: fichero aparte, una fila por candidato (trampa 7).
    for r in _leer(zf, "Camera2018_VAosta_CandidCollUninom.txt"):
        cod = codigo_colegio("U", r["COLLEGIOUNINOM"])
        acc.circ(cod, r["COLLEGIOUNINOM"], 1)
        sigla, nombre = sigla_candidatura([r["LISTA"]])
        electo = r["CODTIPOELETTO"].strip().upper() == "E"
        acc.fila(cod, 1, sigla, nombre, _votos(r["TOTVOTI"]), 1 if electo else 0)

    return acc.parseado()


# ── 2022 ─────────────────────────────────────────────────────────────────────

def _parse_2022(zf: zipfile.ZipFile) -> Parseado:
    acc = _Acumulador()

    # Escaños de lista: solo están como flag por candidato en candidatilista (trampa 5).
    escanos_lista: dict[tuple[str, str], int] = defaultdict(int)
    for r in _leer(zf, "camera2022_candidatilista.csv"):
        if r["CODTIPOELETTO"].strip().upper() == "E":
            escanos_lista[(codigo_colegio("P", r["CollPlurinom"]), _norm(r["descrlista"]))] += 1

    votos_lista: dict[tuple[str, str], int] = defaultdict(int)
    nombre_pluri: dict[str, str] = {}
    vistas_lista: set[tuple[str, str, str]] = set()
    candidatos: dict[tuple, dict] = {}
    nombre_uni: dict[str, tuple[str, str]] = {}
    for r in _leer(zf, "camera2022_Italia_LivComune.csv"):
        cod_p = codigo_colegio("P", r["COLLPLURI"])
        cod_u = codigo_colegio("U", r["COLLUNINOM"])
        nombre_pluri.setdefault(cod_p, r["COLLPLURI"])
        nombre_uni.setdefault(cod_u, (r["COLLUNINOM"], cod_p))
        lista = _norm(r["DESCRLISTA"])
        # Tier 2: la lista en este comune, una vez por (uninominale, comune, lista).
        k_lista = (cod_u, r["COMUNE"], lista)
        if k_lista not in vistas_lista:
            vistas_lista.add(k_lista)
            votos_lista[(cod_p, lista)] += _votos(r["VOTILISTA"])
        # Tier 1: el candidato en este comune, repetido por cada lista (trampa 1).
        clave = (cod_u, r["COGNOME"], r["NOME"], r["DATANASCITA"])
        c = candidatos.setdefault(clave, {"por_comune": defaultdict(set), "listas": set()})
        c["por_comune"][r["COMUNE"]].add(r["VOTICANDIDATO"])
        c["listas"].add(r["DESCRLISTA"])

    for cod_p, nombre in nombre_pluri.items():
        acc.circ(cod_p, nombre, 2)
    for (cod_p, lista), votos in votos_lista.items():
        acc.fila(cod_p, 2, lista, lista, votos, escanos_lista.get((cod_p, lista), 0))
    for cod_u, (nombre, cod_p) in nombre_uni.items():
        acc.circ(cod_u, nombre, 1, cod_p)

    # Tier 1 Valle d'Aosta: otro fichero, otras columnas, sin flag de electo (trampa 7).
    for r in _leer(zf, "camera2022_VAosta_LivComune.csv"):
        etiqueta = f"{r['REGIONE']} - {_sin_parentesis(r['COLLEGIO'])}"
        cod_u = codigo_colegio("U", etiqueta)
        acc.circ(cod_u, f"{r['REGIONE']} - {r['COLLEGIO'].strip()}", 1)
        clave = (cod_u, r["COGNOME"], r["NOME"], r["DATANASCITA"])
        c = candidatos.setdefault(clave, {"por_comune": defaultdict(set), "listas": set()})
        c["por_comune"][r["COMUNE"]].add(r["TOTVOTI"])
        c["listas"].add(r["CONTRASSEGNO"])

    # Sin flag de electo en el uninominale: gana la pluralidad.
    totales: dict[tuple, int] = {}
    for clave, c in candidatos.items():
        totales[clave] = sum(
            _un_valor(v, f"{clave[1]} {clave[2]} en {comune} ({clave[0]})")
            for comune, v in c["por_comune"].items()
        )
    ganador: dict[str, tuple] = {}
    for clave, votos in totales.items():
        actual = ganador.get(clave[0])
        if actual is None or votos > totales[actual]:
            ganador[clave[0]] = clave
    for cod_u, clave in ganador.items():
        empatados = [k for k in totales if k[0] == cod_u and totales[k] == totales[clave]]
        if len(empatados) > 1:
            raise ValueError(f"empate en {cod_u}: {empatados}")
    for clave, votos in totales.items():
        sigla, nombre = sigla_candidatura(candidatos[clave]["listas"])
        acc.fila(clave[0], 1, sigla, nombre, votos, 1 if ganador[clave[0]] == clave else 0)

    log.warning("IT 2022: el Estero (camera2022_EsteroListe_livNaz.xlsx) no se carga: "
                "xlsx sin openpyxl; faltan sus 8 escaños de lista (trampa 10)")
    return acc.parseado()


def parse(descargas: Sequence[Descarga], anio: int) -> Parseado:
    zf = _zip(descargas)
    if anio == 2018:
        return _parse_2018(zf)
    if anio == 2022:
        return _parse_2022(zf)
    raise ValueError(f"IT: no sé parsear la elección de {anio}")


# ── Geometría ISTAT ──────────────────────────────────────────────────────────

def parse_geometria(descargas: Sequence[Descarga], anio: int) -> list[Forma]:
    """Lee las capas de uninominali y plurinominali del ZIP de ISTAT y devuelve una
    `Forma` por colegio con el MISMO código que `parse` (ver `codigo_colegio`)."""
    import geopandas as gpd

    if anio not in CAPAS_GEOMETRIA:
        raise ValueError(f"IT: no hay capa de colegios para {anio}")
    zf = _zip(descargas)
    formas: list[Forma] = []
    with tempfile.TemporaryDirectory(prefix="istat_collegi_") as tmp:
        ruta = Path(tmp) / "collegi.zip"
        ruta.write_bytes(next(d.content for d in descargas if d.content.startswith(b"PK")))
        for prefijo, fichero, columna in CAPAS_GEOMETRIA[anio]:
            miembro = _miembro(zf, fichero)
            gdf = gpd.read_file(f"zip://{ruta}!{miembro}")
            if gdf.crs is None:
                gdf = gdf.set_crs(CRS_ISTAT)
            gdf = gdf.to_crs("EPSG:4326")
            for den, geom in zip(gdf[columna], gdf.geometry, strict=True):
                # Filas fantasma (trampa 9): '99999999' en 2017, NaN (DEN vacío) en 2020.
                if not isinstance(den, str) or not den.strip() or den.strip() == "99999999":
                    continue
                den = den.strip()
                formas.append(Forma(codigo=codigo_colegio(prefijo, den), nombre=den, geom=geom))
    return formas
