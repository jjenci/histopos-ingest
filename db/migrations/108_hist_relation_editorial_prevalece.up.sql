-- La afirmacion editorial prevalece sobre la de una fuente cuando dicen el MISMO hecho.
--
-- POR QUE. El catalogo editorial existe para corregir lo que una fuente afirma mal o fecha
-- mal: Valaquia es vasalla del Imperio otomano segun Wikidata «desde 1330» (fecha prestada de
-- la fundacion del principado, porque el enunciado solo trae el final), y el catalogo dice
-- 1415-1417. Sin esta regla la vision estandar enseñaba las dos filas: el mismo hecho dos
-- veces y con dos fechas. Ahora una fila de fuente queda fuera de `hist.v_relation` si hay
-- una editorial de la interpretacion por defecto con el mismo sujeto, objeto y tipo cuya
-- vigencia posible se solape. La fila de la fuente NO se borra: sigue en `hist.relation`,
-- con su afirmacion, para el analisis de contradicciones.
--
-- Los duplicados DENTRO de una misma fuente (dos enunciados de Wikidata que acaban en el
-- mismo fragmento) no se arreglan aqui sino en la carga (`relaciones_hist.fusiona`), y
-- `scripts/verify_hist_relation.sql` comprueba que la vista enseña cada hecho una vez.
--
-- MISMAS COLUMNAS, MISMOS TIPOS, MISMO ORDEN que en la 107: la app lee esta vista y
-- `geo.v_entidad_relacion` / `hist.principal_en` dependen de ella; CREATE OR REPLACE no
-- admite otra cosa y las dependientes no se tocan.

CREATE OR REPLACE VIEW hist.v_relation AS
WITH base AS (
    SELECT r.*, a.evidence_kind, a.confidence,
           COALESCE(s.title, 'Editorial') AS fuente,
           COALESCE(s.license, 'editorial') AS licencia,
           (a.source_id IS NULL) AS editorial
      FROM hist.relation r
      JOIN hist.assertion a ON a.id = r.assertion_id
      JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
      JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
      LEFT JOIN hist.source s ON s.entity_id = a.source_id
), vigente AS (
    SELECT b.* FROM base b
     WHERE b.editorial
        OR NOT EXISTS (
            SELECT 1 FROM base e
             WHERE e.editorial
               AND e.subject_id = b.subject_id AND e.object_id = b.object_id
               AND e.relation_type = b.relation_type
               AND e.possible && b.possible)
)
SELECT b.id, b.subject_id, b.object_id, b.relation_type, 'directa'::text AS direccion,
       b.attrs, b.event_id, b.start_earliest, b.start_latest, b.end_earliest, b.end_latest,
       b.precision, b.certain, b.possible, b.src_ref, b.note, b.assertion_id,
       b.evidence_kind, b.confidence, b.fuente, b.licencia
  FROM vigente b
UNION ALL
SELECT b.id, b.object_id, b.subject_id, b.relation_type, 'inversa'::text,
       b.attrs, b.event_id, b.start_earliest, b.start_latest, b.end_earliest, b.end_latest,
       b.precision, b.certain, b.possible, b.src_ref, b.note, b.assertion_id,
       b.evidence_kind, b.confidence, b.fuente, b.licencia
  FROM vigente b
  JOIN hist.vocab v ON v.kind = 'relation_type' AND v.key = b.relation_type AND v.simetrica;
COMMENT ON VIEW hist.v_relation IS
'hist.relation segun la interpretacion por defecto, con fuente y licencia. Las simetricas aparecen en los dos sentidos (direccion directa/inversa); las demas solo en el suyo (subordinado -> principal). Si una fila editorial dice el mismo hecho (sujeto, objeto, tipo, vigencia solapada) que una de fuente, solo se ve la editorial.';

COMMENT ON FUNCTION hist.principal_en(uuid, date) IS
'El agente del que depende p_entity en p_fecha, subiendo la cadena colony_of / dependency_of / protectorate_of / vassal_of / client_of. NO sigue tributary_to, a proposito: pagar tributo no cambia quien es el soberano (Joseon, tributario de los Qing, sigue siendo su propio principal). Tampoco member_of, allied_with ni personal_union_with. directo_id es el primer escalon y relation_type el tipo de ese escalon; profundidad y cadena describen la subida (tope 8, guarda de ciclos). Sin filas = no depende de nadie en esa fecha.';
