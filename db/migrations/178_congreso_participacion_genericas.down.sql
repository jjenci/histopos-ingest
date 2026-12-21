-- Deshace la 178 (enmienda E.4: solo se borra lo que la 178 creó).
--   · las dos vistas vuelven a la 158 (rama genérica + rama del Congreso con literales);
--   · fuera sincronizar_provincias_genericas y la tabla participacion (con sus particiones);
--   · add_resultado_partition vuelve a crear solo la de resultado;
--   · fuera las COPIAS del Congreso: las circunscripciones con esquema ine_provincia sobre una
--     entidad de geo.provincia de las elecciones con resultado_provincia y sus resultados (en
--     resultado_default: la 178 no crea particiones para ellas). Nada más lo escribe con ese
--     esquema (ingest-mir usa es_senado_circ, es_europeas_circ e ine_municipio), y el original
--     sigue en resultado_provincia;
--   · candidatura pierde ambito_entidad_id y eleccion.jurisdiccion_id vuelve a admitir NULL.
-- resultado_provincia, censo_participacion, escanos_circunscripcion, geo.provincia y
-- v_resultado_provincia no se tocan. Mismos locks y en el mismo orden que el up.

DO $$
DECLARE
    intento int := 0;
    v_lock_timeout text := current_setting('lock_timeout');
BEGIN
    LOOP
        BEGIN
            PERFORM set_config('lock_timeout', '20ms', true);
            ALTER VIEW elections.v_resultado_circunscripcion ALTER COLUMN eleccion_id DROP DEFAULT;
            ALTER VIEW elections.v_regla_circunscripcion ALTER COLUMN eleccion_id DROP DEFAULT;
            LOCK TABLE elections.eleccion, elections.candidatura, elections.participacion
                IN ACCESS EXCLUSIVE MODE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            intento := intento + 1;
            IF intento >= 600 THEN
                RAISE EXCEPTION 'sin los locks del down de la 178 tras 30 s'
                      USING HINT = 'Espera a que acaben las consultas o cargas largas y repite.';
            END IF;
            PERFORM pg_sleep(0.05);
        END;
    END LOOP;
    PERFORM set_config('lock_timeout', v_lock_timeout, true);
END $$;

-- ── Las vistas de la 158 ─────────────────────────────────────────────────────────────
CREATE OR REPLACE VIEW elections.v_resultado_circunscripcion AS
SELECT v.eleccion_id,
       v.entidad_id,
       v.vuelta,
       v.tier,
       ci.esquema,
       cod.codigo,
       e.nombre,
       ci.escanos        AS escanos_circunscripcion,
       v.partido_id, v.sigla, v.nombre AS partido, v.color_hex,
       v.votos, v.escanos
  FROM elections.v_resultado v
  JOIN elections.circunscripcion ci
    ON ci.eleccion_id = v.eleccion_id AND ci.entidad_id = v.entidad_id AND ci.tier = v.tier
  JOIN geo.entidad e ON e.id = v.entidad_id
  LEFT JOIN LATERAL (
        SELECT c.codigo
          FROM geo.entidad_codigo c
         WHERE c.entidad_id = v.entidad_id AND c.esquema = ci.esquema
         ORDER BY c.primario DESC, upper_inf(c.vigencia) DESC
         LIMIT 1
       ) cod ON true
UNION ALL
SELECT rp.eleccion_id,
       e.id              AS entidad_id,
       1                 AS vuelta,
       1                 AS tier,
       'ine_provincia'   AS esquema,
       p.codigo_ine      AS codigo,
       p.nombre,
       COALESCE(ec.escanos, p.escanos_congreso) AS escanos_circunscripcion,
       rp.partido_id, rp.sigla, rp.nombre AS partido, rp.color_hex,
       rp.votos, rp.escanos
  FROM elections.v_resultado_provincia rp
  JOIN elections.eleccion el
    ON el.id = rp.eleccion_id AND el.jurisdiccion_id = 'ES-CD'
  JOIN geo.provincia p ON p.id = rp.provincia_id
  JOIN geo.entidad e
    ON e.origen_modelo = 'geo.provincia' AND e.codigo_legacy = p.id::text
  LEFT JOIN elections.escanos_circunscripcion ec
    ON ec.provincia_id = p.id AND ec.eleccion_tipo = 'generales'
   AND ec.valid_from <= el.fecha AND (ec.valid_to IS NULL OR el.fecha < ec.valid_to);

COMMENT ON VIEW elections.v_resultado_circunscripcion IS
    'Resultados por circunscripcion para cualquier eleccion: la tabla generica mas el Congreso '
    'espanol por vista (solo ES-CD: Senado, europeas y municipales van por la generica). La magnitud del '
    'Congreso es la de elections.escanos_circunscripcion en la fecha de la eleccion (la vigente si no la hay). '
    'codigo = el codigo de la entidad en el esquema con que se cargo (circunscripcion.esquema).';

CREATE OR REPLACE VIEW elections.v_regla_circunscripcion AS
SELECT ci.eleccion_id,
       ci.entidad_id,
       ci.tier,
       ci.escanos,
       COALESCE(ci.metodo, r.metodo) AS metodo,
       CASE WHEN ci.metodo IS NULL OR ci.metodo = r.metodo THEN r.umbral_pct END AS umbral_pct,
       CASE WHEN ci.metodo IS NULL OR ci.metodo = r.metodo THEN r.umbral_ambito END AS umbral_ambito,
       r.umbral_base,
       r.magnitud_origen,
       ci.votos_por_elector,
       e.jurisdiccion_id
  FROM elections.circunscripcion ci
  JOIN elections.eleccion e ON e.id = ci.eleccion_id
  LEFT JOIN elections.regla_reparto r
    ON r.jurisdiccion_id = e.jurisdiccion_id
   AND e.fecha >= r.vigente_desde
   AND (r.vigente_hasta IS NULL OR e.fecha < r.vigente_hasta)
UNION ALL
SELECT e.id,
       en.id,
       1::smallint,
       COALESCE(ec.escanos, p.escanos_congreso)::smallint,
       r.metodo,
       r.umbral_pct,
       r.umbral_ambito,
       r.umbral_base,
       r.magnitud_origen,
       NULL::smallint,
       e.jurisdiccion_id
  FROM elections.eleccion e
  JOIN geo.provincia p ON p.deleted_at IS NULL
  JOIN geo.entidad en
    ON en.origen_modelo = 'geo.provincia' AND en.codigo_legacy = p.id::text
  LEFT JOIN elections.escanos_circunscripcion ec
    ON ec.provincia_id = p.id AND ec.eleccion_tipo = 'generales'
   AND ec.valid_from <= e.fecha AND (ec.valid_to IS NULL OR e.fecha < ec.valid_to)
  LEFT JOIN elections.regla_reparto r
    ON r.jurisdiccion_id = e.jurisdiccion_id
   AND e.fecha >= r.vigente_desde
   AND (r.vigente_hasta IS NULL OR e.fecha < r.vigente_hasta)
 WHERE e.jurisdiccion_id = 'ES-CD';

COMMENT ON VIEW elections.v_regla_circunscripcion IS
    'Regla efectiva de cada circunscripcion de cada eleccion: metodo (el de la circunscripcion o el de '
    'la jurisdiccion), barrera y magnitud. El Congreso entra por sus provincias, con la magnitud de '
    'elections.escanos_circunscripcion en la fecha de la eleccion (la vigente, escanos_congreso, si no la hay).';

-- ── Las copias del Congreso ──────────────────────────────────────────────────────────
CREATE TEMP TABLE tmp_178_copia ON COMMIT DROP AS
SELECT ci.eleccion_id, ci.entidad_id, ci.tier
  FROM elections.circunscripcion ci
  JOIN geo.entidad en ON en.id = ci.entidad_id AND en.origen_modelo = 'geo.provincia'
 WHERE ci.esquema = 'ine_provincia'
   AND EXISTS (SELECT 1 FROM elections.resultado_provincia rp WHERE rp.eleccion_id = ci.eleccion_id);

DELETE FROM elections.resultado r
 USING tmp_178_copia t
 WHERE r.eleccion_id = t.eleccion_id AND r.entidad_id = t.entidad_id AND r.tier = t.tier;

DELETE FROM elections.circunscripcion ci
 USING tmp_178_copia t
 WHERE ci.eleccion_id = t.eleccion_id AND ci.entidad_id = t.entidad_id AND ci.tier = t.tier;

DROP FUNCTION elections.sincronizar_provincias_genericas(text);

-- ── add_resultado_partition de la 117 y fuera la participación ───────────────────────
CREATE OR REPLACE FUNCTION elections.add_resultado_partition(p_eleccion_id text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    tbl text := 'resultado_' || replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.resultado
             FOR VALUES IN (%L)',
        tbl, p_eleccion_id
    );
END;
$$;

COMMENT ON FUNCTION elections.add_resultado_partition(text) IS
    'Crea la particion dedicada de elections.resultado para una eleccion. Idempotente.';

DROP TABLE elections.participacion;

-- ── candidatura y eleccion como estaban ──────────────────────────────────────────────
ALTER TABLE elections.candidatura DROP COLUMN ambito_entidad_id;

ALTER TABLE elections.eleccion ALTER COLUMN jurisdiccion_id DROP NOT NULL;

COMMENT ON COLUMN elections.eleccion.jurisdiccion_id IS
    'Quien convoca. NULL solo en filas anteriores a la 117 que no sean generales espanolas.';
