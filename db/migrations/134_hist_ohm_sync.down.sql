-- Deshace la 134. Vuelve el eje de la 069 (sin a. C.) y se van el informe, la funcion,
-- el comando y los tipos de entidad nuevos (solo si ninguna polity los usa: si se
-- usan, la 134 ya cargo datos y bajar no debe dejarlos colgando de un tipo inexistente).
DELETE FROM ops.comando WHERE clave = 'hist-ohm-sync';

DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;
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

DROP FUNCTION IF EXISTS geo.sincronizar_hist_polity();
DROP TABLE IF EXISTS hist.ohm_relacion_informe;

DELETE FROM hist.vocab v
 WHERE v.kind = 'polity_kind'
   AND v.key IN ('culture', 'occupation', 'reservation', 'condominium', 'disputed_territory')
   AND NOT EXISTS (SELECT 1 FROM hist.polity p WHERE p.polity_kind = v.key);
