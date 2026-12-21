-- 178 · El Congreso y la participación en las tablas genéricas (fase 5 de la generalización, I1).
--
-- POR QUÉ. Las elecciones de fuera (117) y las españolas que no son el Congreso (155) viven en
-- las tablas genéricas (`circunscripcion`, `resultado`); las diez generales del Congreso, solo en
-- las españolas de siempre (`resultado_provincia`, `censo_participacion`), y las dos vistas que
-- lee la app (`v_resultado_circunscripcion`, `v_regla_circunscripcion`) las unían con una rama a
-- medida llena de literales ('ES-CD', 'ine_provincia', geo.provincia, escanos_congreso; 158).
-- Tampoco había dónde guardar la participación de una elección que no fuera española (ING-51).
--
-- QUÉ CAMBIA.
--   elections.participacion  NUEVA: censo, votantes, válidos, blancos y nulos por (elección,
--       entidad, vuelta, tier), particionada por elección como `resultado` (con su
--       participacion_default). ING-51.
--   elections.add_resultado_partition(text)  crea también la partición de `participacion`.
--   elections.eleccion.jurisdiccion_id  NOT NULL (las 10 del PC la tienen desde la 117). ELL-34.
--   elections.candidatura.ambito_entidad_id  NUEVA, FK a geo.entidad: el ámbito de la candidatura
--       como entidad del modelo único, relleno desde (ambito_tipo, ambito_ref_id) para provincia y
--       municipio. NULL = el de la jurisdicción (las de ámbito nacional, hoy todas). ING-52.
--   elections.sincronizar_provincias_genericas(eleccion)  NUEVA: copia una elección cuyas
--       circunscripciones son las provincias (el Congreso) a las tablas genéricas: una
--       circunscripción por provincia con la magnitud de su elección (escanos_circunscripcion
--       vigente en la fecha; si no hay fila, la vigente de geo.provincia, como la 158), el
--       resultado por candidatura desde resultado_provincia y la participación desde
--       censo_participacion. Idempotente (ON CONFLICT … DO UPDATE solo si cambia; retira lo que ya
--       no está en las tablas españolas): dos llamadas = una. Se niega con una elección que ya
--       tiene circunscripciones de otro esquema (Senado, europeas, municipales: las carga
--       ingest-mir y sus provincias no son sus circunscripciones). La llama aquí la migración para
--       cada elección con resultado_provincia (y sin circunscripciones de otro esquema) y, desde
--       ahora, `ingest-congreso` al terminar cada carga. ING-49.
--   v_resultado_circunscripcion, v_regla_circunscripcion  solo la rama genérica: mismas columnas,
--       mismo orden, mismos tipos (fijados con casts: vuelta y tier eran integer por el UNION) y,
--       medido, mismas filas (EXCEPT en los dos sentidos = 0 en la BD del PC). ING-49.
--   GRANT SELECT a app_web de participacion.
--
-- QUÉ NO CAMBIA (enmienda E.4 del plan de la fase 5). resultado_provincia, censo_participacion,
-- escanos_circunscripcion, geo.provincia.escanos_congreso y v_resultado_provincia siguen como
-- están: la app los lee todavía y borrarlos es decisión del dueño.
--
-- LOS DATOS (BD del PC, 2026-12-05): 10 elecciones ES-CD, ninguna sin jurisdicción; 52 provincias
-- con una sola entidad cada una (origen_modelo geo.provincia), con el mismo nombre y su código
-- ine_provincia primario = codigo_ine; 722 candidaturas, todas de ámbito nacional. Copia: 520
-- circunscripciones, 6.789 resultados, 520 participaciones.
--
-- PARTICIONES. Las copias del Congreso van a resultado_default y participacion_default, sin
-- partición por elección: crear una partición con FK a geo.entidad cuesta ~0,4 s en la BD del PC
-- (triggers nuevos sobre geo.entidad), 20 de ellas pararían la web varios segundos, y 6.789 + 520
-- filas no piden más. Las elecciones que ya tienen partición dedicada de resultado (las de fuera
-- y las de ingest-mir: ninguna en el PC) la reciben también de participación. Desde aquí
-- add_resultado_partition crea las dos.
--
-- ORDEN Y LOCKS. golang-migrate manda el fichero en una transacción y cada lock dura hasta el
-- COMMIT. Dos tiempos:
--   1-4  lo que no frena lecturas: SHARE ROW EXCLUSIVE sobre geo.entidad y eleccion (las FK de
--        participacion; con NOWAIT y reintentos, para no hacer cola delante de los escritores),
--        la tabla participacion con su partición por defecto (~0,2 s en el PC, por los triggers
--        sobre geo.entidad), las funciones (sin locks de tabla) y la copia: filas nuevas en
--        circunscripcion, resultado y participacion (ROW EXCLUSIVE), invisibles hasta el COMMIT.
--   5-8  de una vez, en una subtransacción con NOWAIT y reintentos cada 50 ms (hasta 30 s):
--        ACCESS EXCLUSIVE sobre las dos vistas (un DROP DEFAULT que no cambia nada: LOCK TABLE
--        sobre una vista bloquearía también sus tablas), eleccion y candidatura; sin cola delante
--        de las lecturas de la web ni abrazo con una consulta que lea una vista y espere a una de
--        sus tablas. Bajo ese lock, solo catálogo: NOT NULL (10 filas), la columna de candidatura
--        con su FK y las dos vistas. Es lo que la web espera como mucho (lecturas de eleccion,
--        candidatura y las vistas de circunscripción). Medido en la BD del PC (ensayo con
--        ROLLBACK, 2026-12-05): ~0,9 s el up entero (escrituras de geo.entidad y eleccion
--        esperan eso), 0,12 s bajo el ACCESS EXCLUSIVE (lecturas).
--
-- No lee datos de la ingesta para decidir nada que falle sobre el baseline vacío: sin elecciones
-- no copia nada (db/baseline/README.md).

-- ── 1. Comprobación previa: ninguna elección sin jurisdicción ─────────────────────────
DO $$
DECLARE faltan text;
BEGIN
    SELECT string_agg(id, ', ' ORDER BY id) INTO faltan
      FROM elections.eleccion WHERE jurisdiccion_id IS NULL;
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION 'elections.eleccion sin jurisdiccion_id: %', faltan
              USING HINT = 'Asigna su jurisdicción (elections.jurisdiccion) antes de la 178.';
    END IF;
END $$;

-- ── 2. La participación genérica (antes de los locks: no frena lecturas) ──────────────
-- Las FK nuevas toman SHARE ROW EXCLUSIVE sobre geo.entidad y eleccion (frena escrituras, no
-- lecturas): primero, sin hacer cola detrás de una carga larga.
DO $$
DECLARE
    intento int := 0;
BEGIN
    LOOP
        BEGIN
            LOCK TABLE geo.entidad, elections.eleccion IN SHARE ROW EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin SHARE ROW EXCLUSIVE sobre geo.entidad y eleccion tras 30 s: '
                                'hay una carga larga en curso'
                      USING HINT = 'Espera a que acabe y repite (migrate force 177; migrate up).';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
END $$;

CREATE TABLE elections.participacion (
    eleccion_id    text     NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    entidad_id     bigint   NOT NULL REFERENCES geo.entidad(id),
    vuelta         smallint NOT NULL DEFAULT 1 CHECK (vuelta IN (1, 2)),
    tier           smallint NOT NULL DEFAULT 1 CHECK (tier IN (1, 2)),
    censo          bigint   CHECK (censo >= 0),
    votantes       bigint   CHECK (votantes >= 0),
    votos_validos  bigint   CHECK (votos_validos >= 0),
    votos_blancos  bigint   CHECK (votos_blancos >= 0),
    votos_nulos    bigint   CHECK (votos_nulos >= 0),
    PRIMARY KEY (eleccion_id, entidad_id, vuelta, tier),
    CONSTRAINT participacion_algun_dato
        CHECK (num_nonnulls(censo, votantes, votos_validos, votos_blancos, votos_nulos) > 0)
) PARTITION BY LIST (eleccion_id);

CREATE TABLE elections.participacion_default
    PARTITION OF elections.participacion DEFAULT;

CREATE INDEX participacion_entidad_idx ON elections.participacion (entidad_id);

COMMENT ON TABLE elections.participacion IS
    'Censo y participacion de una eleccion en una entidad (circunscripcion u otra), vuelta y tier (178). '
    'Una particion por eleccion (elections.add_resultado_partition). El Congreso entra copiado de '
    'censo_participacion por elections.sincronizar_provincias_genericas.';
COMMENT ON COLUMN elections.participacion.censo IS
    'Electores inscritos. NULL = la fuente no lo da (cualquiera de las cinco medidas puede faltar, no todas).';
COMMENT ON COLUMN elections.participacion.votos_blancos IS
    'Votos en blanco (cuentan como validos donde la ley lo dice, como en Espana). NULL donde no existen.';

GRANT SELECT ON elections.participacion TO app_web;

-- La partición de la participación nace con la del resultado. Idempotente.
CREATE OR REPLACE FUNCTION elections.add_resultado_partition(p_eleccion_id text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    sufijo text := replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.resultado
             FOR VALUES IN (%L)',
        'resultado_' || sufijo, p_eleccion_id
    );
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.participacion
             FOR VALUES IN (%L)',
        'participacion_' || sufijo, p_eleccion_id
    );
END;
$$;

COMMENT ON FUNCTION elections.add_resultado_partition(text) IS
    'Crea las particiones dedicadas de elections.resultado y elections.participacion (178) para una '
    'eleccion. Idempotente.';

-- Las elecciones que ya tienen partición de resultado (las de fuera y las de ingest-mir) la
-- tienen también de participación: si no, una fila suya caería en participacion_default y la
-- siguiente carga no podría crear la dedicada.
DO $$
DECLARE r record;
BEGIN
    FOR r IN
        SELECT e.id
          FROM elections.eleccion e
         WHERE EXISTS (
               SELECT 1 FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                WHERE i.inhparent = 'elections.resultado'::regclass
                  AND pg_get_expr(c.relpartbound, c.oid) = format('FOR VALUES IN (%L)', e.id))
         ORDER BY e.id
    LOOP
        PERFORM elections.add_resultado_partition(r.id);
    END LOOP;
END $$;

-- ── 3. La función que copia el Congreso a las tablas genéricas ───────────────────────
CREATE FUNCTION elections.sincronizar_provincias_genericas(p_eleccion text)
RETURNS TABLE (circunscripciones integer, resultados integer, participaciones integer,
               retiradas integer)
LANGUAGE plpgsql
-- Sin los NOTICE «already exists, skipping» de las particiones y la temporal en cada llamada.
SET client_min_messages = warning
AS $$
DECLARE
    -- El esquema con que se nombran las provincias en geo.entidad_codigo (el codigo_ine).
    c_esquema CONSTANT text := 'ine_provincia';
    v_tipo   text;
    v_fecha  date;
    v_otros  text;
    v_sin    text;
    v_prov   smallint[];
    v_ent    bigint[];
    v_esc    smallint[];
    n        integer;
BEGIN
    circunscripciones := 0; resultados := 0; participaciones := 0; retiradas := 0;

    SELECT e.tipo, e.fecha INTO v_tipo, v_fecha FROM elections.eleccion e WHERE e.id = p_eleccion;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sincronizar_provincias_genericas: no existe la eleccion %', p_eleccion
              USING ERRCODE = 'no_data_found';
    END IF;

    SELECT string_agg(DISTINCT ci.esquema, ', ') INTO v_otros
      FROM elections.circunscripcion ci
     WHERE ci.eleccion_id = p_eleccion AND ci.esquema <> c_esquema;
    IF v_otros IS NOT NULL THEN
        RAISE EXCEPTION 'sincronizar_provincias_genericas: % ya tiene circunscripciones de otro '
                        'esquema (%): sus provincias no son sus circunscripciones', p_eleccion, v_otros
              USING HINT = 'Solo para las elecciones cuyas circunscripciones son las provincias (el Congreso).';
    END IF;

    -- Las provincias de la elección (las que tienen resultado o participación), su entidad y su
    -- magnitud, en tres arrays paralelos: sin tabla temporal (cada una, decenas de ms de catálogo).
    SELECT array_agg(p.id ORDER BY p.id), array_agg(en.id ORDER BY p.id),
           array_agg(COALESCE(ec.escanos, p.escanos_congreso) ORDER BY p.id)
      INTO v_prov, v_ent, v_esc
      FROM (SELECT rp.provincia_id FROM elections.resultado_provincia rp
             WHERE rp.eleccion_id = p_eleccion
            UNION
            SELECT cp.provincia_id FROM elections.censo_participacion cp
             WHERE cp.eleccion_id = p_eleccion AND cp.provincia_id IS NOT NULL) x
      JOIN geo.provincia p ON p.id = x.provincia_id
      LEFT JOIN geo.entidad en
        ON en.origen_modelo = 'geo.provincia' AND en.codigo_legacy = p.id::text
      LEFT JOIN elections.escanos_circunscripcion ec
        ON ec.provincia_id = p.id AND ec.eleccion_tipo = v_tipo
       AND ec.valid_from <= v_fecha AND (ec.valid_to IS NULL OR v_fecha < ec.valid_to);
    SELECT string_agg(t.provincia_id::text, ', ' ORDER BY t.provincia_id) INTO v_sin
      FROM unnest(v_prov, v_ent) AS t(provincia_id, entidad_id) WHERE t.entidad_id IS NULL;
    IF v_sin IS NOT NULL THEN
        RAISE EXCEPTION 'sincronizar_provincias_genericas: % tiene provincias sin entidad en el '
                        'modelo unico (geo.provincia.id %)', p_eleccion, v_sin;
    END IF;

    -- Sin partición dedicada: las copias van a resultado_default y participacion_default. Crear
    -- una partición con claves foráneas a geo.entidad cuesta ~0,4 s en la BD del PC (triggers
    -- nuevos sobre geo.entidad): veinte pararían varios segundos las escrituras de geo.entidad.

    -- Lo que ya no está en las tablas españolas (ingest-congreso rehace resultado_provincia
    -- entera): fuera de la copia.
    DELETE FROM elections.resultado r
     USING elections.circunscripcion ci
     WHERE ci.eleccion_id = p_eleccion AND ci.esquema = c_esquema
       AND r.eleccion_id = ci.eleccion_id AND r.entidad_id = ci.entidad_id
       AND NOT EXISTS (
             SELECT 1
               FROM elections.resultado_provincia rp
               JOIN unnest(v_prov, v_ent) AS t(provincia_id, entidad_id) ON t.provincia_id = rp.provincia_id
              WHERE rp.eleccion_id = p_eleccion AND t.entidad_id = r.entidad_id
                AND rp.candidatura_id = r.candidatura_id AND r.vuelta = 1 AND r.tier = 1);
    GET DIAGNOSTICS n = ROW_COUNT;
    retiradas := retiradas + n;

    DELETE FROM elections.participacion pa
     USING elections.circunscripcion ci
     WHERE ci.eleccion_id = p_eleccion AND ci.esquema = c_esquema
       AND pa.eleccion_id = ci.eleccion_id AND pa.entidad_id = ci.entidad_id
       AND NOT EXISTS (
             SELECT 1
               FROM elections.censo_participacion cp
               JOIN unnest(v_prov, v_ent) AS t(provincia_id, entidad_id) ON t.provincia_id = cp.provincia_id
              WHERE cp.eleccion_id = p_eleccion AND t.entidad_id = pa.entidad_id
                AND pa.vuelta = 1 AND pa.tier = 1);
    GET DIAGNOSTICS n = ROW_COUNT;
    retiradas := retiradas + n;

    DELETE FROM elections.circunscripcion ci
     WHERE ci.eleccion_id = p_eleccion AND ci.esquema = c_esquema
       AND NOT (ci.tier = 1 AND ci.entidad_id = ANY (COALESCE(v_ent, '{}')));
    GET DIAGNOSTICS n = ROW_COUNT;
    retiradas := retiradas + n;

    INSERT INTO elections.circunscripcion AS ci (eleccion_id, entidad_id, tier, escanos, esquema)
    SELECT p_eleccion, t.entidad_id, 1, t.escanos, c_esquema
      FROM unnest(v_ent, v_esc) AS t(entidad_id, escanos)
    ON CONFLICT (eleccion_id, entidad_id, tier) DO UPDATE
       SET escanos = EXCLUDED.escanos
     WHERE ci.escanos IS DISTINCT FROM EXCLUDED.escanos;
    GET DIAGNOSTICS circunscripciones = ROW_COUNT;

    INSERT INTO elections.resultado AS r
           (eleccion_id, entidad_id, candidatura_id, votos, escanos, vuelta, tier)
    SELECT p_eleccion, t.entidad_id, rp.candidatura_id, rp.votos, rp.escanos, 1, 1
      FROM elections.resultado_provincia rp
      JOIN unnest(v_prov, v_ent) AS t(provincia_id, entidad_id) ON t.provincia_id = rp.provincia_id
     WHERE rp.eleccion_id = p_eleccion
    ON CONFLICT (eleccion_id, entidad_id, candidatura_id, vuelta, tier) DO UPDATE
       SET votos = EXCLUDED.votos, escanos = EXCLUDED.escanos
     WHERE (r.votos, r.escanos) IS DISTINCT FROM (EXCLUDED.votos, EXCLUDED.escanos);
    GET DIAGNOSTICS resultados = ROW_COUNT;

    INSERT INTO elections.participacion AS pa
           (eleccion_id, entidad_id, vuelta, tier,
            censo, votantes, votos_validos, votos_blancos, votos_nulos)
    SELECT p_eleccion, t.entidad_id, 1, 1,
           cp.censo, cp.votantes, cp.votos_validos, cp.votos_blancos, cp.votos_nulos
      FROM elections.censo_participacion cp
      JOIN unnest(v_prov, v_ent) AS t(provincia_id, entidad_id) ON t.provincia_id = cp.provincia_id
     WHERE cp.eleccion_id = p_eleccion
    ON CONFLICT (eleccion_id, entidad_id, vuelta, tier) DO UPDATE
       SET censo = EXCLUDED.censo, votantes = EXCLUDED.votantes,
           votos_validos = EXCLUDED.votos_validos, votos_blancos = EXCLUDED.votos_blancos,
           votos_nulos = EXCLUDED.votos_nulos
     WHERE (pa.censo, pa.votantes, pa.votos_validos, pa.votos_blancos, pa.votos_nulos)
           IS DISTINCT FROM (EXCLUDED.censo, EXCLUDED.votantes, EXCLUDED.votos_validos,
                             EXCLUDED.votos_blancos, EXCLUDED.votos_nulos);
    GET DIAGNOSTICS participaciones = ROW_COUNT;

    RETURN NEXT;
END;
$$;

COMMENT ON FUNCTION elections.sincronizar_provincias_genericas(text) IS
    'Copia una eleccion cuyas circunscripciones son las provincias (el Congreso) de las tablas '
    'espanolas (resultado_provincia, censo_participacion, escanos_circunscripcion) a las genericas '
    '(circunscripcion con esquema ine_provincia, resultado, participacion) (178). Idempotente: '
    'devuelve las filas escritas o retiradas, 0 si ya estaba al dia. La llama ingest-congreso al '
    'terminar cada carga. Se niega si la eleccion tiene circunscripciones de otro esquema.';

-- ── 4. La copia del Congreso, elección a elección ───────────────────────────────────
-- Antes de los ACCESS EXCLUSIVE: solo escribe filas nuevas (ROW EXCLUSIVE sobre circunscripcion,
-- resultado y participacion, que no frena lecturas, y FOR KEY SHARE de las filas a las que
-- apuntan) que nadie ve hasta el COMMIT, cuando las vistas ya leen la rama genérica. Es lo más
-- largo de la migración (las comprobaciones de las FK de 7.829 filas).
DO $$
DECLARE r record;
BEGIN
    FOR r IN
        SELECT e.id FROM elections.eleccion e
         WHERE EXISTS (SELECT 1 FROM elections.resultado_provincia rp WHERE rp.eleccion_id = e.id)
           AND NOT EXISTS (SELECT 1 FROM elections.circunscripcion ci
                            WHERE ci.eleccion_id = e.id AND ci.esquema <> 'ine_provincia')
         ORDER BY e.fecha, e.id
    LOOP
        PERFORM elections.sincronizar_provincias_genericas(r.id);
    END LOOP;
END $$;

-- Los comentarios de lo que cambia bajo el lock, antes (COMMENT toma SHARE UPDATE EXCLUSIVE,
-- que no frena lecturas; CREATE OR REPLACE VIEW conserva el de la vista).
COMMENT ON COLUMN elections.eleccion.jurisdiccion_id IS
    'Quien convoca (elections.jurisdiccion). Obligatoria desde la 178.';

COMMENT ON VIEW elections.v_resultado_circunscripcion IS
    'Resultados por circunscripcion de cualquier eleccion, desde las tablas genericas (el Congreso '
    'tambien, desde la 178). codigo = el codigo de la entidad en el esquema con que se cargo '
    '(circunscripcion.esquema). vuelta y tier son integer (los de la 117-158).';

COMMENT ON VIEW elections.v_regla_circunscripcion IS
    'Regla efectiva de cada circunscripcion de cada eleccion: metodo (el de la circunscripcion o el de '
    'la jurisdiccion), barrera y magnitud (circunscripcion.escanos; el Congreso, con la de su eleccion, '
    'desde la 178).';

-- ── 5. Los locks, de una vez y sin hacer cola ─────────────────────────────────────────
DO $$
DECLARE
    intento int := 0;
    v_lock_timeout text := current_setting('lock_timeout');
BEGIN
    LOOP
        BEGIN
            PERFORM set_config('lock_timeout', '20ms', true);
            ALTER VIEW elections.v_resultado_circunscripcion ALTER COLUMN eleccion_id DROP DEFAULT;
            ALTER VIEW elections.v_regla_circunscripcion ALTER COLUMN eleccion_id DROP DEFAULT;
            LOCK TABLE elections.eleccion, elections.candidatura IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin los locks de la 178 tras 30 s (vistas de circunscripción, '
                                'eleccion, candidatura): hay consultas o cargas largas en curso'
                      USING HINT = 'Espera a que acaben y repite (migrate force 177; migrate up).';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
    PERFORM set_config('lock_timeout', v_lock_timeout, true);
END $$;

-- ── 6. La elección siempre sabe de qué jurisdicción es ────────────────────────────────
ALTER TABLE elections.eleccion ALTER COLUMN jurisdiccion_id SET NOT NULL;

-- ── 7. El ámbito de la candidatura como entidad ──────────────────────────────────────
ALTER TABLE elections.candidatura
    ADD COLUMN ambito_entidad_id bigint REFERENCES geo.entidad(id);

CREATE INDEX candidatura_ambito_entidad_idx ON elections.candidatura (ambito_entidad_id)
    WHERE ambito_entidad_id IS NOT NULL;

COMMENT ON COLUMN elections.candidatura.ambito_entidad_id IS
    'Ambito de la candidatura como entidad del modelo unico (geo.entidad; 178). NULL = el de la '
    'jurisdiccion de la eleccion (ambito nacional). Sustituye a (ambito_tipo, ambito_ref_id), que '
    'se quedan mientras alguien los lea.';

UPDATE elections.candidatura c
   SET ambito_entidad_id = en.id
  FROM (VALUES ('provincia', 'geo.provincia'), ('municipio', 'geo.municipio')) AS m(tipo, origen),
       geo.entidad en
 WHERE c.ambito_tipo = m.tipo
   AND c.ambito_ref_id IS NOT NULL
   AND c.ambito_entidad_id IS NULL
   AND en.origen_modelo = m.origen
   AND en.codigo_legacy = c.ambito_ref_id::text;

-- ── 8. Las vistas, solo con la rama genérica ──────────────────────────────────────────
CREATE OR REPLACE VIEW elections.v_resultado_circunscripcion AS
SELECT v.eleccion_id,
       v.entidad_id,
       v.vuelta::integer AS vuelta,
       v.tier::integer   AS tier,
       ci.esquema,
       cod.codigo,
       e.nombre,
       ci.escanos        AS escanos_circunscripcion,
       v.partido_id, v.sigla, v.nombre AS partido, v.color_hex,
       v.votos::numeric  AS votos,
       v.escanos::bigint AS escanos
  FROM elections.v_resultado v
  JOIN elections.circunscripcion ci
    ON ci.eleccion_id = v.eleccion_id AND ci.entidad_id = v.entidad_id AND ci.tier = v.tier
  JOIN geo.entidad e ON e.id = v.entidad_id
  LEFT JOIN LATERAL (
        SELECT c.codigo
          FROM geo.entidad_codigo c
         WHERE c.entidad_id = v.entidad_id AND c.esquema = ci.esquema
         ORDER BY c.primario DESC, upper_inf(c.vigencia) DESC
         LIMIT 1
       ) cod ON true;

CREATE OR REPLACE VIEW elections.v_regla_circunscripcion AS
SELECT ci.eleccion_id,
       ci.entidad_id,
       ci.tier,
       ci.escanos,
       COALESCE(ci.metodo, r.metodo) AS metodo,
       CASE WHEN ci.metodo IS NULL OR ci.metodo = r.metodo THEN r.umbral_pct END AS umbral_pct,
       CASE WHEN ci.metodo IS NULL OR ci.metodo = r.metodo THEN r.umbral_ambito END AS umbral_ambito,
       r.umbral_base,
       r.magnitud_origen,
       ci.votos_por_elector,
       e.jurisdiccion_id
  FROM elections.circunscripcion ci
  JOIN elections.eleccion e ON e.id = ci.eleccion_id
  LEFT JOIN elections.regla_reparto r
    ON r.jurisdiccion_id = e.jurisdiccion_id
   AND e.fecha >= r.vigente_desde
   AND (r.vigente_hasta IS NULL OR e.fecha < r.vigente_hasta);

