-- 174 · Unidades excluidas de los niveles de una cartografía, como dato (fase 3, corrección).
--
-- POR QUÉ. En la cartografía del IGN (ign_es), la profundidad 1 de España (las comunidades
-- autónomas) tiene 20 unidades y no 19: la de sobra es «Territorios no asociados a ninguna
-- autonomía», la 20 del INE (ine_ccaa 20, de geo.comunidad_autonoma), que no es una comunidad, no
-- tiene provincias, municipios ni dato, y cuyo contorno (10 polígonos) junta Gibraltar,
-- Alhucemas, Perejil, Chafarinas y la isla de los Faisanes. Las tablas por nivel de la app
-- servían 19 comunidades; el camino general (geo.ubicacion_nivel, 169) serviría las 20 y el mapa
-- pintaría Gibraltar como una comunidad española. Se deja como hoy, fuera de los niveles, con una
-- regla de DATO y no con un literal en la app: si un día se quiere servir, se borra su fila.
--
-- QUÉ AÑADE.
--   geo.ubicacion_excluida       las unidades que una cartografía no pone en sus niveles, por
--                                (cartografía, esquema, código) y con su motivo. Por código y no
--                                por id: los ids de geo.entidad no son los mismos en el PC y en el
--                                VPS. Semilla: (ign_es, ine_ccaa, 20).
--   geo.refrescar_niveles(c)     la de la 169 con la regla: no mete en geo.ubicacion_nivel de esa
--                                cartografía las unidades que llevan un código excluido (en
--                                cualquier tramo de su vigencia, y las de su clase de la 171: la
--                                canónica y sus equivalentes), ni lo que cuelga de ellas; los
--                                recuentos de geo.nivel_local salen sin ellas (España/IGN: 19 en
--                                la 1). El down la devuelve letra a letra.
--
-- LO QUE CUELGA. Se quita antes de fundir los tramos (169): las filas de la excluida y las que la
-- llevan en el camino. Una unidad con otra posición a la vez que no pasa por ninguna excluida
-- (dos padres en la jerarquía) se queda con esa, en vez de perderse con la que sí pasa.
--
-- LO QUE NO CAMBIA. La entidad sigue en geo.entidad, con sus códigos, su arista en
-- geo.entidad_jerarquia y su frontera (geo.entidad_frontera, geo.frontera_resolucion): solo deja
-- de estar en la jerarquía materializada de esa cartografía. geo.ubicacion_de ('ine_ccaa:20',
-- 'id:N') la sigue resolviendo (no lee geo.ubicacion_nivel), y el explorador de agentes la sigue
-- encontrando (lee geo.entidad).
--
-- LOS LECTORES DE geo.ubicacion_nivel, tras niveles-refrescar:
--   geo.niveles_de, geo.v_cartografia_cobertura   19 comunidades bajo España (el recuento de
--                                geo.nivel_local o el de la tabla); el área de la 1, sin sus 7 km².
--   geo.hijas_de                 no la lista; España tiene una hija menos.
--   geo.profundidad_de, geo.entidad_en_cartografia   NULL para ella en ign_es (no está).
--   geo.cartografia_de           para ella, la elegida o la de defecto (ya no tiene camino que
--                                lleve a España); sus niveles y sus hijas siguen vacíos, como antes.
--   la búsqueda de /api/ubicaciones?q= y /api/buscar   ya no la encuentran (buscan en la tabla).
--   indicadores.catalogo_serie_ambito (173)   igual: no tiene dato ni nada debajo.
--
-- EL REFRESCO VA FUERA, como en la 169. En una BD con datos la migración solo crea la tabla y
-- cambia la función; la regla se aplica con `niveles-refrescar --cartografia ign_es` (una
-- transacción de segundos que solo bloquea filas de geo.ubicacion_nivel y geo.nivel_local). Con
-- menos de 100.000 aristas de cartografía (el baseline, una BD de tests), se refrescan aquí las
-- cartografías con exclusiones. Lo mismo al cambiar una exclusión: niveles-refrescar de su
-- cartografía.
--
-- LOCKS. La FK de la tabla nueva toma SHARE ROW EXCLUSIVE sobre geo.cartografia (bloquea
-- escrituras, no lecturas) hasta el COMMIT; lo demás es catálogo. En una BD con datos no toca
-- geo.ubicacion_nivel ni geo.nivel_local.
--
-- MEDIDO (2026-11-17). En la BD del PC, dentro de BEGIN … ROLLBACK: el up, 0,3-1,1 s (el CREATE
-- TABLE con su FK, 0,23 s; contar las aristas, 76 ms); refrescar_niveles('ign_es'), 4,1 s (una
-- baja: 44.922 filas, 19 en la 1; lo demás de ign_es igual), solo con RowExclusiveLock en
-- geo.ubicacion_nivel, geo.nivel_local y geo.ambito_cartografia; el down, 0,2 s. En una copia
-- de lo que lee (postgis/postgis:16-3.5-alpine), el up 56 ms y el refresco 1,1 s, lo mismo que
-- la función de la 169 sobre la misma cartografía sin nada que cambiar (1,0 s).
--
-- No lee datos de la ingesta para decidir nada más que si cabe refrescar aquí: pasa sobre el
-- baseline vacío (db/baseline/README.md). La semilla cuelga de ign_es, de la 167.

-- ── 1. Las exclusiones ──────────────────────────────────────────────────────────────
CREATE TABLE geo.ubicacion_excluida (
    cartografia_id  text NOT NULL
                    REFERENCES geo.cartografia(id) ON UPDATE CASCADE ON DELETE CASCADE,
    esquema         text NOT NULL CHECK (btrim(esquema) <> ''),
    codigo          text NOT NULL CHECK (btrim(codigo) <> ''),
    motivo          text NOT NULL CHECK (btrim(motivo) <> ''),
    PRIMARY KEY (cartografia_id, esquema, codigo)
);

COMMENT ON TABLE geo.ubicacion_excluida IS
    'Unidades que una cartografía no pone en sus niveles (174): las que llevan ese código '
    '(geo.entidad_codigo, en cualquier tramo; y las de su clase, 171) no entran en '
    'geo.ubicacion_nivel de esa cartografía, ni lo que cuelga de ellas, y no cuentan en '
    'geo.nivel_local. Por código y no por id (los ids cambian entre el PC y el VPS). La entidad no '
    'se borra. La aplica geo.refrescar_niveles: tras cambiar una fila, niveles-refrescar de '
    'esa cartografía.';
COMMENT ON COLUMN geo.ubicacion_excluida.esquema IS
    'Esquema del código (geo.entidad_codigo.esquema): ine_ccaa, iso_3166_2…';
COMMENT ON COLUMN geo.ubicacion_excluida.motivo IS
    'Por qué no se sirve: lo que hace falta para decidir si se quita la fila.';

INSERT INTO geo.ubicacion_excluida (cartografia_id, esquema, codigo, motivo)
SELECT c.id, 'ine_ccaa', '20',
       'INE 20, «Territorios no asociados a ninguna autonomía»: no es una comunidad autónoma ni '
       'tiene provincias, municipios ni dato, y su contorno junta Gibraltar, Alhucemas, Perejil, '
       'Chafarinas y la isla de los Faisanes; como comunidad, el mapa pintaría Gibraltar como '
       'España. Fuera de los niveles, como en las tablas por nivel (19 comunidades). Para '
       'servirla: borrar esta fila y rehacer los niveles de ign_es (niveles-refrescar, 174).'
  FROM geo.cartografia c
 WHERE c.id = 'ign_es'
ON CONFLICT DO NOTHING;

-- Permisos de la web (148), explícitos como en la 169: puede leer por qué no se sirve una
-- unidad; escribe la ingesta.
GRANT SELECT ON geo.ubicacion_excluida TO app_web;

-- ── 2. geo.refrescar_niveles sin las excluidas ──────────────────────────────────────
-- La de la 169, cuerpo incluido, con tres añadidos marcados «174»: la variable, las excluidas de
-- la cartografía y el DELETE antes de fundir. Misma firma: niveles-refrescar no cambia.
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
    v_excluidas bigint[];  -- 174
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

        -- 174: las unidades excluidas de esta cartografía, las que llevan un código de
        -- geo.ubicacion_excluida (en cualquier tramo) y las de su clase (171). Pocas.
        SELECT array_agg(DISTINCT q.id ORDER BY q.id) INTO v_excluidas
          FROM geo.ubicacion_excluida x
          JOIN geo.entidad_codigo k ON k.esquema = x.esquema AND k.codigo = x.codigo
         CROSS JOIN LATERAL geo.equivalentes(k.entidad_id) AS q(id)
         WHERE x.cartografia_id = v_c;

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

        -- 174: fuera las excluidas y lo que cuelga de ellas, antes de fundir: una unidad que
        -- además tiene una posición que no pasa por ninguna excluida se queda con esa.
        IF v_excluidas IS NOT NULL THEN
            DELETE FROM tmp_un_nuevo n
             WHERE n.entidad_id = ANY (v_excluidas) OR n.camino && v_excluidas;
        END IF;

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
    'todas las que declaran fuentes), por diferencia (169), sin las unidades excluidas de esa '
    'cartografía (geo.ubicacion_excluida) ni lo que cuelga de ellas (174). Devuelve filas, '
    'altas, bajas, niveles con recuento y posiciones dudosas descartadas (una entidad con dos '
    'padres a la vez). La llaman niveles-refrescar y quien cargue jerarquía (ver la cabecera '
    'de la 169).';

-- ── 3. Si cabe, aquí mismo ──────────────────────────────────────────────────────────
-- Con pocas aristas de cartografía (el baseline vacío, una BD de tests), las cartografías con
-- exclusiones se refrescan ya; en una BD con datos lo hace niveles-refrescar después (ver la
-- cabecera). El mismo umbral que la 169: contar hasta 100.001 aristas lee como mucho esas.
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
