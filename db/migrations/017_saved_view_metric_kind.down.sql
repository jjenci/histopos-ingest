-- Revierte 017: vuelve al CHECK que solo admite 'query' y 'group'.
-- (Las filas con kind='metric' deben haberse eliminado antes; si no, el ADD falla.)

DO $$
DECLARE c text;
BEGIN
  SELECT conname INTO c
  FROM pg_constraint
  WHERE conrelid = 'analysis.saved_view'::regclass
    AND contype = 'c'
    AND pg_get_constraintdef(oid) ILIKE '%kind%';
  IF c IS NOT NULL THEN
    EXECUTE format('ALTER TABLE analysis.saved_view DROP CONSTRAINT %I', c);
  END IF;
END $$;

ALTER TABLE analysis.saved_view
  ADD CONSTRAINT saved_view_kind_check CHECK (kind IN ('query', 'group'));
