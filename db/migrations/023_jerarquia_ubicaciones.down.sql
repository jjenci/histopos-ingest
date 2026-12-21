-- Revierte la jerarquía de ubicaciones (mig. 023).

-- 1. Aristas que tocan entidades de los niveles nuevos (ccaa→nación, etc.).
DELETE FROM relationships
 WHERE to_entity_id   IN (SELECT id FROM entities WHERE entity_type IN ('nacion','supranacional','barrio','mesa'))
    OR from_entity_id IN (SELECT id FROM entities WHERE entity_type IN ('nacion','supranacional','barrio','mesa'));

-- 2. Tablas geo nuevas (liberan el FK entity_id). Orden inverso por dependencias.
DROP TABLE IF EXISTS geo.mesa_electoral;
DROP TABLE IF EXISTS geo.barrio;
DROP TABLE IF EXISTS geo.supranacional;
DROP TABLE IF EXISTS geo.nacion;

-- 3. Entidades huérfanas de los niveles nuevos.
DELETE FROM entities WHERE entity_type IN ('nacion','supranacional','barrio','mesa');

-- 4. Catálogo: filas y columna `activo`.
DELETE FROM geo.nivel WHERE key IN ('supranacional','nacion','barrio','mesa');
ALTER TABLE geo.nivel DROP COLUMN IF EXISTS activo;
