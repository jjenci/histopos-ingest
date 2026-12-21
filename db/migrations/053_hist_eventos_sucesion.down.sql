-- Revierte 053. Nada fuera de `hist` depende de estas tablas.

-- OJO: `continuity` se borra ENTERO, no solo la clave 'unknown'. Las cuatro filas
-- (full, partial, none, unknown) las siembra ESTA migracion: la 051 no conoce el
-- vocabulario y ninguna otra lo usa. Borrar solo 'unknown' dejaba tres huerfanas y hacia
-- que el `up` no se pudiera repetir tras un `down` (duplicate key en (continuity,full)).
DELETE FROM hist.vocab WHERE kind IN
    ('event_kind','succession_kind','tenure_role','participant_role','continuity');

DROP VIEW IF EXISTS hist.v_tenure;
DROP VIEW IF EXISTS hist.v_succession;
DROP VIEW IF EXISTS hist.v_event;

ALTER TABLE hist.territory_shape DROP COLUMN IF EXISTS end_event_id;
ALTER TABLE hist.territory_shape DROP COLUMN IF EXISTS start_event_id;
ALTER TABLE hist.tie             DROP COLUMN IF EXISTS end_event_id;
ALTER TABLE hist.tie             DROP COLUMN IF EXISTS start_event_id;

DROP TABLE IF EXISTS hist.tenure;
DROP TABLE IF EXISTS hist.succession;
DROP TABLE IF EXISTS hist.event_participant;
DROP TABLE IF EXISTS hist.event;
