-- Datos regionales de Eurostat: el mapeo NUTS <-> INE y la taxonomia que trae.
--
-- POR QUE ESTA MIGRACION. Los niveles intermedios estaban casi vacios. Medido en la
-- BD de dev el 2026-08-13:
--
--   ccaa      -> epa_tasa_paro, SOLO 2023            (1.596 observaciones)
--   provincia -> poblacion, 1996-2021                (3.900 observaciones)
--
-- Es el hueco mas grande del proyecto: el mapa de Espana tiene geometria a cuatro
-- niveles y casi nada que pintar en dos de ellos. Eurostat los llena, y de paso
-- resuelve la limitacion anotada de que el PIB regional no esta en la API del INE.
--
-- La migracion aporta TRES cosas: el mapeo territorial (que es el grueso), los
-- codigos nuevos que hacen falta, y el alta de la fuente en el Gestor de datos
-- activos.

-- ── 1. El mapeo NUTS -> ubicacion ───────────────────────────────────────────
-- Va en la BD y no en un diccionario de Python porque es IDENTIDAD TERRITORIAL, no
-- configuracion de ingesta: es el equivalente de `world.country.iso_a3`, que es lo
-- que `preparar_ctx` ya carga de BD en las fuentes del FMI y del Banco Mundial.
--
-- MUCHOS-A-UNO a proposito (la PK es solo `nuts_code`). Hoy todo lo que se siembra
-- es 1:1, pero el dia que se resuelvan las islas (ver el punto 1.c) varios NUTS
-- apuntaran a la misma provincia y no habra que cambiar de estructura.
--
-- Sin FK contra `geo.comunidad_autonoma` / `geo.provincia`: `codigo_ine` significa
-- una cosa u otra segun el `nivel`, y una FK no puede apuntar a dos tablas. La
-- integridad se comprueba en el punto 1.d, que es donde se puede comprobar de
-- verdad: contra la tabla que corresponda a cada nivel.
CREATE TABLE geo.nuts_region (
    nuts_code  text PRIMARY KEY,
    -- Nivel de NUESTRO modelo al que pertenece la region, no el nivel NUTS.
    nivel      text NOT NULL CHECK (nivel IN ('ccaa', 'provincia')),
    codigo_ine text NOT NULL,
    CHECK (btrim(nuts_code) <> ''),
    CHECK (btrim(codigo_ine) <> '')
);

CREATE INDEX ix_nuts_region_ubicacion ON geo.nuts_region (nivel, codigo_ine);

COMMENT ON TABLE geo.nuts_region IS
    'Traduccion de codigo NUTS de Eurostat a ubicacion del modelo (nivel + codigo '
    'INE). Muchos-a-uno: varios NUTS pueden caer en la misma ubicacion. Lo que NO '
    'este aqui se filtra en la ingesta (otros paises, NUTS 1, Extra-Regio, islas).';

COMMENT ON COLUMN geo.nuts_region.codigo_ine IS
    'geo.comunidad_autonoma.codigo cuando nivel=ccaa; geo.provincia.codigo_ine '
    'cuando nivel=provincia.';

-- 1.a NUTS 2 -> comunidad autonoma. Limpio y 1:1: los 19 codigos NUTS 2 espanoles
-- reales contra las 19 CCAA reales. Ceuta (ES63) y Melilla (ES64) tienen codigo
-- propio. `ESZZ` (Extra-Regio) no se siembra: no es un territorio.
--
-- OJO: `geo.comunidad_autonoma` tiene una fila 20 ("Gibraltar. Territorio no
-- asociado a ninguna autonomia") que NO tiene NUTS y por eso no aparece aqui.
INSERT INTO geo.nuts_region (nuts_code, nivel, codigo_ine) VALUES
    ('ES11', 'ccaa', '12'),  -- Galicia
    ('ES12', 'ccaa', '03'),  -- Principado de Asturias
    ('ES13', 'ccaa', '06'),  -- Cantabria
    ('ES21', 'ccaa', '16'),  -- Pais Vasco
    ('ES22', 'ccaa', '15'),  -- Comunidad Foral de Navarra
    ('ES23', 'ccaa', '17'),  -- La Rioja
    ('ES24', 'ccaa', '02'),  -- Aragon
    ('ES30', 'ccaa', '13'),  -- Comunidad de Madrid
    ('ES41', 'ccaa', '07'),  -- Castilla y Leon
    ('ES42', 'ccaa', '08'),  -- Castilla-La Mancha
    ('ES43', 'ccaa', '11'),  -- Extremadura
    ('ES51', 'ccaa', '09'),  -- Cataluna
    ('ES52', 'ccaa', '10'),  -- Comunitat Valenciana
    ('ES53', 'ccaa', '04'),  -- Illes Balears
    ('ES61', 'ccaa', '01'),  -- Andalucia
    ('ES62', 'ccaa', '14'),  -- Region de Murcia
    ('ES63', 'ccaa', '18'),  -- Ciudad Autonoma de Ceuta
    ('ES64', 'ccaa', '19'),  -- Ciudad Autonoma de Melilla
    ('ES70', 'ccaa', '05');  -- Canarias

-- 1.b NUTS 3 -> provincia. 49 de las 52, y las 3 que faltan son islas (punto 1.c).
INSERT INTO geo.nuts_region (nuts_code, nivel, codigo_ine) VALUES
    ('ES111', 'provincia', '15'),  -- A Coruna
    ('ES112', 'provincia', '27'),  -- Lugo
    ('ES113', 'provincia', '32'),  -- Ourense
    ('ES114', 'provincia', '36'),  -- Pontevedra
    ('ES120', 'provincia', '33'),  -- Asturias
    ('ES130', 'provincia', '39'),  -- Cantabria
    ('ES211', 'provincia', '01'),  -- Araba/Alava
    ('ES212', 'provincia', '20'),  -- Gipuzkoa
    ('ES213', 'provincia', '48'),  -- Bizkaia
    ('ES220', 'provincia', '31'),  -- Navarra
    ('ES230', 'provincia', '26'),  -- La Rioja
    ('ES241', 'provincia', '22'),  -- Huesca
    ('ES242', 'provincia', '44'),  -- Teruel
    ('ES243', 'provincia', '50'),  -- Zaragoza
    ('ES300', 'provincia', '28'),  -- Madrid
    ('ES411', 'provincia', '05'),  -- Avila
    ('ES412', 'provincia', '09'),  -- Burgos
    ('ES413', 'provincia', '24'),  -- Leon
    ('ES414', 'provincia', '34'),  -- Palencia
    ('ES415', 'provincia', '37'),  -- Salamanca
    ('ES416', 'provincia', '40'),  -- Segovia
    ('ES417', 'provincia', '42'),  -- Soria
    ('ES418', 'provincia', '47'),  -- Valladolid
    ('ES419', 'provincia', '49'),  -- Zamora
    ('ES421', 'provincia', '02'),  -- Albacete
    ('ES422', 'provincia', '13'),  -- Ciudad Real
    ('ES423', 'provincia', '16'),  -- Cuenca
    ('ES424', 'provincia', '19'),  -- Guadalajara
    ('ES425', 'provincia', '45'),  -- Toledo
    ('ES431', 'provincia', '06'),  -- Badajoz
    ('ES432', 'provincia', '10'),  -- Caceres
    ('ES511', 'provincia', '08'),  -- Barcelona
    ('ES512', 'provincia', '17'),  -- Girona
    ('ES513', 'provincia', '25'),  -- Lleida
    ('ES514', 'provincia', '43'),  -- Tarragona
    ('ES521', 'provincia', '03'),  -- Alicante/Alacant
    ('ES522', 'provincia', '12'),  -- Castellon/Castello
    ('ES523', 'provincia', '46'),  -- Valencia/Valencia
    ('ES611', 'provincia', '04'),  -- Almeria
    ('ES612', 'provincia', '11'),  -- Cadiz
    ('ES613', 'provincia', '14'),  -- Cordoba
    ('ES614', 'provincia', '18'),  -- Granada
    ('ES615', 'provincia', '21'),  -- Huelva
    ('ES616', 'provincia', '23'),  -- Jaen
    ('ES617', 'provincia', '29'),  -- Malaga
    ('ES618', 'provincia', '41'),  -- Sevilla
    ('ES620', 'provincia', '30'),  -- Murcia
    ('ES630', 'provincia', '51'),  -- Ceuta
    ('ES640', 'provincia', '52');  -- Melilla

-- 1.c LAS TRES PROVINCIAS QUE SE QUEDAN FUERA, y por que.
--
-- Eurostat desagrega DOS archipielagos en islas en vez de en provincias:
--   Baleares -> ES531 Eivissa y Formentera, ES532 Mallorca, ES533 Menorca
--   Canarias -> ES703 El Hierro, ES704 Fuerteventura, ES705 Gran Canaria,
--               ES706 La Gomera, ES707 La Palma, ES708 Lanzarote, ES709 Tenerife
--
-- (59 NUTS 3 - 3 - 7 = 49 que casan 1:1.) Las 3 provincias sin correspondencia
-- directa son 07 Illes Balears, 35 Las Palmas y 38 Santa Cruz de Tenerife.
--
-- NO se suman las islas en la ingesta, a proposito. El proyecto separa
-- explicitamente el dato OBSERVADO del RECONSTRUIDO (web/lib/core/procedencia.ts),
-- y esa marca la calcula la capa de consulta al agregar de abajo a arriba. Un valor
-- sumado durante la ingesta entraria en `observacion` indistinguible de un dato de
-- la fuente: seria un numero reconstruido disfrazado de observado, que es justo lo
-- que el eje de procedencia existe para impedir. Ademas solo funcionaria con las
-- magnitudes extensivas (PIB en M EUR, poblacion); el PIB per capita habria que
-- derivarlo, y ahi ya se estaria inventando.
--
-- La salida limpia, si algun dia se quieren esas 3 provincias, es dar de alta las
-- islas como ubicaciones propias y dejar que el rollup existente las agregue
-- marcandolas como reconstruidas. Eso es tocar `geo`, y es otro encargo.

-- 1.d Integridad del mapeo: cada codigo sembrado tiene que resolver a una
-- ubicacion que EXISTA. Es una semilla escrita a mano de 68 filas; una errata de
-- un digito no la detecta ninguna FK (no puede haberla, ver arriba) y publicaria
-- datos en la provincia equivocada sin que nada fallara.
DO $$
DECLARE huerfanas text;
BEGIN
    SELECT string_agg(n.nuts_code || '->' || n.nivel || ':' || n.codigo_ine, ', ')
      INTO huerfanas
      FROM geo.nuts_region n
     WHERE NOT EXISTS (
             SELECT 1 FROM geo.comunidad_autonoma ca
              WHERE n.nivel = 'ccaa' AND btrim(ca.codigo) = n.codigo_ine
                AND ca.deleted_at IS NULL)
       AND NOT EXISTS (
             SELECT 1 FROM geo.provincia p
              WHERE n.nivel = 'provincia' AND btrim(p.codigo_ine) = n.codigo_ine
                AND p.deleted_at IS NULL);
    IF huerfanas IS NOT NULL THEN
        RAISE EXCEPTION 'Migracion 045: NUTS que no resuelven a ninguna ubicacion: %', huerfanas;
    END IF;
END $$;

-- Y los recuentos, que son el otro modo de equivocarse: sobra o falta una region.
DO $$
DECLARE n_ccaa integer; n_prov integer;
BEGIN
    SELECT count(*) INTO n_ccaa FROM geo.nuts_region WHERE nivel = 'ccaa';
    SELECT count(*) INTO n_prov FROM geo.nuts_region WHERE nivel = 'provincia';
    IF n_ccaa <> 19 THEN
        RAISE EXCEPTION 'Migracion 045: se esperaban 19 NUTS 2 -> ccaa, hay %', n_ccaa;
    END IF;
    IF n_prov <> 49 THEN
        RAISE EXCEPTION 'Migracion 045: se esperaban 49 NUTS 3 -> provincia, hay %', n_prov;
    END IF;
END $$;

-- ── 2. Los codigos nuevos ───────────────────────────────────────────────────
-- Solo TRES. De las seis series que se catalogan, tres REUTILIZAN codigo existente
-- (`poblacion`, `esperanza_vida`, `tasa_paro_oit`): que un mismo indicador entre
-- por dos fuentes a dos niveles distintos es el modelo funcionando, no un choque.
--
-- POR QUE EL PIB EN EUROS NO REUTILIZA `pib`. Es la decision menos obvia de la
-- migracion, asi que queda escrita. `pib` lo publica el WEO a nivel `pais` en miles
-- de millones de US$; Eurostat lo da en millones de EUROS. Se podria pensar que no
-- chocan porque `preferencia_dato` es por (indicador, nivel) y cada uno mandaria en
-- el suyo, pero eso no basta:
--
--   · La aplicacion etiqueta la unidad de un indicador con `indicador.unidad_defecto`,
--     que es UNA por codigo (web/lib/queries.ts, getIndicadoresDisponibles). Un valor
--     en M EUR publicado bajo `pib` saldria en el mapa rotulado "miles de millones
--     US$": no un dato dudoso, un dato MAL ETIQUETADO, y sin forma de notarlo.
--   · El catalogo de ingesta prohibe que un indicador tenga dos unidades publicadas
--     (`pipeline.conflictos_de_unidad`, con test de regresion en test_pib_indice.py).
--     Ese invariante es el que dejo la migracion 035 al separar `pib_indice`.
--
-- Convertir de euros a dolares exigiria un tipo de cambio por anio, que es inventar
-- un dato que la fuente no da. Asi que van como codigos propios, que es ademas lo
-- honesto: son PIB en euros, y el nombre lo dice.
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    -- EXTENSIVO (se suma al agregar territorios)
    ('pib_eur', 'PIB a precios corrientes (euros)', 'M€',
     'Producto interior bruto regional a precios corrientes de mercado, en millones de euros (Eurostat nama_10r_3gdp, unit=MIO_EUR). NO es `pib`, que el FMI publica por pais en miles de millones de US$: la magnitud es la misma pero la moneda no, y la aplicacion rotula una sola unidad por codigo. EXTENSIVA: se suma al agregar territorios.'),
    -- INTENSIVOS
    ('pib_per_capita_eur', 'PIB per cápita (euros)', '€',
     'PIB regional por habitante, en euros (Eurostat nama_10r_3gdp, unit=EUR_HAB). Mismo motivo que `pib_eur` para no reutilizar `pib_per_capita`, que va en US$. INTENSIVA: media ponderada por poblacion, que ademas es EXACTA (PIB total / poblacion total).'),
    ('renta_disponible_hogares', 'Renta disponible de los hogares', '€ por habitante',
     'Renta disponible NETA de los hogares por habitante, de las cuentas regionales (Eurostat nama_10r_2hhinc, na_item=B6N, direct=BAL, unit=EUR_HAB). NO es `renta`, que es el Atlas de Renta del INE: aquel sale de microdatos fiscales y es renta neta media por persona a nivel municipio; este es un agregado de contabilidad nacional (SEC 2010) del sector hogares. Ni la fuente ni la definicion ni la magnitud coinciden: para Espana en 2023, 18.300 EUR/hab aqui frente a 14.495 EUR de media municipal en el Atlas. INTENSIVA: media ponderada por poblacion (exacta: es una magnitud por habitante).')
ON CONFLICT (codigo) DO NOTHING;

-- ── 3. Alta en el Gestor de datos activos ───────────────────────────────────
-- VA ANTES QUE LA POLITICA DE DATO (punto 4) y no despues:
-- `preferencia_dato.dataset` tiene FK contra `indicadores.dataset`, asi que fijar
-- la politica antes de dar de alta el dataset falla la migracion entera.
-- Mismo patron que la 044: la 043 sembro `dataset`/`dataset_version` como backfill
-- de una sola vez y ningun codigo las crea despues, asi que una fuente nueva que no
-- se de de alta aqui ingiere y publica pero no aparece en el Gestor, y sus
-- observaciones salen de `v_observacion` con `dataset` a NULL.

-- 3.a Gancho de la fuente. `dataset_version.source_id` tiene FK contra
-- `raw.raw_sources`, que puebla `cli catalog-load` desde el CSV y no una migracion:
-- se siembra una fila MINIMA con ON CONFLICT DO NOTHING para que el alta funcione se
-- aplique la migracion antes o despues del catalog-load. El CSV manda.
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES (
    'eurostat_dissemination',
    'Eurostat — API de diseminacion (datos regionales NUTS)',
    'regiones europeas',
    'pib poblacion esperanza de vida paro y renta de los hogares por region NUTS',
    'ccaa provincia',
    'Eurostat (Comision Europea)',
    'https://ec.europa.eu/eurostat/web/main/data/database',
    'api',
    'Reutilizacion con atribucion a la Comision Europea (Decision 2011/833/UE)',
    true,
    'continua (cada dataset con su propio calendario)',
    'API JSON-stat 2.0 sin clave',
    2,
    'Sembrada por la migracion 045 para poder dar de alta el dataset. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;

-- 3.b El dataset y su edicion. SIN vintage en el source_id, y por tanto vintage
-- 'continuo': Eurostat no publica ediciones — cada dataset tiene su propio
-- `updated` (cinco fechas distintas entre los cinco que se ingieren), asi que un
-- source_id por dataset y vintage darian decenas de fuentes caducando cada pocos
-- meses. Es un flujo continuo, como la API del INE, que la 043 ya etiqueta asi. La
-- trazabilidad por dataset no se pierde: el `updated` viaja dentro del snapshot.
INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad)
VALUES (
    'eurostat_dissemination',
    'Eurostat — datos regionales (NUTS)',
    'Eurostat (Comision Europea)',
    'Estadistica regional europea por region NUTS: cuentas regionales, demografia y mercado de trabajo. API JSON-stat abierta, sin clave. Es la fuente que llena los niveles ccaa y provincia del mapa de Espana.',
    2
)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado)
VALUES ('eurostat_dissemination', 'eurostat_dissemination', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- 3.c El invariante "una sola edicion vigente por dataset"
-- (ux_dataset_version_vigente) es estructural, pero un indice unico PARCIAL no se
-- comprueba leyendolo: se comprueba contando. Esto verifica ademas que el alta
-- OCURRIO (el ON CONFLICT podria haberla saltado en silencio).
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.dataset_version
     WHERE dataset = 'eurostat_dissemination' AND estado = 'vigente';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 045: eurostat_dissemination debe tener exactamente 1 edicion vigente, tiene %', n;
    END IF;
END $$;

-- ── 4. Que dataset sirve cada indicador, dicho explicitamente ───────────────
-- Se fija a mano en vez de dejar que lo decida `dataset.prioridad` o el orden de las
-- filas. Es el patron que fijo la 043 con `poblacion` y `deuda_publica_bruta`.
--
-- Nota sobre `poblacion`: la 043 dejo ('poblacion','*') = ine_datos_abiertos. El
-- resolvedor prefiere la fila de nivel EXACTO sobre la de '*' (queries.ts,
-- resolverFuente), asi que:
--   · en `ccaa` gana Eurostat, que es el unico que la publica a ese nivel;
--   · en `provincia` se deja al INE, que es la autoridad para la poblacion espanola
--     y es lo que la aplicacion sirve hoy. Se escribe la fila igualmente para que el
--     ganador este DICHO y no dependa de que la regla '*' siga existiendo. Eurostat
--     queda como alternativa explicita y llega hasta 2025, donde el INE para en 2021.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('pib_eur', 'ccaa', 1::smallint, 'eurostat_dissemination',
         'Unico proveedor del PIB regional: la API del INE no lo publica.'),
        ('pib_eur', 'provincia', 1::smallint, 'eurostat_dissemination',
         'Unico proveedor del PIB provincial.'),
        ('pib_per_capita_eur', 'ccaa', 1::smallint, 'eurostat_dissemination',
         'Unico proveedor.'),
        ('pib_per_capita_eur', 'provincia', 1::smallint, 'eurostat_dissemination',
         'Unico proveedor.'),
        ('poblacion', 'ccaa', 1::smallint, 'eurostat_dissemination',
         'Unico proveedor a nivel ccaa (el INE la publica por provincia y municipio).'),
        ('poblacion', 'provincia', 1::smallint, 'ine_datos_abiertos',
         'El INE es la autoridad para la poblacion espanola; es lo que ya se servia. Eurostat queda como alternativa y llega mas lejos en el tiempo (2025 frente a 2021).'),
        ('esperanza_vida', 'ccaa', 1::smallint, 'eurostat_dissemination',
         'El WDI la publica por pais; a nivel ccaa solo esta Eurostat.'),
        ('tasa_paro_oit', 'ccaa', 1::smallint, 'eurostat_dissemination',
         'El WDI publica la estimacion de la OIT por pais; Eurostat da la EPA regional, que es la misma magnitud medida directamente.'),
        ('renta_disponible_hogares', 'ccaa', 1::smallint, 'eurostat_dissemination',
         'Unico proveedor.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

-- La politica tiene que haberse escrito ENTERA: el JOIN de arriba la saltaria en
-- silencio si faltara un indicador o un dataset, y el sintoma seria que la
-- aplicacion elige fuente por `dataset.prioridad` en vez de por lo que dice aqui.
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.preferencia_dato
     WHERE (indicador, nivel) IN (
             ('pib_eur','ccaa'), ('pib_eur','provincia'),
             ('pib_per_capita_eur','ccaa'), ('pib_per_capita_eur','provincia'),
             ('poblacion','ccaa'), ('poblacion','provincia'),
             ('esperanza_vida','ccaa'), ('tasa_paro_oit','ccaa'),
             ('renta_disponible_hogares','ccaa'));
    IF n <> 9 THEN
        RAISE EXCEPTION 'Migracion 045: se esperaban 9 filas de preferencia_dato, hay %', n;
    END IF;
END $$;
