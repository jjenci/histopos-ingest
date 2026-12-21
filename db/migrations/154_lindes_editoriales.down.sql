-- Retira las lindes editoriales (154) y deja hist.v_shape como en la 114.
--
-- Las lindes editoriales se BORRAN (con su espejo en geo.entidad_frontera y su
-- afirmacion): con la vista de la 114 se pintarian a la vez que las de OHM que tapan.
-- El catalogo (catalogs/hist_lindes_editoriales.csv) sigue en el repo: volver a subir
-- la migracion y relanzar hist-lindes-load las repone igual.
-- Sin DROP ... CASCADE a proposito: si algo dependiera de lo que se retira, este down
-- debe fallar en vez de llevarselo por delante.

-- ops.job.comando tiene FK contra ops.comando: los jobs se van antes que el comando.
DELETE FROM ops.job WHERE comando = 'hist-lindes-load';
DELETE FROM ops.comando WHERE clave = 'hist-lindes-load';

DROP FUNCTION hist.huecos_ohm();

DELETE FROM geo.entidad_frontera f
 USING hist.territory_shape s
 WHERE f.origen_modelo = 'hist.territory_shape' AND f.origen_id = s.id::text
   AND s.src_ref LIKE 'editorial:%';
DROP TABLE hist.linde_editorial;
DELETE FROM hist.territory_shape WHERE src_ref LIKE 'editorial:%';
-- Sus afirmaciones (interpretation_assertion cae por ON DELETE CASCADE), si ya no las usa nadie.
DELETE FROM hist.assertion a
 WHERE a.source_id IS NULL AND a.locator = 'catalogs/hist_lindes_editoriales.csv'
   AND NOT EXISTS (SELECT 1 FROM hist.territory_shape s WHERE s.assertion_id = a.id);

DROP INDEX hist.ix_shape_editorial;

CREATE OR REPLACE VIEW hist.v_shape AS
SELECT sh.id, sh.territory_id, sh.geom_core, sh.geom_simple, sh.certainty,
       sh.boundary_kind, sh.start_earliest, sh.start_latest, sh.end_earliest,
       sh.end_latest, sh."precision", sh.certain, sh.possible, sh.src_ref,
       sh.assertion_id,
       a.evidence_kind, a.confidence, s.title AS fuente, s.license AS licencia
FROM hist.territory_shape sh
JOIN hist.assertion a ON a.id = sh.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;
COMMENT ON VIEW hist.v_shape IS NULL;

ALTER TABLE hist.ohm_relacion_informe
    DROP COLUMN start_earliest,
    DROP COLUMN end_latest,
    DROP COLUMN extension,
    DROP COLUMN extremos_abiertos,
    DROP COLUMN fixme;
