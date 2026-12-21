-- Fronteras historicas de otras fuentes: Cliopatria, Historical Basemaps, CShapes 2.0 y
-- ChronoAtlas, cada una con su interpretacion, su licencia y su atribucion (160).
--
-- POR QUE. El mapa historico solo tenia OpenHistoricalMap. Estas fuentes cubren lo que OHM
-- no tiene (antiguedad, colonias) y permiten contrastar, pero sus licencias no son CC0: dos
-- de ellas no se pueden usar comercialmente y dos son copyleft. No se pueden mezclar.
--
-- LAS TRES REGLAS.
--   1. UNA INTERPRETACION POR FUENTE, NUNCA LA DE DEFECTO. Todo lo de una fuente (lindes,
--      vinculos, nombres, codigos, relaciones, eventos) cuelga de afirmaciones de SU
--      interpretacion. OHM sigue en `estandar` y `hist.v_shape` no cambia.
--   2. CADA FUENTE TIENE SUS PROPIAS UNIDADES Y TERRITORIOS. No escribe sobre las polities
--      de OHM: `hist-ohm-sync` funde polities por sus codigos `wikidata`/`ohm_relation`,
--      reapunta TODO lo que cuelga de ellas y sobrescribe su vigencia, asi que una linde de
--      Cliopatria colgada de la polity de Francia acabaria mezclada con OHM en la primera
--      fusion. La identidad entre fuentes es un hecho aparte con su evidencia:
--      `hist.equivalencia`. Por lo mismo, una fuente NO usa los esquemas de codigo `wikidata`,
--      `ohm_relation` ni `iso_*`: el QID que declara va en `wikidata_fuente` (no es de fiar:
--      Cliopatria da Q148 a la Republica de China).
--   3. AISLAMIENTO IMPUESTO POR LA BD. Los derivados (espejo geo.*, cobertura, reparto,
--      lindes editoriales) solo admiten lindes de la interpretacion por defecto: lo imponen
--      los triggers de la seccion 5, no la disciplina de quien escribe. Comprobacion:
--      scripts/verify_fronteras_hist.sql.
--
-- QUE ANADE.
--   1. Vocabulario: polity_kind `dataset_unit`, source_kind, code_scheme, boundary_kind.
--   2. Las interpretaciones cliopatria, historical_basemaps, cshapes_2_0 y chronoatlas.
--   3. Sus filas en raw.raw_sources y la evidencia literal de su licencia (leida en origen
--      el 2026-11-04). Las migraciones siembran antes que catalog-load, y el CSV manda.
--   4. `hist.interpretacion_fuente`: la politica de licencia de cada interpretacion, y su
--      lectura `hist.v_interpretacion_licencia` (lo que necesita la web para atribuir).
--   5. Las guardas de aislamiento.
--   6. Las vistas sin filtrar por defecto o por interpretacion (`v_polity`, `v_shape_base`,
--      `v_*_interp`) y la lectura parametrizada `hist.shape_de(interpretacion, fecha)`.
--   7. El informe de rechazos por fuente, la equivalencia de identidad y, en staging, las
--      propuestas para revision humana y los cruces de terceros.
--   8. geo.sincronizar_hist_polity, hist.cobertura_anual, hist.huecos_ohm e hist.lindes_en
--      leen solo la interpretacion por defecto. Hoy todo esta en `estandar`, asi que el
--      resultado no cambia; sin esto, la primera carga de una fuente los contaminaria.
--      Unica excepcion deliberada: hist.lindes_en desempata por id cuando dos lindes de un
--      territorio duran lo mismo (antes mandaba el orden fisico). getGeomPaisesHist lleva el
--      mismo desempate desde esta version de la web; hay que relanzar hist-reparto tras desplegar.
--   9. Los comandos de la cola (su par es worker.COMANDOS).
--
-- QUE NO HACE. No carga ninguna linde (lo hacen los comandos hist-*-sync) y no comprueba
-- datos: una BD vacia pasa esta migracion.
--
-- OJO: `hist.cobertura_anual` se recrea SIN POBLAR (una matview no admite otra definicion):
-- tras migrar hay que refrescarla (`REFRESH MATERIALIZED VIEW hist.cobertura_anual`). Hasta
-- entonces la web dice «cobertura no calculada», como tras la 134. Ver docs/ingesta-cliopatria.md.

-- ── 1. Vocabulario ────────────────────────────────────────────────────────────

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('polity_kind', 'dataset_unit', 'Unidad de un dataset',
  'La unidad tal como la define una fuente, que puede atravesar varios regimenes (el gwcode 710 de CShapes es Qing, la Republica y la RPC). Su relacion con las entidades historicas va en hist.equivalencia.', 230),
 ('source_kind', 'dataset', 'Conjunto de datos', '', 10),
 ('source_kind', 'crosswalk', 'Tabla de cruce', 'Evidencia de identidad entre fuentes: hereda la licencia de lo que cruza.', 20),
 ('source_kind', 'bibliography', 'Referencia bibliografica', '', 30),
 ('boundary_kind', 'linear', 'Linea', 'Linde-linea, moderna.', 10),
 ('boundary_kind', 'frontier_zone', 'Franja', 'Linde-franja: marca, desierto o zona tribal.', 20),
 ('code_scheme', 'wikidata', 'Wikidata', 'QID verificado: identidad canonica de la interpretacion por defecto.', 10),
 ('code_scheme', 'ohm_relation', 'Relacion de OHM', '', 20),
 ('code_scheme', 'superseded_by', 'Fundida en', 'Redireccion de una polity fundida a su superviviente.', 30),
 ('code_scheme', 'iso_3166_1_alpha3', 'ISO 3166-1 alfa-3', '', 40),
 ('code_scheme', 'iso_3166_1_alpha2', 'ISO 3166-1 alfa-2', '', 50),
 ('code_scheme', 'iso_3166_3', 'ISO 3166-3', '', 60),
 ('code_scheme', 'wikidata_fuente', 'QID que declara una fuente', 'Lo que dice la fuente, sin verificar: nunca identidad. Las fuentes no por defecto no usan `wikidata`.', 70),
 ('code_scheme', 'cliopatria', 'Cliopatria (Name)', 'Identidad interna de Cliopatria; cambia entre versiones.', 80),
 ('code_scheme', 'seshat', 'Seshat (SeshatID)', 'Solo para enlazar a seshat-db.com/core/polity/<id>.', 90),
 ('code_scheme', 'cshapes_gw', 'CShapes (gwcode)', 'Gleditsch-Ward; un codigo atraviesa varios regimenes.', 100),
 ('code_scheme', 'hbm_name', 'Historical Basemaps (NAME)', 'NAME normalizado.', 110),
 ('code_scheme', 'chronoatlas', 'ChronoAtlas', 'Identificador de sus datos propios.', 120)
ON CONFLICT (kind, key) DO NOTHING;

-- ── 2. Interpretaciones ───────────────────────────────────────────────────────

INSERT INTO hist.interpretation (key, label, description, is_default) VALUES
 ('cliopatria', 'Cliopatria (Seshat)', 'Lindes de Cliopatria, 3400 a. C.-2024. CC BY 4.0.', false),
 ('historical_basemaps', 'Historical Basemaps', 'Instantaneas de A. Ourednik et al. GPL-3.0, tratada como no comercial por lo que pide su autor. Aislada.', false),
 ('cshapes_2_0', 'CShapes 2.0', 'Estados y dependencias 1886-2019. CC BY-NC-SA 4.0. Aislada.', false),
 ('chronoatlas', 'ChronoAtlas', 'Solo sus datos propios CC0: eventos con fuentes y bibliografia.', false)
ON CONFLICT (key) DO NOTHING;

-- ── 3. Catalogo y evidencia de licencia ───────────────────────────────────────
--
-- Como en la 051: el CSV (catalogs/phase1_spain_sources.csv) es el dueno y catalog-load lo
-- repasa, pero la FK de abajo y la de hist.source necesitan la fila ya, y la clasificacion
-- `evidencia` exige que la evidencia exista antes que catalog-load.

INSERT INTO raw.raw_sources
 (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url,
  access_method, license, attribution_required, update_frequency, raw_format, priority, notes,
  ingestion_status, redistribuible, derivable, comercial, copyleft)
VALUES
 ('cliopatria', 'Cliopatria', 'territorio', 'lindes historicas de entidades politicas 3400 a. C.-2024', 'pais',
  'Seshat Global History Databank', 'https://github.com/Seshat-Global-History-Databank/cliopatria',
  'download', 'CC-BY-4.0', true, 'por release', 'GeoJSON en ZIP', 3,
  'cliopatria.geojson.zip de un tag fijado. seshat-db.com solo es visor del mismo dataset: no se ingiere dos veces.',
  'candidate', true, true, true, false),
 ('historical_basemaps', 'Historical Basemaps', 'territorio', 'instantaneas mundiales de lindes historicas', 'pais',
  'A. Ourednik et al.', 'https://github.com/aourednik/historical-basemaps',
  'download', 'GPL-3.0-only', true, 'continua (repositorio sin releases)', 'GeoJSON', 4,
  'geojson/world_*.geojson de un commit fijado. comercial=false por decision del usuario: el LICENSE es GPL-3.0, pero el autor pide no usarlo comercialmente (issue 76).',
  'candidate', true, true, false, true),
 ('cshapes_2_0', 'CShapes 2.0', 'territorio', 'estados independientes y dependencias 1886-2019', 'pais',
  'ETH Zurich, International Conflict Research', 'https://icr.ethz.ch/data/cshapes/',
  'download', 'CC-BY-NC-SA-4.0', true, 'por edicion', 'GeoJSON', 4,
  'CShapes-2.0.geojson por sha256. status/owner/b_def salen del paquete R, que declara GPL (>= 2): se importan tratadas como CC BY-NC-SA 4.0, con la ambiguedad anotada.',
  'candidate', true, true, false, true),
 ('chronoatlas', 'ChronoAtlas', 'eventos y fuentes', 'eventos con fuentes y bibliografia propios; cruces de identidad', 'pais',
  'chronoatlas contributors', 'https://github.com/chronoatlas-org/chronoatlas',
  'download', 'CC0-1.0', false, 'continua (repositorio sin releases)', 'YAML', 5,
  'Solo lo propio CC0. Sus copias de OHM, Cliopatria y CShapes se toman del origen. Los cruces de data/imports heredan la licencia de su carpeta.',
  'candidate', true, true, true, false)
ON CONFLICT (source_id) DO NOTHING;

-- El orden importa: catalog-load enlaza la ultima evidencia de la fuente, asi que la que
-- funda la clasificacion va la ultima de cada una.
INSERT INTO raw.raw_license_evidence
 (source_id, evidence_url, observed_at, license_name, license_text, attribution_text, captured_by, metadata)
SELECT v.source_id, v.url, '2026-11-04 12:00:00+00', v.nombre, v.texto, v.atribucion, 'agente-dev/migracion-160', v.meta::jsonb
  FROM (SELECT w.*, row_number() OVER () AS orden FROM (VALUES
   ('cliopatria', 'https://seshat-db.com/terms/current/', 'CC BY-SA 4.0 (resto de Seshat, no se importa)',
    'Public Data: Can be viewed by anyone and downloaded by registered users who have accepted the Terms. Licensed under the Creative Commons Attribution–ShareAlike 4.0 International License (CC BY-SA 4.0).',
    NULL, '{"nota":"Vale para el resto de Seshat, no para Cliopatria, y por eso no se importa nada de ahi. El SeshatID solo sirve para enlazar."}'),
   ('cliopatria', 'https://github.com/Seshat-Global-History-Databank/cliopatria/blob/v0.2.1/LICENSE.md', 'CC BY 4.0',
    'This data is licensed under a Creative Commons Attribution 4.0 International License (http://creativecommons.org/licenses/by/4.0/), which permits use, sharing, adaptation, distribution and reproduction in any medium or format, as long as you give appropriate credit to the original author(s) and the source, provide a link to the Creative Commons license, and indicate if changes were made.',
    'Cliopatria, Seshat Global History Databank, v0.2.1, CC BY 4.0 — modificado: simplificado y fechas convertidas',
    '{"tag":"v0.2.1","commit":"5f433377139a6eeaeacbdc894b70f8805b72c8b5","sha256_zip":"e10a4e429fca708788ff9e7572a95fce801fae55852d217cffabc1c59cd4eed4","doi_version":"10.5281/zenodo.23128623","doi_concepto":"10.5281/zenodo.13363120"}'),
   ('historical_basemaps', 'https://github.com/aourednik/historical-basemaps/blob/4b5039e50d8d2464b065bd76ad6086cd4597108d/LICENSE', 'GPL-3.0',
    'GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007',
    'Historical Basemaps, A. Ourednik et al., GPL-3.0',
    '{"commit":"4b5039e50d8d2464b065bd76ad6086cd4597108d","sha256_license":"8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903","nota":"Sin aviso de version posterior ni cabeceras: se registra como GPL-3.0-only por prudencia."}'),
   ('historical_basemaps', 'https://github.com/aourednik/historical-basemaps/issues/76', 'GPL-3.0, y el autor pide no usarlo comercialmente',
    'Sorry, no commercial use. This is GPL for a reason. I''ve 99% alone on this project, with strictly no funding, and find it rather special that people try to make money of it',
    NULL, '{"nota":"Intencion declarada por el autor el 2026-09-10; la GPL-3.0 por si misma si permite el uso comercial. Decision del usuario (2026-11-04): tratarla como comercial=false."}'),
   ('cshapes_2_0', 'https://cran.r-project.org/web/packages/cshapes/index.html', 'GPL (>= 2) en el paquete R',
    'License: GPL-2 | GPL-3 [expanded from: GPL (≥ 2)]',
    NULL, '{"nota":"status, owner y b_def solo vienen en el paquete R. Decision del usuario (2026-11-04): se importan tratadas como CC BY-NC-SA 4.0, la mas restrictiva. Ambiguedad abierta."}'),
   ('cshapes_2_0', 'https://icr.ethz.ch/data/cshapes/', 'CC BY-NC-SA 4.0',
    'CShapes by Schvitz, Rüegger, Girardin, Cederman, Weidmann, Gleditsch is licensed under a Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License. When using this dataset in your research, please cite the following publication: Schvitz, Guy, Seraina Rüegger, Luc Girardin, Lars-Erik Cederman, Nils Weidmann, and Kristian Skrede Gleditsch. 2022. “Mapping The International System, 1886-2017: The CShapes 2.0 Dataset.” Journal of Conflict Resolution 66(1): 144–61.',
    'CShapes 2.0 (Schvitz et al. 2022, Journal of Conflict Resolution), CC BY-NC-SA 4.0, uso no comercial',
    '{"sha256_geojson":"384b1ea90b9419f30a858d7ec237c85a22c60d1b35b5f85f215a1204f9989d42"}'),
   ('chronoatlas', 'https://github.com/chronoatlas-org/chronoatlas/blob/4df9d52a523d0140815959902db25170844ed01f/data/README.md', 'CC0 1.0 (datos propios)',
    'Data we create is dedicated to the public domain under CC0 1.0. That covers everything in this folder except imports/. imports/<dataset>/ folders hold third-party data under that dataset''s own license. Each one has its own LICENSE and a manifest recording where the data came from. Some of these licenses are non-commercial and/or share-alike. For example, CShapes 2.0 is CC BY-NC-SA 4.0. Files from different import folders are never merged together.',
    NULL, '{"commit":"4df9d52a523d0140815959902db25170844ed01f","arbol":"76d597d32e0d56f74364f88b93b8f7b40f53fba2","codigo":"MIT","data_license_sha256":"a2010f343487d3f7618affe54f789f5487602331c0a8d03f49e9a7c547cf0499"}')
  ) AS w(source_id, url, nombre, texto, atribucion, meta)) AS v
 WHERE NOT EXISTS (SELECT 1 FROM raw.raw_license_evidence e
                    WHERE e.source_id = v.source_id AND e.evidence_url = v.url)
 -- Sin este ORDER BY el orden es el del anti-join por hash, y `max(id)` citaria la licencia
 -- del resto de Seshat para Cliopatria y la GPL del paquete R para CShapes.
 ORDER BY v.orden;

UPDATE raw.raw_sources s
   SET ingestion_status = 'active',
       licencia_clasificacion = CASE WHEN s.source_id = 'historical_basemaps' THEN 'manual' ELSE 'evidencia' END,
       licencia_evidencia_id = CASE WHEN s.source_id = 'historical_basemaps' THEN NULL
            ELSE (SELECT max(e.id) FROM raw.raw_license_evidence e WHERE e.source_id = s.source_id) END
 WHERE s.source_id IN ('cliopatria', 'historical_basemaps', 'cshapes_2_0', 'chronoatlas')
   AND s.licencia_clasificacion IS NULL;

-- ── 4. Politica de licencia por interpretacion ────────────────────────────────

CREATE TABLE hist.interpretacion_fuente (
    interpretation_id uuid PRIMARY KEY REFERENCES hist.interpretation(id) ON DELETE CASCADE,
    raw_source_id     text NOT NULL UNIQUE REFERENCES raw.raw_sources(source_id),
    licencia_spdx     text NOT NULL CHECK (licencia_spdx ~ '^[A-Za-z0-9.+-]+$'),
    licencia_url      text NOT NULL CHECK (licencia_url ~* '^https?://'),
    origen_url        text NOT NULL CHECK (origen_url ~* '^https?://'),
    codigo_url        text CHECK (codigo_url ~* '^https?://'),
    -- Aislada: no entra en ningun derivado ni se mezcla con otra interpretacion.
    aislada           boolean NOT NULL DEFAULT true,
    -- intervalo: cada linde vale para su vigencia. instantanea: cada linde vale solo para su
    -- ano y el mapa elige la instantanea mas cercana anterior o igual a la fecha pedida.
    modo_temporal     text NOT NULL DEFAULT 'intervalo'
                      CHECK (modo_temporal IN ('intervalo', 'instantanea')),
    atribucion        text NOT NULL CHECK (btrim(atribucion) <> ''),
    aviso             text NOT NULL DEFAULT '',
    version           text,
    version_ref       jsonb NOT NULL DEFAULT '{}'::jsonb,
    cargado_en        timestamptz
);
COMMENT ON TABLE hist.interpretacion_fuente IS
'Politica de licencia de una interpretacion con fuente propia (160). Los permisos (comercial, copyleft, derivable, redistribuible) no se repiten: salen de raw.raw_sources, cuyo dueno es el catalogo. Lectura: hist.v_interpretacion_licencia.';
COMMENT ON COLUMN hist.interpretacion_fuente.atribucion IS
'Texto literal que se ensena con el mapa y dentro de cada exportacion. El comando de la fuente lo reescribe con la version cargada.';
COMMENT ON COLUMN hist.interpretacion_fuente.aviso IS
'Aviso de licencia que acompana a la atribucion cuando hay condiciones (no comercial, compartir igual, copyleft).';
COMMENT ON COLUMN hist.interpretacion_fuente.codigo_url IS
'Donde esta el codigo de transformacion: lo exige el copyleft de la GPL en lo que se distribuya.';
COMMENT ON COLUMN hist.interpretacion_fuente.version_ref IS
'Lo que fija la version cargada: tag, commit, sha256 y url.';

INSERT INTO hist.interpretacion_fuente
 (interpretation_id, raw_source_id, licencia_spdx, licencia_url, origen_url, codigo_url,
  aislada, modo_temporal, atribucion, aviso, version, version_ref)
SELECT i.id, v.src, v.spdx, v.lic, v.origen, v.codigo, true, v.modo, v.atr, v.aviso, v.ver, v.ref::jsonb
  FROM (VALUES
   ('cliopatria', 'cliopatria', 'CC-BY-4.0', 'https://creativecommons.org/licenses/by/4.0/',
    'https://doi.org/10.5281/zenodo.23128623', NULL, 'intervalo',
    'Cliopatria, Seshat Global History Databank, v0.2.1, CC BY 4.0 — modificado: simplificado y fechas convertidas',
    '', 'v0.2.1', '{"tag":"v0.2.1","commit":"5f433377139a6eeaeacbdc894b70f8805b72c8b5"}'),
   ('historical_basemaps', 'historical_basemaps', 'GPL-3.0-only', 'https://www.gnu.org/licenses/gpl-3.0.html',
    'https://github.com/aourednik/historical-basemaps/tree/4b5039e50d8d2464b065bd76ad6086cd4597108d',
    'https://github.com/jjenci/datamaps-ingest/blob/main/ingest/datamaps_ingest/sources/historical_basemaps.py', 'instantanea',
    'Historical Basemaps, A. Ourednik et al., GPL-3.0',
    'GPL-3.0: lo derivado debe ir bajo la misma licencia, con enlace al origen y al código. El autor pide no usarlo comercialmente.',
    '4b5039e', '{"commit":"4b5039e50d8d2464b065bd76ad6086cd4597108d"}'),
   ('cshapes_2_0', 'cshapes_2_0', 'CC-BY-NC-SA-4.0', 'https://creativecommons.org/licenses/by-nc-sa/4.0/',
    'https://doi.org/10.1177/00220027211013563', NULL, 'intervalo',
    'CShapes 2.0 (Schvitz et al. 2022, Journal of Conflict Resolution), CC BY-NC-SA 4.0, uso no comercial',
    'CC BY-NC-SA 4.0: solo uso no comercial, y lo derivado hereda la misma licencia.',
    '2.0', '{"sha256":"384b1ea90b9419f30a858d7ec237c85a22c60d1b35b5f85f215a1204f9989d42"}'),
   ('chronoatlas', 'chronoatlas', 'CC0-1.0', 'https://creativecommons.org/publicdomain/zero/1.0/',
    'https://github.com/chronoatlas-org/chronoatlas/tree/4df9d52a523d0140815959902db25170844ed01f', NULL, 'intervalo',
    'ChronoAtlas, datos propios CC0 1.0', '', '4df9d52', '{"commit":"4df9d52a523d0140815959902db25170844ed01f"}')
  ) AS v(key, src, spdx, lic, origen, codigo, modo, atr, aviso, ver, ref)
  JOIN hist.interpretation i ON i.key = v.key;

CREATE VIEW hist.v_interpretacion_licencia AS
SELECT i.id AS interpretation_id, i.key AS interpretacion, i.label, i.is_default,
       f.raw_source_id, f.licencia_spdx, f.licencia_url, f.origen_url, f.codigo_url,
       f.aislada, f.modo_temporal, f.atribucion, f.aviso, f.version, f.version_ref, f.cargado_en,
       s.comercial, s.copyleft, s.derivable, s.redistribuible,
       (s.comercial IS NOT TRUE) AS no_comercial,
       (f.licencia_spdx ~ '-SA-') AS share_alike
  FROM hist.interpretation i
  JOIN hist.interpretacion_fuente f ON f.interpretation_id = i.id
  JOIN raw.raw_sources s ON s.source_id = f.raw_source_id;
COMMENT ON VIEW hist.v_interpretacion_licencia IS
'Una fila por interpretacion con fuente propia: su licencia, sus permisos y lo que hay que ensenar. `no_comercial` es lo que apaga la capa con DATAMAPS_PERMITIR_NO_COMERCIAL. La interpretacion por defecto no tiene fila: sus creditos son los de siempre.';

-- ── 5. Guardas de aislamiento ─────────────────────────────────────────────────
--
-- Por lindes, no por licencia: un derivado solo admite lindes de la interpretacion por
-- defecto, sea cual sea la licencia de la otra. Es mas simple y cubre tambien a Cliopatria
-- (CC BY), que tampoco alimenta el reparto (decision de diseno: el mapa no pinta dos veces).

CREATE FUNCTION hist.linde_es_de_defecto(p_shape uuid) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1
          FROM hist.territory_shape s
          JOIN hist.interpretation_assertion ia ON ia.assertion_id = s.assertion_id
          JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
         WHERE s.id = p_shape)
$$;
COMMENT ON FUNCTION hist.linde_es_de_defecto(uuid) IS
'La linde pertenece a la interpretacion por defecto. Lo que comprueban las guardas de los derivados.';

CREATE FUNCTION hist.exige_linde_defecto() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_a uuid;
    v_b uuid;
BEGIN
    IF TG_TABLE_NAME = 'reparto_solape' THEN
        v_a := NEW.shape_a;
        v_b := NEW.shape_b;
    ELSIF TG_TABLE_NAME = 'entidad_frontera' THEN
        v_a := NEW.origen_id::uuid;
    ELSE
        v_a := NEW.shape_id;
    END IF;
    IF v_a IS NOT NULL AND NOT hist.linde_es_de_defecto(v_a) THEN
        RAISE EXCEPTION '%.% solo admite lindes de la interpretacion por defecto: % no lo es',
            TG_TABLE_SCHEMA, TG_TABLE_NAME, v_a USING ERRCODE = 'check_violation';
    END IF;
    IF v_b IS NOT NULL AND NOT hist.linde_es_de_defecto(v_b) THEN
        RAISE EXCEPTION '%.% solo admite lindes de la interpretacion por defecto: % no lo es',
            TG_TABLE_SCHEMA, TG_TABLE_NAME, v_b USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION hist.exige_linde_defecto() IS
'Aislamiento por licencia (160): impide que un derivado (espejo geo.*, tierra, reparto, lindes editoriales) lea una linde de una interpretacion con fuente propia.';

CREATE TRIGGER tg_shape_tierra_defecto BEFORE INSERT OR UPDATE OF shape_id ON hist.shape_tierra
    FOR EACH ROW EXECUTE FUNCTION hist.exige_linde_defecto();
CREATE TRIGGER tg_reparto_area_defecto BEFORE INSERT OR UPDATE OF shape_id ON hist.reparto_area
    FOR EACH ROW EXECUTE FUNCTION hist.exige_linde_defecto();
CREATE TRIGGER tg_reparto_area_pieza_defecto BEFORE INSERT OR UPDATE OF shape_id ON hist.reparto_area_pieza
    FOR EACH ROW EXECUTE FUNCTION hist.exige_linde_defecto();
CREATE TRIGGER tg_reparto_solape_defecto BEFORE INSERT OR UPDATE OF shape_a, shape_b ON hist.reparto_solape
    FOR EACH ROW EXECUTE FUNCTION hist.exige_linde_defecto();
CREATE TRIGGER tg_linde_editorial_defecto BEFORE INSERT OR UPDATE OF shape_id ON hist.linde_editorial
    FOR EACH ROW EXECUTE FUNCTION hist.exige_linde_defecto();
CREATE TRIGGER tg_entidad_frontera_defecto BEFORE INSERT OR UPDATE OF origen_modelo, origen_id ON geo.entidad_frontera
    FOR EACH ROW WHEN (NEW.origen_modelo = 'hist.territory_shape')
    EXECUTE FUNCTION hist.exige_linde_defecto();

-- Las guardas de arriba miran el shape_id del derivado, no lo que le pase despues a la linde:
-- sacarla de la interpretacion por defecto cambiandole la afirmacion dejaria sus derivados
-- apuntando a una linde ajena sin que ninguna saltase. Con la WHEN, reescribir la misma
-- afirmacion no paga nada, y moverla dentro de la de defecto sale en la primera consulta.
CREATE FUNCTION hist.linde_con_derivados_no_se_va() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM hist.interpretation_assertion ia
                 JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
                WHERE ia.assertion_id = NEW.assertion_id) THEN
        RETURN NEW;
    END IF;
    IF EXISTS (SELECT 1 FROM hist.shape_tierra x WHERE x.shape_id = NEW.id)
       OR EXISTS (SELECT 1 FROM hist.reparto_area x WHERE x.shape_id = NEW.id)
       OR EXISTS (SELECT 1 FROM hist.reparto_area_pieza x WHERE x.shape_id = NEW.id)
       OR EXISTS (SELECT 1 FROM hist.reparto_solape x WHERE NEW.id IN (x.shape_a, x.shape_b))
       OR EXISTS (SELECT 1 FROM hist.linde_editorial x WHERE x.shape_id = NEW.id)
       OR EXISTS (SELECT 1 FROM geo.entidad_frontera x
                   WHERE x.origen_modelo = 'hist.territory_shape' AND x.origen_id = NEW.id::text) THEN
        RAISE EXCEPTION 'la linde % tiene derivados: no puede salir de la interpretacion por defecto', NEW.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER tg_linde_con_derivados BEFORE UPDATE OF assertion_id ON hist.territory_shape
    FOR EACH ROW WHEN (OLD.assertion_id IS DISTINCT FROM NEW.assertion_id)
    EXECUTE FUNCTION hist.linde_con_derivados_no_se_va();

-- Una afirmacion de una interpretacion no por defecto no se comparte con ninguna otra.
CREATE FUNCTION hist.afirmacion_sin_compartir() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM hist.interpretation_assertion x
          JOIN hist.interpretation i ON i.id = x.interpretation_id
          JOIN hist.interpretation j ON j.id = NEW.interpretation_id
         WHERE x.assertion_id = NEW.assertion_id
           AND x.interpretation_id <> NEW.interpretation_id
           AND NOT (i.is_default AND j.is_default)) THEN
        RAISE EXCEPTION 'la afirmacion % ya esta en otra interpretacion: una afirmacion de una interpretacion no por defecto no se comparte',
            NEW.assertion_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER tg_afirmacion_sin_compartir BEFORE INSERT OR UPDATE ON hist.interpretation_assertion
    FOR EACH ROW EXECUTE FUNCTION hist.afirmacion_sin_compartir();

-- La interpretacion por defecto no puede ser una aislada, y solo se libera del aislamiento
-- lo que la licencia permite mezclar.
CREATE FUNCTION hist.politica_coherente() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_defecto boolean;
BEGIN
    SELECT is_default INTO v_defecto FROM hist.interpretation WHERE id = NEW.interpretation_id;
    IF v_defecto AND NEW.aislada THEN
        RAISE EXCEPTION 'la interpretacion por defecto no puede estar aislada' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT NEW.aislada AND NOT EXISTS (
        SELECT 1 FROM raw.raw_sources s
         WHERE s.source_id = NEW.raw_source_id AND s.comercial IS TRUE AND s.copyleft IS FALSE) THEN
        RAISE EXCEPTION 'la fuente % es copyleft o no comercial: su interpretacion tiene que estar aislada',
            NEW.raw_source_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER tg_politica_coherente BEFORE INSERT OR UPDATE ON hist.interpretacion_fuente
    FOR EACH ROW EXECUTE FUNCTION hist.politica_coherente();

-- La misma regla vista desde el catalogo: endurecer los permisos de una fuente cuya
-- interpretacion ya se libero la dejaria suelta con una licencia que no se puede mezclar.
-- Primero se vuelve a aislar la interpretacion; despues se cambia el permiso.
CREATE FUNCTION hist.permisos_de_fuente_liberada() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.comercial IS NOT TRUE OR NEW.copyleft IS NOT FALSE) AND EXISTS (
        SELECT 1 FROM hist.interpretacion_fuente f
         WHERE f.raw_source_id = NEW.source_id AND NOT f.aislada) THEN
        RAISE EXCEPTION 'la interpretacion de la fuente % no esta aislada: no puede ser copyleft ni no comercial',
            NEW.source_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER tg_raw_sources_permisos BEFORE UPDATE OF comercial, copyleft ON raw.raw_sources
    FOR EACH ROW WHEN (OLD.comercial IS DISTINCT FROM NEW.comercial OR OLD.copyleft IS DISTINCT FROM NEW.copyleft)
    EXECUTE FUNCTION hist.permisos_de_fuente_liberada();

CREATE FUNCTION hist.defecto_no_aislada() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.is_default AND EXISTS (
        SELECT 1 FROM hist.interpretacion_fuente f
         WHERE f.interpretation_id = NEW.id AND f.aislada) THEN
        RAISE EXCEPTION 'la interpretacion % esta aislada: no puede ser la de defecto', NEW.key
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER tg_defecto_no_aislada BEFORE INSERT OR UPDATE OF is_default ON hist.interpretation
    FOR EACH ROW EXECUTE FUNCTION hist.defecto_no_aislada();

-- Las dos puertas traseras de lo anterior: sacar una linde de la interpretacion por defecto
-- borrando su enlace, y quitar la politica de una fuente para poder hacerla la de defecto.
CREATE FUNCTION hist.enlace_y_politica_protegidos() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME = 'interpretation_assertion' THEN
        IF EXISTS (SELECT 1 FROM hist.interpretation i
                    WHERE i.id = OLD.interpretation_id AND i.is_default)
           AND EXISTS (SELECT 1 FROM hist.territory_shape s WHERE s.assertion_id = OLD.assertion_id) THEN
            RAISE EXCEPTION 'la afirmacion % sostiene lindes de la interpretacion por defecto: su enlace no se borra',
                OLD.assertion_id USING ERRCODE = 'check_violation';
        END IF;
    ELSIF EXISTS (SELECT 1 FROM hist.territory_shape s
                    JOIN hist.interpretation_assertion ia ON ia.assertion_id = s.assertion_id
                   WHERE ia.interpretation_id = OLD.interpretation_id) THEN
        RAISE EXCEPTION 'la interpretacion tiene lindes cargadas: su politica de licencia no se borra'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
END
$$;
CREATE TRIGGER tg_enlace_protegido BEFORE DELETE ON hist.interpretation_assertion
    FOR EACH ROW EXECUTE FUNCTION hist.enlace_y_politica_protegidos();
CREATE TRIGGER tg_politica_protegida BEFORE DELETE ON hist.interpretacion_fuente
    FOR EACH ROW EXECUTE FUNCTION hist.enlace_y_politica_protegidos();

-- ── 6. Lecturas ───────────────────────────────────────────────────────────────

CREATE VIEW hist.v_polity AS
SELECT p.entity_id, p.polity_kind, p.start_earliest, p.start_latest, p.end_earliest, p.end_latest,
       p."precision", p.certain, p.possible, p.note, p.assertion_id
  FROM hist.polity p
 WHERE EXISTS (SELECT 1
                 FROM hist.interpretation_assertion ia
                 JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
                WHERE ia.assertion_id = p.assertion_id);
COMMENT ON VIEW hist.v_polity IS
'Polities de la interpretacion por defecto. Lo que hay que leer para recorrer «todas las entidades» (160): hist.polity tiene tambien las unidades de cada fuente.';

CREATE VIEW hist.v_shape_base AS
SELECT sh.id, sh.territory_id, sh.geom_core, sh.geom_simple, sh.certainty,
       sh.boundary_kind, sh.start_earliest, sh.start_latest, sh.end_earliest, sh.end_latest,
       sh."precision", sh.certain, sh.possible, sh.src_ref, sh.assertion_id
  FROM hist.territory_shape sh
 WHERE EXISTS (SELECT 1
                 FROM hist.interpretation_assertion ia
                 JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
                WHERE ia.assertion_id = sh.assertion_id);
COMMENT ON VIEW hist.v_shape_base IS
'Lindes de la interpretacion por defecto SIN la precedencia editorial (160): lo que cuentan el espejo geo.* y la cobertura. Lo que se pinta es hist.v_shape.';

-- La misma semantica de precedencia que hist.v_shape (154), dentro de cada interpretacion.
CREATE VIEW hist.v_shape_interp AS
SELECT i.key AS interpretacion, i.id AS interpretation_id,
       sh.id, sh.territory_id, sh.geom_core, sh.geom_simple, sh.certainty,
       sh.boundary_kind, sh.start_earliest, sh.start_latest, sh.end_earliest,
       sh.end_latest, sh."precision", sh.certain, sh.possible, sh.src_ref,
       sh.assertion_id,
       a.evidence_kind, a.confidence, a.locator,
       COALESCE(s.title, 'Editorial') AS fuente, COALESCE(s.license, 'editorial') AS licencia
FROM hist.territory_shape sh
JOIN hist.assertion a ON a.id = sh.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id
LEFT JOIN hist.source s ON s.entity_id = a.source_id
WHERE sh.src_ref LIKE 'editorial:%'
UNION ALL
SELECT i.key, i.id,
       sh.id, sh.territory_id, sh.geom_core, sh.geom_simple, sh.certainty,
       sh.boundary_kind, sh.start_earliest, sh.start_latest, sh.end_earliest,
       sh.end_latest, sh."precision", sh.certain, sh.possible, sh.src_ref,
       sh.assertion_id,
       a.evidence_kind, a.confidence, a.locator,
       s.title, s.license
FROM hist.territory_shape sh
JOIN hist.assertion a ON a.id = sh.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id
LEFT JOIN hist.source s ON s.entity_id = a.source_id
WHERE COALESCE(sh.src_ref, '') NOT LIKE 'editorial:%'
  AND NOT EXISTS (
        SELECT 1
          FROM hist.territory_shape e
          JOIN hist.interpretation_assertion ia2 ON ia2.assertion_id = e.assertion_id
         WHERE ia2.interpretation_id = i.id
           AND e.territory_id = sh.territory_id
           AND e.src_ref LIKE 'editorial:%'
           AND e.possible && sh.possible);
COMMENT ON VIEW hist.v_shape_interp IS
'hist.v_shape de cualquier interpretacion, con su clave en `interpretacion`: filtrada por la de defecto da las mismas filas. Hay que filtrar SIEMPRE por una: leer varias a la vez es mezclar licencias.';

CREATE VIEW hist.v_tie_interp AS
SELECT i.key AS interpretacion, t.id, t.subject_id, t.territory_id, t.tie_type, t.via_polity_id,
       t.exclusive, t.start_earliest, t.start_latest, t.end_earliest, t.end_latest, t."precision",
       t.certain, t.possible, t.note, t.assertion_id
  FROM hist.tie t
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = t.assertion_id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id;

CREATE VIEW hist.v_name_interp AS
SELECT i.key AS interpretacion, n.id, n.entity_id, n.name, n.lang, n.script, n.name_kind, n.is_primary,
       n.start_earliest, n.start_latest, n.end_earliest, n.end_latest, n."precision", n.possible,
       n.assertion_id
  FROM hist.entity_name n
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = n.assertion_id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id;

CREATE VIEW hist.v_entity_code_interp AS
SELECT i.key AS interpretacion, c.id, c.entity_id, c.scheme, c.code, c.is_primary,
       c.start_earliest, c.start_latest, c.end_earliest, c.end_latest, c."precision", c.possible,
       c.note, c.assertion_id
  FROM hist.entity_code c
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = c.assertion_id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id;

CREATE VIEW hist.v_event_interp AS
SELECT i.key AS interpretacion, e.entity_id, e.event_kind, e.start_earliest, e.start_latest,
       e.end_earliest, e.end_latest, e."precision", e.certain, e.possible, e.place_id, e.note,
       e.assertion_id
  FROM hist.event e
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = e.assertion_id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id;

CREATE VIEW hist.v_polity_interp AS
SELECT i.key AS interpretacion, p.entity_id, p.polity_kind, p.start_earliest, p.start_latest,
       p.end_earliest, p.end_latest, p."precision", p.certain, p.possible, p.note, p.assertion_id
  FROM hist.polity p
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = p.assertion_id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id;

-- ── 7. Informe, identidad y revision humana ───────────────────────────────────

-- Dos cargas solapadas de la misma fuente la duplicarian para siempre, y las recargas dirian
-- «sin cambios». `hist_fuentes.carga` toma un cerrojo por fuente; estos indices son lo que
-- queda si alguien escribe sin pasar por ahi. El de la unidad solo mira los esquemas nuevos: el
-- `wikidata` y el `ohm_relation` de OHM si pueden repetirse antes de una fusion, y esa decision
-- es de `hist-ohm-sync`. Cada fuente tiene una sola afirmacion de unidades, asi que un codigo
-- primario repetido en estos esquemas es siempre un duplicado.
CREATE UNIQUE INDEX ux_source_raw_source ON hist.source (raw_source_id) WHERE raw_source_id IS NOT NULL;
CREATE UNIQUE INDEX ux_entity_code_primario_fuente ON hist.entity_code (scheme, code)
    WHERE is_primary AND scheme IN ('cliopatria', 'hbm_name', 'cshapes_gw', 'chronoatlas');

CREATE TABLE hist.fuente_informe (
    raw_source_id  text NOT NULL REFERENCES raw.raw_sources(source_id),
    locator        text NOT NULL CHECK (btrim(locator) <> ''),
    version        text NOT NULL,
    estado         text NOT NULL CHECK (estado IN ('cargada', 'rechazada', 'omitida')),
    motivo         text NOT NULL DEFAULT '',
    nombre         text,
    polity_id      uuid,
    start_earliest date,
    end_latest     date,
    extension      geometry(Polygon, 4326),
    detalle        jsonb NOT NULL DEFAULT '{}'::jsonb,
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (raw_source_id, locator),
    CONSTRAINT fuente_informe_motivo CHECK (estado = 'cargada' OR btrim(motivo) <> '')
);
CREATE INDEX ix_fuente_informe_estado ON hist.fuente_informe (raw_source_id, estado, motivo);
COMMENT ON TABLE hist.fuente_informe IS
'Que paso con cada fila de cada fuente en la ultima carga (160): el analogo de hist.ohm_relacion_informe. rechazada = deberia haber entrado y no pudo (geometria inservible); omitida = fuera de alcance a proposito (filas RELATION, agrupaciones, fuera del rango de date).';

CREATE TABLE hist.equivalencia (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    interpretation_id uuid NOT NULL REFERENCES hist.interpretation(id) ON DELETE CASCADE,
    polity_id         uuid NOT NULL REFERENCES hist.polity(entity_id) ON DELETE CASCADE,
    -- A public.entities y no a hist.polity: una fusion de hist-ohm-sync borra la polity
    -- absorbida. fusiona() reapunta esta columna y `superseded_by` resuelve lo que quede.
    destino_id        uuid NOT NULL REFERENCES public.entities(id),
    relacion          text NOT NULL
                      CHECK (relacion IN ('misma', 'parte_de', 'contiene', 'dependencia_de', 'solapa')),
    metodo            text NOT NULL
                      CHECK (metodo IN ('qid_verificado', 'cruce_chronoatlas', 'nombre_vigencia_iou',
                                        'revision_humana')),
    evidencia         text NOT NULL CHECK (btrim(evidencia) <> ''),
    -- La evidencia hereda su licencia: un cruce de CShapes es CC BY-NC-SA.
    licencia_evidencia text NOT NULL DEFAULT 'CC0-1.0',
    iou               numeric CHECK (iou IS NULL OR iou BETWEEN 0 AND 1),
    start_earliest    date,
    end_latest        date,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    confidence        text NOT NULL DEFAULT 'probable',
    assertion_id      uuid NOT NULL REFERENCES hist.assertion(id),
    actualizado_en    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT equivalencia_unica UNIQUE NULLS NOT DISTINCT
        (polity_id, destino_id, relacion, start_earliest, end_latest)
);
CREATE INDEX ix_equivalencia_destino ON hist.equivalencia (destino_id, relacion);
CREATE INDEX ix_equivalencia_polity ON hist.equivalencia (polity_id, relacion);
COMMENT ON TABLE hist.equivalencia IS
'Identidad entre una unidad de una fuente y una polity de la interpretacion por defecto, con su evidencia (160). Es un hecho aparte: la unidad y la polity siguen siendo filas distintas, y nada de la fuente se escribe sobre la polity. Lo que no llega a evidencia suficiente va a staging.hist_identidad_propuesta. Es lo que usa la ficha para ensenar que dice cada fuente.';
COMMENT ON COLUMN hist.equivalencia.start_earliest IS
'Con end_latest, el tramo en que vale: lo automatico guarda unidad, destino y evidencia intersecados (sin esto, hist.shape_de atribuiria toda la vida de la unidad a un destino que solo coincidio un momento); lo de revision_humana, lo que diga el catalogo.';

CREATE FUNCTION hist.equivalencia_valida() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM hist.interpretation i WHERE i.id = NEW.interpretation_id AND i.is_default) THEN
        RAISE EXCEPTION 'hist.equivalencia enlaza desde una interpretacion que no es la de defecto'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM hist.polity p
                     JOIN hist.interpretation_assertion ia ON ia.assertion_id = p.assertion_id
                    WHERE p.entity_id = NEW.polity_id AND ia.interpretation_id = NEW.interpretation_id) THEN
        RAISE EXCEPTION 'la unidad % no es de su interpretacion', NEW.polity_id USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM hist.v_polity p WHERE p.entity_id = NEW.destino_id) THEN
        RAISE EXCEPTION 'el destino % no es una polity de la interpretacion por defecto', NEW.destino_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER tg_equivalencia_valida BEFORE INSERT OR UPDATE ON hist.equivalencia
    FOR EACH ROW EXECUTE FUNCTION hist.equivalencia_valida();

-- Lo que una persona tiene que mirar. Nunca se aplica solo.
CREATE TABLE staging.hist_identidad_propuesta (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    raw_source_id   text NOT NULL REFERENCES raw.raw_sources(source_id),
    unidad_ref      text NOT NULL CHECK (btrim(unidad_ref) <> ''),
    polity_id       uuid,
    tipo            text NOT NULL
                    CHECK (tipo IN ('fusion', 'conflicto', 'qid_sospechoso', 'casamiento_dudoso',
                                    'cruce_contradictorio')),
    -- [{"polity_id": uuid o null, "ref": "wikidata:Q..." / "ohm_relation:N" o lo que dijo la fuente}]
    candidatos      jsonb NOT NULL DEFAULT '[]'::jsonb,
    -- Las referencias de `candidatos`, ordenadas: lo que identifica de que duda se trata.
    candidatos_clave text NOT NULL DEFAULT '',
    motivo          text NOT NULL CHECK (btrim(motivo) <> ''),
    evidencia       jsonb NOT NULL DEFAULT '{}'::jsonb,
    licencia_evidencia text NOT NULL DEFAULT 'CC0-1.0',
    estado          text NOT NULL DEFAULT 'pendiente'
                    CHECK (estado IN ('pendiente', 'aceptada', 'rechazada')),
    revisado_por    text,
    revisado_en     timestamptz,
    creado_en       timestamptz NOT NULL DEFAULT now(),
    actualizado_en  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT hist_identidad_propuesta_unica UNIQUE (raw_source_id, unidad_ref, tipo, candidatos_clave)
);
-- Una sola duda viva por unidad y tipo. Las revisadas se quedan aparte: una decision sobre unos
-- candidatos no vale para otros, y si aparecen otros se abre una pendiente sin pisarla.
CREATE UNIQUE INDEX ux_hist_identidad_propuesta_pendiente
    ON staging.hist_identidad_propuesta (raw_source_id, unidad_ref, tipo) WHERE estado = 'pendiente';
CREATE INDEX ix_hist_identidad_propuesta_estado ON staging.hist_identidad_propuesta (estado, tipo);
COMMENT ON TABLE staging.hist_identidad_propuesta IS
'Dudas de identidad para revision humana (160): dos polities de OHM que una fuente sugiere fundir, una unidad que casaria con varias, QID sospechosos. Una recarga no pisa lo revisado: solo actualiza polity_id y, con las mismas referencias, los uuid de candidatos. Nada de esto cambia el mapa hasta que alguien lo acepte, y una decision se hace firme en catalogs/hist_identidad_revisada.csv.';
COMMENT ON COLUMN staging.hist_identidad_propuesta.candidatos IS
'El uuid de cada candidato se pierde en una fusion o una reingesta; `ref` (wikidata:Q..., ohm_relation:N) sobrevive, y la carga siguiente vuelve a resolver el uuid a partir de ella.';

-- Cruces publicados por terceros, tal como vienen y con su licencia.
CREATE TABLE staging.hist_cruce (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    raw_source_id text NOT NULL REFERENCES raw.raw_sources(source_id),
    version       text NOT NULL,
    fichero       text NOT NULL,
    dataset       text NOT NULL,
    ref_origen    text NOT NULL,
    ref_destino   text NOT NULL,
    tipo          text NOT NULL,
    por_que       text NOT NULL DEFAULT '',
    desde         text NOT NULL DEFAULT '',
    hasta         text NOT NULL DEFAULT '',
    revisado      boolean NOT NULL DEFAULT false,
    licencia      text NOT NULL CHECK (btrim(licencia) <> ''),
    creado_en     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT hist_cruce_unico UNIQUE (raw_source_id, fichero, ref_origen, ref_destino, tipo, desde, hasta)
);
CREATE INDEX ix_hist_cruce_dataset ON staging.hist_cruce (dataset, ref_origen);
COMMENT ON TABLE staging.hist_cruce IS
'Cruces de identidad de terceros (ChronoAtlas), como evidencia (160). Cada fila hereda la licencia de su carpeta de origen: CC BY 4.0 los de Cliopatria, CC BY-NC-SA 4.0 los de CShapes. No se mezclan: se leen por `dataset`.';

-- La lectura parametrizada que usa el mapa. Fecha efectiva: en una fuente de instantaneas,
-- la instantanea mas cercana anterior o igual.
CREATE FUNCTION hist.instantanea_en(p_interp text, p_fecha date) RETURNS date
LANGUAGE sql STABLE AS $$
    SELECT CASE
             WHEN (SELECT f.modo_temporal
                     FROM hist.interpretacion_fuente f
                     JOIN hist.interpretation i ON i.id = f.interpretation_id
                    WHERE i.key = p_interp) = 'instantanea'
             THEN (SELECT max(sh.start_earliest)
                     FROM hist.territory_shape sh
                     JOIN hist.interpretation_assertion ia ON ia.assertion_id = sh.assertion_id
                     JOIN hist.interpretation i ON i.id = ia.interpretation_id
                    WHERE i.key = p_interp AND sh.start_earliest <= p_fecha)
             ELSE p_fecha
           END
$$;
COMMENT ON FUNCTION hist.instantanea_en(text, date) IS
'La fecha que se pinta al pedir p_fecha: ella misma, o en una fuente de instantaneas el inicio de la mas cercana anterior o igual (NULL si no hay ninguna).';

CREATE FUNCTION hist.shape_de(p_interp text, p_fecha date)
RETURNS TABLE (
    interpretacion    text,
    fecha_efectiva    date,
    shape_id          uuid,
    territory_id      uuid,
    polity_id         uuid,
    nombre            text,
    polity_kind       text,
    codigo            text,
    src_ref           text,
    locator           text,
    "precision"       text,
    certainty         text,
    boundary_kind     text,
    confidence        text,
    start_earliest    date,
    end_latest        date,
    destino_entidad_id bigint,
    geom_core         geometry,
    geom_simple       geometry
)
LANGUAGE sql STABLE AS $$
    -- Las reglas de hist.lindes_en: una linde por territorio, la cierta y mas ajustada, y su
    -- soberano en esa fecha; todo DENTRO de una sola interpretacion.
    -- MATERIALIZED: sin el, la CTE se integra en la consulta y instantanea_en (que recorre
    -- las lindes de la interpretacion) se evalua por fila: minutos por mapa con instantaneas.
    WITH f AS MATERIALIZED (SELECT hist.instantanea_en(p_interp, p_fecha) AS d),
    elegidas AS (
        SELECT DISTINCT ON (sh.territory_id) sh.*, f.d
          FROM hist.v_shape_interp sh, f
         WHERE sh.interpretacion = p_interp
           AND sh.possible @> f.d
           AND sh."precision" <> 'unknown'
         ORDER BY sh.territory_id,
                  (sh.certain @> f.d) DESC,
                  COALESCE(upper(sh.possible) - lower(sh.possible), 2147483647),
                  sh.id
    )
    SELECT p_interp, e.d, e.id, e.territory_id, ent.subject_id,
           COALESCE(ent.nombre, ent.codigo, 'hist_polity:' || ent.subject_id,
                    'hist_territory:' || e.territory_id),
           ent.polity_kind,
           COALESCE(ent.codigo, 'hist_polity:' || ent.subject_id,
                    'hist_territory:' || e.territory_id),
           e.src_ref, e.locator, e."precision", e.certainty, e.boundary_kind, e.confidence,
           e.start_earliest, e.end_latest, dest.entidad_id, e.geom_core, e.geom_simple
      FROM elegidas e
      LEFT JOIN LATERAL (
          SELECT t.subject_id, p.polity_kind,
                 (SELECT n.name FROM hist.v_name_interp n
                   WHERE n.interpretacion = p_interp AND n.entity_id = t.subject_id
                   ORDER BY (n.lang = 'es') DESC, (n.lang = 'en') DESC, n.is_primary DESC, n.name
                   LIMIT 1) AS nombre,
                 (SELECT c.scheme || ':' || c.code FROM hist.v_entity_code_interp c
                   WHERE c.interpretacion = p_interp AND c.entity_id = t.subject_id
                     AND c.scheme NOT IN ('seshat', 'wikidata_fuente')
                   ORDER BY c.is_primary DESC, c.scheme, c.code
                   LIMIT 1) AS codigo
            FROM hist.v_tie_interp t
            LEFT JOIN hist.polity p ON p.entity_id = t.subject_id
           WHERE t.interpretacion = p_interp
             AND t.territory_id = e.territory_id AND t.tie_type = 'sovereign_of'
           ORDER BY (t.possible @> e.d) DESC,
                    (t.possible && e.possible) DESC,
                    (t.certain @> e.d) DESC NULLS LAST,
                    t.exclusive DESC,
                    upper_inf(t.possible) DESC,
                    upper(t.possible) DESC NULLS FIRST,
                    t.subject_id
           LIMIT 1
      ) ent ON true
      -- La entidad del modelo unico a la que equivale, si se ha podido casar en esa fecha.
      LEFT JOIN LATERAL (
          SELECT k.entidad_id
            FROM hist.equivalencia q
            JOIN geo.entidad_codigo k ON k.esquema = 'hist_polity' AND k.codigo = q.destino_id::text
           WHERE q.polity_id = ent.subject_id AND q.relacion = 'misma'
             AND (q.possible IS NULL OR q.possible @> e.d)
           ORDER BY k.entidad_id
           LIMIT 1
      ) dest ON true
$$;
COMMENT ON FUNCTION hist.shape_de(text, date) IS
'Lo que el mapa pinta de UNA interpretacion en una fecha: una linde por territorio, con la misma precedencia que hist.v_shape y las reglas de hist.lindes_en. Con una fuente de instantaneas, fecha_efectiva es la instantanea elegida. Nunca devuelve dos interpretaciones: es la garantia de no mezclar licencias. Hay que mirar antes hist.v_interpretacion_licencia.no_comercial.';

-- ── 8. Lo existente lee solo la interpretacion por defecto ────────────────────

CREATE OR REPLACE FUNCTION hist.lindes_en(p_fecha date)
RETURNS TABLE (
    shape_id     uuid,
    territory_id uuid,
    polity_id    uuid,
    entidad_id   bigint,
    alpha3       text,
    codigo       text,
    nombre       text,
    polity_kind  text
)
LANGUAGE sql STABLE AS $$
    -- Copia fiel de `getGeomPaisesHist` (web/lib/queries.ts): si una regla cambia alli,
    -- cambia aqui, o el reparto no cuadrara con lo que se pinta.
    --   1. Una linde por territorio: la vigente ese dia, con precision conocida,
    --      prefiriendo la que lo es con CERTEZA y, entre varias, la de vigencia mas corta; si
    --      empatan, la de menor id (160: sin esto decidia el orden fisico de las filas, y la
    --      web tiene que desempatar igual).
    --   2. Su soberano ese dia (`sovereign_of` sin exigir exclusividad: OHM no la afirma).
    --   3. La entidad del modelo unico de ese soberano (una fila `hist_polity` por polity).
    --   4. El codigo con el que la web la identifica: ISO-3 si lo tiene, si no
    --      `entidad:id:N`, si no `hist_polity:` / `hist_territory:`.
    WITH elegidas AS (
        SELECT DISTINCT ON (sh.territory_id)
               sh.id, sh.territory_id, sh.possible AS sh_possible
          FROM hist.v_shape sh
         WHERE sh.possible @> p_fecha
           AND sh."precision" <> 'unknown'
         ORDER BY sh.territory_id,
                  (sh.certain @> p_fecha) DESC,
                  COALESCE(upper(sh.possible) - lower(sh.possible), 2147483647),
                  sh.id
    )
    SELECT e.id            AS shape_id,
           e.territory_id,
           ent.subject_id  AS polity_id,
           ent.entidad_id,
           cod.code        AS alpha3,
           COALESCE(cod.code, 'entidad:id:' || ent.entidad_id,
                    'hist_polity:' || ent.subject_id,
                    'hist_territory:' || e.territory_id) AS codigo,
           COALESCE(ent.nombre, cod.code, 'entidad:id:' || ent.entidad_id,
                    'hist_polity:' || ent.subject_id,
                    'hist_territory:' || e.territory_id) AS nombre,
           ent.polity_kind
      FROM elegidas e
      LEFT JOIN LATERAL (
          SELECT t.subject_id, p.polity_kind,
                 (SELECT n.name FROM hist.v_name n
                   WHERE n.entity_id = t.subject_id
                   ORDER BY (n.lang = 'es') DESC, (n.lang = 'en') DESC,
                            n.is_primary DESC, n.name
                   LIMIT 1) AS nombre,
                 (SELECT k.entidad_id FROM geo.entidad_codigo k
                   WHERE k.esquema = 'hist_polity' AND k.codigo = t.subject_id::text
                   ORDER BY k.entidad_id
                   LIMIT 1) AS entidad_id
            FROM hist.v_tie t
            LEFT JOIN hist.v_polity p ON p.entity_id = t.subject_id
           WHERE t.territory_id = e.territory_id AND t.tie_type = 'sovereign_of'
           ORDER BY (t.possible @> p_fecha) DESC,
                    (t.possible && e.sh_possible) DESC,
                    (t.certain @> p_fecha) DESC NULLS LAST,
                    t.exclusive DESC,
                    upper_inf(t.possible) DESC,
                    upper(t.possible) DESC NULLS FIRST,
                    t.subject_id
           LIMIT 1
      ) ent ON true
      LEFT JOIN LATERAL (
          SELECT c.code FROM hist.v_entity_code c
           WHERE c.entity_id = ent.subject_id AND c.scheme = 'iso_3166_1_alpha3'
           ORDER BY c.is_primary DESC, c.code
           LIMIT 1
      ) cod ON true
$$;

CREATE OR REPLACE FUNCTION hist.huecos_ohm()
RETURNS TABLE (
    tipo         text,
    accion       text,
    polity_id    uuid,
    territory_id uuid,
    nombre       text,
    ref          text,
    relation_id  bigint,
    motivo       text,
    fixme        text,
    vigencia     daterange,
    anios        numeric,
    km2          numeric,
    km2_fuente   text,
    zoom_min     integer,
    vecinas      integer,
    cubierta_por text,
    impacto      numeric,
    facilidad    numeric,
    puntos       numeric
)
LANGUAGE sql STABLE AS $$
    -- Sobre hist.v_shape: lo que pinta el mapa, lindes editoriales incluidas. Lo que una
    -- editorial ya cubre deja de ser hueco.
    WITH vs AS (
        SELECT sh.id, sh.territory_id, sh.possible, sh.src_ref
          FROM hist.v_shape sh
         WHERE sh."precision" <> 'unknown' AND NOT isempty(sh.possible)
    ), soberano AS (
        -- El territorio de cada polity (el de su linde si tiene varios).
        SELECT DISTINCT ON (t.subject_id) t.subject_id AS polity_id, t.territory_id
          FROM hist.v_tie t
          JOIN hist.v_polity p ON p.entity_id = t.subject_id
         WHERE t.tie_type = 'sovereign_of'
         ORDER BY t.subject_id,
                  EXISTS (SELECT 1 FROM vs WHERE vs.territory_id = t.territory_id) DESC,
                  t.territory_id
    ), mediana AS (
        SELECT percentile_cont(0.5) WITHIN GROUP (
                   ORDER BY ST_Area(s.geom_simple::geography) / 1e6) AS km2
          FROM hist.territory_shape s JOIN vs ON vs.id = s.id
    ),
    -- (a) Relaciones de OHM no cargadas cuya vigencia no tapa del todo ninguna linde.
    rech AS (
        SELECT i.relation_id, i.polity_id, so.territory_id, i.nombre, i.grupo_ref, i.motivo,
               i.fixme, i.hueco_max_grados, i.abiertos, i.tramos, i.estado, i.extension,
               hist.rango(i.start_earliest, i.end_latest) AS vig
          FROM hist.ohm_relacion_informe i
          LEFT JOIN soberano so ON so.polity_id = i.polity_id
         WHERE i.estado <> 'cargada'
    ), rech_falta AS (
        SELECT r.*, cov.por,
               CASE WHEN cov.cubierto IS NULL THEN datemultirange(r.vig)
                    ELSE datemultirange(r.vig) - cov.cubierto END AS falta
          FROM rech r
          LEFT JOIN LATERAL (
                SELECT range_agg(v.possible) AS cubierto,
                       string_agg(DISTINCT v.src_ref, ' ') AS por
                  FROM vs v
                 WHERE v.territory_id = r.territory_id AND v.possible && r.vig) cov ON true
         WHERE NOT isempty(r.vig)
    ), rech_ok AS (
        SELECT * FROM rech_falta WHERE NOT isempty(falta)
    ),
    -- (b) Saltos entre lindes consecutivas de un territorio (la ventana de
    -- polities_con_huecos), salvo los que ya explica un rechazo.
    -- El maximo acumulado HASTA la linde anterior es el lag del acumulado hasta la actual:
    -- mismo resultado que un marco ROWS ... 1 PRECEDING y sin recalcularlo por fila.
    cron_acum AS (
        SELECT v.id, v.territory_id, v.possible,
               max(upper(v.possible)) OVER w AS m, bool_or(upper_inf(v.possible)) OVER w AS b
          FROM vs v
        WINDOW w AS (PARTITION BY v.territory_id ORDER BY lower(v.possible), v.id
                     ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
    ), cron_w AS (
        SELECT c.id, c.territory_id, c.possible, lag(c.m) OVER o AS maxup, lag(c.b) OVER o AS abierta,
               lag(c.id) OVER o AS prev_id
          FROM cron_acum c
        WINDOW o AS (PARTITION BY c.territory_id ORDER BY lower(c.possible), c.id)
    ), cron AS (
        SELECT c.territory_id, c.prev_id, daterange(c.maxup, lower(c.possible), '[)') AS vig
          FROM cron_w c
         WHERE c.maxup IS NOT NULL AND NOT coalesce(c.abierta, false)
           AND lower(c.possible) > c.maxup
           AND NOT EXISTS (SELECT 1 FROM rech_ok r
                            WHERE r.territory_id = c.territory_id
                              AND r.vig && daterange(c.maxup, lower(c.possible), '[)'))
    ),
    -- (c) Polities de OHM sin ninguna linde (y sin rechazo que ya las cuente).
    sin AS (
        SELECT p.entity_id AS polity_id, so.territory_id, p.possible AS vig
          FROM hist.polity p
          JOIN hist.assertion a ON a.id = p.assertion_id
          JOIN hist.source s ON s.entity_id = a.source_id
                            AND s.raw_source_id = 'ohm_openhistoricalmap'
          LEFT JOIN soberano so ON so.polity_id = p.entity_id
         WHERE NOT EXISTS (SELECT 1 FROM hist.v_tie t
                             JOIN hist.v_shape_base sh ON sh.territory_id = t.territory_id
                            WHERE t.subject_id = p.entity_id AND t.tie_type = 'sovereign_of')
           AND NOT EXISTS (SELECT 1 FROM rech_ok r WHERE r.polity_id = p.entity_id)
           AND p.possible IS NOT NULL AND NOT isempty(p.possible)
    ),
    -- (d) Un nombre primario de varias entidades con vigencias que se solapan.
    nom AS (
        SELECT n.name, n.entity_id, p.possible
          FROM hist.v_name n
          JOIN hist.v_polity p ON p.entity_id = n.entity_id
         WHERE n.is_primary AND p.possible IS NOT NULL AND NOT isempty(p.possible)
    ), pares AS (
        SELECT a.name, a.entity_id AS ea, b.entity_id AS eb, a.possible * b.possible AS inter
          FROM nom a
          JOIN nom b ON b.name = a.name AND a.entity_id < b.entity_id AND a.possible && b.possible
    ), rep AS (
        SELECT p.name, min(p.ea::text)::uuid AS polity_id, range_agg(p.inter) AS inter,
               (SELECT count(DISTINCT v.e) FROM pares q CROSS JOIN LATERAL (VALUES (q.ea), (q.eb)) v(e)
                 WHERE q.name = p.name) AS n
          FROM pares p
         GROUP BY p.name
    ),
    -- Todas las filas con su geometria de referencia (para area, latitud y vecinas).
    filas AS (
        SELECT 'rechazo'::text AS tipo, 'linde'::text AS accion, r.polity_id, r.territory_id,
               r.nombre, r.grupo_ref AS ref, r.relation_id,
               r.estado || ': ' || r.motivo AS motivo, r.fixme,
               range_merge(r.falta) AS vig, r.falta, r.por AS cubierta_por,
               r.extension, NULL::uuid AS shape_ref,
               CASE WHEN r.fixme ~* 'treaty line' THEN 0.3
                    WHEN r.motivo LIKE 'sin ways outer%' OR r.motivo LIKE 'compuesta%' THEN 0.7
                    WHEN r.estado = 'inverosimil' THEN 0.5
                    WHEN r.hueco_max_grados < 0.1 THEN 1.5
                    WHEN r.hueco_max_grados < 1 THEN 1.0
                    ELSE 0.5 END AS facilidad,
               1.0 AS peso
          FROM rech_ok r
        UNION ALL
        SELECT 'cronologia', 'linde', so.polity_id, c.territory_id, NULL, NULL, NULL,
               'salto entre dos lindes consecutivas', NULL, c.vig, datemultirange(c.vig), NULL,
               NULL, c.prev_id, 1.0, 1.0
          FROM cron c
          LEFT JOIN LATERAL (SELECT s2.polity_id FROM soberano s2
                              WHERE s2.territory_id = c.territory_id
                              ORDER BY s2.polity_id LIMIT 1) so ON true
        UNION ALL
        SELECT 'sin_linde', 'linde', s.polity_id, s.territory_id, NULL, NULL, NULL,
               'polity de OHM sin ninguna linde', NULL, s.vig, datemultirange(s.vig), NULL,
               NULL, NULL, 0.7, 1.0
          FROM sin s
        UNION ALL
        SELECT 'nombre_repetido', 'identidad', r.polity_id, so.territory_id, r.name, NULL, NULL,
               r.n || ' entidades con el mismo nombre primario y vigencias solapadas', NULL,
               range_merge(r.inter), r.inter, NULL, NULL,
               (SELECT v.id FROM vs v WHERE v.territory_id = so.territory_id
                 ORDER BY upper(v.possible) DESC NULLS FIRST LIMIT 1),
               1.0, 0.3
          FROM rep r
          LEFT JOIN soberano so ON so.polity_id = r.polity_id
    ), medidas AS (
        SELECT f.*,
               (SELECT sum(coalesce(upper(x), current_date)
                           - coalesce(lower(x), coalesce(upper(x), current_date) - 365))
                  FROM unnest(f.falta) x)::numeric / 365.25 AS anios_,
               g.geom AS g_ref, g.km2 AS km2_, g.fuente AS km2_fuente_
          FROM filas f
          LEFT JOIN LATERAL (
                -- Area: la linde mas cercana en el tiempo del mismo territorio (la de
                -- referencia en saltos y nombres); si no, la extension de sus ways; si no,
                -- el pais actual del territorio; si no, la mediana de todas.
                SELECT x.geom, ST_Area(x.geom::geography) / 1e6 AS km2, x.fuente
                  FROM (
                    SELECT s.geom_simple AS geom, 'linde_cercana' AS fuente, 1 AS orden
                      FROM hist.territory_shape s
                     WHERE s.id = f.shape_ref
                    UNION ALL
                    (SELECT s.geom_simple, 'linde_cercana', 2
                       FROM vs v JOIN hist.territory_shape s ON s.id = v.id
                      WHERE f.shape_ref IS NULL AND v.territory_id = f.territory_id
                      ORDER BY abs(coalesce(lower(v.possible), DATE '0001-01-01')
                                   - coalesce(lower(f.vig), DATE '0001-01-01'))
                      LIMIT 1)
                    UNION ALL
                    SELECT f.extension, 'extension_ways', 3
                     WHERE f.extension IS NOT NULL AND ST_Area(f.extension) > 0
                    UNION ALL
                    (SELECT cb.geom_simple, 'pais_actual', 4
                       FROM hist.territory t
                       JOIN world.country_boundary cb ON cb.country_id = t.modern_country_id
                                                     AND cb.source_id = 'natural_earth'
                      WHERE t.entity_id = f.territory_id
                      LIMIT 1)
                  ) x
                 ORDER BY x.orden
                 LIMIT 1) g ON true
    ), puntuadas AS (
        SELECT m.*,
               coalesce(m.km2_, (SELECT km2 FROM mediana))::numeric AS km2_ok,
               coalesce(m.anios_, 1) AS anios_ok,
               CASE WHEN m.g_ref IS NULL THEN 0.0
                    ELSE ST_Y(ST_PointOnSurface(m.g_ref)) END AS lat,
               (SELECT count(DISTINCT v.territory_id)
                  FROM vs v JOIN hist.territory_shape s ON s.id = v.id
                 WHERE m.g_ref IS NOT NULL
                   AND v.territory_id IS DISTINCT FROM m.territory_id
                   AND v.possible && m.vig
                   AND s.geom_simple && ST_Expand(m.g_ref, 1))::int AS vecinas_
          FROM medidas m
    ), con_zoom AS (
        SELECT p.*,
               -- El zoom al que la mancha mide al menos 4 px (teselas de 512 px).
               greatest(0, ceil(log(2::numeric,
                   (78271.5 * 4 * greatest(cos(radians(p.lat)), 0.01)
                    / (sqrt(greatest(coalesce(p.km2_ok, 1), 0.0001)) * 1000))::numeric)))::int
                 AS zoom
          FROM puntuadas p
    )
    SELECT z.tipo, z.accion, z.polity_id, z.territory_id,
           coalesce(z.nombre,
                    (SELECT n.name FROM hist.v_name n WHERE n.entity_id = z.polity_id
                      ORDER BY n.is_primary DESC, (n.lang = 'es') DESC, n.name LIMIT 1)),
           coalesce(z.ref,
                    (SELECT c.scheme || ':' || c.code FROM hist.v_entity_code c
                      WHERE c.entity_id = z.polity_id AND c.scheme IN ('wikidata', 'ohm_relation')
                      ORDER BY c.is_primary DESC, (c.scheme = 'wikidata') DESC, c.code LIMIT 1)),
           z.relation_id, z.motivo, z.fixme, z.vig,
           round(z.anios_ok, 2), round(z.km2_ok, 0),
           CASE WHEN z.km2_ IS NULL THEN 'mediana' ELSE z.km2_fuente_ END,
           z.zoom, z.vecinas_, z.cubierta_por,
           round(x.impacto, 3), z.facilidad, round(x.impacto * z.facilidad * z.peso, 3)
      FROM con_zoom z
      CROSS JOIN LATERAL (
            SELECT (ln(1 + greatest(z.km2_ok, 0)) * ln(1 + least(greatest(z.anios_ok, 0), 500))
                    * CASE WHEN z.zoom <= 2 THEN 1 WHEN z.zoom <= 4 THEN 0.6 ELSE 0.3 END
                    * (1 + 0.1 * least(z.vecinas_, 10)))::numeric AS impacto) x
$$;

CREATE OR REPLACE FUNCTION geo.sincronizar_hist_polity()
RETURNS TABLE (
    polities bigint, entidades_nuevas bigint, entidades_borradas bigint,
    entidades_retenidas bigint, codigos_borrados bigint, codigos_nuevos bigint,
    codigos_en_conflicto bigint, fronteras_escritas bigint, fronteras_borradas bigint
)
LANGUAGE plpgsql AS $$
-- La misma decision que la 081, aplicable una y otra vez:
--   * la polity MAS RECIENTE con el alpha-3 de un pais de world.country ES ese pais:
--     comparte su geo.entidad (Espana del mapa historico = Espana de los indicadores);
--   * cualquier otra polity tiene su propia entidad (origen 'hist.polity');
--   * una polity fusionada (`hist.entity_code` scheme 'superseded_by', code = uuid de la
--     superviviente) ya no existe en hist.polity: su codigo hist_polity sigue
--     resolviendo, a la entidad de la superviviente (redireccion);
--   * SOLO la interpretacion por defecto (160): las fuentes con interpretacion propia
--     (Cliopatria, CShapes...) no se espejan en geo.* ni se etiquetan como OHM;
--   * cada linde de hist.territory_shape tiene su fila en geo.entidad_frontera con su
--     daterange y su geometria EXACTOS (scripts/verify_modelo_entidad.sql lo exige).
-- Codigos GESTIONADOS (los que esta funcion borra si sobran): hist_polity y
-- hist_territory siempre; wikidata/ohm_relation/iso_3166_3 de una polity, en entidades
-- de origen hist.polity o world.country; alfa-2/3 solo en entidades hist.polity (los
-- del pais actual son de world.country y no se tocan).
DECLARE
    v_pol bigint; v_nuevas bigint := 0; v_borr bigint := 0; v_ret bigint := 0;
    v_cb bigint := 0; v_cn bigint := 0; v_cc bigint := 0; v_fe bigint := 0; v_fb bigint := 0;
    n bigint; v_txt text;
BEGIN
    -- Sin esta guarda, quedarse sin interpretacion por defecto vaciaria el espejo sin error:
    -- todas las entidades pasarian por huerfanas y se recrearian con otros ids. Y una por
    -- defecto con fuente propia se etiquetaria abajo como 'openhistoricalmap'.
    IF NOT EXISTS (SELECT 1 FROM hist.v_polity)
       AND EXISTS (SELECT 1 FROM geo.entidad e WHERE e.origen_modelo = 'hist.polity') THEN
        RAISE EXCEPTION 'sincronizar_hist_polity: el espejo tiene entidades pero no hay polities en la interpretacion por defecto (revisa hist.interpretation.is_default): no se toca geo.*';
    END IF;
    IF EXISTS (SELECT 1 FROM hist.interpretation i
                 JOIN hist.interpretacion_fuente f ON f.interpretation_id = i.id
                WHERE i.is_default) THEN
        RAISE EXCEPTION 'sincronizar_hist_polity: la interpretacion por defecto tiene fuente propia: el espejo geo.* la etiquetaria como openhistoricalmap';
    END IF;

    -- 1. Pais actual <-> polity elegida (orden de la 081 y del verify; desempate estable).
    DROP TABLE IF EXISTS tmp_shp_pais;
    CREATE TEMP TABLE tmp_shp_pais AS
    SELECT DISTINCT ON (h.entity_id) c.id AS country_id, h.entity_id AS polity_id, ce.id AS entidad_id
      FROM world.country c
      JOIN LATERAL (
            SELECT p.entity_id, p.possible
              FROM hist.v_entity_code ec
              JOIN hist.v_polity p ON p.entity_id = ec.entity_id
             WHERE ec.scheme = 'iso_3166_1_alpha3' AND ec.code = c.iso_a3::text
             ORDER BY upper_inf(p.possible) DESC, upper(p.possible) DESC NULLS FIRST, p.entity_id
             LIMIT 1) h ON true
      JOIN geo.entidad ce ON ce.origen_modelo = 'world.country' AND ce.codigo_legacy = c.id::text
     ORDER BY h.entity_id, c.id;

    -- 2. Entidad propia para toda polity que no es un pais actual.
    INSERT INTO geo.entidad (entity_id, tipo, nombre, vigencia, origen_modelo, codigo_legacy)
    SELECT CASE WHEN EXISTS (SELECT 1 FROM geo.entidad x WHERE x.entity_id = p.entity_id)
                THEN gen_random_uuid() ELSE p.entity_id END,
           'territorio',
           COALESCE(nm.name, 'hist:' || p.entity_id::text),
           CASE WHEN p.possible IS NULL OR isempty(p.possible) THEN '(,)'::daterange ELSE p.possible END,
           'hist.polity', p.entity_id::text
      FROM hist.v_polity p
      LEFT JOIN LATERAL (
            SELECT n.name FROM hist.v_name n
             WHERE n.entity_id = p.entity_id
             ORDER BY n.is_primary DESC, (n.name ~ '^[A-Za-z]') DESC, n.name
             LIMIT 1) nm ON true
     WHERE NOT EXISTS (SELECT 1 FROM tmp_shp_pais s WHERE s.polity_id = p.entity_id)
       AND NOT EXISTS (SELECT 1 FROM geo.entidad e
                        WHERE e.origen_modelo = 'hist.polity' AND e.codigo_legacy = p.entity_id::text)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_nuevas = ROW_COUNT;
    INSERT INTO public.entities (id, entity_type)
    SELECT e.entity_id, e.tipo FROM geo.entidad e
     WHERE e.origen_modelo = 'hist.polity'
       AND NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);

    -- 3. Destino de cada polity viva.
    DROP TABLE IF EXISTS tmp_shp_dest;
    CREATE TEMP TABLE tmp_shp_dest AS
    SELECT p.entity_id AS polity_id, COALESCE(s.entidad_id, e.id) AS entidad_id,
           s.polity_id IS NOT NULL AS es_pais, p.possible
      FROM hist.v_polity p
      LEFT JOIN tmp_shp_pais s ON s.polity_id = p.entity_id
      LEFT JOIN geo.entidad e ON e.origen_modelo = 'hist.polity' AND e.codigo_legacy = p.entity_id::text;
    CREATE UNIQUE INDEX ON tmp_shp_dest (polity_id);
    SELECT count(*) INTO v_pol FROM tmp_shp_dest;

    -- Redirecciones: polity o territorio fusionados -> superviviente (cadena resuelta).
    DROP TABLE IF EXISTS tmp_shp_redir;
    CREATE TEMP TABLE tmp_shp_redir AS
    WITH RECURSIVE cadena AS (
        SELECT ec.entity_id AS origen, ec.code::uuid AS destino, 1 AS salto
          FROM hist.entity_code ec
         WHERE ec.scheme = 'superseded_by' AND ec.code ~ '^[0-9a-f-]{36}$'
        UNION ALL
        SELECT c.origen, ec.code::uuid, c.salto + 1
          FROM cadena c
          JOIN hist.entity_code ec ON ec.entity_id = c.destino AND ec.scheme = 'superseded_by'
         WHERE c.salto < 10
    )
    SELECT DISTINCT ON (origen) origen, destino FROM cadena ORDER BY origen, salto DESC;

    -- Territorio -> polity soberana (OHM: uno a uno).
    DROP TABLE IF EXISTS tmp_shp_terr;
    CREATE TEMP TABLE tmp_shp_terr AS
    SELECT DISTINCT ON (t.territory_id) t.territory_id, d.polity_id, d.entidad_id
      FROM hist.v_tie t
      JOIN tmp_shp_dest d ON d.polity_id = t.subject_id
     WHERE t.tie_type = 'sovereign_of'
     ORDER BY t.territory_id, upper_inf(t.possible) DESC, upper(t.possible) DESC NULLS FIRST, d.polity_id;
    CREATE UNIQUE INDEX ON tmp_shp_terr (territory_id);

    -- 4. Codigos deseados.
    DROP TABLE IF EXISTS tmp_shp_cod;
    CREATE TEMP TABLE tmp_shp_cod AS
    SELECT d.entidad_id, 'hist_polity'::text AS esquema, d.polity_id::text AS codigo, '(,)'::daterange AS vigencia
      FROM tmp_shp_dest d
    UNION
    SELECT tt.entidad_id, 'hist_territory', tt.territory_id::text, '(,)'::daterange FROM tmp_shp_terr tt
    UNION
    SELECT d.entidad_id, 'hist_polity', r.origen::text, '(,)'::daterange
      FROM tmp_shp_redir r JOIN tmp_shp_dest d ON d.polity_id = r.destino
     WHERE NOT EXISTS (SELECT 1 FROM hist.polity p WHERE p.entity_id = r.origen)
       AND NOT EXISTS (SELECT 1 FROM hist.territory t WHERE t.entity_id = r.origen)
    UNION
    SELECT tt.entidad_id, 'hist_territory', r.origen::text, '(,)'::daterange
      FROM tmp_shp_redir r JOIN tmp_shp_terr tt ON tt.territory_id = r.destino
     WHERE NOT EXISTS (SELECT 1 FROM hist.territory t WHERE t.entity_id = r.origen)
    UNION
    SELECT d.entidad_id, ec.scheme, ec.code, '(,)'::daterange
      FROM tmp_shp_dest d JOIN hist.v_entity_code ec ON ec.entity_id = d.polity_id
     WHERE ec.scheme IN ('wikidata', 'ohm_relation', 'iso_3166_3')
    UNION
    SELECT d.entidad_id, ec.scheme, ec.code,
           CASE WHEN d.possible IS NOT NULL AND NOT isempty(d.possible) THEN d.possible ELSE '(,)'::daterange END
      FROM tmp_shp_dest d JOIN hist.v_entity_code ec ON ec.entity_id = d.polity_id
     WHERE ec.scheme IN ('iso_3166_1_alpha2', 'iso_3166_1_alpha3') AND NOT d.es_pais;
    CREATE INDEX ON tmp_shp_cod (entidad_id, esquema, codigo);

    DROP TABLE IF EXISTS tmp_shp_codhist;
    CREATE TEMP TABLE tmp_shp_codhist AS
    SELECT DISTINCT ec.scheme, ec.code FROM hist.v_entity_code ec
      JOIN hist.v_polity p ON p.entity_id = ec.entity_id
     WHERE ec.scheme IN ('wikidata', 'ohm_relation', 'iso_3166_3', 'iso_3166_1_alpha2', 'iso_3166_1_alpha3');
    CREATE INDEX ON tmp_shp_codhist (scheme, code);

    DELETE FROM geo.entidad_codigo c
     USING geo.entidad e
     WHERE e.id = c.entidad_id
       AND (c.esquema IN ('hist_polity', 'hist_territory')
            OR (c.esquema IN ('wikidata', 'ohm_relation', 'iso_3166_3')
                AND e.origen_modelo IN ('hist.polity', 'world.country')
                AND EXISTS (SELECT 1 FROM tmp_shp_codhist h WHERE h.scheme = c.esquema AND h.code = c.codigo))
            OR (c.esquema IN ('iso_3166_1_alpha2', 'iso_3166_1_alpha3') AND e.origen_modelo = 'hist.polity'))
       AND NOT EXISTS (SELECT 1 FROM tmp_shp_cod d
                        WHERE d.entidad_id = c.entidad_id AND d.esquema = c.esquema
                          AND d.codigo = c.codigo AND d.vigencia = c.vigencia);
    GET DIAGNOSTICS v_cb = ROW_COUNT;

    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
    SELECT d.entidad_id, d.esquema, d.codigo, false, d.vigencia
      FROM tmp_shp_cod d
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                        WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema AND c.codigo = d.codigo)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_cn = ROW_COUNT;
    SELECT count(*) INTO v_cc FROM tmp_shp_cod d
     WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                        WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema AND c.codigo = d.codigo);
    IF v_cc > 0 THEN
        -- Un codigo que ya tiene OTRA entidad en un tiempo que se solapa (exclusion
        -- `entidad_codigo_unico_en_el_tiempo`): no se fuerza, se avisa.
        SELECT string_agg(x, ', ') INTO v_txt FROM (
            SELECT d.esquema || ':' || d.codigo || ' -> entidad ' || d.entidad_id AS x
              FROM tmp_shp_cod d
             WHERE NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                                WHERE c.entidad_id = d.entidad_id AND c.esquema = d.esquema
                                  AND c.codigo = d.codigo)
             ORDER BY 1 LIMIT 10) y;
        RAISE NOTICE 'sincronizar_hist_polity: % codigos sin sitio (ya los tiene otra entidad en ese tiempo): %',
            v_cc, v_txt;
    END IF;

    -- 5. Entidades propias que sobran: su polity desaparecio (fusion) o ahora es un pais.
    DROP TABLE IF EXISTS tmp_shp_huerf;
    CREATE TEMP TABLE tmp_shp_huerf AS
    SELECT e.id AS entidad_id,
           COALESCE(d.entidad_id, dr.entidad_id) AS destino
      FROM geo.entidad e
      LEFT JOIN tmp_shp_dest d ON d.polity_id::text = e.codigo_legacy
      LEFT JOIN tmp_shp_redir r ON r.origen::text = e.codigo_legacy
      LEFT JOIN tmp_shp_dest dr ON dr.polity_id = r.destino
     WHERE e.origen_modelo = 'hist.polity'
       AND (d.polity_id IS NULL OR d.es_pais);
    -- Lo que no gestiona esta funcion (nombres, aristas, otros codigos) pasa al destino.
    UPDATE geo.entidad_nombre n SET entidad_id = h.destino
      FROM tmp_shp_huerf h
     WHERE n.entidad_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_nombre x
                        WHERE x.entidad_id = h.destino AND x.nombre = n.nombre
                          AND x.lang IS NOT DISTINCT FROM n.lang AND x.fuente_id = n.fuente_id
                          AND x.vigencia = n.vigencia);
    DELETE FROM geo.entidad_jerarquia j USING tmp_shp_huerf h
     WHERE h.destino IS NOT NULL
       AND ((j.padre_id = h.entidad_id AND j.hijo_id = h.destino)
            OR (j.hijo_id = h.entidad_id AND j.padre_id = h.destino));
    UPDATE geo.entidad_jerarquia j SET padre_id = h.destino
      FROM tmp_shp_huerf h WHERE j.padre_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia x
                        WHERE x.padre_id = h.destino AND x.hijo_id = j.hijo_id AND x.tipo = j.tipo
                          AND x.fuente_id = j.fuente_id AND x.vigencia && j.vigencia);
    UPDATE geo.entidad_jerarquia j SET hijo_id = h.destino
      FROM tmp_shp_huerf h WHERE j.hijo_id = h.entidad_id AND h.destino IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia x
                        WHERE x.hijo_id = h.destino AND x.padre_id = j.padre_id AND x.tipo = j.tipo
                          AND x.fuente_id = j.fuente_id AND x.vigencia && j.vigencia);
    -- Las que tienen datos o elecciones colgando (FK sin cascada) se quedan: borrarlas
    -- dejaria el dato sin sujeto. Se cuentan.
    DROP TABLE IF EXISTS tmp_shp_ref;
    CREATE TEMP TABLE tmp_shp_ref AS
    SELECT h.entidad_id FROM tmp_shp_huerf h
     WHERE EXISTS (SELECT 1 FROM indicadores.observacion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.circunscripcion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.jurisdiccion o WHERE o.entidad_id = h.entidad_id)
        OR EXISTS (SELECT 1 FROM elections.resultado o WHERE o.entidad_id = h.entidad_id);
    SELECT count(*) INTO v_ret FROM tmp_shp_ref;
    DELETE FROM geo.entidad e USING tmp_shp_huerf h
     WHERE e.id = h.entidad_id
       AND NOT EXISTS (SELECT 1 FROM tmp_shp_ref r WHERE r.entidad_id = h.entidad_id);
    GET DIAGNOSTICS v_borr = ROW_COUNT;

    -- 6. Fronteras: cada linde, con su daterange y su geometria exactos.
    INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, vigencia, vigencia_cierta, certeza,
                                      geom, geom_simple, origen_modelo, origen_id)
    SELECT tt.entidad_id, 'openhistoricalmap', COALESCE(s.possible, '(,)'::daterange),
           s.certain, s.certainty, s.geom_core, s.geom_simple, 'hist.territory_shape', s.id::text
      FROM hist.v_shape_base s
      JOIN tmp_shp_terr tt ON tt.territory_id = s.territory_id
     WHERE s.geom_core IS NOT NULL AND (s.possible IS NULL OR NOT isempty(s.possible))
    ON CONFLICT (origen_modelo, origen_id) DO UPDATE
       SET entidad_id = EXCLUDED.entidad_id, fuente_id = EXCLUDED.fuente_id,
           vigencia = EXCLUDED.vigencia, vigencia_cierta = EXCLUDED.vigencia_cierta,
           certeza = EXCLUDED.certeza, geom = EXCLUDED.geom, geom_simple = EXCLUDED.geom_simple
     WHERE (geo.entidad_frontera.entidad_id, geo.entidad_frontera.vigencia,
            geo.entidad_frontera.vigencia_cierta, geo.entidad_frontera.certeza)
           IS DISTINCT FROM (EXCLUDED.entidad_id, EXCLUDED.vigencia, EXCLUDED.vigencia_cierta, EXCLUDED.certeza)
        OR md5(ST_AsEWKB(geo.entidad_frontera.geom)) IS DISTINCT FROM md5(ST_AsEWKB(EXCLUDED.geom));
    GET DIAGNOSTICS v_fe = ROW_COUNT;
    DELETE FROM geo.entidad_frontera f
     WHERE f.origen_modelo = 'hist.territory_shape'
       AND NOT EXISTS (SELECT 1 FROM hist.v_shape_base s
                         JOIN tmp_shp_terr tt ON tt.territory_id = s.territory_id
                        WHERE s.id::text = f.origen_id
                          AND (s.possible IS NULL OR NOT isempty(s.possible)));
    GET DIAGNOSTICS v_fb = ROW_COUNT;

    -- 7. Nombre y vigencia de las entidades propias, desde su polity.
    UPDATE geo.entidad e
       SET nombre = COALESCE(nm.name, e.nombre),
           vigencia = CASE WHEN d.possible IS NULL OR isempty(d.possible) THEN '(,)'::daterange ELSE d.possible END,
           actualizado_en = now()
      FROM tmp_shp_dest d
      LEFT JOIN LATERAL (
            SELECT n.name FROM hist.v_name n
             WHERE n.entity_id = d.polity_id
             ORDER BY n.is_primary DESC, (n.name ~ '^[A-Za-z]') DESC, n.name
             LIMIT 1) nm ON true
     WHERE e.id = d.entidad_id AND e.origen_modelo = 'hist.polity' AND NOT d.es_pais
       AND (e.nombre IS DISTINCT FROM COALESCE(nm.name, e.nombre)
            OR e.vigencia IS DISTINCT FROM
               CASE WHEN d.possible IS NULL OR isempty(d.possible) THEN '(,)'::daterange ELSE d.possible END);

    DROP TABLE IF EXISTS tmp_shp_pais, tmp_shp_dest, tmp_shp_redir, tmp_shp_terr, tmp_shp_cod,
                         tmp_shp_codhist, tmp_shp_huerf, tmp_shp_ref;
    RETURN QUERY SELECT v_pol, v_nuevas, v_borr, v_ret, v_cb, v_cn, v_cc, v_fe, v_fb;
END
$$;

DROP MATERIALIZED VIEW hist.cobertura_anual;

CREATE MATERIALIZED VIEW hist.cobertura_anual AS
WITH anios AS (
    -- Antes de Cristo, cada siglo desde el 3000 a. C. (`make_date` con año negativo es
    -- a. C., sin año 0: -100 es el 100 a. C., igual que el eje de la web).
    SELECT generate_series(-3000, -100, 100) AS anio
    UNION ALL SELECT 1
    UNION ALL SELECT generate_series(10, 1490, 10)
    UNION ALL SELECT generate_series(1500, extract(year FROM current_date)::int, 1)
),
referencia AS MATERIALIZED (
    SELECT ST_Area(ST_Union(geom_simple)::geography) / 1e6 AS km2
      FROM world.country_boundary
     WHERE source_id = 'geoboundaries_cgaz'
),
porAnio AS (
    -- El 1 de julio, como `fechaDeAsOf` en la app. Area del RECORTE a la tierra de hoy;
    -- conteos de la tabla BASE. `n_lindes` cuenta TERRITORIOS (el mapa pinta una linde
    -- por territorio y fecha), no filas: dos versiones que se solapan un año son una.
    SELECT a.anio,
           COALESCE(
               ST_Area(
                   ST_Union(t.geom) FILTER (WHERE s."precision" <> 'unknown')::geography
               ) / 1e6, 0) AS km2,
           count(DISTINCT s.territory_id) FILTER (WHERE s."precision" <> 'unknown') AS n_lindes,
           count(s.id) FILTER (WHERE s."precision" = 'unknown') AS n_sin_fecha
      FROM anios a
      LEFT JOIN hist.v_shape_base s
             ON s.possible @> make_date(a.anio, 7, 1)
      LEFT JOIN hist.shape_tierra t ON t.shape_id = s.id
     GROUP BY a.anio
)
SELECT p.anio,
       round(p.km2::numeric, 0) AS km2,
       round((p.km2 / r.km2 * 100)::numeric, 1) AS pct_2020,
       p.n_lindes::int AS n_lindes,
       p.n_sin_fecha::int AS n_sin_fecha
  FROM porAnio p CROSS JOIN referencia r
 ORDER BY p.anio
WITH NO DATA;

CREATE UNIQUE INDEX ix_cobertura_anual_anio ON hist.cobertura_anual (anio);

COMMENT ON MATERIALIZED VIEW hist.cobertura_anual IS
    'Cobertura del mapa histórico por año (desde el 3000 a. C., cada siglo hasta el 1, cada década hasta 1490, cada año después): km² de tierra firme de hoy con linde conocida y su % sobre 2020; n_lindes = territorios con linde ese día. La puebla hist-ohm-sync (shape_tierra primero); sin poblar, la app lo dice.';


-- ── 9. Los comandos en la cola ────────────────────────────────────────────────

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('hist-cliopatria-sync', 'Sincronizar fronteras de Cliopatria',
     'Carga las lindes de Cliopatria (CC BY 4.0) en su propia interpretacion desde el release '
     'fijado en catalogs/hist_fuentes_versiones.csv. No cambia el mapa por defecto. Idempotente. '
     'Con --dry-run hace todo y deshace.',
     'geo', '[{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false}]',
     true, 7200, false, 48),
    ('hist-cshapes-sync', 'Sincronizar fronteras de CShapes 2.0',
     'Carga las lindes de CShapes 2.0 (CC BY-NC-SA 4.0, aislada) en su propia interpretacion '
     'desde el fichero fijado por sha256. No cambia el mapa por defecto. Idempotente. '
     'Con --dry-run hace todo y deshace.',
     'geo', '[{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false}]',
     true, 3600, false, 49),
    ('hist-hbm-sync', 'Sincronizar instantaneas de Historical Basemaps',
     'Carga las instantaneas de Historical Basemaps (GPL-3.0, no comercial, aislada) en su '
     'propia interpretacion desde el commit fijado. No cambia el mapa por defecto. Idempotente. '
     'Con --dry-run hace todo y deshace.',
     'geo', '[{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false}]',
     true, 7200, false, 50),
    ('hist-chronoatlas-sync', 'Sincronizar eventos y cruces de ChronoAtlas',
     'Carga los eventos y las fuentes propios de ChronoAtlas (CC0) y publica sus cruces de '
     'identidad en staging con la licencia de su carpeta. Idempotente. Con --dry-run hace todo '
     'y deshace.',
     'geo', '[{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false}]',
     true, 1800, false, 51),
    ('hist-fuentes-reconcilia', 'Reconciliar la identidad entre fuentes de fronteras',
     'Abre en staging las contradicciones de identidad entre fuentes de fronteras. No cambia '
     'ninguna equivalencia ni el mapa. Despues de cargar las fuentes. Idempotente. Con --dry-run '
     'hace todo y deshace.',
     'geo', '[{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false}]',
     true, 1800, false, 52)
ON CONFLICT (clave) DO NOTHING;

-- ── 10. La web solo lee ───────────────────────────────────────────────────────
--
-- Las ALTER DEFAULT PRIVILEGES de la 148 ya dan SELECT sobre lo nuevo; se repite para las BD
-- cuyo rol que migra sea otro. Ver docs/rol-app-web.md.

GRANT SELECT ON hist.interpretacion_fuente, hist.v_interpretacion_licencia, hist.v_polity,
                hist.v_shape_base, hist.v_shape_interp, hist.v_tie_interp, hist.v_name_interp,
                hist.v_entity_code_interp, hist.v_polity_interp, hist.v_event_interp, hist.fuente_informe,
                hist.equivalencia, hist.cobertura_anual,
                staging.hist_identidad_propuesta, staging.hist_cruce
    TO app_web;
