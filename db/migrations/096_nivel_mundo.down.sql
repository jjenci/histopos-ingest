-- Deshace la 096: borra lo de nivel `mundo` y vuelve a cerrar el CHECK.

DELETE FROM indicadores.observacion WHERE nivel = 'mundo';
DELETE FROM indicadores.fuente_serie WHERE nivel = 'mundo';

DELETE FROM indicadores.preferencia_dato WHERE nivel = 'mundo';
DELETE FROM indicadores.indicador WHERE codigo IN (
    'precio_petroleo_brent',
    'precio_petroleo_wti',
    'precio_petroleo_dubai',
    'precio_petroleo_medio',
    'precio_gas_natural_europa',
    'precio_gas_natural_eeuu',
    'precio_gnl_asia',
    'precio_carbon_australia',
    'precio_carbon_sudafrica',
    'precio_uranio',
    'precio_aluminio',
    'precio_cobre',
    'precio_mineral_hierro',
    'precio_plomo',
    'precio_niquel',
    'precio_estano',
    'precio_zinc',
    'precio_trigo',
    'precio_maiz',
    'precio_arroz',
    'precio_cebada',
    'precio_soja',
    'precio_harina_soja',
    'precio_aceite_soja',
    'precio_aceite_palma',
    'precio_aceite_colza',
    'precio_aceite_girasol',
    'precio_aceite_oliva',
    'precio_cacahuete',
    'precio_harina_pescado',
    'precio_salmon',
    'precio_gamba',
    'precio_vacuno',
    'precio_cordero',
    'precio_porcino',
    'precio_pollo',
    'precio_platano',
    'precio_naranja',
    'precio_cacao',
    'precio_cafe_arabica',
    'precio_cafe_robusta',
    'precio_te',
    'precio_azucar_mundial',
    'precio_azucar_eeuu',
    'precio_algodon',
    'precio_caucho',
    'precio_pieles',
    'precio_lana_gruesa',
    'precio_lana_fina',
    'precio_troncos_blandos',
    'precio_troncos_duros',
    'precio_madera_aserrada_blanda',
    'precio_madera_aserrada_dura',
    'indice_precios_materias_primas',
    'indice_precios_no_combustibles',
    'indice_precios_energia',
    'indice_precios_petroleo',
    'indice_precios_gas_natural',
    'indice_precios_carbon',
    'indice_precios_metales',
    'indice_precios_materiales_industriales',
    'indice_precios_alimentos_bebidas',
    'indice_precios_alimentos',
    'indice_precios_bebidas',
    'indice_precios_cereales',
    'indice_precios_aceites_vegetales',
    'indice_precios_carne',
    'indice_precios_pescado_marisco',
    'indice_precios_azucar',
    'indice_precios_cafe',
    'indice_precios_materias_agricolas',
    'indice_precios_madera',
    'indice_precios_madera_dura',
    'indice_precios_madera_blanda',
    'indice_precios_lana',
    'comercio_mundial_volumen_var'
);

ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_nivel_check;
ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_nivel_check
    CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio', 'pais'));

ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT fuente_serie_nivel_check;
ALTER TABLE indicadores.fuente_serie ADD CONSTRAINT fuente_serie_nivel_check
    CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'desconocido'));

COMMENT ON COLUMN indicadores.observacion.codigo_ine IS
    'Código del territorio: NULL=nacional; INE 2/2/5 díg para ccaa/provincia/municipio; '
    'ISO 3166-1 alpha-3 para nivel pais (join a world.country.iso_a3).';
