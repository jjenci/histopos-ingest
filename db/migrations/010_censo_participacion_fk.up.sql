-- Reemplaza el patrón polimórfico (ambito_tipo + ambito_ref_id sin FK real)
-- de censo_participacion por columnas con FK tipadas: provincia_id y municipio_id.
--
-- Retrocompatibilidad: se conservan ambito_tipo y ambito_ref_id para no romper
-- las aplicaciones que ya leen esa tabla. Las nuevas consultas usan las FKs.

ALTER TABLE elections.censo_participacion
    ADD COLUMN provincia_id smallint REFERENCES geo.provincia(id),
    ADD COLUMN municipio_id integer  REFERENCES geo.municipio(id);

-- Poblar desde datos existentes.
UPDATE elections.censo_participacion
   SET provincia_id = ambito_ref_id::smallint
 WHERE ambito_tipo = 'provincia';

UPDATE elections.censo_participacion
   SET municipio_id = ambito_ref_id
 WHERE ambito_tipo = 'municipio';

-- Constraint: exactamente una de las dos FKs debe estar rellena.
ALTER TABLE elections.censo_participacion
    ADD CONSTRAINT ck_censo_ambito_exclusivo
        CHECK (
            (provincia_id IS NOT NULL AND municipio_id IS NULL)
            OR
            (provincia_id IS NULL     AND municipio_id IS NOT NULL)
        );

-- Índices para las nuevas columnas (los JOINs frecuentes usarán éstos).
CREATE INDEX ix_censo_provincia
    ON elections.censo_participacion (eleccion_id, provincia_id)
    WHERE provincia_id IS NOT NULL;

CREATE INDEX ix_censo_municipio
    ON elections.censo_participacion (eleccion_id, municipio_id)
    WHERE municipio_id IS NOT NULL;
