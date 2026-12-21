-- Retira las fuentes de fronteras con interpretacion propia (160) y devuelve lo existente a
-- como estaba. BORRA lo que esas fuentes hayan cargado: los comandos hist-*-sync lo reponen.
-- Sin DROP ... CASCADE a proposito: si algo dependiera de lo que se retira, este down debe
-- fallar en vez de llevarselo por delante.

DELETE FROM ops.job WHERE comando IN ('hist-cliopatria-sync', 'hist-cshapes-sync', 'hist-hbm-sync', 'hist-chronoatlas-sync', 'hist-fuentes-reconcilia');
DELETE FROM ops.comando WHERE clave IN ('hist-cliopatria-sync', 'hist-cshapes-sync', 'hist-hbm-sync', 'hist-chronoatlas-sync', 'hist-fuentes-reconcilia');

-- Primero lo que lee las vistas nuevas: las definiciones anteriores no dependen de ellas.
CREATE OR REPLACE FUNCTION hist.lindes_en(p_fecha date)
RETURNS TABLE (
    shape_id     uuid,
    territory_id uuid,
    polity_id    uuid,
    entidad_id   bigint,
    alpha3       text,
    codigo       text,
    nombre       text,
    polity_kind  text
)
LANGUAGE sql STABLE AS $$
    -- Copia fiel de `getGeomPaisesHist` (web/lib/queries.ts): si una regla cambia alli,
    -- cambia aqui, o el reparto no cuadrara con lo que se pinta.
    --   1. Una linde por territorio: la vigente ese dia, con precision conocida,
    --      prefiriendo la que lo es con CERTEZA y, entre varias, la de vigencia mas corta.
    --   2. Su soberano ese dia (`sovereign_of` sin exigir exclusividad: OHM no la afirma).
    --   3. La entidad del modelo unico de ese soberano (una fila `hist_polity` por polity).
    --   4. El codigo con el que la web la identifica: ISO-3 si lo tiene, si no
    --      `entidad:id:N`, si no `hist_polity:` / `hist_territory:`.
    WITH elegidas AS (
        SELECT DISTINCT ON (sh.territory_id)
               sh.id, sh.territory_id, sh.possible AS sh_possible
          FROM hist.v_shape sh
         WHERE sh.possible @> p_fecha
           AND sh."precision" <> 'unknown'
         ORDER BY sh.territory_id,
                  (sh.certain @> p_fecha) DESC,
                  COALESCE(upper(sh.possible) - lower(sh.possible), 2147483647)
    )
    SELECT e.id            AS shape_id,
           e.territory_id,
           ent.subject_id  AS polity_id,
           ent.entidad_id,
           cod.code        AS alpha3,
           COALESCE(cod.code, 'entidad:id:' || ent.entidad_id,
                    'hist_polity:' || ent.subject_id,
                    'hist_territory:' || e.territory_id) AS codigo,
           COALESCE(ent.nombre, cod.code, 'entidad:id:' || ent.entidad_id,
                    'hist_polity:' || ent.subject_id,
                    'hist_territory:' || e.territory_id) AS nombre,
           ent.polity_kind
      FROM elegidas e
      LEFT JOIN LATERAL (
          SELECT t.subject_id, p.polity_kind,
                 (SELECT n.name FROM hist.v_name n
                   WHERE n.entity_id = t.subject_id
                   ORDER BY (n.lang = 'es') DESC, (n.lang = 'en') DESC,
                            n.is_primary DESC, n.name
                   LIMIT 1) AS nombre,
                 (SELECT k.entidad_id FROM geo.entidad_codigo k
                   WHERE k.esquema = 'hist_polity' AND k.codigo = t.subject_id::text
                   ORDER BY k.entidad_id
                   LIMIT 1) AS entidad_id
            FROM hist.tie t
            LEFT JOIN hist.polity p ON p.entity_id = t.subject_id
           WHERE t.territory_id = e.territory_id AND t.tie_type = 'sovereign_of'
           ORDER BY (t.possible @> p_fecha) DESC,
                    (t.possible && e.sh_possible) DESC,
                    (t.certain @> p_fecha) DESC NULLS LAST,
                    t.exclusive DESC,
                    upper_inf(t.possible) DESC,
                    upper(t.possible) DESC NULLS FIRST,
                    t.subject_id
           LIMIT 1
      ) ent ON true
      LEFT JOIN LATERAL (
          SELECT c.code FROM hist.v_entity_code c
           WHERE c.entity_id = ent.subject_id AND c.scheme = 'iso_3166_1_alpha3'
           ORDER BY c.is_primary DESC, c.code
           LIMIT 1
      ) cod ON true
$$;

CREATE OR REPLACE FUNCTION hist.huecos_ohm()
RETURNS TABLE (
    tipo         text,
    accion       text,
    polity_id    uuid,
    territory_id uuid,
    nombre       text,
    ref          text,
    relation_id  bigint,
    motivo       text,
    fixme        text,
    vigencia     daterange,
    anios        numeric,
    km2          numeric,
    km2_fuente   text,
    zoom_min     integer,
    vecinas      integer,
    cubierta_por text,
    impacto      numeric,
    facilidad    numeric,
    puntos       numeric
)
LANGUAGE sql STABLE AS $$
    -- Sobre hist.v_shape: lo que pinta el mapa, lindes editoriales incluidas. Lo que una
    -- editorial ya cubre deja de ser hueco.
    WITH vs AS (
        SELECT sh.id, sh.territory_id, sh.possible, sh.src_ref
          FROM hist.v_shape sh
         WHERE sh."precision" <> 'unknown' AND NOT isempty(sh.possible)
    ), soberano AS (
        -- El territorio de cada polity (el de su linde si tiene varios).
        SELECT DISTINCT ON (t.subject_id) t.subject_id AS polity_id, t.territory_id
          FROM hist.tie t
          JOIN hist.polity p ON p.entity_id = t.subject_id
         WHERE t.tie_type = 'sovereign_of'
         ORDER BY t.subject_id,
                  EXISTS (SELECT 1 FROM vs WHERE vs.territory_id = t.territory_id) DESC,
                  t.territory_id
    ), mediana AS (
        SELECT percentile_cont(0.5) WITHIN GROUP (
                   ORDER BY ST_Area(s.geom_simple::geography) / 1e6) AS km2
          FROM hist.territory_shape s JOIN vs ON vs.id = s.id
    ),
    -- (a) Relaciones de OHM no cargadas cuya vigencia no tapa del todo ninguna linde.
    rech AS (
        SELECT i.relation_id, i.polity_id, so.territory_id, i.nombre, i.grupo_ref, i.motivo,
               i.fixme, i.hueco_max_grados, i.abiertos, i.tramos, i.estado, i.extension,
               hist.rango(i.start_earliest, i.end_latest) AS vig
          FROM hist.ohm_relacion_informe i
          LEFT JOIN soberano so ON so.polity_id = i.polity_id
         WHERE i.estado <> 'cargada'
    ), rech_falta AS (
        SELECT r.*, cov.por,
               CASE WHEN cov.cubierto IS NULL THEN datemultirange(r.vig)
                    ELSE datemultirange(r.vig) - cov.cubierto END AS falta
          FROM rech r
          LEFT JOIN LATERAL (
                SELECT range_agg(v.possible) AS cubierto,
                       string_agg(DISTINCT v.src_ref, ' ') AS por
                  FROM vs v
                 WHERE v.territory_id = r.territory_id AND v.possible && r.vig) cov ON true
         WHERE NOT isempty(r.vig)
    ), rech_ok AS (
        SELECT * FROM rech_falta WHERE NOT isempty(falta)
    ),
    -- (b) Saltos entre lindes consecutivas de un territorio (la ventana de
    -- polities_con_huecos), salvo los que ya explica un rechazo.
    -- El maximo acumulado HASTA la linde anterior es el lag del acumulado hasta la actual:
    -- mismo resultado que un marco ROWS ... 1 PRECEDING y sin recalcularlo por fila.
    cron_acum AS (
        SELECT v.id, v.territory_id, v.possible,
               max(upper(v.possible)) OVER w AS m, bool_or(upper_inf(v.possible)) OVER w AS b
          FROM vs v
        WINDOW w AS (PARTITION BY v.territory_id ORDER BY lower(v.possible), v.id
                     ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
    ), cron_w AS (
        SELECT c.id, c.territory_id, c.possible, lag(c.m) OVER o AS maxup, lag(c.b) OVER o AS abierta,
               lag(c.id) OVER o AS prev_id
          FROM cron_acum c
        WINDOW o AS (PARTITION BY c.territory_id ORDER BY lower(c.possible), c.id)
    ), cron AS (
        SELECT c.territory_id, c.prev_id, daterange(c.maxup, lower(c.possible), '[)') AS vig
          FROM cron_w c
         WHERE c.maxup IS NOT NULL AND NOT coalesce(c.abierta, false)
           AND lower(c.possible) > c.maxup
           AND NOT EXISTS (SELECT 1 FROM rech_ok r
                            WHERE r.territory_id = c.territory_id
                              AND r.vig && daterange(c.maxup, lower(c.possible), '[)'))
    ),
    -- (c) Polities de OHM sin ninguna linde (y sin rechazo que ya las cuente).
    sin AS (
        SELECT p.entity_id AS polity_id, so.territory_id, p.possible AS vig
          FROM hist.polity p
          JOIN hist.assertion a ON a.id = p.assertion_id
          JOIN hist.source s ON s.entity_id = a.source_id
                            AND s.raw_source_id = 'ohm_openhistoricalmap'
          LEFT JOIN soberano so ON so.polity_id = p.entity_id
         WHERE NOT EXISTS (SELECT 1 FROM hist.tie t
                             JOIN hist.territory_shape sh ON sh.territory_id = t.territory_id
                            WHERE t.subject_id = p.entity_id AND t.tie_type = 'sovereign_of')
           AND NOT EXISTS (SELECT 1 FROM rech_ok r WHERE r.polity_id = p.entity_id)
           AND p.possible IS NOT NULL AND NOT isempty(p.possible)
    ),
    -- (d) Un nombre primario de varias entidades con vigencias que se solapan.
    nom AS (
        SELECT n.name, n.entity_id, p.possible
          FROM hist.entity_name n
          JOIN hist.polity p ON p.entity_id = n.entity_id
         WHERE n.is_primary AND p.possible IS NOT NULL AND NOT isempty(p.possible)
    ), pares AS (
        SELECT a.name, a.entity_id AS ea, b.entity_id AS eb, a.possible * b.possible AS inter
          FROM nom a
          JOIN nom b ON b.name = a.name AND a.entity_id < b.entity_id AND a.possible && b.possible
    ), rep AS (
        SELECT p.name, min(p.ea::text)::uuid AS polity_id, range_agg(p.inter) AS inter,
               (SELECT count(DISTINCT v.e) FROM pares q CROSS JOIN LATERAL (VALUES (q.ea), (q.eb)) v(e)
                 WHERE q.name = p.name) AS n
          FROM pares p
         GROUP BY p.name
    ),
    -- Todas las filas con su geometria de referencia (para area, latitud y vecinas).
    filas AS (
        SELECT 'rechazo'::text AS tipo, 'linde'::text AS accion, r.polity_id, r.territory_id,
               r.nombre, r.grupo_ref AS ref, r.relation_id,
               r.estado || ': ' || r.motivo AS motivo, r.fixme,
               range_merge(r.falta) AS vig, r.falta, r.por AS cubierta_por,
               r.extension, NULL::uuid AS shape_ref,
               CASE WHEN r.fixme ~* 'treaty line' THEN 0.3
                    WHEN r.motivo LIKE 'sin ways outer%' OR r.motivo LIKE 'compuesta%' THEN 0.7
                    WHEN r.estado = 'inverosimil' THEN 0.5
                    WHEN r.hueco_max_grados < 0.1 THEN 1.5
                    WHEN r.hueco_max_grados < 1 THEN 1.0
                    ELSE 0.5 END AS facilidad,
               1.0 AS peso
          FROM rech_ok r
        UNION ALL
        SELECT 'cronologia', 'linde', so.polity_id, c.territory_id, NULL, NULL, NULL,
               'salto entre dos lindes consecutivas', NULL, c.vig, datemultirange(c.vig), NULL,
               NULL, c.prev_id, 1.0, 1.0
          FROM cron c
          LEFT JOIN LATERAL (SELECT s2.polity_id FROM soberano s2
                              WHERE s2.territory_id = c.territory_id
                              ORDER BY s2.polity_id LIMIT 1) so ON true
        UNION ALL
        SELECT 'sin_linde', 'linde', s.polity_id, s.territory_id, NULL, NULL, NULL,
               'polity de OHM sin ninguna linde', NULL, s.vig, datemultirange(s.vig), NULL,
               NULL, NULL, 0.7, 1.0
          FROM sin s
        UNION ALL
        SELECT 'nombre_repetido', 'identidad', r.polity_id, so.territory_id, r.name, NULL, NULL,
               r.n || ' entidades con el mismo nombre primario y vigencias solapadas', NULL,
               range_merge(r.inter), r.inter, NULL, NULL,
               (SELECT v.id FROM vs v WHERE v.territory_id = so.territory_id
                 ORDER BY upper(v.possible) DESC NULLS FIRST LIMIT 1),
               1.0, 0.3
          FROM rep r
          LEFT JOIN soberano so ON so.polity_id = r.polity_id
    ), medidas AS (
        SELECT f.*,
               (SELECT sum(coalesce(upper(x), current_date)
                           - coalesce(lower(x), coalesce(upper(x), current_date) - 365))
                  FROM unnest(f.falta) x)::numeric / 365.25 AS anios_,
               g.geom AS g_ref, g.km2 AS km2_, g.fuente AS km2_fuente_
          FROM filas f
          LEFT JOIN LATERAL (
                -- Area: la linde mas cercana en el tiempo del mismo territorio (la de
                -- referencia en saltos y nombres); si no, la extension de sus ways; si no,
                -- el pais actual del territorio; si no, la mediana de todas.
                SELECT x.geom, ST_Area(x.geom::geography) / 1e6 AS km2, x.fuente
                  FROM (
                    SELECT s.geom_simple AS geom, 'linde_cercana' AS fuente, 1 AS orden
                      FROM hist.territory_shape s
                     WHERE s.id = f.shape_ref
                    UNION ALL
                    (SELECT s.geom_simple, 'linde_cercana', 2
                       FROM vs v JOIN hist.territory_shape s ON s.id = v.id
                      WHERE f.shape_ref IS NULL AND v.territory_id = f.territory_id
                      ORDER BY abs(coalesce(lower(v.possible), DATE '0001-01-01')
                                   - coalesce(lower(f.vig), DATE '0001-01-01'))
                      LIMIT 1)
                    UNION ALL
                    SELECT f.extension, 'extension_ways', 3
                     WHERE f.extension IS NOT NULL AND ST_Area(f.extension) > 0
                    UNION ALL
                    (SELECT cb.geom_simple, 'pais_actual', 4
                       FROM hist.territory t
                       JOIN world.country_boundary cb ON cb.country_id = t.modern_country_id
                                                     AND cb.source_id = 'natural_earth'
                      WHERE t.entity_id = f.territory_id
                      LIMIT 1)
                  ) x
                 ORDER BY x.orden
                 LIMIT 1) g ON true
    ), puntuadas AS (
        SELECT m.*,
               coalesce(m.km2_, (SELECT km2 FROM mediana))::numeric AS km2_ok,
               coalesce(m.anios_, 1) AS anios_ok,
               CASE WHEN m.g_ref IS NULL THEN 0.0
                    ELSE ST_Y(ST_PointOnSurface(m.g_ref)) END AS lat,
               (SELECT count(DISTINCT v.territory_id)
                  FROM vs v JOIN hist.territory_shape s ON s.id = v.id
                 WHERE m.g_ref IS NOT NULL
                   AND v.territory_id IS DISTINCT FROM m.territory_id
                   AND v.possible && m.vig
                   AND s.geom_simple && ST_Expand(m.g_ref, 1))::int AS vecinas_
          FROM medidas m
    ), con_zoom AS (
        SELECT p.*,
               -- El zoom al que la mancha mide al menos 4 px (teselas de 512 px).
               greatest(0, ceil(log(2::numeric,
                   (78271.5 * 4 * greatest(cos(radians(p.lat)), 0.01)
                    / (sqrt(greatest(coalesce(p.km2_ok, 1), 0.0001)) * 1000))::numeric)))::int
                 AS zoom
          FROM puntuadas p
    )
    SELECT z.tipo, z.accion, z.polity_id, z.territory_id,
           coalesce(z.nombre,
                    (SELECT n.name FROM hist.entity_name n WHERE n.entity_id = z.polity_id
                      ORDER BY n.is_primary DESC, (n.lang = 'es') DESC, n.name LIMIT 1)),
           coalesce(z.ref,
                    (SELECT c.scheme || ':' || c.code FROM hist.entity_code c
                      WHERE c.entity_id = z.polity_id AND c.scheme IN ('wikidata', 'ohm_relation')
                      ORDER BY c.is_primary DESC, (c.scheme = 'wikidata') DESC, c.code LIMIT 1)),
           z.relation_id, z.motivo, z.fixme, z.vig,
           round(z.anios_ok, 2), round(z.km2_ok, 0),
           CASE WHEN z.km2_ IS NULL THEN 'mediana' ELSE z.km2_fuente_ END,
           z.zoom, z.vecinas_, z.cubierta_por,
           round(x.impacto, 3), z.facilidad, round(x.impacto * z.facilidad * z.peso, 3)
      FROM con_zoom z
      CROSS JOIN LATERAL (
            SELECT (ln(1 + greatest(z.km2_ok, 0)) * ln(1 + least(greatest(z.anios_ok, 0), 500))
                    * CASE WHEN z.zoom <= 2 THEN 1 WHEN z.zoom <= 4 THEN 0.6 ELSE 0.3 END
                    * (1 + 0.1 * least(z.vecinas_, 10)))::numeric AS impacto) x
$$;

CREATE OR REPLACE FUNCTION geo.sincronizar_hist_polity()
RETURNS TABLE (
    polities bigint, entidades_nuevas bigint, entidades_borradas bigint,
    entidades_retenidas bigint, codigos_borrados bigint, codigos_nuevos bigint,
    codigos_en_conflicto bigint, fronteras_escritas bigint, fronteras_borradas bigint
)
LANGUAGE plpgsql AS $$
-- La misma decision que la 081, aplicable una y otra vez:
--   * la polity MAS RECIENTE con el alpha-3 de un pais de world.country ES ese pais:
--     comparte su geo.entidad (Espana del mapa historico = Espana de los indicadores);
--   * cualquier otra polity tiene su propia entidad (origen 'hist.polity');
--   * una polity fusionada (`hist.entity_code` scheme 'superseded_by', code = uuid de la
--     superviviente) ya no existe en hist.polity: su codigo hist_polity sigue
--     resolviendo, a la entidad de la superviviente (redireccion);
--   * cada linde de hist.territory_shape tiene su fila en geo.entidad_frontera con su
--     daterange y su geometria EXACTOS (scripts/verify_modelo_entidad.sql lo exige).
-- Codigos GESTIONADOS (los que esta funcion borra si sobran): hist_polity y
-- hist_territory siempre; wikidata/ohm_relation/iso_3166_3 de una polity, en entidades
-- de origen hist.polity o world.country; alfa-2/3 solo en entidades hist.polity (los
-- del pais actual son de world.country y no se tocan).
DECLARE
    v_pol bigint; v_nuevas bigint := 0; v_borr bigint := 0; v_ret bigint := 0;
    v_cb bigint := 0; v_cn bigint := 0; v_cc bigint := 0; v_fe bigint := 0; v_fb bigint := 0;
    n bigint; v_txt text;
BEGIN
    -- 1. Pais actual <-> polity elegida (orden de la 081 y del verify; desempate estable).
    DROP TABLE IF EXISTS tmp_shp_pais;
    CREATE TEMP TABLE tmp_shp_pais AS
    SELECT DISTINCT ON (h.entity_id) c.id AS country_id, h.entity_id AS polity_id, ce.id AS entidad_id
      FROM world.country c
      JOIN LATERAL (
            SELECT p.entity_id, p.possible
              FROM hist.entity_code ec
              JOIN hist.polity p ON p.entity_id = ec.entity_id
             WHERE ec.scheme = 'iso_3166_1_alpha3' AND ec.code = c.iso_a3::text
             ORDER BY upper_inf(p.possible) DESC, upper(p.possible) DESC NULLS FIRST, p.entity_id
             LIMIT 1) h ON true
      JOIN geo.entidad ce ON ce.origen_modelo = 'world.country' AND ce.codigo_legacy = c.id::text
     ORDER BY h.entity_id, c.id;

    -- 2. Entidad propia para toda polity que no es un pais actual.
    INSERT INTO geo.entidad (entity_id, tipo, nombre, vigencia, origen_modelo, codigo_legacy)
    SELECT CASE WHEN EXISTS (SELECT 1 FROM geo.entidad x WHERE x.entity_id = p.entity_id)
                THEN gen_random_uuid() ELSE p.entity_id END,
           'territorio',
           COALESCE(nm.name, 'hist:' || p.entity_id::text),
           CASE WHEN p.possible IS NULL OR isempty(p.possible) THEN '(,)'::daterange ELSE p.possible END,
           'hist.polity', p.entity_id::text
      FROM hist.polity p
      LEFT JOIN LATERAL (
            SELECT n.name FROM hist.entity_name n
             WHERE n.entity_id = p.entity_id
             ORDER BY n.is_primary DESC, (n.name ~ '^[A-Za-z]') DESC, n.name
             LIMIT 1) nm ON true
     WHERE NOT EXISTS (SELECT 1 FROM tmp_shp_pais s WHERE s.polity_id = p.entity_id)
       AND NOT EXISTS (SELECT 1 FROM geo.entidad e
                        WHERE e.origen_modelo = 'hist.polity' AND e.codigo_legacy = p.entity_id::text)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_nuevas = ROW_COUNT;
    INSERT INTO public.entities (id, entity_type)
    SELECT e.entity_id, e.tipo FROM geo.entidad e
     WHERE e.origen_modelo = 'hist.polity'
       AND NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);

    -- 3. Destino de cada polity viva.
    DROP TABLE IF EXISTS tmp_shp_dest;
    CREATE TEMP TABLE tmp_shp_dest AS
    SELECT p.entity_id AS polity_id, COALESCE(s.entidad_id, e.id) AS entidad_id,
           s.polity_id IS NOT NULL AS es_pais, p.possible
      FROM hist.polity p
      LEFT JOIN tmp_shp_pais s ON s.polity_id = p.entity_id
      LEFT JOIN geo.entidad e ON e.origen_modelo = 'hist.polity' AND e.codigo_legacy = p.entity_id::text;
    CREATE UNIQUE INDEX ON tmp_shp_dest (polity_id);
    SELECT count(*) INTO v_pol FROM tmp_shp_dest;

    -- Redirecciones: polity o territorio fusionados -> superviviente (cadena resuelta).
    DROP TABLE IF EXISTS tmp_shp_redir;
    CREATE TEMP TABLE tmp_shp_redir AS
    WITH RECURSIVE cadena AS (
        SELECT ec.entity_id AS origen, ec.code::uuid AS destino, 1 AS salto
          FROM hist.entity_code ec
         WHERE ec.scheme = 'superseded_by' AND ec.code ~ '^[0-9a-f-]{36}$'
        UNION ALL
        SELECT c.origen, ec.code::uuid, c.salto + 1
          FROM cadena c
          JOIN hist.entity_code ec ON ec.entity_id = c.destino AND ec.scheme = 'superseded_by'
         WHERE c.salto < 10
    )
    SELECT DISTINCT ON (origen) origen, destino FROM cadena ORDER BY origen, salto DESC;

    -- Territorio -> polity soberana (OHM: uno a uno).
    DROP TABLE IF EXISTS tmp_shp_terr;
    CREATE TEMP TABLE tmp_shp_terr AS
    SELECT DISTINCT ON (t.territory_id) t.territory_id, d.polity_id, d.entidad_id
      FROM hist.tie t
      JOIN tmp_shp_dest d ON d.polity_id = t.subject_id
     WHERE t.tie_type = 'sovereign_of'
     ORDER BY t.territory_id, upper_inf(t.possible) DESC, upper(t.possible) DESC NULLS FIRST, d.polity_id;
    CREATE UNIQUE INDEX ON tmp_shp_terr (territory_id);

    -- 4. Codigos deseados.
    DROP TABLE IF EXISTS tmp_shp_cod;
    CREATE TEMP TABLE tmp_shp_cod AS
    SELECT d.entidad_id, 'hist_polity'::text AS esquema, d.polity_id::text AS codigo, '(,)'::daterange AS vigencia
      FROM tmp_shp_dest d
    UNION
    SELECT tt.entidad_id, 'hist_territory', tt.territory_id::text, '(,)'::daterange FROM tmp_shp_terr tt
    UNION
    SELECT d.entidad_id, 'hist_polity', r.origen::text, '(,)'::daterange
      FROM tmp_shp_redir r JOIN tmp_shp_dest d ON d.polity_id = r.destino
     WHERE NOT EXISTS (SELECT 1 FROM hist.polity p WHERE p.entity_id = r.origen)
       AND NOT EXISTS (SELECT 1 FROM hist.territory t WHERE t.entity_id = r.origen)
    UNION
    SELECT tt.entidad_id, 'hist_territory', r.origen::text, '(,)'::daterange
      FROM tmp_shp_redir r JOIN tmp_shp_terr tt ON tt.territory_id = r.destino
     WHERE NOT EXISTS (SELECT 1 FROM hist.territory t WHERE t.entity_id = r.origen)
    UNION
    SELECT d.entidad_id, ec.scheme, ec.code, '(,)'::daterange
      FROM tmp_shp_dest d JOIN hist.entity_code ec ON ec.entity_id = d.polity_id
     WHERE ec.scheme IN ('wikidata', 'ohm_relation', 'iso_3166_3')
    UNION
    SELECT d.entidad_id, ec.scheme, ec.code,
           CASE WHEN d.possible IS NOT NULL AND NOT isempty(d.possible) THEN d.possible ELSE '(,)'::daterange END
      FROM tmp_shp_dest d JOIN hist.entity_code ec ON ec.entity_id = d.polity_id
     WHERE ec.scheme IN ('iso_3166_1_alpha2', 'iso_3166_1_alpha3') AND NOT d.es_pais;
    CREATE INDEX ON tmp_shp_cod (entidad_id, esquema, codigo);

    DROP TABLE IF EXISTS tmp_shp_codhist;
    CREATE TEMP TABLE tmp_shp_codhist AS
    SELECT DISTINCT ec.scheme, ec.code FROM hist.entity_code ec
      JOIN hist.polity p ON p.entity_id = ec.entity_id
     WHERE ec.scheme IN ('wikidata', 'ohm_relation', 'iso_3166_3', 'iso_3166_1_alpha2', 'iso_3166_1_alpha3');
    CREATE INDEX ON tmp_shp_codhist (scheme, code);

    DELETE FROM geo.entidad_codigo c
     USING geo.entidad e
     WHERE e.id = c.entidad_id
       AND (c.esquema IN ('hist_polity', 'hist_territory')
            OR (c.esquema IN ('wikidata', 'ohm_relation', 'iso_3166_3')
                AND e.origen_modelo IN ('hist.polity', 'world.country')
                AND EXISTS (SELECT 1 FROM tmp_shp_codhist h WHERE h.scheme = c.esquema AND h.code = c.codigo))
            OR (c.esquema IN ('iso_3166_1_alpha2', 'iso_3166_1_alpha3') AND e.origen_modelo = 'hist.polity'))
       AND NOT EXISTS (SELECT 1 FROM tmp_shp_cod d
                        WHERE d.entidad_id = c.entidad_id AND d.esquema = c.esquema
                          AND d.codigo = c.codigo AND d.vigencia = c.vigencia);
    GET DIAGNOSTICS v_cb = ROW_COUNT;

    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
    SELECT d.entidad_id, d.esquema, d.codigo, false, d.vigencia
      FROM tmp_shp_cod d
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                        WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema AND c.codigo = d.codigo)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_cn = ROW_COUNT;
    SELECT count(*) INTO v_cc FROM tmp_shp_cod d
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                        WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema AND c.codigo = d.codigo);
    IF v_cc > 0 THEN
        -- Un codigo que ya tiene OTRA entidad en un tiempo que se solapa (exclusion
        -- `entidad_codigo_unico_en_el_tiempo`): no se fuerza, se avisa.
        SELECT string_agg(x, ', ') INTO v_txt FROM (
            SELECT d.esquema || ':' || d.codigo || ' -> entidad ' || d.entidad_id AS x
              FROM tmp_shp_cod d
             WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                                WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema
                                  AND c.codigo = d.codigo)
             ORDER BY 1 LIMIT 10) y;
        RAISE NOTICE 'sincronizar_hist_polity: % codigos sin sitio (ya los tiene otra entidad en ese tiempo): %',
            v_cc, v_txt;
    END IF;

    -- 5. Entidades propias que sobran: su polity desaparecio (fusion) o ahora es un pais.
    DROP TABLE IF EXISTS tmp_shp_huerf;
    CREATE TEMP TABLE tmp_shp_huerf AS
    SELECT e.id AS entidad_id,
           COALESCE(d.entidad_id, dr.entidad_id) AS destino
      FROM geo.entidad e
      LEFT JOIN tmp_shp_dest d ON d.polity_id::text = e.codigo_legacy
      LEFT JOIN tmp_shp_redir r ON r.origen::text = e.codigo_legacy
      LEFT JOIN tmp_shp_dest dr ON dr.polity_id = r.destino
     WHERE e.origen_modelo = 'hist.polity'
       AND (d.polity_id IS NULL OR d.es_pais);
    -- Lo que no gestiona esta funcion (nombres, aristas, otros codigos) pasa al destino.
    UPDATE geo.entidad_nombre n SET entidad_id = h.destino
      FROM tmp_shp_huerf h
     WHERE n.entidad_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_nombre x
                        WHERE x.entidad_id = h.destino AND x.nombre = n.nombre
                          AND x.lang IS NOT DISTINCT FROM n.lang AND x.fuente_id = n.fuente_id
                          AND x.vigencia = n.vigencia);
    DELETE FROM geo.entidad_jerarquia j USING tmp_shp_huerf h
     WHERE h.destino IS NOT NULL
       AND ((j.padre_id = h.entidad_id AND j.hijo_id = h.destino)
            OR (j.hijo_id = h.entidad_id AND j.padre_id = h.destino));
    UPDATE geo.entidad_jerarquia j SET padre_id = h.destino
      FROM tmp_shp_huerf h WHERE j.padre_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia x
                        WHERE x.padre_id = h.destino AND x.hijo_id = j.hijo_id AND x.tipo = j.tipo
                          AND x.fuente_id = j.fuente_id AND x.vigencia && j.vigencia);
    UPDATE geo.entidad_jerarquia j SET hijo_id = h.destino
      FROM tmp_shp_huerf h WHERE j.hijo_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia x
                        WHERE x.hijo_id = h.destino AND x.padre_id = j.padre_id AND x.tipo = j.tipo
                          AND x.fuente_id = j.fuente_id AND x.vigencia && j.vigencia);
    -- Las que tienen datos o elecciones colgando (FK sin cascada) se quedan: borrarlas
    -- dejaria el dato sin sujeto. Se cuentan.
    DROP TABLE IF EXISTS tmp_shp_ref;
    CREATE TEMP TABLE tmp_shp_ref AS
    SELECT h.entidad_id FROM tmp_shp_huerf h
     WHERE EXISTS (SELECT 1 FROM indicadores.observacion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.circunscripcion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.jurisdiccion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.resultado o WHERE o.entidad_id = h.entidad_id);
    SELECT count(*) INTO v_ret FROM tmp_shp_ref;
    DELETE FROM geo.entidad e USING tmp_shp_huerf h
     WHERE e.id = h.entidad_id
       AND NOT EXISTS (SELECT 1 FROM tmp_shp_ref r WHERE r.entidad_id = h.entidad_id);
    GET DIAGNOSTICS v_borr = ROW_COUNT;

    -- 6. Fronteras: cada linde, con su daterange y su geometria exactos.
    INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, vigencia, vigencia_cierta, certeza,
                                      geom, geom_simple, origen_modelo, origen_id)
    SELECT tt.entidad_id, 'openhistoricalmap', COALESCE(s.possible, '(,)'::daterange),
           s.certain, s.certainty, s.geom_core, s.geom_simple, 'hist.territory_shape', s.id::text
      FROM hist.territory_shape s
      JOIN tmp_shp_terr tt ON tt.territory_id = s.territory_id
     WHERE s.geom_core IS NOT NULL AND (s.possible IS NULL OR NOT isempty(s.possible))
    ON CONFLICT (origen_modelo, origen_id) DO UPDATE
       SET entidad_id = EXCLUDED.entidad_id, fuente_id = EXCLUDED.fuente_id,
           vigencia = EXCLUDED.vigencia, vigencia_cierta = EXCLUDED.vigencia_cierta,
           certeza = EXCLUDED.certeza, geom = EXCLUDED.geom, geom_simple = EXCLUDED.geom_simple
     WHERE (geo.entidad_frontera.entidad_id, geo.entidad_frontera.vigencia,
            geo.entidad_frontera.vigencia_cierta, geo.entidad_frontera.certeza)
           IS DISTINCT FROM (EXCLUDED.entidad_id, EXCLUDED.vigencia, EXCLUDED.vigencia_cierta, EXCLUDED.certeza)
        OR md5(ST_AsEWKB(geo.entidad_frontera.geom)) IS DISTINCT FROM md5(ST_AsEWKB(EXCLUDED.geom));
    GET DIAGNOSTICS v_fe = ROW_COUNT;
    DELETE FROM geo.entidad_frontera f
     WHERE f.origen_modelo = 'hist.territory_shape'
       AND NOT EXISTS (SELECT 1 FROM hist.territory_shape s
                         JOIN tmp_shp_terr tt ON tt.territory_id = s.territory_id
                        WHERE s.id::text = f.origen_id
                          AND (s.possible IS NULL OR NOT isempty(s.possible)));
    GET DIAGNOSTICS v_fb = ROW_COUNT;

    -- 7. Nombre y vigencia de las entidades propias, desde su polity.
    UPDATE geo.entidad e
       SET nombre = COALESCE(nm.name, e.nombre),
           vigencia = CASE WHEN d.possible IS NULL OR isempty(d.possible) THEN '(,)'::daterange ELSE d.possible END,
           actualizado_en = now()
      FROM tmp_shp_dest d
      LEFT JOIN LATERAL (
            SELECT n.name FROM hist.entity_name n
             WHERE n.entity_id = d.polity_id
             ORDER BY n.is_primary DESC, (n.name ~ '^[A-Za-z]') DESC, n.name
             LIMIT 1) nm ON true
     WHERE e.id = d.entidad_id AND e.origen_modelo = 'hist.polity' AND NOT d.es_pais
       AND (e.nombre IS DISTINCT FROM COALESCE(nm.name, e.nombre)
            OR e.vigencia IS DISTINCT FROM
               CASE WHEN d.possible IS NULL OR isempty(d.possible) THEN '(,)'::daterange ELSE d.possible END);

    DROP TABLE IF EXISTS tmp_shp_pais, tmp_shp_dest, tmp_shp_redir, tmp_shp_terr, tmp_shp_cod,
                         tmp_shp_codhist, tmp_shp_huerf, tmp_shp_ref;
    RETURN QUERY SELECT v_pol, v_nuevas, v_borr, v_ret, v_cb, v_cn, v_cc, v_fe, v_fb;
END
$$;

DROP MATERIALIZED VIEW hist.cobertura_anual;

CREATE MATERIALIZED VIEW hist.cobertura_anual AS
WITH anios AS (
    -- Antes de Cristo, cada siglo desde el 3000 a. C. (`make_date` con año negativo es
    -- a. C., sin año 0: -100 es el 100 a. C., igual que el eje de la web).
    SELECT generate_series(-3000, -100, 100) AS anio
    UNION ALL SELECT 1
    UNION ALL SELECT generate_series(10, 1490, 10)
    UNION ALL SELECT generate_series(1500, extract(year FROM current_date)::int, 1)
),
referencia AS MATERIALIZED (
    SELECT ST_Area(ST_Union(geom_simple)::geography) / 1e6 AS km2
      FROM world.country_boundary
     WHERE source_id = 'geoboundaries_cgaz'
),
porAnio AS (
    -- El 1 de julio, como `fechaDeAsOf` en la app. Area del RECORTE a la tierra de hoy;
    -- conteos de la tabla BASE. `n_lindes` cuenta TERRITORIOS (el mapa pinta una linde
    -- por territorio y fecha), no filas: dos versiones que se solapan un año son una.
    SELECT a.anio,
           COALESCE(
               ST_Area(
                   ST_Union(t.geom) FILTER (WHERE s."precision" <> 'unknown')::geography
               ) / 1e6, 0) AS km2,
           count(DISTINCT s.territory_id) FILTER (WHERE s."precision" <> 'unknown') AS n_lindes,
           count(s.id) FILTER (WHERE s."precision" = 'unknown') AS n_sin_fecha
      FROM anios a
      LEFT JOIN hist.territory_shape s
             ON s.possible @> make_date(a.anio, 7, 1)
      LEFT JOIN hist.shape_tierra t ON t.shape_id = s.id
     GROUP BY a.anio
)
SELECT p.anio,
       round(p.km2::numeric, 0) AS km2,
       round((p.km2 / r.km2 * 100)::numeric, 1) AS pct_2020,
       p.n_lindes::int AS n_lindes,
       p.n_sin_fecha::int AS n_sin_fecha
  FROM porAnio p CROSS JOIN referencia r
 ORDER BY p.anio
WITH NO DATA;

CREATE UNIQUE INDEX ix_cobertura_anual_anio ON hist.cobertura_anual (anio);

COMMENT ON MATERIALIZED VIEW hist.cobertura_anual IS
    'Cobertura del mapa histórico por año (desde el 3000 a. C., cada siglo hasta el 1, cada década hasta 1490, cada año después): km² de tierra firme de hoy con linde conocida y su % sobre 2020; n_lindes = territorios con linde ese día. La puebla hist-ohm-sync (shape_tierra primero); sin poblar, la app lo dice.';


DROP FUNCTION hist.shape_de(text, date);
DROP FUNCTION hist.instantanea_en(text, date);
DROP TABLE staging.hist_cruce;
DROP TABLE staging.hist_identidad_propuesta;
DROP TABLE hist.equivalencia;
DROP FUNCTION hist.equivalencia_valida();
DROP TABLE hist.fuente_informe;

-- Los datos de cada fuente, por sus afirmaciones. Lo de la interpretacion por defecto no se toca.
CREATE TEMP TABLE tmp_160_asrt ON COMMIT DROP AS
SELECT ia.assertion_id
  FROM hist.interpretation_assertion ia
  JOIN hist.interpretation i ON i.id = ia.interpretation_id
 WHERE i.key IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas');
CREATE TEMP TABLE tmp_160_terr ON COMMIT DROP AS
SELECT DISTINCT t.territory_id AS id FROM hist.tie t JOIN tmp_160_asrt a USING (assertion_id)
UNION
SELECT DISTINCT s.territory_id FROM hist.territory_shape s JOIN tmp_160_asrt a USING (assertion_id);
CREATE TEMP TABLE tmp_160_pol ON COMMIT DROP AS
SELECT p.entity_id AS id FROM hist.polity p JOIN tmp_160_asrt a USING (assertion_id);
CREATE TEMP TABLE tmp_160_ev ON COMMIT DROP AS
SELECT e.entity_id AS id FROM hist.event e JOIN tmp_160_asrt a USING (assertion_id);

-- Los nodos de public.entities de todo lo que se borra, para no dejarlos huerfanos.
CREATE TEMP TABLE tmp_160_nodos ON COMMIT DROP AS
SELECT id FROM tmp_160_pol UNION SELECT id FROM tmp_160_terr UNION SELECT id FROM tmp_160_ev
UNION SELECT s.entity_id FROM hist.source s
       WHERE s.raw_source_id IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas')
          OR (s.source_kind = 'bibliography' AND s.note LIKE 'chronoatlas:%');

DELETE FROM hist.relation r USING tmp_160_asrt a WHERE r.assertion_id = a.assertion_id;
DELETE FROM hist.territory_shape s USING tmp_160_asrt a WHERE s.assertion_id = a.assertion_id;
DELETE FROM hist.tie t USING tmp_160_asrt a WHERE t.assertion_id = a.assertion_id;
DELETE FROM hist.event_participant ep USING tmp_160_ev e WHERE ep.event_id = e.id;
DELETE FROM hist.event e USING tmp_160_ev x WHERE e.entity_id = x.id;
DELETE FROM hist.entity_code c USING tmp_160_asrt a WHERE c.assertion_id = a.assertion_id;
DELETE FROM hist.entity_name n USING tmp_160_asrt a WHERE n.assertion_id = a.assertion_id;
DELETE FROM hist.territory t USING tmp_160_terr x
 WHERE t.entity_id = x.id
   AND NOT EXISTS (SELECT 1 FROM hist.territory_shape s WHERE s.territory_id = t.entity_id)
   AND NOT EXISTS (SELECT 1 FROM hist.tie k WHERE k.territory_id = t.entity_id);
DELETE FROM hist.polity p USING tmp_160_pol x WHERE p.entity_id = x.id;

DELETE FROM hist.interpretation_assertion ia USING tmp_160_asrt a WHERE ia.assertion_id = a.assertion_id;
DELETE FROM hist.assertion s USING tmp_160_asrt a WHERE s.id = a.assertion_id;
DELETE FROM hist.source s WHERE s.raw_source_id IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas');
-- Las fichas bibliograficas de ChronoAtlas no tienen raw_source_id: las distingue su url.
DELETE FROM hist.source s
 WHERE s.source_kind = 'bibliography' AND s.note LIKE 'chronoatlas:%'
   AND NOT EXISTS (SELECT 1 FROM hist.assertion a WHERE a.source_id = s.entity_id);

DELETE FROM public.entities e USING tmp_160_nodos n
 WHERE e.id = n.id
   AND NOT EXISTS (SELECT 1 FROM hist.polity x WHERE x.entity_id = e.id)
   AND NOT EXISTS (SELECT 1 FROM hist.territory x WHERE x.entity_id = e.id)
   AND NOT EXISTS (SELECT 1 FROM hist.event x WHERE x.entity_id = e.id)
   AND NOT EXISTS (SELECT 1 FROM hist.source x WHERE x.entity_id = e.id);

DROP VIEW IF EXISTS hist.v_event_interp;
DROP VIEW hist.v_polity_interp;
DROP VIEW hist.v_entity_code_interp;
DROP VIEW hist.v_name_interp;
DROP VIEW hist.v_tie_interp;
DROP VIEW hist.v_shape_interp;
DROP VIEW hist.v_shape_base;
DROP VIEW hist.v_polity;

DROP INDEX IF EXISTS hist.ux_entity_code_primario_fuente;
DROP INDEX IF EXISTS hist.ux_source_raw_source;
DROP TRIGGER IF EXISTS tg_raw_sources_permisos ON raw.raw_sources;
DROP FUNCTION IF EXISTS hist.permisos_de_fuente_liberada();
DROP TRIGGER IF EXISTS tg_linde_con_derivados ON hist.territory_shape;
DROP FUNCTION IF EXISTS hist.linde_con_derivados_no_se_va();
DROP TRIGGER IF EXISTS tg_enlace_protegido ON hist.interpretation_assertion;
DROP TRIGGER IF EXISTS tg_politica_protegida ON hist.interpretacion_fuente;
DROP FUNCTION IF EXISTS hist.enlace_y_politica_protegidos();
DROP TRIGGER tg_defecto_no_aislada ON hist.interpretation;
DROP FUNCTION hist.defecto_no_aislada();
DROP TRIGGER tg_politica_coherente ON hist.interpretacion_fuente;
DROP FUNCTION hist.politica_coherente();
DROP TRIGGER tg_afirmacion_sin_compartir ON hist.interpretation_assertion;
DROP FUNCTION hist.afirmacion_sin_compartir();
DROP TRIGGER tg_entidad_frontera_defecto ON geo.entidad_frontera;
DROP TRIGGER tg_linde_editorial_defecto ON hist.linde_editorial;
DROP TRIGGER tg_reparto_solape_defecto ON hist.reparto_solape;
DROP TRIGGER tg_reparto_area_pieza_defecto ON hist.reparto_area_pieza;
DROP TRIGGER tg_reparto_area_defecto ON hist.reparto_area;
DROP TRIGGER tg_shape_tierra_defecto ON hist.shape_tierra;
DROP FUNCTION hist.exige_linde_defecto();
DROP FUNCTION hist.linde_es_de_defecto(uuid);

DROP VIEW hist.v_interpretacion_licencia;
DROP TABLE hist.interpretacion_fuente;

-- La vigilancia, los documentos y las capturas de estas fuentes cuelgan de raw_sources.
UPDATE raw.raw_sources SET ingestion_status = 'candidate', licencia_clasificacion = NULL,
       licencia_evidencia_id = NULL
 WHERE source_id IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas');
DELETE FROM raw.raw_license_evidence
 WHERE source_id IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas');
DELETE FROM raw.raw_snapshots sn USING raw.raw_documents d
 WHERE sn.document_id = d.id
   AND d.source_id IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas');
DELETE FROM raw.raw_documents
 WHERE source_id IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas');
DELETE FROM raw.raw_sources
 WHERE source_id IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas');

DELETE FROM hist.interpretation
 WHERE key IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas');

DELETE FROM hist.vocab WHERE kind IN ('source_kind', 'code_scheme', 'boundary_kind')
   OR (kind = 'polity_kind' AND key = 'dataset_unit');
