-- Vistas guardadas de análisis: queries del motor de consultas y grupos de
-- selección territorial, persistidas con nombre para recuperarlas entre sesiones.
--
-- Sigue el patrón del proyecto (migración 008): tabla tipada con PK propia +
-- columna entity_id NOT NULL enlazada al grafo `entities`, poblada por el
-- trigger genérico `entities_auto_register`. El contenido variable (árbol de la
-- query, color y códigos del grupo) vive en `payload jsonb`.

CREATE SCHEMA IF NOT EXISTS analysis;

CREATE TABLE analysis.saved_view (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_id   uuid        NOT NULL UNIQUE REFERENCES entities(id),
    kind        text        NOT NULL CHECK (kind IN ('query', 'group')),
    label       text        NOT NULL,
    payload     jsonb       NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    deleted_at  timestamptz,
    CHECK (deleted_at IS NULL OR deleted_at >= created_at)
);

CREATE INDEX ix_saved_view_kind   ON analysis.saved_view (kind)       WHERE deleted_at IS NULL;
CREATE INDEX ix_saved_view_active ON analysis.saved_view (deleted_at) WHERE deleted_at IS NULL;

-- Registrar la entidad en el grafo automáticamente en cada INSERT (reutiliza la
-- función creada en 008). El BEFORE INSERT rellena entity_id antes del NOT NULL.
CREATE TRIGGER trg_saved_view_entity
    BEFORE INSERT ON analysis.saved_view
    FOR EACH ROW EXECUTE FUNCTION entities_auto_register('saved_view');
