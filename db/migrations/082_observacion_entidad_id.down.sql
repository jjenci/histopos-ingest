-- Revierte la 082: quita entidad_id de observacion (y de la vista), el trigger,
-- la matview de series por entidad, la tabla de equivalencias y las entidades
-- que solo existian en las observaciones. `refrescar_catalogo()` vuelve a la
-- forma de la 050.

CREATE OR REPLACE FUNCTION indicadores.refrescar_catalogo(concurrente boolean DEFAULT true)
 RETURNS indicadores.catalogo_refresco
 LANGUAGE plpgsql
AS $function$
DECLARE
    t0   timestamptz := clock_timestamp();
    modo text := CASE WHEN concurrente THEN 'CONCURRENTLY' ELSE '' END;
    fila indicadores.catalogo_refresco;
BEGIN
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_variante', modo);
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_serie_nivel', modo);
    ANALYZE indicadores.catalogo_variante;
    ANALYZE indicadores.catalogo_serie_nivel;
    INSERT INTO indicadores.catalogo_refresco (id, refrescado_en, ms, n_variantes, n_serie_nivel)
    VALUES (
        true,
        now(),
        (EXTRACT(EPOCH FROM clock_timestamp() - t0) * 1000)::int,
        (SELECT count(*) FROM indicadores.catalogo_variante),
        (SELECT count(*) FROM indicadores.catalogo_serie_nivel)
    )
    ON CONFLICT (id) DO UPDATE
       SET refrescado_en = EXCLUDED.refrescado_en,
           ms            = EXCLUDED.ms,
           n_variantes   = EXCLUDED.n_variantes,
           n_serie_nivel = EXCLUDED.n_serie_nivel
    RETURNING * INTO fila;
    RETURN fila;
END;
$function$;

DROP MATERIALIZED VIEW IF EXISTS indicadores.catalogo_entidad_serie;
DROP TRIGGER IF EXISTS trg_observacion_entidad ON indicadores.observacion;
DROP FUNCTION IF EXISTS indicadores.observacion_resolver_entidad();

-- La vista no admite quitar columnas con CREATE OR REPLACE: se recrea con la forma de la 078.
DROP VIEW indicadores.v_observacion;
ALTER TABLE indicadores.observacion DROP COLUMN IF EXISTS entidad_id;
CREATE VIEW indicadores.v_observacion AS
 SELECT o.id,
    fs.indicador,
    o.nivel,
    o.codigo_ine,
    o.periodo,
    o.anyo,
    o.fecha,
    o.valor,
    fs.unidad,
    o.tipo_dato,
    fs.id AS serie_id,
    fs.serie_externa,
    fs.nombre AS serie_nombre,
    fs.metadata AS serie_metadata,
    fs.source_id,
    fs.licencia,
    fs.atribucion,
    fs.atribucion_requerida,
    o.snapshot_id,
    fs.url AS serie_url,
    rs.name AS fuente_nombre,
    rs.provider AS proveedor,
    rs.official_url AS fuente_url,
    rs.ingestion_status AS fuente_estado,
    sn.fetched_at AS capturado_en,
    dv.dataset,
    d.nombre AS dataset_nombre,
    dv.id AS dataset_version_id,
    dv.vintage,
    dv.estado AS vintage_estado,
    dv.vigente_desde AS vintage_desde,
    fs.calculo AS serie_calculo,
    fs.derivacion AS serie_derivacion,
    o.valor_sd,
    o.valor_ic_bajo,
    o.valor_ic_alto,
    COALESCE(fs.redistribuible, rs.redistribuible) AS redistribuible_efectivo,
    COALESCE(fs.derivable, rs.derivable) AS derivable_efectivo,
    COALESCE(fs.comercial, rs.comercial) AS comercial_efectivo,
    COALESCE(fs.copyleft, rs.copyleft) AS copyleft_efectivo,
    rs.licencia_clasificacion
   FROM indicadores.observacion o
     JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     LEFT JOIN raw.raw_sources rs ON rs.source_id = fs.source_id
     LEFT JOIN raw.raw_snapshots sn ON sn.id = o.snapshot_id
     LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
     LEFT JOIN indicadores.dataset d ON d.codigo = dv.dataset;

DROP FUNCTION IF EXISTS indicadores.resolver_entidad(text, text, date);
DROP TABLE IF EXISTS indicadores.nivel_esquema;

DELETE FROM geo.entidad WHERE origen_modelo = 'indicadores.observacion';
DELETE FROM public.entities x
 WHERE x.entity_type IN ('territorio')
   AND NOT EXISTS (SELECT 1 FROM geo.entidad e WHERE e.entity_id = x.id)
   AND NOT EXISTS (SELECT 1 FROM public.relationships r WHERE r.from_entity_id = x.id OR r.to_entity_id = x.id);
