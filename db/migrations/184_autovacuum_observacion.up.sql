-- Fase 7 (A3): el autovacuum de indicadores.observacion, por inserciones y no por porcentaje
-- del 20 %.
--
-- observacion (7,1 M filas, 2,8 GB) crece a golpes de carga: con los defectos
-- (autovacuum_vacuum_insert_scale_factor 0,2 y autovacuum_analyze_scale_factor 0,1) el
-- VACUUM por inserciones esperaba a ~1,4 M filas nuevas y el ANALYZE a ~700 mil, así que
-- tras una carga mediana el mapa de visibilidad (index-only scans) y las estadísticas se
-- quedaban viejos durante días. Con 0,02, unas 140 mil filas.
--
-- LOCKS. SET de parámetros de autovacuum toma SHARE UPDATE EXCLUSIVE: no choca con lecturas
-- ni escrituras (sí con DDL y con otro VACUUM). Solo catálogo: milisegundos.
ALTER TABLE indicadores.observacion SET (
    autovacuum_vacuum_insert_scale_factor = 0.02,
    autovacuum_analyze_scale_factor = 0.02
);
