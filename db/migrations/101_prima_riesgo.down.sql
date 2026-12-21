-- Revierte la 101. DESTRUCTIVO: borra la serie derivada y sus observaciones.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id AND fs.indicador = 'prima_riesgo';
DELETE FROM indicadores.fuente_serie WHERE indicador = 'prima_riesgo';
DELETE FROM indicadores.preferencia_dato WHERE indicador = 'prima_riesgo';
DELETE FROM indicadores.indicador WHERE codigo = 'prima_riesgo';
