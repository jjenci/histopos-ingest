-- Revierte 028.
DROP VIEW IF EXISTS elections.v_censo_seccion;
DROP FUNCTION IF EXISTS elections.add_eleccion_partition_censo_mesa(text);
DROP TABLE IF EXISTS elections.censo_mesa;  -- cascada a sus particiones
