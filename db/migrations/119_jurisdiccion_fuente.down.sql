DROP TABLE IF EXISTS elections.jurisdiccion_fuente;
DELETE FROM raw.raw_sources WHERE source_id = 'poliwave_sources_index';
