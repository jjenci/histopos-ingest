-- Maddison Project Database 2023: PIB per capita real y poblacion desde el anio 1 dC.
--
-- POR QUE ESTA MIGRACION. El catalogo llega hoy hasta 1800 (Fiscal Policy Panel del FMI,
-- migracion 046) y casi todo lo demas empieza en 1950-1980. El MPD 2023 (GGDC, Universidad
-- de Groninga; DOI 10.34894/INZBF2, CC-BY 4.0) trae 169 paises con datos que arrancan en el
-- anio 1 dC. Medido sobre el fichero real el 2026-08-19: 21.366 valores de PIB per capita y
-- 17.875 de poblacion, y 166 de los 169 codigos ISO-3 casan con `world.country` (CSK, SUN y
-- YUG son estados historicos y los filtra el adaptador).
--
-- Es tambien la primera fuente que NO es una API: un XLSX publicado en Dataverse, localizado
-- por DOI y verificado contra el SHA-1 que declara el repositorio. Eso vive entero en
-- `sources/maddison.py`; en BD no cambia nada.
--
-- ── LAS DOS DECISIONES DE MODELADO ─────────────────────────────────────────────
--
-- 1. `pib_per_capita_ppa_2011` es un CODIGO NUEVO y no `pib_ppp_per_capita`.
--    El del FMI son dolares internacionales CORRIENTES (precios de cada anio); el de
--    Maddison son dolares CONSTANTES de 2011 con PPA de referencias multiples. Publicarlos
--    bajo el mismo codigo mezclaria precios corrientes con constantes en la misma serie:
--    el numero de 1900 y el de 2022 dejarian de ser comparables, que es justo lo unico
--    que este dato sirve para hacer. Ademas chocarian de unidad
--    (`pipeline.conflictos_de_unidad`), que es la salvaguarda que ya existe para esto.
--
-- 2. La poblacion entra como `poblacion_historica`, no como `poblacion`.
--    Es el mismo concepto y la misma unidad canonica (personas), asi que la tentacion es
--    reutilizar el codigo. No se hace por como funciona la aplicacion: los periodos que
--    ofrece el eje de tiempo de un indicador son la UNION de los de todas sus fuentes
--    (`getIndicadoresDisponibles`), mientras que el dato lo sirve UNA sola fuente elegida
--    por `preferencia_dato` (hoy el WEO a nivel pais, 1980-2031). Meter Maddison ahi
--    convertiria el eje de "poblacion" en 1 dC - 2031 para todo el mundo, con el mapa
--    vacio en el 97% de esos anios salvo que el usuario cambie de dataset a mano.
--    Con codigo propio, la serie larga esta disponible y no degrada la corta.
--
--    De regalo, `poblacion_historica` es el peso EXACTO de `pib_per_capita_ppa_2011` al
--    agregar territorios (misma fuente, mismos paises, mismos anios): Sigma(pib_pc x pob) /
--    Sigma(pob). El peso por defecto, `poblacion`, no llega mas alla de 1980.

-- ── 1. Los 2 codigos nuevos ────────────────────────────────────────────────────
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('pib_per_capita_ppa_2011', 'PIB per cápita real (dólares de 2011, PPA)', 'US$ de 2011 (PPA)',
     'PIB por habitante en dolares constantes de 2011 ajustados por paridad de poder adquisitivo (referencias multiples), del Maddison Project Database 2023. Comparable ENTRE paises y A LO LARGO DEL TIEMPO, que es lo que lo distingue de `pib_ppp_per_capita` (FMI, dolares internacionales corrientes). INTENSIVA: media ponderada por `poblacion_historica`, que es su denominador exacto.'),
    ('poblacion_historica', 'Población (estimación histórica)', 'personas',
     'Poblacion a mitad de anio estimada por el Maddison Project Database 2023, del anio 1 dC a 2022. Son ESTIMACIONES historicas reconstruidas, no recuentos censales: no sustituye a `poblacion` (INE, FMI, Banco Mundial) para anios recientes, sino que la extiende hacia atras. Se publica en personas (el fichero viene en miles). EXTENSIVA: se suma.')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Alta en el Gestor de datos activos ──────────────────────────────────────
-- Orden obligatorio: `raw_sources` -> `dataset` -> `dataset_version` -> `preferencia_dato`,
-- que es el de las FK (la 045 fallo al escribirla justo por invertir los dos ultimos).
--
-- La fuente se siembra aqui con ON CONFLICT DO NOTHING por el mismo motivo que en la 044:
-- `dataset_version.source_id` tiene FK contra `raw.raw_sources`, que puebla `catalog-load`
-- (no una migracion), asi que sin esta semilla el alta dependeria del orden en que se
-- ejecuten las dos cosas. El CSV `catalogs/phase1_spain_sources.csv` sigue mandando.
--
-- Queda en `ingestion_status='candidate'`: activarla es una decision operativa de la
-- seccion de ingesta, no de una migracion (mismo criterio que la 044 con el WDI).
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
)
SELECT * FROM (VALUES
    ('ggdc_mpd_2023', 'Maddison Project Database 2023', 'paises',
     'pib per capita real y poblacion por pais desde el anio 1 dC hasta 2022', 'pais',
     'Groningen Growth and Development Centre (University of Groningen)',
     'https://www.rug.nl/ggdc/historicaldevelopment/maddison/releases/maddison-project-database-2023',
     'download',
     'CC-BY 4.0 con atribucion a Bolt y Van Zanden (2024), Maddison Project Database version 2023',
     true, 'por release (cada 3-5 anios)', 'XLSX en Dataverse (DOI 10.34894/INZBF2)', 2,
     'Sembrada por la migracion 047. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
) AS v(source_id, name, entity_scope, data_scope, territorial_level, provider,
       official_url, access_method, license, attribution_required,
       update_frequency, raw_format, priority, notes)
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('ggdc_mpd', 'Maddison Project Database', 'Groningen Growth and Development Centre',
     'Reconstruccion historica del PIB per capita y la poblacion de 169 paises desde el anio 1 dC, mantenida por el GGDC (Universidad de Groninga) en la tradicion de Angus Maddison. Es la serie mas larga del catalogo con diferencia.', 3)
ON CONFLICT (codigo) DO NOTHING;

-- El vintage es el nombre de la RELEASE ('2023'), no un mes: el MPD se publica cada pocos
-- anios con DOI propio. `vigente_desde` es la fecha de publicacion en Dataverse, que es
-- posterior al nombre de la edicion (la 2023 se publico el 2024-04-26).
INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('ggdc_mpd', 'ggdc_mpd_2023', '2023', DATE '2024-04-26', 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- ── 3. Politica de dato ────────────────────────────────────────────────────────
-- Los dos codigos son exclusivos de esta fuente, asi que no habria conflicto que resolver.
-- Se escriben igualmente para que el ganador este DICHO y no dependa de `dataset.prioridad`
-- si manana otra fuente publica lo mismo (mismo criterio que la 046).
--
-- `poblacion` NO se toca: sigue siendo del INE / WEO / Eurostat segun el nivel. Maddison no
-- compite por ese codigo, que es justo el punto de la decision 2 de la cabecera.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('pib_per_capita_ppa_2011', 'pais', 1::smallint, 'ggdc_mpd', 'Unico proveedor.'),
        ('poblacion_historica', 'pais', 1::smallint, 'ggdc_mpd', 'Unico proveedor.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

-- ── 4. Comprobaciones ──────────────────────────────────────────────────────────
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo IN ('pib_per_capita_ppa_2011', 'poblacion_historica');
    IF n <> 2 THEN
        RAISE EXCEPTION 'Migracion 047: se esperaban 2 codigos nuevos, hay %', n;
    END IF;

    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE dataset = 'ggdc_mpd' AND estado = 'vigente';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 047: se esperaba 1 edicion vigente de ggdc_mpd, hay %', n;
    END IF;

    SELECT count(*) INTO n FROM indicadores.preferencia_dato WHERE dataset = 'ggdc_mpd';
    IF n <> 2 THEN
        RAISE EXCEPTION 'Migracion 047: se esperaban 2 filas de preferencia_dato, hay %', n;
    END IF;

    -- La razon de ser de la decision 2: si alguien publicase Maddison bajo `poblacion`, el
    -- eje de tiempo de ese indicador se iria al anio 1. Que la politica de `poblacion` siga
    -- sin apuntar a este dataset es parte del contrato de esta migracion.
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'poblacion' AND dataset = 'ggdc_mpd';
    IF n <> 0 THEN
        RAISE EXCEPTION 'Migracion 047: `poblacion` no debe apuntar a ggdc_mpd (hay % filas)', n;
    END IF;
END $$;
