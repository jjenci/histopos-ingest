-- Explorador de Agentes · fase 1 · backfill del modelo unico (081).
--
-- Carga geo.entidad y sus tres relaciones desde los cuatro modelos viejos:
-- world.subregion/country/admin_area, geo.* por nivel, hist.polity/territory y
-- sus formas. Es IDEMPOTENTE (cada insercion lleva ON CONFLICT DO NOTHING sobre
-- la procedencia) y sobre una BD vacia no hace nada: DDL (080) y carga (081) van
-- separados para no repetir la clase de fallo de las migraciones 042/045, que
-- asertaban sobre datos que solo carga la ingesta.
--
-- Decisiones:
--   * Deduplicar Espana. Pais = world.country(ESP) + geo.nacion(ES) + hist.polity(ESP)
--     en UNA fila que conserva el uuid de geo.nacion; los uuid del historico quedan
--     como codigos `hist_polity` / `hist_territory`. Sus 20 CCAA y 52 provincias son
--     una fila cada una: las 71 admin_area espanolas se casan POR GEOMETRIA (solape
--     mutuo > 50 % sobre formas simplificadas), nunca por nombre ni por codigo.
--   * El puente historico<->actual es hist.entity_code (iso_3166_1_alpha3): la
--     polity mas reciente con el alpha-3 del pais es el mismo sujeto.
--   * Las fronteras se COPIAN (no se referencian): es el precio del strangler y
--     desaparece en la fase 5, cuando se borren las tablas de origen.
--   * No entran las 546.041 `mesa` ni las 16.251 `municipio` huerfanas de
--     public.entities: el censo sale de las tablas propietarias. Tampoco las filas
--     tipo='Municipio' del nomenclator, que son el municipio repetido como punto.
--   * `fuente_id` de la cadena espanola: la que declara geo.nivel.geom_source_id
--     (IGN para nacion..municipio, INE para secciones, nomenclator para entidades)
--     y mir_infoelectoral_resultados para las mesas, que no tienen geometria.

-- ───────────────────────── 1. Regiones y subregiones (UN M49) ──────────────────

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT gen_random_uuid(), 'agrupacion',
       COALESCE(r.region_es, r.region_en, r.region_code::text),
       'world.region', r.region_code::text
  FROM (SELECT DISTINCT region_code, region_es, region_en
          FROM world.subregion WHERE region_code IS NOT NULL) r
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT gen_random_uuid(), 'agrupacion',
       COALESCE(s.name_es, s.name_en, s.code::text),
       'world.subregion', s.code::text
  FROM world.subregion s
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
SELECT e.id, 'un_m49', e.codigo_legacy, true
  FROM geo.entidad e
 WHERE e.origen_modelo IN ('world.region', 'world.subregion')
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT r.id, s.id, 'contiene', 'un_m49'
  FROM world.subregion w
  JOIN geo.entidad s ON s.origen_modelo = 'world.subregion' AND s.codigo_legacy = w.code::text
  JOIN geo.entidad r ON r.origen_modelo = 'world.region'    AND r.codigo_legacy = w.region_code::text
ON CONFLICT DO NOTHING;

-- ───────────────────────── 2. Paises: world.country ⊕ geo.nacion ⊕ hist.polity ──

-- La polity historica que ES el pais actual: la mas reciente con su alpha-3.
CREATE TEMP TABLE tmp_pais_hist AS
SELECT c.id AS country_id, h.entity_id AS polity_id, h.possible
  FROM world.country c
  JOIN LATERAL (
        SELECT p.entity_id, p.possible
          FROM hist.entity_code ec
          JOIN hist.polity p ON p.entity_id = ec.entity_id
         WHERE ec.scheme = 'iso_3166_1_alpha3' AND ec.code = c.iso_a3::text
         ORDER BY upper_inf(p.possible) DESC, upper(p.possible) DESC NULLS FIRST
         LIMIT 1) h ON true;

INSERT INTO geo.entidad (entity_id, tipo, nombre, vigencia, origen_modelo, codigo_legacy)
SELECT COALESCE(n.entity_id, h.polity_id, gen_random_uuid()),
       'territorio',
       COALESCE(c.name_es, c.name_en, c.iso_a3::text),
       CASE WHEN h.possible IS NULL OR isempty(h.possible) THEN '(,)'::daterange ELSE h.possible END,
       'world.country', c.id::text
  FROM world.country c
  LEFT JOIN geo.nacion n ON n.codigo_iso::text = c.iso_a2::text AND n.deleted_at IS NULL
  LEFT JOIN tmp_pais_hist h ON h.country_id = c.id
ON CONFLICT DO NOTHING;

-- Naciones de geo.* sin pais en world.country (hoy ninguna): entran igual.
INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT COALESCE(n.entity_id, gen_random_uuid()), 'territorio', n.nombre, 'geo.nacion', n.id::text
  FROM geo.nacion n
 WHERE n.deleted_at IS NULL
   AND NOT EXISTS (SELECT 1 FROM geo.entidad e WHERE e.entity_id = n.entity_id)
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
SELECT e.id, x.esquema, x.codigo, x.esquema = 'iso_3166_1_alpha3'
  FROM geo.entidad e
  JOIN world.country c ON e.origen_modelo = 'world.country' AND e.codigo_legacy = c.id::text
  CROSS JOIN LATERAL (VALUES ('iso_3166_1_alpha3',  c.iso_a3::text),
                             ('iso_3166_1_alpha2',  c.iso_a2::text),
                             ('iso_3166_1_numeric', c.iso_num::text)) AS x(esquema, codigo)
 WHERE x.codigo IS NOT NULL AND btrim(x.codigo) <> ''
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
SELECT e.id, 'iso_3166_1_alpha2', n.codigo_iso::text, true
  FROM geo.entidad e
  JOIN geo.nacion n ON e.origen_modelo = 'geo.nacion' AND e.codigo_legacy = n.id::text
 WHERE n.codigo_iso IS NOT NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT s.id, e.id, 'contiene', 'un_m49'
  FROM geo.entidad e
  JOIN world.country c ON e.origen_modelo = 'world.country' AND e.codigo_legacy = c.id::text
  JOIN geo.entidad s ON s.origen_modelo = 'world.subregion' AND s.codigo_legacy = c.subregion_code::text
ON CONFLICT DO NOTHING;

-- ───────────────────────── 3. Polities historicas que no son un pais actual ──

INSERT INTO geo.entidad (entity_id, tipo, nombre, vigencia, origen_modelo, codigo_legacy)
SELECT p.entity_id, 'territorio',
       COALESCE(nm.name, 'hist:' || p.entity_id::text),
       CASE WHEN p.possible IS NULL OR isempty(p.possible) THEN '(,)'::daterange ELSE p.possible END,
       'hist.polity', p.entity_id::text
  FROM hist.polity p
  LEFT JOIN LATERAL (
        SELECT n.name FROM hist.entity_name n
         WHERE n.entity_id = p.entity_id
         ORDER BY n.is_primary DESC, (n.name ~ '^[A-Za-z]') DESC, n.name
         LIMIT 1) nm ON true
 WHERE NOT EXISTS (SELECT 1 FROM tmp_pais_hist h WHERE h.polity_id = p.entity_id)
ON CONFLICT DO NOTHING;

-- Mapa polity/territory -> entidad (la del pais actual si lo hay, si no la propia).
CREATE TEMP TABLE tmp_hist AS
SELECT p.entity_id AS polity_id, t.territory_id, COALESCE(ce.id, pe.id) AS entidad_id
  FROM hist.polity p
  LEFT JOIN hist.tie t ON t.subject_id = p.entity_id AND t.tie_type = 'sovereign_of'
  LEFT JOIN tmp_pais_hist h ON h.polity_id = p.entity_id
  LEFT JOIN geo.entidad ce ON ce.origen_modelo = 'world.country' AND ce.codigo_legacy = h.country_id::text
  LEFT JOIN geo.entidad pe ON pe.entity_id = p.entity_id;

INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
SELECT m.entidad_id, 'hist_polity', m.polity_id::text, false, '(,)'::daterange
  FROM tmp_hist m WHERE m.entidad_id IS NOT NULL
UNION ALL
SELECT m.entidad_id, 'hist_territory', m.territory_id::text, false, '(,)'::daterange
  FROM tmp_hist m WHERE m.entidad_id IS NOT NULL AND m.territory_id IS NOT NULL
UNION ALL
-- wikidata, ohm_relation, iso_3166_3 y, para las que no son pais actual, sus
-- alpha-2/3 con la vigencia de la polity (dos 'YUG' que no coexisten).
SELECT m.entidad_id, ec.scheme, ec.code, false,
       CASE WHEN ec.scheme LIKE 'iso_3166_1%'
                 AND p.possible IS NOT NULL AND NOT isempty(p.possible)
            THEN p.possible ELSE '(,)'::daterange END
  FROM tmp_hist m
  JOIN hist.entity_code ec ON ec.entity_id = m.polity_id
  JOIN hist.polity p ON p.entity_id = m.polity_id
 WHERE m.entidad_id IS NOT NULL
   AND NOT (ec.scheme IN ('iso_3166_1_alpha2', 'iso_3166_1_alpha3')
            AND EXISTS (SELECT 1 FROM tmp_pais_hist h WHERE h.polity_id = m.polity_id))
ON CONFLICT DO NOTHING;

-- ───────────────────────── 4. La cadena espanola de geo.* ─────────────────────

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT COALESCE(g.entity_id, gen_random_uuid()), 'territorio', g.nombre, 'geo.comunidad_autonoma', g.id::text
  FROM geo.comunidad_autonoma g WHERE g.deleted_at IS NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT COALESCE(g.entity_id, gen_random_uuid()), 'territorio', g.nombre, 'geo.provincia', g.id::text
  FROM geo.provincia g WHERE g.deleted_at IS NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT COALESCE(g.entity_id, gen_random_uuid()), 'territorio', g.nombre, 'geo.municipio', g.id::text
  FROM geo.municipio g WHERE g.deleted_at IS NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT COALESCE(g.entity_id, gen_random_uuid()), 'territorio',
       COALESCE(NULLIF(g.nombre, ''), 'Sección ' || g.codigo_ine::text),
       'geo.seccion_censal', g.id::text
  FROM geo.seccion_censal g WHERE g.deleted_at IS NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT COALESCE(g.entity_id, gen_random_uuid()), 'territorio',
       COALESCE(NULLIF(g.nombre, ''), 'Mesa ' || g.codigo_ine),
       'geo.mesa_electoral', g.id::text
  FROM geo.mesa_electoral g WHERE g.deleted_at IS NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT gen_random_uuid(), 'asentamiento', g.nombre, 'geo.entidad_poblacion', g.id::text
  FROM geo.entidad_poblacion g
 WHERE g.tipo IS DISTINCT FROM 'Municipio'
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
SELECT e.id, 'ine_ccaa', g.codigo::text, true
  FROM geo.entidad e JOIN geo.comunidad_autonoma g ON e.origen_modelo = 'geo.comunidad_autonoma' AND e.codigo_legacy = g.id::text
UNION ALL
SELECT e.id, 'ine_provincia', g.codigo_ine::text, true
  FROM geo.entidad e JOIN geo.provincia g ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = g.id::text
UNION ALL
SELECT e.id, 'ine_municipio', g.codigo_ine::text, true
  FROM geo.entidad e JOIN geo.municipio g ON e.origen_modelo = 'geo.municipio' AND e.codigo_legacy = g.id::text
UNION ALL
SELECT e.id, 'ine_seccion', g.codigo_ine::text, true
  FROM geo.entidad e JOIN geo.seccion_censal g ON e.origen_modelo = 'geo.seccion_censal' AND e.codigo_legacy = g.id::text
UNION ALL
SELECT e.id, 'ine_mesa', g.codigo_ine, true
  FROM geo.entidad e JOIN geo.mesa_electoral g ON e.origen_modelo = 'geo.mesa_electoral' AND e.codigo_legacy = g.id::text
UNION ALL
SELECT e.id, 'ine_entidad_poblacion', g.codigo_ine::text, true
  FROM geo.entidad e JOIN geo.entidad_poblacion g ON e.origen_modelo = 'geo.entidad_poblacion' AND e.codigo_legacy = g.id::text
ON CONFLICT DO NOTHING;

-- NUTS: codigos sobre las mismas filas (geo.nuts_region es una tabla de equivalencias).
INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
SELECT e.id, 'nuts', r.nuts_code, false
  FROM geo.nuts_region r
  JOIN geo.comunidad_autonoma g ON r.nivel = 'ccaa' AND g.codigo::text = r.codigo_ine
  JOIN geo.entidad e ON e.origen_modelo = 'geo.comunidad_autonoma' AND e.codigo_legacy = g.id::text
UNION ALL
SELECT e.id, 'nuts', r.nuts_code, false
  FROM geo.nuts_region r
  JOIN geo.provincia g ON r.nivel = 'provincia' AND g.codigo_ine::text = r.codigo_ine
  JOIN geo.entidad e ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = g.id::text
ON CONFLICT DO NOTHING;

-- Fuentes de cada eslabon: las que declara geo.nivel (las mesas no tienen geometria
-- ni fuente declarada: vienen de los ficheros del MIR).
CREATE TEMP TABLE tmp_fuente AS
SELECT COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'nacion'),    'ign_cnig_lineas_limite')     AS nacion,
       COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'ccaa'),      'ign_cnig_lineas_limite')     AS ccaa,
       COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'provincia'), 'ign_cnig_lineas_limite')     AS provincia,
       COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'municipio'), 'ign_cnig_lineas_limite')     AS municipio,
       COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'seccion'),   'ine_cartografia_seccionado') AS seccion,
       COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'mesa'),      'mir_infoelectoral_resultados') AS mesa,
       COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'entidad'),   'ign_cnig_nomenclator')       AS entidad;

-- geo.* es de un solo pais por construccion (es el modelo que se retira): su raiz
-- es la unica fila de geo.nacion.
CREATE TEMP TABLE tmp_raiz AS
SELECT e.id AS entidad_id
  FROM geo.nacion n JOIN geo.entidad e ON e.entity_id = n.entity_id
 WHERE n.deleted_at IS NULL
 ORDER BY n.id LIMIT 1;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT r.entidad_id, e.id, 'contiene', f.ccaa
  FROM tmp_raiz r, tmp_fuente f, geo.entidad e
 WHERE e.origen_modelo = 'geo.comunidad_autonoma'
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT pe.id, he.id, 'contiene', f.provincia
  FROM tmp_fuente f, geo.provincia g
  JOIN geo.entidad he ON he.origen_modelo = 'geo.provincia' AND he.codigo_legacy = g.id::text
  JOIN geo.entidad pe ON pe.origen_modelo = 'geo.comunidad_autonoma' AND pe.codigo_legacy = g.ca_id::text
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT pe.id, he.id, 'contiene', f.municipio
  FROM tmp_fuente f, geo.municipio g
  JOIN geo.entidad he ON he.origen_modelo = 'geo.municipio' AND he.codigo_legacy = g.id::text
  JOIN geo.entidad pe ON pe.origen_modelo = 'geo.provincia' AND pe.codigo_legacy = g.provincia_id::text
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT pe.id, he.id, 'contiene', f.seccion
  FROM tmp_fuente f, geo.seccion_censal g
  JOIN geo.entidad he ON he.origen_modelo = 'geo.seccion_censal' AND he.codigo_legacy = g.id::text
  JOIN geo.entidad pe ON pe.origen_modelo = 'geo.municipio' AND pe.codigo_legacy = g.municipio_id::text
ON CONFLICT DO NOTHING;

-- Mesa: cuelga de su seccion; si no la tiene (5.225 hoy), directamente del municipio.
INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT pe.id, he.id, 'contiene', f.mesa
  FROM tmp_fuente f, geo.mesa_electoral g
  JOIN geo.entidad he ON he.origen_modelo = 'geo.mesa_electoral' AND he.codigo_legacy = g.id::text
  JOIN geo.entidad pe ON pe.origen_modelo = 'geo.seccion_censal' AND pe.codigo_legacy = g.seccion_id::text
 WHERE g.seccion_id IS NOT NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT pe.id, he.id, 'contiene', f.mesa
  FROM tmp_fuente f, geo.mesa_electoral g
  JOIN geo.entidad he ON he.origen_modelo = 'geo.mesa_electoral' AND he.codigo_legacy = g.id::text
  JOIN geo.entidad pe ON pe.origen_modelo = 'geo.municipio' AND pe.codigo_legacy = g.municipio_id::text
 WHERE g.seccion_id IS NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT pe.id, he.id, 'contiene', f.entidad
  FROM tmp_fuente f, geo.entidad_poblacion g
  JOIN geo.entidad he ON he.origen_modelo = 'geo.entidad_poblacion' AND he.codigo_legacy = g.id::text
  JOIN geo.entidad pe ON pe.origen_modelo = 'geo.municipio' AND pe.codigo_legacy = g.municipio_id::text
ON CONFLICT DO NOTHING;

-- ───────────────────────── 5. Divisiones mundiales: world.admin_area ──────────

-- Las divisiones de un pais que YA tiene modelo geo.* propio se casan por geometria
-- con sus filas (CCAA o provincias): solape mutuo > 50 % sobre formas simplificadas.
-- Asi CGAZ cae sobre las CCAA y Natural Earth sobre las provincias sin que nadie
-- lo diga por su nombre.
--
-- Las formas se simplifican y validan UNA vez en tablas temporales. Hacerlo dentro
-- del LATERAL costaba 72 simplificaciones + ST_MakeValid por cada admin_area (las
-- provincias llevan detalle municipal, cientos de KB cada una): mas de 20 minutos
-- medidos, frente a segundos asi.
CREATE TEMP TABLE tmp_geo_simple AS
SELECT e.id AS entidad_id, ST_MakeValid(ST_SimplifyPreserveTopology(g.geom, 0.005)) AS geom
  FROM (SELECT entity_id, geom FROM geo.comunidad_autonoma WHERE deleted_at IS NULL AND geom IS NOT NULL
        UNION ALL
        SELECT entity_id, geom FROM geo.provincia WHERE deleted_at IS NULL AND geom IS NOT NULL) g
  JOIN geo.entidad e ON e.entity_id = g.entity_id;
CREATE INDEX ON tmp_geo_simple USING gist (geom);

CREATE TEMP TABLE tmp_aa_simple AS
SELECT a.id AS aa_id,
       ST_MakeValid(COALESCE(a.geom_simplificada, ST_SimplifyPreserveTopology(a.geom, 0.005))) AS geom
  FROM world.admin_area a
  JOIN world.country c ON c.id = a.country_id
  JOIN geo.nacion n ON n.codigo_iso::text = c.iso_a2::text AND n.deleted_at IS NULL
 WHERE a.geom IS NOT NULL;

-- Candidatos: solape mayor que la mitad de la MENOR de las dos formas (Natural Earth
-- dibuja Ceuta con 43 km2 de agua frente a los 19 del IGN: exigir la mitad de las dos
-- la dejaba sin casar). Se elige por IoU; en los empates —una comunidad uniprovincial
-- es geometricamente identica a su provincia— gana el modelo mayoritario de esa
-- cartografia entre los casos claros (CGAZ -> CCAA, Natural Earth -> provincias),
-- que se calcula, no se escribe.
CREATE TEMP TABLE tmp_aa_cand AS
SELECT a.aa_id, g.entidad_id,
       x.inter / NULLIF(ST_Area(g.geom) + ST_Area(a.geom) - x.inter, 0) AS iou
  FROM tmp_aa_simple a
  JOIN tmp_geo_simple g ON g.geom && a.geom
  CROSS JOIN LATERAL (SELECT ST_Area(ST_Intersection(g.geom, a.geom)) AS inter) x
 WHERE x.inter > 0.5 * LEAST(ST_Area(g.geom), ST_Area(a.geom));

CREATE TEMP TABLE tmp_aa_modelo AS
SELECT source_id, origen_modelo
  FROM (SELECT a.source_id, e.origen_modelo,
               row_number() OVER (PARTITION BY a.source_id ORDER BY count(*) DESC) AS rn
          FROM (SELECT c.*,
                       row_number() OVER (PARTITION BY aa_id ORDER BY iou DESC) AS rn,
                       lead(iou) OVER (PARTITION BY aa_id ORDER BY iou DESC) AS iou2
                  FROM tmp_aa_cand c) c
          JOIN world.admin_area a ON a.id = c.aa_id
          JOIN geo.entidad e ON e.id = c.entidad_id
         WHERE c.rn = 1 AND (c.iou2 IS NULL OR c.iou - c.iou2 > 0.05)
         GROUP BY a.source_id, e.origen_modelo) m
 WHERE rn = 1;

CREATE TEMP TABLE tmp_aa AS
SELECT DISTINCT ON (c.aa_id) c.aa_id, c.entidad_id
  FROM (SELECT c.*, max(iou) OVER (PARTITION BY aa_id) AS iou_max FROM tmp_aa_cand c) c
  JOIN world.admin_area a ON a.id = c.aa_id
  JOIN geo.entidad e ON e.id = c.entidad_id
  LEFT JOIN tmp_aa_modelo m ON m.source_id = a.source_id
 ORDER BY c.aa_id,
          (c.iou >= c.iou_max - 0.05) DESC,
          (e.origen_modelo = m.origen_modelo) DESC,
          c.iou DESC;

DROP TABLE tmp_aa_cand, tmp_aa_modelo;
DROP TABLE tmp_geo_simple, tmp_aa_simple;

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT gen_random_uuid(), 'territorio', COALESCE(NULLIF(a.name, ''), a.source_code), 'world.admin_area', a.id::text
  FROM world.admin_area a
 WHERE NOT EXISTS (SELECT 1 FROM tmp_aa m WHERE m.aa_id = a.id)
ON CONFLICT DO NOTHING;

CREATE TEMP TABLE tmp_aa_ent AS
SELECT aa_id, entidad_id FROM tmp_aa
UNION ALL
SELECT a.id, e.id FROM world.admin_area a
  JOIN geo.entidad e ON e.origen_modelo = 'world.admin_area' AND e.codigo_legacy = a.id::text;

INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
SELECT m.entidad_id, a.source_id, a.source_code, true
  FROM world.admin_area a JOIN tmp_aa_ent m ON m.aa_id = a.id
UNION ALL
-- iso_3166_2 solo cuando la fuente lo da y es unico (Natural Earth repite 60).
SELECT m.entidad_id, 'iso_3166_2', a.iso_3166_2, false
  FROM world.admin_area a JOIN tmp_aa_ent m ON m.aa_id = a.id
 WHERE a.iso_3166_2 IS NOT NULL AND btrim(a.iso_3166_2) <> ''
   AND a.iso_3166_2 IN (SELECT iso_3166_2 FROM world.admin_area GROUP BY 1 HAVING count(*) = 1)
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
SELECT ce.id, m.entidad_id, 'contiene', a.source_id
  FROM world.admin_area a
  JOIN tmp_aa_ent m ON m.aa_id = a.id
  JOIN geo.entidad ce ON ce.origen_modelo = 'world.country' AND ce.codigo_legacy = a.country_id::text
ON CONFLICT DO NOTHING;

-- ───────────────────────── 6. Fronteras: los tres sistemas en una tabla ────────

INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, geom_simple, origen_modelo, origen_id)
SELECT e.id, b.source_id, b.geom, b.geom_simple, 'world.country_boundary', b.country_id::text || ':' || b.source_id
  FROM world.country_boundary b
  JOIN geo.entidad e ON e.origen_modelo = 'world.country' AND e.codigo_legacy = b.country_id::text
 WHERE b.geom IS NOT NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, geom_simple, origen_modelo, origen_id)
SELECT m.entidad_id, a.source_id, a.geom, a.geom_simplificada, 'world.admin_area', a.id::text
  FROM world.admin_area a JOIN tmp_aa_ent m ON m.aa_id = a.id
 WHERE a.geom IS NOT NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, origen_modelo, origen_id)
SELECT e.id, f.nacion, g.geom, 'geo.nacion', g.id::text
  FROM tmp_fuente f, geo.nacion g JOIN geo.entidad e ON e.entity_id = g.entity_id
 WHERE g.deleted_at IS NULL AND g.geom IS NOT NULL
UNION ALL
SELECT e.id, f.ccaa, g.geom, 'geo.comunidad_autonoma', g.id::text
  FROM tmp_fuente f, geo.comunidad_autonoma g JOIN geo.entidad e ON e.origen_modelo = 'geo.comunidad_autonoma' AND e.codigo_legacy = g.id::text
 WHERE g.geom IS NOT NULL
UNION ALL
SELECT e.id, f.provincia, g.geom, 'geo.provincia', g.id::text
  FROM tmp_fuente f, geo.provincia g JOIN geo.entidad e ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = g.id::text
 WHERE g.geom IS NOT NULL
UNION ALL
SELECT e.id, f.municipio, g.geom, 'geo.municipio', g.id::text
  FROM tmp_fuente f, geo.municipio g JOIN geo.entidad e ON e.origen_modelo = 'geo.municipio' AND e.codigo_legacy = g.id::text
 WHERE g.geom IS NOT NULL
UNION ALL
SELECT e.id, f.seccion, g.geom, 'geo.seccion_censal', g.id::text
  FROM tmp_fuente f, geo.seccion_censal g JOIN geo.entidad e ON e.origen_modelo = 'geo.seccion_censal' AND e.codigo_legacy = g.id::text
 WHERE g.geom IS NOT NULL
UNION ALL
SELECT e.id, f.entidad, g.geom, 'geo.entidad_poblacion', g.id::text
  FROM tmp_fuente f, geo.entidad_poblacion g JOIN geo.entidad e ON e.origen_modelo = 'geo.entidad_poblacion' AND e.codigo_legacy = g.id::text
 WHERE g.geom IS NOT NULL
ON CONFLICT DO NOTHING;

-- Historico: vigencia = possible (lo que ya consulta /api/geom con asOf),
-- vigencia_cierta = certain. El area se aserta en scripts/verify_modelo_entidad.sql.
-- Una forma con `possible` VACIO (hoy tres) no se puede situar en el tiempo y ningun
-- lector la casa con ninguna fecha: no entra, en vez de entrar como "vigente siempre".
INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, vigencia, vigencia_cierta, certeza,
                                  geom, geom_simple, origen_modelo, origen_id)
SELECT m.entidad_id, 'openhistoricalmap',
       COALESCE(s.possible, '(,)'::daterange),
       s.certain, s.certainty, s.geom_core, s.geom_simple, 'hist.territory_shape', s.id::text
  FROM hist.territory_shape s
  JOIN tmp_hist m ON m.territory_id = s.territory_id
 WHERE m.entidad_id IS NOT NULL AND s.geom_core IS NOT NULL
   AND (s.possible IS NULL OR NOT isempty(s.possible))
ON CONFLICT DO NOTHING;

-- ───────────────────────── 7. Etiquetas locales de nivel para la raiz de geo.* ──
-- Se toman de geo.nivel (depth 0..4 = CCAA, provincia, municipio, seccion, mesa),
-- que es la escalera de Espana aunque se declare global: aqui pasa a ser local.

INSERT INTO geo.nivel_local (ambito_id, profundidad_rel, label_sing, label_plur)
SELECT r.entidad_id, (n.depth + 1)::smallint, n.label_sing, n.label_plur
  FROM tmp_raiz r, geo.nivel n
 WHERE n.depth BETWEEN 0 AND 4
ON CONFLICT DO NOTHING;

-- ───────────────────────── 8. Nodos nuevos del grafo (la FK es diferida) ───────

INSERT INTO public.entities (id, entity_type)
SELECT e.entity_id, e.tipo
  FROM geo.entidad e
 WHERE NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);

DROP TABLE tmp_pais_hist, tmp_hist, tmp_fuente, tmp_raiz, tmp_aa, tmp_aa_ent;

ANALYZE geo.entidad;
ANALYZE geo.entidad_codigo;
ANALYZE geo.entidad_jerarquia;
ANALYZE geo.entidad_frontera;
ANALYZE geo.nivel_local;
