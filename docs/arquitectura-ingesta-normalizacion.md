# Arquitectura de ingesta y normalización

> Documento canónico de la **tubería de datos**: cómo se descubren, capturan,
> interpretan, normalizan, validan y publican datos externos hacia el modelo
> canónico, de forma autónoma, legal, trazable y versionada.
>
> Complementa a la documentación de la web
> ([jjenci/histopos](https://github.com/jjenci/histopos)): stack y runtime, y modelo de
> datos. El esquema `raw`/`staging` que sostiene todo esto es el de la migración
> `007_raw_staging_lineage`.
>
> Es un documento de **diseño**: describe la tubería completa, incluidas piezas que aún
> no están construidas. Qué existe y qué falta está en el §9.

## 0. Principios de diseño

1. **Ningún agente escribe en tablas canónicas.** Toda fuente deja primero
   evidencia en `raw.*` y una *propuesta* en `staging.*`. La promoción a
   canónico es un paso explícito y reversible. (Ya es la "regla de oro" de la
   migración 007.)
2. **La IA interpreta; el código determinista ejecuta.** La IA es cara y no
   reproducible fila a fila. Se usa para *generar artefactos versionados*
   (parsers, mapeos, propuestas de esquema) y para el *residual difícil*; el
   bucle masivo lo corre código Python barato y repetible.
3. **Dos planos, dos carriles de cómputo.** Plano de control (catálogo +
   vigilancia + planificación) separado del plano de datos (la tubería).
   Carril determinista (Python, cron, sin coste de IA) separado del carril IA
   (un LLM ejecutado sin interfaz, con presupuesto de uso limitado).
4. **Trazabilidad como invariante, no como log.** Cada fila normalizada apunta
   a `source_id → snapshot_id → run_id → mapping_version`. Si no se puede
   reconstruir el origen de un dato, es un bug.
5. **Licencia antes que dato.** Una fuente no pasa a `active` sin licencia
   trazable; un registro no se publica sin evidencia de licencia. La atribución
   viaja hasta la capa de explotación.
6. **Autonomía con freno humano configurable.** Por defecto se automatiza al
   máximo lo de bajo riesgo (fuentes oficiales, cambios menores) y se exige
   revisión humana para cambios estructurales o de alto impacto.

---

## 1. Capas de datos (el "qué")

```
  Fuentes externas (web, API, ficheros, RSS)
        │
        ▼
  ┌───────────────┐   raw.*  — evidencia inmutable, 1 fila = 1 hecho de captura
  │  RAW LAKE     │   raw_sources · raw_documents · raw_snapshots ·
  │  (bruto)      │   raw_license_evidence   + blobs en disco (storage_uri)
  └───────────────┘
        │  parseo + interpretación (versionada)
        ▼
  ┌───────────────┐   staging.* — propuestas, NO verdad todavía
  │  STAGING      │   normalization_runs · normalization_artifacts ·
  │  (propuestas) │   normalized_records · unmapped_raw_records
  └───────────────┘
        │  validación + revisión + publicación (idempotente, auditada)
        ▼
  ┌───────────────┐   indicadores.*  el dato genérico (indicador × ubicación ×
  │  CANÓNICA     │                  periodo × serie)
  │  (verdad)     │   geo.* world.*  el eje ubicación
  │               │   elections.*    dominio especializado
  │               │   public.entities/relationships + audit_log
  └───────────────┘
        │
        ▼
  Explotación: API web, vistas read-only, exports (con atribución embebida)
```

| Capa | Esquema | Inmutable | Quién escribe | Qué guarda |
|---|---|---|---|---|
| Raw lake | `raw.*` + blobs | Sí (snapshots) | Capturer | El byte original + su contexto legal y de procedencia |
| Staging | `staging.*` | No (versionado) | Normalizer (parser/IA) | Interpretaciones propuestas y su justificación |
| Canónica | `indicadores/geo/world/elections/public` | Soft-delete + audit | Publisher | El dato bueno, equiparable entre fuentes |

El **registro de no-normalizables** es
`staging.unmapped_raw_records` (motivo, puntero al raw, muestra, `reviewed`).

---

## 2. Roles de agente y separación de privilegios (el "quién")

La migración 007 ya nombra los roles en `agent_kind` / `run_kind`. Los fijamos
como cuatro roles con **permisos mínimos a tres niveles** (SO + FS + BD):

| Rol | Carril | Lee | Escribe | Red | Secretos API | Rol Postgres |
|---|---|---|---|---|---|---|
| **Capturer** (recolector) | Determinista (Python) | catálogo | `raw.*` + blobs | **Sí** | **Sí** | `app_capturer` |
| **Parser** | Determinista (Python) | `raw.*` | `staging.*` | No | No | `app_normalizer` |
| **Interpreter** (IA) | IA (LLM sin interfaz) | `raw.*` (snapshots), muestras | `staging.normalization_artifacts` (mapeos/propuestas) | Solo WebSearch/WebFetch para *entender*, no para capturar masivo | **No** | `app_normalizer` (RO sobre raw) |
| **Publisher** | Determinista (Python) | `staging.*` validado | canónica + `audit_log` | No | No | `app_publisher` |

**Por qué esta separación da a cada agente un entorno de permisos mínimo:**

- El **Capturer** es el único con red y **claves de API**. Es código
  determinista (no LLM), así que las credenciales nunca entran en el contexto de
  un modelo: las cuentas y accesos a las APIs viven en un sitio que solo lee el
  recolector → §5.
- El **Interpreter (IA)** ve los snapshots ya capturados pero **no tiene
  credenciales ni acceso de escritura a canónica**. Aunque el prompt se
  envenenara, su daño máximo es proponer un mapeo malo, que el validador y/o el
  humano rechazan.
- El enforcement real es **doble**: el perfil de ejecución del agente
  (deny-list + sandbox de SO) **y** los `GRANT` de Postgres por rol. El FS sin la
  BD no basta; la BD es la que impide que el normalizador toque canónica.

### Roles de Postgres a crear (pendiente)

```sql
-- app_capturer:  INSERT/SELECT en raw.*; NADA de staging/canónica
-- app_normalizer: SELECT raw.*; INSERT/UPDATE staging.*; SELECT canónica (solo FK lookups)
-- app_publisher:  SELECT staging.*; INSERT/UPDATE/soft-delete canónica; INSERT audit_log
-- app_explore:    SELECT en vistas de explotación; nada más
-- app_migrate:    DDL (solo para migraciones, no para runtime)
```

Cada worker recibe su **DSN propio** (usuario distinto) por variable de entorno.
El DSN del publisher nunca está disponible en el carril de captura ni en el de IA.

**Primer rol hecho: `app_web` (migración 148).** No es ninguno de los cinco de arriba:
es el de la web, que hasta la 148 compartía rol con la ingesta. Lee todo lo canónico y solo escribe lo inventariado (`analysis.*`,
`meta.*`, encolar y cancelar en `ops.job`, tres columnas de `raw.raw_sources`, las
evidencias de licencia, `staging.unmapped_raw_records.reviewed`, el grafo y las
excepciones de `/admin`, columna a columna); la gestión de territorios de la 132 corre
en funciones `SECURITY DEFINER` para que no necesite escribir `geo.entidad*` ni
`world.*`. Contraseña y LOGIN, fuera de las migraciones. Matriz, verify y despliegue sin
corte en [`rol-app-web.md`](rol-app-web.md). Los roles de la ingesta
(`app_capturer`, `app_normalizer`, `app_publisher`, `app_explore`, `app_migrate`) siguen
pendientes; el worker y la ingesta conservan su rol.

---

## 3. La tubería por etapas (el "cómo")

Cada etapa declara: entrada → salida → carril → trazabilidad que deja.

### S0 · Catálogo y descubrimiento
- **Entrada:** `ingest/catalogs/*.csv` → `raw.raw_sources` (vía `catalog-load`,
  ya implementado). Opcional: descubrir nuevos datasets vía `datos.gob.es`
  (DCAT) — fuente `datos_gob_catalogo` ya catalogada.
- **Descubrimiento por fuente (implementado):** las fuentes que publican un
  catálogo legible por máquina implementan `descubrir()` (protocolo opcional
  `pipeline.SupportsDiscovery`) y `series-discover --source <id>` vuelca lo
  disponible a un **CSV de propuesta** marcando qué series ya se ingieren.
  No decide nada: es el insumo del mapeo S4 y de la revisión humana. El CSV de
  propuesta no lleva columna `indicador`, así que cargarlo como catálogo de
  ingesta falla en vez de publicar algo sin decidir.
- **Salida:** filas en `raw_sources` (`ingestion_status` candidate→active).
- **Gate de licencia:** el `CHECK` ya impide `active` sin licencia real.
- **Carril:** determinista + revisión humana para pasar a `active`.

### S1 · Vigilancia / detección de cambios (polling + webhook + alarma)
**Implementado en la 146** (`vigilancia.py`, comando `watch`; detalle y contrato con la
app en [`vigilancia-watcher.md`](./vigilancia-watcher.md)).
- **Para cada fuente `active` con calendario**, el *watcher* comprueba si hubo
  cambios **sin descargar todo**. El calendario (`ops.calendario`, cuyo dueño es
  `catalogs/calendario_fuentes.csv`) dice cada cuánto y con qué método; no se
  deriva de `update_frequency`, que es texto libre. Métodos:
  1. `head`: cabeceras HTTP (**ETag**, **Last-Modified**, Content-Length) de un fichero.
  2. `api_fecha`: la fecha o el token de actualización que declara la API (INE,
     Eurostat, FMI), sin pedir la serie entera.
  3. `release`: los metadatos del release (Maddison en Dataverse), sin bajar el fichero.
  4. `reingesta`: sin sondeo, se encola la ingesta en cada vencimiento (fuentes pequeñas).
  5. `manual`: no se vigila; solo se calcula el retraso.
  Cada adaptador aporta su `huella()` (protocolo opcional `pipeline.SupportsWatch`).
  Webhooks/RSS (BOE, Congreso) quedan para cuando haya una fuente que los use.
- **Cambia respecto al diseño original:** la huella observada **no** se compara con
  `raw_snapshots.snapshot_hash`. Ese es el hash del blob *transcrito* (el Excel de
  Maddison, el XLS del SEPE y los JSON del Banco Mundial se archivan transcritos), y
  obtenerlo exige bajar la fuente, que es justo lo que el watcher evita. Se compara
  contra `ops.vigilancia.huella_ingerida`, que solo avanza cuando el job que el watcher
  encoló termina en `succeeded`.
- **Salida:** si no cambió → un `UPDATE` de dos fechas (no se gasta nada más). Si
  cambió → encola `series-ingest` con `origen='cron'`, deduplicado con la app.
- **Clasificación de cambio** (heurística determinista, sin IA): `baseline`
  (primera comprobación) `| sin_cambio | estructural | nuevos_datos |
  posible_rotura_parser`. `menor` y `correccion` están reservados en el `CHECK`
  pero aún no se distinguen: exigirían comparar valores, no huellas.
- **Gate S6:** `estructural` y `posible_rotura_parser` **nunca** encolan una
  ingesta: marcan `requiere_revision` y, si el adaptador sabe `descubrir`, encolan
  solo un `series-discover --solo-nuevas`. Una persona lo da por resuelto con
  `watch --source X --aceptar`.
- **Carril:** determinista, dentro del `ops-worker` (ver §4).

### S2 · Captura → raw lake
- El **Capturer** descarga el contenido y crea **un snapshot inmutable**:
  - blob a disco (`storage_uri`, p.ej. `data/raw/<source_id>/<hash>.<ext>`),
  - fila en `raw_snapshots` (`snapshot_hash`, `content_size_bytes`, `fetch_agent`,
    `agent_kind='capturer'`, `http_status`, `headers`, `content_sample`),
  - fila/upsert en `raw_documents` (URL, `license_at_retrieval`, `robots_policy`,
    `terms_url`),
  - si procede, `raw_license_evidence` (captura de la página de términos).
- **Idempotencia:** `UNIQUE (document_id, snapshot_hash)` → re-capturar lo mismo
  no duplica.
- **Cumplimiento:** respeta `robots.txt`, `User-Agent` identificable, rate-limit
  por dominio; prioriza API/descarga oficial sobre scraping (ya reflejado en las
  `notes` del catálogo).
- **Carril:** determinista.

### S3 · Parseo determinista
- Convierte el blob a **filas tipadas** según el `raw_format`
  (fixed-width MIR, TopoJSON, CSV/JSON/PC-Axis/SDMX…). Es el patrón ya presente
  en `ingest/sources/{mir,esatlas}.py`.
- Abre un `staging.normalization_runs` con `run_kind='parser'`,
  `parser_version`, `input_hash`. Vuelca filas crudas-tipadas como
  `normalization_artifacts(artifact_kind='parsed_rows')`.
- **Carril:** determinista. Un parser existente NO llama a la IA.

### S4 · Mapeo / normalización (aquí entra la IA, con cabeza)
La decisión arquitectónica central. Dos modos:

- **Mapeo conocido (camino feliz, 95% de las ejecuciones):** ya existe un
  *artefacto de mapeo versionado* (`mapping_version`) para esa fuente+formato.
  Código determinista aplica el mapeo a todas las filas → `normalized_records`.
  **Sin coste de IA.**
- **Mapeo nuevo o roto (S1 marcó `estructural`/`posible_rotura_parser`, o fuente
  nueva):** se encola una tarea para el **Interpreter IA**. El agente:
  1. lee el snapshot y una muestra de filas,
  2. **propone** un mapeo campo-a-campo y/o una propuesta de esquema
     (`artifact_kind in ('mapping','schema_proposal')`) con `confidence`,
  3. **no toca filas a escala**: produce el artefacto versionado que luego
     ejecuta el código.
  - `run_kind='ai_mapping'`, `model_name`, `prompt_version`, `mapping_version`.

> Resultado: la IA se paga **una vez por “forma de fuente”**, no por fila. Los
> mapeos quedan versionados y reproducibles; re-normalizar un histórico es
> re-ejecutar código, no re-pagar inferencia.

### S5 · Validación y calidad
- Reglas deterministas sobre `normalized_records`: fechas válidas,
  jurisdicción reconocida, totales coherentes (p.ej. votos ≤ censo),
  porcentajes en rango, FKs existentes (partido/territorio/elección).
- Resultado → `normalization_runs.validations` (jsonb) y
  `normalized_records.validation_status` (`valid`/`invalid`) +
  `validation_errors`.
- Lo que **no encaja** en el modelo va a `staging.unmapped_raw_records` con
  motivo, en vez de perderse o de romper la ejecución.
- **Carril:** determinista. (La IA puede ayudar a *triar* el bucket de
  no-normalizables periódicamente.)

### S6 · Revisión y gate de publicación
- `normalization_runs.status`: `proposed → validated → (rejected) → published`.
- **Auto-apply configurable** (`AUTO_APPLY_*`, default OFF salvo perfiles de
  confianza): fuente oficial + cambio `menor`/`nuevos_datos` + validación 100% OK
  + `confidence` alta → puede publicarse sin humano. Cambios `estructurales` o de
  alto impacto → **siempre** revisión humana.
- Interfaz de revisión: **implementada como `/ingesta/revision`** en la app
  (cola de `staging.unmapped_raw_records` con marcado de `reviewed`). Falta
  todavía el gate sobre runs (`approve`/`reject` de `normalization_runs`) y el
  `AUTO_APPLY`.
- **Carril:** humano + determinista.

### S7 · Publicación a canónica (idempotente, auditada)
- El **Publisher** toma `normalized_records` con `validation_status='valid'` y
  `run.status='validated'` y hace `upsert` idempotente a las tablas canónicas
  (mismo patrón `ON CONFLICT … DO UPDATE` que `load.py`).
- Marca `normalized_records.validation_status='published'`,
  `published_at`, `run.status='published'`.
- `audit_log` (ya particionado por año) registra el INSERT/UPDATE/DELETE.
- **Reversible:** soft-delete + audit + el snapshot raw permiten reconstruir o
  revertir. Lock/idempotencia para que dos publishers no apliquen el mismo set.

### S8 · Bucle de no-normalizables
- Job periódico que revisa `unmapped_raw_records` (`reviewed=false`): agrupa por
  patrón, y o bien dispara una tarea de IA para proponer extensión de mapeo, o
  lo marca para diseño de esquema.

---

## 4. Orquestación: dos carriles sobre una sola cola

La tubería no necesita un orquestador propio: el carril determinista vive en el
`ops-worker` de este repo y el carril IA se apoya en cualquier ejecutor de agentes
con presupuesto limitado.

```
        PLANO DE CONTROL                         PLANO DE DATOS
  ┌──────────────────────────┐
  │ ops-worker (tick 60 s)    │   S1: encola `watch` (DATAMAPS_WATCH_EVERY_MIN)
  │ cola ops.job              │   (determinista, NO gasta cuota de IA)
  │  · captura        S2      │──► raw.*           ┐
  │  · parseo         S3      │──► staging (parsed)│  ingest Python
  │  · publicación    S6/S7   │──► canónica        ┘  (datamaps_ingest)
  └──────────────────────────┘
              │  (solo lo que necesita interpretación)
              ▼
  ┌──────────────────────────┐
  │ Cola IA (tareas pendientes)│   (carril IA, con presupuesto de uso limitado)
  │  · agente "interpreter"   │──► staging.normalization_artifacts (mapeos)
  │  · agente "schema-design" │──► propuestas de esquema
  │  · agente "unmapped-triage"│──► revisa unmapped_raw_records
  │   ejecutor de agentes (LLM sin interfaz, perfil acotado)
  └──────────────────────────┘
```

**Dos tipos de "tarea":**
- **Worker determinista** = job de `ops.job` + comando del `cli.py`. Barato, frecuente,
  sin LLM. Hace S1–S3, S5, S7. Es el músculo.
- **Agente IA** = tarea en la cola del ejecutor de agentes, con el rol `interpreter`.
  Caro, esporádico, limitado por presupuesto. Hace S4 (mapeo nuevo/roto), S8 y
  diseño de esquema. Es el cerebro.

**Dónde corre el watcher (S1): en el `ops-worker`, no en un timer.** El worker ya es el
único proceso largo del sistema, ya reclama la cola y ya tiene un punto periódico (el
reaper, cada 60 s): ahí encola un `watch` con `origen='cron'` si
`DATAMAPS_WATCH_EVERY_MIN` está definida (sin definir, apagado). Un timer aparte
sería otro proceso que desplegar y vigilar. La
pasada es un job más de `ops.job`: su salida va a `ops.job_log`, se puede cancelar, y
la cola deduplica para que no haya dos a la vez. Un timer `systemd --user` sigue
siendo válido como alternativa (ejemplo en `vigilancia-watcher.md`).

Regla práctica: **un agente IA nunca hace lo que un parser ya sabe hacer.** Si
una fuente tiene `mapping_version` vigente y el snapshot encaja, va por código.

---

## 5. Secretos y credenciales de API

- **Dónde:** un único directorio fuera del árbol del repo (`chmod 700`), o un
  `secrets/sources.env` montado **solo** en el contenedor `ingest`. Una clave por
  fuente (`INE_API_KEY`, `ESIOS_TOKEN`, `CONGRESO_TOKEN`, …) y los DSN por rol
  (`CAPTURER_DSN`, `NORMALIZER_DSN`, `PUBLISHER_DSN`).
- **Quién lee:** el **Capturer** (código determinista) y el Publisher (su DSN).
- **Quién NO:** el agente IA. Su perfil de ejecución deniega la lectura de ese
  directorio, además de credenciales y claves SSH.
- **Mapeo fuente→credencial:** columna/JSON en `raw_sources` (p.ej.
  `metadata.auth_env = "ESIOS_TOKEN"`), nunca el secreto en BD ni en el catálogo.
- **Nunca** hardcodear secretos.

---

## 6. Trazabilidad y versionado (ya soportado por el esquema)

- **Procedencia completa de un dato canónico:** desde una fila publicada se
  reconstruye `normalized_records.source_pointer` → `run_id` →
  `snapshot_id` → `document_id` → `source_id` → blob original.
- **Versionado de normalización:** `mapping_version` + `prompt_version` +
  `parser_version`. Re-normalizar = nuevo `normalization_run` sobre el **mismo
  snapshot** con una versión de mapeo nueva; se puede *diffear* salida vieja vs
  nueva (`output_hash`) antes de re-publicar.
- **Quién/qué/cuándo/con qué modelo:** `raw_snapshots` y `normalization_runs`
  guardan `fetch_agent`/`agent_name`, `model_name`, timestamps: doble
  trazabilidad, de la recogida y de la interpretación.
- **Auditoría de publicación:** `audit_log` particionado.

---

## 7. Cumplimiento legal (gates en el esquema)

1. Fuente no `active` sin licencia real (CHECK en `raw_sources`).
2. Captura registra `license_at_retrieval`, `robots_policy`, `terms_url`.
3. `raw_license_evidence` guarda la prueba (texto + URL + fecha).
4. Publicación propaga `attribution_required` → la capa de explotación muestra la
   atribución. Prioridad API/descarga oficial sobre scraping.

---

## 8. ¿Una aplicación de captura y otra de interpretación, o la misma?

**La misma base de código y runtime, con etapas y privilegios separados.**

- **Un solo paquete** (`datamaps_ingest`) con subcomandos por etapa. Comparten
  catálogo, helpers de BD y modelo de trazabilidad: no se duplica lógica ni se
  mantienen dos esquemas.
- **Separación donde importa:** procesos distintos por etapa + **roles de
  Postgres distintos** + secretos solo en el carril de captura. Da el
  aislamiento sin el coste de dos aplicaciones.
- **La interfaz de operación no es una segunda aplicación:** es la sección
  `/ingesta` de la web. La frontera está en la cola: la web **encola** en
  `ops.job` y **el worker de este repo ejecuta**, con lista blanca cerrada en
  código. Se evita un segundo stack completo (auth, diseño, despliegue) sin dar
  a la web capacidad de ejecución. Desde la migración 148 la separación de
  escritura la impone además la BD con el rol `app_web`
  ([`rol-app-web.md`](rol-app-web.md)).

---

## 8.1 Añadir una fuente de series (el camino corto)

Para datos numéricos de series (INE, FMI, y los proveedores que vengan) las
etapas S2/S3/S5/S7 están implementadas **una sola vez** en
`ingest/datamaps_ingest/pipeline.py::run_ingest`: gate de licencia, blob
inmutable, `raw_documents`, `raw_snapshots`, `normalization_runs`, upserts
idempotentes a `indicadores.*` y cierre del run con sus contadores.

Una fuente concreta solo aporta las **tres cosas que de verdad cambian** entre
proveedores, implementando el protocolo `pipeline.SeriesSource`:

| Método | Responsabilidad |
|---|---|
| `fetch(session, entry, opciones)` | Cómo se descarga el recurso (URL, protocolo, paginación) |
| `parse(payload, entry)` | Cómo se lee el payload → `list[Serie]` canónicas. **No filtra.** |
| `admitir(serie, entry, ctx)` | Política: `publicar` / `filtrar` / `no_mapeable` |
| `preparar_ctx(conn)` | Datos de BD que la política necesita, cargados una vez por run |

`filtrar` y `no_mapeable` **no son lo mismo**, y la distinción es deliberada:

- **`filtrar`** = la serie está bien clasificada pero fuera de alcance (agregados
  del WEO como *World* o *Euro area*; secciones censales cuando solo queremos
  municipios). Se cuenta y se descarta, sin ruido.
- **`no_mapeable`** = deberíamos saber colocarla y no sabemos. Deja rastro en
  `staging.unmapped_raw_records` para el bucle S8. Mandar aquí lo que solo está
  fuera de alcance inunda el bucket y lo vuelve inútil.

**Receta completa para un proveedor nuevo:**

1. `sources/<proveedor>.py` — cliente + parser puros (sin BD), produciendo
   dataclasses que cumplan el protocolo `pipeline.Serie`.
2. Una clase en `indicadores.py` implementando `SeriesSource`, registrada en `SOURCES`.
3. Fila en `catalogs/phase1_spain_sources.csv` **con su licencia** (sin ella el
   gate aborta antes de escribir nada).
4. Filas en `catalogs/series_catalog.csv` con ese `source_id`.

Sin tocar el pipeline ni el CLI: `series-ingest --source <id>` ya funciona.
El test `test_series_catalog.py::test_toda_fuente_del_catalogo_tiene_adaptador`
falla si catalogas series de una fuente cuyo adaptador falta.

---

## 9. Qué ya existe vs qué falta (plan incremental)

| Pieza | Estado | Siguiente paso |
|---|---|---|
| Esquema `raw`/`staging`/lineage | ✅ migración 007 | — |
| Catálogo de fuentes + carga | ✅ `catalog.py`, CSV de fuentes | añadir `metadata.auth_env` |
| Parsers por fuente | ✅ `mir.py`, `esatlas.py` | generalizar interfaz `Source` (electorales) |
| **Driver genérico de series + interfaz `SeriesSource`** | ✅ `pipeline.py` (§8.1) | — |
| **Catálogo unificado de series** | ✅ `catalogs/series_catalog.csv` | — |
| **Unidad canónica + factor de conversión** | ✅ `unidad_canonica`/`factor_canonico` + `series-validate` | resolver el conflicto de `pib` |
| **Escritura de observaciones por lotes** | ✅ `executemany` (×1,6 medido) | — |
| **Descubrimiento S0 por fuente** | ✅ `series-discover` (FMI: 132 indicadores) | implementar `descubrir()` en INE |
| **Prompt de mapeo versionado (S4)** | ✅ `ingest/prompts/imf_mapping_v1.md` | ejecutarlo y revisar la propuesta |
| Carga idempotente a canónica | ✅ `load.py` | mover a etapa "publish" |
| **Cola de ejecución `ops.job` + worker** | ✅ migración 037, `ops.py`, `worker.py` | — |
| **Los fallos dejan rastro (`run.status='failed'`)** | ✅ `RunLogger` en canal lateral | — |
| **Agrupación por ejecución (`runs.job_id`)** | ✅ migración 038, decorador `@con_job` | — |
| **`ingestion_status` con dueño** | ✅ migración 039 (lo gobierna `/ingesta`) | — |
| **Metamodelo `meta.*` + CRUD** | ✅ migraciones 040-041, `meta-sync` | absorber `geo.nivel` cuando esté rodado |
| **UX de operación (`/ingesta` en la app)** | ✅ procesos, datos, linaje, modelo | — |
| **Procedencia de elecciones y geometrías** | ✅ migración 042 (`eleccion.source_id`, `nivel.geom_source_id`) | falta el enlace a **snapshot**: hoy dicen de qué fuente vienen, no de qué captura concreta |
| **Roles de Postgres por agente** | ⚠️ `app_web` hecho (migración 148, [`rol-app-web.md`](rol-app-web.md)); los de la ingesta, no | dar el LOGIN y pasar la web a `DATABASE_URL_WEB`; luego los roles de la ingesta |
| **Watcher (S1) vigilancia + calendario** | ✅ migración 146, `vigilancia.py`, `watch`; huella en INE, Eurostat, Maddison, SEPE y FMI-WEO | `huella()` en el resto de adaptadores; distinguir `menor`/`correccion`; columnas «toca el» y «vencida» en la matriz de la app |
| **Fuentes de fronteras con interpretación propia** | ✅ migración 160, `hist_fuentes.py`, `hist-*-sync`; aislamiento impuesto por la BD (`scripts/verify_fronteras_hist.sql`); el watcher solo avisa, nunca encola | una herramienta para revisar `staging.hist_identidad_propuesta` (las decisiones firmes ya tienen `catalogs/hist_identidad_revisada.csv`, por referencias estables) |
| **Capturer genérico (S2) snapshots** | ⚠️ parcial (fetchers ad-hoc) | escribir a `raw_snapshots`/blobs |
| **Etapa normalize/validate/publish desacoplada** | ⚠️ mezclada en `load` | subcomandos + `normalization_runs` |
| **Agente IA "interpreter" (S4)** | ❌ | perfil de ejecución acotado + cola de tareas |
| **Gate de revisión + auto-apply** | ⚠️ revisión humana en `/ingesta/revision` | falta `approve`/`reject` sobre runs y el `AUTO_APPLY` |
| **Secretos por fuente** | ❌ | `secrets/sources.env` + denegación en el perfil del agente IA |

**Orden recomendado:** (1) ~~rol `app_web`~~ (hecho, 148; falta darle LOGIN y cambiar
el DSN de la web), (2) ~~watcher S1 encolando en `ops.job`~~ (hecho, 146), (3) refactor de `load.py` en
`capture→parse→normalize→publish` escribiendo trazas en `staging`, (4) perfil +
tarea del agente interpreter para S4, (5) gate `approve`/`reject`.

---

## 10. Diagrama de extremo a extremo

```
 catálogo(S0) → watch(S1) ──cambió?──► capture(S2) → raw.*
                                            │
                                            ▼
                                        parse(S3) → staging(parsed)
                                            │
                          ┌─────────────────┴─── mapeo vigente? ──► aplicar mapeo (código)
                          │ no / roto                                      │
                          ▼                                               ▼
              interpreter IA (S4) → artefacto mapeo  ──────────►  normalized_records
                          │                                               │
                          ▼                                          validate(S5)
                 (residual) unmapped_raw_records (S8)                     │
                                                                    review/gate(S6)
                                                                         │ ok
                                                                         ▼
                                                                  publish(S7) → canónica + audit
                                                                         │
                                                                         ▼
                                                                 explotación (API/exports)
```
