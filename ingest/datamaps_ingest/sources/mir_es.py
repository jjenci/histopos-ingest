"""Senado, europeas y municipales de España desde los DAT del Ministerio del Interior.

El Congreso tiene su propio camino (`cli.ingest-23j` / `ingest-congreso`, por mesa,
intacto). Esto lee el ZIP `_MUNI` de los otros tipos (spec: FICHEROS.rtf del propio
ZIP; posiciones contrastadas con `src/includes/formats.php` del mirror
JaimeObregon/infoelectoral):

  02  fecha del proceso
  03  candidaturas (siglas, cabeceras provincial/autonómica/nacional)
  04  candidatos (Senado: código de senador → candidatura y «elegido»)
  05  totales por municipio (población de derecho, censo, votos, magnitud)
  06  votos por municipio y candidatura (o senador). Distrito 99 = total municipal
  07  totales de ámbito superior (circunscripción, CCAA, nación; CERA incluido)
  08  votos de ámbito superior por candidatura (o senador), con los escaños
  11  (municipales) totales de los municipios de menos de 250 habitantes
  12  (municipales) votos por candidatura y candidato en esos municipios

Todas las posiciones de abajo son 0-based y medio abiertas ([a:b]); la spec las da
1-based e inclusivas.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date

from .. import reparto_es
from ..load import _normalizar_sigla, _raiz_nacional
from ..net import PoliteSession
from . import mir
from .elecciones_base import (
    Circunscripcion,
    Descarga,
    EleccionMeta,
    Fila,
    Parseado,
    Partido,
    ValidacionError,
    validar,
)

SOURCE_ID = mir.SOURCE_ID
AGENT_NAME = "ingest-mir"
PARSER_VERSION = "mir_es-1"

#: Nombre del CLI → código TT de FICHEROS.rtf.
TIPOS: dict[str, str] = {"senado": "03", "europeas": "07", "municipales": "04"}

#: TT → jurisdicción de la 155.
JURISDICCION: dict[str, str] = {"03": "ES-SE", "07": "ES-EP", "04": "ES-MU"}

#: TT → esquema de `geo.entidad_codigo` de la circunscripción.
ESQUEMA_CIRC: dict[str, str] = {
    "03": "es_senado_circ",     # provincias ('42') e islas ('071')
    "07": "es_europeas_circ",   # 'ES'
    "04": "ine_municipio",      # el municipio es la circunscripción
}

#: TT → ficheros NN del ZIP `_MUNI` que hacen falta (sin el 04 de candidatos de las
#: municipales: 30 MB que no se usan).
FICHEROS: dict[str, tuple[str, ...]] = {
    "03": ("02", "03", "04", "05", "06", "07", "08"),
    "07": ("02", "03", "05", "06", "07", "08"),
    "04": ("02", "03", "05", "06", "07", "08", "11", "12"),
}

_DENOMINACION = {"03": "Senado", "07": "Europeas", "04": "Municipales"}
_INICIAL_MES = "EFMAMJJASOND"

#: Provincias cuyas circunscripciones del Senado son islas (distritos 1-7 del 07/08).
PROVINCIAS_INSULARES = ("07", "35", "38")

# ── Registros ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Proceso:
    """Fichero 02: el proceso electoral (se usa la primera línea)."""

    tipo: str
    anio: int
    mes: int
    fecha: date


@dataclass(frozen=True)
class Totales:
    """Cifras de un ámbito (municipio en 05/11, circunscripción o más en 07).

    `votantes` es la suma de papeletas en blanco, nulas y a candidaturas (como
    `mir.TotalesMesa`): los avances del día son cifras intermedias."""

    ca: str
    provincia: str
    municipio: str          # '' en el 07
    distrito: str           # 05: distrito municipal ('99' = total) · 07: distrito electoral
    nombre: str
    poblacion: int
    censo_ine: int
    censo_escrutinio: int
    blancos: int
    nulos: int
    candidaturas: int
    escanos: int

    @property
    def votantes(self) -> int:
        return self.blancos + self.nulos + self.candidaturas

    @property
    def validos(self) -> int:
        return self.blancos + self.candidaturas

    def como_totales_mesa(self) -> mir.TotalesMesa:
        """Forma que esperan `load.upsert_censo_*` (censo = censo INE, como el Congreso)."""
        return mir.TotalesMesa(
            provincia=self.provincia, municipio=self.municipio, distrito="", seccion="",
            mesa="", censo=self.censo_ine, votantes=self.votantes,
            votos_validos=self.validos, votos_blancos=self.blancos, votos_nulos=self.nulos,
        )


@dataclass(frozen=True)
class Votos:
    """Votos de una candidatura (o un senador, en el Senado) en un ámbito.

    06: provincia + municipio + distrito municipal. 08: ca + provincia + distrito
    electoral. 12: provincia + municipio (distrito '99')."""

    ca: str
    provincia: str
    municipio: str
    distrito: str
    codigo: str
    votos: int
    obtenidos: int


@dataclass(frozen=True)
class Candidato:
    """Fichero 04 (Senado): un candidato con su código de senador."""

    codigo_senador: str     # provincia(2) + distrito(1) + orden(3), como en el 06/08
    candidatura: str
    elegido: bool


@dataclass(frozen=True)
class CandidatoMunicipal:
    """Fichero 12: un candidato de lista abierta (municipios de menos de 250 hab.)."""

    provincia: str
    municipio: str
    candidatura: str
    votos_candidatura: int
    obtenidos_candidatura: int
    votos: int
    elegido: bool


# ── Parsers ──────────────────────────────────────────────────────────────────


def _int(s: str) -> int:
    s = s.strip()
    return int(s) if s else 0


def parse_02(content: bytes) -> Proceso:
    """tipo(1-2) año(3-6) mes(7-8) … día(13-14) mes(15-16) año(17-20) de celebración."""
    for line in mir.lineas(content):
        if len(line) < 20:
            continue
        return Proceso(
            tipo=line[0:2], anio=int(line[2:6]), mes=int(line[6:8]),
            fecha=date(int(line[16:20]), int(line[14:16]), int(line[12:14])),
        )
    raise ValueError("fichero 02 vacío")


def parse_03(content: bytes) -> dict[str, mir.Candidatura]:
    return mir.parse_candidaturas_lineas(mir.lineas(content))


def parse_04_senado(content: bytes) -> dict[str, Candidato]:
    """provincia(10-11) distrito(12) orden de senador(13-15) candidatura(16-21)
    … elegido(120, 'S'/'N')."""
    out: dict[str, Candidato] = {}
    for line in mir.lineas(content):
        if len(line) < 120:
            continue
        codigo = line[9:15]
        out[codigo] = Candidato(
            codigo_senador=codigo, candidatura=line[15:21], elegido=line[119] == "S",
        )
    return out


def parse_05(content: bytes) -> Iterator[Totales]:
    """ca(10-11) provincia(12-13) municipio(14-16) distrito(17-18) nombre(19-118)
    población de derecho(129-136) censo INE(142-149) censo escrutinio(150-157)
    blancos(190-197) nulos(198-205) a candidaturas(206-213) escaños(214-216)."""
    for line in mir.lineas(content):
        if len(line) < 216:
            continue
        yield Totales(
            ca=line[9:11], provincia=line[11:13], municipio=line[13:16],
            distrito=line[16:18], nombre=line[18:118].strip(),
            poblacion=_int(line[128:136]), censo_ine=_int(line[141:149]),
            censo_escrutinio=_int(line[149:157]), blancos=_int(line[189:197]),
            nulos=_int(line[197:205]), candidaturas=_int(line[205:213]),
            escanos=_int(line[213:216]),
        )


def parse_06(content: bytes) -> Iterator[Votos]:
    """provincia(10-11) municipio(12-14) distrito municipal(15-16) código de
    candidatura o de senador(17-22) votos(23-30) candidatos obtenidos(31-33)."""
    for line in mir.lineas(content):
        if len(line) < 33:
            continue
        yield Votos(
            ca="", provincia=line[9:11], municipio=line[11:14], distrito=line[14:16],
            codigo=line[16:22], votos=_int(line[22:30]), obtenidos=_int(line[30:33]),
        )


def parse_07(content: bytes) -> Iterator[Totales]:
    """ca(10-11) provincia(12-13) distrito electoral(14) ámbito(15-64)
    población(65-72) censo INE(78-85) censo escrutinio(86-93) blancos(126-133)
    nulos(134-141) a candidaturas(142-149) escaños(150-155).

    ca 99 + provincia 99 = total nacional; provincia 99 = total de una CCAA;
    distrito 9 = la provincia entera (en el Senado, 1-7 son islas)."""
    for line in mir.lineas(content):
        if len(line) < 155:
            continue
        yield Totales(
            ca=line[9:11], provincia=line[11:13], municipio="", distrito=line[13],
            nombre=line[14:64].strip(), poblacion=_int(line[64:72]),
            censo_ine=_int(line[77:85]), censo_escrutinio=_int(line[85:93]),
            blancos=_int(line[125:133]), nulos=_int(line[133:141]),
            candidaturas=_int(line[141:149]), escanos=_int(line[149:155]),
        )


def parse_08(content: bytes) -> Iterator[Votos]:
    """ca(10-11) provincia(12-13) distrito electoral(14) código de candidatura o de
    senador(15-20) votos(21-28) candidatos obtenidos(29-33)."""
    for line in mir.lineas(content):
        if len(line) < 33:
            continue
        yield Votos(
            ca=line[9:11], provincia=line[11:13], municipio="", distrito=line[13],
            codigo=line[14:20], votos=_int(line[20:28]), obtenidos=_int(line[28:33]),
        )


def parse_11(content: bytes) -> Iterator[Totales]:
    """Municipios de menos de 250 habitantes. tipo de municipio(1-2: 08 = 100-250,
    09 = menos de 100) ca(10-11) provincia(12-13) municipio(14-16) nombre(17-116)
    población(126-128) censo INE(131-133) censo escrutinio(134-136) blancos(149-151)
    nulos(152-154) a candidaturas(155-157) escaños(158-159)."""
    for line in mir.lineas(content):
        if len(line) < 159:
            continue
        yield Totales(
            ca=line[9:11], provincia=line[11:13], municipio=line[13:16], distrito="99",
            nombre=line[16:116].strip(), poblacion=_int(line[125:128]),
            censo_ine=_int(line[130:133]), censo_escrutinio=_int(line[133:136]),
            blancos=_int(line[148:151]), nulos=_int(line[151:154]),
            candidaturas=_int(line[154:157]), escanos=_int(line[157:159]),
        )


def parse_12(content: bytes) -> Iterator[CandidatoMunicipal]:
    """provincia(10-11) municipio(12-14) candidatura(15-20) votos de la
    candidatura(21-23) candidatos obtenidos(24-25) … votos del candidato(120-122)
    elegido(123)."""
    for line in mir.lineas(content):
        if len(line) < 123:
            continue
        yield CandidatoMunicipal(
            provincia=line[9:11], municipio=line[11:14], candidatura=line[14:20],
            votos_candidatura=_int(line[20:23]), obtenidos_candidatura=_int(line[23:25]),
            votos=_int(line[119:122]), elegido=line[122] == "S",
        )


# ── Ficheros de una elección ─────────────────────────────────────────────────


def ficheros_por_nn(tipo: str, anio: int, mes: int, dats: Mapping[str, bytes]) -> dict[str, bytes]:
    """De los DAT por nombre ('06031911.DAT') a {NN: bytes}, solo los del tipo y la
    fecha pedidos (el ZIP de municipales trae también los 0510…0810 de diputaciones).
    Falta alguno de `FICHEROS[tipo]` → ValueError."""
    out: dict[str, bytes] = {}
    for nn in FICHEROS[tipo]:
        nombre = mir.nombre_dat(nn, tipo, anio, mes)
        if nombre not in dats:
            raise ValueError(f"falta {nombre} (hay: {sorted(dats)[:12]})")
        out[nn] = dats[nombre]
    return out


def descargar_mirror(session: PoliteSession, tipo: str, anio: int, mes: int) -> list[Descarga]:
    """Los DAT de `FICHEROS[tipo]` del mirror JaimeObregon (commit fijado)."""
    descargas: list[Descarga] = []
    for nn in FICHEROS[tipo]:
        url = mir.url_mirror(tipo, anio, mes, nn)
        resp = session.get(url)
        descargas.append(Descarga(
            url=url, content=resp.content, content_type="text/plain", extension="dat",
            http_status=resp.status, headers=dict(resp.headers),
        ))
    return descargas


def dats_de_descargas(descargas: list[Descarga]) -> dict[str, bytes]:
    """{nombre DAT → bytes} de lo bajado: un ZIP oficial o DAT sueltos del mirror."""
    out: dict[str, bytes] = {}
    for d in descargas:
        if d.extension == "zip":
            out.update(mir.leer_zip(d.content))
        else:
            out[d.url.rsplit("/", 1)[-1].upper()] = d.content
    return out


# ── Resultado del adaptador ──────────────────────────────────────────────────


@dataclass
class CargaMir:
    """Todo lo que el cargador escribe de una elección, ya validado.

    Los votos y escaños van por código MIR **representativo** del partido (`reps`):
    todas las candidaturas que acaban en el mismo partido (federaciones con la misma
    cabecera nacional, siglas que se normalizan igual) se juntan antes, porque en el
    Senado los votos de un partido son el MÁXIMO de sus candidatos, no la suma."""

    tipo: str
    meta: EleccionMeta
    candidaturas: dict[str, mir.Candidatura]
    #: código representativo → sigla con la que entra en el catálogo.
    reps: dict[str, str]
    #: reps de listas locales (municipales) → código INE del único municipio en que
    #: se presentan. Van a un partido de ES-MU, no al catálogo español.
    locales: dict[str, str]
    circunscripciones: list[Circunscripcion]
    #: (código, tier) → (método si se aparta de la regla, votos por elector).
    reglas_circ: dict[tuple[str, int], tuple[str | None, int | None]]
    filas: list[Fila]
    votos_municipio: dict[tuple[str, str, str], int]
    votos_provincia: dict[tuple[str, str], int]
    escanos_provincia: dict[tuple[str, str], int]
    totales_municipio: dict[tuple[str, str], mir.TotalesMesa]
    totales_provincia: dict[tuple[str, str], mir.TotalesMesa]
    #: Senado: circunscripción insular → municipios INE (para su frontera).
    islas: dict[str, list[str]] = field(default_factory=dict)
    validaciones: dict[str, int] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)


def _meta(tipo: str, proceso: Proceso, escanos_totales: int | None,
          n_circ: int, escanos_tier1: int | None) -> EleccionMeta:
    f = proceso.fecha
    nombre = {"03": "senado", "07": "europeas", "04": "municipales"}[tipo]
    return EleccionMeta(
        slug=f"{nombre}-{f.isoformat()}",
        jurisdiccion_id=JURISDICCION[tipo],
        fecha=f,
        denominacion=f"{_DENOMINACION[tipo]} {f.day}{_INICIAL_MES[f.month - 1]} {f.year}",
        escanos_totales=escanos_totales,  # type: ignore[arg-type]
        source_id=SOURCE_ID,
        esquema_circ=ESQUEMA_CIRC[tipo],
        tipo=nombre,
        n_circunscripciones=n_circ,
        escanos_tier1=escanos_tier1,
    )


def representantes(
    candidaturas: Mapping[str, mir.Candidatura], locales: frozenset[str] = frozenset(),
) -> dict[str, str]:
    """código MIR → código representativo de su partido.

    Igual que `load.upsert_candidaturas`: se sube por `cabecera_nacional` hasta la raíz
    y la raíz entra por su sigla normalizada. Dos raíces con la misma sigla normalizada
    acaban en el mismo partido: el representante es la de código menor. Las raíces de
    `locales` se representan a sí mismas (cada lista local es su propio partido)."""
    raiz = {c: _raiz_nacional(c, dict(candidaturas)) for c in candidaturas}
    rep_de_sigla: dict[str, str] = {}
    for r in sorted(set(raiz.values())):
        if r in locales or r not in candidaturas:
            continue
        rep_de_sigla.setdefault(_normalizar_sigla(candidaturas[r].sigla) or "OTROS", r)
    out: dict[str, str] = {}
    for c, r in raiz.items():
        if r in locales or r not in candidaturas:
            out[c] = r
        else:
            out[c] = rep_de_sigla[_normalizar_sigla(candidaturas[r].sigla) or "OTROS"]
    return out


def _sigla_rep(rep: str, candidaturas: Mapping[str, mir.Candidatura], local: bool) -> str:
    c = candidaturas[rep]
    if local:
        return (c.sigla.strip() or c.denominacion.strip() or rep)[:200]
    return _normalizar_sigla(c.sigla) or "OTROS"


def _comprobar(meta: EleccionMeta, carga_parcial: dict, problemas: list[str]) -> dict[str, int]:
    """La validación común (elecciones_base.validar) más los problemas propios del
    tipo. Cualquier problema aborta."""
    parseado = Parseado(
        circunscripciones=carga_parcial["circunscripciones"],
        partidos=[Partido(sigla=r, nombre=s) for r, s in carga_parcial["reps"].items()],
        filas=carga_parcial["filas"],
    )
    try:
        conteos = validar(meta, parseado)
    except ValidacionError as exc:
        problemas.append(str(exc))
        conteos = {}
    if problemas:
        raise ValidacionError(f"{meta.slug}: " + "; ".join(problemas[:20])
                              + (f" … y {len(problemas) - 20} más" if len(problemas) > 20 else ""))
    return conteos


def construir(tipo: str, ficheros: Mapping[str, bytes]) -> CargaMir:
    """Parsea y valida una elección. `ficheros` = {NN: bytes} (`ficheros_por_nn`).
    Lanza `ValidacionError` si algo no cuadra con el fichero oficial."""
    if tipo == "03":
        return _senado(ficheros)
    if tipo == "07":
        return _europeas(ficheros)
    if tipo == "04":
        return _municipales(ficheros)
    raise ValueError(f"tipo MIR no soportado todavía: {tipo!r}")


# ── Senado ───────────────────────────────────────────────────────────────────


def _es_circ_senado(t: Totales | Votos) -> bool:
    if t.provincia == "99" or t.ca == "99":
        return False
    if t.provincia in PROVINCIAS_INSULARES:
        return t.distrito != "9"
    return t.distrito == "9"


def _codigo_circ_senado(provincia: str, distrito: str) -> str:
    return provincia if distrito == "9" else f"{provincia}{distrito}"


def _senado(f: Mapping[str, bytes]) -> CargaMir:
    """Senado: voto limitado por circunscripción (47 provincias, Ceuta, Melilla y 10
    islas). Los votos de un partido en un ámbito son los de su candidato más votado
    ahí; sus escaños, los candidatos elegidos (08)."""
    proceso = parse_02(f["02"])
    cands = parse_03(f["03"])
    senadores = parse_04_senado(f["04"])
    t07 = list(parse_07(f["07"]))
    v08 = list(parse_08(f["08"]))
    reps = representantes(cands)
    problemas: list[str] = []
    avisos: list[str] = []
    cnt: Counter[str] = Counter()

    def rep_de_senador(codigo: str) -> str | None:
        s = senadores.get(codigo)
        if s is None:
            problemas.append(f"senador {codigo} sin candidato en el 04")
            return None
        if s.candidatura not in cands:
            problemas.append(f"candidatura {s.candidatura} del senador {codigo} sin fila en el 03")
            return None
        return reps[s.candidatura]

    # Circunscripciones y su magnitud (07), contrastada con la ley.
    circs: list[Circunscripcion] = []
    reglas: dict[tuple[str, int], tuple[str | None, int | None]] = {}
    magnitud: dict[str, int] = {}
    for t in t07:
        if not _es_circ_senado(t):
            continue
        codigo = _codigo_circ_senado(t.provincia, t.distrito)
        ley, votos_elector = reparto_es.magnitud_senado(t.provincia, t.distrito)
        if t.escanos != ley:
            problemas.append(f"{codigo} ({t.nombre}): el 07 da {t.escanos} escaños y la "
                             f"LOREG {ley}")
        magnitud[codigo] = t.escanos
        circs.append(Circunscripcion(
            codigo=codigo, nombre=t.nombre, escanos=t.escanos,
            esquema_existente=("ine_provincia", t.provincia) if t.distrito == "9" else None,
        ))
        reglas[(codigo, 1)] = (None, votos_elector)

    # Votos por senador y circunscripción (08) → por partido, con el voto limitado.
    por_circ: dict[str, dict[str, Votos]] = defaultdict(dict)
    for v in v08:
        if not _es_circ_senado(v):
            continue
        codigo = _codigo_circ_senado(v.provincia, v.distrito)
        if v.codigo[:3] != f"{v.provincia}{v.distrito}":
            problemas.append(f"senador {v.codigo} en la circunscripción {codigo}")
        por_circ[codigo][v.codigo] = v
    filas: list[Fila] = []
    votos_prov: dict[tuple[str, str], int] = {}
    escanos_prov: dict[tuple[str, str], int] = defaultdict(int)
    for codigo, senado_circ in sorted(por_circ.items()):
        if codigo not in magnitud:
            problemas.append(f"votos en {codigo}, que no está en el 07")
            continue
        oficiales = {c for c, v in senado_circ.items() if v.obtenidos > 0}
        if len(oficiales) != magnitud[codigo]:
            problemas.append(f"{codigo}: {len(oficiales)} elegidos en el 08 y magnitud "
                             f"{magnitud[codigo]}")
        if any(v.obtenidos > 1 for v in senado_circ.values()):
            problemas.append(f"{codigo}: un senador con más de un escaño")
        con_04 = {c for c in senado_circ if c in senadores and senadores[c].elegido}
        if con_04 != oficiales:
            problemas.append(f"{codigo}: los elegidos del 04 y del 08 no coinciden")
        algoritmo = reparto_es.voto_limitado(
            {c: v.votos for c, v in senado_circ.items()}, magnitud[codigo])
        if set(algoritmo.elegidos) != oficiales:
            cnt["discrepancias_algoritmo"] += 1
            avisos.append(f"{codigo}: el voto limitado no reproduce el 08"
                          + (" (empate en el corte: sorteo)" if algoritmo.empate else ""))
        partido_votos: dict[str, int] = {}
        partido_escanos: Counter[str] = Counter()
        for c, v in senado_circ.items():
            rep = rep_de_senador(c)
            if rep is None:
                continue
            partido_votos[rep] = max(partido_votos.get(rep, 0), v.votos)
            partido_escanos[rep] += v.obtenidos
            clave_prov = (v.provincia, rep)
            votos_prov[clave_prov] = max(votos_prov.get(clave_prov, 0), v.votos)
            escanos_prov[clave_prov] += v.obtenidos
        filas.extend(Fila(circ_codigo=codigo, sigla=rep, votos=n,
                          escanos=partido_escanos[rep])
                     for rep, n in sorted(partido_votos.items()))

    # Municipios (06, solo el total municipal 99): máximo por partido; y a qué isla va.
    votos_mun: dict[tuple[str, str, str], int] = {}
    islas: dict[str, set[str]] = defaultdict(set)
    for v in parse_06(f["06"]):
        if v.distrito != "99":
            continue
        rep = rep_de_senador(v.codigo)
        if rep is None:
            continue
        k = (v.provincia, v.municipio, rep)
        votos_mun[k] = max(votos_mun.get(k, 0), v.votos)
        if v.provincia in PROVINCIAS_INSULARES:
            islas[v.codigo[:3]].add(f"{v.provincia}{v.municipio}")
    for isla, munis in islas.items():
        if len({m for i, ms in islas.items() if i != isla for m in ms} & munis):
            problemas.append(f"municipios de {isla} en más de una isla")

    totales_mun = {(t.provincia, t.municipio): t.como_totales_mesa()
                   for t in parse_05(f["05"]) if t.distrito == "99"}
    totales_prov = {(t.provincia, ""): t.como_totales_mesa()
                    for t in t07 if t.provincia != "99" and t.ca != "99" and t.distrito == "9"}

    total_circs = sum(magnitud.values())
    nacional = [t for t in t07 if t.ca == "99" and t.provincia == "99"]
    if nacional and nacional[0].escanos != total_circs:
        problemas.append(f"el total nacional del 07 da {nacional[0].escanos} escaños y las "
                         f"circunscripciones suman {total_circs}")
    usados = {f_.sigla for f_ in filas} | {r for (_p, _m, r) in votos_mun} | {
        r for (_p, r) in votos_prov}
    reps_usados = {r: _sigla_rep(r, cands, False) for r in sorted(usados)}
    meta = _meta("03", proceso, nacional[0].escanos if nacional else total_circs,
                 len(circs), total_circs)
    conteos = _comprobar(meta, {"circunscripciones": circs, "reps": reps_usados,
                                "filas": filas}, problemas)
    conteos.update(cnt)
    conteos["circunscripciones_insulares"] = sum(1 for c in circs if c.esquema_existente is None)
    conteos["municipios"] = len(totales_mun)
    return CargaMir(
        tipo="03", meta=meta, candidaturas=cands, reps=reps_usados, locales={},
        circunscripciones=circs, reglas_circ=reglas, filas=filas,
        votos_municipio=votos_mun, votos_provincia=votos_prov,
        escanos_provincia=dict(escanos_prov), totales_municipio=totales_mun,
        totales_provincia=totales_prov,
        islas={k: sorted(v) for k, v in sorted(islas.items())},
        validaciones=conteos, avisos=avisos,
    )


# ── Comunes a europeas y municipales ─────────────────────────────────────────


def _provinciales(
    v08: list[Votos], reps: Mapping[str, str], problemas: list[str],
) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str], int]]:
    """Votos y escaños por (provincia, rep) de las filas provinciales del 08 (CERA
    incluido), sumando las candidaturas que acaban en el mismo partido."""
    votos: dict[tuple[str, str], int] = defaultdict(int)
    escanos: dict[tuple[str, str], int] = defaultdict(int)
    for v in v08:
        if v.ca == "99" or v.provincia == "99" or v.distrito != "9":
            continue
        if v.codigo not in reps:
            problemas.append(f"candidatura {v.codigo} del 08 sin fila en el 03")
            continue
        votos[(v.provincia, reps[v.codigo])] += v.votos
        escanos[(v.provincia, reps[v.codigo])] += v.obtenidos
    return dict(votos), dict(escanos)


def _totales_provincia(t07: list[Totales]) -> dict[tuple[str, str], mir.TotalesMesa]:
    return {(t.provincia, ""): t.como_totales_mesa()
            for t in t07 if t.provincia != "99" and t.ca != "99" and t.distrito == "9"}


# ── Europeas ─────────────────────────────────────────────────────────────────


def _europeas(f: Mapping[str, bytes]) -> CargaMir:
    """Europeas: circunscripción única (España, la entidad del país), D'Hondt sin
    barrera. La magnitud es la del 07 nacional (54 en 2019, antes del Brexit)."""
    proceso = parse_02(f["02"])
    cands = parse_03(f["03"])
    t07 = list(parse_07(f["07"]))
    v08 = list(parse_08(f["08"]))
    reps = representantes(cands)
    problemas: list[str] = []
    avisos: list[str] = []
    cnt: Counter[str] = Counter()

    nacional = [t for t in t07 if t.ca == "99" and t.provincia == "99"]
    if len(nacional) != 1:
        raise ValidacionError("europeas: el 07 no trae una (y solo una) fila de total nacional")
    nac = nacional[0]
    votos: dict[str, int] = defaultdict(int)
    escanos: dict[str, int] = defaultdict(int)
    for v in v08:
        if v.ca != "99" or v.provincia != "99":
            continue
        if v.codigo not in reps:
            problemas.append(f"candidatura {v.codigo} del 08 sin fila en el 03")
            continue
        votos[reps[v.codigo]] += v.votos
        escanos[reps[v.codigo]] += v.obtenidos
    algoritmo = reparto_es.dhondt(dict(votos), nac.escanos, nac.validos, 0.0)
    if algoritmo != {k: escanos.get(k, 0) for k in algoritmo}:
        cnt["discrepancias_algoritmo"] += 1
        avisos.append("el D'Hondt sin barrera no reproduce los escaños del 08 (¿empate?)")
    circs = [Circunscripcion(codigo="ES", nombre="España", escanos=nac.escanos,
                             esquema_existente=("iso_3166_1_alpha3", "ESP"))]
    filas = [Fila(circ_codigo="ES", sigla=r, votos=n, escanos=escanos.get(r, 0))
             for r, n in sorted(votos.items())]
    votos_prov, escanos_prov = _provinciales(v08, reps, problemas)

    votos_mun: dict[tuple[str, str, str], int] = defaultdict(int)
    for v in parse_06(f["06"]):
        if v.distrito != "99":
            continue
        if v.codigo not in reps:
            problemas.append(f"candidatura {v.codigo} del 06 sin fila en el 03")
            continue
        votos_mun[(v.provincia, v.municipio, reps[v.codigo])] += v.votos
    totales_mun = {(t.provincia, t.municipio): t.como_totales_mesa()
                   for t in parse_05(f["05"]) if t.distrito == "99"}

    usados = set(votos) | {r for (_p, r) in votos_prov} | {r for (_p, _m, r) in votos_mun}
    reps_usados = {r: _sigla_rep(r, cands, False) for r in sorted(usados)}
    meta = _meta("07", proceso, nac.escanos, 1, nac.escanos)
    conteos = _comprobar(meta, {"circunscripciones": circs, "reps": reps_usados,
                                "filas": filas}, problemas)
    conteos.update(cnt)
    conteos["municipios"] = len(totales_mun)
    return CargaMir(
        tipo="07", meta=meta, candidaturas=cands, reps=reps_usados, locales={},
        circunscripciones=circs, reglas_circ={}, filas=filas,
        votos_municipio=dict(votos_mun), votos_provincia=votos_prov,
        escanos_provincia=escanos_prov, totales_municipio=totales_mun,
        totales_provincia=_totales_provincia(t07), validaciones=conteos, avisos=avisos,
    )


# ── Municipales ──────────────────────────────────────────────────────────────


def locales_municipales(
    candidaturas: Mapping[str, mir.Candidatura], municipios_de: Mapping[str, set[str]],
) -> dict[str, str]:
    """Las listas locales: raíces sin ninguna candidatura colgando (nadie las tiene por
    cabecera nacional) que se presentan en un solo municipio. Devuelve {raíz → INE}.
    Una agrupación de electores es su propia cabecera y no pasa de su pueblo; un
    partido, aunque se presente directamente, tiene federaciones o varios municipios."""
    raiz = {c: _raiz_nacional(c, dict(candidaturas)) for c in candidaturas}
    con_hijos = {r for c, r in raiz.items() if r != c}
    munis_de_raiz: dict[str, set[str]] = defaultdict(set)
    for c, r in raiz.items():
        munis_de_raiz[r] |= municipios_de.get(c, set())
    return {r: next(iter(munis)) for r, munis in munis_de_raiz.items()
            if r not in con_hijos and r in candidaturas and len(munis) == 1}


def _municipales(f: Mapping[str, bytes]) -> CargaMir:
    """Municipales hasta municipio: cada municipio es una circunscripción con su
    magnitud (05 para los de 250 habitantes o más, 11 para los demás). Los votos y
    concejales por candidatura salen del 06 (total municipal, distrito 99) y del 12."""
    proceso = parse_02(f["02"])
    cands = parse_03(f["03"])
    t07 = list(parse_07(f["07"]))
    v08 = list(parse_08(f["08"]))
    problemas: list[str] = []
    avisos: list[str] = []
    cnt: Counter[str] = Counter()

    grandes = {f"{t.provincia}{t.municipio}": t for t in parse_05(f["05"]) if t.distrito == "99"}
    pequenos = {f"{t.provincia}{t.municipio}": t for t in parse_11(f["11"])}
    for ine in sorted(set(grandes) & set(pequenos)):
        problemas.append(f"{ine} está a la vez en el 05 y en el 11")

    # (INE, código MIR) → [votos, concejales]
    por_muni: dict[tuple[str, str], list[int]] = {}
    for v in parse_06(f["06"]):
        if v.distrito != "99":
            continue
        por_muni[(f"{v.provincia}{v.municipio}", v.codigo)] = [v.votos, v.obtenidos]
    vistos12: set[tuple[str, str]] = set()
    for c in parse_12(f["12"]):
        k = (f"{c.provincia}{c.municipio}", c.candidatura)
        if k in vistos12:
            continue
        vistos12.add(k)
        if k in por_muni:
            problemas.append(f"{k[0]}: la candidatura {k[1]} está en el 06 y en el 12")
        por_muni[k] = [c.votos_candidatura, c.obtenidos_candidatura]
    sin_03 = sorted({c for _m, c in por_muni if c not in cands})
    if sin_03:
        problemas.append(f"candidaturas sin fila en el 03: {sin_03[:10]}")
    municipios_de: dict[str, set[str]] = defaultdict(set)
    for ine, c in por_muni:
        municipios_de[c].add(ine)
    locales = locales_municipales(cands, municipios_de)
    reps = representantes(cands, frozenset(locales))

    elegidos_12: Counter[str] = Counter()
    for (ine, _c), (_v, o) in por_muni.items():
        if ine in pequenos:
            elegidos_12[ine] += o
    circs: list[Circunscripcion] = []
    reglas: dict[tuple[str, int], tuple[str | None, int | None]] = {}
    for ine, t in sorted({**grandes, **pequenos}.items()):
        escanos = t.escanos
        if ine in pequenos and t.escanos == 1 and elegidos_12[ine] > 1:
            # El 11 lo marca como concejo abierto (1 = solo alcalde) pero el 12 trae
            # concejales elegidos (2 casos en 2019: Castilfalé y Valdemora, León). Se
            # toma la magnitud de la LOREG si cuadra con los elegidos y se avisa.
            ley = reparto_es.concejales_loreg_179(t.poblacion)
            if elegidos_12[ine] <= ley:
                escanos = ley
                t = replace(t, escanos=ley)
                cnt["concejo_abierto_con_concejales"] += 1
                avisos.append(f"{ine} ({t.nombre}): el 11 da 1 escaño (concejo abierto) y el "
                              f"12 trae {elegidos_12[ine]} elegidos; magnitud {ley} (LOREG 179)")
        circs.append(Circunscripcion(codigo=ine, nombre=t.nombre, escanos=escanos,
                                     esquema_existente=("ine_municipio", ine)))
        if ine in pequenos:
            if t.escanos == 1:
                cnt["concejo_abierto"] += 1
                reglas[(ine, 1)] = ("mayoritario_plurinominal", 1)
            else:
                reglas[(ine, 1)] = ("mayoritario_plurinominal",
                                    reparto_es.votos_por_elector_municipal(t.poblacion) or 4)
        if not (ine in pequenos and t.escanos == 1):
            ley = reparto_es.concejales_loreg_179(t.poblacion)
            if ley != t.escanos:
                cnt["magnitud_distinta_loreg"] += 1
                avisos.append(f"{ine} ({t.nombre}): {t.escanos} concejales con "
                              f"{t.poblacion} habitantes; la LOREG 179 da {ley}")

    filas_acc: dict[tuple[str, str], list[int]] = {}
    votos_mun: dict[tuple[str, str, str], int] = defaultdict(int)
    for (ine, c), (votos, obtenidos) in por_muni.items():
        if c not in reps:
            continue
        rep = reps[c]
        acc = filas_acc.setdefault((ine, rep), [0, 0])
        acc[0] += votos
        acc[1] += obtenidos
        votos_mun[(ine[:2], ine[2:], rep)] += votos
    escanos_muni: Counter[str] = Counter()
    for (ine, _rep), (_v, e) in filas_acc.items():
        escanos_muni[ine] += e
    por_ine: dict[str, dict[str, list[int]]] = defaultdict(dict)
    for (ine, c), ve in por_muni.items():
        por_ine[ine][c] = ve
    magnitud = {c.codigo: c.escanos or 0 for c in circs}
    for ine in sorted(set(escanos_muni) - set(magnitud)):
        problemas.append(f"{ine}: votos en un municipio que no está ni en el 05 ni en el 11")
    for ine, m in magnitud.items():
        e = escanos_muni.get(ine, 0)
        if e > m:
            problemas.append(f"{ine}: {e} concejales elegidos y magnitud {m}")
        elif e < m:
            # Listas que no cubren todos los puestos (o ninguna lista): la ley deja
            # las vacantes sin cubrir. No es un error del fichero.
            cnt["municipios_con_vacantes"] += 1
            cnt["vacantes"] += m - e
            if ine not in por_ine:
                cnt["municipios_sin_candidaturas"] += 1

    # D'Hondt con 5 % en los de lista cerrada, para contrastar (no manda).
    for ine, t in grandes.items():
        votos_c = {c: v for c, (v, _o) in por_ine.get(ine, {}).items()}
        oficial = {c: o for c, (_v, o) in por_ine.get(ine, {}).items()}
        if not votos_c or sum(oficial.values()) != t.escanos:
            continue
        if reparto_es.dhondt(votos_c, t.escanos, t.validos,
                             reparto_es.UMBRAL_MUNICIPALES) != oficial:
            cnt["discrepancias_algoritmo"] += 1
            avisos.append(f"{ine} ({t.nombre}): el D'Hondt con 5 % no reproduce el 06 "
                          "(¿empate resuelto por sorteo?)")

    filas = [Fila(circ_codigo=ine, sigla=rep, votos=v, escanos=e)
             for (ine, rep), (v, e) in sorted(filas_acc.items())]
    votos_prov, escanos_prov = _provinciales(v08, reps, problemas)
    totales_mun = {(ine[:2], ine[2:]): t.como_totales_mesa()
                   for ine, t in {**grandes, **pequenos}.items()}
    usados = {r for (_i, r) in filas_acc} | {r for (_p, r) in votos_prov}
    locales_usados = {r: ine for r, ine in locales.items() if r in usados}
    reps_usados = {r: _sigla_rep(r, cands, r in locales_usados) for r in sorted(usados)}
    # La magnitud total (más de 67.000 concejales en 2019) no cabe en
    # eleccion.escanos_totales (smallint) ni tiene sentido como hemiciclo: va por
    # ayuntamiento en circunscripcion.escanos.
    meta = _meta("04", proceso, None, len(circs), None)
    conteos = _comprobar(meta, {"circunscripciones": circs, "reps": reps_usados,
                                "filas": filas}, problemas)
    conteos.update(cnt)
    conteos["municipios"] = len(circs)
    conteos["municipios_menos_250"] = len(pequenos)
    conteos["listas_locales"] = len(locales_usados)
    return CargaMir(
        tipo="04", meta=meta, candidaturas=cands, reps=reps_usados, locales=locales_usados,
        circunscripciones=circs, reglas_circ=reglas, filas=filas,
        votos_municipio=dict(votos_mun), votos_provincia=votos_prov,
        escanos_provincia=escanos_prov, totales_municipio=totales_mun,
        totales_provincia=_totales_provincia(t07), validaciones=conteos, avisos=avisos,
    )
