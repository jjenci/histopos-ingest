-- `ingestion_status` pasa a significar algo, y a tener dueño.
--
-- El problema: `catalog.upsert_raw_sources` nunca toca esta columna, así que las
-- 22 fuentes llevaban desde siempre en `candidate`, el valor por defecto. Una
-- columna que vale lo mismo para todas las filas no informa de nada, y la
-- pantalla de procesos no podía usarla como semáforo.
--
-- No era un bug del cargador: era que la columna no tenía dueño. Se lo damos.
-- `ingestion_status` es **estado operativo** (¿queremos ingerir esto ahora?), no
-- un dato del catálogo (¿qué es esta fuente?), y por eso su dueño pasa a ser la
-- sección /ingesta de la app. `catalog-load` sigue sin tocarla, ahora a
-- propósito y documentado.
--
-- Activamos las que de verdad se están ingiriendo hoy: las que ya tienen series
-- publicadas. Las demás se quedan en `candidate`, que a partir de ahora quiere
-- decir "catalogada, todavía no la ingerimos".
--
-- El criterio es `indicadores.fuente_serie` y NO `ops.adaptador`: esa tabla la
-- puebla el comando Python `adapters-sync`, así que durante un `migrate up`
-- está vacía y la migración no activaría nada. Una fuente con series publicadas
-- es, por definición, una fuente que ingerimos — y en una BD recién creada no
-- hay ninguna, que es exactamente lo correcto.

UPDATE raw.raw_sources s
   SET ingestion_status = 'active',
       updated_at = now()
 WHERE s.ingestion_status = 'candidate'
   AND EXISTS (SELECT 1 FROM indicadores.fuente_serie fs WHERE fs.source_id = s.source_id)
   AND btrim(s.license) <> ''
   AND s.license !~* 'pendiente|unknown|desconocid';

COMMENT ON COLUMN raw.raw_sources.ingestion_status IS
    'Estado OPERATIVO de la fuente, propiedad de la sección /ingesta de la app. '
    'candidate = catalogada pero no la ingerimos · active = en ingesta · '
    'paused = suspendida a propósito · retired = ya no se usa. '
    'catalog-load NO la modifica deliberadamente: el CSV describe la fuente, no '
    'decide si la queremos ahora.';

-- La matriz de fuentes ordena y filtra por esto.
CREATE INDEX ix_raw_sources_estado ON raw.raw_sources (ingestion_status, priority);
