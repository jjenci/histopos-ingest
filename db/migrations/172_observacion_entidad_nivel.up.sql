-- 172 · Observación por entidad obligatoria y nivel como dato (fase 3 de la generalización).
--
-- POR QUÉ. Una observación se localiza con su entidad (indicadores.observacion.entidad_id, 082),
-- pero la columna era derivada y anulable: el trigger de la 082 la rellenaba desde (nivel,
-- codigo_ine) y, si no resolvía, la dejaba en NULL sin avisar (ING-25). Y el nivel era un texto
-- con un CHECK literal (nacional, ccaa, provincia, municipio, pais, mundo, adm1..adm5; 136),
-- otro en fuente_serie con «desconocido» de más, y un tercer vocabulario en nivel_esquema: un
-- nivel nuevo exigía migrar dos CHECK (ING-21). Aquí el nivel pasa a ser una fila de
-- indicadores.nivel_esquema, referenciada por las dos tablas, y la entidad, obligatoria.
--
-- QUÉ CAMBIA.
--   indicadores.observacion
--     entidad_id   NOT NULL, con un CHECK (entidad_id IS NOT NULL) NOT VALID por medio (abajo).
--     nivel        FK a indicadores.nivel_esquema(nivel) en vez del CHECK literal
--                  observacion_nivel_check (136), que se va.
--     trg_observacion_entidad  (su función) lanza un error claro si (nivel, código) no
--                  resuelve ninguna entidad, en vez de dejarla en NULL; y vuelve a resolverla si
--                  una sentencia cambia el nivel o el código sin fijar la entidad (hasta ahora se
--                  quedaba la de antes).
--   indicadores.fuente_serie.nivel  FK a nivel_esquema en vez del CHECK literal
--                  fuente_serie_nivel_check (136).
--   indicadores.nivel_esquema
--     alias_de     el nivel del que este es otro nombre: nacional -> pais. Los dos dicen «este
--                  dato es de un país»; cada uno sigue resolviendo sus códigos con su esquema
--                  (nacional/ES con el ISO alfa-2, pais/ESP con el alfa-3), así que no se
--                  reescribe nada. Un alias apunta a un nivel canónico (que no es alias).
--     desconocido  fila nueva: el nivel por defecto de una serie que no declara el suyo
--                  (fuente_serie.nivel DEFAULT 'desconocido'). Sin esquema ni entidad fija, no
--                  localiza nada: ninguna observación puede estar en él (el trigger lo rechaza).
--                  Por eso se va nivel_esquema_resuelve (esquema o entidad fija obligatorios):
--                  localizar es tener uno de los dos, y lo comprueba el trigger en cada alta.
--
-- LOS DATOS (BD del PC, 2026-11-12, ~7,0 M observaciones): 0 con entidad_id NULL; los niveles que
-- usan (adm1, ccaa, mundo, municipio, nacional, pais, provincia) están todos en nivel_esquema; las
-- 961.570 nacional/ES y las 30.627 pais/ESP ya apuntan a la misma entidad (España, 281531). No se
-- reescribe ninguna fila.
--
-- LOCKS. golang-migrate manda el fichero en un mensaje: una transacción, y cada lock se retiene
-- hasta el COMMIT. Un CHECK nuevo toma ACCESS EXCLUSIVE, así que validarlo dentro (o hacer SET
-- NOT NULL, que sin un CHECK validado recorre la tabla) dejaría a la web sin leer observaciones
-- mientras se recorren sus 7 M filas. Por eso esta migración solo cambia el catálogo:
--   1-2 sin locks de tabla (la función del trigger) o con ACCESS SHARE (el recuento que decide si
--       se valida aquí).
--   3   ACCESS EXCLUSIVE sobre observacion, fuente_serie y nivel_esquema de una vez, con NOWAIT y
--       reintentos cada 50 ms (hasta 30 s): sin hacer cola, una petición pendiente no frena a las
--       lecturas que llegan detrás; y sin tener una tabla mientras se espera otra, no hay abrazo
--       con una consulta que lea fuente_serie y luego observacion (o al revés). Un autovacuum de
--       observacion en curso no se cancela solo ante un NOWAIT: si no acaba en 30 s, la
--       migración falla limpia (migrate force 171 y repetir).
--   4   bajo ese lock, solo catálogo: las dos FK y el CHECK de entidad_id NOT VALID (no recorren
--       nada), fuera los dos CHECK literales, la columna alias_de, la fila desconocido.
--   5   con menos de 100.000 observaciones (el baseline vacío, una BD de tests): los VALIDATE, SET
--       NOT NULL y fuera el CHECK, aquí mismo.
-- En una BD con datos lo demás lo hace `datamaps_ingest.cli observacion-validar`: los tres
-- VALIDATE (SHARE UPDATE EXCLUSIVE: no bloquea lecturas ni escrituras; uno por transacción) y, con
-- el CHECK ya validado, SET NOT NULL (Postgres 12+ ve que el CHECK lo prueba y no recorre la
-- tabla) y fuera el CHECK, en una transacción de milisegundos. Hasta entonces el trigger y las
-- restricciones NOT VALID ya valen para toda fila nueva o tocada.
-- MEDIDO (2026-11-13). En una copia de indicadores.observacion (7,03 M filas, 1 GB de montón, 2,5
-- GB con índices) en un postgis/postgis:16-3.5-alpine con los ajustes de datamaps-db: migrate up,
-- 43 ms; el ACCESS EXCLUSIVE, 18-20 ms (7,6 s la primera vez, recién restaurada la copia y con
-- el contenedor al límite de memoria); en el ensayo en la BD del PC (BEGIN … ROLLBACK), 64 ms
-- (648 ms en frío), sin ninguna consulta esperando. Lo que se evita: validar aquí retendría el
-- lock de 2 s (tabla en caché) a 30 s (en frío): FK 1,1-16 s, CHECK 0,9-14 s; un SET NOT NULL sin
-- el CHECK, 1,9 s recorriendo la tabla. En el comando, ninguna lectura ni escritura espera y el
-- NOT NULL toma 4-5 ms.
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío
-- (db/baseline/README.md).

-- ── 1. El trigger: entidad o error ──────────────────────────────────────────────────
-- Corre detrás de trg_observacion_codigo_legado (orden alfabético; 105), que pone el código de
-- la raíz a un nacional sin código. CREATE OR REPLACE no toma locks de tabla.
CREATE OR REPLACE FUNCTION indicadores.observacion_resolver_entidad()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.entidad_id IS NULL
       OR (TG_OP = 'UPDATE'
           AND NEW.entidad_id IS NOT DISTINCT FROM OLD.entidad_id
           AND (NEW.nivel, NEW.codigo_ine) IS DISTINCT FROM (OLD.nivel, OLD.codigo_ine)) THEN
        NEW.entidad_id := indicadores.resolver_entidad(NEW.nivel, NEW.codigo_ine);
    END IF;
    IF NEW.entidad_id IS NULL THEN
        RAISE EXCEPTION 'observación sin entidad: el nivel % con el código % no resuelve ninguna entidad',
                        quote_literal(NEW.nivel), quote_nullable(NEW.codigo_ine)
              USING ERRCODE = 'not_null_violation',
                    SCHEMA = 'indicadores', TABLE = 'observacion', COLUMN = 'entidad_id',
                    DETAIL = format('serie_id %s, periodo %s', NEW.serie_id, NEW.periodo),
                    HINT = 'El nivel se traduce con indicadores.nivel_esquema y el código con '
                           'geo.entidad_codigo (indicadores.resolver_entidad): da de alta la '
                           'entidad o su código, o manda entidad_id.';
    END IF;
    RETURN NEW;
END $$;

COMMENT ON FUNCTION indicadores.observacion_resolver_entidad() IS
    'Trigger de indicadores.observacion (082; 172): resuelve entidad_id desde (nivel, codigo_ine) '
    'si no viene, o si la sentencia cambia el nivel o el código sin fijarla; si no resuelve, '
    'error (not_null_violation).';

-- ── 2. ¿Cabe validar aquí? ──────────────────────────────────────────────────────────
-- Lee como mucho 100.001 filas (ACCESS SHARE): en la tabla grande no recorre nada más.
SELECT set_config('datamaps.m172_validar',
                  ((SELECT count(*) FROM (SELECT 1 FROM indicadores.observacion LIMIT 100001) x)
                   <= 100000)::text, true);

-- ── 3. Las tres tablas a la vez, sin hacer cola ─────────────────────────────────────
-- Un LOCK que falla dentro del bloque suelta lo que hubiera tomado (subtransacción).
DO $$
DECLARE
    intento int := 0;
BEGIN
    LOOP
        BEGIN
            LOCK TABLE indicadores.observacion, indicadores.fuente_serie, indicadores.nivel_esquema
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin ACCESS EXCLUSIVE sobre observacion, fuente_serie y nivel_esquema '
                                'tras 30 s: hay consultas, cargas o un autovacuum largos en curso'
                      USING HINT = 'Espera a que acaben y repite (migrate force 171; migrate up).';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
END $$;

-- ── 4. Bajo ACCESS EXCLUSIVE, solo catálogo ─────────────────────────────────────────
ALTER TABLE indicadores.observacion
    ADD CONSTRAINT observacion_entidad_no_nula CHECK (entidad_id IS NOT NULL) NOT VALID,
    ADD CONSTRAINT observacion_nivel_fkey FOREIGN KEY (nivel)
        REFERENCES indicadores.nivel_esquema (nivel) NOT VALID,
    DROP CONSTRAINT observacion_nivel_check;

ALTER TABLE indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_nivel_fkey FOREIGN KEY (nivel)
        REFERENCES indicadores.nivel_esquema (nivel) NOT VALID,
    DROP CONSTRAINT fuente_serie_nivel_check;

ALTER TABLE indicadores.nivel_esquema
    ADD COLUMN alias_de text,
    ADD CONSTRAINT nivel_esquema_alias_de_fkey FOREIGN KEY (alias_de)
        REFERENCES indicadores.nivel_esquema (nivel),
    ADD CONSTRAINT nivel_esquema_alias_distinto CHECK (alias_de <> nivel),
    DROP CONSTRAINT nivel_esquema_resuelve;

INSERT INTO indicadores.nivel_esquema (nivel, esquema, entidad_fija_id, nota) VALUES
    ('desconocido', NULL, NULL,
     'nivel por defecto de una serie que no declara el suyo (fuente_serie.nivel); sin esquema ni '
     'entidad fija no localiza nada: ninguna observación puede estar en él')
ON CONFLICT (nivel) DO NOTHING;

UPDATE indicadores.nivel_esquema SET alias_de = 'pais'
 WHERE nivel = 'nacional' AND EXISTS (SELECT 1 FROM indicadores.nivel_esquema WHERE nivel = 'pais');

COMMENT ON COLUMN indicadores.nivel_esquema.alias_de IS
    'Nivel del que este es otro nombre (172): nacional -> pais. El dato es del mismo nivel; cada '
    'uno resuelve sus códigos con su esquema. Apunta a un nivel canónico. NULL = es canónico.';
COMMENT ON COLUMN indicadores.observacion.nivel IS
    'Nivel del código (indicadores.nivel_esquema, FK desde la 172): con codigo_ine resuelve la '
    'entidad (trg_observacion_entidad).';
COMMENT ON COLUMN indicadores.observacion.entidad_id IS
    'Entidad de la observación (geo.entidad; 082). Obligatoria desde la 172: la pone el trigger '
    'trg_observacion_entidad desde (nivel, codigo_ine), que falla si no resuelve.';
COMMENT ON COLUMN indicadores.fuente_serie.nivel IS
    'Nivel de las observaciones de la serie (indicadores.nivel_esquema, FK desde la 172); '
    'desconocido si no lo declara.';

-- ── 5. Con pocas observaciones, todo aquí ───────────────────────────────────────────
-- El baseline vacío o una BD de tests: lo mismo que observacion-validar (el recuento, de antes
-- del lock). Con la tabla grande, nada.
DO $$
BEGIN
    IF current_setting('datamaps.m172_validar', true) = 'true' THEN
        ALTER TABLE indicadores.fuente_serie VALIDATE CONSTRAINT fuente_serie_nivel_fkey;
        ALTER TABLE indicadores.observacion VALIDATE CONSTRAINT observacion_nivel_fkey;
        ALTER TABLE indicadores.observacion VALIDATE CONSTRAINT observacion_entidad_no_nula;
        ALTER TABLE indicadores.observacion ALTER COLUMN entidad_id SET NOT NULL;
        ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_entidad_no_nula;
    END IF;
END $$;
