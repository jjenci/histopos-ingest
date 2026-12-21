-- Retira el metamodelo.
--
-- DESTRUCTIVO para los objetos NATIVOS: sus registros solo viven en
-- `meta.registro` y se van con el esquema. Los objetos mapeados no pierden nada
-- (sus datos están en sus tablas físicas); solo se pierde la descripción.
--
-- Las filas de `public.entities` creadas por el trigger de `meta.registro` se
-- quedan huérfanas a propósito: borrarlas rompería cualquier fila de
-- `public.relationships` que las apunte, y perder aristas del grafo es peor que
-- dejar entidades sin cuerpo. `entities` tiene soft delete para esto.

DROP TRIGGER IF EXISTS audit_relationships ON public.relationships;

UPDATE public.entities e
   SET deleted_at = now()
 WHERE deleted_at IS NULL
   AND EXISTS (SELECT 1 FROM meta.registro r WHERE r.entity_id = e.id);

DROP SCHEMA meta CASCADE;

-- El histórico de ejecuciones de `meta-sync` se va con el comando: `ops.job`
-- tiene FK contra `ops.comando`, así que borrar el catálogo sin borrar antes sus
-- jobs falla. No se puede conservar el histórico de un comando que deja de
-- existir sin dejar la FK colgando, y perder cuatro filas de bitácora de un
-- comando retirado es aceptable. El log cae por CASCADE.
DELETE FROM ops.job WHERE comando = 'meta-sync';
DELETE FROM ops.comando WHERE clave = 'meta-sync';
