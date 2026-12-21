-- Gestion manual de territorios (132): crear, editar, mover, cerrar y borrar
-- entidades del modelo unico (080) y sus fronteras, con ESPEJO en el modelo viejo.
--
-- POR QUE. La web estrena /admin/territorios: un panel para dar de alta paises y
-- subniveles, cambiarlos de padre, cerrarlos y retocar sus contornos. La fuente de
-- verdad es geo.entidad*, pero el mapa principal sigue leyendo world.* y geo.* (la
-- fase 5 del strangler no ha llegado). Sin espejo, un cambio no se veria en el mapa
-- y, peor, geo.sincronizar_admin_area (131) lo desharia en el siguiente empuje de
-- worldgeo (renombra desde admin_area.name, borra la arista si parent_id difiere y
-- reescribe la frontera por su origen). Por eso cada operacion, en UNA transaccion:
--   1. cambia el modelo unico (versionando por vigencia: nada se pisa, se cierra),
--   2. proyecta el estado VIGENTE HOY sobre las tablas viejas (geo.gestion_espejar),
--   3. deja constancia en geo.entidad_cambio (cuyo max(id) es la version del mapa).
--
-- Contrato con la web: cada funcion devuelve
--   {id, avisos: [{codigo, mensaje}], espejo: [texto], refrescar_subregiones: bool}
-- y falla con SQLSTATE propios y mensajes legibles:
--   DM001 ciclo · DM002 tiene datos / viene de carga · DM003 tiene hijos vigentes
--   DM004 vigencia o parametro invalido · DM005 geometria invalida · DM404 no existe
-- La previsualizacion de la web llama a la misma funcion y hace ROLLBACK.
--
-- Fuera de alcance (avisan en vez de espejar): crear filas de world.admin_area,
-- mover divisiones a otro nivel, cambiar codigos ISO de world.country.

-- ───────────────────────── registro de cambios ─────────────────────────

CREATE TABLE geo.entidad_cambio (
    id         bigserial PRIMARY KEY,
    en         timestamptz NOT NULL DEFAULT now(),
    operacion  text NOT NULL,
    -- Sin FK: el registro sobrevive al borrado fisico de la entidad.
    entidad_id bigint,
    params     jsonb NOT NULL DEFAULT '{}',
    resultado  jsonb,
    usuario    text NOT NULL DEFAULT current_user
);
CREATE INDEX ix_entidad_cambio_entidad ON geo.entidad_cambio (entidad_id, id DESC);
COMMENT ON TABLE geo.entidad_cambio IS
    'Una fila por operacion de gestion manual (geo.gestion_*). max(id) es la version que usa la web para invalidar las geometrias cacheadas del mapa.';

-- ───────────────────────── utilidades ─────────────────────────

CREATE OR REPLACE FUNCTION geo.gestion_res(p_id bigint DEFAULT NULL)
RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_build_object('id', p_id, 'avisos', '[]'::jsonb, 'espejo', '[]'::jsonb,
                              'refrescar_subregiones', false)
$$;

-- Junta el resultado de una operacion anidada en el de la que la llamo (el id es el
-- de la exterior).
CREATE OR REPLACE FUNCTION geo.gestion_unir(a jsonb, b jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
    SELECT a || jsonb_build_object(
        'avisos', COALESCE(a->'avisos', '[]') || COALESCE(b->'avisos', '[]'),
        'espejo', COALESCE(a->'espejo', '[]') || COALESCE(b->'espejo', '[]'),
        'refrescar_subregiones', COALESCE((a->>'refrescar_subregiones')::boolean, false)
                              OR COALESCE((b->>'refrescar_subregiones')::boolean, false))
$$;

CREATE OR REPLACE FUNCTION geo.gestion_avisar(r jsonb, p_codigo text, p_mensaje text)
RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_set(r, '{avisos}', COALESCE(r->'avisos', '[]')
                     || jsonb_build_array(jsonb_build_object('codigo', p_codigo, 'mensaje', p_mensaje)))
$$;

CREATE OR REPLACE FUNCTION geo.gestion_anotar(r jsonb, p_texto text)
RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_set(r, '{espejo}', COALESCE(r->'espejo', '[]') || to_jsonb(p_texto))
$$;

CREATE OR REPLACE FUNCTION geo.gestion_entidad(p_id bigint)
RETURNS geo.entidad LANGUAGE plpgsql STABLE AS $$
DECLARE e geo.entidad;
BEGIN
    SELECT * INTO e FROM geo.entidad WHERE id = p_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'No existe la entidad %', p_id USING ERRCODE = 'DM404';
    END IF;
    RETURN e;
END $$;

-- Un solo gestor a la vez: las comprobaciones (ciclos, solapes) y el espejo leen
-- estado que otra operacion concurrente podria estar cambiando.
CREATE OR REPLACE FUNCTION geo.gestion_bloquear()
RETURNS void LANGUAGE sql AS $$
    SELECT pg_advisory_xact_lock(hashtext('geo.gestion'))
$$;

CREATE OR REPLACE FUNCTION geo.gestion_registrar(p_op text, p_entidad bigint, p_params jsonb, p_res jsonb)
RETURNS void LANGUAGE sql AS $$
    INSERT INTO geo.entidad_cambio (operacion, entidad_id, params, resultado)
    VALUES (p_op, p_entidad, COALESCE(p_params, '{}'), p_res)
$$;

CREATE OR REPLACE FUNCTION geo.gestion_version()
RETURNS bigint LANGUAGE sql STABLE AS $$
    SELECT COALESCE(max(id), 0) FROM geo.entidad_cambio
$$;

-- Geometria apta para una frontera: 2D, 4326, valida, solo poligonos y sin astillas.
CREATE OR REPLACE FUNCTION geo.gestion_limpiar_geom(p_geom geometry, p_umbral_km2 float8 DEFAULT 0.0001)
RETURNS geometry LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE g geometry;
BEGIN
    IF p_geom IS NULL THEN
        RAISE EXCEPTION 'Falta la geometria' USING ERRCODE = 'DM005';
    END IF;
    g := ST_Force2D(p_geom);
    IF ST_SRID(g) = 0 THEN
        g := ST_SetSRID(g, 4326);
    ELSIF ST_SRID(g) <> 4326 THEN
        g := ST_Transform(g, 4326);
    END IF;
    g := ST_CollectionExtract(ST_MakeValid(g), 3);
    SELECT ST_Multi(ST_Collect(d.geom)) INTO g
      FROM ST_Dump(g) d
     WHERE ST_Area(d.geom::geography) >= p_umbral_km2 * 1e6;
    IF g IS NULL OR ST_IsEmpty(g) THEN
        RAISE EXCEPTION 'La geometria no contiene poligonos (o solo astillas de menos de % km2)', p_umbral_km2
              USING ERRCODE = 'DM005';
    END IF;
    RETURN g;
END $$;

-- ───────────────────────── contrapartes en el modelo viejo ─────────────────────────
-- Donde vive hoy cada entidad fuera del modelo unico (reglas de la 081 y la 131):
--   * geo.comunidad_autonoma/provincia/municipio: origen_modelo + codigo_legacy (=id).
--   * geo.nacion: comparte entity_id (Espana es origen world.country).
--   * world.country / world.subregion: origen_modelo + codigo_legacy.
--   * world.admin_area: por el codigo de su fuente (esquema = source_id) o por
--     world_admin_area; NO por origen: las 71 espanolas casadas conservan origen geo.*.
-- `fuente_id` es la cartografia con la que esa tabla esta alineada.
CREATE OR REPLACE FUNCTION geo.gestion_contrapartes(p_entidad bigint)
RETURNS TABLE (tabla text, clave text, fuente_id text)
LANGUAGE sql STABLE AS $$
    SELECT e.origen_modelo, e.codigo_legacy,
           COALESCE((SELECT n.geom_source_id FROM geo.nivel n
                      WHERE n.key = CASE e.origen_modelo WHEN 'geo.comunidad_autonoma' THEN 'ccaa'
                                                         WHEN 'geo.provincia' THEN 'provincia'
                                                         ELSE 'municipio' END),
                    'ign_cnig_lineas_limite')
      FROM geo.entidad e
     WHERE e.id = p_entidad
       AND e.origen_modelo IN ('geo.comunidad_autonoma', 'geo.provincia', 'geo.municipio')
    UNION
    SELECT 'geo.nacion', n.id::text,
           COALESCE((SELECT geom_source_id FROM geo.nivel WHERE key = 'nacion'), 'ign_cnig_lineas_limite')
      FROM geo.entidad e JOIN geo.nacion n ON n.entity_id = e.entity_id
     WHERE e.id = p_entidad
    UNION
    SELECT 'world.country', e.codigo_legacy, NULL
      FROM geo.entidad e WHERE e.id = p_entidad AND e.origen_modelo = 'world.country'
    UNION
    SELECT 'world.subregion', e.codigo_legacy, 'un_m49'
      FROM geo.entidad e WHERE e.id = p_entidad AND e.origen_modelo = 'world.subregion'
    UNION
    SELECT 'world.admin_area', a.id::text, a.source_id
      FROM geo.entidad_codigo k
      JOIN world.admin_area a ON a.source_id = k.esquema AND a.source_code = k.codigo
     WHERE k.entidad_id = p_entidad
    UNION
    SELECT 'world.admin_area', a.id::text, a.source_id
      FROM geo.entidad_codigo k
      JOIN world.admin_area a ON k.esquema = 'world_admin_area' AND a.id::text = k.codigo
     WHERE k.entidad_id = p_entidad
$$;

-- Arista belongs_to del grafo viejo (la que pinta la jerarquia del mapa espanol):
-- deja abierta la que va a p_padre (NULL = ninguna), cerrando la anterior en p_fecha.
CREATE OR REPLACE FUNCTION geo.gestion_belongs_to(p_hijo uuid, p_padre uuid, p_fecha date)
RETURNS boolean LANGUAGE plpgsql AS $$
BEGIN
    IF p_padre IS NOT NULL AND EXISTS (
        SELECT 1 FROM public.relationships
         WHERE from_entity_id = p_hijo AND rel_type = 'belongs_to' AND valid_to IS NULL
           AND to_entity_id = p_padre) THEN
        RETURN false;
    END IF;
    IF p_padre IS NULL AND NOT EXISTS (
        SELECT 1 FROM public.relationships
         WHERE from_entity_id = p_hijo AND rel_type = 'belongs_to' AND valid_to IS NULL) THEN
        RETURN false;
    END IF;
    UPDATE public.relationships SET valid_to = p_fecha
     WHERE from_entity_id = p_hijo AND rel_type = 'belongs_to' AND valid_to IS NULL
       AND valid_from < p_fecha;
    DELETE FROM public.relationships
     WHERE from_entity_id = p_hijo AND rel_type = 'belongs_to' AND valid_to IS NULL
       AND valid_from >= p_fecha;
    IF p_padre IS NOT NULL THEN
        INSERT INTO public.relationships (from_entity_id, to_entity_id, rel_type, valid_from)
        VALUES (p_hijo, p_padre, 'belongs_to', p_fecha);
    END IF;
    RETURN true;
END $$;

-- ───────────────────────── espejo ─────────────────────────
-- Proyecta el estado VIGENTE HOY de la entidad sobre sus contrapartes viejas.
-- Idempotente: solo escribe lo que difiere, y lo que escribe lo anota en `espejo`.
-- Una operacion con fecha futura no cambia el estado de hoy: se espejara cuando se
-- vuelva a llamar (boton "Re-espejar" de la web) llegado el dia.
CREATE OR REPLACE FUNCTION geo.gestion_espejar(p_entidad bigint)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    e      geo.entidad := geo.gestion_entidad(p_entidad);
    r      jsonb := geo.gestion_res(p_entidad);
    hoy    date := current_date;
    vivo   boolean;
    cerrada boolean;
    c      record;
    j      record;
    pc     record;
    f      record;
    n      bigint;
    v_pe   geo.entidad;
    v_aa   world.admin_area;
    v_paa  world.admin_area;
    v_tol  float8;
    v_tabla text;
    v_ine  text;
    v_padre_geo record;
    v_nuevo_id bigint;
BEGIN
    vivo    := e.vigencia @> hoy;
    cerrada := NOT upper_inf(e.vigencia) AND upper(e.vigencia) <= hoy;

    IF NOT vivo AND NOT cerrada THEN
        RETURN geo.gestion_avisar(r, 'futura',
            format('«%s» empieza el %s: el mapa principal lo reflejara al re-espejar ese dia.',
                   e.nombre, lower(e.vigencia)));
    END IF;

    -- 0. Alta en geo.* de lo creado a mano bajo la cadena espanola: si cuelga (IGN)
    --    de una CCAA/provincia/nacion, tiene su codigo INE y un contorno IGN vigente,
    --    el mapa espanol puede pintarlo. Sin alguna de las tres, aviso.
    IF vivo AND e.origen_modelo IS NULL AND e.tipo = 'territorio' THEN
        SELECT j2.padre_id, pc2.tabla, pc2.clave, j2.fuente_id INTO v_padre_geo
          FROM geo.entidad_jerarquia j2
          CROSS JOIN LATERAL geo.gestion_contrapartes(j2.padre_id) pc2
         WHERE j2.hijo_id = p_entidad AND j2.tipo = 'contiene' AND j2.vigencia @> hoy
           AND pc2.tabla IN ('geo.nacion', 'geo.comunidad_autonoma', 'geo.provincia')
           AND pc2.fuente_id = j2.fuente_id
         LIMIT 1;
        IF FOUND THEN
            v_tabla := CASE v_padre_geo.tabla WHEN 'geo.nacion' THEN 'geo.comunidad_autonoma'
                                              WHEN 'geo.comunidad_autonoma' THEN 'geo.provincia'
                                              ELSE 'geo.municipio' END;
            SELECT k.codigo INTO v_ine FROM geo.entidad_codigo k
             WHERE k.entidad_id = p_entidad AND k.vigencia @> hoy
               AND k.esquema = CASE v_tabla WHEN 'geo.comunidad_autonoma' THEN 'ine_ccaa'
                                            WHEN 'geo.provincia' THEN 'ine_provincia'
                                            ELSE 'ine_municipio' END
             ORDER BY k.primario DESC LIMIT 1;
            SELECT fr.geom INTO f FROM geo.entidad_frontera fr
             WHERE fr.entidad_id = p_entidad AND fr.fuente_id = v_padre_geo.fuente_id
               AND fr.vigencia @> hoy AND GeometryType(fr.geom) = 'MULTIPOLYGON'
             ORDER BY lower(fr.vigencia) DESC NULLS LAST LIMIT 1;
            IF v_ine IS NULL OR f IS NULL THEN
                r := geo.gestion_avisar(r, 'sin_alta_geo', format(
                    'Para que «%s» aparezca en el mapa de Espana (%s) faltan: %s.', e.nombre, v_tabla,
                    concat_ws(' y ',
                        CASE WHEN v_ine IS NULL THEN 'su codigo INE' END,
                        CASE WHEN f IS NULL THEN 'un contorno vigente en ' || v_padre_geo.fuente_id END)));
            ELSE
                IF v_tabla = 'geo.comunidad_autonoma' THEN
                    INSERT INTO geo.comunidad_autonoma (codigo, nombre, geom, entity_id)
                    VALUES (v_ine, e.nombre, f.geom, e.entity_id) RETURNING id INTO v_nuevo_id;
                ELSIF v_tabla = 'geo.provincia' THEN
                    INSERT INTO geo.provincia (codigo_ine, nombre, ca_id, geom, entity_id)
                    VALUES (v_ine, e.nombre, v_padre_geo.clave::smallint, f.geom, e.entity_id)
                    RETURNING id INTO v_nuevo_id;
                ELSE
                    INSERT INTO geo.municipio (codigo_ine, nombre, provincia_id, geom, entity_id)
                    VALUES (v_ine, e.nombre, v_padre_geo.clave::smallint, f.geom, e.entity_id)
                    RETURNING id INTO v_nuevo_id;
                END IF;
                UPDATE geo.entidad SET origen_modelo = v_tabla, codigo_legacy = v_nuevo_id::text
                 WHERE id = p_entidad;
                -- La frontera pasa a ser la del modelo viejo: la 081 la habria copiado asi.
                e.origen_modelo := v_tabla;
                e.codigo_legacy := v_nuevo_id::text;
                r := geo.gestion_anotar(r, format('alta en %s (id %s)', v_tabla, v_nuevo_id));
            END IF;
        END IF;
    END IF;

    -- 1. Nombre y vida de cada contraparte.
    FOR c IN SELECT * FROM geo.gestion_contrapartes(p_entidad) LOOP
        IF c.tabla IN ('geo.nacion', 'geo.comunidad_autonoma', 'geo.provincia', 'geo.municipio') THEN
            EXECUTE format('UPDATE %s SET nombre = $1 WHERE id = $2 AND nombre IS DISTINCT FROM $1', c.tabla)
              USING e.nombre, c.clave::int;
            GET DIAGNOSTICS n = ROW_COUNT;
            IF n > 0 THEN r := geo.gestion_anotar(r, format('%s %s: nombre', c.tabla, c.clave)); END IF;
            IF cerrada THEN
                EXECUTE format('UPDATE %s SET deleted_at = $1 WHERE id = $2 AND deleted_at IS NULL', c.tabla)
                  USING upper(e.vigencia)::timestamptz, c.clave::int;
                GET DIAGNOSTICS n = ROW_COUNT;
                IF n > 0 THEN r := geo.gestion_anotar(r, format('%s %s: dada de baja', c.tabla, c.clave)); END IF;
            ELSE
                EXECUTE format('UPDATE %s SET deleted_at = NULL WHERE id = $1 AND deleted_at IS NOT NULL', c.tabla)
                  USING c.clave::int;
                GET DIAGNOSTICS n = ROW_COUNT;
                IF n > 0 THEN r := geo.gestion_anotar(r, format('%s %s: reactivada', c.tabla, c.clave)); END IF;
            END IF;
            IF c.tabla <> 'geo.nacion' AND cerrada THEN
                IF geo.gestion_belongs_to(e.entity_id, NULL, upper(e.vigencia)) THEN
                    r := geo.gestion_anotar(r, 'belongs_to cerrada');
                END IF;
            END IF;

        ELSIF c.tabla = 'world.country' THEN
            UPDATE world.country SET name_es = e.nombre
             WHERE id = c.clave::smallint AND name_es IS DISTINCT FROM e.nombre;
            GET DIAGNOSTICS n = ROW_COUNT;
            IF n > 0 THEN r := geo.gestion_anotar(r, format('world.country %s: nombre', c.clave)); END IF;
            IF cerrada THEN
                DELETE FROM world.country_boundary WHERE country_id = c.clave::smallint;
                GET DIAGNOSTICS n = ROW_COUNT;
                IF n > 0 THEN
                    r := geo.gestion_anotar(r, format('world.country %s: %s contornos retirados del mapa', c.clave, n));
                    r := r || '{"refrescar_subregiones": true}';
                    r := geo.gestion_avisar(r, 'pais_cerrado',
                        'world.country no tiene vigencia: el pais se conserva (sus codigos ISO los usan los indicadores) pero sin contorno en el mapa actual.');
                END IF;
            END IF;

        ELSIF c.tabla = 'world.admin_area' THEN
            UPDATE world.admin_area SET name = e.nombre
             WHERE id = c.clave::bigint AND name IS DISTINCT FROM e.nombre;
            GET DIAGNOSTICS n = ROW_COUNT;
            IF n > 0 THEN r := geo.gestion_anotar(r, format('world.admin_area %s: nombre', c.clave)); END IF;
            IF cerrada THEN
                DELETE FROM world.admin_area WHERE id = c.clave::bigint;
                GET DIAGNOSTICS n = ROW_COUNT;
                IF n > 0 THEN
                    r := geo.gestion_anotar(r, format('world.admin_area %s: retirada', c.clave));
                    r := geo.gestion_avisar(r, 'admin_area_retirada', format(
                        'La division %s de %s se ha retirado del mapa; un nuevo empuje de worldgeo la volveria a traer.',
                        c.clave, c.fuente_id));
                END IF;
            END IF;

        ELSIF c.tabla = 'world.subregion' THEN
            UPDATE world.subregion SET name_es = e.nombre
             WHERE code = c.clave AND name_es IS DISTINCT FROM e.nombre;
            GET DIAGNOSTICS n = ROW_COUNT;
            IF n > 0 THEN r := geo.gestion_anotar(r, format('world.subregion %s: nombre', c.clave)); END IF;
        END IF;
    END LOOP;

    IF NOT vivo THEN
        RETURN r;
    END IF;

    -- 2. Padres vigentes hoy, por fuente.
    FOR j IN SELECT * FROM geo.entidad_jerarquia
              WHERE hijo_id = p_entidad AND tipo = 'contiene' AND vigencia @> hoy LOOP
        v_pe := geo.gestion_entidad(j.padre_id);
        FOR c IN SELECT * FROM geo.gestion_contrapartes(p_entidad) WHERE fuente_id = j.fuente_id
                    OR (tabla = 'world.country' AND j.fuente_id = 'un_m49') LOOP

            IF c.tabla IN ('geo.comunidad_autonoma', 'geo.provincia', 'geo.municipio') THEN
                SELECT * INTO pc FROM geo.gestion_contrapartes(j.padre_id)
                 WHERE tabla = CASE c.tabla WHEN 'geo.comunidad_autonoma' THEN 'geo.nacion'
                                            WHEN 'geo.provincia' THEN 'geo.comunidad_autonoma'
                                            ELSE 'geo.provincia' END
                 LIMIT 1;
                IF NOT FOUND THEN
                    r := geo.gestion_avisar(r, 'sin_espejo_jerarquia', format(
                        'El mapa de Espana solo encadena nacion > CCAA > provincia > municipio: «%s» (%s) bajo «%s» no se refleja.',
                        e.nombre, c.tabla, v_pe.nombre));
                    CONTINUE;
                END IF;
                IF c.tabla = 'geo.provincia' THEN
                    UPDATE geo.provincia SET ca_id = pc.clave::smallint
                     WHERE id = c.clave::smallint AND ca_id IS DISTINCT FROM pc.clave::smallint;
                    GET DIAGNOSTICS n = ROW_COUNT;
                ELSIF c.tabla = 'geo.municipio' THEN
                    UPDATE geo.municipio SET provincia_id = pc.clave::smallint
                     WHERE id = c.clave::int AND provincia_id IS DISTINCT FROM pc.clave::smallint;
                    GET DIAGNOSTICS n = ROW_COUNT;
                ELSE
                    n := 0;
                END IF;
                IF n > 0 THEN r := geo.gestion_anotar(r, format('%s %s: padre %s', c.tabla, c.clave, pc.clave)); END IF;
                IF geo.gestion_belongs_to(e.entity_id, v_pe.entity_id,
                                          LEAST(COALESCE(lower(j.vigencia), hoy), hoy)) THEN
                    r := geo.gestion_anotar(r, 'belongs_to -> ' || v_pe.nombre);
                END IF;

            ELSIF c.tabla = 'world.admin_area' THEN
                SELECT * INTO v_aa FROM world.admin_area WHERE id = c.clave::bigint;
                SELECT a.* INTO v_paa FROM geo.gestion_contrapartes(j.padre_id) pc2
                  JOIN world.admin_area a ON a.id = pc2.clave::bigint
                 WHERE pc2.tabla = 'world.admin_area' AND pc2.fuente_id = j.fuente_id LIMIT 1;
                IF FOUND THEN
                    IF v_paa.level + 1 <> v_aa.level THEN
                        r := geo.gestion_avisar(r, 'sin_espejo_nivel', format(
                            'En %s «%s» es ADM%s y «%s» ADM%s: mover entre niveles no se refleja en el mapa.',
                            j.fuente_id, e.nombre, v_aa.level, v_pe.nombre, v_paa.level));
                        CONTINUE;
                    END IF;
                    UPDATE world.admin_area SET parent_id = v_paa.id, country_id = v_paa.country_id
                     WHERE id = v_aa.id
                       AND (parent_id IS DISTINCT FROM v_paa.id OR country_id IS DISTINCT FROM v_paa.country_id);
                    GET DIAGNOSTICS n = ROW_COUNT;
                ELSIF v_pe.origen_modelo = 'world.country' THEN
                    IF v_aa.level <> 1 THEN
                        r := geo.gestion_avisar(r, 'sin_espejo_nivel', format(
                            'En %s «%s» es ADM%s: solo un ADM1 cuelga directamente de un pais en el mapa.',
                            j.fuente_id, e.nombre, v_aa.level));
                        CONTINUE;
                    END IF;
                    UPDATE world.admin_area SET parent_id = NULL, country_id = v_pe.codigo_legacy::smallint
                     WHERE id = v_aa.id
                       AND (parent_id IS NOT NULL OR country_id IS DISTINCT FROM v_pe.codigo_legacy::smallint);
                    GET DIAGNOSTICS n = ROW_COUNT;
                ELSE
                    r := geo.gestion_avisar(r, 'sin_espejo_jerarquia', format(
                        '«%s» no tiene division ni pais en %s: la arista no se refleja en el mapa.',
                        v_pe.nombre, j.fuente_id));
                    CONTINUE;
                END IF;
                IF n > 0 THEN
                    r := geo.gestion_anotar(r, format('world.admin_area %s: padre', v_aa.id));
                    -- Los descendientes cambian de pais con ella.
                    WITH RECURSIVE baja AS (
                        SELECT id FROM world.admin_area WHERE parent_id = v_aa.id
                        UNION ALL
                        SELECT a.id FROM world.admin_area a JOIN baja b ON a.parent_id = b.id
                    )
                    UPDATE world.admin_area a
                       SET country_id = (SELECT country_id FROM world.admin_area WHERE id = v_aa.id)
                      FROM baja b
                     WHERE a.id = b.id
                       AND a.country_id IS DISTINCT FROM (SELECT country_id FROM world.admin_area WHERE id = v_aa.id);
                    GET DIAGNOSTICS n = ROW_COUNT;
                    IF n > 0 THEN r := geo.gestion_anotar(r, format('world.admin_area: %s descendientes cambian de pais', n)); END IF;
                END IF;

            ELSIF c.tabla = 'world.country' AND j.fuente_id = 'un_m49' THEN
                IF v_pe.origen_modelo <> 'world.subregion' THEN
                    r := geo.gestion_avisar(r, 'sin_espejo_jerarquia',
                        format('En un_m49 un pais cuelga de una subregion; «%s» no lo es.', v_pe.nombre));
                    CONTINUE;
                END IF;
                UPDATE world.country c2
                   SET subregion_code = s.code, subregion = s.name_en, region_un = s.region_en
                  FROM world.subregion s
                 WHERE c2.id = c.clave::smallint AND s.code = v_pe.codigo_legacy
                   AND c2.subregion_code IS DISTINCT FROM s.code;
                GET DIAGNOSTICS n = ROW_COUNT;
                IF n > 0 THEN
                    r := geo.gestion_anotar(r, format('world.country %s: subregion %s', c.clave, v_pe.codigo_legacy));
                    r := r || '{"refrescar_subregiones": true}';
                END IF;
            END IF;
        END LOOP;
    END LOOP;

    -- 3. Contornos vigentes hoy, por fuente.
    FOR c IN SELECT * FROM geo.gestion_contrapartes(p_entidad) LOOP
        IF c.tabla = 'world.country' THEN
            -- Una fila de country_boundary por fuente de world.source con contorno vigente;
            -- la que se quedo sin contorno vigente se retira.
            FOR f IN SELECT DISTINCT ON (fr.fuente_id) fr.fuente_id, fr.geom
                       FROM geo.entidad_frontera fr
                       JOIN world.source s ON s.source_id = fr.fuente_id
                      WHERE fr.entidad_id = p_entidad AND fr.vigencia @> hoy
                        AND GeometryType(fr.geom) = 'MULTIPOLYGON'
                      ORDER BY fr.fuente_id, lower(fr.vigencia) DESC NULLS LAST LOOP
                INSERT INTO world.country_boundary (country_id, source_id, geom)
                VALUES (c.clave::smallint, f.fuente_id, f.geom)
                ON CONFLICT (country_id, source_id) DO UPDATE SET geom = EXCLUDED.geom
                 WHERE world.country_boundary.geom::bytea <> EXCLUDED.geom::bytea;
                GET DIAGNOSTICS n = ROW_COUNT;
                IF n > 0 THEN
                    r := geo.gestion_anotar(r, format('world.country_boundary %s/%s: contorno', c.clave, f.fuente_id));
                    r := r || '{"refrescar_subregiones": true}';
                END IF;
            END LOOP;
            DELETE FROM world.country_boundary b
             WHERE b.country_id = c.clave::smallint
               AND NOT EXISTS (SELECT 1 FROM geo.entidad_frontera fr
                                WHERE fr.entidad_id = p_entidad AND fr.fuente_id = b.source_id
                                  AND fr.vigencia @> hoy AND GeometryType(fr.geom) = 'MULTIPOLYGON');
            GET DIAGNOSTICS n = ROW_COUNT;
            IF n > 0 THEN
                r := geo.gestion_anotar(r, format('world.country_boundary %s: %s contornos retirados', c.clave, n));
                r := r || '{"refrescar_subregiones": true}';
            END IF;
        ELSIF c.fuente_id IS NOT NULL THEN
            SELECT fr.geom INTO f FROM geo.entidad_frontera fr
             WHERE fr.entidad_id = p_entidad AND fr.fuente_id = c.fuente_id AND fr.vigencia @> hoy
               AND GeometryType(fr.geom) = 'MULTIPOLYGON'
             ORDER BY lower(fr.vigencia) DESC NULLS LAST LIMIT 1;
            IF NOT FOUND THEN
                CONTINUE;
            END IF;
            IF c.tabla = 'world.admin_area' THEN
                SELECT simplify_tolerance INTO v_tol FROM world.admin_area WHERE id = c.clave::bigint;
                UPDATE world.admin_area
                   SET geom = f.geom,
                       geom_simplificada = ST_Multi(ST_SimplifyPreserveTopology(f.geom, COALESCE(v_tol, 0.01)))
                 WHERE id = c.clave::bigint AND geom::bytea <> f.geom::bytea;
                GET DIAGNOSTICS n = ROW_COUNT;
            ELSIF c.tabla IN ('geo.nacion', 'geo.comunidad_autonoma', 'geo.provincia', 'geo.municipio') THEN
                EXECUTE format('UPDATE %s SET geom = $1 WHERE id = $2 AND geom::bytea IS DISTINCT FROM $1::bytea', c.tabla)
                  USING f.geom, c.clave::int;
                GET DIAGNOSTICS n = ROW_COUNT;
            ELSE
                n := 0;
            END IF;
            IF n > 0 THEN r := geo.gestion_anotar(r, format('%s %s: contorno', c.tabla, c.clave)); END IF;
        END IF;
    END LOOP;

    RETURN r;
END $$;

COMMENT ON FUNCTION geo.gestion_espejar(bigint) IS
    'Proyecta el estado vigente hoy de una entidad (nombre, baja, padre por fuente, contorno por fuente) sobre geo.*, world.* y relationships. Idempotente.';

-- ───────────────────────── crear / editar / codigos ─────────────────────────

CREATE OR REPLACE FUNCTION geo.gestion_crear(
    p_nombre  text,
    p_tipo    text DEFAULT 'territorio',
    p_desde   date DEFAULT NULL,
    p_padre   bigint DEFAULT NULL,
    p_fuente  text DEFAULT NULL,
    p_codigos jsonb DEFAULT '[]'
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    v_uuid uuid := gen_random_uuid();
    v_id   bigint;
    v_vig  daterange := daterange(p_desde, NULL, '[)');
    v_pa   geo.entidad;
    v_a2   text;
    v_a3   text;
    v_cid  smallint;
    v_sub  world.subregion;
    r      jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    IF btrim(COALESCE(p_nombre, '')) = '' THEN
        RAISE EXCEPTION 'Falta el nombre' USING ERRCODE = 'DM004';
    END IF;
    IF p_padre IS NOT NULL THEN
        v_pa := geo.gestion_entidad(p_padre);
        IF p_fuente IS NULL THEN
            RAISE EXCEPTION 'Para colgarla de «%» hace falta la fuente de la jerarquia', v_pa.nombre
                  USING ERRCODE = 'DM004';
        END IF;
        IF NOT v_pa.vigencia @> COALESCE(p_desde, current_date) THEN
            RAISE EXCEPTION '«%» no esta vigente el %', v_pa.nombre, COALESCE(p_desde, current_date)
                  USING ERRCODE = 'DM004';
        END IF;
    END IF;

    INSERT INTO public.entities (id, entity_type) VALUES (v_uuid, p_tipo);
    INSERT INTO geo.entidad (entity_id, tipo, nombre, vigencia)
    VALUES (v_uuid, p_tipo, btrim(p_nombre), v_vig) RETURNING id INTO v_id;
    r := geo.gestion_res(v_id);

    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
    SELECT v_id, btrim(x->>'esquema'), btrim(x->>'codigo'), COALESCE((x->>'primario')::boolean, false), v_vig
      FROM jsonb_array_elements(COALESCE(p_codigos, '[]')) x
     WHERE btrim(COALESCE(x->>'codigo', '')) <> '';

    IF p_padre IS NOT NULL THEN
        INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id, vigencia)
        VALUES (p_padre, v_id, 'contiene', p_fuente, v_vig);
    END IF;

    -- Pais nuevo: world.country exige los dos ISO; con ellos queda en el mapa mundial
    -- (sin contorno hasta que se le ponga uno) y la 131 le colgara sus divisiones.
    SELECT codigo INTO v_a2 FROM geo.entidad_codigo WHERE entidad_id = v_id AND esquema = 'iso_3166_1_alpha2';
    SELECT codigo INTO v_a3 FROM geo.entidad_codigo WHERE entidad_id = v_id AND esquema = 'iso_3166_1_alpha3';
    IF p_tipo = 'territorio' AND v_a2 IS NOT NULL AND v_a3 IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM world.country WHERE iso_a2 = upper(v_a2) OR iso_a3 = upper(v_a3)) THEN
            r := geo.gestion_avisar(r, 'pais_existente', format(
                'world.country ya tiene %s/%s: la entidad nueva no se espeja en el mapa mundial.', v_a2, v_a3));
        ELSE
            IF v_pa.origen_modelo = 'world.subregion' THEN
                SELECT * INTO v_sub FROM world.subregion WHERE code = v_pa.codigo_legacy;
            END IF;
            INSERT INTO world.country (iso_a2, iso_a3, iso_num, name_en, name_es, subregion_code, subregion, region_un)
            VALUES (upper(v_a2), upper(v_a3),
                    (SELECT codigo FROM geo.entidad_codigo WHERE entidad_id = v_id AND esquema = 'iso_3166_1_numeric'),
                    btrim(p_nombre), btrim(p_nombre), v_sub.code, v_sub.name_en, v_sub.region_en)
            RETURNING id INTO v_cid;
            UPDATE geo.entidad SET origen_modelo = 'world.country', codigo_legacy = v_cid::text WHERE id = v_id;
            r := geo.gestion_anotar(r, format('alta en world.country (id %s)', v_cid));
        END IF;
    END IF;

    IF p_desde IS NOT NULL AND p_desde > current_date THEN
        r := geo.gestion_avisar(r, 'futura', 'Empieza en el futuro: el mapa principal la reflejara al re-espejar ese dia.');
    ELSE
        r := geo.gestion_unir(r, geo.gestion_espejar(v_id));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM geo.gestion_contrapartes(v_id)) THEN
        r := geo.gestion_avisar(r, 'solo_modelo_unico',
            'Existe solo en el modelo unico (explorador de agentes): el mapa principal no la pinta.');
    END IF;
    PERFORM geo.gestion_registrar('crear', v_id, jsonb_build_object(
        'nombre', p_nombre, 'tipo', p_tipo, 'desde', p_desde, 'padre', p_padre,
        'fuente', p_fuente, 'codigos', p_codigos), r);
    RETURN r;
END $$;

-- Campos NULL = no se tocan. La vigencia llega como texto de daterange ('[2020-01-01,)').
CREATE OR REPLACE FUNCTION geo.gestion_editar(
    p_entidad  bigint,
    p_nombre   text DEFAULT NULL,
    p_tipo     text DEFAULT NULL,
    p_vigencia daterange DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    e geo.entidad;
    r jsonb := geo.gestion_res(p_entidad);
BEGIN
    PERFORM geo.gestion_bloquear();
    e := geo.gestion_entidad(p_entidad);
    IF p_nombre IS NOT NULL AND btrim(p_nombre) = '' THEN
        RAISE EXCEPTION 'El nombre no puede quedar vacio' USING ERRCODE = 'DM004';
    END IF;
    IF p_vigencia IS NOT NULL AND isempty(p_vigencia) THEN
        RAISE EXCEPTION 'La vigencia no puede quedar vacia' USING ERRCODE = 'DM004';
    END IF;
    UPDATE geo.entidad
       SET nombre = COALESCE(btrim(p_nombre), nombre),
           tipo = COALESCE(p_tipo, tipo),
           vigencia = COALESCE(p_vigencia, vigencia),
           actualizado_en = now()
     WHERE id = p_entidad;
    IF p_vigencia IS NOT NULL AND p_vigencia IS DISTINCT FROM e.vigencia THEN
        r := geo.gestion_avisar(r, 'vigencia_sin_cascada',
            'La vigencia de la entidad cambia sola: aristas, codigos y contornos conservan la suya (para cerrarlo todo, usa «Cerrar»).');
    END IF;
    IF e.origen_modelo IN ('world.admin_area') AND p_nombre IS NOT NULL THEN
        r := geo.gestion_avisar(r, 'pisable', 'El nombre se espeja en world.admin_area; un empuje de worldgeo con otro nombre lo volveria a cambiar.');
    END IF;
    r := geo.gestion_unir(r, geo.gestion_espejar(p_entidad));
    PERFORM geo.gestion_registrar('editar', p_entidad, jsonb_strip_nulls(jsonb_build_object(
        'nombre', p_nombre, 'tipo', p_tipo, 'vigencia', p_vigencia::text)), r);
    RETURN r;
END $$;

CREATE OR REPLACE FUNCTION geo.gestion_codigo_poner(
    p_entidad bigint, p_esquema text, p_codigo text,
    p_primario boolean DEFAULT false, p_desde date DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    e geo.entidad;
    r jsonb := geo.gestion_res(p_entidad);
    v_vig daterange;
BEGIN
    PERFORM geo.gestion_bloquear();
    e := geo.gestion_entidad(p_entidad);
    IF btrim(COALESCE(p_esquema, '')) = '' OR btrim(COALESCE(p_codigo, '')) = '' THEN
        RAISE EXCEPTION 'Faltan el esquema o el codigo' USING ERRCODE = 'DM004';
    END IF;
    v_vig := CASE WHEN p_desde IS NULL THEN e.vigencia ELSE daterange(p_desde, upper(e.vigencia), '[)') END;
    IF isempty(v_vig) THEN
        RAISE EXCEPTION 'La fecha % queda fuera de la vigencia de «%»', p_desde, e.nombre USING ERRCODE = 'DM004';
    END IF;
    IF p_primario THEN
        UPDATE geo.entidad_codigo SET primario = false
         WHERE entidad_id = p_entidad AND esquema = p_esquema AND codigo <> btrim(p_codigo);
    END IF;
    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
    VALUES (p_entidad, btrim(p_esquema), btrim(p_codigo), p_primario, v_vig)
    ON CONFLICT (entidad_id, esquema, codigo) DO UPDATE
       SET primario = EXCLUDED.primario, vigencia = EXCLUDED.vigencia;
    IF p_esquema LIKE 'iso_3166_1_%' AND e.origen_modelo = 'world.country' THEN
        r := geo.gestion_avisar(r, 'sin_espejo_codigo', 'Los codigos ISO de world.country no se cambian desde aqui.');
    END IF;
    PERFORM geo.gestion_registrar('codigo_poner', p_entidad, jsonb_build_object(
        'esquema', p_esquema, 'codigo', p_codigo, 'primario', p_primario, 'desde', p_desde), r);
    RETURN r;
END $$;

-- Cierra un codigo en p_fecha (lo libera para otra entidad); sin fecha, o si empezaba
-- ese mismo dia o despues, lo borra.
CREATE OR REPLACE FUNCTION geo.gestion_codigo_cerrar(
    p_entidad bigint, p_esquema text, p_codigo text, p_fecha date DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    r jsonb := geo.gestion_res(p_entidad);
    k geo.entidad_codigo;
BEGIN
    PERFORM geo.gestion_bloquear();
    PERFORM geo.gestion_entidad(p_entidad);
    SELECT * INTO k FROM geo.entidad_codigo
     WHERE entidad_id = p_entidad AND esquema = p_esquema AND codigo = p_codigo;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'La entidad % no tiene el codigo %:%', p_entidad, p_esquema, p_codigo USING ERRCODE = 'DM404';
    END IF;
    IF p_fecha IS NULL OR (NOT lower_inf(k.vigencia) AND lower(k.vigencia) >= p_fecha) THEN
        DELETE FROM geo.entidad_codigo WHERE entidad_id = p_entidad AND esquema = p_esquema AND codigo = p_codigo;
    ELSE
        UPDATE geo.entidad_codigo SET vigencia = daterange(lower(vigencia), p_fecha, '[)')
         WHERE entidad_id = p_entidad AND esquema = p_esquema AND codigo = p_codigo;
    END IF;
    PERFORM geo.gestion_registrar('codigo_cerrar', p_entidad, jsonb_build_object(
        'esquema', p_esquema, 'codigo', p_codigo, 'fecha', p_fecha), r);
    RETURN r;
END $$;

-- ───────────────────────── fronteras ─────────────────────────

-- Pone p_geom (ya limpia) como contorno de la entidad en la fuente desde p_desde.
--   'version'    (por defecto): cierra el vigente en p_desde y abre uno nuevo; el
--                mismo dia, corrige en sitio. Nada se pierde.
--   'correccion': reemplaza la forma del vigente sin tocar fechas (subida erronea).
-- El origen (origen_modelo, origen_id) del modelo viejo viaja SIEMPRE a la fila
-- vigente: asi la sincronizacion de la 131, que hace upsert por origen, encuentra
-- la forma nueva y no la pisa; la cerrada queda como 'gestion_hist'.
CREATE OR REPLACE FUNCTION geo._gestion_frontera_poner(
    p_entidad bigint, p_fuente text, p_geom geometry, p_desde date,
    p_modo text DEFAULT 'version', p_certeza text DEFAULT NULL, p_vigencia_cierta daterange DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    e      geo.entidad := geo.gestion_entidad(p_entidad);
    r      jsonb := geo.gestion_res(p_entidad);
    v      geo.entidad_frontera;
    v_tol  float8;
    v_hasta date;
    v_id   bigint;
    v_om   text;
    v_oi   text;
    v_fecha date := COALESCE(p_desde, current_date);
BEGIN
    IF p_modo NOT IN ('version', 'correccion') THEN
        RAISE EXCEPTION 'Modo % desconocido', p_modo USING ERRCODE = 'DM004';
    END IF;
    IF btrim(COALESCE(p_fuente, '')) = '' THEN
        RAISE EXCEPTION 'Falta la fuente del contorno' USING ERRCODE = 'DM004';
    END IF;
    SELECT * INTO v FROM geo.entidad_frontera
     WHERE entidad_id = p_entidad AND fuente_id = p_fuente AND vigencia @> v_fecha
       AND GeometryType(geom) = 'MULTIPOLYGON'
     ORDER BY lower(vigencia) DESC NULLS LAST LIMIT 1;

    v_tol := CASE
        WHEN v.origen_modelo = 'world.country_boundary' OR e.origen_modelo = 'world.country' THEN 0.05
        WHEN v.origen_modelo = 'world.admin_area' THEN
            (SELECT simplify_tolerance FROM world.admin_area WHERE id::text = v.origen_id)
    END;
    v_tol := COALESCE(v_tol, 0.01);

    IF v.id IS NOT NULL AND (p_modo = 'correccion' OR (NOT lower_inf(v.vigencia) AND lower(v.vigencia) >= v_fecha)) THEN
        UPDATE geo.entidad_frontera
           SET geom = p_geom,
               geom_simple = ST_Multi(ST_SimplifyPreserveTopology(p_geom, v_tol)),
               certeza = COALESCE(p_certeza, certeza),
               vigencia_cierta = COALESCE(p_vigencia_cierta, vigencia_cierta)
         WHERE id = v.id;
        v_id := v.id;
        r := geo.gestion_anotar(r, format('contorno %s corregido en sitio', v.id));
    ELSIF v.id IS NOT NULL THEN
        v_om := CASE WHEN v.origen_modelo IS NULL OR v.origen_modelo = 'gestion_hist' THEN 'gestion' ELSE v.origen_modelo END;
        v_oi := CASE WHEN v_om = 'gestion' AND v.origen_modelo IS DISTINCT FROM 'gestion'
                     THEN gen_random_uuid()::text ELSE v.origen_id END;
        UPDATE geo.entidad_frontera
           SET vigencia = daterange(lower(vigencia), v_fecha, '[)'),
               vigencia_cierta = CASE WHEN vigencia_cierta IS NULL THEN NULL
                                      WHEN isempty(vigencia_cierta * daterange(NULL, v_fecha, '[)')) THEN NULL
                                      ELSE vigencia_cierta * daterange(NULL, v_fecha, '[)') END,
               origen_modelo = 'gestion_hist',
               origen_id = gen_random_uuid()::text
         WHERE id = v.id;
        INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, vigencia, vigencia_cierta, certeza,
                                          geom, geom_simple, origen_modelo, origen_id)
        VALUES (p_entidad, p_fuente, daterange(v_fecha, upper(v.vigencia), '[)'), p_vigencia_cierta,
                COALESCE(p_certeza, v.certeza), p_geom, ST_Multi(ST_SimplifyPreserveTopology(p_geom, v_tol)),
                v_om, v_oi)
        RETURNING id INTO v_id;
        r := geo.gestion_anotar(r, format('contorno %s cerrado el %s; nuevo %s', v.id, v_fecha, v_id));
    ELSE
        SELECT min(lower(vigencia)) INTO v_hasta FROM geo.entidad_frontera
         WHERE entidad_id = p_entidad AND fuente_id = p_fuente AND lower(vigencia) > v_fecha
           AND GeometryType(geom) = 'MULTIPOLYGON';
        INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, vigencia, vigencia_cierta, certeza,
                                          geom, geom_simple, origen_modelo, origen_id)
        VALUES (p_entidad, p_fuente,
                -- Sin fecha y sin ningun otro contorno en la fuente: el de toda la vida de la entidad.
                CASE WHEN p_desde IS NULL AND NOT EXISTS (
                         SELECT 1 FROM geo.entidad_frontera WHERE entidad_id = p_entidad AND fuente_id = p_fuente
                            AND GeometryType(geom) = 'MULTIPOLYGON')
                     THEN daterange(lower(e.vigencia), upper(e.vigencia), '[)')
                     ELSE daterange(v_fecha, v_hasta, '[)') END,
                p_vigencia_cierta, p_certeza, p_geom, ST_Multi(ST_SimplifyPreserveTopology(p_geom, v_tol)),
                'gestion', gen_random_uuid()::text)
        RETURNING id INTO v_id;
        r := geo.gestion_anotar(r, format('contorno nuevo %s en %s', v_id, p_fuente));
    END IF;

    IF EXISTS (SELECT 1 FROM geo.entidad_frontera a JOIN geo.entidad_frontera b
                 ON b.entidad_id = a.entidad_id AND b.fuente_id = a.fuente_id AND b.id <> a.id
                AND b.vigencia && a.vigencia AND GeometryType(b.geom) = 'MULTIPOLYGON'
                WHERE a.id = v_id) THEN
        RAISE EXCEPTION 'Dos contornos de «%» en % se solapan en el tiempo', e.nombre, p_fuente USING ERRCODE = 'DM004';
    END IF;

    r := r || jsonb_build_object('frontera_id', v_id);
    IF v_fecha > current_date THEN
        r := geo.gestion_avisar(r, 'futura', format('El contorno de «%s» empieza el %s: el mapa lo reflejara ese dia.', e.nombre, v_fecha));
    ELSE
        r := geo.gestion_unir(r, geo.gestion_espejar(p_entidad));
    END IF;
    RETURN r;
END $$;

CREATE OR REPLACE FUNCTION geo.gestion_frontera_poner(
    p_entidad bigint, p_fuente text, p_geom geometry, p_desde date DEFAULT NULL,
    p_modo text DEFAULT 'version', p_certeza text DEFAULT NULL, p_vigencia_cierta daterange DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    g geometry;
    r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    g := geo.gestion_limpiar_geom(p_geom);
    r := geo._gestion_frontera_poner(p_entidad, p_fuente, g, p_desde, p_modo, p_certeza, p_vigencia_cierta);
    PERFORM geo.gestion_registrar('frontera_poner', p_entidad, jsonb_build_object(
        'fuente', p_fuente, 'desde', p_desde, 'modo', p_modo,
        'area_km2', round((ST_Area(g::geography) / 1e6)::numeric, 3), 'n_puntos', ST_NPoints(g)), r);
    RETURN r;
END $$;

CREATE OR REPLACE FUNCTION geo.gestion_frontera_copiar(
    p_entidad bigint, p_fuente_origen text, p_fuente_destino text,
    p_desde date DEFAULT NULL, p_modo text DEFAULT 'version'
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    g geometry;
    r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    SELECT geom INTO g FROM geo.entidad_frontera
     WHERE entidad_id = p_entidad AND fuente_id = p_fuente_origen
       AND vigencia @> COALESCE(p_desde, current_date) AND GeometryType(geom) = 'MULTIPOLYGON'
     ORDER BY lower(vigencia) DESC NULLS LAST LIMIT 1;
    IF g IS NULL THEN
        RAISE EXCEPTION 'La entidad % no tiene contorno vigente en %', p_entidad, p_fuente_origen USING ERRCODE = 'DM404';
    END IF;
    r := geo._gestion_frontera_poner(p_entidad, p_fuente_destino, geo.gestion_limpiar_geom(g), p_desde, p_modo);
    PERFORM geo.gestion_registrar('frontera_copiar', p_entidad, jsonb_build_object(
        'origen', p_fuente_origen, 'destino', p_fuente_destino, 'desde', p_desde, 'modo', p_modo), r);
    RETURN r;
END $$;

-- Contorno = union de los contornos de sus hijos vigentes (en la jerarquia de una
-- fuente, con las formas de otra o de la misma).
CREATE OR REPLACE FUNCTION geo.gestion_frontera_derivar(
    p_entidad bigint, p_fuente_jerarquia text, p_fuente_frontera text DEFAULT NULL,
    p_desde date DEFAULT NULL, p_modo text DEFAULT 'version'
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    e geo.entidad;
    v_fecha date := COALESCE(p_desde, current_date);
    v_ff text := COALESCE(p_fuente_frontera, p_fuente_jerarquia);
    n_hijos int;
    n_con int;
    sin_forma text;
    g geometry;
    r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    e := geo.gestion_entidad(p_entidad);
    WITH hijos AS (
        SELECT DISTINCT j.hijo_id FROM geo.entidad_jerarquia j
         WHERE j.padre_id = p_entidad AND j.tipo = 'contiene' AND j.fuente_id = p_fuente_jerarquia
           AND j.vigencia @> v_fecha
    ), formas AS (
        SELECT h.hijo_id, he.nombre,
               (SELECT f.geom FROM geo.entidad_frontera f
                 WHERE f.entidad_id = h.hijo_id AND f.fuente_id = v_ff AND f.vigencia @> v_fecha
                   AND GeometryType(f.geom) = 'MULTIPOLYGON'
                 ORDER BY lower(f.vigencia) DESC NULLS LAST LIMIT 1) AS geom
          FROM hijos h JOIN geo.entidad he ON he.id = h.hijo_id
    )
    SELECT count(*), count(geom), ST_UnaryUnion(ST_Collect(geom)),
           string_agg(CASE WHEN geom IS NULL THEN nombre END, ', ')
      INTO n_hijos, n_con, g, sin_forma
      FROM formas;
    IF n_hijos = 0 THEN
        RAISE EXCEPTION '«%» no tiene hijos vigentes en % el %', e.nombre, p_fuente_jerarquia, v_fecha USING ERRCODE = 'DM004';
    END IF;
    IF n_con = 0 THEN
        RAISE EXCEPTION 'Ninguno de los % hijos de «%» tiene contorno en %', n_hijos, e.nombre, v_ff USING ERRCODE = 'DM005';
    END IF;
    r := geo._gestion_frontera_poner(p_entidad, v_ff, geo.gestion_limpiar_geom(g), p_desde, p_modo);
    IF n_con < n_hijos THEN
        r := geo.gestion_avisar(r, 'hijos_sin_contorno', format(
            '%s de %s hijos no tienen contorno en %s y quedan fuera: %s', n_hijos - n_con, n_hijos, v_ff, left(sin_forma, 300)));
    END IF;
    PERFORM geo.gestion_registrar('frontera_derivar', p_entidad, jsonb_build_object(
        'fuente_jerarquia', p_fuente_jerarquia, 'fuente_frontera', v_ff, 'desde', p_desde,
        'hijos', n_hijos, 'con_contorno', n_con), r);
    RETURN r;
END $$;

-- Cadena de ancestros (incluida la propia) en una fuente y fecha, de abajo arriba.
CREATE OR REPLACE FUNCTION geo.gestion_ancestros(p_entidad bigint, p_fuente text, p_fecha date)
RETURNS bigint[] LANGUAGE sql STABLE AS $$
    WITH RECURSIVE sube(id, camino) AS (
        SELECT p_entidad, ARRAY[p_entidad]
        UNION ALL
        SELECT j.padre_id, s.camino || j.padre_id
          FROM sube s
          JOIN LATERAL (SELECT padre_id FROM geo.entidad_jerarquia
                         WHERE hijo_id = s.id AND tipo = 'contiene' AND fuente_id = p_fuente
                           AND vigencia @> p_fecha
                         ORDER BY padre_id LIMIT 1) j ON true
         WHERE NOT j.padre_id = ANY (s.camino) AND cardinality(s.camino) < 32
    )
    SELECT camino FROM sube ORDER BY cardinality(camino) DESC LIMIT 1
$$;

-- Pasa la parte S del contorno de p_de al de p_a: A' = A - S, B' = B ∪ S. Con
-- propagar, repite en los ancestros de cada lado hasta el ancestro comun (un
-- municipio que cambia de provincia y de CCAA cambia las dos CCAA; Espana no).
CREATE OR REPLACE FUNCTION geo._gestion_frontera_transferir(
    p_de bigint, p_a bigint, p_parte geometry, p_fuente text, p_fecha date, p_propagar boolean
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    r      jsonb := geo.gestion_res(p_de);
    s      geometry := geo.gestion_limpiar_geom(p_parte);
    v_fecha date := COALESCE(p_fecha, current_date);
    cad_de bigint[];
    cad_a  bigint[];
    lado_de bigint[];
    lado_a  bigint[];
    x      bigint;
    g      geometry;
    nuevo  geometry;
    v_cubre float8;
BEGIN
    IF p_propagar THEN
        cad_de := geo.gestion_ancestros(p_de, p_fuente, v_fecha);
        cad_a  := geo.gestion_ancestros(p_a, p_fuente, v_fecha);
        lado_de := ARRAY(SELECT u FROM unnest(cad_de) WITH ORDINALITY t(u, i)
                          WHERE i < COALESCE((SELECT min(i2) FROM unnest(cad_de) WITH ORDINALITY t2(u2, i2)
                                               WHERE u2 = ANY (cad_a)), cardinality(cad_de) + 1)
                          ORDER BY i);
        lado_a := ARRAY(SELECT u FROM unnest(cad_a) WITH ORDINALITY t(u, i)
                         WHERE i < COALESCE((SELECT min(i2) FROM unnest(cad_a) WITH ORDINALITY t2(u2, i2)
                                              WHERE u2 = ANY (cad_de)), cardinality(cad_a) + 1)
                         ORDER BY i);
    ELSE
        lado_de := ARRAY[p_de];
        lado_a := ARRAY[p_a];
    END IF;

    FOREACH x IN ARRAY lado_de LOOP
        SELECT geom INTO g FROM geo.entidad_frontera
         WHERE entidad_id = x AND fuente_id = p_fuente AND vigencia @> v_fecha AND GeometryType(geom) = 'MULTIPOLYGON'
         ORDER BY lower(vigencia) DESC NULLS LAST LIMIT 1;
        IF g IS NULL THEN
            r := geo.gestion_avisar(r, 'sin_contorno', format('«%s» no tiene contorno en %s: no se le resta nada.',
                                    (SELECT nombre FROM geo.entidad WHERE id = x), p_fuente));
            CONTINUE;
        END IF;
        IF x = p_de THEN
            v_cubre := ST_Area(ST_Intersection(g, s)::geography) / NULLIF(ST_Area(s::geography), 0);
            IF v_cubre < 0.9 THEN
                r := geo.gestion_avisar(r, 'parte_ajena', format(
                    'Solo el %s%% de la parte transferida estaba dentro de «%s».', round((v_cubre * 100)::numeric, 1),
                    (SELECT nombre FROM geo.entidad WHERE id = x)));
            END IF;
        END IF;
        nuevo := ST_CollectionExtract(ST_MakeValid(ST_Difference(g, s)), 3);
        IF nuevo IS NULL OR ST_IsEmpty(nuevo) OR ST_Area(nuevo::geography) < 100 THEN
            RAISE EXCEPTION '«%» se quedaria sin territorio: cierrala en vez de transferirlo todo',
                  (SELECT nombre FROM geo.entidad WHERE id = x) USING ERRCODE = 'DM005';
        END IF;
        r := geo.gestion_unir(r, geo._gestion_frontera_poner(x, p_fuente, geo.gestion_limpiar_geom(nuevo), v_fecha));
    END LOOP;

    FOREACH x IN ARRAY lado_a LOOP
        SELECT geom INTO g FROM geo.entidad_frontera
         WHERE entidad_id = x AND fuente_id = p_fuente AND vigencia @> v_fecha AND GeometryType(geom) = 'MULTIPOLYGON'
         ORDER BY lower(vigencia) DESC NULLS LAST LIMIT 1;
        nuevo := CASE WHEN g IS NULL THEN s ELSE ST_Union(g, s) END;
        IF g IS NULL THEN
            r := geo.gestion_avisar(r, 'contorno_nuevo', format('«%s» no tenia contorno en %s: recibe solo la parte transferida.',
                                    (SELECT nombre FROM geo.entidad WHERE id = x), p_fuente));
        END IF;
        r := geo.gestion_unir(r, geo._gestion_frontera_poner(x, p_fuente, geo.gestion_limpiar_geom(nuevo), v_fecha));
    END LOOP;
    RETURN r || jsonb_build_object('transferido_km2', round((ST_Area(s::geography) / 1e6)::numeric, 3));
END $$;

-- La parte se da como geometria o como la entidad cuyo contorno se transfiere.
CREATE OR REPLACE FUNCTION geo.gestion_frontera_transferir(
    p_de bigint, p_a bigint, p_fuente text, p_parte geometry DEFAULT NULL,
    p_parte_entidad bigint DEFAULT NULL, p_fecha date DEFAULT NULL, p_propagar boolean DEFAULT true
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    g geometry := p_parte;
    r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    PERFORM geo.gestion_entidad(p_de);
    PERFORM geo.gestion_entidad(p_a);
    IF p_de = p_a THEN
        RAISE EXCEPTION 'Origen y destino son la misma entidad' USING ERRCODE = 'DM004';
    END IF;
    IF g IS NULL AND p_parte_entidad IS NOT NULL THEN
        SELECT geom INTO g FROM geo.entidad_frontera
         WHERE entidad_id = p_parte_entidad AND fuente_id = p_fuente
           AND vigencia @> COALESCE(p_fecha, current_date) AND GeometryType(geom) = 'MULTIPOLYGON'
         ORDER BY lower(vigencia) DESC NULLS LAST LIMIT 1;
    END IF;
    IF g IS NULL THEN
        RAISE EXCEPTION 'Falta la parte a transferir (geometria o entidad con contorno en %)', p_fuente USING ERRCODE = 'DM005';
    END IF;
    r := geo._gestion_frontera_transferir(p_de, p_a, g, p_fuente, p_fecha, p_propagar);
    r := r || jsonb_build_object('id', p_de);
    PERFORM geo.gestion_registrar('frontera_transferir', p_de, jsonb_build_object(
        'a', p_a, 'fuente', p_fuente, 'parte_entidad', p_parte_entidad, 'fecha', p_fecha,
        'propagar', p_propagar, 'km2', r->'transferido_km2'), r);
    RETURN r;
END $$;

-- Fechas y certeza de una fila de contorno (la forma no: para eso, poner).
CREATE OR REPLACE FUNCTION geo.gestion_frontera_editar(
    p_frontera bigint, p_vigencia daterange DEFAULT NULL,
    p_vigencia_cierta daterange DEFAULT NULL, p_certeza text DEFAULT NULL,
    p_quitar_cierta boolean DEFAULT false
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    v geo.entidad_frontera;
    r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    SELECT * INTO v FROM geo.entidad_frontera WHERE id = p_frontera;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'No existe el contorno %', p_frontera USING ERRCODE = 'DM404';
    END IF;
    IF p_vigencia IS NOT NULL AND isempty(p_vigencia) THEN
        RAISE EXCEPTION 'La vigencia no puede quedar vacia' USING ERRCODE = 'DM004';
    END IF;
    UPDATE geo.entidad_frontera
       SET vigencia = COALESCE(p_vigencia, vigencia),
           vigencia_cierta = CASE WHEN p_quitar_cierta THEN NULL ELSE COALESCE(p_vigencia_cierta, vigencia_cierta) END,
           certeza = COALESCE(p_certeza, certeza)
     WHERE id = p_frontera;
    IF EXISTS (SELECT 1 FROM geo.entidad_frontera a JOIN geo.entidad_frontera b
                 ON b.entidad_id = a.entidad_id AND b.fuente_id = a.fuente_id AND b.id <> a.id
                AND b.vigencia && a.vigencia AND GeometryType(b.geom) = GeometryType(a.geom)
                WHERE a.id = p_frontera) THEN
        RAISE EXCEPTION 'Con esas fechas el contorno se solapa con otro de la misma entidad y fuente' USING ERRCODE = 'DM004';
    END IF;
    r := geo.gestion_unir(geo.gestion_res(v.entidad_id), geo.gestion_espejar(v.entidad_id));
    PERFORM geo.gestion_registrar('frontera_editar', v.entidad_id, jsonb_strip_nulls(jsonb_build_object(
        'frontera', p_frontera, 'vigencia', p_vigencia::text, 'vigencia_cierta', p_vigencia_cierta::text,
        'certeza', p_certeza, 'quitar_cierta', NULLIF(p_quitar_cierta, false))), r);
    RETURN r;
END $$;

CREATE OR REPLACE FUNCTION geo.gestion_frontera_borrar(p_frontera bigint)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    v geo.entidad_frontera;
    r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    SELECT * INTO v FROM geo.entidad_frontera WHERE id = p_frontera;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'No existe el contorno %', p_frontera USING ERRCODE = 'DM404';
    END IF;
    DELETE FROM geo.entidad_frontera WHERE id = p_frontera;
    r := geo.gestion_res(v.entidad_id);
    IF v.origen_modelo IN ('world.admin_area', 'world.country_boundary') THEN
        r := geo.gestion_avisar(r, 'pisable', format(
            'El contorno venia de %s: una nueva sincronizacion de esa tabla lo volveria a crear.', v.origen_modelo));
    END IF;
    IF v.origen_modelo IN ('world.admin_area', 'geo.comunidad_autonoma', 'geo.provincia', 'geo.municipio', 'geo.nacion') THEN
        r := geo.gestion_avisar(r, 'sin_espejo_borrado',
            'La tabla del mapa exige geometria: conserva la que tenia hasta que se ponga otro contorno.');
    END IF;
    r := geo.gestion_unir(r, geo.gestion_espejar(v.entidad_id));
    PERFORM geo.gestion_registrar('frontera_borrar', v.entidad_id, jsonb_build_object(
        'frontera', p_frontera, 'fuente', v.fuente_id, 'vigencia', v.vigencia::text, 'origen', v.origen_modelo), r);
    RETURN r;
END $$;

-- ───────────────────────── mover ─────────────────────────
-- Cambia el padre de p_hijo a p_padre en cada fuente desde p_fecha: la arista
-- vigente se cierra en p_fecha y se abre otra (o se corrige si empezaba ese dia).
-- Con p_transferir, el contorno del hijo en esa fuente pasa del padre viejo al
-- nuevo (y a sus ancestros hasta el comun).
CREATE OR REPLACE FUNCTION geo.gestion_mover(
    p_hijo bigint, p_padre bigint, p_fuentes text[],
    p_fecha date DEFAULT NULL, p_transferir boolean DEFAULT false
) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    h       geo.entidad;
    pa      geo.entidad;
    r       jsonb := geo.gestion_res(p_hijo);
    v_fecha date := COALESCE(p_fecha, current_date);
    f       text;
    v_e     geo.entidad_jerarquia;
    v_hasta date;
    v_viejo bigint;
    v_parte geometry;
BEGIN
    PERFORM geo.gestion_bloquear();
    h  := geo.gestion_entidad(p_hijo);
    pa := geo.gestion_entidad(p_padre);
    IF p_hijo = p_padre THEN
        RAISE EXCEPTION 'Una entidad no puede contenerse a si misma' USING ERRCODE = 'DM001';
    END IF;
    IF COALESCE(cardinality(p_fuentes), 0) = 0 THEN
        RAISE EXCEPTION 'Indica al menos una fuente de jerarquia' USING ERRCODE = 'DM004';
    END IF;
    IF NOT pa.vigencia @> v_fecha THEN
        RAISE EXCEPTION '«%» no esta vigente el %', pa.nombre, v_fecha USING ERRCODE = 'DM004';
    END IF;
    IF NOT h.vigencia @> v_fecha THEN
        RAISE EXCEPTION '«%» no esta vigente el %', h.nombre, v_fecha USING ERRCODE = 'DM004';
    END IF;

    FOREACH f IN ARRAY p_fuentes LOOP
        IF p_hijo = ANY (geo.gestion_ancestros(p_padre, f, v_fecha)) THEN
            RAISE EXCEPTION '«%» esta dentro de «%» en %: moverla ahi crearia un ciclo', pa.nombre, h.nombre, f
                  USING ERRCODE = 'DM001';
        END IF;

        v_viejo := NULL;
        SELECT * INTO v_e FROM geo.entidad_jerarquia
         WHERE hijo_id = p_hijo AND tipo = 'contiene' AND fuente_id = f AND vigencia @> v_fecha
         ORDER BY lower(vigencia) DESC NULLS LAST LIMIT 1;
        IF FOUND THEN
            v_viejo := v_e.padre_id;
            IF v_e.padre_id = p_padre THEN
                r := geo.gestion_avisar(r, 'sin_cambio', format('Ya pertenece a «%s» en %s.', pa.nombre, f));
                CONTINUE;
            END IF;
            IF lower_inf(v_e.vigencia) OR lower(v_e.vigencia) < v_fecha THEN
                UPDATE geo.entidad_jerarquia SET vigencia = daterange(lower(vigencia), v_fecha, '[)') WHERE id = v_e.id;
                INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id, vigencia)
                VALUES (p_padre, p_hijo, 'contiene', f, daterange(v_fecha, upper(v_e.vigencia), '[)'));
            ELSE
                UPDATE geo.entidad_jerarquia SET padre_id = p_padre WHERE id = v_e.id;
            END IF;
            r := geo.gestion_anotar(r, format('%s: de «%s» a «%s» desde %s', f,
                                    (SELECT nombre FROM geo.entidad WHERE id = v_viejo), pa.nombre, v_fecha));
        ELSE
            SELECT min(lower(vigencia)) INTO v_hasta FROM geo.entidad_jerarquia
             WHERE hijo_id = p_hijo AND tipo = 'contiene' AND fuente_id = f AND lower(vigencia) > v_fecha;
            INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id, vigencia)
            VALUES (p_padre, p_hijo, 'contiene', f, daterange(v_fecha, v_hasta, '[)'));
            r := geo.gestion_avisar(r, 'arista_nueva', format(
                '«%s» no tenia padre en %s el %s: se cuelga de «%s».', h.nombre, f, v_fecha, pa.nombre));
        END IF;

        IF p_transferir THEN
            IF v_viejo IS NULL THEN
                r := geo.gestion_avisar(r, 'sin_origen', format('Sin padre anterior en %s: no hay territorio que transferir.', f));
                CONTINUE;
            END IF;
            SELECT geom INTO v_parte FROM geo.entidad_frontera
             WHERE entidad_id = p_hijo AND fuente_id = f AND vigencia @> v_fecha AND GeometryType(geom) = 'MULTIPOLYGON'
             ORDER BY lower(vigencia) DESC NULLS LAST LIMIT 1;
            IF v_parte IS NULL THEN
                r := geo.gestion_avisar(r, 'sin_contorno', format('«%s» no tiene contorno en %s: no se transfiere territorio.', h.nombre, f));
            ELSE
                r := geo.gestion_unir(r, geo._gestion_frontera_transferir(v_viejo, p_padre, v_parte, f, v_fecha, true));
                r := r || jsonb_build_object('id', p_hijo);
            END IF;
        END IF;
    END LOOP;

    IF v_fecha > current_date THEN
        r := geo.gestion_avisar(r, 'futura', format('El cambio empieza el %s: el mapa principal lo reflejara al re-espejar ese dia.', v_fecha));
    ELSE
        r := geo.gestion_unir(r, geo.gestion_espejar(p_hijo));
    END IF;
    PERFORM geo.gestion_registrar('mover', p_hijo, jsonb_build_object(
        'padre', p_padre, 'fuentes', to_jsonb(p_fuentes), 'fecha', p_fecha, 'transferir', p_transferir), r);
    RETURN r;
END $$;

-- ───────────────────────── cerrar / eliminar ─────────────────────────

CREATE OR REPLACE FUNCTION geo._gestion_cerrar(p_entidad bigint, p_fecha date, p_cascada boolean, p_prof int)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    e   geo.entidad := geo.gestion_entidad(p_entidad);
    r   jsonb := geo.gestion_res(p_entidad);
    v_hijos bigint[];
    v_nombres text;
    x   bigint;
BEGIN
    IF p_prof > 24 THEN
        RAISE EXCEPTION 'Jerarquia demasiado profunda bajo «%»', e.nombre USING ERRCODE = 'DM001';
    END IF;
    SELECT array_agg(DISTINCT j.hijo_id) INTO v_hijos
      FROM geo.entidad_jerarquia j JOIN geo.entidad h ON h.id = j.hijo_id
     WHERE j.padre_id = p_entidad AND j.tipo = 'contiene'
       AND (upper_inf(j.vigencia) OR upper(j.vigencia) > p_fecha)
       AND (upper_inf(h.vigencia) OR upper(h.vigencia) > p_fecha);
    IF v_hijos IS NOT NULL THEN
        IF NOT p_cascada THEN
            SELECT string_agg(nombre, ', ' ORDER BY nombre) INTO v_nombres
              FROM (SELECT nombre FROM geo.entidad WHERE id = ANY (v_hijos) ORDER BY nombre LIMIT 8) t;
            RAISE EXCEPTION '«%» tiene % hijos vigentes despues del % (%): muevelos antes o cierra en cascada',
                  e.nombre, cardinality(v_hijos), p_fecha, v_nombres USING ERRCODE = 'DM003';
        END IF;
        FOREACH x IN ARRAY v_hijos LOOP
            -- Un hijo que ya empieza despues de la fecha no se cierra: se le quita la arista abajo.
            IF (SELECT lower_inf(vigencia) OR lower(vigencia) < p_fecha FROM geo.entidad WHERE id = x) THEN
                r := geo.gestion_unir(r, geo._gestion_cerrar(x, p_fecha, true, p_prof + 1));
            END IF;
        END LOOP;
        r := geo.gestion_avisar(r, 'cascada', format('Se cierran tambien %s hijos de «%s».', cardinality(v_hijos), e.nombre));
    END IF;

    UPDATE geo.entidad SET vigencia = daterange(lower(vigencia), p_fecha, '[)'), actualizado_en = now()
     WHERE id = p_entidad;

    DELETE FROM geo.entidad_jerarquia
     WHERE (padre_id = p_entidad OR hijo_id = p_entidad) AND NOT lower_inf(vigencia) AND lower(vigencia) >= p_fecha;
    UPDATE geo.entidad_jerarquia SET vigencia = daterange(lower(vigencia), p_fecha, '[)')
     WHERE (padre_id = p_entidad OR hijo_id = p_entidad) AND (upper_inf(vigencia) OR upper(vigencia) > p_fecha);

    DELETE FROM geo.entidad_frontera
     WHERE entidad_id = p_entidad AND NOT lower_inf(vigencia) AND lower(vigencia) >= p_fecha;
    UPDATE geo.entidad_frontera
       SET vigencia = daterange(lower(vigencia), p_fecha, '[)'),
           vigencia_cierta = CASE WHEN vigencia_cierta IS NULL THEN NULL
                                  WHEN isempty(vigencia_cierta * daterange(NULL, p_fecha, '[)')) THEN NULL
                                  ELSE vigencia_cierta * daterange(NULL, p_fecha, '[)') END
     WHERE entidad_id = p_entidad AND (upper_inf(vigencia) OR upper(vigencia) > p_fecha);

    DELETE FROM geo.entidad_codigo
     WHERE entidad_id = p_entidad AND NOT lower_inf(vigencia) AND lower(vigencia) >= p_fecha;
    UPDATE geo.entidad_codigo SET vigencia = daterange(lower(vigencia), p_fecha, '[)')
     WHERE entidad_id = p_entidad AND (upper_inf(vigencia) OR upper(vigencia) > p_fecha);

    r := geo.gestion_anotar(r, format('«%s» cerrada el %s', e.nombre, p_fecha));
    IF p_fecha <= current_date THEN
        r := geo.gestion_unir(r, geo.gestion_espejar(p_entidad));
    END IF;
    RETURN r;
END $$;

CREATE OR REPLACE FUNCTION geo.gestion_cerrar(p_entidad bigint, p_fecha date DEFAULT NULL, p_cascada boolean DEFAULT false)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    e geo.entidad;
    v_fecha date := COALESCE(p_fecha, current_date);
    r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    e := geo.gestion_entidad(p_entidad);
    IF NOT lower_inf(e.vigencia) AND lower(e.vigencia) >= v_fecha THEN
        RAISE EXCEPTION '«%» empieza el %: no se puede cerrar el %', e.nombre, lower(e.vigencia), v_fecha USING ERRCODE = 'DM004';
    END IF;
    IF NOT upper_inf(e.vigencia) AND upper(e.vigencia) <= v_fecha THEN
        RAISE EXCEPTION '«%» ya esta cerrada desde el %', e.nombre, upper(e.vigencia) USING ERRCODE = 'DM004';
    END IF;
    r := geo._gestion_cerrar(p_entidad, v_fecha, p_cascada, 0);
    IF v_fecha > current_date THEN
        r := geo.gestion_avisar(r, 'futura', format('El cierre es el %s: el mapa principal lo reflejara al re-espejar ese dia.', v_fecha));
    END IF;
    PERFORM geo.gestion_registrar('cerrar', p_entidad, jsonb_build_object('fecha', v_fecha, 'cascada', p_cascada), r);
    RETURN r;
END $$;

-- Borrado fisico: solo de lo creado a mano, sin datos colgando y que nunca fue padre.
-- Lo que viene de una carga (origen_modelo) volveria con la siguiente: se cierra.
CREATE OR REPLACE FUNCTION geo.gestion_eliminar(p_entidad bigint)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    e geo.entidad;
    r jsonb := geo.gestion_res(p_entidad);
    v_creada boolean;
    v_datos text;
BEGIN
    PERFORM geo.gestion_bloquear();
    e := geo.gestion_entidad(p_entidad);
    v_creada := EXISTS (SELECT 1 FROM geo.entidad_cambio WHERE entidad_id = p_entidad AND operacion = 'crear');
    IF e.origen_modelo IS NOT NULL AND NOT v_creada THEN
        RAISE EXCEPTION '«%» viene de una carga (%): cierrala en vez de borrarla', e.nombre, e.origen_modelo
              USING ERRCODE = 'DM002';
    END IF;
    IF EXISTS (SELECT 1 FROM geo.entidad_jerarquia WHERE padre_id = p_entidad) THEN
        RAISE EXCEPTION '«%» es o ha sido padre de otras entidades: cierrala en vez de borrarla', e.nombre
              USING ERRCODE = 'DM003';
    END IF;
    SELECT concat_ws(', ',
        CASE WHEN EXISTS (SELECT 1 FROM indicadores.observacion WHERE entidad_id = p_entidad) THEN 'observaciones de indicadores' END,
        CASE WHEN EXISTS (SELECT 1 FROM elections.jurisdiccion WHERE entidad_id = p_entidad)
               OR EXISTS (SELECT 1 FROM elections.circunscripcion WHERE entidad_id = p_entidad)
               OR EXISTS (SELECT 1 FROM elections.resultado WHERE entidad_id = p_entidad) THEN 'elecciones' END,
        CASE WHEN EXISTS (SELECT 1 FROM geo.asentamiento WHERE entidad_id = p_entidad) THEN 'datos de asentamiento' END,
        CASE WHEN EXISTS (SELECT 1 FROM indicadores.nivel_esquema WHERE entidad_fija_id = p_entidad) THEN 'niveles de indicadores' END)
      INTO v_datos;
    IF v_datos <> '' THEN
        RAISE EXCEPTION '«%» tiene datos asociados (%): cierrala en vez de borrarla', e.nombre, v_datos USING ERRCODE = 'DM002';
    END IF;

    -- Contrapartes que nacieron con ella.
    IF v_creada AND e.origen_modelo = 'world.country' THEN
        DELETE FROM world.country WHERE id = e.codigo_legacy::smallint;
        r := geo.gestion_anotar(r, format('world.country %s borrado', e.codigo_legacy));
        r := r || '{"refrescar_subregiones": true}';
    ELSIF v_creada AND e.origen_modelo IN ('geo.comunidad_autonoma', 'geo.provincia', 'geo.municipio') THEN
        EXECUTE format('DELETE FROM %s WHERE id = $1', e.origen_modelo) USING e.codigo_legacy::int;
        r := geo.gestion_anotar(r, format('%s %s borrado', e.origen_modelo, e.codigo_legacy));
    END IF;
    DELETE FROM public.relationships WHERE from_entity_id = e.entity_id OR to_entity_id = e.entity_id;
    DELETE FROM geo.entidad WHERE id = p_entidad;
    BEGIN
        DELETE FROM public.entities WHERE id = e.entity_id;
    EXCEPTION WHEN foreign_key_violation THEN
        r := geo.gestion_avisar(r, 'nodo_grafo', 'El nodo del grafo (public.entities) se conserva: otras tablas lo citan.');
    END;
    r := geo.gestion_anotar(r, format('«%s» borrada', e.nombre));
    PERFORM geo.gestion_registrar('eliminar', p_entidad, jsonb_build_object('nombre', e.nombre, 'origen', e.origen_modelo), r);
    RETURN r;
END $$;

-- Re-espejar a mano (lo que se fecho en el futuro, o tras una carga que piso algo).
CREATE OR REPLACE FUNCTION geo.gestion_reespejar(p_entidad bigint)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    r := geo.gestion_espejar(p_entidad);
    IF jsonb_array_length(r->'espejo') > 0 THEN
        PERFORM geo.gestion_registrar('espejar', p_entidad, '{}', r);
    END IF;
    RETURN r;
END $$;
