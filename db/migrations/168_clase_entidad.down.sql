-- Deshace la 168: fuera el trigger, las restricciones, la columna, la correspondencia y el
-- vocabulario, con su GRANT. DROP COLUMN no reescribe la tabla (solo la marca en el
-- catálogo), pero toma ACCESS EXCLUSIVE sobre geo.entidad un instante.

DROP TRIGGER IF EXISTS trg_entidad_clase ON geo.entidad;
DROP FUNCTION IF EXISTS geo.entidad_rellenar_clase();
ALTER TABLE geo.entidad DROP CONSTRAINT IF EXISTS entidad_clase_no_nula;
ALTER TABLE geo.entidad DROP CONSTRAINT IF EXISTS entidad_clase_fkey;
ALTER TABLE geo.entidad DROP COLUMN IF EXISTS clase;
DROP FUNCTION IF EXISTS geo.clase_por_origen(text, text);
DROP TABLE IF EXISTS geo.clase_entidad;
