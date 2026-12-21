-- World Economic Outlook, October 2026: edicion nueva del dataset `imf_weo` (139).
--
-- POR QUE. El FMI publico el WEO de octubre el 2026-10-13 y el flow SDMX `WEO`
-- (IMF.RES:WEO 9.0.0, la misma estructura que abril) ya lo sirve. La fuente de
-- abril, `imf_weo_2026_04`, no se puede reingerir: la guardia de vintage de
-- `ImfSdmxSource` aborta si `PUBLICATION_DATE` no cae en el mes del `source_id`.
-- Es lo previsto en la 043: cada edicion es su propia fuente, con su licencia y su
-- fila en `dataset_version`, y como mucho una es la vigente.
--
-- ES LA PRIMERA SUSTITUCION DE EDICION. Hasta ahora toda alta era la primera de su
-- dataset; aqui abril pasa a `historico` (sigue consultable con `fuente=` y fuera
-- del mapa por defecto) y octubre entra `vigente` con `reemplaza_a` apuntando a
-- abril. El orden importa: `ux_dataset_version_vigente` no admite dos vigentes ni
-- un instante.
--
-- SIN HUECO EN EL MAPA. `resolverFuente` (web) solo elige ediciones con alguna
-- observacion, asi que entre esta migracion y la ingesta de octubre se sigue
-- sirviendo abril aunque ya sea `historico`.
--
-- Igual que la 044, el gancho en `raw.raw_sources` es minimo: la fuente de verdad
-- es `catalogs/phase1_spain_sources.csv` via `cli catalog-load`, que enlaza la
-- evidencia de licencia sembrada aqui (por eso esta va ANTES del catalog-load).

-- ── 1. Gancho de la fuente (idempotente; el CSV manda) ──────────────────────
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES (
    'imf_weo_2026_10',
    'World Economic Outlook (October 2026)',
    'economia mundial y paises',
    'pib pib per capita ppp poblacion y proyecciones macro por pais',
    'pais',
    'International Monetary Fund',
    'https://www.imf.org/en/publications/weo/issues/2026/10/13/world-economic-outlook-october-2026',
    'api',
    'IMF WEO Database - reutilizacion con atribucion al FMI (World Economic Outlook Database October 2026)',
    true,
    'semestral',
    'API XML SDMX',
    2,
    'Sembrada por la migracion 139. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;

-- ── 2. Evidencia de licencia ────────────────────────────────────────────────
-- Los terminos del FMI ("The Use of IMF Data") cubren el WEO entero, no una edicion:
-- se copia la evidencia de abril (079) como hizo la 095, con la atribucion de octubre.
INSERT INTO raw.raw_license_evidence (source_id, evidence_url, license_name, license_text,
                                     attribution_text, captured_by, metadata)
SELECT 'imf_weo_2026_10', e.evidence_url, e.license_name, e.license_text,
       'Source: International Monetary Fund, World Economic Outlook database (October 2026), https://data.imf.org/en/datasets/IMF.RES:WEO',
       'agente-dev/migracion-139',
       e.metadata || jsonb_build_object('copiada_de', e.source_id)
  FROM raw.raw_license_evidence e
 WHERE e.id = (SELECT max(id) FROM raw.raw_license_evidence
                WHERE source_id = 'imf_weo_2026_04'
                  AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms')
   AND NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence WHERE source_id = 'imf_weo_2026_10');

-- Clasificacion, la misma que abril (079): si el catalog-load ya paso, la deja como
-- la dejaria el; si no, el catalog-load la reescribe igual desde el CSV.
UPDATE raw.raw_sources rs
   SET redistribuible = true, derivable = true, comercial = false, copyleft = false,
       licencia_clasificacion = 'evidencia',
       licencia_evidencia_id  = (SELECT max(e.id) FROM raw.raw_license_evidence e
                                  WHERE e.source_id = rs.source_id)
 WHERE rs.source_id = 'imf_weo_2026_10'
   AND rs.licencia_clasificacion IS DISTINCT FROM 'manual'
   AND EXISTS (SELECT 1 FROM raw.raw_license_evidence e WHERE e.source_id = rs.source_id);

-- ── 3. La edicion: abril a historico, octubre vigente ───────────────────────
UPDATE indicadores.dataset_version
   SET estado = 'historico'
 WHERE dataset = 'imf_weo' AND source_id = 'imf_weo_2026_04' AND estado = 'vigente';

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde,
                                         reemplaza_a, estado)
VALUES ('imf_weo', 'imf_weo_2026_10', '2026-10', DATE '2026-10-13',
        (SELECT id FROM indicadores.dataset_version WHERE source_id = 'imf_weo_2026_04'),
        'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- ── 4. Comprobaciones ───────────────────────────────────────────────────────
-- Como en la 044: el ON CONFLICT podria haber saltado el alta en silencio.
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE dataset = 'imf_weo' AND estado = 'vigente' AND source_id = 'imf_weo_2026_10';
    ASSERT n = 1, 'Migracion 139: imf_weo_2026_10 debe ser la edicion vigente de imf_weo';

    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE dataset = 'imf_weo' AND estado = 'vigente';
    ASSERT n = 1, 'Migracion 139: imf_weo debe tener exactamente 1 edicion vigente, tiene ' || n;

    SELECT count(*) INTO n FROM raw.raw_license_evidence WHERE source_id = 'imf_weo_2026_10';
    ASSERT n = 1, 'Migracion 139: falta la evidencia de licencia de imf_weo_2026_10, hay ' || n;
END $$;

-- Sin `refrescar_catalogo`: el catalogo junta dataset y edicion vigente en vivo (050) y
-- la ingesta de octubre ya lo refresca al terminar (`cli series-ingest`).
