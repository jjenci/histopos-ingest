-- Permite kind='frontera' en analysis.saved_view: "vistas de detalle" guardadas
-- (frontera de detalle / niveles mixtos del mapa — paso 3). El CHECK previo
-- (mig. 018) admitía 'query','group','metric','scenario'. Se descubre el constraint
-- por su definición (independiente del nombre) y se sustituye por uno que incluye
-- 'frontera'.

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
  ADD CONSTRAINT saved_view_kind_check
  CHECK (kind IN ('query', 'group', 'metric', 'scenario', 'frontera'));
