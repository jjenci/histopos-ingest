-- Deshace la 131: funcion de sincronizacion, codigos world_admin_area, esquemas adm*,
-- etiqueta_nivel de la 083 y la columna level_name. Las entidades/aristas/fronteras
-- creadas por sincronizaciones posteriores NO se borran (son datos, no esquema).
DROP FUNCTION IF EXISTS geo.sincronizar_admin_area(text, text, int);
DELETE FROM geo.entidad_codigo WHERE esquema = 'world_admin_area';
DELETE FROM indicadores.nivel_esquema WHERE esquema = 'world_admin_area';

CREATE OR REPLACE FUNCTION geo.etiqueta_nivel(p_entidad bigint, p_fuente text DEFAULT NULL)
RETURNS TABLE (fuente_id text, profundidad integer, ambito_id bigint, label_sing text, label_plur text)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE sube AS (
        SELECT j.fuente_id, j.padre_id AS actual, 1 AS prof, ARRAY[j.hijo_id, j.padre_id] AS camino
          FROM geo.entidad_jerarquia j
         WHERE j.hijo_id = p_entidad AND j.tipo = 'contiene'
           AND (p_fuente IS NULL OR j.fuente_id = p_fuente)
        UNION ALL
        SELECT s.fuente_id, j.padre_id, s.prof + 1, s.camino || j.padre_id
          FROM sube s
          JOIN geo.entidad_jerarquia j ON j.hijo_id = s.actual AND j.tipo = 'contiene' AND j.fuente_id = s.fuente_id
         WHERE NOT (j.padre_id = ANY (s.camino)) AND s.prof < 16
    )
    SELECT DISTINCT ON (x.fuente_id) x.fuente_id, x.prof, x.actual, x.label_sing, x.label_plur
      FROM (SELECT s.fuente_id, s.prof, s.actual, nl.label_sing, nl.label_plur,
                   (nl.ambito_id IS NOT NULL) AS etiquetado,
                   (nl.fuente_id = s.fuente_id) AS de_la_fuente
              FROM sube s
              LEFT JOIN geo.nivel_local nl
                ON nl.ambito_id = s.actual AND nl.profundidad_rel = s.prof
               AND nl.fuente_id IN (s.fuente_id, '')) x
     ORDER BY x.fuente_id, x.etiquetado DESC,
              CASE WHEN x.etiquetado THEN x.prof END ASC, x.de_la_fuente DESC, x.prof DESC
$$;

ALTER TABLE world.admin_area DROP CONSTRAINT IF EXISTS ck_admin_area_level;
ALTER TABLE world.admin_area ADD CONSTRAINT ck_admin_area_level CHECK (level BETWEEN 0 AND 5);
ALTER TABLE world.dataset_unit DROP COLUMN IF EXISTS level_name;
