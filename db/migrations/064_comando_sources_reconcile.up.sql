-- Renumerada de 062 a 064 al mergear: `main` ya tenia un 062
-- (`062_indicadores_bde_uex`) y golang-migrate aborta con dos
-- ficheros del mismo numero. El 063 lo ocupa `063_hist_cobertura_anual`.
-- El INSERT lleva ON CONFLICT porque la semilla ya esta en la BD de dev:
-- se aplico alli cuando el fichero aun se llamaba 062.
--
-- Semilla de datos, sin DDL: da de alta `sources-reconcile` en `ops.comando`
-- para que el worker pueda registrar su bitácora (`ops.job.comando` tiene FK
-- contra esta tabla — 037_ops_cola.up.sql) y la UI pueda ofrecer el botón.
--
-- El comando en sí (`catalog.reconciliar_estado_fuentes`, invocado también de
-- forma no fatal al final de `run_ingest`) promueve a `active` toda fuente
-- `candidate` con al menos una serie publicada en `indicadores.fuente_serie`.
-- Solo promueve: nunca degrada `active`/`paused`/`retired` ni toca
-- `descartada`, cuyo dueño sigue siendo el CSV (regla de la 039).

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('sources-reconcile', 'Reconciliar estado de fuentes',
     'Promueve a active toda fuente candidate con al menos una serie publicada. '
     'Nunca degrada ni toca descartada.',
     'catalogo', '[]', true, 120, false, 22)
ON CONFLICT (clave) DO NOTHING;
