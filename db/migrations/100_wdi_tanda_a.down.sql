-- Revierte la 100: borra las series del WDI de la tanda A con sus observaciones y
-- sus preferencias, y los ocho conceptos que solo existen por ella. Los dos del WEO
-- (`formacion_bruta_capital`, `ahorro_nacional_bruto`) se quedan con su serie.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id AND fs.source_id = 'wb_wdi_2026_07'
   AND fs.indicador IN ('tasa_pobreza', 'cuota_renta_decil_superior', 'rnb', 'exportaciones',
                        'importaciones', 'apertura_comercial', 'valor_anadido',
                        'formacion_bruta_capital', 'ahorro_nacional_bruto', 'acceso_electricidad');
DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'wb_wdi_2026_07'
   AND indicador IN ('tasa_pobreza', 'cuota_renta_decil_superior', 'rnb', 'exportaciones',
                     'importaciones', 'apertura_comercial', 'valor_anadido',
                     'formacion_bruta_capital', 'ahorro_nacional_bruto', 'acceso_electricidad');
DELETE FROM indicadores.preferencia_dato
 WHERE nota IN ('Unico proveedor a nivel pais (100).', 'Segunda fuente tras el WEO (100).');
DELETE FROM indicadores.indicador
 WHERE codigo IN ('tasa_pobreza', 'cuota_renta_decil_superior', 'rnb', 'exportaciones',
                  'importaciones', 'apertura_comercial', 'valor_anadido', 'acceso_electricidad');
SELECT indicadores.refrescar_catalogo(false);
