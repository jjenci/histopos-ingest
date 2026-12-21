-- 177 · Fecha obligatoria y catálogo con periodos tipados (fase 4 de la generalización, I3).
--
-- POR QUÉ. La 176 dio a cada serie su frecuencia (fuente_serie.frecuencia) y a cada observación
-- su fecha, con un CHECK NOT VALID mientras `fechas-completar` rellenaba las que faltaban. Hecho
-- eso (0 observaciones sin fecha), aquí:
--   · observacion.fecha pasa a NOT NULL (ING-42, la fecha);
--   · el catálogo de cobertura (indicadores.catalogo_cobertura, 106: qué ediciones tienen dato
--     de cada indicador, en qué niveles y en qué años) dice además la FRECUENCIA de la celda, la
--     FECHA de inicio de cada periodo y cuántas observaciones tiene, para que la app deje de
--     deducir el calendario analizando etiquetas de texto (fase 4, D11).
--
-- QUÉ CAMBIA.
--   indicadores.observacion.fecha  NOT NULL. Primero se valida el CHECK observacion_fecha_no_nula
--       de la 176 (recorre la tabla con SHARE UPDATE EXCLUSIVE, que no frena lecturas ni
--       escrituras); con él validado, SET NOT NULL no recorre nada (Postgres 12+ ve que el CHECK
--       lo prueba) y el CHECK sobra. Los dos triggers de la 176 se quedan: ponen la fecha a lo
--       que llega sin ella. Si queda alguna observación sin fecha, la migración falla al
--       principio diciendo cuántas, sin tocar nada: hay que correr `fechas-completar`.
--   indicadores.catalogo_cobertura  vista materializada NUEVA con el nombre de siempre. Las nueve
--       columnas de la 106 con los mismos valores, en el mismo orden y con los mismos tipos
--       (indicador, metadata, dimensiones, nivel, source_id, anyos, periodos, anyo_desde,
--       anyo_hasta), y detrás:
--         frecuencia  text: la frecuencia (indicadores.frecuencia) de las series de la celda. Una
--                     celda no se parte por frecuencia (eso cambiaría las filas que lee la app):
--                     si alguna mezclara dos (hoy ninguna: 0 de 681 en la BD del PC el
--                     2026-11-29; tipo_interes y tipo_cambio diarios y mensuales van en celdas
--                     distintas por metadata.frecuencia), sale la de más observaciones y, a
--                     igualdad, la más larga (frecuencia.orden).
--         fechas      date[]: indicadores.fecha_de_periodo(periodos[i]) en la posición i, el
--                     primer día de cada periodo, en el mismo orden que periodos (por año y
--                     etiqueta). No es observacion.fecha: los 104.579 trimestres que llevan la
--                     de su último mes dan aquí la de su primer día. NULL en la posición de una
--                     etiqueta que fecha_de_periodo no entiende (hoy ninguna).
--         n_obs       bigint: observaciones con valor de la celda (las que cuenta la cobertura).
--       Mismos índices (catalogo_cobertura_pk, único, el que exige REFRESH … CONCURRENTLY, y
--       catalogo_cobertura_ind_nivel), mismo comentario de la 106 ampliado y SELECT para app_web.
--   indicadores.catalogo_cobertura_anterior_177  la vista de la 106, RENOMBRADA y no borrada
--       (enmienda E.1 del plan): sus datos son los del último refresco antes de esta migración y
--       ya nadie la refresca. Borrarla es decisión del dueño. Sus índices pasan a
--       catalogo_cobertura_anterior_177_pk y catalogo_cobertura_anterior_177_ind_nivel.
--   indicadores.refrescar_catalogo()  NO cambia (ni firma ni cuerpo): nombra la vista por su
--       nombre dentro de EXECUTE y de sentencias que se planifican por nombre, así que desde el
--       COMMIT refresca, analiza y cuenta (catalogo_refresco.n_cobertura) la nueva, y ya no la
--       vieja. Lo mismo indicadores.orden_fuentes (175, cuerpo de texto): lee la nueva.
--
-- QUIÉN LA LEE. La app (web/lib/queries.ts: el catálogo de /api/indicadores, candidatosFuente,
-- etiquetaDeAnio, hayExpresion; la rama de D2 en lib/datos/resolver.ts) lee siempre columnas por
-- su nombre, nunca `*`: las tres nuevas al final no cambian lo que recibe. Las sentencias
-- preparadas de postgres.js (prepare por defecto) se replanifican solas tras el cambio de nombre
-- (invalidación del catálogo) y, como las columnas que piden tienen el mismo tipo, no dan «cached
-- plan must not change result type». Ninguna vista depende de catalogo_cobertura (pg_depend: solo
-- su regla, su tipo fila y sus índices).
-- REGLA PARA LA APP (D11 y después): nunca `SELECT *` ni `c.*` sobre catalogo_cobertura, siempre
-- columnas por su nombre. Con postgres.js y sentencias preparadas, un cambio del tipo fila de la
-- vista (como este, que añade tres columnas) rompe las conexiones en pipeline: el verificador de la
-- 177 lo midió con 808 errores y 2 consultas colgadas con `*`, y 0 nombrando columnas.
--
-- ORDEN Y LOCKS. golang-migrate manda el fichero en un mensaje: una transacción, y cada lock se
-- retiene hasta el COMMIT. Lo largo va primero, con locks que no frenan a nadie; lo que frena, al
-- final y en milisegundos:
--   1   VALIDATE del CHECK: SHARE UPDATE EXCLUSIVE sobre observacion (no frena lecturas ni
--       escrituras; sí a un VACUUM, ANALYZE o autovacuum de observacion, que esperan al COMMIT);
--       recorre la tabla. Falla aquí, antes de nada caro, si queda alguna fecha NULL.
--   2   la vista nueva con un nombre provisional (catalogo_cobertura_177) y sus datos: ACCESS
--       SHARE sobre observacion y fuente_serie (no frena a nadie salvo un ACCESS EXCLUSIVE ajeno);
--       recorre observacion como un REFRESH del catálogo. No toca la vista vieja: la web sigue
--       leyéndola mientras tanto.
--   3   sus dos índices, ANALYZE, comentarios y GRANT: solo sobre la vista nueva, que nadie lee.
--   4   comprobaciones de la vista nueva (sus 2-3 miles de filas a lo sumo: nada que recorra
--       observacion).
--   5   el cambio: ACCESS EXCLUSIVE sobre la vista vieja (su RENAME, con lock_timeout de 20 ms:
--       LOCK TABLE no admite vistas materializadas) y, solo con ella, sobre observacion (LOCK …
--       NOWAIT), en una subtransacción. Antes de cada intento mira en pg_locks si alguien retiene
--       observacion o lleva más de 20 ms con la vista: si es así no lo intenta (ni toma nada ni
--       hace cola delante de las lecturas) y vuelve a mirar en 10 ms. Si un intento falla, la
--       subtransacción suelta lo tomado: nunca se retiene una mientras se espera la otra. Tope de
--       TIEMPO, 120 s (no los 30 de la 172 y la 176: fallar aquí tira la validación y la vista);
--       al agotarse falla diciendo qué estaba ocupado y por quién. Con las dos: los RENAME de las
--       dos vistas y de sus cuatro índices, SET NOT NULL (sin recorrer: el CHECK ya está validado
--       y sigue ahí en esa sentencia), fuera el CHECK y el comentario de la columna. Todo
--       catálogo: milisegundos, y el COMMIT lo suelta.
-- Una consulta de la web que llega durante el paso 5 espera (milisegundos) y, al soltarse el
-- lock, Postgres vuelve a resolver el nombre (RangeVarGetRelidExtended reintenta si el catálogo
-- cambió mientras esperaba): lee la vista nueva, nunca «relation does not exist», porque los
-- dos RENAME van en la misma transacción y nadie ve un instante sin catalogo_cobertura.
--
-- MEDIDO (2026-11-29), en un postgis/postgis:16-3.5-alpine con los ajustes de datamaps-db,
-- fuente_serie entera y una muestra de 953.371 observaciones (las 681 celdas del PC, 100.122
-- pares celda-periodo; el PC tiene 109.694): paso 1, 78-94 ms; paso 2, 1,9-2,3 s; paso 3, ~30 ms;
-- paso 4, ~33 ms; paso 5, 2-3 ms más el DROP del CHECK (<1 ms): la lectura del catálogo y de
-- observacion queda parada unos 4 ms. Con 8 lectores de la app en bucle (postgres.js, sentencias
-- preparadas) durante la migración: 0 errores, ninguna lectura rápida por encima de 10 ms. Con
-- 24 peticiones de la app en un pool de 8 y una sesión que retiene catalogo_cobertura 200 s, el
-- paso 5 falló a los 120,0 s nombrando la vista y el pid, sin subir la latencia de las lecturas
-- (p50 19 ms, p99 53 ms, como sin migración); si la sesión la suelta a los 30 s, o una carga
-- suelta observacion a los 25 s, entra al primer intento justo después. La vista nueva es ~0,6 s
-- más lenta que la de la 106 sobre la muestra (el coste extra va con los pares celda-periodo, no
-- con las filas) y más rápida con 8 veces las filas (7,6 M, como el PC: 7-9 s frente a 21 s; la
-- de la 106 pasa a ordenar y la nueva agrega por hash). Estimado para el PC: el up, 10-40 s.
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío
-- (db/baseline/README.md).

-- Lo que usa refrescar_catalogo() (116): la agregación del paso 2 cabe en memoria.
SELECT set_config('work_mem', '256MB', true);

-- ── 1. Ninguna observación sin fecha ────────────────────────────────────────────────
DO $$
DECLARE
    n bigint;
BEGIN
    ALTER TABLE indicadores.observacion VALIDATE CONSTRAINT observacion_fecha_no_nula;
EXCEPTION WHEN check_violation THEN
    SELECT count(*) INTO n FROM indicadores.observacion WHERE fecha IS NULL;
    RAISE EXCEPTION 'la 177 hace obligatoria observacion.fecha y hay % observaciones sin fecha', n
          USING ERRCODE = 'check_violation',
                HINT = 'Corre `python -m datamaps_ingest.cli fechas-completar` (rellena la fecha '
                       'con indicadores.fecha_de_periodo), comprueba que deja 0 y repite '
                       '(migrate force 176; migrate up). La migración no ha cambiado nada.';
END $$;

-- ── 2. La vista nueva, con un nombre provisional ────────────────────────────────────
-- obs: una fila por celda (la clave de la 106), frecuencia de la serie, periodo y año con dato, y
-- sus observaciones. celda: lo que la 106 sacaba de su DISTINCT por (celda, periodo, año), con
-- las mismas agregaciones en el mismo orden, más las fechas en el orden de periodos y n_obs.
-- celda_frecuencia: la frecuencia de cada celda. Las dos tienen una fila por celda y se juntan al
-- final (cientos de filas: un cruce por la clave jsonb, que el planificador estima mal, no cuesta
-- nada a ese tamaño).
CREATE MATERIALIZED VIEW indicadores.catalogo_cobertura_177 AS
WITH obs AS (
    SELECT fs.indicador, fs.metadata, fs.dimensiones, o.nivel, fs.source_id, fs.frecuencia,
           o.periodo, o.anyo, count(*) AS n
      FROM indicadores.fuente_serie fs
      JOIN indicadores.observacion o ON o.serie_id = fs.id
     WHERE o.valor IS NOT NULL
     GROUP BY fs.indicador, fs.metadata, fs.dimensiones, o.nivel, fs.source_id, fs.frecuencia,
              o.periodo, o.anyo
), celda_periodo AS (
    SELECT indicador, metadata, dimensiones, nivel, source_id, periodo, anyo, sum(n) AS n
      FROM obs
     GROUP BY indicador, metadata, dimensiones, nivel, source_id, periodo, anyo
), celda AS (
    SELECT indicador, metadata, dimensiones, nivel, source_id,
           array_agg(DISTINCT anyo ORDER BY anyo)                                AS anyos,
           array_agg(periodo ORDER BY anyo, periodo)                             AS periodos,
           min(anyo)                                                             AS anyo_desde,
           max(anyo)                                                             AS anyo_hasta,
           array_agg(indicadores.fecha_de_periodo(periodo) ORDER BY anyo, periodo) AS fechas,
           sum(n)::bigint                                                        AS n_obs
      FROM celda_periodo
     GROUP BY indicador, metadata, dimensiones, nivel, source_id
), celda_frecuencia AS (
    -- La frecuencia de la celda: la de más observaciones; a igualdad, la más larga.
    SELECT DISTINCT ON (x.indicador, x.metadata, x.dimensiones, x.nivel, x.source_id)
           x.indicador, x.metadata, x.dimensiones, x.nivel, x.source_id, x.frecuencia
      FROM (SELECT indicador, metadata, dimensiones, nivel, source_id, frecuencia, sum(n) AS n
              FROM obs
             GROUP BY indicador, metadata, dimensiones, nivel, source_id, frecuencia) x
      JOIN indicadores.frecuencia f ON f.clave = x.frecuencia
     ORDER BY x.indicador, x.metadata, x.dimensiones, x.nivel, x.source_id, x.n DESC, f.orden
)
SELECT c.indicador, c.metadata, c.dimensiones, c.nivel, c.source_id,
       c.anyos, c.periodos, c.anyo_desde, c.anyo_hasta,
       f.frecuencia, c.fechas, c.n_obs
  FROM celda c
  JOIN celda_frecuencia f
    ON f.indicador = c.indicador AND f.metadata = c.metadata AND f.dimensiones = c.dimensiones
   AND f.nivel = c.nivel AND f.source_id = c.source_id;

-- ── 3. Sus índices, permisos y comentarios (solo la vista nueva) ────────────────────
-- Único, solo columnas y sin WHERE: lo exige REFRESH … CONCURRENTLY (refrescar_catalogo()).
CREATE UNIQUE INDEX catalogo_cobertura_177_pk
    ON indicadores.catalogo_cobertura_177 (indicador, metadata, dimensiones, nivel, source_id);
CREATE INDEX catalogo_cobertura_177_ind_nivel
    ON indicadores.catalogo_cobertura_177 (indicador, nivel);
ANALYZE indicadores.catalogo_cobertura_177;

-- Explícito, como la 173 (las DEFAULT PRIVILEGES valen solo si migra el mismo rol). El permiso
-- va con el objeto: sigue ahí tras el RENAME.
GRANT SELECT ON indicadores.catalogo_cobertura_177 TO app_web;

COMMENT ON MATERIALIZED VIEW indicadores.catalogo_cobertura_177 IS
    'Anyos (y etiquetas de periodo) con dato de cada edicion (source_id) para cada '
    '(indicador, metadata, dimensiones, nivel). Es lo que permite elegir la fuente '
    'en funcion del anyo pedido y pintar la cobertura en la linea temporal. '
    'Desde la 177, con la frecuencia de la celda, la fecha de inicio de cada periodo '
    '(fechas[i] = fecha_de_periodo(periodos[i])) y sus observaciones (n_obs). '
    'La de la 106 sigue como catalogo_cobertura_anterior_177, sin refrescar.';
COMMENT ON COLUMN indicadores.catalogo_cobertura_177.frecuencia IS
    'Frecuencia de las series de la celda (indicadores.frecuencia; 177). Una celda no se parte: '
    'si mezclara dos, la de más observaciones y, a igualdad, la más larga.';
COMMENT ON COLUMN indicadores.catalogo_cobertura_177.fechas IS
    'Primer día de cada periodo, en el orden de periodos: fechas[i] = '
    'indicadores.fecha_de_periodo(periodos[i]) (177). NULL si la etiqueta no se entiende.';
COMMENT ON COLUMN indicadores.catalogo_cobertura_177.n_obs IS
    'Observaciones con valor de la celda (177).';

-- ── 4. Comprobaciones de la nueva ───────────────────────────────────────────────────
-- Sobre la vista nueva (unos cientos de filas): no recorren observacion. La paridad con la vieja
-- es un aviso y no un ASSERT: la vieja tiene los datos de su último refresco y puede ir por detrás
-- de observacion (una carga sin catalogo-refrescar), sin que eso sea motivo para no migrar.
DO $$
DECLARE
    n bigint;
BEGIN
    SELECT count(*) INTO n FROM indicadores.catalogo_cobertura_177
     WHERE cardinality(fechas) IS DISTINCT FROM cardinality(periodos)
        OR cardinality(anyos) = 0 OR frecuencia IS NULL
        OR n_obs < cardinality(periodos);
    ASSERT n = 0, 'catalogo_cobertura_177 tiene ' || n || ' filas incoherentes';

    SELECT count(*) INTO n FROM (
        (SELECT indicador, metadata, dimensiones, nivel, source_id, anyos, periodos, anyo_desde,
                anyo_hasta FROM indicadores.catalogo_cobertura
         EXCEPT ALL
         SELECT indicador, metadata, dimensiones, nivel, source_id, anyos, periodos, anyo_desde,
                anyo_hasta FROM indicadores.catalogo_cobertura_177)
        UNION ALL
        (SELECT indicador, metadata, dimensiones, nivel, source_id, anyos, periodos, anyo_desde,
                anyo_hasta FROM indicadores.catalogo_cobertura_177
         EXCEPT ALL
         SELECT indicador, metadata, dimensiones, nivel, source_id, anyos, periodos, anyo_desde,
                anyo_hasta FROM indicadores.catalogo_cobertura)) d;
    IF n > 0 THEN
        RAISE NOTICE 'catalogo_cobertura (la de la 106, de su último refresco) y la nueva difieren '
                     'en % filas: la vieja iba por detrás de observacion', n;
    END IF;
END $$;

-- ── 5. El cambio, sin hacer cola y sin frenar a nadie mientras se espera ──────────────
-- Cada vuelta: (1) mira en pg_locks si alguien retiene observacion o tiene la vista vieja desde
-- hace más de `joven` (20 ms: una transacción así no la va a soltar en lo que dura un intento); si
-- es así no lo intenta (no toma nada ni hace cola) y vuelve a mirar en 10 ms. (2) Si no, en una
-- subtransacción: primero el RENAME de la vista vieja con lock_timeout = `cola` (20 ms: la cola
-- que puede hacer delante de las lecturas del catálogo es esa, y solo detrás de lecturas cortas), y
-- solo con ella, LOCK observacion NOWAIT (sin cola); si cualquiera falla, la subtransacción se
-- deshace entera y suelta lo tomado: nunca se retiene una mientras se espera la otra. El tope es
-- de TIEMPO: 120 s desde el inicio de este paso; al agotarse falla diciendo quién ocupaba qué.
-- Para los tests se pueden fijar con SET LOCAL datamaps.m177_espera (el tope), datamaps.m177_cola
-- (el lock_timeout del intento) y datamaps.m177_joven (desde cuándo una transacción que tiene la
-- vista ya no se espera; por defecto, la cola); sin ellos, 120 s, 20 ms y 20 ms.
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
                        OR (l.relation = 'indicadores.catalogo_cobertura'::regclass
                            AND (NOT l.granted OR a.xact_start IS NULL
                                 OR a.xact_start < clock_timestamp() - joven::interval)))) o;
        IF ocupado IS NULL THEN
            intentos := intentos + 1;
            BEGIN
                -- La vieja primero (cola de `cola` como mucho) y sus índices, que dejan libres los
                -- nombres de siempre; luego observacion, sin cola; luego la nueva toma los nombres.
                ALTER MATERIALIZED VIEW indicadores.catalogo_cobertura
                    RENAME TO catalogo_cobertura_anterior_177;
                LOCK TABLE indicadores.observacion IN ACCESS EXCLUSIVE MODE NOWAIT;
                ALTER INDEX indicadores.catalogo_cobertura_pk
                    RENAME TO catalogo_cobertura_anterior_177_pk;
                ALTER INDEX indicadores.catalogo_cobertura_ind_nivel
                    RENAME TO catalogo_cobertura_anterior_177_ind_nivel;
                ALTER MATERIALIZED VIEW indicadores.catalogo_cobertura_177
                    RENAME TO catalogo_cobertura;
                ALTER INDEX indicadores.catalogo_cobertura_177_pk
                    RENAME TO catalogo_cobertura_pk;
                ALTER INDEX indicadores.catalogo_cobertura_177_ind_nivel
                    RENAME TO catalogo_cobertura_ind_nivel;
                -- Con el CHECK validado (paso 1) y presente en esta sentencia, no recorre la tabla.
                ALTER TABLE indicadores.observacion ALTER COLUMN fecha SET NOT NULL;
                listo := true;
            EXCEPTION WHEN lock_not_available THEN
                ocupado := 'otra sesión entre la comprobación y el intento (' || SQLERRM || ')';
            END;
            EXIT WHEN listo;
        END IF;
        IF clock_timestamp() - t0 >= tope THEN
            RAISE EXCEPTION 'la 177 no encontró hueco para el cambio final en %: ocupado %',
                            tope, ocupado
                  USING ERRCODE = 'lock_not_available',
                        HINT = 'Nada ha cambiado. Espera a que acabe lo que retiene observacion o '
                               'catalogo_cobertura (una carga, un catalogo-refrescar) y repite '
                               '(migrate force 176; migrate up).';
        END IF;
        PERFORM pg_sleep(0.01);
    END LOOP;
    PERFORM set_config('lock_timeout', antes, true);
    RAISE NOTICE 'locks tomados al intento % (vuelta %), tras % ms', intentos, vueltas,
                 round(EXTRACT(EPOCH FROM clock_timestamp() - t0) * 1000);
END $$;

-- Ya bajo el lock: el CHECK sobra (en su propia sentencia: quitarlo en la del SET NOT NULL le
-- obligaría a recorrer la tabla).
ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_fecha_no_nula;

COMMENT ON COLUMN indicadores.observacion.fecha IS
    'Primer día del periodo (176, ING-42), o la fecha que mandó la fuente (104.579 trimestres '
    'llevan la de su último mes: para el periodo, la etiqueta manda; el inicio de cada periodo '
    'está en catalogo_cobertura.fechas). Si no viene, la pone trg_observacion_fecha con '
    'indicadores.fecha_de_periodo(periodo). NOT NULL desde la 177.';
