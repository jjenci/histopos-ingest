-- Colapsar los codigos planos del WDI en indicadores con dimensiones (098).
--
-- POR QUE. El mismo error que la 088 deshizo con los nueve PIB: un concepto
-- partido en codigos por COMO se expresa. Diez codigos del WDI son cuatro
-- conceptos:
--
--   poblacion_0_14_pct / _15_64_ / _65_mas_   poblacion {pct_de_poblacion, grupo_edad}
--   poblacion_urbana_pct                      poblacion {pct_de_poblacion, zona=urbana}
--   densidad                                  poblacion {por_km2}
--   alfabetizacion_adultos_pct / _jovenes_    alfabetizacion {pct_de_poblacion, grupo_edad}
--   co2_per_capita                            co2 {per_capita}
--   gasto_educacion_pct_pib (WDI y Eurostat)  gasto_educacion {pct_del_pib}
--   gasto_sanitario_pct_pib                   gasto_sanitario {pct_del_pib}
--
-- Con un solo `poblacion`, la densidad y las cuotas por edad son lo que ya decia
-- la descripcion de `normalizacion` en la 084 ("la densidad es poblacion por km2").
-- Decision del usuario, 2026-10-02.
--
-- ORDEN, el de la 088: etiquetar las series con su codigo viejo, alias ANTES de
-- retirar nada (los codigos viajan en escenarios guardados y en URLs compartidas,
-- `web/lib/core/aliasIndicadores.ts` es su espejo), mover preferencias, mover
-- series, retirar codigos. EL CSV DE SERIES (`catalogs/series_catalog.csv`) CAMBIA
-- EN EL MISMO COMMIT: `_upsert_serie` reescribe `indicador` y `dimensiones` en
-- cada carga y desharia esto en la siguiente ingesta.
--
-- DEPENDE de la 097 (vocabulario y `expresion_defecto`). Sin `expresion_defecto`
-- de `poblacion`, una peticion "poblacion" a secas casaria desde aqui con la
-- densidad y las cuotas.
--
-- NO CAMBIA NINGUN VALOR: solo el codigo y la expresion bajo los que se sirven.

-- ── 1. Los conceptos nuevos ─────────────────────────────────────────────────
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion, expresion_defecto) VALUES
 ('alfabetizacion', 'Tasa de alfabetización', '',
  'Porcentaje de personas que saben leer y escribir, sobre la poblacion de su tramo '
  'de edad: 15 anos o mas (adultos, la cifra de referencia) o 15 a 24 (jovenes). '
  'UNESCO UIS via Banco Mundial. Cobertura irregular: sale de censos y encuestas y '
  'los paises ricos casi no la publican. INTENSIVA: se pondera por poblacion '
  '(aproximacion: el denominador exacto es la poblacion del tramo).',
  '{"normalizacion":"pct_de_poblacion","grupo_edad":"15_mas"}'),
 ('co2', 'Emisiones de CO2', '',
  'Emisiones de CO2 excluyendo LULUCF, con potenciales de calentamiento AR5 '
  '(EDGAR via Banco Mundial `EN.GHG.CO2.PC.CE.AR5`; el codigo clasico '
  '`EN.ATM.CO2E.PC` esta muerto). Hoy solo per capita.',
  '{"normalizacion":"per_capita"}'),
 ('gasto_educacion', 'Gasto público en educación', '',
  'Gasto publico total en educacion. Hoy solo como porcentaje del PIB, que se '
  'pondera por el PIB total al agregar.',
  '{"normalizacion":"pct_del_pib"}'),
 ('gasto_sanitario', 'Gasto sanitario corriente', '',
  'Gasto sanitario corriente, publico y privado. Hoy solo como porcentaje del PIB, '
  'que se pondera por el PIB total al agregar.',
  '{"normalizacion":"pct_del_pib"}')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Etiquetar cada serie con su expresion, aun bajo el codigo viejo ─────
UPDATE indicadores.fuente_serie SET dimensiones = CASE indicador
    WHEN 'poblacion_0_14_pct'         THEN '{"normalizacion":"pct_de_poblacion","grupo_edad":"0_14"}'
    WHEN 'poblacion_15_64_pct'        THEN '{"normalizacion":"pct_de_poblacion","grupo_edad":"15_64"}'
    WHEN 'poblacion_65_mas_pct'       THEN '{"normalizacion":"pct_de_poblacion","grupo_edad":"65_mas"}'
    WHEN 'poblacion_urbana_pct'       THEN '{"normalizacion":"pct_de_poblacion","zona":"urbana"}'
    WHEN 'densidad'                   THEN '{"normalizacion":"por_km2"}'
    WHEN 'alfabetizacion_adultos_pct' THEN '{"normalizacion":"pct_de_poblacion","grupo_edad":"15_mas"}'
    WHEN 'alfabetizacion_jovenes_pct' THEN '{"normalizacion":"pct_de_poblacion","grupo_edad":"15_24"}'
    WHEN 'co2_per_capita'             THEN '{"normalizacion":"per_capita"}'
    WHEN 'gasto_educacion_pct_pib'    THEN '{"normalizacion":"pct_del_pib"}'
    WHEN 'gasto_sanitario_pct_pib'    THEN '{"normalizacion":"pct_del_pib"}'
  END::jsonb
 WHERE indicador IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'poblacion_65_mas_pct',
                     'poblacion_urbana_pct', 'densidad', 'alfabetizacion_adultos_pct',
                     'alfabetizacion_jovenes_pct', 'co2_per_capita',
                     'gasto_educacion_pct_pib', 'gasto_sanitario_pct_pib');

-- ── 3. Alias, antes de retirar nada ─────────────────────────────────────────
INSERT INTO indicadores.indicador_alias (codigo_viejo, codigo, dimensiones, nota)
SELECT fs.indicador,
       CASE
         WHEN fs.indicador IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'poblacion_65_mas_pct',
                               'poblacion_urbana_pct', 'densidad') THEN 'poblacion'
         WHEN fs.indicador LIKE 'alfabetizacion_%' THEN 'alfabetizacion'
         WHEN fs.indicador = 'co2_per_capita' THEN 'co2'
         WHEN fs.indicador = 'gasto_educacion_pct_pib' THEN 'gasto_educacion'
         WHEN fs.indicador = 'gasto_sanitario_pct_pib' THEN 'gasto_sanitario'
       END,
       fs.dimensiones,
       'Codigos planos del WDI (098)'
  FROM indicadores.fuente_serie fs
 WHERE fs.indicador IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'poblacion_65_mas_pct',
                        'poblacion_urbana_pct', 'densidad', 'alfabetizacion_adultos_pct',
                        'alfabetizacion_jovenes_pct', 'co2_per_capita',
                        'gasto_educacion_pct_pib', 'gasto_sanitario_pct_pib')
 GROUP BY fs.indicador, fs.dimensiones
ON CONFLICT (codigo_viejo) DO NOTHING;

-- ── 4. Preferencias: las que habia, con su celda ────────────────────────────
UPDATE indicadores.preferencia_dato p
   SET indicador = a.codigo, dimensiones = a.dimensiones
  FROM indicadores.indicador_alias a
 WHERE p.indicador = a.codigo_viejo AND a.nota = 'Codigos planos del WDI (098)';

-- Y una explicita por cada expresion nueva de `poblacion` a nivel pais. La del WEO
-- ({}, prioridad 1) es compatible con cualquier peticion; sin estas, el titular de
-- la densidad o de los recuentos por edad lo decidiria el desempate alfabetico. Los
-- recuentos (`normalizacion=total` + tramo) llegan en la misma tanda por el CSV.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota)
SELECT 'poblacion', 'pais', 1, 'wb_wdi', d::jsonb, 'Unico proveedor a nivel pais (098).'
  FROM unnest(ARRAY[
    '{"normalizacion":"pct_de_poblacion","grupo_edad":"65_mas"}',
    '{"normalizacion":"pct_de_poblacion","zona":"urbana"}',
    '{"normalizacion":"por_km2"}',
    '{"normalizacion":"total","grupo_edad":"0_14"}',
    '{"normalizacion":"total","grupo_edad":"15_64"}',
    '{"normalizacion":"total","grupo_edad":"65_mas"}',
    '{"normalizacion":"total","zona":"urbana"}'
  ]) AS d
ON CONFLICT DO NOTHING;

-- ── 5. Mover las series y retirar los codigos ───────────────────────────────
UPDATE indicadores.fuente_serie fs
   SET indicador = a.codigo
  FROM indicadores.indicador_alias a
 WHERE fs.indicador = a.codigo_viejo AND a.nota = 'Codigos planos del WDI (098)';

DELETE FROM indicadores.indicador
 WHERE codigo IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'poblacion_65_mas_pct',
                  'poblacion_urbana_pct', 'densidad', 'alfabetizacion_adultos_pct',
                  'alfabetizacion_jovenes_pct', 'co2_per_capita',
                  'gasto_educacion_pct_pib', 'gasto_sanitario_pct_pib');

-- `poblacion` deja de afirmar una unidad: ya tiene personas, hab./km2 y %. Cada
-- serie lleva la suya (todas las de personas lo dicen en `fuente_serie.unidad`).
UPDATE indicadores.indicador
   SET unidad_defecto = '',
       descripcion = 'Poblacion residente. Un solo indicador cuyas formas de expresion '
                     'son dimensiones: el total en personas (la de defecto), la densidad '
                     '(por km2 de superficie terrestre), y las cuotas por tramo de edad '
                     'o por zona urbana (% de la poblacion), con sus recuentos.'
 WHERE codigo = 'poblacion';

-- `superficie` tiene una sola expresion, pero la declara: asi la app la trata como
-- el indicador a secas y la identidad poblacion = superficie x densidad casa.
UPDATE indicadores.indicador SET expresion_defecto = '{"normalizacion":"total"}'
 WHERE codigo = 'superficie';

SELECT indicadores.refrescar_catalogo(false);

-- ── Autocomprobacion ────────────────────────────────────────────────────────
DO $$
DECLARE n int; v double precision;
BEGIN
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo IN ('poblacion_0_14_pct', 'poblacion_15_64_pct', 'poblacion_65_mas_pct',
                      'poblacion_urbana_pct', 'densidad', 'alfabetizacion_adultos_pct',
                      'alfabetizacion_jovenes_pct', 'co2_per_capita',
                      'gasto_educacion_pct_pib', 'gasto_sanitario_pct_pib');
    ASSERT n = 0, 'quedan ' || n || ' codigos planos en el catalogo';

    SELECT count(*) INTO n FROM indicadores.indicador_alias WHERE nota = 'Codigos planos del WDI (098)';
    ASSERT n = 10, 'se esperaban 10 alias, hay ' || n;

    PERFORM 1 FROM indicadores.preferencia_dato p
     WHERE NOT EXISTS (SELECT 1 FROM indicadores.indicador i WHERE i.codigo = p.indicador);
    ASSERT NOT FOUND, 'hay preferencias colgando de un codigo retirado';

    -- Las tres cuotas de edad de Espana suman 100 (mismo valor, otra expresion).
    SELECT sum(o.valor) INTO v
      FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     WHERE fs.indicador = 'poblacion' AND fs.dimensiones ->> 'normalizacion' = 'pct_de_poblacion'
       AND fs.dimensiones ? 'grupo_edad' AND o.codigo_ine = 'ESP' AND o.periodo = '2023';
    ASSERT abs(v - 100) < 0.1, 'las cuotas de edad de Espana 2023 suman ' || v;

    -- `poblacion` a secas sigue siendo UNA serie por fuente y pais: la de personas.
    SELECT count(*) INTO n FROM (
        SELECT fs.source_id, o.codigo_ine
          FROM indicadores.observacion o
          JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
          JOIN indicadores.indicador i ON i.codigo = fs.indicador
         WHERE fs.indicador = 'poblacion' AND o.nivel = 'pais' AND o.periodo = '2023'
           AND NOT fs.dimensiones ? 'sexo'
           AND NOT EXISTS (SELECT 1 FROM jsonb_each_text(i.expresion_defecto) d
                            WHERE (fs.dimensiones ->> d.key) IS DISTINCT FROM d.value)
         GROUP BY 1, 2 HAVING count(*) > 1) q;
    ASSERT n = 0, n || ' paises con mas de una serie de poblacion a secas';

    SELECT count(*) INTO n FROM (
        SELECT dimensiones, nivel FROM indicadores.catalogo_variante
         WHERE indicador IN ('poblacion', 'alfabetizacion', 'co2', 'gasto_educacion', 'gasto_sanitario')
         GROUP BY indicador, dimensiones, nivel, metadata HAVING count(*) > 1) q;
    ASSERT n = 0, n || ' celdas duplicadas en el catalogo';
END $$;
