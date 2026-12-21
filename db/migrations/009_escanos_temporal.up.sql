-- Escaños por circunscripción con historial temporal.
-- La columna geo.provincia.escanos_congreso refleja la asignación vigente;
-- esta tabla guarda el historial completo cuando la LOREG cambie el reparto.
--
-- Estructura: una fila por (provincia, tipo_eleccion, periodo).
-- valid_to NULL = vigente hoy.

CREATE TABLE elections.escanos_circunscripcion (
    provincia_id    smallint NOT NULL REFERENCES geo.provincia(id),
    eleccion_tipo   text     NOT NULL DEFAULT 'generales',
    valid_from      date     NOT NULL,
    valid_to        date,
    escanos         smallint NOT NULL CHECK (escanos > 0),
    PRIMARY KEY (provincia_id, eleccion_tipo, valid_from),
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE INDEX ix_esc_circ_tipo_fecha
    ON elections.escanos_circunscripcion (eleccion_tipo, valid_from, valid_to);

-- Carga inicial desde el snapshot actual de geo.provincia.
-- valid_from = 2004-03-14 (última reforma LOREG que cambió el reparto base).
INSERT INTO elections.escanos_circunscripcion
    (provincia_id, eleccion_tipo, valid_from, escanos)
SELECT id, 'generales', '2004-03-14', escanos_congreso
FROM geo.provincia
WHERE escanos_congreso > 0;

-- Vista de conveniencia: escaños vigentes hoy por provincia para generales.
CREATE OR REPLACE VIEW elections.escanos_vigentes AS
SELECT
    p.id           AS provincia_id,
    p.codigo_ine,
    p.nombre,
    ec.escanos,
    ec.valid_from,
    ec.valid_to
FROM geo.provincia p
JOIN elections.escanos_circunscripcion ec
  ON ec.provincia_id  = p.id
 AND ec.eleccion_tipo = 'generales'
 AND ec.valid_from   <= CURRENT_DATE
 AND (ec.valid_to IS NULL OR ec.valid_to > CURRENT_DATE);
