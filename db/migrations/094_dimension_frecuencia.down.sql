-- Revierte la 094. DESTRUCTIVO para las series con frecuencia secundaria y para
-- los tres codigos nuevos: se borran con sus observaciones.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND (fs.dimensiones ? 'frecuencia'
        OR fs.indicador IN ('salario_minimo', 'precio_electricidad_hogares',
                            'precio_electricidad_hogares_sin_impuestos'));

DELETE FROM indicadores.fuente_serie
 WHERE dimensiones ? 'frecuencia'
    OR indicador IN ('salario_minimo', 'precio_electricidad_hogares',
                     'precio_electricidad_hogares_sin_impuestos');

DELETE FROM indicadores.preferencia_dato
 WHERE indicador IN ('salario_minimo', 'precio_electricidad_hogares',
                     'precio_electricidad_hogares_sin_impuestos');

DELETE FROM indicadores.indicador
 WHERE codigo IN ('salario_minimo', 'precio_electricidad_hogares',
                  'precio_electricidad_hogares_sin_impuestos');

DELETE FROM indicadores.dimension WHERE clave = 'frecuencia';
