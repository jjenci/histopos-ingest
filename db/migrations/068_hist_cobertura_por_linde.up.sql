-- El recorte de la cobertura, sin tumbar el servidor.
--
-- La 066 recortó la cobertura contra la tierra firme de hoy y el resultado era correcto,
-- pero la forma de calcularlo no: `ST_Intersection(union_del_año, union_de_toda_la_tierra)`
-- repetido para los 677 años del eje construye un intermedio enorme cada vez. En la
-- máquina de dev (8 GB, con la app y la ingesta encima) **Postgres mató el backend por
-- falta de memoria** a los 20 minutos y la matview se quedó sin poblar.
--
-- LA MISMA CIFRA, POR OTRO CAMINO. Recortar la unión es idéntico a unir los recortes:
--
--     (A ∪ B) ∩ T  ==  (A ∩ T) ∪ (B ∩ T)
--
-- así que cada linde se recorta UNA vez —y contra los países que de verdad toca, vía el
-- índice GIST, no contra la tierra entera— y el eje de años se limita a unir los trozos
-- ya recortados, que es exactamente el trabajo que la 063 ya hacía sin problemas. Ningún
-- intermedio grande, ningún pico de memoria.
--
-- `hist.shape_tierra` es un detalle de cálculo, no un dato nuevo: no afirma nada que no
-- estuviera ya en `hist.territory_shape`. Se refresca con la cobertura, antes que ella.

DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;

CREATE MATERIALIZED VIEW hist.shape_tierra AS
SELECT s.id,
       s.possible,
       s."precision",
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

COMMENT ON MATERIALIZED VIEW hist.shape_tierra IS
    'Cada linde histórica recortada a la tierra firme de hoy (CGAZ). Detalle de cálculo de hist.cobertura_anual: unir los recortes es lo mismo que recortar la unión, y no revienta la memoria.';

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
    -- El 1 de julio: un año es un intervalo y hay que elegir un día para preguntar por
    -- él. Mitad de año reparte el error de las lindes que empiezan o acaban dentro del
    -- año. Tiene que coincidir con `fechaDeAsOf` en la app.
    SELECT a.anio,
           COALESCE(ST_Area(ST_Union(t.geom)::geography) / 1e6, 0) AS km2
      FROM anios a
      LEFT JOIN hist.shape_tierra t
             ON t.possible @> make_date(a.anio, 7, 1)
            AND t."precision" <> 'unknown'
     GROUP BY a.anio
),
conteos AS (
    -- Los conteos salen de la tabla BASE y no del recorte: una linde que no toca tierra
    -- firme de hoy (una isla que ya no existe, un error de la fuente) sigue siendo una
    -- linde que la base tiene, y las `unknown` —que no se pintan— hay que contarlas
    -- igualmente para poder decir cuántas se están dejando fuera.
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

COMMENT ON MATERIALIZED VIEW hist.cobertura_anual IS
    'Cobertura del mapa histórico por año: km² de tierra firme de hoy con linde conocida ese año y su % sobre los 146,6 M km² de 2020. La puebla el cargador de OHM (REFRESH, shape_tierra primero); sin poblar, la app lo dice.';
