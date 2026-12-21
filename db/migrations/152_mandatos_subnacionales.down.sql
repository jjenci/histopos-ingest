-- Deshace la 152. Los mandatos que se cargaron con src_ref (subnacionales y editoriales) se
-- borran: sin src_ref la siguiente carga no los reconoceria y los duplicaria. Las filas de
-- load_wikidata_hist.py (src_ref NULL) se quedan como estaban.

DROP VIEW IF EXISTS hist.v_mandato;
DELETE FROM hist.tenure WHERE src_ref IS NOT NULL;
ALTER TABLE hist.tenure
    DROP CONSTRAINT IF EXISTS tenure_attrs_objeto,
    DROP CONSTRAINT IF EXISTS tenure_src_ref_unica;
ALTER TABLE hist.tenure
    DROP COLUMN IF EXISTS attrs,
    DROP COLUMN IF EXISTS src_ref;
COMMENT ON COLUMN hist.tenure.polity_id IS NULL;
