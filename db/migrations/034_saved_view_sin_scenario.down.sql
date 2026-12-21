-- Reabre el CHECK para admitir 'scenario'. Las filas borradas en el up NO se
-- restauran (eran soft-deleted y su contenido sigue en analysis.escenario_version);
-- por tanto, tras este down, el down de la 033 ya no encontrará saved_views que
-- reactivar — es una pérdida asumida y documentada.

ALTER TABLE analysis.saved_view DROP CONSTRAINT saved_view_kind_check;
ALTER TABLE analysis.saved_view
  ADD CONSTRAINT saved_view_kind_check
  CHECK (kind IN ('query', 'group', 'metric', 'scenario', 'frontera'));
