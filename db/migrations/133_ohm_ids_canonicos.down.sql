-- Revierte la 133 (era la 111 de feat/ohm-ids-canonicos): vuelven las grafias `OHM/Q123`, `OHM/ohm:4567` y `ohm:relation/4567`,
-- `resolver_entidad` recupera el cuerpo de la 082 y desaparece
-- `geo.entidad_por_referencia`.
--
-- Los codigos que la 111 haya rellenado en hist.entity_code / geo.entidad_codigo NO se
-- borran: son correctos, son indistinguibles de los que escribe load_ohm_codes.py y en
-- dev fueron cero. Tambien aqui el UPDATE de src_ref recalcula `geom_simple` (~48 s).
--
-- OJO: un cargador posterior a la 111 que se ejecute despues de esta vuelta escribira de
-- nuevo la grafia canonica en lo que toque (casa las dos, escribe la nueva).

CREATE OR REPLACE FUNCTION indicadores.resolver_entidad(
    p_nivel text, p_codigo text, p_fecha date DEFAULT NULL
) RETURNS bigint
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(ne.entidad_fija_id,
                    CASE WHEN p_codigo IS NULL THEN NULL
                         ELSE geo.entidad_por_codigo(ne.esquema, p_codigo, p_fecha) END)
      FROM indicadores.nivel_esquema ne
     WHERE ne.nivel = p_nivel
$$;

DROP FUNCTION IF EXISTS geo.entidad_por_referencia(text, date);

UPDATE hist.polity    SET note = 'OHM/'     || substr(note, 10) WHERE note ~ '^wikidata:Q[0-9]+$';
UPDATE hist.polity    SET note = 'OHM/ohm:' || substr(note, 14) WHERE note ~ '^ohm_relation:[0-9]+$';
UPDATE hist.territory SET note = 'OHM/'     || substr(note, 10) WHERE note ~ '^wikidata:Q[0-9]+$';
UPDATE hist.territory SET note = 'OHM/ohm:' || substr(note, 14) WHERE note ~ '^ohm_relation:[0-9]+$';
UPDATE hist.territory_shape
   SET src_ref = 'ohm:relation/' || substr(src_ref, 14)
 WHERE src_ref ~ '^ohm_relation:[0-9]+$';

COMMENT ON COLUMN hist.polity.note IS NULL;
COMMENT ON COLUMN hist.territory.note IS NULL;
COMMENT ON COLUMN hist.territory_shape.src_ref IS NULL;
COMMENT ON COLUMN hist.entity_code.scheme IS
'Sistema de codificacion. Abierto: wikidata | iso_3166_1_alpha3 | iso_3166_1_alpha2 | iso_3166_3 | ohm_relation | cow | gleditsch_ward.';

ANALYZE hist.polity;
ANALYZE hist.territory;
ANALYZE hist.territory_shape;
