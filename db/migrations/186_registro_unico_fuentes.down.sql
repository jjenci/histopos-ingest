-- Deshace la 186. Las filas sembradas en raw.raw_sources se quedan (son del CSV de catalog-load).

DROP VIEW IF EXISTS raw.v_licencia_efectiva;
DROP VIEW IF EXISTS raw.v_fuente;
DROP TABLE IF EXISTS raw.fuente_autoridad;

-- hist.source: vuelven a NULL las que la 186 enlazó y el índice de la 160 vuelve.
DROP INDEX IF EXISTS hist.ux_source_raw_dataset;
ALTER TABLE hist.source ALTER COLUMN raw_source_id DROP NOT NULL;
UPDATE hist.source SET raw_source_id = NULL
 WHERE raw_source_id IN ('wikidata', 'frus_office_historian', 'appeal_lytton');
CREATE UNIQUE INDEX ux_source_raw_source ON hist.source (raw_source_id) WHERE raw_source_id IS NOT NULL;

ALTER TABLE world.source DROP COLUMN IF EXISTS raw_source_id;

DELETE FROM meta.campo c
 USING meta.objeto o
 WHERE o.id = c.objeto_id AND o.clave = 'raw_source' AND c.clave = 'licencia_spdx';
ALTER TABLE raw.raw_sources DROP CONSTRAINT IF EXISTS raw_sources_licencia_spdx_check;
ALTER TABLE raw.raw_sources DROP COLUMN IF EXISTS licencia_spdx;
