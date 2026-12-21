# Ingesta Maddison Project Database (GGDC) — series históricas por país

Trae al esquema canónico `indicadores` el **PIB per cápita real** y la
**población** de 169 países **desde el año 1 d.C. hasta 2022**, reutilizando el
mismo pipeline, raw-lake y gate de licencia que la [ingesta INE](./ingesta-ine.md),
la [ingesta FMI](./ingesta-imf.md), la [del Banco Mundial](./ingesta-banco-mundial.md)
y la [de Eurostat](./ingesta-eurostat.md).

Es, con diferencia, **la serie más larga del catálogo**: hasta ahora lo más
antiguo era el Fiscal Policy Panel del FMI (1800) y casi todo lo demás empieza
entre 1950 y 1980. Usa la MISMA clave territorial que el FMI y el Banco Mundial
(ISO 3166-1 alpha-3 → `world.country.iso_a3`), así que entra sin tocar geometría
ni modelo territorial.

Y es la primera fuente que **no es una API de datos**: es un fichero Excel
publicado en un repositorio de datos con DOI.

## Qué se carga

3 series (migraciones `047_indicadores_maddison` y `048_serie_derivada`), anuales:

| Serie | Indicador (`indicadores.indicador`) | Unidad publicada | Agregación |
|---|---|---|---|
| `gdppc` (columna) | `pib_per_capita_ppa_2011` | US$ de 2011 (PPA) | media ponderada por `poblacion_historica` |
| `pop` (columna) | `poblacion` con `metodo=estimacion_historica` (antes `poblacion_historica`, migración 138) | personas (el fichero da **miles**) | suma |
| `gdp` (**derivada**) | `pib_real_2011` | M US$ de 2011 (PPA) | suma |

Medido en la BD de dev el 2026-08-19: **54.207 observaciones** (21.007 de PIB per
cápita, 17.542 de población y 15.658 del PIB derivado), 166 países admitidos, 3
filtrados, año 1 → 2022.

### La tercera serie es DERIVADA, y se dice

El MPD no publica PIB total, que es lo que casi todo el mundo quiere mirar en una serie
histórica. El producto de las otras dos columnas es **exacto** —no es una estimación
nuestra— porque el per cápita del MPD es ese total dividido por esa población: mismo
proveedor, mismos países, mismos años.

Lo que no se puede es publicarlo *como si lo observara el GGDC*. Por eso la migración 048
convierte el cálculo en una propiedad de la serie:

- `fuente_serie.calculo` = `observado` | `derivado`, y `fuente_serie.derivacion` (jsonb)
  con `operacion`, `operandos` (códigos de indicador), `formula` legible y `factor`.
- Un CHECK impide los dos estados sin sentido: derivada sin fórmula, u observada con una.
- `v_observacion` expone `serie_calculo` y `serie_derivacion`, así que la web lo ve por el
  mismo contrato único de siempre.
- En la app, el linaje tiene un caso propio, `derivado_en_origen`, distinto del `formula`
  del solver (que es de escenario y solo existe en esa sesión). La ficha enseña
  `= población histórica × PIB per cápita real` y **sigue citando la fuente y su licencia**:
  los operandos sí son suyos, la cuenta no.

Solo hay dato donde el fichero trae **las dos** columnas — por eso la serie derivada es más
corta que sus operandos (15.658 frente a 21.007 y 17.542). Rellenar el hueco interpolando
sería inventar PIB donde el proveedor calla.

Detalle de unidad: el producto sale en **miles de US$** (la población viene en miles) y el
`factor_canonico` del catálogo (0,001) lo lleva a millones, que es la escala en que se
publica — el precedente es `pib_eur` de Eurostat. El factor viaja en `derivacion` para que
la ficha pueda explicar por qué el número no es el producto crudo de los dos que se ven.

Esto **no es plomería para Maddison**: cualquier fuente puede publicar series derivadas a
partir de ahora. El parser solo tiene que colgar un `derivacion` de la serie; el pipeline lo
lee con `getattr` y las fuentes que no lo usen siguen publicando `observado`, que es lo que
eran todas hasta la 048.

### Las dos decisiones de modelado (y por qué no son las obvias)

**1. `pib_per_capita_ppa_2011` es un código NUEVO, no `pib_ppp_per_capita`.**
El del FMI son dólares internacionales **corrientes** (precios de cada año); el de
Maddison son dólares **constantes de 2011** con PPA de referencias múltiples.
Publicarlos bajo el mismo código mezclaría precios corrientes y constantes en la
misma serie: el dato de 1900 y el de 2022 dejarían de ser comparables, que es lo
único para lo que sirve este dato. Además chocarían de unidad, que es lo que
`pipeline.conflictos_de_unidad` existe para detectar.

**2. La población entra como una expresión propia de `poblacion`, no como la de defecto.**

> Hasta la migración 138 tenía código propio, `poblacion_historica` (hoy un alias).
> Lo que sigue explica por qué no puede ser la expresión por defecto: desde las
> dimensiones cada expresión tiene su propio eje de tiempo, así que basta con que
> la de Maddison sea distinta (`metodo=estimacion_historica`) y que
> `indicador.expresion_defecto` de `poblacion` exija que `metodo` falte.
Es el mismo concepto y la misma unidad canónica, así que la tentación es
reutilizar el código. No se hace por cómo funciona la aplicación:

- los periodos que ofrece el eje de tiempo de un indicador son la **unión** de los
  de todas sus fuentes (`getIndicadoresDisponibles`),
- pero el dato lo sirve **una sola** fuente, la que elija `preferencia_dato` (hoy
  el WEO a nivel país, 1980-2031).

Meter Maddison ahí convertiría el eje de «población» en 1 d.C. → 2031 para todo el
mundo, con el mapa vacío en el 97 % de esos años salvo que el usuario cambiara de
dataset a mano. Como expresión aparte, la serie larga está disponible y no degrada la
corta.

De regalo, esta serie es el peso **exacto** de `pib_per_capita_ppa_2011`
al agregar territorios (misma fuente, mismos países, mismos años):
Σ(pib_pc·pob)/Σpob. El peso por defecto, `poblacion`, no llega más atrás de 1960.

## Origen, licencia y gate

Fuente: **Maddison Project Database 2023**, GGDC (Universidad de Groninga),
publicada en Dataverse.nl con **DOI `10.34894/INZBF2`** y licencia **CC-BY 4.0**.
Cita: Bolt, J. y Van Zanden, J. L. (2024), «Maddison style estimates of the
evolution of the world economy: A new 2023 update», *Journal of Economic Surveys*.

La licencia viaja hasta la capa de explotación (`atribucion_requerida = true`). La
fuente queda en `ingestion_status='candidate'`: activarla es decisión operativa de
la sección de ingesta, no de una migración (mismo criterio que el WDI).

Una fuente **por edición**: `source_id = ggdc_mpd_2023`, `vintage = '2023'`. El
vintage es el nombre de la release, no un mes: el MPD se publica cada pocos años y
cada edición tiene su propio DOI.

## Lo que distingue a esta fuente: no es una API, es un fichero

Todo ello vive en `sources/maddison.py`; el pipeline no se entera.

1. **El recurso se localiza por DOI, no por URL fija.** La URL de descarga real
   (`/api/access/datafile/421302`) lleva un id interno de Dataverse, no un
   identificador del proveedor. `fetch` consulta primero los metadatos del dataset
   por su DOI y de ahí saca el id del fichero `mpd2023_web.xlsx`.

2. **La descarga se verifica contra el checksum publicado.** Dataverse declara
   tamaño y **SHA-1** de cada fichero, y ambos se comprueban antes de parsear. Una
   descarga truncada de un Excel no se delata sola —el ZIP se abre igual y la hoja
   trae menos países— y publicaría huecos indistinguibles de «este país no tiene
   dato». Es el mismo criterio que el del Banco Mundial cuando la API declara más
   filas de las que envía.

3. **El blob del raw lake es una transcripción de la hoja, no el .xlsx.** El
   pipeline guarda `resp.content` como snapshot y mete sus primeros 500 bytes en
   `raw_snapshots.content_sample`, que es una columna de **texto**; un .xlsx es un
   ZIP y sus primeros bytes llevan NUL, que Postgres no admite en `text`. Así que
   el blob es —como en el Banco Mundial— un documento propio: la hoja `Full data`
   transcrita a JSON **estable byte a byte**, con el DOI, el nombre del fichero, su
   tamaño y sus checksums SHA-1 (el del proveedor) y SHA-256 (el calculado) dentro.
   El .xlsx original sigue siendo recuperable y verificable desde ahí.

   La transcripción es **completa**: 131.144 filas, incluidas las ~108.000 sin
   ningún valor (la hoja es el producto cartesiano país × año). Sin ellas el blob
   bajaría de 8 MiB a 1,5 MiB, pero dejaría de ser copia fiel de lo publicado.

4. **Las dos series comparten captura.** El Excel trae `gdppc` y `pop` en la misma
   hoja, así que las dos entradas de catálogo descargan el mismo fichero y `parse`
   proyecta la columna que toca. Producen el mismo blob y, por tanto, el mismo
   snapshot: `_insert_snapshot` deduplica por `(document_id, snapshot_hash)` y la
   segunda entrada **reutiliza** la captura de la primera.

5. **Lector de .xlsx sin dependencias nuevas.** Un .xlsx es un ZIP de XML y solo
   interesa una hoja, así que se lee con `zipfile` + `ElementTree` en vez de añadir
   `openpyxl`. Un detalle no negociable: las celdas se indexan por su **referencia**
   (`E1234`), no por su posición en el XML, porque **Excel omite las celdas
   vacías** — sin eso, una fila sin `gdppc` publicaría la población como PIB per
   cápita. Hay test específico.

6. **Estados que ya no existen.** El MPD publica Checoslovaquia (`CSK`), la URSS
   (`SUN`) y Yugoslavia (`YUG`): entidades legítimas del proveedor que no tienen
   frontera en `world.country`. Se **filtran**, como los agregados del FMI — no son
   un fallo de mapeo que haya que investigar. 166 de los 169 códigos casan.

## Cómo ejecutar

```bash
# 0) Migraciones (los 2 códigos nuevos + alta del dataset en el Gestor)
docker compose --profile tools run --rm migrate up

# 1) Cargar la fuente en raw.raw_sources (gate de licencia)
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli catalog-load

# 2) Ingesta (las 3 series; --serie gdp para solo la derivada)
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli series-ingest --source ggdc_mpd_2023
```

Idempotente: repetir no duplica (snapshot por hash; observación por
`(serie, nivel, codigo_ine, periodo)`). La descarga son ~5 MB por serie.

No implementa `series-discover` (S0): el MPD no publica un catálogo legible por
máquina de sus variables. Son dos, y están en `catalogs/series_catalog.csv`.

## Referencia territorial y reparto

Maddison publica cada cifra con las fronteras **actuales** del país aunque sea del
año 1500: «ESP 1500 = 6,8 M» es la gente que vivía en lo que hoy es España. Esas
series se quedan como están (sin la dimensión `referencia`, que ausente significa
justo eso: fronteras actuales, migración 143).

Para el mapa histórico, `hist-reparto` las **reparte** a las polities que el mapa
pinta cada año (`hist.lindes_en`, la misma regla que la web) en proporción al área
de tierra exclusiva de cada una dentro de cada país actual (el solape entre un
imperio y sus partes va a la linde más pequeña). Resultado: dos series aparte,
`reparto.pop` y `reparto.gdp`, con las dimensiones del origen más
`referencia=epoca` y `calculo='repartido'`; cada valor lleva en
`indicadores.observacion_reparto` su cobertura (qué parte de la polity tiene país
con dato) y de qué países sale. El per cápita **no** se reparte (es intensivo):
es el cociente de las dos repartidas (`reparto.gdppc`, ver abajo). Qué se reparte lo dice
`catalogs/hist_reparto_series.csv`.

```bash
# Después de series-ingest --source ggdc_mpd_2023 y de cada hist-ohm-sync
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli hist-reparto --dataset ggdc_mpd [--dry-run]
```

`--sin-areas` reparte con las áreas ya medidas (rápido); `--rehacer-areas` las
vuelve a medir todas (si cambia CGAZ). Desde la cola: comando `hist-reparto`.

### Reparto por proxy y per cápita (migración 149)

Repartir por área supone que la gente (y la renta) se reparte por igual por la meseta
y por el valle del Ebro. Desde la 149 una fila del CSV puede declarar `metodo=proxy` y
una `proxy_serie`: el dato del país se prorratea en proporción a **otra serie** con
dato por destino. Los proxies se declaran en `catalogs/hist_reparto_proxies.csv`
(`clave, rotulo, source_id, indicador, dimensiones, nivel, paises, periodo, notes`):

- `nivel=destino`: la serie tiene dato por la polity misma (masa = valor × la parte de
  la polity que cae en el país).
- `nivel=provincia` (piezas): la serie tiene dato por provincia (`geo.provincia`); cada
  polity se lleva de cada provincia la fracción de área que pinta en ella (escalada
  por su exclusividad). Las piezas y sus áreas son caché por linde
  (`hist.reparto_pieza`, `hist.reparto_area_pieza`). Una provincia sin dato se rellena
  a la densidad media de las que sí lo tienen (si cubren menos de la mitad del país,
  ese país se queda por área).
- `periodo`: `cercano:N` (el año del dato o el más cercano a N años; empate, el
  anterior) o `fijo:AAAA`. Un solo año del proxy por (año, país).

**Regla del peso.** Por país: el bloque P = destinos con masa conocida reparte lo que
esos destinos suman por área (S_P) en proporción a su masa; los destinos sin proxy
conservan su peso de área (`hist.reparto_peso_de(<clave>)` hace el relleno), y el
resto del país sin agente sigue sin repartirse. Con menos de dos destinos en P no
cambia nada. Un proxy negativo deja el país por área con un aviso.

**El proxy del repo** es `pob_eurostat_prov_2014`: población de Eurostat de 2014 por
provincia, solo para ESP, para `reparto.pop` y `reparto.gdp`. Es un anacronismo
declarado (la ficha dice «≈ repartido por población de 2014 (Eurostat)»), mejor que la
densidad uniforme; repartir el PIB con el PIB regional de hoy sería peor. Con el mismo
proxy en los dos, el per cápita queda uniforme dentro de cada país actual (el
supuesto del propio Maddison). Eurostat no da 07, 35 ni 38 (sus NUTS 3 son islas):
se rellenan a densidad media, y consta en la procedencia: `hist.reparto_peso.detalles`
(`piezas_rellenadas` del destino, `piezas_rellenadas_bloque`, `relleno=densidad_media`),
cada origen de `observacion_reparto.origenes` que dependa de ellas
(`piezas_rellenadas`, `relleno`) y `observacion_reparto.proxy.imputacion`
(`{"metodo": "densidad_media", "piezas": [...]}`), también en el per cápita.

**Per cápita (fase 2).** `reparto.gdppc` es `metodo=cociente`, `cociente=reparto.gdp/
reparto.pop`, `factor=1000000`: factor × Σ PIB·w_pib / Σ pob·w_pob sobre los países
con los dos datos. Cada ejecución comprueba que factor × PIB / pob de cada país
reproduce el per cápita de Maddison (error relativo < 1e-6); si no, la serie no se
escribe. Los demás intensivos no se reparten ni se derivan: el servidor sigue
sirviendo fronteras actuales y lo declara en `resolucion.referencia`.

**Procedencia y licencia.** `observacion_reparto.metodo` es `proxy`, `area` o `mixto`
según los orígenes; `observacion_reparto.proxy` = `{clave, rotulo, periodo,
source_id}` (NULL sin proxy); cada origen lleva `metodo`, y si es proxy `bloque` y
`anio_proxy`. La serie repartida escribe sus flags 078 combinando origen y proxy (Y de
permisos, O de copyleft, lo que no consta cierra): un proxy copyleft la marca copyleft,
y uno sin `derivable=true` no se usa (aviso, reparto por área). `series-validate`
valida los dos CSV.

```bash
# Todo (por defecto): áreas, pesos por área, piezas, pesos proxy y series
python -m datamaps_ingest.cli hist-reparto --dataset ggdc_mpd [--dry-run]
# Solo los pesos proxy y las series que los usan (parte de los de área ya escritos)
python -m datamaps_ingest.cli hist-reparto --metodo proxy [--dry-run]
```

`--metodo area` no recalcula los pesos proxy (deja un aviso): lánzalo seguido de
`--metodo proxy`. La primera ejecución tras la 149 reescribe todas las procedencias
(los orígenes ganan `metodo`) y cambia los valores de `reparto.pop`/`reparto.gdp` en
las polities de ESP. Numeración: la 148 es la del rol `app_web` y la **150 queda libre**.

## Efecto colateral en la app: los años de menos de cuatro cifras

`indicadores.observacion.periodo` es **texto**. Con todo lo anterior en el catálogo
—series que empiezan en 1960— ordenarlo alfabéticamente coincidía con ordenarlo
cronológicamente. Con Maddison deja de coincidir: `'1' < '10' < '100' < '1000' <
… < '999'`, así que el «último periodo» de la serie pasaba a ser el **año 999**.

La app ordenaba por la etiqueta en dos sitios, y los dos se arreglaron ordenando
por la columna `anyo`, que ya existía (repo de la app, `web/lib/queries.ts`):

- `getIndicadoresDisponibles` → el array `periodos` que consume el eje de tiempo y
  el Gestor de datos (que toma el último elemento como el más reciente).
- `periodoDefecto` → el periodo que se pinta cuando el usuario no elige año.

## Añadir la edición siguiente

Cuando salga el MPD 2026: fila nueva en `phase1_spain_sources.csv` con
`source_id = ggdc_mpd_2026`, su `MaddisonSource("ggdc_mpd_2026", doi="doi:…")` en
`indicadores.py`, las filas del nuevo `source_id` en `series_catalog.csv` y una
migración que dé de alta la `dataset_version` nueva marcando la anterior como
`historico` (el índice único parcial `ux_dataset_version_vigente` impide que haya
dos vigentes a la vez). Si el fichero cambia de nombre o de columnas, el parser
falla ruidosamente en la comprobación de cabecera: es deliberado.
