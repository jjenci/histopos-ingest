-- Deshace la 107. Se lleva por delante las filas de hist.relation (la tabla es suya), pero NO
-- las afirmaciones ni las polities-organizacion que hayan creado los cargadores: son hechos
-- validos por si mismos (una OTAN con su QID y su vigencia) y otras tablas pueden apuntarles.
-- La clave `military_alliance` solo se borra si ya nadie la usa, por el mismo motivo.

DELETE FROM ops.comando WHERE clave = 'hist-relaciones-load';

DROP VIEW IF EXISTS geo.v_entidad_relacion;
DROP FUNCTION IF EXISTS hist.principal_en(uuid, date);
DROP VIEW IF EXISTS hist.v_relation;
DROP TABLE IF EXISTS hist.relation;
DROP FUNCTION IF EXISTS hist.relation_valida();

UPDATE hist.vocab SET activo = true
 WHERE kind = 'tie_type' AND key IN ('vassal_of','protectorate_of','tributary_to','condominium_with');

DELETE FROM hist.vocab
 WHERE kind = 'polity_kind' AND key = 'military_alliance'
   AND NOT EXISTS (SELECT 1 FROM hist.polity WHERE polity_kind = 'military_alliance');

DELETE FROM hist.vocab WHERE kind = 'relation_type';

ALTER TABLE hist.vocab DROP COLUMN IF EXISTS simetrica;
