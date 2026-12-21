-- Revierte la 093. DESTRUCTIVO para las series desglosadas por sexo: se borran
-- con sus observaciones, porque sin la dimension el trigger de la 084 ya no las
-- aceptaria y dejarlas con la clave colgando seria un dato sin vocabulario.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id AND fs.dimensiones ? 'sexo';

DELETE FROM indicadores.fuente_serie WHERE dimensiones ? 'sexo';

DELETE FROM indicadores.dimension WHERE clave = 'sexo';
