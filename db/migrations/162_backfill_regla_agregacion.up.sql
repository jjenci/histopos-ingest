-- 162 · Regla de agregación y tipo de magnitud de cada indicador, como dato (fase 1, I2).
--
-- POR QUÉ. La 161 creó las columnas vacías; aquí se rellenan con la regla que la app
-- aplica hoy desde web/lib/core/indicadores.ts (`INDICADOR_AGG`, `PCT_PIB`, el prefijo de
-- precios `precio_*`/`indice_precios_*`, `PESO_DE_NORMALIZACION`, la regla de moneda=LCU y
-- `AGG_POR_EXPRESION`), sacada de la tabla dorada de agregación de la app (fila «sin
-- expresión» de cada código). El NOT NULL llega en la 164.
--
-- LO QUE CAMBIA A PROPÓSITO (decisión 4 del informe de generalización). 35 indicadores no
-- tenían fila y caían a la «suma» por defecto de la app:
--   · 21 sumaban POR ERROR (tasas, % del PIB, índices, medianas, tipos) y pasan a su regla:
--     12 en % del PIB → media ponderada por `pib` (heredando `frecuencia`); las 5 de V-Dem y
--     `competitividad` → no agregables, índice; `edad_mediana` y `tipo_cambio` → no
--     agregables, intensivas; `cuna_fiscal` → media ponderada por `poblacion`.
--   · 14 son totales (conteos, saldos) y siguen sumando, ahora con regla explícita.
-- Van anotados línea a línea.
--
-- MAGNITUD. suma → extensiva; media ponderada → intensiva; los no agregables, uno a uno:
-- índice (números índice, IDH y familia, innovación, corrupción, `indice_precios_*`, V-Dem,
-- competitividad), intensiva (tipos de interés y de cambio, `precio_*` mundiales,
-- `comercio_mundial_volumen_var`, `cuota_renta_decil_superior`, `edad_mediana`) o
-- extensiva (`deuda_pde`: un saldo en euros que no se agrega porque está consolidado).
--
-- PESO DEL PIB. Todo peso `pib` lleva `peso_hereda = {frecuencia}`: un % del PIB
-- trimestral se pondera por el PIB del mismo trimestre (sustituye a la regla de
-- `frecuencia` de `indicadorAgg`).
--
-- FORMA. Tres bloques canónicos, marcados `-- reglas-agregacion:<tabla>`, con una tupla por
-- línea y solo literales: los lee ingest/tests/test_catalogo_agregacion.py para
-- reconstruir el catálogo sin BD. Sin aserciones: producción puede tener indicadores dados
-- de alta desde /admin que aquí no están (quedan sin regla hasta que se la pongan); la
-- comprobación va en scripts/verify_agregacion.sql, antes de la 164.

-- reglas-agregacion:indicador
UPDATE indicadores.indicador AS i
   SET magnitud = r.magnitud,
       agregacion = r.agregacion,
       peso_indicador = r.peso_indicador,
       peso_dimensiones = r.peso_dimensiones::jsonb,
       peso_hereda = r.peso_hereda::text[]
  FROM (VALUES
    ('acceso_electricidad', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('ahorro_nacional_bruto', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('alfabetizacion', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('apertura_comercial', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('brecha_produccion', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('cajeros_100k_adultos', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('capacidad_electrica', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('co2', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('comercio_minorista_volumen', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('comercio_mundial_volumen_var', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('competitividad', 'indice', 'no_agregable', NULL, '{}', '{}'),  -- antes: suma por defecto
    ('conflictos_activos', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('consumo_electricidad', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('crecimiento_pib_real', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('credito_aapp_osr_bde', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('cuentas_deposito_1000_adultos', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('cuentas_dinero_movil_1000_adultos', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('cuna_fiscal', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),  -- antes: suma por defecto
    ('cuota_pib_mundial_ppa', 'extensiva', 'suma', NULL, '{}', '{}'),  -- cuota del total mundial: intensiva que suma; extensiva para no cambiar nada
    ('cuota_renta_decil_superior', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('defunciones', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('democracia_deliberativa_vdem', 'indice', 'no_agregable', NULL, '{}', '{}'),  -- antes: suma por defecto
    ('democracia_electoral_vdem', 'indice', 'no_agregable', NULL, '{}', '{}'),  -- antes: suma por defecto
    ('democracia_igualitaria_vdem', 'indice', 'no_agregable', NULL, '{}', '{}'),  -- antes: suma por defecto
    ('democracia_liberal_vdem', 'indice', 'no_agregable', NULL, '{}', '{}'),  -- antes: suma por defecto
    ('democracia_participativa_vdem', 'indice', 'no_agregable', NULL, '{}', '{}'),  -- antes: suma por defecto
    ('depositos_bancarios_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('deuda_empresas_no_financieras', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_empresas_no_financieras_prestamos_valores', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_externa', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('deuda_gobierno_central', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_hogares', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_hogares_prestamos_valores', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_pde', 'extensiva', 'no_agregable', NULL, '{}', '{}'),
    ('deuda_pde_pib', 'intensiva', 'media_ponderada', 'pib', '{"conversion": "ninguna", "moneda": "EUR", "normalizacion": "total", "precios": "corrientes"}', '{frecuencia}'),
    ('deuda_privada', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_privada_prestamos_valores', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_publica_bruta', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_publica_neta', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_sector_publico', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_sector_publico_no_financiero', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('deuda_viva_municipal', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('divorcios', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('edad_mediana', 'intensiva', 'no_agregable', NULL, '{}', '{}'),  -- antes: suma por defecto
    ('efectivos_aire', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('efectivos_armada', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('efectivos_ejercito', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('efectivos_militares', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('efectivos_otras_fuerzas', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('efectivos_paramilitares', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('emisiones_ch4', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('empleo', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('epa_tasa_actividad', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('epa_tasa_paro', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('esperanza_vida', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('exportaciones', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('exportaciones_bienes_volumen_var', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('exportaciones_volumen_var', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('fecundidad', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('formacion_bruta_capital', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('gasto_asuntos_economicos_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('gasto_defensa_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('gasto_educacion', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('gasto_medio_ambiente_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('gasto_militar_est', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('gasto_militar_pib_est', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('gasto_ocio_cultura_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('gasto_orden_publico_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('gasto_proteccion_social_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('gasto_publico', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('gasto_publico_primario', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('gasto_salud_publico_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('gasto_sanitario', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('gasto_servicios_generales_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('gasto_vivienda_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('generacion_electricidad', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('gini', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('idh', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('idh_ajustado_desigualdad', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('idh_presion_planetaria', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('importaciones', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('importaciones_bienes_volumen_var', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('importaciones_volumen_var', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('indice_desarrollo_genero', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_desigualdad_genero', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_innovacion_global', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_percepcion_corrupcion', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_aceites_vegetales', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_alimentos', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_alimentos_bebidas', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_azucar', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_bebidas', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_cafe', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_carbon', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_carne', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_cereales', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_energia', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_gas_natural', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_lana', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_madera', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_madera_blanda', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_madera_dura', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_materiales_industriales', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_materias_agricolas', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_materias_primas', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_metales', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_no_combustibles', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_pescado_marisco', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('indice_precios_petroleo', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('inflacion', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('inflacion_fin_periodo', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('ingresos_publicos', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('ingresos_tributarios', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('interes_demora_comercial', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('interes_demora_tributario', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('interes_legal_dinero', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('intereses_deuda_publica', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('ipc', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('ipca_variacion_anual', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('ipi', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('ipri', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('irph', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('irs', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('matriculaciones_turismos', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('matrimonios', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('mibor_1a', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('migracion_neta', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('migrantes_internacionales', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('mortalidad_bruta', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('muertes_combate', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('muertes_conflicto', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('nacimientos', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('natalidad_bruta', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('oficinas_bancarias_100k_adultos', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('paro_registrado', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('pib', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('poblacion', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('precio_aceite_colza', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_aceite_girasol', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_aceite_oliva', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_aceite_palma', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_aceite_soja', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_algodon', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_aluminio', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_arroz', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_azucar_eeuu', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_azucar_mundial', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_cacahuete', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_cacao', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_cafe_arabica', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_cafe_robusta', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_carbon_australia', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_carbon_sudafrica', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_carburante', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('precio_carburante_sin_impuestos', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('precio_caucho', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_cebada', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_cobre', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_cordero', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_electricidad_hogares', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('precio_electricidad_hogares_sin_impuestos', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('precio_estano', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_gamba', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_gas_natural_eeuu', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_gas_natural_europa', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_gnl_asia', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_harina_pescado', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_harina_soja', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_lana_fina', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_lana_gruesa', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_madera_aserrada_blanda', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_madera_aserrada_dura', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_maiz', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_mineral_hierro', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_naranja', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_niquel', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_petroleo_brent', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_petroleo_dubai', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_petroleo_medio', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_petroleo_wti', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_pieles', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_platano', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_plomo', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_pollo', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_porcino', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_salmon', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_soja', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_te', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_trigo', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_troncos_blandos', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_troncos_duros', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_uranio', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_vacuno', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('precio_zinc', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('prestamos_bancarios_pct_pib', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('prestatarios_1000_adultos', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('presupuesto', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('prima_riesgo', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('produccion_crudo', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('remesas_enviadas', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('remesas_recibidas', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('rendimiento_bono_10a', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('rendimiento_deuda_2_6a', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('renta', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('renta_disponible_hogares', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('renta_personal', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('reservas_internacionales', 'extensiva', 'suma', NULL, '{}', '{}'),  -- antes: suma por defecto; ahora explícita
    ('reservas_meses_importaciones', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('reservas_metrica_ara', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('reservas_sobre_deuda_corto_plazo', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('reservas_sobre_m2', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('rnb', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('salario_minimo', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('saldo_ajustado_ciclo', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('saldo_cuenta_corriente', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),  -- antes: suma por defecto
    ('saldo_estructural', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('saldo_exterior', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('saldo_fiscal', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('saldo_primario', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('saldo_primario_ajustado_ciclo', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('superficie', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('tasa_divorcios', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('tasa_nupcialidad', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('tasa_paro', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('tasa_paro_mensual', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('tasa_paro_oit', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('tasa_pobreza', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('tasa_riesgo_pobreza', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('tipo_cambio', 'intensiva', 'no_agregable', NULL, '{}', '{}'),  -- antes: suma por defecto
    ('tipo_cambio_eur', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('tipo_cambio_usd', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('tipo_interes', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('tipo_interes_oficial', 'intensiva', 'no_agregable', NULL, '{}', '{}'),
    ('tipo_interes_real_deuda', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}'),
    ('uso_internet_pct', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('valor_anadido', 'intensiva', 'media_ponderada', 'pib', '{}', '{frecuencia}')
  ) AS r (codigo, magnitud, agregacion, peso_indicador, peso_dimensiones, peso_hereda)
 WHERE i.codigo = r.codigo;

-- Regla por valor de eje (sustituye a `PESO_DE_NORMALIZACION` y a la regla de moneda=LCU).
-- El peso de cada normalización es su DENOMINADOR. moneda=LCU veta la agregación (sumar
-- monedas distintas no tiene unidad) y no implica magnitud.
-- reglas-agregacion:dimension_valor
UPDATE indicadores.dimension_valor AS v
   SET magnitud = r.magnitud,
       agregacion = r.agregacion,
       peso_indicador = r.peso_indicador,
       peso_dimensiones = r.peso_dimensiones::jsonb,
       peso_hereda = r.peso_hereda::text[]
  FROM (VALUES
    ('normalizacion', 'total', 'extensiva', 'suma', NULL, '{}', '{}'),
    ('normalizacion', 'per_capita', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}'),
    ('normalizacion', 'por_km2', 'intensiva', 'media_ponderada', 'superficie', '{}', '{}'),
    ('normalizacion', 'pct_del_pib', 'intensiva', 'media_ponderada', 'pib', '{"normalizacion": "total"}', '{frecuencia}'),
    ('normalizacion', 'pct_de_poblacion', 'intensiva', 'media_ponderada', 'poblacion', '{"normalizacion": "total"}', '{}'),
    ('normalizacion', 'indice', 'indice', 'no_agregable', NULL, '{}', '{}'),
    ('moneda', 'LCU', NULL, 'no_agregable', NULL, '{}', '{}')
  ) AS r (dimension, valor, magnitud, agregacion, peso_indicador, peso_dimensiones, peso_hereda)
 WHERE v.dimension = r.dimension AND v.valor = r.valor;

-- Regla por expresión (sustituye a `AGG_POR_EXPRESION`, en su orden): el PIB per cápita
-- de Maddison se pondera por la población histórica; la deuda PDE en % del PIB, por el PIB
-- regional en euros; la pobreza a líneas nacionales no se agrega; la esperanza de vida
-- por sexo, por la población de ese sexo.
-- reglas-agregacion:expresion
INSERT INTO indicadores.regla_agregacion_expresion
    (indicador, cuando, orden, agregacion, peso_indicador, peso_dimensiones, peso_hereda)
VALUES
    ('pib', '{"anyo_base": "2011", "conversion": "ppa", "normalizacion": "per_capita", "precios": "constantes"}', 1, 'media_ponderada', 'poblacion', '{"metodo": "estimacion_historica", "normalizacion": "total"}', '{}'),
    ('deuda_pde_pib', '{"normalizacion": "pct_del_pib"}', 2, 'media_ponderada', 'pib', '{"conversion": "ninguna", "moneda": "EUR", "normalizacion": "total", "precios": "corrientes"}', '{frecuencia}'),
    ('tasa_pobreza', '{"umbral_pobreza": "nacional"}', 3, 'no_agregable', NULL, '{}', '{}'),
    ('esperanza_vida', '{"sexo": "mujeres"}', 4, 'media_ponderada', 'poblacion', '{"normalizacion": "total", "sexo": "mujeres"}', '{}'),
    ('esperanza_vida', '{"sexo": "hombres"}', 5, 'media_ponderada', 'poblacion', '{"normalizacion": "total", "sexo": "hombres"}', '{}')
ON CONFLICT DO NOTHING;
