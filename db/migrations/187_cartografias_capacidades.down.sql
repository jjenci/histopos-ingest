-- Deshace la 187. Las cartografías que el disparador haya dado de alta se quedan (sin sus columnas).

DROP MATERIALIZED VIEW IF EXISTS geo.eje_cartografia;
DROP FUNCTION IF EXISTS geo.rejilla_anios();
DROP VIEW IF EXISTS geo.v_cartografia;
DROP TRIGGER IF EXISTS tg_interpretacion_cartografia ON hist.interpretacion_fuente;
DROP FUNCTION IF EXISTS geo.tg_interpretacion_cartografia();

ALTER TABLE geo.cartografia DROP CONSTRAINT IF EXISTS cartografia_capacidades_check;
ALTER TABLE geo.cartografia
    DROP COLUMN IF EXISTS dominio,
    DROP COLUMN IF EXISTS dato,
    DROP COLUMN IF EXISTS anio_defecto,
    DROP COLUMN IF EXISTS modo_temporal,
    DROP COLUMN IF EXISTS interpretacion_id,
    DROP COLUMN IF EXISTS raw_source_id;
