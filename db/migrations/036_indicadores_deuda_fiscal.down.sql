-- Revierte la taxonomía de deuda y finanzas públicas.
--
-- DESTRUCTIVO: `fuente_serie.indicador` tiene FK contra `indicador.codigo`, así
-- que retirar los códigos exige retirar antes las series publicadas bajo ellos y
-- sus observaciones. Es lo coherente con un `down`: deshace lo que la migración
-- habilitó. El raw lake (raw_snapshots + blobs) NO se toca, de modo que volver a
-- aplicar la 036 y reingerir reconstruye el estado sin volver a descargar nada.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador IN (
       'deuda_publica_bruta', 'deuda_publica_neta', 'deuda_gobierno_central',
       'deuda_sector_publico', 'deuda_sector_publico_no_financiero',
       'deuda_hogares', 'deuda_hogares_prestamos_valores',
       'deuda_empresas_no_financieras', 'deuda_empresas_no_financieras_prestamos_valores',
       'deuda_privada', 'deuda_privada_prestamos_valores',
       'ingresos_publicos', 'gasto_publico', 'saldo_fiscal', 'saldo_primario',
       'saldo_ajustado_ciclo', 'saldo_primario_ajustado_ciclo');

DELETE FROM indicadores.fuente_serie
 WHERE indicador IN (
       'deuda_publica_bruta', 'deuda_publica_neta', 'deuda_gobierno_central',
       'deuda_sector_publico', 'deuda_sector_publico_no_financiero',
       'deuda_hogares', 'deuda_hogares_prestamos_valores',
       'deuda_empresas_no_financieras', 'deuda_empresas_no_financieras_prestamos_valores',
       'deuda_privada', 'deuda_privada_prestamos_valores',
       'ingresos_publicos', 'gasto_publico', 'saldo_fiscal', 'saldo_primario',
       'saldo_ajustado_ciclo', 'saldo_primario_ajustado_ciclo');

DELETE FROM indicadores.indicador
 WHERE codigo IN (
       'deuda_publica_bruta', 'deuda_publica_neta', 'deuda_gobierno_central',
       'deuda_sector_publico', 'deuda_sector_publico_no_financiero',
       'deuda_hogares', 'deuda_hogares_prestamos_valores',
       'deuda_empresas_no_financieras', 'deuda_empresas_no_financieras_prestamos_valores',
       'deuda_privada', 'deuda_privada_prestamos_valores',
       'ingresos_publicos', 'gasto_publico', 'saldo_fiscal', 'saldo_primario',
       'saldo_ajustado_ciclo', 'saldo_primario_ajustado_ciclo');
