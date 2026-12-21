-- Vuelve a la 068: `shape_tierra` como matview, cuyo REFRESH no cabe en memoria.
DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;
DROP TABLE IF EXISTS hist.shape_tierra;

CREATE MATERIALIZED VIEW hist.shape_tierra AS
SELECT s.id, s.possible, s."precision",
       ST_Union(ST_Intersection(s.geom_simple, cb.geom_simple)) AS geom
  FROM hist.territory_shape s
  JOIN world.country_boundary cb
    ON cb.source_id = 'geoboundaries_cgaz'
   AND s.geom_simple && cb.geom_simple
   AND ST_Intersects(s.geom_simple, cb.geom_simple)
 GROUP BY s.id, s.possible, s."precision"
WITH NO DATA;

CREATE UNIQUE INDEX ix_shape_tierra_id ON hist.shape_tierra (id);
CREATE INDEX ix_shape_tierra_possible ON hist.shape_tierra USING gist (possible);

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
area AS (
    SELECT a.anio,
           COALESCE(ST_Area(ST_Union(t.geom)::geography) / 1e6, 0) AS km2
      FROM anios a
      LEFT JOIN hist.shape_tierra t
             ON t.possible @> make_date(a.anio, 7, 1)
            AND t."precision" <> 'unknown'
     GROUP BY a.anio
),
conteos AS (
    SELECT a.anio,
           count(s.id) FILTER (WHERE s."precision" <> 'unknown') AS n_lindes,
           count(s.id) FILTER (WHERE s."precision" = 'unknown') AS n_sin_fecha
      FROM anios a
      LEFT JOIN hist.territory_shape s
             ON s.possible @> make_date(a.anio, 7, 1)
     GROUP BY a.anio
)
SELECT c.anio,
       round(ar.km2::numeric, 0) AS km2,
       round((ar.km2 / r.km2 * 100)::numeric, 1) AS pct_2020,
       c.n_lindes::int AS n_lindes,
       c.n_sin_fecha::int AS n_sin_fecha
  FROM conteos c
  JOIN area ar ON ar.anio = c.anio
 CROSS JOIN referencia r
 ORDER BY c.anio
WITH NO DATA;

CREATE UNIQUE INDEX ix_cobertura_anual_anio ON hist.cobertura_anual (anio);
