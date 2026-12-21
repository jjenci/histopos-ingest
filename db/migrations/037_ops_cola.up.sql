-- Esquema `ops`: la cola de ejecución que separa "pedir" de "ejecutar".
--
-- La app web nunca ejecuta procesos: inserta una fila en `ops.job` y el worker
-- de este repo (`cli ops-worker`) la reclama y lanza el subcomando. Así la web
-- no necesita el socket de Docker ni credenciales de fuente, y la capacidad de
-- ejecución queda en un único sitio auditable.
--
-- La barrera de seguridad real NO está aquí: está en la lista blanca cerrada de
-- `datamaps_ingest/worker.py`, que construye el argv él mismo a partir de `args`
-- y rechaza cualquier clave o valor que no encaje. `ops.comando` es solo el
-- contrato que la UI usa para pintar el formulario de lanzamiento; si alguien
-- inserta una fila a mano con un comando desconocido, el worker la falla.

CREATE SCHEMA ops;

COMMENT ON SCHEMA ops IS
    'Plano de control: cola de jobs, su log y el registro de adaptadores. '
    'La app web escribe aquí (encolar/cancelar); el worker de datamaps-ingest ejecuta.';

-- ── Catálogo de comandos lanzables ───────────────────────────────────────────

CREATE TABLE ops.comando (
    clave        text PRIMARY KEY CHECK (clave ~ '^[a-z][a-z0-9-]*$'),
    label        text NOT NULL,
    descripcion  text NOT NULL DEFAULT '',
    categoria    text NOT NULL
                 CHECK (categoria IN ('catalogo','series','geo','elecciones','mantenimiento')),
    -- [{nombre, flag, tipo, requerido, opciones, default, ayuda}] — solo para la UI.
    params       jsonb NOT NULL DEFAULT '[]',
    escribe      boolean NOT NULL DEFAULT true,
    timeout_s    integer NOT NULL DEFAULT 3600 CHECK (timeout_s BETWEEN 10 AND 86400),
    concurrente  boolean NOT NULL DEFAULT false,
    orden        integer NOT NULL DEFAULT 100,
    activo       boolean NOT NULL DEFAULT true
);

COMMENT ON COLUMN ops.comando.escribe IS
    'Si toca la BD. Los de solo lectura la UI los lanza sin diálogo de confirmación.';
COMMENT ON COLUMN ops.comando.concurrente IS
    'Si admite dos instancias a la vez. Los que escriben en la misma fuente, no.';

-- ── La cola ──────────────────────────────────────────────────────────────────

CREATE TABLE ops.job (
    id                bigserial PRIMARY KEY,
    comando           text NOT NULL REFERENCES ops.comando(clave),
    args              jsonb NOT NULL DEFAULT '{}',
    estado            text NOT NULL DEFAULT 'queued'
                      CHECK (estado IN ('queued','claimed','running',
                                        'succeeded','failed','cancelled','timeout')),
    prioridad         smallint NOT NULL DEFAULT 5 CHECK (prioridad BETWEEN 1 AND 9),
    origen            text NOT NULL DEFAULT 'web'
                      CHECK (origen IN ('web','cli','worker','cron')),
    solicitado_por    text NOT NULL DEFAULT 'web',
    -- Evita encolar dos veces lo mismo mientras el primero sigue vivo.
    dedupe_key        text,
    worker_id         text,
    pid               integer,
    exit_code         integer,
    error_resumen     text,
    -- Desnormalizados para que el grid de la UI no tenga que tocar job_log.
    ultima_linea      text,
    lineas_log        integer NOT NULL DEFAULT 0,
    intentos          smallint NOT NULL DEFAULT 0,
    max_intentos      smallint NOT NULL DEFAULT 1,
    timeout_s         integer NOT NULL DEFAULT 3600,
    cancel_solicitado boolean NOT NULL DEFAULT false,
    resumen           jsonb,
    creado_en         timestamptz NOT NULL DEFAULT now(),
    iniciado_en       timestamptz,
    heartbeat_en      timestamptz,
    finalizado_en     timestamptz,
    CONSTRAINT ck_job_iniciado
        CHECK (estado NOT IN ('claimed','running') OR iniciado_en IS NOT NULL),
    CONSTRAINT ck_job_finalizado
        CHECK (estado NOT IN ('succeeded','failed','cancelled','timeout')
               OR finalizado_en IS NOT NULL)
);

COMMENT ON TABLE ops.job IS
    'Una fila = una ejecución. Es la unidad que agrupa los N normalization_runs '
    'que produce un comando (staging.normalization_runs.job_id).';
COMMENT ON COLUMN ops.job.args IS
    'Argumentos por nombre. NUNCA se interpola en una shell: worker.construir_argv '
    'los valida contra la lista blanca y construye el argv como lista.';
COMMENT ON COLUMN ops.job.heartbeat_en IS
    'Lo refresca el worker mientras el hijo vive. Si se queda atrás, el reaper '
    'marca el job como failed: sin esto un docker restart deja zombis eternos.';

-- Exactamente el índice del SELECT ... FOR UPDATE SKIP LOCKED del worker.
CREATE INDEX ix_job_cola ON ops.job (prioridad, creado_en) WHERE estado = 'queued';
CREATE INDEX ix_job_activos ON ops.job (heartbeat_en) WHERE estado IN ('claimed','running');
CREATE INDEX ix_job_recientes ON ops.job (creado_en DESC);
CREATE INDEX ix_job_comando ON ops.job (comando, creado_en DESC);
CREATE UNIQUE INDEX ux_job_dedupe ON ops.job (dedupe_key)
    WHERE dedupe_key IS NOT NULL AND estado IN ('queued','claimed','running');

-- ── El log, en tabla aparte ──────────────────────────────────────────────────
--
-- Append-only y con cursor por id: la UI hace tail incremental con
-- `WHERE job_id=$1 AND id > $cursor` en vez de releer un `text` que crece, y
-- Postgres no reescribe una fila cada vez que llega una línea.

CREATE TABLE ops.job_log (
    id      bigserial PRIMARY KEY,
    job_id  bigint NOT NULL REFERENCES ops.job(id) ON DELETE CASCADE,
    ts      timestamptz NOT NULL DEFAULT now(),
    stream  text NOT NULL CHECK (stream IN ('stdout','stderr','sys')),
    linea   text NOT NULL
);

CREATE INDEX ix_job_log_cursor ON ops.job_log (job_id, id);

-- ── Qué fuentes tienen adaptador Python ──────────────────────────────────────
--
-- `raw.raw_sources` sabe qué fuentes están catalogadas (22), pero no cuáles
-- sabemos ingerir (7). Esa diferencia solo vive hoy en el dict SOURCES de
-- indicadores.py. `cli adapters-sync` la vuelca aquí y así el embudo
-- catalogadas → con adaptador → con series es una query, no folclore.

CREATE TABLE ops.adaptador (
    source_id              text PRIMARY KEY
                           REFERENCES raw.raw_sources(source_id) ON DELETE CASCADE,
    modulo                 text NOT NULL,
    clase                  text NOT NULL,
    parser_version         text NOT NULL,
    mapping_version        text NOT NULL,
    soporta_descubrimiento boolean NOT NULL DEFAULT false,
    actualizado_en         timestamptz NOT NULL DEFAULT now()
);

-- ── Mantenimiento ────────────────────────────────────────────────────────────

CREATE FUNCTION ops.purgar(dias integer DEFAULT 30) RETURNS bigint
LANGUAGE plpgsql AS $$
DECLARE borrados bigint;
BEGIN
    -- job_log cae por CASCADE.
    WITH del AS (
        DELETE FROM ops.job
         WHERE estado IN ('succeeded','failed','cancelled','timeout')
           AND finalizado_en < now() - make_interval(days => dias)
        RETURNING 1
    )
    SELECT count(*) INTO borrados FROM del;
    RETURN borrados;
END;
$$;

COMMENT ON FUNCTION ops.purgar IS
    'Borra jobs terminados con más de N días. Se invoca por el comando ops-purge, '
    'que está en la propia cola: el mantenimiento se agenda como un job más.';

-- ── Semilla del catálogo de comandos ─────────────────────────────────────────
--
-- Debe mantenerse en paralelo con worker.COMANDOS. El test
-- test_worker.py::test_catalogo_sql_y_lista_blanca_coinciden falla si divergen.

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('ping', 'Comprobar conexión', 'SELECT version() y PostGIS_Version(). Diagnóstico.',
     'mantenimiento', '[]', false, 60, true, 10),

    ('catalog-validate', 'Validar catálogo de fuentes',
     'Comprueba cabecera, licencias, URLs y prioridades del CSV de fuentes. No toca la BD.',
     'catalogo', '[]', false, 120, true, 20),

    ('catalog-load', 'Cargar catálogo de fuentes',
     'Upsert de las fuentes del CSV en raw.raw_sources. No toca ingestion_status.',
     'catalogo', '[]', true, 300, false, 21),

    ('series-catalog', 'Listar catálogo de series',
     'Vuelca las series catalogadas, opcionalmente de una fuente.',
     'series', '[{"nombre":"source","flag":"--source","tipo":"enum_fuente","requerido":false,"ayuda":"Limitar a una fuente"}]',
     false, 120, true, 30),

    ('series-validate', 'Validar unidades de series',
     'Detecta conflictos de unidad canónica entre series del mismo indicador.',
     'series', '[]', false, 120, true, 31),

    ('series-discover', 'Descubrir series de una fuente',
     'S0: enumera lo que publica el proveedor y escribe un CSV de propuesta. No publica nada.',
     'series', '[{"nombre":"source","flag":"--source","tipo":"enum_fuente","requerido":true,"ayuda":"Fuente con descubrimiento"},{"nombre":"grupo","flag":"--grupo","tipo":"str","requerido":false},{"nombre":"solo_nuevas","flag":"--solo-nuevas","tipo":"bool","requerido":false}]',
     false, 1800, false, 32),

    ('series-ingest', 'Ingerir series',
     'Captura, normaliza y publica las series catalogadas de una fuente.',
     'series', '[{"nombre":"source","flag":"--source","tipo":"enum_fuente","requerido":true,"ayuda":"Fuente a ingerir"},{"nombre":"indicador","flag":"--indicador","tipo":"str","requerido":false,"ayuda":"Limitar a un indicador"},{"nombre":"serie","flag":"--serie","tipo":"str","requerido":false,"ayuda":"Limitar a una serie externa"},{"nombre":"nult","flag":"--nult","tipo":"int","requerido":false,"ayuda":"Solo los N últimos periodos (INE)"}]',
     true, 7200, false, 33),

    ('ingest-geo', 'Ingerir geometrías de España',
     'CCAA, provincias y municipios desde es-atlas (TopoJSON).',
     'geo', '[]', true, 1800, false, 40),

    ('ingest-seccionado', 'Ingerir seccionado censal',
     'Secciones censales del INE (shapefile ~65 MB).',
     'geo', '[{"nombre":"anio","flag":"--anio","tipo":"int","requerido":false,"default":2023}]',
     true, 3600, false, 41),

    ('ingest-23j', 'Ingerir las generales del 23J 2023',
     'Atajo de ingest-congreso para la convocatoria 2023-07, que descarga los DAT.',
     'elecciones', '[{"nombre":"mesas","flag":"--mesas","tipo":"bool","requerido":false,"default":true}]',
     true, 7200, false, 49),

    ('ingest-congreso', 'Ingerir una elección al Congreso',
     'Una convocatoria concreta desde los DAT del Ministerio del Interior.',
     'elecciones', '[{"nombre":"anio","flag":"--anio","tipo":"int","requerido":true},{"nombre":"mes","flag":"--mes","tipo":"int","requerido":true},{"nombre":"mesas","flag":"--mesas","tipo":"bool","requerido":false,"default":true}]',
     true, 7200, false, 50),

    ('ingest-all-congreso', 'Ingerir todas las elecciones pendientes',
     'Itera las convocatorias que faltan. Continúa si una falla.',
     'elecciones', '[{"nombre":"mesas","flag":"--mesas","tipo":"bool","requerido":false,"default":true}]',
     true, 28800, false, 51),

    ('bootstrap', 'Bootstrap completo',
     'Encadena ingest-geo, ingest-seccionado e ingest-23j. Para una BD vacía.',
     'mantenimiento', '[]', true, 28800, false, 5),

    ('adapters-sync', 'Sincronizar adaptadores',
     'Vuelca el registro SOURCES de Python a ops.adaptador.',
     'mantenimiento', '[]', true, 120, false, 60),

    ('ops-purge', 'Purgar jobs antiguos',
     'Borra jobs terminados con más de N días, con su log.',
     'mantenimiento', '[{"nombre":"dias","flag":"--dias","tipo":"int","requerido":false,"default":30}]',
     true, 300, false, 61);
