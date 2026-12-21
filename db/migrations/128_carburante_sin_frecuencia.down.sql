-- Revierte la 128: las series de carburante vuelven a llevar `frecuencia=semanal` (el catálogo
-- hay que devolverlo a mano).
UPDATE indicadores.indicador
   SET expresion_defecto = expresion_defecto || '{"frecuencia": "semanal"}'::jsonb
 WHERE codigo IN ('precio_carburante', 'precio_carburante_sin_impuestos');

UPDATE indicadores.fuente_serie
   SET dimensiones = dimensiones || '{"frecuencia": "semanal"}'::jsonb
 WHERE indicador IN ('precio_carburante', 'precio_carburante_sin_impuestos');
