-- Deshace la 151. DESTRUCTIVO, como la bajada de la 117: se lleva las afiliaciones, posiciones
-- e ideologias cargadas y los propios partidos (sus nombres y codigos en hist.entity_name /
-- hist.entity_code y su fila de public.entities). Las personas y sus afirmaciones se quedan:
-- son de la 053.

DROP VIEW IF EXISTS hist.v_party_position;
DROP VIEW IF EXISTS hist.v_affiliation;
DROP TABLE IF EXISTS hist.party_ideology;
DROP TABLE IF EXISTS hist.party_position;
DROP TABLE IF EXISTS hist.affiliation;

DELETE FROM hist.entity_name WHERE entity_id IN (SELECT entity_id FROM hist.party);
DELETE FROM hist.entity_code WHERE entity_id IN (SELECT entity_id FROM hist.party);
CREATE TEMP TABLE tmp_151_partidos ON COMMIT DROP AS SELECT entity_id FROM hist.party;
DROP TABLE IF EXISTS hist.party;
DELETE FROM public.entities e USING tmp_151_partidos t
 WHERE e.id = t.entity_id AND e.entity_type = 'party';

DROP TABLE IF EXISTS hist.posicion_politica;
