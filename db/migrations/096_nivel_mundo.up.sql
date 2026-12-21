-- Nivel `mundo` (096): el dato que no es de ningun pais.
--
-- POR QUE. El WEO publica ~65 precios de materias primas (Brent, trigo, cobre...)
-- e indices de precios por grupo. No tienen pais: son un unico numero por anio para
-- todo el planeta, y el FMI los cuelga del agregado `G001` (World). Hasta ahora
-- `ImfSource.admitir` tiraba todo lo que no fuera un pais de `world.country`, asi
-- que no habia sitio donde guardarlos. Es decision del usuario (2026-10-02):
-- entran como una ubicacion «Mundo».
--
-- FORMA. Igual que `nacional` para Espana: un nivel sin geometria con UNA sola
-- ubicacion, codigo `WLD` (ISO 3166 no lo define; es el que usan el Banco Mundial
-- y el propio FMI en sus ficheros). `codigo_ine` no es NULL -- el CHECK
-- `observacion_check` solo lo permite para `nacional` -- para que una futura
-- ubicacion supranacional (UE, OCDE) quepa en el mismo nivel con su codigo.
--
-- NO CAMBIA NINGUN DATO SERVIDO: ninguna serie es hoy de nivel `mundo`.

ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT fuente_serie_nivel_check;
ALTER TABLE indicadores.fuente_serie ADD CONSTRAINT fuente_serie_nivel_check
    CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'mundo', 'desconocido'));

ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_nivel_check;
ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_nivel_check
    CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'mundo'));

COMMENT ON COLUMN indicadores.observacion.codigo_ine IS
    'Código del territorio: NULL=nacional; INE 2/2/5 díg para ccaa/provincia/municipio; '
    'ISO 3166-1 alpha-3 para nivel pais (join a world.country.iso_a3); WLD para nivel mundo.';

-- ── Codigos de los precios mundiales (76) ─────────────────────────────
-- Un codigo por materia prima, igual que cada funcion COFOG tiene el suyo: el Brent y el
-- trigo no son dos expresiones de un mismo numero. Todos NO agregables (un precio no se
-- suma) y solo en nivel `mundo`. Los indices son 2016=100.
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('precio_petroleo_brent', 'Precio: Petróleo Brent', 'US$ por barril',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_petroleo_wti', 'Precio: Petróleo WTI', 'US$ por barril',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_petroleo_dubai', 'Precio: Petróleo Dubái', 'US$ por barril',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_petroleo_medio', 'Precio: Petróleo, media de Brent, WTI y Dubái', 'US$ por barril',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_gas_natural_europa', 'Precio: Gas natural, Europa', 'US$ por millón de BTU',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_gas_natural_eeuu', 'Precio: Gas natural, EE. UU. (Henry Hub)', 'US$ por millón de BTU',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_gnl_asia', 'Precio: Gas natural licuado, Asia', 'US$ por millón de BTU',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_carbon_australia', 'Precio: Carbón, Australia', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_carbon_sudafrica', 'Precio: Carbón, Sudáfrica', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_uranio', 'Precio: Uranio', 'US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_aluminio', 'Precio: Aluminio', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_cobre', 'Precio: Cobre', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_mineral_hierro', 'Precio: Mineral de hierro', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_plomo', 'Precio: Plomo', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_niquel', 'Precio: Níquel', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_estano', 'Precio: Estaño', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_zinc', 'Precio: Zinc', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_trigo', 'Precio: Trigo', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_maiz', 'Precio: Maíz', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_arroz', 'Precio: Arroz, Tailandia', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_cebada', 'Precio: Cebada', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_soja', 'Precio: Soja', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_harina_soja', 'Precio: Harina de soja', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_aceite_soja', 'Precio: Aceite de soja', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_aceite_palma', 'Precio: Aceite de palma', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_aceite_colza', 'Precio: Aceite de colza', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_aceite_girasol', 'Precio: Aceite de girasol', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_aceite_oliva', 'Precio: Aceite de oliva', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_cacahuete', 'Precio: Cacahuete', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_harina_pescado', 'Precio: Harina de pescado', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_salmon', 'Precio: Pescado (salmón)', 'US$ por kilo',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_gamba', 'Precio: Gamba', 'US$ por kilo',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_vacuno', 'Precio: Carne de vacuno', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_cordero', 'Precio: Carne de cordero', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_porcino', 'Precio: Carne de porcino', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_pollo', 'Precio: Carne de pollo', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_platano', 'Precio: Plátano', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_naranja', 'Precio: Naranja', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_cacao', 'Precio: Cacao', 'US$ por tonelada métrica',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_cafe_arabica', 'Precio: Café arábica', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_cafe_robusta', 'Precio: Café robusta', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_te', 'Precio: Té, Kenia', 'centavos de US$ por kilo',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_azucar_mundial', 'Precio: Azúcar, mercado mundial', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_azucar_eeuu', 'Precio: Azúcar, importación EE. UU.', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_algodon', 'Precio: Algodón', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_caucho', 'Precio: Caucho', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_pieles', 'Precio: Pieles', 'centavos de US$ por libra',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_lana_gruesa', 'Precio: Lana gruesa', 'centavos de US$ por kilo',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_lana_fina', 'Precio: Lana fina', 'centavos de US$ por kilo',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_troncos_blandos', 'Precio: Troncos de madera blanda', 'US$ por metro cúbico',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_troncos_duros', 'Precio: Troncos de madera dura', 'US$ por metro cúbico',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_madera_aserrada_blanda', 'Precio: Madera aserrada blanda', 'US$ por metro cúbico',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('precio_madera_aserrada_dura', 'Precio: Madera aserrada dura', 'US$ por metro cúbico',
     'Precio internacional de referencia, media anual, con proyecciones (FMI WEO; serie del PCPS). Solo nivel mundo. Precio de mercado recopilado por el FMI (PCPS) de terceros (bolsas, Refinitiv, Bloomberg, Banco Mundial…). NO agregable.'),
    ('indice_precios_materias_primas', 'Índice de precios: todas las materias primas', 'índice 2016=100',
     'Indice de precios de todas las materias primas, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_no_combustibles', 'Índice de precios: materias primas no combustibles', 'índice 2016=100',
     'Indice de precios de materias primas no combustibles, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_energia', 'Índice de precios: energía', 'índice 2016=100',
     'Indice de precios de energía, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_petroleo', 'Índice de precios: petróleo', 'índice 2016=100',
     'Indice de precios de petróleo, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_gas_natural', 'Índice de precios: gas natural', 'índice 2016=100',
     'Indice de precios de gas natural, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_carbon', 'Índice de precios: carbón', 'índice 2016=100',
     'Indice de precios de carbón, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_metales', 'Índice de precios: metales', 'índice 2016=100',
     'Indice de precios de metales, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_materiales_industriales', 'Índice de precios: materiales industriales', 'índice 2016=100',
     'Indice de precios de materiales industriales, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_alimentos_bebidas', 'Índice de precios: alimentos y bebidas', 'índice 2016=100',
     'Indice de precios de alimentos y bebidas, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_alimentos', 'Índice de precios: alimentos', 'índice 2016=100',
     'Indice de precios de alimentos, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_bebidas', 'Índice de precios: bebidas', 'índice 2016=100',
     'Indice de precios de bebidas, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_cereales', 'Índice de precios: cereales', 'índice 2016=100',
     'Indice de precios de cereales, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_aceites_vegetales', 'Índice de precios: aceites vegetales', 'índice 2016=100',
     'Indice de precios de aceites vegetales, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_carne', 'Índice de precios: carne', 'índice 2016=100',
     'Indice de precios de carne, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_pescado_marisco', 'Índice de precios: pescado y marisco', 'índice 2016=100',
     'Indice de precios de pescado y marisco, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_azucar', 'Índice de precios: azúcar', 'índice 2016=100',
     'Indice de precios de azúcar, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_cafe', 'Índice de precios: café', 'índice 2016=100',
     'Indice de precios de café, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_materias_agricolas', 'Índice de precios: materias primas agrícolas', 'índice 2016=100',
     'Indice de precios de materias primas agrícolas, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_madera', 'Índice de precios: madera', 'índice 2016=100',
     'Indice de precios de madera, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_madera_dura', 'Índice de precios: madera dura', 'índice 2016=100',
     'Indice de precios de madera dura, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_madera_blanda', 'Índice de precios: madera blanda', 'índice 2016=100',
     'Indice de precios de madera blanda, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('indice_precios_lana', 'Índice de precios: lana', 'índice 2016=100',
     'Indice de precios de lana, 2016=100, ponderado por comercio mundial (FMI WEO; PCPS). Solo nivel mundo. NO agregable.'),
    ('comercio_mundial_volumen_var', 'Comercio mundial: variación en volumen', '%',
     'Variacion anual del volumen del comercio mundial de bienes y servicios (FMI WEO). Solo nivel mundo.')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('precio_petroleo_brent', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_petroleo_wti', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_petroleo_dubai', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_petroleo_medio', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_gas_natural_europa', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_gas_natural_eeuu', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_gnl_asia', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_carbon_australia', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_carbon_sudafrica', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_uranio', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_aluminio', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_cobre', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_mineral_hierro', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_plomo', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_niquel', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_estano', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_zinc', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_trigo', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_maiz', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_arroz', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_cebada', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_soja', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_harina_soja', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_aceite_soja', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_aceite_palma', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_aceite_colza', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_aceite_girasol', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_aceite_oliva', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_cacahuete', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_harina_pescado', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_salmon', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_gamba', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_vacuno', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_cordero', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_porcino', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_pollo', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_platano', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_naranja', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_cacao', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_cafe_arabica', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_cafe_robusta', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_te', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_azucar_mundial', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_azucar_eeuu', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_algodon', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_caucho', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_pieles', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_lana_gruesa', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_lana_fina', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_troncos_blandos', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_troncos_duros', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_madera_aserrada_blanda', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('precio_madera_aserrada_dura', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_materias_primas', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_no_combustibles', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_energia', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_petroleo', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_gas_natural', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_carbon', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_metales', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_materiales_industriales', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_alimentos_bebidas', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_alimentos', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_bebidas', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_cereales', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_aceites_vegetales', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_carne', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_pescado_marisco', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_azucar', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_cafe', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_materias_agricolas', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_madera', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_madera_dura', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_madera_blanda', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('indice_precios_lana', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.'),
        ('comercio_mundial_volumen_var', 'mundo', 1::smallint, 'imf_weo', 'Unico proveedor.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
ON CONFLICT DO NOTHING;

DO $$
DECLARE n integer;
BEGIN
    PERFORM 1 FROM pg_constraint
     WHERE conname = 'observacion_nivel_check'
       AND pg_get_constraintdef(oid) LIKE '%mundo%';
    ASSERT FOUND, 'observacion_nivel_check debe admitir mundo';
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE nivel = 'mundo' AND prioridad = 1 AND dataset = 'imf_weo';
    ASSERT n = 76, 'Migracion 096: cada precio mundial debe tener su titular (imf_weo), hay ' || n;
END $$;
