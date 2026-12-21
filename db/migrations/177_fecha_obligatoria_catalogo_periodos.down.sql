-- Deshace la 177: observacion.fecha vuelve a ser anulable con el CHECK observacion_fecha_no_nula
-- NOT VALID de la 176 (y su comentario), y catalogo_cobertura vuelve a ser la vista de la 106.
--
-- LA VISTA. La nueva (frecuencia, fechas, n_obs) es dato derivado que creó la 177: se borra. La
-- de la 106, que la 177 dejó como catalogo_cobertura_anterior_177, recupera su nombre y el de sus
-- índices, con los datos de su último refresco (el de antes de la 177): refrescar_catalogo() (que
-- no cambió) la vuelve a refrescar desde el COMMIT; para tenerla al día en el acto,
-- `catalogo-refrescar`. Si el dueño ya la había borrado, se crea otra vez con la definición de la
-- 106 (sus índices, su comentario y el SELECT de app_web): eso recorre observacion como un
-- REFRESH, antes del cambio de nombre y sin frenar a nadie.
--
-- LAS FECHAS SE QUEDAN: el down no vuelve ninguna a NULL (tampoco sabría cuáles eran).
--
-- LOCKS. Como el paso 5 del up: ACCESS EXCLUSIVE sobre las dos vistas (lock_timeout de 20 ms) y,
-- solo con ellas, sobre observacion (NOWAIT), en una subtransacción que no se intenta mientras
-- alguien las retenga (pg_locks) y se repite cada 10 ms con un tope de 120 s de tiempo; con ellos,
-- solo catálogo: el DROP de la nueva, los RENAME, DROP NOT NULL y el CHECK NOT VALID (no recorre
-- nada). Milisegundos.

-- ── 1. Si la vieja ya no está, otra vez la de la 106 (con un nombre provisional) ─────
DO $$
BEGIN
    IF to_regclass('indicadores.catalogo_cobertura_anterior_177') IS NULL THEN
        PERFORM set_config('work_mem', '256MB', true);
        CREATE MATERIALIZED VIEW indicadores.catalogo_cobertura_anterior_177 AS
        WITH obs AS (
            SELECT DISTINCT fs.indicador, fs.metadata, fs.dimensiones, o.nivel, fs.source_id,
                   o.periodo, o.anyo
              FROM indicadores.fuente_serie fs
              JOIN indicadores.observacion o ON o.serie_id = fs.id
             WHERE o.valor IS NOT NULL
        )
        SELECT indicador, metadata, dimensiones, nivel, source_id,
               array_agg(DISTINCT anyo ORDER BY anyo)      AS anyos,
               array_agg(periodo ORDER BY anyo, periodo)   AS periodos,
               min(anyo)                                   AS anyo_desde,
               max(anyo)                                   AS anyo_hasta
          FROM obs
         GROUP BY indicador, metadata, dimensiones, nivel, source_id;
        CREATE UNIQUE INDEX catalogo_cobertura_anterior_177_pk
            ON indicadores.catalogo_cobertura_anterior_177
               (indicador, metadata, dimensiones, nivel, source_id);
        CREATE INDEX catalogo_cobertura_anterior_177_ind_nivel
            ON indicadores.catalogo_cobertura_anterior_177 (indicador, nivel);
        ANALYZE indicadores.catalogo_cobertura_anterior_177;
        GRANT SELECT ON indicadores.catalogo_cobertura_anterior_177 TO app_web;
    END IF;
END $$;

-- El comentario de la 106, letra a letra.
COMMENT ON MATERIALIZED VIEW indicadores.catalogo_cobertura_anterior_177 IS
    'Anyos (y etiquetas de periodo) con dato de cada edicion (source_id) para cada '
    '(indicador, metadata, dimensiones, nivel). Es lo que permite elegir la fuente '
    'en funcion del anyo pedido y pintar la cobertura en la linea temporal.';

-- ── 2. El cambio, sin hacer cola y sin frenar a nadie mientras se espera ──────────────
-- Como el paso 5 del up: no lo intenta mientras alguien retenga observacion o lleve más de
-- `joven` con una de las dos vistas; el intento toma primero las vistas (DROP de la nueva y RENAME
-- de la vieja, lock_timeout = `joven`) y solo con ellas observacion (NOWAIT); tope de TIEMPO.
DO $$
DECLARE
    tope interval := coalesce(nullif(current_setting('datamaps.m177_espera', true), ''),
                              '120 s')::interval;
    cola text := coalesce(nullif(current_setting('datamaps.m177_cola', true), ''), '20ms');
    joven text := coalesce(nullif(current_setting('datamaps.m177_joven', true), ''), cola);
    antes text := current_setting('lock_timeout');
    t0 timestamptz := clock_timestamp();
    vueltas int := 0;
    intentos int := 0;
    ocupado text;
    listo boolean := false;
BEGIN
    PERFORM set_config('lock_timeout', cola, true);
    LOOP
        vueltas := vueltas + 1;
        PERFORM pg_stat_clear_snapshot();  -- pg_stat_activity se lee una vez por transacción
        SELECT string_agg(o.quien, '; ' ORDER BY o.quien) INTO ocupado
          FROM (SELECT DISTINCT format('%s por el pid %s (%s, %s)', l.relation::regclass, l.pid,
                                       coalesce(nullif(a.backend_type, ''), '?'),
                                       CASE WHEN NOT l.granted THEN 'en cola'
                                            ELSE 'transacción de ' || coalesce(round(EXTRACT(EPOCH
                                                 FROM clock_timestamp() - a.xact_start)::numeric,
                                                 1)::text, '?') || ' s' END) AS quien
                  FROM pg_locks l
                  LEFT JOIN pg_stat_activity a ON a.pid = l.pid
                 WHERE l.locktype = 'relation' AND l.pid <> pg_backend_pid()
                   AND l.database = (SELECT d.oid FROM pg_database d
                                      WHERE d.datname = current_database())
                   AND (l.relation = 'indicadores.observacion'::regclass
                        OR (l.relation IN ('indicadores.catalogo_cobertura'::regclass,
                                           'indicadores.catalogo_cobertura_anterior_177'::regclass)
                            AND (NOT l.granted OR a.xact_start IS NULL
                                 OR a.xact_start < clock_timestamp() - joven::interval)))) o;
        IF ocupado IS NULL THEN
            intentos := intentos + 1;
            BEGIN
                DROP MATERIALIZED VIEW indicadores.catalogo_cobertura;
                ALTER MATERIALIZED VIEW indicadores.catalogo_cobertura_anterior_177
                    RENAME TO catalogo_cobertura;
                LOCK TABLE indicadores.observacion IN ACCESS EXCLUSIVE MODE NOWAIT;
                ALTER INDEX indicadores.catalogo_cobertura_anterior_177_pk
                    RENAME TO catalogo_cobertura_pk;
                ALTER INDEX indicadores.catalogo_cobertura_anterior_177_ind_nivel
                    RENAME TO catalogo_cobertura_ind_nivel;
                ALTER TABLE indicadores.observacion ALTER COLUMN fecha DROP NOT NULL;
                listo := true;
            EXCEPTION WHEN lock_not_available THEN
                ocupado := 'otra sesión entre la comprobación y el intento (' || SQLERRM || ')';
            END;
            EXIT WHEN listo;
        END IF;
        IF clock_timestamp() - t0 >= tope THEN
            RAISE EXCEPTION 'el down de la 177 no encontró hueco para el cambio en %: ocupado %',
                            tope, ocupado
                  USING ERRCODE = 'lock_not_available',
                        HINT = 'Nada ha cambiado. Espera a que acabe lo que retiene observacion o '
                               'catalogo_cobertura y repite.';
        END IF;
        PERFORM pg_sleep(0.01);
    END LOOP;
    PERFORM set_config('lock_timeout', antes, true);
    RAISE NOTICE 'locks tomados al intento % (vuelta %), tras % ms', intentos, vueltas,
                 round(EXTRACT(EPOCH FROM clock_timestamp() - t0) * 1000);
END $$;

ALTER TABLE indicadores.observacion
    ADD CONSTRAINT observacion_fecha_no_nula CHECK (fecha IS NOT NULL) NOT VALID;

-- El comentario de la 176, letra a letra.
COMMENT ON COLUMN indicadores.observacion.fecha IS
    'Primer día del periodo (176, ING-42), o la fecha que mandó la fuente (104.579 trimestres '
    'llevan la de su último mes: para el periodo, la etiqueta manda). Si no viene, la pone '
    'trg_observacion_fecha con indicadores.fecha_de_periodo(periodo). Obligatoria para lo nuevo '
    '(CHECK observacion_fecha_no_nula NOT VALID); las filas de antes las rellena '
    'fechas-completar y la 177 la hace NOT NULL.';
