# Ingesta Banco de España — crédito a AAPP y OSR (provincia, CCAA, nacional)

Fuente `bde_estadisticas`. Es la primera del catálogo que observa directamente los
**tres niveles territoriales españoles** (`nacional`, `ccaa`, `provincia`) para el mismo
indicador de una sola vez, sin rollup: las tablas del Banco de España publican ya el
total nacional junto al detalle regional.

## Qué se carga

| Recurso (`serie_externa`) | Tabla del Boletín Estadístico | Aporta |
|---|---|---|
| `be0428` | 4.28 — detalle por provincia | 52 provincias + `Total nacional` (nivel `nacional`) |
| `be0429` | 4.29 — detalle por CCAA | 17 CCAA + Ceuta + Melilla |

Todo va a `credito_aapp_osr_bde`, unidad publicada `euros` (fuente: miles de euros,
`factor_canonico=1000`), periodicidad `trimestral`, periodo canónico `2026-T1`.

Solo se leen las columnas cuya descripción contiene **"Créditos. A AAPP y OSR"**: cada
tabla trae también "Depósitos" y otros desgloses bajo el mismo código de tabla, y
mezclarlos publicaría conceptos distintos bajo un solo indicador.

`be0429` publica su propia columna `Total nacional`, pero se **filtra** (no se publica):
es la misma cifra que ya llega por `be0428`, y publicarla dos veces con `cod` distinto
duplicaría la observación sin ganar nada.

## Verificación en vivo (2026-09-10) y por qué el CSV, no el API JSON

El catálogo traía la licencia como «Terminos de uso estadisticas Banco de Espana con
atribucion» sin URL ni texto comprobado. Verificado antes de escribir código:

- **Endpoint.** El API JSON documentado
  (`https://app.bde.es/bierest/resources/srdatosapp/`) responde sin clave (probado con
  `favoritas?series=D_1NBAF472` → Euribor a un año), pero exige conocer de antemano el
  código interno de cada serie y **no publica un listado navegable**: catalogar 122
  series a mano (52 provincias + 19 CCAA + total, por tabla) habría sido adivinar
  códigos. La **descarga CSV masiva por tabla**
  (`https://www.bde.es/webbe/es/estadisticas/compartido/datos/csv/{tabla}.csv`, enlazada
  desde `.../estadisticas/recursos/descargas-completas.html`) sí funciona sin clave y
  trae de una vez todas las columnas de la tabla con su propio código de serie interno
  (`D_BFDE0001`…) — es la vía que usa `sources/bde.py`.
- **Licencia.** No es CC-BY con nombre: es la política de reutilización propia del Banco
  de España (`https://www.bde.es/wbe/es/estadisticas/recursos/terminos/terminos-de-uso.html`),
  reutilización libre con atribución obligatoria («Fuente: Sitio web del Banco de España
  (www.bde.es)», o con tratamiento propio «Fuente: Elaboración propia con datos
  extraídos del sitio web del Banco de España»). El texto verificado queda como
  evidencia citable en `raw.raw_license_evidence` (migración 060) — la primera fuente del
  proyecto que puebla esa tabla, que existe desde la migración 007 pero ningún
  adaptador la usaba todavía.

## Las dos trampas de nombres

Medidas contra `geo.provincia`/`geo.comunidad_autonoma` el 2026-09-10:

1. **Grafía distinta a la oficial del INE.** El BdE rotula `Álava`, `Alicante`,
   `Castelló`, `Guipúzkoa`, `La Coruña`, `Tenerife`, `València`, `Cataluña`, `País
   Vasco`, `Ceuta`, `Melilla`; `geo` usa el nombre oficial bilingüe (`Araba/Álava`,
   `Alacant/Alicante`, `Castelló/Castellón`, `Gipuzkoa`, `A Coruña`, `Santa Cruz de
   Tenerife`, `València/Valencia`, `Cataluña/Catalunya`, `País Vasco/Euskadi`, `Ciudad
   Autónoma de Ceuta`, `Ciudad Autónoma de Melilla`). `ALIAS_PROVINCIA`/`ALIAS_CCAA` en
   `sources/bde.py` traducen antes de comparar; sin ellos, 7 provincias y 4 CCAA reales
   se habrían ido a `no_mapeable`.
2. **Filas de agregado que no son una ubicación.** `Sin clasificar por provincia`, `Sin
   clasificar por CCAA`, `Total CCAA` y `Banca electrónica` son categorías legítimas de
   la tabla (la fuente reparte ahí lo que no puede atribuir a una región concreta), pero
   no una ubicación de `geo`. Van filtradas ya en `parse_tabla` (no llegan a producir
   una `Serie`), a diferencia de una región real sin geometría, que sería
   `no_mapeable`.

## Resultado medido (2026-09-10, `series-ingest --source bde_estadisticas`)

- `nacional`: 222 observaciones, 1970-T4 → 2026-T1.
- `ccaa`: 4.218 observaciones, 19 ubicaciones.
- `provincia`: 11.544 observaciones, 52 ubicaciones.
- 0 observaciones huérfanas (todo `codigo_ine` casa contra `geo.provincia`/
  `geo.comunidad_autonoma`).
- Contraste: el valor nacional de 2026-T1 (1.267.441.414.000 €) coincide con la columna
  `Total nacional` de `be0428` descargada en vivo (1.267.441.414 miles de euros).

## Ampliación (2026-09-10): deuda PDE, tipos de interés y balanza de pagos

Misma fuente (`bde_estadisticas`), mismo `source_id` y misma licencia — solo se añaden
recursos al catálogo (`series_catalog.csv`) y ramas en `BdeSource.fetch/parse/admitir`
(`indicadores.py`); no hace falta una fila nueva en `raw.raw_license_evidence`.

| Recurso (`serie_externa`) | Dataset BdE | Indicador(es) | Niveles |
|---|---|---|---|
| `cal_uap_adp003` | BDE-D-000033 (Deuda PDE) | `deuda_pde` (stock, miles de euros) | nacional, ccaa, municipio |
| `cal_uap_adp003_pib` | BDE-D-000033, misma captura | `deuda_pde_pib` (% del PIB) | nacional, ccaa |
| `cal_umb_inf007` | BDE-D-000007 (Tipos IFM) | `tipo_interes` | nacional |
| `cal_uex_sce003` | BDE-D-000037 (Balanza de pagos) | `saldo_exterior` | nacional |

`cal_uap_adp003` y `cal_uap_adp003_pib` son la MISMA descarga (el sufijo `_pib` solo
distingue la entrada de catálogo; `BdeSource.fetch` le quita el sufijo antes de pedir el
recurso, y el snapshot se reutiliza — mismo patrón que el DOI único del Maddison). Es un
CSV transpuesto de 733 columnas × 129 periodos trimestrales (MAR 1994 → MAR 2026),
verificado en vivo el 2026-09-10 con la MISMA estructura de 6 filas de metadatos que
`be0428`/`be0429` (`_leer_cabecera` en `sources/bde.py` factoriza esa parte común).

**Selección de columnas de `deuda_pde`/`deuda_pde_pib`** (`bde.parse_deuda_pde`), por el
segundo segmento de la descripción (`<familia>. <entidad>. …`):

- `AAPP`, `Estado`, `Administración Central`, `Administraciones de Seguridad Social` — sin
  desglose territorial propio: van a `nacional`. El headline de deuda pública es la serie
  `AAPP` sin sufijo de subentidad (`DTNPDE2010_P00000_PS_APU` / `..._P0000P_PS_APU`).
- `CCAA` con un nombre de región real en el tercer segmento → `ccaa` (17 regiones,
  `ALIAS_CCAA` traduce Cataluña/País Vasco al nombre oficial de `geo.comunidad_autonoma`,
  igual que en `parse_tabla`).
- `CCLL` con `Ayuntamiento de <ciudad>` y la ciudad es una de las 13 reales del fichero
  (Alicante, Barcelona, Bilbao, Córdoba, Las Palmas, Madrid, Málaga, Murcia, Palma [de
  Mallorca], Sevilla, Valladolid, València, Zaragoza) → `municipio`. `ALIAS_AYUNTAMIENTO`
  traduce Alicante→Alacant/Alicante, Las Palmas→Las Palmas de Gran Canaria y Palma de
  Mallorca→Palma contra `geo.municipio`.
- Todo lo demás — Diputaciones, Cabildos, Ayuntamientos agregados por tamaño/tipo, Ciudades
  Autónomas, Universidades, Organismos Autónomos, Empresas públicas, Administración
  General… — son agregados institucionales legítimos de la fuente pero no una ubicación de
  `geo`: se **filtran en el parser** (no llegan a `admitir`), igual que `AGREGADOS` en
  `parse_tabla`.

`cal_umb_inf007` y `cal_uex_sce003` no tienen desglose territorial: `parse_tipos_ifm` se
queda solo con las columnas en `Porcentaje` (96 de 185; las 89 en `Millones de euros` son
los saldos vivos que esos tipos remuneran, otro concepto) y `parse_balanza_pagos` con las
columnas en `Millones de euros` (77 de 79; se filtran 2 en `Miles de euros` para no mezclar
escala bajo el mismo `factor_canonico`). Ambas nacen con `nivel='nacional'` directamente en
el parser: `admitir` las publica sin tocar `geo`.

### Resultado medido (2026-09-10, tras `catalog-load` + `series-ingest --source bde_estadisticas`)

- `deuda_pde`: 450 series, 58.050 observaciones.
- `deuda_pde_pib`: 55 series, 7.095 observaciones.
- `tipo_interes`: 96 series, 27.168 observaciones (nacional).
- `saldo_exterior`: 77 series, 30.954 observaciones (nacional).
- Total de los cuatro: 123.267 observaciones — muy por encima del umbral de 80.000 con el
  que se definió el `verify` de la tarea.
- 0 observaciones huérfanas: todo `codigo_ine` de `ccaa`/`municipio` casa contra
  `geo.comunidad_autonoma`/`geo.municipio`.

### Lo que queda pendiente

Los otros 4 códigos previstos (`tipo_cambio`, `deuda_externa`,
`reservas_internacionales`, `competitividad`) están dados de alta en
`indicadores.indicador` (migración 061) pero **sin fuente ni serie todavía**: el recurso
CSV/API concreto de cada uno no se verificó en vivo en esta sesión. El `verify` de la tarea
no los necesita (el umbral de observaciones y el conjunto de niveles ya los cubren
`deuda_pde`/`deuda_pde_pib`/`tipo_interes`/`saldo_exterior`), pero siguen siendo trabajo
real pendiente si se quiere completar el alcance original de la tarea.

## Ampliación (2026-09-13): series DIARIAS y la periodicidad `D`

Añade al modelo una periodicidad que no existía: `periodo_codigo='D'`, `periodo`
ISO `'YYYY-MM-DD'` y `fecha` = la fecha real (no el primer día del periodo, como en
mensual/trimestral). Dos recursos, ambos ya nacionales sin desglose territorial:

| Dataset BdE | Publicación | Ficheros (`serie_externa`) | Indicador |
|---|---|---|---|
| BDE-D-000026 (Tipos de interés, datos diarios) | `ti.zip` | `ti_1_1`, `ti_1_3`, `ti_1_4`, `ti_1_7` | `tipo_interes` |
| BDE-D-000027 (Tipos de cambio, datos diarios) | `tc.zip` | `tc_1_1` | `tipo_cambio` |

**Descubrimiento en vivo:** la descarga CSV masiva por tabla
(`.../csv/{tabla}.csv`) que usan las series mensuales/trimestrales devuelve 302→404
para estos ficheros (`ti_1_3.csv`, etc.): las publicaciones diarias solo se sirven
como ZIP de la publicación completa (`.../zip/ti.zip`, `.../zip/tc.zip`), con un CSV
por fichero dentro (`ti_1_1.csv`…`ti_1_7.csv`, `catalogo_ti.csv`). `bde.fetch_serie_diaria`
descarga el ZIP y extrae el CSV pedido; lo que se guarda como snapshot es el CSV
extraído, no el ZIP crudo (un ZIP es binario y `_insert_snapshot` decodifica los
primeros 500 bytes como texto para `content_sample`, columna `text` — un ZIP puede
traer NUL bytes que Postgres rechaza ahí).

De los 7 ficheros de `ti.zip` solo 4 son tipos de interés en `Porcentaje` con la
cabecera estándar de 6 filas: `ti_1_2` (etiqueta `NOMBRE DE LA SERIE`, no `CÓDIGO
DE LA SERIE`), `ti_1_5` (le faltan las filas de número de serie y frecuencia) y
`ti_1_6` (índices bursátiles, otro concepto) quedan fuera de alcance. De `tc.zip`
solo `tc_1_1` es diaria/laborable (32 columnas `<divisa> por Euro`); `tc_1_2`/`tc_1_3`
son medias MENSUALES frente al dólar, otra periodicidad.

### El bug que motivó la tarea: `frecuencia` tiene que ir en `dimensiones`

`tipo_interes` y `tipo_cambio` YA existían en mensual (`cal_umb_inf007`,
`cal_uex_sce001`). Las series diarias se publican bajo los MISMOS indicadores —
mismo concepto, más granularidad — así que sin distinguir la frecuencia,
`indicadores.catalogo_variante` (migración 050) agruparía ambas periodicidades
en una sola fila por `(indicador, metadata, nivel)`, y su
`array_agg(periodo ORDER BY anyo, periodo)` compararía `'2024-12-31'` con
`'2024-M12'` como texto: para el mismo año, el día ordena ANTES que la etiqueta
mensual (`'1' < 'M'` en ASCII), así que el último elemento del array dejaría de
ser el periodo más reciente. `bde._parse_serie_diaria` fija
`dimensiones={'frecuencia': 'diaria'}` en cada serie diaria, lo que les da su
propia fila en el catálogo. Verificado en vivo tras la ingesta real:

```
 indicador    | metadata                 | nivel    | ultimo_periodo | n
 tipo_cambio  | {}                       | nacional | 2026-M08       | 572
 tipo_cambio  | {"frecuencia": "diaria"} | nacional | 2026-09-10     | 7113
 tipo_interes | {}                       | nacional | 2026-M07       | 283
 tipo_interes | {"frecuencia": "diaria"} | nacional | 2026-09-10     | 12290
```

Cuatro filas, no dos, y el `ultimo_periodo` de cada una es realmente el más
reciente de SU frecuencia.

### Resultado medido (2026-09-13, ingesta real vía `series-ingest --serie <recurso>`)

- `ti_1_1`: 4 series, 28.900 observaciones.
- `ti_1_3`: 16 series, 229.200 observaciones.
- `ti_1_4`: 5 series, 71.610 observaciones.
- `ti_1_7`: 16 series, 199.088 observaciones.
- `tc_1_1`: 33 series, 238.392 observaciones.
- Total: 767.190 observaciones con `periodo_codigo='D'`, 0 con `fecha IS NULL`.

### Latencia de `indicadores.refrescar_catalogo()` (proxy de `/api/indicadores`, mismo repo)

`/api/indicadores` vive en `datamaps-web` (fuera de este repo); lo medible aquí es
la reconstrucción del catálogo materializado que esa ruta lee (migración 050),
sobre la misma base de datos de dev:

- Antes de la ingesta diaria: 12,4 s (178 variantes, 3.239.539 observaciones totales).
- Después (+767.190 observaciones, +2 variantes por la nueva frecuencia): 15,8 s
  (180 variantes). El incremento (~28%) es proporcional al de observaciones
  totales (~24%): el `REFRESH ... CONCURRENTLY` recorre `observacion` entera, así
  que escala con su tamaño — el comportamiento ya documentado en la migración 050 —
  y no hay regresión estructural: el número de FILAS de `catalogo_variante` (lo
  que sirve `/api/indicadores`) solo creció en 2, exactamente las dos filas nuevas
  de `frecuencia=diaria`.
