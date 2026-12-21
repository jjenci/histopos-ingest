-- Escenario-workspace: un escenario pasa a ser el
-- contenedor VERSIONABLE de todo el análisis (vista, fuentes de datos, grupos
-- de ubicaciones, grupos de datos/consultas, clasificaciones y simulaciones),
-- no solo la simulación. Cabecera mutable + versiones inmutables (snapshots).
--
-- Sigue el patrón de 014: PK propia + entity_id enlazado al grafo `entities`
-- vía el trigger genérico `entities_auto_register`. El contenido vive en
-- `payload jsonb` seccionado y versionado por un campo `schema` interno.

CREATE TABLE analysis.escenario (
    id             uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_id      uuid        NOT NULL UNIQUE REFERENCES entities(id),
    nombre         text        NOT NULL,
    descripcion    text,
    -- Última versión guardada; las versiones son inmutables y correlativas.
    version_actual int         NOT NULL DEFAULT 1 CHECK (version_actual >= 1),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    deleted_at     timestamptz,
    CHECK (deleted_at IS NULL OR deleted_at >= created_at)
);

CREATE INDEX ix_escenario_active ON analysis.escenario (deleted_at) WHERE deleted_at IS NULL;

CREATE TRIGGER trg_escenario_entity
    BEFORE INSERT ON analysis.escenario
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('escenario');

CREATE TABLE analysis.escenario_version (
    escenario_id uuid        NOT NULL REFERENCES analysis.escenario(id) ON DELETE CASCADE,
    numero       int         NOT NULL CHECK (numero >= 1),
    -- Snapshot autocontenido del workspace: {schema, vista, gruposUbicaciones,
    -- gruposDatos, clasificaciones, simulaciones, ...}. Copia por VALOR (no
    -- referencias a saved_view) para que versionar no dependa de soft-deletes.
    payload      jsonb       NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (escenario_id, numero)
);
