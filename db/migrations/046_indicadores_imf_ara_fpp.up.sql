-- Activa las dos fuentes del FMI que estaban catalogadas sin dar un solo dato, y
-- retira la tercera.
--
-- POR QUE ESTA MIGRACION. `imf_ara_2026_05`, `imf_afrreo_2026_04` e `imf_fpp_2025_12`
-- llevaban en el catalogo con licencia y con adaptador (`ImfSource`) pero con CERO
-- series, asi que ensuciaban el Gestor de datos activos con fuentes vacias. La decision
-- pendiente era "o se activan o se retiran". Medido contra la API el 2026-08-14:
--
--   FPP    151 paises, 1800-2024   -> SE ACTIVA. La profundidad historica es unica en todo
--                                     el catalogo: la Global Debt Database, que era la mas
--                                     larga, empieza en 1950.
--   ARA     58-68 paises, 2000-2025 -> SE ACTIVA. Cobertura corta (solo emergentes) pero
--                                     los cuatro conceptos de adecuacion de reservas no
--                                     existen en el catalogo y no chocan con nada.
--   AFRREO  45 paises, 2004-2027   -> SE RETIRA (fuera del CSV y del registro de fuentes;
--                                     aqui no hay nada que hacer porque nunca llego a
--                                     tener series ni dataset_version). Sus 26 indicadores
--                                     repiten conceptos del WEO y del Fiscal Monitor pero
--                                     solo para Africa, y `resolverFuente` elige UN dataset
--                                     por (indicador, nivel): o no gana nunca, o gana y
--                                     deja sin dato al resto del mundo.
--
-- REUTILIZACION SIN CHOQUE DE UNIDAD. Cuatro de las ocho series del FPP entran por codigos
-- que ya existen (`deuda_publica_bruta`, `gasto_publico`, `ingresos_publicos`,
-- `saldo_primario`), y las cuatro comparten la unidad publicada del Fiscal Monitor,
-- `% del PIB`. Comprobado antes de catalogarlas: si no coincidiera, los agregados
-- mezclarian escalas (`pipeline.conflictos_de_unidad`).

-- ── 1. Los 8 codigos nuevos ─────────────────────────────────────────────────
-- Ninguno es sumable: son porcentajes del PIB, tasas y ratios. El peso de una magnitud
-- intensiva es SU DENOMINADOR; donde ese denominador no esta publicado a este nivel se
-- usa el PIB y se dice que es una aproximacion, como se hizo con `tasa_paro_oit` en la 044.
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    -- FPP · intensivos en % del PIB -> se ponderan por PIB (criterio de la 036)
    ('gasto_publico_primario', 'Gasto público primario', '% del PIB',
     'Gasto publico total EXCLUYENDO los intereses de la deuda. Con `intereses_deuda_publica` cierra la identidad gasto_publico = gasto_publico_primario + intereses_deuda_publica. INTENSIVA: media ponderada por PIB.'),
    ('intereses_deuda_publica', 'Intereses de la deuda pública', '% del PIB',
     'Intereses pagados sobre la deuda publica, en porcentaje del PIB. Es la parte del gasto que no decide el gobierno del anio. INTENSIVA: media ponderada por PIB.'),
    -- FPP · tasas en % -> NO son % del PIB, asi que su unidad es otra
    ('crecimiento_pib_real', 'Crecimiento del PIB real', '%',
     'Tasa de variacion anual del PIB real. Es una TASA, no un nivel: no es `pib` (nivel absoluto en US$) ni `pib_indice` (numero indice del INE). INTENSIVA: media ponderada por PIB, que es la aproximacion estandar (el peso exacto seria el PIB real del periodo base).'),
    ('tipo_interes_real_deuda', 'Tipo de interés real de la deuda a largo plazo', '%',
     'Rendimiento real del bono soberano a largo plazo. INTENSIVA: media ponderada por PIB. Es una APROXIMACION: el peso exacto seria el saldo vivo de deuda, que no se publica en terminos absolutos a este nivel.'),
    -- ARA · ratios de adecuacion de reservas -> todos son cocientes
    ('reservas_metrica_ara', 'Reservas sobre la métrica ARA', 'ratio',
     'Reservas internacionales divididas por la metrica de adecuacion (Assessing Reserve Adequacy) del FMI. En torno a 1 se considera adecuado (Brasil 1,21 en 2025). Solo economias emergentes: 58 paises. INTENSIVA: media ponderada por PIB (aproximacion; el denominador real es la propia metrica ARA, que no se publica suelta).'),
    ('reservas_meses_importaciones', 'Reservas en meses de importaciones', 'meses de importaciones',
     'Reservas internacionales divididas por las importaciones de un mes (Brasil 10,2 meses en 2025). INTENSIVA: media ponderada por PIB (aproximacion; el denominador exacto son las importaciones, que no estan en el catalogo).'),
    ('reservas_sobre_m2', 'Reservas sobre M2', 'ratio',
     'Reservas internacionales divididas por el agregado monetario amplio (Brasil 0,144 en 2025). Mide la cobertura ante una fuga de depositos. INTENSIVA: media ponderada por PIB (aproximacion; el denominador exacto es M2).'),
    ('reservas_sobre_deuda_corto_plazo', 'Reservas sobre deuda a corto plazo', 'ratio',
     'Reservas internacionales divididas por la deuda externa a corto plazo. Regla de Greenspan-Guidotti: por debajo de 1 hay riesgo de refinanciacion. INTENSIVA: media ponderada por PIB (aproximacion; el denominador exacto es la deuda a corto plazo).')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Alta en el Gestor de datos activos ───────────────────────────────────
-- VA ANTES QUE LA POLITICA DE DATO: `preferencia_dato.dataset` tiene FK contra
-- `indicadores.dataset`. (Ese orden, al reves, hizo fallar la 045 al escribirla.)
--
-- Las dos fuentes YA existen en `raw.raw_sources` (las sembro un catalog-load anterior),
-- pero se dejan los ganchos con ON CONFLICT DO NOTHING por si esta migracion se aplica
-- sobre una BD limpia antes del catalog-load. El CSV sigue mandando.
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
)
SELECT * FROM (VALUES
    ('imf_ara_2026_05', 'Assessing Reserve Adequacy (May 2026)', 'paises',
     'adecuacion de reservas internacionales', 'pais', 'International Monetary Fund',
     'https://www.imf.org/external/datamapper/', 'api',
     'Datos abiertos del FMI con atribucion', true, 'anual', 'API JSON DataMapper', 3,
     'Sembrada por la migracion 046. La fuente de verdad es catalogs/phase1_spain_sources.csv.'),
    ('imf_fpp_2025_12', 'Fiscal Policy Panel (December 2025)', 'paises',
     'finanzas publicas historicas', 'pais', 'International Monetary Fund',
     'https://www.imf.org/external/datamapper/', 'api',
     'Datos abiertos del FMI con atribucion', true, 'anual', 'API JSON DataMapper', 3,
     'Sembrada por la migracion 046. La fuente de verdad es catalogs/phase1_spain_sources.csv.')
) AS v(source_id, name, entity_scope, data_scope, territorial_level, provider,
       official_url, access_method, license, attribution_required,
       update_frequency, raw_format, priority, notes)
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad) VALUES
    ('imf_ara', 'Assessing Reserve Adequacy', 'International Monetary Fund',
     'Metricas de adecuacion de reservas internacionales del FMI. Cobertura limitada a economias emergentes.', 3),
    ('imf_fpp', 'Fiscal Policy Panel', 'International Monetary Fund',
     'Panel historico de finanzas publicas: deuda, ingresos, gasto y saldos desde 1800 para 151 paises. Es la serie mas larga del catalogo.', 3)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado) VALUES
    ('imf_ara', 'imf_ara_2026_05', '2026-05', DATE '2026-05-01', 'vigente'),
    ('imf_fpp', 'imf_fpp_2025_12', '2025-12', DATE '2025-12-01', 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- ── 3. Politica de dato ─────────────────────────────────────────────────────
-- Los tres codigos que el FPP comparte con el Fiscal Monitor se quedan en el FM, que es la
-- serie fiscal de referencia y la unica con proyecciones. El FPP entra como alternativa
-- explicita, que es la que hay que elegir a mano cuando se quiera la serie larga.
-- Los 8 codigos nuevos no necesitarian fila (un solo dataset los publica), pero se escriben
-- igualmente para que el ganador este DICHO y no dependa de `dataset.prioridad`.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('gasto_publico', 'pais', 1::smallint, 'imf_fm',
         'El Fiscal Monitor es la serie fiscal de referencia; el FPP queda como alternativa historica (1800-2024).'),
        ('ingresos_publicos', 'pais', 1::smallint, 'imf_fm',
         'Idem: el FPP queda como alternativa historica.'),
        ('saldo_primario', 'pais', 1::smallint, 'imf_fm',
         'Idem: el FPP queda como alternativa historica.'),
        ('gasto_publico_primario', 'pais', 1::smallint, 'imf_fpp', 'Unico proveedor.'),
        ('intereses_deuda_publica', 'pais', 1::smallint, 'imf_fpp', 'Unico proveedor.'),
        ('crecimiento_pib_real', 'pais', 1::smallint, 'imf_fpp', 'Unico proveedor.'),
        ('tipo_interes_real_deuda', 'pais', 1::smallint, 'imf_fpp', 'Unico proveedor.'),
        ('reservas_metrica_ara', 'pais', 1::smallint, 'imf_ara', 'Unico proveedor.'),
        ('reservas_meses_importaciones', 'pais', 1::smallint, 'imf_ara', 'Unico proveedor.'),
        ('reservas_sobre_m2', 'pais', 1::smallint, 'imf_ara', 'Unico proveedor.'),
        ('reservas_sobre_deuda_corto_plazo', 'pais', 1::smallint, 'imf_ara', 'Unico proveedor.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

-- `deuda_publica_bruta` NO se toca: la 043 ya fijo ('deuda_publica_bruta','*') = imf_fm y
-- esa regla sigue ganando. El FPP se suma como TERCER proveedor del mismo codigo (tras el
-- Fiscal Monitor y la Global Debt Database), los tres en `% del PIB`.

-- ── 4. Comprobaciones ───────────────────────────────────────────────────────
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE dataset IN ('imf_ara','imf_fpp') AND estado = 'vigente';
    IF n <> 2 THEN
        RAISE EXCEPTION 'Migracion 046: se esperaban 2 ediciones vigentes, hay %', n;
    END IF;

    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE dataset IN ('imf_ara','imf_fpp')
        OR (indicador, nivel) IN (('gasto_publico','pais'),
                                  ('ingresos_publicos','pais'),
                                  ('saldo_primario','pais'));
    IF n <> 11 THEN
        RAISE EXCEPTION 'Migracion 046: se esperaban 11 filas de preferencia_dato, hay %', n;
    END IF;
END $$;
