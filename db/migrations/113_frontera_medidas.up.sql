-- Medidas precalculadas de cada forma de `geo.entidad_frontera` (113).
--
-- POR QUE. La faceta "geometrias" del explorador de agentes ensenya, por fila, el
-- numero de puntos y la superficie de la forma, y los calculaba en vivo:
--
--     ST_NPoints(fr.geom)
--     ST_Area(COALESCE(fr.geom_simple, fr.geom)::geography) / 1e6
--
-- Las dos funciones obligan a des-TOASTar la geometria entera (1,8 GB de TOAST en
-- la tabla; hay una forma de 572.801 puntos) para devolver dos numeros que solo
-- cambian cuando cambia la geometria. Se guardan con la fila y la app los lee.
--
-- QUE HACE.
--   1. `n_puntos integer`        = ST_NPoints(geom)  (siempre `geom`, la forma
--                                  completa, no la simplificada).
--   2. `area_km2 double precision` = ST_Area(COALESCE(geom_simple, geom)::geography) / 1e6,
--                                  SIN redondear: la app sigue aplicando
--                                  `round(area_km2::numeric, 1)::float` y sale
--                                  exactamente lo mismo que antes. 0 en los puntos.
--   3. Un trigger BEFORE INSERT OR UPDATE OF geom, geom_simple las mantiene: toda
--      escritura (la 081, `load.py`, lo que venga) pasa por el, sin tocar a nadie.
--      Un UPDATE que no nombra `geom` ni `geom_simple` no lo dispara (y no le hace
--      falta: las medidas no cambian).
--   4. Rellena lo que ya hay. El UPDATE no nombra las geometrias, asi que el TOAST
--      no se reescribe: solo la parte en linea de cada fila.

ALTER TABLE geo.entidad_frontera
    ADD COLUMN n_puntos integer,
    ADD COLUMN area_km2 double precision;

COMMENT ON COLUMN geo.entidad_frontera.n_puntos IS
    'ST_NPoints(geom). Lo mantiene el trigger trg_entidad_frontera_medidas.';
COMMENT ON COLUMN geo.entidad_frontera.area_km2 IS
    'ST_Area(COALESCE(geom_simple, geom)::geography) / 1e6, sin redondear (0 en puntos). Lo mantiene el trigger trg_entidad_frontera_medidas.';

CREATE OR REPLACE FUNCTION geo.entidad_frontera_medidas()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.n_puntos := ST_NPoints(NEW.geom);
    NEW.area_km2 := ST_Area(COALESCE(NEW.geom_simple, NEW.geom)::geography) / 1e6;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_entidad_frontera_medidas
    BEFORE INSERT OR UPDATE OF geom, geom_simple ON geo.entidad_frontera
    FOR EACH ROW EXECUTE FUNCTION geo.entidad_frontera_medidas();

UPDATE geo.entidad_frontera
   SET n_puntos = ST_NPoints(geom),
       area_km2 = ST_Area(COALESCE(geom_simple, geom)::geography) / 1e6;

ANALYZE geo.entidad_frontera;
