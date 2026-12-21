-- Índices espaciales y de búsqueda

-- GIST sobre geometrías para queries espaciales (ST_Intersects, etc.)
CREATE INDEX IF NOT EXISTS ix_ca_geom         ON geo.comunidad_autonoma USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_provincia_geom  ON geo.provincia          USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_municipio_geom  ON geo.municipio          USING GIST (geom);

-- Búsquedas frecuentes por nombre (no únicas, hay homónimos)
CREATE INDEX IF NOT EXISTS ix_provincia_nombre ON geo.provincia          (lower(nombre));
CREATE INDEX IF NOT EXISTS ix_municipio_nombre ON geo.municipio          (lower(nombre));

-- Joins frecuentes
CREATE INDEX IF NOT EXISTS ix_provincia_ca         ON geo.provincia          (ca_id);
CREATE INDEX IF NOT EXISTS ix_municipio_provincia  ON geo.municipio          (provincia_id);

-- Resultados: filtrar por elección + partido es común
CREATE INDEX IF NOT EXISTS ix_resprov_candidatura
    ON elections.resultado_provincia (eleccion_id, candidatura_id);
CREATE INDEX IF NOT EXISTS ix_resmuni_candidatura
    ON elections.resultado_municipio (eleccion_id, candidatura_id);
CREATE INDEX IF NOT EXISTS ix_resmuni_municipio
    ON elections.resultado_municipio (eleccion_id, municipio_id);

-- Candidatura: lookup por partido + elección
CREATE INDEX IF NOT EXISTS ix_candidatura_partido ON elections.candidatura (eleccion_id, partido_id);
