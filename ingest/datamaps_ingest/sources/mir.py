"""Parser de microdatos del Ministerio del Interior (formato fixed-width MIR).

Especificación basada en el README de:
  - JaimeObregon/infoelectoral
  - migonzalvar/consulta-resultado-electoral

Como el VPS no puede conectar directamente con infoelectoral.interior.gob.es,
descargamos los DAT crudos de mirrors públicos, uno por tipo de elección
(`MIRRORS`):
  - 02 Congreso: https://github.com/MiguelIbanezG/Prediccion-elecciones/tree/main/Datos_Mesas/
    (solo tiene el tipo 02, las 10 generales de 1996 a 2023, en `_MESA`).
  - 03 Senado, 04 municipales, 07 europeas: https://github.com/JaimeObregon/infoelectoral
    (`files/<tipo>/<clave>/`, los ZIP oficiales descomprimidos sin tocar, hasta 2019),
    con el commit fijado en `JAIME_SHA` para que una reescritura del repo no cambie
    los datos por debajo.
Lo que no está en ningún mirror (Senado 2023, europeas 2024, municipales 2023) se
carga desde el ZIP oficial bajado a mano (`leer_zip`).
"""

from __future__ import annotations

import io
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import requests

# Fuente de `raw.raw_sources` a la que pertenecen estos datos. El mirror de GitHub
# es solo el camino de descarga (el VPS no alcanza infoelectoral); el dataset, y
# por tanto la licencia y la atribución, siguen siendo los del Ministerio.
SOURCE_ID = "mir_infoelectoral_resultados"

# Formato del nombre del directorio: TT YYYY MM _MESA  →  '02202307_MESA'
#   TT = tipo elección (02 = Congreso, 03 = Senado, 04 = Municipales, ...)
MIRROR_BASE = (
    "https://raw.githubusercontent.com/MiguelIbanezG/Prediccion-elecciones/"
    "main/Datos_Mesas/{folder}/{file}"
)

# Tipos TT de FICHEROS.rtf que se cargan fuera del Congreso, y su carpeta en el
# mirror de JaimeObregon.
TIPOS_MIR: dict[str, str] = {
    "03": "senado",
    "04": "municipales",
    "07": "europeas",
}

#: Commit del mirror JaimeObregon/infoelectoral (2025-10-10). Se fija para que las
#: URLs apunten siempre a los mismos bytes.
JAIME_SHA = "c5d565178574a6b6e5b7b509265a9c45d804751b"
MIRROR_JAIME = (
    "https://raw.githubusercontent.com/JaimeObregon/infoelectoral/"
    + JAIME_SHA + "/files/{carpeta}/{clave}/{file}"
)

#: Mirror por tipo: '02' → MiguelIbanezG (_MESA), el resto → JaimeObregon (_MUNI).
MIRRORS: dict[str, str] = {"02": MIRROR_BASE, **{tt: MIRROR_JAIME for tt in TIPOS_MIR}}


#: ZIP oficial en el portal del Ministerio (el patrón de las listas de descarga del
#: mirror JaimeObregon, `assets/*.txt`). Es la URL de procedencia de un ZIP bajado a
#: mano con `scripts/download_infoelectoral.py --claves`.
URL_ZIP_OFICIAL = "https://infoelectoral.interior.gob.es/estaticos/docxl/apliextr/{clave}.zip"


def url_zip_oficial(clave: str) -> str:
    return URL_ZIP_OFICIAL.format(clave=clave)


def clave_zip(tipo: str, anio: int, mes: int, ambito: str = "MUNI") -> str:
    """('03', 2019, 11) → '03201911_MUNI', el nombre del ZIP oficial sin extensión."""
    return f"{tipo}{anio:04d}{mes:02d}_{ambito}"


def nombre_dat(nn: str, tipo: str, anio: int, mes: int) -> str:
    """('06', '03', 2019, 11) → '06031911.DAT'."""
    return f"{nn}{tipo}{anio % 100:02d}{mes:02d}.DAT"


def url_mirror(tipo: str, anio: int, mes: int, nn: str) -> str:
    """URL del DAT `nn` de una elección en su mirror (ver `MIRRORS`)."""
    file = nombre_dat(nn, tipo, anio, mes)
    if tipo == "02":
        return MIRROR_BASE.format(folder=folder_name(tipo, anio, mes), file=file)
    if tipo not in TIPOS_MIR:
        raise ValueError(f"tipo MIR sin mirror conocido: {tipo!r}")
    return MIRROR_JAIME.format(
        carpeta=TIPOS_MIR[tipo], clave=clave_zip(tipo, anio, mes), file=file
    )


def leer_zip(content: bytes) -> dict[str, bytes]:
    """Los DAT de un ZIP oficial, por nombre en mayúsculas ('06031911.DAT').

    Se ignoran FICHEROS.doc/.rtf y cualquier subcarpeta: el ZIP del Ministerio trae
    los DAT en la raíz, pero un ZIP rehecho a mano puede traerlos dentro de una."""
    out: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        for info in zf.infolist():
            nombre = info.filename.rsplit("/", 1)[-1].upper()
            if info.is_dir() or not nombre.endswith(".DAT"):
                continue
            out[nombre] = zf.read(info)
    return out


def lineas(content: bytes) -> Iterator[str]:
    """Las líneas de un DAT en memoria (ISO-8859-1), sin el salto de línea."""
    for raw in content.splitlines():
        yield raw.decode(_ENC).rstrip("\r\n")


# Archivos por elección. El segundo carácter de cada nombre (NN) coincide con TT.
MIR_FILES = {
    "candidaturas":      "03",  # 03TTYYMM.DAT → siglas + denominaciones
    "votos_municipio":   "06",  # 06TTYYMM.DAT → votos por candidatura y municipio
    "totales_ambito":    "07",  # 07TTYYMM.DAT → totales y magnitud por provincia (CERA)
    "votos_ambito":      "08",  # 08TTYYMM.DAT → votos y electos por candidatura y provincia
    "totales_mesa":      "09",  # 09TTYYMM.DAT → censo y participación por mesa
    "votos_mesa":        "10",  # 10TTYYMM.DAT → votos por candidatura por mesa
}


# ── Estructuras ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Candidatura:
    codigo: str                      # 6 dígitos
    sigla: str                       # limpio
    denominacion: str
    cabecera_provincial: str         # código padre a nivel provincial
    cabecera_autonomica: str
    cabecera_nacional: str           # código padre a nivel nacional


@dataclass
class ResultadoMesa:
    provincia: str          # 2 dígitos
    municipio: str          # 3 dígitos
    distrito: str
    seccion: str
    mesa: str
    candidatura: str        # código
    votos: int


@dataclass
class TotalesMesa:
    provincia: str
    municipio: str
    distrito: str
    seccion: str
    mesa: str
    censo: int
    votantes: int          # tomamos el 2º avance (más actualizado)
    votos_validos: int     # = candidaturas + blancos
    votos_blancos: int
    votos_nulos: int


# ── Descarga ─────────────────────────────────────────────────────────────────

def folder_name(tipo: str, anio: int, mes: int) -> str:
    """02 + 2023 + 07 → '02202307_MESA'."""
    return f"{tipo}{anio:04d}{mes:02d}_MESA"


def download_dat(tipo: str, anio: int, mes: int, kind: str, cache_dir: Path) -> Path:
    """Descarga (con caché en disco) un DAT del mirror MiguelIbanezG."""
    if kind not in MIR_FILES:
        raise ValueError(f"kind desconocido: {kind}")
    folder = folder_name(tipo, anio, mes)
    file = f"{MIR_FILES[kind]}{tipo}{anio % 100:02d}{mes:02d}.DAT"
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / folder / file
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        url = MIRROR_BASE.format(folder=folder, file=file)
        resp = requests.get(url, timeout=120)
        resp.raise_for_status()
        path.write_bytes(resp.content)
    return path


# ── Parsers (formato fixed-width, codificación ISO-8859-1) ───────────────────

_ENC = "iso-8859-1"


def _read_lines(path: Path) -> Iterator[str]:
    with path.open("rb") as f:
        for raw in f:
            yield raw.decode(_ENC).rstrip("\r\n")


def parse_candidaturas(path: Path) -> dict[str, Candidatura]:
    """Spec 03xxaamm: tipo(1-2) año(3-6) mes(7-8) codigo(9-14) siglas(15-64)
    denominacion(65-214) cab_prov(215-220) cab_auton(221-226) cab_nac(227-232)
    """
    return parse_candidaturas_lineas(_read_lines(path))


def parse_candidaturas_lineas(lines: Iterable[str]) -> dict[str, Candidatura]:
    """`parse_candidaturas` sobre líneas ya leídas (un DAT en memoria o de un ZIP)."""
    out: dict[str, Candidatura] = {}
    for line in lines:
        if len(line) < 232:
            continue
        codigo = line[8:14].strip()
        sigla = line[14:64].strip()
        denom = line[64:214].strip()
        cab_prov = line[214:220].strip()
        cab_auton = line[220:226].strip()
        cab_nac = line[226:232].strip()
        out[codigo] = Candidatura(
            codigo=codigo,
            sigla=sigla,
            denominacion=denom,
            cabecera_provincial=cab_prov,
            cabecera_autonomica=cab_auton,
            cabecera_nacional=cab_nac,
        )
    return out


def parse_totales_mesa(path: Path) -> Iterator[TotalesMesa]:
    """Spec 09xxaamm: provincia(12-13) municipio(14-16) distrito(17-18)
    seccion(19-22) mesa(23) censo_INE(24-30) blancos(66-72) nulos(73-79)
    candidaturas(80-86).

    Importante: los campos `votantes_1av/2av` son cifras intermedias del día
    de las elecciones (14h/18h). El total final de votantes es
    `candidaturas + blancos + nulos` (todo voto depositado acaba en una de
    esas tres categorías).
    """
    for line in _read_lines(path):
        if len(line) < 100:
            continue
        prov = line[11:13].strip()
        muni = line[13:16].strip()
        # Total nacional CERA: provincia=99
        if prov == "99":
            continue
        distrito = line[16:18].strip()
        seccion = line[18:22].strip()
        mesa = line[22:23].strip()
        try:
            censo = int(line[23:30] or 0)
            blancos = int(line[65:72] or 0)
            nulos = int(line[72:79] or 0)
            cand = int(line[79:86] or 0)
        except ValueError:
            continue
        votantes = cand + blancos + nulos
        yield TotalesMesa(
            provincia=prov, municipio=muni, distrito=distrito,
            seccion=seccion, mesa=mesa,
            censo=censo, votantes=votantes,
            votos_validos=cand + blancos,
            votos_blancos=blancos, votos_nulos=nulos,
        )


def parse_votos_mesa(path: Path) -> Iterator[ResultadoMesa]:
    """Spec 10xxaamm: provincia(12-13) municipio(14-16) distrito(17-18)
    seccion(19-22) mesa(23) codigo_candidatura(24-29) votos(30-36)
    """
    for line in _read_lines(path):
        if len(line) < 36:
            continue
        prov = line[11:13].strip()
        muni = line[13:16].strip()
        if prov == "99":
            continue
        distrito = line[16:18].strip()
        seccion = line[18:22].strip()
        mesa = line[22:23].strip()
        codigo = line[23:29].strip()
        try:
            votos = int(line[29:36] or 0)
        except ValueError:
            continue
        yield ResultadoMesa(
            provincia=prov, municipio=muni, distrito=distrito,
            seccion=seccion, mesa=mesa,
            candidatura=codigo, votos=votos,
        )


# ── Claves de mesa / sección ─────────────────────────────────────────────────

def cusec(r: ResultadoMesa | TotalesMesa) -> str:
    """Código de sección censal (CUSEC) = provincia(2)+municipio(3)+distrito(2)+sección(3)."""
    return f"{r.provincia}{r.municipio}{r.distrito}{r.seccion}"


def mesa_codigo(r: ResultadoMesa | TotalesMesa) -> str:
    """Código único de mesa = CUSEC + letra/dígito de mesa (p.ej. '0400101001A')."""
    return cusec(r) + r.mesa


# ── Agregaciones de utilidad ─────────────────────────────────────────────────

def aggregate_votos_mesa(
    votos: Iterator[ResultadoMesa],
) -> dict[tuple[str, str], int]:
    """(mesa_codigo, codigo_candidatura) → suma de votos (suma defensiva de duplicados)."""
    acc: dict[tuple[str, str], int] = defaultdict(int)
    for v in votos:
        acc[(mesa_codigo(v), v.candidatura)] += v.votos
    return dict(acc)


def totales_por_mesa(
    totales: Iterator[TotalesMesa],
) -> dict[str, TotalesMesa]:
    """mesa_codigo → TotalesMesa (registro de cada mesa; suma si hubiera duplicados)."""
    acc: dict[str, TotalesMesa] = {}
    for t in totales:
        k = mesa_codigo(t)
        if k in acc:
            cur = acc[k]
            acc[k] = TotalesMesa(
                provincia=cur.provincia, municipio=cur.municipio,
                distrito=cur.distrito, seccion=cur.seccion, mesa=cur.mesa,
                censo=cur.censo + t.censo,
                votantes=cur.votantes + t.votantes,
                votos_validos=cur.votos_validos + t.votos_validos,
                votos_blancos=cur.votos_blancos + t.votos_blancos,
                votos_nulos=cur.votos_nulos + t.votos_nulos,
            )
        else:
            acc[k] = t
    return acc


def votos_municipio_desde_mesa(
    votos_mesa: dict[tuple[str, str], int],
) -> dict[tuple[str, str, str], int]:
    """Deriva (provincia, municipio, candidatura) → votos a partir del dict por mesa.

    Evita re-parsear el DAT: mesa_codigo empieza por provincia(2)+municipio(3)."""
    acc: dict[tuple[str, str, str], int] = defaultdict(int)
    for (mc, cand), v in votos_mesa.items():
        acc[(mc[:2], mc[2:5], cand)] += v
    return dict(acc)


def totales_municipio_desde_mesa(
    totales_mesa: dict[str, TotalesMesa],
) -> dict[tuple[str, str], TotalesMesa]:
    """Deriva (provincia, municipio) → totales sumados a partir del dict por mesa."""
    return aggregate_totales_municipio(iter(totales_mesa.values()))


def aggregate_votos_municipio(
    votos: Iterator[ResultadoMesa],
) -> dict[tuple[str, str, str], int]:
    """(provincia, municipio, codigo_candidatura) → suma de votos."""
    acc: dict[tuple[str, str, str], int] = defaultdict(int)
    for v in votos:
        acc[(v.provincia, v.municipio, v.candidatura)] += v.votos
    return dict(acc)


def aggregate_votos_provincia(
    votos_mun: dict[tuple[str, str, str], int],
) -> dict[tuple[str, str], int]:
    """(provincia, codigo_candidatura) → suma de votos."""
    acc: dict[tuple[str, str], int] = defaultdict(int)
    for (prov, _muni, cand), v in votos_mun.items():
        acc[(prov, cand)] += v
    return dict(acc)


def aggregate_totales_municipio(
    totales: Iterator[TotalesMesa],
) -> dict[tuple[str, str], TotalesMesa]:
    """(provincia, municipio) → totales sumados de todas sus mesas."""
    acc: dict[tuple[str, str], TotalesMesa] = {}
    for t in totales:
        key = (t.provincia, t.municipio)
        if key in acc:
            cur = acc[key]
            acc[key] = TotalesMesa(
                provincia=cur.provincia, municipio=cur.municipio,
                distrito="", seccion="", mesa="",
                censo=cur.censo + t.censo,
                votantes=cur.votantes + t.votantes,
                votos_validos=cur.votos_validos + t.votos_validos,
                votos_blancos=cur.votos_blancos + t.votos_blancos,
                votos_nulos=cur.votos_nulos + t.votos_nulos,
            )
        else:
            acc[key] = t
    return acc
