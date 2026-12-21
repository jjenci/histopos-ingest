-- Medidas del mapa historico de OHM (las mismas que imprime hist-ohm-sync y su e2e).
-- Uso: docker exec -i datamaps-db psql -U datamaps -d datamaps < scripts/metricas_ohm.sql
-- Generado desde datamaps_ingest.hist_ohm.METRICAS y COMPROBACIONES: si cambian alli, regenerar.

\echo polities_ohm
SELECT count(*) FROM hist.polity p JOIN hist.assertion a ON a.id = p.assertion_id JOIN hist.source s ON s.entity_id = a.source_id WHERE s.raw_source_id = 'ohm_openhistoricalmap';

\echo lindes_ohm
SELECT count(*) FROM hist.territory_shape WHERE src_ref ~ '^(ohm_relation:|ohm:relation/)';

\echo entidades_sin_linde
SELECT count(*) FROM hist.polity p JOIN hist.assertion a ON a.id = p.assertion_id JOIN hist.source s ON s.entity_id = a.source_id WHERE s.raw_source_id = 'ohm_openhistoricalmap' AND NOT EXISTS (SELECT 1 FROM hist.v_tie t JOIN hist.v_shape_base sh ON sh.territory_id = t.territory_id WHERE t.subject_id = p.entity_id AND t.tie_type = 'sovereign_of');

\echo lindes_unknown
SELECT count(*) FROM hist.v_shape_base WHERE precision = 'unknown';

\echo polities_con_huecos
WITH s AS ( SELECT territory_id, possible, max(upper(possible)) OVER (PARTITION BY territory_id ORDER BY lower(possible) ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS maxup, bool_or(upper_inf(possible)) OVER (PARTITION BY territory_id ORDER BY lower(possible) ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS abierta FROM hist.v_shape_base WHERE precision <> 'unknown' AND NOT isempty(possible)) SELECT count(DISTINCT territory_id) FROM s WHERE maxup IS NOT NULL AND NOT coalesce(abierta, false) AND lower(possible) > maxup;

\echo polities_con_huecos_lag
WITH s AS ( SELECT territory_id, lower(possible) lo, lag(upper(possible)) OVER (PARTITION BY territory_id ORDER BY lower(possible), upper(possible) NULLS LAST, id) AS prev FROM hist.v_shape_base WHERE precision <> 'unknown' AND NOT isempty(possible)) SELECT count(DISTINCT territory_id) FROM s WHERE prev IS NOT NULL AND lo > prev;

\echo nombres_primarios_duplicados
SELECT count(*) FROM (SELECT n.name FROM hist.v_name n JOIN hist.v_polity p ON p.entity_id = n.entity_id WHERE n.is_primary GROUP BY n.name HAVING count(DISTINCT n.entity_id) > 1) x;

\echo lindes_vigentes_sin_alpha3
SELECT count(*) FROM hist.v_shape_base sh JOIN hist.v_tie t ON t.territory_id = sh.territory_id AND t.tie_type = 'sovereign_of' WHERE upper_inf(sh.possible) AND sh.precision <> 'unknown' AND NOT EXISTS (SELECT 1 FROM hist.v_entity_code c WHERE c.entity_id = t.subject_id AND c.scheme = 'iso_3166_1_alpha3');

\echo modern_country_id
SELECT count(*) FROM hist.territory tr WHERE tr.modern_country_id IS NOT NULL AND EXISTS (SELECT 1 FROM hist.v_tie t WHERE t.territory_id = tr.entity_id);

\echo fronteras_hist_en_geo
SELECT count(*) FROM geo.entidad_frontera WHERE origen_modelo = 'hist.territory_shape';

\echo polities_no_estado
SELECT count(*) FROM hist.v_polity WHERE polity_kind IN ('culture', 'occupation', 'reservation', 'condominium', 'disputed_territory');

\echo lindes_editoriales
SELECT count(*) FROM hist.v_shape_base WHERE src_ref LIKE 'editorial:%';

\echo lindes_tapadas_por_editorial
SELECT count(*) FROM hist.v_shape_base sh WHERE coalesce(sh.src_ref, '') NOT LIKE 'editorial:%' AND EXISTS (SELECT 1 FROM hist.v_shape_base e WHERE e.territory_id = sh.territory_id AND e.src_ref LIKE 'editorial:%' AND e.possible && sh.possible);

\echo editoriales_redundantes
SELECT count(*) FROM hist.v_shape_base e WHERE e.src_ref LIKE 'editorial:%' AND EXISTS (SELECT 1 FROM hist.v_shape_base o WHERE o.territory_id = e.territory_id AND o.src_ref ~ '^(ohm_relation:|ohm:relation/)' AND o.possible && e.possible);

\echo editoriales_tapan_parcial
SELECT count(*) FROM hist.v_shape_base e WHERE e.src_ref LIKE 'editorial:%' AND EXISTS (SELECT 1 FROM hist.v_shape_base o WHERE o.territory_id = e.territory_id AND o.src_ref ~ '^(ohm_relation:|ohm:relation/)' AND o.possible && e.possible AND NOT e.possible @> o.possible);

\echo editoriales_sin_contribuir
SELECT count(*) FROM hist.linde_editorial WHERE ohm_estado = 'pendiente';

\echo francia_1500
SELECT string_agg(DISTINCT n.name, ' / ') FROM hist.v_shape_base s JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of' JOIN hist.v_name n ON n.entity_id = t.subject_id AND n.is_primary WHERE s.possible @> '1500-07-01'::date AND s."precision" <> 'unknown' AND n.name ~* '(reaume|royaume) de france';

\echo francia_1648
SELECT string_agg(DISTINCT n.name, ' / ') FROM hist.v_shape_base s JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of' JOIN hist.v_name n ON n.entity_id = t.subject_id AND n.is_primary WHERE s.possible @> '1648-07-01'::date AND s."precision" <> 'unknown' AND n.name ~* '(reaume|royaume) de france';

\echo otomano_1880_12_31
SELECT count(*) FROM hist.v_shape_base s JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of' JOIN hist.v_entity_code c ON c.entity_id = t.subject_id AND c.scheme = 'wikidata' AND c.code = 'Q12560' WHERE s.possible @> '1880-12-31'::date AND s."precision" <> 'unknown';

\echo japon_polities_jpn
SELECT count(DISTINCT c.entity_id) FROM hist.v_entity_code c JOIN hist.v_polity p ON p.entity_id = c.entity_id WHERE c.scheme = 'iso_3166_1_alpha3' AND c.code = 'JPN';

\echo japon_versiones
SELECT count(*) FROM hist.v_shape_base s JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of' JOIN hist.v_entity_code c ON c.entity_id = t.subject_id AND c.scheme = 'iso_3166_1_alpha3' AND c.code = 'JPN';

\echo japon_comparte_entidad_pais
SELECT count(*) FROM geo.entidad_codigo k JOIN geo.entidad e ON e.id = k.entidad_id AND e.origen_modelo = 'world.country' JOIN hist.v_entity_code c ON c.entity_id::text = k.codigo AND c.scheme = 'iso_3166_1_alpha3' AND c.code = 'JPN' WHERE k.esquema = 'hist_polity';

\echo roma_republica_100ac
SELECT count(*) FROM hist.v_shape_base s JOIN hist.v_tie t ON t.territory_id = s.territory_id AND t.tie_type = 'sovereign_of' JOIN hist.v_entity_code c ON c.entity_id = t.subject_id AND c.scheme = 'wikidata' AND c.code = 'Q17167' WHERE s.possible @> '0100-07-01 BC'::date AND s."precision" <> 'unknown';

\echo ayutthaya_entidades
SELECT count(DISTINCT p.entity_id) FROM hist.v_polity p JOIN hist.v_name n ON n.entity_id = p.entity_id AND n.is_primary AND n.name = 'อาณาจักรอยุธยา';

\echo imperio_japon_entidades
SELECT count(DISTINCT p.entity_id) FROM hist.v_polity p JOIN hist.v_name n ON n.entity_id = p.entity_id AND n.is_primary AND n.name = '大日本帝国';
