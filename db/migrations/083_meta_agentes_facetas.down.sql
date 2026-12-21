-- Revierte la 083: facetas, los dos objetos nuevos del metamodelo (con sus campos,
-- en cascada) y la funcion de etiquetas. `raw_source` e `indicador` se quedan: ya
-- existian.
DROP FUNCTION IF EXISTS geo.etiqueta_nivel(bigint, text);
DELETE FROM geo.nivel_local WHERE fuente_id <> '';
ALTER TABLE geo.nivel_local DROP CONSTRAINT IF EXISTS nivel_local_pkey;
ALTER TABLE geo.nivel_local DROP COLUMN IF EXISTS fuente_id;
ALTER TABLE geo.nivel_local ADD PRIMARY KEY (ambito_id, profundidad_rel);
DROP TABLE IF EXISTS meta.faceta;
DELETE FROM meta.campo  WHERE objeto_id IN (SELECT id FROM meta.objeto WHERE clave IN ('entidad', 'dataset'));
DELETE FROM meta.objeto WHERE clave IN ('entidad', 'dataset');
DROP INDEX IF EXISTS geo.ix_entidad_nombre_plegado_trgm;
DROP FUNCTION IF EXISTS geo.plegar(text);
