# Ingesta FMI — World Economic Outlook (por país)

Trae al esquema canónico `indicadores` los datos macro del **World Economic Outlook**
del FMI para **países soberanos**, reutilizando el mismo pipeline, raw-lake y gate de
licencia que la [ingesta INE](./ingesta-ine.md). Es la vía por la que entra el PIB por
país (que el INE no publica a ese ámbito).

## Qué se carga

Cinco indicadores del WEO (April 2026), valores anuales 1980→proyección a 5 años:

| Código WEO | Indicador (`indicadores.indicador`) | Unidad |
|---|---|---|
| `NGDPD`   | `pib`                | miles de millones US$ |
| `NGDPDPC` | `pib_per_capita`     | US$ |
| `PPPGDP`  | `pib_ppp`            | miles de millones int$ (PPA) |
| `PPPPC`   | `pib_ppp_per_capita` | int$ (PPA) |
| `LP`      | `poblacion`          | millones de personas |

Cada dato es una fila en `indicadores.observacion` con:
`nivel='pais'`, `codigo_ine` = **ISO 3166-1 alpha-3** (p.ej. `ESP`), `periodo`/`anyo`,
`valor`, y trazabilidad a `snapshot_id`/`run_id`. La ubicación con su **frontera** vive
en `world.country` / `world.country_boundary` (join por `codigo_ine = world.country.iso_a3`).

## Origen y por qué NO hace falta scraping/proxy

Fuente: **IMF DataMapper API** — `https://www.imf.org/external/datamapper/api/v1/{CODE}` —
pública, **sin API key** y descargable. No se necesita Decodo ni ningún proxy/IP
residencial: el FMI solo devuelve 403 al User-Agent por defecto de algunas librerías;
el UA identificable de `net.PoliteSession` obtiene 200. Estrategia anti-bloqueo idéntica
a la del INE: rate-limit + backoff + una sola petición por indicador (trae todos los
países). Ver `sources/imf.py`.

## Fuente y licencia (gate)

La fuente es **una por vintage** del WEO. La vigente es `source_id = imf_weo_2026_10`
(`name = "World Economic Outlook (October 2026)"`, `provider = International Monetary Fund`,
migración 139); `imf_weo_2026_04` queda como edición histórica.
Está en `catalogs/phase1_spain_sources.csv`. El gate de licencia
(`_read_source_license`) aborta la ingesta si la fuente no está cargada o no tiene
licencia. Cada serie copia la licencia y su atribución (`atribucion_requerida=true`):
la web debe mostrar la atribución al FMI cuando publique estos datos.

## Cómo ejecutar

```bash
# 0) Migraciones (añaden códigos PPP y el nivel 'pais')
docker compose --profile tools run --rm migrate up

# 1) Cargar la fuente FMI en raw.raw_sources (gate de licencia)
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli catalog-load

# 2) Ingesta (todos los indicadores, o filtra con --serie/--indicador)
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli series-catalog --source imf_weo_2026_10
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli series-ingest --source imf_weo_2026_10
```

Los alias `imf-catalog` / `imf-ingest` siguen funcionando (`--subject` = `--serie`).

Idempotente: repetir no duplica (snapshot por hash; observación por
`(serie, nivel, codigo_ine, periodo)`). Los agregados del FMI (World, Euro area,
Advanced economies…) se **omiten** por no estar en `world.country`.

## Descubrir todo lo que publica el FMI (S0)

El DataMapper expone su propio catálogo en `/api/v1/indicators`, sin clave.
`series-discover` lo enumera y lo vuelca a un CSV de propuesta:

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli \
    series-discover --source imf_weo_2026_04            # → _cache/discovery/<source>.csv
docker compose run --rm ingest python -m datamaps_ingest.cli \
    series-discover --source imf_weo_2026_04 --grupo WEO --solo-nuevas
```

**Son 132 indicadores en 13 datasets, no solo WEO:** AFRREO(26), CF(18), CL(18),
WEO(15), SPRLU(14), GDD(10), FM(8), FPP(8), AIPI(5), ARA(4), GD(3), FR_FC(2),
DEBT(1). De esos, 5 están ya catalogados (los del WEO que ingerimos).

El CSV **no se ingiere**: no lleva columna `indicador` (cargarlo como
`series_catalog.csv` falla a propósito). Es el insumo del mapeo y de la revisión.

### Tres cosas que hay que resolver antes de traerlo todo

1. **Una licencia por dataset.** Cada uno trae su propio `source` (WEO, African
   Regional Economic Outlook…). El gate `read_source_license` aborta antes de
   escribir nada si el `source_id` no está en `phase1_spain_sources.csv` con
   licencia real, así que "todo el FMI" son **13 altas de fuente**, no una.
2. **Volumen: medido, y NO es un bloqueo.** 132 indicadores × ~195 países ×
   ~50 años ≈ 1,2 M observaciones. Con escritura por lotes son ~4 min de
   publicación (~7 min fila a fila). La estimación previa de "horas" era errónea:
   con la BD en la misma red Docker el coste dominante es Postgres resolviendo el
   upsert, no los roundtrips.
3. **Unidades.** El catálogo mezcla `Percent of GDP` con `% of GDP`, `Units` con
   `Unit`, y hay entradas sin `unit`. `unidad_canonica`+`factor_canonico` en
   `series_catalog.csv` cubren la conversión; `series-validate` comprueba que
   todas las series de un indicador compartan unidad publicada.

## Mapeo asistido a la taxonomía (S4)

Decidir qué es cada uno de los 132 respecto a `indicadores.indicador` es la única
parte que justifica un modelo: se paga **una vez por forma de fuente**, no por
fila, y el resultado queda versionado.

El prompt vive en `ingest/prompts/imf_mapping_v1.md` (`prompt_version:
imf-mapping-1`) y se carga con `datamaps_ingest.prompts.load_prompt`. Ver los
artefactos disponibles con `cli prompts`. Cambiar el texto obliga a subir la
versión: los mapeos ya generados deben poder reproducirse.

La salida es una **propuesta**, no configuración: pasa por revisión (§S6) antes de
dar de alta nada en `indicadores.indicador` ni en `series_catalog.csv`.

## Datasets dados de alta

Seis fuentes, una por dataset institucional del DataMapper. Cada una tiene su
propio `source_id` con vintage, su licencia y su atribución, porque son
publicaciones distintas:

| `source_id` | Dataset | Indicadores | Vintage |
|---|---|---:|---|
| `imf_weo_2026_10` | WEO — World Economic Outlook (API SDMX desde la 095) | 103 | oct 2026 |
| `imf_weo_2026_04` | WEO, edición histórica desde la 139 | 103 | abr 2026 |
| `imf_afrreo_2026_04` | AFRREO — AFR Regional Economic Outlook | 26 | abr 2026 |
| `imf_fm_2026_04` | FM — Fiscal Monitor | 8 | abr 2026 |
| `imf_ara_2026_05` | ARA — Assessing Reserve Adequacy | 4 | may 2026 |
| `imf_gdd_2025_09` | GDD — Global Debt Database | 10 | sep 2025 |
| `imf_fpp_2025_12` | FPP — Public Finances in Modern History | 8 | dic 2025 |

**Licencia:** las cinco nuevas reutilizan la determinación hecha para el WEO
(autorizada explícitamente por el responsable del dato): misma API, mismo
publicador, mismos términos de sitio. **No están verificadas contra la página de
términos del FMI** — `imf.org/external/terms.htm` sirve un cuerpo vacío (página
JS) y `imf.org/en/About/copyright-and-terms` responde 403 incluso con el UA
identificable de `PoliteSession`. Si algún día esas páginas se pueden leer,
conviene contrastarlas.

`AFRREO` cubre **solo países africanos**: su coropleta mundial saldrá vacía fuera
de África, cosa que la UI no distingue hoy de "sin dato".

Los siete datasets restantes (`CF`, `CL`, `SPRLU`, `GD`, `FR_FC`, `DEBT`, `AIPI`)
**no** están dados de alta: son apéndices de papers con atribución por cita
académica, varios congelados desde 2016.

### Añadir otro dataset del DataMapper

Una línea en el registro de `indicadores.py` (`ImfSource("imf_x_YYYY_MM",
dataset="X")`) + su fila con licencia en `phase1_spain_sources.csv`. El endpoint
de datos es el mismo para todos; qué indicador es de qué dataset lo dice el
propio catálogo del DataMapper.

## Añadir otro vintage del WEO

Así entró octubre de 2026 (migración 139). El flow SDMX `WEO` sirve siempre la
última edición y la guardia de vintage de `ImfSdmxSource` aborta si
`PUBLICATION_DATE` no cae en el mes del `source_id`: una edición nueva no se
reingiere, **se da de alta**.

1. `phase1_spain_sources.csv`: fila `imf_weo_AAAA_MM` calcada de la anterior
   (nombre, URL del informe, licencia y los cuatro flags con `evidencia`).
2. `series_catalog.csv`: copiar las filas de la edición anterior con el nuevo
   `source_id`. Si el FMI cambia de estructura (hoy `IMF.RES:WEO 9.0.0`), revisar
   `factor_canonico` y el `escala=N` de `notes`: la guardia de escala lo contrasta
   con el `SCALE` de cada serie al ingerir.
   `test_ediciones_del_weo_publican_lo_mismo` exige que las dos ediciones publiquen
   las mismas celdas.
3. `indicadores.py`: `IMF_WEO` pasa a la nueva edición y la anterior se queda en
   `SOURCES` con otro nombre (`IMF_WEO_2026_04`). Quitarla borraría su fila de
   `ops.adaptador`, y sus series siguen en la BD.
4. Migración con el modelo de la 139:
   - gancho mínimo en `raw.raw_sources`;
   - evidencia de licencia copiada de la edición anterior (antes del `catalog-load`,
     que la enlaza);
   - la edición anterior a `historico`;
   - la nueva `vigente` con `reemplaza_a`.

   El orden importa: `ux_dataset_version_vigente` no admite dos vigentes.
5. `migrate up`, `catalog-load`, `series-ingest --source imf_weo_AAAA_MM`.

   No hay hueco en el mapa: `resolverFuente` (web) solo elige ediciones con
   observaciones, así que hasta que termine la ingesta se sigue sirviendo la anterior.
