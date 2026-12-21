-- 167 · Catálogo de cartografías (fase 3 de la generalización: la primera de 167-174).
--
-- POR QUÉ. La cartografía de una arista o de una frontera es hoy un `fuente_id` de texto sin
-- catálogo (ING-32): no hay dónde decir cómo se llama, de quién es, con qué licencia, qué
-- profundidades aporta cada fuente ni cuál es la de defecto. Así que lo cablea quien la usa:
-- la app (`FUENTE_FRONTERAS_DEFECTO` en web/lib/queries.ts, API-66; orden y nombres en
-- web/lib/core/territorios.ts, NIV-79) y la propia BD (`geo.etiqueta_nivel` sube por el
-- literal CGAZ desde la 142, ING-31). Aquí va el catálogo; la app y la 169 (niveles por
-- ámbito y cartografía) lo leen.
--
-- QUÉ AÑADE.
--   geo.cartografia           una fila por cartografía: nombre, proveedor, licencia, si es la
--                             de defecto (a lo sumo una), si tiene fecha (las históricas), su
--                             reserva y el orden en que se ofrece.
--   geo.cartografia_fuente    las fuentes que la componen (el `fuente_id` de
--                             geo.entidad_jerarquia y geo.entidad_frontera) y qué
--                             profundidades aporta cada una.
--   geo.ambito_cartografia    qué cartografías admite un ámbito para sus subdivisiones y cuál
--                             es la suya por defecto (plan de la fase 3, § 0.3).
--   geo.fuentes_de_reserva()  las fuentes por las que sube una fuente que pierde su arista.
--   geo.etiqueta_nivel        sube por esa reserva en vez de por el literal CGAZ.
--
-- PROFUNDIDAD. La declarada en la cartografía, anclada en el país (§ 0.2 del plan): región
-- = -2, subregión = -1, país = 0, y 1 el primer nivel bajo el país (CCAA, región francesa,
-- estado de EE. UU.). El rango de una fuente es el de las unidades que aporta; el país es el
-- ancla común y no lo declara ninguna. En una cartografía, cada profundidad sale de una sola
-- fuente (EXCLUDE). Las cartografías con fecha no declaran fuentes: sus lindes viven en
-- hist.* por interpretación (160) y las sirven las funciones históricas.
--
-- RESERVA. Cuando la fuente de la cadena no tiene arista, `geo.etiqueta_nivel` sube por las
-- fuentes de la cartografía de reserva de la suya; sin reserva declarada, o si la fuente no
-- está en ninguna cartografía, por las de la cartografía de defecto, que se sirve a sí misma.
-- Hoy todas acaban en geoBoundaries CGAZ, como el literal de la 142, pero la reserva es la
-- CARTOGRAFÍA (CGAZ en 1-2 y gbOpen en 3-5), no solo la fuente CGAZ. En la BD del PC
-- (2026-11-10, en la 165) eso no cambia ninguna etiqueta: ninguna entidad tiene a la vez
-- arista de CGAZ y de gbOpen, y en las 8.124 que tienen la de gbOpen y otra (municipios de
-- España, gbOpen e IGN) las dos llevan al mismo padre.
--
-- ESPAÑA. La única fila de `ambito_cartografia`: España con la del IGN, por defecto y sola
-- (sus comunidades salen del IGN pida la cartografía que pida, como hoy). Se resuelve por su
-- código ISO con `geo.entidad_por_codigo`, no por id, para que valga en el VPS. En una BD
-- recién levantada desde el baseline aún no hay países: no entra ninguna fila y la siembra
-- `scripts/sembrar_ambito_cartografia.sql` después del mundo (como las jurisdicciones, 117).
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío
-- (db/baseline/README.md). Tablas nuevas y pequeñas; el FK a geo.entidad toma SHARE ROW
-- EXCLUSIVE sobre ella (bloquea escrituras, no lecturas) hasta el COMMIT.

-- ── 1. Cartografías ─────────────────────────────────────────────────────────────────
CREATE TABLE geo.cartografia (
    id               text PRIMARY KEY CHECK (id ~ '^[a-z0-9_]+$'),
    nombre           text NOT NULL CHECK (btrim(nombre) <> ''),
    proveedor        text NOT NULL CHECK (btrim(proveedor) <> ''),
    licencia_fuente  text CHECK (btrim(licencia_fuente) <> ''),
    defecto          boolean NOT NULL DEFAULT false,
    con_fecha        boolean NOT NULL DEFAULT false,
    reserva_id       text REFERENCES geo.cartografia(id) ON UPDATE CASCADE,
    orden            smallint NOT NULL,
    CONSTRAINT cartografia_reserva_propia_check CHECK (reserva_id <> id)
);

-- A lo sumo una de defecto.
CREATE UNIQUE INDEX ux_cartografia_defecto ON geo.cartografia (defecto) WHERE defecto;

COMMENT ON TABLE geo.cartografia IS
    'Catálogo de cartografías (167): con qué se dibujan y se jerarquizan las ubicaciones. '
    'Sus fuentes, en geo.cartografia_fuente; las que admite cada ámbito, en '
    'geo.ambito_cartografia.';
COMMENT ON COLUMN geo.cartografia.licencia_fuente IS
    'Licencia de la fuente tal como la declara su registro (world.source, raw.raw_sources, '
    'hist.source). NULL = no consta en ninguno. El detalle por fuente sigue en su registro.';
COMMENT ON COLUMN geo.cartografia.defecto IS
    'La cartografía por defecto (a lo sumo una): la del mundo y la de los ámbitos sin fila '
    'en geo.ambito_cartografia. Sustituye a FUENTE_FRONTERAS_DEFECTO de la app.';
COMMENT ON COLUMN geo.cartografia.con_fecha IS
    'Cartografía histórica: sus lindes dependen de la fecha (OHM y las fuentes de la 160).';
COMMENT ON COLUMN geo.cartografia.reserva_id IS
    'Por qué cartografía sube geo.etiqueta_nivel cuando la fuente de la cadena no tiene '
    'arista. NULL = la de defecto (que se sirve a sí misma).';
COMMENT ON COLUMN geo.cartografia.orden IS
    'Orden en que se ofrece (menor primero; empate, por id).';

-- ── 2. Fuentes de cada cartografía ──────────────────────────────────────────────────
-- `fuente_id` sin FK, como en geo.entidad_jerarquia y geo.entidad_frontera: las fuentes
-- están repartidas entre world.source, raw.raw_sources y ninguno (un_m49).
CREATE TABLE geo.cartografia_fuente (
    cartografia_id     text NOT NULL
                       REFERENCES geo.cartografia(id) ON UPDATE CASCADE ON DELETE CASCADE,
    fuente_id          text NOT NULL CHECK (btrim(fuente_id) <> ''),
    profundidad_desde  smallint NOT NULL,
    profundidad_hasta  smallint NOT NULL,
    PRIMARY KEY (cartografia_id, fuente_id),
    CONSTRAINT cartografia_fuente_rango_check CHECK (profundidad_desde <= profundidad_hasta),
    -- En una cartografía, cada profundidad la aporta una sola fuente.
    CONSTRAINT cartografia_fuente_sin_solape EXCLUDE USING gist (
        cartografia_id WITH =,
        int4range(profundidad_desde, profundidad_hasta, '[]') WITH &&)
);

COMMENT ON TABLE geo.cartografia_fuente IS
    'Fuentes (fuente_id de geo.entidad_jerarquia y geo.entidad_frontera) que componen una '
    'cartografía y profundidades que aporta cada una (167). Profundidad anclada en el país: '
    'región -2, subregión -1, país 0, primer nivel bajo el país 1.';

-- ── 3. Cartografías de un ámbito ────────────────────────────────────────────────────
CREATE TABLE geo.ambito_cartografia (
    ambito_id       bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    cartografia_id  text NOT NULL
                    REFERENCES geo.cartografia(id) ON UPDATE CASCADE ON DELETE CASCADE,
    defecto         boolean NOT NULL DEFAULT false,
    PRIMARY KEY (ambito_id, cartografia_id)
);

-- A lo sumo una de defecto por ámbito.
CREATE UNIQUE INDEX ux_ambito_cartografia_defecto
    ON geo.ambito_cartografia (ambito_id) WHERE defecto;

COMMENT ON TABLE geo.ambito_cartografia IS
    'Cartografías que admite un ámbito para sus subdivisiones y la suya por defecto (167). '
    'Un ámbito con filas solo admite esas; sin filas, cualquiera, y por defecto la de '
    'geo.cartografia.defecto.';

-- ── 4. Semillas ─────────────────────────────────────────────────────────────────────
-- Nombres y orden, los de web/lib/core/territorios.ts (NIV-79): el IGN primero, luego las
-- mundiales y la ONU; las históricas detrás (OHM, y las de la 160 como el selector de la
-- app). Licencia y proveedor, los de su registro.
INSERT INTO geo.cartografia
    (id, nombre, proveedor, licencia_fuente, defecto, con_fecha, reserva_id, orden)
VALUES
    ('geoboundaries_cgaz', 'geoBoundaries CGAZ', 'William & Mary geoLab',
     'CC-BY 4.0; gbOpen, por unidad (world.dataset_unit)', true, false, NULL, 20),
    ('ign_es', 'IGN (España)', 'IGN CNIG e INE',
     'CC-BY 4.0 compatible Orden FOM/2807/2015; secciones del INE: reutilización con atribución',
     false, false, 'geoboundaries_cgaz', 10),
    ('natural_earth', 'Natural Earth', 'Natural Earth (NACIS)',
     'Dominio público (CC0)', false, false, 'geoboundaries_cgaz', 30),
    ('un_m49', 'ONU M49', 'Naciones Unidas, División de Estadística',
     NULL, false, false, 'geoboundaries_cgaz', 40),
    ('openhistoricalmap', 'OpenHistoricalMap', 'OpenHistoricalMap contributors',
     'CC0-1.0', false, true, NULL, 50),
    ('cliopatria', 'Cliopatria (Seshat)', 'Seshat Global History Databank',
     'CC-BY-4.0', false, true, NULL, 60),
    ('cshapes_2_0', 'CShapes 2.0', 'ETH Zurich, International Conflict Research',
     'CC-BY-NC-SA-4.0', false, true, NULL, 70),
    ('historical_basemaps', 'Historical Basemaps', 'A. Ourednik et al.',
     'GPL-3.0-only', false, true, NULL, 80),
    ('chronoatlas', 'ChronoAtlas', 'chronoatlas contributors',
     'CC0-1.0', false, true, NULL, 90)
ON CONFLICT (id) DO NOTHING;

INSERT INTO geo.cartografia_fuente
    (cartografia_id, fuente_id, profundidad_desde, profundidad_hasta)
VALUES
    ('geoboundaries_cgaz', 'geoboundaries_cgaz', 1, 2),
    ('geoboundaries_cgaz', 'geoboundaries_gbopen', 3, 5),
    ('ign_es', 'ign_cnig_lineas_limite', 1, 3),
    ('ign_es', 'ine_cartografia_seccionado', 4, 4),
    ('natural_earth', 'natural_earth', 1, 1),
    ('un_m49', 'un_m49', -2, -1)
ON CONFLICT (cartografia_id, fuente_id) DO NOTHING;

-- España, por su código: en una BD sin países no entra nada (ver la cabecera).
INSERT INTO geo.ambito_cartografia (ambito_id, cartografia_id, defecto)
SELECT geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP'), 'ign_es', true
 WHERE geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP') IS NOT NULL
ON CONFLICT (ambito_id, cartografia_id) DO NOTHING;

-- ── 5. La reserva al subir ──────────────────────────────────────────────────────────
CREATE FUNCTION geo.fuentes_de_reserva(p_fuente text) RETURNS text[]
LANGUAGE sql STABLE AS $$
    SELECT coalesce(array_agg(DISTINCT rf.fuente_id ORDER BY rf.fuente_id), '{}')
      FROM geo.cartografia_fuente rf
     WHERE rf.cartografia_id IN (
               -- la reserva de cada cartografía de la fuente; sin reserva, la de defecto
               SELECT coalesce(c.reserva_id, d.id)
                 FROM geo.cartografia_fuente cf
                 JOIN geo.cartografia c ON c.id = cf.cartografia_id
                 LEFT JOIN geo.cartografia d ON d.defecto
                WHERE cf.fuente_id = p_fuente
               UNION ALL
               -- una fuente que no está en ninguna cartografía: la de defecto
               SELECT d.id
                 FROM geo.cartografia d
                WHERE d.defecto
                  AND NOT EXISTS (SELECT 1 FROM geo.cartografia_fuente cf
                                   WHERE cf.fuente_id = p_fuente))
$$;

COMMENT ON FUNCTION geo.fuentes_de_reserva(text) IS
    'Fuentes por las que sube geo.etiqueta_nivel cuando la fuente dada pierde su arista '
    '(167): las de la cartografía de reserva de sus cartografías (reserva_id; sin ella, la de '
    'defecto); si la fuente no está en ninguna, las de la de defecto. Vacío sin catálogo.';

-- La de la 142 con solo la subida tocada: al perder la arista propia sube por las fuentes de
-- la reserva (`reserva`, una por cadena, calculada en el ancla) en vez de por el literal
-- CGAZ; si tampoco hay arista de la reserva, por cualquiera. Mismo resultado y mismo orden.
CREATE OR REPLACE FUNCTION geo.etiqueta_nivel(p_entidad bigint, p_fuente text DEFAULT NULL)
RETURNS TABLE (fuente_id text, profundidad integer, ambito_id bigint, label_sing text, label_plur text)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE sube AS (
        SELECT j.fuente_id, j.padre_id AS actual, 1 AS prof, ARRAY[j.hijo_id, j.padre_id] AS camino,
               geo.fuentes_de_reserva(j.fuente_id) AS reserva
          FROM geo.entidad_jerarquia j
         WHERE j.hijo_id = p_entidad AND j.tipo = 'contiene'
           AND (p_fuente IS NULL OR j.fuente_id = p_fuente)
        UNION ALL
        SELECT s.fuente_id, j.padre_id, s.prof + 1, s.camino || j.padre_id, s.reserva
          FROM sube s
          JOIN geo.entidad_jerarquia j ON j.hijo_id = s.actual AND j.tipo = 'contiene'
           AND (j.fuente_id = s.fuente_id
                OR (NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j2
                                 WHERE j2.hijo_id = s.actual AND j2.tipo = 'contiene' AND j2.fuente_id = s.fuente_id)
                    AND (j.fuente_id = ANY (s.reserva)
                         OR NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j3
                                         WHERE j3.hijo_id = s.actual AND j3.tipo = 'contiene'
                                           AND j3.fuente_id = ANY (s.reserva)))))
         WHERE NOT (j.padre_id = ANY (s.camino)) AND s.prof < 16
    )
    SELECT DISTINCT ON (x.fuente_id) x.fuente_id, x.prof, x.actual, x.label_sing, x.label_plur
      FROM (SELECT s.fuente_id, s.prof, s.actual, nl.label_sing, nl.label_plur,
                   (nl.ambito_id IS NOT NULL) AS etiquetado,
                   (nl.fuente_id = s.fuente_id) AS de_la_fuente
              FROM sube s
              LEFT JOIN geo.nivel_local nl
                ON nl.ambito_id = s.actual AND nl.profundidad_rel = s.prof
               AND nl.fuente_id IN (s.fuente_id, '')) x
     ORDER BY x.fuente_id, x.etiquetado DESC,
              CASE WHEN x.etiquetado THEN x.prof END ASC, x.de_la_fuente DESC, x.prof DESC
$$;

-- ── 6. Permisos de la web (148) ─────────────────────────────────────────────────────
-- Las DEFAULT PRIVILEGES de la 148 valen solo si migra el mismo rol: mejor explícito. La web
-- solo lee el catálogo; geo.etiqueta_nivel (que la web llama) lee las dos primeras a través
-- de geo.fuentes_de_reserva, que como toda función nueva ejecuta PUBLIC.
GRANT SELECT ON geo.cartografia, geo.cartografia_fuente, geo.ambito_cartografia TO app_web;
