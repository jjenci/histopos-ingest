# Vigilancia de fuentes y calendario de capturas (watcher S1)

Comprueba cada cierto tiempo, y **sin descargar la fuente entera**, si una fuente activa
ha publicado algo nuevo. Si hay datos nuevos, encola su `series-ingest` en `ops.job` con
`origen='cron'`. Si cambió la **forma** de lo publicado, no ingiere nada: marca la fuente
para revisión (gate S6). Implementa la etapa S1 de
[`arquitectura-ingesta-normalizacion.md`](./arquitectura-ingesta-normalizacion.md).

El watcher **solo lee la fuente y encola**. No escribe en canónica, no ingiere por sí
mismo y no usa IA.

## Piezas

| Pieza | Qué es | Dueño |
|---|---|---|
| `catalogs/calendario_fuentes.csv` | cada cuánto y con qué método se vigila cada fuente | la persona que edita el catálogo; lo carga `catalog-load` |
| `ops.calendario` | ese CSV en la BD | el CSV |
| `ops.vigilancia` | estado por fuente: última y próxima comprobación, huella, resultado, revisión | el watcher |
| `ops.vigilancia_evento` | historial append-only: solo cambios y errores, nunca `sin_cambio` | el watcher |
| `ops.v_calendario` | **contrato con la app** (ver abajo) | la migración 146 |
| `watch` | el comando (CLI y cola) | `vigilancia.py` |
| `huella()` | método opcional de cada adaptador (`pipeline.SupportsWatch`) | el adaptador |

`raw.raw_sources.update_frequency` **no se toca**: es texto libre y heterogéneo, y el
calendario no se deriva de él.

### El CSV

```
source_id,metodo,intervalo_dias,periodo_dias,gracia_horas,nota
sepe_paro_municipios,head,7,31,72,"HEAD de los dos CSV anuales más recientes…"
```

| Columna | Significado |
|---|---|
| `metodo` | `head` (cabeceras HTTP), `api_fecha` (fecha o token que declara la API), `release` (metadatos del release), `reingesta` (sin sondeo: se encola la ingesta en cada vencimiento) o `manual` (no se vigila; solo se calcula el retraso) |
| `intervalo_dias` | cada cuánto se **comprueba** (1 a 3660) |
| `periodo_dias` | cada cuánto **publica** la fuente. Vacío = irregular: no hay retraso que calcular |
| `gracia_horas` | margen antes de dar la fuente por vencida o retrasada (por defecto 24) |

`catalog-validate` comprueba que la fuente existe, que el método es válido, los rangos y que
el adaptador tiene con qué ejecutar el método (`huella()` para `head`/`api_fecha`/`release`,
un adaptador de series para `reingesta`). Si falta el fichero, da un error claro y no se
escribe nada. `catalog-load` no toca `ops.calendario.activo` (una persona puede pausar una
fuente) y retira lo que ya no está en el CSV.

## Contrato con la app: `ops.v_calendario`

**Una fila por fuente catalogada** (`raw.raw_sources`), tenga o no calendario. La app
puede unirla a su lista de fuentes por `source_id` sin perder filas.

| Columna | Tipo | Significado |
|---|---|---|
| `source_id` | text | |
| `metodo` | text | `head`, `api_fecha`, `release`, `reingesta`, `manual`; NULL si no hay calendario |
| `intervalo_dias` | int | cada cuánto se comprueba |
| `periodo_dias` | int | cada cuánto publica; NULL = irregular |
| `vigilada` | bool | calendario activo **y** `ingestion_status = 'active'` |
| `ultima_captura` | timestamptz | última `raw_snapshots.fetched_at` de la fuente (vía `raw_documents`) |
| `ultima_comprobacion` | timestamptz | la última vez que el watcher la miró |
| `proxima_comprobacion` | timestamptz | cuándo toca. Si nunca se comprobó, la fecha en que entró en el calendario. En `manual`, `ultima_captura + intervalo_dias` |
| `vencida` | bool | vigilada y `proxima_comprobacion + gracia_horas` ya pasó |
| `dias_vencida` | int | días desde `proxima_comprobacion` si está vencida; si no, NULL |
| `retraso_dias` | int | días desde la última captura **menos** `periodo_dias` (negativo = faltan días). NULL sin periodo o sin capturas |
| `ultimo_resultado` | text | `baseline`, `sin_cambio`, `menor`, `estructural`, `nuevos_datos`, `correccion`, `posible_rotura_parser`, `error`, `sin_soporte` |
| `ultimo_cambio_en` | timestamptz | la última vez que se detectó un cambio |
| `requiere_revision` | bool | el watcher pide que una persona mire la fuente |
| `motivo_revision` | text | por qué |
| `errores_consecutivos` | int | comprobaciones fallidas seguidas (0 si no hay) |
| `ultimo_error` | text | |
| `job_id` | bigint | último job que el watcher encoló para esta fuente |
| `estado_vigilancia` | text | ver abajo |

`estado_vigilancia` es el primero que se cumpla de esta lista, y es lo que debería pintar
la columna «toca el …»:

| Estado | Cuándo |
|---|---|
| `sin_calendario` | la fuente no está en `ops.calendario` |
| `pausada` | calendario desactivado o la fuente no está `active` |
| `revision` | `requiere_revision` |
| `error` | la última comprobación (o la ingesta que encoló) falló |
| `vencida` | tocaba comprobar y ya pasó la gracia |
| `retrasada` | con `periodo_dias`: lleva más sin capturarse que su periodo más la gracia |
| `al_dia` | nada de lo anterior |

La app solo **lee** esta vista. Un «comprobar ahora» es encolar un job `watch` con
`{"source": "<id>", "forzar": true}` (la lista blanca ya lo admite). La clave de dedupe de
la app para él es `watch:<id>`.

## Cómo decide

```
debidas ──► sondeo (huella) ──► clasificar ──► acción
```

1. **Qué toca.** Fuentes `active`, con calendario activo, método distinto de `manual`, con
   `huella()` (o `reingesta`), y con `proxima_comprobacion` vencida o nula. El motivo se
   imprime: «nunca comprobada», «vencida hace Nd», «forzada».
2. **Huella.** El adaptador devuelve una `Huella(valor, por_serie, forma, …)`. El `valor`
   es la huella de **toda la fuente**; la `forma` es la estructura de lo publicado.
3. **Resultado.**

   | Resultado | Cuándo | Acción |
   |---|---|---|
   | `baseline` | primera comprobación de una fuente que ya tiene capturas | se toma lo publicado como lo ya ingerido. **No encola** |
   | `sin_cambio` | `valor == huella_ingerida` | un `UPDATE` de última y próxima. Nada más |
   | `estructural` | cambió la `forma` | `requiere_revision`; `series-discover --solo-nuevas` si el adaptador sabe descubrir. **Nunca** una ingesta |
   | `posible_rotura_parser` | cambió el contenido y el último run falló en `etapa=parse` | igual que `estructural` |
   | `nuevos_datos` | cambió el contenido | `series-ingest --source X` |
   | `error` | HTTP, red o formato inesperado | `ultimo_http` y `ultimo_error`; backoff; no encola |
   | `sin_soporte` | `robots.txt` lo prohíbe, o el servidor no da validadores | se anota; no cuenta como error |

   `menor` y `correccion` están en el `CHECK` pero **no se distinguen todavía**.
4. **`huella_ingerida` solo avanza** cuando el job que el watcher encoló terminó en
   `succeeded`. Si terminó en `failed` o `timeout`, cuenta como un error (con backoff) y
   se reencola cuando toque otra vez. Un job cancelado a propósito se olvida sin contar.
   Mientras haya un `series-ingest` vivo, la fuente no se sondea.
5. **Primera pasada.** El `baseline` da por ingerido lo que hay sin poder comprobarlo. Si
   hay dudas, `watch --source X --forzar` encola la ingesta de todos modos.

### Revisiones

`requiere_revision` se pone con `estructural`, `posible_rotura_parser`, tres errores
seguidos y un recurso publicado que el catálogo no conoce. Mientras esté abierta, **no se
ingiere nada solo** (los cambios se anotan y se esperan). Los errores que la causaron se
cierran solos cuando la fuente vuelve a responder; el resto hay que cerrarlos:

```bash
watch --source ine_datos_abiertos --aceptar     # solo desde la terminal
```

`--aceptar` toma lo observado como referencia (forma y huella ingerida) y cierra la
revisión. No está en la lista blanca del worker: es una decisión de una persona. El
equivalente en SQL:

```sql
UPDATE ops.vigilancia
   SET forma = huella_detalle->>'forma_observada', huella_ingerida = huella,
       requiere_revision = false, motivo_revision = NULL
 WHERE source_id = 'ine_datos_abiertos';
```

### Backoff

Tras un error, la próxima comprobación es `intervalo × min(2^errores_previos, 8)`: el
primer error espera el intervalo normal, el segundo el doble, y a partir del cuarto ocho
veces. Con 3 errores seguidos se pide revisión. Un 403 del FMI o un 000 del MIR son un
resultado `error` más, no una excepción.

## Cola, idempotencia y ruido

- Los jobs son filas de `ops.job` con `estado='queued'`, `origen='cron'`,
  `solicitado_por='watch'` y `prioridad=7` (después de lo que se lanza a mano).
- La clave de dedupe es `<comando>:<fuente>` (`series-ingest:sepe_paro_municipios`), la
  **misma que usa la app**. El índice único parcial `ux_job_dedupe` (037) solo admite un
  job vivo por clave, así que dos pasadas seguidas, o una pasada y un clic en la UI, dejan
  uno solo.
- Cada dominio tiene su propia `PoliteSession` (rate-limit, backoff y User-Agent), en
  serie. `robots.txt` se consulta **una vez por dominio** y se guarda en memoria; si
  prohíbe la URL, el resultado es `sin_soporte`.
- Topes por pasada: `--max-encolados` (5 por defecto) y `--max-sondas` (25). Lo que no cabe
  queda vencido y se hace en la siguiente pasada.
- La salida del job va a `ops.job_log`; los jobs encolados se ven en la cola como
  cualquier otro; el historial de cambios y errores está en `ops.vigilancia_evento`.

## Dónde corre

El `ops-worker` encola un `watch` con `origen='cron'` cada `DATAMAPS_WATCH_EVERY_MIN`
minutos (se evalúa en el mismo punto que el reaper, cada 60 s). **Sin definir, está
apagado.** La clave de dedupe `watch:` evita dos pasadas a la vez. No hay que instalar
nada más. Para activarlo, descomentar la variable del servicio `worker` en
`docker-compose.yml` (360 minutos es razonable: casi todas las fuentes se comprueban cada
semana y `sin_cambio` no cuesta nada).

Alternativa con un timer de `systemd --user`, si algún día se prefiere sacarlo del worker:

```ini
# ~/.config/systemd/user/datamaps-watch.service
[Service]
Type=oneshot
WorkingDirectory=%h/datamaps-ingest
ExecStart=/usr/bin/docker compose run --rm ingest python -m datamaps_ingest.cli watch

# ~/.config/systemd/user/datamaps-watch.timer
[Timer]
OnCalendar=*-*-* 06:00:00
Persistent=true
[Install]
WantedBy=timers.target
```

## Qué mira cada adaptador

| Fuente | Método | Petición | Huella y forma |
|---|---|---|---|
| `ine_datos_abiertos` | `api_fecha` | `DATOS_TABLA/{id}?nult=1` o `DATOS_SERIE/{cod}?nult=1`, una por tabla o serie del catálogo | huella: `(COD, Fecha, Valor)` del último dato de cada serie. Forma: conjunto de `COD` por tabla |
| `eurostat_dissemination` | `api_fecha` | cada dataset filtrado + `lastTimePeriod=1` | huella: `updated` + último periodo. Forma: dimensiones no temporales y su tamaño (`geo` sin tamaño: varía con los datos) |
| `ggdc_mpd_2023` | `release` | metadatos Dataverse del DOI; el Excel **no se baja** | huella: checksum + versión + `releaseTime`. Forma: nombres de los ficheros |
| `sepe_paro_municipios` | `head` | HEAD de los dos CSV anuales más recientes y sonda del año siguiente | huella: `ETag \| Last-Modified \| Content-Length`. Un año nuevo publicado y no catalogado → `requiere_revision` |
| `imf_weo_2026_10` | `api_fecha` | `/indicators` del DataMapper, una petición | huella: `last-modified` por indicador. Forma: el informe (`source`) de cada indicador |

El WEO se ingiere por SDMX, pero se vigila con el catálogo del DataMapper (el SDMX no
publica una fecha barata). **Límite documentado:** el DataMapper sirve siempre el vintage
vigente. Cuando salga el siguiente WEO, el texto del informe cambia en todos los
indicadores y el watcher lo ve como `estructural` (no como datos nuevos), porque reingerir
esta fuente traería datos del vintage nuevo bajo el `source_id` del viejo. Lo correcto es
dar de alta la fuente del vintage nuevo (hay una guardia equivalente en `ImfSdmxSource`).

### Añadir `huella()` a un adaptador

```python
def huella(self, session, entradas) -> Huella:
    ...
    return Huella(metodo="api_fecha", valor=hash_huella(...), por_serie={...},
                  forma=forma_json({recurso: forma}), http_status=200)
```

- `session` ofrece `get` y `head` como `PoliteSession`; `entradas` son las filas de
  `series_catalog.csv` de la fuente.
- Haz **una petición por recurso** como mucho, y pide solo lo mínimo (último dato, cabeceras).
- Pon la `forma` como JSON `{recurso: forma}` (`forma_json`): añadir un recurso al catálogo
  no es un cambio estructural, y el watcher solo compara los recursos presentes en las dos
  observaciones.
- Un `4xx/5xx` déjalo subir (`requests.HTTPError`): el watcher lo registra con su código.
  Si el servidor no da con qué comparar, lanza `SinSoporte`.
- Añade la fuente a `calendario_fuentes.csv`; `catalog-validate` falla si el método no
  tiene `huella()` detrás.

## Qué no está verificado

Las huellas se probaron con **respuestas grabadas** (las fixtures de INE y Eurostat, y dos
escritas a mano para Dataverse y el FMI con el formato que el código ya parsea). Falta
comprobar con red real, antes de activar el tick:

- que el INE responde `nult=1` en `DATOS_TABLA` con el último dato de **todas** las series
  (y cuánto pesa la respuesta de las tablas municipales);
- que `lastTimePeriod=1` de Eurostat se acepta en los datasets del catálogo;
- que el SEPE responde a `HEAD` con ETag o Last-Modified (si no, saldrá `sin_soporte`) y que
  un año inexistente da 404 y no un 200 con HTML (hay un guardia para eso, pero no se ha visto);
- que el `robots.txt` de cada dominio no prohíbe estas rutas (si lo hiciera, `sin_soporte`);
- que el FMI no devuelve 403 al User-Agent del proyecto en `/indicators`.

`watch --dry-run --sondear` hace las lecturas sin escribir nada: es la forma de comprobarlo.
