-- Sincronizacion reproducible de OpenHistoricalMap: `hist-ohm-sync` (134).
--
-- ORDEN DE DESPLIEGUE. Va despues de la 133 (grafia canonica de los ids de OHM) y, como
-- ella, DESPUES de desplegar la web que deja de leer `hist.polity.note`. Ninguna de las
-- piezas de aqui carga datos (la trampa de las 042/045): las rellena el comando
-- `datamaps-ingest hist-ohm-sync`. Entre esta migracion y la primera sincronizacion,
-- `hist.cobertura_anual` queda SIN POBLAR y la web dice «cobertura no calculada».
--
-- QUE TRAE.
--   1. Cinco tipos de entidad no estatal en `hist.vocab` (polity_kind): culture,
--      occupation, reservation, condominium, disputed_territory. Se clasifican y SE
--      DIBUJAN igual que los estados; el tipo es informativo (decision del usuario).
--   2. `hist.ohm_relacion_informe`: por que cada relacion de OHM se cargo o no. La
--      reescribe cada sincronizacion. Sin ella «faltan fronteras» no se puede medir.
--   3. `geo.sincronizar_hist_polity()`: la logica de la 081 (polity -> geo.entidad,
--      fusion con el pais actual, codigos, fronteras) hecha RE-EJECUTABLE. La 081 la
--      corrio una vez y `geo.entidad_frontera` quedo congelada.
--   4. `hist.cobertura_anual` con el eje extendido a antes de Cristo (cada 100 años desde
--      el 3000 a. C.) y `n_lindes` contando TERRITORIOS distintos, que es lo que pinta el
--      mapa (una linde por territorio y fecha).
--   5. El comando `hist-ohm-sync` en la cola (`ops.comando`; su par es worker.COMANDOS).

-- ── 1. Vocabulario ────────────────────────────────────────────────────────────

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
    ('polity_kind', 'culture', 'Cultura arqueologica',
     'Extension de una cultura arqueologica (Uruk, Yamnaya, Longshan): no es un estado. OHM la dibuja como linde de pais.', 300),
    ('polity_kind', 'occupation', 'Ocupacion militar',
     'Territorio bajo ocupacion o administracion militar de otra potencia (zonas de ocupacion, administraciones militares).', 310),
    ('polity_kind', 'reservation', 'Reserva indigena',
     'Reserva o territorio indigena delimitado por otro estado.', 320),
    ('polity_kind', 'condominium', 'Condominio',
     'Territorio cuya soberania comparten dos o mas estados (Tanger, Nuevas Hebridas).', 330),
    ('polity_kind', 'disputed_territory', 'Territorio en disputa',
     'Area reclamada a la vez por varios estados o zona neutral entre ellos.', 340)
ON CONFLICT (kind, key) DO NOTHING;

-- ── 2. Informe por relacion ──────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS hist.ohm_relacion_informe (
    relation_id        bigint PRIMARY KEY,
    estado             text NOT NULL CHECK (estado IN ('cargada', 'rechazada', 'inverosimil')),
    motivo             text NOT NULL DEFAULT '',
    nombre             text,
    tramos             integer,
    abiertos           integer,
    hueco_max_grados   double precision,
    puentes            integer,
    roles_corregidos   integer,
    avisos_fecha       text[] NOT NULL DEFAULT '{}',
    grupo_ref          text,
    polity_id          uuid,
    union_heuristica   boolean NOT NULL DEFAULT false,
    timestamp_osm_base timestamptz,
    actualizado_en     timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE hist.ohm_relacion_informe IS
'Una fila por relacion admin_level=2 de OpenHistoricalMap en la ultima sincronizacion (hist-ohm-sync, 134): si su linde entro en hist.territory_shape y, si no, por que (contorno abierto y hueco mayor, sin ways outer, version inverosimil). grupo_ref es la identidad de la entidad (wikidata:Q… u ohm_relation:N) y union_heuristica dice si la version sin QID se unio a otra por nombre + fechas + solape.';

-- ── 3. Polity -> geo.entidad, re-ejecutable ──────────────────────────────────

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
COMMENT ON FUNCTION geo.sincronizar_hist_polity() IS
'Re-ejecutable (134): cada hist.polity a su geo.entidad (la del pais actual si es la polity mas reciente con su alpha-3, si no la propia), codigos hist_polity/hist_territory/wikidata/ohm_relation/ISO, redirecciones de polities fusionadas (superseded_by) y una geo.entidad_frontera por linde de hist.territory_shape. La llama hist-ohm-sync.';

-- ── 4. Cobertura por año, con eje antes de Cristo ────────────────────────────
-- BLOQUE MATVIEW (las pruebas contra la BD compartida lo aplican aparte: DROP/CREATE
-- toma un lock exclusivo).

DROP MATERIALIZED VIEW IF EXISTS hist.cobertura_anual;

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

-- FIN BLOQUE MATVIEW

-- ── 5. El comando en la cola ─────────────────────────────────────────────────
-- Sin punto y coma dentro de las cadenas: tests/test_worker.py corta la semilla por el
-- primero.

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('hist-ohm-sync', 'Sincronizar fronteras historicas (OpenHistoricalMap)',
     'Descarga las lindes de pais de OpenHistoricalMap (Overpass), las ensambla, agrupa '
     'sus versiones en entidades, las enlaza con los paises actuales y deja hist.* y el '
     'modelo de entidades al dia. Con --dry-run hace todo y deshace. Con --sin-cobertura '
     'no recalcula hist.cobertura_anual (unos 30 min).',
     'geo',
     '[{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false},'
      '{"nombre":"sin_cobertura","flag":"--sin-cobertura","tipo":"bool","requerido":false}]',
     true, 7200, false, 45)
ON CONFLICT (clave) DO NOTHING;
