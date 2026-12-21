-- 190 · Solo rendimiento: soberanía por lote y fronteras_en sin lo que nadie lee (fase 6, I5).
--
-- Ningún resultado cambia:
--   * hist.v_relation: la misma vista (mismas filas, columnas y orden de columnas), con la regla
--     «la editorial prevalece» de la 108 escrita sin el OR, para que Postgres la resuelva con un
--     anti join por hash. Leerla costaba 130 ms (unas 900 × 900 comparaciones); ahora, 6 ms. La
--     leen hist.principal_en (y con ella geo.soberano_en y geo.fronteras_en) y geo.v_entidad_relacion.
--   * geo.soberanos_de(entidades, fecha): geo.soberano_en por lote (una fila por entidad con
--     soberano, con entidad_id delante), para no llamarla unidad a unidad.
--   * geo.fronteras_en gana un sexto parámetro, p_soberania boolean DEFAULT false: las columnas
--     soberano y pais_actual solo se calculan si se piden (NULL si no). La llamada de cinco
--     argumentos sigue valiendo y da lo mismo en todas las demás columnas.
-- Nada que lanzar después.

CREATE OR REPLACE VIEW hist.v_relation AS
WITH base AS (
    SELECT r.*, a.evidence_kind, a.confidence,
           COALESCE(s.title, 'Editorial') AS fuente,
           COALESCE(s.license, 'editorial') AS licencia,
           (a.source_id IS NULL) AS editorial
      FROM hist.relation r
      JOIN hist.assertion a ON a.id = r.assertion_id
      JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
      JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
      LEFT JOIN hist.source s ON s.entity_id = a.source_id
), vigente AS (
    -- = «b.editorial OR NOT EXISTS (…)» de la 108, escrito sin el OR para que Postgres lo
    -- resuelva con un anti join por hash (sujeto, objeto, tipo) y no recorra base entera por
    -- cada fila (unas 900 × 900: 130 ms en cada lectura de la vista).
    SELECT b.* FROM base b
     WHERE NOT EXISTS (
            SELECT 1 FROM base e
             WHERE NOT b.editorial
               AND e.editorial
               AND e.subject_id = b.subject_id AND e.object_id = b.object_id
               AND e.relation_type = b.relation_type
               AND e.possible && b.possible)
)
SELECT b.id, b.subject_id, b.object_id, b.relation_type, 'directa'::text AS direccion,
       b.attrs, b.event_id, b.start_earliest, b.start_latest, b.end_earliest, b.end_latest,
       b.precision, b.certain, b.possible, b.src_ref, b.note, b.assertion_id,
       b.evidence_kind, b.confidence, b.fuente, b.licencia
  FROM vigente b
UNION ALL
SELECT b.id, b.object_id, b.subject_id, b.relation_type, 'inversa'::text,
       b.attrs, b.event_id, b.start_earliest, b.start_latest, b.end_earliest, b.end_latest,
       b.precision, b.certain, b.possible, b.src_ref, b.note, b.assertion_id,
       b.evidence_kind, b.confidence, b.fuente, b.licencia
  FROM vigente b
  JOIN hist.vocab v ON v.kind = 'relation_type' AND v.key = b.relation_type AND v.simetrica;

-- geo.soberanos_de: geo.soberano_en por lote. Por cada entidad pedida que tiene soberano, la misma
-- fila que geo.soberano_en(entidad, p_fecha), con entidad_id delante; las que no tienen, sin fila
-- (como las 0 filas de soberano_en). Hoy o después, la arista editorial basta para las que la
-- tienen (sin hist.principal_en); para las demás, las aristas de hist.v_relation de la fecha se leen
-- una sola vez y la cadena de cada polity se sube a la vez (hist.principal_en, en conjunto: el mismo
-- orden y el mismo tope de 8 saltos).
CREATE FUNCTION geo.soberanos_de(p_entidades bigint[], p_fecha date)
RETURNS TABLE (entidad_id bigint, soberano_id bigint, clave text, alpha3 text, relacion text)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE ids AS MATERIALIZED (
        SELECT DISTINCT u.id FROM unnest(p_entidades) AS u(id) WHERE u.id IS NOT NULL
    ), ed AS MATERIALIZED (
        -- = ANY(array): con hijo_id = x, Postgres prefiere el GiST de la exclusión (lento en frío).
        SELECT DISTINCT ON (j.hijo_id) j.hijo_id AS entidad_id, j.padre_id AS soberano_id
          FROM geo.entidad_jerarquia j
         WHERE p_fecha >= current_date
           AND j.hijo_id = ANY (p_entidades) AND j.tipo = 'soberania'
           AND j.fuente_id = 'datamaps_editorial' AND j.vigencia @> p_fecha
         ORDER BY j.hijo_id, j.padre_id
    ), cod AS MATERIALIZED (
        SELECT k.entidad_id, k.codigo,
               CASE WHEN k.codigo ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                    THEN k.codigo::uuid END AS polity
          FROM geo.entidad_codigo k
          JOIN ids ON ids.id = k.entidad_id
         WHERE k.esquema = 'hist_polity'
           AND NOT EXISTS (SELECT 1 FROM ed WHERE ed.entidad_id = k.entidad_id)
    ), arista AS MATERIALIZED (
        SELECT v.subject_id, v.object_id, v.relation_type,
               (v.certain @> p_fecha) AS cierta,
               CASE v.confidence WHEN 'certain' THEN 0 WHEN 'probable' THEN 1
                                 WHEN 'possible' THEN 2 ELSE 3 END AS conf
          FROM hist.v_relation v
         WHERE v.direccion = 'directa'
           AND v.relation_type IN ('colony_of','dependency_of','protectorate_of','vassal_of','client_of')
           AND v.possible @> p_fecha
           AND EXISTS (SELECT 1 FROM cod WHERE cod.polity IS NOT NULL)
    ), sube AS (
        SELECT c.polity AS inicio, a.object_id AS cima, a.relation_type AS tipo, 1 AS prof,
               ARRAY[c.polity, a.object_id] AS cadena, a.cierta AS todo_cierto, a.conf AS peor_conf
          FROM (SELECT DISTINCT cod.polity FROM cod WHERE cod.polity IS NOT NULL) c
          JOIN arista a ON a.subject_id = c.polity
        UNION ALL
        SELECT s.inicio, a.object_id, s.tipo, s.prof + 1, s.cadena || a.object_id,
               s.todo_cierto AND a.cierta, GREATEST(s.peor_conf, a.conf)
          FROM sube s
          JOIN arista a ON a.subject_id = s.cima
         WHERE s.prof < 8
           AND NOT a.object_id = ANY (s.cadena)
    ), pr AS (
        SELECT DISTINCT ON (s.inicio) s.inicio, s.cima AS principal_id, s.tipo AS relation_type,
               s.prof AS profundidad
          FROM sube s
         ORDER BY s.inicio, s.prof DESC, s.todo_cierto DESC, s.peor_conf, s.cima
    ), h AS (
        SELECT DISTINCT ON (c.entidad_id) c.entidad_id, pr.principal_id, pr.relation_type
          FROM cod c
          JOIN pr ON pr.inicio = c.polity
         ORDER BY c.entidad_id, pr.profundidad DESC, c.codigo
    )
    SELECT ed.entidad_id, ed.soberano_id, 'id:' || ed.soberano_id,
           (SELECT k.codigo FROM geo.entidad_codigo k
             WHERE k.entidad_id = ed.soberano_id AND k.esquema = 'iso_3166_1_alpha3'
               AND k.vigencia @> p_fecha
             ORDER BY k.primario DESC, k.codigo LIMIT 1),
           'dependencia'::text
      FROM ed
    UNION ALL
    SELECT h.entidad_id, so.id, COALESCE('id:' || so.id, 'hist_polity:' || h.principal_id),
           (SELECT c.code FROM hist.v_entity_code c
             WHERE c.entity_id = h.principal_id AND c.scheme = 'iso_3166_1_alpha3'
             ORDER BY c.is_primary DESC, c.code LIMIT 1),
           h.relation_type
      FROM h
      LEFT JOIN LATERAL (
          SELECT k.entidad_id AS id FROM geo.entidad_codigo k
           WHERE k.esquema = 'hist_polity' AND k.codigo = h.principal_id::text
           ORDER BY k.entidad_id LIMIT 1
      ) so ON true
$$;

COMMENT ON FUNCTION geo.soberanos_de(bigint[], date) IS
'geo.soberano_en por lote: una fila por entidad pedida que tiene soberano en p_fecha (entidad_id + las columnas de geo.soberano_en, los mismos valores); las que no tienen soberano no salen. Hoy o después, la arista editorial basta; si no, hist.principal_en en conjunto.';

-- geo.fronteras_en: la de la 189 con p_soberania al final. DROP y CREATE: con otra firma, un
-- CREATE OR REPLACE dejaría las dos y la llamada de cinco argumentos sería ambigua.
DROP FUNCTION geo.fronteras_en(text, date, float8, float8[], text);

-- Las unidades que dibuja una cartografía CON FECHA en una fecha (ver la cabecera). Una fila por
-- unidad. p_bbox = [oeste, sur, este, norte]: solo las unidades cuya linde cruda toca la caja (las
-- demás columnas no cambian: `principal` se resuelve sobre todas las del año, con o sin caja).
-- soberano y pais_actual solo se calculan con p_soberania = true (190; por defecto, NULL: la app no
-- los lee y costaban la mitad del tiempo de una interpretación):
--   soberano = geo.soberano_en(entidad_id, p_fecha).clave (por lote, geo.soberanos_de); no es
--   `principal`, que es la clave de la feature de ese mapa que dibuja al soberano (o su alfa-3);
--   pais_actual = geo.v_pais_actual.alpha3 de la entidad (todos sus métodos, también 'iso').
-- p_tolerancia: la del catálogo geo.resolucion (la del modelo lee esa resolución; si no está en
-- el catálogo, la más gruesa que no la pasa, como geo.geometria_resolucion). fecha_efectiva es la
-- de la foto en una interpretación (igual en todas las filas) y NULL en la del modelo.
CREATE FUNCTION geo.fronteras_en(p_cartografia text, p_fecha date, p_tolerancia float8 DEFAULT 0.05,
                                 p_bbox float8[] DEFAULT NULL, p_lang text DEFAULT 'es',
                                 p_soberania boolean DEFAULT false)
RETURNS TABLE (
    clave text, entidad_id bigint, nombre text, codigo text, esquema text, qid text,
    tipo text, tipo_etiqueta text, vigencia_desde date, vigencia_hasta date,
    "precision" text, certainty text, src_ref text, locator text, boundary_kind text,
    principal text, relacion text, fuente text, instantanea int, fecha_efectiva date,
    soberano text, pais_actual text, n_puntos int, geom geometry
)
LANGUAGE plpgsql STABLE
SET plan_cache_mode = force_custom_plan
AS $$
#variable_conflict use_column
DECLARE
    v_con_fecha boolean;
    v_interp    uuid;
    v_modo      text;
    v_key       text;
    v_lang      text := CASE WHEN p_lang = 'en' THEN 'en' ELSE 'es' END;
    v_caja      geometry;
    v_r         smallint;
    v_t         float8;
BEGIN
    IF p_fecha IS NULL OR p_tolerancia IS NULL THEN
        RAISE EXCEPTION 'geo.fronteras_en: faltan la fecha o la tolerancia' USING ERRCODE = '22023';
    END IF;
    IF p_bbox IS NOT NULL THEN
        IF array_length(p_bbox, 1) IS DISTINCT FROM 4 OR array_position(p_bbox, NULL) IS NOT NULL THEN
            RAISE EXCEPTION 'geo.fronteras_en: el bbox son cuatro números [oeste, sur, este, norte]'
                USING ERRCODE = '22023';
        END IF;
        v_caja := ST_MakeEnvelope(p_bbox[1], p_bbox[2], p_bbox[3], p_bbox[4], 4326);
    END IF;
    SELECT c.con_fecha, c.interpretacion_id, c.modo_temporal INTO v_con_fecha, v_interp, v_modo
      FROM geo.cartografia c WHERE c.id = p_cartografia;
    IF NOT FOUND OR NOT v_con_fecha THEN
        RAISE EXCEPTION 'geo.fronteras_en: % no es una cartografía con fecha', p_cartografia
            USING ERRCODE = '22023';
    END IF;

    IF v_interp IS NOT NULL THEN
        -- Una interpretación propia: hist.shape_de, que no mezcla interpretaciones.
        SELECT i.key INTO v_key FROM hist.interpretation i WHERE i.id = v_interp;
        RETURN QUERY
        WITH e AS MATERIALIZED (
            SELECT * FROM hist.shape_de(v_key, p_fecha)
        ), efectiva AS MATERIALIZED (
            SELECT max(x.fecha_efectiva) AS d FROM e x
        ), pa_todos AS MATERIALIZED (
            -- La vista entera (cientos de filas) y no una consulta por entidad: por hijo_id,
            -- Postgres prefiere el GiST de la exclusión de entidad_jerarquia, lento en frío.
            -- Solo si se pide (p_soberania es constante en el plan: sin ella, ni se lee).
            SELECT v.entidad_id, v.alpha3 FROM geo.v_pais_actual v WHERE p_soberania
        ), sob AS MATERIALIZED (
            SELECT s.entidad_id, s.clave FROM geo.soberanos_de(
                       (SELECT array_agg(DISTINCT x.destino_entidad_id) FROM e x), p_fecha) s
             WHERE p_soberania
        ), g AS (
            SELECT e.*, geo.escalera_hist(e.geom_core, e.geom_simple, p_tolerancia) AS g
              FROM e
             WHERE v_caja IS NULL OR e.geom_core && v_caja
        )
        SELECT g.codigo, g.destino_entidad_id, g.nombre, NULL::text, NULL::text, NULL::text,
               g.polity_kind, vk.label, g.start_earliest, g.end_latest,
               g."precision", g.certainty, g.src_ref, g.locator, g.boundary_kind,
               NULL::text, NULL::text, p_cartografia,
               CASE WHEN v_modo = 'instantanea' THEN EXTRACT(YEAR FROM g.fecha_efectiva)::int END,
               (SELECT ef.d FROM efectiva ef),
               sob.clave, pa.alpha3, ST_NPoints(g.g), g.g
          FROM g
          LEFT JOIN hist.vocab vk ON vk.kind = 'polity_kind' AND vk.key = g.polity_kind
          LEFT JOIN sob ON sob.entidad_id = g.destino_entidad_id
          LEFT JOIN pa_todos pa ON pa.entidad_id = g.destino_entidad_id;
        RETURN;
    END IF;

    -- La del modelo (la interpretación por defecto de hist.*: OpenHistoricalMap). Las mismas cinco
    -- decisiones que getGeomPaisesHist: sin 'unknown'; una linde por territorio (la cierta, la
    -- más ajustada, desempate por id); el soberano de esa fecha; clave 'id:N' de su entidad;
    -- ninguna linde se cae por no tener entidad. La geometría, la de su frontera en
    -- geo.frontera_resolucion (fuente = la cartografía) a la resolución pedida o, si es nativa
    -- más gruesa, esa; sin fila allí (una linde que no está en el espejo), la escalera de hoy.
    v_r := geo.resolucion_de(p_tolerancia);
    SELECT r.tolerancia INTO v_t FROM geo.resolucion r WHERE r.id = v_r;
    RETURN QUERY
    WITH elegidas AS MATERIALIZED (
        SELECT DISTINCT ON (sh.territory_id)
               sh.id AS shape_id, sh.territory_id, sh.geom_core, sh.geom_simple, sh.certainty,
               sh."precision", sh.start_earliest, sh.end_latest, sh.src_ref, sh.boundary_kind,
               sh.possible AS sh_possible
          FROM hist.v_shape sh
         WHERE sh.possible @> p_fecha
           AND sh."precision" <> 'unknown'
         ORDER BY sh.territory_id,
                  (sh.certain @> p_fecha) DESC,
                  COALESCE(upper(sh.possible) - lower(sh.possible), 2147483647),
                  sh.id
    ), features AS MATERIALIZED (
        SELECT COALESCE('id:' || ent.entidad_id, 'hist_polity:' || ent.subject_id,
                        'hist_territory:' || e.territory_id) AS codigo,
               cod.code AS alpha3,
               ent.entidad_id,
               COALESCE(ent.nombre, cod.code, 'id:' || ent.entidad_id,
                        'hist_polity:' || ent.subject_id, 'hist_territory:' || e.territory_id) AS nombre,
               ent.qid, ent.polity_kind AS tipo, vk.label AS tipo_etiqueta,
               e."precision", e.certainty, e.start_earliest, e.end_latest, e.src_ref, e.boundary_kind,
               dep.clave AS principal_clave, dep.alpha3 AS principal_alpha3, dep.relation_type AS relacion,
               e.geom_core,
               COALESCE(gr.geom, geo.escalera_hist(e.geom_core, e.geom_simple, p_tolerancia)) AS geom
          FROM elegidas e
          LEFT JOIN LATERAL (
              SELECT t.subject_id, p.polity_kind,
                     (SELECT n.name FROM hist.v_name n
                       WHERE n.entity_id = t.subject_id
                       ORDER BY geo.orden_idioma(n.lang, n.name, v_lang), n.is_primary DESC, n.name
                       LIMIT 1) AS nombre,
                     (SELECT k.entidad_id FROM geo.entidad_codigo k
                       WHERE k.esquema = 'hist_polity' AND k.codigo = t.subject_id::text
                       ORDER BY k.entidad_id LIMIT 1) AS entidad_id,
                     (SELECT c.code FROM hist.v_entity_code c
                       WHERE c.entity_id = t.subject_id AND c.scheme = 'wikidata'
                       ORDER BY c.is_primary DESC, c.code LIMIT 1) AS qid
                FROM hist.v_tie t
                LEFT JOIN hist.polity p ON p.entity_id = t.subject_id
               WHERE t.territory_id = e.territory_id AND t.tie_type = 'sovereign_of'
               ORDER BY (t.possible @> p_fecha) DESC,
                        (t.possible && e.sh_possible) DESC,
                        (t.certain @> p_fecha) DESC NULLS LAST,
                        t.exclusive DESC,
                        upper_inf(t.possible) DESC,
                        upper(t.possible) DESC NULLS FIRST,
                        t.subject_id
               LIMIT 1
          ) ent ON true
          LEFT JOIN hist.vocab vk ON vk.kind = 'polity_kind' AND vk.key = ent.polity_kind
          LEFT JOIN LATERAL (
              SELECT c.code FROM hist.v_entity_code c
               WHERE c.entity_id = ent.subject_id AND c.scheme = 'iso_3166_1_alpha3'
               ORDER BY c.is_primary DESC, c.code LIMIT 1
          ) cod ON true
          LEFT JOIN LATERAL (
              SELECT pr.relation_type,
                     (SELECT c.code FROM hist.v_entity_code c
                       WHERE c.entity_id = pr.principal_id AND c.scheme = 'iso_3166_1_alpha3'
                       ORDER BY c.is_primary DESC, c.code LIMIT 1) AS alpha3,
                     COALESCE((SELECT 'id:' || k.entidad_id FROM geo.entidad_codigo k
                                WHERE k.esquema = 'hist_polity' AND k.codigo = pr.principal_id::text
                                ORDER BY k.entidad_id LIMIT 1),
                              'hist_polity:' || pr.principal_id) AS clave
                FROM hist.principal_en(ent.subject_id, p_fecha) pr
          ) dep ON true
          -- Por linde, con el índice único (origen_modelo, origen_id): como join, Postgres
          -- recorría las 4.134 fronteras por cada linde elegida (3,6 s).
          LEFT JOIN LATERAL (
              SELECT f.id, f.entidad_id, f.fuente_id FROM geo.entidad_frontera f
               WHERE f.origen_modelo = 'hist.territory_shape' AND f.origen_id = e.shape_id::text
                 AND f.fuente_id = p_cartografia
               LIMIT 1
          ) ef ON true
          LEFT JOIN LATERAL (
              SELECT x.geom
                FROM geo.frontera_resolucion x
                JOIN geo.resolucion r ON r.id = x.resolucion_id
               WHERE x.fuente_id = ef.fuente_id AND x.entidad_id = ef.entidad_id AND x.frontera_id = ef.id
                 AND (x.resolucion_id = v_r OR (x.nativa AND r.tolerancia > v_t))
               ORDER BY r.tolerancia
               LIMIT 1
          ) gr ON true
    ), conarea AS MATERIALIZED (
        SELECT fe.*, ST_Area(fe.geom) AS area FROM features fe
    ), resueltas AS (
        SELECT fe.*,
               CASE WHEN fe.principal_alpha3 IS NOT NULL
                    THEN COALESCE((SELECT d.codigo FROM conarea d
                                    WHERE d.alpha3 = fe.principal_alpha3
                                    ORDER BY d.area DESC, d.codigo LIMIT 1),
                                  fe.principal_alpha3)
                    ELSE fe.principal_clave END AS principal
          FROM conarea fe
         WHERE v_caja IS NULL OR fe.geom_core && v_caja
    ), pa_todos AS MATERIALIZED (
        SELECT v.entidad_id, v.alpha3 FROM geo.v_pais_actual v WHERE p_soberania
    ), sob AS MATERIALIZED (
        SELECT s.entidad_id, s.clave FROM geo.soberanos_de(
                   (SELECT array_agg(DISTINCT r.entidad_id) FROM resueltas r), p_fecha) s
         WHERE p_soberania
    )
    SELECT fe.codigo, fe.entidad_id, fe.nombre, fe.alpha3,
           CASE WHEN fe.alpha3 IS NOT NULL THEN 'iso_3166_1_alpha3' END,
           fe.qid, fe.tipo, fe.tipo_etiqueta, fe.start_earliest, fe.end_latest,
           fe."precision", fe.certainty, fe.src_ref, NULL::text, fe.boundary_kind,
           fe.principal, fe.relacion, p_cartografia, NULL::int, NULL::date,
           sob.clave, pa.alpha3,
           ST_NPoints(fe.geom), fe.geom
      FROM resueltas fe
      LEFT JOIN sob ON sob.entidad_id = fe.entidad_id
      LEFT JOIN pa_todos pa ON pa.entidad_id = fe.entidad_id;
END
$$;

GRANT EXECUTE ON FUNCTION geo.soberanos_de(bigint[], date),
                          geo.fronteras_en(text, date, float8, float8[], text, boolean)
   TO app_web;
