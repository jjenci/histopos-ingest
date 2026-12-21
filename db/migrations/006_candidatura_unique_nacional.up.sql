-- Fix: la constraint UNIQUE (eleccion_id, partido_id, ambito_tipo, ambito_ref_id)
-- no funciona cuando ambito_ref_id es NULL (en SQL NULL ≠ NULL). Esto permitía
-- duplicar candidaturas a nivel nacional. Lo resolvemos con un índice único
-- parcial que cubre el caso 'nacional'.
CREATE UNIQUE INDEX IF NOT EXISTS uq_candidatura_nacional
    ON elections.candidatura (eleccion_id, partido_id, ambito_tipo)
    WHERE ambito_ref_id IS NULL;
