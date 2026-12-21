-- Revierte 051. El esquema `hist` es aditivo y vive aislado: nada de `geo.*`, `world.*`,
-- `elections.*` ni `indicadores.*` depende de el, asi que basta con dejarlo caer entero.
--
-- La unica huella fuera de `hist` es la fila de la fuente en `raw.raw_sources`, que se
-- retira solo si nadie mas la referencia (no deberia: las series de indicadores no usan
-- OHM). El DELETE es condicional para no romper una carga ajena que la hubiera adoptado.

DROP VIEW IF EXISTS hist.v_name;
DROP VIEW IF EXISTS hist.v_shape;
DROP VIEW IF EXISTS hist.v_tie;

DROP TABLE IF EXISTS hist.tie;
DROP TABLE IF EXISTS hist.territory_shape;
DROP TABLE IF EXISTS hist.territory;
DROP TABLE IF EXISTS hist.entity_name;
DROP TABLE IF EXISTS hist.person;
DROP TABLE IF EXISTS hist.polity;
DROP TABLE IF EXISTS hist.interpretation_assertion;
DROP TABLE IF EXISTS hist.interpretation;
DROP TABLE IF EXISTS hist.assertion;
DROP TABLE IF EXISTS hist.source;
DROP TABLE IF EXISTS hist.vocab;

DROP FUNCTION IF EXISTS hist.rango(date, date);

DROP SCHEMA IF EXISTS hist;

DELETE FROM raw.raw_sources
 WHERE source_id = 'ohm_openhistoricalmap'
   AND NOT EXISTS (SELECT 1 FROM indicadores.fuente_serie WHERE source_id = 'ohm_openhistoricalmap')
   AND NOT EXISTS (SELECT 1 FROM geo.nivel WHERE geom_source_id = 'ohm_openhistoricalmap');

-- Las extensiones btree_gist y pg_trgm NO se eliminan: igual que postgis en la 001, otro
-- esquema puede haberlas adoptado y quitarlas seria un efecto colateral no pedido.
