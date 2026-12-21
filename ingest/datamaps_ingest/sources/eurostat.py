"""Fuente Eurostat — datos regionales por NUTS vía la API de diseminación (sin clave).

Endpoint: ``https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{DATASET}``

Datos abiertos: **no** requiere API key (HTTP 200 con el UA identificable de
`net.PoliteSession`). Licencia: reutilización con atribución a la Comisión
Europea (Decisión 2011/833/UE).

Cada (dataset filtrado, región NUTS) es una serie de valores **anuales**. El
parser produce `EurostatSerie`/`EurostatDato` con los MISMOS nombres de campo que
`ine.IneSerie`/`ine.IneDato`, `imf.ImfSerie` y `worldbank.WorldBankSerie`, de modo
que el pipeline `indicadores` los publica sin cambios (protocolo `pipeline.Serie`).

Es la fuente que llena los niveles intermedios del mapa de España: medido en la BD
de dev el 2026-08-13, `ccaa` tenía UN indicador (la EPA de 2023) y `provincia`
otro (población hasta 2021), con geometría a cuatro niveles y casi nada que pintar
en dos de ellos.

── Las dos diferencias reales con el Banco Mundial ───────────────────────────

**1. `value` es un objeto DISPERSO indexado por posición aplanada.** No hay `geo`
ni `time` dentro del dato: la coordenada hay que RECONSTRUIRLA. El formato es
JSON-stat 2.0 y el índice es row-major sobre `size`, en el orden que declara `id`:

    {"id":   ["freq","unit","geo","time"],
     "size": [1, 1, 1814, 25],
     "dimension": {"geo": {"category": {"index": {"ES511": 740, …},
                                        "label": {"ES511": "Barcelona", …}}}, …},
     "value":  {"18525": 191251.4, …},
     "status": {"18525": "p", …}}

`decodificar` recorre las claves PRESENTES y las convierte en coordenadas (ver
`_posiciones`), en vez de recorrer el producto cartesiano de `size`: la matriz es
dispersa (43.642 valores de 45.350 celdas en `nama_10r_3gdp`, y proporciones
mucho peores en datasets con más dimensiones).

Aquí es donde se esconden los errores de esta fuente: un off-by-one en el
decodificador da datos de OTRA región sin que nada falle, así que va con test
propio y con la verificación de que la fórmula reproduce valores conocidos.

**2. Las dimensiones se filtran EN LA URL, no en memoria.** `demo_r_pjangrp3` sin
filtrar devuelve 24,4 MB (todos los sexos × todos los grupos de edad); con
`sex=T&age=TOTAL` son 453 KB. Descargar 24 MB para tirar el 98 % maltrata a la
fuente y engorda el raw lake sin motivo, así que cada serie del catálogo lleva sus
filtros de dimensión en el propio `serie_externa`.

El corolario es un INVARIANTE que se comprueba, no que se supone: tras filtrar,
toda dimensión que no sea `geo` ni `time` debe tener tamaño 1. Si no lo tiene, el
filtro está mal escrito y las celdas de varias variantes (hombres, mujeres, grupos
de edad…) caerían todas en la misma serie, mezcladas y sin forma de notarlo
mirando el mapa. `decodificar` lanza antes de producir un solo dato.

A diferencia del Banco Mundial, esta API **no pagina**: un dataset se captura
entero (todas las `geo`, todos los años) en una sola petición.

── Qué NO hace este módulo ───────────────────────────────────────────────────

No sabe nada de CCAA ni de provincias: produce series identificadas por su código
NUTS y con `nivel = NIVEL_SIN_RESOLVER`. La traducción NUTS → (nivel, codigo_ine)
es identidad territorial, vive en la BD (`geo.nuts_region`) y la aplica
`indicadores.EurostatSource.admitir`, que es quien tiene el contexto cargado.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from ..pipeline import CatalogEntry, Huella, SinSoporte, forma_json, hash_huella

BASE_URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"

# Separador de `serie_externa` (ver `parse_serie_externa`). Se elige ':' porque no
# aparece en los códigos de dataset ni en los de dimensión de Eurostat y es válido
# en un nombre de directorio (el pipeline usa `serie_externa` como carpeta del blob).
SEP = ":"

# Dimensiones que SÍ pueden tener tamaño > 1: son las dos que se convierten en
# coordenadas de la observación. Cualquier otra debe quedar reducida a 1 por los
# filtros de la URL (ver el invariante en la cabecera del módulo).
DIM_GEO = "geo"
DIM_TIME = "time"

# `nivel` con el que salen las series del parser. NO es un nivel de nuestro modelo
# territorial: es la marca de "esto todavía está en el espacio de claves de la
# fuente". `EurostatSource.admitir` lo sustituye por el nivel real al resolver el
# código NUTS contra `geo.nuts_region`; una serie que llegara a publicarse con este
# valor sería un fallo visible, no un dato mal colocado en silencio.
NIVEL_SIN_RESOLVER = "nuts"


@dataclass(frozen=True)
class EurostatDato:
    anyo: int
    periodo_codigo: str        # 'A', 'M01'…'M12', 'T1'…'T4' o 'S1'/'S2'
    periodo: str               # etiqueta canónica: '2025' | '2025-M08' | '2025-T3' | '2025-S2'
    valor: float | None        # None = la fuente marca la celda pero no publica número
    tipo_dato: str             # bandera de `status` ('p', 'b', 'e', 'd', '|C'…)
    fecha: date | None         # None en anual; día 1 del mes en mensual (como INE y SEPE)


@dataclass
class EurostatSerie:
    cod: str                     # serie_externa única en el proveedor: '{recurso}:{NUTS}'
    nombre: str
    unidad: str
    nivel: str                   # NIVEL_SIN_RESOLVER hasta que `admitir` lo traduzca
    codigo_ine: str | None       # código NUTS hasta que `admitir` lo traduzca
    metadata: dict[str, str]  # metadata (variante) — VACÍO, como en el FMI y el WDI
    datos: list[EurostatDato] = field(default_factory=list)
    # Solo en las series DERIVADAS (directiva `_diferencial`): cómo se calcularon.
    # El pipeline lo lee con `getattr` y publica `calculo='derivado'` (migración 048).
    derivacion: dict[str, object] | None = None


# ── `serie_externa`: dataset + filtros de dimensión, en un solo identificador ──


def parse_serie_externa(serie_externa: str) -> tuple[str, dict[str, str]]:
    """Parte `'{DATASET}:{k}={v}:{k}={v}'` en (dataset, filtros).

    Los filtros viajan DENTRO del identificador de la serie, y no en una columna
    aparte del catálogo, porque son parte de qué recurso es: `nama_10r_3gdp` en
    millones de euros y el mismo dataset en euros por habitante son dos recursos
    distintos, con su propio blob, su propio snapshot y su propio indicador. Si
    compartieran `serie_externa` colisionarían en `(source_id, serie_externa)`,
    que es la clave de `indicadores.fuente_serie`.
    """
    partes = [p for p in serie_externa.split(SEP) if p.strip()]
    if not partes:
        raise ValueError(f"serie_externa de Eurostat vacía: {serie_externa!r}")
    dataset = partes[0].strip()
    filtros: dict[str, str] = {}
    for parte in partes[1:]:
        if "=" not in parte:
            raise ValueError(
                f"Filtro de Eurostat sin '=' en {serie_externa!r}: {parte!r}. "
                f"Formato esperado: DATASET{SEP}dim=valor{SEP}dim=valor"
            )
        clave, _, valor = parte.partition("=")
        filtros[clave.strip()] = valor.strip()
    return dataset, filtros


# Las claves que empiezan por '_' en `serie_externa` NO son dimensiones de
# Eurostat: son directivas de cálculo que se quedan en casa (no viajan a la URL).
# Hoy solo hay una, `_diferencial=<geo>`: publica, para cada país, su valor menos
# el del país de referencia en el mismo periodo (la prima de riesgo es el bono a
# 10 años de cada país menos el alemán).
DIRECTIVA = "_"
DIFERENCIAL = "_diferencial"


def dataset_url(dataset: str, filtros: dict[str, str]) -> str:
    """URL de un dataset con sus filtros de dimensión.

    Los filtros se ordenan para que la URL sea ESTABLE: es la clave de
    `raw.raw_documents (source_id, document_url)`, así que si variara con el orden
    del diccionario cada captura crearía un documento nuevo.
    """
    params = [("format", "JSON"), ("lang", "EN")]
    params += sorted((k, v) for k, v in filtros.items() if not k.startswith(DIRECTIVA))
    query = "&".join(f"{k}={v}" for k, v in params)
    return f"{BASE_URL}/{dataset}?{query}"


def fetch_dataset(
    session: PoliteSession, serie_externa: str
) -> tuple[str, PoliteResponse, dict]:
    """Descarga (educadamente) un dataset filtrado COMPLETO. Devuelve (url, resp, payload).

    Una sola petición: esta API no pagina. La respuesta cruda ES el blob que se
    guarda como snapshot — a diferencia del Banco Mundial, aquí no hay nada que
    recomponer, así que no se fabrica un documento propio.
    """
    dataset, filtros = parse_serie_externa(serie_externa)
    url = dataset_url(dataset, filtros)
    resp = session.get(url)
    try:
        payload = json.loads(resp.content.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Eurostat {serie_externa}: respuesta no es JSON ({exc})") from exc
    if not isinstance(payload, dict) or "value" not in payload:
        raise RuntimeError(
            f"Eurostat {serie_externa}: se esperaba un documento JSON-stat con 'value', "
            f"llegó {str(payload)[:200]!r}"
        )
    return url, resp, payload


# ── El índice aplanado (donde se esconden los errores de esta fuente) ─────────


def _strides(size: list[int]) -> list[int]:
    """Multiplicador de cada dimensión en el índice row-major.

    El índice de la celda (p0, p1, … pn) es Σ pi·stride[i], con stride[n] = 1 y
    stride[i] = stride[i+1] · size[i+1]. Es la misma convención de C/NumPy, y es
    la que declara JSON-stat 2.0.
    """
    strides = [1] * len(size)
    for i in range(len(size) - 2, -1, -1):
        strides[i] = strides[i + 1] * size[i + 1]
    return strides


def _posiciones(indice: int, strides: list[int], size: list[int]) -> list[int]:
    """Descompone un índice aplanado en la posición de cada dimensión.

    Es la inversa de `_strides`. Se recorren las claves presentes en `value` y se
    decodifican una a una, en vez de generar el producto cartesiano de `size` y
    preguntar por cada celda: la matriz es dispersa y el producto cartesiano crece
    con el número de dimensiones aunque el dataset traiga cuatro datos.
    """
    pos = []
    for stride, largo in zip(strides, size, strict=True):
        pos.append((indice // stride) % largo)
    return pos


def _indice_inverso(categoria: dict) -> dict[int, str]:
    """`{posición: código}` de una dimensión, desde su `category.index`.

    Eurostat sirve `index` como objeto `{código: posición}`. El formato JSON-stat
    también admite una lista de códigos (posición = orden), así que se aceptan las
    dos: son el mismo dato escrito de dos maneras.
    """
    index = categoria.get("index")
    if isinstance(index, dict):
        return {int(pos): cod for cod, pos in index.items()}
    if isinstance(index, list):
        return dict(enumerate(index))
    raise RuntimeError(f"Dimensión de Eurostat sin 'category.index' legible: {index!r}")


def decodificar(payload: dict) -> Iterator[tuple[str, str, float | None, str]]:
    """Recorre las celdas presentes y las devuelve como (geo, time, valor, status).

    Se emiten también las celdas que aparecen SOLO en `status` y no en `value`:
    son las que la fuente marca explícitamente como confidenciales (`|C`) o poco
    fiables sin publicar número (`u`) — medidas en `nama_10r_3gdp` (8 celdas) y en
    `lfst_r_lfu3rt` (149). Salen con `valor=None` y su bandera: perder esa marca
    sería confundir "la fuente lo suprimió" con "nunca existió", que no es lo
    mismo ni para el mapa ni para quien audite el dato.

    Las celdas simplemente AUSENTES no se emiten: no hay dato, y un cero sería
    una cifra inventada.
    """
    ids: list[str] = list(payload.get("id") or [])
    size: list[int] = [int(s) for s in (payload.get("size") or [])]
    if not ids or len(ids) != len(size):
        raise RuntimeError(
            f"Eurostat: 'id' y 'size' incoherentes (id={ids!r}, size={size!r})"
        )

    # INVARIANTE: tras los filtros de la URL solo `geo` y `time` pueden ser
    # múltiples. Si otra dimensión trae más de un valor, el filtro está mal y las
    # celdas de varias variantes caerían en la misma serie sin forma de notarlo.
    sueltas = {
        dim: n
        for dim, n in zip(ids, size, strict=True)
        if dim not in (DIM_GEO, DIM_TIME) and n > 1
    }
    if sueltas:
        raise RuntimeError(
            f"Eurostat: dimensiones sin filtrar {sueltas}. Fíltralas en la URL "
            f"(en `serie_externa`): sin filtrar, las celdas de varias variantes se "
            f"publicarían mezcladas en la misma serie."
        )
    for obligatoria in (DIM_GEO, DIM_TIME):
        if obligatoria not in ids:
            raise RuntimeError(f"Eurostat: el dataset no declara la dimensión {obligatoria!r}")

    dimension = payload.get("dimension") or {}
    geo_pos = _indice_inverso(dimension[DIM_GEO]["category"])
    time_pos = _indice_inverso(dimension[DIM_TIME]["category"])
    i_geo, i_time = ids.index(DIM_GEO), ids.index(DIM_TIME)

    strides = _strides(size)
    valores: dict = payload.get("value") or {}
    estados: dict = payload.get("status") or {}

    for clave in sorted(set(valores) | set(estados), key=int):
        pos = _posiciones(int(clave), strides, size)
        geo = geo_pos.get(pos[i_geo])
        tiempo = time_pos.get(pos[i_time])
        if geo is None or tiempo is None:  # pragma: no cover - índice fuera de rango
            continue
        bruto = valores.get(clave)
        valor = float(bruto) if isinstance(bruto, (int, float)) else None
        yield geo, tiempo, valor, str(estados.get(clave) or "")


def periodo_de(tiempo: str) -> tuple[int, str, str, date | None] | None:
    """Traduce una etiqueta `time` de Eurostat a (anyo, periodo_codigo, periodo, fecha).

    Las cuatro formas que publican las series del catálogo:

      · `'2024'`    → anual:      (2024, 'A',   '2024',     None)
      · `'2026-08'` → mensual:    (2026, 'M08', '2026-M08', 2026-08-01)
      · `'2026-Q1'` → trimestral: (2026, 'T1',  '2026-T1',  2026-01-01)
      · `'2026-S2'` → semestral:  (2026, 'S2',  '2026-S2',  2026-07-01)

    Mes y trimestre siguen la convención que ya usa el INE (`AAAA-Mmm`,
    `AAAA-Tn`, fecha = primer día del periodo): el eje de tiempo de la app ordena
    por ahí y una tercera forma de escribir un trimestre lo partiría. OJO: el
    Banco de España fecha el trimestre en su ÚLTIMO mes; no se imita.

    El semestre (`AAAA-Sn`) es etiqueta nueva en la plataforma (migración 094).
    Devuelve `None` para lo que no sabe etiquetar: descartarlo es visible (la
    serie sale vacía); inventarle una etiqueta sería un dato mal fechado.
    """
    t = (tiempo or "").strip()
    if len(t) == 7 and t[4] == "-" and t[:4].isdigit():
        anyo, resto = int(t[:4]), t[5:]
        if resto.isdigit():
            mes = int(resto)
            if 1 <= mes <= 12:
                return anyo, f"M{mes:02d}", f"{anyo}-M{mes:02d}", date(anyo, mes, 1)
            return None
        tipo, num = resto[0], resto[1:]
        if tipo == "Q" and num in {"1", "2", "3", "4"}:
            n = int(num)
            return anyo, f"T{n}", f"{anyo}-T{n}", date(anyo, 3 * n - 2, 1)
        if tipo == "S" and num in {"1", "2"}:
            n = int(num)
            return anyo, f"S{n}", f"{anyo}-S{n}", date(anyo, 6 * n - 5, 1)
        return None
    if not t.isdigit():
        return None
    return int(t), "A", t, None


def _frecuencia_de(periodo_codigo: str) -> str:
    """'A' | 'M' | 'T' | 'S': la familia de un `periodo_codigo`."""
    return periodo_codigo[:1]


def parse_dataset(
    payload: dict,
    serie_externa: str,
    *,
    nombre: str = "",
    unidad: str = "",
) -> list[EurostatSerie]:
    """Convierte el blob de un dataset en una `EurostatSerie` por `geo`.

    NO filtra regiones ni resuelve territorios: eso lo hace la política de
    admisión contra `geo.nuts_region` (regiones) o `world.country` (países), igual
    que el FMI y el WDI lo hacen contra `world.country`. Aquí salen TODAS las `geo`
    del dataset — los ~2.080 códigos de otros países, los NUTS 1, los agregados
    (`EU27_2020`) y los `Extra-Regio` incluidos.

    Solo se descartan los periodos que `periodo_de` no sabe etiquetar (hoy,
    trimestres y semestres): ver su docstring.
    """
    por_geo: dict[str, list[EurostatDato]] = {}
    for geo, tiempo, valor, estado in decodificar(payload):
        resuelto = periodo_de(tiempo)
        if resuelto is None:
            continue
        anyo, periodo_codigo, periodo, fecha = resuelto
        por_geo.setdefault(geo, []).append(
            EurostatDato(
                anyo=anyo,
                periodo_codigo=periodo_codigo,
                periodo=periodo,
                valor=valor,
                tipo_dato=estado,
                fecha=fecha,
            )
        )

    series: list[EurostatSerie] = []
    for geo, datos in por_geo.items():
        # Una serie es de UNA frecuencia. Cada dataset de Eurostat trae una sola
        # (`freq` de tamaño 1), así que esto no debería dispararse nunca; si lo
        # hace, el eje de tiempo de la app intercalaría '2024' con '2024-T1'.
        familias = {_frecuencia_de(d.periodo_codigo) for d in datos}
        if len(familias) > 1:
            raise RuntimeError(
                f"Eurostat {serie_externa}: la serie {geo} mezcla frecuencias "
                f"{sorted(familias)}; filtra `freq` en `serie_externa`."
            )
        # La etiqueta ordena bien dentro de un año ('2026-M02' < '2026-M10').
        datos.sort(key=lambda d: (d.anyo, d.periodo))
        series.append(
            EurostatSerie(
                cod=f"{serie_externa}{SEP}{geo}",
                nombre=f"{nombre} ({geo})" if nombre else f"{serie_externa}{SEP}{geo}",
                unidad=unidad,
                nivel=NIVEL_SIN_RESOLVER,
                codigo_ine=geo,
                # Metadata VACÍO a propósito, igual que en el FMI y el WDI: los
                # filtros de la URL ya dejan una sola variante (Total) por serie.
                # Un metadata no vacío rompe el modelo de variante de la capa web
                # (ya pasó con el WEO y obligó a reingerir).
                metadata={},
                datos=datos,
            )
        )
    series.sort(key=lambda s: s.cod)
    _, filtros = parse_serie_externa(serie_externa)
    if DIFERENCIAL in filtros:
        return diferencial(series, filtros[DIFERENCIAL], serie_externa)
    return series


# Puntos básicos por punto porcentual: la prima de riesgo se publica en pb.
FACTOR_PB = 100.0


def diferencial(
    series: list[EurostatSerie], referencia: str, serie_externa: str
) -> list[EurostatSerie]:
    """Cada serie menos la de `referencia` en el mismo periodo, en puntos básicos.

    Es una serie DERIVADA y viaja con `derivacion`: no la publica Eurostat, la
    calculamos de su misma captura (mismo dataset, mismos periodos), igual que el
    PIB total de Maddison. La referencia no se publica a sí misma (su diferencial
    sería 0 por definición) y un periodo sin dato en cualquiera de los dos lados
    no se publica: restar contra un hueco inventaría la prima.
    """
    ref = next((s for s in series if (s.codigo_ine or "").upper() == referencia.upper()), None)
    if ref is None:
        raise RuntimeError(
            f"Eurostat {serie_externa}: no viene la serie de referencia {referencia!r}"
        )
    base = {d.periodo: d.valor for d in ref.datos if d.valor is not None}
    derivacion = {
        "operacion": "diferencia",
        "operandos": ["rendimiento_bono_10a", "rendimiento_bono_10a"],
        "formula": (
            f"rendimiento del bono a 10 años del país − el de {referencia}, "
            "en puntos básicos"
        ),
        "factor": FACTOR_PB,
        "referencia": referencia,
    }
    out: list[EurostatSerie] = []
    for s in series:
        if s is ref:
            continue
        datos = [
            EurostatDato(
                anyo=d.anyo,
                periodo_codigo=d.periodo_codigo,
                periodo=d.periodo,
                valor=round((d.valor - base[d.periodo]) * FACTOR_PB, 4),
                tipo_dato=d.tipo_dato,
                fecha=d.fecha,
            )
            for d in s.datos
            if d.valor is not None and d.periodo in base
        ]
        if datos:
            out.append(
                EurostatSerie(
                    cod=s.cod, nombre=s.nombre, unidad=s.unidad, nivel=s.nivel,
                    codigo_ine=s.codigo_ine, metadata={}, datos=datos, derivacion=derivacion,
                )
            )
    return out


def actualizado(payload: dict) -> str:
    """`updated` que declara el dataset (ISO-8601), o '' si no viene.

    Cada dataset de Eurostat tiene SU fecha de actualización, y por eso el
    `source_id` no lleva vintage (ver `docs/ingesta-eurostat.md`): la trazabilidad
    por dataset no se pierde porque este dato viaja dentro del snapshot.
    """
    return str(payload.get("updated") or "")


# ── Vigilancia (S1): ¿ha actualizado Eurostat el dataset? ─────────────────────


def ultimo_periodo(payload: dict) -> str:
    """Último periodo que trae el documento ('' si no declara la dimensión de tiempo)."""
    indice = ((payload.get("dimension") or {}).get(DIM_TIME) or {}).get("category", {}).get(
        "index"
    ) or {}
    periodos = list(indice) if isinstance(indice, (dict, list)) else []
    return str(max(periodos)) if periodos else ""


def forma_dataset(payload: dict) -> str:
    """Dimensiones no temporales y su tamaño: `freq:1,unit:1,geo`.

    `geo` va sin tamaño a propósito: cuántas regiones traen datos en el último periodo
    varía de una actualización a otra y no es un cambio de forma. Una dimensión nueva, o
    una que pasa de 1 valor a varios (un filtro que dejó de aplicar), sí lo es.
    """
    partes = []
    for dim, tam in zip(payload.get("id") or [], payload.get("size") or [], strict=False):
        if dim == DIM_TIME:
            continue
        partes.append(dim if dim == DIM_GEO else f"{dim}:{tam}")
    return ",".join(partes)


def huella_datasets(session: PoliteSession, entradas: Sequence[CatalogEntry]) -> Huella:
    """Un dataset filtrado por entrada del catálogo, pidiendo solo el último periodo.

    La huella de cada uno es `updated` (la fecha que declara el dataset) más su último
    periodo. `lastTimePeriod=1` deja la respuesta en un periodo por región en vez de la
    serie entera.
    """
    urls: dict[str, str] = {}
    for e in entradas:
        dataset, filtros = parse_serie_externa(e.serie_externa)
        urls.setdefault(dataset_url(dataset, filtros) + "&lastTimePeriod=1", e.serie_externa)
    if not urls:
        raise SinSoporte("Eurostat no tiene entradas en series_catalog.csv")

    por_serie: dict[str, str] = {}
    formas: dict[str, str] = {}
    for url, serie_externa in sorted(urls.items(), key=lambda kv: kv[1]):
        resp = session.get(url)
        try:
            payload = json.loads(resp.content.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Eurostat {serie_externa}: respuesta no es JSON ({exc})") from exc
        if not isinstance(payload, dict) or "id" not in payload:
            raise RuntimeError(f"Eurostat {serie_externa}: no es un documento JSON-stat")
        por_serie[serie_externa] = hash_huella(actualizado(payload), ultimo_periodo(payload))
        formas[serie_externa] = forma_dataset(payload)
    valor = hash_huella(*(f"{k}={v}" for k, v in sorted(por_serie.items())))
    return Huella(
        metodo="api_fecha", valor=valor, por_serie=por_serie, forma=forma_json(formas),
        http_status=200, detalle={"datasets": len(urls)},
    )
