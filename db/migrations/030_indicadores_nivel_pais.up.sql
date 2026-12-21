-- Habilita el nivel territorial 'pais' (país soberano) en el modelo de indicadores,
-- para datos supranacionales como el World Economic Outlook del FMI. Hasta ahora el
-- CHECK de `nivel` solo admitía niveles españoles (nacional/ccaa/provincia/municipio).
--
-- A nivel 'pais', la columna codigo_ine almacena el código ISO 3166-1 alpha-3
-- (p.ej. 'ESP'), que hace de join lógico con world.country.iso_a3 (donde vive la
-- frontera del país). No hay geometría en el esquema `indicadores`: la ubicación
-- con su frontera es world.country / world.country_boundary.

ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT fuente_serie_nivel_check;
ALTER TABLE indicadores.fuente_serie ADD CONSTRAINT fuente_serie_nivel_check
    CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'desconocido'));

ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_nivel_check;
ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_nivel_check
    CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio', 'pais'));

COMMENT ON COLUMN indicadores.observacion.codigo_ine IS
    'Código del territorio: NULL=nacional; INE 2/2/5 díg para ccaa/provincia/municipio; '
    'ISO 3166-1 alpha-3 para nivel pais (join a world.country.iso_a3).';
