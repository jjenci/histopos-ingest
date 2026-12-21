-- Indicadores de PIB en paridad de poder adquisitivo (PPA / PPP).
-- Provienen del World Economic Outlook del FMI (GDP based on PPP y su per cápita),
-- expresados en dólares internacionales. Complementan a 'pib' y 'pib_per_capita'
-- (que en el WEO llegan en US$ corrientes; la unidad y la fuente distinguen la serie).
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('pib_ppp',            'PIB (PPA)',            'miles de millones int$',
     'PIB en paridad de poder adquisitivo (GDP based on PPP), dólares internacionales'),
    ('pib_ppp_per_capita', 'PIB per cápita (PPA)', 'int$',
     'PIB per cápita en paridad de poder adquisitivo (GDP per capita, PPP), dólares internacionales')
ON CONFLICT (codigo) DO NOTHING;
