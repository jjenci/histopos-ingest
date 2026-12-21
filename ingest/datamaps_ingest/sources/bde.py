"""Fuente Banco de España — series macro-financieras (descarga masiva de CSV).

Endpoint verificado en vivo el 2026-09-10:
``https://www.bde.es/webbe/es/estadisticas/compartido/datos/csv/{tabla}.csv``

Es la descarga CSV de una tabla del Boletín Estadístico (p.ej. ``be0428``), NO el
API JSON (``app.bde.es/bierest/...``): ese API exige conocer de antemano el
código interno de cada serie (`D_BFDE0001`…) y no publica un listado navegable,
así que catalogar 122 series a mano (52 provincias + 19 CCAA + total nacional,
por tabla) sería adivinar códigos. La descarga CSV de la tabla, en cambio, trae
TODAS las columnas de una vez, con su propio código de serie y su descripción en
texto — es la misma descarga que ofrece la página de cada tabla del Boletín
(botón "Exportar a CSV") y la que enlaza la página de descargas masivas
(``.../estadisticas/recursos/descargas-completas.html``).

**Licencia** (verificada en vivo el 2026-09-10 en
``https://www.bde.es/wbe/es/estadisticas/recursos/terminos/terminos-de-uso.html``):
reutilización libre con atribución obligatoria («Fuente: Sitio web del Banco de
España (www.bde.es)» o, si hay elaboración propia, «Fuente: Elaboración propia
con datos extraídos del sitio web del Banco de España»); prohíbe alterar el
contenido y exige mantener la fecha de actualización. No es una licencia
estándar con nombre (no es CC-BY): es una política de reutilización propia del
Banco de España, publicada en esa URL, que es la que se registra como evidencia
citable en `raw.raw_license_evidence` (ver migración 060).

── Qué tabla llena qué nivel ──────────────────────────────────────────────────

Las tres tablas pertenecen a la MISMA familia del capítulo 4 del Boletín
Estadístico («Entidades de crédito y EFC»): crédito de las entidades de depósito
a Administraciones Públicas y Otros Sectores Residentes (AAPP y OSR), en miles de
euros, trimestral. Es el mismo concepto exacto en los tres niveles — no series
distintas maquilladas de "una familia": las provincias de una CCAA y las CCAA de
España suman al total nacional de la propia tabla.

  · ``be0428`` — detalle por PROVINCIA (tabla 4.28). 52 provincias + columnas de
    agregado que esta fuente NO publica (`Sin clasificar por provincia`, `Banca
    electrónica`) + una columna `Total nacional`, que es la que llena el nivel
    `nacional` — así el nacional y el detalle provincial vienen de la MISMA
    captura y son consistentes por construcción.
  · ``be0429`` — detalle por CCAA (tabla 4.29). 17 CCAA + Ceuta + Melilla +
    columnas de agregado que tampoco se publican (`Sin clasificar por CCAA`,
    `Total CCAA`, `Total nacional` — este último se omite aquí porque ya llega
    por `be0428`, y publicarlo dos veces con `cod` distinto duplicaría la misma
    cifra en `indicadores.observacion` sin ganar nada).

Cada tabla es UNA entrada de catálogo (`serie_externa` = código de tabla,
p.ej. ``be0428``) que en una sola descarga trae TODAS sus columnas, exactamente
como el `nama_10r_3gdp` de Eurostat trae NUTS 1/2/3 de golpe. `parse_tabla`
selecciona solo las columnas de "Créditos. A AAPP y OSR" (filtra Depósitos y
cualquier otro concepto de la misma tabla) y produce una serie por columna.

── El código de serie del proveedor, y por qué NO se inventa uno ─────────────

Cada columna trae su propio código interno de serie en la fila `CÓDIGO DE LA
SERIE` (p.ej. `D_BFDE0001`), estable entre descargas: es el identificador real
del proveedor, igual que el código NUTS en Eurostat o el ISO-3 en el FMI, y es lo
que se usa como `Serie.cod`. El nombre de la región (`Álava`, `País Vasco`…) va
temporalmente en `codigo_ine` — igual que Eurostat deja ahí el código NUTS sin
resolver — porque es indicadores.BdeSource.admitir quien tiene el contexto de
`geo.provincia`/`geo.comunidad_autonoma` cargado para resolverlo a `(nivel,
codigo_ine)` real.

── Las dos trampas de nombres (medidas contra `geo.provincia`/`geo.comunidad_autonoma`) ─

1. **Grafía distinta a la oficial de `geo`.** El BdE rotula `Álava`, `Alicante`,
   `Castelló`, `Guipúzkoa`, `La Coruña`, `Tenerife`, `València`, `Cataluña`,
   `País Vasco`, `Ceuta`, `Melilla`; `geo.provincia`/`geo.comunidad_autonoma`
   usan el nombre oficial bilingüe del INE (`Araba/Álava`, `Alacant/Alicante`,
   `Castelló/Castellón`, `Gipuzkoa`, `A Coruña`, `Santa Cruz de Tenerife`,
   `València/Valencia`, `Cataluña/Catalunya`, `País Vasco/Euskadi`, `Ciudad
   Autónoma de Ceuta`, `Ciudad Autónoma de Melilla`). `ALIAS_PROVINCIA`/
   `ALIAS_CCAA` traducen antes de comparar; sin ellos, 7 provincias y 4 CCAA
   reales se irían a `no_mapeable` en vez de publicarse.
2. **Filas de agregado que NO son una ubicación.** `Sin clasificar por
   provincia`, `Sin clasificar por CCAA`, `Total CCAA` y `Banca electrónica` son
   categorías legítimas de la tabla — la fuente reparte ahí lo que no puede
   atribuir a una provincia/CCAA concreta — pero no una ubicación de
   `geo`: van FILTRADAS, no NO-MAPEABLES, porque están bien clasificadas y
   simplemente fuera de alcance (mismo criterio que los agregados `EU27_2020` de
   Eurostat o los del FMI).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession

BASE_URL = "https://www.bde.es/webbe/es/estadisticas/compartido/datos/csv"

# Las publicaciones DIARIAS (BDE-D-000026 tipos de interés, BDE-D-000027 tipos de
# cambio) no se descargan tabla a tabla como las mensuales/trimestrales: la web
# solo sirve un ZIP por publicación completa (verificado en vivo el 2026-09-13:
# `.../csv/ti_1_3.csv` da 302→404, la descarga real es
# `.../zip/ti.zip` con `ti_1_1.csv`…`ti_1_7.csv` dentro). Mapa recurso → zip que
# lo contiene.
ZIP_BASE_URL = "https://www.bde.es/webbe/es/estadisticas/compartido/datos/zip"
PUBLICACION_DIARIA = {
    "ti_1_1": "ti", "ti_1_3": "ti", "ti_1_4": "ti", "ti_1_7": "ti",
    "tc_1_1": "tc",
}

# El servidor sirve el CSV como Latin-1 pese a la cabecera HTTP (que dice UTF-8,
# igual de mentirosa que la del SEPE); decodificar como UTF-8 rompe en la primera
# tilde ('CÓDIGO').
ENCODING = "latin-1"

# Solo las columnas de este concepto: la tabla trae también "Depósitos" y otros
# desgloses bajo el mismo código de tabla, y publicarlos todos mezclaría
# conceptos distintos bajo un solo indicador.
CONCEPTO = "Créditos. A AAPP y OSR"

# Filas de cabecera, en orden fijo (comprobado contra be0428/be0429/be1310 el
# 2026-09-10). Cualquier cambio de la fuente en este orden lo detecta
# `parse_tabla` porque busca las etiquetas por texto, no por posición fija.
ETQ_CODIGO = "CÓDIGO DE LA SERIE"
ETQ_DESCRIPCION = "DESCRIPCIÓN DE LA SERIE"
ETQ_UNIDADES = "DESCRIPCIÓN DE LAS UNIDADES"
ETQ_FRECUENCIA = "FRECUENCIA"
ETQ_FUENTE = "FUENTE"

# Columnas de agregado que la tabla publica junto a las ubicaciones reales.
# "Total nacional" NO está aquí: se trata aparte (ver `TOTAL_NACIONAL`).
AGREGADOS = frozenset({
    "Sin clasificar por provincia",
    "Sin clasificar por CCAA",
    "Total CCAA",
    "Banca electrónica",
})

TOTAL_NACIONAL = "Total nacional"

# Nivel provisional que deja `parse_tabla`: aún no se ha resuelto contra `geo`.
# `indicadores.BdeSource.admitir` lo sustituye por el nivel real (o filtra/marca
# no-mapeable); una serie publicada con este valor sería un fallo visible.
NIVEL_SIN_RESOLVER = "bde_region"

# Grafía del BdE → nombre oficial en `geo.provincia`/`geo.comunidad_autonoma`.
# Solo se listan las que DIFIEREN; el resto compara igual tal cual.
ALIAS_PROVINCIA = {
    "Álava": "Araba/Álava",
    "Alicante": "Alacant/Alicante",
    "Castelló": "Castelló/Castellón",
    "Guipúzkoa": "Gipuzkoa",
    "La Coruña": "A Coruña",
    "Tenerife": "Santa Cruz de Tenerife",
    "València": "València/Valencia",
}

ALIAS_CCAA = {
    "Cataluña": "Cataluña/Catalunya",
    "País Vasco": "País Vasco/Euskadi",
    "Ceuta": "Ciudad Autónoma de Ceuta",
    "Melilla": "Ciudad Autónoma de Melilla",
}

_MESES = {
    "ENE": 1, "FEB": 2, "MAR": 3, "ABR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AGO": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DIC": 12,
}
# Mes de cierre de trimestre → número de trimestre. Las tres tablas de esta
# fuente son TRIMESTRALES (MAR/JUN/SEP/DIC); no hay ENE/FEB/etc. en los datos.
_TRIMESTRE_DE_MES_CIERRE = {3: 1, 6: 2, 9: 3, 12: 4}


@dataclass(frozen=True)
class BdeDato:
    anyo: int
    periodo_codigo: str        # 'T1'…'T4'
    periodo: str               # '2026-T1'
    valor: float | None        # None = celda vacía ('_' o '...', sin dato)
    tipo_dato: str
    fecha: date | None         # primer día del mes de cierre del trimestre


@dataclass
class BdeSerie:
    cod: str                     # código de serie del BdE, p.ej. 'D_BFDE0001'
    nombre: str
    unidad: str
    nivel: str                   # NIVEL_SIN_RESOLVER hasta que `admitir` lo traduzca
    codigo_ine: str | None       # nombre de región del BdE hasta que `admitir` lo traduzca
    metadata: dict[str, str]  # metadata (variante) — VACÍO, como en las demás fuentes
    datos: list[BdeDato] = field(default_factory=list)


def url_de_tabla(tabla: str) -> str:
    return f"{BASE_URL}/{tabla}.csv"


def fetch_tabla(session: PoliteSession, tabla: str) -> tuple[str, PoliteResponse, bytes]:
    url = url_de_tabla(tabla)
    resp = session.get(url)
    if not resp.content or resp.content.lstrip()[:1] != b'"':
        # El BdE devuelve 200 con una página de error HTML cuando el código de
        # tabla no existe (no hay 404): el CSV real siempre empieza citando la
        # primera cabecera entre comillas.
        raise RuntimeError(f"BdE {tabla}: la respuesta no parece un CSV de tabla")
    return url, resp, resp.content


def fetch_serie_diaria(session: PoliteSession, recurso: str) -> tuple[str, PoliteResponse, bytes]:
    """Descarga la publicación diaria (`ti.zip`/`tc.zip`) y extrae UN fichero.

    Lo que se guarda como snapshot es el CSV YA EXTRAÍDO, no el ZIP crudo:
    `_insert_snapshot` decodifica los primeros 500 bytes del contenido como
    texto para `content_sample` (columna `text`), y un ZIP es binario — puede
    traer NUL bytes que Postgres rechaza en `text`. El CSV extraído es, además,
    la evidencia que de verdad importa (es lo que parsea `parse`); mismo patrón
    que el blob combinado y re-envuelto en una `PoliteResponse` sintética de
    `worldbank._fetch_paginado`.
    """
    publicacion = PUBLICACION_DIARIA.get(recurso)
    if publicacion is None:
        raise ValueError(f"BdE: recurso diario desconocido {recurso!r}")
    url = f"{ZIP_BASE_URL}/{publicacion}.zip"
    resp = session.get(url)
    try:
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            payload = zf.read(f"{recurso}.csv")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise RuntimeError(f"BdE {recurso}: {publicacion}.zip no contiene el CSV esperado") from exc
    resp_csv = PoliteResponse(
        url=url, status=resp.status, content=payload, headers=resp.headers
    )
    return url, resp_csv, payload


def _region(descripcion: str) -> str:
    """Extrae la región del final de la descripción: '...AAPP y OSR. Álava' → 'Álava'."""
    return descripcion.rsplit(".", 1)[-1].strip()


def _periodo(etiqueta: str, contexto: str) -> tuple[int, str, str, date]:
    """'MAR 2026' → (2026, 'T1', '2026-T1', date(2026, 3, 1))."""
    partes = etiqueta.strip().split()
    if len(partes) != 2 or partes[0].upper() not in _MESES:
        raise ValueError(f"BdE {contexto}: periodo ilegible {etiqueta!r}")
    mes = _MESES[partes[0].upper()]
    if mes not in _TRIMESTRE_DE_MES_CIERRE:
        raise ValueError(f"BdE {contexto}: mes de cierre no trimestral en {etiqueta!r}")
    try:
        anyo = int(partes[1])
    except ValueError:
        raise ValueError(f"BdE {contexto}: año ilegible en {etiqueta!r}") from None
    trimestre = _TRIMESTRE_DE_MES_CIERRE[mes]
    codigo = f"T{trimestre}"
    return anyo, codigo, f"{anyo}-{codigo}", date(anyo, mes, 1)


def _valor(celda: str) -> tuple[float | None, str]:
    crudo = celda.strip()
    if not crudo or crudo in {"_", "...", "..", "n.d."}:
        return None, ""
    # Los miles no llevan separador en estos ficheros (comprobado sobre las tres
    # tablas): el único carácter no numérico posible es el punto decimal.
    try:
        return float(crudo), ""
    except ValueError:
        raise ValueError(f"BdE: valor no numérico ni marcador conocido: {crudo!r}") from None


def _leer_cabecera(
    payload: bytes, tabla: str
) -> tuple[list[str], list[str], list[str], list[str], list[list[str]]]:
    """Decodifica y valida la cabecera común a las tablas transpuestas del BdE.

    Devuelve `(codigos, descripciones, unidades, frecuencias, filas_de_datos)`.
    Comparte la validación de `parse_tabla` porque `cal_uap_adp003`,
    `cal_umb_inf007` y `cal_uex_sce003` tienen la MISMA estructura de 6 filas de
    metadatos (verificado en vivo el 2026-09-10): solo cambia qué columnas se
    admiten en cada una.
    """
    texto = payload.decode(ENCODING)
    filas = list(csv.reader(io.StringIO(texto)))
    if len(filas) < 6:
        raise RuntimeError(f"BdE {tabla}: fichero demasiado corto para ser una tabla real")
    codigos, descripciones, unidades, frecuencias = filas[0], filas[3], filas[4], filas[5]
    cabecera_ok = (
        codigos[0].strip().upper() == ETQ_CODIGO
        and descripciones[0].strip().upper() == ETQ_DESCRIPCION
    )
    if not cabecera_ok:
        raise RuntimeError(
            f"BdE {tabla}: cabecera inesperada (¿cambió el formato de la tabla?): "
            f"{codigos[0]!r} / {descripciones[0]!r}"
        )
    return codigos, descripciones, unidades, frecuencias, filas[6:]


def _es_fila_mes_primero(primera: str) -> bool:
    """'ENE 2003' / 'MAR 2026': el mes va primero, como en las tablas mensuales/trimestrales."""
    return primera[:3].upper() in _MESES


def _es_fila_dia_mes_anyo(primera: str) -> bool:
    """'22 JUN 1987': el mes va en el segundo hueco, como en las publicaciones diarias."""
    partes = primera.split()
    return len(partes) == 3 and partes[1].upper() in _MESES


def _series_desde_filas(
    filas_datos: list[list[str]],
    columnas: dict[int, BdeSerie],
    tabla: str,
    *,
    periodo_fn,
    reconoce_fila=_es_fila_mes_primero,
) -> int:
    """Rellena `serie.datos` leyendo cada fila de periodo, común a todas las tablas."""
    n_datos = 0
    for fila in filas_datos:
        if not fila or fila[0].strip().upper() in {ETQ_FUENTE, "NOTAS"}:
            continue
        primera = fila[0].strip()
        if not primera or not reconoce_fila(primera):
            continue  # fila sin reconocer: no es una fila de datos
        anyo, periodo_codigo, periodo, fecha = periodo_fn(primera, tabla)
        for i, serie in columnas.items():
            if i >= len(fila):
                continue
            valor, tipo_dato = _valor(fila[i])
            serie.datos.append(
                BdeDato(
                    anyo=anyo, periodo_codigo=periodo_codigo, periodo=periodo,
                    valor=valor, tipo_dato=tipo_dato, fecha=fecha,
                )
            )
            n_datos += 1
    return n_datos


# ── Deuda PDE (BDE-D-000033, `cal_uap_adp003`) — nacional + ccaa + municipio ──
#
# Verificado en vivo el 2026-09-10 sobre el CSV real (733 columnas, 129 periodos
# MAR 1994 → MAR 2026): la MISMA tabla trae el stock de deuda («Deuda PDE», en
# miles/millones de euros → indicador `deuda_pde`) y el ratio sobre el PIB
# («Total % PIB pm», en porcentaje → indicador `deuda_pde_pib`) para tres ejes
# territoriales distintos, identificados por el segundo segmento de la
# descripción (`<familia>. <entidad>. ...`):
#
#   · `AAPP`/`Estado`/`Administración Central`/`Administraciones de Seguridad
#     Social` — son subsectores de la administración general del Estado, sin
#     desglose territorial: van TODOS a `nacional`. El headline de "deuda
#     pública" (`DTNPDE2010_P00000_PS_APU` / `DTNPDE2010_P0000P_PS_APU`) es la
#     serie `AAPP` sin sufijo de subentidad.
#   · `CCAA` con un nombre de región real en el tercer segmento (`CCAA. Illes
#     Balears. ...`) — un dato de esa comunidad, muchos conceptos por región
#     (Efectivo, Préstamos, Valores, Total…), todos al nivel `ccaa`.
#   · `CCLL` con `Ayuntamiento de <ciudad>` en la descripción, y la ciudad es
#     una de las 13 reales del fichero — al nivel `municipio`. El resto de
#     `CCLL` (Diputaciones, Cabildos, Ayuntamientos agregados por tamaño o tipo,
#     Ciudades Autónomas…) y el resto de `CCAA` sin nombre de región (Empresas,
#     Organismos Autónomos, Universidades, Administración General…) son
#     agregados institucionales legítimos de la fuente pero no una ubicación de
#     `geo`: se FILTRAN ya en el parser, igual que `AGREGADOS` en `parse_tabla`.
#
# Los nombres de región/ciudad quedan sin resolver (`NIVEL_SIN_RESOLVER_*`) para
# que `BdeSource.admitir` los traduzca con el contexto de `geo` cargado, igual
# que hace `parse_tabla` con `NIVEL_SIN_RESOLVER`.

DEUDA_PDE_STOCK_UNIDADES = frozenset({"Miles de euros", "Millones de euros"})
DEUDA_PDE_RATIO_UNIDAD = "Porcentaje"

NIVEL_SIN_RESOLVER_CCAA = "bde_deuda_ccaa"
NIVEL_SIN_RESOLVER_MUNICIPIO = "bde_deuda_municipio"

# Subsectores de la administración general: sin desglose territorial propio.
ENTIDADES_NACIONAL_PDE = frozenset({
    "AAPP", "Estado", "Administración Central", "Administraciones de Seguridad Social",
})

# Las 17 CCAA tal y como las rotula esta tabla (verificado en vivo el
# 2026-09-10); `ALIAS_CCAA` (arriba) traduce Cataluña/País Vasco al nombre
# oficial de `geo.comunidad_autonoma` en `admitir`.
CCAA_NOMBRES_PDE = frozenset({
    "Andalucía", "Aragón", "Principado de Asturias", "Illes Balears", "Canarias",
    "Cantabria", "Castilla y León", "Castilla-La Mancha", "Cataluña", "Comunitat Valenciana",
    "Extremadura", "Galicia", "Comunidad de Madrid", "Región de Murcia",
    "Comunidad Foral de Navarra", "País Vasco", "La Rioja",
})

# Los 13 ayuntamientos REALES que trae `cal_uap_adp003` (verificado en vivo:
# "Palma" y "Palma de Mallorca" son la MISMA ciudad, de ahí 14 grafías → 13
# ciudades). El resto de `CCLL` son agregados institucionales, no ubicaciones.
AYUNTAMIENTOS_PDE = frozenset({
    "Alicante", "Barcelona", "Bilbao", "Córdoba", "Las Palmas", "Madrid", "Málaga",
    "Murcia", "Palma de Mallorca", "Sevilla", "Valladolid", "València", "Zaragoza",
})

# Grafía del BdE → nombre oficial en `geo.municipio`. Solo las que DIFIEREN.
ALIAS_AYUNTAMIENTO = {
    "Alicante": "Alacant/Alicante",
    "Las Palmas": "Las Palmas de Gran Canaria",
    "Palma de Mallorca": "Palma",
}

_RE_AYUNTAMIENTO = re.compile(r"Ayuntamiento de ([^.]+)")


def parse_deuda_pde(
    payload: bytes, tabla: str, *, indicador: str, nombre: str, unidad: str
) -> list[BdeSerie]:
    """Selecciona, de `cal_uap_adp003`, las columnas de UN indicador (stock o ratio).

    `indicador` es `'deuda_pde'` (miles/millones de euros) o `'deuda_pde_pib'`
    (porcentaje); el resto de columnas de la tabla (otro indicador, agregados
    institucionales, frecuencia anual) se filtran aquí, no en `admitir`.
    """
    if indicador not in ("deuda_pde", "deuda_pde_pib"):
        raise ValueError(f"BdE {tabla}: indicador {indicador!r} no es de deuda PDE")
    unidades_admitidas = (
        DEUDA_PDE_STOCK_UNIDADES if indicador == "deuda_pde" else {DEUDA_PDE_RATIO_UNIDAD}
    )

    codigos, descripciones, unidades, frecuencias, filas_datos = _leer_cabecera(payload, tabla)

    columnas: dict[int, BdeSerie] = {}
    for i, desc in enumerate(descripciones):
        if i == 0:
            continue
        unidad_col = unidades[i].strip() if i < len(unidades) else ""
        if unidad_col not in unidades_admitidas:
            continue
        if i >= len(frecuencias) or frecuencias[i].strip().upper() != "TRIMESTRAL":
            continue
        desc = desc.strip()
        partes = [p.strip() for p in desc.split(".") if p.strip()]
        if len(partes) < 2:
            continue
        entidad = partes[1]

        if entidad in ENTIDADES_NACIONAL_PDE:
            nivel, region = "nacional", None
        elif entidad == "CCAA" and len(partes) > 2 and partes[2] in CCAA_NOMBRES_PDE:
            nivel, region = NIVEL_SIN_RESOLVER_CCAA, partes[2]
        elif entidad == "CCLL":
            m = _RE_AYUNTAMIENTO.search(desc)
            ciudad = m.group(1).strip() if m else None
            if ciudad not in AYUNTAMIENTOS_PDE:
                continue  # agregado institucional (Diputaciones, Cabildos…): filtrado aquí
            nivel, region = NIVEL_SIN_RESOLVER_MUNICIPIO, ciudad
        else:
            continue  # otro subsector o agregado sin región real: filtrado aquí

        columnas[i] = BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {desc}",
            unidad=unidad_col,
            nivel=nivel,
            codigo_ine=region,
            metadata={},
        )

    if not columnas:
        raise RuntimeError(
            f"BdE {tabla}: ninguna columna de {indicador!r} encontrada "
            f"(¿cambió la descripción de la fuente?)"
        )

    n_datos = _series_desde_filas(filas_datos, columnas, tabla, periodo_fn=_periodo)
    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


# ── Series mensuales nacionales (tipos IFM y balanza de pagos) ────────────────
#
# `cal_umb_inf007` (Tipos de interés de IFM) y `cal_uex_sce003` (Balanza de
# pagos) comparten la MISMA estructura transpuesta que `cal_uap_adp003`, pero
# sin desglose territorial: TODAS sus columnas son series nacionales
# (verificado en vivo el 2026-09-10), así que no hay política de admisión que
# resolver — `BdeSource.admitir` las publica tal cual.


def _periodo_mensual(etiqueta: str, contexto: str) -> tuple[int, str, str, date]:
    """'ENE 2003' → (2003, 'M01', '2003-M01', date(2003, 1, 1))."""
    partes = etiqueta.strip().split()
    if len(partes) != 2 or partes[0].upper() not in _MESES:
        raise ValueError(f"BdE {contexto}: periodo ilegible {etiqueta!r}")
    mes = _MESES[partes[0].upper()]
    try:
        anyo = int(partes[1])
    except ValueError:
        raise ValueError(f"BdE {contexto}: año ilegible en {etiqueta!r}") from None
    codigo = f"M{mes:02d}"
    return anyo, codigo, f"{anyo}-{codigo}", date(anyo, mes, 1)


def parse_tipos_ifm(payload: bytes, tabla: str, *, nombre: str) -> list[BdeSerie]:
    """`cal_umb_inf007`: solo los tipos de interés (columnas en `Porcentaje`).

    La tabla trae también los saldos vivos que esos tipos remuneran (en
    `Millones de euros`): es otro concepto (volumen, no precio) y mezclarlo
    bajo `tipo_interes` publicaría magnitudes no comparables bajo un indicador
    que se declara en porcentaje.
    """
    codigos, descripciones, unidades, frecuencias, filas_datos = _leer_cabecera(payload, tabla)

    columnas: dict[int, BdeSerie] = {}
    for i, desc in enumerate(descripciones):
        if i == 0:
            continue
        unidad_col = unidades[i].strip() if i < len(unidades) else ""
        if unidad_col != "Porcentaje":
            continue
        if i >= len(frecuencias) or frecuencias[i].strip().upper() != "MENSUAL":
            continue
        columnas[i] = BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {desc.strip()}",
            unidad=unidad_col,
            nivel="nacional",
            codigo_ine=None,
            metadata={},
        )

    if not columnas:
        raise RuntimeError(f"BdE {tabla}: ninguna columna de tipos de interés encontrada")

    n_datos = _series_desde_filas(filas_datos, columnas, tabla, periodo_fn=_periodo_mensual)
    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


def parse_balanza_pagos(payload: bytes, tabla: str, *, nombre: str) -> list[BdeSerie]:
    """`cal_uex_sce003`: todas las rúbricas de la balanza de pagos, en millones de euros.

    Se filtran las 2 columnas en `Miles de euros` (verificado en vivo: 77 de 79
    columnas son `Millones de euros`) para que el `factor_canonico` de una sola
    entrada de catálogo convierta TODA la serie a euros sin mezclar escalas.
    """
    codigos, descripciones, unidades, frecuencias, filas_datos = _leer_cabecera(payload, tabla)

    columnas: dict[int, BdeSerie] = {}
    for i, desc in enumerate(descripciones):
        if i == 0:
            continue
        unidad_col = unidades[i].strip() if i < len(unidades) else ""
        if unidad_col != "Millones de euros":
            continue
        if i >= len(frecuencias) or frecuencias[i].strip().upper() != "MENSUAL":
            continue
        columnas[i] = BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {desc.strip()}",
            unidad=unidad_col,
            nivel="nacional",
            codigo_ine=None,
            metadata={},
        )

    if not columnas:
        raise RuntimeError(f"BdE {tabla}: ninguna columna de balanza de pagos encontrada")

    n_datos = _series_desde_filas(filas_datos, columnas, tabla, periodo_fn=_periodo_mensual)
    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


# ── Series mensuales/trimestrales nacionales, ampliación 2026-09-13 ──────────
#
# `cal_uex_sce001` (tipos de cambio), `cal_uex_sce006` (posición de deuda
# externa), `cal_uex_sce008` (reservas internacionales) y `cal_uex_sce002`
# (índices de competitividad) comparten la MISMA estructura transpuesta que
# `cal_umb_inf007`/`cal_uex_sce003`, sin desglose territorial: todas sus
# columnas son series nacionales. Verificado en vivo el 2026-09-13.

_CAMBIO_EURO_ESPECIAL = "Euros por Dólar de Estados Unidos"


def _es_cambio_euro(unidad: str) -> bool:
    """`cal_uex_sce001` mezcla, bajo el mismo `FRECUENCIA MENSUAL`, tres cosas:

    tipos de cambio bilaterales del euro (`<divisa> por Euro`, la mayoría de
    las 47 columnas), tipos cruzados que NO involucran el euro (`<divisa> por
    Dólar de Estados Unidos`, 10 columnas: EUR/USD no es la referencia) y dos
    índices de tipo de cambio efectivo ponderado (`Base primer trimestre de
    1999 = 100` y `Millones de grupo de monedas eer-19...`), que son otro
    concepto (un índice, no un precio bilateral) y no comparten unidad con el
    resto. Solo lo primero es `tipo_cambio`: un precio bilateral del euro.
    """
    u = unidad.strip()
    ul = u.lower()
    if ul.startswith("base") or ul.startswith("millones de"):
        return False
    return ul.endswith("por euro") or u == _CAMBIO_EURO_ESPECIAL


def parse_tipo_cambio(payload: bytes, tabla: str, *, nombre: str) -> list[BdeSerie]:
    """`cal_uex_sce001`: solo los tipos de cambio bilaterales del euro (`_es_cambio_euro`)."""
    codigos, descripciones, unidades, frecuencias, filas_datos = _leer_cabecera(payload, tabla)

    columnas: dict[int, BdeSerie] = {}
    for i, desc in enumerate(descripciones):
        if i == 0:
            continue
        unidad_col = unidades[i].strip() if i < len(unidades) else ""
        if not _es_cambio_euro(unidad_col):
            continue
        if i >= len(frecuencias) or frecuencias[i].strip().upper() != "MENSUAL":
            continue
        columnas[i] = BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {desc.strip()}",
            unidad=unidad_col,
            nivel="nacional",
            codigo_ine=None,
            metadata={},
        )

    if not columnas:
        raise RuntimeError(f"BdE {tabla}: ninguna columna de tipo de cambio del euro encontrada")

    n_datos = _series_desde_filas(filas_datos, columnas, tabla, periodo_fn=_periodo_mensual)
    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


def parse_deuda_externa(payload: bytes, tabla: str, *, nombre: str) -> list[BdeSerie]:
    """`cal_uex_sce006`: Posición de Inversión Internacional (deuda externa), trimestral.

    Todas las columnas están en `Millones de euros` (verificado en vivo: 175 de
    175), a diferencia de `cal_uex_sce003`/`cal_uex_sce008`: no hace falta
    filtrar por unidad, solo por frecuencia.
    """
    codigos, descripciones, unidades, frecuencias, filas_datos = _leer_cabecera(payload, tabla)

    columnas: dict[int, BdeSerie] = {}
    for i, desc in enumerate(descripciones):
        if i == 0:
            continue
        unidad_col = unidades[i].strip() if i < len(unidades) else ""
        if unidad_col != "Millones de euros":
            continue
        if i >= len(frecuencias) or frecuencias[i].strip().upper() != "TRIMESTRAL":
            continue
        columnas[i] = BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {desc.strip()}",
            unidad=unidad_col,
            nivel="nacional",
            codigo_ine=None,
            metadata={},
        )

    if not columnas:
        raise RuntimeError(f"BdE {tabla}: ninguna columna de deuda externa encontrada")

    n_datos = _series_desde_filas(filas_datos, columnas, tabla, periodo_fn=_periodo)
    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


def parse_reservas_internacionales(payload: bytes, tabla: str, *, nombre: str) -> list[BdeSerie]:
    """`cal_uex_sce008`: solo las columnas en `Miles de euros` (19 de 29, verificado en vivo).

    Las otras 10 columnas están en `Millones de sdr (derechos especiales de
    giro)` (9) y `Miles de onzas troy` (1, oro monetario): son otras unidades
    físicas cuya conversión a euros varía con el mercado, no con un factor
    fijo — mezclarlas bajo el mismo `factor_canonico` que las de euros
    produciría una suma sin significado.
    """
    codigos, descripciones, unidades, frecuencias, filas_datos = _leer_cabecera(payload, tabla)

    columnas: dict[int, BdeSerie] = {}
    for i, desc in enumerate(descripciones):
        if i == 0:
            continue
        unidad_col = unidades[i].strip() if i < len(unidades) else ""
        if unidad_col != "Miles de euros":
            continue
        if i >= len(frecuencias) or frecuencias[i].strip().upper() != "MENSUAL":
            continue
        columnas[i] = BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {desc.strip()}",
            unidad=unidad_col,
            nivel="nacional",
            codigo_ine=None,
            metadata={},
        )

    if not columnas:
        raise RuntimeError(f"BdE {tabla}: ninguna columna de reservas en euros encontrada")

    n_datos = _series_desde_filas(filas_datos, columnas, tabla, periodo_fn=_periodo_mensual)
    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


def parse_competitividad(payload: bytes, tabla: str, *, nombre: str) -> list[BdeSerie]:
    """`cal_uex_sce002`: solo los índices de competitividad (`Base primer trimestre de
    1999 = 100`, 54 de 64 columnas, verificado en vivo).

    El resto de la tabla son tipos de cambio bilaterales sueltos frente a una
    sola divisa (`Coronas suecas por Euro`…, 10 columnas) y el agregado EER
    ponderado (`Grupo de monedas EER extendido... por Euro`, 2 columnas): otro
    concepto y otra unidad, ya cubiertos (los bilaterales) o descartados (el
    EER ponderado) en `parse_tipo_cambio`.
    """
    codigos, descripciones, unidades, frecuencias, filas_datos = _leer_cabecera(payload, tabla)

    columnas: dict[int, BdeSerie] = {}
    for i, desc in enumerate(descripciones):
        if i == 0:
            continue
        unidad_col = unidades[i].strip() if i < len(unidades) else ""
        if unidad_col != "Base primer trimestre de 1999 = 100":
            continue
        if i >= len(frecuencias) or frecuencias[i].strip().upper() != "MENSUAL":
            continue
        columnas[i] = BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {desc.strip()}",
            unidad=unidad_col,
            nivel="nacional",
            codigo_ine=None,
            metadata={},
        )

    if not columnas:
        raise RuntimeError(f"BdE {tabla}: ninguna columna de índice de competitividad encontrada")

    n_datos = _series_desde_filas(filas_datos, columnas, tabla, periodo_fn=_periodo_mensual)
    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


# ── Series DIARIAS (BDE-D-000026 tipos de interés, BDE-D-000027 tipos de cambio) ─
#
# Misma cabecera de 6 filas que las tablas mensuales/trimestrales (`_leer_cabecera`
# la comparte), pero la fecha va con día: 'DD MES YYYY' en vez de 'MES YYYY'. Esto
# introduce una periodicidad NUEVA para el modelo (`periodo_codigo='D'`, `periodo`
# ISO 'YYYY-MM-DD', `fecha` = la propia fecha, no el primer día del periodo).
#
# `metadata={'frecuencia': 'diaria'}` es OBLIGATORIO aquí y NO cosmético: estas
# series se publican bajo los MISMOS indicadores que ya existían en mensual
# (`tipo_interes` desde `cal_umb_inf007`, `tipo_cambio` desde `cal_uex_sce001`).
# Sin distinguir la frecuencia en `metadata`, `indicadores.catalogo_variante`
# (migración 050) agruparía por (indicador, metadata, nivel) las dos periodicidades
# juntas, y su `array_agg(periodo ORDER BY anyo, periodo)` compararía 'YYYY-MM-DD'
# frente a 'YYYY-Mnn' como texto: para el mismo año, un día de diciembre
# ('2024-12-31') ordena ANTES que la etiqueta mensual ('2024-M12') porque '1' < 'M'
# en ASCII, así que el último elemento del array dejaría de ser el periodo más
# reciente. Publicarlas con `frecuencia` en `metadata` las separa en su propia
# fila del catálogo, con su propio array de periodos correctamente ordenado.
def _periodo_diario(etiqueta: str, contexto: str) -> tuple[int, str, str, date]:
    """'22 JUN 1987' → (1987, 'D', '1987-06-22', date(1987, 6, 22))."""
    partes = etiqueta.strip().split()
    if len(partes) != 3 or partes[1].upper() not in _MESES:
        raise ValueError(f"BdE {contexto}: periodo diario ilegible {etiqueta!r}")
    try:
        dia = int(partes[0])
        anyo = int(partes[2])
    except ValueError:
        raise ValueError(f"BdE {contexto}: periodo diario ilegible {etiqueta!r}") from None
    mes = _MESES[partes[1].upper()]
    fecha = date(anyo, mes, dia)
    return anyo, "D", fecha.isoformat(), fecha


def _parse_serie_diaria(
    payload: bytes, recurso: str, *, nombre: str, admite_unidad
) -> list[BdeSerie]:
    """Común a `parse_tipos_interes_diarios`/`parse_tipos_cambio_diarios`: ambas
    publicaciones ya nacen nacionales y sin desglose territorial, solo cambia qué
    columnas admiten (`admite_unidad`).
    """
    codigos, descripciones, unidades, _frecuencias, filas_datos = _leer_cabecera(payload, recurso)

    columnas: dict[int, BdeSerie] = {}
    for i, desc in enumerate(descripciones):
        if i == 0:
            continue
        unidad_col = unidades[i].strip() if i < len(unidades) else ""
        if not admite_unidad(unidad_col):
            continue
        columnas[i] = BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {desc.strip()}",
            unidad=unidad_col,
            nivel="nacional",
            codigo_ine=None,
            metadata={"frecuencia": "diaria"},
        )

    if not columnas:
        raise RuntimeError(f"BdE {recurso}: ninguna columna admitida encontrada")

    n_datos = _series_desde_filas(
        filas_datos, columnas, recurso, periodo_fn=_periodo_diario,
        reconoce_fila=_es_fila_dia_mes_anyo,
    )
    if not n_datos:
        raise RuntimeError(f"BdE {recurso}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


def parse_tipos_interes_diarios(payload: bytes, recurso: str, *, nombre: str) -> list[BdeSerie]:
    """BDE-D-000026: `ti_1_1`/`ti_1_3`/`ti_1_4`/`ti_1_7` de `ti.zip`.

    Solo columnas en `Porcentaje` (verificado en vivo el 2026-09-13: las cuatro
    ya son 100% Porcentaje, pero se filtra igual que en las mensuales por si la
    fuente mezcla algo en el futuro). `ti_1_2` (etiqueta de cabecera distinta) y
    `ti_1_5` (sin código de serie ni frecuencia) y `ti_1_6` (índices bursátiles,
    otro concepto) quedan fuera de alcance.
    """
    return _parse_serie_diaria(
        payload, recurso, nombre=nombre, admite_unidad=lambda u: u == "Porcentaje"
    )


def parse_tipos_cambio_diarios(payload: bytes, recurso: str, *, nombre: str) -> list[BdeSerie]:
    """BDE-D-000027: `tc_1_1` de `tc.zip` — tipos de cambio bilaterales del euro.

    Reutiliza `_es_cambio_euro`: mismo criterio que la versión mensual
    (`parse_tipo_cambio`/`cal_uex_sce001`). `tc_1_2`/`tc_1_3` (medias mensuales
    frente al dólar) son otra periodicidad y quedan fuera de alcance.
    """
    return _parse_serie_diaria(payload, recurso, nombre=nombre, admite_unidad=_es_cambio_euro)


# ── Tipos de referencia oficiales y tipos legales (BE 19.1, `be1901`) ────────
#
# Verificado en vivo el 2026-10-03: 37 columnas mensuales de TRES orígenes. Las
# cinco del Euríbor llevan `FUENTE = The European Money Market Institute (EMMI)`,
# cuyos términos prohíben la redistribución comercial sin licencia; las cinco del
# €STR son del BCE aunque la fila `FUENTE` venga vacía; y el resto —IRPH, IRS,
# MIBOR, deuda de 2 a 6 años, tipos legales— son del propio Banco de España.
# Además hay columnas de fechas del BOE y de volúmenes del IRPH, y DOS columnas
# duplicadas (`D_1T9H0000` y `D_1T9H0011` aparecen dos veces).
#
# Por eso se elige por CÓDIGO DE SERIE y no por posición ni por descripción: un
# código es estable y dice exactamente qué es. Cada concepto es un indicador
# propio (`be1901:<indicador>` en el catálogo); dentro de él, lo que distingue
# a las series hermanas (el plazo del IRS, el ámbito del IRPH) va en `metadata`,
# que es lo que la app ofrece como VARIANTE.

TIPOS_REFERENCIA: dict[str, list[tuple[str, dict[str, str]]]] = {
    "irph": [
        ("D_1T9H0000", {"Ámbito": "Conjunto de entidades de España"}),
        ("D_1T9H0010", {"Ámbito": "Conjunto de entidades de la UEM, de 1 a 5 años"}),
    ],
    "irs": [
        ("D_1T9VM001", {"Plazo": "1 año"}),
        ("D_1T9VM002", {"Plazo": "2 años"}),
        ("D_1T9VM003", {"Plazo": "3 años"}),
        ("D_1T9VM004", {"Plazo": "4 años"}),
        ("D_1T9H0011", {"Plazo": "5 años"}),
        ("D_1T9VM006", {"Plazo": "7 años"}),
        ("D_1T9VM007", {"Plazo": "10 años"}),
        ("D_1T9VM008", {"Plazo": "15 años"}),
        ("D_1T9VM009", {"Plazo": "20 años"}),
        ("D_1T9VM010", {"Plazo": "30 años"}),
    ],
    "mibor_1a": [("D_1E723706.EUR", {})],
    "rendimiento_deuda_2_6a": [("D_1T9H0004", {})],
    "interes_legal_dinero": [("D_1T9L0001", {})],
    "interes_demora_tributario": [("D_1T9L0008", {})],
    "interes_demora_comercial": [("D_1T9L0009", {})],
}


def parse_tipos_referencia(
    payload: bytes, tabla: str, *, indicador: str, nombre: str
) -> list[BdeSerie]:
    """`be1901`: las columnas de `TIPOS_REFERENCIA[indicador]`, ya a nivel nacional.

    Rechaza la tabla si una columna pedida falta, no está en porcentaje o declara
    una `FUENTE` ajena: cualquiera de las tres cosas significa que el BdE ha
    cambiado la tabla y que publicaríamos otro dato, o el de un tercero, sin
    enterarnos.
    """
    if indicador not in TIPOS_REFERENCIA:
        raise ValueError(f"BdE {tabla}: indicador {indicador!r} sin columnas en TIPOS_REFERENCIA")
    codigos, descripciones, unidades, _frecuencias, filas_datos = _leer_cabecera(payload, tabla)
    fuente = next(
        (f for f in filas_datos if f and f[0].strip().upper() == ETQ_FUENTE), []
    )
    posicion: dict[str, int] = {}
    for i, cod in enumerate(codigos):
        if i and cod.strip() and cod.strip() not in posicion:
            posicion[cod.strip()] = i  # la PRIMERA aparición: hay códigos duplicados

    columnas: dict[int, BdeSerie] = {}
    for cod, metadata in TIPOS_REFERENCIA[indicador]:
        i = posicion.get(cod)
        if i is None:
            raise RuntimeError(f"BdE {tabla}: falta la columna {cod} ({indicador})")
        if (unidades[i] if i < len(unidades) else "").strip() != "Porcentaje":
            raise RuntimeError(f"BdE {tabla}: la columna {cod} no está en Porcentaje")
        ajena = (fuente[i] if i < len(fuente) else "").strip()
        if ajena:
            raise RuntimeError(
                f"BdE {tabla}: la columna {cod} declara FUENTE {ajena!r}; no es del BdE"
            )
        columnas[i] = BdeSerie(
            cod=cod,
            nombre=f"{nombre} — {descripciones[i].strip()}",
            unidad="%",
            nivel="nacional",
            codigo_ine=None,
            metadata=dict(metadata),
        )

    n_datos = _series_desde_filas(filas_datos, columnas, tabla, periodo_fn=_periodo_mensual)
    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(columnas.values())


def parse_tabla(payload: bytes, tabla: str, *, nombre: str, unidad: str) -> list[BdeSerie]:
    """Convierte la tabla entera en una serie por columna de "Créditos. A AAPP y OSR".

    Cada columna trae su propio código de serie (fila `CÓDIGO DE LA SERIE`); la
    fila de datos se reconoce por frecuencia trimestral, no por posición: las
    filas `FUENTE`/`NOTAS` de cierre no tienen ese formato y se ignoran solas.
    """
    texto = payload.decode(ENCODING)
    filas = list(csv.reader(io.StringIO(texto)))
    if len(filas) < 6:
        raise RuntimeError(f"BdE {tabla}: fichero demasiado corto para ser una tabla real")

    codigos, descripciones = filas[0], filas[3]
    cabecera_ok = (
        codigos[0].strip().upper() == ETQ_CODIGO
        and descripciones[0].strip().upper() == ETQ_DESCRIPCION
    )
    if not cabecera_ok:
        raise RuntimeError(
            f"BdE {tabla}: cabecera inesperada (¿cambió el formato de la tabla?): "
            f"{codigos[0]!r} / {descripciones[0]!r}"
        )

    columnas_admitidas: dict[int, str] = {}  # índice de columna → región (o TOTAL_NACIONAL)
    for i, desc in enumerate(descripciones):
        if i == 0 or CONCEPTO not in desc:
            continue
        region = _region(desc)
        if region in AGREGADOS:
            continue
        columnas_admitidas[i] = region

    if not columnas_admitidas:
        raise RuntimeError(
            f"BdE {tabla}: ninguna columna de {CONCEPTO!r} encontrada "
            f"(¿cambió la descripción de la fuente?)"
        )

    series: dict[int, BdeSerie] = {
        i: BdeSerie(
            cod=codigos[i].strip(),
            nombre=f"{nombre} — {region}",
            unidad=unidad,
            nivel=NIVEL_SIN_RESOLVER,
            codigo_ine=region,
            metadata={},
        )
        for i, region in columnas_admitidas.items()
    }

    n_datos = 0
    for fila in filas[6:]:
        if not fila or fila[0].strip().upper() in {ETQ_FUENTE, "NOTAS"}:
            continue
        primera = fila[0].strip()
        if not primera or primera[:3].upper() not in _MESES:
            continue  # fila sin reconocer: no es una fila de datos
        anyo, periodo_codigo, periodo, fecha = _periodo(primera, tabla)
        for i, serie in series.items():
            if i >= len(fila):
                continue
            valor, tipo_dato = _valor(fila[i])
            serie.datos.append(
                BdeDato(
                    anyo=anyo, periodo_codigo=periodo_codigo, periodo=periodo,
                    valor=valor, tipo_dato=tipo_dato, fecha=fecha,
                )
            )
            n_datos += 1

    if not n_datos:
        raise RuntimeError(f"BdE {tabla}: la tabla no tiene ninguna fila de datos reconocible")
    return list(series.values())
