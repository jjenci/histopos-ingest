-- 182 · resultado_de y participacion_de leen la tabla del nivel pedido (fase 5 de la
-- generalización, I5).
--
-- POR QUÉ. La 179 creó elections.resultado_de y elections.participacion_de como un filtro sobre
-- dos vistas que unen todos los niveles (v_resultado_entidad, v_participacion_entidad). Dan lo
-- mismo que las consultas a medida de la app, pero el planificador tiene que planificar las cinco
-- ramas en cada llamada, con la lista de entidades como constante en cada una, y, sin saber
-- cuántas entidades de cada clase hay, elige bucles anidados fila a fila en todas (municipios de
-- España: ~240 ms; provincias: ~4,5 ms solo de planificación). La app ya las usa (el proveedor
-- electoral de /api/datos) y el mapa entero pasa a leer por ellas.
--
-- QUÉ CAMBIA. Solo el cuerpo de las dos funciones (CREATE OR REPLACE): misma firma, mismas
-- columnas, mismos tipos, misma regla. Ahora son PL/pgSQL y despachan por la clase de las
-- entidades pedidas:
--   1. La genérica (`resultado`, `participacion`) para la elección, vuelta y tier pedidos: las
--      entidades con filas ahí salen de ahí, con sus escaños.
--   2. Si la vuelta y el tier son 1 (las tablas de cada clase no tienen otros), el resto de las
--      entidades (las que no tienen filas en la genérica en vuelta 1 y tier 1) se reparte por
--      la tabla de su territorio, por el uuid como la 179: provincia, municipio, sección censal
--      y mesa, con el id de cada una en su tabla. Con pocas entidades (≤ 256: unas provincias,
--      las mesas de una sección), en una sentencia con una búsqueda por índice en cada tabla;
--      con muchas, tabla a tabla de la más pequeña a la más grande, parando cuando ya están
--      todas (un uuid es de un solo territorio: en la BD del PC ninguno está en dos de las
--      cuatro tablas; si lo estuviera, con muchas entidades saldría solo de la primera).
--   3. Solo para las clases que tienen alguna entidad, una consulta a su tabla con la lista de
--      ids del territorio: resultado_provincia / censo_participacion por provincia_id,
--      resultado_municipio / censo_participacion por municipio_id, resultado_mesa / censo_mesa
--      sumados sobre las mesas de cada sección, resultado_mesa / censo_mesa por mesa.
--   Cada sentencia se planifica en cada llamada con sus listas como constantes
--   (plan_cache_mode = force_custom_plan): el planificador sabe cuántas filas trae cada una y
--   elige como la consulta de la app (un plan genérico, a ciegas, sería el de la 179 o peor).
--   Con pocas entidades, las consultas del paso 3 llevan además `id = ANY (lista)` sobre la
--   tabla (`NOT v_pocas OR …`, que el planificador pliega con la constante): así estima bien
--   cuántas filas salen y usa índices en vez de tablas hash; con muchas no, porque estimar
--   miles de constantes cuesta más planificación de la que ahorra. Si la genérica no dio
--   ninguna fila, el reparto no la vuelve a mirar (`v_gen = 0 OR NOT EXISTS …`, igual).
--   Una lista mezclada (entidades de varios niveles en una llamada) sigue valiendo: cada clase
--   sale de su tabla, en la misma llamada.
--   partido_id = COALESCE(canonico_id, id); escaños NULL donde la tabla no los tiene. Sin orden.
--   Una entidad repetida, NULL o que no existe no cambia nada (como `= ANY` en la 179).
--
-- LO QUE YA NO HACEN. Desplegarse dentro de la consulta que las llama (eran SQL de una sentencia):
-- quien las llama recibe sus filas ya calculadas y agrupa encima (el proveedor de la app suma por
-- partido). Para él no cambia nada: una llamada por elección y nivel con la lista como parámetro.
--
-- LAS VISTAS. v_resultado_entidad, v_participacion_entidad y v_eleccion_niveles se quedan como
-- están (la app lee v_eleccion_niveles en el proveedor electoral; las otras dos, solo las pruebas y
-- las consultas a mano). Las dos primeras siguen dando, para cualquier entidad, las mismas filas
-- que estas funciones.
--
-- LOCKS. CREATE OR REPLACE FUNCTION no toma locks de tabla (actualiza su fila de pg_proc); el
-- GRANT tampoco. Las sesiones que estén usando la función siguen con la de antes hasta su
-- siguiente sentencia. Milisegundos. Sin índices nuevos.

-- ── 1. Resultado ──────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION elections.resultado_de(p_eleccion text, p_entidades bigint[],
                                                  p_vuelta integer DEFAULT 1,
                                                  p_tier integer DEFAULT 1)
RETURNS TABLE (entidad_id bigint, candidatura_id integer, partido_id integer, votos bigint,
               escanos integer)
LANGUAGE plpgsql STABLE PARALLEL SAFE
SET plan_cache_mode = force_custom_plan
AS $$
DECLARE
    v_ent    bigint[];  -- las entidades pedidas sin filas en la genérica (vuelta 1, tier 1)
    v_uuid   uuid[];    -- su entity_id, en el mismo orden
    v_quedan integer;   -- cuántas quedan sin clase
    v_gen    bigint;    -- cuántas filas dio la genérica
    v_pocas  boolean := cardinality(p_entidades) <= 256;
    -- Las de cada clase: el id de su territorio y la entidad, en el mismo orden.
    v_tp integer[]; v_ep bigint[];  -- provincia
    v_tm integer[]; v_em bigint[];  -- municipio
    v_ts integer[]; v_es bigint[];  -- sección censal
    v_tx integer[]; v_ex bigint[];  -- mesa
BEGIN
    IF p_eleccion IS NULL OR p_entidades IS NULL THEN
        RETURN;
    END IF;

    -- 1. La genérica manda: circunscripciones, con vuelta y tier propios y sus escaños.
    RETURN QUERY
    SELECT r.entidad_id, r.candidatura_id, COALESCE(pa.canonico_id, pa.id), r.votos,
           r.escanos::integer
      FROM elections.resultado r
      JOIN elections.candidatura c ON c.id = r.candidatura_id
      JOIN elections.partido pa    ON pa.id = c.partido_id
     WHERE r.eleccion_id = p_eleccion
       AND r.entidad_id = ANY (p_entidades)
       AND r.vuelta = p_vuelta
       AND r.tier = p_tier;
    GET DIAGNOSTICS v_gen = ROW_COUNT;

    -- 2. Las tablas de cada clase solo tienen vuelta 1 y tier 1. El resto, por clase.
    IF p_vuelta IS DISTINCT FROM 1 OR p_tier IS DISTINCT FROM 1 THEN
        RETURN;
    END IF;
    IF v_pocas THEN
        -- Pocas (las mesas de una sección, unas provincias): todo en una sentencia, con una
        -- búsqueda por índice en cada tabla y entidad.
        SELECT array_agg(k.tp) FILTER (WHERE k.tp IS NOT NULL),
               array_agg(k.id) FILTER (WHERE k.tp IS NOT NULL),
               array_agg(k.tm) FILTER (WHERE k.tm IS NOT NULL),
               array_agg(k.id) FILTER (WHERE k.tm IS NOT NULL),
               array_agg(k.ts) FILTER (WHERE k.ts IS NOT NULL),
               array_agg(k.id) FILTER (WHERE k.ts IS NOT NULL),
               array_agg(k.tx) FILTER (WHERE k.tx IS NOT NULL),
               array_agg(k.id) FILTER (WHERE k.tx IS NOT NULL)
          INTO v_tp, v_ep, v_tm, v_em, v_ts, v_es, v_tx, v_ex
          FROM (SELECT e.id,
                       (SELECT t.id FROM geo.provincia t WHERE t.entity_id = e.entity_id) AS tp,
                       (SELECT t.id FROM geo.municipio t WHERE t.entity_id = e.entity_id) AS tm,
                       (SELECT t.id FROM geo.seccion_censal t
                         WHERE t.entity_id = e.entity_id) AS ts,
                       (SELECT t.id FROM geo.mesa_electoral t
                         WHERE t.entity_id = e.entity_id) AS tx
                  FROM geo.entidad e
                 WHERE e.id = ANY (p_entidades)
                   AND (v_gen = 0
                        OR NOT EXISTS (SELECT 1 FROM elections.resultado g
                                        WHERE g.eleccion_id = p_eleccion AND g.entidad_id = e.id
                                          AND g.vuelta = 1 AND g.tier = 1))
                OFFSET 0) k;
        v_quedan := 0;
    ELSE
        SELECT array_agg(e.id), array_agg(e.entity_id) INTO v_ent, v_uuid
          FROM geo.entidad e
         WHERE e.id = ANY (p_entidades)
           AND (v_gen = 0
                OR NOT EXISTS (SELECT 1 FROM elections.resultado g
                                WHERE g.eleccion_id = p_eleccion AND g.entidad_id = e.id
                                  AND g.vuelta = 1 AND g.tier = 1));
        v_quedan := coalesce(cardinality(v_ent), 0);
    END IF;
    -- Las de cada clase, de la tabla más pequeña a la más grande; cuando ya están todas, se para.
    IF v_quedan > 0 THEN
        SELECT array_agg(t.id), array_agg(x.eid) INTO v_tp, v_ep
          FROM unnest(v_uuid, v_ent) AS x(u, eid) JOIN geo.provincia t ON t.entity_id = x.u;
        v_quedan := v_quedan - coalesce(cardinality(v_tp), 0);
    END IF;
    IF v_quedan > 0 THEN
        SELECT array_agg(t.id), array_agg(x.eid) INTO v_tm, v_em
          FROM unnest(v_uuid, v_ent) AS x(u, eid) JOIN geo.municipio t ON t.entity_id = x.u;
        v_quedan := v_quedan - coalesce(cardinality(v_tm), 0);
    END IF;
    IF v_quedan > 0 THEN
        SELECT array_agg(t.id), array_agg(x.eid) INTO v_ts, v_es
          FROM unnest(v_uuid, v_ent) AS x(u, eid) JOIN geo.seccion_censal t ON t.entity_id = x.u;
        v_quedan := v_quedan - coalesce(cardinality(v_ts), 0);
    END IF;
    IF v_quedan > 0 THEN
        SELECT array_agg(t.id), array_agg(x.eid) INTO v_tx, v_ex
          FROM unnest(v_uuid, v_ent) AS x(u, eid) JOIN geo.mesa_electoral t ON t.entity_id = x.u;
    END IF;

    -- 3a. Provincia (con sus escaños).
    IF v_tp IS NOT NULL THEN
        RETURN QUERY
        SELECT x.eid, rp.candidatura_id, COALESCE(pa.canonico_id, pa.id), rp.votos::bigint,
               rp.escanos::integer
          FROM unnest(v_tp, v_ep) AS x(tid, eid)
          JOIN elections.resultado_provincia rp
            ON rp.eleccion_id = p_eleccion AND rp.provincia_id = x.tid
          JOIN elections.candidatura c ON c.id = rp.candidatura_id
          JOIN elections.partido pa    ON pa.id = c.partido_id
         WHERE (NOT v_pocas OR rp.provincia_id = ANY (v_tp));
    END IF;

    -- 3b. Municipio.
    IF v_tm IS NOT NULL THEN
        RETURN QUERY
        SELECT x.eid, rm.candidatura_id, COALESCE(pa.canonico_id, pa.id), rm.votos::bigint,
               NULL::integer
          FROM unnest(v_tm, v_em) AS x(tid, eid)
          JOIN elections.resultado_municipio rm
            ON rm.eleccion_id = p_eleccion AND rm.municipio_id = x.tid
          JOIN elections.candidatura c ON c.id = rm.candidatura_id
          JOIN elections.partido pa    ON pa.id = c.partido_id
         WHERE (NOT v_pocas OR rm.municipio_id = ANY (v_tm));
    END IF;

    -- 3c. Sección: la suma de sus mesas.
    IF v_ts IS NOT NULL THEN
        RETURN QUERY
        SELECT s.eid, s.candidatura_id, COALESCE(pa.canonico_id, pa.id), s.votos, NULL::integer
          FROM (SELECT x.eid, rm.candidatura_id, sum(rm.votos)::bigint AS votos
                  FROM unnest(v_ts, v_es) AS x(tid, eid)
                  JOIN geo.mesa_electoral me ON me.seccion_id = x.tid
                  JOIN elections.resultado_mesa rm
                    ON rm.eleccion_id = p_eleccion AND rm.mesa_id = me.id
                 WHERE (NOT v_pocas OR me.seccion_id = ANY (v_ts))
                 GROUP BY x.eid, rm.candidatura_id) s
          JOIN elections.candidatura c ON c.id = s.candidatura_id
          JOIN elections.partido pa    ON pa.id = c.partido_id;
    END IF;

    -- 3d. Mesa.
    IF v_tx IS NOT NULL THEN
        RETURN QUERY
        SELECT x.eid, rm.candidatura_id, COALESCE(pa.canonico_id, pa.id), rm.votos::bigint,
               NULL::integer
          FROM unnest(v_tx, v_ex) AS x(tid, eid)
          JOIN elections.resultado_mesa rm
            ON rm.eleccion_id = p_eleccion AND rm.mesa_id = x.tid
          JOIN elections.candidatura c ON c.id = rm.candidatura_id
          JOIN elections.partido pa    ON pa.id = c.partido_id
         WHERE (NOT v_pocas OR rm.mesa_id = ANY (v_tx));
    END IF;
END
$$;

COMMENT ON FUNCTION elections.resultado_de(text, bigint[], integer, integer) IS
    'Votos y escanos de una eleccion (vuelta y tier) en una lista de entidades de cualquier nivel, '
    'por candidatura y con el partido canonico (179; desde la 182 lee la tabla de la clase de cada '
    'entidad). Las mismas filas que v_resultado_entidad; sin orden. Una entidad sin datos no sale.';

-- ── 2. Participación ──────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION elections.participacion_de(p_eleccion text, p_entidades bigint[],
                                                      p_vuelta integer DEFAULT 1,
                                                      p_tier integer DEFAULT 1)
RETURNS TABLE (entidad_id bigint, censo bigint, votantes bigint, votos_validos bigint,
               votos_blancos bigint, votos_nulos bigint)
LANGUAGE plpgsql STABLE PARALLEL SAFE
SET plan_cache_mode = force_custom_plan
AS $$
DECLARE
    v_ent    bigint[];  -- las entidades pedidas sin filas en la genérica (vuelta 1, tier 1)
    v_uuid   uuid[];    -- su entity_id, en el mismo orden
    v_quedan integer;   -- cuántas quedan sin clase
    v_gen    bigint;    -- cuántas filas dio la genérica
    v_pocas  boolean := cardinality(p_entidades) <= 256;
    -- Las de cada clase: el id de su territorio y la entidad, en el mismo orden.
    v_tp integer[]; v_ep bigint[];  -- provincia
    v_tm integer[]; v_em bigint[];  -- municipio
    v_ts integer[]; v_es bigint[];  -- sección censal
    v_tx integer[]; v_ex bigint[];  -- mesa
BEGIN
    IF p_eleccion IS NULL OR p_entidades IS NULL THEN
        RETURN;
    END IF;

    -- 1. La genérica manda.
    RETURN QUERY
    SELECT p.entidad_id, p.censo, p.votantes, p.votos_validos, p.votos_blancos, p.votos_nulos
      FROM elections.participacion p
     WHERE p.eleccion_id = p_eleccion
       AND p.entidad_id = ANY (p_entidades)
       AND p.vuelta = p_vuelta
       AND p.tier = p_tier;
    GET DIAGNOSTICS v_gen = ROW_COUNT;

    -- 2. El resto, solo en vuelta 1 y tier 1, por clase.
    IF p_vuelta IS DISTINCT FROM 1 OR p_tier IS DISTINCT FROM 1 THEN
        RETURN;
    END IF;
    IF v_pocas THEN
        -- Pocas (las mesas de una sección, unas provincias): todo en una sentencia, con una
        -- búsqueda por índice en cada tabla y entidad.
        SELECT array_agg(k.tp) FILTER (WHERE k.tp IS NOT NULL),
               array_agg(k.id) FILTER (WHERE k.tp IS NOT NULL),
               array_agg(k.tm) FILTER (WHERE k.tm IS NOT NULL),
               array_agg(k.id) FILTER (WHERE k.tm IS NOT NULL),
               array_agg(k.ts) FILTER (WHERE k.ts IS NOT NULL),
               array_agg(k.id) FILTER (WHERE k.ts IS NOT NULL),
               array_agg(k.tx) FILTER (WHERE k.tx IS NOT NULL),
               array_agg(k.id) FILTER (WHERE k.tx IS NOT NULL)
          INTO v_tp, v_ep, v_tm, v_em, v_ts, v_es, v_tx, v_ex
          FROM (SELECT e.id,
                       (SELECT t.id FROM geo.provincia t WHERE t.entity_id = e.entity_id) AS tp,
                       (SELECT t.id FROM geo.municipio t WHERE t.entity_id = e.entity_id) AS tm,
                       (SELECT t.id FROM geo.seccion_censal t
                         WHERE t.entity_id = e.entity_id) AS ts,
                       (SELECT t.id FROM geo.mesa_electoral t
                         WHERE t.entity_id = e.entity_id) AS tx
                  FROM geo.entidad e
                 WHERE e.id = ANY (p_entidades)
                   AND (v_gen = 0
                        OR NOT EXISTS (SELECT 1 FROM elections.participacion g
                                        WHERE g.eleccion_id = p_eleccion AND g.entidad_id = e.id
                                          AND g.vuelta = 1 AND g.tier = 1))
                OFFSET 0) k;
        v_quedan := 0;
    ELSE
        SELECT array_agg(e.id), array_agg(e.entity_id) INTO v_ent, v_uuid
          FROM geo.entidad e
         WHERE e.id = ANY (p_entidades)
           AND (v_gen = 0
                OR NOT EXISTS (SELECT 1 FROM elections.participacion g
                                WHERE g.eleccion_id = p_eleccion AND g.entidad_id = e.id
                                  AND g.vuelta = 1 AND g.tier = 1));
        v_quedan := coalesce(cardinality(v_ent), 0);
    END IF;
    -- Las de cada clase, de la tabla más pequeña a la más grande; cuando ya están todas, se para.
    IF v_quedan > 0 THEN
        SELECT array_agg(t.id), array_agg(x.eid) INTO v_tp, v_ep
          FROM unnest(v_uuid, v_ent) AS x(u, eid) JOIN geo.provincia t ON t.entity_id = x.u;
        v_quedan := v_quedan - coalesce(cardinality(v_tp), 0);
    END IF;
    IF v_quedan > 0 THEN
        SELECT array_agg(t.id), array_agg(x.eid) INTO v_tm, v_em
          FROM unnest(v_uuid, v_ent) AS x(u, eid) JOIN geo.municipio t ON t.entity_id = x.u;
        v_quedan := v_quedan - coalesce(cardinality(v_tm), 0);
    END IF;
    IF v_quedan > 0 THEN
        SELECT array_agg(t.id), array_agg(x.eid) INTO v_ts, v_es
          FROM unnest(v_uuid, v_ent) AS x(u, eid) JOIN geo.seccion_censal t ON t.entity_id = x.u;
        v_quedan := v_quedan - coalesce(cardinality(v_ts), 0);
    END IF;
    IF v_quedan > 0 THEN
        SELECT array_agg(t.id), array_agg(x.eid) INTO v_tx, v_ex
          FROM unnest(v_uuid, v_ent) AS x(u, eid) JOIN geo.mesa_electoral t ON t.entity_id = x.u;
    END IF;

    -- 3a. Provincia.
    IF v_tp IS NOT NULL THEN
        RETURN QUERY
        SELECT x.eid, cp.censo::bigint, cp.votantes::bigint, cp.votos_validos::bigint,
               cp.votos_blancos::bigint, cp.votos_nulos::bigint
          FROM unnest(v_tp, v_ep) AS x(tid, eid)
          JOIN elections.censo_participacion cp
            ON cp.eleccion_id = p_eleccion AND cp.provincia_id = x.tid
         WHERE (NOT v_pocas OR cp.provincia_id = ANY (v_tp));
    END IF;

    -- 3b. Municipio.
    IF v_tm IS NOT NULL THEN
        RETURN QUERY
        SELECT x.eid, cp.censo::bigint, cp.votantes::bigint, cp.votos_validos::bigint,
               cp.votos_blancos::bigint, cp.votos_nulos::bigint
          FROM unnest(v_tm, v_em) AS x(tid, eid)
          JOIN elections.censo_participacion cp
            ON cp.eleccion_id = p_eleccion AND cp.municipio_id = x.tid
         WHERE (NOT v_pocas OR cp.municipio_id = ANY (v_tm));
    END IF;

    -- 3c. Sección: la suma de sus mesas.
    IF v_ts IS NOT NULL THEN
        RETURN QUERY
        SELECT x.eid, sum(cm.censo)::bigint, sum(cm.votantes)::bigint,
               sum(cm.votos_validos)::bigint, sum(cm.votos_blancos)::bigint,
               sum(cm.votos_nulos)::bigint
          FROM unnest(v_ts, v_es) AS x(tid, eid)
          JOIN geo.mesa_electoral me ON me.seccion_id = x.tid
          JOIN elections.censo_mesa cm ON cm.eleccion_id = p_eleccion AND cm.mesa_id = me.id
         WHERE (NOT v_pocas OR me.seccion_id = ANY (v_ts))
         GROUP BY x.eid;
    END IF;

    -- 3d. Mesa.
    IF v_tx IS NOT NULL THEN
        RETURN QUERY
        SELECT x.eid, cm.censo::bigint, cm.votantes::bigint, cm.votos_validos::bigint,
               cm.votos_blancos::bigint, cm.votos_nulos::bigint
          FROM unnest(v_tx, v_ex) AS x(tid, eid)
          JOIN elections.censo_mesa cm ON cm.eleccion_id = p_eleccion AND cm.mesa_id = x.tid
         WHERE (NOT v_pocas OR cm.mesa_id = ANY (v_tx));
    END IF;
END
$$;

COMMENT ON FUNCTION elections.participacion_de(text, bigint[], integer, integer) IS
    'Censo, votantes, validos, blancos y nulos de una eleccion (vuelta y tier) en una lista de '
    'entidades de cualquier nivel (179; desde la 182 lee la tabla de la clase de cada entidad). '
    'Las mismas filas que v_participacion_entidad; sin orden. Una entidad sin datos no sale.';

-- ── 3. Permisos (CREATE OR REPLACE los conserva; se repiten por claridad) ───────────────
GRANT EXECUTE ON FUNCTION elections.resultado_de(text, bigint[], integer, integer),
                          elections.participacion_de(text, bigint[], integer, integer) TO app_web;
