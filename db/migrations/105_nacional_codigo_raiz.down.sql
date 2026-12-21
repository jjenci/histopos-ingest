-- Vuelta a «nacional = codigo NULL» (deshace la 105).

DROP TRIGGER IF EXISTS trg_observacion_codigo_legado ON indicadores.observacion;
DROP FUNCTION IF EXISTS indicadores.observacion_codigo_legado();

ALTER TABLE indicadores.observacion ALTER COLUMN codigo_ine DROP NOT NULL;

UPDATE indicadores.observacion SET codigo_ine = NULL WHERE nivel = 'nacional';

ALTER TABLE indicadores.observacion
    ADD CONSTRAINT observacion_check CHECK (nivel = 'nacional' OR codigo_ine IS NOT NULL);

UPDATE indicadores.nivel_esquema ne
   SET esquema = NULL,
       entidad_fija_id = e.id,
       nota = 'codigo NULL: siempre significo la raiz de geo.*'
  FROM geo.nacion n JOIN geo.entidad e ON e.entity_id = n.entity_id
 WHERE ne.nivel = 'nacional' AND n.deleted_at IS NULL;

COMMENT ON COLUMN indicadores.observacion.codigo_ine IS
    'Código del territorio: NULL=nacional; INE 2/2/5 díg para ccaa/provincia/municipio; '
    'ISO 3166-1 alpha-3 para nivel pais (join a world.country.iso_a3); WLD para nivel mundo.';

DROP FUNCTION IF EXISTS indicadores.codigo_raiz();
