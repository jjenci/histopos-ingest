-- Verify de la gestion manual de territorios (132).
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
--         < scripts/verify_gestion_territorios.sql
-- Todo ocurre dentro de una transaccion que termina en ROLLBACK: no deja rastro.
-- Sale con error en la primera asercion que falle; en verde imprime "OK".
-- Casos reales: Aranjuez (Madrid) pasa a Toledo con su territorio, una ADM1 francesa
-- de CGAZ pasa a Espana y la sincronizacion 131 no lo deshace, alta y baja de un pais
-- y de un municipio, ciclos, cierres con hijos y borrados con datos.

\set ON_ERROR_STOP on
BEGIN;

DO $$
DECLARE
    ign   constant text := 'ign_cnig_lineas_limite';
    m     bigint := geo.entidad_por_codigo('ine_municipio', '28013');
    p1    bigint := geo.entidad_por_codigo('ine_provincia', '28');
    p2    bigint := geo.entidad_por_codigo('ine_provincia', '45');
    ca1   bigint := geo.entidad_por_codigo('ine_ccaa', '13');
    ca2   bigint := geo.entidad_por_codigo('ine_ccaa', '08');
    esp   bigint := (SELECT id FROM geo.entidad WHERE origen_modelo = 'world.country'
                      AND codigo_legacy = (SELECT id::text FROM world.country WHERE iso_a3 = 'ESP'));
    sub   bigint := (SELECT id FROM geo.entidad WHERE origen_modelo = 'world.subregion' AND codigo_legacy = '039');
    a_m  float8; a_p1 float8; a_p2 float8; a_ca1 float8; a_ca2 float8;
    r jsonb; n bigint; x bigint; v text; g geometry; aa world.admin_area; adm bigint;
    v0 bigint := geo.gestion_version();
BEGIN
    IF m IS NULL OR p1 IS NULL OR p2 IS NULL OR ca1 IS NULL OR ca2 IS NULL OR esp IS NULL OR sub IS NULL THEN
        RAISE EXCEPTION 'faltan entidades de prueba: m=% p1=% p2=% ca1=% ca2=% esp=% sub=%', m, p1, p2, ca1, ca2, esp, sub;
    END IF;
    SELECT ST_Area(geom::geography) INTO a_m   FROM geo.entidad_frontera WHERE entidad_id = m   AND fuente_id = ign AND vigencia @> current_date;
    SELECT ST_Area(geom::geography) INTO a_p1  FROM geo.entidad_frontera WHERE entidad_id = p1  AND fuente_id = ign AND vigencia @> current_date;
    SELECT ST_Area(geom::geography) INTO a_p2  FROM geo.entidad_frontera WHERE entidad_id = p2  AND fuente_id = ign AND vigencia @> current_date;
    SELECT ST_Area(geom::geography) INTO a_ca1 FROM geo.entidad_frontera WHERE entidad_id = ca1 AND fuente_id = ign AND vigencia @> current_date;
    SELECT ST_Area(geom::geography) INTO a_ca2 FROM geo.entidad_frontera WHERE entidad_id = ca2 AND fuente_id = ign AND vigencia @> current_date;

    -- 1. Renombrar: el municipio viejo cambia y queda registro.
    r := geo.gestion_editar(m, p_nombre := 'Aranjuez (prueba)');
    IF (SELECT nombre FROM geo.municipio WHERE codigo_ine = '28013') <> 'Aranjuez (prueba)' THEN
        RAISE EXCEPTION '1: geo.municipio no se renombro: %', r;
    END IF;
    IF geo.gestion_version() <> v0 + 1 THEN RAISE EXCEPTION '1: no hay registro en entidad_cambio'; END IF;

    -- 2. Ciclo: Madrid (CCAA) bajo su propia provincia.
    BEGIN
        PERFORM geo.gestion_mover(ca1, p1, ARRAY[ign]);
        RAISE EXCEPTION '2: el ciclo no se detecto';
    EXCEPTION WHEN SQLSTATE 'DM001' THEN NULL;
    END;

    -- 3. Mover Aranjuez a Toledo con su territorio.
    r := geo.gestion_mover(m, p2, ARRAY[ign], current_date, true);
    SELECT count(*) INTO n FROM geo.entidad_jerarquia
     WHERE hijo_id = m AND fuente_id = ign AND padre_id = p1 AND upper(vigencia) = current_date;
    IF n <> 1 THEN RAISE EXCEPTION '3: la arista vieja no se cerro hoy (%)', r; END IF;
    SELECT count(*) INTO n FROM geo.entidad_jerarquia
     WHERE hijo_id = m AND fuente_id = ign AND padre_id = p2 AND lower(vigencia) = current_date AND upper_inf(vigencia);
    IF n <> 1 THEN RAISE EXCEPTION '3: no hay arista nueva abierta'; END IF;
    IF (SELECT p.codigo_ine FROM geo.municipio mu JOIN geo.provincia p ON p.id = mu.provincia_id WHERE mu.codigo_ine = '28013') <> '45' THEN
        RAISE EXCEPTION '3: geo.municipio.provincia_id no se espejo: %', r;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM relationships rl JOIN geo.municipio mu ON mu.entity_id = rl.from_entity_id
                   JOIN geo.provincia p ON p.entity_id = rl.to_entity_id
                   WHERE mu.codigo_ine = '28013' AND p.codigo_ine = '45' AND rl.rel_type = 'belongs_to' AND rl.valid_to IS NULL) THEN
        RAISE EXCEPTION '3: belongs_to no apunta a Toledo';
    END IF;
    IF (SELECT count(*) FROM relationships rl JOIN geo.municipio mu ON mu.entity_id = rl.from_entity_id
         WHERE mu.codigo_ine = '28013' AND rl.rel_type = 'belongs_to' AND rl.valid_to IS NULL) <> 1 THEN
        RAISE EXCEPTION '3: mas de una belongs_to abierta';
    END IF;
    -- Territorio: Madrid y la CM pierden el municipio; Toledo y CLM lo ganan.
    IF abs((SELECT ST_Area(geom::geography) FROM geo.entidad_frontera WHERE entidad_id = p1 AND fuente_id = ign AND vigencia @> current_date) - (a_p1 - a_m)) > 0.001 * a_p1 THEN
        RAISE EXCEPTION '3: area de Madrid provincia no cuadra';
    END IF;
    IF abs((SELECT ST_Area(geom::geography) FROM geo.entidad_frontera WHERE entidad_id = p2 AND fuente_id = ign AND vigencia @> current_date) - (a_p2 + a_m)) > 0.001 * a_p2 THEN
        RAISE EXCEPTION '3: area de Toledo no cuadra';
    END IF;
    -- Las CCAA del IGN no estan generalizadas igual que sus provincias: no cuadran al
    -- metro, pero tienen que perder / ganar claramente el municipio.
    IF (SELECT ST_Area(geom::geography) FROM geo.entidad_frontera WHERE entidad_id = ca1 AND fuente_id = ign
         AND lower(vigencia) = current_date AND vigencia @> current_date) > a_ca1 - 0.5 * a_m THEN
        RAISE EXCEPTION '3: no se propago a la Comunidad de Madrid';
    END IF;
    IF (SELECT ST_Area(geom::geography) FROM geo.entidad_frontera WHERE entidad_id = ca2 AND fuente_id = ign
         AND lower(vigencia) = current_date AND vigencia @> current_date) < a_ca2 + 0.5 * a_m THEN
        RAISE EXCEPTION '3: no se propago a Castilla-La Mancha';
    END IF;
    IF EXISTS (SELECT 1 FROM geo.entidad_frontera WHERE entidad_id = esp AND fuente_id = ign AND origen_modelo = 'gestion_hist') THEN
        RAISE EXCEPTION '3: Espana (ancestro comun) no debia cambiar';
    END IF;
    -- Versionado: la forma vieja queda cerrada como gestion_hist; la vigente conserva el origen geo.provincia.
    IF NOT EXISTS (SELECT 1 FROM geo.entidad_frontera WHERE entidad_id = p1 AND fuente_id = ign AND origen_modelo = 'gestion_hist' AND upper(vigencia) = current_date)
       OR NOT EXISTS (SELECT 1 FROM geo.entidad_frontera WHERE entidad_id = p1 AND fuente_id = ign AND origen_modelo = 'geo.provincia' AND lower(vigencia) = current_date) THEN
        RAISE EXCEPTION '3: el contorno de Madrid no se versiono bien';
    END IF;
    -- Espejo del contorno: geo.provincia de Madrid es la forma nueva.
    IF NOT EXISTS (SELECT 1 FROM geo.provincia p JOIN geo.entidad_frontera f ON f.entidad_id = p1 AND f.fuente_id = ign AND f.vigencia @> current_date
                    WHERE p.codigo_ine = '28' AND p.geom::bytea = f.geom::bytea) THEN
        RAISE EXCEPTION '3: geo.provincia.geom no se espejo';
    END IF;

    -- 4. Espejar dos veces no cambia nada la segunda.
    r := geo.gestion_espejar(m);
    IF jsonb_array_length(r->'espejo') <> 0 THEN RAISE EXCEPTION '4: espejar no es idempotente: %', r; END IF;
    r := geo.gestion_espejar(p1);
    IF jsonb_array_length(r->'espejo') <> 0 THEN RAISE EXCEPTION '4: espejar(p1) no es idempotente: %', r; END IF;

    -- 5. Cerrar una provincia con municipios.
    BEGIN
        PERFORM geo.gestion_cerrar(p1);
        RAISE EXCEPTION '5: cerro una provincia con municipios';
    EXCEPTION WHEN SQLSTATE 'DM003' THEN NULL;
    END;

    -- 6. Borrar lo que viene de una carga.
    BEGIN
        PERFORM geo.gestion_eliminar(m);
        RAISE EXCEPTION '6: borro una entidad cargada';
    EXCEPTION WHEN SQLSTATE 'DM002' THEN NULL;
    END;

    -- 7. Derivar Castilla-La Mancha de sus provincias: el area cuadra con la suma.
    r := geo.gestion_frontera_derivar(ca2, ign);
    IF abs((SELECT ST_Area(geom::geography) FROM geo.entidad_frontera WHERE entidad_id = ca2 AND fuente_id = ign AND vigencia @> current_date)
           - (SELECT sum(ST_Area(f.geom::geography)) FROM geo.entidad_jerarquia j
                JOIN geo.entidad_frontera f ON f.entidad_id = j.hijo_id AND f.fuente_id = ign AND f.vigencia @> current_date
               WHERE j.padre_id = ca2 AND j.fuente_id = ign AND j.vigencia @> current_date))
       > 0.001 * a_ca2 THEN
        RAISE EXCEPTION '7: derivar no cuadra: %', r;
    END IF;

    -- 8. ADM1 francesa de CGAZ a Espana: admin_area cambia de pais y la 131 no lo deshace.
    SELECT a.* INTO aa FROM world.admin_area a JOIN world.country c ON c.id = a.country_id
     WHERE a.source_id = 'geoboundaries_cgaz' AND a.level = 1 AND c.iso_a3 = 'FRA' ORDER BY a.id LIMIT 1;
    adm := geo.entidad_por_codigo('geoboundaries_cgaz', aa.source_code);
    r := geo.gestion_mover(adm, esp, ARRAY['geoboundaries_cgaz']);
    IF (SELECT country_id FROM world.admin_area WHERE id = aa.id) <> (SELECT id FROM world.country WHERE iso_a3 = 'ESP') THEN
        RAISE EXCEPTION '8: admin_area no cambio de pais: %', r;
    END IF;
    IF to_regprocedure('geo.sincronizar_admin_area(text,text,integer)') IS NOT NULL THEN
        PERFORM * FROM geo.sincronizar_admin_area('geoboundaries_cgaz', 'ESP', 1);
        IF NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia WHERE hijo_id = adm AND padre_id = esp
                        AND fuente_id = 'geoboundaries_cgaz' AND upper_inf(vigencia)) THEN
            RAISE EXCEPTION '8: la sincronizacion 131 deshizo el cambio';
        END IF;
    END IF;

    -- 9. Pais nuevo bajo Europa meridional, con contorno; luego se borra.
    r := geo.gestion_crear('Prueba de pais', 'territorio', NULL, sub, 'un_m49',
        '[{"esquema":"iso_3166_1_alpha2","codigo":"QZ"},{"esquema":"iso_3166_1_alpha3","codigo":"QZZ","primario":true}]');
    x := (r->>'id')::bigint;
    IF NOT EXISTS (SELECT 1 FROM world.country WHERE iso_a3 = 'QZZ' AND subregion_code = '039') THEN
        RAISE EXCEPTION '9: no se dio de alta en world.country: %', r;
    END IF;
    r := geo.gestion_frontera_poner(x, 'natural_earth', ST_GeomFromText('POLYGON((0 0,0.5 0,0.5 0.5,0 0.5,0 0))', 4326));
    IF NOT EXISTS (SELECT 1 FROM world.country_boundary b JOIN world.country c ON c.id = b.country_id
                    WHERE c.iso_a3 = 'QZZ' AND b.source_id = 'natural_earth') THEN
        RAISE EXCEPTION '9: no hay country_boundary: %', r;
    END IF;
    IF NOT (r->>'refrescar_subregiones')::boolean THEN RAISE EXCEPTION '9: no pide refrescar subregiones'; END IF;
    r := geo.gestion_eliminar(x);
    IF EXISTS (SELECT 1 FROM world.country WHERE iso_a3 = 'QZZ') OR EXISTS (SELECT 1 FROM geo.entidad WHERE id = x) THEN
        RAISE EXCEPTION '9: el borrado dejo restos: %', r;
    END IF;

    -- 10. Municipio nuevo en Toledo: con codigo INE y contorno entra en geo.municipio; al cerrar, baja.
    g := (SELECT ST_Buffer(ST_PointOnSurface(geom), 0.01) FROM geo.entidad_frontera WHERE entidad_id = p2 AND fuente_id = ign AND vigencia @> current_date);
    r := geo.gestion_crear('Municipio de prueba', 'territorio', NULL, p2, ign, '[{"esquema":"ine_municipio","codigo":"45999","primario":true}]');
    x := (r->>'id')::bigint;
    IF EXISTS (SELECT 1 FROM geo.municipio WHERE codigo_ine = '45999') THEN RAISE EXCEPTION '10: alta sin contorno'; END IF;
    IF NOT r->'avisos' @> '[{"codigo":"sin_alta_geo"}]' THEN RAISE EXCEPTION '10: falta el aviso sin_alta_geo: %', r; END IF;
    r := geo.gestion_frontera_poner(x, ign, g);
    IF NOT EXISTS (SELECT 1 FROM geo.municipio mu JOIN geo.provincia p ON p.id = mu.provincia_id
                    WHERE mu.codigo_ine = '45999' AND p.codigo_ine = '45' AND mu.deleted_at IS NULL) THEN
        RAISE EXCEPTION '10: no se dio de alta en geo.municipio: %', r;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM relationships rl JOIN geo.municipio mu ON mu.entity_id = rl.from_entity_id
                    WHERE mu.codigo_ine = '45999' AND rl.rel_type = 'belongs_to' AND rl.valid_to IS NULL) THEN
        RAISE EXCEPTION '10: el municipio nuevo no tiene belongs_to';
    END IF;
    r := geo.gestion_cerrar(x);
    IF (SELECT deleted_at FROM geo.municipio WHERE codigo_ine = '45999') IS NULL THEN
        RAISE EXCEPTION '10: cerrar no dio de baja geo.municipio: %', r;
    END IF;
    IF EXISTS (SELECT 1 FROM geo.entidad_jerarquia WHERE hijo_id = x AND upper_inf(vigencia)) THEN
        RAISE EXCEPTION '10: quedaron aristas abiertas';
    END IF;

    -- 11. Una forma sin poligonos se rechaza.
    BEGIN
        PERFORM geo.gestion_frontera_poner(p2, ign, ST_GeomFromText('LINESTRING(0 0,1 1)', 4326));
        RAISE EXCEPTION '11: acepto una linea';
    EXCEPTION WHEN SQLSTATE 'DM005' THEN NULL;
    END;

    RAISE NOTICE 'OK: % operaciones registradas', geo.gestion_version() - v0;
END $$;

ROLLBACK;
