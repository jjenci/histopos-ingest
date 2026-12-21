-- Materializa la geometría simplificada de las divisiones del mundo.
--
-- `/api/geom?nivel=adm1` simplificaba EN VIVO en cada petición, y eso se paga por país:
-- Canadá son 1,2 M de vértices en 13 divisiones y tardaba **5,2 s** de punta a punta; el
-- juego CGAZ entero, 8,6 M de vértices, 19,8 s. Es exactamente el problema que la
-- migración 031 quitó del nivel país (~9,7 M de vértices, ~30 s por carga) con la columna
-- generada `country_boundary.geom_simple`.
--
-- Pero aquí NO se copia esa solución, y la razón la dejó escrita la 054 en el comentario
-- de esta misma columna: la tolerancia útil **depende del nivel** (un municipio no se
-- simplifica como un país) y una columna generada exige expresión fija. Esta tabla es
-- ADM1..ADM5. Así que la tolerancia sigue siendo DATO —columna `simplify_tolerance`, como
-- en worldgeo— y se rellena POR NIVEL. Hoy solo hay ADM1; el día que entre ADM2 elegirá
-- la suya sin tocar nada de esto.
--
-- 0,01° (~1,1 km) no es una elección nueva: es **la que la app ya venía aplicando** como
-- tolerancia por defecto de `nivel=adm1`, así que el mapa dibuja exactamente lo mismo que
-- antes. Lo único que cambia es que deja de recalcularse en cada petición.
--
-- Se rellenan las divisiones de las DOS fuentes cargadas (CGAZ 3.224, Natural Earth
-- 4.529): las dos pasaban por el mismo simplificado en vivo.

UPDATE world.admin_area
   SET geom_simplificada =
         ST_Multi(ST_SimplifyPreserveTopology(geom, 0.01))::geometry(MultiPolygon, 4326),
       simplify_tolerance = 0.01
 WHERE level = 1;

-- El índice parcial de la 054 (`WHERE geom_simplificada IS NOT NULL`) pasa a estar
-- poblado. No lo usa ninguna consulta de hoy —el desglose filtra por país y fuente, no por
-- geometría—; se deja porque es del modelo, no porque haga falta ya.
ANALYZE world.admin_area;

COMMENT ON COLUMN world.admin_area.geom_simplificada IS
    'Simplificación POR POLÍGONO para render web, materializada (migración 056) con la '
    'tolerancia que dice `simplify_tolerance` en esa misma fila. No es GENERATED como '
    'country_boundary.geom_simple porque la tolerancia útil depende del nivel (un municipio '
    'no se simplifica como un país) y una columna generada exige expresión fija. Quien '
    'ESCRIBA geom tiene que reescribir también esta y su tolerancia, o servirá una '
    'geometría vieja sin avisar: lo hace scripts/push_a_datamaps.sh de worldgeo. Además no '
    'preserva la topología ENTRE vecinos: para teselas, TopoJSON o tippecanoe → PMTiles.';

COMMENT ON COLUMN world.admin_area.simplify_tolerance IS
    'Grados con los que se simplificó `geom_simplificada` en ESTA fila. Es la que el '
    'consumidor compara con la tolerancia que le piden: si le piden MÁS detalle del que '
    'hay materializado, simplifica desde `geom` en vez de servir algo más basto de lo '
    'pedido.';
