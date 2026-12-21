-- Verify de la fase 1 del Explorador de Agentes (migraciones 080/081).
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
--         < scripts/verify_modelo_entidad.sql
-- Sale con error (RAISE EXCEPTION) en la primera asercion que falle; en verde imprime
-- las medidas. NINGUNA asercion es un "count(*) > 0": cada origen se compara con su
-- tabla, las identidades se comprueban una a una y el historico se compara por area.
-- Lo historico, solo la interpretacion por defecto (160): es lo que geo.sincronizar_hist_polity
-- espeja; las demas fuentes no tienen entidad ni frontera en geo.*.

\set ON_ERROR_STOP on

DO $$
DECLARE
    n_ent bigint; n_src bigint; r record; v text;
BEGIN
    -- 1. Cada origen tiene exactamente tantas filas como su tabla de origen.
    FOR r IN
        SELECT 'world.country' AS o, (SELECT count(*) FROM world.country) AS n
        UNION ALL SELECT 'world.subregion', (SELECT count(*) FROM world.subregion)
        UNION ALL SELECT 'world.region', (SELECT count(DISTINCT region_code) FROM world.subregion WHERE region_code IS NOT NULL)
        UNION ALL SELECT 'geo.comunidad_autonoma', (SELECT count(*) FROM geo.comunidad_autonoma WHERE deleted_at IS NULL)
        UNION ALL SELECT 'geo.provincia', (SELECT count(*) FROM geo.provincia WHERE deleted_at IS NULL)
        UNION ALL SELECT 'geo.municipio', (SELECT count(*) FROM geo.municipio WHERE deleted_at IS NULL)
        UNION ALL SELECT 'geo.seccion_censal', (SELECT count(*) FROM geo.seccion_censal WHERE deleted_at IS NULL)
        UNION ALL SELECT 'geo.mesa_electoral', (SELECT count(*) FROM geo.mesa_electoral WHERE deleted_at IS NULL)
        UNION ALL SELECT 'geo.entidad_poblacion', (SELECT count(*) FROM geo.entidad_poblacion WHERE tipo IS DISTINCT FROM 'Municipio')
        UNION ALL SELECT 'hist.polity', (SELECT count(*) FROM hist.v_polity p WHERE NOT EXISTS (
                    SELECT 1 FROM hist.v_entity_code ec JOIN world.country c ON c.iso_a3::text = ec.code
                     WHERE ec.entity_id = p.entity_id AND ec.scheme = 'iso_3166_1_alpha3'
                       AND p.entity_id = (SELECT p2.entity_id FROM hist.v_entity_code e2 JOIN hist.v_polity p2 ON p2.entity_id = e2.entity_id
                                           WHERE e2.scheme = 'iso_3166_1_alpha3' AND e2.code = ec.code
                                           ORDER BY upper_inf(p2.possible) DESC, upper(p2.possible) DESC NULLS FIRST LIMIT 1)))
    LOOP
        SELECT count(*) INTO n_ent FROM geo.entidad WHERE origen_modelo = r.o;
        IF n_ent <> r.n THEN
            RAISE EXCEPTION 'origen % : % entidades, % filas en la tabla de origen', r.o, n_ent, r.n;
        END IF;
        RAISE NOTICE 'ok  origen %-24s %s filas', r.o, n_ent;
    END LOOP;

    -- 2. Ninguna identidad de geo.* se ha perdido: todo entity_id sigue en geo.entidad.
    SELECT count(*) INTO n_src FROM (
        SELECT entity_id FROM geo.nacion WHERE deleted_at IS NULL
        UNION ALL SELECT entity_id FROM geo.comunidad_autonoma WHERE deleted_at IS NULL
        UNION ALL SELECT entity_id FROM geo.provincia WHERE deleted_at IS NULL
        UNION ALL SELECT entity_id FROM geo.municipio WHERE deleted_at IS NULL
        UNION ALL SELECT entity_id FROM geo.seccion_censal WHERE deleted_at IS NULL
        UNION ALL SELECT entity_id FROM geo.mesa_electoral WHERE deleted_at IS NULL) s
     WHERE s.entity_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM geo.entidad e WHERE e.entity_id = s.entity_id);
    IF n_src <> 0 THEN RAISE EXCEPTION '% entity_id de geo.* no estan en geo.entidad', n_src; END IF;
    SELECT count(*) INTO n_src FROM hist.v_polity p WHERE NOT EXISTS (
        SELECT 1 FROM geo.entidad_codigo c WHERE c.esquema = 'hist_polity' AND c.codigo = p.entity_id::text);
    IF n_src <> 0 THEN RAISE EXCEPTION '% polities historicas sin entidad', n_src; END IF;
    RAISE NOTICE 'ok  identidades: ninguna perdida (geo.* ni hist.polity)';

    -- 3. Todo nodo del grafo referenciado existe (la FK es diferida: se comprueba explicitamente).
    SELECT count(*) INTO n_src FROM geo.entidad e WHERE NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);
    IF n_src <> 0 THEN RAISE EXCEPTION '% entidades cuyo entity_id no esta en public.entities', n_src; END IF;
    SELECT count(*) INTO n_src FROM geo.entidad WHERE entity_id IS NULL;
    IF n_src <> 0 THEN RAISE EXCEPTION '% entidades sin entity_id', n_src; END IF;
    RAISE NOTICE 'ok  grafo: todo entity_id existe en public.entities';

    -- 4. Espana deduplicada: las CCAA aparecen UNA vez y las divisiones de CGAZ/NE
    --    cayeron sobre filas de geo.*: cero entidades nuevas de world.admin_area para
    --    el pais que tiene modelo geo.*.
    SELECT count(*) INTO n_src FROM geo.entidad_codigo WHERE esquema = 'ine_ccaa';
    IF n_src <> (SELECT count(*) FROM geo.comunidad_autonoma WHERE deleted_at IS NULL) THEN
        RAISE EXCEPTION 'CCAA con codigo ine_ccaa: % (esperadas %)', n_src, (SELECT count(*) FROM geo.comunidad_autonoma WHERE deleted_at IS NULL);
    END IF;
    -- Solo los niveles 1-2 (CCAA y provincias): de ADM3 hacia abajo las divisiones
    -- espanolas de gbOpen entran como entidades propias (131).
    SELECT count(*) INTO n_src
      FROM world.admin_area a JOIN world.country c ON c.id = a.country_id
      JOIN geo.nacion n ON n.codigo_iso::text = c.iso_a2::text
      JOIN geo.entidad e ON e.origen_modelo = 'world.admin_area' AND e.codigo_legacy = a.id::text
     WHERE a.level <= 2;
    IF n_src <> 0 THEN RAISE EXCEPTION '% admin_area (nivel 1-2) del pais con modelo geo.* han creado entidad nueva en vez de casar por geometria', n_src; END IF;
    FOR r IN
        SELECT a.source_id, count(*) AS n_aa,
               count(*) FILTER (WHERE EXISTS (SELECT 1 FROM geo.entidad_codigo k JOIN geo.entidad e ON e.id = k.entidad_id
                                              WHERE k.esquema = a.source_id AND k.codigo = a.source_code
                                                AND e.origen_modelo IN ('geo.comunidad_autonoma', 'geo.provincia'))) AS n_geo
          FROM world.admin_area a JOIN world.country c ON c.id = a.country_id
          JOIN geo.nacion n ON n.codigo_iso::text = c.iso_a2::text
         WHERE a.level <= 2
         GROUP BY a.source_id
    LOOP
        IF r.n_aa <> r.n_geo THEN RAISE EXCEPTION 'fuente %: % divisiones, % casadas con geo.*', r.source_id, r.n_aa, r.n_geo; END IF;
        RAISE NOTICE 'ok  % : % divisiones espanolas casadas por geometria', r.source_id, r.n_geo;
    END LOOP;
    -- Nivel 3 (municipios de gbOpen): se casa lo que casa (8.125 de 8.205 el 2026-10-11);
    -- el resto son entidades propias y se informa, no se exige.
    FOR r IN
        SELECT a.source_id, count(*) AS n_aa,
               count(*) FILTER (WHERE e.origen_modelo = 'geo.municipio') AS n_geo
          FROM world.admin_area a JOIN world.country c ON c.id = a.country_id
          JOIN geo.nacion n ON n.codigo_iso::text = c.iso_a2::text
          JOIN geo.entidad_codigo k ON k.esquema = a.source_id AND k.codigo = a.source_code
          JOIN geo.entidad e ON e.id = k.entidad_id
         WHERE a.level = 3
         GROUP BY a.source_id
    LOOP
        RAISE NOTICE 'ok  % : % de % municipios espanoles casados con geo.municipio', r.source_id, r.n_geo, r.n_aa;
    END LOOP;

    -- 5. Codigos: unicos en cada instante (lo impone la exclusion; se comprueba que esta),
    --    y los QID de las polities estan todos.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'entidad_codigo_unico_en_el_tiempo') THEN
        RAISE EXCEPTION 'falta la exclusion entidad_codigo_unico_en_el_tiempo';
    END IF;
    SELECT count(*) INTO n_src FROM hist.v_entity_code ec JOIN hist.v_polity p ON p.entity_id = ec.entity_id
     WHERE ec.scheme = 'wikidata' AND NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c WHERE c.esquema = 'wikidata' AND c.codigo = ec.code);
    IF n_src <> 0 THEN RAISE EXCEPTION '% QID de polities sin copiar', n_src; END IF;
    SELECT count(*) INTO n_src FROM world.country c WHERE NOT EXISTS (
        SELECT 1 FROM geo.entidad_codigo k WHERE k.esquema = 'iso_3166_1_alpha3' AND k.codigo = c.iso_a3::text);
    IF n_src <> 0 THEN RAISE EXCEPTION '% paises sin alpha-3', n_src; END IF;
    RAISE NOTICE 'ok  codigos: % en % esquemas', (SELECT count(*) FROM geo.entidad_codigo), (SELECT count(DISTINCT esquema) FROM geo.entidad_codigo);

    -- 6. Fronteras: cada origen entero, y el historico con su daterange y su AREA exactos.
    FOR r IN
        SELECT 'world.country_boundary' AS o, (SELECT count(*) FROM world.country_boundary WHERE geom IS NOT NULL) AS n
        UNION ALL SELECT 'world.admin_area', (SELECT count(*) FROM world.admin_area WHERE geom IS NOT NULL)
        UNION ALL SELECT 'geo.municipio', (SELECT count(*) FROM geo.municipio WHERE deleted_at IS NULL AND geom IS NOT NULL)
        UNION ALL SELECT 'geo.seccion_censal', (SELECT count(*) FROM geo.seccion_censal WHERE deleted_at IS NULL AND geom IS NOT NULL)
        UNION ALL SELECT 'geo.entidad_poblacion', (SELECT count(*) FROM geo.entidad_poblacion WHERE tipo IS DISTINCT FROM 'Municipio' AND geom IS NOT NULL)
        UNION ALL SELECT 'hist.territory_shape', (SELECT count(*) FROM hist.v_shape_base WHERE geom_core IS NOT NULL AND (possible IS NULL OR NOT isempty(possible)))
    LOOP
        SELECT count(*) INTO n_ent FROM geo.entidad_frontera WHERE origen_modelo = r.o;
        IF n_ent <> r.n THEN RAISE EXCEPTION 'fronteras de % : % copiadas, % en origen', r.o, n_ent, r.n; END IF;
    END LOOP;
    SELECT count(*) INTO n_src
      FROM hist.v_shape_base s JOIN geo.entidad_frontera f ON f.origen_modelo = 'hist.territory_shape' AND f.origen_id = s.id::text
     WHERE f.vigencia <> s.possible OR f.vigencia_cierta IS DISTINCT FROM s.certain
        OR abs(ST_Area(f.geom) - ST_Area(s.geom_core)) > 1e-12 OR ST_NPoints(f.geom) <> ST_NPoints(s.geom_core);
    IF n_src <> 0 THEN RAISE EXCEPTION '% fronteras historicas no conservan daterange o area', n_src; END IF;
    RAISE NOTICE 'ok  fronteras: % filas; las % historicas conservan daterange y area',
        (SELECT count(*) FROM geo.entidad_frontera), (SELECT count(*) FROM geo.entidad_frontera WHERE origen_modelo = 'hist.territory_shape');

    -- 7. La misma entidad, varias fuentes y varios tiempos: el pais con modelo geo.*
    --    tiene >= 4 fuentes de frontera y sus hijas dependen de la fuente.
    FOR r IN
        SELECT e.id, e.nombre,
               (SELECT count(DISTINCT fuente_id) FROM geo.entidad_frontera f WHERE f.entidad_id = e.id) AS n_fuentes,
               (SELECT count(*) FROM geo.entidad_frontera f WHERE f.entidad_id = e.id AND NOT (lower_inf(f.vigencia) AND upper_inf(f.vigencia))) AS n_con_tiempo,
               (SELECT string_agg(fuente_id || '=' || n, ', ' ORDER BY fuente_id) FROM (
                    SELECT fuente_id, count(*) AS n FROM geo.entidad_jerarquia j WHERE j.padre_id = e.id AND j.tipo = 'contiene' GROUP BY 1) h) AS hijas
          FROM geo.nacion n JOIN geo.entidad e ON e.entity_id = n.entity_id WHERE n.deleted_at IS NULL
    LOOP
        IF r.n_fuentes < 4 THEN RAISE EXCEPTION '% tiene solo % fuentes de frontera', r.nombre, r.n_fuentes; END IF;
        IF r.n_con_tiempo < 2 THEN RAISE EXCEPTION '% no tiene dos fronteras con vigencia distinta', r.nombre; END IF;
        IF (SELECT count(*) FROM (SELECT fuente_id FROM geo.entidad_jerarquia j WHERE j.padre_id = r.id AND j.tipo = 'contiene' GROUP BY 1) x) < 3 THEN
            RAISE EXCEPTION '% no tiene hijas por tres fuentes: %', r.nombre, r.hijas;
        END IF;
        RAISE NOTICE 'ok  % : % fuentes de frontera, % con vigencia acotada; hijas %', r.nombre, r.n_fuentes, r.n_con_tiempo, r.hijas;
    END LOOP;

    -- 8. Jerarquia: sin bucles (padre<>hijo lo impone el CHECK) y sin huerfanos en la
    --    cadena espanola: todo municipio, seccion, mesa y asentamiento tiene padre.
    FOR r IN SELECT o FROM (VALUES ('geo.comunidad_autonoma'), ('geo.provincia'), ('geo.municipio'),
                                   ('geo.seccion_censal'), ('geo.mesa_electoral'), ('geo.entidad_poblacion')) v(o)
    LOOP
        SELECT count(*) INTO n_src FROM geo.entidad e
         WHERE e.origen_modelo = r.o AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j WHERE j.hijo_id = e.id AND j.tipo = 'contiene');
        IF n_src <> 0 THEN RAISE EXCEPTION '% entidades de % sin padre', n_src, r.o; END IF;
    END LOOP;
    SELECT count(*) INTO n_src FROM world.admin_area a WHERE (a.country_id IS NOT NULL OR a.parent_id IS NOT NULL)
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j JOIN geo.entidad_codigo k ON k.entidad_id = j.hijo_id
                        WHERE k.esquema = a.source_id AND k.codigo = a.source_code AND j.fuente_id = a.source_id);
    IF n_src <> 0 THEN RAISE EXCEPTION '% admin_area con pais o padre y sin arista', n_src; END IF;
    -- Las divisiones sin pais ni padre (Kosovo, zonas disputadas, bases) son entidades
    -- SIN arista a proposito: se cuentan, no se esconden.
    SELECT count(*) INTO n_src FROM world.admin_area a WHERE a.country_id IS NULL AND a.parent_id IS NULL;
    RAISE NOTICE 'ok  % divisiones sin pais resuelto entran como entidades sin padre', n_src;
    -- Una division de nivel >= 2 cuelga de su padre real (parent_id), nunca del pais (131).
    SELECT count(*) INTO n_src FROM world.admin_area a
      JOIN geo.entidad_codigo k ON k.esquema = a.source_id AND k.codigo = a.source_code
      JOIN geo.entidad_jerarquia j ON j.hijo_id = k.entidad_id AND j.tipo = 'contiene' AND j.fuente_id = a.source_id
      JOIN geo.entidad p ON p.id = j.padre_id
     WHERE a.level >= 2 AND a.parent_id IS NOT NULL AND p.origen_modelo = 'world.country';
    IF n_src <> 0 THEN RAISE EXCEPTION '% divisiones de nivel >= 2 cuelgan del pais en vez de su padre', n_src; END IF;
    RAISE NOTICE 'ok  jerarquia: % aristas, ningun huerfano en la cadena de geo.* ni en admin_area', (SELECT count(*) FROM geo.entidad_jerarquia);

    -- 9. nivel_local: la raiz de geo.* tiene sus 5 etiquetas.
    SELECT count(*) INTO n_src FROM geo.nivel_local;
    IF n_src < 5 THEN RAISE EXCEPTION 'nivel_local tiene % filas (esperadas >= 5)', n_src; END IF;
    RAISE NOTICE 'ok  nivel_local: % etiquetas', n_src;

    RAISE NOTICE 'TOTAL geo.entidad = %', (SELECT count(*) FROM geo.entidad);
END $$;

-- ══════════════════════════ Fase 2 (082): los datos apuntan a la entidad ═══════
DO $$
DECLARE n bigint; r record; raiz bigint;
BEGIN
    IF to_regclass('indicadores.catalogo_entidad_serie') IS NULL THEN
        RAISE NOTICE 'fase 2 no aplicada (082): se omite';
        RETURN;
    END IF;

    SELECT count(*) INTO n FROM indicadores.observacion WHERE entidad_id IS NULL;
    IF n <> 0 THEN RAISE EXCEPTION '% observaciones sin entidad_id', n; END IF;

    -- Paridad indicador a indicador: cada indicador tiene tantas observaciones con
    -- entidad como observaciones en total (nada se ha perdido ni duplicado).
    FOR r IN
        SELECT fs.indicador, count(*) AS total, count(o.entidad_id) AS con_entidad
          FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
         GROUP BY fs.indicador HAVING count(*) <> count(o.entidad_id)
    LOOP
        RAISE EXCEPTION 'indicador %: % observaciones, % con entidad', r.indicador, r.total, r.con_entidad;
    END LOOP;

    -- "nacional" y "pais=<raiz>" son la misma entidad: sus observaciones suman bajo un id.
    -- Hasta la 105 'nacional' era una entidad fija; desde entonces lleva el codigo raiz (ES).
    SELECT COALESCE(ne.entidad_fija_id, indicadores.resolver_entidad('nacional', indicadores.codigo_raiz()))
      INTO raiz FROM indicadores.nivel_esquema ne WHERE ne.nivel = 'nacional';
    IF raiz IS NULL THEN RAISE EXCEPTION 'nivel_esquema no resuelve nacional'; END IF;
    SELECT count(*) INTO n FROM indicadores.observacion WHERE entidad_id = raiz;
    IF n <> (SELECT count(*) FROM indicadores.observacion o
              WHERE o.nivel = 'nacional'
                 OR (o.nivel = 'pais' AND o.codigo_ine IN (SELECT k.codigo FROM geo.entidad_codigo k
                                                            WHERE k.entidad_id = raiz AND k.esquema = 'iso_3166_1_alpha3'))) THEN
        RAISE EXCEPTION 'la raiz no suma nacional + pais: % observaciones', n;
    END IF;
    RAISE NOTICE 'ok  observaciones: todas con entidad; la raiz suma % (nacional + pais)', n;

    -- El trigger de doble escritura existe y la matview coincide con los pares reales.
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_observacion_entidad') THEN
        RAISE EXCEPTION 'falta el trigger trg_observacion_entidad';
    END IF;
    SELECT count(*) INTO n FROM indicadores.catalogo_entidad_serie;
    IF n <> (SELECT count(*) FROM (SELECT DISTINCT entidad_id, serie_id FROM indicadores.observacion
                                    WHERE valor IS NOT NULL AND entidad_id IS NOT NULL) x) THEN
        RAISE EXCEPTION 'catalogo_entidad_serie desfasado';
    END IF;
    RAISE NOTICE 'ok  catalogo_entidad_serie: % pares (entidad, serie)', n;
END $$;

-- ══════════════════════════ Fase 3 (083): tipos de agente, facetas, etiquetas ═══
DO $$
DECLARE n bigint; r record;
BEGIN
    IF to_regclass('meta.faceta') IS NULL THEN
        RAISE NOTICE 'fase 3 no aplicada (083): se omite';
        RETURN;
    END IF;
    SELECT count(DISTINCT objeto_id) INTO n FROM meta.faceta WHERE activo;
    IF n < 4 THEN RAISE EXCEPTION 'solo % tipos de agente con facetas', n; END IF;
    IF NOT EXISTS (SELECT 1 FROM meta.faceta f JOIN meta.objeto o ON o.id = f.objeto_id
                    WHERE o.clave = 'entidad' AND f.tipo = 'hijos') THEN
        RAISE EXCEPTION 'entidad sin faceta hijos';
    END IF;

    -- La etiqueta depende de la fuente: bajo la raiz de geo.*, la division de nivel 1
    -- se llama como diga geo.nivel para el modelo del que salen sus hijas por CADA
    -- cartografia (IGN y CGAZ -> CCAA, Natural Earth -> provincia), sin literales aqui.
    FOR r IN
        SELECT j.fuente_id, count(DISTINCT h.origen_modelo) AS modelos,
               count(DISTINCT (SELECT e.label_sing FROM geo.etiqueta_nivel(h.id, j.fuente_id) e)) AS etiquetas,
               count(*) FILTER (WHERE (SELECT e.label_sing FROM geo.etiqueta_nivel(h.id, j.fuente_id) e) IS NULL) AS sin_etiqueta
          FROM geo.nacion r0 JOIN geo.entidad re ON re.entity_id = r0.entity_id
          JOIN geo.entidad_jerarquia j ON j.padre_id = re.id AND j.tipo = 'contiene'
          JOIN geo.entidad h ON h.id = j.hijo_id
         WHERE r0.deleted_at IS NULL
         GROUP BY j.fuente_id
    LOOP
        IF r.sin_etiqueta <> 0 THEN RAISE EXCEPTION 'fuente %: % hijas de la raiz sin etiqueta', r.fuente_id, r.sin_etiqueta; END IF;
        IF r.modelos = 1 AND r.etiquetas <> 1 THEN RAISE EXCEPTION 'fuente %: % etiquetas para un solo modelo', r.fuente_id, r.etiquetas; END IF;
        RAISE NOTICE 'ok  etiquetas bajo la raiz via % : % modelo(s), % etiqueta(s)', r.fuente_id, r.modelos, r.etiquetas;
    END LOOP;
    -- Toda division cuya unidad declara level_name tiene etiqueta propia a su
    -- profundidad (131); las demas caen al generico "Division de nivel N" (label NULL).
    SELECT count(*) INTO n FROM (
        SELECT a.id FROM world.admin_area a
          JOIN world.dataset_unit u ON u.id = a.dataset_unit_id AND u.level_name IS NOT NULL
          JOIN geo.entidad_codigo k ON k.esquema = a.source_id AND k.codigo = a.source_code
         WHERE a.country_id IS NOT NULL AND (a.level = 1 OR a.parent_id IS NOT NULL)
           AND NOT EXISTS (SELECT 1 FROM geo.etiqueta_nivel(k.entidad_id, a.source_id) x
                            WHERE x.label_sing IS NOT NULL AND x.profundidad = a.level)
         LIMIT 1000) t;
    IF n <> 0 THEN RAISE EXCEPTION '% (o mas) divisiones con level_name en su unidad y sin etiqueta propia', n; END IF;
    SELECT count(*) INTO n FROM geo.entidad e
     WHERE e.origen_modelo = 'world.admin_area'
       AND EXISTS (SELECT 1 FROM geo.etiqueta_nivel(e.id, NULL) x WHERE x.label_sing IS NULL AND x.profundidad >= 1);
    RAISE NOTICE 'ok  etiquetas: % divisiones mundiales sin nivel_local caen al generico', n;
END $$;
