-- Deshace la 158: las vistas vuelven a la magnitud vigente de geo.provincia.
-- `escanos_circunscripcion` no se toca (sus filas las escribe la ingesta).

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

CREATE OR REPLACE VIEW elections.v_regla_circunscripcion AS
SELECT ci.eleccion_id,
       ci.entidad_id,
       ci.tier,
       ci.escanos,
       COALESCE(ci.metodo, r.metodo) AS metodo,
       CASE WHEN ci.metodo IS NULL OR ci.metodo = r.metodo THEN r.umbral_pct END AS umbral_pct,
       CASE WHEN ci.metodo IS NULL OR ci.metodo = r.metodo THEN r.umbral_ambito END AS umbral_ambito,
       r.umbral_base,
       r.magnitud_origen,
       ci.votos_por_elector,
       e.jurisdiccion_id
  FROM elections.circunscripcion ci
  JOIN elections.eleccion e ON e.id = ci.eleccion_id
  LEFT JOIN elections.regla_reparto r
    ON r.jurisdiccion_id = e.jurisdiccion_id
   AND e.fecha >= r.vigente_desde
   AND (r.vigente_hasta IS NULL OR e.fecha < r.vigente_hasta)
UNION ALL
SELECT e.id,
       en.id,
       1::smallint,
       p.escanos_congreso::smallint,
       r.metodo,
       r.umbral_pct,
       r.umbral_ambito,
       r.umbral_base,
       r.magnitud_origen,
       NULL::smallint,
       e.jurisdiccion_id
  FROM elections.eleccion e
  JOIN geo.provincia p ON p.deleted_at IS NULL
  JOIN geo.entidad en
    ON en.origen_modelo = 'geo.provincia' AND en.codigo_legacy = p.id::text
  LEFT JOIN elections.regla_reparto r
    ON r.jurisdiccion_id = e.jurisdiccion_id
   AND e.fecha >= r.vigente_desde
   AND (r.vigente_hasta IS NULL OR e.fecha < r.vigente_hasta)
 WHERE e.jurisdiccion_id = 'ES-CD';

COMMENT ON VIEW elections.v_regla_circunscripcion IS
    'Regla efectiva de cada circunscripcion de cada eleccion: metodo (el de la circunscripcion o el de '
    'la jurisdiccion), barrera y magnitud. El Congreso entra por sus provincias (escanos_congreso).';

UPDATE elections.regla_reparto
   SET magnitud_origen = 'fija'
 WHERE jurisdiccion_id = 'ES-CD' AND magnitud_origen = 'fichero';
