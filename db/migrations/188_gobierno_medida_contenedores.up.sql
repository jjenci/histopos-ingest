-- 188 · «Quién gobierna» como medida, contenedores de un punto y clases de asentamiento
-- (generalización, fase 6, I3).
--
--   · CHECK de magnitud y agregación: `categoria` y `heredar` (indicador, dimension_valor y
--     regla_agregacion_expresion), con la coherencia: una categoría no se suma ni se promedia
--     (heredar o no_agregable) y solo una categoría se hereda.
--   · El indicador `gobierno` («Quién gobierna», historico, categoria, heredar). Sin series: sus
--     valores los da hist.gobierno_celdas.
--   · hist.afiliacion_en(): la afiliación de hist.partido_de con la afirmación de la que sale;
--     hist.partido_de pasa a leerla (mismo resultado).
--   · hist.gobierno_celdas(entidades[], fecha, heredar): en bloque, la misma elección que
--     hist.gobierno_en entidad a entidad (mandato propio antes que heredado; lo heredado sube por
--     geo.entidad_jerarquia, como hoy), con el detalle que montaba la app.
--   · hist.gobierno_cambios(entidades[], desde, hasta, heredar): los tramos en que la celda no
--     cambia (cortando también donde cambia la jerarquía o el puente con la polity).
--   · geo.contenedores_de(entidades[], cartografia, fecha): las unidades que contienen a cada
--     entidad en una cartografía, por la jerarquía declarada o por punto en polígono.
--   · geo.clase_asentamiento: las clases de geo.asentamiento con su etiqueta y su orden.
--   · Un índice de hist.tenure por (polity, rol, posible): el NOT EXISTS de hist.v_mandato cruzaba
--     dos índices sueltos (miles de filas por mandato).

-- ── 1. CHECK de magnitud y agregación ────────────────────────────────────────

ALTER TABLE indicadores.indicador
    DROP CONSTRAINT indicador_magnitud_check,
    DROP CONSTRAINT indicador_agregacion_check,
    ADD CONSTRAINT indicador_magnitud_check
        CHECK (magnitud IN ('extensiva', 'intensiva', 'indice', 'categoria')),
    ADD CONSTRAINT indicador_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable', 'heredar')),
    ADD CONSTRAINT indicador_categoria_check
        CHECK ((magnitud <> 'categoria' OR agregacion IN ('heredar', 'no_agregable'))
               AND (agregacion <> 'heredar' OR magnitud = 'categoria'));

ALTER TABLE indicadores.dimension_valor
    DROP CONSTRAINT dimension_valor_magnitud_check,
    DROP CONSTRAINT dimension_valor_agregacion_check,
    ADD CONSTRAINT dimension_valor_magnitud_check
        CHECK (magnitud IN ('extensiva', 'intensiva', 'indice', 'categoria')),
    ADD CONSTRAINT dimension_valor_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable', 'heredar')),
    ADD CONSTRAINT dimension_valor_categoria_check
        CHECK ((magnitud <> 'categoria' OR agregacion IN ('heredar', 'no_agregable'))
               AND (agregacion <> 'heredar' OR magnitud = 'categoria'));

-- La regla por expresión no tiene magnitud: la coherencia la da la de su indicador.
ALTER TABLE indicadores.regla_agregacion_expresion
    DROP CONSTRAINT regla_agregacion_expresion_agregacion_check,
    ADD CONSTRAINT regla_agregacion_expresion_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable', 'heredar'));

-- ── 2. El indicador `gobierno` ───────────────────────────────────────────────

INSERT INTO indicadores.indicador
    (codigo, nombre, unidad_defecto, descripcion, magnitud, agregacion, peso_indicador,
     peso_dimensiones, peso_hereda, dominio)
VALUES
 ('gobierno', 'Quién gobierna', '',
  'Quién gobierna cada unidad en una fecha: el jefe de gobierno (o el de Estado, si no lo hay) con mandato vigente y su partido. CATEGÓRICA: el valor es el partido. No se suma: una unidad sin mandato propio hereda el de la unidad que la contiene. Sin series: lo calcula hist.gobierno_celdas a partir de los mandatos.',
  'categoria', 'heredar', NULL, '{}', '{}', 'historico')
ON CONFLICT DO NOTHING;

-- hist.v_mandato descarta un mandato de una fuente que pisa uno editorial de la misma polity y
-- rol (NOT EXISTS por polity, rol y solape de lo posible). Con los dos índices sueltos, Postgres
-- cruzaba el de la polity con el de lo posible (miles de filas por mandato): con este, unas pocas.
CREATE INDEX ix_tenure_polity_role_possible ON hist.tenure USING gist (polity_id, role, possible);

-- ── 3. La afiliación con su afirmación ───────────────────────────────────────

-- El cuerpo de hist.partido_de (153) con la afirmación elegida: de ella sale la fuente del
-- registro de la celda (raw_source_ids).
CREATE FUNCTION hist.afiliacion_en(p_persona uuid, p_fecha date, p_tenure uuid DEFAULT NULL)
RETURNS TABLE(party_id uuid, fuente text, licencia text, editorial boolean, motivo text,
              assertion_id uuid)
LANGUAGE sql STABLE AS $$
    WITH af AS (
        SELECT a.party_id, a.fuente, a.licencia, a.editorial, a.start_earliest, a.possible,
               a.assertion_id,
               CASE WHEN a.editorial THEN 'editorial'
                    WHEN a.attrs->>'origen' = 'calificador' THEN 'calificador'
                    ELSE 'P102' END AS origen,
               (a.start_earliest IS NOT NULL OR a.start_latest IS NOT NULL
                OR a.end_earliest IS NOT NULL OR a.end_latest IS NOT NULL) AS fechada,
               a.attrs->>'tenure_id' AS tenure_id,
               (SELECT min(ec.code COLLATE "C") FROM hist.entity_code ec
                 WHERE ec.entity_id = a.party_id AND ec.scheme = 'wikidata') AS qid
          FROM hist.v_affiliation a
         WHERE a.person_id = p_persona
    ), cand AS (
        SELECT af.*, CASE af.origen WHEN 'editorial' THEN 1 WHEN 'calificador' THEN 2 ELSE 3 END AS nivel
          FROM af
         WHERE af.possible @> p_fecha
           AND (af.origen <> 'P102' OR af.fechada)
           AND (af.origen <> 'calificador' OR p_tenure IS NULL OR af.tenure_id = p_tenure::text)
        UNION ALL
        SELECT af.*, 4 FROM af
         WHERE af.origen = 'P102' AND NOT af.fechada
           AND (SELECT count(*) FROM af x WHERE x.origen = 'P102' AND NOT x.fechada) = 1
    ), elegido AS (
        SELECT c.party_id, c.fuente, c.licencia, c.editorial,
               CASE c.nivel WHEN 1 THEN 'editorial' WHEN 2 THEN 'calificador'
                            WHEN 3 THEN 'fechado' ELSE 'unico_sin_fecha' END AS motivo,
               c.assertion_id
          FROM cand c
         ORDER BY c.nivel, c.start_earliest DESC NULLS LAST, c.qid COLLATE "C" NULLS LAST, c.party_id
         LIMIT 1
    )
    SELECT * FROM elegido
    UNION ALL
    SELECT NULL::uuid, NULL::text, NULL::text, NULL::boolean,
           CASE WHEN EXISTS (SELECT 1 FROM af WHERE af.origen = 'P102' AND NOT af.fechada)
                THEN 'ambiguo' ELSE 'sin_afiliacion' END,
           NULL::uuid
     WHERE NOT EXISTS (SELECT 1 FROM elegido)
$$;

COMMENT ON FUNCTION hist.afiliacion_en(uuid, date, uuid) IS
    'El partido de una persona en una fecha (la regla de hist.partido_de) con la afirmación de la que sale. 188.';

CREATE OR REPLACE FUNCTION hist.partido_de(p_persona uuid, p_fecha date, p_tenure uuid DEFAULT NULL)
RETURNS TABLE(party_id uuid, fuente text, licencia text, editorial boolean, motivo text)
LANGUAGE sql STABLE AS $$
    SELECT a.party_id, a.fuente, a.licencia, a.editorial, a.motivo
      FROM hist.afiliacion_en(p_persona, p_fecha, p_tenure) a
$$;

-- ── 4. hist.gobierno_celdas ──────────────────────────────────────────────────

CREATE FUNCTION hist.gobierno_celdas(p_entidades bigint[], p_fecha date, p_heredar boolean DEFAULT true)
RETURNS TABLE(entidad_id bigint, entidad_origen_id bigint, origen_nombre text, heredado boolean,
              rol text, tenure_id uuid, persona_id uuid, persona text, qid_persona text,
              partido_id uuid, partido text, sigla text, color_hex text, posicion text,
              posicion_label text, posicion_eje smallint, bloque text, desde date, hasta date,
              "precision" text, cierto boolean, fuente_mandato text, fuente_partido text,
              licencias text[], raw_source_ids text[], motivo_partido text, valor text)
LANGUAGE plpgsql STABLE
-- Un plan con los valores de cada llamada: el genérico no sabe cuántas entidades llegan ni de
-- qué fecha, y con él la subida por la jerarquía de EE. UU. pasaba de 0,1 a 3 s.
SET plan_cache_mode = force_custom_plan
AS $$
#variable_conflict use_column
DECLARE
    v_frente bigint[] := ARRAY(SELECT DISTINCT x FROM unnest(p_entidades) AS x WHERE x IS NOT NULL);
    v_hijo   bigint[] := '{}';
    v_padre  bigint[] := '{}';
    v_h      bigint[];
    v_p      bigint[];
BEGIN
    -- Las aristas de la subida, un nivel cada vez y con la lista entera (hijo_id = ANY): uniendo
    -- hijo a hijo, Postgres usaba el GiST de la exclusión de geo.entidad_jerarquia, que no empieza
    -- por hijo_id (8.132 municipios: 3 s).
    IF p_heredar THEN
        FOR i IN 1..8 LOOP
            SELECT array_agg(j.hijo_id), array_agg(j.padre_id) INTO v_h, v_p
              FROM geo.entidad_jerarquia j
             WHERE j.hijo_id = ANY (v_frente) AND j.tipo = 'contiene' AND j.vigencia @> p_fecha;
            EXIT WHEN v_h IS NULL;
            v_hijo := v_hijo || v_h;
            v_padre := v_padre || v_p;
            v_frente := ARRAY(SELECT DISTINCT x FROM unnest(v_p) AS x);
        END LOOP;
    END IF;
    RETURN QUERY
        WITH RECURSIVE pedidas AS (
            SELECT DISTINCT x AS id FROM unnest(p_entidades) AS x WHERE x IS NOT NULL
        ),
        aristas AS (
            SELECT DISTINCT a.hijo, a.padre FROM unnest(v_hijo, v_padre) AS a(hijo, padre)
        ),
        -- La entidad y, si se hereda, las que la contienen en la fecha (la subida de
        -- hist.gobierno_en, hasta 8 niveles).
        sube AS (
            SELECT p.id AS pedida, p.id AS ent, 0 AS prof FROM pedidas p
            UNION ALL
            SELECT s.pedida, a.padre, s.prof + 1
              FROM sube s
              JOIN aristas a ON a.hijo = s.ent
             WHERE s.prof < 8
        ),
        agentes AS (
            SELECT s.pedida, s.ent, s.prof, e.entity_id AS agente
              FROM sube s JOIN geo.entidad e ON e.id = s.ent
            UNION
            SELECT s.pedida, s.ent, s.prof, c.codigo::uuid
              FROM sube s
              JOIN geo.entidad_codigo c
                ON c.entidad_id = s.ent AND c.esquema = 'hist_polity' AND c.vigencia @> p_fecha
             WHERE c.codigo ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        ),
        -- Un mandato por entidad pedida, con el orden de hist.gobierno_en.
        m AS MATERIALIZED (
            SELECT DISTINCT ON (a.pedida)
                   a.pedida, a.ent, v.id, v.role, v.person_id, v.start_earliest, v.end_latest,
                   v."precision", v.certain, v.fuente, v.licencia, v.assertion_id
              FROM agentes a
              JOIN hist.v_mandato v ON v.polity_id = a.agente
             WHERE v.possible @> p_fecha AND v.role IN ('head_of_government', 'head_of_state')
             ORDER BY a.pedida, a.prof, (v.role = 'head_of_government') DESC, v.editorial DESC,
                      (v.certain @> p_fecha) DESC, v.start_earliest DESC NULLS LAST, v.id
        ),
        -- El partido, una vez por mandato distinto (lo heredado se repite en muchas unidades).
        pd AS MATERIALIZED (
            SELECT t.person_id, t.id, a.*
              FROM (SELECT DISTINCT m.person_id, m.id FROM m) t
              CROSS JOIN LATERAL hist.afiliacion_en(t.person_id, p_fecha, t.id) a
        ),
        pos AS MATERIALIZED (
            SELECT DISTINCT ON (vp.party_id) vp.party_id, vp.posicion, vp.eje, vp.licencia, vp.assertion_id
              FROM hist.v_party_position vp
             WHERE vp.party_id IN (SELECT pd.party_id FROM pd) AND vp.possible @> p_fecha
             ORDER BY vp.party_id, vp.editorial DESC, (vp.eje IS NOT NULL) DESC,
                      (vp.certain @> p_fecha) DESC, vp.start_earliest DESC NULLS LAST, vp.posicion
        ),
        persona AS MATERIALIZED (
            SELECT t.person_id,
                   COALESCE((SELECT n.name FROM hist.entity_name n
                              WHERE n.entity_id = t.person_id AND n.name_kind = 'common'
                              ORDER BY n.is_primary DESC, (n.lang = 'es') DESC NULLS LAST, n.name
                              LIMIT 1),
                            (SELECT pe.note FROM hist.person pe WHERE pe.entity_id = t.person_id)) AS nombre,
                   (SELECT min(ec.code) FROM hist.entity_code ec
                     WHERE ec.entity_id = t.person_id AND ec.scheme = 'wikidata') AS qid
              FROM (SELECT DISTINCT m.person_id FROM m) t
        ),
        partido AS MATERIALIZED (
            SELECT t.party_id,
                   (SELECT n.name FROM hist.entity_name n
                     WHERE n.entity_id = t.party_id AND n.name_kind = 'common'
                     ORDER BY n.is_primary DESC, (n.lang = 'es') DESC NULLS LAST, n.name LIMIT 1) AS nombre,
                   COALESCE(ep.sigla,
                            (SELECT n.name FROM hist.entity_name n
                              WHERE n.entity_id = t.party_id AND n.name_kind = 'short'
                              ORDER BY n.is_primary DESC, n.name LIMIT 1)) AS sigla,
                   COALESCE(NULLIF(ep.color_hex::text, '#888888'), NULLIF(ec.color_hex::text, '#888888'),
                            hp.color_hex, '#' || substr(md5(t.party_id::text), 1, 6)) AS color_hex,
                   ec.sigla AS sigla_canonica
              FROM (SELECT DISTINCT pd.party_id FROM pd WHERE pd.party_id IS NOT NULL) t
              LEFT JOIN hist.party hp ON hp.entity_id = t.party_id
              LEFT JOIN elections.partido ep ON ep.entity_id = hp.partido_entity_id
              LEFT JOIN elections.partido ec ON ec.id = ep.canonico_id
        ),
        -- La fuente del registro de cada afirmación (sin fuente: la editorial).
        fuente AS MATERIALIZED (
            SELECT x.assertion_id,
                   CASE WHEN a.source_id IS NULL THEN 'datamaps_editorial' ELSE s.raw_source_id END AS raw_source_id
              FROM (SELECT m.assertion_id FROM m
                    UNION SELECT pd.assertion_id FROM pd
                    UNION SELECT pos.assertion_id FROM pos) x
              JOIN hist.assertion a ON a.id = x.assertion_id
              LEFT JOIN hist.source s ON s.entity_id = a.source_id
        )
        SELECT m.pedida, m.ent, oe.nombre, m.ent <> m.pedida,
               m.role, m.id, m.person_id, pe.nombre, pe.qid,
               pd.party_id, pa.nombre, pa.sigla,
               CASE WHEN pd.party_id IS NOT NULL THEN pa.color_hex END,
               pos.posicion, pp.label, pos.eje,
               COALESCE(
                   (SELECT es.bloque_id FROM elections.espectro es
                     WHERE es.familia = elections.fam_sigla(pa.sigla_canonica)
                       AND es.valid_from <= p_fecha AND (es.valid_to IS NULL OR es.valid_to > p_fecha)
                     ORDER BY es.valid_from DESC LIMIT 1),
                   CASE WHEN pos.eje < 0 THEN 'izquierda' WHEN pos.eje > 0 THEN 'derecha'
                        WHEN pos.eje = 0 THEN 'centro' END),
               m.start_earliest, m.end_latest, m."precision", COALESCE(m.certain @> p_fecha, false),
               m.fuente, pd.fuente,
               ARRAY(SELECT DISTINCT l FROM unnest(ARRAY[m.licencia, pd.licencia, pos.licencia]) l
                      WHERE l IS NOT NULL ORDER BY l),
               ARRAY(SELECT DISTINCT f.raw_source_id FROM fuente f
                      WHERE f.assertion_id IN (m.assertion_id, pd.assertion_id, pos.assertion_id)
                        AND f.raw_source_id IS NOT NULL
                      ORDER BY f.raw_source_id),
               pd.motivo, pd.party_id::text
          FROM m
          JOIN pd ON pd.person_id IS NOT DISTINCT FROM m.person_id AND pd.id = m.id
          LEFT JOIN persona pe ON pe.person_id = m.person_id
          LEFT JOIN partido pa ON pa.party_id = pd.party_id
          LEFT JOIN pos ON pos.party_id = pd.party_id
          LEFT JOIN hist.posicion_politica pp ON pp.key = pos.posicion
          LEFT JOIN geo.entidad oe ON oe.id = m.ent;
END $$;

COMMENT ON FUNCTION hist.gobierno_celdas(bigint[], date, boolean) IS
    'Quién gobierna cada entidad pedida en una fecha: una fila como mucho por entidad, la de hist.gobierno_en (mandato propio antes que heredado), con el detalle, las licencias y las fuentes del registro. valor = el partido. 188.';

-- ── 5. hist.gobierno_cambios ─────────────────────────────────────────────────

-- Los tramos en que la celda (origen, mandato, persona y partido) no cambia. Se corta en cada
-- límite de lo que puede cambiarla: la vigencia de la jerarquía y del puente con la polity, lo
-- posible y lo cierto de los mandatos y lo posible de las afiliaciones de sus personas; en cada
-- corte se elige como hist.gobierno_celdas y se juntan los cortes seguidos iguales.
CREATE FUNCTION hist.gobierno_cambios(p_entidades bigint[], p_desde date, p_hasta date,
                                      p_heredar boolean DEFAULT true)
RETURNS TABLE(entidad_id bigint, entidad_origen_id bigint, heredado boolean, desde date, hasta date,
              tenure_id uuid, persona_id uuid, persona text, partido_id uuid, partido text,
              sigla text, color_hex text, valor text)
LANGUAGE plpgsql STABLE
-- Un plan con los valores de cada llamada (ver hist.gobierno_celdas).
SET plan_cache_mode = force_custom_plan
AS $$
#variable_conflict use_column
DECLARE
    v_tramo  daterange := daterange(p_desde, p_hasta);
    v_frente bigint[] := ARRAY(SELECT DISTINCT x FROM unnest(p_entidades) AS x WHERE x IS NOT NULL);
    v_hijo   bigint[] := '{}';
    v_padre  bigint[] := '{}';
    v_vig    daterange[] := '{}';
    v_h      bigint[];
    v_p      bigint[];
    v_v      daterange[];
BEGIN
    -- Las aristas de la subida que valen en algún momento del tramo, un nivel cada vez (como en
    -- hist.gobierno_celdas).
    IF p_heredar THEN
        FOR i IN 1..8 LOOP
            SELECT array_agg(j.hijo_id), array_agg(j.padre_id), array_agg(j.vigencia)
              INTO v_h, v_p, v_v
              FROM geo.entidad_jerarquia j
             WHERE j.hijo_id = ANY (v_frente) AND j.tipo = 'contiene' AND j.vigencia && v_tramo;
            EXIT WHEN v_h IS NULL;
            v_hijo := v_hijo || v_h;
            v_padre := v_padre || v_p;
            v_vig := v_vig || v_v;
            v_frente := ARRAY(SELECT DISTINCT x FROM unnest(v_p) AS x);
        END LOOP;
    END IF;
    RETURN QUERY
        WITH RECURSIVE pedidas AS (
            SELECT DISTINCT x AS id FROM unnest(p_entidades) AS x WHERE x IS NOT NULL
        ),
        aristas AS (
            SELECT DISTINCT a.hijo, a.padre, a.vigencia
              FROM unnest(v_hijo, v_padre, v_vig) AS a(hijo, padre, vigencia)
        ),
        -- Cada camino de subida con el tramo en que vale (la intersección de sus vigencias).
        sube AS (
            SELECT p.id AS pedida, p.id AS ent, 0 AS prof, v_tramo AS r
              FROM pedidas p
            UNION ALL
            SELECT s.pedida, a.padre, s.prof + 1, s.r * a.vigencia
              FROM sube s
              JOIN aristas a ON a.hijo = s.ent AND a.vigencia && s.r
             WHERE s.prof < 8
        ),
        agentes AS (
            SELECT s.pedida, s.ent, s.prof, e.entity_id AS agente, s.r
              FROM sube s JOIN geo.entidad e ON e.id = s.ent
            UNION
            SELECT s.pedida, s.ent, s.prof, c.codigo::uuid, s.r * c.vigencia
              FROM sube s
              JOIN geo.entidad_codigo c
                ON c.entidad_id = s.ent AND c.esquema = 'hist_polity' AND c.vigencia && s.r
             WHERE c.codigo ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        ),
        mand AS MATERIALIZED (
            SELECT a.pedida, a.ent, a.prof, a.r, v.id, v.role, v.person_id, v.possible, v.certain,
                   v.editorial, v.start_earliest
              FROM agentes a
              JOIN hist.v_mandato v ON v.polity_id = a.agente
             WHERE v.role IN ('head_of_government', 'head_of_state') AND v.possible && a.r
        ),
        -- Las afiliaciones de las personas de esos mandatos (la regla de hist.afiliacion_en).
        af0 AS (
            SELECT a.person_id, a.party_id, a.start_earliest, a.possible,
                   CASE WHEN a.editorial THEN 'editorial'
                        WHEN a.attrs->>'origen' = 'calificador' THEN 'calificador'
                        ELSE 'P102' END AS origen,
                   (a.start_earliest IS NOT NULL OR a.start_latest IS NOT NULL
                    OR a.end_earliest IS NOT NULL OR a.end_latest IS NOT NULL) AS fechada,
                   a.attrs->>'tenure_id' AS tenure_id,
                   (SELECT min(ec.code COLLATE "C") FROM hist.entity_code ec
                     WHERE ec.entity_id = a.party_id AND ec.scheme = 'wikidata') AS qid
              FROM hist.v_affiliation a
             WHERE a.person_id IN (SELECT DISTINCT mand.person_id FROM mand)
        ),
        -- Con cuántas afiliaciones P102 sin fecha cuenta cada persona (una sola: vale siempre).
        af AS MATERIALIZED (
            SELECT a.*,
                   count(*) FILTER (WHERE a.origen = 'P102' AND NOT a.fechada)
                       OVER (PARTITION BY a.person_id) AS n_sin_fecha
              FROM af0 a
        ),
        cortes AS MATERIALIZED (
            SELECT DISTINCT c.pedida, c.d
              FROM (SELECT p.id AS pedida, p_desde AS d FROM pedidas p
                    UNION ALL
                    SELECT m.pedida, x.d
                      FROM mand m
                      CROSS JOIN LATERAL (VALUES (lower(m.r)), (upper(m.r)), (lower(m.possible)),
                                                 (upper(m.possible)), (lower(m.certain)),
                                                 (upper(m.certain))) AS x(d)
                    UNION ALL
                    SELECT m.pedida, x.d
                      FROM (SELECT DISTINCT pedida, person_id FROM mand) m
                      JOIN af ON af.person_id = m.person_id
                      CROSS JOIN LATERAL (VALUES (lower(af.possible)), (upper(af.possible))) AS x(d)) c
             WHERE c.d >= p_desde AND c.d < p_hasta
        ),
        elegido AS MATERIALIZED (
            SELECT DISTINCT ON (c.pedida, c.d) c.pedida, c.d, m.ent, m.id, m.person_id
              FROM cortes c
              JOIN mand m ON m.pedida = c.pedida AND m.r @> c.d AND m.possible @> c.d
             ORDER BY c.pedida, c.d, m.prof, (m.role = 'head_of_government') DESC, m.editorial DESC,
                      (m.certain @> c.d) DESC, m.start_earliest DESC NULLS LAST, m.id
        ),
        trio AS (SELECT DISTINCT e.person_id, e.d, e.id FROM elegido e),
        -- Los dos casos de hist.afiliacion_en en un solo cruce (se excluyen: una P102 sin fecha
        -- solo cuenta si es la única de la persona); con dos, Postgres cruzaba el segundo fila a fila.
        cand AS (
            SELECT t.person_id, t.d, t.id, af.party_id, af.start_earliest, af.qid,
                   CASE WHEN af.origen = 'P102' AND NOT af.fechada THEN 4
                        WHEN af.origen = 'editorial' THEN 1
                        WHEN af.origen = 'calificador' THEN 2 ELSE 3 END AS nivel
              FROM trio t JOIN af ON af.person_id = t.person_id
             WHERE CASE WHEN af.origen = 'P102' AND NOT af.fechada THEN af.n_sin_fecha = 1
                        ELSE af.possible @> t.d
                             AND (af.origen <> 'calificador' OR af.tenure_id = t.id::text) END
        ),
        partido_en AS (
            SELECT DISTINCT ON (c.person_id, c.d, c.id) c.person_id, c.d, c.id, c.party_id
              FROM cand c
             ORDER BY c.person_id, c.d, c.id, c.nivel, c.start_earliest DESC NULLS LAST,
                      c.qid COLLATE "C" NULLS LAST, c.party_id
        ),
        -- La celda en cada corte (sin mandato, NULL) y si cambia respecto al corte anterior.
        celda AS (
            SELECT c.pedida, c.d, e.ent, e.id, e.person_id, pe.party_id,
                   lead(c.d) OVER w AS siguiente,
                   (e.ent, e.id, e.person_id, pe.party_id) IS DISTINCT FROM
                       (lag(e.ent) OVER w, lag(e.id) OVER w, lag(e.person_id) OVER w,
                        lag(pe.party_id) OVER w)
                   OR row_number() OVER w = 1 AS nuevo
              FROM cortes c
              LEFT JOIN elegido e ON e.pedida = c.pedida AND e.d = c.d
              LEFT JOIN partido_en pe ON pe.person_id = e.person_id AND pe.d = c.d AND pe.id = e.id
            WINDOW w AS (PARTITION BY c.pedida ORDER BY c.d)
        ),
        tramo AS (
            SELECT x.*, sum(x.nuevo::int) OVER (PARTITION BY x.pedida ORDER BY x.d) AS n
              FROM celda x
        ),
        junto AS (
            SELECT t.pedida, t.n, min(t.d) AS desde,
                   -- El fin del tramo: el corte siguiente al último suyo (NULL: sigue tras p_hasta).
                   (array_agg(t.siguiente ORDER BY t.d DESC))[1] AS hasta,
                   (array_agg(t.ent))[1] AS ent, (array_agg(t.id))[1] AS id,
                   (array_agg(t.person_id))[1] AS person_id, (array_agg(t.party_id))[1] AS party_id
              FROM tramo t
             GROUP BY t.pedida, t.n
        )
        SELECT j.pedida, j.ent, j.ent <> j.pedida, j.desde, j.hasta, j.id, j.person_id,
               COALESCE((SELECT n.name FROM hist.entity_name n
                          WHERE n.entity_id = j.person_id AND n.name_kind = 'common'
                          ORDER BY n.is_primary DESC, (n.lang = 'es') DESC NULLS LAST, n.name
                          LIMIT 1),
                        (SELECT pe.note FROM hist.person pe WHERE pe.entity_id = j.person_id)),
               j.party_id,
               (SELECT n.name FROM hist.entity_name n
                 WHERE n.entity_id = j.party_id AND n.name_kind = 'common'
                 ORDER BY n.is_primary DESC, (n.lang = 'es') DESC NULLS LAST, n.name LIMIT 1),
               CASE WHEN j.party_id IS NOT NULL THEN
                    COALESCE(ep.sigla,
                             (SELECT n.name FROM hist.entity_name n
                               WHERE n.entity_id = j.party_id AND n.name_kind = 'short'
                               ORDER BY n.is_primary DESC, n.name LIMIT 1)) END,
               CASE WHEN j.party_id IS NOT NULL THEN
                    COALESCE(NULLIF(ep.color_hex::text, '#888888'), NULLIF(ec.color_hex::text, '#888888'),
                             hp.color_hex, '#' || substr(md5(j.party_id::text), 1, 6)) END,
               j.party_id::text
          FROM junto j
          LEFT JOIN hist.party hp ON hp.entity_id = j.party_id
          LEFT JOIN elections.partido ep ON ep.entity_id = hp.partido_entity_id
          LEFT JOIN elections.partido ec ON ec.id = ep.canonico_id
         WHERE j.id IS NOT NULL;
END $$;

COMMENT ON FUNCTION hist.gobierno_cambios(bigint[], date, date, boolean) IS
    'Los tramos [desde, hasta) en que no cambia la celda de hist.gobierno_celdas (origen, mandato, persona y partido), dentro de [p_desde, p_hasta). desde se recorta a p_desde; hasta NULL = sigue después de p_hasta. Corta también donde cambia la jerarquía (geo.entidad_jerarquia) o el puente con la polity. Sin mandato, sin fila. 188.';

-- ── 6. geo.contenedores_de ───────────────────────────────────────────────────

-- Las unidades de una cartografía que contienen a cada entidad, de la raíz hacia abajo. Primero
-- la jerarquía declarada: la propia fila de la entidad en geo.ubicacion_nivel (su camino) o, si
-- no tiene, la de la unidad más honda de la cartografía que la contiene en geo.entidad_jerarquia
-- (un asentamiento cuelga de su municipio). Si no, su punto en el polígono más hondo de las
-- fuentes de la cartografía (geo.frontera_resolucion, la geometría nativa).
CREATE FUNCTION geo.contenedores_de(p_entidades bigint[], p_cartografia text, p_fecha date)
RETURNS TABLE(entidad_id bigint, profundidad smallint, nivel text, contenedor_id bigint,
              clave text, metodo text)
LANGUAGE plpgsql STABLE
-- Un plan con los valores de cada llamada (ver hist.gobierno_celdas).
SET plan_cache_mode = force_custom_plan
AS $$
#variable_conflict use_column
BEGIN
    RETURN QUERY
        WITH pedidas AS (
            SELECT DISTINCT x AS id FROM unnest(p_entidades) AS x WHERE x IS NOT NULL
        ),
        propia AS (
            SELECT p.id, u.camino
              FROM pedidas p
              JOIN geo.ubicacion_nivel u
                ON u.entidad_id = p.id AND u.cartografia_id = p_cartografia AND u.vigencia @> p_fecha
        ),
        -- hijo_id = ANY: con la lista entera, Postgres no puede usar el GiST de la exclusión (que no
        -- empieza por hijo_id y que con un hijo cada vez elegía: 2.000 asentamientos, 2 s).
        declarada AS (
            SELECT DISTINCT ON (j.hijo_id) j.hijo_id AS id, u.camino || u.entidad_id AS camino
              FROM geo.entidad_jerarquia j
              JOIN geo.ubicacion_nivel u
                ON u.entidad_id = j.padre_id AND u.cartografia_id = p_cartografia
               AND u.vigencia @> p_fecha
             WHERE j.hijo_id = ANY (p_entidades) AND j.tipo = 'contiene' AND j.vigencia @> p_fecha
               AND NOT EXISTS (SELECT 1 FROM propia x WHERE x.id = j.hijo_id)
             ORDER BY j.hijo_id, u.profundidad DESC, u.entidad_id
        ),
        sin_jerarquia AS (
            SELECT p.id FROM pedidas p
             WHERE NOT EXISTS (SELECT 1 FROM propia x WHERE x.id = p.id)
               AND NOT EXISTS (SELECT 1 FROM declarada x WHERE x.id = p.id)
        ),
        -- El punto de la entidad: el vigente en la fecha, con la preferencia de geo.asentamiento_mapa.
        punto AS MATERIALIZED (
            SELECT DISTINCT ON (f.entidad_id) f.entidad_id, f.geom
              FROM sin_jerarquia s
              JOIN geo.entidad_frontera f ON f.entidad_id = s.id
             WHERE geometrytype(f.geom) = 'POINT'
             ORDER BY f.entidad_id, (f.vigencia @> p_fecha) DESC,
                      CASE f.fuente_id WHEN 'ign_cnig_nomenclator' THEN 1
                                       WHEN 'wikidata_asentamientos' THEN 2
                                       WHEN 'ohm_openhistoricalmap' THEN 3
                                       WHEN 'openhistoricalmap' THEN 3
                                       WHEN 'pleiades_places' THEN 4 ELSE 9 END,
                      upper_inf(f.vigencia) DESC, f.id
        ),
        en_poligono AS (
            SELECT DISTINCT ON (pt.entidad_id) pt.entidad_id AS id, u.camino || u.entidad_id AS camino
              FROM punto pt
              JOIN geo.cartografia_fuente cf ON cf.cartografia_id = p_cartografia
              -- Por fuente y punto (OFFSET 0: que no se aplane), para que el índice espacial filtre
              -- también por la fuente y no recorra los polígonos de todas.
              CROSS JOIN LATERAL (
                  SELECT r.entidad_id FROM geo.frontera_resolucion r
                   WHERE r.fuente_id = cf.fuente_id AND r.nativa AND r.geom && pt.geom
                     AND r.vigencia @> p_fecha AND ST_Intersects(r.geom, pt.geom)
                  OFFSET 0) r
              JOIN geo.ubicacion_nivel u
                ON u.entidad_id = r.entidad_id AND u.cartografia_id = p_cartografia
               AND u.vigencia @> p_fecha
               AND u.profundidad BETWEEN cf.profundidad_desde AND cf.profundidad_hasta
             ORDER BY pt.entidad_id, u.profundidad DESC, u.entidad_id
        ),
        caminos AS (
            SELECT id, camino, 'jerarquia' AS metodo FROM propia
            UNION ALL SELECT id, camino, 'jerarquia' FROM declarada
            UNION ALL SELECT id, camino, 'punto' FROM en_poligono
        ),
        mundo AS (
            SELECT n.ambito_id AS id
              FROM geo.nivel_local n JOIN geo.entidad e ON e.id = n.ambito_id
             WHERE n.profundidad_rel = 1 AND e.clase = 'mundo'
             LIMIT 1
        ),
        esqueleto AS (
            SELECT g.cartografia_id AS id
              FROM geo.cartografia_fuente g JOIN geo.cartografia k ON k.id = g.cartografia_id
             WHERE g.profundidad_hasta < 0 ORDER BY k.orden, k.id LIMIT 1
        )
        SELECT c.id, u.profundidad, n.nivel, u.entidad_id, 'id:' || u.entidad_id, c.metodo
          FROM caminos c
          CROSS JOIN LATERAL unnest(c.camino) AS k(contenedor)
          JOIN geo.ubicacion_nivel u
            ON u.entidad_id = k.contenedor AND u.cartografia_id = p_cartografia AND u.vigencia @> p_fecha
          -- El nombre del nivel, el de geo.niveles_de: el del país por debajo de él; el del mundo
          -- (en la cartografía del esqueleto) del país hacia arriba.
          LEFT JOIN LATERAL (
              SELECT COALESCE(
                         (SELECT l.label_sing FROM geo.nivel_local l
                           WHERE u.profundidad > 0 AND l.ambito_id = u.pais_id
                             AND l.cartografia_id = p_cartografia AND l.profundidad_rel = u.profundidad),
                         (SELECT l.label_sing FROM geo.nivel_local l, mundo w
                           WHERE l.ambito_id = w.id
                             AND l.profundidad_rel = u.profundidad - geo.profundidad_de(NULL, NULL)
                             AND l.label_sing IS NOT NULL
                             AND l.cartografia_id IN (p_cartografia, (SELECT id FROM esqueleto))
                           ORDER BY (l.cartografia_id = CASE WHEN u.profundidad <= 0
                                         THEN (SELECT id FROM esqueleto) ELSE p_cartografia END) DESC
                           LIMIT 1)) AS nivel
          ) n ON true
         ORDER BY c.id, u.profundidad;
END $$;

COMMENT ON FUNCTION geo.contenedores_de(bigint[], text, date) IS
    'Las unidades de una cartografía que contienen a cada entidad en una fecha, una fila por profundidad de la raíz hacia abajo: por la jerarquía declarada (ubicacion_nivel, o entidad_jerarquia hacia una unidad de la cartografía) o por punto en polígono (frontera_resolucion nativa). clave = id:N. 188.';

-- ── 7. geo.clase_asentamiento ────────────────────────────────────────────────

CREATE TABLE geo.clase_asentamiento (
    clave    text PRIMARY KEY CHECK (clave ~ '^[a-z][a-z0-9_]*$'),
    etiqueta text NOT NULL CHECK (btrim(etiqueta) <> ''),
    orden    smallint NOT NULL UNIQUE,
    en_mapa  boolean NOT NULL
);

COMMENT ON TABLE geo.clase_asentamiento IS
    'Las clases de geo.asentamiento con su etiqueta (inglés en meta.traduccion, ámbito clase_asentamiento) y su orden; en_mapa = está en geo.asentamiento_mapa. 188.';

INSERT INTO geo.clase_asentamiento (clave, etiqueta, orden, en_mapa) VALUES
 ('capital_estado',    'Capital de Estado',    1, true),
 ('ciudad',            'Ciudad',               2, true),
 ('capital_municipio', 'Capital de municipio', 3, true),
 ('ciudad_historica',  'Ciudad histórica',     4, true),
 ('nucleo',            'Núcleo de población',  5, true),
 ('diseminado',        'Diseminado',           6, true),
 ('yacimiento',        'Yacimiento',           7, true),
 ('agrupacion',        'Agrupación',           8, false);

-- ── 8. Permisos ──────────────────────────────────────────────────────────────

GRANT SELECT ON geo.clase_asentamiento TO app_web;
GRANT EXECUTE ON FUNCTION hist.afiliacion_en(uuid, date, uuid),
                          hist.gobierno_celdas(bigint[], date, boolean),
                          hist.gobierno_cambios(bigint[], date, date, boolean),
                          geo.contenedores_de(bigint[], text, date) TO app_web;
