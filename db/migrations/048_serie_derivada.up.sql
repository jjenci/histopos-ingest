-- Series DERIVADAS: una serie publicada que no observa nadie, sino que se calcula.
--
-- POR QUE ESTA MIGRACION. El Maddison Project (047) publica PIB per capita y poblacion,
-- pero NO el PIB total, que es lo que casi todo el mundo quiere mirar en una serie
-- historica. El producto de los dos es exacto —mismo proveedor, mismos paises, mismos
-- anios, y el per capita ES el total dividido por la poblacion—, asi que el dato se puede
-- publicar. Lo que no se puede es publicarlo COMO SI LO OBSERVARA EL GGDC.
--
-- Hasta ahora toda serie de `indicadores.fuente_serie` significaba lo mismo: "esto lo
-- publica esta fuente, tal cual". La app lo dice literalmente — el linaje llama a ese caso
-- `observado`, "publicado tal cual por una fuente para esta ubicacion y este periodo". Una
-- serie calculada por nosotros que entrase por esa puerta seria una mentira en la ficha de
-- procedencia, que es justo lo que el trabajo de linaje (042) vino a arreglar.
--
-- Asi que el calculo pasa a ser una PROPIEDAD DE LA SERIE. Va en la serie y no en cada
-- observacion porque es cierto de todas: no hay serie medio derivada.
--
-- ALCANCE. Esto no es "una columna para Maddison": es el hueco que faltaba en el modelo de
-- procedencia. Cualquier fuente puede publicar una serie derivada a partir de ahora, y la
-- vista de explotacion la delata sin que la web tenga que saber de que fuente venia.

-- ── 1. El calculo, como propiedad de la serie ──────────────────────────────────
ALTER TABLE indicadores.fuente_serie
    ADD COLUMN calculo    text  NOT NULL DEFAULT 'observado',
    ADD COLUMN derivacion jsonb NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON COLUMN indicadores.fuente_serie.calculo IS
    'Como se obtuvo la serie: `observado` = la fuente la publica tal cual (el caso de '
    'todas las series hasta la migracion 048); `derivado` = la calculamos nosotros a '
    'partir de otras series de la MISMA captura. Determina si la ficha de procedencia '
    'puede decir "observado" o tiene que ensenar la formula.';

COMMENT ON COLUMN indicadores.fuente_serie.derivacion IS
    'Solo en las series derivadas: como se calculo. `operacion` (producto|cociente|suma), '
    '`operandos` (codigos de indicador, en orden), `formula` (texto legible para la ficha) '
    'y `factor` (constante de conversion de unidad ya aplicada al valor guardado). Vacio '
    'en las observadas.';

-- La coherencia se comprueba en BD y no solo en el codigo: una serie marcada como derivada
-- sin decir de que, o una observada con una formula colgando, son estados sin significado.
ALTER TABLE indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_calculo_check
        CHECK (calculo IN ('observado', 'derivado')),
    ADD CONSTRAINT fuente_serie_derivacion_check
        CHECK (
            (calculo = 'observado' AND derivacion = '{}'::jsonb)
            OR (
                calculo = 'derivado'
                AND derivacion ? 'operacion'
                AND derivacion ? 'operandos'
                AND derivacion ? 'formula'
                AND jsonb_typeof(derivacion -> 'operandos') = 'array'
                AND jsonb_array_length(derivacion -> 'operandos') >= 2
            )
        );

-- ── 2. La vista de explotacion ─────────────────────────────────────────────────
-- CREATE OR REPLACE solo admite ANADIR columnas al final: las 31 de la 043 conservan
-- nombre, tipo y orden, asi que ningun consumidor actual se entera.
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
    -- Anadido en la 048: si el numero se observo o se calculo, y con que formula.
    fs.calculo       AS serie_calculo,
    fs.derivacion    AS serie_derivacion
FROM indicadores.observacion o
JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
LEFT JOIN raw.raw_sources rs     ON rs.source_id = fs.source_id
LEFT JOIN raw.raw_snapshots sn   ON sn.id = o.snapshot_id
LEFT JOIN indicadores.dataset_version dv ON dv.source_id = fs.source_id
LEFT JOIN indicadores.dataset d          ON d.codigo = dv.dataset;

-- ── 3. El codigo nuevo: PIB real historico ─────────────────────────────────────
-- En MILLONES de dolares de 2011, no en dolares: el producto crudo (poblacion x PIB pc)
-- ronda 1e12 para una economia grande y 1e14 para el mundo, y esa escala no se lee. El
-- precedente es `pib_eur` de Eurostat, que ya se publica en millones de euros.
--
-- NO es `pib` ni `pib_ppp` (FMI, miles de millones de US$ CORRIENTES): mismo motivo por el
-- que el per capita de Maddison no es `pib_ppp_per_capita`. Precios constantes y corrientes
-- no se mezclan en una serie, y menos en una que va del anio 1 a 2022.
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('pib_real_2011', 'PIB real (millones de dólares de 2011, PPA)', 'M US$ de 2011 (PPA)',
     'PIB total en dolares constantes de 2011 ajustados por PPA. DERIVADO: no lo publica ninguna fuente, se calcula como `poblacion_historica` x `pib_per_capita_ppa_2011` (Maddison Project 2023), que es exacto porque el per capita del MPD es ese total dividido por esa poblacion. La serie lo declara en `fuente_serie.calculo=derivado` y la ficha de procedencia ensena la formula en vez de decir "observado". EXTENSIVA: se suma.')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('pib_real_2011', 'pais', 1::smallint, 'ggdc_mpd',
         'Unico proveedor: serie derivada del Maddison Project.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

-- ── 4. Comprobaciones ──────────────────────────────────────────────────────────
DO $$
DECLARE n integer;
BEGIN
    -- Nada de lo que ya habia puede haberse vuelto derivado por una migracion.
    SELECT count(*) INTO n FROM indicadores.fuente_serie WHERE calculo <> 'observado';
    IF n <> 0 THEN
        RAISE EXCEPTION 'Migracion 048: ninguna serie existente debia quedar marcada como derivada, hay %', n;
    END IF;

    SELECT count(*) INTO n FROM indicadores.indicador WHERE codigo = 'pib_real_2011';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 048: falta el codigo pib_real_2011';
    END IF;

    -- La vista tiene que exponer el calculo, o la web no puede distinguirlo.
    SELECT count(*) INTO n FROM information_schema.columns
     WHERE table_schema = 'indicadores' AND table_name = 'v_observacion'
       AND column_name IN ('serie_calculo', 'serie_derivacion');
    IF n <> 2 THEN
        RAISE EXCEPTION 'Migracion 048: v_observacion no expone el calculo de la serie';
    END IF;
END $$;
