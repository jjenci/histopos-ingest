-- Geometría de país PRE-SIMPLIFICADA para la coropleta mundial (nivel "Países").
--
-- Las fronteras crudas de `world.country_boundary.geom` suman ~9,7 M de vértices (≈149 MB;
-- una sola llega a 528 k). Simplificarlas EN VIVO en cada carga del mapa
-- (`ST_SimplifyPreserveTopology`) costaba ~30 s por petición: al entrar en "Ver por Países"
-- el mapa tardaba una barbaridad.
--
-- Esta columna GENERADA STORED materializa la versión simplificada (tolerancia 0,05° ≈ 5 km,
-- resolución de sobra para una vista mundial) una sola vez y se mantiene sola en cada
-- inserción/actualización de `geom` (futuras ingestas). El endpoint `/api/geom?nivel=pais`
-- la lee directa: `ST_AsGeoJSON` de ~76 k vértices → milisegundos en vez de 30 s.
--
-- `ST_SimplifyPreserveTopology` y `ST_Multi` son IMMUTABLE, requisito de las columnas
-- generadas. El poblado inicial recorre todas las filas (~20 s, coste único de la migración).
ALTER TABLE world.country_boundary
    ADD COLUMN geom_simple geometry(MultiPolygon, 4326)
    GENERATED ALWAYS AS (
        ST_Multi(ST_SimplifyPreserveTopology(geom, 0.05))::geometry(MultiPolygon, 4326)
    ) STORED;

COMMENT ON COLUMN world.country_boundary.geom_simple IS
    'Frontera simplificada (tol. 0,05°) para la coropleta mundial. Generada; no editar a mano.';
