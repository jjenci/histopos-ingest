-- El vocabulario de dimensiones pasa a ser la fuente de los textos de la app (145).
--
-- POR QUÉ. La web rotulaba cada expresión de un indicador («Per cápita · PPA ·
-- precios corrientes · int$») con una lista FIJA de ejes y un diccionario copiado a
-- mano de esta tabla (`web/lib/queries.ts`, ETIQUETA_DIMENSION). Cada eje nuevo se
-- olvidaba en la copia y desaparecía del rótulo en silencio: con `metodo` (138) la
-- población de Maddison se llamaba «Total», igual que la del INE, y con `referencia`
-- (143) dos PIB de Maddison salían con el mismo texto. Desde esta migración la web
-- lee `dimension` y `dimension_valor` y no guarda copia: un eje dado de alta aquí
-- sale rotulado sin tocar la app.
--
-- EL CONTRATO (lo que la web hace con cada columna):
--   · dimension.nombre          → rótulo del desplegable del eje («Conversión»).
--   · dimension.ausencia_abrev  → la opción «sin la clave» de ese desplegable
--                                 («ambos sexos», «fronteras actuales»). NUEVA.
--   · dimension.orden           → orden de los ejes en el rótulo y en el selector.
--   · dimension_valor.nombre    → opción del desplegable («Paridad de poder adquisitivo»).
--   · dimension_valor.abrev     → FRAGMENTO del rótulo compuesto («PPA»). Los textos
--                                 son exactamente los que la web ya imprimía, para
--                                 que ningún rótulo existente cambie.
--   · dimension_valor.orden     → orden de las opciones.
-- `ausencia` y `descripcion` siguen siendo documentación larga.
--
-- Hasta ahora `abrev` no lo leía nadie y sus textos eran abreviaturas de columna
-- («per cap.», «const.»); los nombres iban sin acentos («Metodo», «Ano base»).
-- Dar de alta un eje o un valor nuevo exige rellenar nombre, abrev y
-- ausencia_abrev: lo comprueba el ASSERT del final.
--
-- QUÉ NO HACE. No toca series, observaciones ni matviews: solo textos.

ALTER TABLE indicadores.dimension
    ADD COLUMN IF NOT EXISTS ausencia_abrev text NOT NULL DEFAULT '';

COMMENT ON COLUMN indicadores.dimension.nombre IS
    'Nombre del eje tal como lo enseña la app (rótulo del desplegable de la expresión).';
COMMENT ON COLUMN indicadores.dimension.ausencia_abrev IS
    'Texto corto de la AUSENCIA de la clave, como opción del selector de la app '
    '(«ambos sexos», «fronteras actuales»). `ausencia` es la explicación larga (145).';
COMMENT ON COLUMN indicadores.dimension_valor.nombre IS
    'Nombre del valor como opción del selector de la app («Paridad de poder adquisitivo»).';
COMMENT ON COLUMN indicadores.dimension_valor.abrev IS
    'Fragmento del rótulo compuesto de una expresión en la app («PPA», «precios '
    'corrientes»): «Per cápita · PPA · precios corrientes · int$» (145).';

-- ── 1. Ejes: nombre con acentos y texto corto de la ausencia ─────────────────
UPDATE indicadores.dimension d
   SET nombre = x.nombre, ausencia_abrev = x.ausencia_abrev
  FROM (VALUES
    ('normalizacion',  'Normalización',          'sin normalizar'),
    ('conversion',     'Conversión',             'no aplica'),
    ('precios',        'Precios',                'no aplica'),
    ('anyo_base',      'Año base',               'sin año base'),
    ('moneda',         'Moneda',                 'no aplica'),
    ('sexo',           'Sexo',                   'ambos sexos'),
    ('frecuencia',     'Frecuencia',             'principal'),
    ('grupo_edad',     'Grupo de edad',          'todas las edades'),
    ('zona',           'Zona',                   'urbana y rural'),
    ('umbral_pobreza', 'Umbral de pobreza',      'no aplica'),
    ('sector',         'Sector',                 'no aplica'),
    ('fuente_energia', 'Fuente de energía',      'todas las fuentes'),
    ('carburante',     'Carburante',             'no aplica'),
    ('metodo',         'Método',                 'estadística oficial'),
    ('referencia',     'Referencia territorial', 'fronteras actuales')
  ) AS x (clave, nombre, ausencia_abrev)
 WHERE d.clave = x.clave;

-- ── 2. Valores: nombre (opción) y abrev (fragmento del rótulo) ───────────────
UPDATE indicadores.dimension_valor v
   SET nombre = x.nombre, abrev = x.abrev
  FROM (VALUES
    ('normalizacion', 'total',            'Total',                          'Total'),
    ('normalizacion', 'per_capita',       'Per cápita',                     'Per cápita'),
    ('normalizacion', 'por_km2',          'Por km²',                        'Por km²'),
    ('normalizacion', 'pct_del_pib',      '% del PIB',                      '% del PIB'),
    ('normalizacion', 'pct_de_poblacion', '% de la población',              '% de la población'),
    ('normalizacion', 'indice',           'Índice de volumen',              'Índice de volumen'),

    ('conversion', 'mercado', 'Tipo de cambio de mercado',     'tipo de cambio de mercado'),
    ('conversion', 'ppa',     'Paridad de poder adquisitivo',  'PPA'),
    ('conversion', 'atlas',   'Método Atlas',                  'método Atlas'),
    ('conversion', 'ninguna', 'Sin convertir',                 'sin convertir'),

    ('precios', 'corrientes',  'Corrientes',  'precios corrientes'),
    ('precios', 'constantes',  'Constantes',  'precios constantes'),
    ('precios', 'encadenados', 'Encadenados', 'precios encadenados'),

    ('anyo_base', '2011',     '2011',            'base 2011'),
    ('anyo_base', '2015',     '2015',            'base 2015'),
    ('anyo_base', '2017',     '2017',            'base 2017'),
    ('anyo_base', '2021',     '2021',            'base 2021'),
    ('anyo_base', 'por_pais', 'Según el país',   'año base según el país'),

    ('moneda', 'USD',  'Dólar estadounidense (US$)', 'US$'),
    ('moneda', 'EUR',  'Euro (€)',                   '€'),
    ('moneda', 'int$', 'Dólar internacional (int$)', 'int$'),
    ('moneda', 'LCU',  'Moneda local',               'moneda local'),

    ('sexo', 'mujeres', 'Mujeres', 'mujeres'),
    ('sexo', 'hombres', 'Hombres', 'hombres'),

    ('frecuencia', 'mensual',    'Mensual',    'mensual'),
    ('frecuencia', 'trimestral', 'Trimestral', 'trimestral'),
    ('frecuencia', 'semestral',  'Semestral',  'semestral'),
    ('frecuencia', 'anual',      'Anual',      'anual'),
    ('frecuencia', 'semanal',    'Semanal',    'semanal'),

    ('grupo_edad', '0_14',   'De 0 a 14 años',  '0-14 años'),
    ('grupo_edad', '15_24',  'De 15 a 24 años', '15-24 años'),
    ('grupo_edad', '15_64',  'De 15 a 64 años', '15-64 años'),
    ('grupo_edad', '15_mas', '15 años o más',   '15 años o más'),
    ('grupo_edad', '65_mas', '65 años o más',   '65 años o más'),

    ('zona', 'urbana', 'Urbana', 'urbana'),
    ('zona', 'rural',  'Rural',  'rural'),

    ('umbral_pobreza', '3_00_ppa2021', '3,00 $ diarios (PPA 2021)', '3,00 $/día (PPA 2021)'),
    ('umbral_pobreza', '4_20_ppa2021', '4,20 $ diarios (PPA 2021)', '4,20 $/día (PPA 2021)'),
    ('umbral_pobreza', '8_30_ppa2021', '8,30 $ diarios (PPA 2021)', '8,30 $/día (PPA 2021)'),
    ('umbral_pobreza', 'nacional',     'Líneas nacionales',         'líneas nacionales'),

    ('sector', 'agricultura', 'Agricultura, silvicultura y pesca', 'agricultura'),
    ('sector', 'industria',   'Industria (incluida construcción)', 'industria'),
    ('sector', 'manufactura', 'Manufactura',                       'manufactura'),
    ('sector', 'servicios',   'Servicios',                         'servicios'),

    ('fuente_energia', 'carbon',           'Carbón',                     'carbón'),
    ('fuente_energia', 'gas',              'Gas natural',                'gas'),
    ('fuente_energia', 'petroleo',         'Petróleo',                   'petróleo'),
    ('fuente_energia', 'otros_fosiles',    'Otros fósiles',              'otros fósiles'),
    ('fuente_energia', 'nuclear',          'Nuclear',                    'nuclear'),
    ('fuente_energia', 'hidroelectrica',   'Hidroeléctrica',             'hidro'),
    ('fuente_energia', 'eolica',           'Eólica',                     'eólica'),
    ('fuente_energia', 'solar',            'Solar',                      'solar'),
    ('fuente_energia', 'bioenergia',       'Bioenergía',                 'bioenergía'),
    ('fuente_energia', 'geotermica',       'Geotérmica',                 'geotérmica'),
    ('fuente_energia', 'otras_renovables', 'Otras renovables',           'otras renovables'),
    ('fuente_energia', 'fosil',            'Total fósil (agregado)',     'total fósil'),
    ('fuente_energia', 'renovable',        'Total renovable (agregado)', 'total renovable'),
    ('fuente_energia', 'limpia',           'Total limpia (agregado)',    'total limpia'),

    ('carburante', 'gasolina_95',         'Gasolina 95',            'gasolina 95'),
    ('carburante', 'gasoleo_auto',        'Gasóleo de automoción',  'gasóleo'),
    ('carburante', 'gasoleo_calefaccion', 'Gasóleo de calefacción', 'gasóleo calef.'),

    ('metodo', 'estimacion_historica', 'Estimación histórica', 'estimación histórica'),

    ('referencia', 'epoca',  'Fronteras de la época',         'fronteras de la época'),
    ('referencia', 'agente', 'Dato institucional del agente', 'dato institucional')
  ) AS x (dimension, valor, nombre, abrev)
 WHERE v.dimension = x.dimension AND v.valor = x.valor;

-- ── 3. Nada queda sin texto ──────────────────────────────────────────────────
DO $$
DECLARE faltan text;
BEGIN
    SELECT string_agg(clave, ', ') INTO faltan
      FROM indicadores.dimension WHERE btrim(ausencia_abrev) = '';
    ASSERT faltan IS NULL, format('ejes sin ausencia_abrev: %s', faltan);

    SELECT string_agg(dimension || '=' || valor, ', ') INTO faltan
      FROM indicadores.dimension_valor WHERE btrim(abrev) = '';
    ASSERT faltan IS NULL, format('valores sin abrev: %s', faltan);

    SELECT string_agg(clave, ', ') INTO faltan
      FROM indicadores.dimension
     WHERE nombre IN ('Normalizacion', 'Conversion', 'Ano base', 'Metodo', 'Fuente de energia');
    ASSERT faltan IS NULL, format('ejes aún sin acentos: %s', faltan);
END $$;
