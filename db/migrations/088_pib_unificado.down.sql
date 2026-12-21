-- Revierte la 088. Mecanicamente completa; lo que no puede devolver es el tiempo
-- (ver la cabecera de la `up`): un escenario guardado despues de la fusion
-- apunta a `pib` + dimensiones y aqui se queda sin celda.
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion)
SELECT a.codigo_viejo,
       CASE a.codigo_viejo
         WHEN 'pib_ppp'                 THEN 'PIB (PPA)'
         WHEN 'pib_per_capita'          THEN 'PIB per cápita'
         WHEN 'pib_ppp_per_capita'      THEN 'PIB per cápita (PPA)'
         WHEN 'pib_real_2011'           THEN 'PIB real (millones de dólares de 2011, PPA)'
         WHEN 'pib_per_capita_ppa_2011' THEN 'PIB per cápita real (dólares de 2011, PPA)'
         WHEN 'pib_eur'                 THEN 'PIB a precios corrientes (euros)'
         WHEN 'pib_per_capita_eur'      THEN 'PIB per cápita (euros)'
       END,
       CASE a.codigo_viejo
         WHEN 'pib_ppp'                 THEN 'miles de millones int$'
         WHEN 'pib_per_capita'          THEN 'US$'
         WHEN 'pib_ppp_per_capita'      THEN 'int$'
         WHEN 'pib_real_2011'           THEN 'M int$ de 2011'
         WHEN 'pib_per_capita_ppa_2011' THEN 'int$ de 2011'
         WHEN 'pib_eur'                 THEN 'M€'
         WHEN 'pib_per_capita_eur'      THEN '€'
       END,
       ''
  FROM indicadores.indicador_alias a;

UPDATE indicadores.fuente_serie fs
   SET indicador = a.codigo_viejo
  FROM indicadores.indicador_alias a
 WHERE fs.indicador = 'pib' AND fs.dimensiones = a.dimensiones;

UPDATE indicadores.preferencia_dato p
   SET indicador = a.codigo_viejo
  FROM indicadores.indicador_alias a
 WHERE p.indicador = a.codigo AND p.dimensiones = a.dimensiones;

ALTER TABLE indicadores.preferencia_dato DROP CONSTRAINT preferencia_dato_pkey;
ALTER TABLE indicadores.preferencia_dato
    ADD CONSTRAINT preferencia_dato_pkey PRIMARY KEY (indicador, nivel, prioridad);
ALTER TABLE indicadores.preferencia_dato DROP COLUMN dimensiones;

DROP TABLE indicadores.indicador_alias;

UPDATE indicadores.observacion o
   SET valor         = o.valor         / 1000,
       valor_sd      = o.valor_sd      / 1000,
       valor_ic_bajo = o.valor_ic_bajo / 1000,
       valor_ic_alto = o.valor_ic_alto / 1000
  FROM indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id AND fs.indicador IN ('pib', 'pib_ppp')
   AND fs.unidad IN ('M US$', 'M int$');
UPDATE indicadores.fuente_serie SET unidad = 'miles de millones US$'
 WHERE indicador = 'pib'     AND unidad = 'M US$';
UPDATE indicadores.fuente_serie SET unidad = 'miles de millones int$'
 WHERE indicador = 'pib_ppp' AND unidad = 'M int$';

UPDATE indicadores.indicador
   SET nombre = 'Producto Interior Bruto', unidad_defecto = 'M€', descripcion = ''
 WHERE codigo = 'pib';

SELECT indicadores.refrescar_catalogo(false);
