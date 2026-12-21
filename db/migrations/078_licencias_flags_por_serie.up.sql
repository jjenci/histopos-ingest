-- Bloque 5 · Licencias: cuatro flags por serie.
--
-- POR QUE. `raw.raw_sources.license` es texto libre ("CC BY-SA 4.0 con atribucion
-- a…", "RISP sector publico estatal…") y la app lo muestra verbatim, pero NADIE
-- puede decidir con el: ni si una serie se puede agregar/fusionar/derivar, ni si
-- se puede servir cuando el sitio monetice. Desde el 2026-09-13 hay copyleft
-- activo en produccion (`vdem_cy_core_v16`, CC BY-SA 4.0, 875 series), asi que
-- "todo es permisivo" dejo de ser cierto.
--
-- QUE ANADE.
--   1. Cuatro ejes TRI-ESTADO en `raw.raw_sources` (`boolean NULL` = no consta):
--      `redistribuible`, `derivable`, `comercial`, `copyleft`. NO llevan DEFAULT: un
--      `true` por defecto seria el "desconocido tratado como permisivo" que este
--      bloque existe para evitar, y un `false` apagaria el rollup del catalogo
--      entero el dia del despliegue. La regla al servir es que NULL CIERRA (la app
--      pregunta `IS TRUE`, nunca `<> false`), y el CHECK de abajo obliga a
--      clasificar antes de activar.
--   2. `licencia_clasificacion` (`evidencia` | `inferida` | `manual`) y
--      `licencia_evidencia_id` (FK a `raw_license_evidence`): de donde sale la
--      clasificacion. "Por confirmar" en la app pasa a significar
--      `clasificacion <> 'evidencia'`, no `ingestion_status <> 'active'`.
--   3. Cuatro EXCEPCIONES anulables en `indicadores.fuente_serie` (NULL = hereda de
--      la fuente). El valor efectivo es `COALESCE(fs.x, rs.x)`: asi "por serie" es
--      verdad sin copiar y desfasar 76.000 filas cada vez que cambie una
--      clasificacion (el BdE republica datos de terceros con otra licencia; las
--      MS.MIL.* del WDI son de SIPRI).
--   4. `raw.inferir_flags_licencia(text)`: la escalera ILIKE de la 054 ampliada con
--      las familias de texto del catalogo (RISP / RD 1495/2011 / Ley 37/2007 /
--      Decision 2011/833/UE / INE / FMI / CC BY / CC0). Es INFERENCIA y se marca
--      como tal; la evidencia citable manda cuando existe.
--   5. `raw.license_class_de(...)`: proyeccion de los cuatro flags al vocabulario
--      `license_class` de `world.dataset_unit` (054), para que las dos puertas
--      hablen el mismo idioma. `world.dataset_unit` NO se toca: la clase de 4
--      valores no expresa "SA y comercial a la vez", que es justo el caso de V-Dem.
--   6. `v_observacion` +5 columnas AL FINAL (074:72-73: CREATE OR REPLACE solo
--      admite anadir).
--
-- QUIEN ES EL DUENO. El CSV (`catalogs/phase1_spain_sources.csv`) via
-- `catalog-load`, que sobrescribe la fila entera en el ON CONFLICT (leccion de la
-- 059: en una BD nueva `raw_sources` esta VACIA cuando corren las migraciones). El
-- backfill de aqui abajo solo existe para la BD dev y para las dos fuentes que no
-- estan en el CSV (`ohm_openhistoricalmap`, creada por la 063, e
-- `imf_afrreo_2026_04`, retirada del CSV pero viva en la BD). Es idempotente: solo
-- rellena filas sin clasificar.
--
-- DEPENDE de la 074 (la forma de `v_observacion` con las tres columnas de
-- incertidumbre) — en una BD nueva el orden de numeracion lo garantiza.

-- ── 1. Columnas ─────────────────────────────────────────────────────────────
ALTER TABLE raw.raw_sources
    ADD COLUMN IF NOT EXISTS redistribuible boolean,
    ADD COLUMN IF NOT EXISTS derivable      boolean,
    ADD COLUMN IF NOT EXISTS comercial      boolean,
    ADD COLUMN IF NOT EXISTS copyleft       boolean,
    ADD COLUMN IF NOT EXISTS licencia_clasificacion text,
    ADD COLUMN IF NOT EXISTS licencia_evidencia_id  bigint
        REFERENCES raw.raw_license_evidence(id) ON DELETE SET NULL;

COMMENT ON COLUMN raw.raw_sources.redistribuible IS
    'Se puede republicar el dato (servirlo tal cual). NULL = no consta, y al servir NULL cierra.';
COMMENT ON COLUMN raw.raw_sources.derivable IS
    'Se pueden hacer obras derivadas: agregar, fusionar, formulas, rollup. NULL = no consta (cierra).';
COMMENT ON COLUMN raw.raw_sources.comercial IS
    'Se puede usar con fines comerciales. Solo corta cuando el sitio monetiza (DATAMAPS_MONETIZA). NULL cierra.';
COMMENT ON COLUMN raw.raw_sources.copyleft IS
    'Las obras derivadas deben llevar la misma licencia (CC BY-SA, ODbL). Se MARCA, no se aisla.';
COMMENT ON COLUMN raw.raw_sources.licencia_clasificacion IS
    'De donde salen los cuatro flags: evidencia (texto citable en raw_license_evidence), '
    'inferida (escalera raw.inferir_flags_licencia sobre `license`) o manual. '
    'La app llama "por confirmar" a todo lo que no sea evidencia.';
COMMENT ON COLUMN raw.raw_sources.licencia_evidencia_id IS
    'Evidencia citable que respalda la clasificacion, cuando es `evidencia`.';

ALTER TABLE indicadores.fuente_serie
    ADD COLUMN IF NOT EXISTS redistribuible boolean,
    ADD COLUMN IF NOT EXISTS derivable      boolean,
    ADD COLUMN IF NOT EXISTS comercial      boolean,
    ADD COLUMN IF NOT EXISTS copyleft       boolean;

COMMENT ON COLUMN indicadores.fuente_serie.redistribuible IS
    'EXCEPCION por serie; NULL = hereda de raw_sources. Efectivo = COALESCE(fs, rs).';
COMMENT ON COLUMN indicadores.fuente_serie.derivable IS
    'EXCEPCION por serie; NULL = hereda de raw_sources. Efectivo = COALESCE(fs, rs).';
COMMENT ON COLUMN indicadores.fuente_serie.comercial IS
    'EXCEPCION por serie; NULL = hereda de raw_sources. Efectivo = COALESCE(fs, rs).';
COMMENT ON COLUMN indicadores.fuente_serie.copyleft IS
    'EXCEPCION por serie; NULL = hereda de raw_sources. Efectivo = COALESCE(fs, rs).';

-- ── 2. Tipo y funciones ─────────────────────────────────────────────────────
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'raw' AND t.typname = 'flags_licencia'
    ) THEN
        CREATE TYPE raw.flags_licencia AS (
            redistribuible boolean,
            derivable      boolean,
            comercial      boolean,
            copyleft       boolean
        );
    END IF;
END $$;

-- Escalera de inferencia desde el texto libre de `license`. Orden de prioridad:
--   0. texto que se declara sin resolver ("confirmar", "a verificar", "pendiente",
--      "sin terminos") → los cuatro a NULL, aunque cite RISP: el propio catalogo
--      dice que no se sabe (caso del MIR y de DataComex).
--   1. NC → no comercial (redistribuible y derivable salvo ND).
--   2. ND → no derivable.
--   3. SA / ODbL → todo permitido pero copyleft.
--   4. CC0 / dominio publico / CC BY / RISP (RD 1495/2011, Ley 37/2007) /
--      Decision 2011/833/UE / "reutilizacion con atribucion" (INE, FMI, Eurostat)
--      → permisiva con atribucion.
--   5. cualquier otra cosa → NULL (no consta).
-- Es la misma escalera que el backfill de la 054 (`054:118-127`), ampliada; la
-- diferencia es que aqui el resultado son cuatro ejes y no una clase.
CREATE OR REPLACE FUNCTION raw.inferir_flags_licencia(lic text)
RETURNS raw.flags_licencia
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    t  text := coalesce(lic, '');
    nc boolean;
    nd boolean;
    sa boolean;
    permisiva boolean;
BEGIN
    IF btrim(t) = '' OR t ~* '\m(pendiente|unknown|desconocid\w*|sin licencia|sin terminos|a verificar|confirmar|por verificar|revisar terminos)\M' THEN
        RETURN (NULL, NULL, NULL, NULL)::raw.flags_licencia;
    END IF;
    nc := t ~* '(by[- ]nc|non[- ]?commercial|no comercial|not to be used for any commercial|fines no comerciales|uso no comercial)';
    nd := t ~* '(by[- ](nc[- ])?nd|no[- ]?derivative|sin obra derivada|no derivadas)';
    sa := t ~* '(by[- ]sa|by[- ]nc[- ]sa|share[- ]?alike|compartir[- ]?igual|odbl)';
    permisiva := t ~* '(cc0|public domain|dominio p.blico|cc[- ]?by|creative commons attribution|reconocimiento|\mrisp\M|rd 1495|real decreto 1495|ley 37/2007|2011/833|reutilizaci.n con atribuci.n|condiciones de reutilizaci.n)';
    IF nc THEN
        RETURN (true, NOT nd, false, sa AND NOT nd)::raw.flags_licencia;
    ELSIF nd THEN
        RETURN (true, false, true, false)::raw.flags_licencia;
    ELSIF sa THEN
        RETURN (true, true, true, true)::raw.flags_licencia;
    ELSIF permisiva THEN
        RETURN (true, true, true, false)::raw.flags_licencia;
    END IF;
    RETURN (NULL, NULL, NULL, NULL)::raw.flags_licencia;
END $$;

COMMENT ON FUNCTION raw.inferir_flags_licencia(text) IS
    'Escalera de inferencia de los cuatro flags desde el texto libre de license. '
    'Es inferencia: se marca licencia_clasificacion=inferida y la evidencia citable manda.';

-- Proyeccion al vocabulario de `world.dataset_unit.license_class` (054). Misma
-- prioridad que la escalera de la 054: SA gana a permisiva, y NC solo cuando no
-- hay SA. Lo que la clase no puede expresar (ND, no redistribuible) o cualquier
-- NULL cae a `desconocida`, que en aquella puerta tambien cierra.
CREATE OR REPLACE FUNCTION raw.license_class_de(
    redistribuible boolean, derivable boolean, comercial boolean, copyleft boolean
) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN redistribuible IS NULL OR derivable IS NULL OR comercial IS NULL OR copyleft IS NULL
             THEN 'desconocida'
        WHEN copyleft            THEN 'share_alike'
        WHEN NOT comercial       THEN 'no_comercial'
        WHEN NOT redistribuible OR NOT derivable THEN 'desconocida'
        ELSE 'permisiva'
    END
$$;

COMMENT ON FUNCTION raw.license_class_de(boolean, boolean, boolean, boolean) IS
    'Proyecta los cuatro flags a permisiva|share_alike|no_comercial|desconocida (054). '
    'No es un almacen: la clase no expresa SA+comercial ni ND.';

-- ── 3. Backfill de la BD dev (idempotente: solo filas sin clasificar) ───────
-- Todo lo que aun no tiene clasificacion se infiere del texto. Cubre tambien las
-- dos fuentes que no estan en el CSV (OHM, afrreo).
UPDATE raw.raw_sources rs
   SET redistribuible = f.redistribuible,
       derivable      = f.derivable,
       comercial      = f.comercial,
       copyleft       = f.copyleft,
       licencia_clasificacion = CASE WHEN f.redistribuible IS NULL THEN NULL ELSE 'inferida' END
  FROM (SELECT source_id, (raw.inferir_flags_licencia(license)).* FROM raw.raw_sources) f
 WHERE f.source_id = rs.source_id
   AND rs.licencia_clasificacion IS NULL
   AND rs.redistribuible IS NULL AND rs.derivable IS NULL
   AND rs.comercial IS NULL AND rs.copyleft IS NULL;

-- Las siete con evidencia citable en `raw_license_evidence` (060, 071, 072, 073,
-- 075, 076): la clasificacion sale del texto transcrito, no de la escalera.
--   · vdem_cy_core_v16 y cnmc_data: CC BY-SA 4.0 → copyleft.
--   · gmsd_2025_04 y parlgov_2024: CC0 1.0.
--   · ucdp_uppsala: CC BY 4.0 con redistribucion explicita.
--   · airef_datalab: RD 1495/2011 (fines comerciales y no comerciales, incluye
--     copia, difusion, modificacion, adaptacion, extraccion, reordenacion y
--     combinacion).
--   · bde_estadisticas: libre acceso y uso, sin restriccion comercial, PERO "no
--     se aplica a datos de terceros": la excepcion, si algun dia se ingiere una
--     serie de terceros, va en `fuente_serie` (por eso existen esas columnas).
UPDATE raw.raw_sources rs
   SET redistribuible = v.redistribuible,
       derivable      = v.derivable,
       comercial      = v.comercial,
       copyleft       = v.copyleft,
       licencia_clasificacion = 'evidencia',
       licencia_evidencia_id  = (SELECT max(e.id) FROM raw.raw_license_evidence e
                                  WHERE e.source_id = rs.source_id)
  FROM (VALUES
        ('vdem_cy_core_v16', true, true, true, true),
        ('cnmc_data',        true, true, true, true),
        ('gmsd_2025_04',     true, true, true, false),
        ('parlgov_2024',     true, true, true, false),
        ('ucdp_uppsala',     true, true, true, false),
        ('airef_datalab',    true, true, true, false),
        ('bde_estadisticas', true, true, true, false)
       ) AS v(source_id, redistribuible, derivable, comercial, copyleft)
 WHERE v.source_id = rs.source_id
   AND rs.licencia_clasificacion IS DISTINCT FROM 'manual'
   AND EXISTS (SELECT 1 FROM raw.raw_license_evidence e WHERE e.source_id = rs.source_id);

-- ── 4. CHECKs (despues del backfill, o las activas de hoy los violarian) ─────
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'raw_sources_licencia_clasificacion_check') THEN
        ALTER TABLE raw.raw_sources ADD CONSTRAINT raw_sources_licencia_clasificacion_check
            CHECK (licencia_clasificacion IS NULL
                   OR licencia_clasificacion IN ('evidencia', 'inferida', 'manual'));
    END IF;
    -- `evidencia` sin fila de evidencia seria una clasificacion que dice tener
    -- respaldo y no lo tiene.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'raw_sources_licencia_evidencia_check') THEN
        ALTER TABLE raw.raw_sources ADD CONSTRAINT raw_sources_licencia_evidencia_check
            CHECK (licencia_clasificacion IS DISTINCT FROM 'evidencia'
                   OR licencia_evidencia_id IS NOT NULL);
    END IF;
    -- Copyleft sin derivadas es incoherente: el copyleft solo dice algo de las
    -- obras derivadas.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'raw_sources_copyleft_check') THEN
        ALTER TABLE raw.raw_sources ADD CONSTRAINT raw_sources_copyleft_check
            CHECK (NOT (copyleft IS TRUE AND derivable IS FALSE));
    END IF;
    -- Misma forma que el CHECK de la 007 (`active ⇒ licencia real`): activar exige
    -- haber clasificado. Satisfacible hoy: las 16 activas tienen texto clasificable.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'raw_sources_licencia_activa_check') THEN
        ALTER TABLE raw.raw_sources ADD CONSTRAINT raw_sources_licencia_activa_check
            CHECK (ingestion_status <> 'active'
                   OR (redistribuible IS NOT NULL AND derivable IS NOT NULL
                       AND comercial IS NOT NULL AND copyleft IS NOT NULL
                       AND licencia_clasificacion IS NOT NULL));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fuente_serie_copyleft_check') THEN
        ALTER TABLE indicadores.fuente_serie ADD CONSTRAINT fuente_serie_copyleft_check
            CHECK (NOT (copyleft IS TRUE AND derivable IS FALSE));
    END IF;
END $$;

-- ── 5. La vista de explotacion: cinco columnas AL FINAL ─────────────────────
-- Las 35 de la 074 conservan nombre, tipo y orden. Los cuatro `_efectivo` son la
-- excepcion de la serie si la hay y, si no, la clasificacion de la fuente.
CREATE OR REPLACE VIEW indicadores.v_observacion AS
SELECT
    o.id,
    fs.indicador,
    o.nivel,
    o.codigo_ine,
    o.periodo,
    o.anyo,
    o.fecha,
    o.valor,
    fs.unidad,
    o.tipo_dato,
    fs.id            AS serie_id,
    fs.serie_externa,
    fs.nombre        AS serie_nombre,
    fs.metadata      AS serie_metadata,
    fs.source_id,
    fs.licencia,
    fs.atribucion,
    fs.atribucion_requerida,
    o.snapshot_id,
    fs.url           AS serie_url,
    rs.name          AS fuente_nombre,
    rs.provider      AS proveedor,
    rs.official_url  AS fuente_url,
    rs.ingestion_status AS fuente_estado,
    sn.fetched_at    AS capturado_en,
    dv.dataset       AS dataset,
    d.nombre         AS dataset_nombre,
    dv.id            AS dataset_version_id,
    dv.vintage       AS vintage,
    dv.estado        AS vintage_estado,
    dv.vigente_desde AS vintage_desde,
    fs.calculo       AS serie_calculo,
    fs.derivacion    AS serie_derivacion,
    o.valor_sd       AS valor_sd,
    o.valor_ic_bajo  AS valor_ic_bajo,
    o.valor_ic_alto  AS valor_ic_alto,
    -- Anadido en la 078: los cuatro flags efectivos y de donde sale la clasificacion.
    COALESCE(fs.redistribuible, rs.redistribuible) AS redistribuible_efectivo,
    COALESCE(fs.derivable,      rs.derivable)      AS derivable_efectivo,
    COALESCE(fs.comercial,      rs.comercial)      AS comercial_efectivo,
    COALESCE(fs.copyleft,       rs.copyleft)       AS copyleft_efectivo,
    rs.licencia_clasificacion                      AS licencia_clasificacion
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
LEFT JOIN raw.raw_sources rs     ON rs.source_id = fs.source_id
LEFT JOIN raw.raw_snapshots sn   ON sn.id = o.snapshot_id
LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
LEFT JOIN indicadores.dataset d          ON d.codigo = dv.dataset;

COMMENT ON VIEW indicadores.v_observacion IS
    'Cada dato con su serie, fuente, licencia, atribucion, captura, edicion del '
    'dataset, incertidumbre (074) y los cuatro flags de licencia efectivos (078) ya '
    'resueltos. Contrato unico con la capa web para la procedencia.';

-- ── 6. Verificacion ─────────────────────────────────────────────────────────
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM raw.raw_sources
     WHERE ingestion_status = 'active'
       AND (redistribuible IS NULL OR derivable IS NULL OR comercial IS NULL OR copyleft IS NULL);
    IF n <> 0 THEN
        RAISE EXCEPTION 'Migracion 078: % fuentes activas sin clasificar', n;
    END IF;
    SELECT count(*) INTO n FROM information_schema.columns
     WHERE table_schema = 'indicadores' AND table_name = 'v_observacion'
       AND column_name IN ('redistribuible_efectivo', 'derivable_efectivo',
                           'comercial_efectivo', 'copyleft_efectivo', 'licencia_clasificacion');
    IF n <> 5 THEN
        RAISE EXCEPTION 'Migracion 078: v_observacion no expone los flags de licencia';
    END IF;
    -- Las dos fuentes fuera del CSV quedan clasificadas si existen.
    SELECT count(*) INTO n FROM raw.raw_sources
     WHERE source_id IN ('ohm_openhistoricalmap', 'imf_afrreo_2026_04')
       AND licencia_clasificacion IS NULL;
    IF n <> 0 THEN
        RAISE EXCEPTION 'Migracion 078: OHM o afrreo sin clasificar';
    END IF;
END $$;
