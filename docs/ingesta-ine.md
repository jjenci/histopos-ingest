# Ingesta de indicadores del INE → esquema homogéneo `indicadores`

> Trae series relevantes del INE (población, IPC, PIB, paro…) sin que bloqueen la
> IP, y las normaliza a un modelo homogéneo donde **cada dato pertenece a una
> serie (fuente)** y **cada serie tiene una licencia trazable**.
>
> Encaja en la tubería de [`arquitectura-ingesta-normalizacion.md`](./arquitectura-ingesta-normalizacion.md)
> (capas raw → staging → canónica); no es una arquitectura paralela.

## Qué se añadió

| Pieza | Archivo |
|---|---|
| Esquema canónico homogéneo | `db/migrations/019_indicadores.{up,down}.sql` |
| Cliente HTTP educado (anti-bloqueo) | `ingest/datamaps_ingest/net.py` |
| Cliente + parser de la API del INE | `ingest/datamaps_ingest/sources/ine.py` |
| Driver genérico captura→normaliza→publica | `ingest/datamaps_ingest/pipeline.py` |
| Adaptador de la fuente (`IneSource`) | `ingest/datamaps_ingest/indicadores.py` |
| Catálogo unificado de series | `ingest/catalogs/series_catalog.csv` |
| Comandos CLI | `series-catalog`, `series-ingest` (alias: `ine-catalog`, `ine-ingest`) |
| Tests | `ingest/tests/test_ine.py`, `test_pipeline.py`, `test_series_catalog.py`, `test_net.py` |

## Modelo de datos (esquema `indicadores`)

```
indicadores.indicador        taxonomía (poblacion, pib, ipc, epa_tasa_paro…)
indicadores.fuente_serie     SERIE = fuente de cada dato
   · source_id  → FK raw.raw_sources  (de donde hereda la licencia)
   · licencia   → NOT NULL  (copia trazable; imposible una serie sin licencia)
   · nivel, indicador, unidad, periodicidad, metadata(dims no territoriales)
indicadores.observacion      cada DATO
   · serie_id   → FK fuente_serie  NOT NULL  (cada dato tiene su fuente)
   · snapshot_id→ FK raw.raw_snapshots       (trazabilidad a la captura raw)
   · run_id     → FK staging.normalization_runs
   · nivel, codigo_ine, periodo, anyo, valor, tipo_dato
indicadores.v_observacion    vista de explotación con licencia/atribución resueltas
```

Invariantes garantizados por el esquema (verificables con SQL):
- `observacion.serie_id NOT NULL` → ningún dato sin fuente.
- `fuente_serie.licencia NOT NULL CHECK(...)` + FK a `raw_sources` → ninguna serie
  sin licencia real (rechaza 'pendiente'/'unknown'/'desconocida').
- `observacion.snapshot_id NOT NULL` → todo dato reconstruye su origen:
  `dato → serie → snapshot → documento → raw_sources (provider + licencia)`.

## Cómo no ser bloqueado por la IP

El INE no publica un límite numérico, pero protege la infraestructura ante
ráfagas. Estrategia (en `net.PoliteSession`, todo configurable por entorno):

- **1 petición por tabla**: `DATOS_TABLA` trae todas las series de una tabla en
  una sola llamada (decenas/cientos de series) → muy pocas llamadas en total.
- **Rate-limit**: intervalo mínimo entre peticiones (`INGEST_MIN_INTERVAL_SECONDS`, def. 1 s).
- **Backoff exponencial + jitter** ante 429/5xx; **respeta `Retry-After`**.
- **User-Agent identificable** (`INGEST_USER_AGENT`).
- **Idempotencia** por hash de contenido (`raw_snapshots UNIQUE(document_id, snapshot_hash)`):
  re-ejecutar no vuelve a descargar ni duplica.

Variables de entorno: `INGEST_MIN_INTERVAL_SECONDS`, `INGEST_MAX_RETRIES`,
`INGEST_BACKOFF_BASE_SECONDS`, `INGEST_BACKOFF_CAP_SECONDS`,
`INGEST_HTTP_TIMEOUT_SECONDS`, `INGEST_USER_AGENT`.

## Uso

```bash
# 1. Cargar el catálogo de fuentes (incluye ine_datos_abiertos con su licencia)
docker compose --profile tools run --rm ingest \
  python -m datamaps_ingest.cli catalog-load

# 2. Ver el catálogo de tablas/series INE
docker compose --profile tools run --rm ingest \
  python -m datamaps_ingest.cli ine-catalog

# 3. Ingerir (todo, o por indicador/id; --nult limita a los N últimos periodos)
docker compose --profile tools run --rm ingest \
  python -m datamaps_ingest.cli ine-ingest                 # toda la serie
docker compose --profile tools run --rm ingest \
  python -m datamaps_ingest.cli ine-ingest --indicador pib --nult 8
```

## Añadir una fuente/indicador nuevo

1. Si es indicador nuevo, añádelo a `indicadores.indicador` (semilla en la migración).
2. Añade una fila a `ingest/catalogs/series_catalog.csv` con
   `source_id=ine_datos_abiertos`:
   - `tipo=tabla` (preferido, 1 llamada = muchas series) o `tipo=serie` (cuando la
     tabla no sirve datos por `DATOS_TABLA`, p.ej. Contabilidad Nacional CNTR).
   - `serie_externa` = id de tabla o `COD` de serie; `indicador`, `periodicidad`, `unidad`.
   - `nivel_filtro` (opcional): si se indica (`municipio`, `provincia`…), solo se
     publican las series de ese nivel; las de otros niveles (p.ej. secciones
     censales y distritos del ADRH) se omiten limpiamente.
3. `series-ingest --source ine_datos_abiertos --serie <serie_externa>`.

Para dar de alta un **proveedor nuevo** (no una serie más del INE), ver
[`arquitectura-ingesta-normalizacion.md`](./arquitectura-ingesta-normalizacion.md)
§ *Añadir una fuente de series*.

La detección territorial (`sources/ine.py::_classify_territory`) deriva
nivel + código INE de la variable territorial de la serie. Las series sin
territorio resoluble no se pierden: van a `staging.unmapped_raw_records`.

## Notas y límites

- **No existe PIB municipal** oficial en España (la Contabilidad Regional llega a
  provincia/CCAA, y ni siquiera está en este subconjunto de la API). El dato
  económico **a nivel municipio** es la **renta** (Atlas ADRH): renta neta/bruta
  media y mediana por persona/hogar. Se ingiere con `indicador=renta` desde 54
  tablas provinciales (`DIST-SECC-MUN`) con `nivel_filtro=municipio`
  → ~430 k observaciones en ~8.130 municipios (2015–2023).
- **Contabilidad Regional** (PIB por CCAA) **no está** en este subconjunto de la
  API (`OPERACIONES_DISPONIBLES` expone las 86 operaciones coyunturales). El PIB
  nacional se trae por `DATOS_SERIE`. PIB regional vendrá por otra vía/fuente.
- **Presupuestos** no son INE: vendrán de Hacienda (ya catalogada) por el mismo
  pipeline (capturer → raw → indicadores), reutilizando `net.PoliteSession`.
- La capa de explotación (web) debe mostrar la atribución (`v_observacion.atribucion`)
  cuando `atribucion_requerida = true`.
