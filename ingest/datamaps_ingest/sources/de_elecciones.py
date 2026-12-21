"""Fuente Bundeswahlleiterin — Bundestagswahl (DE-BT), ficheros `kerg2.csv`.

El `kerg2` es el resultado oficial de la elección al Bundestag en formato
largo: una fila por (ámbito, grupo, voto). Lo publica la Bundeswahlleiterin
bajo *Datenlizenz Deutschland – Namensnennung – Version 2.0* (la licencia va
en la 2ª línea del propio fichero y se devuelve como `evidencia_licencia`).
Cubre 2017, 2021 y 2025; **2013 queda fuera** (su `kerg.csv` es el formato
ancho antiguo, otra cabecera y otro parseo).

Módulo puro: descarga y parseo, sin Postgres. Cumple `elecciones_base.FuenteElecciones`.

── El sistema y cómo se traduce al contrato ─────────────────────────────────

Representación proporcional personalizada: cada elector tiene **Erststimme**
(candidato del Wahlkreis, `Stimme=1`) y **Zweitstimme** (lista del partido en
el Land, `Stimme=2`).

    Wahlkreis (299)   → Circunscripcion tier 1 (escanos=1) con el Erststimme
                        … y TAMBIÉN tier 2 (escanos=None) porque el kerg2 da la
                        Zweitstimme desglosada por Wahlkreis y esas filas
                        necesitan una circunscripción de tier 2 donde colgar.
    Land (16)         → Circunscripcion tier 2 reutilizando la entidad que ya
                        existe en geo (`esquema_existente=('iso_3166_2','DE-SH')`).
    Bund (99)         → no se carga; solo sirve de suma de control.

Escaños del tier 1: 2017 y 2021 se los lleva el ganador por pluralidad del
Erststimme (`escanos=1`; los demás `0`, para que la suma dé exactamente 299).
En **2025** la reforma (Zweitstimmendeckung) deja sin escaño a 23 ganadores de
Wahlkreis, así que la pluralidad NO basta: el kerg2 de 2025 trae una columna
extra `Gewählt` con la sigla del que de verdad obtuvo el escaño (o `–`), y de
ahí salen los escaños. El reparto de listas (tier 2) queda aplazado: `None`.

── Las trampas ──────────────────────────────────────────────────────────────

1. **Preámbulo de longitud variable.** 9 líneas antes de la cabecera en los
   tres años, pero no es contractual: se busca la línea que empieza por
   `Wahlart`. El fichero es UTF-8 **con BOM** y `;`.
2. **`Gebietsnummer` ya viene con ceros** (`001`, `01`, `99`) pero se vuelve a
   rellenar a 3 por si acaso; el shapefile trae `WKR_NR` como entero.
3. **`Gruppenart` de los independientes es `Einzelbewerber/Wählergruppe`**, no
   `Einzelbewerber`, y en el Wahlkreis cada uno es su fila (`EB: Apellido`,
   `#KLIMAfirst`…). Se agregan en una sola sigla `EINZELBEWERBER` por ámbito.
4. **Celdas vacías ≠ cero.** Un partido sin candidato en el Wahlkreis trae
   `Anzahl` vacío en `Stimme=1`; los independientes lo traen vacío en
   `Stimme=2`. Se saltan, no se cargan como 0.
5. **Las filas `Stimme=1` del Land y del Bund son agregados** de sus Wahlkreise:
   no se cargan (el Land solo es circunscripción de tier 2).
6. **2021 es la versión reeditada en 2024** tras la repetición parcial de Berlín
   (`Bemerkung` lo dice en 960 filas) y trae una «sigla» `sonstige` con 251
   Erststimmen en el Wahlkreis 082. Se carga tal cual: es lo que publica la fuente.
7. **2025 añade la columna `Gewählt`** (19 columnas, no 18). Se lee por nombre;
   si no está (2017, 2021) se usa la pluralidad.
8. **El shapefile de 2017 no trae `.cpg`** y GDAL lee su DBF como latin-1: el
   guion largo de «Flensburg – Schleswig» sale como U+0096. Si el ZIP no trae
   `.cpg` se lee como cp1252, que es lo que es.
9. **Las URL de la geometría no son estables entre años** (`/dam/jcr/<uuid>/…`
   y el nombre cambia: `_vg250_geo_shp.zip` en 2017/2021, `_vg250_shp_geo.zip`
   en 2025). Se descubren en la página de descargas de cada año; se prefiere la
   variante `geo` (WGS84, no generalizada) y, si solo hay la UTM, se reproyecta.
"""

from __future__ import annotations

import re
import tempfile
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin

from ..net import PoliteSession
from .elecciones_base import (
    Circunscripcion,
    Descarga,
    EleccionMeta,
    Fila,
    Forma,
    Parseado,
    Partido,
    ValidacionError,
    decodificar,
    entero,
    leer_csv,
    slug_eleccion,
)

SOURCE_ID = "bundeswahlleiterin_kerg"
SOURCE_ID_GEOMETRIA = "bundeswahlleiterin_wahlkreise_geometrie"
AGENT_NAME = "de_elecciones"
PARSER_VERSION = "1.0"
JURISDICCION = "DE-BT"

#: Subcarpeta de `cache_dir` donde se guardan las descargas.
SUBDIR_CACHE = "elecciones_de"

N_WAHLKREISE = 299

URL_KERG2: Mapping[int, str] = {
    2017: "https://www.bundeswahlleiterin.de/dam/jcr/0d1ea773-f3ca-40ea-b8ff-b031712707e1/"
          "btw17_kerg2.csv",
    2021: "https://www.bundeswahlleiterin.de/dam/jcr/860495c9-83fb-4068-8a99-c1c985ffffd2/"
          "w-btw21_kerg2.csv",
    2025: "https://www.bundeswahlleiterin.de/bundestagswahlen/2025/ergebnisse/opendata/btw25/"
          "csv/kerg2.csv",
}

#: Página de descargas de la delimitación de Wahlkreise de cada año; ahí se
#: descubre la URL real del shapefile (ver trampa 9).
URL_PAGINA_GEOMETRIA = {
    anio: f"https://www.bundeswahlleiterin.de/bundestagswahlen/{anio}/wahlkreiseinteilung/"
          "downloads.html"
    for anio in (2017, 2021, 2025)
}

#: Número de Land del kerg2 (`Gebietsnummer` con `Gebietsart='Land'`) → ISO 3166-2.
LAND_ISO: Mapping[str, str] = {
    "01": "DE-SH", "02": "DE-HH", "03": "DE-NI", "04": "DE-HB",
    "05": "DE-NW", "06": "DE-HE", "07": "DE-RP", "08": "DE-BW",
    "09": "DE-BY", "10": "DE-SL", "11": "DE-BE", "12": "DE-BB",
    "13": "DE-MV", "14": "DE-SN", "15": "DE-ST", "16": "DE-TH",
}

GEBIETSART_BUND = "Bund"
GEBIETSART_LAND = "Land"
GEBIETSART_WAHLKREIS = "Wahlkreis"
GRUPPENART_PARTEI = "Partei"
GRUPPENART_EINZELBEWERBER = "Einzelbewerber/Wählergruppe"
GRUPPENART_SISTEMA = "System-Gruppe"
STIMME_ERST = "1"
STIMME_ZWEIT = "2"

#: Sigla agregada de los independientes y agrupaciones de electores (trampa 3).
SIGLA_EINZELBEWERBER = "EINZELBEWERBER"
NOMBRE_EINZELBEWERBER = "Einzelbewerber/Wählergruppe"

#: Valor de `Gewählt` cuando el ganador del Wahlkreis se quedó sin escaño (2025).
GEWAEHLT_NADIE = "–"

_ELECCIONES: dict[int, EleccionMeta] = {}
for _anio, _fecha, _escanos, _tier1 in (
    (2017, date(2017, 9, 24), 709, N_WAHLKREISE),
    (2021, date(2021, 9, 26), 736, N_WAHLKREISE),
    # 2025: 23 ganadores de Wahlkreis sin escaño (Zweitstimmendeckung) → el tier 1
    # suma 276, que `parse` saca de la columna `Gewählt` y `validar` comprueba.
    (2025, date(2025, 2, 23), 630, 276),
):
    _ELECCIONES[_anio] = EleccionMeta(
        slug=slug_eleccion("de", "bundestag", _fecha),
        jurisdiccion_id=JURISDICCION,
        fecha=_fecha,
        denominacion=f"Bundestagswahl {_anio}",
        escanos_totales=_escanos,
        source_id=SOURCE_ID,
        esquema_circ=f"de_wahlkreis_{_anio}",
        n_circunscripciones=N_WAHLKREISE,
        escanos_tier1=_tier1,
    )


def elecciones() -> dict[int, EleccionMeta]:
    return dict(_ELECCIONES)


# ── Descarga ─────────────────────────────────────────────────────────────────

def _bajar(
    session: PoliteSession, url: str, cache_dir: Path, nombre: str, extension: str
) -> Descarga:
    """GET con caché en `<cache_dir>/elecciones_de/<nombre>`. Si ya está, no se
    pide a la red (y `http_status` queda en None: no hubo respuesta)."""
    destino = cache_dir / SUBDIR_CACHE / nombre
    if destino.exists() and destino.stat().st_size > 0:
        return Descarga(
            url=url, content=destino.read_bytes(), content_type=_content_type(extension),
            extension=extension, http_status=None, headers={},
        )
    resp = session.get(url)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(resp.content)
    return Descarga(
        url=url, content=resp.content,
        content_type=resp.headers.get("Content-Type", _content_type(extension)),
        extension=extension, http_status=resp.status, headers=dict(resp.headers),
    )


def _content_type(extension: str) -> str:
    return {"csv": "text/csv", "zip": "application/zip"}.get(extension, "application/octet-stream")


def _exigir_anio(anio: int) -> None:
    if anio not in _ELECCIONES:
        raise ValueError(
            f"Bundestagswahl {anio}: no está en el adaptador (hay {sorted(_ELECCIONES)}). "
            "2013 usa el kerg ancho antiguo y no se ha implementado."
        )


def descargar(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    _exigir_anio(anio)
    return [_bajar(session, URL_KERG2[anio], cache_dir, f"btw{anio % 100}_kerg2.csv", "csv")]


# ── Parseo del kerg2 ─────────────────────────────────────────────────────────

def leer_kerg2(content: bytes) -> list[dict[str, str]]:
    """Filas del kerg2 como diccionarios, saltando el preámbulo (trampa 1)."""
    return leer_csv(content, sep=";", cabecera_empieza_por="Wahlart")


def evidencia_licencia(content: bytes) -> str:
    """La línea del preámbulo que nombra la licencia (la 2ª en los tres años).
    Se busca por contenido para no depender del número de línea."""
    lineas = decodificar(content).splitlines()[:12]
    for linea in lineas:
        if "lizenz" in linea.lower():
            return linea.strip().rstrip(";").strip()
    return lineas[1].strip().rstrip(";").strip() if len(lineas) > 1 else ""


def codigo_wahlkreis(numero: str | int) -> str:
    """`'1'`, `'001'` o `1` → `'001'` (trampa 2)."""
    return str(int(str(numero).strip())).zfill(3)


def codigo_land(numero: str | int) -> str:
    """Número de Land del kerg2 → código ISO 3166-2 (`'01'` → `'DE-SH'`)."""
    clave = str(int(str(numero).strip())).zfill(2)
    try:
        return LAND_ISO[clave]
    except KeyError:
        raise ValueError(f"número de Land desconocido en el kerg2: {numero!r}") from None


def _sigla(fila: Mapping[str, str]) -> str | None:
    """Sigla con la que se carga la fila, o None si no es un resultado de grupo."""
    gruppenart = fila["Gruppenart"]
    if gruppenart == GRUPPENART_PARTEI:
        return fila["Gruppenname"]
    if gruppenart == GRUPPENART_EINZELBEWERBER:
        return SIGLA_EINZELBEWERBER
    return None  # System-Gruppe (Wahlberechtigte, Wählende, Ungültige, Gültige, Übrige)


def _votos_por_ambito(
    registros: Iterable[Mapping[str, str]], gebietsart: str, stimme: str
) -> dict[str, dict[str, int]]:
    """`{Gebietsnummer: {sigla: votos}}` de un tipo de ámbito y un voto, con los
    independientes ya agregados y las celdas vacías fuera (trampas 3 y 4)."""
    acumulado: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for fila in registros:
        if fila["Gebietsart"] != gebietsart or fila["Stimme"] != stimme:
            continue
        sigla = _sigla(fila)
        if sigla is None:
            continue
        votos = entero(fila["Anzahl"])
        if votos is None:
            continue
        acumulado[fila["Gebietsnummer"]][sigla] += votos
    return {k: dict(v) for k, v in acumulado.items()}


def ganadores_erststimme(registros: Iterable[Mapping[str, str]]) -> dict[str, str]:
    """Ganador por pluralidad del Erststimme en cada Wahlkreis: `{'001': 'GRÜNE'}`.

    Es quien se lleva el escaño en 2017 y 2021. En 2025 NO necesariamente (ver
    el docstring del módulo), pero sigue siendo útil para contrastar `Gewählt`.
    Un empate exacto lo decide el sorteo y no está en el fichero: se lanza.
    """
    ganadores: dict[str, str] = {}
    for wk, votos in _votos_por_ambito(registros, GEBIETSART_WAHLKREIS, STIMME_ERST).items():
        orden = sorted(votos.items(), key=lambda kv: kv[1], reverse=True)
        if len(orden) > 1 and orden[0][1] == orden[1][1]:
            raise ValidacionError(
                f"Wahlkreis {codigo_wahlkreis(wk)}: empate a {orden[0][1]} Erststimmen entre "
                f"{orden[0][0]!r} y {orden[1][0]!r}; el fichero no dice quién ganó"
            )
        ganadores[codigo_wahlkreis(wk)] = orden[0][0]
    return ganadores


def gewaehlt_por_wahlkreis(
    registros: Iterable[Mapping[str, str]],
) -> dict[str, str | None] | None:
    """Sigla del que obtuvo el escaño directo en cada Wahlkreis según la columna
    `Gewählt` (2025+): `{'001': None, '002': 'CDU'}`. None si el fichero no la trae.

    La columna se repite en TODAS las filas del Wahlkreis (también en las de
    System-Gruppe), por eso se lee del ámbito y no de la fila del partido.
    """
    resultado: dict[str, str | None] = {}
    for fila in registros:
        if "Gewählt" not in fila:
            return None
        if fila["Gebietsart"] != GEBIETSART_WAHLKREIS:
            continue
        valor = fila["Gewählt"].strip()
        wk = codigo_wahlkreis(fila["Gebietsnummer"])
        resultado.setdefault(wk, None if valor in {"", GEWAEHLT_NADIE} else valor)
    return resultado


def comprobar_bund(
    registros: Iterable[Mapping[str, str]],
) -> dict[str, tuple[int, int | None]]:
    """Suma de control: la Zweitstimme de cada partido en el Bund debe ser la
    suma de sus 16 Länder. Devuelve `{sigla: (bund, suma_laender)}` solo de los
    que NO cuadran (vacío = todo bien). Si no hay filas de Bund, no hay nada
    que comprobar y devuelve vacío."""
    registros = list(registros)
    bund = _votos_por_ambito(registros, GEBIETSART_BUND, STIMME_ZWEIT)
    if not bund:
        return {}
    (totales,) = bund.values()
    por_land = _votos_por_ambito(registros, GEBIETSART_LAND, STIMME_ZWEIT)
    suma: dict[str, int] = defaultdict(int)
    for votos in por_land.values():
        for sigla, n in votos.items():
            suma[sigla] += n
    return {
        sigla: (n, suma.get(sigla))
        for sigla, n in totales.items()
        if suma.get(sigla) != n
    }


def parse(descargas: Sequence[Descarga], anio: int) -> Parseado:
    _exigir_anio(anio)
    (descarga,) = descargas
    registros = leer_kerg2(descarga.content)
    if not registros:
        raise ValidacionError(f"kerg2 {anio}: sin filas tras la cabecera")

    descuadre = comprobar_bund(registros)
    if descuadre:
        raise ValidacionError(
            f"kerg2 {anio}: la Zweitstimme del Bund no es la suma de los Länder en "
            f"{sorted(descuadre)[:8]}"
        )

    # Ámbitos: Wahlkreise (con su Land padre) y Länder, por orden de aparición.
    wahlkreise: dict[str, tuple[str, str]] = {}   # codigo → (nombre, land ISO)
    laender: dict[str, str] = {}                  # ISO → nombre
    for fila in registros:
        art = fila["Gebietsart"]
        if art == GEBIETSART_WAHLKREIS:
            wk = codigo_wahlkreis(fila["Gebietsnummer"])
            if wk not in wahlkreise:
                wahlkreise[wk] = (fila["Gebietsname"], codigo_land(fila["UegGebietsnummer"]))
        elif art == GEBIETSART_LAND:
            iso = codigo_land(fila["Gebietsnummer"])
            laender.setdefault(iso, fila["Gebietsname"])

    circunscripciones: list[Circunscripcion] = []
    for wk, (nombre, land) in wahlkreise.items():
        circunscripciones.append(
            Circunscripcion(codigo=wk, nombre=nombre, tier=1, escanos=1, codigo_padre=land)
        )
    for wk, (nombre, land) in wahlkreise.items():
        circunscripciones.append(
            Circunscripcion(codigo=wk, nombre=nombre, tier=2, escanos=None, codigo_padre=land)
        )
    for iso, nombre in laender.items():
        circunscripciones.append(
            Circunscripcion(
                codigo=iso, nombre=nombre, tier=2, escanos=None,
                esquema_existente=("iso_3166_2", iso),
            )
        )

    # Escaños directos: `Gewählt` si existe (2025); pluralidad si no, pero solo
    # hasta 2021: desde la reforma la pluralidad no garantiza el escaño, y sin
    # la columna es mejor dejarlos en None que inventarlos.
    con_escano: Mapping[str, str | None] | None = gewaehlt_por_wahlkreis(registros)
    if con_escano is None and anio < 2025:
        con_escano = ganadores_erststimme(registros)

    filas: list[Fila] = []
    for wk, votos in _votos_por_ambito(registros, GEBIETSART_WAHLKREIS, STIMME_ERST).items():
        codigo = codigo_wahlkreis(wk)
        electo = con_escano.get(codigo) if con_escano is not None else None
        for sigla, n in votos.items():
            escanos = None if con_escano is None else int(sigla == electo)
            filas.append(Fila(circ_codigo=codigo, sigla=sigla, votos=n, escanos=escanos, tier=1))
    for wk, votos in _votos_por_ambito(registros, GEBIETSART_WAHLKREIS, STIMME_ZWEIT).items():
        codigo = codigo_wahlkreis(wk)
        filas.extend(Fila(circ_codigo=codigo, sigla=s, votos=n, tier=2) for s, n in votos.items())
    for land, votos in _votos_por_ambito(registros, GEBIETSART_LAND, STIMME_ZWEIT).items():
        codigo = codigo_land(land)
        filas.extend(Fila(circ_codigo=codigo, sigla=s, votos=n, tier=2) for s, n in votos.items())

    partidos = _partidos(registros, {f.sigla for f in filas})
    return Parseado(
        circunscripciones=circunscripciones,
        partidos=partidos,
        filas=filas,
        evidencia_licencia=evidencia_licencia(descarga.content),
    )


def _partidos(registros: Iterable[Mapping[str, str]], siglas_usadas: set[str]) -> list[Partido]:
    """Un `Partido` por sigla, en el orden en que la fuente los lista
    (`Gruppenreihenfolge`). El kerg2 no trae nombre largo: nombre = sigla."""
    orden: dict[str, int] = {}
    for fila in registros:
        sigla = _sigla(fila)
        if sigla is None or sigla not in siglas_usadas:
            continue
        pos = entero(fila["Gruppenreihenfolge"])
        orden.setdefault(sigla, pos if pos is not None else 10**6)
    return [
        Partido(sigla=s, nombre=NOMBRE_EINZELBEWERBER if s == SIGLA_EINZELBEWERBER else s)
        for s in sorted(orden, key=lambda s: (orden[s], s))
    ]


# ── Geometría ────────────────────────────────────────────────────────────────

_RE_HREF = re.compile(r'href="([^"]+\.zip)"', re.IGNORECASE)
#: La variante WGS84 lleva `geo` como token (`_vg250_geo_shp`, `_vg250_shp_geo`);
#: «geometrie» también contiene «geo», de ahí los delimitadores.
_RE_TOKEN_GEO = re.compile(r"(?:^|_)geo(?:_|\.)", re.IGNORECASE)


def descubrir_url_geometria(html: str, url_pagina: str) -> tuple[str, bool]:
    """Busca en la página de descargas el shapefile de Wahlkreise sobre VG250.

    Devuelve `(url_absoluta, es_wgs84)`. Prefiere la variante `geo` (ya en
    EPSG:4326); si solo está la UTM (`_vg250_shp.zip`), la devuelve con
    `es_wgs84=False` y `parse_geometria` reproyecta. Lanza si no hay ninguna.
    """
    candidatos = [urljoin(url_pagina, h) for h in _RE_HREF.findall(html)]
    vg250 = [u for u in candidatos if "geometrie_wahlkreise" in u.lower() and "vg250" in u.lower()]
    geo = [u for u in vg250 if "shp" in u.lower() and _RE_TOKEN_GEO.search(u.rsplit("/", 1)[-1])]
    if geo:
        return geo[0], True
    utm = [u for u in vg250 if "shp" in u.lower()]
    if utm:
        return utm[0], False
    raise RuntimeError(
        f"no encuentro el shapefile 'geometrie_wahlkreise…vg250…shp.zip' en {url_pagina}; "
        "la Bundeswahlleiterin habrá movido o renombrado la descarga"
    )


def descargar_geometria(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    _exigir_anio(anio)
    pagina = URL_PAGINA_GEOMETRIA[anio]
    resp = session.get(pagina)
    url, _ = descubrir_url_geometria(decodificar(resp.content, ("utf-8", "latin-1")), pagina)
    nombre = url.rsplit("/", 1)[-1]
    if not nombre.lower().startswith(f"btw{anio % 100}"):
        nombre = f"btw{anio % 100}_{nombre}"
    return [_bajar(session, url, cache_dir, nombre, "zip")]


def _codificacion_dbf(content: bytes) -> str | None:
    """Sin `.cpg` dentro del ZIP, GDAL supone latin-1 y rompe «–» (trampa 8)."""
    with zipfile.ZipFile(BytesIO(content)) as zf:
        if any(n.lower().endswith(".cpg") for n in zf.namelist()):
            return None
    return "cp1252"


def parse_geometria(
    descargas: Sequence[Descarga], anio: int, *, n_esperado: int | None = N_WAHLKREISE
) -> list[Forma]:
    """Formas WGS84 de los 299 Wahlkreise. `n_esperado` solo se relaja en tests."""
    import geopandas as gpd  # pesado: solo cuando hace falta

    _exigir_anio(anio)
    (descarga,) = descargas
    encoding = _codificacion_dbf(descarga.content)
    with tempfile.TemporaryDirectory(prefix="de_wahlkreise_") as tmp:
        ruta = Path(tmp) / "wahlkreise.zip"
        ruta.write_bytes(descarga.content)
        gdf = gpd.read_file(f"zip://{ruta}", encoding=encoding)
    faltan = {"WKR_NR", "WKR_NAME"} - set(gdf.columns)
    if faltan:
        raise ValidacionError(f"shapefile de Wahlkreise {anio}: faltan columnas {sorted(faltan)}")
    if gdf.crs is None:
        raise ValidacionError(f"shapefile de Wahlkreise {anio}: sin CRS declarado")
    if gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs("EPSG:4326")
    formas = [
        Forma(codigo=codigo_wahlkreis(int(r.WKR_NR)), nombre=str(r.WKR_NAME), geom=r.geometry)
        for r in gdf.itertuples(index=False)
    ]
    if n_esperado is not None and len(formas) != n_esperado:
        raise ValidacionError(
            f"shapefile de Wahlkreise {anio}: {len(formas)} formas, se esperaban {n_esperado}"
        )
    if len({f.codigo for f in formas}) != len(formas):
        raise ValidacionError(f"shapefile de Wahlkreise {anio}: WKR_NR repetido")
    return formas
