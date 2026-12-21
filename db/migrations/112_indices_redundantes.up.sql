-- Indices redundantes fuera (112).
--
-- POR QUE. Cada uno de estos indices es un PREFIJO exacto (o un duplicado) de la
-- clave primaria de su tabla: cualquier consulta que los usa la sirve igual el
-- indice de la PK, que ya existe y que el planificador recorre por prefijo. Solo
-- ocupaban disco y cache y encarecian cada carga de resultados. Medido en la BD de
-- dev (suma de las particiones): ~120 MB.
--
--   · resultado_mesa (eleccion_id, mesa_id)            82 MB  prefijo de la PK
--                                                             (eleccion_id, mesa_id, candidatura_id)
--   · censo_mesa (eleccion_id, mesa_id)                27 MB  duplicado de censo_mesa_pkey
--   · resultado_municipio (eleccion_id, municipio_id)  11 MB  prefijo de la PK
--                                                             (eleccion_id, municipio_id, candidatura_id)
--
-- Las tablas estan particionadas: el indice se borra en el PADRE y Postgres se
-- lleva consigo el de cada particion (y las particiones nuevas ya no lo heredan).
-- Los nombres son los que Postgres genero para los `CREATE INDEX ON ...` sin nombre
-- de las migraciones 012, 027 y 028.
--
-- QUE SE QUEDA (revisado, con su porque):
--   · geo.ix_entidad_nombre_trgm: la consola de ingesta busca en `geo.entidad`
--     (meta.objeto 'entidad', campo_etiqueta 'nombre') con `nombre::text ILIKE
--     '%...%'`, que es justo lo que sirve un gin_trgm_ops sobre `nombre` crudo; el
--     de `geo.plegar(nombre)` no vale para eso.
--   · indicadores.ix_observacion_territorio (nivel, codigo_ine, periodo): la
--     procedencia de un dato al pinchar un territorio (v_observacion por
--     indicador + nivel + periodo + codigo_ine) va por el; sin el, el plan baja a
--     una sonda por cada serie del indicador (coste estimado 26 -> 5.792).
--   · indicadores.ix_observacion_entidad (entidad_id, serie_id, anyo): los valores
--     de una serie de un agente (explorador de agentes) y, sobre todo, la FK
--     observacion.entidad_id -> geo.entidad: sin el, borrar una entidad recorre
--     los millones de observaciones.

DROP INDEX IF EXISTS elections.resultado_mesa_eleccion_id_mesa_id_idx;
DROP INDEX IF EXISTS elections.censo_mesa_eleccion_id_mesa_id_idx;
DROP INDEX IF EXISTS elections.resultado_municipio_eleccion_id_municipio_id_idx;
