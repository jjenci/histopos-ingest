# Fuentes de datos

Histopos admite **cualquier fuente que publique datos ligados a una ubicación y a un
tiempo**. Da igual el dominio (demografía, economía, elecciones…): lo que la fuente aporta
son series que acaban como `indicador × ubicación × periodo × serie(fuente + licencia)`, o
bien geometrías para el eje ubicación.

Este documento recoge las fuentes concretas que usamos y por qué se consumen así.

## Dos catálogos

| Catálogo | Fichero | Qué describe | Destino |
|---|---|---|---|
| **Fuentes** | `ingest/catalogs/phase1_spain_sources.csv` | quién publica, con qué licencia y por qué método de acceso | `raw.raw_sources` |
| **Series** | `ingest/catalogs/series_catalog.csv` | qué series concretas se ingieren de cada fuente y a qué indicador se mapean | `indicadores.fuente_serie` |

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli catalog-validate
docker compose run --rm ingest python -m datamaps_ingest.cli catalog-load
docker compose run --rm ingest python -m datamaps_ingest.cli series-validate
docker compose run --rm ingest python -m datamaps_ingest.cli series-catalog
```

Columnas del catálogo de fuentes:

`source_id,name,entity_scope,data_scope,territorial_level,provider,official_url,access_method,license,attribution_required,update_frequency,raw_format,priority,notes,descarte_motivo,redistribuible,derivable,comercial,copyleft,licencia_clasificacion`

Las fuentes nuevas entran como candidatas. Antes de activar conectores debe
existir licencia/condición de reutilización trazable en `raw.raw_sources` y,
cuando proceda, evidencia en `raw.raw_license_evidence`.

### Los cuatro flags de licencia (migración 078)

`license` es texto libre y se muestra verbatim; con él nadie puede *decidir*. Desde la
078 cada fuente lleva además cuatro ejes **tri-estado** (`true` / `false` / vacío =
«no consta»), y el CSV es su dueño:

| Columna | Pregunta que responde | Quién la obedece |
|---|---|---|
| `redistribuible` | ¿se puede republicar el dato tal cual? | `read_source_license` **aborta la ingesta** si es `false` |
| `derivable` | ¿se pueden hacer obras derivadas (agregar, fusionar, fórmulas, rollup)? | la app: rollup en SQL y núcleo puro (`agregar()`, fusión, `resolver()`) |
| `comercial` | ¿se puede usar con fines comerciales? | la app cuando monetiza (`DATAMAPS_MONETIZA=1`): HTTP 451 sin caer a otra fuente |
| `copyleft` | ¿las derivadas deben llevar la misma licencia (CC BY-SA, ODbL)? | se **marca** en ficha, créditos y export; no se aísla el cálculo |

Reglas, las mismas que los `CHECK` de la BD y que `catalog-validate`:

- Los cuatro van juntos: o están todos o ninguno. Vacío significa `NULL`, y **`NULL` cierra
  la puerta al servir** (la app pregunta `IS TRUE`, nunca `<> false`). Un `catalog-load`
  con la celda vacía **borra** la clasificación anterior.
- `licencia_clasificacion` dice de dónde salen: `evidencia` (texto literal en
  `raw.raw_license_evidence`; `catalog-load` enlaza la última fila de la fuente en
  `licencia_evidencia_id`), `inferida` (escalera `raw.inferir_flags_licencia(license)`)
  o `manual`. La app llama «por confirmar» a todo lo que no sea `evidencia`.
- `active ⇒ clasificada`: una fuente sin flags puede ingerirse pero `sources-reconcile`
  no la promueve y la app no la sirve.
- `copyleft=true` con `derivable=false` es incoherente y se rechaza.
- Las excepciones **por serie** (el BdE republica datos de terceros; las `MS.MIL.*` del WDI
  son de SIPRI) van en las cuatro columnas homónimas de `indicadores.fuente_serie`
  (`NULL` = hereda); el valor efectivo es `COALESCE(fs.x, rs.x)` en `v_observacion`.
- `raw.license_class_de(...)` proyecta los cuatro flags al vocabulario `license_class` de
  `world.dataset_unit` (054) para que las dos puertas hablen igual; no es un almacén.

## Series de indicadores

Todas las series entran por el **mismo camino** (`series-discover` → propuesta de mapeo →
`series-ingest --source …`), con `net.PoliteSession` delante: rate-limit, backoff
exponencial con jitter, respeto a `Retry-After` y User-Agent identificable.

### INE — `ine_datos_abiertos`

**Fuente:** [INE, API de datos abiertos](https://www.ine.es/dyngs/DataLab/manual.html?cid=45).
Licencia de datos abiertos con atribución.

Se usan `DATOS_TABLA` (una llamada trae muchas series, así se hacen poquísimas peticiones)
y `DATOS_SERIE`. La detección territorial (nacional / CCAA / provincia / municipio) se
resuelve desde la MetaData de cada serie; las series sin territorio reconocible van a
`staging.unmapped_raw_records` en vez de perderse.

Cubre población, renta de los hogares (Atlas de Distribución de Renta, único dato económico
oficial a nivel municipio — no existe PIB municipal en España), IPC y paro EPA. Detalle en
[`ingesta-ine.md`](./ingesta-ine.md).

### FMI — `imf_weo_2026_04`, `imf_fm_2026_04`, `imf_gdd_2025_09`

**Fuente:** [IMF DataMapper API](https://www.imf.org/external/datamapper/api/help), sin API
key. Una fuente **por vintage** de la publicación (WEO abril 2026, Fiscal Monitor abril
2026, Global Debt Database septiembre 2025), para que una revisión posterior no reescriba
la historia.

Cubre PIB (nominal, PPA, per cápita, índice de volumen), población, deuda pública y privada
por sectores, ingresos y gasto públicos y saldos fiscales, **a nivel país** (`codigo_ine` =
ISO alpha-3, que casa con `world.country.iso_a3`). Detalle en
[`ingesta-imf.md`](./ingesta-imf.md).

> Nota operativa: el FMI devuelve 403 al User-Agent por defecto; el de `PoliteSession` pasa
> sin problema. No hace falta proxy.

### Eurostat — `eurostat_dissemination`

**Fuente:** [API de diseminación de Eurostat](https://ec.europa.eu/eurostat/web/main/data/database),
sin API key, formato JSON-stat 2.0. Licencia: reutilización con atribución a la Comisión
Europea (Decisión 2011/833/UE).

Es la fuente que **llena los niveles intermedios**: PIB y PIB per cápita en euros, población,
esperanza de vida, tasa de paro y renta disponible de los hogares, por **CCAA y provincia**.
Es la única fuente de PIB regional que tenemos (ver límites, abajo).

A diferencia del resto, **la clave territorial hay que traducirla**: el proveedor habla NUTS
y el modelo habla códigos INE. El mapeo vive en `geo.nuts_region` (19 NUTS 2 → CCAA, 49
NUTS 3 → provincia). Detalle en [`ingesta-eurostat.md`](./ingesta-eurostat.md).

> Nota operativa: las dimensiones **se filtran en la URL**. Sin filtrar, `demo_r_pjangrp3`
> devuelve 24,4 MB en vez de 453 KB.

**Fuente única, sin vintage**: Eurostat no publica ediciones y cada dataset tiene su propio
`updated`, así que es un flujo continuo (vintage `'continuo'`), como la API del INE.

### Maddison Project Database — `ggdc_mpd_2023`

**Fuente:** [Maddison Project Database 2023](https://www.rug.nl/ggdc/historicaldevelopment/maddison/releases/maddison-project-database-2023)
(GGDC, Universidad de Groninga), publicada en Dataverse con DOI `10.34894/INZBF2` y
licencia CC-BY 4.0.

Aporta la **profundidad histórica** que no tiene ninguna otra fuente: PIB per cápita real
(`pib_per_capita_ppa_2011`, dólares constantes de 2011 con PPA) y población
(`poblacion` con `metodo=estimacion_historica`; antes `poblacion_historica`) de 169 países **desde el año 1 d.C. hasta 2022**, más el PIB total
(`pib_real_2011`) como **serie derivada** del producto de las dos — el MPD no lo publica, así
que se marca como calculado (`fuente_serie.calculo='derivado'`, migración 048) y la ficha de
procedencia enseña la fórmula en vez de decir «observado».

Es la primera fuente que **no es una API**: un fichero Excel localizado por DOI y
verificado contra el SHA-1 que declara el repositorio. Detalle en
[`ingesta-maddison.md`](./ingesta-maddison.md), incluidas las dos decisiones de modelado
(por qué no reutiliza `pib_ppp_per_capita` ni `poblacion`).

**Referencia territorial:** las cifras van con las fronteras ACTUALES de cada país,
también las del año 1 (sin dimensión `referencia`). Las versiones con las fronteras de
la época (`reparto.pop`, `reparto.gdp`, `referencia=epoca`) las calcula `hist-reparto`
(migración 143) repartiendo por área a las polities de OpenHistoricalMap.

> Nota operativa: es la fuente que obligó a ordenar los periodos por año y no por su
> etiqueta de texto. Con años de menos de cuatro cifras, el orden alfabético deja `'999'`
> como el «último» de una serie que llega a 2022.

### SEPE — `sepe_paro_municipios`

**Fuente:** portal de datos abiertos de la sede electrónica del SEPE
(`https://sede.sepe.gob.es/es/portaltrabaja/resources/sede/datos_abiertos/datos`), RISP
(Ley 37/2007 y RD 1495/2011) con atribución.

Aporta el **paro registrado mensual por municipio** (`paro_registrado`, personas) de 2006
a hoy. Es la única fuente con detalle municipal y frecuencia mensual, y la que estrena el
eje mensual fuera de `nacional`.

El recurso es **un fichero por año** (21 CSV, de 2006 a 2026), más dos XLS semestrales que
tapan 2013, cuyo CSV solo trae enero–abril. Detalle en
[`ingesta-sepe.md`](./ingesta-sepe.md): dónde están los datos de verdad (no en
datos.gob.es, y el portal web del SEPE solo publica el universo completo hasta octubre de
2019), las tres trampas de parseo y los dos huecos de cobertura.

> Nota operativa: desde 2022 la fuente **censura** los recuentos menores que 5 y publica
> `<5`. Se guardan como valor nulo con `tipo_dato = '<5'`, nunca como cero: un cero diría
> que el municipio no tiene paro registrado.

### Hacienda — `hacienda_central_informacion`

**Fuente:** **CONPREL** (`serviciostelematicosext.hacienda.gob.es/SGFAL/CONPREL`), la
aplicación de presupuestos y liquidaciones de entidades locales de la SGFAL, dentro de la
Central de Información Económico-Financiera. RISP plena (Ley 37/2007 y RD 1495/2011),
comercial y no comercial, con **atribución obligatoria** y fórmula literal
`Origen de los datos: Ministerio de Hacienda`.

Aporta el **presupuesto de cada ayuntamiento en euros** (`presupuesto`, €) de 2010 a 2025.
Es la **primera magnitud fiscal del nivel `municipio`**, que hasta ahora solo tenía renta y
paro. Como `presupuesto` es extensivo y se agrega por suma, `provincia`, `ccaa` y `nacional`
los llena el rollup de abajo a arriba: la fuente solo observa el municipio.

> ⚠️ El catálogo apuntaba a otro sitio. `hacienda_datos_abiertos` es un **portal de
> descubrimiento** —normativa RISP y un catálogo DCAT sin `downloadURL` ni licencia por
> dataset—, no una fuente de datos, y está `descartada` por eso. El dato vive en CONPREL.

El recurso es **un fichero por (ejercicio, CCAA)**: 272 en total, 16 ejercicios × 17 CCAA.
Ceuta y Melilla no publican hoja por entidad y quedan fuera. Detalle en
[`ingesta-hacienda.md`](./ingesta-hacienda.md): las cuatro trampas de parseo, el código
municipal `Pr`+`Cor`, y el cambio de formato de BIFF a `.xlsx` en 2025.

> Nota operativa: las filas con `Estado Inf. = 'N'` son **ceros falsos** (600-900 por
> ejercicio; 643 en 2024, con Vitoria-Gasteiz a 0 €) y se descartan. Los agregados que
> publica la propia fuente vienen **elevados por población** y no se ingieren.

### Límites conocidos

- La Contabilidad Regional del INE (PIB por CCAA) no está en el subconjunto de la API que
  usamos; el PIB nacional llega vía `DATOS_SERIE`. **El PIB regional lo cubre Eurostat**
  (`pib_eur`, en millones de euros, por CCAA y provincia).
- **Diciembre de 2020 no existe** en la serie de paro registrado municipal: el SEPE no lo
  publica en ningún formato. No es un fallo de captura.
- **17 municipios que el SEPE publica no están en `geo.municipio`** y quedan sin pintar
  (fusiones que la fuente sigue reportando por separado, y altas recientes como Usansolo).
  Van a `staging.unmapped_raw_records`, que hace de inventario de lo que falta en `geo`.
- **Tres provincias no tienen dato de Eurostat**: 07 Illes Balears, 35 Las Palmas y 38 Santa
  Cruz de Tenerife. Eurostat desagrega los dos archipiélagos en islas (NUTS 3) en vez de en
  provincias, y no se suman en la ingesta para no colar un dato reconstruido como observado.
  Las dos comunidades **sí** tienen dato a nivel CCAA.
- **266 entidades que Hacienda publica no están en `geo.municipio`** y quedan sin pintar;
  van también a `staging.unmapped_raw_records`. Faltan 14 municipios de los 8.119 con
  geometría, así que la cobertura del presupuesto es de 8.105.
- El presupuesto **no es la liquidación**: es lo que el ayuntamiento dice que va a gastar,
  no lo que gastó. CONPREL publica también liquidaciones (2002-2025) y siguen sin ingerir.
- La cobertura por nivel es desigual: renta y población llegan a municipio, casi todo lo
  del FMI solo a país.


## Geometrías administrativas

**Fuente primaria:** [Instituto Geográfico Nacional — Líneas Límite](https://www.ign.es/). Licencia CC-BY 4.0.

**Fuente que consumimos:** [martgnz/es-atlas](https://github.com/martgnz/es-atlas) — TopoJSON derivado del IGN, servido vía CDN unpkg. Contiene:

- `https://unpkg.com/es-atlas@latest/es/autonomous_regions.json` — 20 features (17 CCAA + Ceuta + Melilla + Gibraltar)
- `https://unpkg.com/es-atlas@latest/es/provinces.json` — 53 features (50 provincias + Ceuta + Melilla + "border" no contado como provincia)
- `https://unpkg.com/es-atlas@latest/es/municipalities.json` — 8.213 features (carga útil 8.185 tras descartar duplicados / borders)

Cada feature trae `id` con el código INE oficial (2 dígitos CCAA o provincia, 5 dígitos municipio) y `properties.name`. SRID 4326.

**Por qué no la fuente directa del IGN:** el centro de descargas del CNIG requiere navegación con cookies, y los Shapefile pesan ~50 MB con campos no normalizados. El TopoJSON de es-atlas ya está limpio y pesa 1.8 MB para todos los municipios.

### Secciones censales

Seccionado del **INE** (vintage 2023): 36.446 secciones, cargadas con
`ingest-seccionado --anio`. Es el nivel más fino con geometría; la mesa electoral existe
como dato pero no tiene polígono propio.

Fuente `ine_cartografia_seccionado` (`https://www.ine.es/prodyser/cartografia/`), dada de
alta en la migración 042. Es un dataset **distinto** de `ine_datos_abiertos`: aquel es la
API de INEbase (datos), este una descarga anual de shapefiles (geometrías).

### Fronteras del mundo

`world.*` — 249 países, 198 fronteras ADM0 y 3.224 regiones ADM1 de
[geoBoundaries CGAZ](https://www.geoboundaries.org/) (CC-BY 4.0), producidas por el
proyecto `worldgeo` e integradas en la migración 025. Es un dataset **independiente** del
modelo español y sirve tanto de nivel raíz "Países" como de capa de contexto. Detalle en
[`world-dataset.md`](./world-dataset.md).

## Resultados electorales

**Fuente primaria:** [Ministerio del Interior — InfoElectoral](https://infoelectoral.interior.gob.es/). Datos públicos (uso libre con atribución).

Formato: ZIPs con archivos `.DAT` de longitud fija. Cada elección está identificada por una clave `TTYYYYMM` (TT = tipo, p. ej. `02` para Congreso). Dentro del ZIP hay numerados:

| Fichero | Contenido | Tamaño 23J 2023 |
|---|---|---:|
| `01TTYYMM.DAT` | Procesos electorales | 26 B |
| `02TTYYMM.DAT` | Ámbito territorial | 41 B |
| `03TTYYMM.DAT` | Candidaturas (siglas, denominaciones, cabeceras) | 19 KB |
| `04TTYYMM.DAT` | Candidatos (lista completa) | 622 KB |
| `05TTYYMM.DAT` | Datos globales nacionales | 1.9 MB |
| `06TTYYMM.DAT` | Datos por candidatura a nivel municipio/distrito | 3.1 MB |
| `07TTYYMM.DAT` | Datos globales por provincia | 12 KB |
| `08TTYYMM.DAT` | Datos por candidatura a nivel provincia (incluye escaños) | 28 KB |
| `09TTYYMM.DAT` | Datos globales por mesa (censo, participación) | 6.2 MB |
| `10TTYYMM.DAT` | Votos por candidatura por mesa | 24 MB |

Codificación: **ISO-8859-1 (Latin-1)**.

**Congreso: qué fichero manda** (`ingest/datamaps_ingest/congreso_es.py`):

- **Escaños y votos provinciales:** los del 08 (electos por candidatura y provincia, CERA
  incluido), con la magnitud de cada provincia del 07. La magnitud cambia de una elección a
  otra (la fija el Real Decreto de convocatoria; Madrid 34 en 1996, 37 desde 2019), y se
  guarda por elección en `elections.escanos_circunscripcion`. `seats.ESCANOS_CONGRESO_POR_PROVINCIA`
  es solo el reparto vigente (2023). La carga para si los electos de una provincia no suman
  su magnitud o el total no es 350, y avisa si D'Hondt sobre el 08 no reproduce el 08.
- **Municipios y mesas:** del 09/10, conciliados con el 06. Dos defectos de la fuente:
  en 1996 y 2000 faltan en el 10 los registros de candidaturas autonómicas de la primera
  mesa de algunas provincias (se completan con el 06); en 2015-12 el «votos a candidaturas»
  del 09 se queda corto en 26.356 mesas (se rehace con el 10, que cuadra con el 06, el 07 y
  el 08). La carga para si queda alguna mesa con Σ candidaturas ≠ válidos − blancos.

**Fuente que consumimos para el Congreso:** [MiguelIbanezG/Prediccion-elecciones](https://github.com/MiguelIbanezG/Prediccion-elecciones) — mirror público de los DAT de las generales (solo tiene el tipo 02). URL pattern:
```
https://raw.githubusercontent.com/MiguelIbanezG/Prediccion-elecciones/main/Datos_Mesas/{folder}/{file}
```

**Por qué no la fuente directa del MIR:** el host `infoelectoral.interior.gob.es` no responde desde algunos centros de datos (HTTP 000 → conexión bloqueada a nivel TCP, posiblemente por geofencing o reglas de firewall en el lado del MIR). Donde sí sea alcanzable basta con cambiar `MIRRORS` en `ingest/datamaps_ingest/sources/mir.py`.

### Tipos de elección (TT) y mirror por tipo

Los códigos TT salen de `FICHEROS.rtf`, el documento de diseño que el Ministerio mete en
cada ZIP:

| TT | Proceso | En Histopos | Mirror |
|---|---|---|---|
| 01 | Referéndum | — | — |
| 02 | Congreso | `ingest-23j`, `ingest-congreso` (por mesa) | MiguelIbanezG (`_MESA`, 1996-2023) |
| 03 | Senado | `ingest-mir --tipo senado` (`ES-SE`) | JaimeObregon (`_MUNI`, 1977-2019N) |
| 04 | Municipales | `ingest-mir --tipo municipales` (`ES-MU`) | JaimeObregon (`_MUNI`, 1979-2019) |
| 05 | Autonómicas | — (sin cargar) | solo Cantabria en JaimeObregon |
| 06 | Cabildos insulares | — | JaimeObregon (1979-2019) |
| 07 | Parlamento Europeo | `ingest-mir --tipo europeas` (`ES-EP`) | JaimeObregon (`_MUNI`, 1987-2019) |
| 10 | Partidos judiciales y diputaciones | — (vienen dentro del ZIP de municipales: `0510…0810`) | — |
| 15 | Juntas generales (País Vasco) | — | — |

- [JaimeObregon/infoelectoral](https://github.com/JaimeObregon/infoelectoral) guarda en
  `files/<tipo>/<clave>/` los ZIP oficiales descomprimidos sin tocar (lo dice su README).
  Su licencia (AGPL-3.0) es del código; el dataset sigue siendo del Ministerio y su
  licencia y atribución son las de `mir_infoelectoral_resultados`. Se lee con el commit
  fijado en `mir.JAIME_SHA` (`c5d5651…`, 2025-10-10).
- **No están en ningún mirror:** Senado 2023, europeas 2024, municipales 2023. Se bajan a mano
  en una máquina que llegue al Ministerio con
  `scripts/download_infoelectoral.py --claves 03202307_MUNI 07202406_MUNI 04202305_MUNI`
  (URL directa `https://infoelectoral.interior.gob.es/estaticos/docxl/apliextr/<clave>.zip`,
  el patrón de las listas `assets/*.txt` del mirror) y se cargan con `ingest-mir … --zip`.
- Lo que lee `ingest-mir` del `_MUNI` (posiciones en el docstring de `sources/mir_es.py`):
  02 (fecha), 03 (candidaturas), 04 (solo Senado: código de senador → candidatura y
  «elegido»), 05 (totales por municipio, con población de derecho y magnitud), 06 (votos por
  municipio, distrito municipal 99 = total), 07/08 (circunscripción, CCAA y nación, con
  escaños y CERA) y, en municipales, 11/12 (municipios de menos de 250 habitantes, listas
  abiertas). El 04 de municipales (30 MB de candidatos) no se usa.
- Tamaños `_MUNI` de 2019: Senado 8,8 MB, europeas 11 MB, municipales 37 MB.

## Spec del formato MIR

**Fuente:** el `FICHEROS.rtf` de cada ZIP y [migonzalvar/consulta-resultado-electoral](https://github.com/migonzalvar/consulta-resultado-electoral). Cada fichero (`01xxaamm.csv`, `02xxaamm.csv`, …) describe el layout en posiciones 1-indexed: columna, start, length.

Para profundizar en la semántica de cada campo, también es útil la documentación de [JaimeObregon/infoelectoral](https://github.com/JaimeObregon/infoelectoral) (parser en PHP).

## Procedencia: qué dato enlaza con qué fuente

Todo dato de la BD debe poder responder de qué fuente sale, y por tanto bajo qué
licencia se muestra. El enlace es siempre una FK a `raw.raw_sources`:

| Dato | Columna que lo ata | Grano |
|---|---|---|
| Observación de indicador | `indicadores.fuente_serie.source_id` (mig. 019) | serie |
| Resultados electorales | `elections.eleccion.source_id` (mig. **042**) | elección |
| Geometrías españolas | `geo.nivel.geom_source_id` (mig. **042**) | nivel territorial |
| Fronteras del mundo | `world.country_boundary.source_id` → `world.source` (mig. 025) | dataset |

Los indicadores llevan además **trazabilidad hasta la captura**:
`observacion.snapshot_id` → `raw.raw_snapshots` (hash, `fetched_at`, agente) y
`observacion.run_id` → `staging.normalization_runs` (versión del parser/mapeo).

Lo electoral **no** la tiene: `load.py` escribe `elections.*` directamente, sin pasar
por el raw lake — solo `indicadores.py` lo usa. Por eso la 042 ata la elección a su
dataset pero no añade `snapshot_id`, que quedaría siempre nulo. Atar lo electoral al
raw lake sigue pendiente.

La vista **`indicadores.v_observacion`** es el contrato único con la capa web para la
procedencia de un indicador: devuelve el dato con su serie, variante, unidad, licencia,
atribución, proveedor, URLs, estado de la fuente y fecha de captura ya resueltos.

## Atribución obligatoria en la UI

`attribution_required` vale `true` por defecto en `raw.raw_sources`, así que la
atribución no es opcional: cualquier vista que muestre el mapa o el dato debe
acreditar las fuentes que está usando, y los créditos han de **derivarse de la BD**,
no escribirse a mano — un literal deja de ser cierto en cuanto cambia una fuente y
nadie se entera.

Ojo con `ingestion_status`: hoy la mayoría de las fuentes catalogadas siguen en
`candidate`, y varias licencias son provisionales (la del MIR dice literalmente
«confirmar condiciones del dataset antes de activar»). La interfaz muestra el texto
de licencia tal cual y señala las fuentes que no están en `active`, en vez de
presentarlas como resueltas.

## Basemap

[OpenFreeMap](https://openfreemap.org/) — vector tiles gratuitos basados en OpenStreetMap (licencia ODbL). Usamos el estilo `positron`:
```
https://tiles.openfreemap.org/styles/positron
```
Sin API key, uso libre. Si en un futuro cambia los términos, la alternativa es montar nuestro propio servidor de tiles (Planetiler + Tegola) o usar Maptiler (con plan gratuito limitado).
