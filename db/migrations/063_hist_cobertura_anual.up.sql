-- La cobertura del mapa histórico tiene que poder decirse en pantalla.
--
-- El mapa por año que sirve `hist.territory_shape` NO cubre el mundo: en 1700 hay
-- lindes para poco más de la mitad de la tierra firme, y en 1500 para una quinta
-- parte. Un mapa que enseña ese hueco sin nombrarlo está diciendo "aquí no había
-- nada", que es falso y además es la clase de mentira que el esquema `hist` existe
-- para no contar. Hace falta un número al lado del mapa: "lindes de 1700 · cobertura
-- 58 %".
--
-- POR QUÉ PRECALCULADA Y NO EN LA PETICIÓN. La cobertura de un año es el área de la
-- UNIÓN de las lindes vigentes ese año (sumarlas cuenta dos veces los solapes, y en
-- el XIX hay muchos). Ese `ST_Union` tarda entre 2 y 4 segundos por año incluso sobre
-- las geometrías simplificadas. En una petición es inviable; como matview es un
-- número que ya está.
--
-- POR QUÉ `WITH NO DATA`. Poblarla son ~35 minutos de `ST_Union` año a año. Una
-- migración que tarda media hora bloquea el despliegue del esquema, y el esquema va
-- ANTES que la app (como en la 050). Se crea vacía —instantánea, desplegable— y la
-- puebla el cargador de OHM al terminar, que es quien sabe cuándo han cambiado las
-- lindes. La app trata la matview sin poblar como "cobertura desconocida" y lo dice;
-- no se rompe.
--
-- EL EJE DE AÑOS es deliberadamente irregular: por décadas hasta 1500 y año a año
-- desde entonces. Antes de 1500 hay 154 lindes en total para diez siglos: un eje
-- anual serían 1.500 filas casi todas idénticas. El detalle está donde están los
-- datos.
--
-- EL DENOMINADOR es la tierra firme de hoy según geoBoundaries CGAZ (146,6 M km²,
-- que es la superficie terrestre real). No es el área "correcta" del planeta en 1700
-- —esa no la sabe nadie y tampoco cambió—: es la vara con la que se mide cuánto del
-- mundo conocido tiene linde en la base.

CREATE MATERIALIZED VIEW hist.cobertura_anual AS
WITH anios AS (
    SELECT 1 AS anio
    UNION ALL SELECT generate_series(10, 1490, 10)
    UNION ALL SELECT generate_series(1500, extract(year FROM current_date)::int, 1)
),
referencia AS (
    SELECT ST_Area(ST_Union(geom_simple)::geography) / 1e6 AS km2
      FROM world.country_boundary
     WHERE source_id = 'geoboundaries_cgaz'
),
bruto AS (
    SELECT a.anio,
           -- El 1 de julio: un año es un intervalo y hay que elegir un día para
           -- preguntar por él. Mitad de año reparte el error de las lindes que
           -- empiezan o acaban dentro del año.
           ST_Area(
               ST_Union(s.geom_simple) FILTER (WHERE s."precision" <> 'unknown')::geography
           ) / 1e6 AS km2,
           count(s.id) FILTER (WHERE s."precision" <> 'unknown') AS n_lindes,
           -- Las lindes sin fecha casan con TODOS los años (su `possible` no tiene
           -- extremos), así que no se pintan. Contarlas aquí es lo que permite decir
           -- "105 entidades sin fecha conocida no se muestran" en vez de callarlo.
           count(s.id) FILTER (WHERE s."precision" = 'unknown') AS n_sin_fecha
      FROM anios a
      LEFT JOIN hist.territory_shape s
             ON s.possible @> make_date(a.anio, 7, 1)
     GROUP BY a.anio
)
SELECT b.anio,
       round(coalesce(b.km2, 0)::numeric, 0) AS km2,
       round((coalesce(b.km2, 0) / r.km2 * 100)::numeric, 1) AS pct_2020,
       b.n_lindes::int AS n_lindes,
       b.n_sin_fecha::int AS n_sin_fecha
  FROM bruto b CROSS JOIN referencia r
 ORDER BY b.anio
WITH NO DATA;

-- Único: hace falta para `REFRESH ... CONCURRENTLY` y es además la clave natural.
CREATE UNIQUE INDEX ix_cobertura_anual_anio ON hist.cobertura_anual (anio);

COMMENT ON MATERIALIZED VIEW hist.cobertura_anual IS
    'Cobertura del mapa histórico por año: km² de la unión de lindes vigentes y su % sobre la tierra firme de hoy. La puebla el cargador de OHM (REFRESH); sin poblar, la app lo dice.';


-- ── La fuente de fronteras «OpenHistoricalMap» ───────────────────────────────
--
-- El histórico entra en el mapa como una FUENTE DE FRONTERAS más del nivel país,
-- junto a CGAZ y Natural Earth: el usuario elige la cartografía y, con ésta, además
-- el año. Por eso necesita su fila en `world.source`, que es de donde `useCreditos`
-- saca la atribución y la licencia de lo que se está pintando.
--
-- NO lleva filas en `world.country_boundary` y no las va a llevar: sus geometrías
-- viven en `hist.territory_shape`, fechadas. La consecuencia es que
-- `getFuentesFronteras`, que lista las fuentes contando filas en `country_boundary`,
-- no la vería; la app la une a mano. Está dicho aquí porque es la trampa que hace
-- que la fuente "no aparezca" sin ningún error.

INSERT INTO world.source
    (source_id, name, provider, license, license_url, attribution, homepage_url, raw_format, notes)
VALUES (
    'openhistoricalmap',
    'OpenHistoricalMap',
    'OpenHistoricalMap',
    'CC0-1.0',
    'https://creativecommons.org/publicdomain/zero/1.0/',
    'OpenHistoricalMap contributors',
    'https://www.openhistoricalmap.org',
    'osm/overpass',
    'Lindes admin_level=2 con vigencia. Las geometrías viven en hist.territory_shape, no en world.country_boundary: esta fila existe para la atribución y para que la fuente sea elegible en el selector.'
)
ON CONFLICT (source_id) DO NOTHING;
