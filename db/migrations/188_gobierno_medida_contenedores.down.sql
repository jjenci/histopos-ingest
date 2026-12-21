-- 188 (down): vuelve a la 187. hist.partido_de recupera su cuerpo de la 153.

DROP FUNCTION IF EXISTS geo.contenedores_de(bigint[], text, date);
DROP FUNCTION IF EXISTS hist.gobierno_cambios(bigint[], date, date, boolean);
DROP FUNCTION IF EXISTS hist.gobierno_celdas(bigint[], date, boolean);
DROP TABLE IF EXISTS geo.clase_asentamiento;

CREATE OR REPLACE FUNCTION hist.partido_de(p_persona uuid, p_fecha date, p_tenure uuid DEFAULT NULL::uuid)
 RETURNS TABLE(party_id uuid, fuente text, licencia text, editorial boolean, motivo text)
 LANGUAGE sql
 STABLE
AS $function$
    WITH af AS (
        SELECT a.party_id, a.fuente, a.licencia, a.editorial, a.start_earliest, a.possible,
               CASE WHEN a.editorial THEN 'editorial'
                    WHEN a.attrs->>'origen' = 'calificador' THEN 'calificador'
                    ELSE 'P102' END AS origen,
               (a.start_earliest IS NOT NULL OR a.start_latest IS NOT NULL
                OR a.end_earliest IS NOT NULL OR a.end_latest IS NOT NULL) AS fechada,
               a.attrs->>'tenure_id' AS tenure_id,
               (SELECT min(ec.code COLLATE "C") FROM hist.entity_code ec
                 WHERE ec.entity_id = a.party_id AND ec.scheme = 'wikidata') AS qid
          FROM hist.v_affiliation a
         WHERE a.person_id = p_persona
    ), cand AS (
        SELECT af.*, CASE af.origen WHEN 'editorial' THEN 1 WHEN 'calificador' THEN 2 ELSE 3 END AS nivel
          FROM af
         WHERE af.possible @> p_fecha
           AND (af.origen <> 'P102' OR af.fechada)
           AND (af.origen <> 'calificador' OR p_tenure IS NULL OR af.tenure_id = p_tenure::text)
        UNION ALL
        SELECT af.*, 4 FROM af
         WHERE af.origen = 'P102' AND NOT af.fechada
           AND (SELECT count(*) FROM af x WHERE x.origen = 'P102' AND NOT x.fechada) = 1
    ), elegido AS (
        SELECT c.party_id, c.fuente, c.licencia, c.editorial,
               CASE c.nivel WHEN 1 THEN 'editorial' WHEN 2 THEN 'calificador'
                            WHEN 3 THEN 'fechado' ELSE 'unico_sin_fecha' END AS motivo
          FROM cand c
         ORDER BY c.nivel, c.start_earliest DESC NULLS LAST, c.qid COLLATE "C" NULLS LAST, c.party_id
         LIMIT 1
    )
    SELECT * FROM elegido
    UNION ALL
    SELECT NULL::uuid, NULL::text, NULL::text, NULL::boolean,
           CASE WHEN EXISTS (SELECT 1 FROM af WHERE af.origen = 'P102' AND NOT af.fechada)
                THEN 'ambiguo' ELSE 'sin_afiliacion' END
     WHERE NOT EXISTS (SELECT 1 FROM elegido)
$function$;

DROP FUNCTION IF EXISTS hist.afiliacion_en(uuid, date, uuid);

DROP INDEX IF EXISTS hist.ix_tenure_polity_role_possible;

DELETE FROM indicadores.indicador WHERE codigo = 'gobierno';

ALTER TABLE indicadores.regla_agregacion_expresion
    DROP CONSTRAINT regla_agregacion_expresion_agregacion_check,
    ADD CONSTRAINT regla_agregacion_expresion_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable'));

ALTER TABLE indicadores.dimension_valor
    DROP CONSTRAINT dimension_valor_categoria_check,
    DROP CONSTRAINT dimension_valor_magnitud_check,
    DROP CONSTRAINT dimension_valor_agregacion_check,
    ADD CONSTRAINT dimension_valor_magnitud_check
        CHECK (magnitud IN ('extensiva', 'intensiva', 'indice')),
    ADD CONSTRAINT dimension_valor_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable'));

ALTER TABLE indicadores.indicador
    DROP CONSTRAINT indicador_categoria_check,
    DROP CONSTRAINT indicador_magnitud_check,
    DROP CONSTRAINT indicador_agregacion_check,
    ADD CONSTRAINT indicador_magnitud_check
        CHECK (magnitud IN ('extensiva', 'intensiva', 'indice')),
    ADD CONSTRAINT indicador_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable'));
