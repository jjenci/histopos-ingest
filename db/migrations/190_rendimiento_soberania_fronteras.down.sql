-- Deshace la 190: geo.fronteras_en vuelve a la de la 189 (cinco argumentos), fuera
-- geo.soberanos_de, y hist.v_relation vuelve a escribirse como en la 108 (las mismas filas).
DROP FUNCTION geo.fronteras_en(text, date, float8, float8[], text, boolean);

-- Las unidades que dibuja una cartografía CON FECHA en una fecha (ver la cabecera). Una fila por
-- unidad. p_bbox = [oeste, sur, este, norte]: solo las unidades cuya linde cruda toca la caja (las
-- demás columnas no cambian: `principal` se resuelve sobre todas las del año, con o sin caja).
-- soberano = geo.soberano_en(entidad_id, p_fecha).clave (la misma función, la misma fecha); no es
-- `principal`, que es la clave de la feature de ese mapa que dibuja al soberano (o su alfa-3).
-- pais_actual = geo.v_pais_actual.alpha3 de la entidad (todos sus métodos, también 'iso').
-- p_tolerancia: la del catálogo geo.resolucion (la del modelo lee esa resolución; si no está en
-- el catálogo, la más gruesa que no la pasa, como geo.geometria_resolucion). fecha_efectiva es la
-- de la foto en una interpretación (igual en todas las filas) y NULL en la del modelo.
CREATE FUNCTION geo.fronteras_en(p_cartografia text, p_fecha date, p_tolerancia float8 DEFAULT 0.05,
                                 p_bbox float8[] DEFAULT NULL, p_lang text DEFAULT 'es')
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
            SELECT v.entidad_id, v.alpha3 FROM geo.v_pais_actual v
        ), dest AS MATERIALIZED (
            SELECT d.id,
                   (SELECT s.clave FROM geo.soberano_en(d.id, p_fecha) s) AS soberano,
                   (SELECT pa.alpha3 FROM pa_todos pa WHERE pa.entidad_id = d.id) AS pais_actual
              FROM (SELECT DISTINCT x.destino_entidad_id AS id FROM e x
                     WHERE x.destino_entidad_id IS NOT NULL) d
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
               dest.soberano, dest.pais_actual, ST_NPoints(g.g), g.g
          FROM g
          LEFT JOIN hist.vocab vk ON vk.kind = 'polity_kind' AND vk.key = g.polity_kind
          LEFT JOIN dest ON dest.id = g.destino_entidad_id;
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
        SELECT v.entidad_id, v.alpha3 FROM geo.v_pais_actual v
    ), extra AS MATERIALIZED (
        SELECT d.id,
               (SELECT s.clave FROM geo.soberano_en(d.id, p_fecha) s) AS soberano,
               (SELECT pa.alpha3 FROM pa_todos pa WHERE pa.entidad_id = d.id) AS pais_actual
          FROM (SELECT DISTINCT r.entidad_id AS id FROM resueltas r WHERE r.entidad_id IS NOT NULL) d
    )
    SELECT fe.codigo, fe.entidad_id, fe.nombre, fe.alpha3,
           CASE WHEN fe.alpha3 IS NOT NULL THEN 'iso_3166_1_alpha3' END,
           fe.qid, fe.tipo, fe.tipo_etiqueta, fe.start_earliest, fe.end_latest,
           fe."precision", fe.certainty, fe.src_ref, NULL::text, fe.boundary_kind,
           fe.principal, fe.relacion, p_cartografia, NULL::int, NULL::date,
           x.soberano, x.pais_actual,
           ST_NPoints(fe.geom), fe.geom
      FROM resueltas fe
      LEFT JOIN extra x ON x.id = fe.entidad_id;
END
$$;

GRANT EXECUTE ON FUNCTION geo.fronteras_en(text, date, float8, float8[], text) TO app_web;

DROP FUNCTION geo.soberanos_de(bigint[], date);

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
    SELECT b.* FROM base b
     WHERE b.editorial
        OR NOT EXISTS (
            SELECT 1 FROM base e
             WHERE e.editorial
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
