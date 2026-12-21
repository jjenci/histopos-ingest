-- Ata cada normalization_run a su ejecución, y da un estado honesto a los runs.
--
-- Dos arreglos que van juntos porque sin ambos la pantalla de procesos miente:
--
-- 1. `job_id`. Un `series-ingest` de una fuente abre una conexión y hace un
--    commit POR FILA de catálogo, así que produce N runs sueltos sin nada que
--    los agrupe. Con `job_id` los N runs pertenecen a la ejecución que los
--    provocó, y "¿cómo fue la última ingesta del FMI?" pasa a ser una query.
--    No hace falta tabla puente ni `parent_run_id`: `ops.job` ya modela la
--    ejecución con sus args, su log y sus tiempos.
--
-- 2. `status='running'`. Hoy el código abre el run como `'proposed'`, que en
--    este esquema significa "propuesta de mapeo pendiente de validar" (el flujo
--    S4 de la IA), no "en vuelo". Mezclarlos hace imposible distinguir un run
--    que está corriendo de uno esperando revisión humana.
--
-- El estado `'failed'` ya existía en el CHECK desde la 007 pero nunca se
-- escribía: sin try/except en run_ingest, el rollback borraba el run entero.
-- Eso se arregla en el código (RunLogger sobre conexión lateral), no aquí.

ALTER TABLE staging.normalization_runs
    ADD COLUMN job_id bigint REFERENCES ops.job(id) ON DELETE SET NULL;

COMMENT ON COLUMN staging.normalization_runs.job_id IS
    'Ejecución que produjo este run. NULL en los runs anteriores a la cola. '
    'ON DELETE SET NULL: purgar jobs viejos no debe borrar el linaje del dato.';

CREATE INDEX ix_runs_job ON staging.normalization_runs (job_id) WHERE job_id IS NOT NULL;

ALTER TABLE staging.normalization_runs DROP CONSTRAINT normalization_runs_status_check;
ALTER TABLE staging.normalization_runs ADD CONSTRAINT normalization_runs_status_check
    CHECK (status IN ('running','proposed','validated','rejected','published','failed'));

COMMENT ON COLUMN staging.normalization_runs.status IS
    'running = en vuelo · proposed = propuesta de mapeo pendiente de revisar (S4) · '
    'validated · rejected · published · failed (con el motivo en decision_reason).';

-- Para la matriz de fuentes (último run por fuente) y para el timeline.
CREATE INDEX ix_runs_source_started ON staging.normalization_runs (source_id, started_at DESC);
