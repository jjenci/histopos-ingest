-- Retira la vigilancia: el comando, la vista y las tres tablas (en orden inverso a su
-- creación). No toca raw.raw_sources ni ops.job: los jobs que el watcher encoló quedan
-- en la cola con su historial como cualquier otro.
-- Se pierde el estado de vigilancia y su historial, no ningún dato ingerido.
--
-- Sin DROP ... CASCADE a propósito: si algo dependiera de la vista (p. ej. una vista de la
-- app), este `down` debe fallar en vez de llevárselo por delante.

-- ops.job.comando tiene FK contra ops.comando: los jobs `watch` (su log cae por CASCADE)
-- tienen que irse antes que la fila del comando.
DELETE FROM ops.job WHERE comando = 'watch';
DELETE FROM ops.comando WHERE clave = 'watch';

DROP VIEW ops.v_calendario;
DROP TABLE ops.vigilancia_evento;
DROP TABLE ops.vigilancia;
DROP TABLE ops.calendario;
