-- Revierte la materialización (056). La geometría cruda no se toca: `geom_simplificada`
-- es derivada, así que vaciarla no pierde nada — el consumidor vuelve a simplificar en
-- vivo, más lento pero idéntico.
UPDATE world.admin_area
   SET geom_simplificada = NULL,
       simplify_tolerance = NULL
 WHERE level = 1;

COMMENT ON COLUMN world.admin_area.geom_simplificada IS
    'Simplificación POR POLÍGONO para render web. No es GENERATED como '
    'country_boundary.geom_simple porque la tolerancia útil depende del nivel (un municipio '
    'no se simplifica como un país) y una columna generada exige expresión fija. Además no '
    'preserva la topología ENTRE vecinos: para teselas, TopoJSON o tippecanoe → PMTiles.';

COMMENT ON COLUMN world.admin_area.simplify_tolerance IS NULL;
