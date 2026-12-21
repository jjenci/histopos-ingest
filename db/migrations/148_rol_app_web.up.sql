-- 148 · Rol `app_web`: la barrera de escritura de la web pasa de código a BD.
--
-- Hasta aquí la web se conectaba con el mismo rol que la ingesta, y que solo escribiera
-- en `analysis.*`, `ops.job`, `meta.*` y las excepciones del contrato lo garantizaba
-- `web/lib/ingesta/sqlBuilder.ts` (que se queda como defensa en profundidad). Esta
-- migración crea el rol con los permisos mínimos que la app usa hoy; la matriz entera,
-- objeto a objeto y con la ruta de la app que la necesita, está en `docs/rol-app-web.md`.
--
-- Lo que NO hace, a propósito:
--   * Ni contraseña ni LOGIN: un rol con contraseña no puede versionarse. El LOGIN se da
--     a mano (o en el bootstrap) con `ALTER ROLE app_web LOGIN PASSWORD ...`, ver la doc.
--   * Ni SUPERUSER ni BYPASSRLS, ni Row Level Security (no hay usuarios todavía).
--   * No toca al rol de la ingesta ni al del worker.
--
-- El rol es global del clúster: `IF NOT EXISTS`, porque otra BD del mismo clúster puede
-- haberlo creado ya. Los GRANT, en cambio, son de esta BD.
--
-- Nota: la 147 no existe. Es un número saltado a propósito (estuvo reservado y no se
-- usó); no hay que reutilizarlo.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_web') THEN
        CREATE ROLE app_web NOLOGIN;
    END IF;
END $$;
-- Si el rol ya existía, se le quitan los atributos peligrosos; el LOGIN no se toca (lo
-- gobierna el alta manual, y quitárselo cortaría la web en un `up` repetido).
ALTER ROLE app_web NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

-- ── 1. Lectura amplia ───────────────────────────────────────────────────────────────
-- La web lee de todo lo canónico (mapas, explorador, /ingesta, linaje). `ALL TABLES`
-- cubre tablas, vistas y vistas materializadas. Las DEFAULT PRIVILEGES valen para las
-- tablas que cree en el futuro el rol que migra (el que ejecuta esta migración).
GRANT USAGE ON SCHEMA analysis, elections, geo, hist, indicadores, meta, ops, raw,
                      staging, world, public TO app_web;
GRANT SELECT ON ALL TABLES IN SCHEMA analysis, elections, geo, hist, indicadores, meta, ops,
                                     raw, staging, world, public TO app_web;
ALTER DEFAULT PRIVILEGES IN SCHEMA analysis, elections, geo, hist, indicadores, meta, ops,
                                   raw, staging, world, public
    GRANT SELECT ON TABLES TO app_web;

-- ── 2. `analysis.*`: el espacio propio de la app ────────────────────────────────────
GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA analysis TO app_web;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA analysis TO app_web;
ALTER DEFAULT PRIVILEGES IN SCHEMA analysis GRANT INSERT, UPDATE, DELETE ON TABLES TO app_web;
ALTER DEFAULT PRIVILEGES IN SCHEMA analysis GRANT USAGE ON SEQUENCES TO app_web;

-- ── 3. Metamodelo y registros nativos ───────────────────────────────────────────────
-- Columnas dinámicas (la UI de Modelo elige qué cambia): permiso de tabla.
GRANT INSERT, UPDATE, DELETE ON meta.registro, meta.campo TO app_web;
GRANT INSERT, UPDATE ON meta.objeto, meta.tipo_relacion TO app_web;
GRANT USAGE ON SEQUENCE meta.objeto_id_seq, meta.campo_id_seq, meta.tipo_relacion_id_seq
    TO app_web;

-- ── 4. Cola de jobs: encolar y pedir cancelación, nada más ─────────────────────────
-- Nunca `estado`, `worker_id`, `exit_code`...: eso es del worker.
GRANT INSERT (comando, args, origen, solicitado_por, dedupe_key) ON ops.job TO app_web;
GRANT UPDATE (cancel_solicitado) ON ops.job TO app_web;
GRANT USAGE ON SEQUENCE ops.job_id_seq TO app_web;

-- ── 5. `raw` y `staging`: solo el estado operativo humano ───────────────────────────
GRANT UPDATE (ingestion_status, license, updated_at) ON raw.raw_sources TO app_web;
GRANT INSERT (source_id, evidence_url, observed_at, license_name, license_text,
              attribution_text, captured_by) ON raw.raw_license_evidence TO app_web;
GRANT USAGE ON SEQUENCE raw.raw_license_evidence_id_seq TO app_web;
GRANT UPDATE (reviewed) ON staging.unmapped_raw_records TO app_web;

-- ── 6. Grafo de entidades y auditoría ───────────────────────────────────────────────
-- `entities` y `audit_log` los escriben triggers (no SECURITY DEFINER) cuando la app
-- toca tablas canónicas: `entities_auto_register`, `meta.registro_auto_register` y
-- `audit_log_trigger`. Corren como el rol de la sesión, así que necesitan el INSERT.
GRANT INSERT (entity_type) ON public.entities TO app_web;
GRANT INSERT (table_name, operation, entity_id, changed_by, old_data, new_data)
    ON public.audit_log TO app_web;
GRANT USAGE ON SEQUENCE public.audit_log_id_seq TO app_web;
GRANT INSERT (from_entity_id, to_entity_id, rel_type, valid_from, metadata)
    ON public.relationships TO app_web;
GRANT UPDATE (valid_to) ON public.relationships TO app_web;
GRANT DELETE ON public.relationships TO app_web;

-- ── 7. Excepciones de /admin: elections.*, indicadores.indicador, atributos de geo.* ─
GRANT INSERT (id, sigla, nombre, color_hex, canonico_id) ON elections.partido TO app_web;
GRANT UPDATE (sigla, nombre, color_hex, canonico_id, deleted_at) ON elections.partido TO app_web;
GRANT USAGE ON SEQUENCE elections.partido_id_seq TO app_web;
-- Trigger `partido_historia_track` (al renombrar o recolorear un partido).
GRANT INSERT (partido_id, nombre, color_hex) ON elections.partido_historia TO app_web;
GRANT UPDATE (valid_to) ON elections.partido_historia TO app_web;
GRANT USAGE ON SEQUENCE elections.partido_historia_id_seq TO app_web;

GRANT INSERT (id, label, color_hex, orden) ON elections.bloque TO app_web;
GRANT UPDATE (label, color_hex, orden) ON elections.bloque TO app_web;
GRANT DELETE ON elections.bloque TO app_web;

-- `SELECT ... FOR UPDATE` sobre espectro exige UPDATE en alguna columna: lo da este GRANT.
GRANT INSERT (familia, bloque_id, valid_from) ON elections.espectro TO app_web;
GRANT UPDATE (bloque_id, valid_to) ON elections.espectro TO app_web;
GRANT DELETE ON elections.espectro TO app_web;

-- CRUD genérico de /ingesta/datos (objeto `eleccion`).
GRANT UPDATE (denominacion, fecha, tipo, source_id, deleted_at) ON elections.eleccion TO app_web;

GRANT INSERT (codigo, nombre, unidad_defecto, descripcion) ON indicadores.indicador TO app_web;
GRANT UPDATE (nombre, unidad_defecto, descripcion) ON indicadores.indicador TO app_web;
GRANT DELETE ON indicadores.indicador TO app_web;

-- Atributos de geo.* (/admin/ubicaciones, reasignación sin la 132 y CRUD genérico).
-- Nunca `id`, `entity_id` ni `geom`.
GRANT UPDATE (nombre) ON geo.nacion TO app_web;
GRANT UPDATE (nombre, codigo, deleted_at) ON geo.comunidad_autonoma TO app_web;
GRANT UPDATE (nombre, escanos_congreso, ca_id, codigo_ine, deleted_at) ON geo.provincia TO app_web;
GRANT UPDATE (nombre, poblacion, provincia_id, deleted_at) ON geo.municipio TO app_web;

-- ── 8. Gestión de territorios (132) como SECURITY DEFINER ───────────────────────────
-- Las 14 entradas que llama la app corren como su dueño (el rol que migra), así que
-- `app_web` no necesita escribir `geo.entidad*` ni `world.*`. `search_path` fijado para
-- que nadie pueda colar un objeto homónimo en un esquema propio.
--
-- INVARIANTE: `app_web` nunca escribe en `geo.entidad*`. El SQL dinámico de estas
-- funciones (`EXECUTE format('UPDATE %s ...', c.tabla)`) toma la tabla de
-- `geo.gestion_contrapartes`, que sale de `geo.entidad` y se filtra además contra una
-- lista cerrada (`c.tabla IN ('geo.nacion', ...)`). Si algún día `app_web` pudiera
-- escribir en `geo.entidad*`, esa invariante tendría que revisarse antes.
--
-- Cualquier `CREATE OR REPLACE FUNCTION` posterior sobre estas 14 debe repetir
-- `SECURITY DEFINER SET search_path = ...` (lo vigila `test_rol_app_web.py`).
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
        EXECUTE format('ALTER FUNCTION %s SECURITY DEFINER SET search_path = geo, world, public, pg_temp', f);
        EXECUTE format('REVOKE EXECUTE ON FUNCTION %s FROM PUBLIC', f);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO app_web', f);
    END LOOP;
END $$;

-- Dentro de una función definer `current_user` es el dueño: el registro de cambios
-- tiene que guardar quién llamó de verdad.
ALTER TABLE geo.entidad_cambio ALTER COLUMN usuario SET DEFAULT session_user;

-- ── 9. Refresco de subregiones ──────────────────────────────────────────────────────
-- `REFRESH MATERIALIZED VIEW` solo lo puede hacer el dueño. La app lo pide tras una
-- gestión que cambia contornos de país (`refrescar_subregiones` en el resultado).
-- CONCURRENTLY no admite una vista sin poblar (BD recién creada): entonces, sin él.
CREATE FUNCTION world.refrescar_subregiones() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = world, public, pg_temp AS $$
BEGIN
    IF (SELECT ispopulated FROM pg_catalog.pg_matviews
         WHERE schemaname = 'world' AND matviewname = 'subregion_boundary') THEN
        REFRESH MATERIALIZED VIEW CONCURRENTLY world.subregion_boundary;
    ELSE
        REFRESH MATERIALIZED VIEW world.subregion_boundary;
    END IF;
END $$;
COMMENT ON FUNCTION world.refrescar_subregiones() IS
    'Refresca world.subregion_boundary como su dueño, para que app_web (148) pueda pedirlo sin ser dueña de la vista.';
REVOKE EXECUTE ON FUNCTION world.refrescar_subregiones() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION world.refrescar_subregiones() TO app_web;
