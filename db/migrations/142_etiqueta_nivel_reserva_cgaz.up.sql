-- etiqueta_nivel sube por CGAZ cuando la propia fuente no tiene arista (142).
--
-- POR QUE. La 131 hizo que `geo.etiqueta_nivel` cambiara de fuente al subir cuando la
-- de la cadena no tiene arista (gbOpen ADM3 -> CGAZ ADM2 -> CGAZ ADM1 -> pais), pero
-- aceptaba CUALQUIER otra fuente. En Espana las provincias son una misma entidad para
-- CGAZ, IGN y Natural Earth, y NE las cuelga directamente del pais: desde un municipio
-- de gbOpen el camino municipio -> provincia -> Espana (via NE) llegaba a la raiz en dos
-- saltos, y como gana el camino etiquetado mas corto, los 8.125 municipios casados se
-- etiquetaban «Province» a profundidad 2 en vez de «MUNICIPIOS» a 3.
-- `scripts/verify_modelo_entidad.sql` lo marcaba («divisiones con level_name en su
-- unidad y sin etiqueta propia»).
--
-- ARREGLO. Al perder la arista propia se sube por CGAZ, que es la reserva que declara
-- la 131 (y la que usa `sincronizar_admin_area` para las etiquetas); solo si tampoco
-- hay arista de CGAZ se acepta cualquier otra. Mientras la propia fuente tenga arista
-- nada cambia.
--
-- OJO al copiarla: es la funcion de la 131 con solo la condicion de la subida tocada.
-- Se aplico a mano el 2026-10-18 (con la BD en 136); CREATE OR REPLACE es idempotente.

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
                OR (NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j2
                                 WHERE j2.hijo_id = s.actual AND j2.tipo = 'contiene' AND j2.fuente_id = s.fuente_id)
                    AND (j.fuente_id = 'geoboundaries_cgaz'
                         OR NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j3
                                         WHERE j3.hijo_id = s.actual AND j3.tipo = 'contiene'
                                           AND j3.fuente_id = 'geoboundaries_cgaz'))))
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

