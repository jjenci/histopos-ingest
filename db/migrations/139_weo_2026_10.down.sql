-- Revierte la 139: abril vuelve a ser la edicion vigente de `imf_weo`.
--
-- La fila de `raw.raw_sources` y su evidencia de licencia se quedan: la fuente la
-- sostiene el CSV (`catalog-load` la volveria a crear), las dos tablas se apuntan
-- entre si (`licencia_evidencia_id` <-> `source_id`) y las series y observaciones de
-- octubre que ya se hubieran ingerido cuelgan de ella. Sin `dataset_version`, esas
-- observaciones no las elige `resolverFuente` (web): el mapa vuelve a abril.
DELETE FROM indicadores.dataset_version WHERE source_id = 'imf_weo_2026_10';

UPDATE indicadores.dataset_version
   SET estado = 'vigente'
 WHERE dataset = 'imf_weo' AND source_id = 'imf_weo_2026_04' AND estado = 'historico';
