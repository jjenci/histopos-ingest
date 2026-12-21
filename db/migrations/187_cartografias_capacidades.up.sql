-- Fase 6 (I2, primera mitad): las cartografías con fecha como capacidades, y el eje de años de
-- cada una.
--
-- Hasta aquí la app deducía de qué es capaz una cartografía por su nombre o por lo que tiene
-- cargado (lib/core/cartografias.ts, metaDatoServidor.ts) y el año por defecto era una constante
-- del cliente (ANIO_HIST_DEFECTO = 1900). Desde esta migración lo dice la BD:
--
--   · geo.cartografia gana raw_source_id (su fuente principal en el registro de la 186),
--     interpretacion_id (la interpretación propia que dibuja; NULL = la de por defecto o sin
--     fecha), modo_temporal, anio_defecto, dato (actual | epoca | ninguno) y dominio. Relleno de
--     las 9 filas tal y como se comportan hoy en la app. El crédito POR NIVEL sigue saliendo de
--     geo.cartografia_fuente: raw_source_id es solo la fuente principal.
--   · tg_interpretacion_cartografia: una interpretación nueva en hist.interpretacion_fuente se da
--     de alta sola como cartografía con fecha (dominio historico, dato ninguno, 1900).
--   · geo.v_cartografia: lo que la app lee del catálogo de cartografías (contrato f6/contrato-bd.md).
--   · geo.rejilla_anios(): la rejilla irregular de años del mapa histórico (la de la 063).
--   · geo.eje_cartografia: vista materializada (WITH NO DATA) con las unidades dibujables de cada
--     cartografía con fecha en cada año de la rejilla. La puebla el comando eje-cartografia-refresh
--     (y los hist-*-sync al terminar): depende de datos ingeridos, no va aquí.
--
-- LOCKS. ALTER TABLE sobre geo.cartografia (9 filas): ACCESS EXCLUSIVE de milisegundos. El
-- disparador sobre hist.interpretacion_fuente (4 filas) también. La vista materializada nace vacía.

-- ── 1. Capacidades de geo.cartografia ───────────────────────────────────────

ALTER TABLE geo.cartografia
    ADD COLUMN raw_source_id     text REFERENCES raw.raw_sources(source_id),
    ADD COLUMN interpretacion_id uuid UNIQUE REFERENCES hist.interpretation(id),
    ADD COLUMN modo_temporal     text CHECK (modo_temporal IN ('intervalo', 'instantanea')),
    ADD COLUMN anio_defecto      integer CHECK (anio_defecto <> 0),
    ADD COLUMN dato              text NOT NULL DEFAULT 'actual'
                                 CHECK (dato IN ('actual', 'epoca', 'ninguno')),
    ADD COLUMN dominio           text CHECK (dominio ~ '^[a-z][a-z0-9_]*$');

COMMENT ON COLUMN geo.cartografia.raw_source_id IS
    'Su fuente principal en raw.raw_sources (licencia de la cartografía). El crédito por nivel sale de geo.cartografia_fuente. 187.';
COMMENT ON COLUMN geo.cartografia.interpretacion_id IS
    'La interpretación propia que dibuja (hist.interpretation). NULL: la de por defecto (con fecha) o ninguna (sin fecha). 187.';
COMMENT ON COLUMN geo.cartografia.modo_temporal IS
    'intervalo: cada linde con su vigencia; instantanea: fotos fechadas, vale la anterior más reciente. NULL sin fecha. 187.';
COMMENT ON COLUMN geo.cartografia.anio_defecto IS
    'Año con que se abre la cartografía (con fecha). NULL sin fecha. 187.';
COMMENT ON COLUMN geo.cartografia.dato IS
    'Con qué datos casa: actual (los de hoy), epoca (series repartidas a sus lindes) o ninguno. 187.';
COMMENT ON COLUMN geo.cartografia.dominio IS
    'Módulo de dominio al que pertenece (historico…); NULL = núcleo. 187.';

-- Las que tienen interpretación propia (160): la suya, con su fuente y su modo.
UPDATE geo.cartografia c
   SET interpretacion_id = f.interpretation_id,
       raw_source_id     = f.raw_source_id,
       modo_temporal     = f.modo_temporal,
       anio_defecto      = 1900,
       dato              = 'ninguno',
       dominio           = 'historico'
  FROM hist.interpretacion_fuente f
  JOIN hist.interpretation i ON i.id = f.interpretation_id
 WHERE i.key = c.id AND NOT i.is_default AND c.con_fecha;

-- Las demás con fecha dibujan la interpretación por defecto (OHM): por intervalos, con las
-- series repartidas a sus lindes (referencia=epoca).
UPDATE geo.cartografia c
   SET raw_source_id = COALESCE((SELECT w.raw_source_id FROM world.source w
                                  WHERE w.source_id = c.id), c.id),
       modo_temporal = 'intervalo',
       anio_defecto  = 1900,
       dato          = 'epoca',
       dominio       = 'historico'
 WHERE c.con_fecha AND c.interpretacion_id IS NULL;

-- Sin fecha: su fuente principal es la de su primer tramo de geo.cartografia_fuente (ign_es →
-- ign_cnig_lineas_limite); un_m49 no tiene tramos y es su propia fuente.
UPDATE geo.cartografia c
   SET raw_source_id = COALESCE(
           (SELECT cf.fuente_id FROM geo.cartografia_fuente cf
             WHERE cf.cartografia_id = c.id
             ORDER BY cf.profundidad_desde, cf.fuente_id LIMIT 1),
           c.id)
 WHERE NOT c.con_fecha AND c.raw_source_id IS NULL;

DO $$
DECLARE v text;
BEGIN
    SELECT string_agg(id, ', ') INTO v FROM geo.cartografia WHERE raw_source_id IS NULL;
    IF v IS NOT NULL THEN
        RAISE EXCEPTION '187: cartografías sin fuente del registro: %', v;
    END IF;
END $$;

ALTER TABLE geo.cartografia ALTER COLUMN raw_source_id SET NOT NULL;
ALTER TABLE geo.cartografia ADD CONSTRAINT cartografia_capacidades_check CHECK (
    con_fecha = (modo_temporal IS NOT NULL)
    AND con_fecha = (anio_defecto IS NOT NULL)
    AND (con_fecha OR dato <> 'epoca')
);

-- ── 2. Alta automática de una interpretación como cartografía ────────────────

CREATE FUNCTION geo.tg_interpretacion_cartografia() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_key   text;
    v_label text;
BEGIN
    SELECT i.key, i.label INTO v_key, v_label
      FROM hist.interpretation i
     WHERE i.id = NEW.interpretation_id AND NOT i.is_default;
    -- La interpretación por defecto la dibuja OHM; una clave que no cabe en un id de cartografía
    -- no se da de alta (la tendría que dar de alta alguien a mano).
    IF v_key IS NULL OR v_key !~ '^[a-z0-9_]+$' THEN
        RETURN NEW;
    END IF;
    INSERT INTO geo.cartografia AS c
           (id, nombre, proveedor, licencia_fuente, defecto, con_fecha, orden,
            raw_source_id, interpretacion_id, modo_temporal, anio_defecto, dato, dominio)
    SELECT v_key, COALESCE(NULLIF(btrim(v_label), ''), v_key),
           COALESCE(NULLIF(btrim(rs.provider), ''), v_key),
           COALESCE(NULLIF(btrim(NEW.licencia_spdx), ''), NULLIF(btrim(rs.license), ''), v_key),
           false, true,
           COALESCE((SELECT max(x.orden) FROM geo.cartografia x), 0) + 10,
           NEW.raw_source_id, NEW.interpretation_id, NEW.modo_temporal, 1900, 'ninguno', 'historico'
      FROM raw.raw_sources rs
     WHERE rs.source_id = NEW.raw_source_id
    ON CONFLICT (id) DO UPDATE
       SET con_fecha         = true,
           raw_source_id     = EXCLUDED.raw_source_id,
           interpretacion_id = EXCLUDED.interpretacion_id,
           modo_temporal     = EXCLUDED.modo_temporal,
           anio_defecto      = COALESCE(c.anio_defecto, EXCLUDED.anio_defecto),
           dato              = CASE WHEN c.dato = 'epoca' THEN c.dato ELSE EXCLUDED.dato END,
           dominio           = COALESCE(c.dominio, EXCLUDED.dominio)
     WHERE (c.con_fecha, c.raw_source_id, c.interpretacion_id, c.modo_temporal)
           IS DISTINCT FROM (true, EXCLUDED.raw_source_id, EXCLUDED.interpretacion_id,
                             EXCLUDED.modo_temporal);
    RETURN NEW;
END $$;

COMMENT ON FUNCTION geo.tg_interpretacion_cartografia() IS
    'Da de alta (o pone al día) la interpretación de hist.interpretacion_fuente como cartografía con fecha. 187.';

CREATE TRIGGER tg_interpretacion_cartografia
    AFTER INSERT OR UPDATE OF raw_source_id, modo_temporal, licencia_spdx
    ON hist.interpretacion_fuente
    FOR EACH ROW EXECUTE FUNCTION geo.tg_interpretacion_cartografia();

-- ── 3. geo.v_cartografia ─────────────────────────────────────────────────────

CREATE VIEW geo.v_cartografia AS
SELECT c.id, c.nombre, c.proveedor, c.licencia_fuente, c.defecto, c.con_fecha, c.reserva_id,
       c.orden, c.raw_source_id, c.interpretacion_id, c.modo_temporal, c.anio_defecto, c.dato,
       c.dominio,
       i.key AS interpretacion,
       -- Los esquemas de los códigos primarios de sus unidades (los de metaDatoServidor).
       e.esquemas,
       -- Hay lindes que dibujar (lo que hoy decide si se lista): con interpretación propia, alguna
       -- linde suya; con fecha sin ella, su ficha en world.source; sin fecha, lindes de sus fuentes.
       CASE
           WHEN i.id IS NOT NULL THEN EXISTS (
               SELECT 1 FROM hist.territory_shape sh
                 JOIN hist.interpretation_assertion ia ON ia.assertion_id = sh.assertion_id
                WHERE ia.interpretation_id = i.id)
           WHEN c.con_fecha THEN EXISTS (SELECT 1 FROM world.source s WHERE s.source_id = c.id)
           ELSE EXISTS (SELECT 1 FROM geo.cartografia_fuente cf
                          JOIN geo.entidad_frontera f ON f.fuente_id = cf.fuente_id
                         WHERE cf.cartografia_id = c.id)
       END AS con_lindes,
       -- El crédito por nivel: qué fuente dibuja cada tramo de profundidades.
       COALESCE((SELECT jsonb_agg(jsonb_build_object(
                            'fuente_id', cf.fuente_id,
                            'profundidad_desde', cf.profundidad_desde,
                            'profundidad_hasta', cf.profundidad_hasta)
                        ORDER BY cf.profundidad_desde, cf.fuente_id)
                   FROM geo.cartografia_fuente cf WHERE cf.cartografia_id = c.id),
                '[]'::jsonb) AS fuentes_por_nivel,
       l.licencia_spdx, l.redistribuible, l.derivable, l.comercial, l.copyleft,
       l.no_comercial, l.share_alike
  FROM geo.cartografia c
  LEFT JOIN hist.interpretation i ON i.id = c.interpretacion_id
  LEFT JOIN LATERAL (
      SELECT array_agg(DISTINCT ec.scheme ORDER BY ec.scheme) AS esquemas
        FROM hist.interpretation_assertion ia
        JOIN hist.entity_code ec ON ec.assertion_id = ia.assertion_id AND ec.is_primary
       WHERE ia.interpretation_id = i.id
  ) e ON i.id IS NOT NULL
  LEFT JOIN raw.v_licencia_efectiva l ON l.ambito = 'fuente' AND l.clave = c.raw_source_id;

COMMENT ON VIEW geo.v_cartografia IS
    'El catálogo de cartografías con sus capacidades, su licencia y sus fuentes por nivel. 187.';

-- ── 4. La rejilla de años y el eje de cada cartografía ────────────────────────

CREATE FUNCTION geo.rejilla_anios() RETURNS TABLE(anio integer)
LANGUAGE sql STABLE AS $$
    -- La de hist.cobertura_anual (063): siglos antes de Cristo, el año 1, décadas hasta 1490 y
    -- años desde 1500 hasta el actual. Sin el año 0, que no existe.
    SELECT a FROM (
        SELECT generate_series(-3000, -100, 100)
        UNION ALL SELECT 1
        UNION ALL SELECT generate_series(10, 1490, 10)
        UNION ALL SELECT generate_series(1500, EXTRACT(year FROM current_date)::integer, 1)
    ) g(a)
    ORDER BY a
$$;

COMMENT ON FUNCTION geo.rejilla_anios() IS
    'Los años del eje del mapa histórico: la rejilla irregular de hist.cobertura_anual. 187.';

-- Por cartografía con fecha y año de la rejilla (a 1 de julio, como la 063):
--   · interpretación por defecto (OHM): la regla del mapa, una linde por territorio de
--     hist.v_shape; «sin fecha», los territorios que ese año solo tienen lindes `unknown`; el
--     porcentaje de superficie, el de hist.cobertura_anual (tiene que estar poblada);
--   · interpretación propia: las unidades que da hist.shape_de (una por territorio, la foto
--     vigente si es de instantáneas); sin «sin fecha» ni porcentaje.
-- Solo los años con alguna unidad.
CREATE MATERIALIZED VIEW geo.eje_cartografia AS
WITH rejilla AS MATERIALIZED (
    SELECT r.anio, make_date(r.anio, 7, 1) AS d FROM geo.rejilla_anios() r
),
defecto AS (
    SELECT c.id
      FROM geo.cartografia c
     WHERE c.con_fecha AND c.interpretacion_id IS NULL
       AND EXISTS (SELECT 1 FROM world.source s WHERE s.source_id = c.id)
),
recuento_defecto AS (
    SELECT r.anio,
           count(DISTINCT sh.territory_id) FILTER (WHERE sh."precision" <> 'unknown') AS n_unidades,
           count(DISTINCT sh.territory_id) FILTER (
               WHERE sh."precision" = 'unknown'
                 AND NOT EXISTS (SELECT 1 FROM hist.v_shape o
                                  WHERE o.territory_id = sh.territory_id
                                    AND o."precision" <> 'unknown'
                                    AND o.possible @> r.d)) AS n_sin_fecha
      FROM rejilla r
      JOIN hist.v_shape sh ON sh.possible @> r.d
     GROUP BY r.anio
),
-- Las lindes de cada interpretación, una vez (con hist.shape_de año a año eran minutos).
lindes AS MATERIALIZED (
    SELECT c.id AS cartografia_id, f.modo_temporal, sh.territory_id, sh.possible,
           sh.start_earliest, sh."precision"
      FROM geo.cartografia c
      JOIN hist.interpretation i ON i.id = c.interpretacion_id
      JOIN hist.interpretacion_fuente f ON f.interpretation_id = i.id
      JOIN hist.v_shape_interp sh ON sh.interpretacion = i.key
     WHERE c.con_fecha
),
-- La fecha que dibuja cada año: la misma, o la foto anterior más reciente (hist.instantanea_en).
fechas AS MATERIALIZED (
    SELECT c.cartografia_id, r.anio,
           CASE WHEN c.modo_temporal = 'instantanea'
                THEN (SELECT max(l.start_earliest) FROM lindes l
                       WHERE l.cartografia_id = c.cartografia_id AND l.start_earliest <= r.d)
                ELSE r.d END AS d
      FROM (SELECT DISTINCT cartografia_id, modo_temporal FROM lindes) c
      CROSS JOIN rejilla r
),
-- Una unidad por territorio con alguna linde fechada vigente (la regla de hist.shape_de).
interp AS (
    SELECT fe.cartografia_id, fe.anio, count(DISTINCT l.territory_id) AS n_unidades
      FROM fechas fe
      JOIN lindes l ON l.cartografia_id = fe.cartografia_id AND l.possible @> fe.d
                   AND l."precision" <> 'unknown'
     GROUP BY fe.cartografia_id, fe.anio
)
SELECT d.id AS cartografia_id, x.anio, x.n_unidades::integer AS n_unidades,
       x.n_sin_fecha::integer AS n_sin_fecha, ca.pct_2020 AS pct
  FROM defecto d
  CROSS JOIN recuento_defecto x
  LEFT JOIN hist.cobertura_anual ca ON ca.anio = x.anio
 WHERE x.n_unidades > 0
UNION ALL
SELECT p.cartografia_id, p.anio, p.n_unidades::integer, 0, NULL::numeric
  FROM interp p
 WHERE p.n_unidades > 0
WITH NO DATA;

CREATE UNIQUE INDEX ux_eje_cartografia ON geo.eje_cartografia (cartografia_id, anio);

COMMENT ON MATERIALIZED VIEW geo.eje_cartografia IS
    'Eje de años de cada cartografía con fecha: unidades dibujables por año. Se puebla con eje-cartografia-refresh. 187.';

-- ── 5. Permisos ──────────────────────────────────────────────────────────────

GRANT SELECT ON geo.v_cartografia, geo.eje_cartografia TO app_web;
GRANT EXECUTE ON FUNCTION geo.rejilla_anios() TO app_web;
