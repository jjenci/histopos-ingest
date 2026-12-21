-- Indicador de renta de los hogares (Atlas de Distribución de Renta, ADRH).
-- Es el dato económico oficial disponible a nivel MUNICIPIO (no existe PIB
-- municipal en España; la Contabilidad Regional llega solo a provincia/CCAA).
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('renta', 'Renta de los hogares', '€',
     'Renta neta/bruta media y mediana por persona y hogar (Atlas ADRH, INE)')
ON CONFLICT (codigo) DO NOTHING;
