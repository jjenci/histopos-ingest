-- 180 · Las medidas electorales en el catálogo de indicadores (fase 5 de la generalización, I3).
--
-- POR QUÉ. La fase 5 convierte lo electoral en un módulo que lee de la ruta general de datos de
-- la app (`/api/datos`), y esa ruta solo sirve indicadores del catálogo: con su regla de
-- agregación (161-164), su magnitud y sus ejes. Para que votos, escaños, censo o participación se
-- pidan, se agreguen hacia arriba y entren en fórmulas como cualquier otro dato, tienen que
-- existir aquí, con la regla como DATO: los votos se suman; la participación es una media
-- ponderada por el censo; con voto limitado (el Senado) los votos no se suman (ELL-60, ELL-05).
--
-- QUÉ AÑADE.
--   indicadores.indicador.dominio  NUEVA (NULL = del núcleo): el módulo dueño de la medida. La
--       app deja fuera de sus listados del núcleo (administración, metadatos al cliente,
--       vocabulario, «usado como peso», foto del catálogo) toda fila con `dominio`
--       (`to_jsonb(fila) ->> 'dominio' IS NOT NULL`, paso P0 de la app).
--   indicadores.indicador.ejes  NUEVA (NULL = los de sus series, como hasta hoy): los ejes que
--       admite una medida sin series (las de un dominio, que no pasan por `fuente_serie`).
--       Validados contra `dimension` por trigger; el peso_hereda tiene que estar entre ellos.
--   indicadores.dimension.dominio  NUEVA (NULL = del núcleo), con el mismo criterio de la app.
--   indicadores.dimension.abierta  NUEVA (false): un eje abierto admite cualquier valor (no se
--       enumeran los partidos ni las candidaturas en `dimension_valor`). `validar_expresion`
--       acepta cualquier valor de un eje abierto y sigue igual para los demás.
--   Ejes (dominio electoral): jurisdiccion (sus valores, de elections.jurisdiccion), vuelta y
--       tier (1 y 2, los de los CHECK de elections.resultado y participacion), partido y
--       candidatura (abiertos).
--   Indicadores (dominio electoral): votos, escanos, escanos_en_juego, censo_electoral, votantes,
--       votos_validos, votos_blancos, votos_nulos (suma, extensivos), participacion (media
--       ponderada por censo_electoral) y pct_votos (media ponderada por votos_validos), los dos
--       con peso_hereda {jurisdiccion, vuelta, tier}: el peso es el de la misma elección.
--   elections.sincronizar_catalogo()  NUEVA, idempotente: (1) los valores del eje jurisdiccion =
--       las filas de elections.jurisdiccion (nombre = nombre_camara); (2) para toda jurisdicción
--       cuya regla de reparto vigente (la de vigente_desde más reciente) sea `voto_limitado`, las
--       filas de regla_agregacion_expresion que hacen `votos` y `pct_votos` no agregables con
--       {"jurisdiccion": X} (`escanos` sigue sumando); retira las que ya no tocan. Sin literales
--       de jurisdicción. La llaman aquí la migración y, desde ahora, triggers por sentencia en
--       elections.jurisdiccion y elections.regla_reparto.
--
-- QUÉ NO HACE. No copia valores a `observacion` ni a `fuente_serie`: sin series, las medidas no
-- entran en `catalogo_cobertura` ni en `catalogo_variante` (el catálogo del mapa no las ve). Los
-- valores los leerá un proveedor del módulo electoral de la app desde las tablas de elections
-- (179). Ni vocabulario electoral, ni periodos, ni colores (181).
--
-- LOCKS. golang-migrate manda el fichero en una transacción y cada lock dura hasta el COMMIT.
-- Primero, de una vez y sin hacer cola delante de las lecturas de la web (NOWAIT y reintentos
-- cada 50 ms, hasta 30 s): ACCESS EXCLUSIVE sobre indicador y dimension (los ALTER TABLE) y
-- SHARE ROW EXCLUSIVE sobre jurisdiccion y regla_reparto (los CREATE TRIGGER: frena escrituras,
-- no lecturas). Después todo es catálogo pequeño (236 + 10 indicadores, 15 + 5 ejes): la web
-- espera, como mucho, lo que tarda el resto del fichero. Medido en la BD del PC (ensayo con
-- ROLLBACK, 2026-12-05, en la 179): ~60 ms de sentencias bajo el ACCESS EXCLUSIVE; 0,06-1,6 s el
-- up entero según lo que tarde en conseguir los locks (reintentos sin cola); nadie esperando.
--
-- PARA EL PROVEEDOR DE LA APP. Las dos medias exigen pedir el peso con la misma jurisdicción,
-- vuelta y tier (peso_hereda); la regla no agregable del voto limitado solo casa si la expresión
-- pedida lleva `jurisdiccion`. Valores en tanto por ciento (0-100) en participacion y pct_votos.
--
-- No lee datos de la ingesta para decidir nada: sobre el baseline vacío (sin jurisdicciones) crea
-- el catálogo y el eje jurisdiccion queda sin valores hasta que se siembren (db/baseline/README.md).

-- ── 1. Los locks, de una vez ───────────────────────────────────────────────────────────
DO $$
DECLARE
    intento int := 0;
    v_lock_timeout text := current_setting('lock_timeout');
BEGIN
    LOOP
        BEGIN
            PERFORM set_config('lock_timeout', '20ms', true);
            LOCK TABLE indicadores.indicador, indicadores.dimension
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            LOCK TABLE elections.jurisdiccion, elections.regla_reparto
                IN SHARE ROW EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin los locks de la 180 tras 30 s'
                      USING HINT = 'Espera a que acaben las consultas o cargas largas y repite '
                                   '(migrate force 179; migrate up).';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
    PERFORM set_config('lock_timeout', v_lock_timeout, true);
END $$;

-- ── 2. Columnas ────────────────────────────────────────────────────────────────────────
ALTER TABLE indicadores.indicador
    ADD COLUMN dominio text,
    ADD COLUMN ejes    text[],
    ADD CONSTRAINT indicador_dominio_check CHECK (dominio ~ '^[a-z][a-z0-9_]*$'),
    ADD CONSTRAINT indicador_ejes_check CHECK (cardinality(ejes) > 0);

COMMENT ON COLUMN indicadores.indicador.dominio IS
    'Módulo dueño de la medida (180): NULL = del núcleo. Las de un dominio no tienen series: sus '
    'valores los sirve el proveedor de su módulo, y la app las deja fuera de sus listados del núcleo.';
COMMENT ON COLUMN indicadores.indicador.ejes IS
    'Ejes (dimension.clave) que admite una medida sin series (180), p. ej. las de un dominio. '
    'NULL = los de sus series en fuente_serie.dimensiones, como hasta la 179.';

ALTER TABLE indicadores.dimension
    ADD COLUMN dominio text,
    ADD COLUMN abierta boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT dimension_dominio_check CHECK (dominio ~ '^[a-z][a-z0-9_]*$');

COMMENT ON COLUMN indicadores.dimension.dominio IS
    'Módulo dueño del eje (180): NULL = del núcleo. La app no enseña los de un dominio en su '
    'vocabulario del núcleo.';
COMMENT ON COLUMN indicadores.dimension.abierta IS
    'Eje abierto (180): admite cualquier valor y no los enumera en dimension_valor (los partidos, '
    'las candidaturas). validar_expresion acepta cualquier valor de un eje abierto.';

-- ── 3. validar_expresion: un eje abierto admite cualquier valor ────────────────────────
-- Igual que en la 161 para los ejes cerrados (mismos mensajes).
CREATE OR REPLACE FUNCTION indicadores.validar_expresion(expresion jsonb, contexto text) RETURNS void
LANGUAGE plpgsql STABLE AS $fn$
DECLARE k text; v text; ok boolean;
BEGIN
    IF jsonb_typeof(expresion) <> 'object' THEN
        RAISE EXCEPTION '% debe ser un objeto jsonb', contexto;
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each_text(expresion) LOOP
        IF v IS NULL THEN
            ok := EXISTS (SELECT 1 FROM indicadores.dimension d WHERE d.clave = k);
        ELSE
            ok := EXISTS (SELECT 1 FROM indicadores.dimension_valor dv
                           WHERE dv.dimension = k AND dv.valor = v)
               OR EXISTS (SELECT 1 FROM indicadores.dimension d WHERE d.clave = k AND d.abierta);
        END IF;
        IF NOT ok THEN
            RAISE EXCEPTION 'dimension desconocida %=% en %', k, v, contexto;
        END IF;
    END LOOP;
END $fn$;

COMMENT ON FUNCTION indicadores.validar_expresion(jsonb, text) IS
    'Valida una expresión (objeto eje → valor; null = eje ausente) contra el vocabulario de '
    'dimension/dimension_valor (161); un eje abierto admite cualquier valor (180). La usan los '
    'triggers de expresion_defecto (097), peso_dimensiones y regla_agregacion_expresion.cuando.';

-- ── 4. Los ejes de una medida ──────────────────────────────────────────────────────────
CREATE FUNCTION indicadores.validar_ejes_indicador() RETURNS trigger
LANGUAGE plpgsql AS $fn$
DECLARE eje text;
BEGIN
    IF NEW.ejes IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT e INTO eje
      FROM unnest(NEW.ejes) AS e
     WHERE e IS NULL OR NOT EXISTS (SELECT 1 FROM indicadores.dimension d WHERE d.clave = e)
     LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'eje desconocido % en los ejes del indicador %', coalesce(eje, 'NULL'),
              NEW.codigo;
    END IF;
    IF cardinality(NEW.ejes) <> (SELECT count(DISTINCT e) FROM unnest(NEW.ejes) AS e) THEN
        RAISE EXCEPTION 'ejes repetidos en el indicador %', NEW.codigo;
    END IF;
    -- El peso se pide con la expresión pedida en sus ejes heredados: tienen que ser de la medida.
    SELECT h INTO eje FROM unnest(NEW.peso_hereda) AS h WHERE h <> ALL (NEW.ejes) LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'el peso_hereda de % nombra el eje %, que no está entre sus ejes',
              NEW.codigo, eje;
    END IF;
    RETURN NEW;
END $fn$;

CREATE TRIGGER trg_indicador_ejes
    BEFORE INSERT OR UPDATE OF ejes, peso_hereda ON indicadores.indicador
    FOR EACH ROW EXECUTE FUNCTION indicadores.validar_ejes_indicador();

-- ── 5. Los ejes electorales ────────────────────────────────────────────────────────────
INSERT INTO indicadores.dimension
    (clave, nombre, descripcion, ausencia, ausencia_abrev, orden, abierta, dominio)
VALUES
 ('jurisdiccion', 'Jurisdicción',
  'Cámara o tipo de elección de un país (Congreso, Senado, europeas, municipales…): el conjunto de elecciones al que pertenece el dato. Sus valores son los de elections.jurisdiccion y los mantiene elections.sincronizar_catalogo().',
  'la de la elección del dato (cada elección es de una sola jurisdicción)', 'la de la elección',
  101, false, 'electoral'),
 ('vuelta', 'Vuelta',
  'Vuelta de la elección en los sistemas a dos vueltas.',
  'primera vuelta (la única en casi todas)', 'primera vuelta', 102, false, 'electoral'),
 ('tier', 'Nivel de reparto',
  'Nivel del reparto de escaños en los sistemas con más de uno: las circunscripciones de base y la lista o la compensación (Bundestag, Italia).',
  'primer nivel (el único en casi todas)', 'primer nivel', 103, false, 'electoral'),
 ('partido', 'Partido',
  'Partido político: su id en elections.partido (el canónico si lo tiene). Eje abierto: admite cualquier partido sin enumerarlos aquí.',
  'todos los partidos (el total)', 'todos los partidos', 104, true, 'electoral'),
 ('candidatura', 'Candidatura',
  'Candidatura de una elección: su id en elections.candidatura, la lista que se presenta (una coalición o la marca local de un partido). Eje abierto.',
  'todas las candidaturas (el total)', 'todas las candidaturas', 105, true, 'electoral')
ON CONFLICT DO NOTHING;

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('vuelta', '1', 'Primera vuelta', '1.ª vuelta', '', 1),
 ('vuelta', '2', 'Segunda vuelta', '2.ª vuelta', '', 2),
 ('tier', '1', 'Primer nivel', 'nivel 1', 'Las circunscripciones de base.', 1),
 ('tier', '2', 'Segundo nivel', 'nivel 2',
  'La lista o la compensación: el segundo voto, el reparto nacional o regional.', 2)
ON CONFLICT DO NOTHING;

-- ── 6. Las medidas electorales ─────────────────────────────────────────────────────────
-- Primero las que se suman: los pesos de las dos medias tienen que existir (FK) y sumarse.
INSERT INTO indicadores.indicador
    (codigo, nombre, unidad_defecto, descripcion, magnitud, agregacion, peso_indicador,
     peso_dimensiones, peso_hereda, ejes, dominio)
VALUES
 ('votos', 'Votos', 'votos',
  'Votos de cada partido o candidatura en una elección. EXTENSIVA: se suman entre ubicaciones, salvo en las jurisdicciones de voto limitado (cada elector vota a varios candidatos, como en el Senado), donde no se agregan. Sus valores los sirve el módulo electoral desde las tablas de elecciones, no hay series.',
  'extensiva', 'suma', NULL, '{}', '{}', '{jurisdiccion,vuelta,tier,partido,candidatura}', 'electoral'),
 ('escanos', 'Escaños', 'escaños',
  'Escaños obtenidos por cada partido o candidatura en una elección. EXTENSIVA: se suman, también con voto limitado.',
  'extensiva', 'suma', NULL, '{}', '{}', '{jurisdiccion,vuelta,tier,partido,candidatura}', 'electoral'),
 ('escanos_en_juego', 'Escaños en juego', 'escaños',
  'Escaños que reparte cada circunscripción en una elección (su magnitud). EXTENSIVA: los de las circunscripciones de una cámara suman sus escaños totales.',
  'extensiva', 'suma', NULL, '{}', '{}', '{jurisdiccion,vuelta,tier}', 'electoral'),
 ('censo_electoral', 'Censo electoral', 'electores',
  'Electores con derecho a voto en una elección. EXTENSIVA: se suma. Es el peso de la participación.',
  'extensiva', 'suma', NULL, '{}', '{}', '{jurisdiccion,vuelta,tier}', 'electoral'),
 ('votantes', 'Votantes', 'votantes',
  'Electores que votaron en una elección (papeletas emitidas). EXTENSIVA: se suma.',
  'extensiva', 'suma', NULL, '{}', '{}', '{jurisdiccion,vuelta,tier}', 'electoral'),
 ('votos_validos', 'Votos válidos', 'votos',
  'Votos válidos de una elección: los de las candidaturas más los votos en blanco. Base del porcentaje de voto y de la barrera electoral. EXTENSIVA: se suma. Es el peso del porcentaje de voto.',
  'extensiva', 'suma', NULL, '{}', '{}', '{jurisdiccion,vuelta,tier}', 'electoral'),
 ('votos_blancos', 'Votos en blanco', 'votos',
  'Votos en blanco de una elección. EXTENSIVA: se suma.',
  'extensiva', 'suma', NULL, '{}', '{}', '{jurisdiccion,vuelta,tier}', 'electoral'),
 ('votos_nulos', 'Votos nulos', 'votos',
  'Votos nulos de una elección. EXTENSIVA: se suma.',
  'extensiva', 'suma', NULL, '{}', '{}', '{jurisdiccion,vuelta,tier}', 'electoral'),
 ('participacion', 'Participación', '% del censo',
  'Votantes sobre el censo electoral, en tanto por ciento (0-100). INTENSIVA: media ponderada por el censo electoral de la misma elección, que da exactamente votantes entre censo del conjunto.',
  'intensiva', 'media_ponderada', 'censo_electoral', '{}', '{jurisdiccion,vuelta,tier}',
  '{jurisdiccion,vuelta,tier}', 'electoral'),
 ('pct_votos', 'Porcentaje de voto', '% de los votos válidos',
  'Votos de cada partido o candidatura sobre los votos válidos, en tanto por ciento (0-100). INTENSIVA: media ponderada por los votos válidos de la misma elección, que da exactamente votos entre válidos del conjunto; con voto limitado no se agrega.',
  'intensiva', 'media_ponderada', 'votos_validos', '{}', '{jurisdiccion,vuelta,tier}',
  '{jurisdiccion,vuelta,tier,partido,candidatura}', 'electoral')
ON CONFLICT DO NOTHING;

-- ── 7. La sincronización con elections ─────────────────────────────────────────────────
CREATE FUNCTION elections.sincronizar_catalogo()
RETURNS TABLE (valores_altas int, valores_cambios int, valores_bajas int,
               reglas_altas int, reglas_cambios int, reglas_bajas int)
LANGUAGE plpgsql AS $fn$
DECLARE
    -- El eje que nombra la jurisdicción y el método de reparto que impide sumar votos: con voto
    -- limitado cada elector vota a varios candidatos, y ni los votos de un partido ni su
    -- porcentaje sobre las papeletas válidas se pueden sumar entre circunscripciones.
    c_eje     constant text   := 'jurisdiccion';
    c_metodo  constant text   := 'voto_limitado';
    c_medidas constant text[] := ARRAY['votos', 'pct_votos'];
    -- Las reglas que tocan, en dos listas paralelas (medida, cuando).
    v_ind     text[];
    v_cuando  jsonb[];
BEGIN
    -- 1. Valores del eje: uno por jurisdicción, con su cámara de nombre.
    WITH deseado AS (
        SELECT j.id AS valor, coalesce(nullif(btrim(j.nombre_camara), ''), j.id) AS nombre,
               (row_number() OVER (ORDER BY j.id))::smallint AS orden
          FROM elections.jurisdiccion j
    ), escrito AS (
        INSERT INTO indicadores.dimension_valor AS dv (dimension, valor, nombre, orden)
        SELECT c_eje, d.valor, d.nombre, d.orden FROM deseado d
        ON CONFLICT (dimension, valor) DO UPDATE
           SET nombre = EXCLUDED.nombre, orden = EXCLUDED.orden
         WHERE (dv.nombre, dv.orden) IS DISTINCT FROM (EXCLUDED.nombre, EXCLUDED.orden)
        RETURNING (xmax = 0) AS alta
    )
    SELECT count(*) FILTER (WHERE alta), count(*) FILTER (WHERE NOT alta)
      INTO valores_altas, valores_cambios FROM escrito;

    -- 2. Las reglas no agregables: (medida, {jurisdiccion: X}) para cada jurisdicción cuya regla
    --    de reparto vigente (la de vigente_desde más reciente) es de voto limitado.
    SELECT coalesce(array_agg(i.codigo ORDER BY i.codigo, v.jurisdiccion_id), '{}'),
           coalesce(array_agg(jsonb_build_object(c_eje, v.jurisdiccion_id)
                              ORDER BY i.codigo, v.jurisdiccion_id), '{}')
      INTO v_ind, v_cuando
      FROM (SELECT DISTINCT ON (r.jurisdiccion_id) r.jurisdiccion_id, r.metodo
              FROM elections.regla_reparto r
             ORDER BY r.jurisdiccion_id, r.vigente_desde DESC) v
      JOIN indicadores.indicador i ON i.codigo = ANY (c_medidas)
     WHERE v.metodo = c_metodo;

    -- Las que escribe esta función son las de una medida de la lista, no agregables y con la
    -- jurisdicción como único eje: fuera las que ya no tocan.
    DELETE FROM indicadores.regla_agregacion_expresion r
     WHERE r.indicador = ANY (c_medidas)
       AND r.agregacion = 'no_agregable'
       AND r.cuando ? c_eje
       AND (SELECT count(*) FROM jsonb_object_keys(r.cuando)) = 1
       AND NOT EXISTS (SELECT 1 FROM unnest(v_ind, v_cuando) AS s (indicador, cuando)
                        WHERE s.indicador = r.indicador AND s.cuando = r.cuando);
    GET DIAGNOSTICS reglas_bajas = ROW_COUNT;

    -- Una regla con la misma expresión y otra agregación (escrita a mano) pasa a no agregable.
    UPDATE indicadores.regla_agregacion_expresion r
       SET agregacion = 'no_agregable', peso_indicador = NULL,
           peso_dimensiones = '{}'::jsonb, peso_hereda = '{}'
      FROM unnest(v_ind, v_cuando) AS s (indicador, cuando)
     WHERE r.indicador = s.indicador AND r.cuando = s.cuando
       AND r.agregacion <> 'no_agregable';
    GET DIAGNOSTICS reglas_cambios = ROW_COUNT;

    -- Las nuevas, detrás de las que ya tenga la medida (gana la primera por orden).
    INSERT INTO indicadores.regla_agregacion_expresion (indicador, cuando, orden, agregacion)
    SELECT s.indicador, s.cuando,
           (coalesce((SELECT max(r.orden) FROM indicadores.regla_agregacion_expresion r
                       WHERE r.indicador = s.indicador), 0)
            + row_number() OVER (PARTITION BY s.indicador ORDER BY s.cuando ->> c_eje))::smallint,
           'no_agregable'
      FROM unnest(v_ind, v_cuando) AS s (indicador, cuando)
     WHERE NOT EXISTS (SELECT 1 FROM indicadores.regla_agregacion_expresion r
                        WHERE r.indicador = s.indicador AND r.cuando = s.cuando);
    GET DIAGNOSTICS reglas_altas = ROW_COUNT;

    -- 3. Fuera los valores de jurisdicciones que ya no existen (después de sus reglas).
    DELETE FROM indicadores.dimension_valor dv
     WHERE dv.dimension = c_eje
       AND NOT EXISTS (SELECT 1 FROM elections.jurisdiccion j WHERE j.id = dv.valor);
    GET DIAGNOSTICS valores_bajas = ROW_COUNT;

    RETURN NEXT;
END $fn$;

COMMENT ON FUNCTION elections.sincronizar_catalogo() IS
    'Mantiene lo electoral del catálogo de indicadores (180): los valores del eje jurisdiccion '
    '(= elections.jurisdiccion) y, para cada jurisdicción cuya regla de reparto vigente es de voto '
    'limitado, las reglas que hacen votos y pct_votos no agregables con {jurisdiccion: X}. '
    'Idempotente; devuelve lo que cambió. La llaman los triggers por sentencia de jurisdiccion y '
    'regla_reparto.';

CREATE FUNCTION elections.trg_sincronizar_catalogo() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    PERFORM elections.sincronizar_catalogo();
    RETURN NULL;
END $fn$;

CREATE TRIGGER trg_jurisdiccion_catalogo
    AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON elections.jurisdiccion
    FOR EACH STATEMENT EXECUTE FUNCTION elections.trg_sincronizar_catalogo();
CREATE TRIGGER trg_regla_reparto_catalogo
    AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON elections.regla_reparto
    FOR EACH STATEMENT EXECUTE FUNCTION elections.trg_sincronizar_catalogo();

SELECT * FROM elections.sincronizar_catalogo();
