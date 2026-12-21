-- Retira el kind 'scenario' de analysis.saved_view: el modelo
-- escenario-workspace (migraciones 032-033) lo sustituyó y la app ya no lo
-- lee ni escribe. Las filas restantes con ese kind están todas soft-deleted
-- (la que estaba viva se convirtió en escenario en la 033; su contenido vive
-- en analysis.escenario_version, trazable por origenSavedViewId). Se borran
-- en firme para poder endurecer el CHECK, que aplica a todas las filas.

DELETE FROM analysis.saved_view WHERE kind = 'scenario';

ALTER TABLE analysis.saved_view DROP CONSTRAINT saved_view_kind_check;
ALTER TABLE analysis.saved_view
  ADD CONSTRAINT saved_view_kind_check
  CHECK (kind IN ('query', 'group', 'metric', 'frontera'));
