-- Revierte la 098: devuelve cada serie a su codigo plano y a su etiqueta previa
-- (las de `pct_del_pib`/`per_capita`/`por_km2` ya la llevaban desde la 086/091; las
-- cuotas no llevaban ninguna). Los recuentos por tramo (`normalizacion=total` +
-- `grupo_edad`/`zona`) no tienen codigo viejo y se quedan bajo `poblacion`: hay que
-- borrarlos aparte si se revierte tambien la 097.
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion)
SELECT a.codigo_viejo,
       CASE a.codigo_viejo
         WHEN 'poblacion_0_14_pct'         THEN 'Población de 0 a 14 años'
         WHEN 'poblacion_15_64_pct'        THEN 'Población de 15 a 64 años'
         WHEN 'poblacion_65_mas_pct'       THEN 'Población de 65 años o más'
         WHEN 'poblacion_urbana_pct'       THEN 'Población urbana'
         WHEN 'densidad'                   THEN 'Densidad de población'
         WHEN 'alfabetizacion_adultos_pct' THEN 'Tasa de alfabetización de adultos'
         WHEN 'alfabetizacion_jovenes_pct' THEN 'Tasa de alfabetización de jóvenes'
         WHEN 'co2_per_capita'             THEN 'Emisiones de CO2 per cápita'
         WHEN 'gasto_educacion_pct_pib'    THEN 'Gasto público en educación'
         WHEN 'gasto_sanitario_pct_pib'    THEN 'Gasto sanitario corriente'
       END,
       CASE a.codigo_viejo
         WHEN 'densidad'                   THEN 'hab./km²'
         WHEN 'alfabetizacion_adultos_pct' THEN '% de la población de 15 años o más'
         WHEN 'alfabetizacion_jovenes_pct' THEN '% de la población de 15 a 24 años'
         WHEN 'co2_per_capita'             THEN 't per cápita'
         WHEN 'gasto_educacion_pct_pib'    THEN '% del PIB'
         WHEN 'gasto_sanitario_pct_pib'    THEN '% del PIB'
         ELSE '% de la población'
       END,
       ''
  FROM indicadores.indicador_alias a
 WHERE a.nota = 'Codigos planos del WDI (098)'
ON CONFLICT (codigo) DO NOTHING;

UPDATE indicadores.fuente_serie fs
   SET indicador = a.codigo_viejo
  FROM indicadores.indicador_alias a
 WHERE a.nota = 'Codigos planos del WDI (098)'
   AND fs.indicador = a.codigo AND fs.dimensiones = a.dimensiones;

UPDATE indicadores.preferencia_dato p
   SET indicador = a.codigo_viejo, dimensiones = '{}'::jsonb
  FROM indicadores.indicador_alias a
 WHERE a.nota = 'Codigos planos del WDI (098)'
   AND p.indicador = a.codigo AND p.dimensiones = a.dimensiones;

DELETE FROM indicadores.preferencia_dato WHERE nota = 'Unico proveedor a nivel pais (098).';

UPDATE indicadores.fuente_serie SET dimensiones = '{}'::jsonb
 WHERE indicador IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'poblacion_65_mas_pct',
                     'poblacion_urbana_pct', 'alfabetizacion_adultos_pct', 'alfabetizacion_jovenes_pct');

DELETE FROM indicadores.indicador_alias WHERE nota = 'Codigos planos del WDI (098)';
DELETE FROM indicadores.indicador
 WHERE codigo IN ('alfabetizacion', 'co2', 'gasto_educacion', 'gasto_sanitario');

UPDATE indicadores.indicador
   SET unidad_defecto = 'personas', descripcion = 'Cifras de población residente'
 WHERE codigo = 'poblacion';

SELECT indicadores.refrescar_catalogo(false);
