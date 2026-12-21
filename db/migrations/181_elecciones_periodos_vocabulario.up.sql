-- 181 · Las elecciones como periodos y el vocabulario electoral como dato (fase 5 de la
-- generalización, I4).
--
-- POR QUÉ. La app lleva en ficheros TypeScript cosas que son datos: el orden de las jurisdicciones
-- en el selector y el rótulo de cada cámara española (`lib/core/eleccion.ts`, ELL-36), los rótulos
-- de los tiers de Alemania e Italia (ELL-38), los nombres de los sistemas, de los métodos de reparto
-- y de los ámbitos de barrera, y cuáles sabe repartir el motor (ELL-39), la regla «el Congreso pinta
-- el color de la BD tal cual» (ELL-68) y un catálogo curado de colores de partido de las elecciones
-- de fuera (`lib/core/coloresPartido.ts`, ELL-67). Aquí pasan a la BD **con los mismos valores que
-- tiene hoy el código**, y una vista presenta cada elección como un periodo con todo lo que la app
-- necesita saber de ella. Es aditivo y no tiene lector todavía: lo leerán los pasos de la app que
-- borren sus literales (P3a, P5, P10). Nada cambia a la vista.
--
-- QUÉ AÑADE.
--   elections.jurisdiccion.orden          NUEVA. Puesto en el selector (1 = primero). NULL = detrás
--       de las que lo tienen, por su rótulo en el idioma de la página (hoy: las de fuera, que en
--       español van «Alemania, Chequia…» y en inglés «Czechia, France…»: no caben en un número).
--   elections.jurisdiccion.rotulo_camara  NUEVA. El nombre de la cámara que se enseña. NULL = el
--       `nombre_camara` de la BD (hoy, las de fuera). El inglés va en meta.traduccion (ámbito
--       `jurisdiccion`, campo `rotulo_camara`).
--   elections.jurisdiccion.color_partido  NUEVA, NOT NULL DEFAULT 'curado'. Con qué regla se pinta un
--       partido en las elecciones de la jurisdicción:
--         bd      el color_hex de la BD tal cual, también el gris de relleno #888888 (hoy, ES-CD);
--         curado  el color_hex si no es un relleno; si lo es, el del catálogo curado
--                 (color_partido_curado); si tampoco, un color determinista que calcula la app (hoy,
--                 todas las demás, también Senado, europeas y municipales).
--       Decidir si los grises del Congreso reciben color es del dueño (D-6): esta migración no lo hace.
--   elections.jurisdiccion_tier  NUEVA. Rótulo de cada tier de una jurisdicción (hoy DE-BT e IT-CD).
--       Sin fila: el rótulo genérico de la app («Distritos», «Listas»). Inglés en meta.traduccion
--       (ámbito `jurisdiccion_tier`, clave `<jurisdiccion>/<tier>`).
--   elections.vocabulario  NUEVA. Los valores de `sistema`, `metodo` y `umbral_ambito` con su rótulo,
--       su orden y, en los métodos, si el motor de reparto de la app lo implementa (`motor`). Inglés
--       en meta.traduccion (ámbito `vocabulario`, clave `<tipo>/<clave>`). Los rótulos de
--       `umbral_ambito` llevan `{pct}` (la barrera ya formateada), como los textos de la app.
--   CHECK de regla_reparto.metodo y circunscripcion.metodo: los 19 métodos del vocabulario (los 11
--       que implementa el motor y los 8 que no). Hasta hoy eran 11, 3 de ellos del motor: entran
--       los 8 métodos del motor que faltaban (sainte_lague_mod, imperiali, danish, adams,
--       huntington_hill, droop, hagenbach_bischoff, imperiali_quota). Los valores de hoy (dhondt,
--       voto_limitado) lo cumplen.
--   elections.color_partido_curado  NUEVA. El catálogo curado de `coloresPartido.ts`, por
--       jurisdicción y sigla. Dueño: `ingest/catalogs/colores_partido.csv`, que carga
--       `colores-partido-load` (la migración no siembra filas: el CSV es la única copia). Nunca
--       toca elections.partido.color_hex.
--   elections.v_eleccion_periodo  NUEVA. Una fila por elección no borrada: lo que sirve hoy
--       /api/elections (getElecciones de la app, con el mismo valor en cada columna común) y lo que
--       necesitará /api/catalogo: rótulo y orden de la cámara, rótulos de los tiers, niveles (de
--       v_eleccion_niveles), regla vigente en la fecha, regla de color, fuente e índice de procedencia.
--   elections.v_partido  NUEVA. Por jurisdicción y partido canónico, el color con el que la app lo
--       pinta hoy en las elecciones de esa jurisdicción (NULL = el determinista de la app).
--   GRANT SELECT a app_web de las tres tablas y las dos vistas.
--
-- SEMILLAS. Orden, rótulo y regla de color de las 9 jurisdicciones y los tiers de DE-BT e IT-CD,
-- con UPDATE/INSERT sobre las filas que existan (sobre el baseline vacío no hacen nada; el mismo
-- bloque va en scripts/sembrar_jurisdicciones.sql para una BD reconstruida). El vocabulario no
-- depende de nada y se siembra siempre. La tabla «valor en el código → valor sembrado» está en el
-- informe del paso.
--
-- QUÉ NO HACE. No cambia ningún dato que exista (ni un color_hex, ni una regla de reparto: las de
-- PT-AR y CZ-PS siguen sin sembrar, ING-54) ni ninguna vista que lea la app.
--
-- LOCKS. golang-migrate manda el fichero en una transacción y cada lock dura hasta el COMMIT. Lo que
-- no frena las lecturas de la web va antes: el vocabulario y las dos tablas nuevas (sus FK toman
-- SHARE ROW EXCLUSIVE de jurisdiccion; crear una tabla cuesta ~0,3 s de disco en el PC). Después, de
-- una vez y sin hacer cola delante de las lecturas de la web (NOWAIT y reintentos cada 50 ms, hasta
-- 30 s): ACCESS EXCLUSIVE sobre jurisdiccion, regla_reparto y circunscripcion (los ALTER TABLE). Lo
-- que sigue son 9 filas de jurisdicción, 4 de tiers, la validación de dos CHECK (4 y ~520 filas) y
-- dos vistas. Medido en la BD del PC (ensayo con ROLLBACK, 2026-12-06, en la 180): ver el informe.

-- ── 1. El vocabulario (no lo lee nadie todavía: sin locks de tablas de la web) ────────────────────
CREATE TABLE elections.vocabulario (
    tipo    text     NOT NULL CHECK (tipo IN ('sistema', 'metodo', 'umbral_ambito')),
    clave   text     NOT NULL CHECK (clave ~ '^[a-z][a-z0-9_]*$'),
    rotulo  text     NOT NULL CHECK (btrim(rotulo) <> ''),
    -- Solo en los métodos: el motor de reparto de la app lo implementa.
    motor   boolean  NOT NULL DEFAULT false,
    orden   smallint NOT NULL CHECK (orden > 0),
    PRIMARY KEY (tipo, clave),
    CONSTRAINT vocabulario_orden_key UNIQUE (tipo, orden),
    CONSTRAINT vocabulario_motor_check CHECK (tipo = 'metodo' OR NOT motor)
);

COMMENT ON TABLE elections.vocabulario IS
    'Vocabulario electoral (181): sistemas (jurisdiccion.sistema), metodos de reparto '
    '(regla_reparto.metodo, circunscripcion.metodo) y ambitos de barrera (regla_reparto.umbral_ambito), '
    'con su rotulo en espanol y su orden. Ingles en meta.traduccion (ambito vocabulario, clave '
    '<tipo>/<clave>, campo rotulo).';
COMMENT ON COLUMN elections.vocabulario.motor IS
    'Solo en tipo = metodo: el motor de reparto de la app lo implementa (se puede simular).';
COMMENT ON COLUMN elections.vocabulario.rotulo IS
    'Rotulo en espanol. En umbral_ambito lleva {pct}, la barrera ya formateada ("barrera {pct} nacional").';

INSERT INTO elections.vocabulario (tipo, clave, rotulo, motor, orden) VALUES
    -- Sistemas: SISTEMAS de lib/core/eleccion.ts, en su orden; irv y stv no tienen rótulo en la
    -- app (etiquetaSistema enseña la clave).
    ('sistema', 'lista_pr',      'representación proporcional por listas', false, 1),
    ('sistema', 'mmp',           'sistema mixto proporcional (MMP)',       false, 2),
    ('sistema', 'dos_vueltas',   'mayoritario a dos vueltas',              false, 3),
    ('sistema', 'mixto',         'sistema mixto',                          false, 4),
    ('sistema', 'fptp',          'mayoritario a una vuelta',               false, 5),
    ('sistema', 'voto_limitado', 'voto limitado',                          false, 6),
    ('sistema', 'irv',           'irv',                                    false, 7),
    ('sistema', 'stv',           'stv',                                    false, 8),
    -- Métodos del motor: APPORTION_METHODS de lib/dominios/electoral/motor/apportion.ts, en el
    -- orden del selector de Reparto y Escenarios, con el rótulo de etiquetaMetodo del panel.
    ('metodo', 'dhondt',             'D''Hondt',             true,  1),
    ('metodo', 'sainte_lague',       'Sainte-Laguë',         true,  2),
    ('metodo', 'sainte_lague_mod',   'Sainte-Laguë mod.',    true,  3),
    ('metodo', 'imperiali',          'Imperiali (divisor)',  true,  4),
    ('metodo', 'danish',             'Danés',                true,  5),
    ('metodo', 'adams',              'Adams',                true,  6),
    ('metodo', 'huntington_hill',    'Huntington-Hill',      true,  7),
    ('metodo', 'hare',               'Hare (resto mayor)',   true,  8),
    ('metodo', 'droop',              'Droop',                true,  9),
    ('metodo', 'hagenbach_bischoff', 'Hagenbach-Bischoff',   true,  10),
    ('metodo', 'imperiali_quota',    'Imperiali (cuota)',    true,  11),
    -- Métodos que el motor no implementa: los del CHECK de la 156, con el rótulo de etiquetaMetodo
    -- de lib/core/eleccion.ts (el del sistema con mayúscula inicial si no tiene uno propio).
    ('metodo', 'voto_limitado',            'Voto limitado',                    false, 12),
    ('metodo', 'mayoritario_plurinominal', 'Mayoritario plurinominal',         false, 13),
    ('metodo', 'fptp',                     'Mayoritario a una vuelta',         false, 14),
    ('metodo', 'dos_vueltas',              'Mayoritario a dos vueltas',        false, 15),
    ('metodo', 'mmp',                      'Sistema mixto proporcional (MMP)', false, 16),
    ('metodo', 'mixto',                    'Sistema mixto',                    false, 17),
    ('metodo', 'stv',                      'Stv',                              false, 18),
    ('metodo', 'irv',                      'Irv',                              false, 19),
    -- Ámbitos de barrera: resumenRegla de lib/core/eleccion.ts.
    ('umbral_ambito', 'circunscripcion', 'barrera {pct} por circunscripción', false, 1),
    ('umbral_ambito', 'nacional',        'barrera {pct} nacional',            false, 2),
    ('umbral_ambito', 'regional',        'barrera {pct} regional',            false, 3)
ON CONFLICT (tipo, clave) DO NOTHING;

-- ── 2. Las tablas nuevas que cuelgan de la jurisdicción ─────────────────────────────────
-- Antes de los locks: crear una tabla cuesta ~0,3 s de disco en el PC, y la FK solo toma
-- SHARE ROW EXCLUSIVE de jurisdiccion (frena escrituras, no las lecturas de la web).
CREATE TABLE elections.jurisdiccion_tier (
    jurisdiccion_id text     NOT NULL REFERENCES elections.jurisdiccion(id) ON DELETE CASCADE,
    tier            smallint NOT NULL CHECK (tier IN (1, 2)),
    rotulo          text     NOT NULL CHECK (btrim(rotulo) <> ''),
    PRIMARY KEY (jurisdiccion_id, tier)
);

COMMENT ON TABLE elections.jurisdiccion_tier IS
    'Rotulo de cada tier de una jurisdiccion (181): los terminos de su sistema (Erststimme, '
    'Uninominale…). Sin fila, el generico de la app. Ingles en meta.traduccion (ambito '
    'jurisdiccion_tier, clave <jurisdiccion>/<tier>, campo rotulo).';

CREATE TABLE elections.color_partido_curado (
    jurisdiccion_id text NOT NULL REFERENCES elections.jurisdiccion(id) ON DELETE CASCADE,
    -- La sigla publicada dentro de su jurisdicción (la de elections.partido): «CDU» en Alemania
    -- no es nada en Portugal.
    sigla           text NOT NULL CHECK (sigla <> ''),
    color_hex       text NOT NULL CHECK (color_hex ~ '^#[0-9A-Fa-f]{6}$'),
    PRIMARY KEY (jurisdiccion_id, sigla)
);

COMMENT ON TABLE elections.color_partido_curado IS
    'Colores curados de partido por jurisdiccion y sigla (181), para las jurisdicciones con '
    'color_partido = curado cuyo partido no tiene color propio. Dueno: '
    'ingest/catalogs/colores_partido.csv (colores-partido-load). No toca elections.partido.color_hex.';

-- ── 3. Los locks, de una vez ───────────────────────────────────────────────────────────
DO $$
DECLARE
    intento int := 0;
    v_lock_timeout text := current_setting('lock_timeout');
BEGIN
    LOOP
        BEGIN
            PERFORM set_config('lock_timeout', '20ms', true);
            LOCK TABLE elections.jurisdiccion, elections.regla_reparto, elections.circunscripcion
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin los locks de la 181 tras 30 s'
                      USING HINT = 'Espera a que acaben las consultas o cargas largas y repite '
                                   '(migrate force 180; migrate up).';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
    PERFORM set_config('lock_timeout', v_lock_timeout, true);
END $$;

-- ── 4. La jurisdicción: orden, rótulo y regla de color ───────────────────────────────────
ALTER TABLE elections.jurisdiccion
    ADD COLUMN orden         smallint CHECK (orden > 0),
    ADD COLUMN rotulo_camara text CHECK (btrim(rotulo_camara) <> ''),
    ADD COLUMN color_partido text NOT NULL DEFAULT 'curado'
               CHECK (color_partido IN ('bd', 'curado'));

COMMENT ON COLUMN elections.jurisdiccion.orden IS
    'Puesto en el selector de elecciones (181). NULL = detras de las que lo tienen, por su rotulo en '
    'el idioma de la pagina.';
COMMENT ON COLUMN elections.jurisdiccion.rotulo_camara IS
    'Nombre de la camara que se ensena (181). NULL = nombre_camara. Ingles en meta.traduccion '
    '(ambito jurisdiccion, campo rotulo_camara).';
COMMENT ON COLUMN elections.jurisdiccion.color_partido IS
    'Regla de color de partido (181). bd = el color_hex de la BD tal cual (tambien el gris de relleno); '
    'curado = color_hex si no es un relleno, si no el de color_partido_curado, si no uno determinista '
    'que calcula la app. Lo aplica elections.v_partido.';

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

-- ── 5. Los métodos de reparto: los 19 del vocabulario ────────────────────────────────────
ALTER TABLE elections.regla_reparto
    DROP CONSTRAINT regla_reparto_metodo_check,
    ADD CONSTRAINT regla_reparto_metodo_check
        CHECK (metodo IN ('dhondt', 'sainte_lague', 'sainte_lague_mod', 'imperiali', 'danish',
                          'adams', 'huntington_hill', 'hare', 'droop', 'hagenbach_bischoff',
                          'imperiali_quota', 'voto_limitado', 'mayoritario_plurinominal', 'fptp',
                          'dos_vueltas', 'mmp', 'mixto', 'stv', 'irv'));

ALTER TABLE elections.circunscripcion
    DROP CONSTRAINT circunscripcion_metodo_check,
    ADD CONSTRAINT circunscripcion_metodo_check
        CHECK (metodo IN ('dhondt', 'sainte_lague', 'sainte_lague_mod', 'imperiali', 'danish',
                          'adams', 'huntington_hill', 'hare', 'droop', 'hagenbach_bischoff',
                          'imperiali_quota', 'voto_limitado', 'mayoritario_plurinominal', 'fptp',
                          'dos_vueltas', 'mmp', 'mixto', 'stv', 'irv'));

COMMENT ON COLUMN elections.regla_reparto.metodo IS
    'Metodo de reparto: uno de elections.vocabulario (tipo metodo; motor = lo implementa la app). El '
    'CHECK y el vocabulario van juntos (181; test_elecciones_periodos.py lo vigila).';

-- ── 6. Las elecciones como periodos ──────────────────────────────────────────────────────
-- Las columnas de getElecciones (web/lib/queries.ts, COLUMNAS_ELECCION y reglasDeElecciones) salen
-- con el mismo valor; `fecha` es date (la app la pide como texto) y `tiers` no supone ARRAY[1] si
-- la elección no tiene circunscripciones (NULL: la app entiende un tier).
CREATE VIEW elections.v_eleccion_periodo AS
SELECT e.id,
       e.tipo,
       e.fecha,
       e.denominacion,
       e.jurisdiccion_id,
       (SELECT c.codigo FROM geo.entidad_codigo c
         WHERE c.entidad_id = j.entidad_id AND c.esquema = 'iso_3166_1_alpha2'
         ORDER BY c.primario DESC LIMIT 1)                       AS pais,
       (SELECT c.codigo FROM geo.entidad_codigo c
         WHERE c.entidad_id = j.entidad_id AND c.esquema = 'iso_3166_1_alpha3'
         ORDER BY c.primario DESC LIMIT 1)                       AS pais_iso3,
       CASE WHEN j.entidad_id IS NOT NULL THEN 'id:' || j.entidad_id END AS pais_clave,
       e.vueltas::int                                            AS vueltas,
       e.escanos_totales::int                                    AS escanos_totales,
       (SELECT array_agg(DISTINCT ci.tier::int ORDER BY ci.tier::int)
          FROM elections.circunscripcion ci WHERE ci.eleccion_id = e.id) AS tiers,
       j.sistema,
       j.nombre_camara                                           AS camara,
       COALESCE(j.rotulo_camara, j.nombre_camara)                AS rotulo_camara,
       j.orden,
       (SELECT jsonb_object_agg(jt.tier::text, jt.rotulo ORDER BY jt.tier)
          FROM elections.jurisdiccion_tier jt
         WHERE jt.jurisdiccion_id = e.jurisdiccion_id)           AS tiers_rotulo,
       (SELECT jsonb_agg(jsonb_build_object('nivel', n.nivel, 'esquema', n.esquema, 'tier', n.tier,
                                            'circunscripcion', n.circunscripcion,
                                            'origen', n.origen, 'agregada', n.agregada)
                         ORDER BY n.tier, n.prioridad NULLS LAST, n.nivel)
          FROM elections.v_eleccion_niveles n
         WHERE n.eleccion_id = e.id)                             AS niveles,
       -- La regla vigente en la fecha (la de vigente_desde más reciente si se solapan), con la
       -- forma de `regla` en /api/elections; NULL si la jurisdicción no la declara.
       CASE WHEN r.metodo IS NOT NULL THEN
            jsonb_build_object('metodo', r.metodo, 'umbral_pct', r.umbral_pct::float8,
                               'umbral_ambito', r.umbral_ambito,
                               'magnitud_origen', r.magnitud_origen)
       END                                                       AS regla,
       r.umbral_base                                             AS regla_umbral_base,
       r.vigente_desde                                           AS regla_vigente_desde,
       j.color_partido,
       e.source_id                                               AS fuente,
       -- El índice de procedencia por el que se llegó a la fuente (119), si la fuente figura en él.
       (SELECT jf.indice_source_id FROM elections.jurisdiccion_fuente jf
         WHERE jf.source_id = e.source_id AND jf.jurisdiccion_id = e.jurisdiccion_id
         ORDER BY jf.id LIMIT 1)                                 AS fuente_indice
  FROM elections.eleccion e
  LEFT JOIN elections.jurisdiccion j ON j.id = e.jurisdiccion_id
  LEFT JOIN LATERAL (
        SELECT rr.metodo, rr.umbral_pct, rr.umbral_ambito, rr.umbral_base, rr.magnitud_origen,
               rr.vigente_desde
          FROM elections.regla_reparto rr
         WHERE rr.jurisdiccion_id = e.jurisdiccion_id
           AND e.fecha >= rr.vigente_desde
           AND (rr.vigente_hasta IS NULL OR e.fecha < rr.vigente_hasta)
         ORDER BY rr.vigente_desde DESC
         LIMIT 1
       ) r ON true
 WHERE e.deleted_at IS NULL;

COMMENT ON VIEW elections.v_eleccion_periodo IS
    'Cada eleccion no borrada como periodo de su jurisdiccion (181): lo que sirve /api/elections '
    '(mismos valores) y lo que necesita el catalogo electoral: rotulo y orden de la camara, rotulos '
    'de los tiers (jsonb tier -> rotulo), niveles (v_eleccion_niveles, jsonb), regla vigente en la '
    'fecha (jsonb como en /api/elections, mas umbral_base y vigente_desde), regla de color, fuente e '
    'indice de procedencia. tiers = los de sus circunscripciones (NULL sin ellas). Sin orden.';

-- ── 7. Los partidos con el color que pinta la app ────────────────────────────────────────
-- Una fila por jurisdicción y partido canónico: el de cada candidatura de sus elecciones (los
-- resultados se sirven por partido canónico) y los de la propia jurisdicción (117). `color` es el
-- que pinta hoy la app en las elecciones de esa jurisdicción (lib/core/coloresPartido.ts,
-- colorPartido): con `bd`, color_hex tal cual; con `curado`, color_hex si no es un relleno (el
-- #888888 de la ingesta, o los grises de la app), si no el curado, y si no NULL (el determinista,
-- que calcula la app por hash de jurisdicción y sigla).
CREATE VIEW elections.v_partido AS
WITH pares AS (
    SELECT e.jurisdiccion_id, p.canonico_id AS partido_id
      FROM elections.candidatura c
      JOIN elections.eleccion e ON e.id = c.eleccion_id
      JOIN elections.partido p  ON p.id = c.partido_id
    UNION
    SELECT p.jurisdiccion_id, p.canonico_id
      FROM elections.partido p
     WHERE p.jurisdiccion_id IS NOT NULL
), colores AS (
    SELECT pa.jurisdiccion_id,
           p.id                  AS partido_id,
           p.sigla,
           p.nombre,
           p.color_hex::text     AS color_bd,
           CASE WHEN lower(btrim(p.color_hex)) IN ('#888888', '#888', '#e5e7eb') THEN NULL
                ELSE p.color_hex::text END AS color_propio,
           cc.color_hex          AS color_curado,
           j.color_partido       AS regla_color
      FROM pares pa
      JOIN elections.jurisdiccion j ON j.id = pa.jurisdiccion_id
      JOIN elections.partido p      ON p.id = pa.partido_id
      LEFT JOIN elections.color_partido_curado cc
        ON cc.jurisdiccion_id = pa.jurisdiccion_id AND cc.sigla = p.sigla
)
SELECT jurisdiccion_id, partido_id, sigla, nombre, color_bd, color_propio, color_curado, regla_color,
       CASE WHEN regla_color = 'bd' THEN color_bd
            ELSE COALESCE(color_propio, color_curado) END AS color,
       CASE WHEN regla_color = 'bd'      THEN 'bd'
            WHEN color_propio IS NOT NULL THEN 'propio'
            WHEN color_curado IS NOT NULL THEN 'curado'
            ELSE 'determinista' END                       AS origen_color
  FROM colores;

COMMENT ON VIEW elections.v_partido IS
    'Partidos canonicos de cada jurisdiccion (los de las candidaturas de sus elecciones y los suyos) '
    'con el color que pinta la app (181). color_bd = color_hex; color_propio = color_hex salvo los '
    'rellenos grises; color_curado = elections.color_partido_curado; color = el que se pinta segun '
    'jurisdiccion.color_partido (NULL = el determinista de la app); origen_color = de donde sale.';

-- ── 8. Permisos ──────────────────────────────────────────────────────────────────────────
GRANT SELECT ON elections.vocabulario, elections.jurisdiccion_tier, elections.color_partido_curado,
                elections.v_eleccion_periodo, elections.v_partido TO app_web;
