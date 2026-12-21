-- Deshace la 170: world.refrescar_subregiones vuelve a la de la 148, se van el trigger, las
-- funciones, geo.frontera_resolucion y geo.resolucion, y las fronteras de subregión copiadas de
-- world.subregion_boundary (las únicas filas que la 170 añade a geo.entidad_frontera).

-- La de la 148, tal cual.
CREATE OR REPLACE FUNCTION world.refrescar_subregiones() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = world, public, pg_temp AS $$
BEGIN
    IF (SELECT ispopulated FROM pg_catalog.pg_matviews
         WHERE schemaname = 'world' AND matviewname = 'subregion_boundary') THEN
        REFRESH MATERIALIZED VIEW CONCURRENTLY world.subregion_boundary;
    ELSE
        REFRESH MATERIALIZED VIEW world.subregion_boundary;
    END IF;
END $$;

DROP TRIGGER IF EXISTS trg_frontera_resolucion_al_dia ON geo.entidad_frontera;
DROP TRIGGER IF EXISTS trg_frontera_resolucion_alta ON geo.entidad_frontera;
DROP TRIGGER IF EXISTS trg_frontera_resolucion_en_el_acto_upd ON geo.entidad_frontera;
DROP TRIGGER IF EXISTS trg_frontera_resolucion_en_el_acto_ins ON geo.entidad_frontera;
DROP FUNCTION IF EXISTS geo.frontera_resolucion_al_dia();
DROP FUNCTION IF EXISTS geo.frontera_resolucion_en_el_acto();
DROP FUNCTION IF EXISTS geo.frontera_resolucion_alta();
DROP FUNCTION IF EXISTS geo.frontera_resolucion_apuntar(bigint);
DROP FUNCTION IF EXISTS geo.puntos_resolucion(text, bigint[], geometry, date);
DROP FUNCTION IF EXISTS geo.geometria_resolucion(text, double precision, bigint[], geometry, date);
DROP FUNCTION IF EXISTS geo.resolucion_de(double precision);
DROP FUNCTION IF EXISTS geo.refrescar_resoluciones(text, bigint, bigint, boolean);
DROP FUNCTION IF EXISTS geo.lote_resoluciones(text, bigint, bigint, boolean);
DROP FUNCTION IF EXISTS geo.calcular_resoluciones(bigint[]);
DROP FUNCTION IF EXISTS geo.fuentes_resoluciones();
DROP FUNCTION IF EXISTS geo.sincronizar_subregion_boundary();
DROP FUNCTION IF EXISTS geo.geos_con_fallo(text);
DROP TABLE IF EXISTS geo.frontera_resolucion_cola;
DROP INDEX IF EXISTS geo.ix_frontera_fuente;
DROP TABLE IF EXISTS geo.frontera_resolucion;
DROP TABLE IF EXISTS geo.resolucion;

DELETE FROM geo.entidad_frontera WHERE origen_modelo = 'world.subregion_boundary';

COMMENT ON COLUMN geo.entidad_frontera.geom IS NULL;
