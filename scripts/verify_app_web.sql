-- Verify del rol app_web (148).
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
--         < scripts/verify_app_web.sql
-- Se ejecuta como el rol que migra (necesita `SET ROLE app_web`). Todo ocurre dentro de
-- una transacción que termina en ROLLBACK: no deja rastro. Sale con error en la primera
-- aserción que falle; en verde imprime "OK".
--
-- Qué comprueba:
--   1. Atributos del rol: ni superusuario, ni BYPASSRLS, ni CREATEROLE/CREATEDB.
--   2. La matriz de permisos en los DOS sentidos: todo lo que la app necesita está, y
--      nada más (tabla a tabla, columna a columna, secuencia a secuencia, esquema a
--      esquema). La matriz de abajo es la misma que `docs/rol-app-web.md`.
--   3. Las 14 funciones `geo.gestion_*` y `world.refrescar_subregiones()`: SECURITY
--      DEFINER, `search_path` fijado, EXECUTE para app_web; ninguna otra función
--      definer ejecutable por app_web.
--   4. Un aviso (no un fallo) por cada `meta.objeto` editable en el que app_web no
--      puede actualizar ninguna columna: el CRUD genérico daría 42501.
--   5. Bajo `SET LOCAL ROLE app_web`: las escrituras prohibidas dan 42501 y las
--      permitidas funcionan (triggers de entities/audit_log/partido_historia incluidos).

\set ON_ERROR_STOP on
BEGIN;

-- ── La matriz: (esquema, tabla, privilegio, columna). Columna NULL = toda la tabla. ──
CREATE TEMP TABLE matriz (esquema text, tabla text, priv text, columna text) ON COMMIT DROP;
INSERT INTO matriz
SELECT 'analysis', c.relname, p, NULL
  FROM pg_class c, unnest(ARRAY['INSERT', 'UPDATE', 'DELETE']) p
 WHERE c.relnamespace = 'analysis'::regnamespace AND c.relkind IN ('r', 'p');
INSERT INTO matriz VALUES
    ('meta', 'registro', 'INSERT', NULL), ('meta', 'registro', 'UPDATE', NULL), ('meta', 'registro', 'DELETE', NULL),
    ('meta', 'campo', 'INSERT', NULL), ('meta', 'campo', 'UPDATE', NULL), ('meta', 'campo', 'DELETE', NULL),
    ('meta', 'objeto', 'INSERT', NULL), ('meta', 'objeto', 'UPDATE', NULL),
    ('meta', 'tipo_relacion', 'INSERT', NULL), ('meta', 'tipo_relacion', 'UPDATE', NULL),
    ('public', 'relationships', 'DELETE', NULL),
    ('elections', 'bloque', 'DELETE', NULL),
    ('elections', 'espectro', 'DELETE', NULL),
    ('indicadores', 'indicador', 'DELETE', NULL);
INSERT INTO matriz
SELECT esquema, tabla, priv, unnest(columnas) FROM (VALUES
    ('ops', 'job', 'INSERT', ARRAY['comando', 'args', 'origen', 'solicitado_por', 'dedupe_key']),
    ('ops', 'job', 'UPDATE', ARRAY['cancel_solicitado']),
    ('raw', 'raw_sources', 'UPDATE', ARRAY['ingestion_status', 'license', 'updated_at']),
    ('raw', 'raw_license_evidence', 'INSERT', ARRAY['source_id', 'evidence_url', 'observed_at', 'license_name',
                                                    'license_text', 'attribution_text', 'captured_by']),
    ('staging', 'unmapped_raw_records', 'UPDATE', ARRAY['reviewed']),
    ('public', 'entities', 'INSERT', ARRAY['entity_type']),
    ('public', 'audit_log', 'INSERT', ARRAY['table_name', 'operation', 'entity_id', 'changed_by', 'old_data', 'new_data']),
    ('public', 'relationships', 'INSERT', ARRAY['from_entity_id', 'to_entity_id', 'rel_type', 'valid_from', 'metadata']),
    ('public', 'relationships', 'UPDATE', ARRAY['valid_to']),
    ('elections', 'partido', 'INSERT', ARRAY['id', 'sigla', 'nombre', 'color_hex', 'canonico_id']),
    ('elections', 'partido', 'UPDATE', ARRAY['sigla', 'nombre', 'color_hex', 'canonico_id', 'deleted_at']),
    ('elections', 'partido_historia', 'INSERT', ARRAY['partido_id', 'nombre', 'color_hex']),
    ('elections', 'partido_historia', 'UPDATE', ARRAY['valid_to']),
    ('elections', 'bloque', 'INSERT', ARRAY['id', 'label', 'color_hex', 'orden']),
    ('elections', 'bloque', 'UPDATE', ARRAY['label', 'color_hex', 'orden']),
    ('elections', 'espectro', 'INSERT', ARRAY['familia', 'bloque_id', 'valid_from']),
    ('elections', 'espectro', 'UPDATE', ARRAY['bloque_id', 'valid_to']),
    ('elections', 'eleccion', 'UPDATE', ARRAY['denominacion', 'fecha', 'tipo', 'source_id', 'deleted_at']),
    -- Desde la 161, también la regla de agregación (la escribe /admin).
    ('indicadores', 'indicador', 'INSERT', ARRAY['codigo', 'nombre', 'unidad_defecto', 'descripcion',
                                                 'magnitud', 'agregacion', 'peso_indicador',
                                                 'peso_dimensiones', 'peso_hereda']),
    ('indicadores', 'indicador', 'UPDATE', ARRAY['nombre', 'unidad_defecto', 'descripcion',
                                                 'magnitud', 'agregacion', 'peso_indicador',
                                                 'peso_dimensiones', 'peso_hereda']),
    ('geo', 'nacion', 'UPDATE', ARRAY['nombre']),
    ('geo', 'comunidad_autonoma', 'UPDATE', ARRAY['nombre', 'codigo', 'deleted_at']),
    ('geo', 'provincia', 'UPDATE', ARRAY['nombre', 'escanos_congreso', 'ca_id', 'codigo_ine', 'deleted_at']),
    ('geo', 'municipio', 'UPDATE', ARRAY['nombre', 'poblacion', 'provincia_id', 'deleted_at'])
) AS m(esquema, tabla, priv, columnas);

CREATE TEMP TABLE secuencias_ok (seq text) ON COMMIT DROP;
INSERT INTO secuencias_ok VALUES
    ('meta.objeto_id_seq'), ('meta.campo_id_seq'), ('meta.tipo_relacion_id_seq'), ('ops.job_id_seq'),
    ('raw.raw_license_evidence_id_seq'), ('public.audit_log_id_seq'), ('elections.partido_id_seq'),
    ('elections.partido_historia_id_seq');
INSERT INTO secuencias_ok
SELECT 'analysis.' || relname FROM pg_class WHERE relnamespace = 'analysis'::regnamespace AND relkind = 'S';

CREATE TEMP TABLE funciones_ok (f regprocedure) ON COMMIT DROP;
INSERT INTO funciones_ok VALUES
    ('geo.gestion_crear(text,text,date,bigint,text,jsonb)'),
    ('geo.gestion_editar(bigint,text,text,daterange)'),
    ('geo.gestion_codigo_poner(bigint,text,text,boolean,date)'),
    ('geo.gestion_codigo_cerrar(bigint,text,text,date)'),
    ('geo.gestion_mover(bigint,bigint,text[],date,boolean)'),
    ('geo.gestion_cerrar(bigint,date,boolean)'),
    ('geo.gestion_eliminar(bigint)'),
    ('geo.gestion_reespejar(bigint)'),
    ('geo.gestion_frontera_poner(bigint,text,geometry,date,text,text,daterange)'),
    ('geo.gestion_frontera_editar(bigint,daterange,daterange,text,boolean)'),
    ('geo.gestion_frontera_borrar(bigint)'),
    ('geo.gestion_frontera_copiar(bigint,text,text,date,text)'),
    ('geo.gestion_frontera_derivar(bigint,text,text,date,text)'),
    ('geo.gestion_frontera_transferir(bigint,bigint,text,geometry,bigint,date,boolean)'),
    ('world.refrescar_subregiones()');

DO $$
DECLARE
    malos text;
    r record;
BEGIN
    -- 1. Atributos del rol.
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web') THEN
        RAISE EXCEPTION '1: el rol app_web no existe (¿falta la 148?)';
    END IF;
    SELECT string_agg(a, ', ') INTO malos FROM pg_roles,
           LATERAL (VALUES (CASE WHEN rolsuper THEN 'SUPERUSER' END), (CASE WHEN rolbypassrls THEN 'BYPASSRLS' END),
                           (CASE WHEN rolcreaterole THEN 'CREATEROLE' END), (CASE WHEN rolcreatedb THEN 'CREATEDB' END),
                           (CASE WHEN rolreplication THEN 'REPLICATION' END)) v(a)
     WHERE rolname = 'app_web' AND a IS NOT NULL;
    IF malos IS NOT NULL THEN RAISE EXCEPTION '1: app_web tiene atributos de más: %', malos; END IF;
    IF EXISTS (SELECT 1 FROM pg_auth_members WHERE member = 'app_web'::regrole) THEN
        RAISE EXCEPTION '1: app_web es miembro de otro rol y heredaría sus permisos';
    END IF;

    -- 2a. Cada entrada de la matriz está concedida.
    SELECT string_agg(format('%s %s.%s(%s)', priv, esquema, tabla, coalesce(columna, '*')), '; ') INTO malos
      FROM matriz
     WHERE NOT CASE WHEN columna IS NULL
                    THEN has_table_privilege('app_web', format('%I.%I', esquema, tabla), priv)
                    ELSE has_column_privilege('app_web', format('%I.%I', esquema, tabla), columna, priv) END;
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2a: faltan permisos de la matriz: %', malos; END IF;

    -- 2b. Ningún permiso de tabla de más, en NINGÚN esquema que no sea de sistema.
    SELECT string_agg(format('%s %s', p, c.oid::regclass), '; ') INTO malos
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace,
           unnest(ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) p
     WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
       AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
       AND has_table_privilege('app_web', c.oid, p)
       AND NOT EXISTS (SELECT 1 FROM matriz m WHERE m.esquema = n.nspname AND m.tabla = c.relname
                                               AND m.priv = p AND m.columna IS NULL);
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2b: permisos de tabla de más: %', malos; END IF;

    -- 2c. Ninguna columna escribible de más.
    SELECT string_agg(format('%s %s.%s', p, c.oid::regclass, a.attname), '; ') INTO malos
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped,
           unnest(ARRAY['INSERT', 'UPDATE', 'REFERENCES']) p
     WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
       AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
       AND has_column_privilege('app_web', c.oid, a.attnum, p)
       AND NOT EXISTS (SELECT 1 FROM matriz m WHERE m.esquema = n.nspname AND m.tabla = c.relname
                                               AND m.priv = p AND (m.columna IS NULL OR m.columna = a.attname));
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2c: columnas escribibles de más: %', malos; END IF;

    -- 2d. Negativos explícitos del contrato (redundantes con 2b/2c, pero legibles).
    IF has_table_privilege('app_web', 'indicadores.observacion', 'INSERT')
       OR has_any_column_privilege('app_web', 'indicadores.observacion', 'INSERT') THEN
        RAISE EXCEPTION '2d: app_web puede insertar en indicadores.observacion';
    END IF;
    IF has_column_privilege('app_web', 'raw.raw_sources', 'name', 'UPDATE') THEN
        RAISE EXCEPTION '2d: app_web puede cambiar raw.raw_sources.name';
    END IF;
    IF has_column_privilege('app_web', 'ops.job', 'estado', 'UPDATE') THEN
        RAISE EXCEPTION '2d: app_web puede cambiar ops.job.estado';
    END IF;
    IF has_any_column_privilege('app_web', 'geo.entidad', 'INSERT')
       OR has_any_column_privilege('app_web', 'geo.entidad', 'UPDATE')
       OR has_table_privilege('app_web', 'geo.entidad', 'DELETE') THEN
        RAISE EXCEPTION '2d: app_web puede escribir en geo.entidad (rompe la invariante de las definer)';
    END IF;
    SELECT string_agg(c.oid::regclass::text, ', ') INTO malos
      FROM pg_class c
     WHERE c.relnamespace IN ('geo'::regnamespace, 'world'::regnamespace) AND c.relkind IN ('r', 'p')
       AND (c.relname LIKE 'entidad%' OR c.relnamespace = 'world'::regnamespace)
       AND (has_any_column_privilege('app_web', c.oid, 'INSERT') OR has_any_column_privilege('app_web', c.oid, 'UPDATE')
            OR has_table_privilege('app_web', c.oid, 'DELETE'));
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2d: app_web escribe en geo.entidad* o world.*: %', malos; END IF;

    -- 2e. Lectura: SELECT en todo lo de los esquemas de la app (vistas materializadas incluidas).
    SELECT string_agg(c.oid::regclass::text, ', ') INTO malos
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname IN ('analysis', 'elections', 'geo', 'hist', 'indicadores', 'meta', 'ops', 'raw',
                         'staging', 'world', 'public')
       AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
       AND NOT has_table_privilege('app_web', c.oid, 'SELECT');
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2e: sin SELECT: %', malos; END IF;
    SELECT string_agg(s, ', ') INTO malos
      FROM unnest(ARRAY['analysis', 'elections', 'geo', 'hist', 'indicadores', 'meta', 'ops', 'raw',
                        'staging', 'world', 'public']) s
     WHERE NOT has_schema_privilege('app_web', s, 'USAGE');
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2e: sin USAGE en el esquema: %', malos; END IF;

    -- 2f. Ningún CREATE en ningún esquema.
    SELECT string_agg(nspname, ', ') INTO malos FROM pg_namespace
     WHERE nspname !~ '^pg_' AND nspname <> 'information_schema' AND has_schema_privilege('app_web', oid, 'CREATE');
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2f: app_web puede crear objetos en: %', malos; END IF;

    -- 2g. Secuencias: USAGE solo en las de la lista; setval (UPDATE) en ninguna.
    SELECT string_agg(c.oid::regclass::text, ', ') INTO malos
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE c.relkind = 'S' AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
       AND (has_sequence_privilege('app_web', c.oid, 'UPDATE')
            OR (has_sequence_privilege('app_web', c.oid, 'USAGE')
                AND format('%s.%s', n.nspname, c.relname) NOT IN (SELECT seq FROM secuencias_ok)));
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2g: secuencias de más: %', malos; END IF;
    SELECT string_agg(seq, ', ') INTO malos FROM secuencias_ok
     WHERE NOT has_sequence_privilege('app_web', seq, 'USAGE');
    IF malos IS NOT NULL THEN RAISE EXCEPTION '2g: faltan secuencias: %', malos; END IF;

    -- 3. Funciones definer.
    SELECT string_agg(f::text, ', ') INTO malos
      FROM funciones_ok o JOIN pg_proc p ON p.oid = o.f
     WHERE NOT p.prosecdef
        OR NOT has_function_privilege('app_web', p.oid, 'EXECUTE')
        OR NOT EXISTS (SELECT 1 FROM unnest(p.proconfig) cfg WHERE cfg LIKE 'search_path=%')
        OR (p.proacl IS NULL OR p.proacl::text LIKE '%{=X%' OR p.proacl::text LIKE '%,=X%');
    IF malos IS NOT NULL THEN
        RAISE EXCEPTION '3: definer mal configuradas (sin SECURITY DEFINER, sin search_path, sin EXECUTE o abiertas a PUBLIC): %', malos;
    END IF;
    SELECT string_agg(p.oid::regprocedure::text, ', ') INTO malos
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE p.prosecdef AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
       AND has_function_privilege('app_web', p.oid, 'EXECUTE')
       AND p.oid NOT IN (SELECT f FROM funciones_ok);
    IF malos IS NOT NULL THEN
        RAISE EXCEPTION '3: funciones SECURITY DEFINER ejecutables por app_web fuera de la lista: %', malos;
    END IF;

    -- 4. Objetos editables del metamodelo sin ninguna columna actualizable.
    FOR r IN
        SELECT o.clave, format('%I.%I', o.esquema_fisico, o.tabla_fisica) AS t
          FROM meta.objeto o
         WHERE o.editable AND o.clase = 'mapeado' AND o.esquema_fisico IS NOT NULL
           AND to_regclass(format('%I.%I', o.esquema_fisico, o.tabla_fisica)) IS NOT NULL
           AND NOT has_any_column_privilege('app_web', format('%I.%I', o.esquema_fisico, o.tabla_fisica), 'UPDATE')
    LOOP
        RAISE WARNING '4: meta.objeto «%» es editable pero app_web no puede actualizar % (el CRUD genérico dará 42501)', r.clave, r.t;
    END LOOP;
END $$;

-- ── 5. Bajo el rol de la web ────────────────────────────────────────────────────────
SET LOCAL ROLE app_web;

DO $$
DECLARE
    pid int; jid bigint; eid uuid; n bigint;
BEGIN
    IF current_user <> 'app_web' THEN RAISE EXCEPTION '5: current_user = %', current_user; END IF;

    -- Prohibido: 42501.
    BEGIN
        INSERT INTO indicadores.observacion (serie_id, nivel, codigo_ine, periodo, valor) VALUES (1, 'x', 'x', 'x', 1);
        RAISE EXCEPTION '5: el INSERT en indicadores.observacion no falló';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        REFRESH MATERIALIZED VIEW world.subregion_boundary;
        RAISE EXCEPTION '5: el REFRESH directo no falló';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        UPDATE ops.job SET estado = 'done' WHERE false;
        RAISE EXCEPTION '5: UPDATE ops.job.estado no falló';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        UPDATE raw.raw_sources SET name = name WHERE false;
        RAISE EXCEPTION '5: UPDATE raw.raw_sources.name no falló';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        INSERT INTO geo.municipio (codigo_ine, nombre) VALUES ('99999', 'prueba');
        RAISE EXCEPTION '5: INSERT en geo.municipio no falló';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        UPDATE geo.entidad SET nombre = nombre WHERE false;
        RAISE EXCEPTION '5: UPDATE geo.entidad no falló';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        CREATE TABLE public.app_web_prueba (x int);
        RAISE EXCEPTION '5: CREATE TABLE en public no falló';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;

    -- Permitido, con sus triggers.
    INSERT INTO elections.partido (id, sigla, nombre, color_hex, canonico_id)
    SELECT nid, 'PRB', 'Prueba app_web', '#123456', nid FROM nextval('elections.partido_id_seq') nid
    RETURNING id, entity_id INTO pid, eid;
    IF eid IS NULL THEN RAISE EXCEPTION '5: el trigger de entities no dio entity_id al partido'; END IF;
    UPDATE elections.partido SET nombre = 'Prueba app_web 2' WHERE id = pid;
    UPDATE elections.partido SET deleted_at = now() WHERE id = pid;

    INSERT INTO analysis.saved_view (kind, label, payload) VALUES ('query', 'prueba app_web', '{}');
    INSERT INTO ops.job (comando, args, origen, solicitado_por, dedupe_key)
    VALUES ('catalog-load', '{}', 'web', 'verify_app_web', NULL) RETURNING id INTO jid;
    UPDATE ops.job SET cancel_solicitado = true WHERE id = jid;
    UPDATE raw.raw_sources SET ingestion_status = ingestion_status, updated_at = now() WHERE false;
    UPDATE staging.unmapped_raw_records SET reviewed = true WHERE false;
    PERFORM 1 FROM elections.espectro WHERE false FOR UPDATE;

    -- La gestión de territorios se puede llamar (la respuesta de dominio no importa).
    BEGIN
        PERFORM geo.gestion_editar(-1, 'prueba', NULL, NULL);
    EXCEPTION
        WHEN insufficient_privilege THEN RAISE EXCEPTION '5: geo.gestion_editar da 42501: %', SQLERRM;
        WHEN OTHERS THEN NULL;
    END;
    PERFORM world.refrescar_subregiones();
END $$;

RESET ROLE;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.audit_log WHERE table_name = 'elections.partido' AND changed_by = 'app_web'
                    AND changed_at = now()) THEN
        RAISE EXCEPTION '5: el trigger de auditoría no escribió como app_web';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM elections.partido_historia h JOIN elections.partido p ON p.id = h.partido_id
                    WHERE p.sigla = 'PRB' AND h.nombre = 'Prueba app_web 2') THEN
        RAISE EXCEPTION '5: el trigger de partido_historia no escribió';
    END IF;
    IF (SELECT ispopulated FROM pg_matviews WHERE schemaname = 'world' AND matviewname = 'subregion_boundary') IS NOT TRUE THEN
        RAISE EXCEPTION '5: world.refrescar_subregiones() no pobló la vista';
    END IF;
END $$;

ROLLBACK;
\echo OK
