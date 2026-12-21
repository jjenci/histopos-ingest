-- Devuelve la poblacion del FMI a millones. Solo las series que esta migracion
-- toco: se reconocen porque son las del WEO bajo `poblacion`.
UPDATE indicadores.observacion o
   SET valor         = o.valor         / 1000000,
       valor_sd      = o.valor_sd      / 1000000,
       valor_ic_bajo = o.valor_ic_bajo / 1000000,
       valor_ic_alto = o.valor_ic_alto / 1000000
  FROM indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador = 'poblacion'
   AND fs.source_id LIKE 'imf_weo%';

UPDATE indicadores.fuente_serie
   SET unidad = 'millones de personas'
 WHERE indicador = 'poblacion' AND source_id LIKE 'imf_weo%';
