-- Verify del aislamiento de las fuentes de fronteras con interpretacion propia (160).
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
--         < scripts/verify_fronteras_hist.sql
-- AUTOSEMBRADO y en una transaccion que acaba en ROLLBACK: siembra filas de juguete (cajas en
-- el Atlantico Sur, lejos de cualquier linde real), comprueba y lo deshace todo. Vale en una
-- BD vacia y en una con datos: las secciones 5 y 6 miran tambien los datos reales. No escribe
-- nada, pero `geo.sincronizar_hist_polity()` (seccion 6) tarda y toma bloqueos de escritura
-- sobre geo.entidad*: no lo lances en produccion con la ingesta en marcha. Medido en una copia
-- con 4.139 lindes y 1.559 polities: unos 3,5 min en total, 200 s en esa funcion con la cache fria (en caliente, unos 10 s). Se ejecuta
-- de verdad y no se comprueba por su texto: es lo que escribe el espejo.
-- Sale con error (RAISE EXCEPTION) en la primera asercion que falle; en verde imprime "OK".
--
-- Que comprueba:
--   1. Los seis triggers rechazan una linde que no es de defecto, al insertar y al actualizar,
--      y admiten una que lo es: shape_tierra, reparto_area, reparto_area_pieza, reparto_solape,
--      linde_editorial y geo.entidad_frontera con origen hist.territory_shape.
--   2. Una afirmacion no se comparte entre interpretaciones.
--   3. La de defecto no puede estar aislada, y una fuente copyleft o no comercial no puede
--      dejar de estarlo.
--   4. Las lecturas nuevas no cambian lo que se pinta: v_shape_interp filtrada por la de
--      defecto da las mismas filas que v_shape, y shape_de(defecto, d) las mismas lindes que
--      lindes_en(d), en varias fechas, tambien antes de Cristo.
--   5. Los datos, sean cuales sean: ningun derivado viene de una linde no por defecto; nada de
--      una interpretacion no por defecto toca una polity o un territorio de la de defecto; ni
--      esquemas ni src_ref reservados; toda interpretacion con lindes tiene politica; las
--      equivalencias apuntan a una polity de defecto o a una fusionada con superseded_by.
--   6. geo.sincronizar_hist_polity() no crea entidad, codigo ni frontera para una unidad de
--      una fuente, y si para una polity de defecto.
--   7. Lo que impide duplicar una fuente (indices unicos) y que dos lindes empatadas se elijan
--      siempre igual en shape_de y lindes_en.
-- Los puntos 1 y 3 miran tambien lo que los triggers de los derivados no ven: una linde que
-- se va con sus derivados ya creados y un permiso que se endurece con la interpretacion liberada.

\set ON_ERROR_STOP on

BEGIN;

-- ── Ayudas (mueren con la sesion) ─────────────────────────────────────────────

-- Ejecuta `p_sql` y exige un check_violation cuyo texto contenga `p_patron`. Sin el patron, un
-- CHECK cualquiera de la tabla daria por bueno un trigger que no ha llegado a dispararse.
CREATE FUNCTION pg_temp.rechaza(p_caso text, p_sql text, p_patron text) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v_msg text;
BEGIN
    BEGIN
        EXECUTE p_sql;
    EXCEPTION WHEN check_violation THEN
        GET STACKED DIAGNOSTICS v_msg = MESSAGE_TEXT;
        IF v_msg NOT LIKE '%' || p_patron || '%' THEN
            RAISE EXCEPTION '%: se rechaza, pero por otro motivo: %', p_caso, v_msg;
        END IF;
        RETURN;
    END;
    RAISE EXCEPTION '%: se admite y no deberia', p_caso;
END
$$;

-- Lo que debe dar cero filas. Dice cuantas y un ejemplo.
CREATE FUNCTION pg_temp.ninguna(p_caso text, p_sql text) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v_n bigint;
    v_ej text;
BEGIN
    EXECUTE format('SELECT count(*), min(x::text) FROM (%s) x', p_sql) INTO v_n, v_ej;
    IF v_n <> 0 THEN
        RAISE EXCEPTION '%: % filas, p. ej. %', p_caso, v_n, v_ej;
    END IF;
END
$$;

-- ── Juguetes ──────────────────────────────────────────────────────────────────
--   D1, D2, D3: lindes de la interpretacion por defecto (D2 antes de Cristo).
--   U1, U2: lindes de una unidad de cliopatria; H1: de historical_basemaps.

INSERT INTO public.entities (id, entity_type) VALUES
    ('00000000-0000-4159-a000-000000000001', 'source'),
    ('00000000-0000-4159-a000-0000000000a1', 'polity'),
    ('00000000-0000-4159-a000-0000000000a2', 'territory'),
    ('00000000-0000-4159-a000-0000000000c1', 'polity'),
    ('00000000-0000-4159-a000-0000000000c2', 'territory'),
    ('00000000-0000-4159-a000-0000000000d1', 'polity'),
    ('00000000-0000-4159-a000-0000000000d2', 'territory'),
    ('00000000-0000-4159-a000-0000000000f1', 'territorio');
INSERT INTO hist.source (entity_id, source_kind, title, license, raw_source_id, note) VALUES
    ('00000000-0000-4159-a000-000000000001', 'dataset', 'verify fronteras', 'CC0-1.0', 'datamaps_editorial', 'verify_fronteras_hist');
INSERT INTO hist.assertion (id, source_id, locator, note) VALUES
    ('00000000-0000-4159-a000-000000000011', '00000000-0000-4159-a000-000000000001', 'verify defecto', 'verify'),
    ('00000000-0000-4159-a000-000000000012', '00000000-0000-4159-a000-000000000001', 'verify cliopatria', 'verify'),
    ('00000000-0000-4159-a000-000000000013', '00000000-0000-4159-a000-000000000001', 'verify hbm', 'verify');
INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
SELECT id, '00000000-0000-4159-a000-000000000011'::uuid FROM hist.interpretation WHERE is_default
UNION ALL
SELECT id, '00000000-0000-4159-a000-000000000012'::uuid FROM hist.interpretation WHERE key = 'cliopatria'
UNION ALL
SELECT id, '00000000-0000-4159-a000-000000000013'::uuid FROM hist.interpretation WHERE key = 'historical_basemaps';

INSERT INTO hist.polity (entity_id, polity_kind, start_earliest, end_latest, precision, assertion_id) VALUES
    ('00000000-0000-4159-a000-0000000000a1', 'state', '0500-01-01 BC', '1900-01-01', 'year', '00000000-0000-4159-a000-000000000011'),
    ('00000000-0000-4159-a000-0000000000c1', 'dataset_unit', '1800-01-01', '1900-01-01', 'year', '00000000-0000-4159-a000-000000000012'),
    ('00000000-0000-4159-a000-0000000000d1', 'dataset_unit', '1800-01-01', '1900-01-01', 'year', '00000000-0000-4159-a000-000000000013');
INSERT INTO hist.entity_name (entity_id, name, lang, name_kind, is_primary, assertion_id) VALUES
    ('00000000-0000-4159-a000-0000000000a1', 'Verify Defecto', 'es', 'common', true, '00000000-0000-4159-a000-000000000011'),
    ('00000000-0000-4159-a000-0000000000c1', 'Verify Unidad', 'en', 'common', true, '00000000-0000-4159-a000-000000000012'),
    ('00000000-0000-4159-a000-0000000000d1', 'Verify Instantanea', 'en', 'common', true, '00000000-0000-4159-a000-000000000013');
INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id) VALUES
    ('00000000-0000-4159-a000-0000000000a1', 'wikidata', 'Q900159001', true, '00000000-0000-4159-a000-000000000011'),
    ('00000000-0000-4159-a000-0000000000c1', 'cliopatria', 'verify unidad', true, '00000000-0000-4159-a000-000000000012'),
    ('00000000-0000-4159-a000-0000000000c1', 'wikidata_fuente', 'Q900159001', false, '00000000-0000-4159-a000-000000000012'),
    ('00000000-0000-4159-a000-0000000000d1', 'hbm_name', 'verify instantanea', true, '00000000-0000-4159-a000-000000000013');
INSERT INTO hist.territory (entity_id, territory_kind, note) VALUES
    ('00000000-0000-4159-a000-0000000000a2', 'country', 'verify'),
    ('00000000-0000-4159-a000-0000000000c2', 'country', 'verify'),
    ('00000000-0000-4159-a000-0000000000d2', 'country', 'verify');
INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest, end_latest, precision, assertion_id) VALUES
    ('00000000-0000-4159-a000-0000000000a1', '00000000-0000-4159-a000-0000000000a2', 'sovereign_of', '0500-01-01 BC', '1900-01-01', 'year', '00000000-0000-4159-a000-000000000011'),
    ('00000000-0000-4159-a000-0000000000c1', '00000000-0000-4159-a000-0000000000c2', 'sovereign_of', '1800-01-01', '1900-01-01', 'year', '00000000-0000-4159-a000-000000000012'),
    ('00000000-0000-4159-a000-0000000000d1', '00000000-0000-4159-a000-0000000000d2', 'sovereign_of', '1800-01-01', '1900-01-01', 'year', '00000000-0000-4159-a000-000000000013');
INSERT INTO hist.territory_shape (id, territory_id, geom_core, start_earliest, start_latest, end_earliest, end_latest,
                                  precision, src_ref, assertion_id) VALUES
    -- Los uuid van en este orden a proposito: reparto_solape exige shape_a < shape_b.
    ('00000000-0000-4159-a000-0000000000a3', '00000000-0000-4159-a000-0000000000a2',
     ST_Multi(ST_MakeEnvelope(-20, -40, -18, -38, 4326)), '1800-01-01', '1800-01-01', '1900-01-01', '1900-01-01',
     'year', 'ohm_relation:900159001', '00000000-0000-4159-a000-000000000011'),
    ('00000000-0000-4159-a000-0000000000a4', '00000000-0000-4159-a000-0000000000a2',
     ST_Multi(ST_MakeEnvelope(-20, -40, -19, -38, 4326)), '0500-01-01 BC', '0500-01-01 BC', '0100-01-01 BC', '0100-01-01 BC',
     'year', 'ohm_relation:900159002', '00000000-0000-4159-a000-000000000011'),
    ('00000000-0000-4159-a000-0000000000c3', '00000000-0000-4159-a000-0000000000c2',
     ST_Multi(ST_MakeEnvelope(-16, -40, -14, -38, 4326)), '1800-01-01', '1800-01-01', '1900-01-01', '1900-01-01',
     'year', 'cliopatria:verify:1', '00000000-0000-4159-a000-000000000012'),
    ('00000000-0000-4159-a000-0000000000c4', '00000000-0000-4159-a000-0000000000c2',
     ST_Multi(ST_MakeEnvelope(-16, -40, -15, -38, 4326)), '1700-01-01', '1700-01-01', '1800-01-01', '1800-01-01',
     'year', 'cliopatria:verify:2', '00000000-0000-4159-a000-000000000012'),
    ('00000000-0000-4159-a000-0000000000d3', '00000000-0000-4159-a000-0000000000d2',
     ST_Multi(ST_MakeEnvelope(-14, -40, -12, -38, 4326)), '1800-01-01', '1800-01-01', '1801-01-01', '1801-01-01',
     'year', 'hbm:verify:1800', '00000000-0000-4159-a000-000000000013'),
    ('00000000-0000-4159-a000-0000000000e1', '00000000-0000-4159-a000-0000000000a2',
     ST_Multi(ST_MakeEnvelope(-20, -40, -19.5, -38, 4326)), '1000-01-01', '1000-01-01', '1100-01-01', '1100-01-01',
     'year', 'ohm_relation:900159003', '00000000-0000-4159-a000-000000000011');

-- Lo que hace falta para que los derivados de una linde de defecto tengan a donde apuntar.
INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy) VALUES
    ('00000000-0000-4159-a000-0000000000f1', 'territorio', 'Verify pais', 'verify', 'verify');
CREATE TEMP TABLE verify_ent ON COMMIT DROP AS
    SELECT id FROM geo.entidad WHERE origen_modelo = 'verify' AND codigo_legacy = 'verify';
INSERT INTO hist.reparto_pieza (nivel, pieza, pais_entidad_id, area_km2)
SELECT 'verify', 'verify', id, 1 FROM verify_ent;

-- ── 1. Los seis triggers ──────────────────────────────────────────────────────

DO $$
DECLARE
    d1 CONSTANT text := '''00000000-0000-4159-a000-0000000000a3''';
    d2 CONSTANT text := '''00000000-0000-4159-a000-0000000000a4''';
    d3 CONSTANT text := '''00000000-0000-4159-a000-0000000000e1''';
    u1 CONSTANT text := '''00000000-0000-4159-a000-0000000000c3''';
    u2 CONSTANT text := '''00000000-0000-4159-a000-0000000000c4''';
    h1 CONSTANT text := '''00000000-0000-4159-a000-0000000000d3''';
    m  CONSTANT text := 'solo admite lindes de la interpretacion por defecto';
    ent bigint;
    geom CONSTANT text := 'ST_Multi(ST_MakeEnvelope(-20, -40, -19, -39, 4326))';
    ed CONSTANT text := $sql$INSERT INTO hist.linde_editorial (clave, shape_id, polity_ref, metodo, fuente, licencia_fuente, confianza, nota)
                             VALUES (%L, %s, 'wikidata:Q900159001', 'dibujo', 'verify', 'CC0-1.0', 'probable', 'verify')$sql$;
    ef CONSTANT text := $sql$INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, origen_modelo, origen_id)
                             VALUES (%s, 'verify', %s, 'hist.territory_shape', %s)$sql$;
BEGIN
    SELECT id INTO ent FROM verify_ent;

    -- Una linde de defecto entra en todos: si no, los rechazos de abajo no probarian nada.
    EXECUTE format('INSERT INTO hist.shape_tierra (shape_id, geom) VALUES (%s, %s)', d1, geom);
    EXECUTE format('INSERT INTO hist.reparto_area (shape_id, pais_entidad_id, area_km2) VALUES (%s, %s, 1)', d1, ent);
    EXECUTE format($sql$INSERT INTO hist.reparto_area_pieza (shape_id, nivel, pieza, area_km2) VALUES (%s, 'verify', 'verify', 1)$sql$, d1);
    EXECUTE format('INSERT INTO hist.reparto_solape (shape_a, shape_b, pais_entidad_id, area_km2) VALUES (%s, %s, %s, 1)', d1, d2, ent);
    EXECUTE format(ed, 'verify_defecto', d1);
    EXECUTE format(ef, ent, geom, d1);

    -- Al insertar, con una linde de cada fuente.
    PERFORM pg_temp.rechaza('shape_tierra', format('INSERT INTO hist.shape_tierra (shape_id, geom) VALUES (%s, %s)', u1, geom), m);
    PERFORM pg_temp.rechaza('shape_tierra (hbm)', format('INSERT INTO hist.shape_tierra (shape_id, geom) VALUES (%s, %s)', h1, geom), m);
    PERFORM pg_temp.rechaza('reparto_area', format('INSERT INTO hist.reparto_area (shape_id, pais_entidad_id, area_km2) VALUES (%s, %s, 1)', u1, ent), m);
    PERFORM pg_temp.rechaza('reparto_area_pieza', format($sql$INSERT INTO hist.reparto_area_pieza (shape_id, nivel, pieza, area_km2) VALUES (%s, 'verify', 'verify', 1)$sql$, u1), m);
    -- reparto_solape mira las dos columnas: a < b en los tres casos.
    PERFORM pg_temp.rechaza('reparto_solape (b)', format('INSERT INTO hist.reparto_solape (shape_a, shape_b, pais_entidad_id, area_km2) VALUES (%s, %s, %s, 1)', d1, u1, ent), m);
    PERFORM pg_temp.rechaza('reparto_solape (a)', format('INSERT INTO hist.reparto_solape (shape_a, shape_b, pais_entidad_id, area_km2) VALUES (%s, %s, %s, 1)', u1, d3, ent), m);
    PERFORM pg_temp.rechaza('reparto_solape (las dos)', format('INSERT INTO hist.reparto_solape (shape_a, shape_b, pais_entidad_id, area_km2) VALUES (%s, %s, %s, 1)', u1, u2, ent), m);
    PERFORM pg_temp.rechaza('linde_editorial', format(ed, 'verify_fuente', u1), m);
    PERFORM pg_temp.rechaza('entidad_frontera', format(ef, ent, geom, u1), m);

    -- Al actualizar: mover a una fila ya admitida.
    PERFORM pg_temp.rechaza('shape_tierra UPDATE', format('UPDATE hist.shape_tierra SET shape_id = %s WHERE shape_id = %s', u1, d1), m);
    PERFORM pg_temp.rechaza('reparto_area UPDATE', format('UPDATE hist.reparto_area SET shape_id = %s WHERE shape_id = %s', u1, d1), m);
    PERFORM pg_temp.rechaza('reparto_area_pieza UPDATE', format('UPDATE hist.reparto_area_pieza SET shape_id = %s WHERE shape_id = %s', u1, d1), m);
    PERFORM pg_temp.rechaza('reparto_solape UPDATE', format('UPDATE hist.reparto_solape SET shape_b = %s WHERE shape_a = %s', u1, d1), m);
    PERFORM pg_temp.rechaza('linde_editorial UPDATE', format('UPDATE hist.linde_editorial SET shape_id = %s WHERE shape_id = %s', u1, d1), m);
    PERFORM pg_temp.rechaza('entidad_frontera UPDATE', format('UPDATE geo.entidad_frontera SET origen_id = %s WHERE origen_id = %s', u1, d1), m);

    -- Y por el otro lado: la linde no se va de la de defecto con sus derivados ya creados. Sin
    -- derivados (d3) si se puede; esa vuelve a su sitio para lo que sigue.
    PERFORM pg_temp.rechaza('una linde con derivados cambia de interpretacion',
        format($sql$UPDATE hist.territory_shape SET assertion_id = '00000000-0000-4159-a000-000000000012' WHERE id = %s$sql$, d1),
        'tiene derivados');
    EXECUTE format($sql$UPDATE hist.territory_shape SET assertion_id = '00000000-0000-4159-a000-000000000012' WHERE id = %s$sql$, d3);
    EXECUTE format($sql$UPDATE hist.territory_shape SET assertion_id = '00000000-0000-4159-a000-000000000011' WHERE id = %s$sql$, d3);

    -- entidad_frontera solo mira las de origen hist.territory_shape.
    EXECUTE format($sql$INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, origen_modelo, origen_id)
                        VALUES (%s, 'verify', %s, 'otro_modelo', 'verify')$sql$, ent, geom);
    RAISE NOTICE 'ok  1. los seis triggers rechazan una linde que no es de defecto';
END
$$;

-- ── 2. Una afirmacion no se comparte ──────────────────────────────────────────

DO $$
DECLARE
    m CONSTANT text := 'no se comparte';
    ins CONSTANT text := $sql$INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                              SELECT id, %L FROM hist.interpretation WHERE %s$sql$;
    a_def CONSTANT text := '00000000-0000-4159-a000-000000000011';
    a_cli CONSTANT text := '00000000-0000-4159-a000-000000000012';
BEGIN
    PERFORM pg_temp.rechaza('de una fuente a otra', format(ins, a_cli, $w$key = 'cshapes_2_0'$w$), m);
    PERFORM pg_temp.rechaza('de una fuente a la de defecto', format(ins, a_cli, 'is_default'), m);
    PERFORM pg_temp.rechaza('de la de defecto a una fuente', format(ins, a_def, $w$key = 'cliopatria'$w$), m);
    PERFORM pg_temp.rechaza('moverla a otra por UPDATE',
        format($sql$UPDATE hist.interpretation_assertion
                       SET interpretation_id = (SELECT id FROM hist.interpretation WHERE key = 'cshapes_2_0')
                     WHERE assertion_id = %L$sql$, a_cli), m);
    RAISE NOTICE 'ok  2. una afirmacion no se comparte entre interpretaciones';
END
$$;

-- ── 3. Politica de licencia ───────────────────────────────────────────────────

DO $$
DECLARE
    r record;
BEGIN
    PERFORM pg_temp.rechaza('la de defecto con politica aislada',
        $sql$INSERT INTO hist.interpretacion_fuente (interpretation_id, raw_source_id, licencia_spdx, licencia_url,
                                                     origen_url, aislada, atribucion)
             SELECT id, 'cliopatria', 'CC0-1.0', 'https://example.org', 'https://example.org', true, 'verify'
               FROM hist.interpretation WHERE is_default$sql$,
        'no puede estar aislada');
    PERFORM pg_temp.rechaza('una aislada no puede pasar a ser la de defecto',
        $sql$UPDATE hist.interpretation SET is_default = true WHERE key = 'cshapes_2_0'$sql$,
        'no puede ser la de defecto');
    FOR r IN SELECT i.key
               FROM hist.interpretacion_fuente f
               JOIN hist.interpretation i ON i.id = f.interpretation_id
               JOIN raw.raw_sources s ON s.source_id = f.raw_source_id
              WHERE s.comercial IS NOT TRUE OR s.copyleft IS NOT FALSE
    LOOP
        PERFORM pg_temp.rechaza(r.key || ' deja de estar aislada',
            format($sql$UPDATE hist.interpretacion_fuente SET aislada = false
                         WHERE interpretation_id = (SELECT id FROM hist.interpretation WHERE key = %L)$sql$, r.key),
            'tiene que estar aislada');
    END LOOP;
    -- Las dos con licencia restrictiva, por su nombre: que el bucle no pase de largo sin mirarlas.
    IF (SELECT count(*) FROM hist.v_interpretacion_licencia
         WHERE interpretacion IN ('historical_basemaps', 'cshapes_2_0') AND no_comercial AND aislada) <> 2 THEN
        RAISE EXCEPTION 'historical_basemaps y cshapes_2_0 tienen que ser no comerciales y aisladas';
    END IF;
    -- Lo que la licencia permite mezclar, si se puede liberar. Se deshace al salir.
    UPDATE hist.interpretacion_fuente SET aislada = false
     WHERE interpretation_id = (SELECT id FROM hist.interpretation WHERE key = 'cliopatria');
    -- Liberada, sus permisos no se pueden endurecer desde el catalogo.
    PERFORM pg_temp.rechaza('la fuente de una interpretacion liberada pasa a no comercial',
        $sql$UPDATE raw.raw_sources SET comercial = false WHERE source_id = 'cliopatria'$sql$,
        'no esta aislada');
    PERFORM pg_temp.rechaza('la fuente de una interpretacion liberada pasa a copyleft',
        $sql$UPDATE raw.raw_sources SET copyleft = true WHERE source_id = 'cliopatria'$sql$,
        'no esta aislada');
    UPDATE hist.interpretacion_fuente SET aislada = true
     WHERE interpretation_id = (SELECT id FROM hist.interpretation WHERE key = 'cliopatria');
    -- Aislada, si.
    UPDATE raw.raw_sources SET comercial = false WHERE source_id = 'cliopatria';
    UPDATE raw.raw_sources SET comercial = true WHERE source_id = 'cliopatria';
    RAISE NOTICE 'ok  3. la de defecto no se aisla y lo restrictivo no se libera';
END
$$;

-- ── 4. Las lecturas nuevas no cambian lo que se pinta ─────────────────────────

DO $$
DECLARE
    v_def text;
    v_d date;
    v_n bigint;
BEGIN
    SELECT key INTO v_def FROM hist.interpretation WHERE is_default;

    -- v_shape_interp, en las dos direcciones.
    PERFORM pg_temp.ninguna('v_shape menos v_shape_interp', format($sql$
        SELECT id, territory_id, src_ref, possible, fuente, licencia, evidence_kind, confidence FROM hist.v_shape
        EXCEPT
        SELECT id, territory_id, src_ref, possible, fuente, licencia, evidence_kind, confidence
          FROM hist.v_shape_interp WHERE interpretacion = %L$sql$, v_def));
    PERFORM pg_temp.ninguna('v_shape_interp menos v_shape', format($sql$
        SELECT id, territory_id, src_ref, possible, fuente, licencia, evidence_kind, confidence
          FROM hist.v_shape_interp WHERE interpretacion = %L
        EXCEPT
        SELECT id, territory_id, src_ref, possible, fuente, licencia, evidence_kind, confidence FROM hist.v_shape$sql$, v_def));
    SELECT count(*) INTO v_n FROM hist.v_shape_interp WHERE interpretacion = v_def;
    IF v_n <> (SELECT count(*) FROM hist.v_shape) THEN
        RAISE EXCEPTION 'v_shape_interp(%) da % filas y v_shape %', v_def, v_n, (SELECT count(*) FROM hist.v_shape);
    END IF;
    -- Los juguetes: la de defecto se ve en las dos; la de una fuente, en ninguna de defecto.
    IF NOT EXISTS (SELECT 1 FROM hist.v_shape WHERE id = '00000000-0000-4159-a000-0000000000a3')
       OR EXISTS (SELECT 1 FROM hist.v_shape WHERE id = '00000000-0000-4159-a000-0000000000c3')
       OR EXISTS (SELECT 1 FROM hist.v_shape_base WHERE id = '00000000-0000-4159-a000-0000000000c3')
       OR EXISTS (SELECT 1 FROM hist.v_polity WHERE entity_id = '00000000-0000-4159-a000-0000000000c1')
       OR NOT EXISTS (SELECT 1 FROM hist.v_shape_interp WHERE id = '00000000-0000-4159-a000-0000000000c3'
                                                          AND interpretacion = 'cliopatria')
       OR EXISTS (SELECT 1 FROM hist.v_shape_interp WHERE id = '00000000-0000-4159-a000-0000000000c3'
                                                      AND interpretacion <> 'cliopatria') THEN
        RAISE EXCEPTION 'una linde de juguete sale donde no debe (o no sale donde debe)';
    END IF;

    -- shape_de(defecto, d) = lindes_en(d): misma linde, mismo soberano y mismo nombre.
    FOREACH v_d IN ARRAY ARRAY[DATE '0200-07-01 BC', DATE '0001-07-01', DATE '1050-07-01',
                               DATE '1492-07-01', DATE '1850-07-01', DATE '1936-07-01',
                               DATE '2000-07-01', current_date]
    LOOP
        PERFORM pg_temp.ninguna(format('lindes_en menos shape_de en %s', v_d), format($sql$
            SELECT shape_id, territory_id, polity_id, nombre FROM hist.lindes_en(%1$L) l
             WHERE EXISTS (SELECT 1 FROM hist.v_name n WHERE n.entity_id = l.polity_id)
            EXCEPT
            SELECT shape_id, territory_id, polity_id, nombre FROM hist.shape_de(%2$L, %1$L)$sql$, v_d, v_def));
        PERFORM pg_temp.ninguna(format('shape_de menos lindes_en en %s', v_d), format($sql$
            SELECT shape_id, territory_id, polity_id FROM hist.shape_de(%2$L, %1$L)
            EXCEPT
            SELECT shape_id, territory_id, polity_id FROM hist.lindes_en(%1$L)$sql$, v_d, v_def));
    END LOOP;
    -- Que no salga bien porque no hay nada: los juguetes estan en esas fechas.
    IF (SELECT count(*) FROM hist.shape_de(v_def, DATE '0200-07-01 BC')
         WHERE shape_id = '00000000-0000-4159-a000-0000000000a4') <> 1
       OR (SELECT count(*) FROM hist.shape_de(v_def, DATE '1850-07-01')
            WHERE shape_id = '00000000-0000-4159-a000-0000000000a3') <> 1
       OR (SELECT count(*) FROM hist.lindes_en(DATE '0200-07-01 BC')
            WHERE shape_id = '00000000-0000-4159-a000-0000000000a4') <> 1 THEN
        RAISE EXCEPTION 'shape_de/lindes_en no devuelven las lindes de juguete de defecto';
    END IF;
    -- Una interpretacion no ve nunca a otra, e instantanea elige la anterior o igual.
    IF EXISTS (SELECT 1 FROM hist.shape_de('cliopatria', DATE '1850-07-01')
                WHERE shape_id IN ('00000000-0000-4159-a000-0000000000a3', '00000000-0000-4159-a000-0000000000d3'))
       OR NOT EXISTS (SELECT 1 FROM hist.shape_de('cliopatria', DATE '1850-07-01')
                       WHERE shape_id = '00000000-0000-4159-a000-0000000000c3') THEN
        RAISE EXCEPTION 'hist.shape_de(cliopatria) mezcla interpretaciones';
    END IF;
    IF hist.instantanea_en('historical_basemaps', DATE '1800-06-01') IS DISTINCT FROM DATE '1800-01-01'
       OR hist.instantanea_en('historical_basemaps', DATE '1799-12-31') >= DATE '1800-01-01'
       OR (SELECT fecha_efectiva FROM hist.shape_de('historical_basemaps', DATE '1800-06-01')
            WHERE shape_id = '00000000-0000-4159-a000-0000000000d3') IS DISTINCT FROM DATE '1800-01-01' THEN
        RAISE EXCEPTION 'hist.instantanea_en no elige la instantanea anterior o igual';
    END IF;
    IF hist.instantanea_en('cliopatria', DATE '1850-07-01') <> DATE '1850-07-01' THEN
        RAISE EXCEPTION 'hist.instantanea_en cambia la fecha de una fuente de intervalos';
    END IF;
    RAISE NOTICE 'ok  4. v_shape_interp = v_shape y shape_de = lindes_en en la de defecto';
END
$$;

-- ── 5. Los datos reales ───────────────────────────────────────────────────────
--
-- Sin filtrar los juguetes: pasan las mismas reglas que todo lo demas.

CREATE TEMP TABLE v_lindes_ajenas ON COMMIT DROP AS
SELECT s.id, s.territory_id, s.src_ref, i.key AS interpretacion
  FROM hist.territory_shape s
  JOIN hist.interpretation_assertion ia ON ia.assertion_id = s.assertion_id
  JOIN hist.interpretation i ON i.id = ia.interpretation_id AND NOT i.is_default;
CREATE UNIQUE INDEX ON v_lindes_ajenas (id);
CREATE TEMP TABLE v_polities_defecto ON COMMIT DROP AS SELECT entity_id FROM hist.v_polity;
CREATE UNIQUE INDEX ON v_polities_defecto (entity_id);
CREATE TEMP TABLE v_territorios_defecto ON COMMIT DROP AS
SELECT territory_id FROM hist.v_tie UNION SELECT territory_id FROM hist.v_shape_base;
CREATE UNIQUE INDEX ON v_territorios_defecto (territory_id);

DO $$
BEGIN
    -- Derivados.
    PERFORM pg_temp.ninguna('geo.entidad_frontera viene de una linde no por defecto',
        $sql$SELECT f.origen_id FROM geo.entidad_frontera f JOIN v_lindes_ajenas a ON a.id::text = f.origen_id
              WHERE f.origen_modelo = 'hist.territory_shape'$sql$);
    PERFORM pg_temp.ninguna('hist.shape_tierra',
        'SELECT t.shape_id FROM hist.shape_tierra t JOIN v_lindes_ajenas a ON a.id = t.shape_id');
    PERFORM pg_temp.ninguna('hist.reparto_area',
        'SELECT t.shape_id FROM hist.reparto_area t JOIN v_lindes_ajenas a ON a.id = t.shape_id');
    PERFORM pg_temp.ninguna('hist.reparto_area_pieza',
        'SELECT t.shape_id FROM hist.reparto_area_pieza t JOIN v_lindes_ajenas a ON a.id = t.shape_id');
    PERFORM pg_temp.ninguna('hist.reparto_solape',
        'SELECT t.shape_a FROM hist.reparto_solape t JOIN v_lindes_ajenas a ON a.id IN (t.shape_a, t.shape_b)');
    PERFORM pg_temp.ninguna('hist.linde_editorial',
        'SELECT t.clave FROM hist.linde_editorial t JOIN v_lindes_ajenas a ON a.id = t.shape_id');

    -- Nada de otra interpretacion toca una polity o un territorio de la de defecto.
    PERFORM pg_temp.ninguna('un nombre de otra interpretacion sobre una polity de defecto',
        $sql$SELECT n.id FROM hist.v_name_interp n JOIN hist.interpretation i ON i.key = n.interpretacion AND NOT i.is_default
               JOIN v_polities_defecto p ON p.entity_id = n.entity_id$sql$);
    PERFORM pg_temp.ninguna('un codigo de otra interpretacion sobre una polity de defecto',
        $sql$SELECT n.id FROM hist.v_entity_code_interp n JOIN hist.interpretation i ON i.key = n.interpretacion AND NOT i.is_default
               JOIN v_polities_defecto p ON p.entity_id = n.entity_id$sql$);
    PERFORM pg_temp.ninguna('un vinculo de otra interpretacion sobre una polity de defecto',
        $sql$SELECT t.id FROM hist.v_tie_interp t JOIN hist.interpretation i ON i.key = t.interpretacion AND NOT i.is_default
               JOIN v_polities_defecto p ON p.entity_id IN (t.subject_id, t.via_polity_id)$sql$);
    PERFORM pg_temp.ninguna('un vinculo de otra interpretacion sobre un territorio de defecto',
        $sql$SELECT t.id FROM hist.v_tie_interp t JOIN hist.interpretation i ON i.key = t.interpretacion AND NOT i.is_default
               JOIN v_territorios_defecto d ON d.territory_id = t.territory_id$sql$);
    PERFORM pg_temp.ninguna('una linde de otra interpretacion sobre un territorio de defecto',
        'SELECT a.id FROM v_lindes_ajenas a JOIN v_territorios_defecto d ON d.territory_id = a.territory_id');
    PERFORM pg_temp.ninguna('un vinculo de defecto apunta a una polity de otra interpretacion',
        $sql$SELECT t.id FROM hist.v_tie t JOIN hist.polity p ON p.entity_id = t.subject_id
               LEFT JOIN v_polities_defecto d ON d.entity_id = p.entity_id WHERE d.entity_id IS NULL$sql$);
    PERFORM pg_temp.ninguna('un territorio compartido entre dos interpretaciones',
        $sql$SELECT territory_id FROM hist.v_tie_interp GROUP BY territory_id
              HAVING count(DISTINCT interpretacion) > 1$sql$);
    -- Las relaciones de una FUENTE, tampoco. `ohm_indicios` no es una fuente con politica: sus
    -- etiquetas colony_of/dependency_of son justo relaciones entre polities de OHM.
    PERFORM pg_temp.ninguna('una relacion de una fuente toca una polity de defecto',
        $sql$SELECT r.id FROM hist.relation r
               JOIN hist.interpretation_assertion ia ON ia.assertion_id = r.assertion_id
               JOIN hist.interpretacion_fuente f ON f.interpretation_id = ia.interpretation_id
               JOIN v_polities_defecto p ON p.entity_id IN (r.subject_id, r.object_id)$sql$);

    -- Ni esquemas ni src_ref reservados (hist_fuentes.ESQUEMAS_PROHIBIDOS y SRC_REF_PROHIBIDOS).
    PERFORM pg_temp.ninguna('otra interpretacion usa un esquema reservado',
        $sql$SELECT n.scheme, n.code FROM hist.v_entity_code_interp n
               JOIN hist.interpretation i ON i.key = n.interpretacion AND NOT i.is_default
              WHERE n.scheme IN ('wikidata', 'ohm_relation', 'superseded_by', 'iso_3166_1_alpha2',
                                 'iso_3166_1_alpha3', 'iso_3166_3', 'hist_polity', 'hist_territory')$sql$);
    PERFORM pg_temp.ninguna('otra interpretacion usa un src_ref reservado',
        $sql$SELECT src_ref FROM v_lindes_ajenas
              WHERE src_ref LIKE 'ohm_relation:%' OR src_ref LIKE 'ohm:relation/%' OR src_ref LIKE 'editorial:%'$sql$);

    -- Toda interpretacion con lindes que no sea la de defecto tiene politica de licencia.
    PERFORM pg_temp.ninguna('interpretacion con lindes y sin politica',
        $sql$SELECT DISTINCT a.interpretacion FROM v_lindes_ajenas a
               JOIN hist.interpretation i ON i.key = a.interpretacion
               LEFT JOIN hist.interpretacion_fuente f ON f.interpretation_id = i.id
              WHERE f.interpretation_id IS NULL$sql$);

    -- Nada que la licencia no permita mezclar anda suelto, aunque el permiso haya cambiado
    -- despues en raw.raw_sources (eso no lo ve el trigger de la politica).
    PERFORM pg_temp.ninguna('interpretacion no aislada con licencia restrictiva',
        $sql$SELECT interpretacion FROM hist.v_interpretacion_licencia
              WHERE NOT aislada AND (comercial IS NOT TRUE OR copyleft IS NOT FALSE)$sql$);
    PERFORM pg_temp.ninguna('la interpretacion por defecto tiene politica de fuente aislada',
        $sql$SELECT interpretacion FROM hist.v_interpretacion_licencia WHERE is_default AND aislada$sql$);

    -- Las equivalencias.
    PERFORM pg_temp.ninguna('equivalencia a algo que no es una polity de defecto ni una fusionada',
        $sql$SELECT q.id FROM hist.equivalencia q
               LEFT JOIN v_polities_defecto p ON p.entity_id = q.destino_id
              WHERE p.entity_id IS NULL
                AND NOT EXISTS (SELECT 1 FROM hist.entity_code c
                                 WHERE c.entity_id = q.destino_id AND c.scheme = 'superseded_by')$sql$);
    PERFORM pg_temp.ninguna('equivalencia cuya unidad no es de su interpretacion',
        $sql$SELECT q.id FROM hist.equivalencia q
               JOIN hist.polity u ON u.entity_id = q.polity_id
              WHERE NOT EXISTS (SELECT 1 FROM hist.interpretation_assertion ia
                                 WHERE ia.assertion_id = u.assertion_id
                                   AND ia.interpretation_id = q.interpretation_id)$sql$);
    PERFORM pg_temp.ninguna('equivalencia desde la interpretacion por defecto',
        $sql$SELECT q.id FROM hist.equivalencia q
               JOIN hist.interpretation i ON i.id = q.interpretation_id AND i.is_default$sql$);

    -- El registro de hist.equivalencia, con los juguetes: su trigger guarda lo mismo.
    INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id, relacion, metodo, evidencia, assertion_id)
    SELECT i.id, '00000000-0000-4159-a000-0000000000c1', '00000000-0000-4159-a000-0000000000a1',
           'misma', 'revision_humana', 'verify', '00000000-0000-4159-a000-000000000012'
      FROM hist.interpretation i WHERE i.key = 'cliopatria';
    PERFORM pg_temp.rechaza('equivalencia a una unidad de otra fuente',
        $sql$INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id, relacion, metodo, evidencia, assertion_id)
             SELECT i.id, '00000000-0000-4159-a000-0000000000c1', '00000000-0000-4159-a000-0000000000d1',
                    'misma', 'revision_humana', 'verify', '00000000-0000-4159-a000-000000000012'
               FROM hist.interpretation i WHERE i.key = 'cliopatria'$sql$,
        'no es una polity de la interpretacion por defecto');
    PERFORM pg_temp.rechaza('equivalencia de una unidad de otra interpretacion',
        $sql$INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id, relacion, metodo, evidencia, assertion_id)
             SELECT i.id, '00000000-0000-4159-a000-0000000000d1', '00000000-0000-4159-a000-0000000000a1',
                    'misma', 'revision_humana', 'verify', '00000000-0000-4159-a000-000000000012'
               FROM hist.interpretation i WHERE i.key = 'cliopatria'$sql$,
        'no es de su interpretacion');
    -- La clasificacion de licencia cita la evidencia que la funda, no una lateral.
    IF EXISTS (SELECT 1 FROM raw.raw_sources r
                 JOIN raw.raw_license_evidence e ON e.id = r.licencia_evidencia_id
                WHERE (r.source_id, e.license_name) IN (('cliopatria', 'CC BY-SA 4.0 (resto de Seshat, no se importa)'),
                                                        ('cshapes_2_0', 'GPL (>= 2) en el paquete R'))) THEN
        RAISE EXCEPTION 'una fuente cita como su licencia una evidencia lateral';
    END IF;
    RAISE NOTICE 'ok  5. los datos respetan el aislamiento';
END
$$;

-- ── 6. El espejo no ve nada de una fuente ─────────────────────────────────────
--
-- Se ejecuta de verdad, sobre todos los datos, dentro de esta misma transaccion.

DO $$
DECLARE
    v_ini timestamptz := clock_timestamp();
    r record;
BEGIN
    SET LOCAL client_min_messages = warning;  -- los DROP TABLE IF EXISTS de la funcion
    SELECT * INTO r FROM geo.sincronizar_hist_polity();
    SET LOCAL client_min_messages = notice;

    -- Las unidades de juguete de las dos fuentes.
    PERFORM pg_temp.ninguna('entidad para una unidad de una fuente',
        $sql$SELECT e.id FROM geo.entidad e
              WHERE e.codigo_legacy IN ('00000000-0000-4159-a000-0000000000c1', '00000000-0000-4159-a000-0000000000d1')
                 OR e.entity_id IN ('00000000-0000-4159-a000-0000000000c1', '00000000-0000-4159-a000-0000000000d1')$sql$);
    PERFORM pg_temp.ninguna('codigo para una unidad o un territorio de una fuente',
        $sql$SELECT c.codigo FROM geo.entidad_codigo c
              WHERE c.codigo IN ('00000000-0000-4159-a000-0000000000c1', '00000000-0000-4159-a000-0000000000c2',
                                 '00000000-0000-4159-a000-0000000000d1', '00000000-0000-4159-a000-0000000000d2')$sql$);
    PERFORM pg_temp.ninguna('frontera para una linde de una fuente',
        $sql$SELECT f.origen_id FROM geo.entidad_frontera f
              WHERE f.origen_modelo = 'hist.territory_shape'
                AND f.origen_id IN ('00000000-0000-4159-a000-0000000000c3', '00000000-0000-4159-a000-0000000000c4',
                                    '00000000-0000-4159-a000-0000000000d3')$sql$);
    -- Cuadran con todos los datos, reales incluidos.
    PERFORM pg_temp.ninguna('entidad de una polity que no es de defecto',
        $sql$SELECT e.id FROM geo.entidad e
               JOIN hist.polity p ON p.entity_id::text = e.codigo_legacy
               LEFT JOIN v_polities_defecto d ON d.entity_id = p.entity_id
              WHERE e.origen_modelo = 'hist.polity' AND d.entity_id IS NULL$sql$);
    PERFORM pg_temp.ninguna('frontera de una linde que no es de defecto',
        $sql$SELECT f.origen_id FROM geo.entidad_frontera f JOIN v_lindes_ajenas a ON a.id::text = f.origen_id
              WHERE f.origen_modelo = 'hist.territory_shape'$sql$);
    -- Y la de defecto si entra: la funcion no se ha vuelto una que no hace nada.
    IF (SELECT count(*) FROM geo.entidad_codigo
         WHERE esquema = 'hist_polity' AND codigo = '00000000-0000-4159-a000-0000000000a1') <> 1
       OR (SELECT count(*) FROM geo.entidad_frontera
            WHERE origen_modelo = 'hist.territory_shape' AND origen_id = '00000000-0000-4159-a000-0000000000a3') <> 1 THEN
        RAISE EXCEPTION 'geo.sincronizar_hist_polity no ha espejado la polity de juguete de defecto';
    END IF;
    RAISE NOTICE 'ok  6. geo.sincronizar_hist_polity solo espeja la de defecto (% polities, % s)',
        r.polities, round(extract(epoch FROM clock_timestamp() - v_ini)::numeric, 1);
END
$$;

-- ── 7. Duplicados y empates ───────────────────────────────────────────────────

CREATE FUNCTION pg_temp.duplica(p_caso text, p_sql text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE p_sql;
    EXCEPTION WHEN unique_violation THEN
        RETURN;
    END;
    RAISE EXCEPTION '%: se admite y no deberia', p_caso;
END
$$;

DO $$
DECLARE
    v_def text;
BEGIN
    SELECT key INTO v_def FROM hist.interpretation WHERE is_default;

    -- Una fuente, una fila; una unidad, un codigo primario en su esquema.
    INSERT INTO public.entities (id, entity_type) VALUES
        ('00000000-0000-4159-a000-000000000002', 'source'),
        ('00000000-0000-4159-a000-000000000003', 'source');
    INSERT INTO hist.source (entity_id, source_kind, title, license, raw_source_id, note)
    SELECT '00000000-0000-4159-a000-000000000002', 'dataset', 'verify', 'CC0-1.0', 'cliopatria', 'verify'
     WHERE NOT EXISTS (SELECT 1 FROM hist.source WHERE raw_source_id = 'cliopatria');
    PERFORM pg_temp.duplica('dos hist.source de una misma fuente',
        $sql$INSERT INTO hist.source (entity_id, source_kind, title, license, raw_source_id, note)
             VALUES ('00000000-0000-4159-a000-000000000003', 'dataset', 'verify', 'CC0-1.0', 'cliopatria', 'verify')$sql$);
    PERFORM pg_temp.duplica('dos unidades con el mismo codigo primario',
        $sql$INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id)
             VALUES ('00000000-0000-4159-a000-0000000000d1', 'cliopatria', 'verify unidad', true,
                     '00000000-0000-4159-a000-000000000012')$sql$);
    -- El `wikidata` de OHM se puede repetir hasta que el sync lo funda: esa decision es suya.
    INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id)
    VALUES ('00000000-0000-4159-a000-0000000000c1', 'wikidata', 'Q900159001', true, '00000000-0000-4159-a000-000000000011');
    DELETE FROM hist.entity_code WHERE entity_id = '00000000-0000-4159-a000-0000000000c1' AND scheme = 'wikidata';

    -- Una duda viva por unidad y tipo; lo revisado queda aparte.
    INSERT INTO staging.hist_identidad_propuesta (raw_source_id, unidad_ref, tipo, motivo, candidatos_clave, estado)
    VALUES ('cliopatria', 'verify', 'conflicto', 'verify', 'x', 'rechazada'),
           ('cliopatria', 'verify', 'conflicto', 'verify', 'y', 'pendiente');
    PERFORM pg_temp.duplica('dos dudas vivas de la misma unidad y tipo',
        $sql$INSERT INTO staging.hist_identidad_propuesta (raw_source_id, unidad_ref, tipo, motivo, candidatos_clave)
             VALUES ('cliopatria', 'verify', 'conflicto', 'verify', 'z')$sql$);
    PERFORM pg_temp.duplica('la misma duda dos veces',
        $sql$INSERT INTO staging.hist_identidad_propuesta (raw_source_id, unidad_ref, tipo, motivo, candidatos_clave, estado)
             VALUES ('cliopatria', 'verify', 'conflicto', 'verify', 'x', 'aceptada')$sql$);

    -- Dos lindes con la misma vigencia en un territorio: la de menor id, aunque sea la ultima
    -- en entrar. Sin desempate decidiria el orden fisico de las filas.
    INSERT INTO hist.territory_shape (id, territory_id, geom_core, start_earliest, start_latest, end_earliest, end_latest,
                                      precision, src_ref, assertion_id) VALUES
        ('00000000-0000-4159-a000-0000000000c0', '00000000-0000-4159-a000-0000000000c2',
         ST_Multi(ST_MakeEnvelope(-16, -40, -15.5, -38, 4326)), '1800-01-01', '1800-01-01', '1900-01-01', '1900-01-01',
         'year', 'cliopatria:verify:3', '00000000-0000-4159-a000-000000000012'),
        ('00000000-0000-4159-a000-0000000000a0', '00000000-0000-4159-a000-0000000000a2',
         ST_Multi(ST_MakeEnvelope(-20, -40, -19.5, -38, 4326)), '1800-01-01', '1800-01-01', '1900-01-01', '1900-01-01',
         'year', 'ohm_relation:900159004', '00000000-0000-4159-a000-000000000011');
    IF (SELECT shape_id FROM hist.shape_de('cliopatria', DATE '1850-07-01')
         WHERE territory_id = '00000000-0000-4159-a000-0000000000c2') <> '00000000-0000-4159-a000-0000000000c0' THEN
        RAISE EXCEPTION 'hist.shape_de no desempata por id';
    END IF;
    IF (SELECT shape_id FROM hist.lindes_en(DATE '1850-07-01')
         WHERE territory_id = '00000000-0000-4159-a000-0000000000a2') <> '00000000-0000-4159-a000-0000000000a0'
       OR (SELECT shape_id FROM hist.shape_de(v_def, DATE '1850-07-01')
            WHERE territory_id = '00000000-0000-4159-a000-0000000000a2') <> '00000000-0000-4159-a000-0000000000a0' THEN
        RAISE EXCEPTION 'hist.lindes_en o hist.shape_de(defecto) no desempatan por id';
    END IF;
    RAISE NOTICE 'ok  7. indices unicos y desempate por id';
END
$$;

ROLLBACK;
\echo OK
