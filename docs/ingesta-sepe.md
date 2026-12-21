# Ingesta SEPE — paro registrado mensual por municipio

Fuente que llena el nivel `municipio`, que tenía geometría completa y **un solo
indicador** (`renta`, del Atlas del INE), y que estrena el **eje mensual** fuera de
`nacional` — hasta ahora lo único mensual del proyecto era el IPC nacional.

Alimenta `paro_registrado`, un código que ya existía, ya estaba clasificado como `suma`
en `INDICADOR_AGG` (`web/lib/core/indicadores.ts`) y tenía cero observaciones.

## Qué se carga

| Recurso (`serie_externa`) | Formato | Aporta |
|---|---|---|
| `csv:2006` … `csv:2026` | CSV cp1252, `;` | 2006-01 → 2026-06 |
| `xls:primer_semestre_2013` | XLS legacy (BIFF) | mayo y junio de 2013 |
| `xls:segundo_semestre_2013` | XLS legacy (BIFF) | julio–diciembre de 2013 |

Todo va a `paro_registrado`, unidad `personas`, periodicidad `mensual`, nivel
`municipio`, periodo canónico `2019-M10`.

Se publica **solo la columna TOTAL**. Los desgloses por sexo, edad y sector se dejan
fuera a propósito: un `metadata` no vacío activa el modelo de variantes de la capa web, y
publicarlos exige variantes coherentes, que es otro trabajo.

## Dónde están los datos (y las tres pistas falsas)

Verificado el 2026-08-19. Conviene dejarlo escrito para no volver a recorrerlo:

1. El `official_url` que traía el catálogo,
   `datos.gob.es/es/catalogo/ea0041513-paro-registrado-por-municipios`, responde **404**
   (y su API devolvía el dataset vacío). Corregido en `phase1_spain_sources.csv`.
2. El portal web del SEPE
   (`.../datos-estadisticos/municipios.html`) publica el fichero de universo completo
   `ESTADISTICA_MUNICIPIOS.xls` **solo hasta octubre de 2019**. Los meses posteriores son
   404 y no están en otra página: se dejó de publicar.
3. Lo que el SEPE sí actualiza son **dos tramos por tamaño de municipio**
   (`municipios-capitales`, >45.000 hab. y capitales; `municipios-20-45`, de 20.000 a
   45.000). Juntos son ~430 de 8.135 municipios: no sirven para una coropleta municipal.

La serie viva está en el **portal de datos abiertos de la sede electrónica**, que aparece
en la API de datos.gob.es al consultar **por organismo** (`publisher/EA0041513`) y no por
el id del dataset. Un fichero por año, de 2006 a 2026.

### Por qué eso simplifica la arquitectura

El plan original asumía ~250 ficheros **mensuales** contra un pipeline que captura **un
recurso por entrada de catálogo**, y obligaba a elegir entre generar el catálogo o romper
la invariante «una captura = un snapshot». Con ficheros anuales el problema desaparece:
23 filas escritas a mano, una por recurso, y **cero cambios en el pipeline**.

## Las tres trampas de parseo

Las tres fallan **en silencio**: no lanzan, publican un dato equivocado.

1. **El código de municipio pierde el cero inicial hasta 2018.** En 2006–2018 las
   provincias 01–09 llegan con 4 caracteres (`1001` = `01001`); desde 2019, con 5.
   `geo.municipio.codigo_ine` es de 5, así que sin rellenar se caen nueve provincias
   enteras y el síntoma es un mapa con huecos.
2. **`<5` es supresión estadística, no un número.** Desde 2022 la fuente censura los
   recuentos pequeños (1.444.836 celdas en todo el corpus). Se publica como **valor nulo
   con `tipo_dato='<5'`**. Un 0 diría que no hay parados; un 5 diría un número que la
   fuente no da. Cualquier otro token no numérico lanza a propósito.
3. **El XLS lo tipa todo como float** (`201307.0`, `4001.0`). Es artefacto de `xlrd`, y se
   limpia al transcribir.

Además, la cabecera HTTP miente: el CSV se sirve como `text/csv;charset=UTF-8` y ninguno
de los 21 años decodifica en UTF-8. Son **cp1252**.

## El blob del XLS es una transcripción, el del CSV son los bytes

Mismo caso que el `.xlsx` del Maddison: `pipeline.run_ingest` mete los primeros 500 bytes
del blob en `raw_snapshots.content_sample`, que es `text`, y un fichero BIFF empieza por
la cabecera OLE2, que lleva **NUL**, que Postgres no admite en `text`.

Así que el XLS se transcribe a un documento JSON estable byte a byte, con la URL, el
tamaño y el SHA-256 del `.xls` original dentro: el fichero sigue siendo verificable y el
snapshot sigue siendo idempotente. El CSV, que es texto, se archiva tal cual.

## Huecos de cobertura

- **Mayo–diciembre de 2013: hueco del CSV, tapado.** El CSV de 2013 solo trae enero–abril.
  Los dos XLS semestrales del mismo portal traen los 12 meses con el mismo esquema de 20
  columnas, y entran solo para eso. Es el pico histórico del paro español. El solape de
  enero–abril es inofensivo: la observación es idempotente por serie + periodo.
- **Diciembre de 2020: hueco de la fuente, NO se tapa.** No se publica en ningún formato.
- **Desde 2022, ~19 % de las observaciones no tienen valor** porque la fuente censura los
  recuentos menores que 5 (0 % entre 2006 y 2021). En la coropleta eso es uno de cada cinco
  municipios en blanco en los meses recientes. Como `paro_registrado` agrega por `suma`, el
  rollup a provincia y CCAA infravalora por esos municipios: la cota es de 4 personas por
  municipio censurado, ~0,3 % del total nacional.
- **17 municipios sin ubicación en `geo.municipio`.** Se marcan **no-mapeables**, no se
  filtran: son municipios españoles de verdad, así que el rastro en
  `staging.unmapped_raw_records` es el inventario de lo que le falta a la capa geográfica.
  Mezcla fusiones que el SEPE sigue reportando por separado (Cesuras y Oza dos Ríos;
  Cerdedo y Cotobade) con altas que la geometría no tiene (Usansolo, desde 2025).

## Una serie = un municipio

El recurso capturado es un **año**, pero la serie publicada es el **municipio**
(`cod` = código INE). Los 23 recursos van llenando las mismas ~8.100 series mensuales.

Si `cod` llevara el año, cada municipio quedaría troceado en 23 series inconexas y la
línea temporal se rompería cada 1 de enero.

## Cómo ejecutar

```bash
# 0) Migración (alta del dataset en el Gestor + política de dato)
docker compose run --rm migrate up

# 1) Cargar la fuente en raw.raw_sources (gate de licencia)
docker compose run --rm ingest python -m datamaps_ingest.cli catalog-load
docker compose run --rm ingest python -m datamaps_ingest.cli adapters-sync

# 2) Ingesta (los 23 recursos; ~200 MB de descarga)
docker compose run --rm ingest python -m datamaps_ingest.cli \
    series-ingest --source sepe_paro_municipios

# ... o un solo año
docker compose run --rm ingest python -m datamaps_ingest.cli \
    series-ingest --source sepe_paro_municipios --serie csv:2026
```

## Mantenimiento: el año en curso

El fichero del año en curso **se reescribe cada mes** con el mes nuevo. Actualizar es
reingerir su recurso (`--serie csv:2026`): el snapshot es idempotente por hash, así que si
no ha cambiado no se crea uno nuevo, y si ha cambiado se publica el mes que falta sin
tocar los anteriores.

Al cambiar de año hay que **añadir una fila** a `series_catalog.csv` (`csv:2027`). Es a
mano y a propósito: el catálogo es curado, no generado.
