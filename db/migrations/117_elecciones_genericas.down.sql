-- Deshace la 117. DESTRUCTIVO para los datos no espanoles: `elections.resultado`
-- y `elections.circunscripcion` se borran con todo lo que tengan. Espana no se toca
-- (nunca estuvo aqui). La UNIQUE original de la sigla solo se recrea si no hay siglas
-- repetidas entre jurisdicciones; si las hay, el down falla a proposito.

DROP VIEW IF EXISTS elections.v_eleccion_parlgov;
DROP VIEW IF EXISTS elections.v_resultado_circunscripcion;
DROP VIEW IF EXISTS elections.v_resultado;

DROP INDEX IF EXISTS elections.ux_partido_sigla_jurisdiccion;
ALTER TABLE elections.partido ADD CONSTRAINT partido_sigla_key UNIQUE (sigla);
ALTER TABLE elections.partido
    DROP COLUMN IF EXISTS wikidata,
    DROP COLUMN IF EXISTS parlgov_party_id,
    DROP COLUMN IF EXISTS jurisdiccion_id;

DROP FUNCTION IF EXISTS elections.add_resultado_partition(text);
DROP TABLE IF EXISTS elections.resultado;
DROP TABLE IF EXISTS elections.circunscripcion;

DROP INDEX IF EXISTS elections.eleccion_jurisdiccion_fecha_idx;
ALTER TABLE elections.eleccion
    DROP COLUMN IF EXISTS parlgov_election_id,
    DROP COLUMN IF EXISTS vueltas,
    DROP COLUMN IF EXISTS escanos_totales,
    DROP COLUMN IF EXISTS jurisdiccion_id;

DROP TABLE IF EXISTS elections.jurisdiccion;
