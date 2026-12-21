-- Permite kind='metric' en analysis.saved_view: métricas derivadas guardadas
-- (Fase 2 del explorador de datos). El CHECK original (mig. 014) solo admitía
-- 'query' y 'group'. Se descubre el constraint por su definición (independiente
-- del nombre autogenerado) y se sustituye por uno que incluye 'metric'.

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
  ADD CONSTRAINT saved_view_kind_check CHECK (kind IN ('query', 'group', 'metric'));
