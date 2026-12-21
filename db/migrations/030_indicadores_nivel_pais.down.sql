-- Revierte el nivel 'pais'. Requiere que no queden filas nivel='pais' (borrar antes
-- las observaciones/series del FMI si las hubiera), o el ADD CONSTRAINT fallará.
ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_nivel_check;
ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_nivel_check
    CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio'));

ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT fuente_serie_nivel_check;
ALTER TABLE indicadores.fuente_serie ADD CONSTRAINT fuente_serie_nivel_check
    CHECK (nivel IN ('nacional', 'ccaa', 'provincia', 'municipio', 'desconocido'));

COMMENT ON COLUMN indicadores.observacion.codigo_ine IS
    'Código INE del territorio: NULL=nacional, 2 díg=CCAA/provincia, 5 díg=municipio.';
