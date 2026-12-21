DROP INDEX IF EXISTS elections.ix_censo_municipio;
DROP INDEX IF EXISTS elections.ix_censo_provincia;

ALTER TABLE elections.censo_participacion
    DROP CONSTRAINT IF EXISTS ck_censo_ambito_exclusivo,
    DROP COLUMN IF EXISTS municipio_id,
    DROP COLUMN IF EXISTS provincia_id;
