-- Revierte la 138. Como en la 088 y la 098, lo que no devuelve es el tiempo: un
-- escenario guardado despues apunta a `poblacion` + `metodo` y aqui se queda sin
-- celda (sale en blanco, no equivocado).
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion)
VALUES ('poblacion_historica', 'Población (estimación histórica)', 'personas',
        'Poblacion a mitad de anio estimada por el Maddison Project Database 2023, del anio 1 dC a 2022. Son ESTIMACIONES historicas reconstruidas, no recuentos censales: no sustituye a `poblacion` (INE, FMI, Banco Mundial) para anios recientes, sino que la extiende hacia atras. Se publica en personas (el fichero viene en miles). EXTENSIVA: se suma.')
ON CONFLICT (codigo) DO NOTHING;

UPDATE indicadores.fuente_serie
   SET indicador = 'poblacion_historica', dimensiones = dimensiones - 'metodo'
 WHERE indicador = 'poblacion' AND dimensiones ->> 'metodo' = 'estimacion_historica';

UPDATE indicadores.preferencia_dato
   SET indicador = 'poblacion_historica', dimensiones = '{}'::jsonb
 WHERE indicador = 'poblacion' AND dimensiones ->> 'metodo' = 'estimacion_historica';

DELETE FROM indicadores.indicador_alias WHERE codigo_viejo = 'poblacion_historica';

UPDATE indicadores.indicador
   SET expresion_defecto = expresion_defecto - 'metodo',
       descripcion = 'Poblacion residente. Un solo indicador cuyas formas de expresion '
                     'son dimensiones: el total en personas (la de defecto), la densidad '
                     '(por km2 de superficie terrestre), y las cuotas por tramo de edad '
                     'o por zona urbana (% de la poblacion), con sus recuentos.'
 WHERE codigo = 'poblacion';

DELETE FROM indicadores.dimension WHERE clave = 'metodo';

SELECT indicadores.refrescar_catalogo(false);
