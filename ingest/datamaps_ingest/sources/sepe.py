"""Fuente SEPE — paro registrado por municipio (portal de datos abiertos).

Endpoint: ``https://sede.sepe.gob.es/es/portaltrabaja/resources/sede/datos_abiertos/datos``

Datos abiertos: **no** requiere clave (HTTP 200 con el UA identificable de
`net.PoliteSession`). Licencia RISP (Ley 37/2007 y RD 1495/2011) con atribución
al SEPE.

Cada (municipio) es una serie de valores **mensuales**. El parser produce
`SepeSerie`/`SepeDato` con los MISMOS nombres de campo que `ine.IneSerie`,
`imf.ImfSerie`, `worldbank.WorldBankSerie` y `eurostat.EurostatSerie`, de modo que
el pipeline `indicadores` los publica sin cambios (protocolo `pipeline.Serie`).

Es la fuente que llena el nivel `municipio`, que tenía geometría completa y UN
solo indicador (`renta`, del Atlas del INE), y la que estrena el eje **mensual**
fuera de `nacional` — hasta ahora lo único mensual era el IPC nacional.

── Dónde están los datos DE VERDAD (verificado el 2026-08-19) ────────────────

**No están donde dice el catálogo, y no están en el portal web del SEPE.** Las
tres pistas obvias son callejones sin salida y conviene dejarlas escritas para no
volver a recorrerlas:

1. `datos.gob.es/es/catalogo/ea0041513-paro-registrado-por-municipios` (el
   `official_url` que traía el CSV de fuentes) responde **404**.
2. El portal del SEPE (`.../datos-estadisticos/municipios.html`) publica el
   fichero de universo completo `ESTADISTICA_MUNICIPIOS.xls` **solo hasta octubre
   de 2019**: los meses posteriores devuelven 404, no están en otra página.
3. Lo que el SEPE sí sigue publicando al día son dos tramos por tamaño
   (`municipios-capitales` = >45.000 hab. y capitales; `municipios-20-45` = de
   20.000 a 45.000), que juntos son ~430 de los 8.135 municipios. **No sirven**
   para una coropleta municipal.

La serie viva está en el portal de datos abiertos de la **sede electrónica**, que
sí figura en la API de datos.gob.es al consultar por organismo (`publisher/
EA0041513`): **un fichero por AÑO**, de 2006 a 2026, con todos los municipios y
todos los meses.

── Por qué esto disuelve la "decisión de arquitectura" ───────────────────────

El plan original daba por hecho ~250 ficheros MENSUALES contra un pipeline que
captura **un recurso por entrada de catálogo**, y proponía generar el catálogo o
romper la invariante «una captura = un snapshot». Con ficheros anuales el
problema no existe: 21 años = 21 entradas escritas a mano, una por recurso, y la
invariante se respeta sin tocar el pipeline.

── Los dos formatos, y por qué hacen falta los dos ───────────────────────────

`serie_externa` es ``{formato}:{recurso}`` (ver `parse_serie_externa`):

    csv:2019                     → Paro_por_municipios_2019_csv.csv
    xls:segundo_semestre_2013    → Paro_por_municipios_segundo_semestre_2013_xls.xls

El CSV anual es el camino principal: 21 ficheros cubren 2006-01 → 2026-06. Pero
**el CSV de 2013 solo trae enero-abril**, así que los ocho meses restantes de 2013
—el pico histórico del paro español, el tramo más interesante de la serie— serían
un agujero. La misma fuente publica además ficheros XLS por SEMESTRE, con el
MISMO esquema de 20 columnas, y los dos de 2013 sí traen los 12 meses. Por eso hay
dos lectores y una sola tabla: el XLS entra únicamente a tapar ese hueco.

Reingerir un mes por los dos caminos no duplica nada — la observación es
idempotente por (serie, nivel, código, periodo) — así que el solape de
enero-abril de 2013 es inofensivo.

**Un hueco no se tapa y no es nuestro:** *diciembre de 2020* no lo publica la
fuente en NINGÚN formato (el CSV de 2020 llega a noviembre y el XLS del segundo
semestre también). No es un fallo de captura: es un mes que el SEPE no da.

── El blob del XLS es una TRANSCRIPCIÓN, el del CSV son los bytes ────────────

El CSV se guarda tal cual: es texto, así que es a la vez la copia fiel y un blob
que Postgres admite.

El XLS **no puede** guardarse tal cual, y no por gusto: el pipeline mete los
primeros 500 bytes del contenido en `raw_snapshots.content_sample`, que es una
columna `text`, y un fichero BIFF empieza por la cabecera OLE2, que lleva NUL.
Postgres no admite NUL en `text`. Así que —como el Banco Mundial con la
paginación y como el Maddison Project con su .xlsx— el blob es un **documento
propio**: la hoja transcrita a JSON estable byte a byte, con la URL, el tamaño y
el SHA-256 del fichero original dentro, de modo que el .xls sigue siendo
verificable y el snapshot sigue siendo idempotente.

── Las tres trampas de parseo (las tres medidas, no supuestas) ───────────────

1. **El código de municipio pierde el cero inicial hasta 2018.** En los ficheros
   de 2006-2018 las provincias 01-09 vienen con 4 caracteres (`1001` = `01001`,
   18.516 filas por año); de 2019 en adelante llegan ya con 5. Sin rellenar a 5
   dígitos, Álava, Albacete, Alicante, Almería, Ávila, Badajoz, Baleares,
   Barcelona y Burgos enteras dejan de casar contra `geo.municipio`.
2. **`<5` no es un número: es supresión estadística.** A partir de 2022 la fuente
   sustituye los recuentos pequeños por `<5` (~18.000 filas al año solo en la
   columna del total). Se publica como **valor nulo con `tipo_dato='<5'`**:
   convertirlo a 0 inventaría un municipio sin paro, y a 5 inventaría un número.
3. **Los XLS traen todo como float**: el mes es `201307.0` y el código `4001.0`.
   Mismo tratamiento que el punto 1, más el truncado del `.0`.

Este módulo NO sabe nada de `geo.municipio`: produce series con `nivel='municipio'`
y el código INE ya normalizado, y es `indicadores.SepeSource.admitir` quien
comprueba que la ubicación existe, que es donde el contexto territorial está
cargado.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from ..pipeline import CatalogEntry, Huella, SinSoporte, hash_huella

BASE_URL = "https://sede.sepe.gob.es/es/portaltrabaja/resources/sede/datos_abiertos/datos"

# Separador de `serie_externa`. Mismo criterio que en Eurostat: ':' no aparece en
# los nombres de recurso y es válido como nombre de directorio (el pipeline usa
# `serie_externa` como carpeta del blob).
SEP = ":"

FORMATO_CSV = "csv"
FORMATO_XLS = "xls"
FORMATOS = (FORMATO_CSV, FORMATO_XLS)

# Los ficheros vienen en Windows-1252 y la cabecera HTTP MIENTE: el CSV se sirve
# con `Content-Type: text/csv;charset=UTF-8` y ninguno de los 21 años decodifica
# como UTF-8 (el de 2006 rompe ya en el byte 100). Con cp1252 decodifican los 21 y
# los acentos de los nombres de municipio salen bien ('Almería', 'Puigdàlber').
ENCODING = "cp1252"

# Marcador de supresión estadística de la fuente. Cualquier token que empiece por
# '<' se trata igual (ver `_valor`): es un recuento censurado, no un número.
PREFIJO_SUPRIMIDO = "<"

# Esquema de 20 columnas, idéntico en CSV y XLS y estable en los 21 años
# comprobados. Solo se leen cuatro; el resto son los desgloses por sexo, edad y
# sector, que esta pasada NO publica (ver la nota de `metadata` en el catálogo).
N_COLUMNAS = 20
COL_MES = 0          # 'Código mes': AAAAMM
COL_CODIGO = 6       # 'Codigo Municipio'
COL_NOMBRE = 7       # ' Municipio'
COL_TOTAL = 8        # 'total Paro Registrado'

NIVEL = "municipio"

_RE_MES = re.compile(r"^(\d{4})(\d{2})$")


@dataclass(frozen=True)
class SepeDato:
    anyo: int
    periodo_codigo: str        # 'M01'…'M12': esta fuente es siempre mensual
    periodo: str               # etiqueta canónica: '2019-M10'
    valor: float | None        # None = sin dato o recuento suprimido por la fuente
    tipo_dato: str             # '' o el marcador de supresión ('<5')
    fecha: date | None         # día 1 del mes, como el IPC mensual del INE


@dataclass
class SepeSerie:
    cod: str                     # serie_externa única en el proveedor: el código INE
    nombre: str
    unidad: str
    nivel: str                   # 'municipio'
    codigo_ine: str | None       # código INE de 5 dígitos (join a geo.municipio)
    metadata: dict[str, str]  # metadata (variante) — VACÍO, como en el FMI y el WDI
    datos: list[SepeDato] = field(default_factory=list)


# ── `serie_externa`: formato + recurso, en un solo identificador ──────────────


def parse_serie_externa(serie_externa: str) -> tuple[str, str]:
    """Parte `'{formato}:{recurso}'` en (formato, recurso).

    El formato va DENTRO del identificador, y no en la columna `tipo` del
    catálogo, porque es lo que determina qué fichero se descarga: dos recursos
    del mismo año en formatos distintos son dos URLs distintas y dos snapshots
    distintos.
    """
    partes = (serie_externa or "").split(SEP)
    if len(partes) != 2 or not partes[0].strip() or not partes[1].strip():
        raise ValueError(
            f"SEPE: serie_externa {serie_externa!r} mal formada; "
            f"se esperaba '{{formato}}{SEP}{{recurso}}', p.ej. 'csv{SEP}2019'"
        )
    formato, recurso = partes[0].strip().lower(), partes[1].strip()
    if formato not in FORMATOS:
        raise ValueError(
            f"SEPE: formato {formato!r} desconocido en {serie_externa!r}; "
            f"formatos válidos: {', '.join(FORMATOS)}"
        )
    return formato, recurso


def url_del_recurso(serie_externa: str) -> str:
    """URL del fichero. El nombre repite el formato al final, tal cual lo publica
    la fuente: `Paro_por_municipios_2019_csv.csv`."""
    formato, recurso = parse_serie_externa(serie_externa)
    return f"{BASE_URL}/Paro_por_municipios_{recurso}_{formato}.{formato}"


# ── Captura ───────────────────────────────────────────────────────────────────


def transcribir_xls(content: bytes, *, url: str, recurso: str) -> bytes:
    """Convierte el XLS legacy en un documento JSON estable byte a byte.

    Estable = `sort_keys` y separadores sin espacios, para que dos capturas del
    mismo fichero den el mismo `snapshot_hash` y reingerir no cree snapshots
    nuevos. El SHA-256 y el tamaño del .xls original viajan dentro: el blob deja
    de ser el fichero, pero no deja de identificarlo.

    Las celdas se transcriben con `_texto`, que quita el `.0` con el que `xlrd`
    tipa como float TODO número de un BIFF. Ese `.0` es un artefacto del lector,
    no del fichero: `201307` en la hoja es `201307`, no `201307.0`.
    """
    # Import perezoso: `xlrd` solo hace falta para los dos recursos de 2013, así
    # que el resto de la ingesta no depende de que esté instalado.
    import xlrd

    libro = xlrd.open_workbook(file_contents=content)
    hoja = libro.sheet_by_index(0)
    filas = [[_texto(v) for v in hoja.row_values(r)] for r in range(hoja.nrows)]
    doc = {
        "recurso": recurso,
        "url": url,
        "hoja": hoja.name,
        "filas": filas,
        "n_filas": len(filas),
        "bytes_original": len(content),
        "sha256_original": hashlib.sha256(content).hexdigest(),
    }
    return json.dumps(
        doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def fetch_recurso(
    session: PoliteSession, serie_externa: str
) -> tuple[str, PoliteResponse, bytes]:
    """Descarga un fichero anual (CSV) o semestral (XLS).

    El `payload` es exactamente lo que el pipeline guarda como snapshot, así que
    el blob del raw lake y lo que parsea el parser son siempre el mismo
    contenido: los bytes del CSV, o la transcripción JSON del XLS (ver
    `transcribir_xls` y la cabecera del módulo).
    """
    formato, recurso = parse_serie_externa(serie_externa)
    url = url_del_recurso(serie_externa)
    resp = session.get(url)
    if not resp.content:
        raise RuntimeError(f"SEPE {serie_externa}: la fuente devolvió un fichero vacío")
    if formato == FORMATO_CSV:
        return url, resp, resp.content

    contenido = transcribir_xls(resp.content, url=url, recurso=recurso)
    # Respuesta SINTÉTICA, como en el Banco Mundial: conserva estado y cabeceras
    # de la descarga real, pero su `content` es lo que se debe archivar.
    sintetica = PoliteResponse(
        url=resp.url, status=resp.status, content=contenido, headers=resp.headers
    )
    return url, sintetica, contenido


# ── Lectura de las dos formas del mismo fichero ───────────────────────────────


def _filas_csv(content: bytes) -> list[list[str]]:
    texto = content.decode(ENCODING)
    return [list(r) for r in csv.reader(io.StringIO(texto), delimiter=";")]


def _filas_transcritas(content: bytes) -> list[list[str]]:
    """Filas de la transcripción JSON que `transcribir_xls` dejó en el snapshot."""
    try:
        doc = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"SEPE: la transcripción del XLS no es JSON válido ({exc})") from exc
    filas = doc.get("filas")
    if not isinstance(filas, list):
        raise RuntimeError("SEPE: la transcripción del XLS no trae 'filas'")
    return [list(f) for f in filas]


# ── Normalización de las celdas (las tres trampas) ────────────────────────────


def _texto(valor: object) -> str:
    """Celda a texto, quitando el `.0` con el que el XLS convierte todo a float."""
    if valor is None:
        return ""
    if isinstance(valor, float):
        return str(int(valor)) if valor.is_integer() else str(valor)
    return str(valor).strip()


def normalizar_codigo(valor: object) -> str:
    """Código INE de municipio a 5 dígitos.

    Hasta 2018 la fuente publica las provincias 01-09 con 4 caracteres (`1001`) y
    el XLS lo da además como float (`4001.0`). `geo.municipio.codigo_ine` es de 5
    caracteres: sin rellenar, nueve provincias enteras no casan con nada.
    """
    return _texto(valor).zfill(5)


def _periodo(valor: object, contexto: str) -> tuple[int, str, str, date]:
    """`'201910'` → (2019, 'M10', '2019-M10', date(2019, 10, 1)).

    Mismo vocabulario que el IPC mensual del INE, que es lo que la línea temporal
    de la aplicación ya sabe leer.
    """
    crudo = _texto(valor)
    m = _RE_MES.match(crudo)
    if m is None:
        raise ValueError(f"SEPE {contexto}: código de mes ilegible {crudo!r}")
    anyo, mes = int(m.group(1)), int(m.group(2))
    if not 1 <= mes <= 12:
        raise ValueError(f"SEPE {contexto}: mes fuera de rango en {crudo!r}")
    codigo = f"M{mes:02d}"
    return anyo, codigo, f"{anyo}-{codigo}", date(anyo, mes, 1)


def _valor(celda: object, contexto: str) -> tuple[float | None, str]:
    """Devuelve (valor, tipo_dato). Nunca inventa un número.

    Tres casos, y el tercero es el que importa:
      · vacío        → (None, '')     sin dato
      · `<5`         → (None, '<5')   recuento SUPRIMIDO por la fuente
      · numérico     → (float, '')

    El `<5` aparece desde 2022 en ~18.000 filas al año. Convertirlo a 0 publicaría
    un municipio sin paro registrado; convertirlo a 5 publicaría un número que la
    fuente no ha dicho. Va como nulo, con el marcador conservado en `tipo_dato`
    para que la procedencia del dato siga siendo legible.

    Cualquier otro token no numérico LANZA: es deriva de formato, y descubrirla
    tarde significa haber publicado datos mal leídos.
    """
    crudo = _texto(celda)
    if not crudo:
        return None, ""
    if crudo.startswith(PREFIJO_SUPRIMIDO):
        return None, crudo
    # Conversión directa, sin limpiar separadores de miles: no los hay. Medido
    # sobre los 21 años y las 12 columnas de datos, el ÚNICO token no entero del
    # corpus es `<5` (1.444.836 celdas). "limpiar" puntos aquí convertiría un
    # hipotético 125.5 en 1255, que es peor que fallar.
    try:
        return float(crudo), ""
    except ValueError:
        raise ValueError(
            f"SEPE {contexto}: valor no numérico ni marcador conocido: {crudo!r}"
        ) from None


# ── Parseo ────────────────────────────────────────────────────────────────────


def parse_recurso(
    payload: bytes, serie_externa: str, *, nombre: str, unidad: str
) -> list[SepeSerie]:
    """Convierte un fichero entero en una serie por municipio.

    **Una serie = un municipio**, no un municipio-año: `cod` es el código INE, que
    es estable entre ficheros, de modo que los 21 recursos anuales van llenando la
    MISMA serie mensual en vez de trocearla en 21 pedazos inconexos. Es lo que
    hace que la línea temporal de un municipio sea continua de 2006 a 2026.

    Las filas de cabecera y el título no se saltan por posición: se reconoce una
    fila de datos por que su primera celda es un AAAAMM válido. Así el mismo
    código lee el CSV (título + cabecera en las dos primeras líneas) y el XLS
    (misma disposición) sin depender de que la fuente no mueva una línea.
    """
    formato, _recurso = parse_serie_externa(serie_externa)
    filas = _filas_csv(payload) if formato == FORMATO_CSV else _filas_transcritas(payload)

    series: dict[str, SepeSerie] = {}
    n_datos = 0
    for fila in filas:
        if len(fila) < N_COLUMNAS:
            continue
        if not _RE_MES.match(_texto(fila[COL_MES])):
            continue  # título, cabecera o fila en blanco

        codigo = normalizar_codigo(fila[COL_CODIGO])
        contexto = f"{serie_externa} {codigo}"
        anyo, periodo_codigo, periodo, fecha = _periodo(fila[COL_MES], contexto)
        valor, tipo_dato = _valor(fila[COL_TOTAL], contexto)

        serie = series.get(codigo)
        if serie is None:
            serie = SepeSerie(
                cod=codigo,
                nombre="",
                unidad=unidad,
                nivel=NIVEL,
                codigo_ine=codigo,
                metadata={},
            )
            series[codigo] = serie
        # El nombre se queda con el de la ÚLTIMA fila del municipio: los ficheros
        # vienen ordenados por mes ascendente, así que gana la grafía más reciente.
        municipio = _texto(fila[COL_NOMBRE])
        if municipio:
            serie.nombre = f"{nombre} — {municipio}"
        serie.datos.append(
            SepeDato(
                anyo=anyo,
                periodo_codigo=periodo_codigo,
                periodo=periodo,
                valor=valor,
                tipo_dato=tipo_dato,
                fecha=fecha,
            )
        )
        n_datos += 1

    if not n_datos:
        raise RuntimeError(
            f"SEPE {serie_externa}: el fichero no tiene ninguna fila de datos "
            f"reconocible (¿cambió el esquema de {N_COLUMNAS} columnas?)"
        )
    return list(series.values())


# ── Vigilancia (S1): ¿ha cambiado el CSV del año? ─────────────────────────────

#: Cuántos de los CSV anuales más recientes se miran. Los anteriores se republican sin
#: renombrar, pero rara vez cambian; el del año en curso se reescribe cada mes.
RECURSOS_VIGILADOS = 2


def _cabecera(headers: dict[str, str], nombre: str) -> str:
    """Cabecera HTTP sin distinguir mayúsculas (`dict(resp.headers)` pierde esa propiedad)."""
    for k, v in headers.items():
        if k.lower() == nombre:
            return str(v).strip()
    return ""


def token_head(url: str, headers: dict[str, str]) -> str:
    """ETag | Last-Modified | Content-Length. Sin ninguno de los tres no hay con qué comparar."""
    etag = _cabecera(headers, "etag")
    modificado = _cabecera(headers, "last-modified")
    largo = _cabecera(headers, "content-length")
    if not (etag or modificado or largo):
        raise SinSoporte(f"{url}: HEAD sin ETag, Last-Modified ni Content-Length")
    return f"{etag}|{modificado}|{largo}"


def _existe(session: PoliteSession, url: str) -> bool:
    """¿Publica ya el recurso? 404/410 = no. Un 200 con HTML es un «no encontrado» maquillado."""
    import requests

    try:
        resp = session.head(url)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in (404, 410):
            return False
        raise
    return "html" not in _cabecera(resp.headers, "content-type").lower()


def huella_head(session: PoliteSession, entradas: Sequence[CatalogEntry]) -> Huella:
    """HEAD de los dos CSV anuales más recientes del catálogo y sonda del año siguiente.

    Si el año siguiente ya existe en el servidor y el catálogo no lo conoce, queda en
    `detalle['no_catalogado']`: el watcher pide revisión (no se puede ingerir lo que no
    está catalogado) sin que eso mueva la huella de lo que sí está.
    """
    anios = sorted(
        {int(recurso) for formato, recurso in
         (parse_serie_externa(e.serie_externa) for e in entradas)
         if formato == FORMATO_CSV and recurso.isdigit()}
    )
    if not anios:
        raise SinSoporte("el SEPE no tiene recursos CSV anuales en series_catalog.csv")

    por_serie: dict[str, str] = {}
    for anio in anios[-RECURSOS_VIGILADOS:]:
        serie_externa = f"{FORMATO_CSV}{SEP}{anio}"
        url = url_del_recurso(serie_externa)
        por_serie[serie_externa] = token_head(url, session.head(url).headers)

    siguiente = f"{FORMATO_CSV}{SEP}{anios[-1] + 1}"
    detalle: dict[str, object] = {"vigilados": sorted(por_serie)}
    if _existe(session, url_del_recurso(siguiente)):
        detalle["no_catalogado"] = [siguiente]
    valor = hash_huella(*(f"{k}={v}" for k, v in sorted(por_serie.items())))
    return Huella(metodo="head", valor=valor, por_serie=por_serie, http_status=200, detalle=detalle)
