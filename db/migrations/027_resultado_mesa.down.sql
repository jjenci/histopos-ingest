-- Revierte 027.
DROP VIEW IF EXISTS elections.v_resultado_mesa;
DROP VIEW IF EXISTS elections.v_resultado_seccion;
DROP FUNCTION IF EXISTS elections.add_eleccion_partition_mesa(text);
DROP TABLE IF EXISTS elections.resultado_mesa;  -- cascada a sus particiones
