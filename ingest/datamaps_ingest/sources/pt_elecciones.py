"""Portugal — Assembleia da República (jurisdicción `PT-AR`), 1975-2025.

Lista cerrada proporcional (Hondt) en 22 círculos: los 18 distritos del continente,
Açores, Madeira y los dos círculos de la emigración (Europa, Fora da Europa). Las
dos regiones autónomas y los 18 distritos ya existen en `geo.entidad` con
`iso_3166_2` (PT-01…PT-18, PT-20, PT-30), así que se anclan ahí; los círculos de
la emigración (y las circunscripciones efímeras de 1975) se crean nuevos.
`SOURCE_ID_GEOMETRIA` es None: no hay nada que bajar.

Dos épocas, dos fuentes, un mismo código de círculo (`esquema_circ = 'pt_circulo'`,
el código DGAI de seis dígitos: Aveiro `10000` … Viseu `180000`, Açores `210001`,
Madeira `220000`, Europa `750040`, Fora da Europa `750050`):

── Época A, 1975-2011: centraldedados/eleicoes-legislativas ────────────────

Un único CSV (UTF-8, coma) con todas las legislativas desde la Constituyente:
`codigo,nome,tipo,data,partido,num_votos,perc_votos,mandatos`. Es una copia
ciudadana de los resultados oficiales de la DGAI/CNE (`source_id`
`centraldedados_legislativas_1975_2011`). La fecha identifica la elección.

Trampas (medidas el 2026-10-07 sobre el fichero de GitHub):

1. **1979 no es `tipo='AR'` sino `'ARI'`** (intercalar). Si se filtra solo `AR`
   desaparece una elección entera. Se aceptan los dos valores.
2. **1975 (Assembleia Constituinte) tiene 25 círculos, no 22.** Açores iba en tres
   círculos (`190000`, `200000`, `210000`, que el fichero bautiza «São Jorge»,
   «Corvo» y «São Miguel») y la emigración en tres: Macau `750010`, Moçambique
   `750020` y Emigração `750030`. No hay `210001`, `750040` ni `750050`. Esas
   siete entidades se crean nuevas (no tienen ISO).
3. **Los escaños cambian de tamaño**: 250 (1975), 263 (1976), 250 (1979-1987) y
   230 desde 1991. Las sumas de `mandatos` del fichero cuadran con esos totales.
4. Hay filas con `num_votos = 0` (7 en 1983, 69 en 2011: partidos que no se
   presentaron en ese círculo). Se conservan: votos 0, escaños 0.
5. `codigo // 10000` coincide con el número ISO 3166-2 del distrito (Aveiro 01 …
   Viseu 18, orden alfabético). Se comprueba por NOMBRE igualmente, porque es la
   única forma de casar esta época con la siguiente.

── Época B, 2015-2025: eleicoes.mai.gov.pt ─────────────────────────────────

El sitio de resultados de la SGMAI (`source_id` `sgmai_eleicoes_legislativas`)
sirve JSON estático. Dos *layouts* según el año (medido el 2026-10-07):

    2015, 2019   …/legislativas{YYYY}/static-data/
                 territory-children/TERRITORY-CHILDREN-{KEY}.json
                 territory-results/TERRITORY-RESULTS-{KEY}-AR.json
                 PARTIES.json
    2022-2025    …/legislativas{YYYY}/assets/static/
                 territory-children/territory-children-{KEY}.json
                 territory-results/territory-results-{KEY}-AR.json
                 parties/parties-AR.json

Trampas:

6. **Los 22 círculos cuelgan de DOS padres**: `LOCAL-500000` (los 20 del territorio
   nacional) y `FOREIGN-600000` (Europa `FOREIGN-800000`, Fora da Europa
   `FOREIGN-900000`). `GLOBAL-990000` los trae todos juntos pero solo desde 2022.
   Se bajan los dos hijos siempre: 2 + 22 + 1 = 25 peticiones por elección.
7. **Las claves no siguen el código DGAI en las islas**: Açores es `LOCAL-400000`
   y Madeira `LOCAL-300000`. Se casa por NOMBRE con la época A, no por número.
8. Las siglas de coalición (`PPD/PSD.CDS-PP`, `PPD/PSD.CDS-PP.PPM`, `PàF`…) son
   partidos propios; `B.E.` y `PCP-PEV` llevan puntos y guiones tal cual. Nada se
   unifica aquí (es curación posterior vía `canonico_id`).
9. El sitio muestra el **escrutinio provisional de la noche electoral**, no el
   mapa oficial de la CNE: en 2024 el recuento de Europa cambió un escaño
   (CH → AD) que el JSON no refleja. Las sumas siguen dando 230.
10. `previousResults` (la elección anterior) acompaña a `currentResults` en cada
    fichero: se ignora.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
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

SOURCE_ID = "sgmai_eleicoes_legislativas"
SOURCE_ID_HISTORICO = "centraldedados_legislativas_1975_2011"
AGENT_NAME = "pt_elecciones"
PARSER_VERSION = "1.0"
JURISDICCION = "PT-AR"
SOURCE_ID_GEOMETRIA: str | None = None
ESQUEMA_CIRC = "pt_circulo"

URL_CSV_HISTORICO = (
    "https://raw.githubusercontent.com/centraldedados/eleicoes-legislativas/"
    "master/data/resultados-legislativas.csv"
)
URL_MAI = "https://www.eleicoes.mai.gov.pt/legislativas{anio}/"

#: Época A: (fecha, escaños, denominación). Las fechas son las del CSV.
ELECCIONES_HISTORICO: tuple[tuple[date, int, str], ...] = (
    (date(1975, 4, 25), 250, "Eleições para a Assembleia Constituinte 1975"),
    (date(1976, 4, 25), 263, "Eleições Legislativas 1976"),
    (date(1979, 12, 2), 250, "Eleições Legislativas Intercalares 1979"),
    (date(1980, 10, 5), 250, "Eleições Legislativas 1980"),
    (date(1983, 4, 25), 250, "Eleições Legislativas 1983"),
    (date(1985, 10, 6), 250, "Eleições Legislativas 1985"),
    (date(1987, 7, 19), 250, "Eleições Legislativas 1987"),
    (date(1991, 10, 6), 230, "Eleições Legislativas 1991"),
    (date(1995, 10, 1), 230, "Eleições Legislativas 1995"),
    (date(1999, 10, 10), 230, "Eleições Legislativas 1999"),
    (date(2002, 3, 17), 230, "Eleições Legislativas 2002"),
    (date(2005, 2, 20), 230, "Eleições Legislativas 2005"),
    (date(2009, 9, 27), 230, "Eleições Legislativas 2009"),
    (date(2011, 6, 5), 230, "Eleições Legislativas 2011"),
)

#: Época B: fecha por año. Todas con 230 escaños.
FECHAS_MAI: dict[int, date] = {
    2015: date(2015, 10, 4),
    2019: date(2019, 10, 6),
    2022: date(2022, 1, 30),
    2024: date(2024, 3, 10),
    2025: date(2025, 5, 18),
}

#: Año → layout de rutas del sitio MAI (trampa 6: dos generaciones del sitio).
_LAYOUT_ANTIGUO = {
    "base": "static-data/",
    "hijos": "territory-children/TERRITORY-CHILDREN-{key}.json",
    "resultados": "territory-results/TERRITORY-RESULTS-{key}-AR.json",
    "partidos": "PARTIES.json",
}
_LAYOUT_NUEVO = {
    "base": "assets/static/",
    "hijos": "territory-children/territory-children-{key}.json",
    "resultados": "territory-results/territory-results-{key}-AR.json",
    "partidos": "parties/parties-AR.json",
}
LAYOUT_MAI: dict[int, dict[str, str]] = {
    2015: _LAYOUT_ANTIGUO,
    2019: _LAYOUT_ANTIGUO,
    2022: _LAYOUT_NUEVO,
    2024: _LAYOUT_NUEVO,
    2025: _LAYOUT_NUEVO,
}
#: Padres de los que cuelgan los 22 círculos en el sitio MAI (trampa 6).
PADRES_MAI = ("LOCAL-500000", "FOREIGN-600000")

#: Nombre del círculo → código DGAI (el de la época A). Es la tabla que une las
#: dos épocas (trampa 7) y la que ancla a `iso_3166_2` cuando procede.
CODIGO_POR_NOMBRE: dict[str, str] = {
    "Aveiro": "10000",
    "Beja": "20000",
    "Braga": "30000",
    "Bragança": "40000",
    "Castelo Branco": "50000",
    "Coimbra": "60000",
    "Évora": "70000",
    "Faro": "80000",
    "Guarda": "90000",
    "Leiria": "100000",
    "Lisboa": "110000",
    "Portalegre": "120000",
    "Porto": "130000",
    "Santarém": "140000",
    "Setúbal": "150000",
    "Viana do Castelo": "160000",
    "Vila Real": "170000",
    "Viseu": "180000",
    "Açores": "210001",
    "Madeira": "220000",
    "Europa": "750040",
    "Fora da Europa": "750050",
}
#: Código DGAI → código ISO 3166-2 de la entidad que ya existe en el modelo.
ISO_POR_CODIGO: dict[str, str] = {
    **{f"{n}0000": f"PT-{n:02d}" for n in range(1, 19)},
    "210001": "PT-20",
    "220000": "PT-30",
}

_RE_KEY = re.compile(r"(LOCAL|FOREIGN)-\d{6}", re.IGNORECASE)


# ── Catálogo ─────────────────────────────────────────────────────────────────

def elecciones() -> dict[int, EleccionMeta]:
    """Las 19 legislativas (14 del CSV histórico + 5 del sitio MAI), por año.
    Ningún año tiene dos elecciones, así que el año es clave suficiente."""
    metas: dict[int, EleccionMeta] = {}
    for fecha, escanos, denominacion in ELECCIONES_HISTORICO:
        metas[fecha.year] = EleccionMeta(
            slug=slug_eleccion("pt", "ar", fecha),
            jurisdiccion_id=JURISDICCION,
            fecha=fecha,
            denominacion=denominacion,
            escanos_totales=escanos,
            source_id=SOURCE_ID_HISTORICO,
            esquema_circ=ESQUEMA_CIRC,
            n_circunscripciones=25 if fecha.year == 1975 else 22,  # trampa 2
            escanos_tier1=escanos,
        )
    for anio, fecha in FECHAS_MAI.items():
        metas[anio] = EleccionMeta(
            slug=slug_eleccion("pt", "ar", fecha),
            jurisdiccion_id=JURISDICCION,
            fecha=fecha,
            denominacion=f"Eleições Legislativas {anio}",
            escanos_totales=230,
            source_id=SOURCE_ID,
            esquema_circ=ESQUEMA_CIRC,
            n_circunscripciones=22,
            escanos_tier1=230,
        )
    return dict(sorted(metas.items()))


def _meta(anio: int) -> EleccionMeta:
    try:
        return elecciones()[anio]
    except KeyError:
        raise ValueError(
            f"PT-AR: no hay legislativas en {anio}; años: {sorted(elecciones())}"
        ) from None


# ── Descarga ─────────────────────────────────────────────────────────────────

def _get_cacheado(session: PoliteSession, url: str, ruta: Path, content_type: str) -> Descarga:
    """GET con caché en disco: si `ruta` existe se devuelve sin tocar la red
    (reingestar 19 elecciones no debe suponer 19 × 25 peticiones)."""
    if ruta.exists():
        return Descarga(
            url=url, content=ruta.read_bytes(), content_type=content_type,
            extension=ruta.suffix.lstrip("."), http_status=None,
        )
    resp = session.get(url)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(resp.content)
    return Descarga(
        url=url, content=resp.content,
        content_type=resp.headers.get("Content-Type", content_type),
        extension=ruta.suffix.lstrip("."), http_status=resp.status,
        headers=resp.headers,
    )


def _hijos(content: bytes, url: str) -> list[dict]:
    """Lista de `{name, territoryKey}` de un fichero `territory-children`. El
    sitio antiguo responde 200 con el texto «Not found» a rutas que no existen."""
    try:
        datos = json.loads(content)
    except ValueError:
        raise RuntimeError(
            f"MAI: {url} no es JSON ({content[:40]!r}); ¿ha cambiado el layout del sitio?"
        ) from None
    if not isinstance(datos, list) or not datos:
        raise RuntimeError(f"MAI: {url} no trae territorios ({str(datos)[:80]})")
    return datos


def descargar(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    """Época A: el CSV único. Época B: hijos de los dos padres, 22 resultados y el
    catálogo de partidos de ese año (25 peticiones, una Descarga cada una)."""
    meta = _meta(anio)
    cache = cache_dir / "elecciones_pt"
    if meta.source_id == SOURCE_ID_HISTORICO:
        return [_get_cacheado(session, URL_CSV_HISTORICO,
                              cache / "resultados-legislativas.csv", "text/csv")]

    layout = LAYOUT_MAI[anio]
    base = URL_MAI.format(anio=anio) + layout["base"]
    cache_anio = cache / f"mai_{anio}"
    descargas: list[Descarga] = []
    territorios: list[dict] = []
    for padre in PADRES_MAI:
        url = base + layout["hijos"].format(key=padre)
        try:
            d = _get_cacheado(session, url, cache_anio / f"children-{padre}.json",
                              "application/json")
        except Exception as exc:  # noqa: BLE001 — se reenvuelve con contexto
            raise RuntimeError(
                f"MAI {anio}: no puedo bajar los círculos de {padre} ({url}): {exc}"
            ) from exc
        territorios.extend(_hijos(d.content, url))
        descargas.append(d)
    if len(territorios) != 22:
        raise RuntimeError(
            f"MAI {anio}: {len(territorios)} círculos entre {PADRES_MAI}, esperaba 22"
        )
    for t in territorios:
        key = t["territoryKey"]
        url = base + layout["resultados"].format(key=key)
        descargas.append(_get_cacheado(session, url, cache_anio / f"results-{key}.json",
                                       "application/json"))
    url = base + layout["partidos"]
    descargas.append(_get_cacheado(session, url, cache_anio / "parties.json",
                                   "application/json"))
    return descargas


def descargar_geometria(session: PoliteSession, anio: int, cache_dir: Path) -> list[Descarga]:
    """Nada: distritos y regiones autónomas ya tienen geometría en el modelo y
    los círculos de la emigración no tienen territorio."""
    return []


def parse_geometria(descargas: Sequence[Descarga], anio: int) -> list[Forma]:
    return []


# ── Parseo ───────────────────────────────────────────────────────────────────

def _anclaje(codigo: str) -> tuple[str, str] | None:
    iso = ISO_POR_CODIGO.get(codigo)
    return ("iso_3166_2", iso) if iso else None


def parse(descargas: Sequence[Descarga], anio: int) -> Parseado:
    meta = _meta(anio)
    if meta.source_id == SOURCE_ID_HISTORICO:
        return _parse_historico(descargas, meta)
    return _parse_mai(descargas, anio)


def _parse_historico(descargas: Sequence[Descarga], meta: EleccionMeta) -> Parseado:
    csvs = [d for d in descargas if d.url == URL_CSV_HISTORICO or d.extension == "csv"]
    if len(csvs) != 1:
        raise ValueError(f"{meta.slug}: esperaba un CSV, hay {len(csvs)}")
    filas_csv = leer_csv(csvs[0].content, sep=",", encodings=("utf-8-sig",))
    fecha = meta.fecha.isoformat()
    # Trampa 1: 1979 va como 'ARI'.
    propias = [f for f in filas_csv if f["data"] == fecha and f["tipo"] in {"AR", "ARI"}]
    if not propias:
        raise ValueError(f"{meta.slug}: el CSV no tiene filas AR/ARI con data={fecha}")

    nombres: dict[str, str] = {}
    escanos: dict[str, int] = {}
    filas: list[Fila] = []
    siglas: dict[str, None] = {}
    for f in propias:
        codigo = str(int(f["codigo"]))
        if codigo in nombres and nombres[codigo] != f["nome"]:
            raise ValueError(f"{meta.slug}: código {codigo} con dos nombres "
                             f"({nombres[codigo]!r}, {f['nome']!r})")
        nombres[codigo] = f["nome"]
        votos = entero(f["num_votos"])
        mandatos = entero(f["mandatos"])
        if votos is None or mandatos is None:
            raise ValueError(f"{meta.slug}: fila sin votos o mandatos: {f}")
        escanos[codigo] = escanos.get(codigo, 0) + mandatos
        siglas.setdefault(f["partido"], None)
        filas.append(Fila(circ_codigo=codigo, sigla=f["partido"], votos=votos, escanos=mandatos))

    for codigo, nombre in nombres.items():
        esperado = CODIGO_POR_NOMBRE.get(nombre)
        if esperado is not None and esperado != codigo:
            # Trampa 5: la convención código/ISO solo vale si el nombre la respalda.
            raise ValueError(f"{meta.slug}: {nombre!r} lleva código {codigo}, esperaba {esperado}")
    circunscripciones = [
        Circunscripcion(codigo=c, nombre=nombres[c], escanos=escanos[c],
                        esquema_existente=_anclaje(c))
        for c in sorted(nombres, key=int)
    ]
    partidos = [Partido(sigla=s, nombre=s) for s in siglas]
    return Parseado(circunscripciones=circunscripciones, partidos=partidos, filas=filas)


def _clasificar_mai(descargas: Sequence[Descarga]) -> tuple[list[dict], dict[str, dict], list]:
    """Separa las descargas por la URL: hijos, resultados (por territoryKey) y partidos."""
    hijos: list[dict] = []
    resultados: dict[str, dict] = {}
    partidos: list = []
    for d in descargas:
        ruta = d.url.lower()
        if "territory-children" in ruta:
            hijos.extend(_hijos(d.content, d.url))
        elif "territory-results" in ruta:
            m = _RE_KEY.search(d.url)
            if not m:
                raise ValueError(f"MAI: no saco el territoryKey de {d.url}")
            resultados[m.group(0).upper()] = json.loads(d.content)
        elif "parties" in ruta:
            partidos = json.loads(d.content)
        else:
            raise ValueError(f"MAI: no sé qué es {d.url}")
    return hijos, resultados, partidos


def _parse_mai(descargas: Sequence[Descarga], anio: int) -> Parseado:
    hijos, resultados, catalogo = _clasificar_mai(descargas)
    nombres_partido = {p["acronym"]: p.get("name") or p["acronym"] for p in catalogo}

    circunscripciones: list[Circunscripcion] = []
    filas: list[Fila] = []
    siglas: dict[str, None] = {}
    vistos: set[str] = set()
    for t in hijos:
        nombre, key = t["name"], t["territoryKey"].upper()
        codigo = CODIGO_POR_NOMBRE.get(nombre)
        if codigo is None:
            raise ValueError(f"MAI {anio}: círculo desconocido {nombre!r} ({key})")
        if codigo in vistos:
            raise ValueError(f"MAI {anio}: círculo repetido {nombre!r}")
        vistos.add(codigo)
        if key not in resultados:
            raise ValueError(f"MAI {anio}: falta el fichero de resultados de {nombre!r} ({key})")
        actual = resultados[key].get("currentResults") or {}
        lista = actual.get("resultsParty") or []
        if not lista:
            raise ValueError(f"MAI {anio}: {nombre!r} sin resultsParty")
        suma = 0
        for p in lista:
            votos, mandatos = entero(p.get("votes")), entero(p.get("mandates"))
            if votos is None or mandatos is None:
                raise ValueError(f"MAI {anio}: {nombre!r} fila sin votos o mandatos: {p}")
            suma += mandatos
            siglas.setdefault(p["acronym"], None)
            filas.append(Fila(circ_codigo=codigo, sigla=p["acronym"], votos=votos,
                              escanos=mandatos))
        escanos = entero(actual.get("totalMandates"))
        circunscripciones.append(Circunscripcion(
            codigo=codigo, nombre=nombre, escanos=escanos if escanos else suma,
            esquema_existente=_anclaje(codigo),
        ))
    sobran = set(resultados) - {t["territoryKey"].upper() for t in hijos}
    if sobran:
        raise ValueError(f"MAI {anio}: resultados sin círculo en los hijos: {sorted(sobran)}")
    partidos = [Partido(sigla=s, nombre=nombres_partido.get(s, s)) for s in siglas]
    return Parseado(circunscripciones=circunscripciones, partidos=partidos, filas=filas)
