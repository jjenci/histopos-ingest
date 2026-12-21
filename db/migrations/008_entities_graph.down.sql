DROP TRIGGER IF EXISTS trg_eleccion_entity   ON elections.eleccion;
DROP TRIGGER IF EXISTS trg_partido_entity    ON elections.partido;
DROP TRIGGER IF EXISTS trg_municipio_entity  ON geo.municipio;
DROP TRIGGER IF EXISTS trg_provincia_entity  ON geo.provincia;
DROP TRIGGER IF EXISTS trg_ca_entity         ON geo.comunidad_autonoma;

DROP FUNCTION IF EXISTS entities_auto_register();

ALTER TABLE elections.candidatura  DROP COLUMN IF EXISTS deleted_at;
ALTER TABLE elections.eleccion     DROP COLUMN IF EXISTS deleted_at;
ALTER TABLE elections.partido      DROP COLUMN IF EXISTS deleted_at;
ALTER TABLE geo.municipio          DROP COLUMN IF EXISTS deleted_at;
ALTER TABLE geo.provincia          DROP COLUMN IF EXISTS deleted_at;
ALTER TABLE geo.comunidad_autonoma DROP COLUMN IF EXISTS deleted_at;

ALTER TABLE elections.eleccion     DROP COLUMN IF EXISTS entity_id;
ALTER TABLE elections.partido      DROP COLUMN IF EXISTS entity_id;
ALTER TABLE geo.municipio          DROP COLUMN IF EXISTS entity_id;
ALTER TABLE geo.provincia          DROP COLUMN IF EXISTS entity_id;
ALTER TABLE geo.comunidad_autonoma DROP COLUMN IF EXISTS entity_id;

DROP TABLE IF EXISTS relationships;
DROP TABLE IF EXISTS entities;
