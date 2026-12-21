-- Revierte la 089: quita las preferencias de las doce celdas del WDI bajo `pib`.
-- Las series y sus observaciones NO se tocan aqui: las trae y las quita el
-- catalogo (`series_catalog.csv`) con la carga normal del WDI.
DELETE FROM indicadores.preferencia_dato
 WHERE indicador = 'pib'
   AND nivel = 'pais'
   AND dataset IN ('wb_wdi', 'imf_weo')
   AND dimensiones <> '{}'::jsonb;
