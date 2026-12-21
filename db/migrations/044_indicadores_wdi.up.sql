-- Taxonomia demografica y social del Banco Mundial (World Development Indicators).
--
-- POR QUE ESTA MIGRACION. El nivel `pais` tenia 198 paises con geometria y 23
-- indicadores, y los 23 eran macro-fiscales del FMI: el mapa mundial solo sabia
-- pintar dinero. El WDI usa la MISMA clave territorial (ISO alpha-3 -> join a
-- world.country.iso_a3), asi que entra sin tocar geometria ni modelo, y aporta el
-- eje demografico y social que faltaba.
--
-- 12 codigos nuevos para las 13 series catalogadas de `wb_wdi_2026_07`: la 13a es
-- SP.POP.TOTL, que reutiliza el `poblacion` existente y por eso no aparece aqui.
--
-- EXTENSIVO vs INTENSIVO (lo que gobierna como se agregan territorios, ver
-- INDICADOR_AGG en la app). De los 12, **uno solo es sumable**: `superficie`. Los
-- once restantes son tasas, porcentajes, medias o ratios: sumarlos produce una
-- cifra falsa que el usuario no tiene forma de detectar. El peso correcto de una
-- magnitud intensiva es SU DENOMINADOR, y por eso no todos comparten peso:
--
--   · % de poblacion y medias demograficas -> se ponderan por POBLACION.
--   · % del PIB                            -> se ponderan por PIB (precedente
--                                             exacto: los 17 codigos de la 036).
--   · densidad (habitantes / km2)          -> se pondera por SUPERFICIE, que es
--                                             su denominador. Ponderarla por
--                                             poblacion daria la "densidad media
--                                             experimentada", que es otra cosa.
--
-- NOTA SOBRE `tasa_paro_oit`: va como codigo propio y NO reutiliza `epa_tasa_paro`.
-- Aquel es la EPA del INE, con su metodologia (encuesta) y su nivel territorial
-- (ccaa); este es la estimacion modelizada de la OIT por pais. Mezclarlos repetiria
-- el choque que la migracion 035 deshizo en `pib`.
--
-- NOTA SOBRE `poblacion`: el WDI tambien la publica (SP.POP.TOTL, en personas, la
-- misma unidad canonica a la que el WEO se convierte con factor 1e6), asi que a
-- nivel `pais` pasan a servirla dos datasets. NO es ambiguo: la 043 ya fijo
-- `preferencia_dato('poblacion','pais') = imf_weo`, asi que el WDI queda como
-- alternativa explicita y el numero por defecto no cambia. Cambiar esa preferencia
-- (el WDI da la cifra exacta, 48.352.528; el WEO la redondea desde millones) es una
-- decision de politica de dato aparte, no un efecto colateral de esta migracion.

-- ── 1. Los 12 codigos nuevos ────────────────────────────────────────────────
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    -- EXTENSIVO (el unico sumable de la tanda)
    ('superficie', 'Superficie terrestre', 'km²',
     'Superficie de tierra firme: area total menos aguas interiores (Espana 499.697 km2, no los 505.990 del total). EXTENSIVA: se suma al agregar territorios. Es el denominador de `densidad`.'),
    -- INTENSIVOS ponderados por POBLACION
    ('esperanza_vida', 'Esperanza de vida al nacer', 'años',
     'Anios que viviria un recien nacido si se mantuvieran las tasas de mortalidad del anio. Ambos sexos. INTENSIVA: media ponderada por poblacion (aproximacion; la exacta pesaria por nacimientos).'),
    ('fecundidad', 'Tasa de fecundidad total', 'hijos por mujer',
     'Hijos por mujer con las tasas de fecundidad por edad del anio. INTENSIVA: media ponderada por poblacion (aproximacion; la exacta pesaria por mujeres en edad fertil).'),
    ('poblacion_65_mas_pct', 'Población de 65 años o más', '% de la población',
     'Porcentaje de la poblacion total con 65 anios o mas. INTENSIVA: media ponderada por poblacion, que ademas es EXACTA (el denominador del porcentaje es justo el peso).'),
    ('poblacion_urbana_pct', 'Población urbana', '% de la población',
     'Porcentaje de la poblacion que vive en areas urbanas segun la definicion de cada oficina nacional de estadistica. INTENSIVA: media ponderada por poblacion (exacta).'),
    ('uso_internet_pct', 'Personas que usan internet', '% de la población',
     'Porcentaje de individuos que han usado internet en los ultimos tres meses. INTENSIVA: media ponderada por poblacion (exacta).'),
    ('gini', 'Índice de Gini', 'índice 0-100',
     'Desigualdad en la distribucion de renta o consumo: 0 = igualdad perfecta, 100 = desigualdad maxima. Cobertura irregular (no todos los paises, no todos los anios). INTENSIVA: se promedia ponderando por poblacion, pero OJO, es una aproximacion grosera: el Gini de la union de dos territorios NO es la media de sus Gini (ignora la desigualdad ENTRE territorios, asi que la infraestima).'),
    ('tasa_paro_oit', 'Tasa de paro (OIT)', '% de la población activa',
     'Parados sobre poblacion activa, estimacion modelizada de la OIT. NO es `epa_tasa_paro` (EPA del INE, otra metodologia y otro nivel territorial). INTENSIVA: media ponderada por poblacion (aproximacion; la exacta pesaria por poblacion activa, que no esta publicada a este nivel).'),
    ('co2_per_capita', 'Emisiones de CO2 per cápita', 't per cápita',
     'Toneladas de CO2 por habitante, excluyendo LULUCF, con potenciales de calentamiento AR5. Serie `EN.GHG.CO2.PC.CE.AR5`: el codigo clasico `EN.ATM.CO2E.PC` esta muerto (devuelve sin datos). INTENSIVA: media ponderada por poblacion (exacta: da emisiones totales / poblacion total).'),
    -- INTENSIVOS ponderados por PIB (mismo criterio que los 17 codigos de la 036)
    ('gasto_educacion_pct_pib', 'Gasto público en educación', '% del PIB',
     'Gasto publico total en educacion como porcentaje del PIB. INTENSIVA: media ponderada por PIB, no por poblacion — un % del PIB se pondera por su denominador.'),
    ('gasto_sanitario_pct_pib', 'Gasto sanitario corriente', '% del PIB',
     'Gasto sanitario corriente (publico y privado) como porcentaje del PIB. INTENSIVA: media ponderada por PIB.'),
    -- INTENSIVO ponderado por SUPERFICIE (el primero del catalogo)
    ('densidad', 'Densidad de población', 'hab./km²',
     'Habitantes por km2 de superficie TERRESTRE, el mismo denominador que `superficie`, de modo que poblacion = superficie x densidad se cumple con factor 1. INTENSIVA: media ponderada por SUPERFICIE (su denominador), que da la densidad real de la union; ponderarla por poblacion daria la densidad media experimentada por un habitante, que es otra magnitud.')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Alta en el Gestor de datos activos ───────────────────────────────────
-- La 043 sembro `indicadores.dataset` / `dataset_version` como BACKFILL DE UNA SOLA
-- VEZ desde lo que ya hubiera en `raw.raw_sources`, y NINGUN codigo las crea
-- despues. Una fuente nueva que no se de de alta aqui queda a medias: ingiere y
-- publica datos, pero no aparece en el Gestor de datos activos y sus observaciones
-- salen de `v_observacion` con `dataset` a NULL.
--
-- ORDEN DE EJECUCION, que es el motivo del paso 2.a: `dataset_version.source_id`
-- tiene FK contra `raw.raw_sources`, que puebla `cli catalog-load` desde el CSV, no
-- una migracion. Si esta migracion se aplica ANTES del catalog-load (el caso normal
-- en una BD limpia), la fila de la fuente todavia no existe y el alta se perderia en
-- silencio. Por eso se siembra aqui una fila MINIMA con ON CONFLICT DO NOTHING: si
-- el catalog-load ya paso, esto no toca nada; si no ha pasado, deja el gancho y el
-- catalog-load posterior la actualiza (hace ON CONFLICT DO UPDATE con el CSV, que
-- sigue siendo la fuente de verdad del catalogo).
--
-- Queda en `ingestion_status='candidate'`: activarla es decision de la seccion
-- /ingesta, no de una migracion.

-- 2.a Gancho de la fuente (idempotente; el CSV manda)
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES (
    'wb_wdi_2026_07',
    'World Development Indicators (July 2026)',
    'desarrollo mundial y paises',
    'demografia salud educacion empleo desigualdad medio ambiente y superficie por pais',
    'pais',
    'World Bank',
    'https://datatopics.worldbank.org/world-development-indicators/',
    'api',
    'CC-BY 4.0 con atribucion al World Bank (World Development Indicators)',
    true,
    'trimestral',
    'API JSON REST v2 paginada',
    2,
    'Sembrada por la migracion 044 para poder dar de alta el dataset. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;

-- 2.b El dataset (estable a traves de ediciones) y su edicion vigente.
-- El codigo del dataset sigue la convencion que fijo el backfill de la 043:
-- el source_id sin el sufijo de vintage (`wb_wdi_2026_07` -> `wb_wdi`).
INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad)
VALUES (
    'wb_wdi',
    'World Development Indicators',
    'World Bank',
    'Compilacion de referencia de indicadores de desarrollo por pais (demografia, salud, educacion, empleo, desigualdad, medio ambiente). API v2 abierta, sin clave, con licencia CC-BY 4.0.',
    2
)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado)
VALUES ('wb_wdi', 'wb_wdi_2026_07', '2026-07', DATE '2026-07-13', 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- 2.c El invariante "una sola edicion vigente por dataset" (ux_dataset_version_vigente)
-- es estructural, pero el indice unico PARCIAL no se puede comprobar leyendolo: se
-- comprueba contando. Si el alta hubiera chocado con una edicion vigente anterior,
-- el INSERT ya habria fallado; esto verifica ademas que el alta OCURRIO (el
-- ON CONFLICT podria haberla saltado en silencio).
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.dataset_version
     WHERE dataset = 'wb_wdi' AND estado = 'vigente';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 044: wb_wdi debe tener exactamente 1 edicion vigente, tiene %', n;
    END IF;
END $$;
