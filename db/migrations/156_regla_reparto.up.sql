-- Reglas de reparto por jurisdiccion (156).
--
-- POR QUE. La app y la simulacion asumen D'Hondt con barrera del 3 % y 350 escanos:
-- es el Congreso. El Senado no reparte por D'Hondt (voto limitado: salen los M
-- candidatos mas votados), las europeas son D'Hondt sin barrera en circunscripcion
-- unica y las municipales D'Hondt con 5 % y una magnitud que sale de la poblacion
-- (LOREG art. 179). Cada jurisdiccion declara su regla, con vigencia, y una
-- circunscripcion puede apartarse de ella (los municipios de menos de 250
-- habitantes eligen por listas abiertas, no por D'Hondt).
--
-- QUE HACE.
--   1. `elections.regla_reparto`: metodo, barrera (porcentaje, ambito y base), de
--      donde sale la magnitud y la base legal, con vigencia por fecha.
--   2. Semillas de ES-CD, ES-SE, ES-EP y ES-MU (WHERE EXISTS sobre la jurisdiccion:
--      con la BD vacia no inserta nada).
--   3. `circunscripcion` gana `metodo` (NULL = el de la regla) y `votos_por_elector`.
--   4. `v_regla_circunscripcion`: la regla efectiva de cada circunscripcion de cada
--      eleccion, la vigente en la fecha de la eleccion. Incluye el Congreso, cuyas
--      circunscripciones son las provincias (escanos_congreso), como en
--      v_resultado_circunscripcion.
--
-- Solo describe reglas. Los escanos de verdad siguen siendo los que publica la fuente.

CREATE TABLE elections.regla_reparto (
    jurisdiccion_id  text NOT NULL REFERENCES elections.jurisdiccion(id) ON DELETE CASCADE,
    vigente_desde    date NOT NULL,
    vigente_hasta    date,
    metodo           text NOT NULL
                     CHECK (metodo IN ('dhondt', 'sainte_lague', 'hare', 'voto_limitado',
                                       'mayoritario_plurinominal', 'fptp', 'dos_vueltas',
                                       'mmp', 'mixto', 'stv', 'irv')),
    -- Fraccion (0.03 = 3 %). NULL o 0 = sin barrera.
    umbral_pct       numeric(5,4) CHECK (umbral_pct >= 0 AND umbral_pct < 1),
    umbral_ambito    text CHECK (umbral_ambito IN ('circunscripcion', 'nacional', 'regional')),
    umbral_base      text NOT NULL DEFAULT 'validos' CHECK (umbral_base IN ('validos', 'emitidos')),
    -- fija = la de la ley o la circunscripcion; poblacion = sale del censo/padron
    -- (concejales, LOREG 179); fichero = la publica la fuente en cada eleccion.
    magnitud_origen  text NOT NULL CHECK (magnitud_origen IN ('fija', 'poblacion', 'fichero')),
    base_legal       text,
    PRIMARY KEY (jurisdiccion_id, vigente_desde),
    CHECK (vigente_hasta IS NULL OR vigente_hasta > vigente_desde)
);

COMMENT ON TABLE elections.regla_reparto IS
    'Como reparte escanos una jurisdiccion, con vigencia. La circunscripcion puede apartarse '
    '(circunscripcion.metodo). La vista v_regla_circunscripcion da la regla efectiva.';
COMMENT ON COLUMN elections.regla_reparto.umbral_pct IS
    'Barrera como fraccion (0.0300 = 3 %). NULL o 0 = sin barrera.';
COMMENT ON COLUMN elections.regla_reparto.magnitud_origen IS
    'fija (ley o circunscripcion) | poblacion (LOREG 179 en municipales) | fichero (la fuente la da por eleccion).';

INSERT INTO elections.regla_reparto
    (jurisdiccion_id, vigente_desde, metodo, umbral_pct, umbral_ambito, umbral_base,
     magnitud_origen, base_legal)
SELECT v.j, v.desde::date, v.metodo, v.umbral, v.ambito, 'validos', v.magnitud, v.ley
  FROM (VALUES
    ('ES-CD', '1977-06-15', 'dhondt',        0.0300, 'circunscripcion', 'fija',
     'LOREG art. 162-163 (antes RDL 20/1977): D''Hondt por provincia, 3 % de los validos de la circunscripcion'),
    ('ES-SE', '1977-06-15', 'voto_limitado', NULL,   NULL,              'fija',
     'LOREG art. 165-166: 4 senadores por provincia (3 votos), 3 en Gran Canaria, Mallorca y Tenerife (2), '
     '2 en Ceuta y Melilla (2), 1 en las demas islas (1). Salen los mas votados'),
    ('ES-EP', '1987-06-10', 'dhondt',        NULL,   NULL,              'fichero',
     'LOREG art. 214-216: circunscripcion unica, D''Hondt sin barrera. Los escanos cambian con cada ampliacion'),
    ('ES-MU', '1979-04-03', 'dhondt',        0.0500, 'circunscripcion', 'poblacion',
     'LOREG art. 179-180: concejales por poblacion, D''Hondt con 5 % de los validos del municipio. '
     'Menos de 250 habitantes: listas abiertas (art. 184)')
  ) AS v(j, desde, metodo, umbral, ambito, magnitud, ley)
 WHERE EXISTS (SELECT 1 FROM elections.jurisdiccion j WHERE j.id = v.j)
ON CONFLICT DO NOTHING;

ALTER TABLE elections.circunscripcion
    ADD COLUMN metodo text
        CHECK (metodo IN ('dhondt', 'sainte_lague', 'hare', 'voto_limitado',
                          'mayoritario_plurinominal', 'fptp', 'dos_vueltas',
                          'mmp', 'mixto', 'stv', 'irv')),
    ADD COLUMN votos_por_elector smallint CHECK (votos_por_elector > 0);

COMMENT ON COLUMN elections.circunscripcion.metodo IS
    'NULL = el metodo de la regla de la jurisdiccion. Se rellena cuando la circunscripcion se aparta '
    '(municipios de menos de 250 habitantes: mayoritario_plurinominal).';
COMMENT ON COLUMN elections.circunscripcion.votos_por_elector IS
    'Cuantos candidatos puede votar cada elector (Senado: 3, 2 o 1. Municipios de 100-250 habitantes: 4, '
    'de menos de 100: 2). NULL = un voto de lista.';

CREATE VIEW elections.v_regla_circunscripcion AS
SELECT ci.eleccion_id,
       ci.entidad_id,
       ci.tier,
       ci.escanos,
       COALESCE(ci.metodo, r.metodo) AS metodo,
       CASE WHEN ci.metodo IS NULL OR ci.metodo = r.metodo THEN r.umbral_pct END AS umbral_pct,
       CASE WHEN ci.metodo IS NULL OR ci.metodo = r.metodo THEN r.umbral_ambito END AS umbral_ambito,
       r.umbral_base,
       r.magnitud_origen,
       ci.votos_por_elector,
       e.jurisdiccion_id
  FROM elections.circunscripcion ci
  JOIN elections.eleccion e ON e.id = ci.eleccion_id
  LEFT JOIN elections.regla_reparto r
    ON r.jurisdiccion_id = e.jurisdiccion_id
   AND e.fecha >= r.vigente_desde
   AND (r.vigente_hasta IS NULL OR e.fecha < r.vigente_hasta)
UNION ALL
SELECT e.id,
       en.id,
       1::smallint,
       p.escanos_congreso::smallint,
       r.metodo,
       r.umbral_pct,
       r.umbral_ambito,
       r.umbral_base,
       r.magnitud_origen,
       NULL::smallint,
       e.jurisdiccion_id
  FROM elections.eleccion e
  JOIN geo.provincia p ON p.deleted_at IS NULL
  JOIN geo.entidad en
    ON en.origen_modelo = 'geo.provincia' AND en.codigo_legacy = p.id::text
  LEFT JOIN elections.regla_reparto r
    ON r.jurisdiccion_id = e.jurisdiccion_id
   AND e.fecha >= r.vigente_desde
   AND (r.vigente_hasta IS NULL OR e.fecha < r.vigente_hasta)
 WHERE e.jurisdiccion_id = 'ES-CD';

COMMENT ON VIEW elections.v_regla_circunscripcion IS
    'Regla efectiva de cada circunscripcion de cada eleccion: metodo (el de la circunscripcion o el de '
    'la jurisdiccion), barrera y magnitud. El Congreso entra por sus provincias (escanos_congreso).';
