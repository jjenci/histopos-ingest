-- Historial temporal de nombre y color de cada partido.
-- La tabla elections.partido contiene el estado vigente (desnormalizado para
-- rendimiento en JOINs). Esta tabla guarda el historial completo.
--
-- Regla: cuando cambia elections.partido.nombre o .color_hex, el trigger
-- cierra la fila vigente (valid_to = now()) y abre una nueva.

CREATE TABLE elections.partido_historia (
    id          bigserial   PRIMARY KEY,
    partido_id  integer     NOT NULL REFERENCES elections.partido(id),
    nombre      text        NOT NULL,
    color_hex   char(7)     NOT NULL,
    valid_from  timestamptz NOT NULL DEFAULT now(),
    valid_to    timestamptz,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE INDEX ix_partido_hist_partido
    ON elections.partido_historia (partido_id, valid_from DESC);
CREATE INDEX ix_partido_hist_vigente
    ON elections.partido_historia (partido_id)
    WHERE valid_to IS NULL;

-- Snapshot inicial: una fila vigente por cada partido actual.
INSERT INTO elections.partido_historia (partido_id, nombre, color_hex)
SELECT id, nombre, color_hex FROM elections.partido;

-- Trigger: al UPDATE de nombre o color en elections.partido, cierra el
-- periodo anterior y abre uno nuevo.
CREATE OR REPLACE FUNCTION partido_historia_track()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.nombre <> NEW.nombre OR OLD.color_hex <> NEW.color_hex THEN
        UPDATE elections.partido_historia
           SET valid_to = now()
         WHERE partido_id = OLD.id AND valid_to IS NULL;

        INSERT INTO elections.partido_historia (partido_id, nombre, color_hex)
        VALUES (NEW.id, NEW.nombre, NEW.color_hex);
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_partido_historia
    AFTER UPDATE OF nombre, color_hex ON elections.partido
    FOR EACH ROW EXECUTE FUNCTION partido_historia_track();
