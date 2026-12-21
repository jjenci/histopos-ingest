-- Las descartadas vuelven a `candidate`, que es donde estaban antes de la 059.
-- Se pierde el motivo del descarte, pero no el dato: sigue en el CSV, y volver a
-- aplicar la 059 más `catalog-load` lo recupera entero.

UPDATE raw.raw_sources
   SET ingestion_status = 'candidate', updated_at = now()
 WHERE ingestion_status = 'descartada';

ALTER TABLE raw.raw_sources DROP CONSTRAINT raw_sources_descarte_check;
ALTER TABLE raw.raw_sources DROP CONSTRAINT raw_sources_ingestion_status_check;

ALTER TABLE raw.raw_sources
    ADD CONSTRAINT raw_sources_ingestion_status_check
    CHECK (ingestion_status IN ('candidate', 'active', 'paused', 'retired'));

ALTER TABLE raw.raw_sources DROP COLUMN descarte_motivo;

COMMENT ON COLUMN raw.raw_sources.ingestion_status IS
    'Estado OPERATIVO de la fuente, propiedad de la sección /ingesta de la app. '
    'candidate = catalogada pero no la ingerimos · active = en ingesta · '
    'paused = suspendida a propósito · retired = ya no se usa. '
    'catalog-load NO la modifica deliberadamente: el CSV describe la fuente, no '
    'decide si la queremos ahora.';

UPDATE ops.comando
   SET descripcion = 'Upsert de las fuentes del CSV en raw.raw_sources. No toca ingestion_status.'
 WHERE clave = 'catalog-load';
