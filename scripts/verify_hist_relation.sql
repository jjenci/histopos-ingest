-- Verify de las relaciones entre agentes (migracion 107 y sus cargadores).
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
--         < scripts/verify_hist_relation.sql
-- Sale con error (RAISE EXCEPTION) en la primera asercion que falle; en verde imprime las
-- medidas. Mismo patron que verify_modelo_entidad.sql: ninguna asercion es un count(*) > 0.

\set ON_ERROR_STOP on

DO $$
DECLARE
    n bigint; fila record;
BEGIN
    -- 1. Sin autorrelaciones (el CHECK lo impide; se comprueba que siga ahi).
    SELECT count(*) INTO n FROM hist.relation WHERE subject_id = object_id;
    IF n <> 0 THEN RAISE EXCEPTION '% relaciones de un agente consigo mismo', n; END IF;
    RAISE NOTICE 'ok  sin autorrelaciones';

    -- 2. Todo tipo esta en el vocabulario, y las simetricas en forma canonica.
    SELECT count(*) INTO n FROM hist.relation r
     WHERE NOT EXISTS (SELECT 1 FROM hist.vocab v WHERE v.kind = 'relation_type' AND v.key = r.relation_type);
    IF n <> 0 THEN RAISE EXCEPTION '% relaciones con relation_type fuera del vocabulario', n; END IF;
    SELECT count(*) INTO n FROM hist.relation r
      JOIN hist.vocab v ON v.kind = 'relation_type' AND v.key = r.relation_type AND v.simetrica
     WHERE r.subject_id > r.object_id;
    IF n <> 0 THEN RAISE EXCEPTION '% simetricas guardadas con subject_id > object_id', n; END IF;
    -- ...y una simetrica no esta dos veces con los extremos cruzados en la misma afirmacion.
    SELECT count(*) INTO n FROM hist.relation a
      JOIN hist.relation b ON b.assertion_id = a.assertion_id AND b.relation_type = a.relation_type
                          AND b.subject_id = a.object_id AND b.object_id = a.subject_id
      JOIN hist.vocab v ON v.kind = 'relation_type' AND v.key = a.relation_type AND v.simetrica;
    IF n <> 0 THEN RAISE EXCEPTION '% simetricas duplicadas en los dos sentidos', n; END IF;
    RAISE NOTICE 'ok  vocabulario y simetricas canonicas';

    -- 3. La vista emite cada simetrica dos veces y cada dirigida una.
    SELECT count(*) INTO n FROM (
        SELECT r.id, count(v.*) AS k, bool_or(x.simetrica) AS sim
          FROM hist.relation r
          JOIN hist.interpretation_assertion ia ON ia.assertion_id = r.assertion_id
          JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
          JOIN hist.vocab x ON x.kind = 'relation_type' AND x.key = r.relation_type
          LEFT JOIN hist.v_relation v ON v.id = r.id
         GROUP BY r.id) s
     WHERE s.k NOT IN (0, CASE WHEN s.sim THEN 2 ELSE 1 END);
    IF n <> 0 THEN RAISE EXCEPTION '% relaciones mal emitidas por hist.v_relation', n; END IF;
    -- Una fila de la vision estandar que la vista no enseña solo puede ser una de fuente
    -- tapada por una editorial que dice lo mismo (108).
    SELECT count(*) INTO n FROM hist.relation r
      JOIN hist.assertion a ON a.id = r.assertion_id
      JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
      JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
     WHERE NOT EXISTS (SELECT 1 FROM hist.v_relation v WHERE v.id = r.id)
       AND NOT EXISTS (
           SELECT 1 FROM hist.v_relation e
             JOIN hist.assertion ea ON ea.id = e.assertion_id AND ea.source_id IS NULL
            WHERE e.direccion = 'directa' AND e.subject_id = r.subject_id AND e.object_id = r.object_id
              AND e.relation_type = r.relation_type AND e.possible && r.possible);
    IF n <> 0 THEN RAISE EXCEPTION '% relaciones de la vision estandar ocultas sin una editorial que las tape', n; END IF;
    RAISE NOTICE 'ok  hist.v_relation: simetricas x2, dirigidas x1, editorial prevalece';

    -- 3b. Un hecho, una fila: en la vision estandar no hay dos filas con el mismo sujeto,
    --     objeto y tipo cuyas vigencias se solapen (Costa de Marfil -> Francia salia dos veces,
    --     por P17 Francia y por P17 imperio colonial frances).
    SELECT count(*) INTO n FROM hist.v_relation a
      JOIN hist.v_relation b ON b.direccion = 'directa' AND a.id < b.id
                            AND b.subject_id = a.subject_id AND b.object_id = a.object_id
                            AND b.relation_type = a.relation_type AND b.possible && a.possible
     WHERE a.direccion = 'directa';
    IF n <> 0 THEN RAISE EXCEPTION '% pares de filas duplicadas (mismo hecho) en hist.v_relation', n; END IF;
    RAISE NOTICE 'ok  sin hechos duplicados en la vision estandar';

    -- 4. Toda fila tiene afirmacion y una fuente con licencia, o es editorial; y en la vista
    --    por defecto solo hay CC0 o editorial (la puerta de licencia del plan).
    SELECT count(*) INTO n FROM hist.relation r
      JOIN hist.assertion a ON a.id = r.assertion_id
      LEFT JOIN hist.source s ON s.entity_id = a.source_id
     WHERE a.source_id IS NOT NULL AND (s.entity_id IS NULL OR btrim(s.license) = '');
    IF n <> 0 THEN RAISE EXCEPTION '% relaciones con fuente sin licencia', n; END IF;
    SELECT count(*) INTO n FROM (SELECT DISTINCT licencia FROM hist.v_relation) l
     WHERE l.licencia NOT IN ('CC0-1.0', 'editorial');
    IF n <> 0 THEN RAISE EXCEPTION 'hist.v_relation tiene licencias distintas de CC0-1.0/editorial'; END IF;
    SELECT count(*) INTO n FROM hist.relation r
     WHERE NOT EXISTS (SELECT 1 FROM hist.interpretation_assertion ia WHERE ia.assertion_id = r.assertion_id);
    IF n <> 0 THEN RAISE EXCEPTION '% relaciones cuya afirmacion no esta en ninguna interpretacion', n; END IF;
    RAISE NOTICE 'ok  afirmacion y licencia trazables en toda fila';

    -- 5. Los indicios de OHM no entran en la interpretacion por defecto.
    SELECT count(*) INTO n FROM hist.v_relation v
      JOIN hist.assertion a ON a.id = v.assertion_id
     WHERE a.confidence = 'doubtful';
    IF n <> 0 THEN RAISE EXCEPTION '% filas dudosas (indicios) en la interpretacion por defecto', n; END IF;
    RAISE NOTICE 'ok  indicios dudosos fuera de la interpretacion por defecto';

    -- 6. Sin ciclos de dependencia coetaneos en la interpretacion por defecto: si en una
    --    fecha A depende de B y B (directa o indirectamente) de A, principal_en daria vueltas.
    WITH RECURSIVE e AS (
        SELECT subject_id AS a, object_id AS b, possible
          FROM hist.v_relation
         WHERE direccion = 'directa'
           AND relation_type IN ('colony_of','dependency_of','protectorate_of','vassal_of','client_of')
           AND NOT isempty(possible)
    ), camino AS (
        SELECT a AS origen, b AS actual, possible AS vig, ARRAY[a, b] AS ruta FROM e
        UNION ALL
        SELECT c.origen, e.b, c.vig * e.possible, c.ruta || e.b
          FROM camino c JOIN e ON e.a = c.actual AND e.possible && c.vig
         WHERE cardinality(c.ruta) < 10 AND NOT (e.b = ANY (c.ruta[2:]))
    )
    SELECT count(*) INTO n FROM camino WHERE actual = origen;
    IF n <> 0 THEN RAISE EXCEPTION '% ciclos de dependencia coetaneos', n; END IF;
    RAISE NOTICE 'ok  sin ciclos de dependencia coetaneos';

    -- 7. Todo extremo resuelve a una geo.entidad (lo unico que lee la app).
    SELECT count(*) INTO n FROM hist.v_relation v
     WHERE v.direccion = 'directa'
       AND (NOT EXISTS (SELECT 1 FROM geo.v_entidad_relacion g WHERE g.relation_id = v.id AND g.direccion = 'saliente')
         OR NOT EXISTS (SELECT 1 FROM geo.v_entidad_relacion g WHERE g.relation_id = v.id AND g.direccion = 'entrante'));
    IF n <> 0 THEN RAISE EXCEPTION '% relaciones con un extremo sin geo.entidad', n; END IF;
    RAISE NOTICE 'ok  geo.v_entidad_relacion: los dos extremos de cada relacion';

    -- 8. Las organizaciones creadas siguen el contrato de la 081 (origen hist.polity + codigo
    --    hist_polity), para que verify_modelo_entidad.sql siga en verde. Solo la interpretacion
    --    por defecto (160): las demas fuentes no se espejan en geo.*.
    SELECT count(*) INTO n FROM hist.v_polity p
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c WHERE c.esquema = 'hist_polity' AND c.codigo = p.entity_id::text);
    IF n <> 0 THEN RAISE EXCEPTION '% polities sin codigo hist_polity', n; END IF;
    RAISE NOTICE 'ok  toda polity (incluidas las organizaciones) tiene entidad';

    -- 9. Las cuatro claves de tie_type que pasaron a hist.relation siguen sin uso.
    SELECT count(*) INTO n FROM hist.tie
     WHERE tie_type IN ('vassal_of','protectorate_of','tributary_to','condominium_with');
    IF n <> 0 THEN RAISE EXCEPTION '% filas de hist.tie con claves desactivadas', n; END IF;
    RAISE NOTICE 'ok  tie_type: claves de agente sin uso';

    -- Medidas.
    FOR fila IN SELECT relation_type, fuente, count(*) AS k FROM hist.v_relation WHERE direccion = 'directa'
              GROUP BY 1, 2 ORDER BY 2, 1 LOOP
        RAISE NOTICE '    % % %', rpad(fila.relation_type, 20), rpad(fila.fuente, 10), fila.k;
    END LOOP;
    -- Lo que hist.v_relation no enseña, por interpretacion: ya no son solo los indicios (160).
    FOR fila IN
        SELECT i.key, count(*) AS k
          FROM hist.relation r
          JOIN hist.interpretation_assertion ia ON ia.assertion_id = r.assertion_id
          JOIN hist.interpretation i ON i.id = ia.interpretation_id
         WHERE NOT EXISTS (SELECT 1 FROM hist.v_relation v WHERE v.id = r.id)
         GROUP BY i.key ORDER BY i.key
    LOOP
        RAISE NOTICE '    fuera de hist.v_relation, en %: %', fila.key, fila.k;
    END LOOP;
END $$;
