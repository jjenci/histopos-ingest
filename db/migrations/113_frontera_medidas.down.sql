DROP TRIGGER IF EXISTS trg_entidad_frontera_medidas ON geo.entidad_frontera;
DROP FUNCTION IF EXISTS geo.entidad_frontera_medidas();
ALTER TABLE geo.entidad_frontera
    DROP COLUMN IF EXISTS area_km2,
    DROP COLUMN IF EXISTS n_puntos;
