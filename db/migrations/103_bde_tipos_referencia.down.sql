-- Revierte la 103. DESTRUCTIVO: borra las series de BE 19.1 y sus observaciones.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador IN ('irph', 'irs', 'mibor_1a', 'rendimiento_deuda_2_6a',
                        'interes_legal_dinero', 'interes_demora_tributario',
                        'interes_demora_comercial');
DELETE FROM indicadores.fuente_serie
 WHERE indicador IN ('irph', 'irs', 'mibor_1a', 'rendimiento_deuda_2_6a',
                     'interes_legal_dinero', 'interes_demora_tributario',
                     'interes_demora_comercial');
DELETE FROM indicadores.preferencia_dato
 WHERE indicador IN ('irph', 'irs', 'mibor_1a', 'rendimiento_deuda_2_6a',
                     'interes_legal_dinero', 'interes_demora_tributario',
                     'interes_demora_comercial');
DELETE FROM indicadores.indicador
 WHERE codigo IN ('irph', 'irs', 'mibor_1a', 'rendimiento_deuda_2_6a',
                  'interes_legal_dinero', 'interes_demora_tributario',
                  'interes_demora_comercial');
