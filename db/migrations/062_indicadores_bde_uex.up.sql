-- Banco de España — llena los cuatro códigos que la 061 dejó catalogados pero
-- sin fuente (`tipo_cambio`, `deuda_externa`, `reservas_internacionales`,
-- `competitividad`): el recurso CSV concreto de cada uno se verificó en vivo
-- el 2026-09-13. Mismo `source_id`/`dataset`/licencia que la 060/061: no hace
-- falta darlos de alta de nuevo.
--
-- Verificado en vivo sobre los CSV reales:
--   · `cal_uex_sce001` (tipos de cambio, mensual, ENE 1959 → AGO 2026): solo
--     35 de 47 columnas son tipos de cambio bilaterales del euro
--     (`bde.parse_tipo_cambio`); el resto son cruces con el dólar y dos
--     índices de tipo de cambio efectivo, otro concepto.
--   · `cal_uex_sce006` (Posición de Inversión Internacional / deuda externa,
--     trimestral, DIC 1992 → MAR 2026): las 175 columnas están en Millones de
--     euros, sin filtrar por unidad.
--   · `cal_uex_sce008` (reservas internacionales, mensual, ENE 1970 → AGO
--     2026): solo 19 de 29 columnas están en Miles de euros
--     (`bde.parse_reservas_internacionales`); las otras 10 están en Millones
--     de SDR y Miles de onzas troy (oro), sin conversión fija a euros.
--   · `cal_uex_sce002` (índices de competitividad, mensual, ENE 1979 → JUL
--     2026): solo 54 de 64 columnas son el índice (`Base primer trimestre de
--     1999 = 100`, `bde.parse_competitividad`); el resto son tipos de cambio
--     bilaterales sueltos y el agregado EER ponderado.
--
-- Los cuatro son solo `nacional`: ninguno trae desglose territorial en la
-- fuente.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('tipo_cambio', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: cal_uex_sce001 (BDE), solo columnas de tipo de cambio bilateral del euro.'),
        ('deuda_externa', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: cal_uex_sce006 (Posicion de Inversion Internacional, BDE), sin desglose territorial.'),
        ('reservas_internacionales', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: cal_uex_sce008 (BDE), solo columnas en Miles de euros.'),
        ('competitividad', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: cal_uex_sce002 (BDE), solo columnas del indice (Base 1T1999=100).')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.preferencia_dato
     WHERE indicador IN ('tipo_cambio', 'deuda_externa', 'reservas_internacionales', 'competitividad');
    IF n <> 4 THEN
        RAISE EXCEPTION 'Migracion 062: se esperaban 4 filas de preferencia_dato, hay %', n;
    END IF;
END $$;
