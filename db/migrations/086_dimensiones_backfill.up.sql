-- PIB unificado · fase 3 · etiquetar con dimensiones lo que ya esta (086).
--
-- POR QUE. La 084 creo el vocabulario pero no etiqueto nada. Aqui se declara la
-- expresion de las series que ya existen. Dos cosas a la vez, y la primera es la
-- que de verdad importa a largo plazo:
--
--   1. `normalizacion` como eje DE PLATAFORMA, no del PIB. Que un dato este
--      dividido por la poblacion, por la superficie o por el PIB es la misma
--      pregunta para el PIB, para las emisiones de CO2 y para el presupuesto
--      municipal. Declararlo una vez permite que la regla de agregacion se
--      DERIVE de la dimension en vez de mantenerse a mano codigo a codigo.
--   2. Los ejes monetarios de las nueve series de PIB. Cada una sigue con SU
--      codigo: aqui no se fusiona nada todavia.
--
-- QUE NO SE ETIQUETA, Y POR QUE. Solo se etiqueta donde la dimension reproduce
-- EXACTAMENTE lo que `INDICADOR_AGG` (web/lib/core/indicadores.ts) ya hace hoy.
-- Esa tabla es mas rica que cualquier dimension: documenta aproximaciones
-- deliberadas (el Gini ponderado por poblacion, los ratios de reservas por PIB)
-- que un eje generico no sabe expresar. Los indices, tasas y ratios se quedan
-- sin `normalizacion` a proposito: su regla la sigue dando la tabla.
--
-- DOS MINAS QUE ESTA MIGRACION ESQUIVA, y que la fase de la app tiene que
-- resolver con una entrada explicita por celda ANTES de derivar de la dimension:
--
--   · `pib_per_capita_ppa_2011` es per capita, pero su peso NO es `poblacion`
--     sino `poblacion_historica`: `poblacion` no llega mas atras de 1960 y la
--     serie empieza en el ano 1. Derivar el peso de `normalizacion=per_capita`
--     lo romperia. Se etiqueta igual (la expresion es cierta), y la app tendra
--     que dar prioridad a la regla por celda sobre la regla por dimension.
--   · `deuda_pde` es un total en euros y aun asi es `no_agregable`, porque la
--     deuda de las AAPP esta CONSOLIDADA: el total nacional no es la suma de
--     CCAA + Estado. Etiquetarlo `total` lo volveria sumable. NO se etiqueta.
--
-- UNA CORRECCION DE FONDO. Maddison publica "US$ de 2011 (PPA)", pero la
-- conversion ES por paridad de poder adquisitivo, asi que la moneda honesta es
-- el dolar internacional. El validador de la 084 rechaza `ppa` + `USD`, y hace
-- bien: son la misma unidad solo por convenio en EE.UU. Se corrige tambien la
-- unidad publicada para que diga lo que es.

-- ── 1. normalizacion, en toda la plataforma ──────────────────────────────────

-- Extensivos: se suman al juntar territorios.
UPDATE indicadores.fuente_serie SET dimensiones = dimensiones || '{"normalizacion":"total"}'::jsonb
 WHERE indicador IN (
   'poblacion', 'poblacion_historica', 'superficie', 'presupuesto', 'paro_registrado',
   'credito_aapp_osr_bde', 'muertes_combate', 'muertes_conflicto', 'conflictos_activos',
   'efectivos_militares', 'efectivos_ejercito', 'efectivos_armada', 'efectivos_aire',
   'efectivos_otras_fuerzas', 'efectivos_paramilitares', 'saldo_exterior',
   'deuda_externa', 'reservas_internacionales', 'gasto_militar_est',
   'pib', 'pib_ppp', 'pib_eur', 'pib_real_2011');

-- Per capita: el denominador es la poblacion.
UPDATE indicadores.fuente_serie SET dimensiones = dimensiones || '{"normalizacion":"per_capita"}'::jsonb
 WHERE indicador IN (
   'co2_per_capita', 'renta', 'renta_disponible_hogares',
   'pib_per_capita', 'pib_ppp_per_capita', 'pib_per_capita_eur', 'pib_per_capita_ppa_2011');

-- Por superficie: hoy solo la densidad de poblacion.
UPDATE indicadores.fuente_serie SET dimensiones = dimensiones || '{"normalizacion":"por_km2"}'::jsonb
 WHERE indicador IN ('densidad');

-- Porcentaje del PIB. Incluye los dos saldos ajustados de ciclo, que en rigor
-- son "% del PIB POTENCIAL": se etiquetan igual porque es exactamente lo que la
-- app ya hace hoy (los pondera por `pib`), y separarlos sin un `pib_potencial`
-- en el catalogo los dejaria sin peso y en media simple, que es peor. Queda
-- anotado como deuda: el denominador verdadero no es el mismo.
UPDATE indicadores.fuente_serie SET dimensiones = dimensiones || '{"normalizacion":"pct_del_pib"}'::jsonb
 WHERE indicador IN (
   'deuda_empresas_no_financieras', 'deuda_empresas_no_financieras_prestamos_valores',
   'deuda_gobierno_central', 'deuda_hogares', 'deuda_hogares_prestamos_valores',
   'deuda_privada', 'deuda_privada_prestamos_valores', 'deuda_publica_bruta',
   'deuda_publica_neta', 'deuda_sector_publico', 'deuda_sector_publico_no_financiero',
   'gasto_educacion_pct_pib', 'gasto_militar_pib_est', 'gasto_publico',
   'gasto_publico_primario', 'gasto_sanitario_pct_pib', 'ingresos_publicos',
   'intereses_deuda_publica', 'saldo_fiscal', 'saldo_primario',
   'saldo_ajustado_ciclo', 'saldo_primario_ajustado_ciclo', 'deuda_pde_pib');

-- ── 2. Maddison: la moneda es el dolar INTERNACIONAL ─────────────────────────
UPDATE indicadores.fuente_serie SET unidad = 'int$ de 2011'
 WHERE indicador = 'pib_per_capita_ppa_2011';
UPDATE indicadores.fuente_serie SET unidad = 'M int$ de 2011'
 WHERE indicador = 'pib_real_2011';
UPDATE indicadores.indicador SET unidad_defecto = 'int$ de 2011'
 WHERE codigo = 'pib_per_capita_ppa_2011';
UPDATE indicadores.indicador SET unidad_defecto = 'M int$ de 2011'
 WHERE codigo = 'pib_real_2011';

-- ── 3. Los ejes monetarios de las nueve series de PIB ────────────────────────

UPDATE indicadores.fuente_serie SET dimensiones = dimensiones ||
       '{"conversion":"mercado","precios":"corrientes","moneda":"USD"}'::jsonb
 WHERE indicador IN ('pib', 'pib_per_capita');

UPDATE indicadores.fuente_serie SET dimensiones = dimensiones ||
       '{"conversion":"ppa","precios":"corrientes","moneda":"int$"}'::jsonb
 WHERE indicador IN ('pib_ppp', 'pib_ppp_per_capita');

UPDATE indicadores.fuente_serie SET dimensiones = dimensiones ||
       '{"conversion":"ppa","precios":"constantes","anyo_base":"2011","moneda":"int$"}'::jsonb
 WHERE indicador IN ('pib_real_2011', 'pib_per_capita_ppa_2011');

-- Eurostat publica el PIB regional en euros SIN convertir: para la zona euro el
-- euro es la moneda local, no una conversion.
UPDATE indicadores.fuente_serie SET dimensiones = dimensiones ||
       '{"conversion":"ninguna","precios":"corrientes","moneda":"EUR"}'::jsonb
 WHERE indicador IN ('pib_eur', 'pib_per_capita_eur');

-- El indice de volumen encadenado del INE NO lleva moneda ni conversion: es un
-- numero indice, no un nivel monetario. Tampoco `normalizacion`: es la unica de
-- las nueve que no se fusionara con `pib`.
UPDATE indicadores.fuente_serie SET dimensiones = dimensiones || '{"precios":"encadenados"}'::jsonb
 WHERE indicador = 'pib_indice';

-- ── Autocomprobacion ─────────────────────────────────────────────────────────
DO $$
DECLARE n int;
BEGIN
    -- Las nueve series de PIB, cada una en su celda.
    SELECT count(DISTINCT dimensiones) INTO n FROM indicadores.fuente_serie
     WHERE indicador LIKE 'pib%';
    ASSERT n = 9, 'se esperaban 9 celdas de PIB distintas, hay ' || n;

    -- Ninguna celda con dos unidades: es el invariante que impide el error x1000.
    SELECT count(*) INTO n FROM (
        SELECT indicador, dimensiones FROM indicadores.fuente_serie
         GROUP BY 1, 2 HAVING count(DISTINCT unidad) > 1) q;
    ASSERT n = 0, n || ' celdas con unidades en conflicto';

    -- `deuda_pde` sigue sin etiquetar: es `no_agregable` por consolidacion.
    SELECT count(*) INTO n FROM indicadores.fuente_serie
     WHERE indicador = 'deuda_pde' AND dimensiones ? 'normalizacion';
    ASSERT n = 0, 'deuda_pde no debe llevar normalizacion';

    -- Y el validador de la 084 ha dejado pasar todo esto, que es la prueba de
    -- que las combinaciones declaradas son coherentes.
    SELECT count(*) INTO n FROM indicadores.fuente_serie WHERE dimensiones <> '{}'::jsonb;
    RAISE NOTICE '086: % series etiquetadas', n;
END $$;
