-- Verify del registro único de fuentes (186).
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 \
--         < scripts/verify_fuentes.sql
-- Solo lee. Lista lo que falla y sale con error; en verde imprime "OK". Recorre los ids de
-- fuente de geo.entidad_frontera (4,7 GB): tarda segundos; no lo metas en el ensayo de una
-- migración que tenga locks abiertos.
--
-- Qué comprueba:
--   1. todo `fuente_id` de geo.entidad_frontera, geo.entidad_jerarquia, geo.entidad_nombre y
--      geo.cartografia_fuente resuelve en raw.v_fuente;
--   2. ninguna fila de hist.source ni de world.source sin su fuente del registro;
--   3. raw.v_fuente tiene un id por fila;
--   4. toda fuente de raw.fuente_autoridad está en el registro (la FK lo garantiza; se lista);
--   5. las fuentes del registro con fila en world.source dan sus indicadores;
--   6. (3b) la fuente de toda cartografía con fecha tiene SPDX: catalog-load lo borra si el CSV
--      no lo lleva (pasó con la 186).

\set ON_ERROR_STOP on

CREATE TEMP TABLE pg_temp.fallos (comprobacion text, detalle text);

\echo '== 1. fuente_id sin resolver en raw.v_fuente (tiene que salir vacío) =='
INSERT INTO pg_temp.fallos
SELECT 'fuente sin registro', x.tabla || ': ' || x.fuente_id
  FROM (SELECT DISTINCT 'geo.entidad_frontera' AS tabla, fuente_id FROM geo.entidad_frontera
        UNION
        SELECT DISTINCT 'geo.entidad_jerarquia', fuente_id FROM geo.entidad_jerarquia
        UNION
        SELECT DISTINCT 'geo.entidad_nombre', fuente_id FROM geo.entidad_nombre
        UNION
        SELECT DISTINCT 'geo.cartografia_fuente', fuente_id FROM geo.cartografia_fuente) x
 WHERE x.fuente_id IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM raw.v_fuente v WHERE v.fuente_id = x.fuente_id);

\echo '== 2. hist.source y world.source sin fuente del registro =='
INSERT INTO pg_temp.fallos
SELECT 'hist.source sin raw_source_id', title FROM hist.source WHERE raw_source_id IS NULL
UNION ALL
SELECT 'world.source sin raw_source_id', source_id FROM world.source WHERE raw_source_id IS NULL;

\echo '== 3. ids repetidos en raw.v_fuente =='
INSERT INTO pg_temp.fallos
SELECT 'v_fuente repetida', fuente_id FROM raw.v_fuente GROUP BY fuente_id HAVING count(*) > 1;

\echo '== 3b. Fuente de una cartografía con fecha sin SPDX (catalog-load lo borra si el CSV no lo lleva) =='
INSERT INTO pg_temp.fallos
SELECT 'cartografia con fecha sin SPDX', x.raw_source_id
  FROM (SELECT f.raw_source_id FROM hist.interpretacion_fuente f
        UNION
        SELECT w.raw_source_id FROM world.source w
          JOIN geo.cartografia c ON c.id = w.source_id AND c.con_fecha) x
  JOIN raw.raw_sources rs ON rs.source_id = x.raw_source_id
 WHERE rs.licencia_spdx IS NULL;

\echo '== 4. Autoridad por aspecto =='
SELECT aspecto, string_agg(source_id || '=' || orden, ', ' ORDER BY orden) AS orden
  FROM raw.fuente_autoridad GROUP BY aspecto ORDER BY aspecto;

\echo '== 5. Cartografías de world.source con su licencia =='
SELECT fuente_id, raw_source_id, licencia_spdx, redistribuible, derivable, comercial, copyleft
  FROM raw.v_fuente WHERE origen = 'world' ORDER BY fuente_id;

\echo '== Fallos =='
SELECT * FROM pg_temp.fallos ORDER BY 1, 2;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM pg_temp.fallos;
    IF n > 0 THEN
        RAISE EXCEPTION 'verify_fuentes: % fallos', n;
    END IF;
    RAISE NOTICE 'OK';
END $$;
