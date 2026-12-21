DROP TABLE IF EXISTS analysis.escenario_version;
DROP TRIGGER IF EXISTS trg_escenario_entity ON analysis.escenario;
DROP TABLE IF EXISTS analysis.escenario;
-- Las filas de `entities` con entity_type='escenario' quedan huérfanas a
-- propósito (mismo criterio que el resto de downs: el grafo no se poda).
