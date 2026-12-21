-- Senado, Parlamento Europeo y municipales de Espana como jurisdicciones (155).
--
-- POR QUE. Hasta ahora Espana solo tenia el Congreso (`ES-CD`, 117). Las demas
-- elecciones que publica el Ministerio del Interior (infoelectoral) tienen
-- circunscripciones que no son provincias (las 10 islas del Senado, Espana entera
-- en las europeas, cada municipio en las municipales) y reglas de reparto propias.
-- Se modelan como el resto de paises: una jurisdiccion por camara, circunscripcion y
-- resultado genericos (117). El desglose territorial de votos sigue en las tablas
-- espanolas de siempre (resultado_provincia/municipio, censo_participacion) por
-- `eleccion_id`, como el Congreso.
--
-- QUE HACE.
--   1. `jurisdiccion.sistema` admite 'voto_limitado' (Senado: cada elector vota a
--      menos candidatos de los que se eligen y salen los mas votados).
--   2. Siembra ES-SE, ES-EP y ES-MU colgadas de la misma entidad que ES-CD (Espana).
--      Sin RAISE: en una BD sin ES-CD o sin su entidad (vacia, o una copia de solo
--      catalogo) no inserta nada y la migracion pasa.
--   3. Rehace `v_resultado_circunscripcion`: la rama Espana lee `v_resultado_provincia`
--      solo para las elecciones de ES-CD. Si no, una eleccion del Senado escrita en
--      resultado_provincia saldria otra vez por esa rama, con la magnitud del Congreso
--      (`escanos_congreso`). Para el Congreso no cambia nada: mismas filas y escanos.
--
-- El `down` es destructivo para las elecciones de estas tres jurisdicciones (ver .down.sql).

ALTER TABLE elections.jurisdiccion
    DROP CONSTRAINT jurisdiccion_sistema_check,
    ADD CONSTRAINT jurisdiccion_sistema_check
        CHECK (sistema IN ('lista_pr', 'fptp', 'irv', 'stv', 'mmp', 'dos_vueltas', 'mixto',
                           'voto_limitado'));

COMMENT ON COLUMN elections.jurisdiccion.sistema IS
    'lista_pr | fptp | irv | stv | mmp | dos_vueltas | mixto | voto_limitado. Orienta a la app sobre '
    'que tiers y vueltas esperar. El metodo de reparto concreto esta en elections.regla_reparto (156).';

INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema, nombre_camara)
SELECT v.id, j.entidad_id, v.camara, v.sistema, v.nombre
  FROM elections.jurisdiccion j
  JOIN geo.entidad g ON g.id = j.entidad_id,
       (VALUES ('ES-SE', 'senado',     'voto_limitado', 'Senado (eleccion directa)'),
               ('ES-EP', 'parlamento', 'lista_pr',      'Parlamento Europeo (circunscripcion Espana)'),
               ('ES-MU', 'municipal',  'lista_pr',      'Ayuntamientos')
       ) AS v(id, camara, sistema, nombre)
 WHERE j.id = 'ES-CD'
ON CONFLICT (id) DO NOTHING;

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
  JOIN elections.eleccion el
    ON el.id = rp.eleccion_id AND el.jurisdiccion_id = 'ES-CD'
  JOIN geo.provincia p ON p.id = rp.provincia_id
  JOIN geo.entidad e
    ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = p.id::text;

COMMENT ON VIEW elections.v_resultado_circunscripcion IS
    'Resultados por circunscripcion para cualquier eleccion: la tabla generica mas el Congreso '
    'espanol por vista (solo ES-CD: Senado, europeas y municipales van por la generica). '
    'codigo = el codigo de la entidad en el esquema con que se cargo (circunscripcion.esquema).';
