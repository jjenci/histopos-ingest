-- Permite kind='scenario' en analysis.saved_view: escenarios guardados (Fase 3,
-- paso 5 del explorador de datos). El CHECK previo (mig. 017) admitía
-- 'query','group','metric'. Se descubre el constraint por su definición
-- (independiente del nombre) y se sustituye por uno que incluye 'scenario'.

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
  ADD CONSTRAINT saved_view_kind_check CHECK (kind IN ('query', 'group', 'metric', 'scenario'));
