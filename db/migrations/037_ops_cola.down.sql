-- Retira el esquema `ops` completo.
--
-- DESTRUCTIVO en lo suyo: se pierde el historial de ejecuciones y sus logs. No
-- toca nada del raw lake ni de canónica, así que revertir esta migración no
-- pierde ningún dato ingerido — solo la memoria de cómo se ingirió.
--
-- La 038 (que añade normalization_runs.job_id apuntando aquí) se revierte antes
-- que esta por orden de migración, así que no hay FK colgando.

DROP SCHEMA ops CASCADE;
