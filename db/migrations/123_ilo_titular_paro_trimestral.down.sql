-- Revierte la 123: Eurostat vuelve a titular del paro trimestral y el total de la OIT
-- recupera `grupo_edad=15_mas` (el catálogo hay que devolverlo a mano).
DELETE FROM indicadores.preferencia_dato
 WHERE indicador = 'tasa_paro_oit' AND nivel = 'pais'
   AND dimensiones = '{"frecuencia": "trimestral"}'::jsonb;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota) VALUES
    ('tasa_paro_oit', 'pais', 1::smallint, 'eurostat_dissemination', '{"frecuencia": "trimestral"}'::jsonb,
     'El paro trimestral por defecto es el de Eurostat (15-74 años). La OIT (15+ y jóvenes) lleva grupo_edad y se sirve sola en sus expresiones.');

UPDATE indicadores.fuente_serie
   SET dimensiones = dimensiones || '{"grupo_edad": "15_mas"}'::jsonb
 WHERE source_id = 'ilo_ilostat'
   AND indicador = 'tasa_paro_oit'
   AND serie_externa LIKE '%age=YGE15%';
