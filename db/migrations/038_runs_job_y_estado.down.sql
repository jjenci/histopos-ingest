-- Revierte el enlace run→job y el estado `running`.
--
-- Los runs que estén en `'running'` no caben en el CHECK anterior. En vez de
-- fallar la migración, se cierran como `failed` con el motivo explícito: un run
-- en vuelo cuando se revierte el esquema es, a efectos prácticos, un run que
-- nadie va a cerrar. Preferible a inventar que se publicó.

UPDATE staging.normalization_runs
   SET status = 'failed',
       decision_reason = coalesce(decision_reason || ' | ', '')
                         || 'run en vuelo al revertir la migración 038',
       finished_at = coalesce(finished_at, now())
 WHERE status = 'running';

ALTER TABLE staging.normalization_runs DROP CONSTRAINT normalization_runs_status_check;
ALTER TABLE staging.normalization_runs ADD CONSTRAINT normalization_runs_status_check
    CHECK (status IN ('proposed','validated','rejected','published','failed'));

DROP INDEX IF EXISTS staging.ix_runs_source_started;
DROP INDEX IF EXISTS staging.ix_runs_job;

ALTER TABLE staging.normalization_runs DROP COLUMN job_id;
