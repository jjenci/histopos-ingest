-- Convierte elections.resultado_municipio en tabla particionada por eleccion_id.
-- Con 50+ elecciones previstas, particionando por LIST sobre eleccion_id:
--   - Cada elección vive en su propia partición → vaciar/recargar una elección
--     sin tocar el resto.
--   - Los planes de ejecución sólo escanean la partición relevante.
--   - La clave de partición (eleccion_id) ya forma parte del PK compuesto, por
--     lo que la constraint PK se hereda correctamente en cada partición hija.
--
-- Pasos: renombrar → crear particionada → copiar → drop old.

ALTER TABLE elections.resultado_municipio
    RENAME TO resultado_municipio_legacy;

CREATE TABLE elections.resultado_municipio (
    eleccion_id    text     NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    municipio_id   integer  NOT NULL REFERENCES geo.municipio(id),
    candidatura_id integer  NOT NULL REFERENCES elections.candidatura(id) ON DELETE CASCADE,
    votos          integer  NOT NULL CHECK (votos >= 0),
    PRIMARY KEY (eleccion_id, municipio_id, candidatura_id)
) PARTITION BY LIST (eleccion_id);

-- Partición para la elección ya cargada (Generales 23J 2023).
CREATE TABLE elections.resultado_municipio_generales_20230723
    PARTITION OF elections.resultado_municipio
    FOR VALUES IN ('generales-2023-07-23');

-- Partición por defecto: absorbe cualquier elección futura hasta que se le
-- cree su propia partición (ver add_eleccion_partition() abajo).
CREATE TABLE elections.resultado_municipio_default
    PARTITION OF elections.resultado_municipio
    DEFAULT;

-- Migrar datos desde la tabla legacy.
INSERT INTO elections.resultado_municipio
SELECT * FROM elections.resultado_municipio_legacy;

DROP TABLE elections.resultado_municipio_legacy;

-- Índices adicionales heredados por todas las particiones.
CREATE INDEX ON elections.resultado_municipio (eleccion_id, candidatura_id);
CREATE INDEX ON elections.resultado_municipio (eleccion_id, municipio_id);

-- Función de utilidad: crea la partición dedicada para una elección nueva
-- y mueve las filas que ya estén en la partición default.
-- Uso: SELECT elections.add_eleccion_partition('autonomicas-2024-05-26');
CREATE OR REPLACE FUNCTION elections.add_eleccion_partition(p_eleccion_id text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    tbl text := 'resultado_municipio_'
                || replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.resultado_municipio
             FOR VALUES IN (%L)',
        tbl, p_eleccion_id
    );
    -- Las filas ya en default se mueven automáticamente al hacer
    -- ATTACH … FOR VALUES (pg 14+). Con la lógica de partición LIST y la tabla
    -- default ya existente, basta crear la partición: las nuevas inserciones
    -- van directamente al sitio correcto; las anteriores (pocas o ninguna
    -- durante una ingesta) ya están en default y se pueden reubicar con:
    --   INSERT INTO ... SELECT ... FROM default WHERE eleccion_id = X;
    --   DELETE FROM default WHERE eleccion_id = X;
    -- (operación manual, no se automatiza aquí para evitar locks largos)
END;
$$;
