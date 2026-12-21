-- Vuelve `geom_max` (vacia; al final de la tabla) y `hist.v_shape` con ella en su sitio.
DROP VIEW hist.v_shape;

ALTER TABLE hist.territory_shape ADD COLUMN geom_max geometry(MultiPolygon, 4326);
COMMENT ON COLUMN hist.territory_shape.geom_max IS
'Extension maxima compatible con las fuentes. NULL = igual que geom_core (sin duda). La banda de incertidumbre es ST_Difference(geom_max, geom_core) y es lo que el mapa dibuja tramado.';

CREATE VIEW hist.v_shape AS
SELECT sh.id, sh.territory_id, sh.geom_core, sh.geom_max, sh.geom_simple, sh.certainty,
       sh.boundary_kind, sh.start_earliest, sh.start_latest, sh.end_earliest,
       sh.end_latest, sh."precision", sh.certain, sh.possible, sh.src_ref,
       sh.assertion_id,
       a.evidence_kind, a.confidence, s.title AS fuente, s.license AS licencia
FROM hist.territory_shape sh
JOIN hist.assertion a ON a.id = sh.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;
