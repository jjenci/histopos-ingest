-- Lindes editoriales: correcciones propias que conviven con las de OpenHistoricalMap (154).
--
-- POR QUE. `hist-ohm-sync` (134) deja `hist.territory_shape` como dice OHM, y lo que
-- falla es dato de OHM: relaciones con el contorno abierto (Chile 1898-1899, a 0,076°
-- de cerrar), versiones sin ways (el Reino de Francia de 1050-1648) o huecos de
-- cronologia. Hace falta corregir lo nuestro sin que el sync siguiente lo deshaga, sin
-- bifurcar OHM y con la correccion lista para devolverla a OHM.
--
-- LA REGLA (la misma que la 108 para las relaciones). Una correccion es UNA FILA MAS de
-- `hist.territory_shape`, con `src_ref = 'editorial:<clave>'` y una afirmacion editorial
-- (`source_id` NULL, `evidence_kind = 'reconstructed'`, la confianza de la fila). El sync
-- solo lee y escribe lindes `ohm_relation:N` (`_estado`), asi que no la toca; si funde
-- dos polities, la linde editorial se va con su territorio como las demas. Y
-- `hist.v_shape`, que es lo que leen el mapa (`getGeomPaisesHist`) y el reparto
-- (`hist.lindes_en`, 143), oculta cualquier linde NO editorial de un territorio cuando
-- una editorial de la interpretacion por defecto se le solapa en vigencia. La linde de
-- OHM no se borra: sigue en la tabla para comparar, y vuelve a verse cuando se retira
-- la editorial.
--
-- QUE ANADE.
--   1. `hist.linde_editorial`: el registro de cada linde editorial (nota, fuente,
--      licencia, confianza, que relaciones de OHM sustituye) y su ciclo de contribucion
--      a OHM (pendiente -> enviado -> en_ohm). La fila se queda cuando la linde se
--      retira: es la constancia de que se corrigio y de donde fue a parar.
--   2. Un indice parcial para las lindes editoriales y `hist.v_shape` con la precedencia
--      (mismas columnas, tipos y orden que la 114: CREATE OR REPLACE).
--   3. Cinco columnas en `hist.ohm_relacion_informe` para localizar y puntuar los
--      rechazos: vigencia, `fixme` de OHM, extension de sus ways y extremos abiertos.
--   4. `hist.huecos_ohm()`: el backlog puntuado de huecos (rechazos, saltos de
--      cronologia, entidades sin linde y nombres repetidos), sobre lo que pinta el mapa.
--   5. El comando `hist-lindes-load` en la cola (`ops.comando`; su par es worker.COMANDOS).
--
-- QUE NO HACE. No carga ninguna linde (lo hace `datamaps-ingest hist-lindes-load` desde
-- `catalogs/hist_lindes_editoriales.csv`) y no comprueba datos: una BD vacia pasa esta
-- migracion. `geo.sincronizar_hist_polity()` no cambia: en el espejo `geo.*` la linde
-- editorial sale con `fuente_id = 'openhistoricalmap'` (la capa historica); su
-- procedencia real se lee de `hist.v_shape` y de `hist.linde_editorial`.

-- ── 1. Registro de lindes editoriales ─────────────────────────────────────────

CREATE TABLE hist.linde_editorial (
    clave            text PRIMARY KEY CHECK (clave ~ '^[a-z0-9_]+$'),
    -- La linde viva. NULL cuando ya no la hay (en_ohm, retirada). RESTRICT: nada puede
    -- borrar una linde editorial sin pasar antes por su registro.
    shape_id         uuid UNIQUE REFERENCES hist.territory_shape(id) ON DELETE RESTRICT,
    polity_ref       text NOT NULL CHECK (polity_ref ~ '^(wikidata|ohm_relation|alias):.+'),
    metodo           text NOT NULL
                     CHECK (metodo IN ('cosido', 'copia_ohm', 'dibujo', 'union', 'recorte')),
    fuente           text NOT NULL CHECK (btrim(fuente) <> ''),
    licencia_fuente  text NOT NULL CHECK (btrim(licencia_fuente) <> ''),
    confianza        text NOT NULL
                     CHECK (confianza IN ('certain', 'probable', 'possible', 'doubtful')),
    nota             text NOT NULL CHECK (btrim(nota) <> ''),
    sustituye        bigint[] NOT NULL DEFAULT '{}',
    ohm_estado       text NOT NULL DEFAULT 'pendiente'
                     CHECK (ohm_estado IN ('pendiente', 'enviado', 'en_ohm', 'no_contribuible',
                                           'retirada')),
    ohm_changeset    bigint,
    ohm_relacion     bigint,
    ohm_fecha        date,
    ohm_motivo       text,
    actualizado_en   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT linde_editorial_viva_segun_estado
        CHECK ((ohm_estado IN ('en_ohm', 'retirada')) = (shape_id IS NULL)),
    CONSTRAINT linde_editorial_enviado_con_changeset
        CHECK (ohm_estado <> 'enviado' OR ohm_changeset IS NOT NULL),
    CONSTRAINT linde_editorial_no_contribuible_con_motivo
        CHECK (ohm_estado <> 'no_contribuible' OR btrim(coalesce(ohm_motivo, '')) <> ''),
    -- A OHM (CC0) solo puede ir lo que sale de datos CC0 o de dominio publico. Lo que
    -- se dibujo desde otra cosa queda como no_contribuible, con su motivo.
    CONSTRAINT linde_editorial_licencia_contribuible
        CHECK (ohm_estado IN ('no_contribuible', 'retirada')
               OR licencia_fuente IN ('CC0-1.0', 'PD'))
);
COMMENT ON TABLE hist.linde_editorial IS
'Registro de las lindes editoriales (154): una fila por correccion propia de una frontera historica, con su nota, fuente, licencia y confianza, y su ciclo de contribucion a OpenHistoricalMap. Lo escribe `datamaps-ingest hist-lindes-load` desde catalogs/hist_lindes_editoriales.csv. La fila sobrevive a la linde: cuando OHM trae la correccion (en_ohm) o se retira, shape_id queda NULL y la fila es la constancia.';
COMMENT ON COLUMN hist.linde_editorial.clave IS
'Clave estable de la correccion; la linde lleva src_ref = ''editorial:<clave>''.';
COMMENT ON COLUMN hist.linde_editorial.shape_id IS
'La linde viva en hist.territory_shape; NULL si ohm_estado es en_ohm o retirada.';
COMMENT ON COLUMN hist.linde_editorial.polity_ref IS
'La entidad cuya linde se corrige: wikidata:Q..., ohm_relation:N o alias:<clave de hist_alias_principal.csv>.';
COMMENT ON COLUMN hist.linde_editorial.metodo IS
'Como se obtuvo la geometria: cosido (cerrar un contorno de OHM con puentes rectos), copia_ohm (la geometria de otra version de OHM), dibujo (trazada a mano desde la fuente), union o recorte de otras lindes.';
COMMENT ON COLUMN hist.linde_editorial.fuente IS
'De donde sale la geometria (relaciones de OHM, atlas de dominio publico...). Obligatoria.';
COMMENT ON COLUMN hist.linde_editorial.licencia_fuente IS
'Licencia de la fuente. Solo CC0-1.0 o PD (dominio publico) se pueden contribuir a OHM.';
COMMENT ON COLUMN hist.linde_editorial.sustituye IS
'Relaciones de OHM cuyo hueco rellena o que corrige (las del informe de rechazos).';
COMMENT ON COLUMN hist.linde_editorial.ohm_estado IS
'pendiente: sin enviar. enviado: subido a OHM (ohm_changeset). en_ohm: el sync ya trae la correccion y la linde editorial se retiro. no_contribuible: la fuente no es CC0/PD (ohm_motivo). retirada: la linde editorial ya no se usa.';

-- ── 2. Precedencia en hist.v_shape ────────────────────────────────────────────

CREATE INDEX ix_shape_editorial ON hist.territory_shape (territory_id)
    WHERE src_ref LIKE 'editorial:%';
COMMENT ON INDEX hist.ix_shape_editorial IS
'Lindes editoriales por territorio (154): el anti-join de hist.v_shape lo recorre por cada linde.';

-- MISMAS COLUMNAS, MISMOS TIPOS, MISMO ORDEN que en la 114: la web la lee y
-- hist.lindes_en (143) depende de ella. Dos ramas (UNION ALL) y no un OR: con el OR el
-- NOT EXISTS es un subplan por cada linde; en su rama propia es un anti-join por hash
-- contra las pocas lindes editoriales. Sin CTE a proposito: una CTE usada dos veces se
-- materializaria con todas las geometrias.
CREATE OR REPLACE VIEW hist.v_shape AS
SELECT sh.id, sh.territory_id, sh.geom_core, sh.geom_simple, sh.certainty,
       sh.boundary_kind, sh.start_earliest, sh.start_latest, sh.end_earliest,
       sh.end_latest, sh."precision", sh.certain, sh.possible, sh.src_ref,
       sh.assertion_id,
       a.evidence_kind, a.confidence,
       COALESCE(s.title, 'Editorial') AS fuente, COALESCE(s.license, 'editorial') AS licencia
FROM hist.territory_shape sh
JOIN hist.assertion a ON a.id = sh.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id
WHERE sh.src_ref LIKE 'editorial:%'
UNION ALL
SELECT sh.id, sh.territory_id, sh.geom_core, sh.geom_simple, sh.certainty,
       sh.boundary_kind, sh.start_earliest, sh.start_latest, sh.end_earliest,
       sh.end_latest, sh."precision", sh.certain, sh.possible, sh.src_ref,
       sh.assertion_id,
       a.evidence_kind, a.confidence,
       s.title AS fuente, s.license AS licencia
FROM hist.territory_shape sh
JOIN hist.assertion a ON a.id = sh.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id
WHERE COALESCE(sh.src_ref, '') NOT LIKE 'editorial:%'
  AND NOT EXISTS (
        SELECT 1
          FROM hist.territory_shape e
          JOIN hist.interpretation_assertion ia2 ON ia2.assertion_id = e.assertion_id
          JOIN hist.interpretation i2 ON i2.id = ia2.interpretation_id AND i2.is_default
         WHERE e.territory_id = sh.territory_id
           AND e.src_ref LIKE 'editorial:%'
           AND e.possible && sh.possible);
COMMENT ON VIEW hist.v_shape IS
'Lindes segun la interpretacion por defecto, con fuente y licencia. Si una linde editorial (src_ref editorial:<clave>, 154) de un territorio se solapa en vigencia con otra de ese territorio, solo se ve la editorial: la otra sigue en hist.territory_shape. Es lo que pintan el mapa historico y hist.lindes_en.';

-- ── 3. Informe de OHM: vigencia, fixme y donde esta el hueco ─────────────────

ALTER TABLE hist.ohm_relacion_informe
    ADD COLUMN start_earliest    date,
    ADD COLUMN end_latest        date,
    ADD COLUMN extension         geometry(Polygon, 4326),
    ADD COLUMN extremos_abiertos geometry(MultiPoint, 4326),
    ADD COLUMN fixme             text;
COMMENT ON COLUMN hist.ohm_relacion_informe.start_earliest IS
'Inicio de la vigencia de la relacion (como hist.territory_shape), aunque no se cargara.';
COMMENT ON COLUMN hist.ohm_relacion_informe.end_latest IS
'Fin EXCLUSIVO de la vigencia de la relacion, aunque no se cargara.';
COMMENT ON COLUMN hist.ohm_relacion_informe.extension IS
'Rectangulo que envuelve los ways de la relacion: donde esta, aunque no cierre.';
COMMENT ON COLUMN hist.ohm_relacion_informe.extremos_abiertos IS
'Extremos de los tramos del contorno que siguen abiertos tras coser (solo rechazos por contorno abierto): por donde hay que cerrarla.';
COMMENT ON COLUMN hist.ohm_relacion_informe.fixme IS
'Etiquetas fixme, fixme:* y FIXME de la relacion en OHM, unidas con " | ".';

-- ── 4. Backlog de huecos ──────────────────────────────────────────────────────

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
COMMENT ON FUNCTION hist.huecos_ohm() IS
'Backlog de huecos de las fronteras historicas de OHM (154), sobre hist.v_shape (lo que pinta el mapa, lindes editoriales incluidas). tipo: rechazo (relacion no cargada cuya vigencia no tapa ninguna linde del territorio; vigencia = lo que sigue sin linde), cronologia (salto entre lindes consecutivas de un territorio que no explica un rechazo), sin_linde (polity de OHM sin ninguna linde ni rechazo), nombre_repetido (un nombre primario de varias entidades con vigencias solapadas; accion identidad: catalogo de alias, no lindes). km2 de la linde mas cercana en el tiempo, la extension de los ways, el pais actual o la mediana (km2_fuente). zoom_min = zoom al que la mancha mide 4 px en teselas de 512. vecinas = territorios con linde coetanea a menos de 1 grado. impacto = ln(1+km2)*ln(1+min(anios,500))*factor de zoom*(1+0,1*min(vecinas,10)); puntos = impacto*facilidad*peso (0,3 los nombres). Uso: scripts/backlog_huecos_ohm.sql.';

-- ── 5. El comando en la cola ──────────────────────────────────────────────────

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('hist-lindes-load', 'Cargar las lindes editoriales de fronteras historicas',
     'Carga catalogs/hist_lindes_editoriales.csv (correcciones propias de fronteras de '
     'OpenHistoricalMap, cada una con nota, fuente, licencia y confianza) como lindes '
     'editoriales que prevalecen sobre las de OHM en el mapa. Idempotente. Lanzar '
     'hist-reparto despues. Con --dry-run hace todo y deshace.',
     'geo',
     '[{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false}]',
     true, 1800, false, 47)
ON CONFLICT (clave) DO NOTHING;
