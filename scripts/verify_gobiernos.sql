-- Verify de los gobiernos (migraciones 151-153 y sus cargadores).
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
--         < scripts/verify_gobiernos.sql
-- Sale con error (RAISE EXCEPTION) en la primera asercion que falle; en verde imprime las
-- medidas. Necesita una BD CARGADA (hist-gobiernos-load + load_wikidata_gobiernos.py): los
-- casos de España y Cataluña son asertos sobre datos, por eso viven aqui y no en la migracion.
-- La tabla de España es la misma que `test_gobiernos.test_espana_1982_2025` (Python, sin BD).

\set ON_ERROR_STOP on

DO $$
DECLARE
    n bigint; fila record; v_es bigint; v_cat bigint; v_qid text; v_par text;
    v_poli_es uuid;
BEGIN
    -- 1. Vocabulario y referencias.
    SELECT count(*) INTO n FROM hist.tenure t
     WHERE NOT EXISTS (SELECT 1 FROM hist.vocab v WHERE v.kind = 'tenure_role' AND v.key = t.role);
    IF n <> 0 THEN RAISE EXCEPTION '% mandatos con rol fuera de hist.vocab', n; END IF;
    SELECT count(*) INTO n FROM hist.affiliation
     WHERE COALESCE(attrs->>'origen', '') NOT IN ('P102', 'calificador', 'editorial');
    IF n <> 0 THEN RAISE EXCEPTION '% afiliaciones sin origen valido en attrs', n; END IF;
    SELECT count(*) INTO n FROM hist.affiliation a
     WHERE a.attrs->>'origen' = 'calificador'
       AND NOT EXISTS (SELECT 1 FROM hist.tenure t WHERE t.id::text = a.attrs->>'tenure_id'
                          AND t.person_id = a.person_id);
    IF n <> 0 THEN RAISE EXCEPTION '% afiliaciones de calificador sin su mandato', n; END IF;
    SELECT count(*) INTO n FROM hist.party p
     WHERE NOT EXISTS (SELECT 1 FROM hist.v_entity_code c WHERE c.entity_id = p.entity_id
                          AND c.scheme = 'wikidata');
    IF n <> 0 THEN RAISE EXCEPTION '% partidos sin QID', n; END IF;
    SELECT count(*) INTO n FROM hist.party p
      LEFT JOIN elections.partido e ON e.entity_id = p.partido_entity_id
     WHERE p.partido_entity_id IS NOT NULL AND e.id IS NULL;
    IF n <> 0 THEN RAISE EXCEPTION '% partidos casados con algo que no es elections.partido', n; END IF;
    RAISE NOTICE 'ok  vocabulario, origen de las afiliaciones y casamientos';

    -- 2. Licencias: solo CC0 o editorial en la vision estandar.
    SELECT count(*) INTO n FROM (
        SELECT licencia FROM hist.v_mandato UNION SELECT licencia FROM hist.v_affiliation
        UNION SELECT licencia FROM hist.v_party_position) l
     WHERE l.licencia NOT IN ('CC0-1.0', 'editorial');
    IF n <> 0 THEN RAISE EXCEPTION 'licencias fuera de CC0/editorial en las vistas de gobiernos'; END IF;
    RAISE NOTICE 'ok  licencias CC0 o editorial';

    -- 3. Lo editorial prevalece: una fila de la vision estandar que la vista no enseña solo
    --    puede estar tapada por una editorial (108).
    SELECT count(*) INTO n FROM hist.affiliation f
      JOIN hist.interpretation_assertion ia ON ia.assertion_id = f.assertion_id
      JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
     WHERE NOT EXISTS (SELECT 1 FROM hist.v_affiliation v WHERE v.id = f.id)
       AND NOT EXISTS (SELECT 1 FROM hist.v_affiliation e
                        WHERE e.editorial AND e.person_id = f.person_id AND e.possible && f.possible);
    IF n <> 0 THEN RAISE EXCEPTION '% afiliaciones ocultas sin editorial que las tape', n; END IF;
    SELECT count(*) INTO n FROM hist.tenure t
      JOIN hist.interpretation_assertion ia ON ia.assertion_id = t.assertion_id
      JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
     WHERE NOT EXISTS (SELECT 1 FROM hist.v_mandato v WHERE v.id = t.id)
       AND NOT EXISTS (SELECT 1 FROM hist.v_mandato e
                        WHERE e.editorial AND e.polity_id = t.polity_id AND e.role = t.role
                          AND e.possible && t.possible);
    IF n <> 0 THEN RAISE EXCEPTION '% mandatos ocultos sin editorial que los tape', n; END IF;
    RAISE NOTICE 'ok  lo editorial prevalece y solo eso oculta filas';

    -- 4. Solapes de mas de 31 dias por (polity, rol). Error si son editoriales o de España
    --    1977-2025 (el caso conocido); de una fuente, aviso con los 10 mayores.
    --    España es la polity de la interpretacion por defecto (160): otra fuente puede tener una
    --    unidad con el mismo QID, y entonces estas comprobaciones no mirarian lo que deben.
    SELECT q.code INTO v_qid FROM hist.v_entity_code q WHERE q.scheme = 'wikidata' AND q.code = 'Q29';
    SELECT p.entity_id INTO v_poli_es FROM hist.v_polity p
      JOIN hist.v_entity_code q ON q.entity_id = p.entity_id AND q.scheme = 'wikidata' AND q.code = 'Q29';
    CREATE TEMP TABLE tmp_solape ON COMMIT DROP AS
    SELECT a.polity_id, a.role, a.id AS a_id, b.id AS b_id, a.editorial AND b.editorial AS editoriales,
           a.possible * b.possible AS solape, a.person_id AS pa, b.person_id AS pb
      FROM hist.v_mandato a
      JOIN hist.v_mandato b ON b.polity_id = a.polity_id AND b.role = a.role AND a.id < b.id
                           AND a.possible && b.possible
     WHERE lower_inf(a.possible * b.possible) OR upper_inf(a.possible * b.possible)
        OR upper(a.possible * b.possible) - lower(a.possible * b.possible) > 31;
    SELECT count(*) INTO n FROM tmp_solape s
     WHERE s.editoriales
        OR (s.polity_id = v_poli_es AND s.solape && daterange('1977-01-01', '2026-01-01'));
    IF n <> 0 THEN RAISE EXCEPTION '% solapes de mas de 31 dias editoriales o de España 1977-2025', n; END IF;
    SELECT count(*) INTO n FROM tmp_solape;
    RAISE NOTICE 'ok  sin solapes editoriales ni de España; % solapes de fuente > 31 dias:', n;
    FOR fila IN
        SELECT COALESCE(ge.nombre, pc.code, s.polity_id::text) AS unidad, s.role, s.solape,
               (SELECT min(c.code) FROM hist.v_entity_code c WHERE c.entity_id = s.pa AND c.scheme = 'wikidata') AS a,
               (SELECT min(c.code) FROM hist.v_entity_code c WHERE c.entity_id = s.pb AND c.scheme = 'wikidata') AS b
          FROM tmp_solape s
          LEFT JOIN geo.entidad ge ON ge.entity_id = s.polity_id
          LEFT JOIN hist.v_entity_code pc ON pc.entity_id = s.polity_id AND pc.scheme = 'wikidata'
         ORDER BY CASE WHEN upper_inf(s.solape) OR lower_inf(s.solape) THEN 1e9
                       ELSE upper(s.solape) - lower(s.solape) END DESC
         LIMIT 10
    LOOP
        RAISE NOTICE '    % % % % / %', rpad(left(fila.unidad, 24), 24), rpad(fila.role, 18), fila.solape, fila.a, fila.b;
    END LOOP;

    -- 5. España: sin huecos de mas de 2 dias en la jefatura de gobierno 1977-2025.
    SELECT count(*) INTO n FROM (
        SELECT unnest(datemultirange(daterange('1977-01-01', '2026-01-01'))
                      - range_agg(v.possible)) AS hueco
          FROM hist.v_mandato v
         WHERE v.polity_id = v_poli_es AND v.role = 'head_of_government') h
     WHERE upper(h.hueco) - lower(h.hueco) > 2;
    IF n <> 0 THEN RAISE EXCEPTION '% huecos de mas de 2 dias en el gobierno de España 1977-2025', n; END IF;
    RAISE NOTICE 'ok  España 1977-2025 sin huecos de mas de 2 dias';

    -- 6. España 1982-2025 (1 de julio) por hist.gobierno_en: exactamente un gobierno, la persona
    --    y el partido esperados por QID, con posicion.
    SELECT c.entidad_id INTO v_es FROM geo.entidad_codigo c
     WHERE c.esquema = 'hist_polity' AND c.codigo = v_poli_es::text ORDER BY c.entidad_id LIMIT 1;
    IF v_es IS NULL THEN RAISE EXCEPTION 'España (Q29) no tiene geo.entidad'; END IF;
    FOR fila IN
        WITH esperado(desde, hasta, persona, partido) AS (VALUES
            (1982, 1982, 'Q273129', 'Q549209'), (1983, 1995, 'Q156799', 'Q138198'),
            (1996, 2003, 'Q55637', 'Q185088'), (2004, 2011, 'Q41395', 'Q138198'),
            (2012, 2017, 'Q10819', 'Q185088'), (2018, 2025, 'Q6070218', 'Q138198'))
        SELECT y AS año, e.persona AS q_persona, e.partido AS q_partido
          FROM generate_series(1982, 2025) y JOIN esperado e ON y BETWEEN e.desde AND e.hasta
         ORDER BY y
    LOOP
        SELECT count(*) INTO n FROM hist.gobierno_en(v_es, make_date(fila.año, 7, 1));
        IF n <> 1 THEN RAISE EXCEPTION 'España %: % gobiernos (se esperaba 1)', fila.año, n; END IF;
        SELECT g.qid_persona, (SELECT min(c.code) FROM hist.v_entity_code c
                                WHERE c.entity_id = g.partido_id AND c.scheme = 'wikidata')
          INTO v_qid, v_par FROM hist.gobierno_en(v_es, make_date(fila.año, 7, 1)) g;
        IF v_qid IS DISTINCT FROM fila.q_persona OR v_par IS DISTINCT FROM fila.q_partido THEN
            RAISE EXCEPTION 'España %: % / % (se esperaba % / %)', fila.año, v_qid, v_par,
                fila.q_persona, fila.q_partido;
        END IF;
        SELECT count(*) INTO n FROM hist.gobierno_en(v_es, make_date(fila.año, 7, 1)) g
         WHERE g.posicion IS NULL;
        IF n <> 0 THEN RAISE EXCEPTION 'España %: el partido no tiene posicion', fila.año; END IF;
    END LOOP;
    RAISE NOTICE 'ok  España 1982-2025: un gobierno por año, persona y partido esperados';
    FOR fila IN
        SELECT y, g.persona, g.sigla, g.partido, g.posicion, g.bloque, g.color_hex, g.motivo_partido
          FROM generate_series(1982, 2025, 1) y
         CROSS JOIN LATERAL hist.gobierno_en(v_es, make_date(y, 7, 1)) g
         WHERE y IN (1982, 1983, 1996, 2004, 2012, 2018, 2025)
    LOOP
        RAISE NOTICE '    % % (% · %, %, bloque %, %, %)', fila.y, fila.persona, fila.sigla,
            fila.partido, fila.posicion, fila.bloque, fila.color_hex, fila.motivo_partido;
    END LOOP;

    -- 7. Cataluña, 2000-07-01: Jordi Pujol (Q458702), Convergència Democràtica (Q1129443).
    v_cat := geo.entidad_por_codigo('ine_ccaa', '09');
    IF v_cat IS NULL THEN RAISE EXCEPTION 'Cataluña (ine_ccaa 09) no tiene geo.entidad'; END IF;
    SELECT g.qid_persona, (SELECT min(c.code) FROM hist.v_entity_code c
                            WHERE c.entity_id = g.partido_id AND c.scheme = 'wikidata')
      INTO v_qid, v_par FROM hist.gobierno_en(v_cat, '2000-07-01') g;
    IF v_qid IS DISTINCT FROM 'Q458702' OR v_par IS DISTINCT FROM 'Q1129443' THEN
        RAISE EXCEPTION 'Cataluña 2000: % / % (se esperaba Q458702 / Q1129443)', v_qid, v_par;
    END IF;
    SELECT g.persona || ' (' || COALESCE(g.sigla, '?') || ' · ' || COALESCE(g.posicion, '?') || ')'
      INTO v_qid FROM hist.gobierno_en(v_cat, '2000-07-01') g;
    RAISE NOTICE 'ok  Cataluña 2000: %', v_qid;

    -- 8. Medidas.
    FOR fila IN
        SELECT 'mandatos' AS que, fuente, count(*) AS k FROM hist.v_mandato GROUP BY fuente
        UNION ALL SELECT 'afiliaciones', fuente, count(*) FROM hist.v_affiliation GROUP BY fuente
        UNION ALL SELECT 'posiciones', fuente, count(*) FROM hist.v_party_position GROUP BY fuente
        UNION ALL SELECT 'partidos', CASE WHEN partido_entity_id IS NULL THEN 'sin casar' ELSE 'casados' END,
                         count(*) FROM hist.party GROUP BY 2
        ORDER BY 1, 2
    LOOP
        RAISE NOTICE '    % % %', rpad(fila.que, 13), rpad(fila.fuente, 10), fila.k;
    END LOOP;
END $$;
