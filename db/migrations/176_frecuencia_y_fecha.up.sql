-- 176 · Frecuencia tipada y fecha de cada observación (fase 4 de la generalización, I2).
--
-- POR QUÉ. La fase 4 lleva el tiempo de cualquier dato a una sola coordenada (un año y, si hace
-- falta, un día). Para eso cada observación tiene que decir CUÁNDO empieza su periodo y cada serie
-- con qué FRECUENCIA publica, como dato y no como texto que se interpreta (ING-42). Hoy:
--   · fuente_serie.periodicidad es un texto libre (DEFAULT ''): seis valores en la práctica
--     (anual 111.234, mensual 11.277, trimestral 2.006, semanal 168, semestral 119, diaria 74 en
--     la BD del PC el 2026-11-27), sin nada que impida un séptimo mal escrito;
--   · observacion.fecha es anulable: 2.603.520 de 7.029.332 observaciones no la tienen (todas
--     anuales: las cargas que no la mandan y las repartidas de hist_reparto), y los trimestres
--     usan dos convenciones (104.579 con el primer día del ÚLTIMO mes del trimestre, 83.798 con
--     el del primero).
--
-- QUÉ AÑADE.
--   indicadores.frecuencia(clave, orden, etiqueta)  el vocabulario cerrado de frecuencias: las
--       seis de hoy, de la más larga a la más corta (el orden del contrato de la app,
--       FRECUENCIAS de web/lib/core/tiempo.ts).
--   indicadores.fuente_serie.frecuencia  FK a esa tabla, NOT NULL, igual a periodicidad en todas
--       las series. periodicidad se queda (la leen la app y los cargadores de hoy) y el trigger
--       trg_fuente_serie_frecuencia mantiene las dos iguales: si un cargador viejo solo escribe
--       periodicidad, copia la frecuencia de ella (y falla con un mensaje que lista las válidas
--       si no es una de ellas); si uno nuevo solo escribe frecuencia, copia periodicidad; si una
--       sentencia les da valores distintos, falla.
--   indicadores.fecha_de_periodo(text) RETURNS date  IMMUTABLE STRICT: el PRIMER día del periodo
--       que nombra una etiqueta, sin mirar la frecuencia (la etiqueta basta para el inicio):
--         AAAA         (1 a 4 cifras, con signo: -4501 es el 4501 a. C.)  1 de enero
--         AAAA-S1/S2                                                     1 de enero / 1 de julio
--         AAAA-T1..T4  el primer día de su PRIMER mes (enero, abril, julio, octubre)
--         AAAA-M01..M12                                                  el día 1 del mes
--         AAAA-MM-DD   (año de 4 cifras con signo) ese día: el de una diaria y el primero de la
--                      semana de una semanal (las semanales se rotulan con su lunes)
--       Es la misma cuenta que intervaloDePeriodo(...).inicio de la app (web/lib/core/tiempo.ts)
--       para toda etiqueta que la app entiende con su frecuencia; los casos, en
--       ingest/tests/fixtures/fecha_de_periodo.tsv (los recorren los tests de los dos repos).
--       Años: sin año 0 (no existe: el 1 a. C. va seguido del 1 d. C.); los negativos con
--       make_date, que los lee como a. C. Lo que NO entiende devuelve NULL, nunca un error: el año
--       0; un día que no existe (2023-02-29); un número de trimestre, semestre o mes fuera de
--       rango (T5, M13, M1 sin cero); un año de más de cuatro cifras; y los años antes del 4713 a.
--       C., que el tipo date de Postgres no representa (la app sí, hasta el -9999: ninguna
--       etiqueta real llega tan lejos; los asentamientos empiezan en el -4501). NULL y no error
--       porque así quien la llama decide con contexto: el trigger de abajo falla nombrando la
--       serie, el nivel, el código y el periodo; fechas-completar salta esas filas y las lista;
--       una consulta del catálogo no se cae entera por una etiqueta rara.
--   trg_observacion_fecha (INSERT) y trg_observacion_fecha_upd (UPDATE) en observacion
--       fecha := coalesce(fecha, fecha_de_periodo(periodo)) y error (not_null_violation) si sigue
--       NULL. Una fecha que manda el cargador se respeta (los trimestres con fecha de cierre se
--       quedan como están: la app decide por la etiqueta, no por esta columna). En un UPDATE que
--       cambia el periodo sin tocar la fecha, la fecha vieja era del periodo viejo: se recalcula.
--       Con WHEN: sin fecha NULL ni periodo cambiado no se llama a la función (cero coste para
--       las cargas que mandan la fecha). El de UPDATE salta con cualquier columna, no solo con
--       fecha y periodo: una fila vieja sin fecha que se actualiza por otra cosa (el valor) la
--       gana, en vez de chocar con el CHECK de abajo.
--   observacion_fecha_no_nula  CHECK (fecha IS NOT NULL) NOT VALID: vale ya para toda fila nueva
--       o tocada; no se valida aquí (las 2,6 M sin fecha lo impedirían). Lo rellena
--       `datamaps_ingest.cli fechas-completar` por lotes, fuera de la migración, y la 177 valida
--       el CHECK, pone el NOT NULL y lo quita.
--   GRANT SELECT de indicadores.frecuencia y EXECUTE de fecha_de_periodo a app_web (148).
--
-- NO REESCRIBE NINGUNA OBSERVACIÓN. Ni las 2,6 M sin fecha (fechas-completar) ni los 104.579
-- trimestres con fecha de cierre (se quedan: la app usa fecha_de_periodo por el catálogo). Sí
-- reescribe, bajo el lock, las 13.644 filas de fuente_serie que no son anuales (frecuencia :=
-- periodicidad; las anuales la reciben del DEFAULT de catálogo, ver el paso 4).
--
-- LOCKS. golang-migrate manda el fichero en un mensaje: una transacción, y cada lock se retiene
-- hasta el COMMIT.
--   1-2 la tabla nueva y las funciones: sin locks sobre tablas existentes.
--   3   ACCESS EXCLUSIVE sobre fuente_serie y observacion de una vez, con NOWAIT y reintentos cada
--       50 ms hasta 30 s (como la 172): sin hacer cola, una petición pendiente no frena a las
--       lecturas que llegan detrás, y sin tener una mientras se espera la otra no hay abrazo con
--       una consulta que lea las dos.
--   4   fuente_serie: la columna (catálogo: nace NOT NULL con un DEFAULT que no reescribe
--       nada), el UPDATE de las series que no son anuales (13.644 de 124.878; recorre la tabla,
--       64 MB), la FK (una pasada de validación) y el trigger. Es lo único que recorre una
--       tabla.
--   5   observacion: el CHECK NOT VALID y los dos triggers, solo catálogo: no lee ninguna fila.
-- MEDIDO (2026-11-27), en un postgis/postgis:16-3.5-alpine con fuente_serie entera (124.878
-- filas, copiada del PC) y una muestra de 612.279 observaciones, con la máquina cargada: el up
-- entero, 0,34-0,59 s (el UPDATE de las 13.644 series no anuales ~0,3 s, la FK ~0,06 s, el resto
-- milisegundos; 2,2 s una vez que un autovacuum de observacion hizo esperar al NOWAIT); el down,
-- 11-20 ms. Ninguna sentencia depende del tamaño de observacion. El trigger de la fecha: nada si
-- la fila trae fecha (el WHEN no llama a la función); 3-5 µs por fila si la calcula.
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío
-- (db/baseline/README.md).

-- ── 1. El vocabulario de frecuencias ────────────────────────────────────────────────
CREATE TABLE indicadores.frecuencia (
    clave    text PRIMARY KEY CHECK (clave ~ '^[a-z]+$'),
    orden    smallint NOT NULL UNIQUE,
    etiqueta text NOT NULL CHECK (btrim(etiqueta) <> '')
);

INSERT INTO indicadores.frecuencia (clave, orden, etiqueta) VALUES
    ('anual',      1, 'Anual'),
    ('semestral',  2, 'Semestral'),
    ('trimestral', 3, 'Trimestral'),
    ('mensual',    4, 'Mensual'),
    ('semanal',    5, 'Semanal'),
    ('diaria',     6, 'Diaria')
ON CONFLICT (clave) DO NOTHING;

COMMENT ON TABLE indicadores.frecuencia IS
    'Frecuencias con que se publica una serie (176, ING-42): vocabulario cerrado. orden: de la '
    'más larga (1, anual) a la más corta. La referencia fuente_serie.frecuencia.';

-- ── 2. Funciones ───────────────────────────────────────────────────────────────────
-- Sin capturas de expresiones regulares: un `~` sin subexpresiones lo resuelve el autómata sin
-- más, y los números se cortan de su sitio (la forma ya está comprobada). Con regexp_match y
-- grupos costaba 20 µs por etiqueta anual y 110-120 µs por mensual o diaria (100.000 llamadas en
-- el contenedor de prueba); así, 1-2,5 µs. Lo paga el trigger de abajo en cada fila sin fecha.
CREATE OR REPLACE FUNCTION indicadores.fecha_de_periodo(p_periodo text)
RETURNS date
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE
AS $$
DECLARE
    anyo   integer;
    mes    integer := 1;
    dia    integer := 1;
    n      integer;
    ultimo integer;
BEGIN
    IF p_periodo ~ '^-?[0-9]{1,4}$' THEN
        -- AAAA: el año, con signo.
        anyo := p_periodo::integer;
    ELSIF p_periodo ~ '^-?[0-9]{1,4}-([ST][0-9]|M[0-9]{2})$' THEN
        IF right(p_periodo, 3) LIKE 'M%' THEN
            -- AAAA-Mnn: el mes nn.
            anyo := left(p_periodo, -4)::integer;
            mes := right(p_periodo, 2)::integer;
            IF mes NOT BETWEEN 1 AND 12 THEN
                RETURN NULL;
            END IF;
        ELSE
            -- AAAA-Sn y AAAA-Tn: el primer mes del semestre o del trimestre.
            anyo := left(p_periodo, -3)::integer;
            n := right(p_periodo, 1)::integer;
            IF substr(p_periodo, length(p_periodo) - 1, 1) = 'S' THEN
                IF n NOT BETWEEN 1 AND 2 THEN
                    RETURN NULL;
                END IF;
                mes := (n - 1) * 6 + 1;
            ELSE
                IF n NOT BETWEEN 1 AND 4 THEN
                    RETURN NULL;
                END IF;
                mes := (n - 1) * 3 + 1;
            END IF;
        END IF;
    ELSIF p_periodo ~ '^-?[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN
        -- AAAA-MM-DD: ese día (diaria) o el primero de la semana (semanal).
        anyo := left(p_periodo, -6)::integer;
        mes := substr(p_periodo, length(p_periodo) - 4, 2)::integer;
        dia := right(p_periodo, 2)::integer;
        IF mes NOT BETWEEN 1 AND 12 OR dia < 1 THEN
            RETURN NULL;
        END IF;
        IF dia > 28 THEN
            -- Los días del mes, con la cuenta proléptica de Postgres y de la app: años
            -- astronómicos (el 1 a. C. es el 0, bisiesto).
            n := CASE WHEN anyo < 0 THEN anyo + 1 ELSE anyo END;
            ultimo := CASE WHEN mes = 2 THEN
                               CASE WHEN n % 4 = 0 AND (n % 100 <> 0 OR n % 400 = 0)
                                    THEN 29 ELSE 28 END
                           WHEN mes IN (4, 6, 9, 11) THEN 30
                           ELSE 31 END;
            IF dia > ultimo THEN
                RETURN NULL;
            END IF;
        END IF;
    ELSE
        RETURN NULL;
    END IF;
    -- Sin año 0; antes del 4713 a. C. no hay date.
    IF anyo = 0 OR anyo < -4713 THEN
        RETURN NULL;
    END IF;
    RETURN make_date(anyo, mes, dia);
END $$;

COMMENT ON FUNCTION indicadores.fecha_de_periodo(text) IS
    'Primer día del periodo de una etiqueta (176, ING-42): AAAA (1 a 4 cifras, con signo: '
    'negativo = a. C., sin año 0) el 1 de enero; AAAA-S1/S2 enero/julio; AAAA-T1..T4 el primer '
    'día del primer mes del trimestre; AAAA-M01..M12 el día 1; AAAA-MM-DD ese día (diaria; '
    'semanal: su primer día). Lo que no entiende (año 0, día inexistente, T5, M1, antes del '
    '4713 a. C.): NULL, nunca error. Igual que intervaloDePeriodo(...).inicio de la app '
    '(web/lib/core/tiempo.ts); casos en ingest/tests/fixtures/fecha_de_periodo.tsv.';

CREATE OR REPLACE FUNCTION indicadores.observacion_fecha()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.periodo IS DISTINCT FROM OLD.periodo
       AND NEW.fecha IS NOT DISTINCT FROM OLD.fecha THEN
        NEW.fecha := NULL;  -- era la del periodo viejo
    END IF;
    IF NEW.fecha IS NULL THEN
        NEW.fecha := indicadores.fecha_de_periodo(NEW.periodo);
        IF NEW.fecha IS NULL THEN
            RAISE EXCEPTION 'observación sin fecha: el periodo % no es una etiqueta que '
                            'indicadores.fecha_de_periodo entienda, y la carga no manda fecha',
                            quote_nullable(NEW.periodo)
                  USING ERRCODE = 'not_null_violation',
                        SCHEMA = 'indicadores', TABLE = 'observacion', COLUMN = 'fecha',
                        DETAIL = format('serie_id %s, nivel %s, código %s', NEW.serie_id,
                                        quote_nullable(NEW.nivel), quote_nullable(NEW.codigo_ine)),
                        HINT = 'Etiquetas: AAAA (con signo, sin año 0), AAAA-S1..S2, '
                               'AAAA-T1..T4, AAAA-M01..M12, AAAA-MM-DD; o manda la fecha.';
        END IF;
    END IF;
    RETURN NEW;
END $$;

COMMENT ON FUNCTION indicadores.observacion_fecha() IS
    'Triggers trg_observacion_fecha y trg_observacion_fecha_upd (176): fecha := '
    'coalesce(fecha, fecha_de_periodo(periodo)); se recalcula si un UPDATE cambia el periodo sin '
    'tocar la fecha; error (not_null_violation) si no hay fecha.';

CREATE OR REPLACE FUNCTION indicadores.fuente_serie_frecuencia()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.frecuencia IS NOT DISTINCT FROM OLD.frecuencia
           AND NEW.periodicidad IS DISTINCT FROM OLD.periodicidad THEN
            NEW.frecuencia := NULL;               -- un cargador viejo: manda periodicidad
        ELSIF NEW.periodicidad IS NOT DISTINCT FROM OLD.periodicidad
              AND NEW.frecuencia IS DISTINCT FROM OLD.frecuencia THEN
            NEW.periodicidad := NEW.frecuencia;   -- uno nuevo: manda frecuencia
        END IF;
    ELSIF NEW.frecuencia IS NOT NULL AND NEW.periodicidad = '' THEN
        NEW.periodicidad := NEW.frecuencia;       -- alta nueva sin periodicidad (su DEFAULT)
    END IF;
    IF NEW.frecuencia IS NULL THEN
        NEW.frecuencia := NEW.periodicidad;
    ELSIF NEW.frecuencia IS DISTINCT FROM NEW.periodicidad THEN
        RAISE EXCEPTION 'serie con frecuencia % y periodicidad %: tienen que ser iguales',
                        quote_literal(NEW.frecuencia), quote_nullable(NEW.periodicidad)
              USING ERRCODE = 'check_violation',
                    SCHEMA = 'indicadores', TABLE = 'fuente_serie', COLUMN = 'frecuencia',
                    DETAIL = format('fuente %s, serie %s', NEW.source_id, NEW.serie_externa),
                    HINT = 'Escribe solo frecuencia (o las dos iguales).';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM indicadores.frecuencia f WHERE f.clave = NEW.frecuencia) THEN
        RAISE EXCEPTION 'serie sin frecuencia válida: % no es una de %',
                        quote_nullable(NEW.frecuencia),
                        (SELECT string_agg(f.clave, ', ' ORDER BY f.orden)
                           FROM indicadores.frecuencia f)
              USING ERRCODE = 'foreign_key_violation',
                    SCHEMA = 'indicadores', TABLE = 'fuente_serie', COLUMN = 'frecuencia',
                    DETAIL = format('fuente %s, serie %s', NEW.source_id, NEW.serie_externa),
                    HINT = 'La periodicidad del catálogo de series (series_catalog.csv) tiene '
                           'que ser una de indicadores.frecuencia.';
    END IF;
    RETURN NEW;
END $$;

COMMENT ON FUNCTION indicadores.fuente_serie_frecuencia() IS
    'Trigger trg_fuente_serie_frecuencia (176): mantiene frecuencia = periodicidad. Si solo '
    'cambia una, la otra la sigue; si las dos difieren, error; si no es una de '
    'indicadores.frecuencia, error que lista las válidas.';

-- ── 3. Las dos tablas a la vez, sin hacer cola ──────────────────────────────────────
-- Un LOCK que falla dentro del bloque suelta lo que hubiera tomado (subtransacción).
DO $$
DECLARE
    intento int := 0;
BEGIN
    LOOP
        BEGIN
            LOCK TABLE indicadores.fuente_serie, indicadores.observacion
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin ACCESS EXCLUSIVE sobre fuente_serie y observacion tras 30 s: '
                                'hay consultas, cargas o un autovacuum largos en curso'
                      USING HINT = 'Espera a que acaben y repite (migrate force 175; migrate up).';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
END $$;

-- ── 4. fuente_serie.frecuencia ──────────────────────────────────────────────────────
-- Sin reescribir la tabla entera: la columna nace NOT NULL con un DEFAULT constante (Postgres
-- 11+ lo guarda en el catálogo y no toca ninguna fila), el DEFAULT se quita en el acto (las
-- filas de antes lo conservan como su valor; ninguna fila nueva lo hereda) y el UPDATE solo
-- toca las series cuya periodicidad es otra. 'anual' porque es la de 9 de cada 10 series: es
-- un atajo de rendimiento, no de resultado (con otro valor saldría lo mismo, más lento).
-- Medido: actualizar las 124.878 filas costaba 3,2-4,0 s bajo el lock (cinco índices, uno GIN);
-- así, ~0,4 s (13.644 filas).
ALTER TABLE indicadores.fuente_serie ADD COLUMN frecuencia text NOT NULL DEFAULT 'anual';
ALTER TABLE indicadores.fuente_serie ALTER COLUMN frecuencia DROP DEFAULT;

UPDATE indicadores.fuente_serie SET frecuencia = periodicidad
 WHERE frecuencia IS DISTINCT FROM periodicidad;

-- La FK después del UPDATE (valida en una pasada, en vez de un control por fila actualizada).
-- Si alguna periodicidad no es de las seis, falla aquí y nombra la fila.
ALTER TABLE indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_frecuencia_fkey FOREIGN KEY (frecuencia)
        REFERENCES indicadores.frecuencia (clave);

CREATE TRIGGER trg_fuente_serie_frecuencia
    BEFORE INSERT OR UPDATE OF periodicidad, frecuencia ON indicadores.fuente_serie
    FOR EACH ROW EXECUTE FUNCTION indicadores.fuente_serie_frecuencia();

COMMENT ON COLUMN indicadores.fuente_serie.frecuencia IS
    'Frecuencia de la serie (176, ING-42): FK a indicadores.frecuencia, NOT NULL. Igual a '
    'periodicidad (el texto de antes, que se queda mientras haya quien lo lea): las mantiene '
    'iguales trg_fuente_serie_frecuencia.';

-- ── 5. observacion: la fecha ────────────────────────────────────────────────────────
ALTER TABLE indicadores.observacion
    ADD CONSTRAINT observacion_fecha_no_nula CHECK (fecha IS NOT NULL) NOT VALID;

CREATE TRIGGER trg_observacion_fecha
    BEFORE INSERT ON indicadores.observacion
    FOR EACH ROW WHEN (NEW.fecha IS NULL)
    EXECUTE FUNCTION indicadores.observacion_fecha();

CREATE TRIGGER trg_observacion_fecha_upd
    BEFORE UPDATE ON indicadores.observacion
    FOR EACH ROW WHEN (NEW.fecha IS NULL OR NEW.periodo IS DISTINCT FROM OLD.periodo)
    EXECUTE FUNCTION indicadores.observacion_fecha();

COMMENT ON COLUMN indicadores.observacion.fecha IS
    'Primer día del periodo (176, ING-42), o la fecha que mandó la fuente (104.579 trimestres '
    'llevan la de su último mes: para el periodo, la etiqueta manda). Si no viene, la pone '
    'trg_observacion_fecha con indicadores.fecha_de_periodo(periodo). Obligatoria para lo nuevo '
    '(CHECK observacion_fecha_no_nula NOT VALID); las filas de antes las rellena '
    'fechas-completar y la 177 la hace NOT NULL.';

-- ── 6. Permisos de la web (148) ────────────────────────────────────────────────────
-- Explícito, como la 169, la 171 y la 175 (las DEFAULT PRIVILEGES valen solo si migra el mismo
-- rol). fuente_serie.frecuencia ya la cubre el SELECT de la tabla.
GRANT SELECT ON indicadores.frecuencia TO app_web;
GRANT EXECUTE ON FUNCTION indicadores.fecha_de_periodo(text) TO app_web;
