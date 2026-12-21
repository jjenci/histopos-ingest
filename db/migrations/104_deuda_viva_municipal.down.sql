-- Revierte la 104. DESTRUCTIVO: borra las series de deuda viva y sus observaciones.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id AND fs.indicador = 'deuda_viva_municipal';
DELETE FROM indicadores.fuente_serie WHERE indicador = 'deuda_viva_municipal';
DELETE FROM indicadores.preferencia_dato WHERE indicador = 'deuda_viva_municipal';
DELETE FROM indicadores.indicador WHERE codigo = 'deuda_viva_municipal';
