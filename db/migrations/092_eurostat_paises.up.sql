-- Eurostat a nivel PAIS: 19 series (13 anuales y 6 mensuales), 14 codigos nuevos.
--
-- POR QUE. Segunda ampliacion del catalogo de series por pais. `eurostat_dissemination`
-- ya se ingeria, pero solo a nivel regional (NUTS → ccaa/provincia, migracion
-- 045). El adaptador admite ahora paises cuando la fila del catalogo lo pide con
-- `nivel_filtro = pais` (ISO-2 de Eurostat → ISO-3 de `world.country`, con las
-- dos excepciones EL→GR y UK→GB) y etiqueta periodos mensuales (`AAAA-Mmm`).
--
-- CINCO SERIES REUTILIZAN CODIGO y entran como fuente ALTERNATIVA, sin cambiar
-- el dato servido: `deuda_publica_bruta`, `saldo_fiscal`, `gasto_publico`
-- (Fiscal Monitor del FMI), `gasto_educacion_pct_pib` y `gini` (WDI). Tres de
-- ellas no tenian `preferencia_dato` porque solo habia un proveedor; se declara
-- AHORA el titular, porque sin fila el desempate de `resolverFuente` es
-- `dataset.prioridad` y luego el `source_id` ALFABETICO, y `eurostat_…` gana a
-- `imf_…` y a `wb_…`.
--
-- LO QUE SE QUEDA FUERA de la tanda: trimestrales (`namq_10_gdp`, `une_rt_q`,
-- `gov_10q_*`) y semestrales (`earn_mw_cur`, `nrg_pc_204`), que no tienen
-- etiqueta de periodo decidida en el adaptador; `nama_10_gdp` (meter el PIB
-- nacional en euros toca las preferencias del `pib` unificado de la 088); y la
-- prima de riesgo, que es una serie derivada de `rendimiento_bono_10a`.

-- ── 0. El dataset deja de ser "solo regional" ────────────────────────────────
UPDATE indicadores.dataset
   SET nombre = 'Eurostat — API de diseminación (regiones NUTS y países)'
 WHERE codigo = 'eurostat_dissemination';

-- ── 1. Los codigos nuevos ────────────────────────────────────────────────────
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('gasto_defensa_pct_pib', 'Gasto público en defensa', '% del PIB',
     'Gasto de las administraciones publicas en la funcion COFOG 02 (defensa), en % del PIB (Eurostat `gov_10a_exp`). Es contabilidad nacional, NO la serie de SIPRI: solo cubre Europa y no arrastra su licencia. INTENSIVA: se pondera por PIB.'),
    ('gasto_salud_publico_pct_pib', 'Gasto público en salud', '% del PIB',
     'Gasto de las administraciones publicas en la funcion COFOG 07 (salud), en % del PIB (Eurostat `gov_10a_exp`). NO es `gasto_sanitario_pct_pib`, que suma gasto publico y privado. INTENSIVA: se pondera por PIB.'),
    ('matrimonios', 'Matrimonios', 'matrimonios',
     'Numero de matrimonios celebrados en el año (Eurostat `demo_nind`). EXTENSIVA: se suma.'),
    ('tasa_nupcialidad', 'Tasa bruta de nupcialidad', 'por 1.000 hab.',
     'Matrimonios por cada 1.000 habitantes (Eurostat `demo_nind`). INTENSIVA: se pondera por poblacion.'),
    ('divorcios', 'Divorcios', 'divorcios',
     'Numero de divorcios en el año (Eurostat `demo_ndivind`). EXTENSIVA: se suma.'),
    ('tasa_divorcios', 'Tasa bruta de divorcios', 'por 1.000 hab.',
     'Divorcios por cada 1.000 habitantes (Eurostat `demo_ndivind`). INTENSIVA: se pondera por poblacion.'),
    ('tasa_riesgo_pobreza', 'Tasa de riesgo de pobreza', '% de la población',
     'Porcentaje de la poblacion con renta disponible equivalente por debajo del 60 % de la mediana nacional, tras transferencias sociales (Eurostat EU-SILC `ilc_li02`). Es la tasa AROP, no la AROPE. El umbral es NACIONAL: el agregado de varios paises es una media ponderada, no la tasa del conjunto. INTENSIVA.'),
    ('matriculaciones_turismos', 'Matriculaciones de turismos nuevos', 'vehículos',
     'Turismos nuevos matriculados en el año, todas las motorizaciones (Eurostat `road_eqr_carpda`). Desde 2013. EXTENSIVA: se suma.'),
    ('tasa_paro_mensual', 'Tasa de paro mensual', '% de la población activa',
     'Tasa de paro armonizada de 15 a 74 años, desestacionalizada, mensual (Eurostat `une_rt_m`). Codigo propio y no `tasa_paro_oit` (anual): el eje de tiempo de un indicador es la union de los periodos de sus fuentes. INTENSIVA.'),
    ('ipca_variacion_anual', 'IPCA: variación anual', '%',
     'Tasa de variacion anual del indice de precios de consumo armonizado, indice general, mensual (Eurostat `prc_hicp_minr`, ECOICOP v2). INTENSIVA.'),
    ('rendimiento_bono_10a', 'Rendimiento del bono a 10 años', '%',
     'Tipo de interes a largo plazo del criterio de convergencia de la UEM: rendimiento medio mensual en mercado secundario de la deuda publica a unos 10 años (Eurostat `irt_lt_mcby_m`). INTENSIVA.'),
    ('ipi', 'Índice de producción industrial', 'índice 2021=100',
     'Produccion de la industria (secciones B a D), corregida de calendario y estacionalidad, base 2021=100, mensual (Eurostat `sts_inpr_m`). NUMERO INDICE: no se agrega entre territorios.'),
    ('comercio_minorista_volumen', 'Comercio minorista: volumen de ventas', 'índice 2021=100',
     'Volumen de ventas del comercio al por menor (G47), corregido de calendario y estacionalidad, base 2021=100, mensual (Eurostat `sts_trtu_m`). NUMERO INDICE: no se agrega entre territorios.'),
    ('ipri', 'Índice de precios industriales', 'índice 2021=100',
     'Precios de produccion de la industria (B a E36), mercado total, base 2021=100, mensual (Eurostat `sts_inpp_m`). NUMERO INDICE: no se agrega entre territorios.')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Politica de dato ──────────────────────────────────────────────────────
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, 'pais', v.prioridad, v.dataset, v.nota
  FROM (VALUES
        -- Codigos nuevos: Eurostat es el unico proveedor a nivel pais.
        ('gasto_defensa_pct_pib',       1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('gasto_salud_publico_pct_pib', 1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('matrimonios',                 1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('tasa_nupcialidad',            1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('divorcios',                   1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('tasa_divorcios',              1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('tasa_riesgo_pobreza',         1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('matriculaciones_turismos',    1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('tasa_paro_mensual',           1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('ipca_variacion_anual',        1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('rendimiento_bono_10a',        1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('ipi',                         1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('comercio_minorista_volumen',  1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        ('ipri',                        1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'),
        -- Codigos que ya existian: se DECLARA el titular que ya servia el dato
        -- (antes era el unico proveedor y no hacia falta) y Eurostat queda de
        -- alternativa europea.
        ('saldo_fiscal',            1::smallint, 'imf_fm', 'El Fiscal Monitor sigue siendo la serie de referencia (cobertura mundial); Eurostat PDE queda como alternativa europea.'),
        ('saldo_fiscal',            2::smallint, 'eurostat_dissemination', 'Alternativa: deficit PDE, UE-27 desde 1995.'),
        ('gini',                    1::smallint, 'wb_wdi', 'El WDI sigue siendo la serie de referencia (cobertura mundial); Eurostat EU-SILC queda como alternativa europea.'),
        ('gini',                    2::smallint, 'eurostat_dissemination', 'Alternativa: EU-SILC, solo 2014-2025.'),
        ('gasto_educacion_pct_pib', 1::smallint, 'wb_wdi', 'El WDI (UNESCO) sigue siendo la serie de referencia; Eurostat COFOG queda como alternativa europea.'),
        ('gasto_educacion_pct_pib', 2::smallint, 'eurostat_dissemination', 'Alternativa: COFOG 09, desde 1990.'),
        ('gasto_publico',           3::smallint, 'eurostat_dissemination', 'Alternativa: gasto total COFOG, desde 1990. El Fiscal Monitor conserva la prioridad.')
        -- `deuda_publica_bruta` NO lleva fila: su titular esta declarado con
        -- nivel '*' (imf_fm), y `resolverFuente` prefiere una fila de nivel
        -- concreto a una comodin, asi que una fila ('pais', eurostat) le
        -- quitaria el dato al Fiscal Monitor aunque tuviera prioridad 3.
       ) AS v(indicador, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

-- ── 3. Comprobaciones ────────────────────────────────────────────────────────
DO $$
DECLARE
    nuevos text[] := ARRAY['gasto_defensa_pct_pib', 'gasto_salud_publico_pct_pib', 'matrimonios',
                           'tasa_nupcialidad', 'divorcios', 'tasa_divorcios', 'tasa_riesgo_pobreza',
                           'matriculaciones_turismos', 'tasa_paro_mensual', 'ipca_variacion_anual',
                           'rendimiento_bono_10a', 'ipi', 'comercio_minorista_volumen', 'ipri'];
    c text;
    n integer;
    titular text;
BEGIN
    FOREACH c IN ARRAY nuevos LOOP
        SELECT count(*) INTO n FROM indicadores.indicador WHERE codigo = c;
        IF n <> 1 THEN
            RAISE EXCEPTION 'Migracion 092: falta el codigo %', c;
        END IF;
        SELECT count(*) INTO n FROM indicadores.preferencia_dato
         WHERE indicador = c AND nivel = 'pais' AND prioridad = 1
           AND dataset = 'eurostat_dissemination';
        IF n <> 1 THEN
            RAISE EXCEPTION 'Migracion 092: falta la preferencia_dato de %/pais', c;
        END IF;
    END LOOP;

    -- Los titulares NO cambian: quien tenia la prioridad 1 la conserva.
    FOR c, titular IN
        SELECT * FROM (VALUES ('saldo_fiscal', 'imf_fm'), ('gini', 'wb_wdi'),
                              ('gasto_educacion_pct_pib', 'wb_wdi'), ('gasto_publico', 'imf_fm'))
                      AS t(indicador, dataset)
    LOOP
        SELECT count(*) INTO n FROM indicadores.preferencia_dato
         WHERE indicador = c AND nivel = 'pais' AND prioridad = 1 AND dataset = titular;
        IF n <> 1 THEN
            RAISE EXCEPTION 'Migracion 092: el titular de %/pais deberia ser %', c, titular;
        END IF;
    END LOOP;
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'deuda_publica_bruta' AND nivel = '*' AND prioridad = 1 AND dataset = 'imf_fm';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 092: deuda_publica_bruta debe seguir teniendo al FM como titular';
    END IF;
END $$;
