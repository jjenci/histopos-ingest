-- Vuelve a la definición de la 063: el numerador SIN recortar contra la tierra de hoy.
-- Con ella, los años modernos pasan del 100 % porque las lindes de OHM incluyen aguas
-- territoriales.
DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;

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
           ST_Area(
               ST_Union(s.geom_simple) FILTER (WHERE s."precision" <> 'unknown')::geography
           ) / 1e6 AS km2,
           count(s.id) FILTER (WHERE s."precision" <> 'unknown') AS n_lindes,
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

CREATE UNIQUE INDEX ix_cobertura_anual_anio ON hist.cobertura_anual (anio);
