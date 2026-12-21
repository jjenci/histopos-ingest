-- Deshace la 095. Las series del WEO que ya estaban (pib y poblacion) NO se borran: son
-- de antes de esta migracion; solo cambio por donde entran. Si se baja la 095 hay que
-- devolver tambien el catalogo y el adaptador del WEO al DataMapper (git), o la siguiente
-- ingesta del WEO aplicaria el factor del DataMapper a datos de SDMX.

-- Series y observaciones de lo que dio de alta la 095.
DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND (fs.source_id IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas')
        OR (fs.source_id = 'imf_weo_2026_04' AND fs.indicador NOT IN ('pib', 'poblacion')
            AND fs.nivel = 'pais'));
DELETE FROM indicadores.fuente_serie
 WHERE source_id IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas')
    OR (source_id = 'imf_weo_2026_04' AND indicador NOT IN ('pib', 'poblacion') AND nivel = 'pais');

-- Politica de dato: quitar lo nuevo y devolver defensa y salud a Eurostat.
DELETE FROM indicadores.preferencia_dato
 WHERE dataset IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas')
    OR (dataset = 'imf_weo' AND indicador NOT IN ('pib', 'poblacion'))
    OR (indicador = 'deuda_publica_neta' AND dataset = 'imf_fm' AND nivel = 'pais');
UPDATE indicadores.preferencia_dato
   SET prioridad = 1, nota = ''
 WHERE indicador IN ('gasto_defensa_pct_pib', 'gasto_salud_publico_pct_pib')
   AND nivel = 'pais' AND dataset = 'eurostat_dissemination' AND prioridad = 2;

DELETE FROM indicadores.dataset_version WHERE source_id IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas');
DELETE FROM indicadores.dataset WHERE codigo IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas');

UPDATE raw.raw_sources SET licencia_evidencia_id = NULL, licencia_clasificacion = NULL,
       ingestion_status = 'candidate'
 WHERE source_id IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas');
DELETE FROM raw.raw_license_evidence WHERE source_id IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas');
-- raw_sources/raw_documents se quedan: el raw lake es inmutable y su dueno es el CSV.

DELETE FROM indicadores.indicador i
 WHERE i.codigo IN (
    'cuota_pib_mundial_ppa', 'tasa_paro', 'empleo', 'inflacion', 'inflacion_fin_periodo',
    'formacion_bruta_capital', 'ahorro_nacional_bruto', 'brecha_produccion', 'saldo_estructural',
    'saldo_cuenta_corriente', 'exportaciones_volumen_var', 'importaciones_volumen_var',
    'exportaciones_bienes_volumen_var', 'importaciones_bienes_volumen_var', 'tipo_cambio_usd',
    'gasto_servicios_generales_pct_pib', 'gasto_orden_publico_pct_pib',
    'gasto_asuntos_economicos_pct_pib', 'gasto_medio_ambiente_pct_pib', 'gasto_vivienda_pct_pib',
    'gasto_ocio_cultura_pct_pib', 'gasto_proteccion_social_pct_pib',
    'oficinas_bancarias_100k_adultos', 'cajeros_100k_adultos', 'cuentas_deposito_1000_adultos',
    'prestatarios_1000_adultos', 'cuentas_dinero_movil_1000_adultos',
    'depositos_bancarios_pct_pib', 'prestamos_bancarios_pct_pib')
   AND NOT EXISTS (SELECT 1 FROM indicadores.fuente_serie fs WHERE fs.indicador = i.codigo);
