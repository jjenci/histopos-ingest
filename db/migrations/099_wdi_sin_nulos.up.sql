-- El WDI deja de guardar el rectangulo de nulos (099).
--
-- POR QUE. La API del Banco Mundial devuelve cada indicador como el rectangulo
-- pais x ano completo desde 1960, y el adaptador lo guardaba entero: 159.583 de
-- las 553.410 observaciones del WDI eran NULL (29 %; 92 % en alfabetizacion,
-- 91,5 % en muertes en combate). No son datos: inflan los recuentos (un
-- `count(*)` de VC.BTL.DETH daba 14.190 filas para 1.197 valores) y alargan el
-- eje de tiempo de series que acaban antes (densidad y superficie llegaban a
-- 2025 con 2024-2025 vacios para todos los paises).
--
-- Desde esta tanda el parser no emite los anos sin dato (`worldbank-wdi-2`) y la
-- fuente pide `poda_periodos`: una observacion guardada que no venga en la
-- captura es un valor que el Banco retiro, y el pipeline la borra en vez de
-- pisarla con un NULL. Aqui se limpia lo que ya habia. Solo el WDI: en otras
-- fuentes un NULL puede ser una supresion con significado (el `<5` del SEPE).
--
-- NO CAMBIA NINGUN DATO SERVIDO: la app ya filtraba `valor IS NOT NULL`.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.source_id = 'wb_wdi_2026_07'
   AND o.valor IS NULL;

SELECT indicadores.refrescar_catalogo(false);

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     WHERE fs.source_id = 'wb_wdi_2026_07' AND o.valor IS NULL;
    ASSERT n = 0, 'quedan ' || n || ' observaciones NULL del WDI';
    SELECT count(*) INTO n
      FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     WHERE fs.source_id = 'wb_wdi_2026_07';
    ASSERT n > 350000, 'el WDI se ha quedado con ' || n || ' observaciones (esperadas ~394.000)';
END $$;
