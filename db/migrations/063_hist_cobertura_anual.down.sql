-- El índice cae con la matview.
DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;

-- Sin filas en `world.country_boundary` que dependan de ella, el DELETE no arrastra
-- nada: la fuente histórica no tiene geometrías en `world`.
DELETE FROM world.source WHERE source_id = 'openhistoricalmap';
