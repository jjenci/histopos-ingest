"""Fuente Maddison Project Database (GGDC, Universidad de Groninga) — MPD 2023.

Dataset: DOI ``10.34894/INZBF2`` en Dataverse.nl, licencia **CC-BY 4.0**.
Contenido: PIB per cápita real y población de 169 países, del año **1 d.C. a 2022**.

Es la primera fuente del catálogo que NO es una API de datos: es un **fichero
Excel publicado en un repositorio de datos**. Eso cambia tres cosas respecto al
FMI, el Banco Mundial y Eurostat, y las tres están resueltas aquí para que el
pipeline no se entere:

── 1. El recurso se localiza por DOI, no por URL fija ────────────────────────
La URL de descarga real (`/api/access/datafile/421302`) lleva un **id numérico
interno de Dataverse**, no un identificador del proveedor. Por eso `fetch` va
primero a los metadatos del dataset por su DOI y de ahí saca el id del fichero:
el DOI es lo estable y lo citable, el id es un detalle de implementación del
repositorio. De paso, esos metadatos traen la fecha de publicación y el
**checksum SHA-1** de cada fichero.

── 2. La descarga se VERIFICA contra el checksum publicado ───────────────────
Dataverse declara el SHA-1 y el tamaño de cada fichero. Se comprueban antes de
parsear: una descarga truncada de un Excel no falla sola —el ZIP simplemente
tendría menos filas— y publicaría medio mundo sin dato, que es indistinguible de
"este país no tiene dato". Es el mismo criterio que el del Banco Mundial cuando
la API declara más filas de las que envía: una captura incompleta no se publica.

── 3. El blob del raw lake es una TRANSCRIPCIÓN de la hoja, no el .xlsx ──────
El pipeline guarda `resp.content` como snapshot y le calcula un `sha256`; además
mete los primeros 500 bytes en `raw_snapshots.content_sample`, que es una columna
de texto. Un .xlsx es un ZIP: sus primeros bytes llevan NUL, que Postgres no
admite en `text`. Así que el blob es —como en el Banco Mundial— un **documento
propio**: la hoja `Full data` transcrita a JSON estable byte a byte, con el DOI,
el nombre del fichero, su tamaño y sus checksums SHA-1 (el que declara el
proveedor) y SHA-256 (el que calculamos) dentro. El .xlsx original sigue siendo
recuperable y verificable con esos datos, y el snapshot sigue siendo idempotente:
dos capturas de los mismos datos dan el mismo hash.

La transcripción es COMPLETA: 131.144 filas, incluidas las ~108.000 en las que el
Excel no trae ningún valor (la hoja es el producto cartesiano país × año). Sin
ellas el blob bajaría de 8 MiB a 1,5 MiB, pero dejaría de ser una copia fiel de lo
que publicó el proveedor, que es justo lo que un snapshot promete.

── Lo que NO hace falta aquí ────────────────────────────────────────────────
No implementa `descubrir` (S0): el MPD no publica un catálogo legible por máquina
de sus variables. Son dos, y están en `catalogs/series_catalog.csv`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from ..pipeline import Huella, forma_json, hash_huella
from . import xlsx

BASE_URL = "https://dataverse.nl"

# DOI del dataset (MPD 2023). Una edición nueva del MPD será otro DOI, otro
# `source_id` y otro `dataset_version`: la regla "una fuente por vintage".
DOI = "doi:10.34894/INZBF2"

# Fichero del dataset que se ingiere. El dataset publica también un .dta (Stata)
# con los mismos datos; se toma el Excel porque es el que la página de la release
# ofrece primero y el que trae las hojas de notas y fuentes.
FICHERO = "mpd2023_web.xlsx"

# Hoja en formato largo (una fila por país y año). Las demás hojas del libro son
# las mismas cifras en formato ancho (`GDPpc`, `Population`), los agregados
# regionales y la documentación.
HOJA = "Full data"

# Cabecera esperada de la hoja. Se comprueba en la captura: si el proveedor
# reordena o renombra columnas en una edición futura, el parser tiene que fallar
# ruidosamente y no publicar la columna equivocada como si fuera la buena.
COLUMNAS = ("countrycode", "country", "region", "year", "gdppc", "pop")

# Las dos variables que el fichero publica, en el orden en que están en la hoja.
VARIABLES = {"gdppc": 4, "pop": 5}

# Serie DERIVADA (migración 048). El MPD no publica PIB total, y es lo que casi todo
# el mundo quiere mirar en una serie histórica. El producto de las dos columnas es
# EXACTO —no es una estimación nuestra— porque el per cápita del MPD es ese total
# dividido por esa población: mismo proveedor, mismos países, mismos años.
#
# No se publica como si lo observara el GGDC: la serie viaja con `derivacion`, el
# pipeline la marca `calculo='derivado'` y la ficha de procedencia enseña la fórmula
# en vez de decir "observado".
DERIVADA_PIB = "gdp"

# Operandos en códigos de INDICADOR (no de columna): es lo que la app sabe resolver
# para enseñar de dónde sale cada pieza. Son los códigos de cuando se acuñó la
# serie (047/048): `indicador_alias` los traduce desde las fusiones 088 y 138.
OPERANDOS_PIB = ["poblacion_historica", "pib_per_capita_ppa_2011"]
FORMULA_PIB = "población histórica × PIB per cápita real"


@dataclass(frozen=True)
class MaddisonDato:
    anyo: int
    periodo_codigo: str        # 'A' (anual): el MPD solo publica series anuales
    periodo: str               # etiqueta canónica: str(anyo)
    valor: float | None        # nunca None aquí (los huecos no generan dato)
    tipo_dato: str             # vacío: el MPD no marca provisional/estimado
    fecha: date | None         # None: dato anual sin fecha de referencia exacta


@dataclass
class MaddisonSerie:
    cod: str                     # serie_externa única en el proveedor: '{var}.{ISO3}'
    nombre: str
    unidad: str
    nivel: str                   # 'pais'
    codigo_ine: str | None       # ISO 3166-1 alpha-3 (join a world.country.iso_a3)
    metadata: dict[str, str]  # metadata (variante) — VACÍO, ver nota en `parse_variable`
    datos: list[MaddisonDato] = field(default_factory=list)
    # Solo en la serie derivada: cómo se calculó. El pipeline lo lee con `getattr`
    # y publica la serie como `calculo='derivado'` (ver `pipeline.Serie`).
    derivacion: dict[str, object] | None = None


# ── Lectura del .xlsx ─────────────────────────────────────────────────────────
# `xlsx.leer_hoja` es un lector mínimo compartido con `sources/hacienda.py`
# (ver `sources/xlsx.py`): sin dependencias nuevas, sin `openpyxl`.


# ── Captura ───────────────────────────────────────────────────────────────────


def dataset_url(doi: str = DOI) -> str:
    """URL de los metadatos del dataset (versión publicada), por DOI."""
    return f"{BASE_URL}/api/datasets/:persistentId/?persistentId={doi}"


def fichero_url(file_id: int) -> str:
    """URL de descarga de un fichero del dataset."""
    return f"{BASE_URL}/api/access/datafile/{file_id}"


def _localizar_fichero(payload: dict, nombre: str) -> dict:
    """Saca del JSON de Dataverse el fichero `nombre`: id, tamaño y checksum."""
    version = (payload.get("data") or {}).get("latestVersion") or {}
    for f in version.get("files") or []:
        df = f.get("dataFile") or {}
        if (df.get("filename") or "") == nombre:
            checksum = df.get("checksum") or {}
            return {
                "id": int(df.get("id")),
                "nombre": nombre,
                "bytes": int(df.get("filesize") or 0),
                "checksum_tipo": (checksum.get("type") or "").upper(),
                "checksum": (checksum.get("value") or "").lower(),
                "publicado": version.get("releaseTime") or "",
                "version": f"{version.get('versionNumber')}.{version.get('versionMinorNumber')}",
            }
    disponibles = [
        (f.get("dataFile") or {}).get("filename") for f in version.get("files") or []
    ]
    raise RuntimeError(f"Maddison: el dataset no publica {nombre!r}; hay {disponibles}")


def _verificar_descarga(content: bytes, ficha: dict) -> str:
    """Comprueba tamaño y checksum declarados. Devuelve el sha256 calculado.

    Una descarga truncada de un Excel no se delata sola: el ZIP se abre igual y
    la hoja simplemente trae menos países. Publicar eso llenaría el mapa de
    huecos indistinguibles de "sin dato".
    """
    if ficha["bytes"] and len(content) != ficha["bytes"]:
        raise RuntimeError(
            f"Maddison {ficha['nombre']}: el repositorio declara {ficha['bytes']} bytes "
            f"y se recibieron {len(content)}. Captura incompleta: no se publica."
        )
    if ficha["checksum_tipo"] == "SHA-1":
        got = hashlib.sha1(content).hexdigest()  # noqa: S324 - lo elige el proveedor
        if got != ficha["checksum"]:
            raise RuntimeError(
                f"Maddison {ficha['nombre']}: SHA-1 declarado {ficha['checksum']} "
                f"≠ calculado {got}. La descarga no es el fichero publicado."
            )
    return hashlib.sha256(content).hexdigest()


def _rectangular(fila: list[str | None]) -> list[str | None]:
    """Deja la fila con EXACTAMENTE una celda por columna declarada.

    Excel no escribe las celdas vacías del final, así que una fila sin `gdppc` ni
    `pop` llega con cuatro elementos en vez de seis. El blob se rellena aquí, y no
    en el parser, para que el documento del raw lake sea rectangular: quien lo lea
    después (hoy `parse_variable`, mañana una consulta suelta) puede indexar por
    columna sin comprobar la longitud de cada fila.
    """
    return [*fila[: len(COLUMNAS)], *[None] * (len(COLUMNAS) - len(fila))]


def transcribir(filas: list[list[str | None]], ficha: dict, *, doi: str, url: str) -> bytes:
    """Serializa la hoja como documento JSON ESTABLE byte a byte.

    `sort_keys` + separadores sin espacios hacen que dos capturas del mismo Excel
    produzcan el mismo `snapshot_hash`, que es de lo que depende la idempotencia
    del raw lake. La procedencia del fichero (DOI, nombre, tamaño, checksums)
    viaja dentro: es parte de la evidencia de la captura.
    """
    cabecera = tuple((c or "").strip() for c in filas[0][: len(COLUMNAS)]) if filas else ()
    if cabecera != COLUMNAS:
        raise RuntimeError(
            f"Maddison: la hoja {HOJA!r} tiene cabecera {cabecera} y se esperaba "
            f"{COLUMNAS}. El fichero ha cambiado de forma: revisar antes de publicar."
        )
    doc = {
        "doi": doi,
        "url": url,
        "hoja": HOJA,
        "columnas": list(COLUMNAS),
        "fichero": ficha,
        "filas": [_rectangular(f) for f in filas[1:]],
    }
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def fetch_full_data(
    session: PoliteSession, *, doi: str = DOI, fichero: str = FICHERO
) -> tuple[str, PoliteResponse, dict]:
    """Descarga el Excel del MPD y devuelve (url, respuesta sintética, blob).

    Dos peticiones: los metadatos del dataset (por DOI) y el fichero (por el id
    que aquellos declaran). La `PoliteResponse` devuelta NO es la del .xlsx: su
    `content` es la transcripción JSON, que es lo que el pipeline guarda como
    snapshot (ver la nota 3 de la cabecera del módulo).
    """
    meta_url = dataset_url(doi)
    meta_resp = session.get(meta_url)
    try:
        meta = json.loads(meta_resp.content.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Maddison: metadatos del dataset no son JSON ({exc})") from exc
    ficha = _localizar_fichero(meta, fichero)

    url = fichero_url(ficha["id"])
    resp = session.get(url)
    ficha["sha256"] = _verificar_descarga(resp.content, ficha)

    content = transcribir(xlsx.leer_hoja(resp.content, nombre=HOJA), ficha, doi=doi, url=url)
    sintetica = PoliteResponse(
        url=url, status=resp.status, content=content, headers=resp.headers
    )
    return url, sintetica, json.loads(content.decode("utf-8"))


# ── Parseo ────────────────────────────────────────────────────────────────────


def _num(texto: str | None) -> float | None:
    if texto is None or texto == "":
        return None
    try:
        return float(texto)
    except ValueError:
        return None


def parse_variable(
    payload: dict, variable: str, *, nombre: str, unidad: str
) -> list[MaddisonSerie]:
    """Convierte el blob en una serie por país para la variable pedida.

    Una fila del Excel trae las DOS variables (`gdppc` y `pop`); cada entrada del
    catálogo publica una, así que aquí se proyecta la columna que toca. Las filas
    sin valor en esa columna no producen observación: en esta hoja son el relleno
    del producto cartesiano país × año, no un "dato no disponible" declarado.

    `metadata` va VACÍO a propósito, aunque el MPD clasifique cada país en una
    región ('Western Europe', 'East Asia'…). `metadata` es el eje de VARIANTES de
    un indicador (sexo, grupo de edad…) y agrupa series de distintos territorios;
    meter ahí la región partiría el indicador en ocho variantes, una por región,
    que no es lo que ese eje significa. La región viaja en el blob y sigue siendo
    recuperable desde la captura.
    """
    if variable not in VARIABLES:
        raise ValueError(f"Maddison: variable {variable!r} desconocida; hay {sorted(VARIABLES)}")
    col = VARIABLES[variable]

    por_pais: dict[str, MaddisonSerie] = {}
    for fila in payload.get("filas") or []:
        codigo = (fila[0] or "").strip().upper()
        if not codigo:
            continue
        valor = _num(fila[col])
        if valor is None:
            continue
        if not fila[3]:
            # Un valor sin año no se puede colocar en ninguna serie. No se ignora en
            # silencio: significa que la hoja ha cambiado de forma.
            raise RuntimeError(f"Maddison: fila con {variable} y sin año: {fila!r}")
        anyo = int(float(fila[3]))
        serie = por_pais.get(codigo)
        if serie is None:
            pais = (fila[1] or "").strip()
            serie = MaddisonSerie(
                cod=f"{variable}.{codigo}",
                nombre=f"{nombre} · {pais}" if pais else nombre,
                unidad=unidad,
                nivel="pais",
                codigo_ine=codigo,
                metadata={},
            )
            por_pais[codigo] = serie
        serie.datos.append(
            MaddisonDato(
                anyo=anyo,
                periodo_codigo="A",
                periodo=str(anyo),
                valor=valor,
                tipo_dato="",
                fecha=None,
            )
        )

    for serie in por_pais.values():
        serie.datos.sort(key=lambda d: d.anyo)
    return [por_pais[k] for k in sorted(por_pais)]


def parse_producto(
    payload: dict, *, nombre: str, unidad: str, factor: float = 1.0
) -> list[MaddisonSerie]:
    """Serie DERIVADA: PIB total = población × PIB per cápita, país a país y año a año.

    Solo produce dato donde el fichero trae **las dos** columnas: con una sola no
    hay producto, y rellenar la que falte (interpolando, arrastrando el año
    anterior) sería inventar PIB donde el proveedor no dice nada. Por eso esta
    serie es más corta que sus dos operandos, y eso es lo correcto.

    El valor sale en **miles de dólares** —la población del MPD viene en miles— y
    es el catálogo quien lo lleva a millones con `factor_canonico`, como con
    cualquier otra unidad de proveedor. `factor` se recibe solo para dejarlo
    escrito en `derivacion`: la ficha de procedencia enseña la conversión aplicada
    en vez de que el usuario tenga que deducir por qué el número no es el producto
    crudo de los dos que ve.
    """
    derivacion = {
        "operacion": "producto",
        "operandos": OPERANDOS_PIB,
        "formula": FORMULA_PIB,
        "factor": factor,
    }
    col_gdppc, col_pop = VARIABLES["gdppc"], VARIABLES["pop"]

    por_pais: dict[str, MaddisonSerie] = {}
    for fila in payload.get("filas") or []:
        codigo = (fila[0] or "").strip().upper()
        if not codigo:
            continue
        gdppc, pop = _num(fila[col_gdppc]), _num(fila[col_pop])
        if gdppc is None or pop is None:
            continue
        anyo = int(float(fila[3]))
        serie = por_pais.get(codigo)
        if serie is None:
            pais = (fila[1] or "").strip()
            serie = MaddisonSerie(
                cod=f"{DERIVADA_PIB}.{codigo}",
                nombre=f"{nombre} · {pais}" if pais else nombre,
                unidad=unidad,
                nivel="pais",
                codigo_ine=codigo,
                metadata={},
                derivacion=derivacion,
            )
            por_pais[codigo] = serie
        serie.datos.append(
            MaddisonDato(
                anyo=anyo,
                periodo_codigo="A",
                periodo=str(anyo),
                valor=gdppc * pop,
                tipo_dato="",
                fecha=None,
            )
        )

    for serie in por_pais.values():
        serie.datos.sort(key=lambda d: d.anyo)
    return [por_pais[k] for k in sorted(por_pais)]


# ── Vigilancia (S1): ¿han tocado el release? ──────────────────────────────────


def huella_release(
    session: PoliteSession, *, doi: str = DOI, fichero: str = FICHERO
) -> Huella:
    """Mira los metadatos del dataset en Dataverse (una petición) SIN bajar el Excel.

    La huella es el checksum del fichero, el número de versión del dataset y su
    `releaseTime`: cualquiera de los tres cambia si el GGDC retoca el release. La forma
    son los nombres de los ficheros del dataset: si el Excel que ingerimos desaparece o
    cambia de nombre, es un cambio estructural (la huella cambia a la vez, con un valor
    propio de «ausente», para que no se tome por un release nuevo con datos).
    """
    resp = session.get(dataset_url(doi))
    try:
        meta = json.loads(resp.content.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Maddison: metadatos del dataset no son JSON ({exc})") from exc
    version = (meta.get("data") or {}).get("latestVersion") or {}
    nombres = sorted(
        str((f.get("dataFile") or {}).get("filename") or "") for f in version.get("files") or []
    )
    forma = forma_json({"ficheros": ",".join(nombres)})
    try:
        ficha = _localizar_fichero(meta, fichero)
    except RuntimeError:
        return Huella(
            metodo="release", valor=hash_huella("ausente", fichero, *nombres), forma=forma,
            http_status=resp.status, detalle={"fichero_ausente": fichero},
        )
    valor = hash_huella(
        ficha["checksum_tipo"], ficha["checksum"], ficha["version"], ficha["publicado"]
    )
    return Huella(
        metodo="release", valor=valor, por_serie={fichero: valor}, forma=forma,
        http_status=resp.status,
        detalle={"version": ficha["version"], "publicado": ficha["publicado"]},
    )
