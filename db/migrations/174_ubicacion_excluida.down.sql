-- Deshace la 174: geo.refrescar_niveles vuelve a la de la 169 (letra a letra; solo cambia
-- CREATE por CREATE OR REPLACE) y se va geo.ubicacion_excluida con sus filas y su GRANT.
--
-- geo.ubicacion_nivel y los recuentos de geo.nivel_local se quedan como estén: las unidades
-- excluidas vuelven con el siguiente `niveles-refrescar --cartografia <id>` de su cartografía
-- (ign_es). Con menos de 100.000 aristas de cartografía (el baseline, una BD de tests), aquí
-- mismo, con la función ya devuelta y antes de tirar la tabla (para saber cuáles refrescar).
--
-- LOCKS. El DROP TABLE, el último, quita la FK y con ella toma ACCESS EXCLUSIVE sobre
-- geo.cartografia (que lee la web) hasta el COMMIT: milisegundos (0,2 s el down entero en la
-- BD del PC).

-- La de la 169, tal cual.
CREATE OR REPLACE FUNCTION geo.refrescar_niveles(p_cartografia text DEFAULT NULL)
RETURNS TABLE (cartografia_id text, ubicaciones bigint, altas bigint, bajas bigint,
               niveles bigint, dudosas bigint)
LANGUAGE plpgsql AS $$
#variable_conflict use_column
DECLARE
    v_c       text;
    v_hoy     date := current_date;
    v_arriba  text[];
    v_abajo   text[];
    v_mundo   bigint;
    v_dmundo  integer := geo.profundidad_de(NULL, NULL);
    n_total bigint; n_altas bigint; n_bajas bigint; n_niveles bigint; n_dudosas bigint;
BEGIN
    IF p_cartografia IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.cartografia c WHERE c.id = p_cartografia) THEN
        RAISE EXCEPTION 'cartografía desconocida: %', p_cartografia;
    END IF;
    -- La entidad del mundo, si hay una sola: sus filas de nivel_local son las del mundo.
    SELECT min(e.id) INTO v_mundo FROM geo.entidad e WHERE e.clase = 'mundo'
    HAVING count(*) = 1;

    FOR v_c IN
        SELECT c.id FROM geo.cartografia c
         WHERE (p_cartografia IS NULL OR c.id = p_cartografia)
           AND EXISTS (SELECT 1 FROM geo.cartografia_fuente f WHERE f.cartografia_id = c.id)
         ORDER BY c.orden, c.id
    LOOP
        -- Fuentes de bajada (las suyas de profundidad >= 1) y de subida: las suyas negativas
        -- o, si no tiene, las del esqueleto (la primera cartografía, por orden, que las tenga).
        SELECT array_agg(f.fuente_id ORDER BY f.fuente_id) INTO v_abajo
          FROM geo.cartografia_fuente f
         WHERE f.cartografia_id = v_c AND f.profundidad_hasta >= 1;
        SELECT array_agg(f.fuente_id ORDER BY f.fuente_id) INTO v_arriba
          FROM geo.cartografia_fuente f
         WHERE f.profundidad_hasta < 0
           AND f.cartografia_id = coalesce(
                 (SELECT v_c WHERE EXISTS (SELECT 1 FROM geo.cartografia_fuente g
                                            WHERE g.cartografia_id = v_c
                                              AND g.profundidad_hasta < 0)),
                 (SELECT g.cartografia_id FROM geo.cartografia_fuente g
                    JOIN geo.cartografia k ON k.id = g.cartografia_id
                   WHERE g.profundidad_hasta < 0
                   ORDER BY k.orden, k.id LIMIT 1));

        -- Las aristas: de bajada, con la profundidad mínima de la unidad (la que declara su
        -- fuente o, si no, el principio del rango de la fuente); de subida, tal cual.
        CREATE TEMP TABLE tmp_un_arista AS
        SELECT j.padre_id, j.hijo_id, j.vigencia, f.arriba,
               (h.clase = 'pais') AS hijo_pais, (p.clase = 'pais') AS padre_pais,
               CASE WHEN NOT f.arriba
                    THEN greatest(coalesce(d.profundidad, f.desde), 1) END AS minima
          FROM (SELECT cf.fuente_id, max(cf.profundidad_desde) AS desde, false AS arriba
                  FROM geo.cartografia_fuente cf
                 WHERE cf.cartografia_id = v_c AND cf.fuente_id = ANY (v_abajo)
                 GROUP BY cf.fuente_id
                UNION ALL
                SELECT x, NULL, true FROM unnest(v_arriba) AS x
                 WHERE NOT (x = ANY (coalesce(v_abajo, '{}')))) f
          JOIN geo.entidad_jerarquia j ON j.fuente_id = f.fuente_id AND j.tipo = 'contiene'
          JOIN geo.entidad h ON h.id = j.hijo_id
          JOIN geo.entidad p ON p.id = j.padre_id
          -- Solo las fuentes de bajada: así la vista filtra world.admin_area por fuente y una
          -- cartografía sin ADM declarado (el IGN) no la recorre entera.
          LEFT JOIN (SELECT * FROM geo.v_profundidad_fuente
                      WHERE fuente_id = ANY (coalesce(v_abajo, '{}'))) d
                 ON NOT f.arriba AND d.entidad_id = j.hijo_id AND d.fuente_id = j.fuente_id;
        CREATE INDEX ON tmp_un_arista (padre_id) WHERE NOT arriba;
        CREATE INDEX ON tmp_un_arista (padre_id) WHERE arriba;
        ANALYZE tmp_un_arista;

        -- El esqueleto, de las raíces hacia abajo hasta los países (sin cruzar un país).
        CREATE TEMP TABLE tmp_un_esqueleto AS
        WITH RECURSIVE baja AS (
            SELECT r.id AS entidad_id, NULL::bigint AS padre_id, r.id AS raiz, 0 AS distancia,
                   ARRAY[]::bigint[] AS camino, '(,)'::daterange AS vigencia,
                   (e.clase = 'pais') AS es_pais
              FROM (SELECT DISTINCT a.padre_id AS id FROM tmp_un_arista a
                     WHERE a.arriba AND NOT a.padre_pais
                       AND NOT EXISTS (SELECT 1 FROM tmp_un_arista b
                                        WHERE b.arriba AND b.hijo_id = a.padre_id)) r
              JOIN geo.entidad e ON e.id = r.id
            UNION ALL
            SELECT a.hijo_id, a.padre_id, b.raiz, b.distancia + 1, b.camino || b.entidad_id,
                   b.vigencia * a.vigencia, a.hijo_pais
              FROM baja b
              JOIN tmp_un_arista a ON a.arriba AND a.padre_id = b.entidad_id
             WHERE NOT b.es_pais AND NOT (a.hijo_id = ANY (b.camino))
               AND cardinality(b.camino) < 8 AND NOT isempty(b.vigencia * a.vigencia)
        )
        SELECT b.entidad_id, b.padre_id,
               CASE WHEN b.es_pais THEN b.entidad_id END AS pais_id,
               CASE WHEN b.es_pais THEN 0
                    ELSE b.distancia - coalesce(r.alto, b.distancia + 1) END AS profundidad,
               b.camino, b.vigencia
          FROM baja b
          LEFT JOIN (SELECT raiz, max(distancia) AS alto FROM baja WHERE es_pais
                      GROUP BY raiz) r ON r.raiz = b.raiz;

        -- Los países de los que se baja: los del esqueleto y los que son padres de una arista
        -- de bajada sin estar en él (raíces de profundidad 0).
        CREATE TEMP TABLE tmp_un_nuevo AS
        WITH RECURSIVE paises AS (
            SELECT s.entidad_id, s.padre_id, s.camino, s.vigencia
              FROM tmp_un_esqueleto s WHERE s.pais_id IS NOT NULL
            UNION ALL
            SELECT e.id, NULL::bigint, ARRAY[]::bigint[], '(,)'::daterange
              FROM geo.entidad e
             WHERE e.id IN (SELECT a.padre_id FROM tmp_un_arista a
                             WHERE NOT a.arriba AND a.padre_pais)
               AND NOT EXISTS (SELECT 1 FROM tmp_un_esqueleto s WHERE s.entidad_id = e.id)
        ), baja AS (
            SELECT p.entidad_id, p.padre_id, p.entidad_id AS pais_id, 0 AS profundidad,
                   p.camino, p.vigencia
              FROM paises p
            UNION ALL
            SELECT a.hijo_id, a.padre_id, b.pais_id,
                   greatest(b.profundidad + 1, a.minima), b.camino || b.entidad_id,
                   b.vigencia * a.vigencia
              FROM baja b
              JOIN tmp_un_arista a ON NOT a.arriba AND a.padre_id = b.entidad_id
             WHERE NOT a.hijo_pais AND NOT (a.hijo_id = ANY (b.camino))
               AND cardinality(b.camino) < 16 AND NOT isempty(b.vigencia * a.vigencia)
        )
        SELECT entidad_id, padre_id, pais_id, profundidad::smallint AS profundidad, camino,
               vigencia
          FROM baja
        UNION ALL
        SELECT entidad_id, padre_id, NULL, profundidad::smallint, camino, vigencia
          FROM tmp_un_esqueleto WHERE pais_id IS NULL;

        -- Los tramos de una misma posición se funden (una arista partida en dos fechas con el
        -- mismo padre); si a la vez quedan dos posiciones de una entidad, gana la de camino
        -- más largo (el padre más concreto) y, a igualdad, la de camino menor.
        CREATE TEMP TABLE tmp_un_fundido AS
        SELECT n.entidad_id, n.padre_id, n.pais_id, n.profundidad, n.camino, t.vigencia
          FROM (SELECT entidad_id, padre_id, pais_id, profundidad, camino,
                       range_agg(vigencia) AS tramos
                  FROM tmp_un_nuevo
                 GROUP BY entidad_id, padre_id, pais_id, profundidad, camino) n
         CROSS JOIN LATERAL unnest(n.tramos) AS t(vigencia);
        DELETE FROM tmp_un_fundido x
         USING tmp_un_fundido y
         WHERE x.entidad_id = y.entidad_id AND x.vigencia && y.vigencia
           AND (cardinality(y.camino), x.camino) > (cardinality(x.camino), y.camino)
           AND x.entidad_id IN (SELECT entidad_id FROM tmp_un_fundido
                                 GROUP BY entidad_id HAVING count(*) > 1);
        GET DIAGNOSTICS n_dudosas = ROW_COUNT;
        CREATE INDEX ON tmp_un_fundido (entidad_id);
        ANALYZE tmp_un_fundido;

        -- Por diferencia: fuera lo que ya no está igual, dentro lo nuevo.
        DELETE FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c
           AND NOT EXISTS (SELECT 1 FROM tmp_un_fundido n
                            WHERE n.entidad_id = u.entidad_id AND n.vigencia = u.vigencia
                              AND n.padre_id IS NOT DISTINCT FROM u.padre_id
                              AND n.pais_id IS NOT DISTINCT FROM u.pais_id
                              AND n.profundidad = u.profundidad AND n.camino = u.camino);
        GET DIAGNOSTICS n_bajas = ROW_COUNT;
        INSERT INTO geo.ubicacion_nivel
               (cartografia_id, entidad_id, padre_id, pais_id, profundidad, camino, vigencia)
        SELECT v_c, n.entidad_id, n.padre_id, n.pais_id, n.profundidad, n.camino, n.vigencia
          FROM tmp_un_fundido n
         WHERE NOT EXISTS (SELECT 1 FROM geo.ubicacion_nivel u
                            WHERE u.cartografia_id = v_c AND u.entidad_id = n.entidad_id
                              AND u.vigencia = n.vigencia
                              AND u.padre_id IS NOT DISTINCT FROM n.padre_id
                              AND u.pais_id IS NOT DISTINCT FROM n.pais_id
                              AND u.profundidad = n.profundidad AND u.camino = n.camino);
        GET DIAGNOSTICS n_altas = ROW_COUNT;
        SELECT count(*) INTO n_total FROM tmp_un_fundido;

        -- Recuentos de nivel_local, de lo vigente hoy: por país, por cada unidad del esqueleto
        -- (las de su camino) y por el mundo. Área y frontera, de las fuentes de la cartografía.
        -- Desde las entidades de la cartografía (por el índice (entidad_id, fuente_id) si son
        -- pocas; si son muchas, el planificador recorre la tabla).
        CREATE TEMP TABLE tmp_un_frontera AS
        SELECT f.entidad_id, sum(f.area_km2) AS area_km2
          FROM (SELECT DISTINCT n.entidad_id FROM tmp_un_fundido n) n
          JOIN geo.entidad_frontera f ON f.entidad_id = n.entidad_id
         WHERE f.fuente_id = ANY (coalesce(v_abajo, '{}') || coalesce(v_arriba, '{}'))
           AND f.vigencia @> v_hoy AND f.area_km2 > 0
         GROUP BY f.entidad_id;
        CREATE INDEX ON tmp_un_frontera (entidad_id);
        ANALYZE tmp_un_frontera;

        CREATE TEMP TABLE tmp_un_recuento AS
        WITH hoy AS (
            SELECT n.entidad_id, n.pais_id, n.profundidad, n.camino, fr.area_km2
              FROM tmp_un_fundido n
              LEFT JOIN tmp_un_frontera fr ON fr.entidad_id = n.entidad_id
             WHERE n.vigencia @> v_hoy
        ), esqueleto AS (
            SELECT entidad_id, profundidad FROM hoy WHERE profundidad < 0
        ), por_ambito AS (
            SELECT h.pais_id AS ambito_id, 0 AS desde, h.profundidad, h.area_km2
              FROM hoy h WHERE h.profundidad > 0
            UNION ALL
            SELECT s.entidad_id, s.profundidad, h.profundidad, h.area_km2
              FROM hoy h
             CROSS JOIN LATERAL unnest(h.camino) AS a(id)
              JOIN esqueleto s ON s.entidad_id = a.id
            UNION ALL
            SELECT v_mundo, v_dmundo, h.profundidad, h.area_km2
              FROM hoy h WHERE v_mundo IS NOT NULL
        )
        SELECT ambito_id, (profundidad - desde)::smallint AS profundidad_rel,
               count(*)::integer AS n_unidades, bool_or(area_km2 IS NOT NULL) AS con_frontera,
               sum(area_km2) AS area_km2
          FROM por_ambito
         WHERE profundidad > desde
         GROUP BY ambito_id, profundidad - desde;

        INSERT INTO geo.nivel_local AS l
               (ambito_id, cartografia_id, profundidad_rel, fuente_id,
                n_unidades, con_frontera, area_km2)
        SELECT r.ambito_id, v_c, r.profundidad_rel, '', r.n_unidades, r.con_frontera, r.area_km2
          FROM tmp_un_recuento r
        ON CONFLICT (ambito_id, cartografia_id, profundidad_rel) DO UPDATE
           SET n_unidades = EXCLUDED.n_unidades, con_frontera = EXCLUDED.con_frontera,
               area_km2 = EXCLUDED.area_km2
         WHERE (l.n_unidades, l.con_frontera, l.area_km2)
               IS DISTINCT FROM (EXCLUDED.n_unidades, EXCLUDED.con_frontera, EXCLUDED.area_km2);
        -- Niveles que se han quedado sin unidades: sin recuento; y fuera los que solo eran
        -- recuento (sin etiqueta ni dato del catálogo).
        UPDATE geo.nivel_local l
           SET n_unidades = NULL, con_frontera = NULL, area_km2 = NULL
         WHERE l.cartografia_id = v_c AND l.n_unidades IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM tmp_un_recuento r
                            WHERE r.ambito_id = l.ambito_id
                              AND r.profundidad_rel = l.profundidad_rel);
        DELETE FROM geo.nivel_local l
         WHERE l.cartografia_id = v_c AND l.n_unidades IS NULL AND l.label_sing IS NULL
           AND l.zoom_min IS NULL AND l.nivel_dato IS NULL;
        SELECT count(*) INTO n_niveles FROM tmp_un_recuento;

        -- Una cartografía que solo subdivide un país es la de ese país, si el país no dice
        -- nada (la fila de España en una BD levantada desde el baseline; ver la cabecera).
        INSERT INTO geo.ambito_cartografia (ambito_id, cartografia_id, defecto)
        SELECT min(n.pais_id), v_c, true
          FROM tmp_un_fundido n
         WHERE n.profundidad > 0
        HAVING count(DISTINCT n.pais_id) = 1
           AND NOT (SELECT c.defecto FROM geo.cartografia c WHERE c.id = v_c)
           AND NOT EXISTS (SELECT 1 FROM geo.ambito_cartografia a
                            WHERE a.ambito_id = min(n.pais_id))
        ON CONFLICT DO NOTHING;

        DROP TABLE tmp_un_arista, tmp_un_esqueleto, tmp_un_nuevo, tmp_un_fundido,
                   tmp_un_frontera, tmp_un_recuento;
        cartografia_id := v_c; ubicaciones := n_total; altas := n_altas; bajas := n_bajas;
        niveles := n_niveles; dudosas := n_dudosas;
        RETURN NEXT;
    END LOOP;
END $$;

COMMENT ON FUNCTION geo.refrescar_niveles(text) IS
    'Rehace geo.ubicacion_nivel y los recuentos de geo.nivel_local de una cartografía (NULL = '
    'todas las que declaran fuentes), por diferencia (169). Devuelve filas, altas, bajas, '
    'niveles con recuento y posiciones dudosas descartadas (una entidad con dos padres a la '
    'vez). La llaman niveles-refrescar y quien cargue jerarquía (ver la cabecera de la 169).';

-- Si cabe, las cartografías que tenían exclusiones, con la función de la 169 (ver la cabecera).
DO $$
DECLARE
    v_c text;
BEGIN
    IF (SELECT count(*) FROM (SELECT 1 FROM geo.entidad_jerarquia j
                               WHERE j.fuente_id IN (SELECT f.fuente_id FROM geo.cartografia_fuente f)
                               LIMIT 100001) x) <= 100000 THEN
        FOR v_c IN SELECT DISTINCT x.cartografia_id FROM geo.ubicacion_excluida x ORDER BY 1 LOOP
            PERFORM * FROM geo.refrescar_niveles(v_c);
        END LOOP;
    END IF;
END $$;

DROP TABLE IF EXISTS geo.ubicacion_excluida;
