-- Deshace la 189: quita lo que crea, devuelve geo.contenedores_de a la 188 y deja
-- geo.sincronizar_hist_polity() como en la 160. Los
-- nombres que haya espejado (y las aristas de `soberania-load`) se quedan: son datos.
DROP FUNCTION geo.fronteras_en(text, date, float8, float8[], text);
DROP FUNCTION geo.mapa_de_entidad(bigint);
DROP FUNCTION geo.soberano_en(bigint, date);
DROP VIEW geo.v_pais_actual;
DROP FUNCTION geo.nombre_en(bigint, date, text);
DROP FUNCTION geo.orden_idioma(text, text, text);
DROP FUNCTION geo.escalera_hist(geometry, geometry, float8);

-- geo.contenedores_de vuelve a la de la 188.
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


DROP FUNCTION geo.sincronizar_hist_polity();
CREATE FUNCTION geo.sincronizar_hist_polity()
RETURNS TABLE (
    polities bigint, entidades_nuevas bigint, entidades_borradas bigint,
    entidades_retenidas bigint, codigos_borrados bigint, codigos_nuevos bigint,
    codigos_en_conflicto bigint, fronteras_escritas bigint, fronteras_borradas bigint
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

    DROP TABLE IF EXISTS tmp_shp_pais, tmp_shp_dest, tmp_shp_redir, tmp_shp_terr, tmp_shp_cod,
                         tmp_shp_codhist, tmp_shp_huerf, tmp_shp_ref;
    RETURN QUERY SELECT v_pol, v_nuevas, v_borr, v_ret, v_cb, v_cn, v_cc, v_fe, v_fb;
END
$$;
