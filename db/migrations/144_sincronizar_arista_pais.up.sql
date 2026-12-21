-- sincronizar_admin_area quita tambien la arista provisional al pais en entidades casadas (144).
--
-- POR QUE. Una division sin padre cuelga del pais. Cuando worldgeo le encuentra padre
-- (reserva por cercania, 2026-10-18) y se resincroniza, la funcion de la 131 anade la
-- arista al padre nuevo y borra la vieja, pero SOLO si la entidad nacio de admin_area.
-- Los municipios espanoles de gbOpen estan casados con geo.municipio, asi que A Illa de
-- Arousa y Formentera se quedaron con dos padres de la misma fuente: su provincia y
-- Espana. La guarda de la 131 es correcta para las aristas de otras cartografias de una
-- entidad casada; la arista al pais, de la propia fuente, no es de esas.
--
-- ARREGLO. Se borra tambien cuando el padre viejo es una entidad de world.country, y nunca
-- cuando el padre nuevo es la propia entidad. Es la funcion de la 131 con solo ese DELETE
-- tocado. Al final se resincroniza la unica tanda afectada hoy.

CREATE OR REPLACE FUNCTION geo.sincronizar_admin_area(
    p_fuente text DEFAULT NULL,
    p_iso3   text DEFAULT NULL,   -- NULL = todos; '' = solo las divisiones SIN pais
    p_nivel  int  DEFAULT NULL
)
RETURNS TABLE (
    divisiones bigint, entidades_nuevas bigint, casadas_geo bigint,
    codigos bigint, aristas bigint, fronteras bigint, etiquetas bigint
)
LANGUAGE plpgsql AS $$
DECLARE
    v_div bigint; v_nuevas bigint; v_geo bigint; v_cod bigint;
    v_ari bigint; v_fro bigint; v_eti bigint; n bigint;
BEGIN
    -- Ambito de esta pasada.
    DROP TABLE IF EXISTS tmp_sync_aa;
    CREATE TEMP TABLE tmp_sync_aa AS
    SELECT a.id AS aa_id, a.source_id, a.source_code, a.level, a.country_id, a.parent_id,
           COALESCE(NULLIF(a.name, ''), a.source_code) AS nombre, a.iso_3166_2, c.iso_a3, c.iso_a2
      FROM world.admin_area a
      LEFT JOIN world.country c ON c.id = a.country_id
     WHERE (p_fuente IS NULL OR a.source_id = p_fuente)
       AND (p_iso3 IS NULL OR (p_iso3 = '' AND a.country_id IS NULL) OR c.iso_a3 = p_iso3)
       AND (p_nivel IS NULL OR a.level = p_nivel);
    CREATE INDEX ON tmp_sync_aa (aa_id);
    SELECT count(*) INTO v_div FROM tmp_sync_aa;

    -- 1. Lo que ya tiene entidad, por su codigo primario (no por origen_modelo: las
    --    divisiones espanolas casadas conservan su origen geo.*).
    DROP TABLE IF EXISTS tmp_sync_ent;
    CREATE TEMP TABLE tmp_sync_ent AS
    SELECT s.aa_id, k.entidad_id, false AS nueva
      FROM tmp_sync_aa s
      JOIN geo.entidad_codigo k ON k.esquema = s.source_id AND k.codigo = s.source_code;

    -- 2. Pais con modelo geo.* propio (Espana): las divisiones que aun no tienen
    --    entidad se casan por geometria, como en la 081 (IoU sobre formas simplificadas;
    --    empates por el modelo mayoritario de esa fuente y nivel). Niveles 1-2 contra
    --    CCAA + provincias; nivel 3 contra municipios (gbOpen ESP ADM3 son 8.205
    --    municipios frente a los 8.132 del IGN: los que no casen quedan como entidades
    --    propias). Mas abajo no hay modelo geo.* con el que casar.
    DROP TABLE IF EXISTS tmp_sync_geo;
    CREATE TEMP TABLE tmp_sync_geo AS
    SELECT e.id AS entidad_id, e.origen_modelo, g.tramo,
           ST_MakeValid(ST_SimplifyPreserveTopology(g.geom, CASE g.tramo WHEN 3 THEN 0.001 ELSE 0.005 END)) AS geom
      FROM (SELECT entity_id, geom, 1 AS tramo FROM geo.comunidad_autonoma WHERE deleted_at IS NULL AND geom IS NOT NULL
            UNION ALL
            SELECT entity_id, geom, 1 FROM geo.provincia WHERE deleted_at IS NULL AND geom IS NOT NULL
            UNION ALL
            SELECT entity_id, geom, 3 FROM geo.municipio WHERE deleted_at IS NULL AND geom IS NOT NULL) g
      JOIN geo.entidad e ON e.entity_id = g.entity_id
     WHERE EXISTS (SELECT 1 FROM tmp_sync_aa s JOIN geo.nacion nn ON nn.codigo_iso::text = s.iso_a2::text
                    WHERE CASE WHEN g.tramo = 3 THEN s.level = 3 ELSE s.level <= 2 END
                      AND NOT EXISTS (SELECT 1 FROM tmp_sync_ent t WHERE t.aa_id = s.aa_id));
    CREATE INDEX ON tmp_sync_geo USING gist (geom);

    DROP TABLE IF EXISTS tmp_sync_cand;
    CREATE TEMP TABLE tmp_sync_cand AS
    SELECT s.aa_id, s.source_id, s.level, g.entidad_id, g.origen_modelo,
           x.inter / NULLIF(ST_Area(g.geom) + ST_Area(sa.geom) - x.inter, 0) AS iou
      FROM tmp_sync_aa s
      JOIN geo.nacion nn ON nn.codigo_iso::text = s.iso_a2::text AND nn.deleted_at IS NULL
      JOIN world.admin_area a ON a.id = s.aa_id
      CROSS JOIN LATERAL (SELECT ST_MakeValid(COALESCE(a.geom_simplificada,
                                 ST_SimplifyPreserveTopology(a.geom, 0.005))) AS geom) sa
      JOIN tmp_sync_geo g ON g.geom && sa.geom
                         AND g.tramo = CASE WHEN s.level = 3 THEN 3 ELSE 1 END
      CROSS JOIN LATERAL (SELECT ST_Area(ST_Intersection(g.geom, sa.geom)) AS inter) x
     WHERE s.level <= 3
       AND NOT EXISTS (SELECT 1 FROM tmp_sync_ent t WHERE t.aa_id = s.aa_id)
       AND x.inter > 0.5 * LEAST(ST_Area(g.geom), ST_Area(sa.geom))
       -- Una division nunca es la misma entidad que su padre: la provincia de Ceuta
       -- (ADM2) dibuja lo mismo que la ciudad autonoma (ADM1), pero es otra fila.
       AND g.entidad_id IS DISTINCT FROM (
           SELECT k.entidad_id FROM world.admin_area p
             JOIN geo.entidad_codigo k ON k.esquema = p.source_id AND k.codigo = p.source_code
            WHERE p.id = s.parent_id LIMIT 1);

    INSERT INTO tmp_sync_ent (aa_id, entidad_id, nueva)
    SELECT DISTINCT ON (c.aa_id) c.aa_id, c.entidad_id, false
      FROM (SELECT c.*, max(iou) OVER (PARTITION BY aa_id) AS iou_max FROM tmp_sync_cand c) c
      LEFT JOIN (SELECT source_id, level, origen_modelo
                   FROM (SELECT source_id, level, origen_modelo,
                                row_number() OVER (PARTITION BY source_id, level ORDER BY count(*) DESC) AS rn
                           FROM (SELECT c.*, row_number() OVER (PARTITION BY aa_id ORDER BY iou DESC) AS rn,
                                        lead(iou) OVER (PARTITION BY aa_id ORDER BY iou DESC) AS iou2
                                   FROM tmp_sync_cand c) c
                          WHERE c.rn = 1 AND (c.iou2 IS NULL OR c.iou - c.iou2 > 0.05)
                          GROUP BY source_id, level, origen_modelo) m
                  WHERE rn = 1) m ON m.source_id = c.source_id AND m.level = c.level
     ORDER BY c.aa_id, (c.iou >= c.iou_max - 0.05) DESC, (c.origen_modelo = m.origen_modelo) DESC, c.iou DESC;
    SELECT count(*) INTO v_geo FROM tmp_sync_ent WHERE NOT nueva
       AND aa_id IN (SELECT aa_id FROM tmp_sync_cand);

    -- 3. Entidad nueva para el resto; nombre al dia para las que ya eran de admin_area.
    INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
    SELECT gen_random_uuid(), 'territorio', s.nombre, 'world.admin_area', s.aa_id::text
      FROM tmp_sync_aa s
     WHERE NOT EXISTS (SELECT 1 FROM tmp_sync_ent t WHERE t.aa_id = s.aa_id)
    ON CONFLICT (origen_modelo, codigo_legacy) DO UPDATE SET nombre = EXCLUDED.nombre, actualizado_en = now();
    GET DIAGNOSTICS v_nuevas = ROW_COUNT;

    INSERT INTO tmp_sync_ent (aa_id, entidad_id, nueva)
    SELECT s.aa_id, e.id, true
      FROM tmp_sync_aa s
      JOIN geo.entidad e ON e.origen_modelo = 'world.admin_area' AND e.codigo_legacy = s.aa_id::text
     WHERE NOT EXISTS (SELECT 1 FROM tmp_sync_ent t WHERE t.aa_id = s.aa_id);
    CREATE INDEX ON tmp_sync_ent (aa_id);

    UPDATE geo.entidad e SET nombre = s.nombre, actualizado_en = now()
      FROM tmp_sync_ent t JOIN tmp_sync_aa s ON s.aa_id = t.aa_id
     WHERE e.id = t.entidad_id AND e.origen_modelo = 'world.admin_area' AND e.nombre IS DISTINCT FROM s.nombre;

    -- 4. Codigos: el de la fuente (primario), el id de admin_area (para el mapa) y el
    --    ISO 3166-2 solo si nadie lo tiene ya (la exclusion GiST lo impone).
    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
    SELECT t.entidad_id, s.source_id, s.source_code, true
      FROM tmp_sync_aa s JOIN tmp_sync_ent t ON t.aa_id = s.aa_id
    UNION ALL
    SELECT t.entidad_id, 'world_admin_area', s.aa_id::text, false
      FROM tmp_sync_aa s JOIN tmp_sync_ent t ON t.aa_id = s.aa_id
    UNION ALL
    SELECT t.entidad_id, 'iso_3166_2', s.iso_3166_2, false
      FROM tmp_sync_aa s JOIN tmp_sync_ent t ON t.aa_id = s.aa_id
     WHERE s.iso_3166_2 IS NOT NULL AND btrim(s.iso_3166_2) <> ''
       AND s.iso_3166_2 IN (SELECT iso_3166_2 FROM world.admin_area GROUP BY 1 HAVING count(*) = 1)
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_codigo k WHERE k.esquema = 'iso_3166_2' AND k.codigo = s.iso_3166_2)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_cod = ROW_COUNT;

    -- 5. Jerarquia: el padre es la entidad de parent_id; sin parent_id, la del pais;
    --    sin ninguno, SIN arista. Si la fuente cambio el padre, la arista vieja cae.
    DROP TABLE IF EXISTS tmp_sync_padre;
    CREATE TEMP TABLE tmp_sync_padre AS
    SELECT t.entidad_id AS hijo_id, s.source_id,
           COALESCE(
               (SELECT k.entidad_id FROM world.admin_area p
                  JOIN geo.entidad_codigo k ON k.esquema = p.source_id AND k.codigo = p.source_code
                 WHERE p.id = s.parent_id LIMIT 1),
               (SELECT ce.id FROM geo.entidad ce
                 WHERE ce.origen_modelo = 'world.country' AND ce.codigo_legacy = s.country_id::text)
           ) AS padre_id
      FROM tmp_sync_aa s JOIN tmp_sync_ent t ON t.aa_id = s.aa_id;

    --    Solo para entidades nacidas de admin_area: una casada con geo.* (CCAA,
    --    provincia) tiene aristas propias de otras cartografias que no son de esta fila.
    --    EXCEPCION (144): la arista hacia el PAIS si que se borra tambien en una casada.
    --    Es la provisional de una division sin padre; cuando worldgeo le encuentra uno
    --    (A Illa de Arousa, Formentera) se quedaba colgando a la vez de su provincia y de
    --    Espana.
    DELETE FROM geo.entidad_jerarquia j
     USING tmp_sync_padre p, geo.entidad h, geo.entidad viejo
     WHERE j.hijo_id = p.hijo_id AND j.tipo = 'contiene' AND j.fuente_id = p.source_id
       AND h.id = p.hijo_id AND viejo.id = j.padre_id
       AND (h.origen_modelo = 'world.admin_area' OR viejo.origen_modelo = 'world.country')
       AND p.padre_id IS NOT NULL AND p.padre_id <> p.hijo_id
       AND j.padre_id <> p.padre_id AND upper_inf(j.vigencia);

    INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
    SELECT p.padre_id, p.hijo_id, 'contiene', p.source_id
      FROM tmp_sync_padre p
     WHERE p.padre_id IS NOT NULL AND p.padre_id <> p.hijo_id
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_ari = ROW_COUNT;

    -- 6. Frontera por fuente: alta o puesta al dia si la forma cambio (el trigger de la
    --    113 recalcula n_puntos y area_km2).
    INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, geom_simple, origen_modelo, origen_id)
    SELECT t.entidad_id, a.source_id, a.geom, a.geom_simplificada, 'world.admin_area', a.id::text
      FROM tmp_sync_ent t JOIN world.admin_area a ON a.id = t.aa_id
     WHERE a.geom IS NOT NULL
    ON CONFLICT (origen_modelo, origen_id) DO UPDATE
       SET entidad_id = EXCLUDED.entidad_id, fuente_id = EXCLUDED.fuente_id,
           geom = EXCLUDED.geom, geom_simple = EXCLUDED.geom_simple
     WHERE geo.entidad_frontera.entidad_id <> EXCLUDED.entidad_id
        OR geo.entidad_frontera.geom::bytea <> EXCLUDED.geom::bytea
        OR geo.entidad_frontera.geom_simple::bytea IS DISTINCT FROM EXCLUDED.geom_simple::bytea;
    GET DIAGNOSTICS v_fro = ROW_COUNT;

    -- 7. Nodos nuevos del grafo (la FK es diferida).
    INSERT INTO public.entities (id, entity_type)
    SELECT e.entity_id, e.tipo
      FROM tmp_sync_ent t JOIN geo.entidad e ON e.id = t.entidad_id
     WHERE t.nueva AND NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);

    -- 8. Etiqueta local del nivel bajo cada pais, por fuente, desde level_name de la
    --    unidad. CGAZ no trae nombres (es un fichero mundial), pero CGAZ *es* gbOpen
    --    clipado: hereda los de la unidad gbOpen del mismo pais y nivel. Una etiqueta
    --    ya existente (la curada de Espana, p. ej.) no se pisa.
    INSERT INTO geo.nivel_local (ambito_id, fuente_id, profundidad_rel, label_sing, label_plur)
    SELECT DISTINCT ce.id, x.fuente_id, u.level, u.level_name, u.level_name
      FROM world.dataset_unit u
      JOIN world.country c ON c.iso_a3 = u.iso3
      JOIN geo.entidad ce ON ce.origen_modelo = 'world.country' AND ce.codigo_legacy = c.id::text
      CROSS JOIN LATERAL (
          SELECT u.source_id AS fuente_id
          UNION ALL
          SELECT g.source_id FROM world.dataset_unit g
           WHERE g.iso3 IS NULL AND g.level = u.level AND u.source_id = 'geoboundaries_gbopen'
             AND g.source_id = 'geoboundaries_cgaz') x
     WHERE u.level_name IS NOT NULL AND u.level BETWEEN 1 AND 5
       AND (p_fuente IS NULL OR x.fuente_id = p_fuente)
       AND (p_iso3 IS NULL OR p_iso3 = '' OR u.iso3 = p_iso3)
       AND (p_nivel IS NULL OR u.level = p_nivel)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_eti = ROW_COUNT;

    DROP TABLE tmp_sync_aa, tmp_sync_ent, tmp_sync_geo, tmp_sync_cand, tmp_sync_padre;

    divisiones := v_div; entidades_nuevas := v_nuevas; casadas_geo := v_geo;
    codigos := v_cod; aristas := v_ari; fronteras := v_fro; etiquetas := v_eti;
    RETURN NEXT;
END $$;

-- La unica tanda con la arista doble el 2026-10-19.
SELECT * FROM geo.sincronizar_admin_area('geoboundaries_gbopen', 'ESP', 3);
