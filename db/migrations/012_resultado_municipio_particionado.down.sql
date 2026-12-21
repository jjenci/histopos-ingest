DROP FUNCTION IF EXISTS elections.add_eleccion_partition(text);

-- Reconstituir tabla no-particionada con los datos de todas las particiones.
CREATE TABLE elections.resultado_municipio_legacy (
    eleccion_id    text     NOT NULL,
    municipio_id   integer  NOT NULL,
    candidatura_id integer  NOT NULL,
    votos          integer  NOT NULL CHECK (votos >= 0),
    PRIMARY KEY (eleccion_id, municipio_id, candidatura_id)
);

INSERT INTO elections.resultado_municipio_legacy
SELECT * FROM elections.resultado_municipio;

DROP TABLE elections.resultado_municipio;

ALTER TABLE elections.resultado_municipio_legacy
    RENAME TO resultado_municipio;

-- Restaurar FKs y índices originales.
ALTER TABLE elections.resultado_municipio
    ADD CONSTRAINT resultado_municipio_eleccion_id_fkey
        FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    ADD CONSTRAINT resultado_municipio_municipio_id_fkey
        FOREIGN KEY (municipio_id) REFERENCES geo.municipio(id),
    ADD CONSTRAINT resultado_municipio_candidatura_id_fkey
        FOREIGN KEY (candidatura_id) REFERENCES elections.candidatura(id) ON DELETE CASCADE;

CREATE INDEX ix_resmuni_candidatura ON elections.resultado_municipio (eleccion_id, candidatura_id);
CREATE INDEX ix_resmuni_municipio   ON elections.resultado_municipio (eleccion_id, municipio_id);
