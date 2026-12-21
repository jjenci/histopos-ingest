-- 183 · Las familias de siglas y los valores por defecto de las plantillas de consulta electorales
-- como dato (fase 5 de la generalización, I6).
--
-- POR QUÉ. Quedan en la app dos cosas que son datos:
--   · la regla de familias de siglas (`web/lib/clasificacion/normalize.ts`, `normalizeSigla`,
--     ELL-30): para sumar o comparar partidos entre elecciones, la app reduce cada sigla a una
--     «familia» con una forma compacta, una tabla de equivalencias exactas (PSC → PSOE, AMAIUR →
--     BILDU…) y una lista ordenada de prefijos (PODEMOS…, ERC…, IU…). De esa familia cuelgan las
--     consultas, los bloques (elections.espectro va por familia), las fusiones y las ediciones del
--     simulador;
--   · los valores por defecto de las plantillas de consulta (`web/lib/dominios/electoral/
--     plantillas.ts`): el partido «PP», las coaliciones PP + VOX y PSOE + SUMAR y las generales del
--     10 de noviembre de 2019 como elección de referencia.
-- Aquí pasan a la BD **con los mismos valores que tiene hoy el código, uno a uno**. Es aditivo y
-- no tiene lector todavía (lo leerá el paso de la app que borre sus literales): nada cambia a la
-- vista. La tabla «valor en el código → fila sembrada» está en el informe del paso.
--
-- QUÉ AÑADE.
--   elections.sigla_compacta(text)  NUEVA, IMMUTABLE. La forma compacta de `compact()`: mayúsculas
--       (con la colación ICU raíz, que hace la conversión completa de Unicode como
--       `String.prototype.toUpperCase`: «ß» → «SS»; la de libc no, y difiere entre el PC, musl, y
--       el CI, glibc), NFD, sin marcas combinantes (U+0300–U+036F) y sin puntos, espacios (los de
--       `\s` de JavaScript), apóstrofos rectos y curvos (U+2019) ni guiones.
--   elections.familia_sigla  NUEVA. La regla: una fila por entrada de EXACT (tipo `exacta`) y de
--       PREFIX (tipo `prefijo`) de normalize.ts, con su orden en el código. `jurisdiccion_id` NULL =
--       vale para todas las jurisdicciones (hoy, todas las filas: la app aplica la misma regla a
--       cualquier elección). Una fila con jurisdicción manda sobre la general de su mismo tipo.
--   elections.familia_de_sigla(sigla, jurisdiccion DEFAULT NULL)  NUEVA, STABLE. `normalizeSigla`
--       en SQL: la exacta de la forma compacta; si no hay, el primer prefijo por orden; si no, la
--       forma compacta.
--   elections.v_partido.familia  NUEVA, al final (las columnas de la 181 no cambian): la familia de
--       cada partido canónico en su jurisdicción, junto a su color.
--   elections.consulta_defecto  NUEVA. Los valores por defecto de las plantillas de consulta por
--       jurisdicción: `sigla` (el partido de «Ganadas por…», «Mayoría de…», «Sube…»), `coaliciones`
--       (jsonb plantilla → siglas: `bloqueDerecha`, `bloqueProgresista`, las claves de la app) y
--       `eleccion_referencia` (la de las plantillas cruzadas). `jurisdiccion_id` NULL = la fila por
--       defecto, la de las jurisdicciones sin fila propia. Hoy la app ofrece las mismas plantillas
--       con los mismos valores sea cual sea la elección activa (también Senado, municipales o
--       Bundestag): para reproducirlo se siembran el Congreso y la fila por defecto con los mismos
--       valores. Qué plantillas tendría otra jurisdicción lo decide el dueño (D-6).
--       `eleccion_referencia` no lleva FK: una BD sin esa elección cargada (la del CI) no se rompe, y
--       la app hoy la pide igual aunque no exista.
--   elections.v_consulta_defecto  NUEVA. Una fila por jurisdicción con sus valores (los propios o
--       los de la fila por defecto), de dónde salen y si la elección de referencia está cargada.
--   GRANT SELECT a app_web de las tablas y la vista nuevas.
--
-- SEMILLAS. La regla y la fila por defecto se siembran siempre (no dependen de nada). La fila del
-- Congreso, solo si existe la jurisdicción (sobre el baseline vacío no hace nada; el mismo bloque va
-- en scripts/sembrar_jurisdicciones.sql para una BD reconstruida, y test_familias_sigla.py vigila
-- que no se separen).
--
-- QUÉ NO HACE. No cambia ningún dato que exista (canonico_id, colores, bloques, espectro), no da
-- familias nuevas a nadie y no siembra reglas de reparto.
--
-- LOCKS. Las tablas nuevas toman SHARE ROW EXCLUSIVE de jurisdiccion por sus FK (frena escrituras,
-- no lecturas); crear cada una cuesta de 0,2 a 2,5 s de disco en el PC. El CREATE OR REPLACE de
-- v_partido (ACCESS EXCLUSIVE sobre la vista, que lee /api/catalogo?partes=partidos) va el último,
-- así que esa lectura espera milisegundos. Medido en la BD del PC (ensayo con ROLLBACK): ver el
-- informe.

-- ── 1. La forma compacta ─────────────────────────────────────────────────────────────────
CREATE FUNCTION elections.sigla_compacta(sigla text) RETURNS text
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
RETURN translate(
    regexp_replace(normalize(upper(sigla COLLATE "und-x-icu"), NFD) COLLATE "default",
                   U&'[\0300-\036F]', '', 'g'),
    -- `.`, los espacios de `\s` en JavaScript, `'`, `’` y `-`.
    U&'.\0009\000A\000B\000C\000D\0020\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000\FEFF''\2019-',
    '');

COMMENT ON FUNCTION elections.sigla_compacta(text) IS
    'Forma compacta de una sigla (183): mayusculas (ICU, conversion completa como toUpperCase de '
    'JavaScript), NFD, sin marcas combinantes y sin puntos, espacios, apostrofos ni guiones. Es '
    'compact() de web/lib/clasificacion/normalize.ts.';

-- ── 2. La regla de familias ──────────────────────────────────────────────────────────────
CREATE TABLE elections.familia_sigla (
    -- NULL = vale para todas las jurisdicciones.
    jurisdiccion_id text REFERENCES elections.jurisdiccion (id) ON DELETE CASCADE,
    tipo            text     NOT NULL CHECK (tipo IN ('exacta', 'prefijo')),
    -- La forma compacta que casa (exacta) o con la que empieza (prefijo).
    clave           text     NOT NULL CHECK (clave <> '' AND clave = elections.sigla_compacta(clave)),
    familia         text     NOT NULL CHECK (btrim(familia) <> ''),
    -- Su puesto en el código; los prefijos se prueban por orden, después de las exactas.
    orden           smallint NOT NULL CHECK (orden > 0),
    CONSTRAINT familia_sigla_clave_key UNIQUE NULLS NOT DISTINCT (jurisdiccion_id, tipo, clave),
    CONSTRAINT familia_sigla_orden_key UNIQUE NULLS NOT DISTINCT (jurisdiccion_id, tipo, orden)
);

COMMENT ON TABLE elections.familia_sigla IS
    'Regla de familias de siglas de partido (183): EXACT (tipo exacta) y PREFIX (tipo prefijo) de '
    'web/lib/clasificacion/normalize.ts, con su orden. jurisdiccion_id NULL = todas; una fila con '
    'jurisdiccion manda sobre la general de su tipo. La aplica elections.familia_de_sigla.';

-- EXACT y PREFIX de web/lib/clasificacion/normalize.ts, en su orden (líneas 24-42 y 47-67).
INSERT INTO elections.familia_sigla (jurisdiccion_id, tipo, clave, familia, orden) VALUES
    -- PSOE y federaciones
    (NULL, 'exacta', 'PSOE',        'PSOE',      1),
    (NULL, 'exacta', 'PSOEPROGR',   'PSOE',      2),
    (NULL, 'exacta', 'PSC',         'PSOE',      3),
    (NULL, 'exacta', 'PSCPSOE',     'PSOE',      4),
    (NULL, 'exacta', 'PSEEE',       'PSOE',      5),
    (NULL, 'exacta', 'PSDEG',       'PSOE',      6),
    (NULL, 'exacta', 'PSN',         'PSOE',      7),
    (NULL, 'exacta', 'PSIB',        'PSOE',      8),
    -- PP, VOX, SUMAR
    (NULL, 'exacta', 'PP',          'PP',        9),
    (NULL, 'exacta', 'VOX',         'VOX',       10),
    (NULL, 'exacta', 'SUMAR',       'SUMAR',     11),
    -- Ciudadanos, UPyD
    (NULL, 'exacta', 'CS',          'CS',        12),
    (NULL, 'exacta', 'CIUDADANOS',  'CS',        13),
    (NULL, 'exacta', 'UPYD',        'UPYD',      14),
    -- PNV
    (NULL, 'exacta', 'PNV',         'PNV',       15),
    (NULL, 'exacta', 'EAJPNV',      'PNV',       16),
    -- Coalición Canaria
    (NULL, 'exacta', 'CC',          'CC',        17),
    (NULL, 'exacta', 'CCA',         'CC',        18),
    -- Derecha foral/regional
    (NULL, 'exacta', 'UPN',         'UPN',       19),
    (NULL, 'exacta', 'NA+',         'NA+',       20),
    (NULL, 'exacta', 'NAVARRASUMA', 'NA+',       21),
    (NULL, 'exacta', 'FAC',         'FAC',       22),
    (NULL, 'exacta', 'PAR',         'PAR',       23),
    (NULL, 'exacta', 'CDS',         'CDS',       24),
    -- Izquierda / regionalistas de izquierda
    (NULL, 'exacta', 'BNG',         'BNG',       25),
    (NULL, 'exacta', 'NOS',         'BNG',       26),
    (NULL, 'exacta', 'CHA',         'CHA',       27),
    (NULL, 'exacta', 'EQUO',        'EQUO',      28),
    (NULL, 'exacta', 'EA',          'EA',        29),
    (NULL, 'exacta', 'HB',          'BILDU',     30),
    (NULL, 'exacta', 'AMAIUR',      'BILDU',     31),
    (NULL, 'exacta', 'EHBILDU',     'BILDU',     32),
    (NULL, 'exacta', 'NABAI',       'BILDU',     33),
    (NULL, 'exacta', 'GBAI',        'BILDU',     34),
    (NULL, 'exacta', 'PA',          'PA',        35),
    (NULL, 'exacta', 'PRC',         'PRC',       36),
    -- Prefijos de familia: capturan coaliciones variables.
    (NULL, 'prefijo', 'PODEMOS',      'PODEMOS',   1),
    (NULL, 'prefijo', 'ESQUERRA',     'ERC',       2),
    (NULL, 'prefijo', 'ERC',          'ERC',       3),
    (NULL, 'prefijo', 'ENCOMU',       'ECP',       4),
    (NULL, 'prefijo', 'ECP',          'ECP',       5),
    (NULL, 'prefijo', 'ENMAREA',      'ENMAREA',   6),
    (NULL, 'prefijo', 'IULV',         'IU',        7),
    (NULL, 'prefijo', 'IUUPEC',       'IU',        8),
    (NULL, 'prefijo', 'IU',           'IU',        9),
    (NULL, 'prefijo', 'MESCOMPROM',   'COMPROMIS', 10),
    (NULL, 'prefijo', 'COMPROMIS',    'COMPROMIS', 11),
    (NULL, 'prefijo', 'MASPAIS',      'MASPAIS',   12),
    (NULL, 'prefijo', 'MPAIS',        'MASPAIS',   13),
    (NULL, 'prefijo', 'ARALAR',       'BILDU',     14),
    (NULL, 'prefijo', 'CDC',          'CIU',       15),
    (NULL, 'prefijo', 'PDECAT',       'CIU',       16),
    (NULL, 'prefijo', 'CONVERGENCIA', 'CIU',       17),
    (NULL, 'prefijo', 'CIU',          'CIU',       18),
    (NULL, 'prefijo', 'CCAPNC',       'CC',        19),
    (NULL, 'prefijo', 'CCPNC',        'CC',        20),
    (NULL, 'prefijo', 'CCNCPNC',      'CC',        21);

-- ── 3. La familia de una sigla ───────────────────────────────────────────────────────────
CREATE FUNCTION elections.familia_de_sigla(sigla text, jurisdiccion text DEFAULT NULL)
    RETURNS text
    LANGUAGE sql STABLE PARALLEL SAFE
-- La forma compacta se calcula una vez (OFFSET 0: que el planificador no la repita en cada fila).
RETURN (
    SELECT COALESCE(
        (SELECT r.familia FROM elections.familia_sigla r
          WHERE r.tipo = 'exacta' AND r.clave = s.c
            AND (r.jurisdiccion_id IS NULL OR r.jurisdiccion_id = jurisdiccion)
          ORDER BY r.jurisdiccion_id IS NULL, r.orden LIMIT 1),
        (SELECT r.familia FROM elections.familia_sigla r
          WHERE r.tipo = 'prefijo' AND starts_with(s.c, r.clave)
            AND (r.jurisdiccion_id IS NULL OR r.jurisdiccion_id = jurisdiccion)
          ORDER BY r.jurisdiccion_id IS NULL, r.orden LIMIT 1),
        s.c)
      FROM (SELECT elections.sigla_compacta(sigla) AS c OFFSET 0) s);

COMMENT ON FUNCTION elections.familia_de_sigla(text, text) IS
    'Familia de una sigla (183), normalizeSigla de la app: la exacta de su forma compacta; si no, el '
    'primer prefijo por orden; si no, la forma compacta. Con jurisdiccion, sus filas propias por '
    'delante de las generales (hoy no hay).';

-- ── 4. Los valores por defecto de las plantillas de consulta ─────────────────────────────
CREATE TABLE elections.consulta_defecto (
    -- NULL = la fila por defecto: la de las jurisdicciones sin fila propia.
    jurisdiccion_id     text REFERENCES elections.jurisdiccion (id) ON DELETE CASCADE,
    sigla               text  NOT NULL CHECK (btrim(sigla) <> ''),
    -- Un objeto plantilla → lista de al menos dos siglas no vacías.
    coaliciones         jsonb NOT NULL CHECK (
        jsonb_typeof(coaliciones) = 'object'
        AND NOT jsonb_path_exists(coaliciones, 'strict $.* ? (@.type() != "array" || @.size() < 2 '
                                               '|| exists (@[*] ? (@.type() != "string" || @ == "")))')),
    -- Sin FK: una BD sin esa elección (la del CI) no se rompe.
    eleccion_referencia text  NOT NULL CHECK (eleccion_referencia ~ '^[a-z0-9][a-z0-9_-]*$'),
    CONSTRAINT consulta_defecto_jurisdiccion_key UNIQUE NULLS NOT DISTINCT (jurisdiccion_id)
);

COMMENT ON TABLE elections.consulta_defecto IS
    'Valores por defecto de las plantillas de consulta electorales por jurisdiccion (183): sigla del '
    'partido, coaliciones (plantilla -> siglas) y eleccion de referencia de las cruzadas (sin FK). '
    'jurisdiccion_id NULL = la fila de las jurisdicciones sin fila propia. Eran los literales de '
    'web/lib/dominios/electoral/plantillas.ts. Se leen por elections.v_consulta_defecto.';

-- La fila por defecto: los literales de plantillas.ts (líneas 24-203), los mismos que el Congreso,
-- porque hoy la app los ofrece con cualquier elección activa.
INSERT INTO elections.consulta_defecto (jurisdiccion_id, sigla, coaliciones, eleccion_referencia)
VALUES (NULL, 'PP', '{"bloqueDerecha": ["PP", "VOX"], "bloqueProgresista": ["PSOE", "SUMAR"]}',
        'generales-2019-11-10');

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

CREATE VIEW elections.v_consulta_defecto AS
SELECT j.id                               AS jurisdiccion_id,
       c.sigla,
       c.coaliciones,
       c.eleccion_referencia,
       CASE WHEN c.jurisdiccion_id IS NULL THEN 'defecto' ELSE 'propio' END AS origen,
       EXISTS (SELECT 1 FROM elections.eleccion e
                WHERE e.id = c.eleccion_referencia AND e.deleted_at IS NULL)  AS eleccion_referencia_cargada
  FROM elections.jurisdiccion j
  JOIN LATERAL (
        SELECT * FROM elections.consulta_defecto d
         WHERE d.jurisdiccion_id = j.id OR d.jurisdiccion_id IS NULL
         ORDER BY d.jurisdiccion_id IS NULL
         LIMIT 1) c ON true;

COMMENT ON VIEW elections.v_consulta_defecto IS
    'Valores por defecto de las plantillas de consulta de cada jurisdiccion (183): los suyos o, sin '
    'fila propia, los de la fila por defecto (origen); eleccion_referencia_cargada = existe y no '
    'esta borrada.';

-- ── 5. La familia de cada partido, junto a su color ──────────────────────────────────────
-- La vista de la 181 tal cual, con `familia` al final. Va la última: su ACCESS EXCLUSIVE (la lee
-- /api/catalogo?partes=partidos) dura solo hasta el COMMIT.
CREATE OR REPLACE VIEW elections.v_partido AS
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
            ELSE 'determinista' END                       AS origen_color,
       elections.familia_de_sigla(sigla, jurisdiccion_id) AS familia
  FROM colores;

COMMENT ON VIEW elections.v_partido IS
    'Partidos canonicos de cada jurisdiccion (los de las candidaturas de sus elecciones y los suyos) '
    'con el color que pinta la app (181). color_bd = color_hex; color_propio = color_hex salvo los '
    'rellenos grises; color_curado = elections.color_partido_curado; color = el que se pinta segun '
    'jurisdiccion.color_partido (NULL = el determinista de la app); origen_color = de donde sale; '
    'familia = elections.familia_de_sigla de su sigla en la jurisdiccion (183).';

-- ── 6. Permisos ──────────────────────────────────────────────────────────────────────────
GRANT SELECT ON elections.familia_sigla, elections.consulta_defecto,
                elections.v_consulta_defecto TO app_web;
