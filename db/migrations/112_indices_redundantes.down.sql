-- Vuelven los indices que la 112 quito (mismos nombres que generaba Postgres).
CREATE INDEX IF NOT EXISTS resultado_mesa_eleccion_id_mesa_id_idx
    ON elections.resultado_mesa (eleccion_id, mesa_id);
CREATE INDEX IF NOT EXISTS censo_mesa_eleccion_id_mesa_id_idx
    ON elections.censo_mesa (eleccion_id, mesa_id);
CREATE INDEX IF NOT EXISTS resultado_municipio_eleccion_id_municipio_id_idx
    ON elections.resultado_municipio (eleccion_id, municipio_id);
