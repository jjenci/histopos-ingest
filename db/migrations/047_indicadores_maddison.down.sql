-- Revierte el alta del Maddison Project Database 2023.
--
-- DESTRUCTIVO, igual que el `down` de la 044, la 045 y la 046: `fuente_serie.indicador`
-- tiene FK contra `indicador.codigo`, asi que retirar los dos codigos exige retirar antes
-- las series publicadas bajo ellos y sus observaciones.
--
-- Aqui el borrado es limpio de verdad: los dos codigos son exclusivos de esta fuente y esta
-- fuente no publica ningun codigo ajeno, asi que no hay nada compartido que preservar.
--
-- El raw lake NO se toca: volver a aplicar la 047 y reingerir reconstruye el estado sin
-- descargar de nuevo el fichero.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND (fs.source_id = 'ggdc_mpd_2023'
        OR fs.indicador IN ('pib_per_capita_ppa_2011', 'poblacion_historica'));

DELETE FROM indicadores.fuente_serie
 WHERE source_id = 'ggdc_mpd_2023'
    OR indicador IN ('pib_per_capita_ppa_2011', 'poblacion_historica');

-- La politica: fuera antes que el indicador y el dataset, que tienen FK.
DELETE FROM indicadores.preferencia_dato
 WHERE dataset = 'ggdc_mpd'
    OR indicador IN ('pib_per_capita_ppa_2011', 'poblacion_historica');

-- Alta en el Gestor: edicion primero, dataset despues (FK).
DELETE FROM indicadores.dataset_version WHERE dataset = 'ggdc_mpd';
DELETE FROM indicadores.dataset         WHERE codigo  = 'ggdc_mpd';

DELETE FROM indicadores.indicador
 WHERE codigo IN ('pib_per_capita_ppa_2011', 'poblacion_historica');

-- `raw.raw_sources` NO se limpia, igual que en la 044 y la 046: la semilla de la fuente es
-- un gancho para la FK, pero la fila la mantiene `catalog-load` desde el CSV. Borrarla aqui
-- destruiria el registro de una fuente que el catalogo sigue declarando.
