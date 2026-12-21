"""Historical Basemaps (A. Ourednik et al.): instantáneas mundiales de lindes, GPL-3.0.

Ver `docs/ingesta-historical-basemaps.md`. Es una fuente aislada y `comercial=false` por decisión
del usuario: el LICENSE es GPL-3.0, pero el autor dice en la issue 76 «Sorry, no commercial use».

QUÉ SE LEE: cada `geojson/world_<año>.geojson` es una foto de un año y vale solo para ese año,
`[año-01-01, año+1-01-01)`. La vigencia hasta la foto siguiente NO se inventa: elegir la foto (la
anterior más reciente) es cosa de `hist.shape_de`. La fuente no trae ninguna clave, así que una
unidad es su NAME normalizado (`clave_de`): el mismo rótulo en dos fotos es la misma unidad, y su
vigencia es el casco de sus fotos, sin que eso afirme continuidad entre ellas.

POR QUÉ UN TAR PROPIO. El tarball de GitHub no es reproducible byte a byte, de modo que su sha256
no fija nada. Se fija el commit (`hist_fuentes_versiones.csv`) y el sha256 de cada fichero que se
usa (`hist_hbm_sha256.csv`), y lo que va al raw lake es un tar sin comprimir con solo esos
ficheros y metadatos fijos (`empaqueta`): los mismos ficheros dan los mismos bytes, venga de donde
venga el tarball. Comprimido no: la salida de zlib cambia entre versiones.
"""
from __future__ import annotations

import csv
import io
import json
import re
import tarfile
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shapely import STRtree, wkb
from shapely.geometry import shape

from .. import hist_fuentes as hf
from ..fechas import ANIO_MINIMO, fecha_pg
from ..hist_fuentes import (
    Anexo,
    Captura,
    FilaInforme,
    Fuente,
    Linde,
    Lote,
    Nombre,
    Relacion,
    Unidad,
    VersionNoFijada,
    Vigencia,
    limpia_texto,
)

FUENTE = Fuente(
    source_id="historical_basemaps",
    interpretacion="historical_basemaps",
    titulo="Historical Basemaps",
    autor="A. Ourednik et al.",
    url="https://github.com/aourednik/historical-basemaps",
    licencia_spdx="GPL-3.0-only",
    atribucion="Historical Basemaps, A. Ourednik et al., GPL-3.0",
    esquema="hbm_name",
    prefijo_src="hbm:",
    nota="Instantáneas sueltas, no intervalos. GPL-3.0; el autor pide no usarlo comercialmente "
         "(issue 76): comercial=false y aislada.",
)

URL_TARBALL = "https://codeload.github.com/aourednik/historical-basemaps/tar.gz/{ref}"
URL_FICHERO = "https://raw.githubusercontent.com/aourednik/historical-basemaps/{ref}/{fichero}"
_CSV_SHA256 = Path(__file__).resolve().parent.parent.parent / "catalogs" / "hist_hbm_sha256.csv"

#: Motivos del informe, además de los de geometría de `hist_fuentes`.
MOTIVO_FUERA_DE_RANGO = "fuera_del_rango_de_date"
MOTIVO_PROCEDENCIA = ("procedencia_sin_verificar: world_1492 podría salir de Native Land; no se "
                      "carga hasta verificarlo (decisión del usuario)")
MOTIVO_SIN_NOMBRE = "sin_nombre"
MOTIVO_NOMBRE_SIN_LETRAS = "nombre_sin_letras"
MOTIVO_UNION = "partes_que_no_se_pueden_unir"

#: Fotos que se leen y solo van al informe, por decisión del usuario.
FOTO_SIN_VERIFICAR = "world_1492"
FOTOS_NO_CARGADAS = frozenset({FOTO_SIN_VERIFICAR})
#: La exclusión de world_1492 no agota la duda: fotos que sí se cargan traen pueblos de América con
#: polígonos muy parecidos. Es un indicio, no una prueba, y el usuario decide: de momento se cargan
#: y el informe marca cada linde (`INDICIO_1492`), en todas las fotos: el parecido también está en
#: culturas anteriores (Swift Creek y Mvskoke), y un contorno de isla da IoU 1 sin decir nada, de
#: modo que quien revise tiene que poder separarlos por el valor.
IOU_INDICIO = 0.5
IOU_IDENTICA = 0.999
#: Al oeste de esto, América (con el Pacífico oriental): world_1492 mezcla Estados del resto del
#: mundo que comparten forma con las fotos vecinas por razones ajenas a esta duda.
LON_AMERICA = -25.0
INDICIO_1492 = "parecida_a_world_1492"
#: Columnas que solo traen algunas fotos y que dicen algo de la entidad; fuera del raw lake se
#: perderían. Sin QID, los enlaces son la única pista externa de identidad para revisar a mano.
_CAMPOS_DEL_DETALLE = ("TYPE", "type", "wikipedia", "INFO_UR", "weblnks", "CONTROL", "FIPS_CO",
                       "WB_CNTR")
#: Valores de SUBJECTO y PARTOF que son columnas desplazadas o restos, no un nombre. Lo que no
#: tiene ninguna letra ('3', '1') ya lo descarta `_tiene_letras`.
_VALORES_BASURA = frozenset({"true", "false", "null", "none"})

_RE_FOTO = re.compile(r"(?:.*/)?(world_(bc)?(\d+))\.geojson")


# ── Las fechas ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Foto:
    """Una instantánea: su fichero y su año astronómico (`world_bcN` es −(N−1), o sea N a. C.)."""

    tallo: str
    anio: int

    @property
    def fichero(self) -> str:
        return f"{self.tallo}.geojson"

    @property
    def cabe_en_date(self) -> bool:
        # `fecha_pg` acota lo anterior a ANIO_MINIMO en vez de fallar: aquí acotar sería mentir.
        return self.anio >= ANIO_MINIMO

    @property
    def vigencia(self) -> Vigencia:
        ini, fin = fecha_pg(self.anio), fecha_pg(self.anio + 1)
        return Vigencia(ini, ini, fin, fin, "year")


def foto_de(ruta: str) -> Foto | None:
    """La foto de una ruta `.../world_<año>.geojson`; `None` si no es una de ellas."""
    m = _RE_FOTO.fullmatch(ruta)
    if m is None:
        return None
    n = int(m[3])
    return Foto(m[1], 1 - n if m[2] else n)


# ── La identidad ──────────────────────────────────────────────────────────────


def clave_de(nombre: Any) -> str:
    """La clave de una unidad: el NAME sin diferencias de mayúsculas ni de espacios.

    Solo eso. `ohm.normaliza_nombre` quita además acentos y puntuación, y aquí fundiría entidades
    distintas: Han (la dinastía) y Hän (el pueblo), Awá y Ãwa, Wari y Wari'. Lo que esta clave
    deja separado siendo quizá lo mismo (Maori y Māori, French Indochina y French Indo-China, el
    M?ori con la codificación rota) se avisa en la nota de la unidad: ver `parecidas_de`.
    """
    return unicodedata.normalize("NFKC", limpia_texto(nombre)).casefold()


def _pliega_para_avisar(clave: str) -> str:
    """Solo letras y cifras, sin acentos; '?' (y el carácter de reemplazo) se queda como comodín.

    Únicamente para avisar. `ohm.normaliza_nombre` no vale: convierte el guion en espacio, de modo
    que no ve «indo-china» e «indochina», y borra la marca de codificación rota.
    """
    t = unicodedata.normalize("NFKD", clave.replace("\ufffd", "?")).casefold()
    return "".join(c for c in t if c == "?" or (c.isalnum() and not unicodedata.combining(c)))


def parecidas_de(claves: Iterable[str]) -> dict[str, list[str]]:
    """Para cada clave, las que quizá son lo mismo, ella incluida. Nunca se funden.

    Un '?' dentro de un rótulo es un carácter que se perdió al codificar (M?ori): vale por uno.
    """
    por_pliegue: dict[str, set[str]] = defaultdict(set)
    for clave in claves:
        por_pliegue[_pliega_para_avisar(clave) or clave].add(clave)
    grupos = {clave: set(iguales) for iguales in por_pliegue.values() for clave in iguales}
    for pliegue, iguales in por_pliegue.items():
        if "?" not in pliegue:
            continue
        patron = re.compile(".".join(map(re.escape, pliegue.split("?"))))
        vecinas = [x for otro, xs in por_pliegue.items() if patron.fullmatch(otro) for x in xs]
        grupo = set(iguales).union(vecinas)
        for clave in grupo:
            grupos[clave] |= grupo
    return {clave: sorted(g) for clave, g in grupos.items()}


def _tiene_letras(texto: str) -> bool:
    return any(c.isalpha() for c in texto)


def _valor_util(bruto: Any) -> str:
    """Un SUBJECTO o PARTOF que puede ser un nombre; '' si es vacío o basura ('3', '1', 'true')."""
    t = limpia_texto(bruto)
    return t if _tiene_letras(t) and t.casefold() not in _VALORES_BASURA else ""


# ── BORDERPRECISION ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Precision:
    certainty: str
    boundary_kind: str
    confidence: str


#: README: 1 aproximada, 2 moderadamente precisa, 3 fijada por el derecho internacional. El autor
#: pone de ejemplo del 1 las culturas de Beaker y Afanasevo (issue 34): es una zona, no una línea.
PRECISIONES: dict[int, Precision] = {
    1: Precision("schematic", "frontier_zone", "possible"),
    2: Precision("approximate", "linear", "probable"),
    3: Precision("exact", "linear", "probable"),
}
#: 0 y nulo no están en la definición, y no se deducen de las vecinas: los 0 de 1783 parecen una
#: columna desplazada (esas mismas features traen SUBJECTO='3') y los nulos de 1930 conviven con
#: un 3, pero ninguna de las dos cosas lo dice la fuente. `linear` porque no se afirma una franja.
PRECISION_DESCONOCIDA = Precision("unknown", "linear", "possible")


def _borderprecision(bruto: Any) -> int | None:
    try:
        v = int(bruto)
    except (TypeError, ValueError):
        return None
    return v if v in PRECISIONES else None


def precision_de(brutos: Iterable[Any]) -> Precision:
    """La de una unidad en una foto. Unir partes no mejora nada: manda la más floja que se sepa."""
    conocidas = [v for v in map(_borderprecision, brutos) if v is not None]
    return PRECISIONES[min(conocidas)] if conocidas else PRECISION_DESCONOCIDA


# ── La captura ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Fijado:
    fichero: str
    sha256: str
    bytes: int


def fijados(path: Path | None = None) -> dict[str, Fijado]:
    """Los ficheros de la versión fijada. Tienen que ser del commit de `hist_fuentes_versiones`."""
    ref = hf.pin(FUENTE.source_id).ref
    with (path or _CSV_SHA256).open(newline="", encoding="utf-8") as fh:
        filas = list(csv.DictReader(fh))
    ajenas = sorted({r["ref"] for r in filas} - {ref})
    if ajenas or not filas:
        raise VersionNoFijada(f"{FUENTE.source_id}: hist_hbm_sha256.csv es de {ajenas or 'nada'} y "
                              f"la versión fijada es {ref}: actualiza los dos en la misma PR.")
    return {r["fichero"]: Fijado(r["fichero"], r["sha256"], int(r["bytes"])) for r in filas}


def _ruta_en_el_repo(nombre: str) -> str:
    """Sin `./` ni la carpeta `historical-basemaps-<commit>/` que le pone GitHub."""
    ruta = nombre.removeprefix("./")
    primero, _, resto = ruta.partition("/")
    return resto if resto and primero.startswith("historical-basemaps-") else ruta


def lee_fijados(bruto: bytes, esperados: Mapping[str, Fijado]) -> dict[str, bytes]:
    """Saca de un tar (con o sin gzip) justo los ficheros fijados, comprobando cada uno.

    Nunca extrae a disco y mira el tamaño antes de leer, así que un tar ajeno no cuesta más que su
    lectura. Lo que falte, sobre o no coincida es otra versión: no se ingiere.
    """
    out: dict[str, bytes] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(bruto), mode="r:*") as tar:
            for m in tar:
                if not m.isfile():
                    continue
                ruta = _ruta_en_el_repo(m.name)
                f = esperados.get(ruta)
                if f is None:
                    if ruta.startswith("geojson/") and foto_de(ruta) is not None:
                        raise VersionNoFijada(f"{FUENTE.source_id}: {ruta} no está en "
                                              "hist_hbm_sha256.csv: no es la versión fijada.")
                    continue
                if ruta in out:
                    raise VersionNoFijada(f"{FUENTE.source_id}: {ruta} viene dos veces.")
                if m.size != f.bytes:
                    raise VersionNoFijada(f"{FUENTE.source_id}: {ruta} mide {m.size} bytes y la "
                                          f"versión fijada {f.bytes}. No se ingiere.")
                fh = tar.extractfile(m)
                datos = fh.read() if fh is not None else b""
                real = hf.sha256(datos)
                if real != f.sha256:
                    raise VersionNoFijada(
                        f"{FUENTE.source_id}: {ruta} tiene sha256 {real} y la versión fijada "
                        f"espera {f.sha256}. No se ingiere: revisa qué ha cambiado (licencia "
                        "incluida) y actualiza hist_hbm_sha256.csv en una PR.")
                out[ruta] = datos
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise VersionNoFijada(f"{FUENTE.source_id}: no se puede leer como tar: {exc}") from exc
    faltan = sorted(set(esperados) - set(out))
    if faltan:
        raise VersionNoFijada(f"{FUENTE.source_id}: faltan {len(faltan)} ficheros fijados: "
                              f"{faltan[:5]}. No se ingiere.")
    return out


def empaqueta(ficheros: Mapping[str, bytes]) -> bytes:
    """Un tar sin comprimir y con metadatos fijos: mismos ficheros, mismos bytes."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for ruta in sorted(ficheros):
            info = tarfile.TarInfo(ruta)
            info.size = len(ficheros[ruta])
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(ficheros[ruta]))
    return buf.getvalue()


def captura_de(ficheros: Mapping[str, bytes], ref: str, url: str,
               http_status: int | None) -> Captura:
    """`index.json` y `LICENSE` van también como anexos: `ejecuta` exige ver el primero (es la
    fila de `hist_fuentes_versiones.csv`), y la licencia tiene que poder encontrarse sin abrir
    nada en el raw lake."""
    contenido = empaqueta(ficheros)
    anexos = {
        ruta: Anexo(ficheros[ruta], URL_FICHERO.format(ref=ref, fichero=ruta), tipo, extension,
                    http_status)
        for ruta, tipo, extension in (("index.json", "application/json", "json"),
                                      ("LICENSE", "text/plain", "txt"))
        if ruta in ficheros}
    return Captura(contenido, url, "application/x-tar", "tar", hf.sha256(contenido), http_status,
                   extra=anexos)


def capturar(session: Any, archivo: Path | None, extra: Sequence[Path] = ()) -> Captura:
    """Del tarball de GitHub del commit fijado, o de `--archivo`: ese tarball u otro tar con los
    mismos ficheros, como el que deja `--guardar`. Se comprueba igual venga de donde venga."""
    if extra:
        raise ValueError(f"{FUENTE.source_id}: no usa --archivo-extra")
    p = hf.pin(FUENTE.source_id)
    esperados = fijados()
    if archivo is not None:
        bruto, status = archivo.read_bytes(), None
    else:
        r = session.get(URL_TARBALL.format(ref=p.ref))
        bruto, status = r.content, r.status
    # Siempre la URL del árbol del commit, no la del tarball: lo que va al raw lake no son los bytes
    # que sirve GitHub (no son reproducibles) sino `empaqueta`, y así es un solo documento.
    return captura_de(lee_fijados(bruto, esperados), p.ref, p.url, status)


# ── La lectura (pura) ─────────────────────────────────────────────────────────


def _fotos_de(contenido: bytes) -> Iterator[tuple[Foto, bytes]]:
    """Las fotos de la captura, de la más antigua a la más reciente. Lee solo `geojson/world_*`."""
    with tarfile.open(fileobj=io.BytesIO(contenido), mode="r:*") as tar:
        miembros = [(f, m) for m in tar if m.isfile() and m.name.startswith("geojson/")
                    and (f := foto_de(m.name)) is not None]
        for f, m in sorted(miembros, key=lambda x: x[0].anio):
            fh = tar.extractfile(m)
            yield f, fh.read() if fh is not None else b""


def _es_invalida(geojson: Mapping[str, Any] | None) -> bool:
    """Solo para contar: lo que no se puede ni construir ya lo dirá `normaliza_geometria`."""
    try:
        return bool(geojson) and not shape(geojson).is_valid
    except Exception:  # shapely/GEOS
        return True


@dataclass
class _Parte:
    """Una feature con nombre y geometría, de camino a su linde."""

    indice: int
    nombre: str
    ewkb: bytes
    props: Mapping[str, Any]
    reparada: bool


@dataclass
class _Grupo:
    """Lo de una unidad en una foto: será UNA linde (`hist.shape_de` pinta una por territorio)."""

    foto: Foto
    clave: str
    partes: list[_Parte] = field(default_factory=list)
    indicio: dict[str, Any] | None = None

    @property
    def locator(self) -> str:
        return f"{self.foto.fichero}: {self.clave}"

    def valores(self, campo: str) -> list[Any]:
        return [p.props.get(campo) for p in self.partes]

    def utiles(self, campo: str) -> list[str]:
        return sorted({v for v in map(_valor_util, self.valores(campo)) if v})

    def fila(self, estado: str, motivo: str = "") -> FilaInforme:
        v = self.foto.vigencia
        detalle: dict[str, Any] = {
            "features": [p.indice for p in self.partes],
            "reparadas": sum(p.reparada for p in self.partes),
            "BORDERPRECISION": self.valores("BORDERPRECISION"),
            "SUBJECTO": sorted({limpia_texto(x) for x in self.valores("SUBJECTO") if x}),
            "PARTOF": sorted({limpia_texto(x) for x in self.valores("PARTOF") if x}),
            "ABBREVN": sorted({limpia_texto(x) for x in self.valores("ABBREVN") if x}),
        }
        for campo in _CAMPOS_DEL_DETALLE:
            # Casi siempre vacías: solo constan donde la fuente dice algo.
            if valores := sorted({limpia_texto(x) for x in self.valores(campo) if x}):
                detalle[campo] = valores
        if self.indicio:
            detalle[INDICIO_1492] = self.indicio
        return FilaInforme(
            self.locator, estado, motivo, nombre=self.partes[0].nombre,
            unidad=self.clave if estado == "cargada" else None,
            start_earliest=v.start_earliest, end_latest=v.end_latest, detalle=detalle)


def _fila_feature(f: Foto, i: int, nombre: str, estado: str, motivo: str,
                  con_fechas: bool = True) -> FilaInforme:
    """Una feature que no llega a ninguna linde. El índice es su posición en `features`: la fuente
    no les da id. `unidad` por si la unidad sí entra por otras partes; si no, se queda en NULL."""
    v = f.vigencia if con_fechas else None
    return FilaInforme(f"{f.fichero}#{i}", estado, motivo, nombre=nombre or None,
                       unidad=clave_de(nombre) or None,
                       start_earliest=v.start_earliest if v else None,
                       end_latest=v.end_latest if v else None,
                       detalle={"fichero": f.fichero, "feature": i})


def _lee_foto(f: Foto, datos: bytes, lote: Lote, grupos: dict[tuple[int, str], _Grupo],
              sin_verificar: dict[str, list[tuple[str, bytes]]]) -> None:
    """Cada feature acaba en un grupo o en una fila del informe, nunca en las dos ni en ninguna.

    De la foto sin verificar se guarda además la geometría con nombre, solo para comparar.
    """
    c = lote.contadores
    try:
        features = json.loads(datos)["features"]
    except (KeyError, TypeError) as exc:  # un JSON roto ya es un ValueError, que el comando enseña
        raise ValueError(f"{FUENTE.source_id}: {f.fichero} no trae `features`") from exc
    c["fotos_leidas"] += 1
    c["features_leidas"] += len(features)
    for i, feat in enumerate(features):
        props = feat.get("properties") or {}
        nombre = limpia_texto(props.get("NAME"))
        if not f.cabe_en_date:
            lote.informe.append(_fila_feature(f, i, nombre, "omitida", MOTIVO_FUERA_DE_RANGO,
                                              con_fechas=False))
            c[f"omitidas:{f.tallo}"] += 1
            continue
        if f.tallo in FOTOS_NO_CARGADAS:
            lote.informe.append(_fila_feature(f, i, nombre, "omitida", MOTIVO_PROCEDENCIA))
            c[f"omitidas:{f.tallo}"] += 1
            ewkb, _ = hf.normaliza_geometria(feat.get("geometry"))
            if ewkb is not None and _tiene_letras(nombre):
                sin_verificar[clave_de(nombre)].append((nombre, ewkb))
            continue
        # La geometría antes que el nombre: una feature de área cero se cuenta como rechazada
        # aunque tampoco tenga nombre (lo son las 205).
        geom = feat.get("geometry")
        reparada = _es_invalida(geom)
        ewkb, motivo = hf.normaliza_geometria(geom)
        c["geometrias_invalidas"] += reparada
        if ewkb is None:
            lote.informe.append(_fila_feature(f, i, nombre, "rechazada", motivo))
        elif not nombre:
            lote.informe.append(_fila_feature(f, i, nombre, "omitida", MOTIVO_SIN_NOMBRE))
        elif not _tiene_letras(nombre):
            lote.informe.append(_fila_feature(f, i, nombre, "omitida", MOTIVO_NOMBRE_SIN_LETRAS))
        else:
            k = clave_de(nombre)
            g = grupos.setdefault((f.anio, k), _Grupo(f, k))
            g.partes.append(_Parte(i, nombre, ewkb, props, reparada))
    if f.cabe_en_date and f.tallo not in FOTOS_NO_CARGADAS:
        c["fotos_cargadas"] += 1


def _nota_de_linde(g: _Grupo, sin_destino: Mapping[str, list[str]]) -> str:
    """Lo que la fuente dice y no se ha podido convertir en una relación."""
    trozos = [f"{campo}: {', '.join(vs)}" for campo, vs in sin_destino.items() if vs]
    if all(_borderprecision(x) is None for x in g.valores("BORDERPRECISION")):
        trozos.append("BORDERPRECISION sin valor válido: "
                      + ", ".join(sorted({str(x) for x in g.valores("BORDERPRECISION")})))
    return " · ".join(trozos)


def _relaciones_de(g: _Grupo, fotos_de: Mapping[str, Sequence[Foto]],
                   lote: Lote) -> dict[str, list[str]]:
    """SUBJECTO → `dependency_of` y PARTOF → `member_of`, si nombran otra unidad y no a sí misma.

    Valen para el año de la foto: la fuente solo lo afirma de esa foto. No se inventa nada para lo
    que no se puede enlazar, y se devuelve para la nota de la linde: lo que no es una unidad de la
    fuente (UK, Spanish Habsburg, Baltic archeological cultures).

    Si el objeto no tiene linde en esa foto, la relación se crea igual porque la fuente lo afirma,
    y `attrs` dice cuál de los dos casos es. Dentro del casco, `objeto_sin_linde_en_la_foto`
    (Armenia → USSR en 1930). Fuera, `objeto_fuera_de_vigencia`: `ilkhanate` → `mongol empire` en
    1279, con la unidad solo en la foto de 1200, y también el `russian empire` → `russia` de 1914,
    con `russia` solo desde 1994. El casco solo dice cuándo usa la fuente ese rótulo, de modo que
    no decide si la relación existió: quien lea decide, filtrando por `attrs`.
    """
    c = lote.contadores
    sin_destino: dict[str, list[str]] = {}
    for campo, tipo in (("SUBJECTO", "dependency_of"), ("PARTOF", "member_of")):
        prefijo = campo.lower()
        c[f"{prefijo}_basura"] += sum(
            1 for x in g.valores(campo) if limpia_texto(x) and not _valor_util(x))
        sueltos: list[str] = []
        for valor in g.utiles(campo):
            objeto = clave_de(valor)
            if objeto == g.clave:
                continue
            fotos = fotos_de.get(objeto)
            if fotos is None:
                sueltos.append(valor)
                c[f"{prefijo}_sin_unidad"] += 1
                continue
            attrs: dict[str, Any] = {"campo": campo, "valor": valor, "foto": g.foto.tallo}
            if not fotos[0].anio <= g.foto.anio <= fotos[-1].anio:
                attrs["objeto_fuera_de_vigencia"] = True
                c[f"{prefijo}_fuera_de_vigencia"] += 1
            elif g.foto not in fotos:
                attrs["objeto_sin_linde_en_la_foto"] = True
                c[f"{prefijo}_sin_linde_en_la_foto"] += 1
            lote.relaciones.append(Relacion(
                g.clave, objeto, tipo, f"hbm:{prefijo}:{g.foto.tallo}:{g.clave}:{objeto}",
                g.foto.vigencia, attrs=attrs))
            c[f"{prefijo}_a_relacion"] += 1
        sin_destino[campo] = sueltos
    return sin_destino


def _nombres_de(partes: Iterable[tuple[int, str]]) -> list[Nombre]:
    """El rótulo más usado es el primario; a igualdad, el de la foto más reciente y, luego, el
    primero por orden: el mismo contenido tiene que dar siempre el mismo. Sin `lang`: la fuente no
    lo declara y mezcla inglés, Castilla, Danemark y endónimos."""
    usos: Counter[str] = Counter()
    ultima: dict[str, int] = {}
    for anio, nombre in partes:
        usos[nombre] += 1
        ultima[nombre] = max(ultima.get(nombre, anio), anio)
    orden = sorted(usos, key=lambda n: (-usos[n], -ultima[n], n))
    return [Nombre(n, None, "common", i == 0) for i, n in enumerate(orden)]


def _marca_indicios(sin_verificar: Mapping[str, Sequence[tuple[str, bytes]]],
                    lindes_de: Mapping[str, Sequence[tuple[_Grupo, bytes]]], c: Counter) -> None:
    """Marca las lindes parecidas a un rótulo americano de la foto sin verificar.

    Va por geometría y no por nombre porque el nombre cambia de grafía entre fotos (Havasupai y
    «Havasu Baaja (Havasupai)»). Cada rótulo de esa foto se une antes, igual que una linde.
    """
    rotulos: list[tuple[str, bytes, Any]] = []
    for partes in sin_verificar.values():
        union = hf.une_geometrias(e for _, e in partes)
        if union is None:
            continue
        g = wkb.loads(union)
        # La parte mayor: la envolvente de lo que cruza ±180 tiene el centro al otro lado del mundo.
        if max(g.geoms, key=lambda p: p.area).centroid.x < LON_AMERICA:
            rotulos.append((partes[0][0], union, g))
    if not rotulos:
        return
    arbol = STRtree([r[2] for r in rotulos])
    unidades: set[str] = set()
    for clave, lista in lindes_de.items():
        for g, geom in lista:
            mejor, nombre = 0.0, ""
            linde = wkb.loads(geom)
            for i in sorted(arbol.query(linde, predicate="intersects").tolist()):
                # El IoU nunca supera el cociente de áreas: los imperios no llegan a calcularse.
                if min(linde.area, rotulos[i][2].area) < IOU_INDICIO * max(linde.area,
                                                                           rotulos[i][2].area):
                    continue
                iou = hf.iou_geometrias(geom, rotulos[i][1]) or 0.0
                if iou > mejor:
                    mejor, nombre = iou, rotulos[i][0]
            if mejor < IOU_INDICIO:
                continue
            igual = clave_de(nombre) == clave
            g.indicio = {"nombre": nombre, "iou": round(mejor, 3), "mismo_nombre": igual}
            unidades.add(clave)
            c["indicio_1492:lindes"] += 1
            c["indicio_1492:mismo_nombre"] += igual
            c["indicio_1492:contorno_identico"] += mejor >= IOU_IDENTICA
    c["indicio_1492:unidades"] = len(unidades)


def _nota_de_unidad(clave: str, fotos: Sequence[Foto], parecidas: Sequence[str]) -> str:
    if len(fotos) == 1:
        nota = (f"Una sola instantánea ({fotos[0].tallo}): la vigencia es la de esa foto, y el "
                "mismo rótulo en otra versión de la fuente puede no ser la misma entidad.")
    else:
        nota = (f"{len(fotos)} instantáneas ({fotos[0].tallo} a {fotos[-1].tallo}). La vigencia es "
                "su casco: la fuente no afirma continuidad entre ellas, y el mismo rótulo en dos "
                "fotos puede no ser la misma entidad.")
    otras = [p for p in parecidas if p != clave]
    if otras:
        nota += (f" Sin fundir con {', '.join(otras)}: difieren en acentos, puntuación o una "
                 "marca de codificación rota («?»).")
    return nota


def normaliza(captura: Captura) -> Lote:
    """De la captura al lote, sin red ni BD. La versión la dice el pin; el resto, los ficheros."""
    p = hf.pin(FUENTE.source_id)
    lote = Lote(version=p.version, version_ref={"commit": p.ref, "contenido": captura.sha256})
    c = lote.contadores
    grupos: dict[tuple[int, str], _Grupo] = {}
    sin_verificar: dict[str, list[tuple[str, bytes]]] = defaultdict(list)
    for f, datos in _fotos_de(captura.contenido):
        _lee_foto(f, datos, lote, grupos, sin_verificar)

    # En orden cronológico (la clave empieza por el año): las fotos de cada unidad, también.
    lindes_de: dict[str, list[tuple[_Grupo, bytes]]] = defaultdict(list)
    for (_, clave), g in sorted(grupos.items()):
        geom = hf.une_geometrias(p.ewkb for p in g.partes)
        if geom is None:
            lote.informe.append(g.fila("rechazada", MOTIVO_UNION))
            continue
        lindes_de[clave].append((g, geom))

    _marca_indicios(sin_verificar, lindes_de, c)
    # Las claves que solo se distinguen por lo que `clave_de` respeta.
    plegadas = parecidas_de(lindes_de)

    fotos_de = {clave: [g.foto for g, _ in lista] for clave, lista in lindes_de.items()}
    for clave in sorted(lindes_de):
        lista = lindes_de[clave]
        fotos = fotos_de[clave]
        ini, fin = fotos[0].vigencia, fotos[-1].vigencia
        nombres = _nombres_de((g.foto.anio, x.nombre) for g, _ in lista for x in g.partes)
        parecidas = plegadas[clave]
        c["claves_con_varias_grafias"] += len(nombres) > 1
        c["claves_casi_iguales"] += len(parecidas) > 1
        lote.unidades.append(Unidad(
            clave, nombres,
            Vigencia(ini.start_earliest, ini.start_latest, fin.end_earliest, fin.end_latest,
                     "year"),
            kind="dataset_unit", nota=_nota_de_unidad(clave, fotos, parecidas)))
        for g, geom in lista:
            sin_destino = _relaciones_de(g, fotos_de, lote)
            pr = precision_de(g.valores("BORDERPRECISION"))
            c[f"certainty:{pr.certainty}"] += 1
            if len(g.partes) > 1:
                c["lindes_de_varias_features"] += 1
                c["features_unidas"] += len(g.partes)
            lote.lindes.append(Linde(
                clave, f"hbm:{g.foto.tallo}:{clave}", g.locator, geom, g.foto.vigencia,
                certainty=pr.certainty, boundary_kind=pr.boundary_kind, confidence=pr.confidence,
                evidence_kind="reconstructed", nota=_nota_de_linde(g, sin_destino)))
            lote.informe.append(g.fila("cargada"))
    return lote
