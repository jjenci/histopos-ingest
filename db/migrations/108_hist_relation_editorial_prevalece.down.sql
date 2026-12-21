-- Vuelve a la vista y al comentario de la 107 (sin precedencia editorial).

CREATE OR REPLACE VIEW hist.v_relation AS
WITH base AS (
    SELECT r.*, a.evidence_kind, a.confidence,
           COALESCE(s.title, 'Editorial') AS fuente,
           COALESCE(s.license, 'editorial') AS licencia
      FROM hist.relation r
      JOIN hist.assertion a ON a.id = r.assertion_id
      JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
      JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
      LEFT JOIN hist.source s ON s.entity_id = a.source_id
)
SELECT b.id, b.subject_id, b.object_id, b.relation_type, 'directa'::text AS direccion,
       b.attrs, b.event_id, b.start_earliest, b.start_latest, b.end_earliest, b.end_latest,
       b.precision, b.certain, b.possible, b.src_ref, b.note, b.assertion_id,
       b.evidence_kind, b.confidence, b.fuente, b.licencia
  FROM base b
UNION ALL
SELECT b.id, b.object_id, b.subject_id, b.relation_type, 'inversa'::text,
       b.attrs, b.event_id, b.start_earliest, b.start_latest, b.end_earliest, b.end_latest,
       b.precision, b.certain, b.possible, b.src_ref, b.note, b.assertion_id,
       b.evidence_kind, b.confidence, b.fuente, b.licencia
  FROM base b
  JOIN hist.vocab v ON v.kind = 'relation_type' AND v.key = b.relation_type AND v.simetrica;
COMMENT ON VIEW hist.v_relation IS
'hist.relation segun la interpretacion por defecto, con fuente y licencia. Las simetricas aparecen en los dos sentidos (direccion directa/inversa); las demas solo en el suyo (subordinado -> principal).';

COMMENT ON FUNCTION hist.principal_en(uuid, date) IS
'El agente del que depende p_entity en p_fecha, subiendo la cadena de dependencias (colony/dependency/protectorate/vassal/client; no tributary). directo_id es el primer escalon y relation_type el tipo de ese escalon. Sin filas = no depende de nadie en esa fecha.';
