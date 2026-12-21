-- Quita el comodin de `pib`: sin el, una peticion sin expresion vuelve a no
-- tener ganador definido.
DELETE FROM indicadores.preferencia_dato
 WHERE indicador = 'pib' AND nivel = 'pais' AND dimensiones = '{}'::jsonb;
