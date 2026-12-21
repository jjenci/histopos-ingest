-- Watcher S1: calendario de capturas y vigilancia de fuentes.
--
-- Qué añade, todo en `ops` y sin tocar `raw.raw_sources` (en particular, sin
-- tocar `update_frequency`, que es texto libre y heterogéneo de los CSV):
--
--   1. ops.calendario        CONFIGURACIÓN. Cada cuánto se comprueba una fuente, con
--                            qué método y cada cuánto publica. Su dueño es el CSV
--                            `catalogs/calendario_fuentes.csv` (lo carga `catalog-load`).
--   2. ops.vigilancia        ESTADO. Lo escribe solo el comando `watch`: última y
--                            próxima comprobación, huella, resultado y revisión.
--   3. ops.vigilancia_evento HISTORIAL append-only: solo cambios y errores, nunca
--                            «sin cambio» (sería una fila por fuente y comprobación).
--   4. ops.v_calendario      CONTRATO CON LA APP. Una fila por fuente catalogada
--                            con su estado de vigilancia ya resuelto.
--   5. El comando `watch` en `ops.comando` (su par es worker.COMANDOS).
--
-- Sin asertos sobre datos ingeridos: una BD vacía pasa esta migración.
-- El `up` solo crea cosas nuevas y el `down` las retira todas.

-- ── 1. Calendario (configuración) ────────────────────────────────────────────

CREATE TABLE ops.calendario (
    source_id       text PRIMARY KEY
                    REFERENCES raw.raw_sources(source_id) ON DELETE CASCADE,
    -- Cómo se detecta que hay algo nuevo:
    --   head       cabeceras HTTP (ETag, Last-Modified, Content-Length) de un fichero
    --   api_fecha  la fecha o el token de actualización que declara la API
    --   release    la página/metadatos del release (el fichero ni se baja)
    --   reingesta  sin sondeo: se encola la ingesta en cada vencimiento (fuentes pequeñas)
    --   manual     no se vigila: solo se calcula el retraso para que alguien lo haga
    metodo          text NOT NULL
                    CHECK (metodo IN ('head','api_fecha','release','reingesta','manual')),
    -- Cada cuántos días se comprueba.
    intervalo_dias  integer NOT NULL CHECK (intervalo_dias BETWEEN 1 AND 3660),
    -- Cada cuántos días PUBLICA la fuente. NULL = irregular o desconocido (no hay retraso).
    periodo_dias    integer CHECK (periodo_dias IS NULL OR periodo_dias BETWEEN 1 AND 3660),
    -- Margen antes de dar la fuente por vencida o retrasada.
    gracia_horas    integer NOT NULL DEFAULT 24 CHECK (gracia_horas BETWEEN 0 AND 8760),
    activo          boolean NOT NULL DEFAULT true,
    nota            text NOT NULL DEFAULT '',
    creado_en       timestamptz NOT NULL DEFAULT now(),
    actualizado_en  timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE ops.calendario IS
    'Configuración de la vigilancia: método e intervalo por fuente. Dueño: '
    'catalogs/calendario_fuentes.csv, cargado por `catalog-load`. El estado vive en ops.vigilancia.';
COMMENT ON COLUMN ops.calendario.periodo_dias IS
    'Cada cuántos días publica la fuente. Con él se calcula el retraso '
    '(días desde la última captura menos este periodo). NULL = irregular.';

-- ── 2. Vigilancia (estado, dueño: el watcher) ────────────────────────────────

CREATE TABLE ops.vigilancia (
    source_id            text PRIMARY KEY
                         REFERENCES raw.raw_sources(source_id) ON DELETE CASCADE,
    ultima_comprobacion  timestamptz,
    proxima_comprobacion timestamptz,
    -- baseline        primera comprobación: se toma la huella como lo ya ingerido
    -- sin_cambio      la huella coincide con la ingerida
    -- menor           (reservado) cambio cosmético
    -- estructural     cambió la FORMA de lo publicado: requiere revisión humana
    -- nuevos_datos    contenido nuevo: se encola la ingesta
    -- correccion      (reservado) el dato publicado se corrigió
    -- posible_rotura_parser  cambió el contenido y la última ingesta falló en el parser
    -- error           la comprobación falló (HTTP, red, formato inesperado)
    -- sin_soporte     no se puede vigilar (robots.txt, sin validadores)
    ultimo_resultado     text
                         CHECK (ultimo_resultado IN ('baseline','sin_cambio','menor','estructural',
                                'nuevos_datos','correccion','posible_rotura_parser','error',
                                'sin_soporte')),
    -- Huella de lo observado en la última comprobación buena.
    huella               text,
    -- Forma ACEPTADA (la referencia contra la que se detecta lo estructural).
    forma                text,
    -- Huella de lo que ya está ingerido. Solo avanza cuando el job guardado termina bien.
    huella_ingerida      text,
    -- Huella por serie/recurso, forma observada y lo que haya dicho el adaptador.
    huella_detalle       jsonb NOT NULL DEFAULT '{}'::jsonb,
    -- Huella por la que se encoló el job de `job_id` (para promoverla al terminar).
    huella_encolada      text,
    ultimo_cambio_en     timestamptz,
    errores_consecutivos integer NOT NULL DEFAULT 0 CHECK (errores_consecutivos >= 0),
    ultimo_error         text,
    ultimo_http          integer,
    requiere_revision    boolean NOT NULL DEFAULT false,
    motivo_revision      text,
    -- Último job encolado por el watcher para esta fuente.
    job_id               bigint REFERENCES ops.job(id) ON DELETE SET NULL
);

COMMENT ON TABLE ops.vigilancia IS
    'Estado de la vigilancia por fuente. Lo escribe solo `watch`. Para que una persona dé por '
    'resuelta una revisión: forma=huella_detalle->>''forma_observada'', huella_ingerida=huella, '
    'requiere_revision=false (ver docs/vigilancia-watcher.md).';
COMMENT ON COLUMN ops.vigilancia.huella_ingerida IS
    'No se compara con raw_snapshots.snapshot_hash: ese es el hash del blob transcrito. '
    'Avanza solo cuando el job encolado (job_id) terminó en succeeded.';

CREATE INDEX ix_vigilancia_proxima ON ops.vigilancia (proxima_comprobacion);
CREATE INDEX ix_vigilancia_job ON ops.vigilancia (job_id) WHERE job_id IS NOT NULL;

-- ── 3. Historial (append-only) ───────────────────────────────────────────────

CREATE TABLE ops.vigilancia_evento (
    id               bigserial PRIMARY KEY,
    source_id        text NOT NULL REFERENCES raw.raw_sources(source_id) ON DELETE CASCADE,
    en               timestamptz NOT NULL DEFAULT now(),
    resultado        text NOT NULL,
    huella_anterior  text,
    huella_nueva     text,
    detalle          jsonb NOT NULL DEFAULT '{}'::jsonb,
    job_id           bigint REFERENCES ops.job(id) ON DELETE SET NULL
);

COMMENT ON TABLE ops.vigilancia_evento IS
    'Bitácora de la vigilancia: solo cambios y errores, nunca sin_cambio. Append-only.';

CREATE INDEX ix_vigilancia_evento_fuente ON ops.vigilancia_evento (source_id, en DESC);

-- ── 4. Vista de contrato con la app ──────────────────────────────────────────
--
-- Una fila por fuente catalogada (con o sin calendario: sin él, estado
-- 'sin_calendario' y el resto de campos del calendario a NULL).
-- La última captura sale de raw_snapshots vía raw_documents, como getFuentes de la app.
--
-- Orden de `estado_vigilancia`, el primero que se cumpla:
--   sin_calendario  la fuente no tiene fila en ops.calendario
--   pausada         calendario desactivado o la fuente no está 'active'
--   revision        el watcher pide que una persona mire (requiere_revision)
--   error           la última comprobación (o la ingesta que encoló) falló
--   vencida         tocaba comprobar y ya pasó la gracia
--   retrasada       con periodo_dias: lleva más sin capturarse que su periodo más la gracia
--   al_dia          nada de lo anterior

CREATE VIEW ops.v_calendario AS
WITH captura AS (
    SELECT d.source_id, max(sn.fetched_at) AS ultima_captura
      FROM raw.raw_documents d
      JOIN raw.raw_snapshots sn ON sn.document_id = d.id
     GROUP BY d.source_id
),
base AS (
    SELECT s.source_id,
           (c.source_id IS NOT NULL)                              AS con_calendario,
           c.metodo, c.intervalo_dias, c.periodo_dias, c.gracia_horas,
           (c.source_id IS NOT NULL AND c.activo
              AND s.ingestion_status = 'active')                  AS vigilada,
           cap.ultima_captura,
           v.ultima_comprobacion,
           -- Un manual no lo comprueba nadie: su «próxima» es desde la última captura.
           CASE WHEN c.metodo = 'manual'
                THEN coalesce(cap.ultima_captura, c.creado_en)
                     + make_interval(days => c.intervalo_dias)
                ELSE coalesce(v.proxima_comprobacion, c.creado_en)
           END                                                    AS proxima_comprobacion,
           v.ultimo_resultado, v.ultimo_cambio_en, v.requiere_revision, v.motivo_revision,
           v.errores_consecutivos, v.ultimo_error, v.job_id
      FROM raw.raw_sources s
      LEFT JOIN ops.calendario c ON c.source_id = s.source_id
      LEFT JOIN ops.vigilancia v ON v.source_id = s.source_id
      LEFT JOIN captura cap ON cap.source_id = s.source_id
),
calc AS (
    SELECT b.*,
           (b.vigilada
              AND b.proxima_comprobacion + make_interval(hours => b.gracia_horas) < now())
                                                                  AS vencida,
           CASE WHEN b.periodo_dias IS NOT NULL AND b.ultima_captura IS NOT NULL
                THEN floor(extract(epoch FROM now() - b.ultima_captura) / 86400)::integer
                     - b.periodo_dias
           END                                                    AS retraso_dias
      FROM base b
)
SELECT c.source_id,
       c.metodo,
       c.intervalo_dias,
       c.periodo_dias,
       c.vigilada,
       c.ultima_captura,
       c.ultima_comprobacion,
       c.proxima_comprobacion,
       c.vencida,
       CASE WHEN c.vencida
            THEN greatest(0, floor(extract(epoch FROM now() - c.proxima_comprobacion) / 86400))::integer
       END                                                        AS dias_vencida,
       c.retraso_dias,
       c.ultimo_resultado,
       c.ultimo_cambio_en,
       coalesce(c.requiere_revision, false)                       AS requiere_revision,
       c.motivo_revision,
       coalesce(c.errores_consecutivos, 0)                        AS errores_consecutivos,
       c.ultimo_error,
       c.job_id,
       CASE
           WHEN NOT c.con_calendario                              THEN 'sin_calendario'
           WHEN NOT c.vigilada                                    THEN 'pausada'
           WHEN coalesce(c.requiere_revision, false)              THEN 'revision'
           WHEN coalesce(c.errores_consecutivos, 0) > 0
                OR c.ultimo_resultado = 'error'                   THEN 'error'
           WHEN c.vencida                                         THEN 'vencida'
           WHEN c.retraso_dias IS NOT NULL
                AND c.ultima_captura + make_interval(days => c.periodo_dias,
                                                     hours => c.gracia_horas) < now()
                                                                  THEN 'retrasada'
           ELSE 'al_dia'
       END                                                        AS estado_vigilancia
  FROM calc c;

COMMENT ON VIEW ops.v_calendario IS
    'Contrato con la app: una fila por fuente catalogada con su estado de vigilancia. '
    'estado_vigilancia: sin_calendario|pausada|revision|error|vencida|retrasada|al_dia. '
    'retraso_dias = días desde la última captura menos periodo_dias (negativo = faltan días). '
    'Detalle en docs/vigilancia-watcher.md.';

-- ── 5. El comando `watch` en la cola ─────────────────────────────────────────
--
-- Par de worker.COMANDOS (test_worker.py comprueba que listan lo mismo).
-- OJO: el test corta este INSERT en el primer punto y coma, así que ninguno
-- puede aparecer dentro de las descripciones.

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('watch', 'Vigilar fuentes',
     'Comprueba qué fuentes tocan según ops.calendario y si han publicado algo nuevo, sin descargarlo todo. '
     'Si hay datos nuevos encola su series-ingest con origen cron. Ante un cambio estructural solo marca revisión. '
     'Con --dry-run no escribe nada. Con --forzar comprueba aunque no toque.',
     'series',
     '[{"nombre":"source","flag":"--source","tipo":"enum_fuente","requerido":false,"ayuda":"Limitar a una fuente"},'
      '{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false,"ayuda":"Solo decir qué tocaría, sin red ni escritura"},'
      '{"nombre":"forzar","flag":"--forzar","tipo":"bool","requerido":false,"ayuda":"Comprobar aunque no toque"},'
      '{"nombre":"max_encolados","flag":"--max-encolados","tipo":"int","requerido":false,"default":5,"ayuda":"Tope de jobs que encola en una pasada"}]',
     true, 1800, false, 34)
ON CONFLICT (clave) DO NOTHING;
