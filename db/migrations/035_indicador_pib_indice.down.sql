-- Devuelve los índices de volumen al indicador `pib` y retira el código nuevo.
-- Restaura exactamente el estado previo: las series vuelven a convivir con las
-- absolutas del FMI bajo `pib` (con el conflicto de unidad que eso implica).

UPDATE indicadores.fuente_serie
   SET indicador = 'pib',
       actualizado_en = now()
 WHERE indicador = 'pib_indice';

DELETE FROM indicadores.indicador WHERE codigo = 'pib_indice';
