-- `hist.shape_tierra` pasa de vista materializada a TABLA, y no es un capricho.
--
-- La 068 la creó como matview y su `REFRESH` **volvió a matar a Postgres por falta de
-- memoria**. El coste no era el problema —recortar 100 lindes tarda 3,3 s, o sea unos 2
-- minutos las 3.745—: el problema es que un `REFRESH` es UNA sentencia, así que el
-- agregado entero (3.745 geometrías recortadas) vive en memoria a la vez. En una máquina
-- de 8 GB compartida con la app, no cabe.
--
-- Como tabla, el cargador la llena POR LOTES y commitea cada uno: el pico de memoria es
-- el de un lote, no el del mundo. Es la misma lección que el propio cargador aprendió al
-- leer los 289 MB de JSON de Overpass de golpe.
--
-- Sigue siendo un detalle de cálculo y no un dato: no afirma nada que no esté ya en
-- `hist.territory_shape`, de la que cuelga con `ON DELETE CASCADE` para que no pueda
-- sobrevivir a la linde que recorta.

DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;
DROP MATERIALIZED VIEW IF EXISTS hist.shape_tierra;

CREATE TABLE hist.shape_tierra (
    shape_id uuid PRIMARY KEY REFERENCES hist.territory_shape(id) ON DELETE CASCADE,
    geom     geometry(MultiPolygon, 4326) NOT NULL
);

COMMENT ON TABLE hist.shape_tierra IS
    'Cada linde histórica recortada a la tierra firme de hoy (CGAZ). Caché de cálculo de hist.cobertura_anual: unir los recortes es lo mismo que recortar la unión —(A∪B)∩T = (A∩T)∪(B∩T)— y no revienta la memoria. La llena el cargador de OHM por lotes.';

CREATE MATERIALIZED VIEW hist.cobertura_anual AS
WITH anios AS (
    SELECT 1 AS anio
    UNION ALL SELECT generate_series(10, 1490, 10)
    UNION ALL SELECT generate_series(1500, extract(year FROM current_date)::int, 1)
),
referencia AS MATERIALIZED (
    SELECT ST_Area(ST_Union(geom_simple)::geography) / 1e6 AS km2
      FROM world.country_boundary
     WHERE source_id = 'geoboundaries_cgaz'
),
porAnio AS (
    -- El 1 de julio: un año es un intervalo y hay que elegir un día para preguntar por
    -- él. Mitad de año reparte el error de las lindes que empiezan o acaban dentro del
    -- año. Tiene que coincidir con `fechaDeAsOf` en la app.
    --
    -- El área sale del RECORTE y los conteos de la tabla BASE: una linde que no toca la
    -- tierra firme de hoy sigue siendo una linde que la base tiene, y las `unknown` —que
    -- no se pintan— hay que contarlas para poder decir cuántas se dejan fuera.
    SELECT a.anio,
           COALESCE(
               ST_Area(
                   ST_Union(t.geom) FILTER (WHERE s."precision" <> 'unknown')::geography
               ) / 1e6, 0) AS km2,
           count(s.id) FILTER (WHERE s."precision" <> 'unknown') AS n_lindes,
           count(s.id) FILTER (WHERE s."precision" = 'unknown') AS n_sin_fecha
      FROM anios a
      LEFT JOIN hist.territory_shape s
             ON s.possible @> make_date(a.anio, 7, 1)
      LEFT JOIN hist.shape_tierra t ON t.shape_id = s.id
     GROUP BY a.anio
)
SELECT p.anio,
       round(p.km2::numeric, 0) AS km2,
       round((p.km2 / r.km2 * 100)::numeric, 1) AS pct_2020,
       p.n_lindes::int AS n_lindes,
       p.n_sin_fecha::int AS n_sin_fecha
  FROM porAnio p CROSS JOIN referencia r
 ORDER BY p.anio
WITH NO DATA;

CREATE UNIQUE INDEX ix_cobertura_anual_anio ON hist.cobertura_anual (anio);

COMMENT ON MATERIALIZED VIEW hist.cobertura_anual IS
    'Cobertura del mapa histórico por año: km² de tierra firme de hoy con linde conocida ese año y su % sobre los 146,6 M km² de 2020. La puebla el cargador de OHM (shape_tierra primero); sin poblar, la app lo dice.';
