-- Deshace la 184: los parámetros de autovacuum de observacion vuelven a los del servidor.
-- SHARE UPDATE EXCLUSIVE, solo catálogo.
ALTER TABLE indicadores.observacion RESET (
    autovacuum_vacuum_insert_scale_factor,
    autovacuum_analyze_scale_factor
);
