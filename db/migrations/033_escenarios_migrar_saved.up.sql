-- Migra los escenarios guardados con el modelo antiguo (saved_view kind='scenario',
-- payload = ops de UNA simulación) al modelo escenario-workspace: cada fila viva
-- se convierte en un escenario con versión 1 cuyo payload envuelve la simulación
-- ({schema:1, simulacion: <payload antiguo>}). La app sabe hidratar esta forma.
-- Se guarda `origenSavedViewId` dentro del payload para poder revertir, y la fila
-- original se soft-deletea (no se pierde nada).

DO $$
DECLARE
    sv  record;
    eid uuid;
BEGIN
    FOR sv IN
        SELECT id, label, payload, created_at, updated_at
        FROM analysis.saved_view
        WHERE kind = 'scenario' AND deleted_at IS NULL
    LOOP
        INSERT INTO analysis.escenario (nombre, created_at, updated_at)
        VALUES (sv.label, sv.created_at, sv.updated_at)
        RETURNING id INTO eid;

        INSERT INTO analysis.escenario_version (escenario_id, numero, payload, created_at)
        VALUES (
            eid,
            1,
            jsonb_build_object(
                'schema', 1,
                'simulacion', sv.payload,
                'origenSavedViewId', sv.id::text
            ),
            sv.created_at
        );

        UPDATE analysis.saved_view SET deleted_at = now() WHERE id = sv.id;
    END LOOP;
END;
$$;
