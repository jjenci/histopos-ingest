"""CShapes 2.0: fronteras de iure de estados y dependencias, 1886-2019 (migración 160).

CC BY-NC-SA 4.0: va en su propia interpretación, aislada, y detrás de
`DATAMAPS_PERMITIR_NO_COMERCIAL`. Una fila del GeoJSON es una linde; lo común (versión fijada,
raw lake, carga, informe, identidad) lo hace `hist_fuentes`.

DOS FICHEROS. Las fronteras salen de `CShapes-2.0.geojson`, el del detalle completo. `status`,
`owner` y `b_def` no están ahí: solo en el paquete R, dentro de
`inst/extdata/cshapes_2_gw.topojson.xz`. No hace falta R ni ejecutar nada: es JSON comprimido con
xz, y se abre con la biblioteca estándar sin extraer nada a disco. Las dos copias del paquete 2.0
(CRAN e ICR) traen ese fichero idéntico; solo cambian `DESCRIPTION` (CRAN añade dos líneas) y `MD5`.
Se fija la de CRAN porque el servidor del ICR no responde desde el VPS (ver la migración 051). Las
710 filas casan una a una por (gwcode, start, end): que no casen significa que los dos ficheros no
son de la misma versión, y eso aborta en vez de cargar media capa sin estatus.

LICENCIA DE ESAS COLUMNAS. El paquete declara «GPL (>= 2)» y la web del dataset, CC BY-NC-SA 4.0
para los datos. Decisión del usuario (2026-11-04): se importan, tratadas como CC BY-NC-SA 4.0, y
la ambigüedad consta en `FUENTE.nota` y en `docs/ingesta-cshapes.md`.

LAS FECHAS. Las cadenas `gwsdate`/`gwedate` van un día por detrás: son la medianoche de
Europe/Zurich escrita en UTC («31.12.1885 23:00:00» es el 1 de enero de 1886; en verano, las
22:00). Mandan las columnas de año, mes y día, que coinciden con el paquete; las cadenas solo se
contrastan (`dia_de_cadena`). El último día es INCLUSIVO, y `hist.*` usa final exclusivo.

  - El 1886-01-01 y el 2019-12-31 son el borde de los datos, no una fundación ni un final. La linde
    se queda en esos bordes: pintar el mapa de 2019 en 2025 sería atribuir a CShapes algo que no
    dice, y abrirla hacia atrás lo pintaría desde siempre. La UNIDAD sí queda abierta por el final
    (`end_earliest` 2020-01-01, sin `end_latest`): que los datos acaben no dice que el estado acabe.
  - El codebook avisa de que, sin saber el día, ponían el día 1 del mes o el 1 de enero, sin
    marcarlo: un 1 de enero puede ser de verdad (Chequia, 1993) o querer decir «ese año». No se
    puede distinguir, así que la columna `precision` sigue en `day` (es lo que afirma la fuente) y
    la duda va en la nota y en `detalle`. En el inicio, además, `start_latest` llega hasta el final
    de ese año o mes, sin pasar del último día de la fila: `certain` se estrecha y `possible`, que
    es lo que se pinta, no cambia. En el final no se puede hacer lo mismo: ampliar `end_latest`
    solaparía la fila con la siguiente, y lo que se pinta dependería del desempate.
  - Ese día 1 puede estar en cualquiera de los dos lados del corte: como primer día de una fila,
    como día siguiente al último o como el propio último día (Estonia acaba el 1940-06-01). En este
    caso, si la fila siguiente empieza el día 2, también ella lleva la duda: es el mismo corte.
    ChronoAtlas solo mira el final exclusivo; esto es más amplio, y por eso solo dice «quizá».

UNA UNIDAD NO ES UN RÉGIMEN. El 710 es Qing, la República y la RPC con el mismo código, y sus
cortes son cambios de frontera, no de régimen. La unidad es propia (`dataset_unit`) y no se trocea
ninguna fila: lo que es cada tramo lo dice `hist.equivalencia`, con su vigencia.

ESTATUS. `colony`, `protectorate` y `mandate` son relaciones con el `owner` (el vocabulario ya pone
los mandatos en `dependency_of`). `occupied` es un vínculo `occupies` del `owner` sobre el
territorio de la unidad: ocupar no es soberanía ni dependencia, y ese tipo existe para esto. No se
añade ningún `sovereign_of` del `owner`: la tubería toma ese vínculo como el territorio de cada
unidad. El codebook lista también «leased territory», pero no sale en los datos. Los `owner` 0
(Danzig) y 1 (West Irian, 1962-63) no son un gwcode y el codebook no los explica; Marruecos 1904-12
trae `N/A`.
Esas filas se cargan (la frontera no depende de su estatus) sin relación y con una nota: inventar
la Sociedad de Naciones o la ONU sería añadir algo que la fuente no dice.

POR NOMBRE. `casa_por_nombre` sigue activo: el tramo que se guarda es unidad ∩ destino, así que
una unidad multi-régimen que case con uno de sus regímenes solo afirma ese tramo (Turkey con
Türkiye desde 1924, Germany con el Reich hasta 1918), y lo que no llega a
`FRACCION_VIGENCIA_NOMBRE` va a `casamiento_dudoso`, que es donde debe estar. Los pares que salen se
miraron a ojo, y los claramente malos están en `DUDAS_CONOCIDAS`.

Una unidad con un cruce aceptado se salta entero ese paso de la tubería (`resuelve_identidad`), y
el tiempo que el cruce no cubre se quedaría sin equivalencia y sin duda: Rusia con los cuatro
cruces hasta 1991 y nada después. `_dudas_fuera_de_los_cruces` busca ahí por nombre y manda lo que
encuentre a `casamiento_dudoso`; nunca lo casa solo.

LA CITA. La web lee `hist.v_interpretacion_licencia`. La atribución es el rótulo corto que cabe
sobre el mapa; `Lote.aviso` lleva lo que la licencia exige además: la cita que piden los autores,
el DOI y lo modificado. La web enseña los dos y los copia en cada exportación.
"""
from __future__ import annotations

import io
import json
import lzma
import re
import tarfile
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from shapely.geometry import shape

from ..fechas import fecha_pg, ultimo_dia
from ..hist_fuentes import (
    IOU_NOMBRE,
    RE_DESTINO,
    Anexo,
    Captura,
    EvidenciaIdentidad,
    FilaInforme,
    Fuente,
    Linde,
    Lote,
    Nombre,
    Propuesta,
    Relacion,
    Unidad,
    VersionNoFijada,
    Vigencia,
    _contradice,
    _destinos_por_nombre,
    _humanas,
    _iou_con_destino,
    _Tramo,
    _tramos_polities,
    exige_sha256,
    limpia_texto,
    normaliza_geometria,
    pin,
    resuelve_identidad,
    sha256,
)
from ..ohm import normaliza_nombre

FICHERO_GEOJSON = "CShapes-2.0.geojson"
FICHERO_PAQUETE = "cshapes_2.0.tar.gz"
#: Dentro del paquete. Solo se lee esta entrada, y no se extrae nada a disco.
ENTRADA_TOPOJSON = "cshapes/inst/extdata/cshapes_2_gw.topojson.xz"
OBJETO_TOPOJSON = "cshapes_2_gw"
#: Clave del paquete en `Captura.extra`.
ANEXO_PAQUETE = "paquete_r"

#: Los bordes de los datos (ChangeLog 2.0: «Backdated to January 1, 1886», «until December 31,
#: 2019»).
PRIMER_DIA = date(1886, 1, 1)
ULTIMO_DIA = date(2019, 12, 31)
#: La cita que piden los autores, literal, y la ficha de Crossref, que no coincide (otro orden de
#: autores y otro título). Las dos constan: una es la que se pide y la otra, la que se encuentra.
CITA = ("Schvitz, Guy, Seraina Rüegger, Luc Girardin, Lars-Erik Cederman, Nils Weidmann, and "
        "Kristian Skrede Gleditsch. 2022. “Mapping The International System, 1886-2017: The "
        "CShapes 2.0 Dataset.” Journal of Conflict Resolution 66(1): 144–61.")
DOI = "https://doi.org/10.1177/00220027211013563"
#: El aviso una vez cargada: la condición, la cita literal y lo modificado, que CC BY-NC-SA 4.0
#: exige indicar.
AVISO = ("CC BY-NC-SA 4.0: solo uso no comercial, y lo derivado hereda la misma licencia. "
         f"Cita: {CITA} {DOI}. Modificado: geometría reparada, fechas convertidas a final "
         "exclusivo y estatus añadido del paquete R cshapes 2.0.")

FUENTE = Fuente(
    source_id="cshapes_2_0",
    interpretacion="cshapes_2_0",
    titulo="CShapes 2.0",
    autor="Guy Schvitz, Luc Girardin, Seraina Rüegger, Nils B. Weidmann, Lars-Erik Cederman, "
          "Kristian Skrede Gleditsch",
    url="https://icr.ethz.ch/data/cshapes/",
    licencia_spdx="CC-BY-NC-SA-4.0",
    atribucion="CShapes 2.0 (Schvitz et al. 2022, Journal of Conflict Resolution), "
               "CC BY-NC-SA 4.0, uso no comercial",
    esquema="cshapes_gw",
    prefijo_src="cshapes:",
    nota=f"Cita obligatoria: {CITA} DOI: {DOI}. Modificado: geometría reparada y final exclusivo. "
         "status, owner y b_def salen del paquete R cshapes 2.0, cuyo DESCRIPTION declara "
         "«GPL (>= 2)», mientras la web del dataset licencia los datos como CC BY-NC-SA 4.0: se "
         "importan tratadas como CC BY-NC-SA 4.0 (decisión del 2026-11-04) y la ambigüedad sigue "
         "abierta. No alimenta ningún derivado.",
    published_year=2022,
    casa_por_nombre=True,
)

#: Polities con las que el nombre casaría mal, y por qué. Medido el 2026-11-04: lo que pasa la
#: tubería (IoU y vigencia) y es falso. Una duda con ese candidato basta para que no se case por
#: nombre (`hist_fuentes._polities_en_duda`), y un cruce de ChronoAtlas sigue pudiendo casarlo.
DUDAS_CONOCIDAS: dict[str, tuple[str, str]] = {
    "710": ("wikidata:Q865",
            "La República de China sigue abierta en OHM (Taiwán), así que el nombre daría a la "
            "unidad 710 la República también bajo la RPC. El 710 es Qing, la República y la RPC: "
            "el nombre no decide cuál es cada tramo."),
    "678": ("wikidata:Q878",
            "La polity Q878 de OHM es Emiratos Árabes Unidos y lleva también los nombres de Yemen: "
            "el nombre daría a la unidad 678 los Emiratos."),
}

#: Grafías que ninguna regla saca del nombre y que la polity por defecto sí usa.
#: Solo la misma cosa escrita de otra forma: otro nombre (West Germany, por «German Federal
#: Republic») ya no es lo que dice la fuente, y eso va en `catalogs/hist_identidad_revisada.csv`.
GRAFIAS: dict[str, str] = {"Bosnia-Herzegovina": "Bosnia and Herzegovina"}

#: Lo que es una relación de `hist.relation`. `occupied` va aparte: es un vínculo (`Ocupacion`).
RELACION_DE_STATUS = {"colony": "colony_of", "protectorate": "protectorate_of",
                      "mandate": "dependency_of"}
STATUS_INDEPENDIENTE = "independent"
STATUS_OCUPADO = "occupied"

#: «Partly undefined» no se puede tratar como una línea trazada.
LINDE_INDEFINIDA = {"boundary_kind": "frontier_zone", "certainty": "schematic"}

#: Motivos de `hist.fuente_informe`, además de los estándar de la geometría.
MOTIVO_SIN_GWCODE = "sin_gwcode"
MOTIVO_SIN_NOMBRE = "sin_nombre"
MOTIVO_FECHA = "fecha_ilegible"
MOTIVO_FECHAS_AL_REVES = "final_anterior_al_inicio"
MOTIVO_REPETIDA = "fila_repetida"

#: Las horas que aparecen en las cadenas: la medianoche suiza en UTC, en invierno y en verano.
_HORAS_MEDIANOCHE_ZURICH = (22, 23)
_RE_CADENA = re.compile(r"(\d{2})\.(\d{2})\.(\d{4}) (\d{2}):00:00")
_RE_PARENTESIS = re.compile(r"\(([^()]*)\)")
_RE_REF_ORIGEN = re.compile(r"cshapes-([1-9]\d*)")
_RE_EDTF = re.compile(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?")

#: `contiene` no quiere decir aquí lo que parece: ver `evidencias_de_cruces`.
AVISO_DEPENDENCIA = "; administró una dependencia de esta unidad, no es inclusión geométrica"
#: Marca las dudas que escribe `carga_extra`, para rehacerlas sin tocar las demás.
ORIGEN_FUERA_DE_CRUCES = "cshapes.fuera_de_los_cruces"


def _exige_ok(r: Any, url: str) -> bytes:
    if r.status != 200:
        raise ValueError(f"{url}: HTTP {r.status}")
    return r.content


def _paquete_de_extra(extra: Sequence[Path], esperado: Any) -> bytes:
    """El paquete entre los `--archivo-extra`, por su sha256: se llame como se llame."""
    vistos: dict[str, str] = {}
    for ruta in extra:
        contenido = ruta.read_bytes()
        huella = sha256(contenido)
        if huella == esperado.sha256:
            return contenido
        vistos[str(ruta)] = huella
    raise VersionNoFijada(
        f"cshapes_2_0: ningún --archivo-extra es el paquete fijado ({esperado.sha256}): {vistos}. "
        "No se ingiere; la copia del ICR (6708b2…) trae los mismos datos, pero no es la fijada.")


def capturar(session: Any, archivo: Path | None, extra: Sequence[Path] = ()) -> Captura:
    """Los dos ficheros, verificados. Con `--archivo` no se baja nada: el otro también es explícito.

    Si faltase `--archivo-extra`, una carga pensada sin red acabaría yendo a buscar el paquete.
    """
    p_geo, p_pkg = pin(FUENTE.source_id, FICHERO_GEOJSON), pin(FUENTE.source_id, FICHERO_PAQUETE)
    if archivo is not None and not extra:
        raise ValueError(f"cshapes_2_0: --archivo necesita también --archivo-extra con el paquete "
                         f"{FICHERO_PAQUETE} (sha256 {p_pkg.sha256})")
    if archivo is not None:
        geo, estado_geo = archivo.read_bytes(), None
    else:
        geo, estado_geo = _exige_ok(session.get(p_geo.url), p_geo.url), 200
    if extra:
        paquete, estado_pkg = _paquete_de_extra(extra, p_pkg), None
    else:
        paquete, estado_pkg = _exige_ok(session.get(p_pkg.url), p_pkg.url), 200
    huella = exige_sha256(geo, p_geo)
    exige_sha256(paquete, p_pkg)
    return Captura(
        contenido=geo, url=p_geo.url, content_type="application/geo+json", extension="geojson",
        sha256=huella, http_status=estado_geo,
        extra={ANEXO_PAQUETE: Anexo(paquete, p_pkg.url, "application/gzip", "tar.gz", estado_pkg)})


# ── Lectura ───────────────────────────────────────────────────────────────────


def dia_de_cadena(texto: str) -> date:
    """El día que quiere decir una cadena del GeoJSON. Va un día por detrás: ver la cabecera.

    >>> dia_de_cadena("31.12.1885 23:00:00")
    datetime.date(1886, 1, 1)
    >>> dia_de_cadena("13.08.1960 22:00:00")
    datetime.date(1960, 8, 14)

    Otra hora querría decir que el convenio no es este: se lanza `ValueError`, no se adivina.
    """
    m = _RE_CADENA.fullmatch(texto.strip())
    if m is None or int(m[4]) not in _HORAS_MEDIANOCHE_ZURICH:
        raise ValueError(f"cadena de fecha {texto!r}: se espera la medianoche de Zúrich en UTC")
    return date(int(m[3]), int(m[2]), int(m[1])) + timedelta(days=1)


def _fecha(p: Mapping[str, Any], prefijo: str) -> date:
    """De las columnas de año, mes y día. Sin `ValueError` no hay fecha: la fila va al informe.

    `datetime.date` rechaza el año 0 y los negativos, y aquí es lo correcto: CShapes empieza en
    1886, así que un año así es una fila rota y no algo antes de Cristo que convertir.
    """
    try:
        return date(int(p[f"{prefijo}year"]), int(p[f"{prefijo}month"]), int(p[f"{prefijo}day"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{prefijo}: {exc}") from exc


def _pg(d: date) -> str:
    return fecha_pg(d.year, d.month, d.day)


def _duda_de_dia(d: date) -> str | None:
    """¿Este día podría ser el valor por defecto del codebook? `year`, `month` o nada."""
    if d.day != 1:
        return None
    return "year" if d.month == 1 else "month"


def _ultimo_dia_de(d: date, duda: str) -> date:
    if duda == "year":
        return date(d.year, 12, 31)
    return date(d.year, d.month, ultimo_dia(d.year, d.month))


@dataclass(frozen=True)
class Atributos:
    """Lo que solo está en el paquete R."""

    status: str
    owner: str
    b_def: int


@dataclass(frozen=True)
class Ocupacion:
    """Un vínculo `occupies`: el `owner` sobre el territorio de la unidad. Lo escribe `carga_extra`.

    `hist.tie` no tiene `src_ref`: su identidad es (ocupante, ocupada, inicio).
    """

    ocupada: str
    ocupante: str
    vigencia: Vigencia
    nota: str


def _lee_paquete(contenido: bytes) -> dict[tuple[int, str, str], Atributos]:
    """`status`, `owner` y `b_def` por (gwcode, primer día, último día). Sin ejecutar nada de R."""
    try:
        with tarfile.open(fileobj=io.BytesIO(contenido), mode="r:gz") as tar:
            entrada = tar.extractfile(ENTRADA_TOPOJSON)
            if entrada is None:
                raise KeyError(ENTRADA_TOPOJSON)
            bruto = entrada.read()
        topologia = json.loads(lzma.decompress(bruto))
        geometrias = topologia["objects"][OBJETO_TOPOJSON]["geometries"]
    except (tarfile.TarError, lzma.LZMAError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"cshapes_2_0: el paquete R no se puede leer: {exc!r}") from exc
    out: dict[tuple[int, str, str], Atributos] = {}
    for g in geometrias:
        p = g["properties"]
        out[(int(p["gwcode"]), str(p["start"]), str(p["end"]))] = Atributos(
            str(p["status"]), str(p["owner"]), int(p["b_def"]))
    return out


def _nombres(cntry_name: str) -> list[Nombre]:
    """El nombre tal cual, y sus alias: «Russia (Soviet Union)» es Russia y Soviet Union.

    Lo mismo fuera de los paréntesis: «Italy/Sardinia» es Italy y Sardinia, y «Vietnam, Republic of»
    es Vietnam y Republic of Vietnam, que sin esto no casarían con nada. Un paréntesis con coma no
    es un alias («Kashmir (North, Azad)» es una parte).
    """
    alias: list[str] = []
    base = limpia_texto(_RE_PARENTESIS.sub(" ", cntry_name))
    if base != cntry_name:
        alias.append(base)
    partes = [a.strip() for a in base.split("/")]
    if len(partes) > 1:
        alias.extend(partes)
    cabeza, coma, cola = base.partition(",")
    if coma:
        alias.extend([cabeza.strip(), f"{cola.strip()} {cabeza.strip()}"])
    for grupo in _RE_PARENTESIS.findall(cntry_name):
        if "," not in grupo:
            alias.extend(a.strip() for a in grupo.split("/"))
    if cntry_name in GRAFIAS:
        alias.append(GRAFIAS[cntry_name])
    return [Nombre(cntry_name, "en", "common", True),
            *(Nombre(a, "en", "alternative") for a in dict.fromkeys(alias) if a)]


def _capital(p: Mapping[str, Any]) -> dict[str, Any] | None:
    nombre = limpia_texto(p.get("capname"))
    lon, lat = p.get("caplong"), p.get("caplat")
    if not nombre or not isinstance(lon, int | float) or not isinstance(lat, int | float):
        return None
    return {"nombre": nombre, "lon": lon, "lat": lat}


def _cadenas(p: Mapping[str, Any], inicio: date, ultimo: date, c: Counter) -> list[str]:
    """Contrasta las cadenas con las columnas. Lo que no cuadra se cuenta y se dice, y no tumba
    la fila: las columnas ya coinciden con las del paquete, que es otro fichero."""
    mal: list[str] = []
    for campo, dia in (("gwsdate", inicio), ("gwedate", ultimo)):
        texto = str(p.get(campo) or "")
        try:
            coincide = dia_de_cadena(texto) == dia
        except ValueError:
            coincide = False
        if coincide:
            c["cadenas_desfasadas_corregidas"] += 1
        else:
            c["cadenas_incoherentes"] += 1
            mal.append(f"{campo}={texto!r}")
    return mal


@dataclass
class _Fila:
    gwcode: str
    nombre: str
    inicio: date
    ultimo: date
    atributos: Atributos
    locator: str
    geom: bytes
    capital: dict[str, Any] | None
    area: Any
    cadenas_mal: list[str]


def _vigencia_fila(f: _Fila, anterior: _Fila | None = None
                   ) -> tuple[Vigencia, str | None, str | None]:
    """La vigencia de la fila y qué precisión podría tener de verdad cada extremo.

    `anterior`: la fila anterior de la unidad. Si acaba en un día por defecto y esta empieza justo
    después, el corte es el mismo y la duda también.
    """
    fin = f.ultimo + timedelta(days=1)
    duda_ini = None if f.inicio == PRIMER_DIA else _duda_de_dia(f.inicio)
    if (duda_ini is None and anterior is not None
            and anterior.ultimo + timedelta(days=1) == f.inicio):
        duda_ini = _duda_de_dia(anterior.ultimo)
    duda_fin = None if f.ultimo == ULTIMO_DIA else _duda_de_dia(fin) or _duda_de_dia(f.ultimo)
    tarde = f.inicio
    if duda_ini:
        # `min`: sin pasar del último día de la fila, para que `certain` no quede vacío.
        tarde = min(_ultimo_dia_de(f.inicio, duda_ini), f.ultimo)
    return Vigencia(_pg(f.inicio), _pg(tarde), _pg(fin), _pg(fin), "day"), duda_ini, duda_fin


_TEXTO_DUDA = {"year": "de año", "month": "de mes"}
_TEXTO_STATUS = {"independent": "independiente", "colony": "colonia",
                 "protectorate": "protectorado", "mandate": "mandato", "occupied": "ocupado",
                 "N/A": "sin estatus (N/A)"}


def _nota_linde(f: _Fila, duda_ini: str | None, duda_fin: str | None,
                nombre_owner: str | None) -> str:
    a = f.atributos
    status = _TEXTO_STATUS.get(a.status, a.status)
    if a.status not in (STATUS_INDEPENDIENTE, "N/A"):
        status += f", owner {a.owner} ({nombre_owner or 'no es un gwcode'})"
    partes = [f"CShapes {f.gwcode}, del {f.inicio} al {f.ultimo} (último día incluido). "
              f"Estatus: {status}."]
    if a.b_def == 0:
        partes.append("Fronteras parcialmente indefinidas (b_def=0).")
    if f.capital:
        partes.append(f"Capital: {f.capital['nombre']} ({f.capital['lon']}, {f.capital['lat']}).")
    if f.inicio == PRIMER_DIA:
        partes.append("El 1886-01-01 es el principio de los datos, no de la entidad.")
    if f.ultimo == ULTIMO_DIA:
        partes.append("El 2019-12-31 es el final de los datos, no de la entidad.")
    if duda_ini:
        donde = "el codebook usa ese día" if f.inicio.day == 1 else \
            "empieza justo después de un día que el codebook usa"
        partes.append(f"Inicio: precisión quizá {_TEXTO_DUDA[duda_ini]}; {donde} cuando no conoce "
                      "el exacto.")
    if duda_fin:
        donde = "su último día es uno que el codebook usa" if f.ultimo.day == 1 else \
            "cae justo antes de un día que el codebook usa"
        partes.append(f"Final: precisión quizá {_TEXTO_DUDA[duda_fin]}; {donde} cuando no conoce "
                      "el exacto.")
    if f.cadenas_mal:
        partes.append(f"Cadenas de fecha incoherentes: {', '.join(f.cadenas_mal)}.")
    return " ".join(partes)


def _nota_unidad(gwcode: str, filas: Sequence[_Fila]) -> str:
    partes = [f"Unidad de CShapes (gwcode {gwcode}) tal como la define el dataset: puede atravesar "
              "varios regímenes, y lo que es en cada tramo va en hist.equivalencia."]
    if len(gwcode) >= 4:
        partes.append("Código propio de CShapes, no de Gleditsch-Ward.")
    huecos = [f"{a.ultimo + timedelta(days=1)} a {b.inicio}"
              for a, b in zip(filas, filas[1:], strict=False)
              if b.inicio != a.ultimo + timedelta(days=1)]
    if huecos:
        partes.append(f"Sin fila en: {'; '.join(huecos)} (no es un dato perdido).")
    if filas[0].inicio == PRIMER_DIA:
        partes.append("Los datos empiezan el 1886-01-01: no es su fundación.")
    if filas[-1].ultimo == ULTIMO_DIA:
        partes.append("Los datos acaban el 2019-12-31: no es su final.")
    return " ".join(partes)


def _vigencia_unidad(filas: Sequence[_Fila]) -> Vigencia:
    ini = _pg(filas[0].inicio)
    ultimo = max(f.ultimo for f in filas)
    fin = _pg(ultimo + timedelta(days=1))
    # Sin `end_latest`: que los datos acaben no dice que el estado acabe. Las lindes sí se cierran
    # ahí, que es lo que se pinta; ver la cabecera.
    return Vigencia(ini, ini, fin, None if ultimo == ULTIMO_DIA else fin, "day")


def _lee_filas(features: Sequence[Mapping[str, Any]],
               atributos: Mapping[tuple[int, str, str], Atributos],
               informe: list[FilaInforme], c: Counter) -> list[_Fila]:
    """Las filas que se pueden cargar. El resto, al informe con su motivo."""
    filas: list[_Fila] = []
    vistas: set[tuple[int, str, str]] = set()
    sin_casar: list[tuple[int, str, str]] = []
    #: Las omitidas no son un desacuerdo entre los dos ficheros: su fila del paquete no sobra.
    omitidas: set[tuple[int, str, str]] = set()
    sin_fecha: Counter[int] = Counter()
    sin_codigo = 0
    previa: dict[str, bytes] = {}

    def omitida(locator: str, motivo: str, nombre: str | None = None, **detalle: Any) -> None:
        informe.append(FilaInforme(locator, "omitida", motivo, nombre=nombre, detalle=detalle))
        c[f"filas_omitidas:{motivo}"] += 1

    for i, ft in enumerate(features):
        p = ft.get("properties") or {}
        c["filas_leidas"] += 1
        indice = f"fila {i + 1} del GeoJSON"
        bruto = p.get("gwcode")
        if not isinstance(bruto, int) or isinstance(bruto, bool) or bruto <= 0:
            omitida(indice, MOTIVO_SIN_GWCODE, limpia_texto(p.get("cntry_name")) or None,
                    gwcode=bruto)
            sin_codigo += 1
            continue
        gwcode = str(bruto)
        nombre = limpia_texto(p.get("cntry_name"))
        try:
            inicio, ultimo = _fecha(p, "gws"), _fecha(p, "gwe")
        except ValueError as exc:
            omitida(f"{indice} (gwcode {gwcode})", MOTIVO_FECHA, nombre or None, error=str(exc))
            sin_fecha[bruto] += 1
            continue
        clave = (bruto, inicio.isoformat(), ultimo.isoformat())
        if not nombre:
            omitida(f"{indice} (gwcode {gwcode})", MOTIVO_SIN_NOMBRE, gwcode=bruto)
            omitidas.add(clave)
            continue
        locator = f"gwcode {gwcode}, del {inicio} al {ultimo}"
        if ultimo < inicio:
            omitida(locator, MOTIVO_FECHAS_AL_REVES, nombre)
            omitidas.add(clave)
            continue
        if clave in vistas:
            # El `locator` de la primera ya está: esta necesita otro para no pisarla en el informe.
            omitida(f"{locator} ({indice})", MOTIVO_REPETIDA, nombre)
            continue
        vistas.add(clave)
        attrs = atributos.get(clave)
        if attrs is None:
            sin_casar.append(clave)
            continue
        fin = _pg(ultimo + timedelta(days=1))
        geom, motivo = normaliza_geometria(ft.get("geometry"))
        if geom is None:
            informe.append(FilaInforme(locator, "rechazada", motivo, nombre=nombre,
                                       start_earliest=_pg(inicio), end_latest=fin))
            c[f"filas_rechazadas:{motivo.split(':')[0]}"] += 1
            continue
        c[f"status:{attrs.status}"] += 1
        if _invalida(ft.get("geometry")):
            c["geometrias_reparadas"] += 1
        if previa.get(gwcode) == geom:
            # Un corte sin cambio de frontera: de capital o de estatus (Jamaica, 1962). Se queda,
            # porque es otra fila de la fuente y el estatus de cada una es distinto.
            c["filas_con_la_geometria_de_la_anterior"] += 1
        previa[gwcode] = geom
        filas.append(_Fila(gwcode, nombre, inicio, ultimo, attrs, locator, geom, _capital(p),
                           p.get("area"), _cadenas(p, inicio, ultimo, c)))
    sobran: list[tuple[int, str, str]] = []
    for clave in sorted(set(atributos) - vistas - omitidas):
        # Sin fecha legible no hay clave: se descuenta una fila del paquete de ese mismo gwcode.
        if sin_fecha[clave[0]]:
            sin_fecha[clave[0]] -= 1
        else:
            sobran.append(clave)
    if sin_casar or sobran:
        # Una fila sin gwcode no se puede emparejar con nada: si es de esas, hay que saberlo.
        aviso = f" Además, {sin_codigo} filas del GeoJSON sin gwcode, que pueden ser esas." \
            if sobran and sin_codigo else ""
        raise ValueError(
            f"cshapes_2_0: el GeoJSON y el paquete R no son de la misma versión: {len(sin_casar)} "
            f"filas sin atributos ({sin_casar[:3]}) y {len(sobran)} filas del paquete sin "
            f"geometría ({sobran[:3]}).{aviso} No se carga nada: sin estatus, la capa diría otra "
            "cosa.")
    return filas


def _invalida(g: Mapping[str, Any] | None) -> bool:
    try:
        return not shape(g).is_valid
    except Exception:  # shapely: ya lo ha dicho `normaliza_geometria`
        return False


def normaliza(captura: Captura) -> Lote:
    """Puro: sin BD ni red. Una linde por fila; una unidad por gwcode."""
    anexo = captura.extra.get(ANEXO_PAQUETE)
    if anexo is None:
        raise ValueError(f"cshapes_2_0: la captura no trae el paquete R ({ANEXO_PAQUETE})")
    atributos = _lee_paquete(anexo.contenido)
    datos = json.loads(captura.contenido)
    lote = Lote(
        version="2.0",
        version_ref={"sha256": captura.sha256, "paquete_r_sha256": sha256(anexo.contenido),
                     "paquete_r_url": anexo.url, "paquete_r_entrada": ENTRADA_TOPOJSON},
        atribucion=FUENTE.atribucion, aviso=AVISO)
    c = lote.contadores
    filas = _lee_filas(datos.get("features") or [], atributos, lote.informe, c)

    por_unidad: dict[str, list[_Fila]] = defaultdict(list)
    for f in filas:
        por_unidad[f.gwcode].append(f)
    for lista in por_unidad.values():
        lista.sort(key=lambda f: f.inicio)
    nombre_de = {g: lista[0].nombre for g, lista in por_unidad.items()}

    for gwcode, lista in por_unidad.items():
        lote.unidades.append(Unidad(gwcode, _nombres(lista[0].nombre), _vigencia_unidad(lista),
                                    kind="dataset_unit", nota=_nota_unidad(gwcode, lista)))
    ocupaciones: list[Ocupacion] = []
    anterior: _Fila | None = None
    for f in sorted(filas, key=lambda f: (int(f.gwcode), f.inicio)):
        v, duda_ini, duda_fin = _vigencia_fila(
            f, anterior if anterior is not None and anterior.gwcode == f.gwcode else None)
        anterior = f
        a = f.atributos
        owner_ok = a.owner if a.owner in nombre_de and a.owner != f.gwcode else None
        nota = _nota_linde(f, duda_ini, duda_fin, nombre_de.get(a.owner))
        lote.lindes.append(Linde(
            unidad=f.gwcode, src_ref=f"cshapes:{f.gwcode}:{f.inicio}", locator=f.locator,
            geom=f.geom, vigencia=v, nota=nota,
            **(LINDE_INDEFINIDA if a.b_def == 0 else {})))
        c["lindes_con_fronteras_indefinidas"] += a.b_def == 0
        c["capitales"] += f.capital is not None
        c["inicios_en_el_borde_de_los_datos"] += f.inicio == PRIMER_DIA
        c["finales_en_el_borde_de_los_datos"] += f.ultimo == ULTIMO_DIA
        if duda_ini:
            c[f"inicios_quiza_{duda_ini}"] += 1
        if duda_fin:
            c[f"finales_quiza_{duda_fin}"] += 1
        lote.informe.append(FilaInforme(
            f.locator, "cargada", nombre=f.nombre, unidad=f.gwcode, start_earliest=v.start_earliest,
            end_latest=v.end_latest,
            detalle={"gwcode": int(f.gwcode), "ultimo_dia_fuente": f.ultimo.isoformat(),
                     "status": a.status, "owner": a.owner, "owner_nombre": nombre_de.get(a.owner),
                     "b_def": a.b_def, "capital": f.capital, "area_km2": f.area,
                     "precision_inicio": duda_ini, "precision_final": duda_fin,
                     "cadenas_incoherentes": f.cadenas_mal}))
        if a.status == STATUS_INDEPENDIENTE:
            continue
        if owner_ok is None:
            # Danzig (0), West Irian (1) y Marruecos (N/A, el propio 600).
            c[f"sin_relacion:owner_{a.owner}_status_{a.status}"] += 1
        elif a.status == STATUS_OCUPADO:
            ocupaciones.append(Ocupacion(
                f.gwcode, owner_ok, v, f"{f.locator}: status=occupied, owner={a.owner}"))
            c["ocupaciones"] += 1
        elif a.status in RELACION_DE_STATUS:
            lote.relaciones.append(Relacion(
                f.gwcode, owner_ok, RELACION_DE_STATUS[a.status],
                f"cshapes:{f.gwcode}:{f.inicio}:{a.status}", v,
                attrs={"status": a.status, "owner_gwcode": int(a.owner)},
                nota=f"{f.locator}: status={a.status}, owner={a.owner}"
                     + (f" ({nombre_de[a.owner]})" if a.owner in nombre_de else "")))
            c[f"relaciones:{RELACION_DE_STATUS[a.status]}"] += 1
        else:
            c[f"sin_relacion:status_{a.status}"] += 1
    lote.extra["ocupaciones"] = ocupaciones
    lote.propuestas.extend(
        Propuesta(g, "casamiento_dudoso", motivo, [destino], {"origen": "cshapes.DUDAS_CONOCIDAS"})
        for g, (destino, motivo) in DUDAS_CONOCIDAS.items() if g in por_unidad)
    return lote


# ── Lo propio de la carga ─────────────────────────────────────────────────────


def _fecha_edtf(t: str) -> str | None:
    """`YYYY`, `YYYY-MM` o `YYYY-MM-DD` de los cruces (su primer día). `ValueError` si otra cosa."""
    m = _RE_EDTF.fullmatch(t.strip())
    if m is None:
        raise ValueError(f"fecha de cruce {t!r}")
    d = date(int(m[1]), int(m[2] or 1), int(m[3] or 1))
    return _pg(d)


def evidencias_de_cruces(filas: Sequence[Sequence[Any]], c: Counter) -> list[EvidenciaIdentidad]:
    """Las filas de `staging.hist_cruce` que son evidencia. Puro: lo que no sirve, se cuenta.

    `same-state` es `misma`. `dependency` quiere decir que el destino administró un territorio de
    esta unidad (`cshapes-200` → British Raj: la India colonial es del Reino Unido);
    `dependencia_de` afirmaría lo contrario, que el Reino Unido depende del Raj, así que va como
    `contiene`, con el tipo original en el texto. Ninguna relación de la 160 lo dice mejor, y
    `contiene` aquí NO es inclusión geométrica: en CShapes son unidades disjuntas (IoU 0), y el
    texto lo avisa. Un enlace a otro dataset (`cliopatria-…`) o a una polity sin referencia estable
    no puede ser una equivalencia: se queda en staging y se cuenta.
    """
    out: list[EvidenciaIdentidad] = []
    for ref_origen, ref_destino, tipo, por_que, desde, hasta, revisado, licencia in filas:
        c["cruces_leidos"] += 1
        m = _RE_REF_ORIGEN.fullmatch(ref_origen)
        if m is None:
            c["cruces_con_origen_ilegible"] += 1
            continue
        if not RE_DESTINO.fullmatch(ref_destino):
            motivo = "a_otro_dataset" if ref_destino.startswith("cliopatria-") else "sin_referencia"
            c[f"cruces_{motivo}"] += 1
            continue
        relacion = {"same-state": "misma", "dependency": "contiene"}.get(tipo)
        if relacion is None:
            c[f"cruces_de_tipo_desconocido:{tipo}"] += 1
            continue
        try:
            ini = _fecha_edtf(desde) if desde else None
            fin = _fecha_edtf(hasta) if hasta else None
        except ValueError:
            c["cruces_con_fecha_ilegible"] += 1
            continue
        vigencia = Vigencia(ini, ini, fin, fin, "day") if ini or fin else None
        texto = f"ChronoAtlas ({tipo}" + (AVISO_DEPENDENCIA if tipo == "dependency" else "") + ")" \
            + (f": {por_que}" if por_que else "")
        out.append(EvidenciaIdentidad(
            m[1], ref_destino, "cruce_chronoatlas", texto, relacion=relacion, licencia=licencia,
            vigencia=vigencia, confidence="probable" if revisado else "possible"))
        c["cruces_como_evidencia"] += 1
    return out


def _escribe_ocupaciones(cur: Any, f: Fuente, lote: Lote, afs: Any, claves: Mapping[str, str],
                         c: Counter) -> None:
    """Por (ocupante, territorio, inicio): lo igual no se toca y lo que sobra se va.

    La escritura cuenta en `relaciones_*` además de en lo suyo: `hist_fuentes.cambios` solo mira
    sus contadores, y un segundo run tiene que poder decir que aquí cambió algo.
    """
    ocupaciones: list[Ocupacion] = lote.extra.get("ocupaciones") or []
    asrt = afs.de(f"{f.source_id}: ocupaciones", nota="status=occupied del paquete R: el owner "
                  "ocupa el territorio de la unidad, sin soberanía.")
    cur.execute("""SELECT t.subject_id, t.territory_id FROM hist.v_tie_interp t
                    WHERE t.interpretacion = %s AND t.tie_type = 'sovereign_of'""",
                (f.interpretacion,))
    territorio_de = {str(a): str(b) for a, b in cur.fetchall()}
    cur.execute("""SELECT id, subject_id, territory_id, start_earliest::text, start_latest::text,
                          end_earliest::text, end_latest::text, note
                     FROM hist.tie WHERE assertion_id = %s AND tie_type = 'occupies'""", (asrt,))
    actuales = {(str(s), str(t), a): (str(i), a, b, e1, e2, n)
                for i, s, t, a, b, e1, e2, n in cur.fetchall()}
    vistos: set[tuple[str, str, str | None]] = set()
    for o in ocupaciones:
        s, t = claves[o.ocupante], territorio_de[claves[o.ocupada]]
        v = o.vigencia
        k = (s, t, v.start_earliest)
        vistos.add(k)
        a = actuales.get(k)
        if a is None:
            cur.execute(
                """INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                        start_latest, end_earliest, end_latest, precision, note, assertion_id)
                   VALUES (%s,%s,'occupies',%s::date,%s::date,%s::date,%s::date,%s,%s,%s)""",
                (s, t, *v.puntos(), v.precision, o.nota, asrt))
            c["ocupaciones_escritas"] += 1
            c["relaciones_escritas"] += 1
        elif a[1:] != (*v.puntos(), o.nota):
            cur.execute(
                """UPDATE hist.tie SET start_latest=%s::date, end_earliest=%s::date,
                          end_latest=%s::date, note=%s WHERE id=%s""",
                (v.start_latest, v.end_earliest, v.end_latest, o.nota, a[0]))
            c["ocupaciones_escritas"] += 1
            c["relaciones_escritas"] += 1
    sobran = [a[0] for k, a in actuales.items() if k not in vistos]
    if sobran:
        cur.execute("DELETE FROM hist.tie WHERE id = ANY(%s::uuid[])", (sobran,))
        c["ocupaciones_borradas"] += cur.rowcount
        c["relaciones_borradas"] += cur.rowcount


def resta_tramos(tramo: _Tramo, cubiertos: Sequence[_Tramo]) -> list[_Tramo]:
    """Lo de `tramo` que no cae en ninguno de `cubiertos`, en orden. Puro."""
    restos = [tramo]
    for c in cubiertos:
        nuevos: list[_Tramo] = []
        for r in restos:
            if not r.solapa(c):
                nuevos.append(r)
                continue
            if c.ini is not None and (r.ini is None or c.ini > r.ini):
                nuevos.append(_Tramo(r.ini, c.ini, r.ini_txt, c.ini_txt))
            if c.fin is not None and (r.fin is None or c.fin < r.fin):
                nuevos.append(_Tramo(c.fin, r.fin, c.fin_txt, r.fin_txt))
        restos = nuevos
    return restos


def _dudas_fuera_de_los_cruces(cur: Any, f: Fuente, lote: Lote, afs: Any,
                               claves: Mapping[str, str], c: Counter) -> list[Propuesta]:
    """Lo que el nombre dice de una unidad con cruce, en el tiempo que ese cruce no cubre.

    `resuelve_identidad` no busca por nombre en una unidad con alguna evidencia aceptada. Para saber
    cuáles serán se le pregunta a ella misma, sin nombres, en vez de copiar sus reglas. Se mide con
    los mismos umbrales, pero aquí no se casa nada: hay un cruce que dice otra cosa de otro tiempo,
    y decidir cómo encajan los dos es de una persona. Un `contiene` no cubre tiempo ninguno: dice
    qué administró, no qué es.

    Corre antes de que la tubería aplique `hist_identidad_revisada.csv`: una decisión nueva quita
    su duda en la carga siguiente, no en la que entra.
    """
    humanas = _humanas(cur, afs.interp)
    aceptadas, _ = resuelve_identidad(cur, replace(f, casa_por_nombre=False),
                                      replace(lote, propuestas=[]), claves, humanas=humanas)
    if not aceptadas:
        return []
    por_nombre = _destinos_por_nombre(cur)
    tramos = _tramos_polities(cur)
    out: list[Propuesta] = []
    for u in lote.unidades:
        if u.clave not in aceptadas or u.clave not in claves:
            continue
        pid = claves[u.clave]
        hs = humanas.get(pid, ())
        huecos = resta_tramos(tramos[pid], [
            *(x.tramo for x in aceptadas[u.clave] if x.relacion == "misma"),
            *(h.tramo for h in hs if h.relacion == "misma")])
        cands: dict[str, tuple[float, int]] = {}
        for d in sorted({d for n in u.nombres
                         for d in por_nombre.get(normaliza_nombre(n.texto), [])}):
            suma, dias = 0.0, 0
            for hueco in huecos:
                t = hueco.corta(tramos[d])
                iou = None
                if not t.vacio and not _contradice(hs, d, "misma", t):
                    iou = _iou_con_destino(cur, f, pid, d, t)
                if iou is not None:
                    suma += iou * (t.dias() or 0)
                    dias += t.dias() or 0
            if dias and suma / dias > IOU_NOMBRE:
                cands[d] = (suma / dias, dias)
        if cands:
            c["dudas_fuera_de_los_cruces"] += 1
            out.append(Propuesta(
                u.clave, "casamiento_dudoso",
                "el nombre casa con una polity en un tiempo que los cruces de ChronoAtlas no "
                "cubren",
                sorted(cands),
                {"origen": ORIGEN_FUERA_DE_CRUCES,
                 "iou": {d: round(i, 4) for d, (i, _) in cands.items()},
                 "dias_sin_cubrir": {d: n for d, (_, n) in cands.items()}},
                f.licencia_spdx))
    return out


def carga_extra(cur: Any, f: Fuente, lote: Lote, afs: Any, claves: Mapping[str, str],
                c: Counter) -> None:
    """Las ocupaciones, y los cruces de ChronoAtlas como evidencia, con su vigencia y su licencia.

    Si ChronoAtlas no se ha cargado, la tabla está vacía y CShapes carga igual, sin esa evidencia.
    """
    _escribe_ocupaciones(cur, f, lote, afs, claves, c)
    cur.execute("""SELECT ref_origen, ref_destino, tipo, por_que, desde, hasta, revisado, licencia
                     FROM staging.hist_cruce WHERE dataset = %s
                    ORDER BY ref_origen, ref_destino, tipo, desde, hasta""", (f.source_id,))
    # Sustituye y no añade: un mismo `Lote` puede volver a cargarse.
    lote.identidad = [e for e in lote.identidad if e.metodo != "cruce_chronoatlas"] + \
        evidencias_de_cruces(cur.fetchall(), c)
    lote.propuestas = [p for p in lote.propuestas
                       if p.evidencia.get("origen") != ORIGEN_FUERA_DE_CRUCES] + \
        _dudas_fuera_de_los_cruces(cur, f, lote, afs, claves, c)

