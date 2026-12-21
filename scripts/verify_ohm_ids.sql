-- Verify de la grafia unica de los IDs de OpenHistoricalMap (133) y de la identidad que
-- deja hist-ohm-sync (134).
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
--         < scripts/verify_ohm_ids.sql
-- Sale con error (RAISE EXCEPTION) en la primera asercion que falle; en verde imprime
-- las medidas. Solo lee.
--
-- Lo que recorre polities, codigos o lindes mira solo la interpretacion por defecto (160): el
-- resto de fuentes tiene sus unidades y no tiene entidad en geo.*. Las formas de los codigos y
-- de los src_ref (1, 2, 5, 11) siguen siendo globales.
--
-- La polity 5634d7c1-94fb-479c-9040-1e18f41f8733 (`OHM/none exists`, cuatro relaciones
-- fundidas por un tag wikidata basura) era la excepcion conocida hasta la 133: la separa
-- hist-ohm-sync. Antes de la primera sincronizacion se sigue tolerando (una vez); despues
-- no debe quedar ninguna. Las notas de texto libre (p. ej. «Organizacion creada desde
-- Wikidata Q1065…») no son grafias de OHM y no cuentan.

\set ON_ERROR_STOP on

DO $$
DECLARE
    excepcion constant uuid := '5634d7c1-94fb-479c-9040-1e18f41f8733';
    n bigint; r record; muestra bigint; ok bigint; esp bigint;
BEGIN
    -- 1. Ninguna nota de polity/territorio en grafia vieja, salvo la excepcion.
    SELECT count(*) INTO n FROM hist.polity
     WHERE note ~ '^OHM/' AND entity_id <> excepcion;
    IF n <> 0 THEN RAISE EXCEPTION '% polities con nota en grafia vieja (OHM/...)', n; END IF;
    SELECT count(*) INTO n FROM hist.territory t
     WHERE t.note ~ '^OHM/'
       AND NOT EXISTS (SELECT 1 FROM hist.tie x
                        WHERE x.territory_id = t.entity_id AND x.tie_type = 'sovereign_of'
                          AND x.subject_id = excepcion);
    IF n <> 0 THEN RAISE EXCEPTION '% territorios con nota en grafia vieja (OHM/...)', n; END IF;
    SELECT count(*) INTO n FROM hist.polity WHERE note ~ '^OHM/';
    IF n > 1 THEN RAISE EXCEPTION 'la excepcion conocida aparece % veces', n; END IF;
    RAISE NOTICE 'ok  notas: ninguna en grafia vieja (excepcion conocida presente: %)', n = 1;

    -- 2. Ningun src_ref en grafia vieja.
    SELECT count(*) INTO n FROM hist.territory_shape
     WHERE src_ref ~ '^(ohm:relation[/:]|OHM/|ohm:[0-9])';
    IF n <> 0 THEN RAISE EXCEPTION '% lindes con src_ref en grafia vieja', n; END IF;
    SELECT count(*) INTO n FROM hist.territory_shape WHERE src_ref ~ '^ohm_relation:[0-9]+$';
    RAISE NOTICE 'ok  src_ref: % lindes en ohm_relation:N, ninguna en grafia vieja', n;

    -- 3. Toda nota canonica de polity casa con su codigo en hist.entity_code.
    SELECT count(*) INTO n FROM hist.v_polity p
     WHERE p.note ~ '^(wikidata|ohm_relation):'
       AND NOT EXISTS (SELECT 1 FROM hist.v_entity_code ec
                        WHERE ec.entity_id = p.entity_id
                          AND ec.scheme || ':' || ec.code = p.note);
    IF n <> 0 THEN RAISE EXCEPTION '% polities cuya nota no tiene su codigo en hist.entity_code', n; END IF;
    RAISE NOTICE 'ok  notas canonicas: todas con su fila en hist.entity_code';

    -- 4. Toda polity tiene su entidad (codigo hist_polity) en el modelo unico.
    SELECT count(*) INTO n FROM hist.v_polity p
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                        WHERE c.esquema = 'hist_polity' AND c.codigo = p.entity_id::text);
    IF n <> 0 THEN RAISE EXCEPTION '% polities sin codigo hist_polity en geo.entidad_codigo', n; END IF;
    RAISE NOTICE 'ok  hist_polity: todas las polities (%) tienen entidad', (SELECT count(*) FROM hist.v_polity);

    -- 5. ohm_relation es el numero pelado, en las dos tablas de codigos.
    SELECT count(*) INTO n FROM hist.entity_code WHERE scheme = 'ohm_relation' AND code !~ '^\d+$';
    IF n <> 0 THEN RAISE EXCEPTION '% codigos ohm_relation no numericos en hist.entity_code', n; END IF;
    SELECT count(*) INTO n FROM geo.entidad_codigo WHERE esquema = 'ohm_relation' AND codigo !~ '^\d+$';
    IF n <> 0 THEN RAISE EXCEPTION '% codigos ohm_relation no numericos en geo.entidad_codigo', n; END IF;
    RAISE NOTICE 'ok  ohm_relation: todos numericos';

    -- 6. `entidad:id:N` resuelve a N por resolver_entidad (nivel pais), sobre una muestra.
    SELECT count(*), count(*) FILTER (
               WHERE indicadores.resolver_entidad('pais', 'entidad:id:' || s.id) = s.id)
      INTO muestra, ok
      FROM (SELECT DISTINCT entidad_id AS id FROM geo.entidad_codigo
             WHERE esquema = 'hist_polity' ORDER BY 1 LIMIT 50) s;
    IF ok <> muestra THEN
        RAISE EXCEPTION 'resolver_entidad(pais, entidad:id:N): % de % resuelven a N', ok, muestra;
    END IF;
    IF indicadores.resolver_entidad('pais', 'entidad:id:999999999999999') IS NOT NULL THEN
        RAISE EXCEPTION 'resolver_entidad resuelve un entidad:id inexistente';
    END IF;
    RAISE NOTICE 'ok  resolver_entidad(pais, entidad:id:N) = N en % de % muestras', ok, muestra;

    -- 7. El ISO-3 sigue resolviendo como antes.
    esp := geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP');
    IF esp IS NOT NULL THEN
        IF indicadores.resolver_entidad('pais', 'ESP') IS DISTINCT FROM esp THEN
            RAISE EXCEPTION 'resolver_entidad(pais, ESP) = %, esperado %',
                indicadores.resolver_entidad('pais', 'ESP'), esp;
        END IF;
        RAISE NOTICE 'ok  resolver_entidad(pais, ESP) = %', esp;
    ELSE
        RAISE NOTICE '--  sin ESP en geo.entidad_codigo: no se comprueba el ISO-3';
    END IF;

    -- 8. Las grafias viejas NO se aceptan en SQL; la canonica si.
    FOR r IN SELECT x FROM unnest(ARRAY['OHM/Q142', 'Q142', 'ohm:relation/1', 'ohm:1', 'OHM/none exists']) x LOOP
        IF geo.entidad_por_referencia(r.x) IS NOT NULL THEN
            RAISE EXCEPTION 'entidad_por_referencia acepta la grafia vieja %', r.x;
        END IF;
    END LOOP;
    SELECT count(*), count(*) FILTER (
               WHERE geo.entidad_por_referencia(ec.scheme || ':' || ec.code) = hp.entidad_id)
      INTO muestra, ok
      FROM (SELECT e.* FROM hist.v_entity_code e JOIN hist.v_polity p ON p.entity_id = e.entity_id
             WHERE e.scheme IN ('wikidata', 'ohm_relation')
             ORDER BY md5(e.scheme || e.code) LIMIT 50) ec  -- mezcla determinista de los dos
      JOIN geo.entidad_codigo hp ON hp.esquema = 'hist_polity' AND hp.codigo = ec.entity_id::text;
    IF muestra = 0 AND EXISTS (SELECT 1 FROM hist.v_polity) THEN
        RAISE EXCEPTION 'ninguna polity con codigo wikidata/ohm_relation que comprobar';
    END IF;
    IF ok <> muestra THEN
        RAISE EXCEPTION 'entidad_por_referencia(<esquema>:<codigo>): % de % resuelven', ok, muestra;
    END IF;
    RAISE NOTICE 'ok  entidad_por_referencia: grafias viejas rechazadas, % de % canonicas resueltas', ok, muestra;

    -- 9. (134) Ningun codigo wikidata que no sea un QID.
    SELECT count(*) INTO n FROM hist.v_entity_code ec JOIN hist.v_polity p ON p.entity_id = ec.entity_id
     WHERE ec.scheme = 'wikidata' AND ec.code !~ '^Q[1-9][0-9]*$';
    IF n <> 0 THEN RAISE EXCEPTION '% codigos wikidata que no son un QID', n; END IF;

    -- 10. (134) Cada relacion de OHM esta en UNA sola polity.
    SELECT count(*) INTO n FROM (
        SELECT ec.code FROM hist.v_entity_code ec JOIN hist.v_polity p ON p.entity_id = ec.entity_id
         WHERE ec.scheme = 'ohm_relation' GROUP BY ec.code HAVING count(DISTINCT ec.entity_id) > 1) x;
    IF n <> 0 THEN RAISE EXCEPTION '% relaciones de OHM en mas de una polity', n; END IF;

    -- 11. (134) Toda redireccion `superseded_by` apunta a una polity o un territorio vivos,
    --     y lo redirigido ya no existe como polity/territorio.
    SELECT count(*) INTO n FROM hist.entity_code ec
     WHERE ec.scheme = 'superseded_by'
       AND (ec.code !~ '^[0-9a-f-]{36}$'
            OR NOT EXISTS (SELECT 1 FROM hist.polity p WHERE p.entity_id::text = ec.code
                           UNION ALL SELECT 1 FROM hist.territory t WHERE t.entity_id::text = ec.code)
            OR EXISTS (SELECT 1 FROM hist.polity p WHERE p.entity_id = ec.entity_id));
    IF n <> 0 THEN RAISE EXCEPTION '% redirecciones superseded_by rotas', n; END IF;
    -- ...y resuelven en el modelo unico a la entidad de la superviviente.
    SELECT count(*) INTO n FROM hist.entity_code ec
      JOIN hist.polity s ON s.entity_id::text = ec.code
     WHERE ec.scheme = 'superseded_by'
       AND geo.entidad_por_codigo('hist_polity', ec.entity_id::text)
           IS DISTINCT FROM geo.entidad_por_codigo('hist_polity', s.entity_id::text);
    IF n <> 0 THEN RAISE EXCEPTION '% polities fundidas cuyo hist_polity no resuelve a la superviviente', n; END IF;

    -- 12. (134) La linde de cada relacion cuelga de la polity que lleva su ohm_relation.
    SELECT count(*) INTO n FROM hist.v_shape_base s
      JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of'
     WHERE s.src_ref ~ '^ohm_relation:[0-9]+$'
       AND EXISTS (SELECT 1 FROM hist.v_entity_code ec JOIN hist.v_polity p ON p.entity_id = ec.entity_id
                    WHERE ec.scheme = 'ohm_relation' AND ec.code = substr(s.src_ref, 14))
       AND NOT EXISTS (SELECT 1 FROM hist.v_entity_code ec
                        WHERE ec.entity_id = t.subject_id AND ec.scheme = 'ohm_relation'
                          AND ec.code = substr(s.src_ref, 14));
    IF n <> 0 THEN RAISE EXCEPTION '% lindes colgadas de una polity que no lleva su ohm_relation', n; END IF;
    RAISE NOTICE 'ok  134: QID validos, relacion -> una polity, redirecciones vivas, lindes en su polity (% fundidas)',
        (SELECT count(*) FROM hist.entity_code WHERE scheme = 'superseded_by');
END $$;
