-- 189 · Fronteras en una fecha, nombres, soberanía y país de hoy (fase 6, I4: segunda mitad de I2).
--
-- Crea:
--   * geo.fronteras_en(cartografia, fecha, tolerancia, bbox, lang): las unidades que dibuja una
--     cartografía con fecha, con las mismas unidades, claves y propiedades que hoy sirven
--     getGeomPaisesHist (la del modelo, OpenHistoricalMap) y getGeomPaisesInterp (las de una
--     interpretación). La geometría de la del modelo sale de geo.frontera_resolucion (la de su
--     fila en geo.entidad_frontera); la de una interpretación, de hist.shape_de con la escalera de hoy.
--   * geo.mapa_de_entidad(entidad): dónde abrir el mapa histórico para enseñar una entidad.
--   * geo.nombre_en(entidad, fecha, lang): el nombre de una entidad desde geo.entidad_nombre.
--   * geo.soberano_en(entidad, fecha): de quién depende (hist.principal_en; si no, la soberanía
--     editorial de hoy, aristas 'soberania' de datamaps_editorial).
--   * geo.v_pais_actual: el país de hoy de una entidad (su alfa-3 vigente, un código retirado o su
--     QID; las dos últimas, aristas 'pais_actual' que carga `soberania-load`).
--   * geo.sincronizar_hist_polity() espeja además hist.v_name en geo.entidad_nombre (paso 8) y
--     devuelve tres columnas más (nombres_nuevos, nombres_cambiados, nombres_borrados).
-- referencia.ausencia (ING-40): ya está desde la 143 ('fronteras actuales del pais (CGAZ)'); nada.
--   * geo.contenedores_de (188): punto en polígono del más hondo al menos (mismo resultado, más rápido).
-- No se borra nada ni se toca ninguna tabla: funciones y una vista.

-- La escalera de hoy (queries.ts, escaleraGeomHist): la simplificada materializada a 0,05 tal cual,
-- rebajada si se pide más gruesa, o la cruda simplificada si se pide más fina.
CREATE FUNCTION geo.escalera_hist(p_core geometry, p_simple geometry, p_tolerancia float8)
RETURNS geometry
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE
             WHEN p_simple IS NULL OR p_tolerancia < 0.05
               THEN ST_Multi(ST_SimplifyPreserveTopology(p_core, p_tolerancia))
             WHEN p_tolerancia > 0.05
               THEN ST_Multi(ST_SimplifyPreserveTopology(p_simple, p_tolerancia))
             ELSE p_simple
           END
$$;

-- El orden de idioma del mapa histórico (queries.ts, ordenIdioma): 'en' o, cualquier otro, 'es'.
CREATE FUNCTION geo.orden_idioma(p_lang_nombre text, p_nombre text, p_lang text)
RETURNS int
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN p_lang = 'en'
                THEN CASE WHEN p_lang_nombre = 'en' THEN 0 WHEN p_lang_nombre = 'es' THEN 1
                          WHEN p_lang_nombre IS NULL THEN 2 ELSE 3 END
                ELSE CASE WHEN p_lang_nombre = 'es' THEN 0
                          WHEN p_lang_nombre IS NULL AND p_nombre ~ '^[\x01-ɏḀ-ỿ]+$' THEN 1
                          WHEN p_lang_nombre = 'en' THEN 2
                          WHEN p_lang_nombre IS NULL THEN 3
                          ELSE 4 END
           END
$$;

-- El nombre de una entidad. Sin fecha, el orden del mapa histórico (idioma, primario, nombre);
-- con fecha, el de los asentamientos (con época antes que de siempre, idioma, la autoridad de
-- nombres de raw.fuente_autoridad, el igual al de la entidad, primario, nombre). Sin ninguno, el
-- de geo.entidad. p_lang: 'en' o 'es' (otro valor cuenta como 'es').
CREATE FUNCTION geo.nombre_en(p_entidad_id bigint, p_fecha date DEFAULT NULL, p_lang text DEFAULT 'es')
RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(
      (SELECT n.nombre FROM geo.entidad_nombre n
        WHERE p_fecha IS NULL AND n.entidad_id = p_entidad_id
        ORDER BY geo.orden_idioma(n.lang, n.nombre, p_lang), n.primario DESC, n.nombre
        LIMIT 1),
      (SELECT n.nombre FROM geo.entidad_nombre n
         LEFT JOIN geo.entidad e ON e.id = n.entidad_id
        WHERE p_fecha IS NOT NULL AND n.entidad_id = p_entidad_id AND n.vigencia @> p_fecha
        ORDER BY (lower_inf(n.vigencia) AND upper_inf(n.vigencia)),
                 (n.lang = CASE WHEN p_lang = 'en' THEN 'en' ELSE 'es' END) DESC NULLS LAST,
                 (n.lang = CASE WHEN p_lang = 'en' THEN 'es' ELSE 'en' END) DESC NULLS LAST,
                 COALESCE((SELECT a.orden FROM raw.fuente_autoridad a
                            WHERE a.aspecto = 'nombre' AND a.source_id = n.fuente_id), 32767),
                 (n.nombre = e.nombre) DESC, n.primario DESC, n.nombre
        LIMIT 1),
      (SELECT e.nombre FROM geo.entidad e WHERE e.id = p_entidad_id))
$$;

-- El país de hoy de cada entidad que tiene uno: por su alfa-3 (el de un país vigente hoy), por un
-- código retirado o por su QID (estas dos, aristas 'pais_actual' de datamaps_editorial que carga
-- `soberania-load`; el método de una arista es 'codigo_antiguo' si la hija tiene algún alfa-3 y
-- 'qid' si no). Una fila por entidad: iso, luego codigo_antiguo, luego qid.
CREATE VIEW geo.v_pais_actual AS
WITH pais AS (
    SELECT DISTINCT ON (k.codigo) k.codigo AS alpha3, k.entidad_id AS pais_id
      FROM geo.entidad_codigo k
      JOIN geo.entidad e ON e.id = k.entidad_id
     WHERE k.esquema = 'iso_3166_1_alpha3' AND e.origen_modelo = 'world.country'
       AND k.vigencia @> current_date
     ORDER BY k.codigo, k.primario DESC, k.entidad_id
), cand AS (
    SELECT k.entidad_id, p.pais_id, p.alpha3, 'iso'::text AS metodo, 0 AS orden
      FROM geo.entidad_codigo k
      JOIN pais p ON p.alpha3 = k.codigo
     WHERE k.esquema = 'iso_3166_1_alpha3'
    UNION ALL
    SELECT j.hijo_id, p.pais_id, p.alpha3,
           CASE WHEN EXISTS (SELECT 1 FROM geo.entidad_codigo k
                              WHERE k.entidad_id = j.hijo_id AND k.esquema = 'iso_3166_1_alpha3')
                THEN 'codigo_antiguo' ELSE 'qid' END,
           1
      FROM geo.entidad_jerarquia j
      JOIN pais p ON p.pais_id = j.padre_id
     WHERE j.tipo = 'pais_actual' AND j.fuente_id = 'datamaps_editorial'
)
SELECT DISTINCT ON (c.entidad_id) c.entidad_id, c.pais_id, c.alpha3, c.metodo
  FROM cand c
 ORDER BY c.entidad_id, c.orden, (c.metodo = 'codigo_antiguo') DESC, c.alpha3;

-- De quién depende una entidad en una fecha. Hoy o después (p_fecha >= current_date), primero la
-- soberanía editorial de hoy (aristas 'soberania' de datamaps_editorial que carga `soberania-load`,
-- relacion 'dependencia': la tabla SOBERANO_DE de la app, sin fecha) y, si no hay, la cadena de
-- hist.principal_en; antes de hoy, solo hist.principal_en (colonia, protectorado, vasallo… hasta el
-- soberano último, con su relation_type), porque la tabla editorial no dice desde cuándo.
-- clave: 'id:N' de la entidad del soberano ('hist_polity:<uuid>' si no tiene); alpha3: su ISO-3.
CREATE FUNCTION geo.soberano_en(p_entidad_id bigint, p_fecha date)
RETURNS TABLE (soberano_id bigint, clave text, alpha3 text, relacion text)
LANGUAGE sql STABLE AS $$
    WITH ed AS (
        SELECT j.padre_id AS soberano_id, 'id:' || j.padre_id AS clave,
               (SELECT k.codigo FROM geo.entidad_codigo k
                 WHERE k.entidad_id = j.padre_id AND k.esquema = 'iso_3166_1_alpha3'
                   AND k.vigencia @> p_fecha
                 ORDER BY k.primario DESC, k.codigo LIMIT 1) AS alpha3,
               'dependencia'::text AS relacion
          FROM geo.entidad_jerarquia j
         WHERE p_fecha >= current_date
           AND j.hijo_id = ANY (ARRAY[p_entidad_id]) AND j.tipo = 'soberania'
           AND j.fuente_id = 'datamaps_editorial' AND j.vigencia @> p_fecha
         ORDER BY j.padre_id
         LIMIT 1
    ), h AS (
        SELECT pr.principal_id, pr.relation_type
          FROM geo.entidad_codigo k
          CROSS JOIN LATERAL hist.principal_en(
                CASE WHEN k.codigo ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                     THEN k.codigo::uuid END, p_fecha) pr
         WHERE k.entidad_id = p_entidad_id AND k.esquema = 'hist_polity'
           AND NOT EXISTS (SELECT 1 FROM ed)
         ORDER BY pr.profundidad DESC, k.codigo
         LIMIT 1
    ), hs AS (
        SELECT (SELECT k.entidad_id FROM geo.entidad_codigo k
                 WHERE k.esquema = 'hist_polity' AND k.codigo = h.principal_id::text
                 ORDER BY k.entidad_id LIMIT 1) AS soberano_id,
               h.principal_id, h.relation_type,
               (SELECT c.code FROM hist.v_entity_code c
                 WHERE c.entity_id = h.principal_id AND c.scheme = 'iso_3166_1_alpha3'
                 ORDER BY c.is_primary DESC, c.code LIMIT 1) AS alpha3
          FROM h
    )
    SELECT * FROM ed
    UNION ALL
    SELECT hs.soberano_id, COALESCE('id:' || hs.soberano_id, 'hist_polity:' || hs.principal_id),
           hs.alpha3, hs.relation_type
      FROM hs
$$;

-- Dónde abrir el mapa histórico para enseñar una entidad (queries.ts, getMapaHistDeEntidad): la
-- fecha es el punto medio del tramo más reciente en que una linde suya se dibuja Y la entidad es
-- soberana del territorio; abierto por arriba, hoy; abierto por abajo, el día antes del final.
-- 0 filas si el mapa no la dibuja nunca. fecha_texto: con signo delante si es a. C.
CREATE FUNCTION geo.mapa_de_entidad(p_entidad_id bigint)
RETURNS TABLE (cartografia_id text, clave text, fecha date, fecha_texto text)
LANGUAGE sql STABLE AS $$
    WITH tramo AS (
        SELECT sh.possible * t.possible AS r
          FROM geo.entidad_codigo k
          JOIN hist.v_tie t ON t.subject_id::text = k.codigo AND t.tie_type = 'sovereign_of'
          JOIN hist.v_shape sh ON sh.territory_id = t.territory_id
         WHERE k.entidad_id = p_entidad_id AND k.esquema = 'hist_polity'
           AND sh."precision" <> 'unknown' AND NOT isempty(sh.possible)
           AND sh.possible && t.possible
    ), elegido AS (
        SELECT CASE WHEN upper_inf(r) THEN current_date
                    WHEN lower_inf(r) THEN upper(r) - 1
                    ELSE lower(r) + (upper(r) - lower(r)) / 2 END AS d
          FROM tramo
         WHERE NOT isempty(r)
         ORDER BY upper_inf(r) DESC, upper(r) DESC NULLS FIRST
         LIMIT 1
    )
    SELECT c.id, 'id:' || p_entidad_id, e.d,
           CASE WHEN e.d < '0001-01-01'::date THEN '-' ELSE '' END || to_char(e.d, 'YYYY-MM-DD')
      FROM elegido e
      JOIN geo.cartografia c ON c.con_fecha AND c.interpretacion_id IS NULL
     ORDER BY c.id
     LIMIT 1
$$;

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

GRANT EXECUTE ON FUNCTION geo.escalera_hist(geometry, geometry, float8),
                          geo.orden_idioma(text, text, text),
                          geo.nombre_en(bigint, date, text),
                          geo.soberano_en(bigint, date),
                          geo.mapa_de_entidad(bigint),
                          geo.fronteras_en(text, date, float8, float8[], text)
   TO app_web;
GRANT SELECT ON geo.v_pais_actual TO app_web;

-- geo.contenedores_de (188), punto en polígono más barato (lo midió la app en /api/asentamientos:
-- Mediterráneo, año -500, 2.502 puntos, 1,5 s en caliente): por cada punto, los candidatos del más
-- hondo al menos y el primero que lo contiene, en vez de probar todos (el país incluido) y quedarse
-- con el más hondo. Mismo resultado. Sin cambios de firma ni de columnas.
CREATE OR REPLACE FUNCTION geo.contenedores_de(p_entidades bigint[], p_cartografia text, p_fecha date)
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
        -- Punto en polígono: por cada punto, los candidatos de todas las fuentes de la cartografía
        -- por la caja de su frontera nativa (el GiST parcial), del más hondo al menos, y el primero
        -- que contiene el punto (LIMIT 1 sobre la lista ya ordenada: casi siempre el primero, una
        -- unidad pequeña, sin probar el país: un país nativo de cientos de miles de vértices costaba
        -- ~17 ms por prueba). Mismo resultado que en la 188, «la más honda que lo contiene» (189).
        en_poligono AS (
            SELECT pt.entidad_id AS id, h.camino
              FROM punto pt
              CROSS JOIN LATERAL (
                  SELECT c.camino
                    FROM (SELECT u.camino || u.entidad_id AS camino, u.profundidad, u.entidad_id,
                                 r.geom
                            FROM geo.cartografia_fuente cf
                            JOIN geo.frontera_resolucion r
                              ON r.fuente_id = cf.fuente_id AND r.nativa AND r.geom && pt.geom
                             AND r.vigencia @> p_fecha
                            JOIN geo.ubicacion_nivel u
                              ON u.entidad_id = r.entidad_id AND u.cartografia_id = p_cartografia
                             AND u.vigencia @> p_fecha
                             AND u.profundidad BETWEEN cf.profundidad_desde AND cf.profundidad_hasta
                           WHERE cf.cartografia_id = p_cartografia
                           ORDER BY u.profundidad DESC, u.entidad_id
                          OFFSET 0) c
                   WHERE ST_Intersects(c.geom, pt.geom)
                   LIMIT 1) h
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
    'Las unidades de una cartografía que contienen a cada entidad en una fecha, una fila por profundidad de la raíz hacia abajo: por la jerarquía declarada (ubicacion_nivel, o entidad_jerarquia hacia una unidad de la cartografía) o por punto en polígono (frontera_resolucion nativa, la más honda primero). clave = id:N. 188, 189.';

-- El espejo de hist.v_name en geo.entidad_nombre (paso 8) y tres columnas más en el resultado: la
-- firma cambia, así que se rehace la función (la de la 160 con el paso 8 añadido).
DROP FUNCTION geo.sincronizar_hist_polity();

CREATE FUNCTION geo.sincronizar_hist_polity()
RETURNS TABLE (
    polities bigint, entidades_nuevas bigint, entidades_borradas bigint,
    entidades_retenidas bigint, codigos_borrados bigint, codigos_nuevos bigint,
    codigos_en_conflicto bigint, fronteras_escritas bigint, fronteras_borradas bigint,
    nombres_nuevos bigint, nombres_cambiados bigint, nombres_borrados bigint
)
LANGUAGE plpgsql AS $$
-- La misma decision que la 081, aplicable una y otra vez:
--   * la polity MAS RECIENTE con el alpha-3 de un pais de world.country ES ese pais:
--     comparte su geo.entidad (Espana del mapa historico = Espana de los indicadores);
--   * cualquier otra polity tiene su propia entidad (origen 'hist.polity');
--   * una polity fusionada (`hist.entity_code` scheme 'superseded_by', code = uuid de la
--     superviviente) ya no existe en hist.polity: su codigo hist_polity sigue
--     resolviendo, a la entidad de la superviviente (redireccion);
--   * SOLO la interpretacion por defecto (160): las fuentes con interpretacion propia
--     (Cliopatria, CShapes...) no se espejan en geo.* ni se etiquetan como OHM;
--   * cada linde de hist.territory_shape tiene su fila en geo.entidad_frontera con su
--     daterange y su geometria EXACTOS (scripts/verify_modelo_entidad.sql lo exige).
-- Codigos GESTIONADOS (los que esta funcion borra si sobran): hist_polity y
-- hist_territory siempre; wikidata/ohm_relation/iso_3166_3 de una polity, en entidades
-- de origen hist.polity o world.country; alfa-2/3 solo en entidades hist.polity (los
-- del pais actual son de world.country y no se tocan).
DECLARE
    v_pol bigint; v_nuevas bigint := 0; v_borr bigint := 0; v_ret bigint := 0;
    v_cb bigint := 0; v_cn bigint := 0; v_cc bigint := 0; v_fe bigint := 0; v_fb bigint := 0;
    v_nn bigint := 0; v_nc bigint := 0; v_nb bigint := 0;
    n bigint; v_txt text;
BEGIN
    -- Sin esta guarda, quedarse sin interpretacion por defecto vaciaria el espejo sin error:
    -- todas las entidades pasarian por huerfanas y se recrearian con otros ids. Y una por
    -- defecto con fuente propia se etiquetaria abajo como 'openhistoricalmap'.
    IF NOT EXISTS (SELECT 1 FROM hist.v_polity)
       AND EXISTS (SELECT 1 FROM geo.entidad e WHERE e.origen_modelo = 'hist.polity') THEN
        RAISE EXCEPTION 'sincronizar_hist_polity: el espejo tiene entidades pero no hay polities en la interpretacion por defecto (revisa hist.interpretation.is_default): no se toca geo.*';
    END IF;
    IF EXISTS (SELECT 1 FROM hist.interpretation i
                 JOIN hist.interpretacion_fuente f ON f.interpretation_id = i.id
                WHERE i.is_default) THEN
        RAISE EXCEPTION 'sincronizar_hist_polity: la interpretacion por defecto tiene fuente propia: el espejo geo.* la etiquetaria como openhistoricalmap';
    END IF;

    -- 1. Pais actual <-> polity elegida (orden de la 081 y del verify; desempate estable).
    DROP TABLE IF EXISTS tmp_shp_pais;
    CREATE TEMP TABLE tmp_shp_pais AS
    SELECT DISTINCT ON (h.entity_id) c.id AS country_id, h.entity_id AS polity_id, ce.id AS entidad_id
      FROM world.country c
      JOIN LATERAL (
            SELECT p.entity_id, p.possible
              FROM hist.v_entity_code ec
              JOIN hist.v_polity p ON p.entity_id = ec.entity_id
             WHERE ec.scheme = 'iso_3166_1_alpha3' AND ec.code = c.iso_a3::text
             ORDER BY upper_inf(p.possible) DESC, upper(p.possible) DESC NULLS FIRST, p.entity_id
             LIMIT 1) h ON true
      JOIN geo.entidad ce ON ce.origen_modelo = 'world.country' AND ce.codigo_legacy = c.id::text
     ORDER BY h.entity_id, c.id;

    -- 2. Entidad propia para toda polity que no es un pais actual.
    INSERT INTO geo.entidad (entity_id, tipo, nombre, vigencia, origen_modelo, codigo_legacy)
    SELECT CASE WHEN EXISTS (SELECT 1 FROM geo.entidad x WHERE x.entity_id = p.entity_id)
                THEN gen_random_uuid() ELSE p.entity_id END,
           'territorio',
           COALESCE(nm.name, 'hist:' || p.entity_id::text),
           CASE WHEN p.possible IS NULL OR isempty(p.possible) THEN '(,)'::daterange ELSE p.possible END,
           'hist.polity', p.entity_id::text
      FROM hist.v_polity p
      LEFT JOIN LATERAL (
            SELECT n.name FROM hist.v_name n
             WHERE n.entity_id = p.entity_id
             ORDER BY n.is_primary DESC, (n.name ~ '^[A-Za-z]') DESC, n.name
             LIMIT 1) nm ON true
     WHERE NOT EXISTS (SELECT 1 FROM tmp_shp_pais s WHERE s.polity_id = p.entity_id)
       AND NOT EXISTS (SELECT 1 FROM geo.entidad e
                        WHERE e.origen_modelo = 'hist.polity' AND e.codigo_legacy = p.entity_id::text)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_nuevas = ROW_COUNT;
    INSERT INTO public.entities (id, entity_type)
    SELECT e.entity_id, e.tipo FROM geo.entidad e
     WHERE e.origen_modelo = 'hist.polity'
       AND NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);

    -- 3. Destino de cada polity viva.
    DROP TABLE IF EXISTS tmp_shp_dest;
    CREATE TEMP TABLE tmp_shp_dest AS
    SELECT p.entity_id AS polity_id, COALESCE(s.entidad_id, e.id) AS entidad_id,
           s.polity_id IS NOT NULL AS es_pais, p.possible
      FROM hist.v_polity p
      LEFT JOIN tmp_shp_pais s ON s.polity_id = p.entity_id
      LEFT JOIN geo.entidad e ON e.origen_modelo = 'hist.polity' AND e.codigo_legacy = p.entity_id::text;
    CREATE UNIQUE INDEX ON tmp_shp_dest (polity_id);
    SELECT count(*) INTO v_pol FROM tmp_shp_dest;

    -- Redirecciones: polity o territorio fusionados -> superviviente (cadena resuelta).
    DROP TABLE IF EXISTS tmp_shp_redir;
    CREATE TEMP TABLE tmp_shp_redir AS
    WITH RECURSIVE cadena AS (
        SELECT ec.entity_id AS origen, ec.code::uuid AS destino, 1 AS salto
          FROM hist.entity_code ec
         WHERE ec.scheme = 'superseded_by' AND ec.code ~ '^[0-9a-f-]{36}$'
        UNION ALL
        SELECT c.origen, ec.code::uuid, c.salto + 1
          FROM cadena c
          JOIN hist.entity_code ec ON ec.entity_id = c.destino AND ec.scheme = 'superseded_by'
         WHERE c.salto < 10
    )
    SELECT DISTINCT ON (origen) origen, destino FROM cadena ORDER BY origen, salto DESC;

    -- Territorio -> polity soberana (OHM: uno a uno).
    DROP TABLE IF EXISTS tmp_shp_terr;
    CREATE TEMP TABLE tmp_shp_terr AS
    SELECT DISTINCT ON (t.territory_id) t.territory_id, d.polity_id, d.entidad_id
      FROM hist.v_tie t
      JOIN tmp_shp_dest d ON d.polity_id = t.subject_id
     WHERE t.tie_type = 'sovereign_of'
     ORDER BY t.territory_id, upper_inf(t.possible) DESC, upper(t.possible) DESC NULLS FIRST, d.polity_id;
    CREATE UNIQUE INDEX ON tmp_shp_terr (territory_id);

    -- 4. Codigos deseados.
    DROP TABLE IF EXISTS tmp_shp_cod;
    CREATE TEMP TABLE tmp_shp_cod AS
    SELECT d.entidad_id, 'hist_polity'::text AS esquema, d.polity_id::text AS codigo, '(,)'::daterange AS vigencia
      FROM tmp_shp_dest d
    UNION
    SELECT tt.entidad_id, 'hist_territory', tt.territory_id::text, '(,)'::daterange FROM tmp_shp_terr tt
    UNION
    SELECT d.entidad_id, 'hist_polity', r.origen::text, '(,)'::daterange
      FROM tmp_shp_redir r JOIN tmp_shp_dest d ON d.polity_id = r.destino
     WHERE NOT EXISTS (SELECT 1 FROM hist.polity p WHERE p.entity_id = r.origen)
       AND NOT EXISTS (SELECT 1 FROM hist.territory t WHERE t.entity_id = r.origen)
    UNION
    SELECT tt.entidad_id, 'hist_territory', r.origen::text, '(,)'::daterange
      FROM tmp_shp_redir r JOIN tmp_shp_terr tt ON tt.territory_id = r.destino
     WHERE NOT EXISTS (SELECT 1 FROM hist.territory t WHERE t.entity_id = r.origen)
    UNION
    SELECT d.entidad_id, ec.scheme, ec.code, '(,)'::daterange
      FROM tmp_shp_dest d JOIN hist.v_entity_code ec ON ec.entity_id = d.polity_id
     WHERE ec.scheme IN ('wikidata', 'ohm_relation', 'iso_3166_3')
    UNION
    SELECT d.entidad_id, ec.scheme, ec.code,
           CASE WHEN d.possible IS NOT NULL AND NOT isempty(d.possible) THEN d.possible ELSE '(,)'::daterange END
      FROM tmp_shp_dest d JOIN hist.v_entity_code ec ON ec.entity_id = d.polity_id
     WHERE ec.scheme IN ('iso_3166_1_alpha2', 'iso_3166_1_alpha3') AND NOT d.es_pais;
    CREATE INDEX ON tmp_shp_cod (entidad_id, esquema, codigo);

    DROP TABLE IF EXISTS tmp_shp_codhist;
    CREATE TEMP TABLE tmp_shp_codhist AS
    SELECT DISTINCT ec.scheme, ec.code FROM hist.v_entity_code ec
      JOIN hist.v_polity p ON p.entity_id = ec.entity_id
     WHERE ec.scheme IN ('wikidata', 'ohm_relation', 'iso_3166_3', 'iso_3166_1_alpha2', 'iso_3166_1_alpha3');
    CREATE INDEX ON tmp_shp_codhist (scheme, code);

    DELETE FROM geo.entidad_codigo c
     USING geo.entidad e
     WHERE e.id = c.entidad_id
       AND (c.esquema IN ('hist_polity', 'hist_territory')
            OR (c.esquema IN ('wikidata', 'ohm_relation', 'iso_3166_3')
                AND e.origen_modelo IN ('hist.polity', 'world.country')
                AND EXISTS (SELECT 1 FROM tmp_shp_codhist h WHERE h.scheme = c.esquema AND h.code = c.codigo))
            OR (c.esquema IN ('iso_3166_1_alpha2', 'iso_3166_1_alpha3') AND e.origen_modelo = 'hist.polity'))
       AND NOT EXISTS (SELECT 1 FROM tmp_shp_cod d
                        WHERE d.entidad_id = c.entidad_id AND d.esquema = c.esquema
                          AND d.codigo = c.codigo AND d.vigencia = c.vigencia);
    GET DIAGNOSTICS v_cb = ROW_COUNT;

    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
    SELECT d.entidad_id, d.esquema, d.codigo, false, d.vigencia
      FROM tmp_shp_cod d
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                        WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema AND c.codigo = d.codigo)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_cn = ROW_COUNT;
    SELECT count(*) INTO v_cc FROM tmp_shp_cod d
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                        WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema AND c.codigo = d.codigo);
    IF v_cc > 0 THEN
        -- Un codigo que ya tiene OTRA entidad en un tiempo que se solapa (exclusion
        -- `entidad_codigo_unico_en_el_tiempo`): no se fuerza, se avisa.
        SELECT string_agg(x, ', ') INTO v_txt FROM (
            SELECT d.esquema || ':' || d.codigo || ' -> entidad ' || d.entidad_id AS x
              FROM tmp_shp_cod d
             WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                                WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema
                                  AND c.codigo = d.codigo)
             ORDER BY 1 LIMIT 10) y;
        RAISE NOTICE 'sincronizar_hist_polity: % codigos sin sitio (ya los tiene otra entidad en ese tiempo): %',
            v_cc, v_txt;
    END IF;

    -- 5. Entidades propias que sobran: su polity desaparecio (fusion) o ahora es un pais.
    DROP TABLE IF EXISTS tmp_shp_huerf;
    CREATE TEMP TABLE tmp_shp_huerf AS
    SELECT e.id AS entidad_id,
           COALESCE(d.entidad_id, dr.entidad_id) AS destino
      FROM geo.entidad e
      LEFT JOIN tmp_shp_dest d ON d.polity_id::text = e.codigo_legacy
      LEFT JOIN tmp_shp_redir r ON r.origen::text = e.codigo_legacy
      LEFT JOIN tmp_shp_dest dr ON dr.polity_id = r.destino
     WHERE e.origen_modelo = 'hist.polity'
       AND (d.polity_id IS NULL OR d.es_pais);
    -- Lo que no gestiona esta funcion (nombres, aristas, otros codigos) pasa al destino.
    UPDATE geo.entidad_nombre n SET entidad_id = h.destino
      FROM tmp_shp_huerf h
     WHERE n.entidad_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_nombre x
                        WHERE x.entidad_id = h.destino AND x.nombre = n.nombre
                          AND x.lang IS NOT DISTINCT FROM n.lang AND x.fuente_id = n.fuente_id
                          AND x.vigencia = n.vigencia);
    DELETE FROM geo.entidad_jerarquia j USING tmp_shp_huerf h
     WHERE h.destino IS NOT NULL
       AND ((j.padre_id = h.entidad_id AND j.hijo_id = h.destino)
            OR (j.hijo_id = h.entidad_id AND j.padre_id = h.destino));
    UPDATE geo.entidad_jerarquia j SET padre_id = h.destino
      FROM tmp_shp_huerf h WHERE j.padre_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia x
                        WHERE x.padre_id = h.destino AND x.hijo_id = j.hijo_id AND x.tipo = j.tipo
                          AND x.fuente_id = j.fuente_id AND x.vigencia && j.vigencia);
    UPDATE geo.entidad_jerarquia j SET hijo_id = h.destino
      FROM tmp_shp_huerf h WHERE j.hijo_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia x
                        WHERE x.hijo_id = h.destino AND x.padre_id = j.padre_id AND x.tipo = j.tipo
                          AND x.fuente_id = j.fuente_id AND x.vigencia && j.vigencia);
    -- Las que tienen datos o elecciones colgando (FK sin cascada) se quedan: borrarlas
    -- dejaria el dato sin sujeto. Se cuentan.
    DROP TABLE IF EXISTS tmp_shp_ref;
    CREATE TEMP TABLE tmp_shp_ref AS
    SELECT h.entidad_id FROM tmp_shp_huerf h
     WHERE EXISTS (SELECT 1 FROM indicadores.observacion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.circunscripcion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.jurisdiccion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.resultado o WHERE o.entidad_id = h.entidad_id);
    SELECT count(*) INTO v_ret FROM tmp_shp_ref;
    DELETE FROM geo.entidad e USING tmp_shp_huerf h
     WHERE e.id = h.entidad_id
       AND NOT EXISTS (SELECT 1 FROM tmp_shp_ref r WHERE r.entidad_id = h.entidad_id);
    GET DIAGNOSTICS v_borr = ROW_COUNT;

    -- 6. Fronteras: cada linde, con su daterange y su geometria exactos.
    INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, vigencia, vigencia_cierta, certeza,
                                      geom, geom_simple, origen_modelo, origen_id)
    SELECT tt.entidad_id, 'openhistoricalmap', COALESCE(s.possible, '(,)'::daterange),
           s.certain, s.certainty, s.geom_core, s.geom_simple, 'hist.territory_shape', s.id::text
      FROM hist.v_shape_base s
      JOIN tmp_shp_terr tt ON tt.territory_id = s.territory_id
     WHERE s.geom_core IS NOT NULL AND (s.possible IS NULL OR NOT isempty(s.possible))
    ON CONFLICT (origen_modelo, origen_id) DO UPDATE
       SET entidad_id = EXCLUDED.entidad_id, fuente_id = EXCLUDED.fuente_id,
           vigencia = EXCLUDED.vigencia, vigencia_cierta = EXCLUDED.vigencia_cierta,
           certeza = EXCLUDED.certeza, geom = EXCLUDED.geom, geom_simple = EXCLUDED.geom_simple
     WHERE (geo.entidad_frontera.entidad_id, geo.entidad_frontera.vigencia,
            geo.entidad_frontera.vigencia_cierta, geo.entidad_frontera.certeza)
           IS DISTINCT FROM (EXCLUDED.entidad_id, EXCLUDED.vigencia, EXCLUDED.vigencia_cierta, EXCLUDED.certeza)
        OR md5(ST_AsEWKB(geo.entidad_frontera.geom)) IS DISTINCT FROM md5(ST_AsEWKB(EXCLUDED.geom));
    GET DIAGNOSTICS v_fe = ROW_COUNT;
    DELETE FROM geo.entidad_frontera f
     WHERE f.origen_modelo = 'hist.territory_shape'
       AND NOT EXISTS (SELECT 1 FROM hist.v_shape_base s
                         JOIN tmp_shp_terr tt ON tt.territory_id = s.territory_id
                        WHERE s.id::text = f.origen_id
                          AND (s.possible IS NULL OR NOT isempty(s.possible)));
    GET DIAGNOSTICS v_fb = ROW_COUNT;

    -- 7. Nombre y vigencia de las entidades propias, desde su polity.
    UPDATE geo.entidad e
       SET nombre = COALESCE(nm.name, e.nombre),
           vigencia = CASE WHEN d.possible IS NULL OR isempty(d.possible) THEN '(,)'::daterange ELSE d.possible END,
           actualizado_en = now()
      FROM tmp_shp_dest d
      LEFT JOIN LATERAL (
            SELECT n.name FROM hist.v_name n
             WHERE n.entity_id = d.polity_id
             ORDER BY n.is_primary DESC, (n.name ~ '^[A-Za-z]') DESC, n.name
             LIMIT 1) nm ON true
     WHERE e.id = d.entidad_id AND e.origen_modelo = 'hist.polity' AND NOT d.es_pais
       AND (e.nombre IS DISTINCT FROM COALESCE(nm.name, e.nombre)
            OR e.vigencia IS DISTINCT FROM
               CASE WHEN d.possible IS NULL OR isempty(d.possible) THEN '(,)'::daterange ELSE d.possible END);

    -- 8. Nombres (189): el espejo de hist.v_name en geo.entidad_nombre, SOLO en las entidades
    -- propias (origen hist.polity). Las de un pais actual no reciben nombres de su polity: sus
    -- nombres son los del pais y no se tocan. Fuente: la de v_name (OpenHistoricalMap ->
    -- ohm_openhistoricalmap; Wikidata -> wikidata). Se borran solo nombres de esas dos fuentes en
    -- entidades propias que ya no estan en v_name.
    DROP TABLE IF EXISTS tmp_shp_nom;
    CREATE TEMP TABLE tmp_shp_nom AS
    SELECT d.entidad_id, btrim(n.name) AS nombre, n.lang,
           CASE WHEN n.possible IS NULL OR isempty(n.possible) THEN '(,)'::daterange ELSE n.possible END AS vigencia,
           CASE n.fuente WHEN 'OpenHistoricalMap' THEN 'ohm_openhistoricalmap' ELSE 'wikidata' END AS fuente_id,
           bool_or(COALESCE(n.is_primary, false)) AS primario
      FROM hist.v_name n
      JOIN tmp_shp_dest d ON d.polity_id = n.entity_id
      JOIN geo.entidad e ON e.id = d.entidad_id AND e.origen_modelo = 'hist.polity'
     WHERE NOT d.es_pais AND n.name IS NOT NULL AND btrim(n.name) <> ''
       AND n.fuente IN ('OpenHistoricalMap', 'Wikidata')
     GROUP BY 1, 2, 3, 4, 5;
    CREATE INDEX ON tmp_shp_nom (entidad_id, nombre);

    DELETE FROM geo.entidad_nombre g
     USING geo.entidad e
     WHERE e.id = g.entidad_id AND e.origen_modelo = 'hist.polity'
       AND g.fuente_id IN ('ohm_openhistoricalmap', 'wikidata')
       AND NOT EXISTS (SELECT 1 FROM tmp_shp_nom t
                        WHERE t.entidad_id = g.entidad_id AND t.nombre = g.nombre
                          AND t.lang IS NOT DISTINCT FROM g.lang AND t.fuente_id = g.fuente_id
                          AND t.vigencia = g.vigencia);
    GET DIAGNOSTICS v_nb = ROW_COUNT;
    UPDATE geo.entidad_nombre g SET primario = t.primario
      FROM tmp_shp_nom t
     WHERE t.entidad_id = g.entidad_id AND t.nombre = g.nombre
       AND t.lang IS NOT DISTINCT FROM g.lang AND t.fuente_id = g.fuente_id
       AND t.vigencia = g.vigencia AND g.primario IS DISTINCT FROM t.primario;
    GET DIAGNOSTICS v_nc = ROW_COUNT;
    INSERT INTO geo.entidad_nombre (entidad_id, nombre, lang, primario, vigencia, fuente_id)
    SELECT t.entidad_id, t.nombre, t.lang, t.primario, t.vigencia, t.fuente_id
      FROM tmp_shp_nom t
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_nombre g
                        WHERE g.entidad_id = t.entidad_id AND g.nombre = t.nombre
                          AND g.lang IS NOT DISTINCT FROM t.lang AND g.fuente_id = t.fuente_id
                          AND g.vigencia = t.vigencia)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_nn = ROW_COUNT;

    DROP TABLE IF EXISTS tmp_shp_pais, tmp_shp_dest, tmp_shp_redir, tmp_shp_terr, tmp_shp_cod,
                         tmp_shp_codhist, tmp_shp_huerf, tmp_shp_ref, tmp_shp_nom;
    RETURN QUERY SELECT v_pol, v_nuevas, v_borr, v_ret, v_cb, v_cn, v_cc, v_fe, v_fb, v_nn, v_nc, v_nb;
END
$$;
