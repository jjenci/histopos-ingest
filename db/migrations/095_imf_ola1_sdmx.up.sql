-- Ola 1 del FMI (095): el WEO completo por la API SDMX y cuatro datasets nuevos del
-- portal de datos (IPC, tipos de cambio, gasto por funcion COFOG, acceso financiero).
--
-- POR QUE. El DataMapper (por donde entraba el FMI) solo expone 15 de los 145
-- indicadores del WEO y 14 datasets. La API SDMX de api.imf.org da el WEO entero y ~100
-- datasets, sin clave (medido 2026-10-02). Alcance de esta ola:
-- WEO completo + IPC + cambio + COFOG + FAS, solo anual; las materias primas
-- van en la 096 (nivel mundo).
--
-- WEO: MISMO source_id, OTRA VIA. `imf_weo_2026_04` pasa de `ImfSource` (DataMapper) a
-- `ImfSdmxSource`. Las series de pais conservan su `cod` ({CODIGO}.{ISO3}), asi que no se
-- duplica `fuente_serie`. Lo que SI cambia es la escala: SDMX da unidades (el PIB en
-- dolares, la poblacion en personas) y el DataMapper las daba en miles de millones y en
-- millones; los `factor_canonico` del catalogo se reescriben a la vez. El valor publicado
-- no cambia (comprobado tras reingerir).
--
-- 22 INDICADORES DEL WEO POR PAIS NUEVOS EN EL CATALOGO. Los demas del WEO o ya estaban,
-- o van en moneda nacional (no comparables en un mapa), o son indices de base nacional, o
-- el WEO publico SOLO los da para agregados (cuenta financiera, deuda externa, servicio de
-- la deuda, relacion de intercambio: 0 paises).
--
-- FUENTES NUEVAS SIN VINTAGE. CPI, ER, GFS_COFOG y FAS se republican casi a diario
-- (`PUBLICATION_DATE` del 1-2 de octubre): son flujos continuos, como Eurostat o el BdE,
-- y van con `vintage='continuo'`. El WEO si tiene ediciones y conserva el mes.
--
-- LICENCIA. La misma del resto del FMI («The Use of IMF Data», evidencia de la 079):
-- atribucion obligatoria, uso comercial con permiso. Se COPIA la evidencia ya capturada
-- (imf.org sigue dando 403 al VPS) y se anota la cita de fuente de cada dataset, que en
-- los cuatro nombra a autoridades nacionales.

-- ── 1. Codigos nuevos (29) ───────────────────────────────────────────────────
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('cuota_pib_mundial_ppa', 'Cuota del PIB mundial (PPA)', '% del PIB mundial',
     'Peso del PIB del pais en el PIB mundial, ambos en paridad de poder adquisitivo (FMI WEO). EXTENSIVA en sentido estricto: la suma de los paises da ~100. Agregar por suma.'),
    ('tasa_paro', 'Tasa de paro (definición nacional)', '% de la población activa',
     'Tasa de paro segun la definicion de cada oficina estadistica, recopilada por el FMI en el WEO, con proyecciones. NO es la tasa OIT armonizada (`tasa_paro_oit`): las definiciones cambian entre paises. INTENSIVA: media ponderada por poblacion activa (aproximacion: poblacion).'),
    ('empleo', 'Personas ocupadas', 'personas',
     'Numero de personas ocupadas (FMI WEO; solo 41 paises). EXTENSIVA: se suma.'),
    ('inflacion', 'Inflación (IPC, media anual)', '%',
     'Variacion anual del indice de precios al consumo, media del anio. Con proyecciones (WEO). No es el IPCA armonizado de Eurostat (`ipca_variacion_anual`). INTENSIVA: media ponderada por PIB (aproximacion; el peso exacto es el consumo de los hogares).'),
    ('inflacion_fin_periodo', 'Inflación (IPC, diciembre sobre diciembre)', '%',
     'Variacion del IPC entre el final de un anio y el del anterior (FMI WEO). INTENSIVA: media ponderada por PIB (aproximacion).'),
    ('formacion_bruta_capital', 'Formación bruta de capital (inversión)', '% del PIB',
     'Inversion total de la economia en porcentaje del PIB (FMI WEO). INTENSIVA: media ponderada por PIB.'),
    ('ahorro_nacional_bruto', 'Ahorro nacional bruto', '% del PIB',
     'Ahorro de la economia en porcentaje del PIB (FMI WEO). Ahorro menos inversion = saldo por cuenta corriente. INTENSIVA: media ponderada por PIB.'),
    ('brecha_produccion', 'Brecha de producción', '% del PIB potencial',
     'Diferencia entre el PIB efectivo y el potencial, en % del potencial (FMI WEO; 27 paises avanzados). Positiva = economia por encima de su capacidad. INTENSIVA: media ponderada por PIB.'),
    ('saldo_estructural', 'Saldo estructural', '% del PIB potencial',
     'Saldo fiscal corregido del ciclo y de medidas puntuales, en % del PIB potencial (FMI WEO). No es `saldo_ajustado_ciclo` (Fiscal Monitor), que no quita las medidas puntuales. INTENSIVA: media ponderada por PIB.'),
    ('saldo_cuenta_corriente', 'Saldo por cuenta corriente', '',
     'Exportaciones menos importaciones de bienes, servicios y rentas (FMI WEO). Dos formas: total en M US$ (EXTENSIVA, se suma) y % del PIB (INTENSIVA, media ponderada por PIB).'),
    ('exportaciones_volumen_var', 'Exportaciones de bienes y servicios: variación en volumen', '%',
     'Exportaciones de bienes y servicios: variación en volumen, tasa anual (FMI WEO). INTENSIVA: media ponderada por PIB (aproximacion; el peso exacto es el comercio de cada pais).'),
    ('importaciones_volumen_var', 'Importaciones de bienes y servicios: variación en volumen', '%',
     'Importaciones de bienes y servicios: variación en volumen, tasa anual (FMI WEO). INTENSIVA: media ponderada por PIB (aproximacion; el peso exacto es el comercio de cada pais).'),
    ('exportaciones_bienes_volumen_var', 'Exportaciones de bienes: variación en volumen', '%',
     'Exportaciones de bienes: variación en volumen, tasa anual (FMI WEO). INTENSIVA: media ponderada por PIB (aproximacion; el peso exacto es el comercio de cada pais).'),
    ('importaciones_bienes_volumen_var', 'Importaciones de bienes: variación en volumen', '%',
     'Importaciones de bienes: variación en volumen, tasa anual (FMI WEO). INTENSIVA: media ponderada por PIB (aproximacion; el peso exacto es el comercio de cada pais).'),
    ('tipo_cambio_usd', 'Tipo de cambio frente al dólar', 'moneda nacional por US$',
     'Unidades de moneda nacional por dolar estadounidense, media del anio (FMI, Exchange Rates). NO es comparable entre paises (cada uno en su moneda): sirve para series y conversiones, no para colorear el mapa. NO agregable.'),
    ('gasto_servicios_generales_pct_pib', 'Gasto público en servicios públicos generales', '% del PIB',
     'Gasto público en servicios públicos generales, gobierno general, % del PIB, clasificacion COFOG (FMI GFS). INTENSIVA: media ponderada por PIB.'),
    ('gasto_orden_publico_pct_pib', 'Gasto público en orden público y seguridad', '% del PIB',
     'Gasto público en orden público y seguridad, gobierno general, % del PIB, clasificacion COFOG (FMI GFS). INTENSIVA: media ponderada por PIB.'),
    ('gasto_asuntos_economicos_pct_pib', 'Gasto público en asuntos económicos', '% del PIB',
     'Gasto público en asuntos económicos, gobierno general, % del PIB, clasificacion COFOG (FMI GFS). INTENSIVA: media ponderada por PIB.'),
    ('gasto_medio_ambiente_pct_pib', 'Gasto público en protección del medio ambiente', '% del PIB',
     'Gasto público en protección del medio ambiente, gobierno general, % del PIB, clasificacion COFOG (FMI GFS). INTENSIVA: media ponderada por PIB.'),
    ('gasto_vivienda_pct_pib', 'Gasto público en vivienda y servicios comunitarios', '% del PIB',
     'Gasto público en vivienda y servicios comunitarios, gobierno general, % del PIB, clasificacion COFOG (FMI GFS). INTENSIVA: media ponderada por PIB.'),
    ('gasto_ocio_cultura_pct_pib', 'Gasto público en ocio, cultura y religión', '% del PIB',
     'Gasto público en ocio, cultura y religión, gobierno general, % del PIB, clasificacion COFOG (FMI GFS). INTENSIVA: media ponderada por PIB.'),
    ('gasto_proteccion_social_pct_pib', 'Gasto público en protección social', '% del PIB',
     'Gasto público en protección social, gobierno general, % del PIB, clasificacion COFOG (FMI GFS). INTENSIVA: media ponderada por PIB.'),
    ('oficinas_bancarias_100k_adultos', 'Oficinas de bancos comerciales por 100.000 adultos', 'por 100.000 adultos',
     'Oficinas de bancos comerciales por 100.000 adultos (FMI, Financial Access Survey). INTENSIVA: media ponderada por poblacion adulta (aproximacion: poblacion).'),
    ('cajeros_100k_adultos', 'Cajeros automáticos por 100.000 adultos', 'por 100.000 adultos',
     'Cajeros automáticos por 100.000 adultos (FMI, Financial Access Survey). INTENSIVA: media ponderada por poblacion adulta (aproximacion: poblacion).'),
    ('cuentas_deposito_1000_adultos', 'Cuentas de depósito en bancos comerciales por 1.000 adultos', 'por 1.000 adultos',
     'Cuentas de depósito en bancos comerciales por 1.000 adultos (FMI, Financial Access Survey). INTENSIVA: media ponderada por poblacion adulta (aproximacion: poblacion).'),
    ('prestatarios_1000_adultos', 'Prestatarios de bancos comerciales por 1.000 adultos', 'por 1.000 adultos',
     'Prestatarios de bancos comerciales por 1.000 adultos (FMI, Financial Access Survey). INTENSIVA: media ponderada por poblacion adulta (aproximacion: poblacion).'),
    ('cuentas_dinero_movil_1000_adultos', 'Cuentas activas de dinero móvil por 1.000 adultos', 'por 1.000 adultos',
     'Cuentas activas de dinero móvil por 1.000 adultos (FMI, Financial Access Survey). INTENSIVA: media ponderada por poblacion adulta (aproximacion: poblacion).'),
    ('depositos_bancarios_pct_pib', 'Depósitos en bancos comerciales', '% del PIB',
     'Depósitos en bancos comerciales (FMI, Financial Access Survey). INTENSIVA: media ponderada por PIB.'),
    ('prestamos_bancarios_pct_pib', 'Préstamos de bancos comerciales', '% del PIB',
     'Préstamos de bancos comerciales (FMI, Financial Access Survey). INTENSIVA: media ponderada por PIB.')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Fuentes, evidencia de licencia, dataset y edicion ─────────────────────
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES
    ('imf_cpi', 'Consumer Price Index (CPI)', 'paises', 'precios de consumo por pais', 'pais', 'International Monetary Fund',
     'https://data.imf.org/en/datasets/IMF.STA:CPI', 'api',
     'IMF Data - reutilizacion con atribucion al FMI; uso comercial con permiso', true, 'continua', 'API XML SDMX', 3,
     'Sembrada por la migracion 095. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('imf_er', 'Exchange Rates (ER)', 'paises', 'tipos de cambio oficiales por pais', 'pais', 'International Monetary Fund',
     'https://data.imf.org/en/datasets/IMF.STA:ER', 'api',
     'IMF Data - reutilizacion con atribucion al FMI; uso comercial con permiso', true, 'continua', 'API XML SDMX', 3,
     'Sembrada por la migracion 095. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('imf_gfs_cofog', 'GFS Government Expenditures by Function (COFOG)', 'paises', 'gasto publico por funcion COFOG por pais', 'pais', 'International Monetary Fund',
     'https://data.imf.org/en/datasets/IMF.STA:GFS_COFOG', 'api',
     'IMF Data - reutilizacion con atribucion al FMI; uso comercial con permiso', true, 'continua', 'API XML SDMX', 3,
     'Sembrada por la migracion 095. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('imf_fas', 'Financial Access Survey (FAS)', 'paises', 'acceso a servicios financieros por pais', 'pais', 'International Monetary Fund',
     'https://data.imf.org/en/datasets/IMF.STA:FAS', 'api',
     'IMF Data - reutilizacion con atribucion al FMI; uso comercial con permiso', true, 'continua', 'API XML SDMX', 3,
     'Sembrada por la migracion 095. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'imf_cpi', e.evidence_url, e.license_name, e.license_text,
       'Source: International Monetary Fund, Consumer Price Index (CPI), https://data.imf.org/en/datasets/IMF.STA:CPI',
       'agente-dev/migracion-095',
       e.metadata || jsonb_build_object('copiada_de', e.source_id,
           'terceros', 'El dataset cita como fuente: Country Authorities; OCDE; Eurostat; NSDP; IMF Staff Calculations. Los terminos del FMI cubren el dato publicado por el FMI; el aviso de terceros de esos mismos terminos aplica.')
  FROM raw.raw_license_evidence e
 WHERE e.id = (SELECT max(id) FROM raw.raw_license_evidence
                WHERE source_id = 'imf_weo_2026_04'
                  AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms')
   AND NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'imf_cpi');
INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'imf_er', e.evidence_url, e.license_name, e.license_text,
       'Source: International Monetary Fund, Exchange Rates (ER), https://data.imf.org/en/datasets/IMF.STA:ER',
       'agente-dev/migracion-095',
       e.metadata || jsonb_build_object('copiada_de', e.source_id,
           'terceros', 'El dataset cita como fuente: IMF staff, a partir de las autoridades nacionales. Los terminos del FMI cubren el dato publicado por el FMI; el aviso de terceros de esos mismos terminos aplica.')
  FROM raw.raw_license_evidence e
 WHERE e.id = (SELECT max(id) FROM raw.raw_license_evidence
                WHERE source_id = 'imf_weo_2026_04'
                  AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms')
   AND NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'imf_er');
INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'imf_gfs_cofog', e.evidence_url, e.license_name, e.license_text,
       'Source: International Monetary Fund, GFS Government Expenditures by Function (COFOG), https://data.imf.org/en/datasets/IMF.STA:GFS_COFOG',
       'agente-dev/migracion-095',
       e.metadata || jsonb_build_object('copiada_de', e.source_id,
           'terceros', 'El dataset cita como fuente: Country authorities, IMF Staff calculations. Los terminos del FMI cubren el dato publicado por el FMI; el aviso de terceros de esos mismos terminos aplica.')
  FROM raw.raw_license_evidence e
 WHERE e.id = (SELECT max(id) FROM raw.raw_license_evidence
                WHERE source_id = 'imf_weo_2026_04'
                  AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms')
   AND NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'imf_gfs_cofog');
INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'imf_fas', e.evidence_url, e.license_name, e.license_text,
       'Source: International Monetary Fund, Financial Access Survey (FAS), https://data.imf.org/en/datasets/IMF.STA:FAS',
       'agente-dev/migracion-095',
       e.metadata || jsonb_build_object('copiada_de', e.source_id,
           'terceros', 'El dataset cita como fuente: Country Authorities; IMF Staff Calculations. Los terminos del FMI cubren el dato publicado por el FMI; el aviso de terceros de esos mismos terminos aplica.')
  FROM raw.raw_license_evidence e
 WHERE e.id = (SELECT max(id) FROM raw.raw_license_evidence
                WHERE source_id = 'imf_weo_2026_04'
                  AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms')
   AND NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'imf_fas');

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('imf_cpi', 'Consumer Price Index (CPI)', 'International Monetary Fund',
     'Portal SDMX del FMI (IMF.STA:CPI), flujo continuo: el FMI republica el dataset casi a diario.', 3),
    ('imf_er', 'Exchange Rates (ER)', 'International Monetary Fund',
     'Portal SDMX del FMI (IMF.STA:ER), flujo continuo: el FMI republica el dataset casi a diario.', 3),
    ('imf_gfs_cofog', 'GFS Government Expenditures by Function (COFOG)', 'International Monetary Fund',
     'Portal SDMX del FMI (IMF.STA:GFS_COFOG), flujo continuo: el FMI republica el dataset casi a diario.', 3),
    ('imf_fas', 'Financial Access Survey (FAS)', 'International Monetary Fund',
     'Portal SDMX del FMI (IMF.STA:FAS), flujo continuo: el FMI republica el dataset casi a diario.', 3)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('imf_cpi', 'imf_cpi', 'continuo', NULL, 'vigente'),
    ('imf_er', 'imf_er', 'continuo', NULL, 'vigente'),
    ('imf_gfs_cofog', 'imf_gfs_cofog', 'continuo', NULL, 'vigente'),
    ('imf_fas', 'imf_fas', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- ── 3. Politica de dato ─────────────────────────────────────────────────────
-- `imf_weo` tiene dataset.prioridad 2 y el Fiscal Monitor 3: un codigo que el WEO empiece
-- a publicar SIN titular declarado pasaria al WEO en silencio. Por eso se declara el
-- titular de todo codigo compartido. Solo cuenta la fila de prioridad 1 (resolverFuente
-- toma UNA); las demas documentan la alternativa.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('deuda_publica_neta', 'pais', 1::smallint, 'imf_fm',
         'Titular declarado en la 095: el WEO publica lo mismo y ganaria por dataset.prioridad.'),
        ('deuda_publica_neta', 'pais', 2::smallint, 'imf_weo', 'Alternativa (WEO).'),
        ('crecimiento_pib_real', 'pais', 3::smallint, 'imf_weo', 'Alternativa con proyecciones (WEO).'),
        ('gasto_publico', 'pais', 2::smallint, 'imf_weo', 'Alternativa (WEO).'),
        ('ingresos_publicos', 'pais', 2::smallint, 'imf_weo', 'Alternativa (WEO).'),
        ('saldo_fiscal', 'pais', 3::smallint, 'imf_weo', 'Alternativa (WEO).'),
        ('saldo_primario', 'pais', 2::smallint, 'imf_weo', 'Alternativa (WEO).'),
        ('inflacion', 'pais', 1::smallint, 'imf_weo', 'El WEO trae proyecciones; el IPC del FMI es la serie larga.'),
        ('inflacion', 'pais', 2::smallint, 'imf_cpi', 'Alternativa historica (desde 1900 en algunos paises).'),
        ('tipo_cambio_usd', 'pais', 1::smallint, 'imf_er', 'Unico proveedor.'),
        ('gasto_educacion_pct_pib', 'pais', 3::smallint, 'imf_gfs_cofog', 'Alternativa COFOG (gobierno general).')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

-- Defensa y salud: Eurostat solo cubre 30 paises europeos y COFOG 193. Como el mapa lo
-- sirve UN dataset, con Eurostat de titular 160 paises se quedaban sin dato. El FMI toma
-- el COFOG europeo de Eurostat, asi que para la UE el dato es el mismo (comprobado tras
-- ingerir). COFOG pasa a titular y Eurostat a alternativa.
UPDATE indicadores.preferencia_dato
   SET prioridad = 2, nota = 'Alternativa: solo Europa. Titular COFOG del FMI desde la 095.'
 WHERE indicador IN ('gasto_defensa_pct_pib', 'gasto_salud_publico_pct_pib')
   AND nivel = 'pais' AND dataset = 'eurostat_dissemination' AND prioridad = 1;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, 'pais', 1::smallint, 'imf_gfs_cofog', 'Titular desde la 095: 193 paises frente a 30.'
  FROM (VALUES ('gasto_defensa_pct_pib'), ('gasto_salud_publico_pct_pib')) AS v(indicador)
ON CONFLICT DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT i.codigo, 'pais', 1::smallint,
       CASE WHEN i.codigo LIKE 'gasto\_%' THEN 'imf_gfs_cofog'
            WHEN i.codigo IN ('oficinas_bancarias_100k_adultos', 'cajeros_100k_adultos',
                              'cuentas_deposito_1000_adultos', 'prestatarios_1000_adultos',
                              'cuentas_dinero_movil_1000_adultos', 'depositos_bancarios_pct_pib',
                              'prestamos_bancarios_pct_pib') THEN 'imf_fas'
            WHEN i.codigo = 'tipo_cambio_usd' THEN 'imf_er'
            ELSE 'imf_weo' END,
       'Unico proveedor.'
  FROM indicadores.indicador i
 WHERE i.codigo IN (SELECT codigo FROM (VALUES
    ('cuota_pib_mundial_ppa'),
    ('tasa_paro'),
    ('empleo'),
    ('inflacion'),
    ('inflacion_fin_periodo'),
    ('formacion_bruta_capital'),
    ('ahorro_nacional_bruto'),
    ('brecha_produccion'),
    ('saldo_estructural'),
    ('saldo_cuenta_corriente'),
    ('exportaciones_volumen_var'),
    ('importaciones_volumen_var'),
    ('exportaciones_bienes_volumen_var'),
    ('importaciones_bienes_volumen_var'),
    ('tipo_cambio_usd'),
    ('gasto_servicios_generales_pct_pib'),
    ('gasto_orden_publico_pct_pib'),
    ('gasto_asuntos_economicos_pct_pib'),
    ('gasto_medio_ambiente_pct_pib'),
    ('gasto_vivienda_pct_pib'),
    ('gasto_ocio_cultura_pct_pib'),
    ('gasto_proteccion_social_pct_pib'),
    ('oficinas_bancarias_100k_adultos'),
    ('cajeros_100k_adultos'),
    ('cuentas_deposito_1000_adultos'),
    ('prestatarios_1000_adultos'),
    ('cuentas_dinero_movil_1000_adultos'),
    ('depositos_bancarios_pct_pib'),
    ('prestamos_bancarios_pct_pib')
       ) AS n(codigo))
   AND i.codigo NOT IN ('inflacion', 'tipo_cambio_usd')
ON CONFLICT DO NOTHING;

-- ── 4. Comprobaciones ───────────────────────────────────────────────────────
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE source_id IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas') AND estado = 'vigente';
    ASSERT n = 4, 'Migracion 095: se esperaban 4 ediciones vigentes, hay ' || n;

    SELECT count(*) INTO n FROM raw.raw_license_evidence
     WHERE source_id IN ('imf_cpi', 'imf_er', 'imf_gfs_cofog', 'imf_fas');
    ASSERT n = 4, 'Migracion 095: falta evidencia de licencia, hay ' || n;

    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE nivel = 'pais' AND prioridad = 1
       AND indicador IN ('gasto_defensa_pct_pib', 'gasto_salud_publico_pct_pib');
    ASSERT n = 2, 'Migracion 095: defensa y salud deben tener UN titular cada uno, hay ' || n;

    PERFORM 1 FROM indicadores.preferencia_dato
     WHERE indicador = 'deuda_publica_neta' AND nivel = 'pais' AND prioridad = 1 AND dataset = 'imf_fm';
    ASSERT FOUND, 'Migracion 095: deuda_publica_neta debe seguir en el Fiscal Monitor';
END $$;
