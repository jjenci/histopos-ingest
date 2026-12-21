"""Fuente ČSÚ (volby.cz) — elecciones a la Poslanecká sněmovna (Chequia).

Cámara baja checa: 200 escaños, proporcional de lista abierta en 14 *volební
kraje* (circunscripciones electorales) que coinciden con los 14 kraje
administrativos (NUTS 3 / ISO 3166-2), así que la circunscripción es la entidad
que YA existe en `geo.entidad` con su `iso_3166_2`: se le cuelga el código
`cz_volkraj` (el número VOLKRAJ 1-14) y no se crea otra. No hay geometría que
bajar (`SOURCE_ID_GEOMETRIA = None`).

Módulo puro: descarga y parseo, sin Postgres. Cumple `elecciones_base.FuenteElecciones`.

── Elecciones ───────────────────────────────────────────────────────────────

Implementadas: 2017-10-20, 2021-10-08 y 2025-10-03 (primer día de votación; se
vota viernes y sábado). Los open data de 2006, 2010 y 2013 existen
(`PS2006_data_20230224_csv.zip`…) pero con otro layout, reconstruido a posteriori:
quedan fuera de alcance.

── La descarga ──────────────────────────────────────────────────────────────

Cada elección tiene una página `https://www.volby.cz/opendata/ps{YYYY}/
ps{YYYY}_opendata.htm` (302 → `volby.gov.cz`; `requests` sigue la redirección y
los enlaces son relativos, así que se resuelven contra la URL FINAL) con tres
zips CSV cuyo nombre lleva la fecha de corte y cambia de estilo entre años:

    2017  PS2017data20171021_csv.zip   PS2017reg20171021_csv.zip   PS2017ciselniky20170905_csv.zip
    2021  PS2021_data_20211010_csv.zip PS2021reg20211010_csv.zip   PS2021ciselniky20211006_csv.zip
          (y PS2021reg20211111_csv.zip: un registro posterior)
    2025  PS2025data20251005_csv.zip   PS2025reg20251005_csv.zip   PS2025ciselniky20251005_csv.zip

Se descubren con `_RE_ZIP` (tolerante al `_` opcional) y, si hay varios de la
misma clase, se toma el de fecha más alta. La misma página trae `…Popis_xsd.zip`
y `…_xlsx.zip`, que la regex no casa. Lo bajado se guarda en
`<cache_dir>/elecciones_cz/<año>/` y se reutiliza si ya está.

── El contenido ─────────────────────────────────────────────────────────────

    data       pst4.csv   una fila por okrsek (mesa): T/4 con VOL_SEZNAM, PL_HL_CELK…
               pst4p.csv  una fila por (okrsek, partido): POC_HLASU + preferenciales
    reg        psrkl.csv  registro de candidaturas: KSTRANA, nombres, siglas, POCMANDCR
               psrk.csv   candidatos: VOLKRAJ, KSTRANA, MANDAT (A/N)
    ciselniky  pscoco.csv OBEC → VOLKRAJ;  psvolkr.csv los 14 kraje (VOLKRAJ, nombre,
               KRAJ=NUMNUTS);  cnumnuts.csv NUMNUTS → NUTS;  psrzvo.csv okrsky del
               extranjero (desde 2025 con VOLKRAJ)

Votos por (kraj, partido) = Σ pst4p.POC_HLASU uniendo ID_OKRSKY → pst4 (OBEC,
OKRSEK) → pscoco/psrzvo (VOLKRAJ). Escaños = nº de psrk con MANDAT = 'A'.

── Las trampas ──────────────────────────────────────────────────────────────

1. **El layout del zip cambia.** 2017 trae los CSV en la raíz, con `;` y cp1250.
   2021 y 2025 traen `csv/` (`;`, cp1250) y `csv_od/` (`,`, UTF-8, con el
   esquema CSVW `*.json` al lado). Se busca cada fichero por nombre en cualquier
   carpeta, prefiriendo `csv_od/`, y se detecta el separador por la cabecera.
   `cp1252` NO vale de respaldo: decodifica el cp1250 checo sin error y con las
   letras cambiadas (`Ž`→`Ţ`), por eso aquí la lista de codificaciones es propia.
2. **Los votos del extranjero.** El «municipio» 999997 (Zahraničí) suma ~28.000
   votos. Hasta 2021 `pscoco` le da el VOLKRAJ sorteado (2017 → 2, 2021 → 6).
   En 2025 `pscoco` trae VOLKRAJ VACÍO porque la reforma reparte sus 108 okrsky
   entre cuatro kraje (1, 2, 11, 14) y el kraj de cada uno está en
   `psrzvo.csv` por (OBEC, OKRSEK). Resolver solo por `pscoco` deja esos votos
   fuera (y `validar` no lo vería: ninguna suma de votos es conocida a priori).
   Comprobado contra `psrk.POCHLASU` (preferenciales por kraj): cuadra al voto.
3. **`TYP_FORM`.** `pst4` solo trae 1 (T/4) y `pst4p` solo 2 (anexo del T/4);
   el 3 (fila de suma) está documentado y, si apareciera, duplicaría. Se usan
   solo las filas 1 de `pst4` para el mapa de okrsky y toda fila de `pst4p`
   debe apuntar a una de ellas.
4. **KRAJ no es el ISO.** `psvolkr.KRAJ` es el NUMNUTS (`6100` Vysočina), que en
   `cnumnuts` es `CZ063`; el ISO 3166-2 es `CZ-63`. Regla: NUTS 3 `CZ0xx` → ISO
   `CZ-xx`. El mapa se construye de los datos y se contrasta con `VOLKRAJ_ISO`.
5. **Sigla.** `ZKRATKAK8` (pese al nombre, hasta 15 caracteres: «Nevolte Urza.cz»)
   es la sigla que publica el ČSÚ; se cae a `ZKRATKAK30` / `NAZEV_STRK` si viene
   vacía. Nombre = `NAZEVCELK`.
6. **Cuadres internos.** Σ votos == Σ `pst4.PL_HL_CELK` (votos válidos por mesa) y
   escaños por partido == `psrkl.POCMANDCR`; las tres elecciones cuadran exactas
   y se exige, porque un fallo del join no saltaría de otra forma.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from collections import Counter
from collections.abc import Sequence
from datetime import date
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
    entero,
    leer_csv,
    slug_eleccion,
)

SOURCE_ID = "csu_volby_ps"
AGENT_NAME = "cz_elecciones"
PARSER_VERSION = "1.0"
JURISDICCION = "CZ-PS"
#: Los kraje ya tienen geometría en el modelo (vía iso_3166_2): nada que bajar.
SOURCE_ID_GEOMETRIA = None

ESQUEMA_CIRC = "cz_volkraj"
ESCANOS_TOTALES = 200
N_KRAJE = 14
CARPETA_CACHE = "elecciones_cz"

URL_OPENDATA = "https://www.volby.cz/opendata/ps{anio}/ps{anio}_opendata.htm"

#: Primer día de votación de cada elección implementada.
FECHAS: dict[int, date] = {
    2017: date(2017, 10, 20),
    2021: date(2021, 10, 8),
    2025: date(2025, 10, 3),
}

#: VOLKRAJ → ISO 3166-2. Respaldo si `cnumnuts` no trae el NUTS y contraste si lo trae.
VOLKRAJ_ISO: dict[str, str] = {
    "1": "CZ-10",   # Hl. m. Praha
    "2": "CZ-20",   # Středočeský
    "3": "CZ-31",   # Jihočeský
    "4": "CZ-32",   # Plzeňský
    "5": "CZ-41",   # Karlovarský
    "6": "CZ-42",   # Ústecký
    "7": "CZ-51",   # Liberecký
    "8": "CZ-52",   # Královéhradecký
    "9": "CZ-53",   # Pardubický
    "10": "CZ-63",  # Vysočina
    "11": "CZ-64",  # Jihomoravský
    "12": "CZ-71",  # Olomoucký
    "13": "CZ-72",  # Zlínský
    "14": "CZ-80",  # Moravskoslezský
}

#: Codificaciones de los CSV del ČSÚ: UTF-8 en `csv_od/`, cp1250 en el resto.
ENCODINGS_CSU = ("utf-8-sig", "cp1250")

#: Clases de zip → regex del nombre. Grupo 1 = fecha de corte YYYYMMDD.
_RE_ZIP: dict[str, re.Pattern[str]] = {
    clase: re.compile(rf"PS(\d{{4}})_?{clase}_?(\d{{8}})_csv\.zip", re.IGNORECASE)
    for clase in ("data", "reg", "ciselniky")
}
_RE_HREF = re.compile(r"""href\s*=\s*["']([^"']+\.zip)["']""", re.IGNORECASE)
#: Fichero que identifica cada zip por su contenido (no por su nombre).
_FICHERO_CLAVE = {"data": "pst4p.csv", "reg": "psrk.csv", "ciselniky": "pscoco.csv"}
#: «Český statistický úřad na základě usnesení vlády ze dne 4. dubna 2012 č. 243 […]
#: zveřejňuje dostupná data […] v otevřených formátech […] dat.» (lleva puntos dentro).
_RE_LICENCIA = re.compile(r"Český statistický úřad na základě.{0,400}?zveřejňuje[^.]*\.")

OBEC_ZAHRANICI = "999997"


# ── Catálogo ─────────────────────────────────────────────────────────────────

def elecciones() -> dict[int, EleccionMeta]:
    return {
        anio: EleccionMeta(
            slug=slug_eleccion("cz", "ps", fecha),
            jurisdiccion_id=JURISDICCION,
            fecha=fecha,
            denominacion=f"Volby do Poslanecké sněmovny {anio}",
            escanos_totales=ESCANOS_TOTALES,
            source_id=SOURCE_ID,
            esquema_circ=ESQUEMA_CIRC,
            n_circunscripciones=N_KRAJE,
            escanos_tier1=ESCANOS_TOTALES,
        )
        for anio, fecha in FECHAS.items()
    }


# ── Descarga ─────────────────────────────────────────────────────────────────

def clasificar_zip(nombre: str, anio: int) -> tuple[str, str] | None:
    """`'PS2021_data_20211010_csv.zip'` → `('data', '20211010')`; None si no es
    uno de los tres zips CSV de ese año (XSD, xlsx, otro año…)."""
    base = nombre.rsplit("/", 1)[-1]
    for clase, patron in _RE_ZIP.items():
        m = patron.fullmatch(base)
        if m and int(m.group(1)) == anio:
            return clase, m.group(2)
    return None


def descubrir_zips(pagina_html: str, url_base: str, anio: int) -> dict[str, str]:
    """Devuelve `{clase: url absoluta}` de los tres zips CSV enlazados en la
    página de open data. Con varios de una clase (2021 trae dos `reg`) gana la
    fecha más alta. Lanza si falta alguna clase."""
    mejor: dict[str, tuple[str, str]] = {}
    for href in _RE_HREF.findall(pagina_html):
        href = html.unescape(href)
        clasificado = clasificar_zip(href, anio)
        if clasificado is None:
            continue
        clase, fecha = clasificado
        if clase not in mejor or fecha > mejor[clase][0]:
            mejor[clase] = (fecha, urljoin(url_base, href))
    faltan = sorted(set(_RE_ZIP) - set(mejor))
    if faltan:
        raise RuntimeError(
            f"la página de open data PS{anio} ({url_base}) no enlaza los zips CSV "
            f"{faltan}; enlaces .zip vistos: {_RE_HREF.findall(pagina_html)[:12]}"
        )
    return {clase: url for clase, (_, url) in mejor.items()}


def _desde_cache(carpeta: Path, anio: int) -> dict[str, Path]:
    """Zips ya bajados, por clase (la fecha más alta si hay varios)."""
    mejor: dict[str, tuple[str, Path]] = {}
    if not carpeta.is_dir():
        return {}
    for ruta in carpeta.iterdir():
        clasificado = clasificar_zip(ruta.name, anio)
        if clasificado is None or not ruta.is_file():
            continue
        clase, fecha = clasificado
        if clase not in mejor or fecha > mejor[clase][0]:
            mejor[clase] = (fecha, ruta)
    return {clase: ruta for clase, (_, ruta) in mejor.items()}


def _descarga_zip(url: str, content: bytes, status: int | None, headers: dict) -> Descarga:
    return Descarga(
        url=url,
        content=content,
        content_type=headers.get("Content-Type", "application/zip"),
        extension="zip",
        http_status=status,
        headers=headers,
    )


def descargar(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    """Baja (o lee de caché) la página de open data y sus tres zips CSV.

    Devuelve la página (`html`, evidencia de licencia y del descubrimiento) y los
    tres zips. Si los tres zips ya están en caché no se toca la red.
    """
    if anio not in FECHAS:
        raise ValueError(f"PS{anio}: no implementada (hay {sorted(FECHAS)})")
    carpeta = cache_dir / CARPETA_CACHE / str(anio)
    carpeta.mkdir(parents=True, exist_ok=True)
    descargas: list[Descarga] = []
    url_pagina = URL_OPENDATA.format(anio=anio)
    ruta_pagina = carpeta / f"ps{anio}_opendata.htm"

    en_cache = _desde_cache(carpeta, anio)
    urls: dict[str, str] = {}
    if set(en_cache) != set(_RE_ZIP):
        resp = session.get(url_pagina)
        ruta_pagina.write_bytes(resp.content)
        descargas.append(Descarga(
            url=resp.url, content=resp.content,
            content_type=resp.headers.get("Content-Type", "text/html"), extension="html",
            http_status=resp.status, headers=resp.headers,
        ))
        # Los hrefs son relativos: contra la URL FINAL (volby.gov.cz), no la pedida.
        urls = descubrir_zips(resp.content.decode("utf-8", errors="replace"), resp.url, anio)
    elif ruta_pagina.is_file():
        descargas.append(Descarga(
            url=url_pagina, content=ruta_pagina.read_bytes(), content_type="text/html",
            extension="html", http_status=None,
        ))

    for clase in _RE_ZIP:
        if clase in en_cache:
            ruta = en_cache[clase]
            descargas.append(_descarga_zip(
                urls.get(clase, f"{url_pagina.rsplit('/', 1)[0]}/{ruta.name}"),
                ruta.read_bytes(), None, {},
            ))
            continue
        url = urls[clase]
        resp = session.get(url)
        if not resp.content.startswith(b"PK\x03\x04"):
            raise RuntimeError(f"{url}: respondió {resp.status} con algo que no es un zip")
        (carpeta / url.rsplit("/", 1)[-1]).write_bytes(resp.content)
        descargas.append(_descarga_zip(resp.url, resp.content, resp.status, resp.headers))
    return descargas


def descargar_geometria(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    """Nada: los kraje ya están en el modelo con su iso_3166_2."""
    return []


def parse_geometria(descargas: Sequence[Descarga], anio: int) -> list[Forma]:
    return []


# ── Lectura de los zips ──────────────────────────────────────────────────────

def leer_csv_zip(zip_bytes: bytes, nombre: str) -> list[dict[str, str]]:
    """Lee `nombre` (p. ej. `pst4.csv`) de un zip del ČSÚ, esté en la raíz
    (2017), en `csv/` o en `csv_od/` (preferida: UTF-8 y con CSVW). Detecta el
    separador (`;` o `,`) por la cabecera."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        candidatos = [n for n in z.namelist() if n.rsplit("/", 1)[-1].lower() == nombre.lower()]
        if not candidatos:
            raise FileNotFoundError(f"el zip no trae {nombre}: {z.namelist()[:20]}")
        candidatos.sort(key=lambda n: (0 if "csv_od/" in n.lower() else 1, n))
        raw = z.read(candidatos[0])
    cabecera = raw.split(b"\n", 1)[0]
    sep = ";" if cabecera.count(b";") > cabecera.count(b",") else ","
    return leer_csv(raw, sep=sep, encodings=ENCODINGS_CSU)


def _contiene(zip_bytes: bytes, nombre: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            return any(n.rsplit("/", 1)[-1].lower() == nombre for n in z.namelist())
    except zipfile.BadZipFile:
        return False


def clasificar_descargas(descargas: Sequence[Descarga]) -> dict[str, bytes]:
    """`{clase: bytes}` de los tres zips, identificados por su CONTENIDO (el
    nombre del fichero ya lo valida `clasificar_zip`; aquí interesa no depender
    de él si el zip vino de la caché con otro nombre)."""
    zips: dict[str, bytes] = {}
    for d in descargas:
        if d.extension != "zip":
            continue
        for clase, fichero in _FICHERO_CLAVE.items():
            if clase not in zips and _contiene(d.content, fichero):
                zips[clase] = d.content
                break
    faltan = sorted(set(_FICHERO_CLAVE) - set(zips))
    if faltan:
        raise ValueError(f"faltan los zips {faltan} entre las descargas ({len(descargas)})")
    return zips


def _cod(s: str) -> str:
    """Código numérico normalizado ('07' → '7'); vacío se queda vacío."""
    n = entero(s)
    return "" if n is None else str(n)


# ── Parseo ───────────────────────────────────────────────────────────────────

def iso_de_nuts(nuts: str) -> str | None:
    """NUTS 3 checo → ISO 3166-2: `CZ063` → `CZ-63`, `CZ010` → `CZ-10`."""
    m = re.fullmatch(r"CZ0(\d{2})", nuts.strip().upper())
    return f"CZ-{m.group(1)}" if m else None


def mapa_kraje(
    psvolkr: list[dict[str, str]], cnumnuts: list[dict[str, str]]
) -> dict[str, tuple[str, str]]:
    """VOLKRAJ → (nombre, iso_3166_2). El ISO sale de `cnumnuts` vía
    `psvolkr.KRAJ` (NUMNUTS) y se contrasta con `VOLKRAJ_ISO`; si `cnumnuts` no
    lo trae, vale el respaldo."""
    nuts_por_numnuts = {_cod(r["NUMNUTS"]): r["NUTS"] for r in cnumnuts if r.get("NUTS")}
    kraje: dict[str, tuple[str, str]] = {}
    for r in psvolkr:
        volkraj = _cod(r["VOLKRAJ"])
        iso = iso_de_nuts(nuts_por_numnuts.get(_cod(r.get("KRAJ", "")), ""))
        respaldo = VOLKRAJ_ISO.get(volkraj)
        if iso is None:
            iso = respaldo
        elif respaldo is not None and iso != respaldo:
            raise ValueError(
                f"VOLKRAJ {volkraj} ({r['NAZVOLKRAJ']}): cnumnuts da {iso} y el mapa "
                f"estático {respaldo}"
            )
        if iso is None:
            raise ValueError(f"VOLKRAJ {volkraj} ({r['NAZVOLKRAJ']}): sin ISO 3166-2")
        kraje[volkraj] = (r["NAZVOLKRAJ"].strip(), iso)
    return kraje


def kraj_por_okrsek(
    pst4: list[dict[str, str]],
    pscoco: list[dict[str, str]],
    psrzvo: list[dict[str, str]] | None,
) -> tuple[dict[str, str], int]:
    """ID_OKRSKY → VOLKRAJ para las filas T/4 (TYP_FORM = 1) de `pst4`, y la suma
    de PL_HL_CELK (votos válidos) de esas mesas para cuadrar después.

    El kraj viene de `pscoco` por OBEC; si ahí está vacío (Zahraničí en 2025),
    de `psrzvo` por (OBEC, OKRSEK). Si no se resuelve, se lanza: un okrsek sin
    kraj serían votos perdidos en silencio.
    """
    kraj_obec = {_cod(r["OBEC"]): _cod(r["VOLKRAJ"]) for r in pscoco}
    kraj_zvo: dict[tuple[str, str], str] = {}
    for r in psrzvo or []:
        if r.get("VOLKRAJ", "").strip():
            kraj_zvo[(_cod(r["OBEC"]), _cod(r["OKRSEK"]))] = _cod(r["VOLKRAJ"])
    mapa: dict[str, str] = {}
    validos = 0
    sin_kraj: list[tuple[str, str]] = []
    for r in pst4:
        if _cod(r.get("TYP_FORM", "1")) != "1":
            continue
        obec, okrsek = _cod(r["OBEC"]), _cod(r["OKRSEK"])
        kraj = kraj_obec.get(obec) or kraj_zvo.get((obec, okrsek), "")
        if not kraj:
            sin_kraj.append((obec, okrsek))
            continue
        mapa[_cod(r["ID_OKRSKY"])] = kraj
        validos += entero(r.get("PL_HL_CELK")) or 0
    if sin_kraj:
        raise ValueError(
            f"{len(sin_kraj)} okrsky sin volební kraj ni en pscoco ni en psrzvo: "
            f"{sin_kraj[:6]}"
        )
    return mapa, validos


def votos_por_kraj(
    pst4p: list[dict[str, str]], kraj_okrsek: dict[str, str]
) -> dict[tuple[str, str], int]:
    """(VOLKRAJ, KSTRANA) → Σ POC_HLASU."""
    votos: Counter[tuple[str, str]] = Counter()
    huerfanos: list[str] = []
    for r in pst4p:
        kraj = kraj_okrsek.get(_cod(r["ID_OKRSKY"]))
        if kraj is None:
            huerfanos.append(r["ID_OKRSKY"])
            continue
        votos[(kraj, _cod(r["KSTRANA"]))] += entero(r["POC_HLASU"]) or 0
    if huerfanos:
        raise ValueError(
            f"{len(huerfanos)} filas de pst4p apuntan a okrsky sin T/4: "
            f"ID_OKRSKY {sorted(set(huerfanos))[:6]}"
        )
    return dict(votos)


def escanos_por_kraj(psrk: list[dict[str, str]]) -> dict[tuple[str, str], int]:
    """(VOLKRAJ, KSTRANA) → candidatos con MANDAT = 'A'."""
    escanos: Counter[tuple[str, str]] = Counter()
    for r in psrk:
        if r.get("MANDAT", "").strip().upper() == "A":
            escanos[(_cod(r["VOLKRAJ"]), _cod(r["KSTRANA"]))] += 1
    return dict(escanos)


def partidos_de(psrkl: list[dict[str, str]]) -> tuple[dict[str, Partido], dict[str, int]]:
    """KSTRANA → Partido, y KSTRANA → POCMANDCR (escaños declarados, para cuadrar).

    Dos candidaturas con la misma sigla (no ha pasado) se distinguen con el
    número de lista entre paréntesis, porque la sigla es la clave del partido."""
    partidos: dict[str, Partido] = {}
    declarados: dict[str, int] = {}
    vistas: Counter[str] = Counter(
        (r.get("ZKRATKAK8") or r.get("ZKRATKAK30") or r.get("NAZEV_STRK") or "").strip()
        for r in psrkl
    )
    for r in psrkl:
        kstrana = _cod(r["KSTRANA"])
        sigla = (r.get("ZKRATKAK8") or r.get("ZKRATKAK30") or r.get("NAZEV_STRK") or "").strip()
        if not sigla:
            raise ValueError(f"candidatura KSTRANA={kstrana} sin sigla ni nombre corto")
        if vistas[sigla] > 1:
            sigla = f"{sigla} ({kstrana})"
        nombre = (r.get("NAZEVCELK") or r.get("NAZEVPLNY") or r.get("NAZEV_STRK") or sigla)
        partidos[kstrana] = Partido(sigla=sigla, nombre=nombre.strip())
        declarados[kstrana] = entero(r.get("POCMANDCR")) or 0
    return partidos, declarados


def evidencia_licencia(descargas: Sequence[Descarga]) -> str:
    """La frase de la página de open data en la que el ČSÚ dice que publica los
    datos en formatos abiertos (Akční plán «Partnerství pro otevřené vládnutí»)."""
    for d in descargas:
        if d.extension != "html":
            continue
        texto = re.sub(r"<[^>]+>", " ", d.content.decode("utf-8", errors="replace"))
        texto = html.unescape(re.sub(r"\s+", " ", texto))
        m = _RE_LICENCIA.search(texto)
        if m:
            return m.group(0).strip()
    return ""


def parse(descargas: Sequence[Descarga], anio: int) -> Parseado:
    zips = clasificar_descargas(descargas)
    pst4 = leer_csv_zip(zips["data"], "pst4.csv")
    pst4p = leer_csv_zip(zips["data"], "pst4p.csv")
    psrk = leer_csv_zip(zips["reg"], "psrk.csv")
    psrkl = leer_csv_zip(zips["reg"], "psrkl.csv")
    pscoco = leer_csv_zip(zips["ciselniky"], "pscoco.csv")
    psvolkr = leer_csv_zip(zips["ciselniky"], "psvolkr.csv")
    cnumnuts = leer_csv_zip(zips["ciselniky"], "cnumnuts.csv")
    try:
        psrzvo = leer_csv_zip(zips["ciselniky"], "psrzvo.csv")
    except FileNotFoundError:
        psrzvo = None

    kraje = mapa_kraje(psvolkr, cnumnuts)
    kraj_okrsek, validos = kraj_por_okrsek(pst4, pscoco, psrzvo)
    votos = votos_por_kraj(pst4p, kraj_okrsek)
    escanos = escanos_por_kraj(psrk)
    partidos, declarados = partidos_de(psrkl)

    # Cuadres: votos contra el T/4 y escaños contra el registro de candidaturas.
    total_votos = sum(votos.values())
    if total_votos != validos:
        raise ValueError(
            f"PS{anio}: Σ POC_HLASU = {total_votos} pero Σ PL_HL_CELK = {validos}"
        )
    por_partido: Counter[str] = Counter()
    for (_, kstrana), n in escanos.items():
        por_partido[kstrana] += n
    desajustes = {
        k: (por_partido.get(k, 0), declarados.get(k, 0))
        for k in set(por_partido) | set(declarados)
        if por_partido.get(k, 0) != declarados.get(k, 0)
    }
    if desajustes:
        raise ValueError(
            f"PS{anio}: escaños contados (MANDAT=A) ≠ POCMANDCR por KSTRANA: {desajustes}"
        )
    desconocidos = sorted({k for _, k in votos} - set(partidos))
    if desconocidos:
        raise ValueError(f"PS{anio}: KSTRANA con votos y sin fila en psrkl: {desconocidos}")
    kraje_sin_ficha = sorted({k for k, _ in votos} - set(kraje), key=int)
    if kraje_sin_ficha:
        raise ValueError(f"PS{anio}: VOLKRAJ con votos y sin fila en psvolkr: {kraje_sin_ficha}")

    filas: list[Fila] = []
    claves = set(votos) | set(escanos)
    for kraj, kstrana in sorted(claves, key=lambda c: (int(c[0]), int(c[1]))):
        filas.append(Fila(
            circ_codigo=kraj,
            sigla=partidos[kstrana].sigla,
            votos=votos.get((kraj, kstrana), 0),
            escanos=escanos.get((kraj, kstrana), 0),
        ))
    escanos_kraj: Counter[str] = Counter()
    for (kraj, _), n in escanos.items():
        escanos_kraj[kraj] += n
    circunscripciones = [
        Circunscripcion(
            codigo=volkraj,
            nombre=nombre,
            tier=1,
            escanos=escanos_kraj.get(volkraj, 0),
            esquema_existente=("iso_3166_2", iso),
        )
        for volkraj, (nombre, iso) in sorted(kraje.items(), key=lambda kv: int(kv[0]))
    ]
    return Parseado(
        circunscripciones=circunscripciones,
        partidos=sorted(partidos.values(), key=lambda p: p.sigla),
        filas=filas,
        evidencia_licencia=evidencia_licencia(descargas),
    )


# Las elecciones de 2006, 2010 y 2013 también tienen open data
# (https://www.volby.cz/opendata/ps2013/ps2013_opendata.htm: PS2013_data_20230224_csv.zip,
# PS2013_reg_20230428_csv.zip, PS2013_cisel_20230224_csv.zip), publicados en 2023 con un
# layout propio (`cisel` en vez de `ciselniky`, otras columnas). Fuera de alcance.
