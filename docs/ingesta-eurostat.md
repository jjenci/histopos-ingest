# Ingesta Eurostat — datos regionales por NUTS (CCAA y provincia)

Trae al esquema canónico `indicadores` la **estadística regional europea** por
región NUTS, reutilizando el mismo pipeline, raw-lake y gate de licencia que la
[ingesta INE](./ingesta-ine.md), la [ingesta FMI](./ingesta-imf.md) y la
[ingesta Banco Mundial](./ingesta-banco-mundial.md).

Es la fuente que **llena los niveles intermedios del mapa de España**. Antes de
esto, medido en la BD de dev el 2026-08-13:

| Nivel | Lo único que había | Observaciones |
|---|---|---|
| `ccaa` | `epa_tasa_paro`, solo 2023 | 1.596 |
| `provincia` | `poblacion`, 1996–2021 | 3.900 |

Era el hueco más grande del proyecto: geometría a cuatro niveles y casi nada que
pintar en dos de ellos. Después de esta ingesta, `ccaa` pasa a 4.407 observaciones
y 7 indicadores, y `provincia` a 6.840 y 3 indicadores. De paso resuelve la
limitación anotada de que **el PIB regional no está en la API del INE**.

## Qué se carga

6 series (migración `045_indicadores_eurostat`), anuales, **5.751 observaciones**:

| Dataset | Filtros | Nivel(es) | Indicador | Unidad | Cobertura |
|---|---|---|---|---|---|
| `nama_10r_3gdp` | `unit=MIO_EUR` | ccaa + provincia | `pib_eur` | M€ | 2000–2024 |
| `nama_10r_3gdp` | `unit=EUR_HAB` | ccaa + provincia | `pib_per_capita_eur` | € | 2000–2024 |
| `demo_r_pjangrp3` | `sex=T&age=TOTAL` | ccaa + provincia | `poblacion` *(ya existía)* | personas | 2014–2025 |
| `demo_r_mlifexp` | `sex=T&age=Y_LT1` | ccaa | `esperanza_vida` *(ya existía)* | años | 1990–2024 |
| `lfst_r_lfu3rt` | `sex=T&age=Y15-74&isced11=TOTAL&unit=PC` | ccaa | `tasa_paro_oit` *(ya existía)* | % pobl. activa | 1999–2025 |
| `nama_10r_2hhinc` | `unit=EUR_HAB&direct=BAL&na_item=B6N` | ccaa | `renta_disponible_hogares` | €/hab | 2000–2023 |

**Solo 3 códigos son nuevos.** Los otros tres entran por un código que ya existía,
a un nivel distinto del que ya tenía: que un mismo indicador lo sirvan dos fuentes
en dos niveles es el modelo funcionando, no un choque — `preferencia_dato` es por
`(indicador, nivel)`.

La regla de agregación de cada código está en `INDICADOR_AGG`
(`web/lib/core/indicadores.ts` de la app). **Los que no aparezcan ahí no solo se
suman por defecto: tampoco se autocompletan** (`esAutocompletable` exige regla
explícita), así que un código sin clasificar devuelve el rollup vacío en silencio.

## Origen, licencia y gate

Fuente: **API de diseminación de Eurostat** —
`https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data` — pública,
**sin API key**, HTTP 200 con el UA identificable de `net.PoliteSession`. Formato
**JSON-stat 2.0**. Licencia: **reutilización con atribución a la Comisión Europea**
(Decisión 2011/833/UE), que viaja hasta la capa de explotación
(`atribucion_requerida=true`).

### Una sola fuente, sin vintage: `eurostat_dissemination`

Aquí **no** aplica la regla "una fuente por vintage" del FMI y del WDI. Eurostat no
publica ediciones: cada dataset tiene su propio `updated` (entre los seis que se
ingieren hay cinco fechas distintas, de 2026-02-10 a 2026-07-10), así que un
`source_id` por dataset y vintage darían decenas de fuentes caducando cada pocos
meses. Es un **flujo continuo**, como la API del INE, y la migración 043 ya
contempla ese caso: sin sufijo `_YYYY_MM`, el vintage es `'continuo'`.

La trazabilidad por dataset no se pierde: el `updated` viaja **dentro del
snapshot**, junto a los datos que describe.

## Las dos diferencias reales con el Banco Mundial

### 1. `value` es un objeto DISPERSO indexado por posición aplanada

No hay `geo` ni `time` dentro del dato: **la coordenada hay que reconstruirla**.

```json
{"id":   ["freq","unit","geo","time"],
 "size": [1, 1, 1814, 25],
 "dimension": {"geo": {"category": {"index": {"ES511": 740, …}}}, …},
 "value":  {"18525": 191251.4, …},
 "status": {"18525": "p", …}}
```

El índice es **row-major** sobre `size`, en el orden que declara `id`:

```python
idx = ((p_freq * s_unit + p_unit) * s_geo + p_geo) * s_time + p_time
```

Verificado: con esa fórmula `ES511`/`2022` cae en la celda que vale **191.251,4**
(Barcelona, M€).

Dos detalles que no conviene dar por supuestos:

- **La posición de `geo` cambia entre datasets.** Es la 3ª en `nama_10r_3gdp` y la
  6ª en `lfst_r_lfu3rt` (que tiene 7 dimensiones). El decodificador lee el orden de
  `id`; dar por buena una posición fija lee la dimensión equivocada.
- **`decodificar` recorre las claves presentes**, no el producto cartesiano de
  `size`. La matriz es dispersa y el producto cartesiano crece con el número de
  dimensiones aunque el dataset traiga cuatro datos.

Aquí es donde se esconden los errores de esta fuente: **un off-by-one da datos de
otra región sin que nada falle**. Por eso el decodificador va en `sources/eurostat.py`
(puro, sin BD) y con test propio anclado a valores verificados a mano.

#### `status`: banderas y celdas suprimidas

`status` va indexado igual que `value` y trae las banderas de la fuente —medidas:
`p` provisional, `b` ruptura de serie, `e` estimado, `d` definición distinta,
`u` poco fiable, `|C` confidencial—. Van a `tipo_dato`, que es justo para lo que
existe ese campo.

Hay celdas que aparecen **solo en `status`, sin valor**: 8 en `nama_10r_3gdp`
(`|C`) y 149 en `lfst_r_lfu3rt` (`u`). Se publican con `valor = NULL` y su bandera:
perder esa marca confundiría *"la fuente lo suprimió"* con *"nunca existió"*. Las
celdas simplemente **ausentes** no se emiten — un cero sería una cifra inventada.

### 2. Las dimensiones se filtran EN LA URL, no en memoria

`demo_r_pjangrp3` **sin filtrar devuelve 24,4 MB** (todos los sexos × todos los
grupos de edad); con `sex=T&age=TOTAL` son **453 KB**. Descargar 24 MB para tirar
el 98 % maltrata a la fuente y engorda el raw lake sin motivo.

Por eso los filtros viajan **dentro del `serie_externa`**, con el formato
`{DATASET}:{dim}={valor}:{dim}={valor}`:

```
nama_10r_3gdp:unit=MIO_EUR
lfst_r_lfu3rt:age=Y15-74:isced11=TOTAL:sex=T:unit=PC
```

No es cosmética: el mismo dataset con dos filtros de unidad son **dos recursos
distintos**, con su propio blob, su propio snapshot y su propio indicador. Si
compartieran `serie_externa` colisionarían en `(source_id, serie_externa)`, que es
la clave de `indicadores.fuente_serie`.

El corolario es un **invariante que se comprueba, no que se supone**: tras filtrar,
toda dimensión que no sea `geo` ni `time` debe tener tamaño 1. Si no lo tiene,
`decodificar` **lanza** antes de producir un solo dato. Sin esa guarda, olvidar
`&sex=T` publicaría hombres, mujeres y total mezclados en la misma serie — números
que salen, pero de otra cosa.

A diferencia del Banco Mundial, esta API **no pagina**: un dataset se captura
entero (todas las `geo`, todos los años) en una sola petición.

## El mapeo NUTS ↔ INE

No existía ningún mapeo NUTS en el proyecto: **es el grueso del trabajo**. Vive en
la BD (`geo.nuts_region`, sembrada por la migración 045) y no en un diccionario de
Python, porque es **identidad territorial, no configuración de ingesta** — el
equivalente exacto de `world.country.iso_a3`, que es lo que `preparar_ctx` ya carga
de BD en el FMI y en el WDI.

```sql
geo.nuts_region(nuts_code PK, nivel, codigo_ine)
```

Muchos-a-uno a propósito: hoy todo es 1:1, pero el día que se resuelvan las islas
no habrá que cambiar de estructura.

| Salto | Resultado |
|---|---|
| `ccaa` ← NUTS 2 | **19 de 19**, limpio y 1:1 (Ceuta `ES63` y Melilla `ES64` incluidas) |
| `provincia` ← NUTS 3 | **49 de 52** |

`geo.comunidad_autonoma` tiene una fila 20 ("Gibraltar. Territorio no asociado a
ninguna autonomía") que no tiene NUTS y por eso no aparece.

### Las 3 provincias que se quedan fuera, y por qué

Eurostat desagrega **dos** archipiélagos en islas en vez de en provincias:

- **Baleares** → `ES531` Eivissa y Formentera, `ES532` Mallorca, `ES533` Menorca
- **Canarias** → `ES703` El Hierro, `ES704` Fuerteventura, `ES705` Gran Canaria,
  `ES706` La Gomera, `ES707` La Palma, `ES708` Lanzarote, `ES709` Tenerife

(59 NUTS 3 − 3 − 7 = 49.) Las provincias sin correspondencia directa son
**07 Illes Balears, 35 Las Palmas y 38 Santa Cruz de Tenerife**.

**No se suman las islas en la ingesta.** El proyecto separa explícitamente el dato
*observado* del *reconstruido* (`web/lib/core/procedencia.ts`), y esa marca la
calcula la capa de consulta al agregar de abajo a arriba. Un valor sumado durante
la ingesta entraría en `observacion` **indistinguible de un dato de la fuente**:
sería un número reconstruido disfrazado de observado, justo lo que el eje de
procedencia existe para impedir. Además solo funcionaría con las magnitudes
extensivas (PIB en M€, población); el PIB per cápita habría que derivarlo, y ahí ya
se estaría inventando.

Conviene saber que **esas dos comunidades sí tienen dato a nivel `ccaa`**: Eurostat
publica `ES53` (Illes Balears) y `ES70` (Canarias) como NUTS 2. El hueco es solo
provincial.

La salida limpia, si algún día se quieren esas 3 provincias, es dar de alta las
islas como ubicaciones propias y dejar que el rollup existente las agregue
marcándolas como reconstruidas. Eso es tocar `geo`, y queda fuera de esta ingesta.

### Un dataset sirve los dos niveles a la vez

`nama_10r_3gdp` y `demo_r_pjangrp3` traen NUTS 1, 2 y 3 en la **misma** respuesta:
una captura, 19 CCAA y 49 provincias. El nivel sale del mapeo, no de la URL, así
que no se pide el mismo dataset dos veces. Los otros tres datasets son NUTS 2 y
solo dan `ccaa`.

Todo lo que no esté en el mapeo se **filtra** (no `no_mapeable`): los ~2.080
códigos de otros países, los NUTS 1, los agregados (`EU27_2020`), los `Extra-Regio`
(`ESZZ`/`ESZZZ`) y las islas. Son entidades válidas del proveedor que no son
ubicaciones de nuestro modelo — exactamente el caso de los agregados del FMI.

## Tres decisiones de taxonomía

### `pib_eur` y `pib_per_capita_eur` NO reutilizan `pib` / `pib_per_capita`

Es la decisión menos obvia. `pib` lo publica el WEO a nivel `pais` en **miles de
millones de US$**; Eurostat lo da en **millones de euros**. Se podría pensar que no
chocan porque `preferencia_dato` es por `(indicador, nivel)` y cada uno mandaría en
el suyo, pero **eso no basta**:

- La aplicación etiqueta la unidad con **`indicador.unidad_defecto`, que es UNA por
  código** (`getIndicadoresDisponibles`, `web/lib/queries.ts`). Un valor en M€
  publicado bajo `pib` saldría en el mapa rotulado *"miles de millones US$"*: no un
  dato dudoso, un dato **mal etiquetado**, y sin forma de notarlo.
- El catálogo de ingesta **prohíbe** que un indicador tenga dos unidades publicadas
  (`pipeline.conflictos_de_unidad`, con test de regresión en `test_pib_indice.py`).
  Es el invariante que dejó la migración 035 al separar `pib_indice`.

Convertir euros a dólares exigiría un tipo de cambio por año, que es inventar un
dato que la fuente no da. Así que van como códigos propios — que es además lo
honesto: son PIB en euros, y el nombre lo dice.

> **Aviso para el futuro**: `PESO_PIB` (el peso de las magnitudes en % del PIB) es
> `"pib"`, que solo existe a nivel `pais`. Un indicador en % del PIB a nivel ccaa o
> provincia tendría que pesarse por `pib_eur`.

### La tasa de paro reutiliza `tasa_paro_oit`, y NO `epa_tasa_paro`

El dato de Eurostat sale de la EPA (LFS), así que la tentación es reutilizar
`epa_tasa_paro`. **No cuadra**: aquella es trimestral (`2023-T1`…`T4`), de 16 años
en adelante, y viene con variantes por sexo y grupo de edad; esta es media anual de
15 a 74 años. Los números tampoco coinciden (2023: Cataluña 9,07 en la EPA
trimestral promediada frente a 9,3; Andalucía 18,16 frente a 18,3), y la propia
fuente marca **todas** esas celdas con `d` = definición distinta.

Lo que sí cuadra —y es el hallazgo que fija la decisión— es **`tasa_paro_oit`**, el
código que la 044 creó para el WDI. Contrastando el valor de Eurostat para `geo=ES`
con el que ya había en la BD para España:

| Año | Eurostat `lfst_r_lfu3rt` | WDI `tasa_paro_oit` |
|---|---|---|
| 2020 | 15,5 | 15,532 |
| 2021 | 14,9 | 14,914 |
| 2022 | 13,0 | 13,033 |
| 2023 | 12,2 | 12,179 |
| 2024 | 11,4 | 11,400 |

Es el mismo concepto (parados sobre población activa, definición OIT, anual), la
misma unidad y la misma periodicidad: la estimación de la OIT para España **es** la
cifra de la LFS redondeada. Publicarlo como código nuevo habría duplicado un
indicador y roto la coherencia entre `ccaa` y `pais`.

### La renta va como código propio: `renta_disponible_hogares`

`renta` ya existe (unidad €, del Atlas de Renta del INE, nivel `municipio`) y es
renta neta media por persona a partir de **microdatos fiscales**. Lo de Eurostat es
la **renta disponible neta de los hogares** de las **cuentas regionales** (SEC 2010,
`B6N`, `direct=BAL`) por habitante. Parecido no es igual, y los números lo enseñan:
para 2023, **18.300 €/hab** en Eurostat frente a **14.495 €** de media municipal en
el Atlas (17.258 € en su variante bruta). Además `renta` lleva variantes en
`metadata` y las series de Eurostat van con metadata vacío.

## Cómo ejecutar

```bash
# 0) Migraciones (mapeo NUTS + códigos nuevos + alta del dataset)
docker compose --profile tools run --rm migrate up

# 1) Cargar la fuente en raw.raw_sources (gate de licencia)
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli catalog-load

# 2) Ingesta (las 6 series, o filtra con --serie/--indicador)
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli series-ingest --source eurostat_dissemination
```

Idempotente: repetir no duplica (snapshot por hash; observación por
`(serie, nivel, codigo_ine, periodo)`). Medido en la BD de dev: **5.751
observaciones**, 6 snapshots, 0 huérfanas, 0 no-mapeables.

## Verificación

Lo que se comprobó antes de persistir nada, y conviene repetir al añadir series:

1. **Valores de referencia**, verificados a mano en la web de Eurostat: Barcelona
   2022 = 191.251,4 M€ y 33.300 €/hab; Madrid = 267.171,6; Sevilla = 45.485,7;
   población de Barcelona 2025 = 5.959.941; Cataluña 2024 esperanza de vida = 84,3;
   paro 2025 = 8,4; renta 2023 = 19.900. **8 de 8 exactos.**
2. **Recuentos por nivel**: 19 CCAA y 49 provincias en cada dataset que las trae,
   0 no-mapeables y **0 observaciones huérfanas** (ningún `codigo_ine` que no exista
   en `geo.comunidad_autonoma` / `geo.provincia`).
3. **Contraste cruzado con el INE**, que es la mejor red de seguridad de esta
   ingesta: la población provincial del INE llega a 2021 y la de Eurostat empieza en
   2014, así que se solapan 8 años. **392 pares (provincia, año) comparados:
   desviación máxima 1,56 %, media 0,34 %, ninguno por encima del 5 %.** Un error de
   mapeo o de unidad daría diferencias del 50 % al 500 %, no del 1 %.

## Añadir otra serie

1. Fila en `catalogs/series_catalog.csv` con el `serie_externa` completo
   (`DATASET:dim=valor:…`) — **con todos los filtros de dimensión**, o la captura
   traerá variantes mezcladas y la ingesta fallará con "dimensiones sin filtrar".
2. Si el indicador es nuevo: código en una migración, **y su fila en
   `INDICADOR_AGG`** (sin ella no se agrega bien ni se autocompleta).
3. Si el indicador ya existe, comprueba que **la unidad publicada coincide** con la
   suya (`series-validate` lo dice) y fija `preferencia_dato` por nivel.
