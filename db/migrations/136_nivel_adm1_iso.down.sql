-- Revierte la 136. Falla si ya hay observaciones o series a nivel adm*: hay que borrarlas antes
-- (las fuentes de EE. UU. por estado, 137).

UPDATE world.admin_area a
   SET iso_3166_2 = NULL
  FROM world.country c
 WHERE c.id = a.country_id AND c.iso_a3 = 'USA'
   AND a.source_id = 'geoboundaries_cgaz' AND a.level = 1;

CREATE OR REPLACE FUNCTION indicadores.resolver_entidad(p_nivel text, p_codigo text, p_fecha date DEFAULT NULL::date)
 RETURNS bigint
 LANGUAGE sql
 STABLE
AS $function$
    SELECT COALESCE(
        CASE WHEN p_codigo ~ '^entidad:id:[0-9]{1,15}$'
             THEN geo.entidad_por_referencia(p_codigo, p_fecha) END,
        (SELECT COALESCE(ne.entidad_fija_id,
                         CASE WHEN p_codigo IS NULL THEN NULL
                              ELSE geo.entidad_por_codigo(ne.esquema, p_codigo, p_fecha) END)
           FROM indicadores.nivel_esquema ne
          WHERE ne.nivel = p_nivel))
$function$;

UPDATE indicadores.nivel_esquema
   SET nota = 'Division mundial de nivel 1: el codigo es el id de world.admin_area'
 WHERE nivel = 'adm1';
ALTER TABLE indicadores.nivel_esquema DROP COLUMN IF EXISTS esquema_alterno;

ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT fuente_serie_nivel_check;
ALTER TABLE indicadores.fuente_serie ADD CONSTRAINT fuente_serie_nivel_check
    CHECK (nivel = ANY (ARRAY['nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'mundo', 'desconocido']));

ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_nivel_check;
ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_nivel_check
    CHECK (nivel = ANY (ARRAY['nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'mundo']));
