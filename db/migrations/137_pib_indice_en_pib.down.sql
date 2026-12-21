-- Revierte la 137: el indice de volumen vuelve a su codigo `pib_indice`.
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('pib_indice', 'PIB (índice de volumen)', 'índice',
     'Índice de volumen encadenado del PIB. Mide evolución, no nivel: no es '
     'comparable ni agregable con el PIB absoluto en moneda (indicador `pib`).');

UPDATE indicadores.fuente_serie fs
   SET indicador      = 'pib_indice',
       dimensiones    = '{"precios": "encadenados"}',
       actualizado_en = now()
  FROM indicadores.indicador_alias a
 WHERE a.codigo_viejo = 'pib_indice'
   AND fs.indicador = a.codigo AND fs.dimensiones = a.dimensiones;

UPDATE indicadores.preferencia_dato p
   SET indicador = 'pib_indice', dimensiones = '{}'
  FROM indicadores.indicador_alias a
 WHERE a.codigo_viejo = 'pib_indice'
   AND p.indicador = a.codigo AND p.dimensiones = a.dimensiones;

DELETE FROM indicadores.indicador_alias WHERE codigo_viejo = 'pib_indice';
DELETE FROM indicadores.dimension_valor WHERE dimension = 'normalizacion' AND valor = 'indice';

UPDATE indicadores.indicador
   SET descripcion = 'Producto interior bruto a precios de mercado. Un solo '
                     'indicador cuyas formas de expresion son dimensiones '
                     'explicitas: normalizacion (total o per capita), conversion '
                     '(tipo de cambio de mercado o PPA), precios (corrientes o '
                     'constantes), ano base y moneda.'
 WHERE codigo = 'pib';

SELECT indicadores.refrescar_catalogo(false);
