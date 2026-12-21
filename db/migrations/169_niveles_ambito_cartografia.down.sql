-- Deshace la 169: geo.etiqueta_nivel vuelve a la de la 167 (etiqueta por fuente), se van las
-- lecturas, el relleno, las vistas y geo.ubicacion_nivel, y geo.nivel_local vuelve a ser por
-- (ámbito, fuente, profundidad).
--
-- geo.nivel_local: fuera las filas sin etiqueta (las de recuento que pone refrescar_niveles;
-- antes no existían) y, si dos cartografías dejan la misma (ámbito, fuente, profundidad), queda
-- la de la cartografía de defecto del ámbito. Las filas que la 169 fundió (las de gbOpen a
-- profundidad 1-2, copia de las de CGAZ, y la de España del IGN, igual que la genérica) se
-- vuelven a derivar como lo hicieron la 083 y la 144, sin pisar ninguna. Lo que haya cargado
-- niveles-load después de la 169 queda como etiqueta de la fuente que aporta esa profundidad
-- (genérica, '', solo en la cartografía de defecto de su ámbito, como las de España).

-- La de la 167, tal cual.
CREATE OR REPLACE FUNCTION geo.etiqueta_nivel(p_entidad bigint, p_fuente text DEFAULT NULL)
RETURNS TABLE (fuente_id text, profundidad integer, ambito_id bigint, label_sing text, label_plur text)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE sube AS (
        SELECT j.fuente_id, j.padre_id AS actual, 1 AS prof, ARRAY[j.hijo_id, j.padre_id] AS camino,
               geo.fuentes_de_reserva(j.fuente_id) AS reserva
          FROM geo.entidad_jerarquia j
         WHERE j.hijo_id = p_entidad AND j.tipo = 'contiene'
           AND (p_fuente IS NULL OR j.fuente_id = p_fuente)
        UNION ALL
        SELECT s.fuente_id, j.padre_id, s.prof + 1, s.camino || j.padre_id, s.reserva
          FROM sube s
          JOIN geo.entidad_jerarquia j ON j.hijo_id = s.actual AND j.tipo = 'contiene'
           AND (j.fuente_id = s.fuente_id
                OR (NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j2
                                 WHERE j2.hijo_id = s.actual AND j2.tipo = 'contiene' AND j2.fuente_id = s.fuente_id)
                    AND (j.fuente_id = ANY (s.reserva)
                         OR NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j3
                                         WHERE j3.hijo_id = s.actual AND j3.tipo = 'contiene'
                                           AND j3.fuente_id = ANY (s.reserva)))))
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

DROP VIEW IF EXISTS geo.v_cartografia_cobertura;
DROP FUNCTION IF EXISTS geo.hijas_de(bigint, text, integer, date);
DROP FUNCTION IF EXISTS geo.niveles_de(bigint, text, date);
DROP FUNCTION IF EXISTS geo.refrescar_niveles(text);
DROP FUNCTION IF EXISTS geo.ubicacion_de(text, date);
DROP FUNCTION IF EXISTS geo.profundidad_de(bigint, text, date);
DROP FUNCTION IF EXISTS geo.cartografia_de(bigint, text);
DROP VIEW IF EXISTS geo.v_profundidad_fuente;
DROP TABLE IF EXISTS geo.ubicacion_nivel;

-- geo.nivel_local, de vuelta a (ámbito, fuente, profundidad).
DROP TRIGGER IF EXISTS trg_nivel_local_por_fuente ON geo.nivel_local;
DROP FUNCTION IF EXISTS geo.nivel_local_por_fuente();
DELETE FROM geo.nivel_local WHERE label_sing IS NULL;
-- Las del catálogo ('') que no son de la cartografía de defecto de su ámbito (niveles-load:
-- Francia, EE. UU., el mundo) pasan a la fuente que aporta esa profundidad en su cartografía
-- (o a la primera de ella): '' antes de la 169 quería decir «cualquier fuente», y una etiqueta
-- de CGAZ no debe valerle a una cadena de OHM o de asentamientos.
UPDATE geo.nivel_local n
   SET fuente_id = coalesce(
         (SELECT cf.fuente_id FROM geo.cartografia_fuente cf
           WHERE cf.cartografia_id = n.cartografia_id
             AND n.profundidad_rel BETWEEN cf.profundidad_desde AND cf.profundidad_hasta
           ORDER BY cf.fuente_id LIMIT 1),
         (SELECT cf.fuente_id FROM geo.cartografia_fuente cf
           WHERE cf.cartografia_id = n.cartografia_id
           ORDER BY cf.profundidad_desde, cf.fuente_id LIMIT 1),
         '')
 WHERE n.fuente_id = ''
   AND n.cartografia_id IS DISTINCT FROM (SELECT a.cartografia_id FROM geo.ambito_cartografia a
                                           WHERE a.ambito_id = n.ambito_id AND a.defecto);
DELETE FROM geo.nivel_local n
 USING (SELECT x.ctid AS fila,
               row_number() OVER (
                   PARTITION BY x.ambito_id, x.fuente_id, x.profundidad_rel
                   ORDER BY (x.cartografia_id = (SELECT a.cartografia_id FROM geo.ambito_cartografia a
                                                  WHERE a.ambito_id = x.ambito_id AND a.defecto))
                            DESC NULLS LAST,
                            c.orden, c.id) AS orden
          FROM geo.nivel_local x JOIN geo.cartografia c ON c.id = x.cartografia_id) d
 WHERE n.ctid = d.fila AND d.orden > 1;
ALTER TABLE geo.nivel_local
    DROP CONSTRAINT IF EXISTS nivel_local_etiqueta_completa,
    DROP CONSTRAINT nivel_local_pkey,
    DROP COLUMN cartografia_id,
    DROP COLUMN n_unidades,
    DROP COLUMN con_frontera,
    DROP COLUMN area_km2,
    DROP COLUMN zoom_min,
    DROP COLUMN nivel_dato,
    ALTER COLUMN label_sing SET NOT NULL,
    ALTER COLUMN label_plur SET NOT NULL,
    ADD PRIMARY KEY (ambito_id, fuente_id, profundidad_rel);
DROP FUNCTION IF EXISTS geo.cartografia_de_fuente(text, bigint);

COMMENT ON TABLE geo.nivel_local IS
    'El nombre de un nivel es local a un ambito: (Espana, 1) = Comunidad autonoma, (Francia, 1) = Region. Sin fila se usa el generico "Division de nivel N".';
COMMENT ON COLUMN geo.nivel_local.profundidad_rel IS NULL;
COMMENT ON COLUMN geo.nivel_local.fuente_id IS NULL;

-- Las filas que la 169 fundió, derivadas otra vez como en la 083 (profundidad 1 de las
-- cartografías que cuelgan de la raíz de geo.*, y regiones M49) y en la 144 (level_name de
-- world.dataset_unit por país, fuente y nivel). Sin pisar ninguna.
INSERT INTO geo.nivel_local (ambito_id, fuente_id, profundidad_rel, label_sing, label_plur)
SELECT DISTINCT ON (x.ambito_id, x.fuente_id)
       x.ambito_id, x.fuente_id, 1, x.label_sing, x.label_plur
  FROM (SELECT j.padre_id AS ambito_id, j.fuente_id, n.label_sing, n.label_plur, count(*) AS n
          FROM geo.nacion r
          JOIN geo.entidad re ON re.entity_id = r.entity_id
          JOIN geo.entidad_jerarquia j ON j.padre_id = re.id AND j.tipo = 'contiene'
          JOIN geo.entidad h ON h.id = j.hijo_id
          JOIN meta.objeto o ON o.clase = 'mapeado'
                            AND o.esquema_fisico || '.' || o.tabla_fisica = h.origen_modelo
          JOIN geo.nivel n ON n.key = o.nivel_key
         WHERE r.deleted_at IS NULL
         GROUP BY j.padre_id, j.fuente_id, n.label_sing, n.label_plur) x
 ORDER BY x.ambito_id, x.fuente_id, x.n DESC
ON CONFLICT DO NOTHING;

INSERT INTO geo.nivel_local (ambito_id, fuente_id, profundidad_rel, label_sing, label_plur)
SELECT r.id, 'un_m49', v.prof, n.label_sing, n.label_plur
  FROM geo.entidad r
  CROSS JOIN (VALUES (1, 'subregion'), (2, 'nacion')) AS v(prof, clave)
  JOIN geo.nivel n ON n.key = v.clave
 WHERE r.origen_modelo = 'world.region'
ON CONFLICT DO NOTHING;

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
ON CONFLICT DO NOTHING;
