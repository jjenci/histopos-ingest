-- Deshace la 156: la vista, las dos columnas de circunscripcion y la tabla de reglas.
DROP VIEW IF EXISTS elections.v_regla_circunscripcion;
ALTER TABLE elections.circunscripcion
    DROP COLUMN IF EXISTS votos_por_elector,
    DROP COLUMN IF EXISTS metodo;
DROP TABLE IF EXISTS elections.regla_reparto;
