-- Vuelve a la etiqueta_nivel de la 131 (sube por cualquier fuente al perder la propia).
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
          JOIN geo.entidad_jerarquia j ON j.hijo_id = s.actual AND j.tipo = 'contiene'
           AND (j.fuente_id = s.fuente_id
                OR NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j2
                                WHERE j2.hijo_id = s.actual AND j2.tipo = 'contiene' AND j2.fuente_id = s.fuente_id))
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

