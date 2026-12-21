DROP VIEW IF EXISTS elections.v_resultado_municipio;
DROP VIEW IF EXISTS elections.v_resultado_provincia;
DROP VIEW IF EXISTS elections.partido_alias;
DROP INDEX IF EXISTS elections.ix_partido_canonico;
ALTER TABLE elections.partido DROP COLUMN IF EXISTS canonico_id;
DROP FUNCTION IF EXISTS elections.fam_sigla(text);
DROP TABLE IF EXISTS raw.partido;
