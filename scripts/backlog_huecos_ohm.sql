-- Backlog de huecos de las fronteras historicas de OHM (154), de mayor a menor puntuacion.
-- Uso: docker exec -i datamaps-db psql -U datamaps -d datamaps -q < scripts/backlog_huecos_ohm.sql > backlog.csv
-- Columnas y formula: COMMENT ON FUNCTION hist.huecos_ohm() y docs/ingesta-ohm.md («Backlog»).
-- Lo que ya cubre una linde editorial no sale. Solo lectura.

\copy (SELECT tipo, accion, round(puntos, 2) AS puntos, nombre, ref, relation_id, lower(vigencia) AS desde, upper(vigencia) AS hasta, anios, km2, km2_fuente, zoom_min, vecinas, round(impacto, 2) AS impacto, facilidad, motivo, fixme, cubierta_por, polity_id, territory_id FROM hist.huecos_ohm() ORDER BY puntos DESC, tipo, nombre) TO STDOUT WITH (FORMAT csv, HEADER)
