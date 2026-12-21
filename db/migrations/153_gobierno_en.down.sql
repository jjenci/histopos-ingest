-- Deshace la 153: funciones de lectura y la semilla del comando. El comando se queda si ya hay
-- trabajos suyos en ops.job (la bitacora no se borra); al volver a subir, ON CONFLICT lo respeta.

DELETE FROM ops.comando c WHERE c.clave = 'hist-gobiernos-load'
   AND NOT EXISTS (SELECT 1 FROM ops.job j WHERE j.comando = c.clave);
DROP FUNCTION IF EXISTS hist.gobiernos_en(bigint[], date, boolean);
DROP FUNCTION IF EXISTS hist.gobierno_en(bigint, date, boolean);
DROP FUNCTION IF EXISTS hist.partido_de(uuid, date, uuid);
