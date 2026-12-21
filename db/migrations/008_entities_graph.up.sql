-- Grafo de entidades: tabla raíz `entities` + tabla de relaciones `relationships`.
-- Todas las entidades del dominio (CCAA, provincias, municipios, partidos,
-- elecciones…) se registran aquí para poder expresar relaciones genéricas
-- (fronteras, alianzas, pertenencia) con historial temporal.
--
-- Las tablas tipadas (geo.*, elections.*) conservan sus PKs enteras originales
-- y se enlazan al grafo mediante una columna entity_id NOT NULL (añadida abajo).

CREATE TABLE entities (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type text        NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    deleted_at  timestamptz,
    CHECK (deleted_at IS NULL OR deleted_at > created_at)
);

CREATE INDEX ix_entities_type   ON entities (entity_type);
CREATE INDEX ix_entities_active ON entities (deleted_at) WHERE deleted_at IS NULL;

CREATE TABLE relationships (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    from_entity_id uuid NOT NULL REFERENCES entities(id),
    to_entity_id   uuid NOT NULL REFERENCES entities(id),
    rel_type       text NOT NULL,
    valid_from     date NOT NULL DEFAULT CURRENT_DATE,
    valid_to       date,
    metadata       jsonb NOT NULL DEFAULT '{}',
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE INDEX ix_rel_from ON relationships (from_entity_id, rel_type);
CREATE INDEX ix_rel_to   ON relationships (to_entity_id,   rel_type);
CREATE INDEX ix_rel_type ON relationships (rel_type, valid_from, valid_to);

-- ─── Enlazar tablas existentes al grafo ─────────────────────────────────────

ALTER TABLE geo.comunidad_autonoma ADD COLUMN entity_id uuid UNIQUE REFERENCES entities(id);
ALTER TABLE geo.provincia          ADD COLUMN entity_id uuid UNIQUE REFERENCES entities(id);
ALTER TABLE geo.municipio          ADD COLUMN entity_id uuid UNIQUE REFERENCES entities(id);
ALTER TABLE elections.partido      ADD COLUMN entity_id uuid UNIQUE REFERENCES entities(id);
ALTER TABLE elections.eleccion     ADD COLUMN entity_id uuid UNIQUE REFERENCES entities(id);

-- Soft delete: marca lógica; ningún agente borra filas físicamente.
ALTER TABLE geo.comunidad_autonoma ADD COLUMN deleted_at timestamptz;
ALTER TABLE geo.provincia          ADD COLUMN deleted_at timestamptz;
ALTER TABLE geo.municipio          ADD COLUMN deleted_at timestamptz;
ALTER TABLE elections.partido      ADD COLUMN deleted_at timestamptz;
ALTER TABLE elections.eleccion     ADD COLUMN deleted_at timestamptz;
ALTER TABLE elections.candidatura  ADD COLUMN deleted_at timestamptz;

-- ─── Poblar entities para las filas ya existentes ───────────────────────────

DO $$
DECLARE
    r   RECORD;
    eid uuid;
BEGIN
    FOR r IN SELECT id FROM geo.comunidad_autonoma ORDER BY id LOOP
        INSERT INTO entities (entity_type) VALUES ('ca') RETURNING id INTO eid;
        UPDATE geo.comunidad_autonoma SET entity_id = eid WHERE id = r.id;
    END LOOP;

    FOR r IN SELECT id FROM geo.provincia ORDER BY id LOOP
        INSERT INTO entities (entity_type) VALUES ('provincia') RETURNING id INTO eid;
        UPDATE geo.provincia SET entity_id = eid WHERE id = r.id;
    END LOOP;

    FOR r IN SELECT id FROM geo.municipio ORDER BY id LOOP
        INSERT INTO entities (entity_type) VALUES ('municipio') RETURNING id INTO eid;
        UPDATE geo.municipio SET entity_id = eid WHERE id = r.id;
    END LOOP;

    FOR r IN SELECT id FROM elections.partido ORDER BY id LOOP
        INSERT INTO entities (entity_type) VALUES ('partido') RETURNING id INTO eid;
        UPDATE elections.partido SET entity_id = eid WHERE id = r.id;
    END LOOP;

    FOR r IN SELECT id FROM elections.eleccion ORDER BY id LOOP
        INSERT INTO entities (entity_type) VALUES ('eleccion') RETURNING id INTO eid;
        UPDATE elections.eleccion SET entity_id = eid WHERE id = r.id;
    END LOOP;
END;
$$;

-- Ahora que todas las filas tienen entity_id, lo hacemos NOT NULL.
ALTER TABLE geo.comunidad_autonoma ALTER COLUMN entity_id SET NOT NULL;
ALTER TABLE geo.provincia          ALTER COLUMN entity_id SET NOT NULL;
ALTER TABLE geo.municipio          ALTER COLUMN entity_id SET NOT NULL;
ALTER TABLE elections.partido      ALTER COLUMN entity_id SET NOT NULL;
ALTER TABLE elections.eleccion     ALTER COLUMN entity_id SET NOT NULL;

-- ─── Trigger: registrar entidad automáticamente en cada INSERT ───────────────

CREATE OR REPLACE FUNCTION entities_auto_register()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    eid uuid;
BEGIN
    IF NEW.entity_id IS NULL THEN
        INSERT INTO entities (entity_type) VALUES (TG_ARGV[0]) RETURNING id INTO eid;
        NEW.entity_id := eid;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_ca_entity
    BEFORE INSERT ON geo.comunidad_autonoma
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('ca');

CREATE TRIGGER trg_provincia_entity
    BEFORE INSERT ON geo.provincia
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('provincia');

CREATE TRIGGER trg_municipio_entity
    BEFORE INSERT ON geo.municipio
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('municipio');

CREATE TRIGGER trg_partido_entity
    BEFORE INSERT ON elections.partido
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('partido');

CREATE TRIGGER trg_eleccion_entity
    BEFORE INSERT ON elections.eleccion
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('eleccion');

-- Poblar relaciones geográficas de pertenencia ya conocidas:
-- municipio → provincia y provincia → CCAA.
INSERT INTO relationships (from_entity_id, to_entity_id, rel_type, valid_from)
SELECT m.entity_id, p.entity_id, 'belongs_to', '1978-12-06'
FROM geo.municipio m
JOIN geo.provincia p ON p.id = m.provincia_id;

INSERT INTO relationships (from_entity_id, to_entity_id, rel_type, valid_from)
SELECT p.entity_id, ca.entity_id, 'belongs_to', '1978-12-06'
FROM geo.provincia p
JOIN geo.comunidad_autonoma ca ON ca.id = p.ca_id;
