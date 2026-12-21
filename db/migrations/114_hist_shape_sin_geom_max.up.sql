-- Fuera `hist.territory_shape.geom_max` (114).
--
-- POR QUE. La 051 la creo para la "extension maxima compatible con las fuentes"
-- (la banda de incertidumbre que el mapa dibujaria tramada), pero nada la escribe
-- ni la lee: es NULL en las 3.745 formas, ni la ingesta ni la app la nombran, y
-- ninguna funcion ni vista materializada depende de ella. Solo la arrastraba
-- `hist.v_shape` por su `sh.*`.
--
-- QUE HACE. Rehace `hist.v_shape` con la lista de columnas que tiene hoy menos
-- `geom_max` (explicita: la vista se expandio al crearse en la 051 y no lleva
-- `start_event_id`/`end_event_id`, que llegaron despues; se deja igual) y borra
-- la columna.

DROP VIEW hist.v_shape;

ALTER TABLE hist.territory_shape DROP COLUMN geom_max;

CREATE VIEW hist.v_shape AS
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
