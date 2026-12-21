-- 148 down · Deshace el rol `app_web` en esta BD, en orden inverso al `up`.
--
-- El rol es global del clúster: solo se borra si ninguna otra BD del clúster sigue
-- teniéndole permisos (`pg_shdepend`). Si los tiene, se queda y se avisa con NOTICE.

DROP FUNCTION IF EXISTS world.refrescar_subregiones();

ALTER TABLE geo.entidad_cambio ALTER COLUMN usuario SET DEFAULT CURRENT_USER;

DO $$
DECLARE
    f text;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'geo.gestion_crear(text,text,date,bigint,text,jsonb)',
        'geo.gestion_editar(bigint,text,text,daterange)',
        'geo.gestion_codigo_poner(bigint,text,text,boolean,date)',
        'geo.gestion_codigo_cerrar(bigint,text,text,date)',
        'geo.gestion_mover(bigint,bigint,text[],date,boolean)',
        'geo.gestion_cerrar(bigint,date,boolean)',
        'geo.gestion_eliminar(bigint)',
        'geo.gestion_reespejar(bigint)',
        'geo.gestion_frontera_poner(bigint,text,geometry,date,text,text,daterange)',
        'geo.gestion_frontera_editar(bigint,daterange,daterange,text,boolean)',
        'geo.gestion_frontera_borrar(bigint)',
        'geo.gestion_frontera_copiar(bigint,text,text,date,text)',
        'geo.gestion_frontera_derivar(bigint,text,text,date,text)',
        'geo.gestion_frontera_transferir(bigint,bigint,text,geometry,bigint,date,boolean)'
    ] LOOP
        EXECUTE format('ALTER FUNCTION %s SECURITY INVOKER RESET search_path', f);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO PUBLIC', f);
    END LOOP;
END $$;

DO $$
DECLARE
    v_oid oid;
    v_resto bigint;
BEGIN
    SELECT oid INTO v_oid FROM pg_roles WHERE rolname = 'app_web';
    IF v_oid IS NULL THEN
        RETURN;
    END IF;

    ALTER DEFAULT PRIVILEGES IN SCHEMA analysis, elections, geo, hist, indicadores, meta, ops,
                                       raw, staging, world, public
        REVOKE SELECT ON TABLES FROM app_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA analysis
        REVOKE INSERT, UPDATE, DELETE ON TABLES FROM app_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA analysis
        REVOKE USAGE ON SEQUENCES FROM app_web;

    -- Todos los GRANT de esta BD (tablas, columnas, secuencias, esquemas, funciones).
    DROP OWNED BY app_web;

    SELECT count(*) INTO v_resto
      FROM pg_shdepend
     WHERE refclassid = 'pg_authid'::regclass AND refobjid = v_oid;
    IF v_resto > 0 THEN
        RAISE NOTICE 'app_web conserva % dependencias en otras BD del clúster: no se borra el rol', v_resto;
    ELSE
        DROP ROLE app_web;
    END IF;
END $$;
