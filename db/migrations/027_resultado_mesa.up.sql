-- Resultados por mesa electoral (hoja de detalle) + lectura agregada por sección.
--
-- `elections.resultado_mesa` particionada por elección (LIST), igual que
-- `resultado_municipio` (mig. 012): cada elección en su partición → recargar una sin
-- tocar el resto. Volumen ~2M filas/elección × N elecciones.
--
-- La SECCIÓN no tiene tabla propia de resultados: se lee por VISTA agregando mesa→sección
-- (`v_resultado_seccion`). Las lecturas de sección siempre van con scope de un municipio,
-- así que la vista toca pocas filas con partition pruning. Evita una segunda fuente de
-- verdad. (Materializar solo si algún día se pide coroplético nacional de secciones.)
-- Las vistas resuelven el partido canónico igual que las de mig. 016.

CREATE TABLE elections.resultado_mesa (
    eleccion_id    text     NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    mesa_id        integer  NOT NULL REFERENCES geo.mesa_electoral(id),
    candidatura_id integer  NOT NULL REFERENCES elections.candidatura(id) ON DELETE CASCADE,
    votos          integer  NOT NULL CHECK (votos >= 0),
    PRIMARY KEY (eleccion_id, mesa_id, candidatura_id)
) PARTITION BY LIST (eleccion_id);

CREATE TABLE elections.resultado_mesa_default
    PARTITION OF elections.resultado_mesa DEFAULT;

CREATE INDEX ON elections.resultado_mesa (eleccion_id, candidatura_id);
CREATE INDEX ON elections.resultado_mesa (eleccion_id, mesa_id);

-- Crea la partición dedicada de una elección (espejo de elections.add_eleccion_partition).
CREATE OR REPLACE FUNCTION elections.add_eleccion_partition_mesa(p_eleccion_id text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    tbl text := 'resultado_mesa_'
                || replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.resultado_mesa
             FOR VALUES IN (%L)',
        tbl, p_eleccion_id
    );
END;
$$;

-- ── Vistas canónicas (agregadas por partido canónico) ─────────────────────────────
-- Sección: agrega mesa → sección vía geo.mesa_electoral.seccion_id.
CREATE VIEW elections.v_resultado_seccion AS
SELECT rm.eleccion_id,
       me.seccion_id,
       can.id        AS partido_id,
       can.sigla     AS sigla,
       can.nombre    AS nombre,
       can.color_hex AS color_hex,
       SUM(rm.votos) AS votos
FROM elections.resultado_mesa rm
JOIN geo.mesa_electoral me   ON me.id  = rm.mesa_id AND me.seccion_id IS NOT NULL
JOIN elections.candidatura c ON c.id   = rm.candidatura_id
JOIN elections.partido p     ON p.id   = c.partido_id
JOIN elections.partido can   ON can.id = p.canonico_id
GROUP BY rm.eleccion_id, me.seccion_id, can.id, can.sigla, can.nombre, can.color_hex;

-- Mesa: para el desglose por mesa del Inspector.
CREATE VIEW elections.v_resultado_mesa AS
SELECT rm.eleccion_id,
       rm.mesa_id,
       can.id        AS partido_id,
       can.sigla     AS sigla,
       can.nombre    AS nombre,
       can.color_hex AS color_hex,
       SUM(rm.votos) AS votos
FROM elections.resultado_mesa rm
JOIN elections.candidatura c ON c.id   = rm.candidatura_id
JOIN elections.partido p     ON p.id   = c.partido_id
JOIN elections.partido can   ON can.id = p.canonico_id
GROUP BY rm.eleccion_id, rm.mesa_id, can.id, can.sigla, can.nombre, can.color_hex;
