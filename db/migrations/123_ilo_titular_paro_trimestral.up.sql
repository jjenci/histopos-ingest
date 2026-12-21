-- La OIT pasa a titular del paro trimestral por país (123).
--
-- POR QUE. Decisión de diseño del 2026-10-07 (ampliación de series por país). La 122
-- dejó a Eurostat como titular de `tasa_paro_oit` trimestral (15-74 años, 35 países) y guardó el
-- total de la OIT con `grupo_edad=15_mas` para que no compitiera por esa celda. Pero la app sirve
-- UNA fuente por celda, sin caer a otra país a país: con Eurostat de titular, el mapa trimestral
-- enseñaba 34 países en 2026-T2; con la OIT, 51 (71 en toda la serie, los de Eurostat incluidos).
--
-- QUE CAMBIA.
--   · Las tres series totales de la OIT (ambos sexos, hombres, mujeres) pierden `grupo_edad=15_mas`:
--     el total de edades es AUSENCIA de la clave, como en Eurostat, y así comparten celda.
--     El catálogo (`catalogs/series_catalog.csv`) se cambia igual: es el dueño de las dimensiones.
--   · La preferencia del paro trimestral a secas pasa a la OIT (prioridad 1) y Eurostat queda
--     como alternativa (prioridad 2). La preferencia es COMPATIBLE con sexo, así que vale también
--     para hombres y mujeres.
--
-- QUE SE PIERDE A SABIENDAS. España 2026-T2 pasa de 10,2 (Eurostat, 15-74) a 10,1 (OIT, 15+), y
-- Serbia y Bosnia, que solo publica Eurostat, salen del mapa trimestral por defecto (siguen
-- disponibles eligiendo la fuente Eurostat). El anual (WDI) no cambia.

UPDATE indicadores.fuente_serie
   SET dimensiones = dimensiones - 'grupo_edad'
 WHERE source_id = 'ilo_ilostat'
   AND indicador = 'tasa_paro_oit'
   AND dimensiones->>'grupo_edad' = '15_mas';

DELETE FROM indicadores.preferencia_dato
 WHERE indicador = 'tasa_paro_oit' AND nivel = 'pais'
   AND dimensiones = '{"frecuencia": "trimestral"}'::jsonb;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota) VALUES
    ('tasa_paro_oit', 'pais', 1::smallint, 'ilo_ilostat', '{"frecuencia": "trimestral"}'::jsonb,
     'Paro trimestral por defecto: OIT (15+, desestacionalizado, 71 países). Decisión del usuario 2026-10-07.'),
    ('tasa_paro_oit', 'pais', 2::smallint, 'eurostat_dissemination', '{"frecuencia": "trimestral"}'::jsonb,
     'Alternativa: Eurostat (15-74, 35 países europeos).');

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.fuente_serie
     WHERE source_id = 'ilo_ilostat' AND indicador = 'tasa_paro_oit' AND dimensiones ? 'grupo_edad'
       AND dimensiones->>'grupo_edad' = '15_mas';
    ASSERT n = 0, 'Migración 123: quedan series de la OIT con grupo_edad=15_mas';
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'tasa_paro_oit' AND nivel = 'pais' AND prioridad = 1
       AND dataset = 'ilo_ilostat' AND dimensiones = '{"frecuencia": "trimestral"}'::jsonb;
    ASSERT n = 1, 'Migración 123: falta la preferencia de la OIT';
END $$;
