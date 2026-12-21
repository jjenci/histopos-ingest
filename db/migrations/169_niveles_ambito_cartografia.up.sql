-- 169 · Niveles por ámbito y cartografía (fase 3 de la generalización).
--
-- POR QUÉ. El modelo único tiene jerarquía con fuente y vigencia (geo.entidad_jerarquia) y
-- etiquetas locales (geo.nivel_local), pero ninguna lectura «qué niveles hay bajo X y qué
-- unidades tiene cada uno, con la cartografía Y en la fecha Z» (ING-28): la profundidad se
-- deduce subiendo arista a arista desde cada entidad (0,47 s los niveles de España, 2,33 s
-- los de Francia; plan § 1), y la escalera de la app sigue siendo la española de geo.nivel
-- (ING-27). Aquí la jerarquía de cada cartografía se materializa con su profundidad
-- declarada, y salen las funciones que leerá /api/ubicaciones (S2).
--
-- QUÉ AÑADE.
--   geo.ubicacion_nivel          una fila por (cartografía, entidad, tramo de vigencia): su
--                                padre, su país, su profundidad declarada y su camino desde la
--                                raíz. Es derivada: la llena geo.refrescar_niveles.
--   geo.nivel_local              pasa a ser por (ámbito, cartografía, profundidad): etiqueta y,
--                                nuevos, n_unidades, con_frontera, area_km2 (los pone
--                                refrescar_niveles), zoom_min y nivel_dato (del catálogo,
--                                ingest/catalogs/niveles_locales.csv, comando niveles-load).
--   geo.v_profundidad_fuente     la profundidad que la propia fuente declara de una unidad.
--   geo.v_cartografia_cobertura  por cartografía, país y profundidad: cuántas unidades hay y si
--                                se pueden dibujar (ING-32; sustituye a recorrer world.admin_area
--                                por clases en la app, API-74).
--   geo.refrescar_niveles(c)     rehace ubicacion_nivel y los recuentos de nivel_local de una
--                                cartografía (o de todas), por diferencia.
--   geo.cartografia_de(a, c)     con qué cartografía se subdivide un ámbito.
--   geo.profundidad_de(a, c)     la profundidad declarada de un ámbito.
--   geo.ubicacion_de(t, f)       la entidad de un token (id:N, <esquema>:<codigo>, nivel:codigo).
--   geo.niveles_de(a, c, f)      los niveles bajo un ámbito.
--   geo.hijas_de(a, c, p, f)     las unidades de un nivel bajo un ámbito.
--
-- PROFUNDIDAD DECLARADA (plan § 0.2). Anclada en la clase `pais` (168): país = 0, subregión =
-- -1, región = -2; 1 el primer nivel bajo el país. Bajando, una unidad está un nivel por
-- debajo de su padre, salvo que su fuente declare otra cosa (geo.v_profundidad_fuente: el
-- nivel ADM de world.admin_area) o que el rango de su fuente en geo.cartografia_fuente empiece
-- más abajo: gbOpen cuelga del país, a falta de padre, 59 ADM4 y 104 ADM5 de Francia, y aquí
-- valen 4 y 5, no 1. Subiendo desde el país, -1, -2… El mundo está un nivel por encima de la
-- raíz más alta (hoy -3): así se guardan sus etiquetas en nivel_local.
--
-- EL ESQUELETO DEL MUNDO. Las fuentes que aportan profundidades negativas (hoy solo un_m49:
-- regiones y subregiones de la ONU) forman el esqueleto por encima de los países, y entran
-- en el árbol de TODAS las cartografías: las raíces del mundo son las unidades de un_m49 sin
-- padre (como `arbol(null, …)` en web/lib/territorios/consulta.ts), y el camino de un
-- municipio empieza en su región. Por debajo del país, cada cartografía con sus fuentes.
--
-- CARTOGRAFÍA DE UN ÁMBITO (plan § 0.3). La elegida si el ámbito la admite; si no, la de
-- defecto del ámbito; si no, la de defecto global. Decide el ámbito más cercano, subiendo por
-- su camino, que tenga filas en geo.ambito_cartografia: Andalucía hereda de España, que solo
-- admite ign_es. Para que esa fila no dependa de scripts/sembrar_ambito_cartografia.sql en una
-- BD levantada desde el baseline, refrescar_niveles la deduce del dato: una cartografía que
-- solo subdivide un país (todas sus unidades bajo el país son de él) pasa a ser la de defecto
-- de ese país si el país aún no tiene ninguna fila. Hoy eso da (España, ign_es), la de la 167.
--
-- GEO.NIVEL_LOCAL. La etiqueta de un nivel era por (ámbito, fuente, profundidad); pasa a ser
-- por (ámbito, cartografía, profundidad), y fuente_id queda como procedencia ('' = del
-- catálogo, no de una fuente). La cartografía de cada fila sale de su fuente; las genéricas
-- ('', las de España de la 081) van a la de defecto de su ámbito (ign_es). En la BD del PC
-- (2026-11-10) 267 de las 626 filas se funden con otra de la misma clave: las 266 de gbOpen a
-- profundidad 1-2 son copia de las de CGAZ (la 131/144 les pone el level_name de la misma
-- unidad gbOpen) y la (España, IGN, 1) es la genérica; en todas, la etiqueta es idéntica, así
-- que no se pierde ninguna. El down las vuelve a derivar como lo hicieron la 083 y la 144.
-- Las filas que pone refrescar_niveles solo con recuentos no llevan etiqueta (NULL = la app
-- cae al genérico, como sin fila). geo.sincronizar_admin_area (144) sigue dando de alta
-- etiquetas por fuente sin saber nada de esto: un trigger les pone la cartografía.
--
-- GEO.ETIQUETA_NIVEL (la lee la app: agentes, ficha, SEO). La de la 167 con solo la búsqueda
-- de la etiqueta tocada: en vez de la fila de la fuente de la cadena o la genérica '', la
-- de una cartografía de esa fuente o la de la cartografía de defecto del ámbito. Con las filas
-- de hoy da lo mismo (comprobado en una copia de la BD del PC); lo que cambia es lo que traiga
-- niveles-load (Francia: «Región» en vez de «Region»).
--
-- EL RELLENO VA FUERA. golang-migrate ejecuta el fichero como una transacción: llenar aquí
-- ~1,0 M filas de ubicacion_nivel (y leer las áreas de geo.entidad_frontera) tendría la
-- migración abierta minutos, con nivel_local bloqueada (la web llama a etiqueta_nivel). Así
-- que en una BD grande la migración solo cambia el esquema y `datamaps_ingest.cli
-- niveles-refrescar` (geo.refrescar_niveles por cartografía, una transacción cada una) lo llena
-- después; mientras tanto, las funciones nuevas devuelven vacío y la app de main no las usa.
-- Con menos de 100.000 aristas de cartografía (el baseline, una BD de tests) se llena aquí.
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío
-- (db/baseline/README.md). Locks: ACCESS EXCLUSIVE sobre geo.nivel_local (626 filas, se
-- reescriben en milisegundos) y SHARE ROW EXCLUSIVE sobre geo.cartografia e
-- indicadores.nivel_esquema (las FK nuevas: bloquean escrituras, no lecturas) hasta el COMMIT.

-- ── 1. La jerarquía materializada ───────────────────────────────────────────────────
-- Sin FK a geo.entidad a propósito: es derivada (la rehace refrescar_niveles) y una FK
-- comprobaría y bloquearía (FOR KEY SHARE) 1 M filas de geo.entidad en cada relleno. Las
-- funciones cruzan con geo.entidad, así que una entidad borrada no sale aunque quede su fila.
CREATE TABLE geo.ubicacion_nivel (
    cartografia_id  text NOT NULL
                    REFERENCES geo.cartografia(id) ON UPDATE CASCADE ON DELETE CASCADE,
    entidad_id      bigint NOT NULL,
    padre_id        bigint,
    pais_id         bigint,
    profundidad     smallint NOT NULL,
    camino          bigint[] NOT NULL,
    vigencia        daterange NOT NULL DEFAULT '(,)'::daterange,
    CONSTRAINT ubicacion_nivel_vigencia_no_vacia CHECK (NOT isempty(vigencia)),
    CONSTRAINT ubicacion_nivel_sin_bucle CHECK (padre_id <> entidad_id),
    -- Una entidad está una sola vez en cada cartografía en cada momento.
    CONSTRAINT ubicacion_nivel_unica_en_el_tiempo EXCLUDE USING gist (
        cartografia_id WITH =, entidad_id WITH =, vigencia WITH &&)
);

CREATE INDEX ix_ubicacion_nivel_padre ON geo.ubicacion_nivel (cartografia_id, padre_id);
CREATE INDEX ix_ubicacion_nivel_pais ON geo.ubicacion_nivel (cartografia_id, pais_id, profundidad);
CREATE INDEX ix_ubicacion_nivel_camino ON geo.ubicacion_nivel USING gin (camino);
-- Lo que no cuelga de un país (el esqueleto) y los países: pocas filas que se leen por
-- profundidad (las raíces del mundo, «todos los países»).
CREATE INDEX ix_ubicacion_nivel_esqueleto ON geo.ubicacion_nivel (cartografia_id, profundidad)
    WHERE profundidad <= 0;
-- De una entidad a sus filas en cualquier cartografía (cartografia_de, profundidad_de).
CREATE INDEX ix_ubicacion_nivel_entidad ON geo.ubicacion_nivel (entidad_id);

COMMENT ON TABLE geo.ubicacion_nivel IS
    'Jerarquía de cada cartografía materializada (169): una fila por (cartografía, entidad, '
    'tramo de vigencia) con su padre, su país, su profundidad declarada y su camino desde la '
    'raíz. Derivada de geo.entidad_jerarquia (fuentes de geo.cartografia_fuente); la rehace '
    'geo.refrescar_niveles. El esqueleto por encima de los países (un_m49) entra en todas.';
COMMENT ON COLUMN geo.ubicacion_nivel.padre_id IS
    'Padre en la cartografía (NULL = raíz). Sin FK: la fila es derivada.';
COMMENT ON COLUMN geo.ubicacion_nivel.pais_id IS
    'País (clase pais) del que cuelga; el propio país en su fila; NULL por encima de los países.';
COMMENT ON COLUMN geo.ubicacion_nivel.profundidad IS
    'Profundidad declarada: país 0, subregión -1, región -2, primer nivel bajo el país 1 '
    '(plan § 0.2). No siempre es la del padre + 1: un ADM4 sin padre cuelga del país en la 4.';
COMMENT ON COLUMN geo.ubicacion_nivel.camino IS
    'Antepasados desde la raíz hasta el padre (sin la propia entidad). camino @> ARRAY[x] = '
    'está por debajo de x.';
COMMENT ON COLUMN geo.ubicacion_nivel.vigencia IS
    'Intersección de las vigencias de las aristas del camino. No la de las entidades: que un '
    'país tenga fecha de fundación (India, 1950) no recorta su cartografía moderna.';

-- ── 2. La profundidad que declara la fuente ─────────────────────────────────────────
-- Hoy solo world.admin_area la dice (level 1-5), y la unidad se reconoce por su código en
-- el esquema de su fuente (como hace geo.sincronizar_admin_area). Una fuente nueva que la
-- declare se añade aquí con un UNION.
CREATE VIEW geo.v_profundidad_fuente AS
SELECT k.entidad_id, a.source_id AS fuente_id, min(a.level)::smallint AS profundidad
  FROM world.admin_area a
  JOIN geo.entidad_codigo k ON k.esquema = a.source_id AND k.codigo = a.source_code
 GROUP BY k.entidad_id, a.source_id;

COMMENT ON VIEW geo.v_profundidad_fuente IS
    'La profundidad que la propia fuente declara de una unidad (169): el nivel ADM de '
    'world.admin_area, por el código de la unidad en el esquema de su fuente. La usa '
    'geo.refrescar_niveles para las unidades que cuelgan de más arriba de su nivel.';

-- ── 3. Funciones ────────────────────────────────────────────────────────────────────
-- La cartografía de una fila de nivel_local que llega con su fuente (las altas de la 131/144
-- y las filas de antes de la 169): la de la fuente (la primera por orden si hay varias); la
-- genérica '' va a la de defecto del ámbito, o a la de defecto global. NULL = la fuente no
-- está en el catálogo.
CREATE FUNCTION geo.cartografia_de_fuente(p_fuente text, p_ambito bigint) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT CASE WHEN coalesce(p_fuente, '') = '' THEN
                coalesce((SELECT a.cartografia_id FROM geo.ambito_cartografia a
                           WHERE a.ambito_id = p_ambito AND a.defecto),
                         (SELECT c.id FROM geo.cartografia c WHERE c.defecto))
           ELSE (SELECT cf.cartografia_id
                   FROM geo.cartografia_fuente cf
                   JOIN geo.cartografia c ON c.id = cf.cartografia_id
                  WHERE cf.fuente_id = p_fuente
                  ORDER BY c.orden, c.id
                  LIMIT 1)
           END
$$;

COMMENT ON FUNCTION geo.cartografia_de_fuente(text, bigint) IS
    'Cartografía de una etiqueta de nivel dada por su fuente (169): la de la fuente; la '
    'genérica '''' va a la de defecto del ámbito o a la global. NULL = fuera del catálogo.';

-- Con qué cartografía se subdivide un ámbito (plan § 0.3). Decide el ámbito más cercano con
-- filas en geo.ambito_cartografia: el propio y, si no, sus antepasados (el camino de su fila
-- en la cartografía elegida o, si no está, en cualquiera). NULL = el mundo.
CREATE FUNCTION geo.cartografia_de(p_ambito bigint, p_elegida text DEFAULT NULL) RETURNS text
LANGUAGE sql STABLE AS $$
    WITH camino AS (
        SELECT u.camino
          FROM geo.ubicacion_nivel u
         WHERE u.entidad_id = p_ambito
         ORDER BY (u.cartografia_id = p_elegida) DESC NULLS LAST,
                  upper_inf(u.vigencia) DESC, upper(u.vigencia) DESC NULLS FIRST,
                  u.cartografia_id
         LIMIT 1
    ), candidatos AS (
        SELECT p_ambito AS id, 0 AS distancia WHERE p_ambito IS NOT NULL
        UNION ALL
        SELECT x.id, (SELECT cardinality(c.camino) FROM camino c) - x.n + 1
          FROM camino c CROSS JOIN LATERAL unnest(c.camino) WITH ORDINALITY AS x(id, n)
    ), decide AS (
        SELECT k.id
          FROM candidatos k
         WHERE EXISTS (SELECT 1 FROM geo.ambito_cartografia a WHERE a.ambito_id = k.id)
         ORDER BY k.distancia
         LIMIT 1
    )
    SELECT coalesce(
        (SELECT CASE WHEN EXISTS (SELECT 1 FROM geo.ambito_cartografia a
                                   WHERE a.ambito_id = d.id AND a.cartografia_id = p_elegida)
                     THEN p_elegida
                     ELSE (SELECT a.cartografia_id
                             FROM geo.ambito_cartografia a
                             JOIN geo.cartografia c ON c.id = a.cartografia_id
                            WHERE a.ambito_id = d.id
                            ORDER BY a.defecto DESC, c.orden, c.id
                            LIMIT 1)
                END
           FROM decide d),
        (SELECT c.id FROM geo.cartografia c WHERE c.id = p_elegida),
        (SELECT c.id FROM geo.cartografia c WHERE c.defecto))
$$;

COMMENT ON FUNCTION geo.cartografia_de(bigint, text) IS
    'Cartografía con la que se subdivide un ámbito (169, plan § 0.3): la elegida si el ámbito '
    'la admite; si no, la de defecto del ámbito; si no, la de defecto global. Decide el ámbito '
    'más cercano (el propio o un antepasado) con filas en geo.ambito_cartografia. NULL = mundo.';

-- La profundidad declarada de un ámbito en una cartografía. El mundo (NULL o la entidad de
-- clase mundo) está un nivel por encima de la fuente más alta del catálogo; un país, en el 0;
-- el resto, donde lo ponga su fila de ubicacion_nivel (NULL si no está en esa cartografía).
CREATE FUNCTION geo.profundidad_de(p_ambito bigint, p_cartografia text, p_fecha date DEFAULT NULL)
RETURNS integer
LANGUAGE sql STABLE AS $$
    SELECT CASE
        WHEN p_ambito IS NULL
          OR (SELECT e.clase FROM geo.entidad e WHERE e.id = p_ambito) = 'mundo'
            THEN (SELECT least(coalesce(min(f.profundidad_desde), 0), 0) - 1
                    FROM geo.cartografia_fuente f)
        WHEN (SELECT e.clase FROM geo.entidad e WHERE e.id = p_ambito) = 'pais' THEN 0
        ELSE (SELECT u.profundidad
                FROM geo.ubicacion_nivel u
               WHERE u.cartografia_id = p_cartografia AND u.entidad_id = p_ambito
                 AND u.vigencia @> coalesce(p_fecha, current_date)
               LIMIT 1)
    END
$$;

COMMENT ON FUNCTION geo.profundidad_de(bigint, text, date) IS
    'Profundidad declarada de un ámbito en una cartografía (169): país 0; mundo (NULL o clase '
    'mundo) uno por encima de la fuente más alta (hoy -3); el resto, la de su fila de '
    'geo.ubicacion_nivel en la fecha. NULL = no está en esa cartografía.';

-- La entidad de un token. La gramática es la de /api/gobierno (web/lib/core/peticionGobierno.ts):
-- se parte por el PRIMER `:`; prefijo [a-z][a-z0-9_]{0,31}, código [A-Za-z0-9_.:-]{1,64}.
--   id:N              la entidad N (si existe)
--   nivel:codigo      un nivel de indicadores.nivel_esquema (pais:FRA, provincia:08, adm1:123),
--                     con indicadores.resolver_entidad, como /api/gobierno
--   esquema:codigo    un esquema de geo.entidad_codigo (iso_3166_1_alpha3:FRA, un_m49:001)
-- Si el prefijo es a la vez nivel y esquema (asentamiento), manda el nivel, que lleva al mismo.
CREATE FUNCTION geo.ubicacion_de(p_token text, p_fecha date DEFAULT NULL) RETURNS bigint
LANGUAGE sql STABLE AS $$
    WITH t AS (
        SELECT left(x, strpos(x, ':') - 1) AS prefijo, substr(x, strpos(x, ':') + 1) AS codigo
          FROM (SELECT btrim(p_token, E' \t\r\n') AS x) s
         WHERE strpos(x, ':') > 1 AND strpos(x, ':') < length(x)
    )
    SELECT CASE
        WHEN t.prefijo !~ '^[a-z][a-z0-9_]{0,31}$' OR t.codigo !~ '^[A-Za-z0-9_.:-]{1,64}$'
            THEN NULL
        WHEN t.prefijo = 'id'
            THEN (SELECT e.id FROM geo.entidad e
                   WHERE e.id = CASE WHEN t.codigo ~ '^[0-9]{1,15}$' THEN t.codigo::bigint END)
        WHEN EXISTS (SELECT 1 FROM indicadores.nivel_esquema ne WHERE ne.nivel = t.prefijo)
            THEN indicadores.resolver_entidad(t.prefijo, t.codigo, p_fecha)
        ELSE geo.entidad_por_codigo(t.prefijo, t.codigo, p_fecha)
    END
      FROM t
$$;

COMMENT ON FUNCTION geo.ubicacion_de(text, date) IS
    'Entidad de un token (169): id:N, nivel:codigo (indicadores.nivel_esquema, como '
    '/api/gobierno) o esquema:codigo (geo.entidad_codigo). Gramática de '
    'web/lib/core/peticionGobierno.ts: se parte por el primer «:». NULL = no resuelve.';

-- ── 4. El relleno ───────────────────────────────────────────────────────────────────
CREATE FUNCTION geo.refrescar_niveles(p_cartografia text DEFAULT NULL)
RETURNS TABLE (cartografia_id text, ubicaciones bigint, altas bigint, bajas bigint,
               niveles bigint, dudosas bigint)
LANGUAGE plpgsql AS $$
#variable_conflict use_column
DECLARE
    v_c       text;
    v_hoy     date := current_date;
    v_arriba  text[];
    v_abajo   text[];
    v_mundo   bigint;
    v_dmundo  integer := geo.profundidad_de(NULL, NULL);
    n_total bigint; n_altas bigint; n_bajas bigint; n_niveles bigint; n_dudosas bigint;
BEGIN
    IF p_cartografia IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.cartografia c WHERE c.id = p_cartografia) THEN
        RAISE EXCEPTION 'cartografía desconocida: %', p_cartografia;
    END IF;
    -- La entidad del mundo, si hay una sola: sus filas de nivel_local son las del mundo.
    SELECT min(e.id) INTO v_mundo FROM geo.entidad e WHERE e.clase = 'mundo'
    HAVING count(*) = 1;

    FOR v_c IN
        SELECT c.id FROM geo.cartografia c
         WHERE (p_cartografia IS NULL OR c.id = p_cartografia)
           AND EXISTS (SELECT 1 FROM geo.cartografia_fuente f WHERE f.cartografia_id = c.id)
         ORDER BY c.orden, c.id
    LOOP
        -- Fuentes de bajada (las suyas de profundidad >= 1) y de subida: las suyas negativas
        -- o, si no tiene, las del esqueleto (la primera cartografía, por orden, que las tenga).
        SELECT array_agg(f.fuente_id ORDER BY f.fuente_id) INTO v_abajo
          FROM geo.cartografia_fuente f
         WHERE f.cartografia_id = v_c AND f.profundidad_hasta >= 1;
        SELECT array_agg(f.fuente_id ORDER BY f.fuente_id) INTO v_arriba
          FROM geo.cartografia_fuente f
         WHERE f.profundidad_hasta < 0
           AND f.cartografia_id = coalesce(
                 (SELECT v_c WHERE EXISTS (SELECT 1 FROM geo.cartografia_fuente g
                                            WHERE g.cartografia_id = v_c
                                              AND g.profundidad_hasta < 0)),
                 (SELECT g.cartografia_id FROM geo.cartografia_fuente g
                    JOIN geo.cartografia k ON k.id = g.cartografia_id
                   WHERE g.profundidad_hasta < 0
                   ORDER BY k.orden, k.id LIMIT 1));

        -- Las aristas: de bajada, con la profundidad mínima de la unidad (la que declara su
        -- fuente o, si no, el principio del rango de la fuente); de subida, tal cual.
        CREATE TEMP TABLE tmp_un_arista AS
        SELECT j.padre_id, j.hijo_id, j.vigencia, f.arriba,
               (h.clase = 'pais') AS hijo_pais, (p.clase = 'pais') AS padre_pais,
               CASE WHEN NOT f.arriba
                    THEN greatest(coalesce(d.profundidad, f.desde), 1) END AS minima
          FROM (SELECT cf.fuente_id, max(cf.profundidad_desde) AS desde, false AS arriba
                  FROM geo.cartografia_fuente cf
                 WHERE cf.cartografia_id = v_c AND cf.fuente_id = ANY (v_abajo)
                 GROUP BY cf.fuente_id
                UNION ALL
                SELECT x, NULL, true FROM unnest(v_arriba) AS x
                 WHERE NOT (x = ANY (coalesce(v_abajo, '{}')))) f
          JOIN geo.entidad_jerarquia j ON j.fuente_id = f.fuente_id AND j.tipo = 'contiene'
          JOIN geo.entidad h ON h.id = j.hijo_id
          JOIN geo.entidad p ON p.id = j.padre_id
          -- Solo las fuentes de bajada: así la vista filtra world.admin_area por fuente y una
          -- cartografía sin ADM declarado (el IGN) no la recorre entera.
          LEFT JOIN (SELECT * FROM geo.v_profundidad_fuente
                      WHERE fuente_id = ANY (coalesce(v_abajo, '{}'))) d
                 ON NOT f.arriba AND d.entidad_id = j.hijo_id AND d.fuente_id = j.fuente_id;
        CREATE INDEX ON tmp_un_arista (padre_id) WHERE NOT arriba;
        CREATE INDEX ON tmp_un_arista (padre_id) WHERE arriba;
        ANALYZE tmp_un_arista;

        -- El esqueleto, de las raíces hacia abajo hasta los países (sin cruzar un país).
        CREATE TEMP TABLE tmp_un_esqueleto AS
        WITH RECURSIVE baja AS (
            SELECT r.id AS entidad_id, NULL::bigint AS padre_id, r.id AS raiz, 0 AS distancia,
                   ARRAY[]::bigint[] AS camino, '(,)'::daterange AS vigencia,
                   (e.clase = 'pais') AS es_pais
              FROM (SELECT DISTINCT a.padre_id AS id FROM tmp_un_arista a
                     WHERE a.arriba AND NOT a.padre_pais
                       AND NOT EXISTS (SELECT 1 FROM tmp_un_arista b
                                        WHERE b.arriba AND b.hijo_id = a.padre_id)) r
              JOIN geo.entidad e ON e.id = r.id
            UNION ALL
            SELECT a.hijo_id, a.padre_id, b.raiz, b.distancia + 1, b.camino || b.entidad_id,
                   b.vigencia * a.vigencia, a.hijo_pais
              FROM baja b
              JOIN tmp_un_arista a ON a.arriba AND a.padre_id = b.entidad_id
             WHERE NOT b.es_pais AND NOT (a.hijo_id = ANY (b.camino))
               AND cardinality(b.camino) < 8 AND NOT isempty(b.vigencia * a.vigencia)
        )
        SELECT b.entidad_id, b.padre_id,
               CASE WHEN b.es_pais THEN b.entidad_id END AS pais_id,
               CASE WHEN b.es_pais THEN 0
                    ELSE b.distancia - coalesce(r.alto, b.distancia + 1) END AS profundidad,
               b.camino, b.vigencia
          FROM baja b
          LEFT JOIN (SELECT raiz, max(distancia) AS alto FROM baja WHERE es_pais
                      GROUP BY raiz) r ON r.raiz = b.raiz;

        -- Los países de los que se baja: los del esqueleto y los que son padres de una arista
        -- de bajada sin estar en él (raíces de profundidad 0).
        CREATE TEMP TABLE tmp_un_nuevo AS
        WITH RECURSIVE paises AS (
            SELECT s.entidad_id, s.padre_id, s.camino, s.vigencia
              FROM tmp_un_esqueleto s WHERE s.pais_id IS NOT NULL
            UNION ALL
            SELECT e.id, NULL::bigint, ARRAY[]::bigint[], '(,)'::daterange
              FROM geo.entidad e
             WHERE e.id IN (SELECT a.padre_id FROM tmp_un_arista a
                             WHERE NOT a.arriba AND a.padre_pais)
               AND NOT EXISTS (SELECT 1 FROM tmp_un_esqueleto s WHERE s.entidad_id = e.id)
        ), baja AS (
            SELECT p.entidad_id, p.padre_id, p.entidad_id AS pais_id, 0 AS profundidad,
                   p.camino, p.vigencia
              FROM paises p
            UNION ALL
            SELECT a.hijo_id, a.padre_id, b.pais_id,
                   greatest(b.profundidad + 1, a.minima), b.camino || b.entidad_id,
                   b.vigencia * a.vigencia
              FROM baja b
              JOIN tmp_un_arista a ON NOT a.arriba AND a.padre_id = b.entidad_id
             WHERE NOT a.hijo_pais AND NOT (a.hijo_id = ANY (b.camino))
               AND cardinality(b.camino) < 16 AND NOT isempty(b.vigencia * a.vigencia)
        )
        SELECT entidad_id, padre_id, pais_id, profundidad::smallint AS profundidad, camino,
               vigencia
          FROM baja
        UNION ALL
        SELECT entidad_id, padre_id, NULL, profundidad::smallint, camino, vigencia
          FROM tmp_un_esqueleto WHERE pais_id IS NULL;

        -- Los tramos de una misma posición se funden (una arista partida en dos fechas con el
        -- mismo padre); si a la vez quedan dos posiciones de una entidad, gana la de camino
        -- más largo (el padre más concreto) y, a igualdad, la de camino menor.
        CREATE TEMP TABLE tmp_un_fundido AS
        SELECT n.entidad_id, n.padre_id, n.pais_id, n.profundidad, n.camino, t.vigencia
          FROM (SELECT entidad_id, padre_id, pais_id, profundidad, camino,
                       range_agg(vigencia) AS tramos
                  FROM tmp_un_nuevo
                 GROUP BY entidad_id, padre_id, pais_id, profundidad, camino) n
         CROSS JOIN LATERAL unnest(n.tramos) AS t(vigencia);
        DELETE FROM tmp_un_fundido x
         USING tmp_un_fundido y
         WHERE x.entidad_id = y.entidad_id AND x.vigencia && y.vigencia
           AND (cardinality(y.camino), x.camino) > (cardinality(x.camino), y.camino)
           AND x.entidad_id IN (SELECT entidad_id FROM tmp_un_fundido
                                 GROUP BY entidad_id HAVING count(*) > 1);
        GET DIAGNOSTICS n_dudosas = ROW_COUNT;
        CREATE INDEX ON tmp_un_fundido (entidad_id);
        ANALYZE tmp_un_fundido;

        -- Por diferencia: fuera lo que ya no está igual, dentro lo nuevo.
        DELETE FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c
           AND NOT EXISTS (SELECT 1 FROM tmp_un_fundido n
                            WHERE n.entidad_id = u.entidad_id AND n.vigencia = u.vigencia
                              AND n.padre_id IS NOT DISTINCT FROM u.padre_id
                              AND n.pais_id IS NOT DISTINCT FROM u.pais_id
                              AND n.profundidad = u.profundidad AND n.camino = u.camino);
        GET DIAGNOSTICS n_bajas = ROW_COUNT;
        INSERT INTO geo.ubicacion_nivel
               (cartografia_id, entidad_id, padre_id, pais_id, profundidad, camino, vigencia)
        SELECT v_c, n.entidad_id, n.padre_id, n.pais_id, n.profundidad, n.camino, n.vigencia
          FROM tmp_un_fundido n
         WHERE NOT EXISTS (SELECT 1 FROM geo.ubicacion_nivel u
                            WHERE u.cartografia_id = v_c AND u.entidad_id = n.entidad_id
                              AND u.vigencia = n.vigencia
                              AND u.padre_id IS NOT DISTINCT FROM n.padre_id
                              AND u.pais_id IS NOT DISTINCT FROM n.pais_id
                              AND u.profundidad = n.profundidad AND u.camino = n.camino);
        GET DIAGNOSTICS n_altas = ROW_COUNT;
        SELECT count(*) INTO n_total FROM tmp_un_fundido;

        -- Recuentos de nivel_local, de lo vigente hoy: por país, por cada unidad del esqueleto
        -- (las de su camino) y por el mundo. Área y frontera, de las fuentes de la cartografía.
        -- Desde las entidades de la cartografía (por el índice (entidad_id, fuente_id) si son
        -- pocas; si son muchas, el planificador recorre la tabla).
        CREATE TEMP TABLE tmp_un_frontera AS
        SELECT f.entidad_id, sum(f.area_km2) AS area_km2
          FROM (SELECT DISTINCT n.entidad_id FROM tmp_un_fundido n) n
          JOIN geo.entidad_frontera f ON f.entidad_id = n.entidad_id
         WHERE f.fuente_id = ANY (coalesce(v_abajo, '{}') || coalesce(v_arriba, '{}'))
           AND f.vigencia @> v_hoy AND f.area_km2 > 0
         GROUP BY f.entidad_id;
        CREATE INDEX ON tmp_un_frontera (entidad_id);
        ANALYZE tmp_un_frontera;

        CREATE TEMP TABLE tmp_un_recuento AS
        WITH hoy AS (
            SELECT n.entidad_id, n.pais_id, n.profundidad, n.camino, fr.area_km2
              FROM tmp_un_fundido n
              LEFT JOIN tmp_un_frontera fr ON fr.entidad_id = n.entidad_id
             WHERE n.vigencia @> v_hoy
        ), esqueleto AS (
            SELECT entidad_id, profundidad FROM hoy WHERE profundidad < 0
        ), por_ambito AS (
            SELECT h.pais_id AS ambito_id, 0 AS desde, h.profundidad, h.area_km2
              FROM hoy h WHERE h.profundidad > 0
            UNION ALL
            SELECT s.entidad_id, s.profundidad, h.profundidad, h.area_km2
              FROM hoy h
             CROSS JOIN LATERAL unnest(h.camino) AS a(id)
              JOIN esqueleto s ON s.entidad_id = a.id
            UNION ALL
            SELECT v_mundo, v_dmundo, h.profundidad, h.area_km2
              FROM hoy h WHERE v_mundo IS NOT NULL
        )
        SELECT ambito_id, (profundidad - desde)::smallint AS profundidad_rel,
               count(*)::integer AS n_unidades, bool_or(area_km2 IS NOT NULL) AS con_frontera,
               sum(area_km2) AS area_km2
          FROM por_ambito
         WHERE profundidad > desde
         GROUP BY ambito_id, profundidad - desde;

        INSERT INTO geo.nivel_local AS l
               (ambito_id, cartografia_id, profundidad_rel, fuente_id,
                n_unidades, con_frontera, area_km2)
        SELECT r.ambito_id, v_c, r.profundidad_rel, '', r.n_unidades, r.con_frontera, r.area_km2
          FROM tmp_un_recuento r
        ON CONFLICT (ambito_id, cartografia_id, profundidad_rel) DO UPDATE
           SET n_unidades = EXCLUDED.n_unidades, con_frontera = EXCLUDED.con_frontera,
               area_km2 = EXCLUDED.area_km2
         WHERE (l.n_unidades, l.con_frontera, l.area_km2)
               IS DISTINCT FROM (EXCLUDED.n_unidades, EXCLUDED.con_frontera, EXCLUDED.area_km2);
        -- Niveles que se han quedado sin unidades: sin recuento; y fuera los que solo eran
        -- recuento (sin etiqueta ni dato del catálogo).
        UPDATE geo.nivel_local l
           SET n_unidades = NULL, con_frontera = NULL, area_km2 = NULL
         WHERE l.cartografia_id = v_c AND l.n_unidades IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM tmp_un_recuento r
                            WHERE r.ambito_id = l.ambito_id
                              AND r.profundidad_rel = l.profundidad_rel);
        DELETE FROM geo.nivel_local l
         WHERE l.cartografia_id = v_c AND l.n_unidades IS NULL AND l.label_sing IS NULL
           AND l.zoom_min IS NULL AND l.nivel_dato IS NULL;
        SELECT count(*) INTO n_niveles FROM tmp_un_recuento;

        -- Una cartografía que solo subdivide un país es la de ese país, si el país no dice
        -- nada (la fila de España en una BD levantada desde el baseline; ver la cabecera).
        INSERT INTO geo.ambito_cartografia (ambito_id, cartografia_id, defecto)
        SELECT min(n.pais_id), v_c, true
          FROM tmp_un_fundido n
         WHERE n.profundidad > 0
        HAVING count(DISTINCT n.pais_id) = 1
           AND NOT (SELECT c.defecto FROM geo.cartografia c WHERE c.id = v_c)
           AND NOT EXISTS (SELECT 1 FROM geo.ambito_cartografia a
                            WHERE a.ambito_id = min(n.pais_id))
        ON CONFLICT DO NOTHING;

        DROP TABLE tmp_un_arista, tmp_un_esqueleto, tmp_un_nuevo, tmp_un_fundido,
                   tmp_un_frontera, tmp_un_recuento;
        cartografia_id := v_c; ubicaciones := n_total; altas := n_altas; bajas := n_bajas;
        niveles := n_niveles; dudosas := n_dudosas;
        RETURN NEXT;
    END LOOP;
END $$;

COMMENT ON FUNCTION geo.refrescar_niveles(text) IS
    'Rehace geo.ubicacion_nivel y los recuentos de geo.nivel_local de una cartografía (NULL = '
    'todas las que declaran fuentes), por diferencia (169). Devuelve filas, altas, bajas, '
    'niveles con recuento y posiciones dudosas descartadas (una entidad con dos padres a la '
    'vez). La llaman niveles-refrescar y quien cargue jerarquía (ver la cabecera de la 169).';

-- ── 5. Las lecturas ─────────────────────────────────────────────────────────────────
-- Los niveles bajo un ámbito (NULL = el mundo) con la cartografía que le toca: profundidad
-- declarada, etiqueta, número de unidades en la fecha, si se dibuja, área, zoom y nivel del
-- dato. Las etiquetas y el dato del catálogo se buscan en el propio ámbito, en su país y en
-- el mundo, por ese orden; las de profundidad <= 0, en la cartografía del esqueleto.
CREATE FUNCTION geo.niveles_de(p_ambito bigint, p_cartografia text DEFAULT NULL,
                               p_fecha date DEFAULT NULL)
RETURNS TABLE (profundidad integer, cartografia_id text, label_sing text, label_plur text,
               n_unidades integer, con_frontera boolean, area_km2 double precision,
               zoom_min real, nivel_dato text)
LANGUAGE plpgsql STABLE AS $$
#variable_conflict use_column
DECLARE
    v_ambito bigint := p_ambito;
    v_c      text;
    v_f      date := coalesce(p_fecha, current_date);
    v_prof   integer;
    v_pais   bigint;
    v_mundo  bigint;
    v_dmundo integer := geo.profundidad_de(NULL, NULL);
    v_esq    text;
    v_ds     integer[];
    v_ns     integer[];
BEGIN
    -- El mundo, por sus filas de nivel_local (refrescar_niveles le pone las suyas): sin
    -- recorrer geo.entidad, que no tiene índice por clase.
    SELECT n.ambito_id INTO v_mundo
      FROM geo.nivel_local n JOIN geo.entidad e ON e.id = n.ambito_id
     WHERE n.profundidad_rel = 1 AND e.clase = 'mundo'
     LIMIT 1;
    IF v_ambito IS NOT NULL
       AND (SELECT e.clase FROM geo.entidad e WHERE e.id = v_ambito) = 'mundo' THEN
        v_ambito := NULL;
    END IF;
    v_c := geo.cartografia_de(v_ambito, p_cartografia);
    v_prof := geo.profundidad_de(v_ambito, v_c, v_f);
    IF v_c IS NULL OR v_prof IS NULL THEN
        RETURN;
    END IF;
    SELECT g.cartografia_id INTO v_esq
      FROM geo.cartografia_fuente g JOIN geo.cartografia k ON k.id = g.cartografia_id
     WHERE g.profundidad_hasta < 0 ORDER BY k.orden, k.id LIMIT 1;
    IF v_prof = 0 THEN
        v_pais := v_ambito;
    END IF;

    -- Sin fecha, el mundo, una región o un país leen el recuento que dejó refrescar_niveles
    -- (lo vigente al refrescar): contar al vuelo el mundo con CGAZ son ~1 M filas. Con fecha,
    -- o por debajo del país, se cuenta al vuelo.
    IF p_fecha IS NULL AND v_prof <= 0
       AND EXISTS (SELECT 1 FROM geo.nivel_local l
                    WHERE l.ambito_id = coalesce(v_ambito, v_mundo) AND l.cartografia_id = v_c
                      AND l.n_unidades IS NOT NULL) THEN
        SELECT array_agg(l.profundidad_rel + v_prof ORDER BY l.profundidad_rel),
               array_agg(l.n_unidades ORDER BY l.profundidad_rel) INTO v_ds, v_ns
          FROM geo.nivel_local l
         WHERE l.ambito_id = coalesce(v_ambito, v_mundo) AND l.cartografia_id = v_c
           AND l.n_unidades > 0;
    ELSIF v_ambito IS NULL THEN
        SELECT array_agg(x.d ORDER BY x.d), array_agg(x.n ORDER BY x.d) INTO v_ds, v_ns
          FROM (SELECT u.profundidad::integer AS d, count(*)::integer AS n
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.vigencia @> v_f
                 GROUP BY 1) x;
    ELSIF v_prof = 0 THEN
        SELECT array_agg(x.d ORDER BY x.d), array_agg(x.n ORDER BY x.d) INTO v_ds, v_ns
          FROM (SELECT u.profundidad::integer AS d, count(*)::integer AS n
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.pais_id = v_ambito
                   AND u.profundidad > 0 AND u.vigencia @> v_f
                 GROUP BY 1) x;
    ELSIF v_prof < 0 THEN
        -- Bajo una región: su esqueleto y, por debajo de los países, lo de cada país. Las
        -- condiciones literales (profundidad <= 0, > 0) dejan usar los índices también con el
        -- plan genérico de plpgsql.
        SELECT array_agg(x.d ORDER BY x.d), array_agg(x.n ORDER BY x.d) INTO v_ds, v_ns
          FROM (SELECT u.profundidad::integer AS d, count(*)::integer AS n
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.profundidad <= 0
                   AND u.profundidad > v_prof AND v_ambito = ANY (u.camino)
                   AND u.vigencia @> v_f
                 GROUP BY 1
                UNION ALL
                SELECT u.profundidad::integer, count(*)::integer
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.profundidad > 0 AND u.vigencia @> v_f
                   AND u.pais_id IN (SELECT p.entidad_id FROM geo.ubicacion_nivel p
                                      WHERE p.cartografia_id = v_c AND p.profundidad <= 0
                                        AND p.profundidad = 0 AND v_ambito = ANY (p.camino)
                                        AND p.vigencia @> v_f)
                 GROUP BY 1) x;
    ELSE
        SELECT u.pais_id INTO v_pais FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.entidad_id = v_ambito AND u.vigencia @> v_f LIMIT 1;
        SELECT array_agg(x.d ORDER BY x.d), array_agg(x.n ORDER BY x.d) INTO v_ds, v_ns
          FROM (SELECT u.profundidad::integer AS d, count(*)::integer AS n
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.camino @> ARRAY[v_ambito]
                   AND u.vigencia @> v_f
                 GROUP BY 1) x;
    END IF;

    RETURN QUERY
    SELECT x.d, v_c,
           coalesce(propio.label_sing, delpais.label_sing, mundo.label_sing),
           coalesce(propio.label_plur, delpais.label_plur, mundo.label_plur),
           x.n,
           coalesce(propio_c.con_frontera, delpais_c.con_frontera),
           coalesce(propio_c.area_km2,
                    CASE WHEN v_prof > 0 THEN
                        (SELECT sum(f.area_km2) FROM geo.entidad_frontera f
                          WHERE f.entidad_id = v_ambito AND f.vigencia @> v_f
                            AND f.fuente_id IN (SELECT cf.fuente_id FROM geo.cartografia_fuente cf
                                                 WHERE cf.cartografia_id = v_c)) END),
           coalesce(propio.zoom_min, delpais.zoom_min, mundo.zoom_min),
           coalesce(propio.nivel_dato, delpais.nivel_dato, mundo.nivel_dato)
      FROM unnest(v_ds, v_ns) AS x(d, n)
      CROSS JOIN LATERAL (SELECT CASE WHEN x.d <= 0 THEN coalesce(v_esq, v_c) ELSE v_c END AS c) lc
      LEFT JOIN geo.nivel_local propio
             ON propio.ambito_id = coalesce(v_ambito, v_mundo) AND propio.cartografia_id = lc.c
            AND propio.profundidad_rel = x.d - v_prof
      LEFT JOIN geo.nivel_local propio_c
             ON propio_c.ambito_id = coalesce(v_ambito, v_mundo) AND propio_c.cartografia_id = v_c
            AND propio_c.profundidad_rel = x.d - v_prof
      LEFT JOIN geo.nivel_local delpais
             ON v_prof > 0 AND delpais.ambito_id = v_pais AND delpais.cartografia_id = lc.c
            AND delpais.profundidad_rel = x.d
      LEFT JOIN geo.nivel_local delpais_c
             ON v_prof > 0 AND delpais_c.ambito_id = v_pais AND delpais_c.cartografia_id = v_c
            AND delpais_c.profundidad_rel = x.d
      LEFT JOIN geo.nivel_local mundo
             ON mundo.ambito_id = v_mundo AND mundo.cartografia_id = lc.c
            AND mundo.profundidad_rel = x.d - v_dmundo
     WHERE x.d > v_prof
     ORDER BY x.d;
END $$;

COMMENT ON FUNCTION geo.niveles_de(bigint, text, date) IS
    'Niveles bajo un ámbito (NULL = mundo) con la cartografía que le toca (geo.cartografia_de) '
    'en una fecha (169): profundidad declarada, etiqueta (NULL = genérica), unidades, si se '
    'dibuja, área, zoom mínimo y nivel del dato (indicadores.nivel_esquema). Etiqueta, zoom y '
    'nivel del dato: del ámbito, de su país o del mundo, por ese orden. Sin fecha, en el mundo, '
    'una región o un país, el recuento es el de refrescar_niveles (lo vigente al refrescar).';

-- Las unidades de un nivel bajo un ámbito (NULL = el mundo): por defecto, el siguiente
-- nivel que tenga (las raíces, en el mundo). Con su nombre, su padre, su país, su
-- profundidad y cuántas hijas tienen en la misma cartografía.
CREATE FUNCTION geo.hijas_de(p_ambito bigint, p_cartografia text DEFAULT NULL,
                             p_profundidad integer DEFAULT NULL, p_fecha date DEFAULT NULL)
RETURNS TABLE (entidad_id bigint, nombre text, padre_id bigint, pais_id bigint,
               profundidad integer, cartografia_id text, n_hijos integer)
LANGUAGE plpgsql STABLE AS $$
#variable_conflict use_column
DECLARE
    v_ambito bigint := p_ambito;
    v_c      text;
    v_f      date := coalesce(p_fecha, current_date);
    v_prof   integer;
    v_obj    integer := p_profundidad;
BEGIN
    IF v_ambito IS NOT NULL
       AND (SELECT e.clase FROM geo.entidad e WHERE e.id = v_ambito) = 'mundo' THEN
        v_ambito := NULL;
    END IF;
    v_c := geo.cartografia_de(v_ambito, p_cartografia);
    v_prof := geo.profundidad_de(v_ambito, v_c, v_f);
    IF v_c IS NULL OR v_prof IS NULL THEN
        RETURN;
    END IF;
    IF v_obj IS NULL THEN
        v_obj := CASE
            WHEN v_ambito IS NULL THEN
                (SELECT min(u.profundidad) FROM geo.ubicacion_nivel u
                  WHERE u.cartografia_id = v_c AND u.profundidad <= 0 AND u.vigencia @> v_f)
            ELSE
                (SELECT min(u.profundidad) FROM geo.ubicacion_nivel u
                  WHERE u.cartografia_id = v_c AND u.padre_id = v_ambito AND u.vigencia @> v_f)
        END;
    END IF;
    IF v_obj IS NULL OR v_obj <= v_prof THEN
        RETURN;
    END IF;

    RETURN QUERY
    -- Una rama por caso; la que no toca se descarta sin leer (filtro de una vez). Las
    -- condiciones literales sobre la profundidad dejan usar el índice parcial del esqueleto
    -- también con el plan genérico de plpgsql.
    WITH sel AS (
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.profundidad <= 0 AND u.profundidad = v_obj
           AND u.vigencia @> v_f AND v_obj <= 0
           AND (v_ambito IS NULL OR v_ambito = ANY (u.camino))
        UNION ALL
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.profundidad = v_obj AND u.vigencia @> v_f
           AND v_obj > 0 AND v_prof < 0
           AND u.pais_id IN (SELECT p.entidad_id FROM geo.ubicacion_nivel p
                              WHERE p.cartografia_id = v_c AND p.profundidad <= 0
                                AND p.profundidad = 0 AND p.vigencia @> v_f
                                AND (v_ambito IS NULL OR v_ambito = ANY (p.camino)))
        UNION ALL
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.pais_id = v_ambito AND u.profundidad = v_obj
           AND u.vigencia @> v_f AND v_prof = 0
        UNION ALL
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.padre_id = v_ambito AND u.profundidad = v_obj
           AND u.vigencia @> v_f AND v_prof > 0 AND v_obj = v_prof + 1
        UNION ALL
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.camino @> ARRAY[v_ambito] AND u.profundidad = v_obj
           AND u.vigencia @> v_f AND v_prof > 0 AND v_obj > v_prof + 1
    )
    SELECT s.entidad_id, e.nombre, s.padre_id, s.pais_id, s.profundidad::integer, v_c,
           (SELECT count(*)::integer FROM geo.ubicacion_nivel h
             WHERE h.cartografia_id = v_c AND h.padre_id = s.entidad_id AND h.vigencia @> v_f)
      FROM sel s
      JOIN geo.entidad e ON e.id = s.entidad_id
     ORDER BY e.nombre, s.entidad_id;
END $$;

COMMENT ON FUNCTION geo.hijas_de(bigint, text, integer, date) IS
    'Unidades de una profundidad declarada bajo un ámbito (NULL = mundo) con la cartografía que '
    'le toca, en una fecha (169). Sin profundidad, el siguiente nivel (en el mundo, las raíces: '
    'las regiones de un_m49). Con nombre, padre, país y número de hijas en la cartografía.';

-- ── 6. geo.nivel_local por cartografía ──────────────────────────────────────────────
-- Desde aquí, ACCESS EXCLUSIVE sobre geo.nivel_local hasta el COMMIT (626 filas).
ALTER TABLE geo.nivel_local
    ADD COLUMN cartografia_id text
        REFERENCES geo.cartografia(id) ON UPDATE CASCADE ON DELETE CASCADE,
    ADD COLUMN n_unidades integer CHECK (n_unidades >= 0),
    ADD COLUMN con_frontera boolean,
    ADD COLUMN area_km2 double precision CHECK (area_km2 >= 0),
    ADD COLUMN zoom_min real CHECK (zoom_min BETWEEN 0 AND 24),
    ADD COLUMN nivel_dato text
        REFERENCES indicadores.nivel_esquema(nivel) ON UPDATE CASCADE ON DELETE SET NULL,
    ALTER COLUMN label_sing DROP NOT NULL,
    ALTER COLUMN label_plur DROP NOT NULL;

UPDATE geo.nivel_local n SET cartografia_id = geo.cartografia_de_fuente(n.fuente_id, n.ambito_id);
-- Una fuente fuera del catálogo (hoy ninguna): a la de defecto, como la genérica.
UPDATE geo.nivel_local n SET cartografia_id = (SELECT c.id FROM geo.cartografia c WHERE c.defecto)
 WHERE n.cartografia_id IS NULL;

-- Las que caen en la misma clave se funden: queda la del catálogo (''), luego la de la fuente
-- que aporta esa profundidad, luego la primera por fuente (ver la cabecera).
DELETE FROM geo.nivel_local n
 USING (SELECT x.ctid AS fila,
               row_number() OVER (
                   PARTITION BY x.ambito_id, x.cartografia_id, x.profundidad_rel
                   ORDER BY (x.fuente_id = '') DESC,
                            EXISTS (SELECT 1 FROM geo.cartografia_fuente cf
                                     WHERE cf.cartografia_id = x.cartografia_id
                                       AND cf.fuente_id = x.fuente_id
                                       AND x.profundidad_rel BETWEEN cf.profundidad_desde
                                                                 AND cf.profundidad_hasta) DESC,
                            x.fuente_id) AS orden
          FROM geo.nivel_local x) d
 WHERE n.ctid = d.fila AND d.orden > 1;

ALTER TABLE geo.nivel_local
    DROP CONSTRAINT nivel_local_pkey,
    ALTER COLUMN cartografia_id SET NOT NULL,
    ADD PRIMARY KEY (ambito_id, cartografia_id, profundidad_rel),
    ADD CONSTRAINT nivel_local_etiqueta_completa CHECK ((label_sing IS NULL) = (label_plur IS NULL));

COMMENT ON TABLE geo.nivel_local IS
    'Un nivel bajo un ámbito en una cartografía (169): su nombre (local al ámbito: (España, '
    'ign_es, 1) = Comunidad autónoma, (Francia, geoboundaries_cgaz, 1) = Región; NULL = la app '
    'cae al genérico), sus recuentos (los pone geo.refrescar_niveles) y lo que dice el catálogo '
    '(ingest/catalogs/niveles_locales.csv: zoom mínimo y nivel del dato).';
COMMENT ON COLUMN geo.nivel_local.profundidad_rel IS
    'Profundidad bajo el ámbito: la declarada menos la del ámbito (en un país, la declarada).';
COMMENT ON COLUMN geo.nivel_local.fuente_id IS
    'De dónde sale la etiqueta: la fuente (level_name de world.dataset_unit, 131/144) o '''' si '
    'es del catálogo (niveles-load, 081).';
COMMENT ON COLUMN geo.nivel_local.n_unidades IS
    'Unidades vigentes de ese nivel bajo el ámbito al refrescar (geo.refrescar_niveles).';
COMMENT ON COLUMN geo.nivel_local.con_frontera IS
    'Alguna de esas unidades tiene contorno en las fuentes de la cartografía.';
COMMENT ON COLUMN geo.nivel_local.area_km2 IS
    'Suma del área de esas unidades en las fuentes de la cartografía (km²).';
COMMENT ON COLUMN geo.nivel_local.zoom_min IS
    'Zoom del mapa desde el que se muestra el nivel (catálogo; NULL = el cliente lo deriva).';
COMMENT ON COLUMN geo.nivel_local.nivel_dato IS
    'Nivel del dato (indicadores.nivel_esquema) con el que se piden las observaciones de ese '
    'nivel. El cliente lo devuelve tal cual a /api/indicadores y /api/results.';

-- Las altas que llegan con su fuente y sin cartografía (geo.sincronizar_admin_area, 131/144):
-- se les pone la cartografía; si la fuente no está en el catálogo, no entran (no hay nivel
-- que etiquetar); y si ya hay una fila de ese nivel sin etiqueta (la de los recuentos), se
-- la etiqueta en vez de chocar con ella. Una etiqueta que ya está no se pisa, como antes.
CREATE FUNCTION geo.nivel_local_por_fuente() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.cartografia_id IS NOT NULL THEN
        RETURN NEW;
    END IF;
    NEW.cartografia_id := geo.cartografia_de_fuente(NEW.fuente_id, NEW.ambito_id);
    IF NEW.cartografia_id IS NULL THEN
        RETURN NULL;
    END IF;
    IF NEW.label_sing IS NOT NULL THEN
        UPDATE geo.nivel_local n
           SET label_sing = NEW.label_sing, label_plur = NEW.label_plur, fuente_id = NEW.fuente_id
         WHERE n.ambito_id = NEW.ambito_id AND n.cartografia_id = NEW.cartografia_id
           AND n.profundidad_rel = NEW.profundidad_rel AND n.label_sing IS NULL;
        IF FOUND THEN
            RETURN NULL;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_nivel_local_por_fuente
    BEFORE INSERT ON geo.nivel_local
    FOR EACH ROW EXECUTE FUNCTION geo.nivel_local_por_fuente();

-- ── 7. La cobertura (ING-32, API-74) ────────────────────────────────────────────────
-- Por cartografía, país y profundidad: unidades y si se dibujan. Los países se reconocen por
-- su fila de profundidad 0 (no por geo.entidad.clase, para no atar la vista a la 168).
CREATE VIEW geo.v_cartografia_cobertura AS
SELECT n.cartografia_id, n.ambito_id AS pais_id, n.profundidad_rel AS profundidad,
       n.label_sing, n.label_plur, n.n_unidades, n.con_frontera, n.area_km2
  FROM geo.nivel_local n
 WHERE n.n_unidades > 0
   AND EXISTS (SELECT 1 FROM geo.ubicacion_nivel u
                WHERE u.cartografia_id = n.cartografia_id AND u.entidad_id = n.ambito_id
                  AND u.profundidad = 0);

COMMENT ON VIEW geo.v_cartografia_cobertura IS
    'Cobertura de cada cartografía (169, ING-32): por país y profundidad declarada, cuántas '
    'unidades tiene (vigentes al refrescar), si se dibujan y su área. Hasta dónde baja una '
    'cartografía = max(profundidad) (API-74).';

-- ── 8. geo.etiqueta_nivel por cartografía ───────────────────────────────────────────
-- La de la 167 con solo la búsqueda de la etiqueta tocada: la fila de una cartografía de la
-- fuente de la cadena (antes, la de la fuente) o la de la cartografía de defecto del ámbito
-- (antes, la genérica ''). Misma subida, mismo resultado, mismo orden.
CREATE OR REPLACE FUNCTION geo.etiqueta_nivel(p_entidad bigint, p_fuente text DEFAULT NULL)
RETURNS TABLE (fuente_id text, profundidad integer, ambito_id bigint, label_sing text, label_plur text)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE sube AS (
        SELECT j.fuente_id, j.padre_id AS actual, 1 AS prof, ARRAY[j.hijo_id, j.padre_id] AS camino,
               geo.fuentes_de_reserva(j.fuente_id) AS reserva,
               ARRAY(SELECT cf.cartografia_id FROM geo.cartografia_fuente cf
                      WHERE cf.fuente_id = j.fuente_id) AS cartografias
          FROM geo.entidad_jerarquia j
         WHERE j.hijo_id = p_entidad AND j.tipo = 'contiene'
           AND (p_fuente IS NULL OR j.fuente_id = p_fuente)
        UNION ALL
        SELECT s.fuente_id, j.padre_id, s.prof + 1, s.camino || j.padre_id, s.reserva, s.cartografias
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
                   (nl.cartografia_id = ANY (s.cartografias)) AS de_la_fuente
              FROM sube s
              LEFT JOIN geo.nivel_local nl
                ON nl.ambito_id = s.actual AND nl.profundidad_rel = s.prof
               AND nl.label_sing IS NOT NULL
               AND (nl.cartografia_id = ANY (s.cartografias)
                    OR nl.cartografia_id = (SELECT a.cartografia_id FROM geo.ambito_cartografia a
                                             WHERE a.ambito_id = s.actual AND a.defecto))) x
     ORDER BY x.fuente_id, x.etiquetado DESC,
              CASE WHEN x.etiquetado THEN x.prof END ASC, x.de_la_fuente DESC, x.prof DESC
$$;

-- ── 9. Permisos de la web (148) ─────────────────────────────────────────────────────
-- Explícitos, como la 159 y la 167 (las DEFAULT PRIVILEGES valen solo si migra el mismo rol).
-- La web lee la jerarquía y la cobertura y llama a las cinco lecturas; refrescar_niveles y
-- el trigger escriben y son de la ingesta.
GRANT SELECT ON geo.ubicacion_nivel, geo.v_cartografia_cobertura TO app_web;
GRANT EXECUTE ON FUNCTION geo.cartografia_de(bigint, text), geo.profundidad_de(bigint, text, date),
                          geo.ubicacion_de(text, date), geo.niveles_de(bigint, text, date),
                          geo.hijas_de(bigint, text, integer, date)
    TO app_web;

-- ── 10. Si cabe, aquí mismo ─────────────────────────────────────────────────────────
-- Con pocas aristas de cartografía (el baseline vacío, una BD de tests) se llena ya; en una
-- BD con datos lo hace niveles-refrescar después (ver la cabecera). Contar hasta 100.001
-- aristas lee como mucho esas.
DO $$
BEGIN
    IF (SELECT count(*) FROM (SELECT 1 FROM geo.entidad_jerarquia j
                               WHERE j.fuente_id IN (SELECT f.fuente_id FROM geo.cartografia_fuente f)
                               LIMIT 100001) x) <= 100000 THEN
        PERFORM geo.refrescar_niveles();
    END IF;
END $$;
