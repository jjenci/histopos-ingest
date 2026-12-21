-- Devuelve todas las fuentes a `candidate` y quita el índice.
--
-- Se revierte a ciegas (todas a candidate) y no solo las que activó el `up`,
-- porque después del up la UI ha podido activar o pausar otras: no hay forma de
-- saber cuáles vinieron de dónde. Es aceptable porque se pierde estado
-- operativo, no datos, y volver a aplicar la 041 recupera el punto de partida.

DROP INDEX IF EXISTS raw.ix_raw_sources_estado;

COMMENT ON COLUMN raw.raw_sources.ingestion_status IS NULL;

UPDATE raw.raw_sources
   SET ingestion_status = 'candidate', updated_at = now()
 WHERE ingestion_status <> 'candidate';
