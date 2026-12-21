-- Revierte la 084: el vocabulario de dimensiones y donde colgarlo. Nada mas usaba
-- estas tablas todavia, asi que la vuelta atras es limpia.
DROP TRIGGER IF EXISTS trg_fuente_serie_dimensiones ON indicadores.fuente_serie;
DROP FUNCTION IF EXISTS indicadores.validar_dimensiones();
DROP INDEX IF EXISTS indicadores.ix_fuente_serie_dimensiones;
ALTER TABLE indicadores.fuente_serie DROP COLUMN IF EXISTS dimensiones;
DROP TABLE IF EXISTS indicadores.dimension_compat;
DROP TABLE IF EXISTS indicadores.dimension_valor;
DROP TABLE IF EXISTS indicadores.dimension;
