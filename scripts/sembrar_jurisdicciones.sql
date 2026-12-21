-- Siembra elections.jurisdiccion en una BD reconstruida desde el baseline.
--
-- La migración 117 la sembró resolviendo cada país con geo.entidad_por_codigo, y
-- por eso NO viaja en db/baseline/semillas.sql: su FK NOT NULL a geo.entidad solo se
-- cumple cuando el mundo (world.* → geo.entidad) ya está cargado. Ejecútalo DESPUÉS
-- de worldgeo/scripts/push_a_datamaps.sh y ANTES de elecciones-fuentes-load o
-- ingest-elecciones. Es el INSERT de la 117 tal cual, idempotente (ON CONFLICT), y las
-- semillas de orden, rótulo, regla de color y tiers de la 181 (el mismo bloque que la migración,
-- que en una BD sin jurisdicciones no siembra nada; test_elecciones_periodos.py vigila que no se
-- separen), y la fila del Congreso de las plantillas de consulta de la 183 (test_familias_sigla.py).
-- Después, `colores-partido-load`.
--
--   docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -f - < scripts/sembrar_jurisdicciones.sql

INSERT INTO elections.jurisdiccion (id, entidad_id, camara, sistema, nombre_camara, poliwave_jur)
SELECT v.id, geo.entidad_por_codigo('iso_3166_1_alpha3', v.iso3), v.camara, v.sistema,
       v.nombre, v.poliwave
  FROM (VALUES
    ('ES-CD', 'ESP', 'congreso',   'lista_pr',    'Congreso de los Diputados',        'ES-GEN'),
    ('DE-BT', 'DEU', 'congreso',   'mmp',         'Bundestag',                        'DE-FED'),
    ('FR-AN', 'FRA', 'congreso',   'dos_vueltas', 'Assemblée nationale',              'FR-GEN'),
    ('IT-CD', 'ITA', 'congreso',   'mixto',       'Camera dei deputati',              'IT-GEN'),
    ('PT-AR', 'PRT', 'parlamento', 'lista_pr',    'Assembleia da República',          'PT-GEN'),
    ('CZ-PS', 'CZE', 'congreso',   'lista_pr',    'Poslanecká sněmovna',              'CZ-GEN')
  ) AS v(id, iso3, camara, sistema, nombre, poliwave)
 WHERE geo.entidad_por_codigo('iso_3166_1_alpha3', v.iso3) IS NOT NULL
    ON CONFLICT (id) DO NOTHING;

-- Si falta alguna es que la BD no tiene las entidades pais de la 081: se avisa y no
-- se sigue a ciegas, porque todo lo demas cuelga de aqui.
DO $$
DECLARE faltan text;
BEGIN
    SELECT string_agg(x, ', ') INTO faltan
      FROM unnest(ARRAY['ES-CD','DE-BT','FR-AN','IT-CD','PT-AR','CZ-PS']) AS x
     WHERE NOT EXISTS (SELECT 1 FROM elections.jurisdiccion j WHERE j.id = x);
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION 'elections.jurisdiccion: no hay entidad pais (iso_3166_1_alpha3) para %', faltan;
    END IF;
END $$;

-- >>> semillas de la jurisdicción (181): el mismo bloque en scripts/sembrar_jurisdicciones.sql
UPDATE elections.jurisdiccion j
   SET orden = v.orden, rotulo_camara = v.rotulo, color_partido = v.color
  FROM (VALUES
    ('ES-CD', 1,              'Congreso de los Diputados', 'bd'),
    ('ES-SE', 2,              'Senado',                    'curado'),
    ('ES-EP', 3,              'Parlamento Europeo',        'curado'),
    ('ES-MU', 4,              'Elecciones municipales',    'curado'),
    ('DE-BT', NULL::smallint, NULL,                        'curado'),
    ('FR-AN', NULL,           NULL,                        'curado'),
    ('IT-CD', NULL,           NULL,                        'curado'),
    ('PT-AR', NULL,           NULL,                        'curado'),
    ('CZ-PS', NULL,           NULL,                        'curado')
  ) AS v(id, orden, rotulo, color)
 WHERE j.id = v.id
   AND (j.orden, j.rotulo_camara, j.color_partido) IS DISTINCT FROM (v.orden, v.rotulo, v.color);

INSERT INTO elections.jurisdiccion_tier (jurisdiccion_id, tier, rotulo)
SELECT v.j, v.tier, v.rotulo
  FROM (VALUES
    ('DE-BT', 1, 'Erststimme · Wahlkreise'),
    ('DE-BT', 2, 'Zweitstimme · listas'),
    ('IT-CD', 1, 'Uninominale · collegi'),
    ('IT-CD', 2, 'Plurinominale · listas')
  ) AS v(j, tier, rotulo)
 WHERE EXISTS (SELECT 1 FROM elections.jurisdiccion j WHERE j.id = v.j)
ON CONFLICT (jurisdiccion_id, tier) DO NOTHING;
-- <<< semillas de la jurisdicción (181)

-- >>> semillas de las consultas (183): el mismo bloque en scripts/sembrar_jurisdicciones.sql
INSERT INTO elections.consulta_defecto (jurisdiccion_id, sigla, coaliciones, eleccion_referencia)
SELECT v.j, v.sigla, v.coaliciones::jsonb, v.ref
  FROM (VALUES
    ('ES-CD', 'PP', '{"bloqueDerecha": ["PP", "VOX"], "bloqueProgresista": ["PSOE", "SUMAR"]}',
     'generales-2019-11-10')
  ) AS v(j, sigla, coaliciones, ref)
 WHERE EXISTS (SELECT 1 FROM elections.jurisdiccion j WHERE j.id = v.j)
ON CONFLICT (jurisdiccion_id) DO NOTHING;
-- <<< semillas de las consultas (183)
