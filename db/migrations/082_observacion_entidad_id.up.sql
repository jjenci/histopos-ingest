-- Explorador de Agentes · fase 2 · los datos apuntan a la entidad (082).
--
-- POR QUE. `indicadores.observacion` localiza cada dato con un par de texto
-- (nivel, codigo_ine) y tres vocabularios distintos de nivel. Peor: 949.417 filas
-- (el 23 % del almacen) llevan nivel='nacional' y codigo NULL, que significa
-- "Espana" por convenio implicito, mientras otras 5.826 dicen nivel='pais',
-- codigo='ESP'. Son la misma entidad y nada lo dice. El explorador necesita
-- preguntar "que series tiene ESTE agente" por su id, no por un par de texto.
--
-- QUE ANADE.
--   1. `indicadores.nivel_esquema`: como se traduce cada `nivel` de observacion a
--      un esquema de `geo.entidad_codigo` (pais -> iso_3166_1_alpha3, municipio ->
--      ine_municipio…) o a una entidad fija (nacional -> la raiz de geo.*). Es una
--      TABLA, no un CASE: un nivel nuevo es una fila, no un despliegue.
--   2. `indicadores.resolver_entidad(nivel, codigo, fecha)` sobre esa tabla.
--   3. `observacion.entidad_id` (FK a geo.entidad) + backfill de todas las filas +
--      un trigger BEFORE INSERT que lo rellena: asi TODO cargador —incluidos los
--      que aun no se han commiteado en otras ramas— escribe doble sin tocar Python.
--   4. Las entidades que las observaciones nombran y el censo no tiene (hoy dos
--      municipios extintos, 36011 Cerdedo y 36012 Cotobade, fusionados en 2016 en
--      36902) se dan de alta como lo que son: entidades con vigencia cerrada.
--   5. `indicadores.catalogo_entidad_serie`: matview "que series tiene este
--      agente", una fila por (entidad_id, serie_id) con su rango de anos, enganchada
--      a `indicadores.refrescar_catalogo()`.
--   6. `v_observacion` gana `entidad_id` al final (CREATE OR REPLACE solo admite
--      anadir columnas al final).
--
-- Sobre una BD vacia no hace nada mas que crear estructura: la fila 'nacional' de
-- nivel_esquema solo entra si existe la raiz de geo.*.

CREATE TABLE indicadores.nivel_esquema (
    nivel           text PRIMARY KEY,
    esquema         text,
    entidad_fija_id bigint REFERENCES geo.entidad(id) ON DELETE CASCADE,
    -- Para elegir con que par (nivel, codigo) se abre una entidad en el mapa cuando
    -- tiene varios (Espana es 'nacion'/ES y 'pais'/ESP): el menor gana.
    prioridad       smallint NOT NULL DEFAULT 100,
    nota            text,
    CONSTRAINT nivel_esquema_resuelve CHECK (esquema IS NOT NULL OR entidad_fija_id IS NOT NULL)
);
COMMENT ON TABLE indicadores.nivel_esquema IS
    'Traduce el nivel textual de una observacion al esquema de codigo con el que se resuelve su entidad, o a una entidad fija cuando el nivel no lleva codigo (nacional = la raiz de geo.*).';

INSERT INTO indicadores.nivel_esquema (nivel, esquema, prioridad, nota) VALUES
    ('nacion',    'iso_3166_1_alpha2', 10, 'el nivel raiz del mapa de geo.* (codigo ES); no aparece en observacion'),
    ('ccaa',      'ine_ccaa',          20, NULL),
    ('provincia', 'ine_provincia',     30, NULL),
    ('municipio', 'ine_municipio',     40, NULL),
    ('seccion',   'ine_seccion',       50, NULL),
    ('mesa',      'ine_mesa',          60, NULL),
    ('pais',      'iso_3166_1_alpha3', 70, 'codigo_ine lleva el alpha-3')
ON CONFLICT DO NOTHING;

-- 'nacional' sin codigo = la raiz del modelo geo.* (hoy Espana). A partir de aqui
-- "nacional" deja de ser un nivel: es esa entidad.
INSERT INTO indicadores.nivel_esquema (nivel, esquema, entidad_fija_id, prioridad, nota)
SELECT 'nacional', NULL, e.id, 90, 'codigo NULL: siempre significo la raiz de geo.*'
  FROM geo.nacion n JOIN geo.entidad e ON e.entity_id = n.entity_id
 WHERE n.deleted_at IS NULL
 ORDER BY n.id LIMIT 1
ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION indicadores.resolver_entidad(
    p_nivel text, p_codigo text, p_fecha date DEFAULT NULL
) RETURNS bigint
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(ne.entidad_fija_id,
                    CASE WHEN p_codigo IS NULL THEN NULL
                         ELSE geo.entidad_por_codigo(ne.esquema, p_codigo, p_fecha) END)
      FROM indicadores.nivel_esquema ne
     WHERE ne.nivel = p_nivel
$$;

-- ── Entidades que solo existen en las observaciones ─────────────────────────
-- Un codigo que ninguna tabla propietaria conoce es casi siempre una unidad
-- extinta. Entra como entidad con procedencia 'indicadores.observacion' para que
-- ninguna observacion quede sin sujeto; el nombre y la vigencia se afinan abajo
-- para los casos conocidos.
INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
SELECT gen_random_uuid(), 'territorio',
       ne.esquema || ' ' || x.codigo_ine || ' (sin ubicación en el censo)',
       'indicadores.observacion', ne.esquema || ':' || x.codigo_ine
  FROM (SELECT DISTINCT nivel, codigo_ine FROM indicadores.observacion WHERE codigo_ine IS NOT NULL) x
  JOIN indicadores.nivel_esquema ne ON ne.nivel = x.nivel AND ne.esquema IS NOT NULL
 WHERE geo.entidad_por_codigo(ne.esquema, x.codigo_ine) IS NULL
ON CONFLICT DO NOTHING;

INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
SELECT e.id, split_part(e.codigo_legacy, ':', 1), split_part(e.codigo_legacy, ':', 2), true
  FROM geo.entidad e
 WHERE e.origen_modelo = 'indicadores.observacion'
ON CONFLICT DO NOTHING;

INSERT INTO public.entities (id, entity_type)
SELECT e.entity_id, e.tipo FROM geo.entidad e
 WHERE e.origen_modelo = 'indicadores.observacion'
   AND NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);

-- Cerdedo (36011) y Cotobade (36012) se fusionaron el 2016-09-22 en Cerdedo-Cotobade
-- (36902), segun el INE. Nombre, vigencia y padre (la provincia de Pontevedra, por
-- el prefijo del codigo, como hace el propio INE).
UPDATE geo.entidad SET nombre = 'Cerdedo',  vigencia = '(,2016-09-22)'
 WHERE origen_modelo = 'indicadores.observacion' AND codigo_legacy = 'ine_municipio:36011';
UPDATE geo.entidad SET nombre = 'Cotobade', vigencia = '(,2016-09-22)'
 WHERE origen_modelo = 'indicadores.observacion' AND codigo_legacy = 'ine_municipio:36012';

INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id, vigencia)
SELECT p.id, e.id, 'contiene', 'ine_datos_abiertos', e.vigencia
  FROM geo.entidad e
  JOIN geo.entidad_codigo k ON k.entidad_id = e.id AND k.esquema = 'ine_municipio'
  JOIN geo.entidad_codigo kp ON kp.esquema = 'ine_provincia' AND kp.codigo = left(k.codigo, 2)
  JOIN geo.entidad p ON p.id = kp.entidad_id
 WHERE e.origen_modelo = 'indicadores.observacion'
ON CONFLICT DO NOTHING;

-- ── La columna, su backfill y el trigger ────────────────────────────────────

ALTER TABLE indicadores.observacion
    ADD COLUMN IF NOT EXISTS entidad_id bigint REFERENCES geo.entidad(id);

-- Se resuelve una vez por par distinto (miles), no una vez por fila (millones).
CREATE TEMP TABLE tmp_obs_map AS
SELECT x.nivel, x.codigo_ine, indicadores.resolver_entidad(x.nivel, x.codigo_ine) AS entidad_id
  FROM (SELECT DISTINCT nivel, codigo_ine FROM indicadores.observacion) x;
CREATE INDEX ON tmp_obs_map (nivel, codigo_ine);
ANALYZE tmp_obs_map;

-- Dos UPDATE y no uno con `IS NOT DISTINCT FROM`: ese operador no admite hash join y
-- convertia el cruce en un bucle anidado de 4 M x 8.000 (mas de 30 minutos medidos).
UPDATE indicadores.observacion o
   SET entidad_id = m.entidad_id
  FROM tmp_obs_map m
 WHERE o.entidad_id IS NULL
   AND o.codigo_ine IS NOT NULL
   AND o.nivel = m.nivel AND o.codigo_ine = m.codigo_ine
   AND m.entidad_id IS NOT NULL;

UPDATE indicadores.observacion o
   SET entidad_id = m.entidad_id
  FROM tmp_obs_map m
 WHERE o.entidad_id IS NULL
   AND o.codigo_ine IS NULL AND m.codigo_ine IS NULL
   AND o.nivel = m.nivel
   AND m.entidad_id IS NOT NULL;

DROP TABLE tmp_obs_map;

CREATE INDEX IF NOT EXISTS ix_observacion_entidad
    ON indicadores.observacion (entidad_id, serie_id, anyo);

CREATE OR REPLACE FUNCTION indicadores.observacion_resolver_entidad()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.entidad_id IS NULL THEN
        NEW.entidad_id := indicadores.resolver_entidad(NEW.nivel, NEW.codigo_ine);
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS trg_observacion_entidad ON indicadores.observacion;
CREATE TRIGGER trg_observacion_entidad
    BEFORE INSERT OR UPDATE OF nivel, codigo_ine ON indicadores.observacion
    FOR EACH ROW EXECUTE FUNCTION indicadores.observacion_resolver_entidad();

-- ── "Que series tiene este agente" ──────────────────────────────────────────

CREATE MATERIALIZED VIEW indicadores.catalogo_entidad_serie AS
SELECT o.entidad_id, o.serie_id,
       count(*)::int AS n_obs,
       min(o.anyo)   AS anyo_desde,
       max(o.anyo)   AS anyo_hasta
  FROM indicadores.observacion o
 WHERE o.valor IS NOT NULL AND o.entidad_id IS NOT NULL
 GROUP BY o.entidad_id, o.serie_id;

-- Unico: exigido por REFRESH ... CONCURRENTLY.
CREATE UNIQUE INDEX ux_catalogo_entidad_serie ON indicadores.catalogo_entidad_serie (entidad_id, serie_id);
CREATE INDEX ix_catalogo_entidad_serie_serie ON indicadores.catalogo_entidad_serie (serie_id);
ANALYZE indicadores.catalogo_entidad_serie;

CREATE OR REPLACE FUNCTION indicadores.refrescar_catalogo(concurrente boolean DEFAULT true)
 RETURNS indicadores.catalogo_refresco
 LANGUAGE plpgsql
AS $function$
DECLARE
    t0   timestamptz := clock_timestamp();
    modo text := CASE WHEN concurrente THEN 'CONCURRENTLY' ELSE '' END;
    fila indicadores.catalogo_refresco;
BEGIN
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_variante', modo);
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_serie_nivel', modo);
    -- 082: series por entidad, lo que el explorador de agentes pinta en cada fila.
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_entidad_serie', modo);

    -- `REFRESH` reescribe las filas pero NO recalcula las estadisticas, y el autovacuum no
    -- entra en las vistas materializadas.
    ANALYZE indicadores.catalogo_variante;
    ANALYZE indicadores.catalogo_serie_nivel;
    ANALYZE indicadores.catalogo_entidad_serie;

    INSERT INTO indicadores.catalogo_refresco (id, refrescado_en, ms, n_variantes, n_serie_nivel)
    VALUES (
        true,
        now(),
        (EXTRACT(EPOCH FROM clock_timestamp() - t0) * 1000)::int,
        (SELECT count(*) FROM indicadores.catalogo_variante),
        (SELECT count(*) FROM indicadores.catalogo_serie_nivel)
    )
    ON CONFLICT (id) DO UPDATE
       SET refrescado_en = EXCLUDED.refrescado_en,
           ms            = EXCLUDED.ms,
           n_variantes   = EXCLUDED.n_variantes,
           n_serie_nivel = EXCLUDED.n_serie_nivel
    RETURNING * INTO fila;

    RETURN fila;
END;
$function$;

-- ── v_observacion: entidad_id al final ──────────────────────────────────────

CREATE OR REPLACE VIEW indicadores.v_observacion AS
 SELECT o.id,
    fs.indicador,
    o.nivel,
    o.codigo_ine,
    o.periodo,
    o.anyo,
    o.fecha,
    o.valor,
    fs.unidad,
    o.tipo_dato,
    fs.id AS serie_id,
    fs.serie_externa,
    fs.nombre AS serie_nombre,
    fs.metadata AS serie_metadata,
    fs.source_id,
    fs.licencia,
    fs.atribucion,
    fs.atribucion_requerida,
    o.snapshot_id,
    fs.url AS serie_url,
    rs.name AS fuente_nombre,
    rs.provider AS proveedor,
    rs.official_url AS fuente_url,
    rs.ingestion_status AS fuente_estado,
    sn.fetched_at AS capturado_en,
    dv.dataset,
    d.nombre AS dataset_nombre,
    dv.id AS dataset_version_id,
    dv.vintage,
    dv.estado AS vintage_estado,
    dv.vigente_desde AS vintage_desde,
    fs.calculo AS serie_calculo,
    fs.derivacion AS serie_derivacion,
    o.valor_sd,
    o.valor_ic_bajo,
    o.valor_ic_alto,
    COALESCE(fs.redistribuible, rs.redistribuible) AS redistribuible_efectivo,
    COALESCE(fs.derivable, rs.derivable) AS derivable_efectivo,
    COALESCE(fs.comercial, rs.comercial) AS comercial_efectivo,
    COALESCE(fs.copyleft, rs.copyleft) AS copyleft_efectivo,
    rs.licencia_clasificacion,
    o.entidad_id
   FROM indicadores.observacion o
     JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     LEFT JOIN raw.raw_sources rs ON rs.source_id = fs.source_id
     LEFT JOIN raw.raw_snapshots sn ON sn.id = o.snapshot_id
     LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
     LEFT JOIN indicadores.dataset d ON d.codigo = dv.dataset;

ANALYZE indicadores.observacion;
