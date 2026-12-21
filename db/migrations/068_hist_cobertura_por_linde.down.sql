-- Vuelve a la definición de la 066: recorta la unión del año contra la tierra entera.
-- Da la misma cifra y se come la memoria del servidor al poblarla.
DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;
DROP MATERIALIZED VIEW IF EXISTS hist.shape_tierra;

CREATE MATERIALIZED VIEW hist.cobertura_anual AS
WITH anios AS (
    SELECT 1 AS anio
    UNION ALL SELECT generate_series(10, 1490, 10)
    UNION ALL SELECT generate_series(1500, extract(year FROM current_date)::int, 1)
),
referencia AS MATERIALIZED (
    SELECT ST_Union(geom_simple) AS tierra,
           ST_Area(ST_Union(geom_simple)::geography) / 1e6 AS km2
      FROM world.country_boundary
     WHERE source_id = 'geoboundaries_cgaz'
),
bruto AS (
    SELECT a.anio,
           ST_Union(s.geom_simple) FILTER (WHERE s."precision" <> 'unknown') AS union_anio,
           count(s.id) FILTER (WHERE s."precision" <> 'unknown') AS n_lindes,
           count(s.id) FILTER (WHERE s."precision" = 'unknown') AS n_sin_fecha
      FROM anios a
      LEFT JOIN hist.territory_shape s
             ON s.possible @> make_date(a.anio, 7, 1)
     GROUP BY a.anio
),
recortado AS (
    SELECT b.anio, b.n_lindes, b.n_sin_fecha,
           CASE WHEN b.union_anio IS NULL THEN 0
                ELSE ST_Area(ST_Intersection(b.union_anio, r.tierra)::geography) / 1e6
           END AS km2,
           r.km2 AS km2_ref
      FROM bruto b CROSS JOIN referencia r
)
SELECT anio,
       round(km2::numeric, 0) AS km2,
       round((km2 / km2_ref * 100)::numeric, 1) AS pct_2020,
       n_lindes::int AS n_lindes,
       n_sin_fecha::int AS n_sin_fecha
  FROM recortado
 ORDER BY anio
WITH NO DATA;

CREATE UNIQUE INDEX ix_cobertura_anual_anio ON hist.cobertura_anual (anio);
