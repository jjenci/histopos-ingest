-- Normalización de partidos: capa en bruto (raw) + capa canónica (elections).
--
-- El catálogo elections.partido se ingirió sin consolidar: el mismo partido aparece
-- con varias siglas/nombres (PP / P.P. / "Partido Popular"; PSOE / P.S.O.E. / PSOE-
-- PROGR.; IU / I.U. / IU-LV…). Aquí:
--   1. raw.partido  → snapshot inmutable del catálogo literal (datos en bruto).
--   2. elections.partido.canonico_id → cada fila apunta a su partido representante
--      (la entidad canónica de su familia). Las variantes son "varios nombres de la
--      misma entidad".
--   3. elections.partido_alias (vista) → lista canónico ↔ alias (sigla+nombre).
--   4. vistas canónicas de resultados → agregadas por partido canónico; las lee la app.
-- No se borra ni se re-apunta nada: es aditivo y reversible.

-- ─── 1. Snapshot en bruto ───────────────────────────────────────────────────
CREATE TABLE raw.partido AS TABLE elections.partido;
ALTER TABLE raw.partido ADD PRIMARY KEY (id);
COMMENT ON TABLE raw.partido IS 'Catálogo de partidos tal cual se ingirió (bruto, inmutable).';

-- ─── 2. Función de familia (puerto de web/lib/clasificacion/normalize.ts) ─────
CREATE FUNCTION elections.fam_sigla(raw text) RETURNS text
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE comp text; ex text;
BEGIN
  comp := upper(coalesce(raw, ''));
  comp := translate(comp, 'ÁÀÄÂÃÉÈËÊÍÌÏÎÓÒÖÔÕÚÙÜÛÇ', 'AAAAAEEEEIIIIOOOOOUUUUC');
  comp := regexp_replace(comp, '[.''’[:space:]-]', '', 'g');  -- quita . '  ’ espacios y guiones
  ex := CASE comp
    WHEN 'PSOE' THEN 'PSOE' WHEN 'PSOEPROGR' THEN 'PSOE' WHEN 'PSC' THEN 'PSOE'
    WHEN 'PSCPSOE' THEN 'PSOE' WHEN 'PSEEE' THEN 'PSOE' WHEN 'PSDEG' THEN 'PSOE'
    WHEN 'PSN' THEN 'PSOE' WHEN 'PSIB' THEN 'PSOE'
    WHEN 'PP' THEN 'PP' WHEN 'VOX' THEN 'VOX' WHEN 'SUMAR' THEN 'SUMAR'
    WHEN 'CS' THEN 'CS' WHEN 'CIUDADANOS' THEN 'CS' WHEN 'UPYD' THEN 'UPYD'
    WHEN 'PNV' THEN 'PNV' WHEN 'EAJPNV' THEN 'PNV'
    WHEN 'CC' THEN 'CC' WHEN 'CCA' THEN 'CC'
    WHEN 'UPN' THEN 'UPN' WHEN 'NA+' THEN 'NA+' WHEN 'NAVARRASUMA' THEN 'NA+'
    WHEN 'FAC' THEN 'FAC' WHEN 'PAR' THEN 'PAR' WHEN 'CDS' THEN 'CDS'
    WHEN 'BNG' THEN 'BNG' WHEN 'NOS' THEN 'BNG' WHEN 'CHA' THEN 'CHA'
    WHEN 'EQUO' THEN 'EQUO' WHEN 'EA' THEN 'EA'
    WHEN 'HB' THEN 'BILDU' WHEN 'AMAIUR' THEN 'BILDU' WHEN 'EHBILDU' THEN 'BILDU'
    WHEN 'NABAI' THEN 'BILDU' WHEN 'GBAI' THEN 'BILDU'
    WHEN 'PA' THEN 'PA' WHEN 'PRC' THEN 'PRC'
    ELSE NULL END;
  IF ex IS NOT NULL THEN RETURN ex; END IF;
  IF comp LIKE 'PODEMOS%' THEN RETURN 'PODEMOS'; END IF;
  IF comp LIKE 'ESQUERRA%' OR comp LIKE 'ERC%' THEN RETURN 'ERC'; END IF;
  IF comp LIKE 'ENCOMU%' OR comp LIKE 'ECP%' THEN RETURN 'ECP'; END IF;
  IF comp LIKE 'ENMAREA%' THEN RETURN 'ENMAREA'; END IF;
  IF comp LIKE 'IULV%' OR comp LIKE 'IUUPEC%' OR comp LIKE 'IU%' THEN RETURN 'IU'; END IF;
  IF comp LIKE 'MESCOMPROM%' OR comp LIKE 'COMPROMIS%' THEN RETURN 'COMPROMIS'; END IF;
  IF comp LIKE 'MASPAIS%' OR comp LIKE 'MPAIS%' THEN RETURN 'MASPAIS'; END IF;
  IF comp LIKE 'ARALAR%' THEN RETURN 'BILDU'; END IF;
  IF comp LIKE 'CDC%' OR comp LIKE 'PDECAT%' OR comp LIKE 'CONVERGENCIA%' OR comp LIKE 'CIU%' THEN RETURN 'CIU'; END IF;
  IF comp LIKE 'CCAPNC%' OR comp LIKE 'CCPNC%' OR comp LIKE 'CCNCPNC%' THEN RETURN 'CC'; END IF;
  RETURN comp;
END $$;

-- ─── 3. Columna canónica (autoreferencia al representante de la familia) ──────
ALTER TABLE elections.partido ADD COLUMN canonico_id integer REFERENCES elections.partido(id);

-- Representante de cada familia: prioriza color real, luego más votos, luego menor id.
WITH votos AS (
  SELECT c.partido_id, COALESCE(SUM(rp.votos), 0) AS v
  FROM elections.candidatura c
  LEFT JOIN elections.resultado_provincia rp ON rp.candidatura_id = c.id
  GROUP BY c.partido_id
),
fam AS (
  SELECT p.id,
         elections.fam_sigla(p.sigla) AS f,
         (p.color_hex IS NOT NULL AND p.color_hex <> '#888888') AS has_color,
         COALESCE(v.v, 0) AS votos
  FROM elections.partido p
  LEFT JOIN votos v ON v.partido_id = p.id
),
rep AS (
  SELECT DISTINCT ON (f) f, id AS canonico_id
  FROM fam
  ORDER BY f, has_color DESC, votos DESC, id ASC
)
UPDATE elections.partido p
SET canonico_id = rep.canonico_id
FROM fam JOIN rep ON rep.f = fam.f
WHERE fam.id = p.id;

ALTER TABLE elections.partido ALTER COLUMN canonico_id SET NOT NULL;
CREATE INDEX ix_partido_canonico ON elections.partido (canonico_id);

-- ─── 4. Vista de alias: canónico ↔ cada nombre/sigla literal ─────────────────
CREATE VIEW elections.partido_alias AS
SELECT p.id           AS partido_id,
       p.sigla        AS sigla,
       p.nombre       AS nombre,
       p.canonico_id  AS canonico_id,
       can.sigla      AS canonico_sigla,
       can.nombre     AS canonico_nombre,
       (p.id = p.canonico_id) AS es_canonico
FROM elections.partido p
JOIN elections.partido can ON can.id = p.canonico_id;

-- ─── 5. Vistas canónicas de resultados (agregadas por partido canónico) ──────
CREATE VIEW elections.v_resultado_provincia AS
SELECT rp.eleccion_id,
       rp.provincia_id,
       can.id        AS partido_id,
       can.sigla     AS sigla,
       can.nombre    AS nombre,
       can.color_hex AS color_hex,
       SUM(rp.votos)   AS votos,
       SUM(rp.escanos) AS escanos
FROM elections.resultado_provincia rp
JOIN elections.candidatura c ON c.id = rp.candidatura_id
JOIN elections.partido p     ON p.id = c.partido_id
JOIN elections.partido can   ON can.id = p.canonico_id
GROUP BY rp.eleccion_id, rp.provincia_id, can.id, can.sigla, can.nombre, can.color_hex;

CREATE VIEW elections.v_resultado_municipio AS
SELECT rm.eleccion_id,
       rm.municipio_id,
       can.id        AS partido_id,
       can.sigla     AS sigla,
       can.nombre    AS nombre,
       can.color_hex AS color_hex,
       SUM(rm.votos)   AS votos
FROM elections.resultado_municipio rm
JOIN elections.candidatura c ON c.id = rm.candidatura_id
JOIN elections.partido p     ON p.id = c.partido_id
JOIN elections.partido can   ON can.id = p.canonico_id
GROUP BY rm.eleccion_id, rm.municipio_id, can.id, can.sigla, can.nombre, can.color_hex;
