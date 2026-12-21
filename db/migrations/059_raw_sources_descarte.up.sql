-- Una fuente evaluada que NO da series tiene que poder decirlo.
--
-- Hasta aquí el vocabulario de `ingestion_status` solo sabía hablar de calendario
-- (`candidate` = "todavía no", `paused` = "ahora no", `retired` = "ya no"). No
-- tenía cómo decir "esto se miró y no hay nada que traer", así que `boe_opendata`
-- y `hacienda_datos_abiertos` llevaban meses en `candidate`, indistinguibles del
-- trabajo pendiente de verdad en la matriz de /ingesta/procesos. El descarte
-- vivía en notas aparte y no existía en el producto.
--
-- Dos decisiones que conviene dejar escritas, porque las dos parecen otra cosa:
--
-- 1. **El dueño de `descartada` es el CSV, no la app.** La 039 estableció que
--    `catalog-load` no toca `ingestion_status` porque el estado operativo
--    ("¿la queremos ahora?") es una decisión de calendario de la sección
--    /ingesta. Eso sigue igual. Pero "esta fuente no publica series" no es
--    calendario: es una propiedad permanente de la fuente, del mismo tipo que su
--    licencia o su formato, y por tanto del catálogo. `catalog-load` la escribe
--    a partir de la columna `descarte_motivo` del CSV, y SOLO esa.
--
-- 2. **Aquí no hay backfill, y es a propósito.** En una base recién creada
--    `raw.raw_sources` está vacía cuando corren las migraciones (lo dice la
--    propia 039), así que un UPDATE aquí sería un no-op y `catalog-load`
--    reinsertaría las fuentes como `candidate` acto seguido. El descarte tiene
--    que viajar en el CSV para ser reproducible; esta migración solo abre el
--    hueco donde ponerlo.

ALTER TABLE raw.raw_sources
    ADD COLUMN descarte_motivo text NOT NULL DEFAULT '';

ALTER TABLE raw.raw_sources
    DROP CONSTRAINT raw_sources_ingestion_status_check;

ALTER TABLE raw.raw_sources
    ADD CONSTRAINT raw_sources_ingestion_status_check
    CHECK (ingestion_status IN ('candidate', 'active', 'paused', 'retired', 'descartada'));

-- Un descarte sin motivo no informa de nada, que es exactamente el problema del
-- que venimos: una columna que vale lo mismo para todas las filas.
ALTER TABLE raw.raw_sources
    ADD CONSTRAINT raw_sources_descarte_check
    CHECK (ingestion_status <> 'descartada' OR btrim(descarte_motivo) <> '');

COMMENT ON COLUMN raw.raw_sources.descarte_motivo IS
    'Por qué esta fuente quedó fuera, con la fecha de la verificación en vivo. '
    'Vacío salvo en las descartadas (lo garantiza raw_sources_descarte_check). '
    'Lo escribe catalog-load desde la columna homónima del CSV de fuentes.';

COMMENT ON COLUMN raw.raw_sources.ingestion_status IS
    'Estado OPERATIVO de la fuente, propiedad de la sección /ingesta de la app. '
    'candidate = catalogada pero no la ingerimos · active = en ingesta · '
    'paused = suspendida a propósito · retired = ya no se usa. '
    'catalog-load NO modifica ninguno de esos cuatro deliberadamente: el CSV '
    'describe la fuente, no decide si la queremos ahora. La excepción es '
    'descartada = evaluada y sin series que quepan en indicadores, que SÍ '
    'escribe catalog-load, porque eso describe a la fuente y no al calendario.';

-- La descripción del comando explicaba la regla de la 039 en una línea; ahora la
-- regla tiene una excepción y la línea tiene que contarla.
UPDATE ops.comando
   SET descripcion = 'Upsert de las fuentes del CSV en raw.raw_sources. No toca '
                     'ingestion_status, salvo para marcar (o levantar) el descarte '
                     'que declare la columna descarte_motivo.'
 WHERE clave = 'catalog-load';
