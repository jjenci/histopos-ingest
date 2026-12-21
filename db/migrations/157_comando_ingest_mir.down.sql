-- Retira el comando ingest-mir. ops.job.comando tiene FK contra ops.comando: los jobs
-- `ingest-mir` (su log cae por CASCADE) tienen que irse antes que la fila del comando,
-- como en la 146. Los datos cargados no se tocan (eso es la 155).
DELETE FROM ops.job WHERE comando = 'ingest-mir';
DELETE FROM ops.comando WHERE clave = 'ingest-mir';
