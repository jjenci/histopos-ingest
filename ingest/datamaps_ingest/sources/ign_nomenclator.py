"""Fuente IGN/CNIG — Nomenclátor Geográfico de Municipios y Entidades de Población.

El NGMEP es la toponimia oficial por debajo del municipio: ~154.000 entidades de
población (capitales, entidades singulares y colectivas, diseminados…) con su
punto, su población y su altitud, más una ficha por municipio con su población y
**cuál de sus entidades es la capital**. No es una serie de indicadores: alimenta
`geo.entidad_poblacion`, `geo.municipio.poblacion` y
`geo.municipio.entidad_capital_id`, y desde ahí los asentamientos del modelo
único (`geo.entidad`). No lleva filas en `series_catalog.csv`.

Módulo puro: descarga y parseo, sin Postgres. La carga está en `load.py`.

── La descarga (y por qué hoy puede fallar) ─────────────────────────────────

La serie tiene UN fichero, `BD_Municipios-Entidades.zip` (~9,8 MB), que el Centro
de Descargas sirve por POST:

    POST …/CentroDescargas/archivosSerie   codSerie=NGMEN&codAgr=EGRNA&numPagina=1
         → HTML con id="linkDescDir_<secuencial>"        (hoy 9000004)
    POST …/CentroDescargas/descargaDir     secDescDirLA=<secuencial>
         → application/zip

Medido el 2026-09-13: el POST servía el ZIP en frío, sin cookies ni licencia que
aceptar, siempre que la petición llevara User-Agent (el de `net.PoliteSession`
basta; sin él el servidor cierra la conexión) y fuera POST (por GET, 403).

**Medido el 2026-10-05: ya no.** La página antepone un reCAPTCHA v3
(`preAutorizarDescarga` con un token de Google) y el mismo POST devuelve 200 con
una página HTML que dice «Error en el protocolo de descarga. No está autorizado».
El descubrimiento del secuencial sigue funcionando. Un captcha es la fuente
diciendo que quiere una persona delante, así que **no se sortea**: `descargar`
comprueba que lo que llega es un ZIP y, si no lo es, lanza
`DescargaNoAutorizadaError` con la instrucción de bajarlo a mano desde
`URL_SERIE` y pasarlo con `ingest-nomenclator --zip <fichero>`. El resto del
módulo no distingue de dónde salió el ZIP.

── El contenido ─────────────────────────────────────────────────────────────

    202603_NGMEP.mdb   Access. NO se abre: los CSV traen lo mismo. Su nombre ES
                       la vintage (YYYYMM → «2026-03»).
    ENTIDADES.csv      una fila por entidad de población   → geo.entidad_poblacion
    MUNICIPIOS.csv     población y capital por municipio   → geo.municipio
    PROVINCIAS.csv, EATIMS.csv, COMJURIDIC.csv, Memoria_NGMEP_*.pdf   no se cargan

Los CSV vienen en **cp1252**, separados por **`;`** y con **coma decimal**.

── Las trampas, todas silenciosas ───────────────────────────────────────────

1. **`TIPO` no se deduce del código.** El layout del código de 11 dígitos es
   prov(2)+mun(3)+colectiva(2)+singular(2)+núcleo(2), pero 349 filas lo rompen
   (60 «Capital de municipio» con núcleo `00`…). Se copia la columna tal cual.
2. **La capital no es `…000101`.** Es `MUNICIPIOS.COD_INE_CAPITAL`: València
   `46250` → `46250001401`; `46250000101` existe, pero es Benifaraig.
3. **`MUNICIPIOS.COD_INE` trae 11 dígitos** (el código de la entidad de tipo
   «Municipio», `01001000000`), no los 5 de `geo.municipio.codigo_ine`. Sin
   truncarlo no casa ni uno de los 8.132 municipios.
4. **Las coordenadas se leen por nombre de columna.** ENTIDADES y MUNICIPIOS
   traen `LONGITUD…;LATITUD…`; EATIMS las trae al revés.
5. **Coma decimal y cp1252.** `-2,512507724` solo es un `float` tras cambiar la
   coma; `utf-8` peta al decodificar y `latin-1` estropea la franja 0x80-0x9F.
6. **La altitud también puede traer decimales.** La carga del 2026-09-13 dejó
   1.307 filas de `geo.entidad_poblacion.altitud` con valores imposibles
   (71.709.381 m para una urbanización de Huesca), que es lo que sale de quitarle
   la coma a `717,09381` en vez de convertirla. (Inferido de la BD: el ZIP ya no
   se puede bajar para mirarlo.) Aquí la coma es decimal y se redondea al metro.
7. **`SUPRIMIDA_INE` / `DISCREPANTE_INE` son los textos `VERDADERO`/`FALSO`.**
   Se leen (son avisos del propio IGN de que su dato y el del INE difieren) pero
   `geo.entidad_poblacion` no tiene columna para ellos: no se filtran ni se
   guardan.
"""

from __future__ import annotations

import csv
import io
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..net import PoliteResponse, PoliteSession

SOURCE_ID = "ign_cnig_nomenclator"
AGENT_NAME = "ign_nomenclator"

BASE = "https://centrodedescargas.cnig.es/CentroDescargas/"
URL_SERIE = BASE + "nomenclator-geografico-municipios-entidades-poblacion"
URL_DESCARGA = BASE + "descargaDir"    # POST secDescDirLA=<secuencial>
URL_ARCHIVOS = BASE + "archivosSerie"  # POST codSerie=NGMEN&codAgr=EGRNA&numPagina=1
#: Solo respaldo: el secuencial se descubre en cada ejecución, porque si el IGN
#: renumera, una constante clavada rompería la ingesta sin diagnóstico.
SECUENCIAL_RESPALDO = "9000004"

NOMBRE_ZIP = "BD_Municipios-Entidades.zip"
CSV_ENTIDADES = "ENTIDADES.csv"
CSV_MUNICIPIOS = "MUNICIPIOS.csv"
CODIFICACION = "cp1252"

#: El tipo que repite el municipio como punto. No es un asentamiento: el modelo
#: único lo excluye (`081_backfill_entidad`, `load.sincronizar_asentamientos`).
TIPO_MUNICIPIO = "Municipio"
TIPO_CAPITAL = "Capital de municipio"

_RE_SECUENCIAL = re.compile(r'id="linkDescDir(?:Mov)?_(\d+)"')
_RE_VINTAGE = re.compile(r"(\d{4})(\d{2})_NGMEP\.mdb$", re.IGNORECASE)
_MAGIA_ZIP = b"PK\x03\x04"


class DescargaNoAutorizadaError(RuntimeError):
    """El CNIG respondió, pero no con el ZIP (hoy: reCAPTCHA delante de la descarga)."""


@dataclass(frozen=True)
class Entidad:
    """Una fila de ENTIDADES.csv."""

    codigo_ine: str            # 11 dígitos, con sus ceros
    nombre: str
    tipo: str                  # literal de TIPO, sin traducir ni deducir
    codigo_municipio: str      # INEMUNI, 5 dígitos
    poblacion: int | None
    altitud_m: int | None
    lon: float | None
    lat: float | None
    suprimida_ine: bool = False
    discrepante_ine: bool = False


@dataclass(frozen=True)
class MunicipioNgmep:
    """Una fila de MUNICIPIOS.csv."""

    codigo_ine: str            # 5 dígitos: COD_INE trae 11 y se trunca
    nombre: str                # informativo: NO se escribe en geo.municipio.nombre
    poblacion: int | None
    superficie_ha: float | None
    altitud_m: int | None
    codigo_capital: str | None  # COD_INE_CAPITAL, 11 dígitos


# ── Normalización de celdas (lógica pura) ─────────────────────────────────────


def codigo_entidad(crudo: str) -> str:
    """`CODIGOINE` / `COD_INE_CAPITAL` → 11 dígitos.

    Repone los ceros iniciales que se pierden si alguien abre el CSV con una hoja
    de cálculo (`1001000100` → `01001000100`). Lanza si no es un número o no cabe:
    un código mal formado no se adivina.
    """
    s = crudo.strip()
    if not s.isdigit() or len(s) > 11:
        raise ValueError(f"NGMEP: código de entidad inválido {crudo!r}")
    return s.zfill(11)


def codigo_municipio(crudo: str) -> str:
    """`INEMUNI` (5 dígitos) o `MUNICIPIOS.COD_INE` (11 dígitos) → 5 dígitos.

    `COD_INE` es el código de la entidad «Municipio» (`46250000000`): el municipio
    son sus cinco primeros dígitos. Con hasta 5 dígitos se trata como código
    municipal al que le faltan ceros (`1001` → `01001`); con más, como código de
    entidad al que le faltan ceros (`1001000000` → `01001`).
    """
    s = crudo.strip()
    if not s.isdigit() or len(s) > 11:
        raise ValueError(f"NGMEP: código de municipio inválido {crudo!r}")
    if len(s) <= 5:
        return s.zfill(5)
    return s.zfill(11)[:5]


def decimal(crudo: str | None) -> float | None:
    """Número con coma decimal → `float`. Vacío → `None`."""
    s = (crudo or "").strip()
    if not s:
        return None
    return float(s.replace(",", "."))


def entero(crudo: str | None) -> int | None:
    """Recuento → `int`. Vacío → `None`.

    Admite `2842` y `2842,0`, pero lanza con una parte decimal real: una
    población de 12,5 es una columna desplazada, no un dato que redondear.
    """
    v = decimal(crudo)
    if v is None:
        return None
    if v != int(v):
        raise ValueError(f"NGMEP: se esperaba un entero y llegó {crudo!r}")
    return int(v)


def altitud(crudo: str | None) -> int | None:
    """Altitud → metros enteros. `717,09381` → 717, no 71709381."""
    v = decimal(crudo)
    return None if v is None else round(v)


def booleano(crudo: str | None) -> bool:
    """`VERDADERO` / `FALSO` → `bool`. Vacío → `False`."""
    s = (crudo or "").strip().upper()
    if s in ("", "FALSO"):
        return False
    if s == "VERDADERO":
        return True
    raise ValueError(f"NGMEP: se esperaba VERDADERO/FALSO y llegó {crudo!r}")


def _columna(cabecera: list[str], prefijo: str) -> str:
    """La única columna que empieza por `prefijo` (las de coordenadas llevan el
    datum en el nombre: `LONGITUD_ETRS89_REGCAN95`). Por nombre, nunca por
    posición: el orden lon/lat cambia entre los ficheros del mismo ZIP."""
    hits = [c for c in cabecera if c.upper().startswith(prefijo)]
    if len(hits) != 1:
        raise ValueError(f"NGMEP: se esperaba una columna {prefijo}* y hay {hits} en {cabecera}")
    return hits[0]


def _coordenadas(
    fila: dict[str, str], col_lon: str, col_lat: str
) -> tuple[float | None, float | None]:
    lon, lat = decimal(fila.get(col_lon)), decimal(fila.get(col_lat))
    if lon is None or lat is None:
        return None, None
    if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
        raise ValueError(f"NGMEP: coordenadas fuera de rango lon={lon} lat={lat}")
    return lon, lat


def _filas(contenido: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """CSV del NGMEP (cp1252, `;`) → (cabecera, filas como dict)."""
    texto = contenido.decode(CODIFICACION)
    lector = csv.DictReader(io.StringIO(texto, newline=""), delimiter=";")
    cabecera = [c.strip() for c in (lector.fieldnames or [])]
    lector.fieldnames = cabecera
    filas = [f for f in lector if any(isinstance(v, str) and v.strip() for v in f.values())]
    return cabecera, filas


def _exigir(cabecera: list[str], columnas: tuple[str, ...], fichero: str) -> None:
    faltan = [c for c in columnas if c not in cabecera]
    if faltan:
        raise ValueError(f"NGMEP {fichero}: faltan las columnas {faltan}; trae {cabecera}")


def parse_entidades(contenido: bytes) -> list[Entidad]:
    """Bytes de ENTIDADES.csv → entidades, en el orden del fichero."""
    cabecera, filas = _filas(contenido)
    _exigir(cabecera, ("CODIGOINE", "NOMBRE", "TIPO", "POBLACION", "INEMUNI"), CSV_ENTIDADES)
    col_lon, col_lat = _columna(cabecera, "LONGITUD"), _columna(cabecera, "LATITUD")
    out: list[Entidad] = []
    for f in filas:
        lon, lat = _coordenadas(f, col_lon, col_lat)
        out.append(Entidad(
            codigo_ine=codigo_entidad(f["CODIGOINE"]),
            nombre=f["NOMBRE"].strip(),
            tipo=f["TIPO"].strip(),
            codigo_municipio=codigo_municipio(f["INEMUNI"]),
            poblacion=entero(f["POBLACION"]),
            altitud_m=altitud(f.get("ALTITUD")),
            lon=lon,
            lat=lat,
            suprimida_ine=booleano(f.get("SUPRIMIDA_INE")),
            discrepante_ine=booleano(f.get("DISCREPANTE_INE")),
        ))
    return out


def parse_municipios(contenido: bytes) -> list[MunicipioNgmep]:
    """Bytes de MUNICIPIOS.csv → municipios, en el orden del fichero."""
    cabecera, filas = _filas(contenido)
    _exigir(
        cabecera, ("COD_INE", "NOMBRE_ACTUAL", "POBLACION_MUNI", "COD_INE_CAPITAL"),
        CSV_MUNICIPIOS,
    )
    out: list[MunicipioNgmep] = []
    for f in filas:
        capital = (f["COD_INE_CAPITAL"] or "").strip()
        out.append(MunicipioNgmep(
            codigo_ine=codigo_municipio(f["COD_INE"]),
            nombre=f["NOMBRE_ACTUAL"].strip(),
            poblacion=entero(f["POBLACION_MUNI"]),
            superficie_ha=decimal(f.get("SUPERFICIE")),
            altitud_m=altitud(f.get("ALTITUD")),
            codigo_capital=codigo_entidad(capital) if capital else None,
        ))
    return out


# ── El ZIP ────────────────────────────────────────────────────────────────────


def es_zip(contenido: bytes) -> bool:
    """¿Empieza como un ZIP? El CNIG responde 200 también cuando NO autoriza la
    descarga (con una página HTML), así que el código HTTP no basta."""
    return contenido[:4] == _MAGIA_ZIP


def _entrada(zf: zipfile.ZipFile, nombre: str) -> bytes:
    """Lee una entrada por su nombre de fichero, esté o no dentro de una carpeta
    y sin distinguir mayúsculas."""
    for info in zf.infolist():
        if PurePosixPath(info.filename).name.lower() == nombre.lower():
            return zf.read(info)
    raise ValueError(f"NGMEP: el ZIP no trae {nombre}; trae {zf.namelist()}")


def vintage(zip_path: Path) -> str:
    """`YYYY-MM` de la edición, sacado del nombre del `.mdb` (`202603_NGMEP.mdb`).

    Es la única marca de versión que trae la descarga. Si no aparece, falla: una
    carga sin vintage no se puede citar.
    """
    with zipfile.ZipFile(zip_path) as zf:
        nombres = zf.namelist()
    for nombre in nombres:
        m = _RE_VINTAGE.search(nombre)
        if m and 1 <= int(m.group(2)) <= 12:
            return f"{m.group(1)}-{m.group(2)}"
    raise RuntimeError(f"NGMEP: no encuentro <YYYYMM>_NGMEP.mdb en el ZIP; trae {nombres}")


def leer_entidades(zip_path: Path) -> list[Entidad]:
    with zipfile.ZipFile(zip_path) as zf:
        return parse_entidades(_entrada(zf, CSV_ENTIDADES))


def leer_municipios(zip_path: Path) -> list[MunicipioNgmep]:
    with zipfile.ZipFile(zip_path) as zf:
        return parse_municipios(_entrada(zf, CSV_MUNICIPIOS))


# ── La red ────────────────────────────────────────────────────────────────────


def extraer_secuencial(html: str) -> str | None:
    """El secuencial del fichero en el HTML de `archivosSerie`, o `None`."""
    m = _RE_SECUENCIAL.search(html)
    return m.group(1) if m else None


def descubrir_secuencial(session: PoliteSession) -> str:
    """Pregunta al CNIG qué secuencial tiene hoy el fichero de la serie.

    Si la respuesta no lo trae (o la petición falla), devuelve
    `SECUENCIAL_RESPALDO` y lo avisa por stderr: es mejor intentar la descarga
    con el último valor conocido que no intentarla.
    """
    try:
        resp = session.post(
            URL_ARCHIVOS, data={"codSerie": "NGMEN", "codAgr": "EGRNA", "numPagina": "1"}
        )
        sec = extraer_secuencial(resp.content.decode("utf-8", errors="replace"))
    except Exception as exc:  # noqa: BLE001 — el respaldo existe para esto
        print(f"aviso: archivosSerie falló ({exc}); uso el secuencial de respaldo "
              f"{SECUENCIAL_RESPALDO}", file=sys.stderr)
        return SECUENCIAL_RESPALDO
    if sec is None:
        print("aviso: archivosSerie no trae ningún linkDescDir_<n>; uso el secuencial "
              f"de respaldo {SECUENCIAL_RESPALDO}", file=sys.stderr)
        return SECUENCIAL_RESPALDO
    return sec


def descargar(cache_dir: Path, session: PoliteSession) -> tuple[Path, PoliteResponse]:
    """Baja el ZIP y lo deja en `<cache_dir>/BD_Municipios-Entidades.zip`.

    Siempre descarga (no reutiliza la caché): la serie no publica vintages
    anteriores y la única forma de saber si hay edición nueva es bajarla. Devuelve
    la ruta y la respuesta (sus bytes y cabeceras van al raw lake).

    Lanza `DescargaNoAutorizadaError` si lo que llega no es un ZIP.
    """
    secuencial = descubrir_secuencial(session)
    resp = session.post(URL_DESCARGA, data={"secDescDirLA": secuencial})
    if not es_zip(resp.content):
        raise DescargaNoAutorizadaError(
            f"El CNIG no ha servido el ZIP del Nomenclátor (secuencial {secuencial}): "
            f"respondió {resp.status} con {len(resp.content)} bytes que no son un ZIP. "
            f"Desde 2026-10 la descarga directa va detrás de un reCAPTCHA. "
            f"Descarga {NOMBRE_ZIP} a mano desde {URL_SERIE} y vuelve a lanzar el "
            f"comando con --zip <ruta del fichero>."
        )
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / NOMBRE_ZIP
    path.write_bytes(resp.content)
    return path, resp
