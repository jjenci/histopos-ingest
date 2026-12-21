-- Revierte 026: elimina sección como nivel geográfico y deshace el reordenado.

-- 4. Quitar FK mesa → sección.
DROP INDEX IF EXISTS geo.ix_mesa_seccion;
ALTER TABLE geo.mesa_electoral DROP COLUMN IF EXISTS seccion_id;

-- 3. Tabla de secciones (sus entities quedan huérfanas → se limpian abajo).
DROP TABLE IF EXISTS geo.seccion_censal;
DELETE FROM entities WHERE entity_type = 'seccion';

-- 2. Restaurar catálogo de niveles.
UPDATE geo.nivel SET tiene_geom = true WHERE key = 'mesa';
DELETE FROM geo.nivel WHERE key = 'seccion';
UPDATE geo.nivel SET depth = 3 WHERE key = 'barrio';

-- 1. Quitar columna.
ALTER TABLE geo.nivel DROP COLUMN IF EXISTS tiene_geom;
