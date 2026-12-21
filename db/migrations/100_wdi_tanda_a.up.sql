-- Tanda A del WDI: series de origen Banco Mundial propio (100).
--
-- POR QUE. Tras normalizar el WDI (097-099), la ampliacion que el usuario eligio
-- (2026-10-02) es la de licencia limpia: series cuyo `sourceOrganization` en la
-- API es el propio Banco Mundial (Poverty and Inequality Platform, ICP, ESMAP) o
-- las cuentas nacionales que compila. Llenan huecos del mapa mundial que no
-- tenia ninguna fuente: pobreza, renta nacional, comercio exterior, estructura
-- sectorial, inversion, ahorro y electrificacion.
--
-- Cada concepto entra ya con dimensiones (097): la pobreza es UN indicador con
-- cuatro umbrales, el valor anadido UNO con cuatro sectores, la RNB y el
-- comercio con total y normalizado. Ningun codigo plano nuevo.
--
-- Las SERIES llegan por el CSV (`catalogs/series_catalog.csv`, notas con "(100)")
-- y `series-ingest --source wb_wdi_2026_07`. Aqui va lo que el CSV no puede
-- decir: los conceptos, su expresion por defecto y quien es su titular.
--
-- DOS CONCEPTOS YA EXISTEN por el WEO de la ola 1 del FMI (sesion paralela,
-- 2026-10-02): `formacion_bruta_capital` (NID_NGDP) y `ahorro_nacional_bruto`
-- (NGSD_NGDP), los dos % del PIB. El WDI entra como SEGUNDA fuente de esos codigos
-- -- no como codigos nuevos: dos codigos para un concepto es justo lo que la 098
-- deshace --, con el WEO de titular (trae proyecciones). Los INSERT van con ON
-- CONFLICT DO NOTHING para no depender del orden en que lleguen las dos ramas.
--
-- AGREGACION (web/lib/core/indicadores.ts): cada codigo tiene fila en
-- INDICADOR_AGG; la pobreza a lineas NACIONALES no se agrega (cada pais mide con
-- su propia vara).

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion, expresion_defecto) VALUES
 ('tasa_pobreza', 'Tasa de pobreza', '',
  'Porcentaje de la poblacion que vive por debajo de una linea de pobreza. Las tres '
  'internacionales (3,00, 4,20 y 8,30 $ diarios de PPA 2021) son comparables entre '
  'paises; las nacionales no. Banco Mundial, Poverty and Inequality Platform: sale de '
  'encuestas de hogares, asi que los anos son irregulares por pais.',
  '{"normalizacion":"pct_de_poblacion","umbral_pobreza":"3_00_ppa2021"}'),
 ('cuota_renta_decil_superior', 'Renta del 10 % más rico', '% de la renta',
  'Participacion del 10 % de mayor renta (o consumo) en el total. Banco Mundial, PIP. '
  'No se agrega: la cuota de una union depende de la distribucion conjunta.',
  '{}'),
 ('rnb', 'Renta nacional bruta', '',
  'PIB mas las rentas netas recibidas del exterior. La expresion de referencia es la '
  'per capita por el metodo Atlas, con la que el Banco Mundial clasifica a los paises '
  'por nivel de renta.',
  '{"normalizacion":"per_capita","conversion":"atlas","precios":"corrientes","moneda":"USD"}'),
 ('exportaciones', 'Exportaciones de bienes y servicios', '',
  'Valor de los bienes y servicios vendidos al resto del mundo (cuentas nacionales).',
  '{"normalizacion":"pct_del_pib"}'),
 ('importaciones', 'Importaciones de bienes y servicios', '',
  'Valor de los bienes y servicios comprados al resto del mundo (cuentas nacionales).',
  '{"normalizacion":"pct_del_pib"}'),
 ('apertura_comercial', 'Apertura comercial', '',
  'Exportaciones mas importaciones sobre el PIB. Puede superar el 100 % en economias '
  'pequenas y de reexportacion.',
  '{"normalizacion":"pct_del_pib"}'),
 ('valor_anadido', 'Valor añadido por sector', '',
  'Peso de cada rama de actividad en el PIB: agricultura, industria (con la '
  'construccion), manufactura (parte de la industria) y servicios.',
  '{"normalizacion":"pct_del_pib","sector":"industria"}'),
 ('formacion_bruta_capital', 'Formación bruta de capital', '% del PIB',
  'Inversion: formacion bruta de capital fijo mas variacion de existencias.',
  '{"normalizacion":"pct_del_pib"}'),
 ('ahorro_nacional_bruto', 'Ahorro nacional bruto', '% del PIB',
  'Renta nacional bruta menos consumo final, mas transferencias netas, en % del PIB.',
  '{"normalizacion":"pct_del_pib"}'),
 ('acceso_electricidad', 'Acceso a la electricidad', '',
  'Porcentaje de la poblacion con acceso a la electricidad (ODS 7.1.1, base de '
  'electrificacion de ESMAP).',
  '{"normalizacion":"pct_de_poblacion"}')
ON CONFLICT (codigo) DO NOTHING;

-- Si el codigo ya existia (los dos del WEO), su expresion por defecto se declara
-- igual: las series de las dos fuentes van en `pct_del_pib`.
UPDATE indicadores.indicador
   SET expresion_defecto = '{"normalizacion":"pct_del_pib"}'
 WHERE codigo IN ('formacion_bruta_capital', 'ahorro_nacional_bruto')
   AND expresion_defecto = '{}'::jsonb;

-- Titular a nivel pais. En ocho el WDI es el unico proveedor y basta el comodin
-- `{}`; en los dos del WEO entra de segundo.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota)
SELECT c, 'pais', 1, 'wb_wdi', '{}'::jsonb, 'Unico proveedor a nivel pais (100).'
  FROM unnest(ARRAY['tasa_pobreza', 'cuota_renta_decil_superior', 'rnb', 'exportaciones',
                    'importaciones', 'apertura_comercial', 'valor_anadido',
                    'acceso_electricidad']) AS c
ON CONFLICT DO NOTHING;
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota)
SELECT c, 'pais', 2, 'wb_wdi', '{}'::jsonb, 'Segunda fuente tras el WEO (100).'
  FROM unnest(ARRAY['formacion_bruta_capital', 'ahorro_nacional_bruto']) AS c
ON CONFLICT DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo IN ('tasa_pobreza', 'cuota_renta_decil_superior', 'rnb', 'exportaciones',
                      'importaciones', 'apertura_comercial', 'valor_anadido',
                      'formacion_bruta_capital', 'ahorro_nacional_bruto', 'acceso_electricidad');
    ASSERT n = 10, 'se esperaban 10 indicadores de la tanda A, hay ' || n;
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE nota IN ('Unico proveedor a nivel pais (100).', 'Segunda fuente tras el WEO (100).');
    ASSERT n = 10, 'se esperaban 10 preferencias del WDI, hay ' || n;
END $$;
