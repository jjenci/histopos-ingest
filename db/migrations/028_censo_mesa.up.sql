-- Censo y participación por mesa electoral + lectura agregada por sección.
--
-- Tabla dedicada `elections.censo_mesa` (particionada por elección, como resultado_mesa)
-- en vez de doblar el CHECK exclusivo de `elections.censo_participacion`. La mesa es la
-- única fuente granular; la sección se deriva por VISTA (`v_censo_seccion`), igual que los
-- resultados.

CREATE TABLE elections.censo_mesa (
    eleccion_id   text    NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    mesa_id       integer NOT NULL REFERENCES geo.mesa_electoral(id),
    censo         integer NOT NULL CHECK (censo >= 0),
    votantes      integer NOT NULL CHECK (votantes >= 0),
    votos_validos integer NOT NULL CHECK (votos_validos >= 0),
    votos_blancos integer NOT NULL DEFAULT 0 CHECK (votos_blancos >= 0),
    votos_nulos   integer NOT NULL DEFAULT 0 CHECK (votos_nulos >= 0),
    PRIMARY KEY (eleccion_id, mesa_id)
) PARTITION BY LIST (eleccion_id);

CREATE TABLE elections.censo_mesa_default
    PARTITION OF elections.censo_mesa DEFAULT;

CREATE INDEX ON elections.censo_mesa (eleccion_id, mesa_id);

CREATE OR REPLACE FUNCTION elections.add_eleccion_partition_censo_mesa(p_eleccion_id text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    tbl text := 'censo_mesa_'
                || replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.censo_mesa
             FOR VALUES IN (%L)',
        tbl, p_eleccion_id
    );
END;
$$;

-- Censo/participación por sección = suma de sus mesas.
CREATE VIEW elections.v_censo_seccion AS
SELECT cm.eleccion_id,
       me.seccion_id,
       SUM(cm.censo)         AS censo,
       SUM(cm.votantes)      AS votantes,
       SUM(cm.votos_validos) AS votos_validos,
       SUM(cm.votos_blancos) AS votos_blancos,
       SUM(cm.votos_nulos)   AS votos_nulos
FROM elections.censo_mesa cm
JOIN geo.mesa_electoral me ON me.id = cm.mesa_id AND me.seccion_id IS NOT NULL
GROUP BY cm.eleccion_id, me.seccion_id;
