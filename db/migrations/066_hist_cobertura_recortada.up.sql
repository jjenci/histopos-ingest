-- La cobertura tiene que medir TIERRA, no mar.
--
-- La 063 definió la cobertura de un año como el área de la unión de sus lindes sobre la
-- tierra firme de hoy. El numerador no estaba recortado, y las lindes `admin_level=2` de
-- OHM llegan a menudo hasta el límite de las aguas territoriales; la simplificación a
-- 0,05° engorda además el litoral. Resultado: el año 2020 daba **105,7 %**, y un
-- porcentaje de cobertura por encima de 100 no es un número optimista, es un número que
-- dice que la magnitud no es la que su nombre promete.
--
-- Recortando la unión del año contra la tierra firme de hoy (`ST_Intersection`), 2020 da
-- **91,5 %**: OHM no tiene todos los microestados, y eso es exactamente lo que la cifra
-- debe reflejar.
--
-- QUÉ SIGNIFICA AHORA, con precisión: «qué parte de la tierra firme de HOY tenía linde
-- conocida en ese año». No es «qué parte del mundo de entonces», que nadie sabe y que
-- además no cambió: es la vara, constante, con la que se compara un año con otro.
--
-- La referencia se calcula UNA vez (`MATERIALIZED`): sin eso, Postgres puede recalcular
-- la unión de los 198 países por cada una de las 677 filas del eje.
--
-- Se redefine en una migración nueva en vez de reescribir la 063 porque la 063 ya estaba
-- aplicada y la 064 (ajena a este trabajo) no se puede revertir: su `down` borra una fila
-- de `ops.comando` que `ops.job` ya referencia.

DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;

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
           -- El 1 de julio: un año es un intervalo y hay que elegir un día para
           -- preguntar por él. Mitad de año reparte el error de las lindes que empiezan
           -- o acaban dentro del año. Tiene que coincidir con `fechaDeAsOf` en la app.
           ST_Union(s.geom_simple) FILTER (WHERE s."precision" <> 'unknown') AS union_anio,
           count(s.id) FILTER (WHERE s."precision" <> 'unknown') AS n_lindes,
           -- Las lindes sin fecha casan con TODOS los años (su `possible` no tiene
           -- extremos), así que no se pintan. Contarlas aquí es lo que permite decir
           -- "110 entidades sin fecha conocida no se muestran" en vez de callarlo.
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

COMMENT ON MATERIALIZED VIEW hist.cobertura_anual IS
    'Cobertura del mapa histórico por año: km² de tierra firme de hoy con linde conocida ese año (unión recortada contra la tierra de 2020) y su %. La puebla el cargador de OHM (REFRESH); sin poblar, la app lo dice.';
