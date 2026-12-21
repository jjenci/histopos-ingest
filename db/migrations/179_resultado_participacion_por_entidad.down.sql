-- Deshace la 179: borra solo lo que creó (dos funciones y tres vistas). Ningún dato ni ningún
-- objeto anterior cambia. Las funciones primero (leen las vistas).
DROP FUNCTION elections.participacion_de(text, bigint[], integer, integer);
DROP FUNCTION elections.resultado_de(text, bigint[], integer, integer);
DROP VIEW elections.v_eleccion_niveles;
DROP VIEW elections.v_participacion_entidad;
DROP VIEW elections.v_resultado_entidad;
