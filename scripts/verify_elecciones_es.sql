-- Comprobaciones de las elecciones españolas que no son el Congreso (155-157).
-- Solo lectura. Uso:
--   docker exec -i datamaps-db psql -U datamaps -d datamaps < scripts/verify_elecciones_es.sql
-- Cada consulta devuelve una columna `ok`; todas deberían salir `t`.

\echo '1. Congreso intacto: generales-2023-07-23 = 549 filas y 350 escaños en v_resultado_circunscripcion'
SELECT count(*) AS filas, sum(escanos) AS escanos,
       count(*) = 549 AND sum(escanos) = 350 AS ok
  FROM elections.v_resultado_circunscripcion
 WHERE eleccion_id = 'generales-2023-07-23';

\echo '2. La rama España de la vista solo trae ES-CD (ninguna fila de ES-SE/EP/MU con esquema ine_provincia)'
SELECT count(*) AS filas_intrusas, count(*) = 0 AS ok
  FROM elections.v_resultado_circunscripcion v
  JOIN elections.eleccion e ON e.id = v.eleccion_id
 WHERE e.jurisdiccion_id IN ('ES-SE', 'ES-EP', 'ES-MU') AND v.esquema = 'ine_provincia'
   AND NOT EXISTS (SELECT 1 FROM elections.circunscripcion ci
                    WHERE ci.eleccion_id = v.eleccion_id AND ci.entidad_id = v.entidad_id);

\echo '3. Senado: 59 circunscripciones (10 islas) y 208 escaños, iguales a la suma de magnitudes'
SELECT e.id, e.deleted_at IS NULL AS publicada,
       (SELECT count(*) FROM elections.circunscripcion ci WHERE ci.eleccion_id = e.id) AS circs,
       (SELECT sum(ci.escanos) FROM elections.circunscripcion ci WHERE ci.eleccion_id = e.id) AS magnitud,
       (SELECT sum(r.escanos) FROM elections.resultado r WHERE r.eleccion_id = e.id) AS escanos,
       (SELECT count(*) FROM elections.circunscripcion ci WHERE ci.eleccion_id = e.id) = 59
       AND (SELECT sum(r.escanos) FROM elections.resultado r WHERE r.eleccion_id = e.id) = 208
       AND (SELECT sum(ci.escanos) FROM elections.circunscripcion ci WHERE ci.eleccion_id = e.id) = 208
       AS ok
  FROM elections.eleccion e
 WHERE e.jurisdiccion_id = 'ES-SE'
 ORDER BY e.fecha;

\echo '4. Senado y europeas: en cada circunscripción los escaños suman la magnitud'
SELECT count(*) AS circs, count(*) FILTER (WHERE COALESCE(x.s, 0) <> ci.escanos) AS descuadradas,
       count(*) FILTER (WHERE COALESCE(x.s, 0) <> ci.escanos) = 0 AS ok
  FROM elections.circunscripcion ci
  JOIN elections.eleccion e ON e.id = ci.eleccion_id AND e.jurisdiccion_id IN ('ES-SE', 'ES-EP')
  LEFT JOIN LATERAL (SELECT sum(r.escanos) AS s FROM elections.resultado r
                      WHERE r.eleccion_id = ci.eleccion_id AND r.entidad_id = ci.entidad_id) x ON true;

\echo '5. Municipales: concejales elegidos <= magnitud en cada municipio (las vacantes se cuentan)'
SELECT ci.eleccion_id,
       count(*) FILTER (WHERE COALESCE(x.s, 0) > ci.escanos) AS por_encima,
       count(*) FILTER (WHERE COALESCE(x.s, 0) < ci.escanos) AS con_vacantes,
       count(*) FILTER (WHERE COALESCE(x.s, 0) > ci.escanos) = 0 AS ok
  FROM elections.circunscripcion ci
  JOIN elections.eleccion e ON e.id = ci.eleccion_id AND e.jurisdiccion_id = 'ES-MU'
  LEFT JOIN LATERAL (SELECT sum(r.escanos) AS s FROM elections.resultado r
                      WHERE r.eleccion_id = ci.eleccion_id AND r.entidad_id = ci.entidad_id) x ON true
 GROUP BY ci.eleccion_id;

\echo '6. Municipales: la genérica por municipio cuadra con resultado_municipio (se escriben dos veces)'
WITH g AS (
    SELECT r.eleccion_id, en.codigo_legacy::int AS municipio_id, r.candidatura_id, r.votos
      FROM elections.resultado r
      JOIN elections.eleccion e ON e.id = r.eleccion_id AND e.jurisdiccion_id = 'ES-MU'
      JOIN geo.entidad en ON en.id = r.entidad_id AND en.origen_modelo = 'geo.municipio'
), m AS (
    SELECT rm.eleccion_id, rm.municipio_id, rm.candidatura_id, rm.votos
      FROM elections.resultado_municipio rm
      JOIN elections.eleccion e ON e.id = rm.eleccion_id AND e.jurisdiccion_id = 'ES-MU'
)
SELECT count(*) AS filas, count(*) FILTER (WHERE g.votos IS DISTINCT FROM m.votos) AS descuadres,
       count(*) FILTER (WHERE g.votos IS DISTINCT FROM m.votos) = 0 AS ok
  FROM g FULL JOIN m
    ON m.eleccion_id = g.eleccion_id AND m.municipio_id = g.municipio_id
   AND m.candidatura_id = g.candidatura_id;

\echo '7. Toda circunscripción de ES-SE/EP/MU tiene regla efectiva (v_regla_circunscripcion)'
SELECT count(*) AS circs, count(*) FILTER (WHERE v.metodo IS NULL) AS sin_metodo,
       count(*) FILTER (WHERE v.metodo IS NULL) = 0 AS ok
  FROM elections.v_regla_circunscripcion v
 WHERE v.jurisdiccion_id IN ('ES-SE', 'ES-EP', 'ES-MU');

\echo '8. Islas del Senado con frontera (unión de sus municipios)'
SELECT count(DISTINCT c.codigo) AS islas,
       count(DISTINCT f.entidad_id) AS con_frontera,
       count(DISTINCT c.codigo) = count(DISTINCT f.entidad_id) AS ok
  FROM geo.entidad_codigo c
  JOIN geo.entidad en ON en.id = c.entidad_id AND en.origen_modelo = 'elections.circunscripcion'
  LEFT JOIN geo.entidad_frontera f ON f.entidad_id = c.entidad_id
 WHERE c.esquema = 'es_senado_circ';

\echo '9. Publicación: elecciones de ES-SE/EP/MU y su estado (borrador = deleted_at no nulo)'
SELECT e.jurisdiccion_id, e.id, e.deleted_at IS NULL AS publicada, s.licencia_clasificacion,
       s.licencia_evidencia_id, le.metadata ->> 'verificado' AS evidencia_verificada
  FROM elections.eleccion e
  JOIN raw.raw_sources s ON s.source_id = e.source_id
  LEFT JOIN raw.raw_license_evidence le ON le.id = s.licencia_evidencia_id
 WHERE e.jurisdiccion_id IN ('ES-SE', 'ES-EP', 'ES-MU')
 ORDER BY e.fecha, e.jurisdiccion_id;
