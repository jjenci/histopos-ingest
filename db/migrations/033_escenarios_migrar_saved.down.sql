-- Revierte la migración de escenarios: re-activa las saved_view originales y
-- elimina los escenarios que nacieron de ellas (identificados por el
-- `origenSavedViewId` que dejó el up en el payload de su versión 1).

DO $$
DECLARE
    ev record;
BEGIN
    FOR ev IN
        SELECT escenario_id, (payload ->> 'origenSavedViewId')::uuid AS sv_id
        FROM analysis.escenario_version
        WHERE numero = 1 AND payload ? 'origenSavedViewId'
    LOOP
        UPDATE analysis.saved_view SET deleted_at = NULL WHERE id = ev.sv_id;
        DELETE FROM analysis.escenario WHERE id = ev.escenario_id; -- CASCADE borra versiones
    END LOOP;
END;
$$;
