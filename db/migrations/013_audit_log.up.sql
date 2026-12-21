-- Tabla de auditoría particionada por mes.
-- Registra INSERT / UPDATE / DELETE en las tablas canónicas principales.
-- Los agentes de ingesta dejan trazabilidad sin tocar raw/staging.

CREATE TABLE audit_log (
    id          bigserial,
    table_name  text        NOT NULL,
    operation   char(1)     NOT NULL CHECK (operation IN ('I', 'U', 'D')),
    entity_id   uuid,
    changed_by  text,
    changed_at  timestamptz NOT NULL DEFAULT now(),
    old_data    jsonb,
    new_data    jsonb,
    PRIMARY KEY (id, changed_at)
) PARTITION BY RANGE (changed_at);

-- Particiones anuales. Añadir una nueva cada año con:
--   CREATE TABLE audit_log_YYYY PARTITION OF audit_log
--       FOR VALUES FROM ('YYYY-01-01') TO ('YYYY+1-01-01');
CREATE TABLE audit_log_2024 PARTITION OF audit_log
    FOR VALUES FROM ('2024-01-01') TO ('2025-01-01');

CREATE TABLE audit_log_2025 PARTITION OF audit_log
    FOR VALUES FROM ('2025-01-01') TO ('2026-01-01');

CREATE TABLE audit_log_2026 PARTITION OF audit_log
    FOR VALUES FROM ('2026-01-01') TO ('2027-01-01');

CREATE TABLE audit_log_future PARTITION OF audit_log
    DEFAULT;

CREATE INDEX ON audit_log (changed_at DESC);
CREATE INDEX ON audit_log (table_name, changed_at DESC);
CREATE INDEX ON audit_log (entity_id)  WHERE entity_id IS NOT NULL;

-- Función genérica de auditoría: se instala como trigger en cualquier tabla.
-- Intenta leer NEW.entity_id / OLD.entity_id si la tabla los tiene.
CREATE OR REPLACE FUNCTION audit_log_trigger()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    eid  uuid;
    op   char(1);
    orow jsonb;
    nrow jsonb;
BEGIN
    op := left(TG_OP, 1);

    IF TG_OP = 'DELETE' THEN
        orow := to_jsonb(OLD);
        nrow := NULL;
        BEGIN eid := OLD.entity_id; EXCEPTION WHEN undefined_column THEN eid := NULL; END;
    ELSIF TG_OP = 'INSERT' THEN
        orow := NULL;
        nrow := to_jsonb(NEW);
        BEGIN eid := NEW.entity_id; EXCEPTION WHEN undefined_column THEN eid := NULL; END;
    ELSE
        orow := to_jsonb(OLD);
        nrow := to_jsonb(NEW);
        BEGIN eid := NEW.entity_id; EXCEPTION WHEN undefined_column THEN eid := NULL; END;
    END IF;

    INSERT INTO audit_log (table_name, operation, entity_id, changed_by, old_data, new_data)
    VALUES (TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME, op, eid, current_user, orow, nrow);

    RETURN NULL;
END;
$$;

-- Instalar trigger AFTER en tablas canónicas principales.
-- STATEMENT-level para no multiplicar por fila en inserciones masivas.
CREATE TRIGGER audit_geo_ca
    AFTER INSERT OR UPDATE OR DELETE ON geo.comunidad_autonoma
    FOR EACH ROW EXECUTE FUNCTION audit_log_trigger();

CREATE TRIGGER audit_geo_provincia
    AFTER INSERT OR UPDATE OR DELETE ON geo.provincia
    FOR EACH ROW EXECUTE FUNCTION audit_log_trigger();

CREATE TRIGGER audit_partido
    AFTER INSERT OR UPDATE OR DELETE ON elections.partido
    FOR EACH ROW EXECUTE FUNCTION audit_log_trigger();

CREATE TRIGGER audit_eleccion
    AFTER INSERT OR UPDATE OR DELETE ON elections.eleccion
    FOR EACH ROW EXECUTE FUNCTION audit_log_trigger();

-- resultado_municipio y resultado_provincia se auditan sólo en DELETE
-- (los INSERT/UPDATE de votos son voluminosos; la trazabilidad viene de raw/staging).
CREATE TRIGGER audit_resultado_municipio
    AFTER DELETE ON elections.resultado_municipio
    FOR EACH ROW EXECUTE FUNCTION audit_log_trigger();

CREATE TRIGGER audit_resultado_provincia
    AFTER DELETE ON elections.resultado_provincia
    FOR EACH ROW EXECUTE FUNCTION audit_log_trigger();
