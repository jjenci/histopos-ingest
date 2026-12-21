-- `pg_stat_statements`: que consultas se comen el tiempo y la memoria (115).
--
-- POR QUE. Para medir en vez de adivinar: tiempo total, filas, bloques leidos y
-- `temp_blks_written` (lo que se derrama a disco por falta de work_mem) de cada
-- consulta normalizada, de la app y de la ingesta.
--
-- OJO. Crear la extension funciona sin mas (necesita superusuario, que es el rol de
-- las migraciones), pero la vista `pg_stat_statements` da ERROR ("must be loaded
-- via shared_preload_libraries") hasta que el servidor arranca con
-- `shared_preload_libraries = 'pg_stat_statements'`. Eso es configuracion del
-- contenedor de Postgres (compose de la app), no de esta migracion; mientras no
-- este, la extension queda instalada e inerte.

CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
