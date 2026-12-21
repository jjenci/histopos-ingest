-- Verify de las lindes editoriales (154): precedencia en hist.v_shape, hist.lindes_en,
-- hist.huecos_ohm() y las restricciones del registro.
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
--         < scripts/verify_hist_editorial.sql
-- AUTOSEMBRADO y en una transaccion que acaba en ROLLBACK: siembra tres polities de juguete
-- (cajas en el Atlantico Sur, lejos de cualquier linde real), comprueba y lo deshace todo.
-- No depende de los datos cargados ni escribe nada, asi que vale en dev y en una BD vacia.
--   Alfa:  OHM 1800-1850; OHM 1850-1900 que tapa una editorial 1850-1900; un rechazo
--          1850-1900 que la editorial ya cubre.
--   Beta:  OHM 1800-1850 y un rechazo 1850-1875 que nadie cubre (hueco «rechazo»).
--   Gamma: OHM 1800-1820 y 1830-1900 (hueco «cronologia» 1820-1830).
-- Sale con error (RAISE EXCEPTION) en la primera asercion que falle.

\set ON_ERROR_STOP on

BEGIN;

INSERT INTO public.entities (id, entity_type) VALUES
    ('00000000-0000-4154-a000-000000000001', 'source'),
    ('00000000-0000-4154-a000-0000000000a1', 'polity'),
    ('00000000-0000-4154-a000-0000000000b1', 'polity'),
    ('00000000-0000-4154-a000-0000000000c1', 'polity'),
    ('00000000-0000-4154-a000-0000000000a2', 'territory'),
    ('00000000-0000-4154-a000-0000000000b2', 'territory'),
    ('00000000-0000-4154-a000-0000000000c2', 'territory');
INSERT INTO hist.source (entity_id, source_kind, title, license, raw_source_id, note) VALUES
    ('00000000-0000-4154-a000-000000000001', 'dataset', 'verify OHM', 'CC0-1.0', 'datamaps_editorial', 'verify_hist_editorial');
INSERT INTO hist.assertion (id, source_id, locator, evidence_kind, confidence, note) VALUES
    ('00000000-0000-4154-a000-000000000011', '00000000-0000-4154-a000-000000000001', 'verify', 'known', 'probable', 'verify'),
    ('00000000-0000-4154-a000-000000000012', NULL, 'catalogs/hist_lindes_editoriales.csv', 'reconstructed', 'probable', 'verify');
INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
SELECT i.id, a.id FROM hist.interpretation i
  CROSS JOIN (VALUES ('00000000-0000-4154-a000-000000000011'::uuid),
                     ('00000000-0000-4154-a000-000000000012'::uuid)) a(id)
 WHERE i.is_default;
INSERT INTO hist.polity (entity_id, start_earliest, end_latest, precision, assertion_id) VALUES
    ('00000000-0000-4154-a000-0000000000a1', '1800-01-01', '1900-01-01', 'year', '00000000-0000-4154-a000-000000000011'),
    ('00000000-0000-4154-a000-0000000000b1', '1800-01-01', '1900-01-01', 'year', '00000000-0000-4154-a000-000000000011'),
    ('00000000-0000-4154-a000-0000000000c1', '1800-01-01', '1900-01-01', 'year', '00000000-0000-4154-a000-000000000011');
INSERT INTO hist.entity_name (entity_id, name, lang, name_kind, is_primary, assertion_id) VALUES
    ('00000000-0000-4154-a000-0000000000a1', 'Verify Alfa', 'es', 'common', true, '00000000-0000-4154-a000-000000000011'),
    ('00000000-0000-4154-a000-0000000000b1', 'Verify Beta', 'es', 'common', true, '00000000-0000-4154-a000-000000000011'),
    ('00000000-0000-4154-a000-0000000000c1', 'Verify Gamma', 'es', 'common', true, '00000000-0000-4154-a000-000000000011');
INSERT INTO hist.territory (entity_id, territory_kind, note) VALUES
    ('00000000-0000-4154-a000-0000000000a2', 'country', 'verify'),
    ('00000000-0000-4154-a000-0000000000b2', 'country', 'verify'),
    ('00000000-0000-4154-a000-0000000000c2', 'country', 'verify');
INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest, end_latest, precision, assertion_id)
SELECT p, t, 'sovereign_of', '1800-01-01', '1900-01-01', 'year', '00000000-0000-4154-a000-000000000011'
  FROM (VALUES ('00000000-0000-4154-a000-0000000000a1'::uuid, '00000000-0000-4154-a000-0000000000a2'::uuid),
               ('00000000-0000-4154-a000-0000000000b1', '00000000-0000-4154-a000-0000000000b2'),
               ('00000000-0000-4154-a000-0000000000c1', '00000000-0000-4154-a000-0000000000c2')) x(p, t);
INSERT INTO hist.territory_shape (id, territory_id, geom_core, start_earliest, start_latest, end_earliest, end_latest,
                                  precision, src_ref, assertion_id) VALUES
    ('00000000-0000-4154-a000-0000000000a3', '00000000-0000-4154-a000-0000000000a2',
     ST_Multi(ST_MakeEnvelope(-20, -40, -18, -38, 4326)), '1800-01-01', '1800-01-01', '1850-01-01', '1850-01-01',
     'year', 'ohm_relation:900000001', '00000000-0000-4154-a000-000000000011'),
    ('00000000-0000-4154-a000-0000000000a4', '00000000-0000-4154-a000-0000000000a2',
     ST_Multi(ST_MakeEnvelope(-20, -40, -18.5, -38, 4326)), '1850-01-01', '1850-01-01', '1900-01-01', '1900-01-01',
     'year', 'ohm_relation:900000003', '00000000-0000-4154-a000-000000000011'),
    ('00000000-0000-4154-a000-0000000000a5', '00000000-0000-4154-a000-0000000000a2',
     ST_Multi(ST_MakeEnvelope(-20, -40, -18, -38, 4326)), '1850-01-01', '1850-01-01', '1900-01-01', '1900-01-01',
     'year', 'editorial:verify_alfa', '00000000-0000-4154-a000-000000000012'),
    ('00000000-0000-4154-a000-0000000000b3', '00000000-0000-4154-a000-0000000000b2',
     ST_Multi(ST_MakeEnvelope(-18, -40, -16, -38, 4326)), '1800-01-01', '1800-01-01', '1850-01-01', '1850-01-01',
     'year', 'ohm_relation:900000011', '00000000-0000-4154-a000-000000000011'),
    ('00000000-0000-4154-a000-0000000000c3', '00000000-0000-4154-a000-0000000000c2',
     ST_Multi(ST_MakeEnvelope(-14, -40, -12, -38, 4326)), '1800-01-01', '1800-01-01', '1820-01-01', '1820-01-01',
     'year', 'ohm_relation:900000021', '00000000-0000-4154-a000-000000000011'),
    ('00000000-0000-4154-a000-0000000000c4', '00000000-0000-4154-a000-0000000000c2',
     ST_Multi(ST_MakeEnvelope(-14, -40, -12, -38, 4326)), '1830-01-01', '1830-01-01', '1900-01-01', '1900-01-01',
     'year', 'ohm_relation:900000022', '00000000-0000-4154-a000-000000000011');
INSERT INTO hist.linde_editorial (clave, shape_id, polity_ref, metodo, fuente, licencia_fuente, confianza, nota,
                                  sustituye) VALUES
    ('verify_alfa', '00000000-0000-4154-a000-0000000000a5', 'ohm_relation:900000001', 'cosido',
     'verify', 'CC0-1.0', 'probable', 'verify', '{900000002}');
INSERT INTO hist.ohm_relacion_informe (relation_id, estado, motivo, nombre, tramos, abiertos, hueco_max_grados,
                                       polity_id, start_earliest, end_latest, extension) VALUES
    (900000002, 'rechazada', '1 de 1 tramos outer no cierran', 'Verify Alfa', 1, 1, 0.05,
     '00000000-0000-4154-a000-0000000000a1', '1850-01-01', '1900-01-01', ST_MakeEnvelope(-20, -40, -18, -38, 4326)),
    (900000012, 'rechazada', '1 de 1 tramos outer no cierran', 'Verify Beta', 1, 1, 0.05,
     '00000000-0000-4154-a000-0000000000b1', '1850-01-01', '1875-01-01', ST_MakeEnvelope(-18, -40, -16, -38, 4326))
ON CONFLICT (relation_id) DO NOTHING;

DO $$
DECLARE
    n bigint; r record; ok boolean;
BEGIN
    -- 1. Precedencia: en 1875 Alfa solo tiene la editorial; en 1825, la de OHM.
    SELECT count(*), min(src_ref) INTO r FROM hist.v_shape
     WHERE territory_id = '00000000-0000-4154-a000-0000000000a2' AND possible @> DATE '1875-07-01';
    IF r.count <> 1 OR r.min <> 'editorial:verify_alfa' THEN
        RAISE EXCEPTION 'v_shape en 1875: % lindes (%), se esperaba solo la editorial', r.count, r.min;
    END IF;
    SELECT count(*) INTO n FROM hist.v_shape WHERE id = '00000000-0000-4154-a000-0000000000a4';
    IF n <> 0 THEN RAISE EXCEPTION 'la linde de OHM tapada por la editorial sigue en v_shape'; END IF;
    SELECT count(*) INTO n FROM hist.territory_shape WHERE id = '00000000-0000-4154-a000-0000000000a4';
    IF n <> 1 THEN RAISE EXCEPTION 'la linde de OHM tapada no deberia borrarse de la tabla'; END IF;
    SELECT count(*) INTO n FROM hist.v_shape
     WHERE territory_id = '00000000-0000-4154-a000-0000000000a2' AND possible @> DATE '1825-07-01'
       AND src_ref = 'ohm_relation:900000001';
    IF n <> 1 THEN RAISE EXCEPTION 'v_shape en 1825 no enseña la linde de OHM (la editorial no la toca)'; END IF;
    SELECT fuente, licencia, evidence_kind INTO r FROM hist.v_shape WHERE id = '00000000-0000-4154-a000-0000000000a5';
    IF r.fuente <> 'Editorial' OR r.licencia <> 'editorial' OR r.evidence_kind <> 'reconstructed' THEN
        RAISE EXCEPTION 'la editorial sale como % / % / %', r.fuente, r.licencia, r.evidence_kind;
    END IF;
    RAISE NOTICE 'ok  precedencia de la linde editorial en hist.v_shape';

    -- 2. hist.lindes_en (la regla del mapa y del reparto) elige la editorial.
    SELECT count(*) INTO n FROM hist.lindes_en(DATE '1875-07-01')
     WHERE territory_id = '00000000-0000-4154-a000-0000000000a2'
       AND shape_id = '00000000-0000-4154-a000-0000000000a5';
    IF n <> 1 THEN RAISE EXCEPTION 'hist.lindes_en(1875) no devuelve la editorial de Alfa'; END IF;
    RAISE NOTICE 'ok  hist.lindes_en elige la editorial';

    -- 3. hist.huecos_ohm(): el rechazo sin cubrir y el salto de cronologia estan; lo que la
    --    editorial cubre, no.
    SELECT * INTO r FROM hist.huecos_ohm() WHERE relation_id = 900000012;
    IF NOT FOUND THEN RAISE EXCEPTION 'falta el rechazo 900000012 (Beta) en huecos_ohm'; END IF;
    IF r.tipo <> 'rechazo' OR r.anios NOT BETWEEN 24.9 AND 25.1 OR r.km2_fuente <> 'linde_cercana'
       OR r.zoom_min NOT BETWEEN 0 AND 6 OR r.vecinas < 1 OR r.puntos <= 0 OR r.facilidad <> 1.5 THEN
        RAISE EXCEPTION 'rechazo de Beta mal puntuado: % % años, % km2 (%), zoom %, % vecinas, % puntos',
            r.tipo, r.anios, r.km2, r.km2_fuente, r.zoom_min, r.vecinas, r.puntos;
    END IF;
    SELECT count(*) INTO n FROM hist.huecos_ohm() WHERE relation_id = 900000002;
    IF n <> 0 THEN RAISE EXCEPTION 'el rechazo 900000002 ya lo cubre la editorial y sigue en el backlog'; END IF;
    SELECT count(*) INTO n FROM hist.huecos_ohm()
     WHERE tipo = 'cronologia' AND territory_id = '00000000-0000-4154-a000-0000000000c2'
       AND vigencia = daterange('1820-01-01', '1830-01-01');
    IF n <> 1 THEN RAISE EXCEPTION 'falta el salto de cronologia 1820-1830 de Gamma'; END IF;
    SELECT count(*) INTO n FROM hist.huecos_ohm()
     WHERE territory_id = '00000000-0000-4154-a000-0000000000a2';
    IF n <> 0 THEN RAISE EXCEPTION 'Alfa no deberia tener huecos (la editorial los tapa): %', n; END IF;
    RAISE NOTICE 'ok  hist.huecos_ohm: rechazo, cronologia y lo cubierto';

    -- 4. El registro no admite una editorial sin nota, una licencia no contribuible pendiente,
    --    ni una linde viva sin shape.
    FOR r IN SELECT * FROM (VALUES
        ('sin nota', 'CC0-1.0', 'pendiente', ' ', true),
        ('licencia', 'CC-BY-SA-4.0', 'pendiente', 'n', true),
        ('viva sin linde', 'CC0-1.0', 'pendiente', 'n', false)) v(caso, lic, estado, nota, con_shape)
    LOOP
        ok := false;
        BEGIN
            INSERT INTO hist.linde_editorial (clave, shape_id, polity_ref, metodo, fuente, licencia_fuente,
                                              confianza, nota, ohm_estado)
            VALUES ('verify_mala', CASE WHEN r.con_shape THEN '00000000-0000-4154-a000-0000000000c4'::uuid END,
                    'wikidata:Q1', 'dibujo', 'verify', r.lic, 'probable', r.nota, r.estado);
        EXCEPTION WHEN check_violation THEN ok := true;
        END;
        IF NOT ok THEN RAISE EXCEPTION 'hist.linde_editorial admite una fila mala (%)', r.caso; END IF;
    END LOOP;
    -- Y una linde editorial no se puede borrar sin pasar por su registro.
    ok := false;
    BEGIN
        DELETE FROM hist.territory_shape WHERE id = '00000000-0000-4154-a000-0000000000a5';
    EXCEPTION WHEN foreign_key_violation THEN ok := true;
    END;
    IF NOT ok THEN RAISE EXCEPTION 'se pudo borrar una linde editorial viva sin tocar su registro'; END IF;
    RAISE NOTICE 'ok  restricciones de hist.linde_editorial';
END
$$;

ROLLBACK;
