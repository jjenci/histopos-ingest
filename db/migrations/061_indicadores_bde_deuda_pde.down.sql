-- Revierte la ampliación de `bde_estadisticas` con deuda PDE, tipos de
-- interés y balanza de pagos. NO toca `dataset`/`dataset_version` de
-- `bde_estadisticas` (los creó/poseen la 060) ni el raw lake.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id = 'bde_estadisticas'
   AND fs.indicador IN (
       'deuda_pde', 'deuda_pde_pib', 'tipo_interes', 'tipo_cambio',
       'saldo_exterior', 'deuda_externa', 'reservas_internacionales', 'competitividad'
   );

DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'bde_estadisticas'
   AND indicador IN (
       'deuda_pde', 'deuda_pde_pib', 'tipo_interes', 'tipo_cambio',
       'saldo_exterior', 'deuda_externa', 'reservas_internacionales', 'competitividad'
   );

DELETE FROM indicadores.preferencia_dato
 WHERE indicador IN (
     'deuda_pde', 'deuda_pde_pib', 'tipo_interes', 'tipo_cambio',
     'saldo_exterior', 'deuda_externa', 'reservas_internacionales', 'competitividad'
 );

DELETE FROM indicadores.indicador
 WHERE codigo IN (
     'deuda_pde', 'deuda_pde_pib', 'tipo_interes', 'tipo_cambio',
     'saldo_exterior', 'deuda_externa', 'reservas_internacionales', 'competitividad'
 );
