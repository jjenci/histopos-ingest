-- Magnitud de cada provincia en CADA elección al Congreso (158).
--
-- POR QUE. Las vistas leían `geo.provincia.escanos_congreso`, que es el reparto de hoy
-- (el de 2023): para 1996 daban Madrid 37 y Asturias 7, cuando fueron 34 y 9. La
-- magnitud la fija el Real Decreto de cada convocatoria (LOREG art. 162) y el MIR la
-- publica en el fichero 07 de cada proceso. La ingesta del Congreso
-- (`cli._run_ingest_congreso`, `load.upsert_escanos_circunscripcion`) la guarda en
-- `elections.escanos_circunscripcion`, una fila por provincia y elección con
-- `valid_from` = fecha de la elección y `valid_to` = la de la siguiente.
--
-- QUE HACE.
--   1. `v_resultado_circunscripcion` y `v_regla_circunscripcion` toman la magnitud de
--      `escanos_circunscripcion` vigente en la fecha de la elección; si no hay fila
--      (elección no recargada), la vigente de `geo.provincia`, como hasta ahora.
--   2. La regla del Congreso pasa a `magnitud_origen = 'fichero'`: la da la fuente por
--      elección, no la ley.
--
-- No toca datos de resultados. Hasta recargar las generales, `escanos_circunscripcion`
-- solo tiene la fila de 2004-03-14 de la 009 (con el reparto de hoy, el mismo que
-- `escanos_congreso`), así que las vistas dan exactamente lo mismo que antes.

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
       COALESCE(ec.escanos, p.escanos_congreso) AS escanos_circunscripcion,
       rp.partido_id, rp.sigla, rp.nombre AS partido, rp.color_hex,
       rp.votos, rp.escanos
  FROM elections.v_resultado_provincia rp
  JOIN elections.eleccion el
    ON el.id = rp.eleccion_id AND el.jurisdiccion_id = 'ES-CD'
  JOIN geo.provincia p ON p.id = rp.provincia_id
  JOIN geo.entidad e
    ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = p.id::text
  LEFT JOIN elections.escanos_circunscripcion ec
    ON ec.provincia_id = p.id AND ec.eleccion_tipo = 'generales'
   AND ec.valid_from <= el.fecha AND (ec.valid_to IS NULL OR el.fecha < ec.valid_to);

COMMENT ON VIEW elections.v_resultado_circunscripcion IS
    'Resultados por circunscripcion para cualquier eleccion: la tabla generica mas el Congreso '
    'espanol por vista (solo ES-CD: Senado, europeas y municipales van por la generica). La magnitud del '
    'Congreso es la de elections.escanos_circunscripcion en la fecha de la eleccion (la vigente si no la hay). '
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
       COALESCE(ec.escanos, p.escanos_congreso)::smallint,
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
  LEFT JOIN elections.escanos_circunscripcion ec
    ON ec.provincia_id = p.id AND ec.eleccion_tipo = 'generales'
   AND ec.valid_from <= e.fecha AND (ec.valid_to IS NULL OR e.fecha < ec.valid_to)
  LEFT JOIN elections.regla_reparto r
    ON r.jurisdiccion_id = e.jurisdiccion_id
   AND e.fecha >= r.vigente_desde
   AND (r.vigente_hasta IS NULL OR e.fecha < r.vigente_hasta)
 WHERE e.jurisdiccion_id = 'ES-CD';

COMMENT ON VIEW elections.v_regla_circunscripcion IS
    'Regla efectiva de cada circunscripcion de cada eleccion: metodo (el de la circunscripcion o el de '
    'la jurisdiccion), barrera y magnitud. El Congreso entra por sus provincias, con la magnitud de '
    'elections.escanos_circunscripcion en la fecha de la eleccion (la vigente, escanos_congreso, si no la hay).';

UPDATE elections.regla_reparto
   SET magnitud_origen = 'fichero'
 WHERE jurisdiccion_id = 'ES-CD' AND magnitud_origen = 'fija';
