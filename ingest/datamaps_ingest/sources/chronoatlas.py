"""ChronoAtlas: lo propio CC0 (eventos con sus fuentes) y sus cruces de identidad.

Solo se carga lo que ChronoAtlas ha escrito: 7 eventos, 5 fichas bibliográficas y los cruces entre
sus polities y las de Cliopatria y CShapes. Sus 62 polities y sus 3.246 nombres vienen TODOS de OHM,
que ya está en la interpretación por defecto, y sus copias de Cliopatria y CShapes están
simplificadas y recortadas: los adaptadores de esas fuentes bajan el original.

QUÉ ES UNA CAPTURA. ChronoAtlas no tiene releases, y un tarball de GitHub no es reproducible byte
a byte: se fija el commit y el sha256 de CADA fichero que se lee
(`catalogs/chronoatlas_ficheros.csv`), y da igual de dónde vengan. `Captura.contenido` es un
extracto JSON determinista con SOLO los ficheros CC0, porque el raw lake guarda un documento con una
licencia, y meter ahí los cruces sería poner CC0 a algo CC BY-NC-SA. Los cruces van aparte, como
`Anexo`: sus YAML, su LICENSE.md y un CSV por dataset, uno por licencia, sin mezclar nada
(`_licencia_de_anexos`). Un tar completo serían 106 MB con todas las geometrías NC-SA dentro, bajo
un documento CC0.

`--archivo` admite un tar (el de `git archive`, o el de GitHub con su carpeta de prefijo, también
comprimido): se leen del tar solo los ficheros del catálogo, sin extraer nada, y cada uno pasa por
su sha256. `--guardar` deja el extracto CC0, que no sirve de `--archivo`: le faltan los cruces.

POR QUÉ UNIDADES PROPIAS PARA LOS PARTICIPANTES. `hist-ohm-sync` funde polities y reapunta lo que
cuelga de ellas, y un evento colgado de una polity de OHM la haría cambiar por una fuente ajena.
Cada polity que participa en algún evento es una `Unidad` de esta fuente, sin lindes, con el nombre
mínimo que trae su fichero, y su identidad es una `hist.equivalencia`. Las otras 58 van al informe.

EL YAML. La imagen de la ingesta no trae PyYAML, y sumar una dependencia por 88 ficheros fijados no
compensa: `lee_yaml` entiende el subconjunto que usa ChronoAtlas y falla en lo demás. Medido contra
PyYAML sobre los ficheros YAML del commit fijado: mismo resultado (docs/ingesta-chronoatlas.md).
"""
from __future__ import annotations

import csv
import fnmatch
import io
import json
import re
import tarfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .. import hist_fuentes as hf
from ..fechas import Fecha
from ..hist_fuentes import (
    Anexo,
    Captura,
    Codigo,
    EvidenciaIdentidad,
    FilaInforme,
    Fuente,
    Lote,
    Nombre,
    Propuesta,
    Unidad,
    Vigencia,
    limpia_texto,
)
from ..ohm import ORDEN_PREC, Puntos, intervalo_edtf, puntos, vigencia_puntos

FUENTE = Fuente(
    source_id="chronoatlas",
    interpretacion="chronoatlas",
    titulo="ChronoAtlas",
    autor="chronoatlas contributors",
    url="https://github.com/chronoatlas-org/chronoatlas",
    licencia_spdx="CC0-1.0",
    atribucion="ChronoAtlas, datos propios CC0 1.0",
    esquema="chronoatlas",
    prefijo_src="chronoatlas:",
    nota="Solo sus datos propios CC0: eventos con fuentes y bibliografía. Sus cruces de identidad "
         "están en staging.hist_cruce, con la licencia de su carpeta.",
    casa_por_nombre=False,
)

CSV_FICHEROS = Path(__file__).resolve().parents[2] / "catalogs" / "chronoatlas_ficheros.csv"
#: De qué fuente del registro (`raw.raw_sources`) es cada ficha bibliográfica (186): patrón del
#: id de la ficha → `raw_source_id`. Una ficha que no casa con ninguno para la carga: su licencia
#: es la de esa fuente, y no se le pone una por defecto.
CSV_FICHAS_FUENTE = Path(__file__).resolve().parents[2] / "catalogs" / "hist_fichas_fuente.csv"
URL_CRUDA = "https://raw.githubusercontent.com/chronoatlas-org/chronoatlas/{commit}/{ruta}"
FORMATO_EXTRACTO = "chronoatlas-extracto/1"
LICENCIA_PROPIA = "CC0-1.0"
RUTA_LICENCIA = "data/LICENSE"
RUTA_RELACIONES_OHM = "data/imports/openhistoricalmap/assertions.yaml"
#: Una ficha sin `license` (el informe Lytton). `hist.source.license` no admite vacío ni «unknown»,
#: y lo que no dice la ficha no se inventa.
SIN_LICENCIA = "No declarada en la ficha de ChronoAtlas"
#: `hist.event_participant.role` es NOT NULL y ChronoAtlas no da papeles. `subject` es el único del
#: vocabulario que no afirma nada (ni firmó, ni venció): que lo diga la fuente, no nosotros.
PAPEL = "subject"
NOTA_PAPEL = "ChronoAtlas no da el papel: solo dice que toma parte."

#: Motivos del informe, además de los estándar.
MOTIVO_POLITY_SIN_EVENTO = "polity_copia_de_ohm_sin_evento"
MOTIVO_FICHA_DATASET = "ficha_de_dataset"
MOTIVO_SIN_FUENTES = "evento_sin_fuentes"
MOTIVO_SIN_TIPO = "evento_sin_tipo"
MOTIVO_SIN_ID = "evento_sin_id"
MOTIVO_FECHA = "fecha_no_interpretable"
MOTIVO_FECHA_RANGO = "fecha_anterior_a_la_que_cabe_en_date"
MOTIVO_ILEGIBLE = "fichero_ilegible"
MOTIVO_COPIA = "copia_de_otra_fuente"

#: ChronoAtlas no clasifica sus eventos y `hist.event.event_kind` es obligatorio: el tipo lo decide
#: DataMaps, a mano, y lo dice en la nota de TODOS (`_nota_de_evento`). El segundo valor es lo que
#: hay que añadir para no engañar a quien filtre por ese tipo. Un evento nuevo sin fila aquí va al
#: informe. El vocabulario no tiene un acto diplomático: lo menos malo es `recognition`.
TIPOS_EVENTO: dict[str, tuple[str, str]] = {
    "mukden-incident-1931": (
        "battle", "Tipo aproximado: el vocabulario no tiene un incidente armado."),
    "us-non-recognition-note-1932": (
        "recognition",
        "`recognition` dice de qué trata, no en qué sentido: es una nota de NO reconocimiento."),
    "manchukuo-proclaimed-1932": (
        "independence",
        "`independence` describe lo que se proclamó, no un juicio sobre su validez: el resumen "
        "recoge que China no la reconoció y lo que concluyó la Comisión de Encuesta."),
    "japan-manchukuo-protocol-1932": ("treaty", ""),
    "league-assembly-report-1933": (
        "recognition",
        "Tipo aproximado: el vocabulario no tiene el acto de un organismo internacional."),
    "japan-league-withdrawal-1933": (
        "recognition",
        "Tipo aproximado: el vocabulario no tiene la retirada de un organismo internacional."),
    "tangku-truce-1933": (
        "treaty", "Tipo aproximado: el vocabulario no tiene el armisticio."),
}
#: ChronoAtlas no da el tipo de sus polities. Las que no estén aquí, `dataset_unit`.
TIPOS_UNIDAD: dict[str, str] = {
    "china": "republic",
    "empire-of-japan": "empire",
    "manchukuo": "state",
    "united-states": "republic",
}
#: Lo que se deja fuera de `data/imports` a propósito, para que conste en el informe.
CARPETAS_NO_INGERIDAS: dict[str, str] = {
    "data/imports/cliopatria": "Geometrías y polities simplificadas: las carga "
                               "hist-cliopatria-sync desde el original.",
    "data/imports/cshapes-2-0": "Geometrías y polities simplificadas: las carga hist-cshapes-sync "
                                "desde el original.",
    "data/imports/openhistoricalmap": "Ya está en la interpretación por defecto.",
    "data/imports/natural-earth": "Mapa físico: no tiene polities.",
}


@dataclass(frozen=True)
class Carpeta:
    """Una carpeta de `data/imports` con cruces, y la licencia que heredan."""

    dataset: str               # `staging.hist_cruce.dataset`
    ruta: str
    licencia: str
    marca_licencia: str        # lo que su LICENSE.md tiene que decir, o no se sigue
    re_version: str            # la versión del dataset sobre la que se escribieron los cruces
    prefijo_version: str
    atribucion: str


CARPETAS: tuple[Carpeta, ...] = (
    Carpeta(
        "cliopatria", "data/imports/cliopatria", "CC-BY-4.0", "CC BY 4.0",
        r"version (\d+\.\d+\.\d+)", "cliopatria-v",
        "Cliopatria, Seshat Global History Databank, version {version} "
        "(https://github.com/Seshat-Global-History-Databank/cliopatria), licensed under CC BY 4.0 "
        "(https://creativecommons.org/licenses/by/4.0/). Cruces escritos por chronoatlas "
        "contributors; pasados a CSV por DataMaps."),
    Carpeta(
        "cshapes_2_0", "data/imports/cshapes-2-0", "CC-BY-NC-SA-4.0", "CC BY-NC-SA 4.0",
        r"CShapes (\d+\.\d+)", "cshapes-",
        "Schvitz, Guy, Seraina Rüegger, Luc Girardin, Lars-Erik Cederman, Nils Weidmann, and "
        "Kristian Skrede Gleditsch. 2022. \"Mapping The International System, 1886-2017: The "
        "CShapes {version} Dataset.\" Journal of Conflict Resolution 66(1): 144–61. Licensed under "
        "CC BY-NC-SA 4.0 (https://creativecommons.org/licenses/by-nc-sa/4.0/). Cruces escritos por "
        "chronoatlas contributors sobre esa codificación; pasados a CSV por DataMaps. Solo uso no "
        "comercial; lo derivado, con la misma licencia."),
)

#: Un nombre sin final dura hasta aquí, para comparar. Una fecha fija: no depende del día que sea.
_HORIZONTE = Fecha(2030).ordinal()
_RE_QID = re.compile(r"Q[1-9]\d*")
_RE_ANIO = re.compile(r"-?\d{4}")
_RE_ID_FICHA = re.compile(r"chronoatlas:(\S+)")


# ── Lo que lee `carga_extra` ──────────────────────────────────────────────────


@dataclass(frozen=True)
class Cita:
    ficha: str
    locator: str
    nota: str = ""


@dataclass(frozen=True)
class Evento:
    id: str
    titulo: str
    kind: str
    vigencia: Vigencia
    nota: str
    citas: tuple[Cita, ...]
    participantes: tuple[str, ...] = ()
    qid: str | None = None
    ruta: str = ""     # su fichero, que es su fila del informe


@dataclass(frozen=True)
class Ficha:
    id: str
    titulo: str
    autor: str | None
    anio: int | None
    url: str | None
    licencia: str
    atribucion: str
    nota: str          # empieza por `chronoatlas:<id>`: así la encuentran la recarga y el down


@dataclass(frozen=True)
class Cruce:
    """Una fila de `staging.hist_cruce` (`polity`, `ambito` y `atribucion` solo van al CSV)."""

    dataset: str
    ref_origen: str
    ref_destino: str
    tipo: str
    por_que: str
    desde: str
    hasta: str
    revisado: bool
    licencia: str
    fichero: str
    version: str
    polity: str = ""
    ambito: str = ""
    atribucion: str = ""
    #: Las referencias de la polity, por preferencia. `ref_destino` es la primera; `carga_extra`
    #: se queda con la primera que resuelva en la BD. El CSV no: no depende de la BD.
    candidatos: tuple[str, ...] = ()


# ── El subconjunto de YAML ────────────────────────────────────────────────────


class YamlNoAdmitido(ValueError):  # noqa: N818 - es una decisión, no un fallo de programa
    """El fichero usa algo fuera del subconjunto: mejor parar que leerlo mal."""


_RE_CLAVE = re.compile(r"([A-Za-z_][A-Za-z0-9_-]*):(?: +(.*))?$")
_RE_DQ = re.compile(r'"(?:[^"\\]|\\.)*"')
_RE_SQ = re.compile(r"'(?:[^']|'')*'")
_INDICADORES = frozenset("&*!|>%@`")


class _Lector:
    def __init__(self, texto: str) -> None:
        self.lineas = texto.splitlines()
        self.i = 0

    def _error(self, motivo: str) -> YamlNoAdmitido:
        return YamlNoAdmitido(f"línea {self.i + 1}: {motivo}")

    def _salta(self) -> None:
        while self.i < len(self.lineas):
            t = self.lineas[self.i].strip()
            if t and not t.startswith("#"):
                return
            self.i += 1

    def _sangria(self) -> int | None:
        self._salta()
        if self.i >= len(self.lineas):
            return None
        linea = self.lineas[self.i]
        if linea.lstrip(" ").startswith("\t"):
            raise self._error("tabulador en la sangría")
        return len(linea) - len(linea.lstrip(" "))

    def bloque(self, sangria: int) -> Any:
        linea = self.lineas[self.i]
        if linea[sangria:].startswith("- ") or linea[sangria:].rstrip() == "-":
            return self._lista(sangria)
        return self._mapa(sangria)

    def _lista(self, sangria: int) -> list[Any]:
        out: list[Any] = []
        while self._sangria() == sangria and self.lineas[self.i][sangria:].startswith("- "):
            resto = self.lineas[self.i][sangria + 2:]
            dentro = sangria + 2 + len(resto) - len(resto.lstrip(" "))
            if _RE_CLAVE.match(resto.strip()) and resto.lstrip()[0] not in "{[\"'":
                # `- clave: valor` es un mapa cuya primera clave está en esta misma línea.
                self.lineas[self.i] = " " * dentro + resto.lstrip(" ")
                out.append(self._mapa(dentro))
            else:
                out.append(self._escalar(resto.strip()))
                self.i += 1
        s = self._sangria()
        if s is not None and s > sangria:
            raise self._error("sangría inesperada tras una lista")
        return out

    def _mapa(self, sangria: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        while self._sangria() == sangria:
            linea = self.lineas[self.i][sangria:]
            if linea.startswith("- "):
                break
            m = _RE_CLAVE.match(linea.rstrip())
            if m is None:
                raise self._error(f"se esperaba «clave: valor»: {linea[:40]!r}")
            clave, valor = m[1], (m[2] or "").strip()
            if clave in out:
                raise self._error(f"clave repetida: {clave}")
            if valor == ">-":
                out[clave] = self._plegado(sangria)
            elif not valor or valor.startswith("#"):
                self.i += 1
                out[clave] = self._hijo(sangria)
            else:
                out[clave] = self._escalar(valor)
                self.i += 1
        s = self._sangria()
        if s is not None and s > sangria:
            raise self._error("sangría inesperada (¿un escalar de varias líneas?)")
        return out

    def _hijo(self, sangria: int) -> Any:
        s = self._sangria()
        if s is None or s < sangria:
            return None
        if s > sangria:
            return self.bloque(s)
        # La lista puede ir a la altura de su clave.
        return self._lista(s) if self.lineas[self.i][s:].startswith("- ") else None

    def _plegado(self, sangria: int) -> str:
        """`>-`: las líneas se unen con un espacio; una línea en blanco, un salto."""
        self.i += 1
        partes: list[str] = []
        blancas = 0
        while self.i < len(self.lineas):
            linea = self.lineas[self.i]
            if not linea.strip():
                blancas += 1
                self.i += 1
                continue
            if len(linea) - len(linea.lstrip(" ")) <= sangria:
                break
            if partes:
                partes.append("\n" * blancas if blancas else " ")
            partes.append(linea.strip())
            blancas = 0
            self.i += 1
        return "".join(partes)

    def _escalar(self, v: str) -> Any:
        if v.startswith('"'):
            m = _RE_DQ.match(v)
            if m is None or not _sin_resto(v[m.end():]):
                raise self._error(f"cadena mal cerrada: {v[:40]!r}")
            try:
                return json.loads(m[0])
            except ValueError as exc:
                raise self._error(f"escape no admitido: {m[0][:40]!r}") from exc
        if v.startswith("'"):
            m = _RE_SQ.match(v)
            if m is None or not _sin_resto(v[m.end():]):
                raise self._error(f"cadena mal cerrada: {v[:40]!r}")
            return m[0][1:-1].replace("''", "'")
        if v.startswith("[") or v.startswith("{"):
            return self._en_linea(v)
        return self._plano(v)

    def _plano(self, v: str) -> str:
        v = _sin_comentario(v)
        if not v or v[0] in _INDICADORES or ": " in v or v.endswith(":"):
            raise self._error(f"escalar no admitido: {v[:40]!r}")
        return v

    def _en_linea(self, v: str) -> Any:
        v = _sin_comentario(v)
        cierre = "]" if v[0] == "[" else "}"
        dentro = v[1:-1].strip()
        if not v.endswith(cierre) or any(x in dentro for x in "[]{}\"'"):
            raise self._error(f"colección en línea no admitida: {v[:40]!r}")
        trozos = [x.strip() for x in dentro.split(",")] if dentro else []
        if cierre == "]":
            return [self._plano(x) for x in trozos]
        out: dict[str, str] = {}
        for t in trozos:
            clave, sep, valor = t.partition(":")
            if not sep:
                raise self._error(f"mapa en línea no admitido: {v[:40]!r}")
            out[clave.strip()] = self._plano(valor.strip())
        return out


def _sin_comentario(v: str) -> str:
    i = v.find(" #")
    return (v if i < 0 else v[:i]).strip()


def _sin_resto(v: str) -> bool:
    v = v.strip()
    return not v or v.startswith("#")


def lee_yaml(texto: str) -> Any:
    """El subconjunto de YAML que escribe ChronoAtlas. Los escalares quedan como texto.

    Sin tipos a propósito: `year: 1932-10-01` y `from: 1949-12-08` siguen siendo lo que dice el
    fichero, y un nombre como `No` no se convierte en un booleano. Lo que no entiende (anclas,
    `|`, escalares planos de varias líneas…) es un `YamlNoAdmitido`, nunca un valor a medias.
    """
    lector = _Lector(texto)
    s = lector._sangria()
    if s is None:
        return None
    out = lector.bloque(s)
    if lector._sangria() is not None:
        raise lector._error("contenido tras el documento")
    return out


# ── Captura ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FicheroFijado:
    ruta: str
    sha256: str
    bytes: int
    licencia: str
    uso: str


def ficheros_fijados(path: Path | None = None) -> list[FicheroFijado]:
    with (path or CSV_FICHEROS).open(newline="", encoding="utf-8") as fh:
        return [FicheroFijado(r["ruta"], r["sha256"], int(r["bytes"]), r["licencia"], r["uso"])
                for r in csv.DictReader(fh)]


_RE_REGISTRO = re.compile(r"data/(events|sources|polities)/[^/]+\.yaml")
_USO_REGISTRO = {"events": "evento", "sources": "ficha", "polities": "polity"}
_USO_CRUCE = {"polity-crosswalk.yaml": "cruce", "crosswalk-reviewed.yaml": "ambito_cruce",
              "LICENSE.md": "licencia"}
_LICENCIAS_PROPIAS = frozenset({RUTA_LICENCIA, "data/README.md",
                                "data/imports/openhistoricalmap/LICENSE.md"})


def clasifica_ruta(ruta: str) -> tuple[str, str] | None:
    """(licencia, uso) de un fichero que este adaptador lee; `None` si no lee ese fichero.

    Es la lista de lo que se fija, y la única. La usan el generador del catálogo
    (`scripts/chronoatlas_catalogo.py`) y `_lee_tar`, que no deja pasar un fichero de estos que el
    catálogo no tenga. Nada más de `data/imports`: lo demás es copia de otras fuentes.
    """
    m = _RE_REGISTRO.fullmatch(ruta)
    if m:
        return LICENCIA_PROPIA, _USO_REGISTRO[m[1]]
    if ruta in _LICENCIAS_PROPIAS:
        return LICENCIA_PROPIA, "licencia"
    if ruta == RUTA_RELACIONES_OHM:
        return LICENCIA_PROPIA, "relaciones_ohm"
    carpeta, _, nombre = ruta.rpartition("/")
    for c in CARPETAS:
        if carpeta == c.ruta and nombre in _USO_CRUCE:
            return c.licencia, _USO_CRUCE[nombre]
    return None


def _miembros(tar: tarfile.TarFile) -> Iterable[tuple[str, tarfile.TarInfo]]:
    """(ruta dentro del repositorio, miembro). Se admite la carpeta de prefijo de GitHub.

    Solo si TODO cuelga de una carpeta: sin prefijo, `web/data/events/x.yaml` no es un evento.
    """
    miembros = [(m.name.removeprefix("./"), m) for m in tar.getmembers()]
    primeras = {n.partition("/")[0] for n, _ in miembros if n != "pax_global_header"}
    prefijo = f"{next(iter(primeras))}/" if len(primeras) == 1 and "data" not in primeras else ""
    return [(n.removeprefix(prefijo), m) for n, m in miembros if n.startswith(prefijo)]


def catalogo_de_tar(archivo: Path) -> list[FicheroFijado]:
    """Lo que iría en `catalogs/chronoatlas_ficheros.csv`, del tar de un commit. Sin extraer."""
    out: list[FicheroFijado] = []
    with tarfile.open(archivo, "r:*") as tar:
        for ruta, m in _miembros(tar):
            clase = clasifica_ruta(ruta)
            if clase is None:
                continue
            lector = tar.extractfile(m) if m.isreg() else None
            if lector is None:
                raise ValueError(f"chronoatlas: en el tar, {ruta} no es un fichero regular")
            contenido = lector.read()
            out.append(FicheroFijado(ruta, hf.sha256(contenido), len(contenido), *clase))
    return sorted(out, key=lambda f: f.ruta)


def catalogo_csv(filas: Iterable[FicheroFijado]) -> str:
    salida = io.StringIO(newline="")
    w = csv.writer(salida, lineterminator="\n")
    w.writerow(("ruta", "sha256", "bytes", "licencia", "uso"))
    w.writerows((f.ruta, f.sha256, f.bytes, f.licencia, f.uso) for f in filas)
    return salida.getvalue()


def _comprueba(fijado: FicheroFijado, contenido: bytes, version: str) -> None:
    real = hf.sha256(contenido)
    if real != fijado.sha256:
        raise hf.VersionNoFijada(
            f"chronoatlas: {fijado.ruta} tiene sha256 {real} y la versión fijada ({version}) "
            f"espera {fijado.sha256}. No se ingiere: revisa qué ha cambiado (licencia incluida) y "
            "actualiza catalogs/chronoatlas_ficheros.csv en una PR.")


def _lee_tar(archivo: Path, fijados: Sequence[FicheroFijado]) -> dict[str, bytes]:
    """Los ficheros del catálogo, y nada más. Sin extraer nada a disco.

    Un enlace simbólico o un tamaño que no es el fijado no se llegan a leer: el tar es un dato no
    confiable. Un evento, una ficha o una polity que el catálogo no tiene para la carga: si no, un
    fichero nuevo se perdería sin que nadie se enterase, porque aquí solo se busca lo catalogado.
    """
    por_ruta = {f.ruta: f for f in fijados}
    out: dict[str, bytes] = {}
    sin_catalogar: list[str] = []
    try:
        with tarfile.open(archivo, "r:*") as tar:
            for ruta, m in _miembros(tar):
                f = por_ruta.get(ruta)
                if f is None:
                    if clasifica_ruta(ruta) is not None:
                        sin_catalogar.append(ruta)
                    continue
                if ruta in out:
                    continue
                if not m.isreg() or m.size != f.bytes:
                    raise hf.VersionNoFijada(
                        f"chronoatlas: en el tar, {ruta} no es un fichero de {f.bytes} bytes")
                lector = tar.extractfile(m)
                if lector is None:
                    raise hf.VersionNoFijada(f"chronoatlas: {ruta} no se puede leer del tar")
                out[ruta] = lector.read()
    except tarfile.TarError as exc:
        raise ValueError(
            f"chronoatlas: {archivo} no es un tar ({exc}). --archivo espera el del commit fijado; "
            "lo que deja --guardar es solo el extracto CC0, sin los cruces.") from exc
    if sin_catalogar:
        raise hf.VersionNoFijada(
            f"chronoatlas: el tar trae {len(sin_catalogar)} ficheros que el catálogo no tiene, "
            f"p. ej. {sorted(sin_catalogar)[:3]}. No es el commit fijado: regenera el catálogo con "
            "scripts/chronoatlas_catalogo.py y revísalo en una PR.")
    faltan = sorted(set(por_ruta) - set(out))
    if faltan:
        raise hf.VersionNoFijada(f"chronoatlas: al tar le faltan {len(faltan)} ficheros fijados, "
                                 f"p. ej. {faltan[:3]}")
    return out


def capturar(session: Any, archivo: Path | None, extra: Sequence[Path] = ()) -> Captura:
    if extra:
        raise ValueError("chronoatlas no usa --archivo-extra: todo sale del tar o de la descarga")
    p = hf.pin(FUENTE.source_id, RUTA_LICENCIA)
    fijados = ficheros_fijados()
    if archivo is not None:
        crudos, http = _lee_tar(archivo, fijados), None
    else:
        crudos, http = {}, 200
        for f in fijados:
            crudos[f.ruta] = session.get(URL_CRUDA.format(commit=p.ref, ruta=f.ruta)).content
    return captura_de(crudos, fijados, p.ref, p.version, http)


def captura_de(crudos: Mapping[str, bytes], fijados: Sequence[FicheroFijado], commit: str,
               version: str, http_status: int | None = None) -> Captura:
    """De los ficheros en bruto a la captura. Pura: da los mismos bytes venga de donde venga."""
    extracto: dict[str, str] = {}
    anexos: dict[str, Anexo] = {}
    for f in fijados:
        contenido = crudos[f.ruta]
        _comprueba(f, contenido, version)
        if f.licencia == LICENCIA_PROPIA and f.ruta != RUTA_LICENCIA:
            extracto[f.ruta] = contenido.decode("utf-8")
        else:
            # data/LICENSE también: es lo que `ejecuta` exige ver, tal cual, con su sha256.
            anexos[f.ruta] = Anexo(contenido, URL_CRUDA.format(commit=commit, ruta=f.ruta),
                                   "text/plain; charset=utf-8", _extension(f.ruta), http_status)
    contenido = json.dumps(
        {"formato": FORMATO_EXTRACTO, "commit": commit, "ficheros": extracto},
        ensure_ascii=False, sort_keys=True, indent=0).encode("utf-8")
    cruces = _cruces(_lee_polities(extracto, [], Counter()), _relaciones_ohm(extracto)[0], anexos,
                     commit, Counter())
    for carpeta in CARPETAS:
        anexos[f"cruces-{carpeta.dataset}.csv"] = Anexo(
            cruces_csv([x for x in cruces if x.dataset == carpeta.dataset], commit),
            _url_csv(carpeta, commit), "text/csv; charset=utf-8", "csv", None)
    return Captura(contenido, f"{FUENTE.url}/tree/{commit}", "application/json", "json",
                   hf.sha256(contenido), http_status, anexos)


def _extension(ruta: str) -> str:
    sufijo = Path(ruta).suffix.lstrip(".")
    return sufijo or "txt"


def _url_csv(carpeta: Carpeta, commit: str) -> str:
    """No se descarga de aquí: lo deriva `cruces_csv`. Dice de qué fichero sale."""
    return URL_CRUDA.format(commit=commit, ruta=f"{carpeta.ruta}/polity-crosswalk.yaml") + "#csv"


COLUMNAS_CSV = ("dataset", "ref_origen", "ref_destino", "polity_chronoatlas", "tipo", "por_que",
                "desde", "hasta", "revisado", "ambito_revisado", "fichero", "version", "commit",
                "licencia", "atribucion")


def cruces_csv(cruces: Iterable[Cruce], commit: str) -> bytes:
    """Los cruces de UNA carpeta en CSV, con su licencia y su atribución en cada fila."""
    salida = io.StringIO(newline="")
    w = csv.writer(salida, lineterminator="\n")
    w.writerow(COLUMNAS_CSV)
    for x in cruces:
        w.writerow((x.dataset, x.ref_origen, x.ref_destino, x.polity, x.tipo, x.por_que, x.desde,
                    x.hasta, "true" if x.revisado else "false", x.ambito, x.fichero, x.version,
                    commit, x.licencia, x.atribucion))
    return salida.getvalue().encode("utf-8")


# ── Normalizador (puro) ───────────────────────────────────────────────────────


def _lista(valor: Any) -> list[Any]:
    return valor if isinstance(valor, list) else []


def _mapas(valor: Any) -> list[Mapping[str, Any]]:
    return [x for x in _lista(valor) if isinstance(x, dict)]


def _texto(valor: Any) -> str:
    return limpia_texto(valor) if isinstance(valor, str) else ""


def _qid(polity: Mapping[str, Any]) -> str | None:
    q = polity.get("wikidata")
    return q if isinstance(q, str) and _RE_QID.fullmatch(q) else None


def _relaciones_ohm(ficheros: Mapping[str, str]
                    ) -> tuple[dict[str, list[int]], dict[str, list[Any]]]:
    """Por polity: sus relaciones de OHM y sus afirmaciones. Es CC0 y de ahí sale la identidad."""
    relaciones: dict[str, list[int]] = defaultdict(list)
    afirmaciones: dict[str, list[Any]] = defaultdict(list)
    for a in _mapas(lee_yaml(ficheros.get(RUTA_RELACIONES_OHM, ""))):
        forma = str(a.get("shape", ""))
        if forma.startswith("ohm-r") and forma[5:].isdigit():
            relaciones[str(a.get("subject"))].append(int(forma[5:]))
            afirmaciones[str(a.get("subject"))].append(a)
    return ({k: sorted(set(v)) for k, v in relaciones.items()}, dict(afirmaciones))


def _vigencia_de_puntos(p: Puntos) -> Vigencia:
    return Vigencia(*p.pg(), p.precision)


def _fuera_de_rango(*fechas: Any) -> bool:
    """`fecha_pg` acota lo que no cabe en `date`: aquí eso no se guarda, va al informe."""
    return any(f is not None and f.recortada for f in fechas)


def vigencia_de_polity(afirmaciones: Iterable[Mapping[str, Any]]) -> tuple[Vigencia | None, str]:
    """La de sus relaciones de OHM. `ongoing` y `unknown` no cierran; el final ya es exclusivo."""
    lista: list[Puntos] = []
    for a in afirmaciones:
        fin = a.get("end")
        p = puntos({"start_date": a.get("start"),
                    "end_date": None if fin in ("ongoing", "unknown") else fin})
        if any(x.endswith("_ilegible") or x == "fechas_invertidas" for x in p.avisos):
            return None, MOTIVO_FECHA
        if "fecha_recortada" in p.avisos:
            return None, MOTIVO_FECHA_RANGO
        lista.append(p)
    if not lista:
        return Vigencia(None, None, None, None, "unknown"), ""
    return _vigencia_de_puntos(vigencia_puntos(lista)), ""


def vigencia_de_evento(valor: Any) -> tuple[Vigencia | None, str]:
    """EDTF con año astronómico (`0000` = 1 a. C.), como `date`. Final exclusivo: el día siguiente.

    Un evento de 1931 es «algún día de 1931»: lo posible es el año entero y lo cierto queda vacío
    (`hist.rango` da `empty` si empieza después de acabar), igual que en OHM.
    """
    if not isinstance(valor, str) or not valor.strip():
        return None, MOTIVO_FECHA
    a, sep, b = valor.partition("/")
    inicio, fin = intervalo_edtf(a), intervalo_edtf(b if sep else a)
    if inicio is None or fin is None or inicio.ini is None or fin.fin is None:
        return None, MOTIVO_FECHA
    if _fuera_de_rango(inicio.ini, inicio.fin, fin.ini, fin.fin):
        return None, MOTIVO_FECHA_RANGO
    if inicio.ini > fin.fin:
        return None, MOTIVO_FECHA
    precision = max(inicio.precision, fin.precision, key=lambda x: ORDEN_PREC[x])
    return Vigencia(inicio.ini.pg(), inicio.fin.pg(), fin.ini.mas(1).pg(), fin.fin.mas(1).pg(),
                    precision), ""


def _lee_mapa(texto: str, ruta: str, informe: list[FilaInforme]) -> dict[str, Any] | None:
    """Un fichero de un registro. Uno que no se entiende va al informe, no se lleva la carga."""
    try:
        d = lee_yaml(texto)
    except YamlNoAdmitido as exc:
        informe.append(FilaInforme(ruta, "rechazada", f"{MOTIVO_ILEGIBLE}: {exc}"[:200]))
        return None
    if not isinstance(d, dict):
        informe.append(FilaInforme(ruta, "rechazada", f"{MOTIVO_ILEGIBLE}: no es un mapa"))
        return None
    return d


def _lee_fichas(ficheros: Mapping[str, str], informe: list[FilaInforme],
                c: Counter) -> dict[str, Ficha]:
    fichas: dict[str, Ficha] = {}
    for ruta in sorted(r for r in ficheros if r.startswith("data/sources/")):
        c["fichas_leidas"] += 1
        d = _lee_mapa(ficheros[ruta], ruta, informe)
        if d is None:
            continue
        fid, titulo = _texto(d.get("id")), _texto(d.get("title"))
        if d.get("kind") == "dataset":
            informe.append(FilaInforme(ruta, "omitida", MOTIVO_FICHA_DATASET, nombre=titulo))
            continue
        if not fid or not titulo:
            informe.append(FilaInforme(ruta, "rechazada", "ficha_sin_id_o_titulo", nombre=titulo))
            continue
        anio = _RE_ANIO.match(str(d.get("year", "")))
        partes = [x for x in (f"chronoatlas:{fid} ({_texto(d.get('kind'))}).",
                              _texto(d.get("publisher")), _texto(d.get("notes"))) if x]
        fichas[fid] = Ficha(
            fid, titulo, ", ".join(_texto(a) for a in _lista(d.get("authors"))) or None,
            int(anio[0]) if anio else None, _texto(d.get("url")) or None,
            _texto(d.get("license")) or SIN_LICENCIA, _texto(d.get("attribution")),
            " ".join(partes))
        informe.append(FilaInforme(ruta, "cargada", nombre=titulo))
    return fichas


def _lee_eventos(ficheros: Mapping[str, str], fichas: Mapping[str, Ficha],
                 polities: Mapping[str, Any], informe: list[FilaInforme],
                 c: Counter) -> list[Evento]:
    eventos: list[Evento] = []
    for ruta in sorted(r for r in ficheros if r.startswith("data/events/")):
        c["eventos_leidos"] += 1
        d = _lee_mapa(ficheros[ruta], ruta, informe)
        if d is None:
            continue
        eid, titulo = _texto(d.get("id")), _texto(d.get("title"))
        if not eid or not titulo:
            informe.append(FilaInforme(ruta, "rechazada", MOTIVO_SIN_ID, nombre=titulo or None))
            continue
        tipo = TIPOS_EVENTO.get(eid)
        if tipo is None:
            informe.append(FilaInforme(ruta, "omitida", MOTIVO_SIN_TIPO, nombre=titulo))
            continue
        vigencia, motivo = vigencia_de_evento(d.get("date"))
        if vigencia is None:
            informe.append(FilaInforme(ruta, "omitida", motivo, nombre=titulo,
                                       detalle={"date": str(d.get("date"))}))
            continue
        citas: dict[tuple[str, str], Cita] = {}
        ajenas: list[str] = []
        for x in _mapas(d.get("sources")):
            ficha, locator = _texto(x.get("source")), _texto(x.get("locator"))
            if ficha in fichas and locator:
                citas.setdefault((ficha, locator), Cita(ficha, locator, _texto(x.get("note"))))
            else:
                ajenas.append(ficha)
        if not citas:
            informe.append(FilaInforme(ruta, "rechazada", MOTIVO_SIN_FUENTES, nombre=titulo,
                                       detalle={"citas_a_fichas_que_no_estan": ajenas}))
            continue
        participantes = [_texto(p) for p in _lista(d.get("polities"))]
        desconocidos = [p for p in participantes if p not in polities]
        detalle: dict[str, Any] = {}
        for clave, valor in (("citas_a_fichas_que_no_estan", ajenas),
                             ("participantes_desconocidos", desconocidos),
                             ("location", d.get("location"))):
            if valor:
                detalle[clave] = valor
        c["eventos_citas_ignoradas"] += len(ajenas)
        c["eventos_participantes_desconocidos"] += len(desconocidos)
        nota = _nota_de_evento(d, tipo)
        eventos.append(Evento(
            eid, titulo, tipo[0], vigencia, nota, tuple(citas.values()),
            tuple(dict.fromkeys(p for p in participantes if p in polities)),
            d["wikidata"] if _RE_QID.fullmatch(str(d.get("wikidata", ""))) else None, ruta))
        informe.append(FilaInforme(ruta, "cargada", nombre=titulo,
                                   start_earliest=vigencia.start_earliest,
                                   end_latest=vigencia.end_latest, detalle=detalle))
    return eventos


def _nota_de_evento(d: Mapping[str, Any], tipo: tuple[str, str]) -> str:
    """El resumen de ChronoAtlas, lo que no tiene columna (importancia y efectos) y el tipo.

    Los corchetes de `DataMaps` son nuestros y los de `ChronoAtlas`, suyos. El tipo siempre se dice
    de quién es: ChronoAtlas no lo da.

    `effects` no se enlaza con la linde de OHM (`hist.territory_shape.start_event_id`) porque eso
    sería escribir sobre una fila de la interpretación por defecto.
    """
    partes = [_texto(d.get("summary"))]
    if d.get("importance"):
        partes.append(f"[ChronoAtlas: importancia {_texto(d['importance'])} de 5]")
    efectos = [f"ohm_relation:{e[5:]}" for e in map(str, _lista(d.get("effects")))
               if e.startswith("ohm-r")]
    if efectos:
        partes.append(f"[ChronoAtlas: efectos en {', '.join(efectos)}]")
    kind, aclaracion = tipo
    partes.append(" ".join(x for x in (
        f"[DataMaps: tipo «{kind}» asignado a mano; ChronoAtlas no lo da.", aclaracion) if x) + "]")
    return " ".join(x for x in partes if x)


def _lee_polities(ficheros: Mapping[str, str], informe: list[FilaInforme],
                  c: Counter) -> dict[str, dict[str, Any]]:
    polities: dict[str, dict[str, Any]] = {}
    for ruta in sorted(r for r in ficheros if r.startswith("data/polities/")):
        c["polities_leidas"] += 1
        d = _lee_mapa(ficheros[ruta], ruta, informe)
        if d is None:
            continue
        pid = _texto(d.get("id"))
        if pid:
            polities[pid] = {**d, "_ruta": ruta}
    return polities


def _es_de_ohm(nombre: Mapping[str, Any]) -> bool:
    fuentes = [x.get("source") for x in _mapas(nombre.get("sources"))]
    return bool(fuentes) and all(x == "openhistoricalmap" for x in fuentes)


def _nombre_minimo(polity: Mapping[str, Any]) -> tuple[str, str] | None:
    """El nombre en inglés más largo en el tiempo; si no hay, el primero. Con (texto, lengua)."""
    nombres = [n for n in _mapas(polity.get("names")) if _texto(n.get("text"))]
    ingles = [n for n in nombres if n.get("lang") == "en"]
    if ingles:
        def dura(n: Mapping[str, Any]) -> tuple[int, str]:
            p = puntos({"start_date": n.get("start"), "end_date": n.get("end")})
            fin = p.fin_ord if p.fin_ord is not None else _HORIZONTE
            return (fin - p.ini_ord if p.ini_ord is not None else 0, _texto(n.get("text")))
        n = max(ingles, key=dura)
        return _texto(n.get("text")), "en"
    if not nombres:
        return None
    return _texto(nombres[0].get("text")), _texto(nombres[0].get("lang")) or "und"


def _unidades(eventos: Sequence[Evento], polities: Mapping[str, dict[str, Any]],
              relaciones: Mapping[str, list[int]], afirmaciones: Mapping[str, list[Any]],
              informe: list[FilaInforme], c: Counter
              ) -> tuple[list[Unidad], list[EvidenciaIdentidad], dict[str, dict[str, Any]]]:
    """Solo las polities de algún evento. El resto ya está en la interpretación por defecto."""
    participan = {p for ev in eventos for p in ev.participantes}
    unidades: list[Unidad] = []
    identidad: list[EvidenciaIdentidad] = []
    ohm: dict[str, dict[str, Any]] = {}
    for slug, d in sorted(polities.items()):
        ruta = d["_ruta"]
        nombres = [n for n in _mapas(d.get("names")) if _texto(n.get("text"))]
        de_ohm = [n for n in nombres if _es_de_ohm(n)]
        propios = [n for n in nombres if not _es_de_ohm(n)]
        c["nombres_de_ohm_no_reingeridos"] += len(de_ohm)
        c["nombres_propios"] += len(propios)
        if slug not in participan:
            c["nombres_propios_sin_unidad"] += len(propios)
            informe.append(FilaInforme(ruta, "omitida", MOTIVO_POLITY_SIN_EVENTO))
            continue
        vigencia, motivo = vigencia_de_polity(afirmaciones.get(slug, []))
        minimo = _nombre_minimo(d)
        if vigencia is None or minimo is None:
            informe.append(FilaInforme(ruta, "omitida", motivo or "polity_sin_nombre", unidad=None))
            continue
        lista = [Nombre(minimo[0], minimo[1], primario=True)] + [
            Nombre(_texto(n.get("text")), _texto(n.get("lang")) or None) for n in propios]
        rels = relaciones.get(slug, [])
        qid = _qid(d)
        unidades.append(Unidad(
            slug, lista, vigencia, TIPOS_UNIDAD.get(slug, "dataset_unit"),
            [Codigo("wikidata_fuente", qid, nota="Lo declara ChronoAtlas, que lo toma de OHM.")]
            if qid else [],
            f"Participante de eventos de ChronoAtlas, sin lindes. Nombre mínimo «{minimo[0]}» de "
            f"{ruta}, que ChronoAtlas toma de OHM; vigencia, la de sus relaciones de OHM. La "
            "identidad es su equivalencia, no esta fila."))
        informe.append(FilaInforme(ruta, "cargada", nombre=minimo[0], unidad=slug,
                                   start_earliest=vigencia.start_earliest,
                                   end_latest=vigencia.end_latest,
                                   detalle={"nombres_de_ohm_no_reingeridos": len(de_ohm),
                                            "nombres_propios": len(propios)}))
        ohm[slug] = {"qid": qid, "relaciones": rels}
        evidencia = evidencia_por_relacion(slug, qid, rels)
        if evidencia is not None:
            identidad.append(evidencia)
    return unidades, identidad, ohm


def _anota_sin_unidad(eventos: Sequence[Evento], unidades: Sequence[Unidad],
                      informe: Sequence[FilaInforme], c: Counter) -> None:
    """Un participante conocido cuya unidad se ha omitido no puede desaparecer del evento sin más.

    La polity ya va al informe, pero el evento constaría como cargado y entero, y podría quedarse
    sin ningún participante. `carga_extra` solo puede enlazar las unidades que hay.
    """
    claves = {u.clave for u in unidades}
    filas = {f.locator: f for f in informe}
    for ev in eventos:
        sin_unidad = [p for p in ev.participantes if p not in claves]
        if not sin_unidad:
            continue
        filas[ev.ruta].detalle["participantes_sin_unidad"] = sin_unidad
        c["eventos_participantes_sin_unidad"] += len(sin_unidad)
        c["eventos_sin_ningun_participante"] += len(sin_unidad) == len(ev.participantes)


def _lista_rel(relaciones: Iterable[int]) -> str:
    return ", ".join(map(str, relaciones))


def evidencia_por_relacion(slug: str, qid: str | None, relaciones: Sequence[int],
                           ausentes: Sequence[int] = ()) -> EvidenciaIdentidad | None:
    """Con la relación de número menor de `relaciones`, las que se pueden usar.

    Sin mirar la BD son todas las del fichero; `_casa_participantes` las reduce a las que resuelven
    y dice cuáles faltan en `ausentes`: la evidencia nunca apunta a una relación que no resuelve,
    porque `resuelve_identidad` la descartaría en silencio. El QID solo, sin ninguna relación, no
    se contrasta aquí contra nada.
    """
    if relaciones:
        falta = f" No están en la BD: {_lista_rel(ausentes)}." if ausentes else ""
        return EvidenciaIdentidad(
            slug, f"ohm_relation:{relaciones[0]}", "cruce_chronoatlas",
            f"ChronoAtlas forma esta polity con las relaciones de OHM {_lista_rel(relaciones)}."
            f"{falta}", licencia=LICENCIA_PROPIA)
    if qid:
        por_que = (f"sus relaciones de OHM ({_lista_rel(ausentes)}) no están en la BD, y nada lo "
                   "contrasta" if ausentes else "sin ninguna relación de OHM que lo contraste")
        return EvidenciaIdentidad(
            slug, f"wikidata:{qid}", "cruce_chronoatlas",
            f"ChronoAtlas declara {qid}, {por_que}.",
            licencia=LICENCIA_PROPIA, confidence="possible")
    return None


def candidatos_destino(polity: str, polities: Mapping[str, Mapping[str, Any]],
                       relaciones: Mapping[str, Sequence[int]]) -> tuple[str, ...]:
    """Las referencias de una polity de ChronoAtlas, por preferencia: el QID y sus relaciones."""
    d = polities.get(polity)
    if d is None:
        return ()  # `cliopatria-<slug>`, o algo que ya no está en data/polities
    qid = _qid(d)
    return (*([f"wikidata:{qid}"] if qid else []),
            *(f"ohm_relation:{r}" for r in relaciones.get(polity, ())))


def ref_destino(polity: str, polities: Mapping[str, Mapping[str, Any]],
                relaciones: Mapping[str, Sequence[int]]) -> str:
    """El contrato de `staging.hist_cruce`: `wikidata:Q…`, `ohm_relation:N` o el identificador.

    Con varias relaciones, la de número menor: todas son de la misma polity (medido contra `hist`:
    las 62 polities de ChronoAtlas resuelven a una sola polity por defecto cada una) y así no
    cambia entre cargas. Sin mirar la BD: `_resuelve_destinos` lo corrige si esta no resuelve.
    """
    candidatos = candidatos_destino(polity, polities, relaciones)
    return candidatos[0] if candidatos else polity


def _ambitos(texto: str) -> dict[str, list[dict[str, Any]]]:
    """Los ámbitos revisados, por mapa contra el que se revisaron."""
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in _mapas(lee_yaml(texto)):
        out[_texto(a.get("map"))].append(
            {k: a.get(k) for k in ("area", "from", "until", "reviewed", "map")})
    return out


def _version_de_carpeta(carpeta: Carpeta, anexos: Mapping[str, Anexo]) -> str:
    """La versión del dataset sobre la que se escribieron los cruces, de su LICENSE.md.

    Importa: la tubería carga Cliopatria v0.2.1 y estos cruces hablan de la v0.2.0.
    """
    licencia = anexos[f"{carpeta.ruta}/LICENSE.md"].contenido.decode("utf-8")
    if carpeta.marca_licencia not in licencia:
        raise ValueError(f"{carpeta.ruta}/LICENSE.md ya no dice {carpeta.marca_licencia}: "
                         "los cruces no se publican sin saber su licencia")
    m = re.search(carpeta.re_version, licencia)
    if m is None:
        raise ValueError(f"{carpeta.ruta}/LICENSE.md no dice la versión del dataset")
    return m[1]


def _cruces(polities: Mapping[str, Mapping[str, Any]], relaciones: Mapping[str, Sequence[int]],
            anexos: Mapping[str, Anexo], commit: str, c: Counter) -> list[Cruce]:
    out: dict[tuple[str, ...], Cruce] = {}
    for carpeta in CARPETAS:
        fichero = f"{carpeta.ruta}/polity-crosswalk.yaml"
        version_dataset = _version_de_carpeta(carpeta, anexos)
        version = f"{commit[:7]}/{carpeta.prefijo_version}{version_dataset}"
        atribucion = carpeta.atribucion.format(version=version_dataset)
        ambitos = _ambitos(anexos[f"{carpeta.ruta}/crosswalk-reviewed.yaml"].contenido.decode())
        n = 0
        for u in _lista(lee_yaml(anexos[fichero].contenido.decode("utf-8"))):
            for m in u["matches"]:
                n += 1
                polity = m["polity"]
                destino = ref_destino(polity, polities, relaciones)
                candidatos = candidatos_destino(polity, polities, relaciones)
                mapa = "cliopatria" if polity.startswith("cliopatria-") else "openhistoricalmap"
                revisado = ambitos.get(mapa, [])
                k = (fichero, u["unit"], destino, m["kind"], _texto(m.get("from")),
                     _texto(m.get("until")))
                por_que = _texto(m.get("why"))
                previo = out.get(k)
                if previo is not None:
                    # Dos polities de ChronoAtlas con la misma referencia: una fila, dos porqués.
                    c["cruces_fundidos"] += 1
                    por_que = _funde_por_que(previo.por_que, por_que)
                    candidatos = tuple(dict.fromkeys((*previo.candidatos, *candidatos)))
                out[k] = Cruce(carpeta.dataset, u["unit"], destino, m["kind"], por_que, k[4], k[5],
                               bool(revisado), carpeta.licencia, fichero, version, polity,
                               json.dumps(revisado, ensure_ascii=False, sort_keys=True)
                               if revisado else "", atribucion, candidatos)
                _cuenta_cruce(destino, por_que, polity, c)
        if not n:
            raise ValueError(f"{fichero} sin enlaces: el formato ha cambiado")
        c[f"cruces_leidos:{carpeta.dataset}"] += n
    return list(out.values())


def _funde_por_que(a: str, b: str) -> str:
    return " · ".join(x for x in (a, b) if x)


def _cuenta_cruce(destino: str, por_que: str, polity: str, c: Counter) -> None:
    if destino.startswith("wikidata:"):
        c["cruces_a_wikidata"] += 1
    elif destino.startswith("ohm_relation:"):
        c["cruces_a_ohm_relation"] += 1
    elif polity.startswith("cliopatria-"):
        c["cruces_a_cliopatria"] += 1
    else:
        c["cruces_sin_resolver"] += 1
    c["cruces_sin_por_que"] += not por_que


def normaliza(captura: Captura) -> Lote:
    """Del extracto y los anexos al lote. Puro: sin BD ni red."""
    datos = json.loads(captura.contenido)
    if datos.get("formato") != FORMATO_EXTRACTO:
        raise ValueError(f"chronoatlas: formato de extracto {datos.get('formato')!r}")
    ficheros: dict[str, str] = datos["ficheros"]
    commit: str = datos["commit"]
    c: Counter = Counter()
    informe: list[FilaInforme] = []
    fichas = _lee_fichas(ficheros, informe, c)
    polities = _lee_polities(ficheros, informe, c)
    eventos = _lee_eventos(ficheros, fichas, polities, informe, c)
    relaciones, afirmaciones = _relaciones_ohm(ficheros)
    unidades, identidad, ohm = _unidades(eventos, polities, relaciones, afirmaciones, informe, c)
    _anota_sin_unidad(eventos, unidades, informe, c)
    cruces = _cruces(polities, relaciones, captura.extra, commit, c)
    for ruta, por_que in CARPETAS_NO_INGERIDAS.items():
        informe.append(FilaInforme(ruta, "omitida", MOTIVO_COPIA, detalle={"por_que": por_que}))
    for carpeta in CARPETAS:
        ruta = f"{carpeta.ruta}/polity-crosswalk.yaml"
        informe.append(FilaInforme(ruta, "cargada", detalle={
            "tabla": "staging.hist_cruce", "licencia": carpeta.licencia,
            "filas": sum(x.dataset == carpeta.dataset for x in cruces)}))
    anexos = [_licencia_de_anexo(n, a, captura.extra) for n, a in sorted(captura.extra.items())]
    extra: dict[str, Any] = {}
    if eventos or fichas or cruces:
        extra = {"eventos": eventos, "fichas": list(fichas.values()), "cruces": cruces,
                 "anexos": anexos, "ohm": ohm}
    p = hf.pin(FUENTE.source_id, RUTA_LICENCIA)
    return Lote(
        unidades=unidades, informe=informe, identidad=identidad, contadores=c,
        version=p.version, extra=extra,
        version_ref={"commit": commit, "sha256_extracto": captura.sha256,
                     "ficheros_fijados": len(ficheros) + len(captura.extra) - len(CARPETAS),
                     "version_fijada": p.version})


def _licencia_de_anexo(nombre: str, anexo: Anexo, anexos: Mapping[str, Anexo]) -> dict[str, str]:
    """La licencia y la atribución que le corresponden en el raw lake (`_licencia_de_anexos`)."""
    for carpeta in CARPETAS:
        if nombre.startswith(f"{carpeta.ruta}/") or nombre == f"cruces-{carpeta.dataset}.csv":
            return {"url": anexo.url, "licencia": carpeta.licencia, "atribucion":
                    carpeta.atribucion.format(version=_version_de_carpeta(carpeta, anexos))}
    return {"url": anexo.url, "licencia": LICENCIA_PROPIA, "atribucion": FUENTE.atribucion}


# ── carga_extra ───────────────────────────────────────────────────────────────

#: `hist_fuentes.CONTADORES_DE_CAMBIO` no conoce lo de `carga_extra`: sin esto, un segundo run que
#: cambiase un evento o un cruce saldría como «sin cambios».
CONTADORES_DE_CAMBIO_EXTRA = (
    "fichas_nuevas", "fichas_cambiadas", "fichas_borradas", "citas_nuevas", "citas_cambiadas",
    "citas_borradas", "eventos_nuevos", "eventos_cambiados", "eventos_borrados",
    "participantes_nuevos", "participantes_borrados", "cruces_nuevos", "cruces_cambiados",
    "cruces_borrados",
)


def cambios_extra(c: Mapping[str, int]) -> dict[str, int]:
    """Lo que cambió en `carga_extra`. Vacío = segundo run sin cambios."""
    return {k: c[k] for k in CONTADORES_DE_CAMBIO_EXTRA if c.get(k)}


def _exige_vocabulario(cur, eventos: Sequence[Evento]) -> None:
    """`event_kind` y `role` no tienen restricción en la BD: un error de escritura entraría."""
    cur.execute("SELECT kind, key FROM hist.vocab WHERE kind IN ('event_kind', 'participant_role')")
    vocab: dict[str, set[str]] = defaultdict(set)
    for kind, key in cur.fetchall():
        vocab[kind].add(key)
    malos = sorted({e.kind for e in eventos} - vocab["event_kind"])
    if malos:
        raise ValueError(f"chronoatlas: event_kind fuera de hist.vocab: {malos}")
    if PAPEL not in vocab["participant_role"]:
        raise ValueError(f"chronoatlas: participant_role fuera de hist.vocab: {PAPEL}")


def fuentes_de_fichas(fichas: Sequence[Ficha], path: Path | None = None) -> dict[str, str]:
    """id de ficha → `raw_source_id`, por el primer patrón de `CSV_FICHAS_FUENTE` que casa."""
    with (path or CSV_FICHAS_FUENTE).open(newline="", encoding="utf-8") as fh:
        patrones = [(r["patron"], r["raw_source_id"]) for r in csv.DictReader(fh)]
    out: dict[str, str] = {}
    sin: list[str] = []
    for f in fichas:
        raw = next((r for p, r in patrones if fnmatch.fnmatchcase(f.id, p)), None)
        if raw is None:
            sin.append(f.id)
        else:
            out[f.id] = raw
    if sin:
        raise ValueError(f"chronoatlas: fichas sin fuente del registro en "
                         f"{(path or CSV_FICHAS_FUENTE).name}: {', '.join(sorted(sin))}")
    return out


def _sincroniza_fichas(cur, fichas: Sequence[Ficha],
                       c: Counter) -> tuple[dict[str, str], list[str]]:
    """`hist.source` de lo bibliográfico. Da id → uuid, y las que ya no están (aún sin borrar)."""
    fuente_de = fuentes_de_fichas(fichas)
    cur.execute("""SELECT entity_id, note FROM hist.source
                    WHERE source_kind = 'bibliography' AND note LIKE 'chronoatlas:%'""")
    actuales: dict[str, str] = {}
    for eid, nota in cur.fetchall():
        m = _RE_ID_FICHA.match(nota)
        if m:
            actuales[m[1]] = str(eid)
    ids: dict[str, str] = {}
    for f in fichas:
        datos = (f.titulo, f.autor, f.anio, f.url, f.licencia, f.atribucion, fuente_de[f.id],
                 f.nota)
        eid = actuales.get(f.id)
        if eid is None:
            cur.execute("INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
            eid = str(cur.fetchone()[0])
            cur.execute(
                """INSERT INTO hist.source (entity_id, source_kind, title, author, published_year,
                        url, license, attribution, raw_source_id, note)
                   VALUES (%s,'bibliography',%s,%s,%s,%s,%s,%s,%s,%s)""", (eid, *datos))
            c["fichas_nuevas"] += 1
        else:
            cur.execute(
                """UPDATE hist.source SET title=%s, author=%s, published_year=%s, url=%s,
                          license=%s, attribution=%s, raw_source_id=%s, note=%s
                    WHERE entity_id=%s
                      AND (title, author, published_year, url, license, attribution,
                           raw_source_id, note)
                          IS DISTINCT FROM (%s::text, %s::text, %s::int, %s::text, %s::text,
                                            %s::text, %s::text, %s::text)""", (*datos, eid, *datos))
            c["fichas_cambiadas"] += cur.rowcount
        ids[f.id] = eid
    return ids, [e for k, e in actuales.items() if k not in ids]


def _borra_fichas(cur, sobran: Sequence[str], c: Counter) -> None:
    """Las que ya no están y nadie cita. Si otra interpretación las cita, se quedan."""
    if not sobran:
        return
    cur.execute(
        """WITH fuera AS (DELETE FROM hist.source s WHERE s.entity_id = ANY(%s::uuid[])
             AND NOT EXISTS (SELECT 1 FROM hist.assertion a WHERE a.source_id = s.entity_id)
             RETURNING s.entity_id)
           DELETE FROM public.entities e USING fuera f WHERE e.id = f.entity_id""", (list(sobran),))
    c["fichas_borradas"] += cur.rowcount


class _Citas:
    """Afirmaciones de cada cita, en la interpretación de ChronoAtlas.

    `_Afirmaciones` no sirve aquí: solo conoce las de la ficha del dataset, y estas son de la ficha
    bibliográfica que corresponde. Por lo mismo `_limpia_afirmaciones` no las ve: las que ya no se
    usan se borran en `limpia`, y solo si son de una de estas fichas y de esta interpretación.
    """

    def __init__(self, cur, interp: str, fichas: Mapping[str, str], c: Counter) -> None:
        self.cur, self.interp, self.c = cur, interp, c
        cur.execute(
            """SELECT a.id, a.source_id, a.locator, a.note
                 FROM hist.assertion a
                 JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
                 JOIN hist.source s ON s.entity_id = a.source_id
                WHERE ia.interpretation_id = %s AND s.source_kind = 'bibliography'
                  AND s.note LIKE 'chronoatlas:%%'""", (interp,))
        self.actuales = {(str(s), loc): (str(i), n) for i, s, loc, n in cur.fetchall()}
        self.usadas: set[str] = set()

    def de(self, ficha: str, locator: str, nota: str) -> str:
        actual = self.actuales.get((ficha, locator))
        if actual is None:
            self.cur.execute(
                """INSERT INTO hist.assertion (source_id, locator, evidence_kind, confidence, note)
                   VALUES (%s,%s,'known','probable',%s) RETURNING id""", (ficha, locator, nota))
            asrt = str(self.cur.fetchone()[0])
            self.cur.execute("""INSERT INTO hist.interpretation_assertion
                                       (interpretation_id, assertion_id) VALUES (%s,%s)""",
                             (self.interp, asrt))
            self.actuales[(ficha, locator)] = (asrt, nota)
            self.c["citas_nuevas"] += 1
        else:
            asrt = actual[0]
            if actual[1] != nota:
                self.cur.execute("UPDATE hist.assertion SET note=%s WHERE id=%s", (nota, asrt))
                self.actuales[(ficha, locator)] = (asrt, nota)
                self.c["citas_cambiadas"] += 1
        self.usadas.add(asrt)
        return asrt

    def limpia(self) -> None:
        sobran = [i for i, _ in self.actuales.values() if i not in self.usadas]
        if sobran:
            self.cur.execute("DELETE FROM hist.assertion WHERE id = ANY(%s::uuid[])", (sobran,))
            self.c["citas_borradas"] += self.cur.rowcount


def _sincroniza_eventos(cur, interp: str, eventos: Sequence[Evento], fichas: Mapping[str, str],
                        claves: Mapping[str, str], c: Counter) -> None:
    """Eventos, su título, sus códigos, sus participantes y sus citas. Lo que se va, se borra.

    El identificador del evento es un código `chronoatlas` NO primario: `_escribe_unidades` lee los
    primarios de ese esquema como sus unidades, y borraría los eventos como unidades desaparecidas.
    """
    cur.execute(
        """SELECT c.code, e.entity_id
             FROM hist.event e
             JOIN hist.interpretation_assertion ia ON ia.assertion_id = e.assertion_id
             JOIN hist.entity_code c ON c.entity_id = e.entity_id AND c.scheme = %s
                                    AND NOT c.is_primary
            WHERE ia.interpretation_id = %s""", (FUENTE.esquema, interp))
    actuales = {code: str(eid) for code, eid in cur.fetchall()}
    citas = _Citas(cur, interp, fichas, c)
    for ev in eventos:
        # La primera cita es la afirmación del evento (la que `hist.event.assertion_id` puede
        # guardar); las demás quedan como afirmaciones de su ficha, con el evento en el locator.
        asrt = [citas.de(fichas[x.ficha], f"{ev.id}: {x.locator}", x.nota) for x in ev.citas][0]
        v = ev.vigencia
        eid = actuales.get(ev.id)
        cambio = 0
        if eid is None:
            cur.execute("INSERT INTO public.entities (entity_type) VALUES ('event') RETURNING id")
            eid = str(cur.fetchone()[0])
            cur.execute(
                """INSERT INTO hist.event (entity_id, event_kind, start_earliest, start_latest,
                        end_earliest, end_latest, precision, note, assertion_id)
                   VALUES (%s,%s,%s::date,%s::date,%s::date,%s::date,%s,%s,%s)""",
                (eid, ev.kind, *v.puntos(), v.precision, ev.nota, asrt))
            c["eventos_nuevos"] += 1
        else:
            cur.execute(
                """UPDATE hist.event SET event_kind=%s, start_earliest=%s::date,
                          start_latest=%s::date, end_earliest=%s::date, end_latest=%s::date,
                          "precision"=%s, note=%s, assertion_id=%s
                    WHERE entity_id=%s
                      AND (event_kind, start_earliest, start_latest, end_earliest, end_latest,
                           "precision", note, assertion_id)
                          IS DISTINCT FROM (%s::text, %s::date, %s::date, %s::date, %s::date,
                                            %s::text, %s::text, %s::uuid)""",
                (ev.kind, *v.puntos(), v.precision, ev.nota, asrt, eid,
                 ev.kind, *v.puntos(), v.precision, ev.nota, asrt))
            cambio += cur.rowcount
        cambio += _titulo_y_codigos(cur, eid, ev, asrt)
        if actuales.get(ev.id) is not None and cambio:
            c["eventos_cambiados"] += 1
        _participantes(cur, eid, ev, claves, c)
    desaparecidos = [e for k, e in actuales.items() if k not in {ev.id for ev in eventos}]
    if desaparecidos:
        # Títulos y códigos caen en cascada con el nodo. Si otra fila apunta a este evento (una
        # linde, un mandato) la FK aborta la carga: mejor eso que borrarle algo a otra fuente.
        cur.execute("DELETE FROM hist.event WHERE entity_id = ANY(%s::uuid[])", (desaparecidos,))
        c["eventos_borrados"] += cur.rowcount
        cur.execute("DELETE FROM public.entities WHERE id = ANY(%s::uuid[])", (desaparecidos,))
    citas.limpia()


def _titulo_y_codigos(cur, eid: str, ev: Evento, asrt: str) -> int:
    cambios = 0
    cur.execute("SELECT id, name, assertion_id FROM hist.entity_name WHERE entity_id = %s", (eid,))
    nombres = cur.fetchall()
    if not nombres:
        cur.execute(
            """INSERT INTO hist.entity_name (entity_id, name, lang, name_kind, is_primary,
                    precision, assertion_id) VALUES (%s,%s,'en','common',true,'unknown',%s)""",
            (eid, ev.titulo, asrt))
        cambios += 1
    elif (nombres[0][1], str(nombres[0][2])) != (ev.titulo, asrt):
        cur.execute("UPDATE hist.entity_name SET name=%s, assertion_id=%s WHERE id=%s",
                    (ev.titulo, asrt, nombres[0][0]))
        cambios += 1
    cur.execute("SELECT id, scheme, code, assertion_id FROM hist.entity_code WHERE entity_id = %s",
                (eid,))
    actuales = {(s, co): (str(i), str(a)) for i, s, co, a in cur.fetchall()}
    deseados = {(FUENTE.esquema, ev.id)} | ({("wikidata_fuente", ev.qid)} if ev.qid else set())
    for k in sorted(deseados):
        a = actuales.get(k)
        if a is None:
            cur.execute(
                """INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id)
                   VALUES (%s,%s,%s,false,%s)""", (eid, k[0], k[1], asrt))
            cambios += 1
        elif a[1] != asrt:
            cur.execute("UPDATE hist.entity_code SET assertion_id=%s WHERE id=%s", (asrt, a[0]))
            cambios += 1
    sobran = [v[0] for k, v in actuales.items() if k not in deseados]
    if sobran:
        cur.execute("DELETE FROM hist.entity_code WHERE id = ANY(%s::uuid[])", (sobran,))
        cambios += cur.rowcount
    return cambios


def _participantes(cur, eid: str, ev: Evento, claves: Mapping[str, str], c: Counter) -> None:
    deseados = {claves[p] for p in ev.participantes if p in claves}
    cur.execute("SELECT participant_id FROM hist.event_participant WHERE event_id = %s", (eid,))
    actuales = {str(r[0]) for r in cur.fetchall()}
    for pid in sorted(deseados - actuales):
        cur.execute(
            """INSERT INTO hist.event_participant (event_id, participant_id, role, note)
               VALUES (%s,%s,%s,%s)""", (eid, pid, PAPEL, NOTA_PAPEL))
        c["participantes_nuevos"] += 1
    fuera = sorted(actuales - deseados)
    if fuera:
        cur.execute("""DELETE FROM hist.event_participant
                        WHERE event_id = %s AND participant_id = ANY(%s::uuid[])""", (eid, fuera))
        c["participantes_borrados"] += cur.rowcount


def _resuelve_destinos(cur, cruces: Sequence[Cruce], c: Counter) -> list[Cruce]:
    """El `ref_destino` que la tabla guarda: el primero de sus candidatos que resuelve en la BD.

    Los otros adaptadores lo leen como evidencia, y una que no resuelve se descarta en silencio
    aunque otra relación de esa misma polity sí esté. Si ninguno resuelve, se queda como estaba. Dos
    cruces pueden acabar en la misma clave: una fila, dos porqués, igual que en `_cruces`.
    """
    por_codigo = _polities_de_codigos(cur, [r for x in cruces for r in x.candidatos])
    out: dict[tuple[str, ...], Cruce] = {}
    for x in cruces:
        destino = next((r for r in x.candidatos if r in por_codigo), x.ref_destino)
        c["cruces_destino_alternativo"] += destino != x.ref_destino
        k = (x.fichero, x.ref_origen, destino, x.tipo, x.desde, x.hasta)
        previo = out.get(k)
        if previo is not None:
            c["cruces_fundidos"] += 1
        out[k] = replace(x, ref_destino=destino, por_que=(
            _funde_por_que(previo.por_que, x.por_que) if previo is not None else x.por_que))
    return list(out.values())


def _sincroniza_cruces(cur, f: Fuente, cruces: Sequence[Cruce], c: Counter) -> None:
    """`staging.hist_cruce`, solo lo de esta fuente, por su clave única. Lo igual no se toca."""
    cur.execute(
        """SELECT id, fichero, ref_origen, ref_destino, tipo, desde, hasta, version, dataset,
                  por_que, revisado, licencia
             FROM staging.hist_cruce WHERE raw_source_id = %s""", (f.source_id,))
    actuales = {tuple(r[1:7]): (str(r[0]), tuple(r[7:])) for r in cur.fetchall()}
    vistos: set[tuple[str, ...]] = set()
    for x in cruces:
        k = (x.fichero, x.ref_origen, x.ref_destino, x.tipo, x.desde, x.hasta)
        vistos.add(k)
        datos = (x.version, x.dataset, x.por_que, x.revisado, x.licencia)
        a = actuales.get(k)
        if a is None:
            cur.execute(
                """INSERT INTO staging.hist_cruce (raw_source_id, fichero, ref_origen, ref_destino,
                        tipo, desde, hasta, version, dataset, por_que, revisado, licencia)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", (f.source_id, *k, *datos))
            c["cruces_nuevos"] += 1
        elif a[1] != datos:
            cur.execute(
                """UPDATE staging.hist_cruce SET version=%s, dataset=%s, por_que=%s, revisado=%s,
                          licencia=%s WHERE id=%s""", (*datos, a[0]))
            c["cruces_cambiados"] += 1
    sobran = [v[0] for k, v in actuales.items() if k not in vistos]
    if sobran:
        cur.execute("DELETE FROM staging.hist_cruce WHERE id = ANY(%s::uuid[])", (sobran,))
        c["cruces_borrados"] += cur.rowcount


def _licencia_de_anexos(cur, f: Fuente, anexos: Iterable[Mapping[str, str]]) -> None:
    """`registrar_descarga` etiqueta cada anexo con la licencia de la fuente: aquí, CC0.

    Sin esto, los cruces de CShapes figurarían en `raw.raw_documents` como CC0. `Anexo` no tiene
    campo de licencia, y la fila de la descarga está en esta misma transacción. En un simulacro no
    hay fila que corregir.
    """
    for a in anexos:
        cur.execute(
            """UPDATE raw.raw_documents SET license_at_retrieval=%s, attribution_text=%s
                WHERE source_id=%s AND document_url=%s""",
            (a["licencia"], a["atribucion"], f.source_id, a["url"]))


def _polities_de_codigos(cur, refs: Iterable[str]) -> dict[str, set[str]]:
    cur.execute(
        """SELECT c.scheme || ':' || c.code, c.entity_id
             FROM hist.v_entity_code c
             JOIN hist.v_polity p ON p.entity_id = c.entity_id
            WHERE c.scheme IN ('wikidata', 'ohm_relation')
              AND c.scheme || ':' || c.code = ANY(%s)""", (sorted(set(refs)),))
    out: dict[str, set[str]] = defaultdict(set)
    for ref, eid in cur.fetchall():
        out[ref].add(str(eid))
    return out


def _casa_participantes(cur, lote: Lote, claves: Mapping[str, str], c: Counter) -> None:
    """Un QID crudo no es evidencia. Lo que se comprueba es que ChronoAtlas y `hist` coinciden.

    `qid_verificado` significa aquí consistencia con OHM, no una verificación externa del QID:
    ChronoAtlas lo toma de la etiqueta de OHM y `hist-ohm-sync` agrupa las polities por esos mismos
    códigos, así que casi coinciden por construcción. Aun así, detecta lo que importa: un QID o una
    agrupación que ya no son los de `hist`. Exige que el QID y TODAS sus relaciones resuelvan a la
    misma polity. Con alguna ausente no se ha comprobado eso, y la evidencia es la relación:
    `cruce_chronoatlas`, con la de número menor de las que SÍ resuelven y las ausentes dichas en
    el texto, sin abrir una duda (una relación que falta no contradice a la que está: OHM las
    borra y las funde). Si se contradicen, lo decide una persona.
    """
    ohm: Mapping[str, Mapping[str, Any]] = lote.extra.get("ohm", {})
    refs = [f"ohm_relation:{r}" for d in ohm.values() for r in d["relaciones"]]
    refs += [f"wikidata:{d['qid']}" for d in ohm.values() if d["qid"]]
    por_codigo = _polities_de_codigos(cur, refs)
    identidad: list[EvidenciaIdentidad] = []
    for slug, d in sorted(ohm.items()):
        if slug not in claves:
            continue
        qid, rels = d["qid"], d["relaciones"]
        resueltas = [r for r in rels if f"ohm_relation:{r}" in por_codigo]
        ausentes = [r for r in rels if r not in resueltas]
        c["identidad_relaciones_ausentes"] += len(ausentes)
        por_relacion = sorted({p for r in resueltas for p in por_codigo[f"ohm_relation:{r}"]})
        por_qid = sorted(por_codigo.get(f"wikidata:{qid}", ())) if qid else []
        base = {"qid": qid, "relaciones": rels}
        if len(por_relacion) > 1:
            lote.propuestas.append(Propuesta(
                slug, "casamiento_dudoso",
                f"sus {len(resueltas)} relaciones de OHM dan {len(por_relacion)} polities por "
                "defecto",
                por_relacion, base, LICENCIA_PROPIA))
            c["identidad_en_duda"] += 1
            continue
        if qid and por_relacion and por_qid and por_qid != por_relacion:
            lote.propuestas.append(Propuesta(
                slug, "qid_sospechoso",
                f"{qid} y sus relaciones de OHM dan polities por defecto distintas",
                [*por_relacion, *por_qid], base, LICENCIA_PROPIA))
            c["identidad_en_duda"] += 1
        elif qid and por_relacion and por_qid == por_relacion and not ausentes:
            identidad.append(EvidenciaIdentidad(
                slug, f"wikidata:{qid}", "qid_verificado",
                f"{qid} y todas las relaciones de OHM con que ChronoAtlas forma esta polity "
                f"({_lista_rel(rels)}) dan la misma polity por defecto. Es consistencia con OHM, "
                "de donde ChronoAtlas toma el QID, no una verificación externa.",
                licencia=LICENCIA_PROPIA))
            c["identidad_qid_verificado"] += 1
            continue
        # Una relación que la BD no conoce no casaría con nada: si no queda ninguna, el QID.
        evidencia = evidencia_por_relacion(slug, qid, resueltas, ausentes)
        if evidencia is None or not (por_relacion or por_qid):
            c["identidad_sin_destino"] += 1
            continue
        identidad.append(evidencia)
        c["identidad_por_relacion" if por_relacion else "identidad_solo_qid"] += 1
    lote.identidad[:] = identidad


def carga_extra(cur, fuente: Fuente, lote: Lote, afirmaciones: Any, claves: Mapping[str, str],
                contadores: Counter) -> None:
    """Fichas, eventos con sus citas y participantes, cruces y licencia de los anexos.

    Corre antes del informe y de casar la identidad. No toca nada que no sea de esta fuente: las
    fichas se localizan por su `note`, las afirmaciones por interpretación y ficha, y los cruces
    por `raw_source_id`.
    """
    datos = lote.extra
    eventos: Sequence[Evento] = datos.get("eventos", [])
    _exige_vocabulario(cur, eventos)
    fichas, sobran = _sincroniza_fichas(cur, datos.get("fichas", []), contadores)
    _sincroniza_eventos(cur, afirmaciones.interp, eventos, fichas, claves, contadores)
    _borra_fichas(cur, sobran, contadores)
    _sincroniza_cruces(cur, fuente, _resuelve_destinos(cur, datos.get("cruces", []), contadores),
                       contadores)
    _licencia_de_anexos(cur, fuente, datos.get("anexos", []))
    _casa_participantes(cur, lote, claves, contadores)

