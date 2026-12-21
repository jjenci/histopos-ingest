-- Separa el índice de volumen del PIB del PIB absoluto.
--
-- `indicador='pib'` contenía dos magnitudes distintas bajo el mismo código:
--   · FMI (WEO):  PIB a precios corrientes en miles de millones de US$  (nivel absoluto)
--   · INE (CNTR): índice de volumen encadenado, trimestral, nacional     (número índice)
-- Agregar o comparar entre ambas produce valores sin significado, y la capa web
-- no tiene forma de detectarlo: `fuente_serie.unidad` es texto libre por serie.
--
-- El índice pasa a `pib_indice`. Tras esta migración, `series-validate` no
-- reporta conflictos de unidad en el catálogo.
--
-- Efecto visible: la serie del INE deja de aparecer bajo el indicador "pib" y
-- pasa a ofrecerse como "PIB (índice de volumen)".

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('pib_indice', 'PIB (índice de volumen)', 'índice',
     'Índice de volumen encadenado del PIB. Mide evolución, no nivel: no es '
     'comparable ni agregable con el PIB absoluto en moneda (indicador `pib`).')
ON CONFLICT (codigo) DO NOTHING;

-- Reasigna las series de PIB que son índices, no niveles. Acotado por unidad
-- para no tocar las series absolutas del FMI que comparten el código `pib`.
UPDATE indicadores.fuente_serie
   SET indicador = 'pib_indice',
       actualizado_en = now()
 WHERE indicador = 'pib'
   AND unidad = 'índice';
