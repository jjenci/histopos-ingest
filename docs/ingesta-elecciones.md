# Ingesta de elecciones de cualquier país (117-119) y de España fuera del Congreso (155-157)

Resultados por circunscripción (votos y escaños por partido) de las elecciones generales
de la cámara baja de **Alemania, Portugal, Italia, Francia y Chequia**, desde la fuente
primaria oficial de cada país, a las tablas genéricas de la migración 117
(`elections.jurisdiccion`, `elections.circunscripcion`, `elections.resultado`).

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli catalog-load            # fuentes (CSV maestro)
docker compose run --rm ingest python -m datamaps_ingest.cli elecciones-fuentes-load  # índice de procedencia (119)
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-elecciones --pais PT
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-elecciones --pais DE --anio 2025
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-elecciones --pais FR --anio 2024 --no-geometrias
```

## De dónde salen las fuentes: el índice de procedencia

`elections.jurisdiccion_fuente` (119) guarda, por jurisdicción, enlaces a las fuentes primarias
de sus resultados (autoridades electorales, oficinas de estadística, archivos académicos,
ficheros de fronteras) en cuatro categorías (resultados, circunscripciones, fronteras,
contrastes). Los enlaces adoptados como fuente propia apuntan a su `raw_sources.source_id`
(`elecciones_catalogo.ADOPTADAS`).

El índice de referencia es el que publica [Poliwave](https://www.poliwave.com/about/sources)
para las 68 jurisdicciones de su base (1.552 enlaces). Es una compilación de un tercero con
«all rights reserved»: **este repositorio no la redistribuye** y **no se descarga nada de
poliwave.com** (la web está tras un reto de Cloudflare y su autor sufrió scrapers masivos).
`elecciones-fuentes-load` lee `ingest/catalogs/elecciones_fuentes_indice.csv`, que git ignora:
quien quiera cargar un índice deja ahí su propia copia, respetando las condiciones de su
autor, con las columnas de `elecciones_catalogo.COLUMNAS` (ejemplo sintético en
`ingest/tests/fixtures/elecciones_indice/`). Sin el fichero, el comando se detiene con un
mensaje y el resto de la ingesta de elecciones funciona igual: cada adaptador conoce su
fuente oficial. La fuente `poliwave_sources_index` de `raw.raw_sources` acredita el índice
cuando se carga.

## Cómo está hecho

| Pieza | Fichero |
|---|---|
| Contrato de adaptador (sin BD) | `datamaps_ingest/sources/elecciones_base.py` |
| Adaptadores por país | `datamaps_ingest/sources/{de,pt,it,fr,cz}_elecciones.py` |
| Cargador común | `datamaps_ingest/elecciones_load.py` |
| Índice de procedencia | `datamaps_ingest/elecciones_catalogo.py` |
| Comandos | `cli.py` (`ingest-elecciones`, `elecciones-fuentes-load`), `worker.COMANDOS`, semilla 118 |

Secuencia por elección (la de `ingest-nomenclator`): gate de licencia → descarga con
`PoliteSession` → `registrar_descarga` por fichero (documento + snapshot, confirmados antes
de parsear) → `parse` → `validar` (nº de circunscripciones, suma de escaños) → una
transacción de carga → geometrías de la fuente geométrica, aparte. El run de
`staging.normalization_runs` va por la conexión lateral de bitácora: un parser roto deja un
`failed` honesto.

Reglas que comparten los países:

- La circunscripción es una entidad de `geo.entidad`. Si ya existe (distrito PT, kraj CZ,
  Land DE: todos tienen `iso_3166_2`) se le cuelga un código secundario en el esquema de la
  elección; si no, se crea con `origen_modelo='elections.circunscripcion'`.
- `tier` 1 = distrito que elige; 2 = nivel de lista (Zweitstimme por Land, plurinominali).
  `vuelta` 1 salvo Francia.
- El partido es la sigla publicada, dentro de su jurisdicción (`partido.jurisdiccion_id`,
  `canonico_id = id`). Unificar siglas entre años es curación posterior.
- Se recarga borrando antes los resultados de la elección: una candidatura que la fuente
  deja de listar no deja su fila vieja.

## Fuentes por país

| País | Resultados | Geometría | Licencia |
|---|---|---|---|
| DE `DE-BT` | Bundeswahlleiterin `kerg2.csv` 2017/2021/2025 (`bundeswahlleiterin_kerg`) | `btw{yy}_geometrie_wahlkreise` (`bundeswahlleiterin_wahlkreise_geometrie`) | dl-de/by-2-0 (+ © GeoBasis-DE/BKG) |
| PT `PT-AR` | 1975-2011 Central de Dados (CSV, `centraldedados_legislativas_1975_2011`); 2015-2025 MAI JSON (`sgmai_eleicoes_legislativas`) | distritos = ADM1 ya en el modelo | público PT; GitHub a confirmar |
| IT `IT-CD` | Eligendo opendata 2018 y 2022 (`interno_eligendo_camera`) | ISTAT collegi (`istat_collegi_elettorali`) | IODL/CC BY (confirmar) |
| FR `FR-AN` | data.gouv (Ministère de l'Intérieur) 2017/2022/2024, dos vueltas (`datagouv_legislatives_resultats`) | contornos data.gouv (`datagouv_contours_circonscriptions`) | Licence Ouverte 2.0 |
| CZ `CZ-PS` | ČSÚ volby.cz 2017/2021/2025 (`csu_volby_ps`) | kraje = ADM1 ya en el modelo | ČSÚ, atribución |

Las trampas de cada fuente están en el docstring de su módulo.

## Verificación

- 117: `v_resultado_circunscripcion` para `generales-2023-07-23` devuelve las mismas filas y
  escaños que `v_resultado_provincia` (549 / 350): España intacta.
- 119: con el índice de referencia cargado, `jurisdiccion_fuente` = 1.552 filas, 68
  jurisdicciones, ≥ 20 enlaces adoptados, cero URLs con host poliwave.com.
- Por país: PT 22 círculos (25 en 1975) y 230/250 escaños; CZ 14 kraje y 200; DE 299
  Wahlkreise + 16 Länder (Zweitstimmen por Wahlkreis suman las del Land); FR 577 circos
  y 577 escaños entre las dos vueltas; IT 147 + 49 (2022) y 400 escaños.

## España fuera del Congreso: Senado, europeas y municipales (155-157)

El Congreso sigue por su camino (`ingest-23j`, `ingest-congreso`, por mesa, sin tocar). El
resto de elecciones del Ministerio del Interior entra con `ingest-mir` y un modelo
**híbrido**:

- **Circunscripción con magnitud, escaños y regla → modelo genérico.** Jurisdicciones de la
  155 colgadas de la entidad España: `ES-SE` (`voto_limitado`), `ES-EP` y `ES-MU`.
  - Senado: 59 circunscripciones = 47 provincias + Ceuta + Melilla (entidad `ine_provincia`
    reutilizada) + 10 islas, entidades nuevas en `es_senado_circ` (`071` Mallorca, `351` Gran
    Canaria, `384` Tenerife…) con frontera = `ST_Union` de sus municipios.
  - Europeas: una circunscripción, la entidad `ESP` (`es_europeas_circ:ES`).
  - Municipales: cada municipio (`ine_municipio`) es su circunscripción.
- **Desglose territorial → tablas españolas de siempre**, por `eleccion_id`:
  `resultado_provincia` (del 08, CERA incluido), `resultado_municipio` (06/12) y
  `censo_participacion`. La 155 filtra la rama España de `v_resultado_circunscripcion` a
  `ES-CD`, así que un Senado en `resultado_provincia` no sale duplicado con la magnitud del
  Congreso. En municipales, municipio y circunscripción coinciden: las filas se escriben dos
  veces en la misma transacción (y `verify_elecciones_es.sql` comprueba que cuadran).
- **Partidos:** las raíces por `cabecera_nacional` van al catálogo español (`jurisdiccion_id
  NULL`, el mismo PSOE que en el Congreso, con su color y su canónico). Las listas que solo
  se presentan en un municipio y de las que no cuelga nada (agrupaciones de electores) van a
  un partido de `ES-MU` por sigla, con candidatura de ámbito `municipio`.
- Ids: `senado-2019-11-10`, `europeas-2019-05-26`, `municipales-2019-05-26`…
  `eleccion.escanos_totales` es 208 / la magnitud del 07 (54 en 2019) / NULL en municipales
  (67.000 concejales no caben en un `smallint` ni son un hemiciclo).

### Reglas de reparto (156)

`elections.regla_reparto` (con vigencia) y, por circunscripción, `metodo` y
`votos_por_elector` cuando se aparta. La vista `v_regla_circunscripcion` da la efectiva
(incluido el Congreso por sus provincias).

| Jurisdicción | Método | Barrera | Magnitud |
|---|---|---|---|
| ES-CD | D'Hondt | 3 % por circunscripción, sobre válidos | fija |
| ES-SE | voto limitado (salen los M más votados) | — | 4 por provincia (3 votos), 3 en Mallorca, Gran Canaria y Tenerife (2), 2 en Ceuta y Melilla (2), 1 en las demás islas (1): 208 |
| ES-EP | D'Hondt, circunscripción única | — | del 07 (54 en 2019, 61 en 2024) |
| ES-MU | D'Hondt | 5 % sobre válidos del municipio | por población, LOREG 179 |

Menos de 250 habitantes: `mayoritario_plurinominal` con 4 votos por elector (100-250) o 2
(hasta 100). Concejo abierto (el 11 da 1 escaño: solo alcalde): 1 voto.

**Los escaños de verdad son los del fichero** (08, o 06/12 en municipales). `reparto_es.py`
valida: aborta si la suma de escaños de una circunscripción no da su magnitud (Senado y
europeas) o la supera (municipales: por debajo son vacantes, listas que no cubren todos los
puestos), y avisa si el algoritmo no reproduce el fichero (empates que la ley resuelve por
sorteo). Los votos de un partido en el Senado son los de su candidato más votado en ese
ámbito: **no son aditivos**, la app no debe sumarlos entre niveles.

Lo que dio la carga completa de 2019 en una copia de la BD:

| | Circunscripciones | Escaños | Avisos |
|---|---:|---:|---|
| Senado 10N 2019 | 59 (10 islas) | 208 | ninguno: el voto limitado reproduce el 08 |
| Europeas 26M 2019 | 1 | 54 | ninguno: PSOE 20, PP 12, Cs 7, UP 6, Vox 3, AR 3, JxC 2, CEUS 1 |
| Municipales 26M 2019 | 8.121 (2.830 de menos de 250 hab.) | 66.982 concejales | 91 vacantes en 73 municipios, 1 municipio sin candidaturas, 97 concejos abiertos, 2 municipios que el 11 da como concejo abierto pero el 12 trae 3 concejales (Castilfalé y Valdemora, León: se toma la magnitud de la LOREG), 16 municipios donde el D'Hondt con 5 % no reproduce el 06 (empates resueltos por sorteo, y León capital, donde el 06 da 1 concejal a Vox con el 4,96 % de los válidos del 05: sin explicar, queda como aviso) |

### Cargar

```sh
# 2019 y antes: del mirror JaimeObregon con el commit fijado.
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-mir --tipo senado --anio 2019 --mes 11
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-mir --tipo europeas --anio 2019 --mes 5
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-mir --tipo municipales --anio 2019 --mes 5
# 2023/2024: ZIP oficial bajado a mano (scripts/download_infoelectoral.py --claves …).
docker compose run --rm -v ~/descargas/infoelectoral:/zips:ro ingest \
  python -m datamaps_ingest.cli ingest-mir --tipo senado --anio 2023 --mes 7 --zip /zips/03202307_MUNI.zip
```

Desde la cola: `ops.comando` `ingest-mir` (157) con `tipo`, `anio` y `mes`; `--zip` solo en
terminal. Cada fichero queda en el raw lake (`blob_subdir=elecciones_es`) y la carga en
`staging.normalization_runs` (`validated` si queda en borrador, `published` si no).

### Publicar Senado, europeas y municipales

Desde el 2026-11-09 la licencia del Ministerio está clasificada en `raw.raw_sources` como
reutilizable con atribución (`licencia_clasificacion = 'manual'`, decisión del dueño, sin
evidencia sembrada). La puerta de `ingest-mir` (`elecciones_load.licencia_publicable`)
publica si `licencia_clasificacion = 'evidencia'` (con evidencia enlazada y **no** marcada
`verificado = false`) **o** `'manual'` con los cuatro flags rellenos y `redistribuible = true`
(motivo: «clasificada a mano por el dueño»). Con `inferida` o sin clasificar, `ingest-mir`
carga en **borrador** (`eleccion.deleted_at = now()`): los datos están, la app no los lista.
El Congreso no pasa por esta puerta.

Además, **no publicar hasta que exista la PR de la app** (ver «Contrato con la app»): la app
de hoy pintaría el Senado con las magnitudes y el D'Hondt del Congreso.

Vía alternativa por evidencia (no hace falta mientras la licencia siga en `manual`; pasos a
mano, con el texto **literal** del aviso legal, cotejado en el navegador):

1. Abrir `https://infoelectoral.interior.gob.es/es/aviso-legal/` (y, si remite, el aviso
   de datos.gob.es) y copiar literalmente las condiciones de reutilización. Un resumen
   hecho por un modelo no vale.
2. Rellenar y ejecutar en la BD:

   ```sql
   BEGIN;
   WITH e AS (
     INSERT INTO raw.raw_license_evidence
         (source_id, evidence_url, license_name, license_text, attribution_text,
          captured_by, metadata)
     VALUES ('mir_infoelectoral_resultados',
             'https://infoelectoral.interior.gob.es/es/aviso-legal/',
             '<nombre de la licencia o condiciones, p. ej. Aviso legal del Ministerio del Interior>',
             '<TEXTO LITERAL de las condiciones de reutilización>',
             'Fuente: Ministerio del Interior',
             '<quién lo cotejó>',
             '{"verificado": true, "via": "cotejado a mano <fecha>"}')
     RETURNING id)
   UPDATE raw.raw_sources s
      SET licencia_clasificacion = 'evidencia', licencia_evidencia_id = e.id,
          redistribuible = <true|false>, derivable = <true|false>,
          comercial = <true|false>, copyleft = false, updated_at = now()
     FROM e
    WHERE s.source_id = 'mir_infoelectoral_resultados';
   -- revisar y COMMIT (o ROLLBACK)
   ```

   Los flags también se pueden fijar en `ingest/catalogs/*.csv` y `catalog-load`, como el
   resto de fuentes.
3. Volver a lanzar `ingest-mir` de cada elección: la recarga es idempotente y ahora la deja
   publicada (`✓ Publicada (evidencia N)`).

### Verificación

`scripts/verify_elecciones_es.sql` (solo lectura): 549/350 de `generales-2023-07-23`,
ninguna fila de ES-SE/EP/MU por la rama España, Senado 59/208, escaños = magnitud por
circunscripción en Senado y europeas, concejales ≤ magnitud, municipio genérico =
`resultado_municipio`, todas las circunscripciones con regla, frontera en las 10 islas y
estado de publicación.

### Contrato con la app (PR posterior)

- `/api/elections`: añadir `escanos_totales`, `camara`, `sistema` y método/barrera de
  `regla_reparto`; el selector agrupa por jurisdicción y ámbito.
- Reparto y hemiciclo de ES-SE/EP/MU: leer `nivel=circunscripcion` y
  `v_regla_circunscripcion`; hemiciclo con `escanos_totales` (208, 54/61; en municipales, el
  de cada ayuntamiento). `voto_limitado`: escaños tal cual, sin D'Hondt ni simulación.
- `getResultadosProvincia` y `getSimuladorBaseline` dejan de usar `escanos_congreso` fuera
  de ES-CD. La cinta agrupa las marcas por fecha (generales + Senado el mismo día).

### Diferido (España)

Mesas de Senado/europeas/municipales (`--mesas`, unas 250.000 filas más por convocatoria);
2023/2024 (ZIP local); cabildos (06), diputaciones (10) y autonómicas; senadores designados por los parlamentos autonómicos.
Fuera de alcance pero visto: `_run_ingest_congreso` reparte todas las generales de 1996 a
2019 con la tabla de escaños por provincia de hoy (`ESCANOS_CONGRESO_POR_PROVINCIA`), así
que los escaños históricos del Congreso probablemente no son los oficiales; y
`load.upsert_candidaturas` inserta partidos nuevos sin `canonico_id` (NOT NULL): una sigla
nueva en una recarga del Congreso fallaría.

## Diferido

Censo/participación por circunscripción; candidatos y voto preferencial; reparto de listas
alemán anterior a 2021 y `gewaehlte` 2025; DE 2013 (formato *kerg* ancho); descomposición
coalición→partido en Italia; alias de partidos entre años; CLEA (vía ICPSR) como fuente
multi-país; pedir permiso al autor de Poliwave para redistribuir su índice.
