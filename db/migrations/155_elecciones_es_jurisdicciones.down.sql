-- Deshace la 155. DESTRUCTIVO para las elecciones de ES-SE, ES-EP y ES-MU: se borran
-- (con sus candidaturas, circunscripciones y resultados, por ON DELETE CASCADE, tambien
-- en resultado_provincia/municipio/mesa y censo), se tiran sus particiones dedicadas y
-- se borran los partidos propios de ES-MU (las listas locales). El Congreso no se toca.

DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT id FROM elections.eleccion
              WHERE jurisdiccion_id IN ('ES-SE', 'ES-EP', 'ES-MU') LOOP
        DELETE FROM elections.eleccion WHERE id = r.id;
        EXECUTE format('DROP TABLE IF EXISTS elections.%I',
                       'resultado_' || replace(replace(r.id, '-', '_'), '.', '_'));
        EXECUTE format('DROP TABLE IF EXISTS elections.%I',
                       'resultado_municipio_' || replace(replace(r.id, '-', '_'), '.', '_'));
    END LOOP;
END $$;

DELETE FROM elections.partido WHERE jurisdiccion_id = 'ES-MU';
UPDATE elections.jurisdiccion_fuente SET jurisdiccion_id = NULL
 WHERE jurisdiccion_id IN ('ES-SE', 'ES-EP', 'ES-MU');
DELETE FROM elections.jurisdiccion WHERE id IN ('ES-SE', 'ES-EP', 'ES-MU');

ALTER TABLE elections.jurisdiccion
    DROP CONSTRAINT jurisdiccion_sistema_check,
    ADD CONSTRAINT jurisdiccion_sistema_check
        CHECK (sistema IN ('lista_pr', 'fptp', 'irv', 'stv', 'mmp', 'dos_vueltas', 'mixto'));

COMMENT ON COLUMN elections.jurisdiccion.sistema IS
    'lista_pr | fptp | irv | stv | mmp | dos_vueltas | mixto. Orienta a la app sobre que tiers y vueltas esperar.';

CREATE OR REPLACE VIEW elections.v_resultado_circunscripcion AS
SELECT v.eleccion_id,
       v.entidad_id,
       v.vuelta,
       v.tier,
       ci.esquema,
       cod.codigo,
       e.nombre,
       ci.escanos        AS escanos_circunscripcion,
       v.partido_id, v.sigla, v.nombre AS partido, v.color_hex,
       v.votos, v.escanos
  FROM elections.v_resultado v
  JOIN elections.circunscripcion ci
    ON ci.eleccion_id = v.eleccion_id AND ci.entidad_id = v.entidad_id AND ci.tier = v.tier
  JOIN geo.entidad e ON e.id = v.entidad_id
  LEFT JOIN LATERAL (
        SELECT c.codigo
          FROM geo.entidad_codigo c
         WHERE c.entidad_id = v.entidad_id AND c.esquema = ci.esquema
         ORDER BY c.primario DESC, upper_inf(c.vigencia) DESC
         LIMIT 1
       ) cod ON true
UNION ALL
SELECT rp.eleccion_id,
       e.id              AS entidad_id,
       1                 AS vuelta,
       1                 AS tier,
       'ine_provincia'   AS esquema,
       p.codigo_ine      AS codigo,
       p.nombre,
       p.escanos_congreso AS escanos_circunscripcion,
       rp.partido_id, rp.sigla, rp.nombre AS partido, rp.color_hex,
       rp.votos, rp.escanos
  FROM elections.v_resultado_provincia rp
  JOIN geo.provincia p ON p.id = rp.provincia_id
  JOIN geo.entidad e
    ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = p.id::text;

COMMENT ON VIEW elections.v_resultado_circunscripcion IS
    'Resultados por circunscripcion para cualquier eleccion: la tabla generica mas Espana por vista. '
    'codigo = el codigo de la entidad en el esquema con que se cargo (circunscripcion.esquema).';
