-- Baseline del esquema de DataMaps a la migración 143.
-- Generado por db/baseline/generar.sh el 2026-10-25T14:44Z desde PostgreSQL 16.4.
-- NO editar a mano: se regenera entero. Ver db/baseline/README.md.
-- Excluidas (excluir.txt y particiones de ejecución):
--   elections.eleccion_mundo
--   elections.partido_mundo
--   elections.resultado_mundo
--   elections.censo_mesa_generales_1996_03_03
--   elections.censo_mesa_generales_2000_03_12
--   elections.censo_mesa_generales_2004_03_14
--   elections.censo_mesa_generales_2008_03_09
--   elections.censo_mesa_generales_2011_11_20
--   elections.censo_mesa_generales_2015_12_20
--   elections.censo_mesa_generales_2016_06_26
--   elections.censo_mesa_generales_2019_04_28
--   elections.censo_mesa_generales_2019_11_10
--   elections.censo_mesa_generales_2023_07_23
--   elections.resultado_mesa_generales_1996_03_03
--   elections.resultado_mesa_generales_2000_03_12
--   elections.resultado_mesa_generales_2004_03_14
--   elections.resultado_mesa_generales_2008_03_09
--   elections.resultado_mesa_generales_2011_11_20
--   elections.resultado_mesa_generales_2015_12_20
--   elections.resultado_mesa_generales_2016_06_26
--   elections.resultado_mesa_generales_2019_04_28
--   elections.resultado_mesa_generales_2019_11_10
--   elections.resultado_mesa_generales_2023_07_23
--   elections.resultado_municipio_generales_1996_03_03
--   elections.resultado_municipio_generales_2000_03_12
--   elections.resultado_municipio_generales_2004_03_14
--   elections.resultado_municipio_generales_2008_03_09
--   elections.resultado_municipio_generales_2011_11_20
--   elections.resultado_municipio_generales_2015_12_20
--   elections.resultado_municipio_generales_2016_06_26
--   elections.resultado_municipio_generales_2019_04_28
--   elections.resultado_municipio_generales_2019_11_10

--
-- PostgreSQL database dump
--

-- Dumped from database version 16.4
-- Dumped by pg_dump version 16.4

SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: analysis; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA analysis;


--
-- Name: elections; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA elections;


--
-- Name: geo; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA geo;


--
-- Name: hist; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA hist;


--
-- Name: indicadores; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA indicadores;


--
-- Name: SCHEMA indicadores; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA indicadores IS 'Series de indicadores socioeconómicos normalizadas a un modelo homogéneo. Cada dato enlaza a su serie (fuente) y cada serie a una licencia trazable.';


--
-- Name: meta; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA meta;


--
-- Name: SCHEMA meta; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA meta IS 'Metamodelo: catálogo de Objetos, Campos y tipos de Relación, más los registros de los objetos nativos. Lo edita la sección /ingesta de la app.';


--
-- Name: ops; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA ops;


--
-- Name: SCHEMA ops; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA ops IS 'Plano de control: cola de jobs, su log y el registro de adaptadores. La app web escribe aquí (encolar/cancelar); el worker de datamaps-ingest ejecuta.';


--
-- Name: raw; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA raw;


--
-- Name: SCHEMA raw; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA raw IS 'Capturas originales, evidencias de licencia y snapshots inmutables de fuentes externas.';


--
-- Name: staging; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA staging;


--
-- Name: SCHEMA staging; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA staging IS 'Propuestas interpretadas por parsers/agentes antes de publicar en tablas canonicas.';


--
-- Name: world; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA world;


--
-- Name: btree_gist; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;


--
-- Name: EXTENSION btree_gist; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION btree_gist IS 'support for indexing common datatypes in GiST';


--
-- Name: pg_stat_statements; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pg_stat_statements WITH SCHEMA public;


--
-- Name: EXTENSION pg_stat_statements; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pg_stat_statements IS 'track planning and execution statistics of all SQL statements executed';


--
-- Name: pg_trgm; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;


--
-- Name: EXTENSION pg_trgm; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pg_trgm IS 'text similarity measurement and index searching based on trigrams';


--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;


--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';


--
-- Name: postgis; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public;


--
-- Name: EXTENSION postgis; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION postgis IS 'PostGIS geometry and geography spatial types and functions';


--
-- Name: flags_licencia; Type: TYPE; Schema: raw; Owner: -
--

CREATE TYPE raw.flags_licencia AS (
	redistribuible boolean,
	derivable boolean,
	comercial boolean,
	copyleft boolean
);


--
-- Name: add_eleccion_partition(text); Type: FUNCTION; Schema: elections; Owner: -
--

CREATE FUNCTION elections.add_eleccion_partition(p_eleccion_id text) RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE
    tbl text := 'resultado_municipio_'
                || replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.resultado_municipio
             FOR VALUES IN (%L)',
        tbl, p_eleccion_id
    );
    -- Las filas ya en default se mueven automáticamente al hacer
    -- ATTACH … FOR VALUES (pg 14+). Con la lógica de partición LIST y la tabla
    -- default ya existente, basta crear la partición: las nuevas inserciones
    -- van directamente al sitio correcto; las anteriores (pocas o ninguna
    -- durante una ingesta) ya están en default y se pueden reubicar con:
    --   INSERT INTO ... SELECT ... FROM default WHERE eleccion_id = X;
    --   DELETE FROM default WHERE eleccion_id = X;
    -- (operación manual, no se automatiza aquí para evitar locks largos)
END;
$$;


--
-- Name: add_eleccion_partition_censo_mesa(text); Type: FUNCTION; Schema: elections; Owner: -
--

CREATE FUNCTION elections.add_eleccion_partition_censo_mesa(p_eleccion_id text) RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE
    tbl text := 'censo_mesa_'
                || replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.censo_mesa
             FOR VALUES IN (%L)',
        tbl, p_eleccion_id
    );
END;
$$;


--
-- Name: add_eleccion_partition_mesa(text); Type: FUNCTION; Schema: elections; Owner: -
--

CREATE FUNCTION elections.add_eleccion_partition_mesa(p_eleccion_id text) RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE
    tbl text := 'resultado_mesa_'
                || replace(replace(p_eleccion_id, '-', '_'), '.', '_');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS elections.%I
             PARTITION OF elections.resultado_mesa
             FOR VALUES IN (%L)',
        tbl, p_eleccion_id
    );
END;
$$;


--
-- Name: add_resultado_partition(text); Type: FUNCTION; Schema: elections; Owner: -
--

CREATE FUNCTION elections.add_resultado_partition(p_eleccion_id text) RETURNS void
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: FUNCTION add_resultado_partition(p_eleccion_id text); Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON FUNCTION elections.add_resultado_partition(p_eleccion_id text) IS 'Crea la particion dedicada de elections.resultado para una eleccion. Idempotente.';


--
-- Name: fam_sigla(text); Type: FUNCTION; Schema: elections; Owner: -
--

CREATE FUNCTION elections.fam_sigla(raw text) RETURNS text
    LANGUAGE plpgsql IMMUTABLE
    AS $$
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


--
-- Name: _gestion_cerrar(bigint, date, boolean, integer); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo._gestion_cerrar(p_entidad bigint, p_fecha date, p_cascada boolean, p_prof integer) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: _gestion_frontera_poner(bigint, text, public.geometry, date, text, text, daterange); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo._gestion_frontera_poner(p_entidad bigint, p_fuente text, p_geom public.geometry, p_desde date, p_modo text DEFAULT 'version'::text, p_certeza text DEFAULT NULL::text, p_vigencia_cierta daterange DEFAULT NULL::daterange) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: _gestion_frontera_transferir(bigint, bigint, public.geometry, text, date, boolean); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo._gestion_frontera_transferir(p_de bigint, p_a bigint, p_parte public.geometry, p_fuente text, p_fecha date, p_propagar boolean) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: entidad_frontera_medidas(); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.entidad_frontera_medidas() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.n_puntos := ST_NPoints(NEW.geom);
    NEW.area_km2 := ST_Area(COALESCE(NEW.geom_simple, NEW.geom)::geography) / 1e6;
    RETURN NEW;
END $$;


--
-- Name: entidad_por_codigo(text, text, date); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.entidad_por_codigo(p_esquema text, p_codigo text, p_fecha date DEFAULT NULL::date) RETURNS bigint
    LANGUAGE sql STABLE
    AS $$
    SELECT c.entidad_id
      FROM geo.entidad_codigo c
     WHERE c.esquema = p_esquema
       AND c.codigo  = p_codigo
       AND (p_fecha IS NULL OR c.vigencia @> p_fecha)
     ORDER BY upper_inf(c.vigencia) DESC, upper(c.vigencia) DESC NULLS FIRST
     LIMIT 1
$$;


--
-- Name: entidad_por_referencia(text, date); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.entidad_por_referencia(p_ref text, p_fecha date DEFAULT NULL::date) RETURNS bigint
    LANGUAGE sql STABLE
    AS $_$
  SELECT CASE
    WHEN p_ref ~ '^entidad:id:[0-9]{1,15}$'
      THEN (SELECT e.id FROM geo.entidad e WHERE e.id = substr(p_ref, 12)::bigint)
    WHEN p_ref ~ '^(entidad:)?[a-z][a-z0-9_]*:.+$'
      THEN geo.entidad_por_codigo(
             split_part(regexp_replace(p_ref, '^entidad:', ''), ':', 1),
             regexp_replace(regexp_replace(p_ref, '^entidad:', ''), '^[^:]+:', ''),
             p_fecha)
  END
$_$;


--
-- Name: FUNCTION entidad_por_referencia(p_ref text, p_fecha date); Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON FUNCTION geo.entidad_por_referencia(p_ref text, p_fecha date) IS 'Resuelve una referencia de texto a geo.entidad.id: `entidad:id:N`, o `[entidad:]<esquema>:<codigo>` (wikidata:Q142, ohm_relation:4567, hist_polity:<uuid>) via geo.entidad_por_codigo con la fecha dada. Las grafias viejas de OHM (OHM/Q1, ohm:relation/1, Q1) NO se aceptan (133).';


--
-- Name: etiqueta_nivel(bigint, text); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.etiqueta_nivel(p_entidad bigint, p_fuente text DEFAULT NULL::text) RETURNS TABLE(fuente_id text, profundidad integer, ambito_id bigint, label_sing text, label_plur text)
    LANGUAGE sql STABLE
    AS $$
    WITH RECURSIVE sube AS (
        SELECT j.fuente_id, j.padre_id AS actual, 1 AS prof, ARRAY[j.hijo_id, j.padre_id] AS camino
          FROM geo.entidad_jerarquia j
         WHERE j.hijo_id = p_entidad AND j.tipo = 'contiene'
           AND (p_fuente IS NULL OR j.fuente_id = p_fuente)
        UNION ALL
        SELECT s.fuente_id, j.padre_id, s.prof + 1, s.camino || j.padre_id
          FROM sube s
          JOIN geo.entidad_jerarquia j ON j.hijo_id = s.actual AND j.tipo = 'contiene'
           AND (j.fuente_id = s.fuente_id
                OR (NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j2
                                 WHERE j2.hijo_id = s.actual AND j2.tipo = 'contiene' AND j2.fuente_id = s.fuente_id)
                    AND (j.fuente_id = 'geoboundaries_cgaz'
                         OR NOT EXISTS (SELECT 1 FROM geo.entidad_jerarquia j3
                                         WHERE j3.hijo_id = s.actual AND j3.tipo = 'contiene'
                                           AND j3.fuente_id = 'geoboundaries_cgaz'))))
         WHERE NOT (j.padre_id = ANY (s.camino)) AND s.prof < 16
    )
    SELECT DISTINCT ON (x.fuente_id) x.fuente_id, x.prof, x.actual, x.label_sing, x.label_plur
      FROM (SELECT s.fuente_id, s.prof, s.actual, nl.label_sing, nl.label_plur,
                   (nl.ambito_id IS NOT NULL) AS etiquetado,
                   (nl.fuente_id = s.fuente_id) AS de_la_fuente
              FROM sube s
              LEFT JOIN geo.nivel_local nl
                ON nl.ambito_id = s.actual AND nl.profundidad_rel = s.prof
               AND nl.fuente_id IN (s.fuente_id, '')) x
     ORDER BY x.fuente_id, x.etiquetado DESC,
              CASE WHEN x.etiquetado THEN x.prof END ASC, x.de_la_fuente DESC, x.prof DESC
$$;


--
-- Name: gestion_ancestros(bigint, text, date); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_ancestros(p_entidad bigint, p_fuente text, p_fecha date) RETURNS bigint[]
    LANGUAGE sql STABLE
    AS $$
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


--
-- Name: gestion_anotar(jsonb, text); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_anotar(r jsonb, p_texto text) RETURNS jsonb
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT jsonb_set(r, '{espejo}', COALESCE(r->'espejo', '[]') || to_jsonb(p_texto))
$$;


--
-- Name: gestion_avisar(jsonb, text, text); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_avisar(r jsonb, p_codigo text, p_mensaje text) RETURNS jsonb
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT jsonb_set(r, '{avisos}', COALESCE(r->'avisos', '[]')
                     || jsonb_build_array(jsonb_build_object('codigo', p_codigo, 'mensaje', p_mensaje)))
$$;


--
-- Name: gestion_belongs_to(uuid, uuid, date); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_belongs_to(p_hijo uuid, p_padre uuid, p_fecha date) RETURNS boolean
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_bloquear(); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_bloquear() RETURNS void
    LANGUAGE sql
    AS $$
    SELECT pg_advisory_xact_lock(hashtext('geo.gestion'))
$$;


--
-- Name: gestion_cerrar(bigint, date, boolean); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_cerrar(p_entidad bigint, p_fecha date DEFAULT NULL::date, p_cascada boolean DEFAULT false) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_codigo_cerrar(bigint, text, text, date); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_codigo_cerrar(p_entidad bigint, p_esquema text, p_codigo text, p_fecha date DEFAULT NULL::date) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_codigo_poner(bigint, text, text, boolean, date); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_codigo_poner(p_entidad bigint, p_esquema text, p_codigo text, p_primario boolean DEFAULT false, p_desde date DEFAULT NULL::date) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_contrapartes(bigint); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_contrapartes(p_entidad bigint) RETURNS TABLE(tabla text, clave text, fuente_id text)
    LANGUAGE sql STABLE
    AS $$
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


--
-- Name: gestion_crear(text, text, date, bigint, text, jsonb); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_crear(p_nombre text, p_tipo text DEFAULT 'territorio'::text, p_desde date DEFAULT NULL::date, p_padre bigint DEFAULT NULL::bigint, p_fuente text DEFAULT NULL::text, p_codigos jsonb DEFAULT '[]'::jsonb) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_editar(bigint, text, text, daterange); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_editar(p_entidad bigint, p_nombre text DEFAULT NULL::text, p_tipo text DEFAULT NULL::text, p_vigencia daterange DEFAULT NULL::daterange) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_eliminar(bigint); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_eliminar(p_entidad bigint) RETURNS jsonb
    LANGUAGE plpgsql
    AS $_$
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
END $_$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: entidad; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.entidad (
    id bigint NOT NULL,
    entity_id uuid NOT NULL,
    tipo text NOT NULL,
    nombre text NOT NULL,
    vigencia daterange DEFAULT '(,)'::daterange NOT NULL,
    origen_modelo text,
    codigo_legacy text,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT entidad_tipo_check CHECK ((tipo = ANY (ARRAY['territorio'::text, 'asentamiento'::text, 'agrupacion'::text]))),
    CONSTRAINT entidad_vigencia_no_vacia CHECK ((NOT isempty(vigencia)))
);


--
-- Name: TABLE entidad; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.entidad IS 'Modelo unico de entidades (Agentes): un sujeto con identidad al que se le cuelgan hechos. Sustituye a geo.* por nivel, world.country/admin_area y hist.polity/territory.';


--
-- Name: COLUMN entidad.tipo; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.entidad.tipo IS 'territorio = organo estatal o division administrativa · asentamiento = entidad de poblacion (punto) · agrupacion = region estadistica u organizacion.';


--
-- Name: COLUMN entidad.origen_modelo; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.entidad.origen_modelo IS 'Transicion: tabla del modelo viejo de la que salio la fila (geo.municipio, world.country, hist.polity…). NULL para lo creado ya en el modelo nuevo.';


--
-- Name: gestion_entidad(bigint); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_entidad(p_id bigint) RETURNS geo.entidad
    LANGUAGE plpgsql STABLE
    AS $$
DECLARE e geo.entidad;
BEGIN
    SELECT * INTO e FROM geo.entidad WHERE id = p_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'No existe la entidad %', p_id USING ERRCODE = 'DM404';
    END IF;
    RETURN e;
END $$;


--
-- Name: gestion_espejar(bigint); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_espejar(p_entidad bigint) RETURNS jsonb
    LANGUAGE plpgsql
    AS $_$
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
END $_$;


--
-- Name: FUNCTION gestion_espejar(p_entidad bigint); Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON FUNCTION geo.gestion_espejar(p_entidad bigint) IS 'Proyecta el estado vigente hoy de una entidad (nombre, baja, padre por fuente, contorno por fuente) sobre geo.*, world.* y relationships. Idempotente.';


--
-- Name: gestion_frontera_borrar(bigint); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_frontera_borrar(p_frontera bigint) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_frontera_copiar(bigint, text, text, date, text); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_frontera_copiar(p_entidad bigint, p_fuente_origen text, p_fuente_destino text, p_desde date DEFAULT NULL::date, p_modo text DEFAULT 'version'::text) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_frontera_derivar(bigint, text, text, date, text); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_frontera_derivar(p_entidad bigint, p_fuente_jerarquia text, p_fuente_frontera text DEFAULT NULL::text, p_desde date DEFAULT NULL::date, p_modo text DEFAULT 'version'::text) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_frontera_editar(bigint, daterange, daterange, text, boolean); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_frontera_editar(p_frontera bigint, p_vigencia daterange DEFAULT NULL::daterange, p_vigencia_cierta daterange DEFAULT NULL::daterange, p_certeza text DEFAULT NULL::text, p_quitar_cierta boolean DEFAULT false) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_frontera_poner(bigint, text, public.geometry, date, text, text, daterange); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_frontera_poner(p_entidad bigint, p_fuente text, p_geom public.geometry, p_desde date DEFAULT NULL::date, p_modo text DEFAULT 'version'::text, p_certeza text DEFAULT NULL::text, p_vigencia_cierta daterange DEFAULT NULL::daterange) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_frontera_transferir(bigint, bigint, text, public.geometry, bigint, date, boolean); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_frontera_transferir(p_de bigint, p_a bigint, p_fuente text, p_parte public.geometry DEFAULT NULL::public.geometry, p_parte_entidad bigint DEFAULT NULL::bigint, p_fecha date DEFAULT NULL::date, p_propagar boolean DEFAULT true) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_limpiar_geom(public.geometry, double precision); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_limpiar_geom(p_geom public.geometry, p_umbral_km2 double precision DEFAULT 0.0001) RETURNS public.geometry
    LANGUAGE plpgsql IMMUTABLE
    AS $$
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


--
-- Name: gestion_mover(bigint, bigint, text[], date, boolean); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_mover(p_hijo bigint, p_padre bigint, p_fuentes text[], p_fecha date DEFAULT NULL::date, p_transferir boolean DEFAULT false) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: gestion_reespejar(bigint); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_reespejar(p_entidad bigint) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
DECLARE r jsonb;
BEGIN
    PERFORM geo.gestion_bloquear();
    r := geo.gestion_espejar(p_entidad);
    IF jsonb_array_length(r->'espejo') > 0 THEN
        PERFORM geo.gestion_registrar('espejar', p_entidad, '{}', r);
    END IF;
    RETURN r;
END $$;


--
-- Name: gestion_registrar(text, bigint, jsonb, jsonb); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_registrar(p_op text, p_entidad bigint, p_params jsonb, p_res jsonb) RETURNS void
    LANGUAGE sql
    AS $$
    INSERT INTO geo.entidad_cambio (operacion, entidad_id, params, resultado)
    VALUES (p_op, p_entidad, COALESCE(p_params, '{}'), p_res)
$$;


--
-- Name: gestion_res(bigint); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_res(p_id bigint DEFAULT NULL::bigint) RETURNS jsonb
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT jsonb_build_object('id', p_id, 'avisos', '[]'::jsonb, 'espejo', '[]'::jsonb,
                              'refrescar_subregiones', false)
$$;


--
-- Name: gestion_unir(jsonb, jsonb); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_unir(a jsonb, b jsonb) RETURNS jsonb
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT a || jsonb_build_object(
        'avisos', COALESCE(a->'avisos', '[]') || COALESCE(b->'avisos', '[]'),
        'espejo', COALESCE(a->'espejo', '[]') || COALESCE(b->'espejo', '[]'),
        'refrescar_subregiones', COALESCE((a->>'refrescar_subregiones')::boolean, false)
                              OR COALESCE((b->>'refrescar_subregiones')::boolean, false))
$$;


--
-- Name: gestion_version(); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.gestion_version() RETURNS bigint
    LANGUAGE sql STABLE
    AS $$
    SELECT COALESCE(max(id), 0) FROM geo.entidad_cambio
$$;


--
-- Name: plegar(text); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.plegar(t text) RETURNS text
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
    AS $$
    SELECT translate(lower(t),
                     'áéíóúàèìòùäëïöüâêîôûãõñçļ',
                     'aeiouaeiouaeiouaeiouaoncl')
$$;


--
-- Name: rango_asentamiento(text, integer); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.rango_asentamiento(clase text, poblacion integer) RETURNS smallint
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    AS $$
    SELECT (CASE
        WHEN poblacion >= 5000000 THEN 1
        WHEN poblacion >= 1000000 OR clase = 'capital_estado' THEN 2
        WHEN poblacion >= 500000 THEN 3
        WHEN poblacion >= 100000 THEN 4
        -- Una ciudad antigua casi nunca tiene población conocida: sin esto solo se
        -- veria acercandose a una provincia, y el mapa del Mediterraneo en el 100 a. C.
        -- saldria vacio a la escala en que se mira.
        WHEN poblacion >= 50000 OR clase = 'ciudad_historica' THEN 5
        WHEN poblacion >= 10000 OR clase = 'ciudad' THEN 6
        WHEN poblacion >= 5000 OR clase = 'yacimiento' THEN 7
        WHEN poblacion >= 1000 THEN 8
        WHEN clase = 'capital_municipio' THEN 9
        WHEN poblacion >= 250 THEN 10
        WHEN poblacion >= 100 THEN 11
        WHEN poblacion >= 25 THEN 12
        ELSE 13
    END)::smallint
$$;


--
-- Name: FUNCTION rango_asentamiento(clase text, poblacion integer); Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON FUNCTION geo.rango_asentamiento(clase text, poblacion integer) IS 'Zoom minimo del mapa al que se dibuja un asentamiento, por clase y poblacion.';


--
-- Name: refrescar_asentamientos(boolean); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.refrescar_asentamientos(concurrente boolean DEFAULT true) RETURNS integer
    LANGUAGE plpgsql
    AS $$
DECLARE
    modo text := CASE WHEN concurrente THEN 'CONCURRENTLY' ELSE '' END;
    n integer;
BEGIN
    PERFORM geo.sincronizar_asentamientos_ign();
    EXECUTE format('REFRESH MATERIALIZED VIEW %s geo.asentamiento_mapa', modo);
    -- `REFRESH` no recalcula estadisticas y el autovacuum no entra en las matviews.
    ANALYZE geo.asentamiento_mapa;
    SELECT count(*) INTO n FROM geo.asentamiento_mapa;
    RETURN n;
END;
$$;


--
-- Name: FUNCTION refrescar_asentamientos(concurrente boolean); Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON FUNCTION geo.refrescar_asentamientos(concurrente boolean) IS 'Resincroniza geo.asentamiento con el nomenclator y refresca geo.asentamiento_mapa. Devuelve cuantos asentamientos quedan dibujables.';


--
-- Name: sincronizar_admin_area(text, text, integer); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.sincronizar_admin_area(p_fuente text DEFAULT NULL::text, p_iso3 text DEFAULT NULL::text, p_nivel integer DEFAULT NULL::integer) RETURNS TABLE(divisiones bigint, entidades_nuevas bigint, casadas_geo bigint, codigos bigint, aristas bigint, fronteras bigint, etiquetas bigint)
    LANGUAGE plpgsql
    AS $$
DECLARE
    v_div bigint; v_nuevas bigint; v_geo bigint; v_cod bigint;
    v_ari bigint; v_fro bigint; v_eti bigint; n bigint;
BEGIN
    -- Ambito de esta pasada.
    DROP TABLE IF EXISTS tmp_sync_aa;
    CREATE TEMP TABLE tmp_sync_aa AS
    SELECT a.id AS aa_id, a.source_id, a.source_code, a.level, a.country_id, a.parent_id,
           COALESCE(NULLIF(a.name, ''), a.source_code) AS nombre, a.iso_3166_2, c.iso_a3, c.iso_a2
      FROM world.admin_area a
      LEFT JOIN world.country c ON c.id = a.country_id
     WHERE (p_fuente IS NULL OR a.source_id = p_fuente)
       AND (p_iso3 IS NULL OR (p_iso3 = '' AND a.country_id IS NULL) OR c.iso_a3 = p_iso3)
       AND (p_nivel IS NULL OR a.level = p_nivel);
    CREATE INDEX ON tmp_sync_aa (aa_id);
    SELECT count(*) INTO v_div FROM tmp_sync_aa;

    -- 1. Lo que ya tiene entidad, por su codigo primario (no por origen_modelo: las
    --    divisiones espanolas casadas conservan su origen geo.*).
    DROP TABLE IF EXISTS tmp_sync_ent;
    CREATE TEMP TABLE tmp_sync_ent AS
    SELECT s.aa_id, k.entidad_id, false AS nueva
      FROM tmp_sync_aa s
      JOIN geo.entidad_codigo k ON k.esquema = s.source_id AND k.codigo = s.source_code;

    -- 2. Pais con modelo geo.* propio (Espana): las divisiones que aun no tienen
    --    entidad se casan por geometria, como en la 081 (IoU sobre formas simplificadas;
    --    empates por el modelo mayoritario de esa fuente y nivel). Niveles 1-2 contra
    --    CCAA + provincias; nivel 3 contra municipios (gbOpen ESP ADM3 son 8.205
    --    municipios frente a los 8.132 del IGN: los que no casen quedan como entidades
    --    propias). Mas abajo no hay modelo geo.* con el que casar.
    DROP TABLE IF EXISTS tmp_sync_geo;
    CREATE TEMP TABLE tmp_sync_geo AS
    SELECT e.id AS entidad_id, e.origen_modelo, g.tramo,
           ST_MakeValid(ST_SimplifyPreserveTopology(g.geom, CASE g.tramo WHEN 3 THEN 0.001 ELSE 0.005 END)) AS geom
      FROM (SELECT entity_id, geom, 1 AS tramo FROM geo.comunidad_autonoma WHERE deleted_at IS NULL AND geom IS NOT NULL
            UNION ALL
            SELECT entity_id, geom, 1 FROM geo.provincia WHERE deleted_at IS NULL AND geom IS NOT NULL
            UNION ALL
            SELECT entity_id, geom, 3 FROM geo.municipio WHERE deleted_at IS NULL AND geom IS NOT NULL) g
      JOIN geo.entidad e ON e.entity_id = g.entity_id
     WHERE EXISTS (SELECT 1 FROM tmp_sync_aa s JOIN geo.nacion nn ON nn.codigo_iso::text = s.iso_a2::text
                    WHERE CASE WHEN g.tramo = 3 THEN s.level = 3 ELSE s.level <= 2 END
                      AND NOT EXISTS (SELECT 1 FROM tmp_sync_ent t WHERE t.aa_id = s.aa_id));
    CREATE INDEX ON tmp_sync_geo USING gist (geom);

    DROP TABLE IF EXISTS tmp_sync_cand;
    CREATE TEMP TABLE tmp_sync_cand AS
    SELECT s.aa_id, s.source_id, s.level, g.entidad_id, g.origen_modelo,
           x.inter / NULLIF(ST_Area(g.geom) + ST_Area(sa.geom) - x.inter, 0) AS iou
      FROM tmp_sync_aa s
      JOIN geo.nacion nn ON nn.codigo_iso::text = s.iso_a2::text AND nn.deleted_at IS NULL
      JOIN world.admin_area a ON a.id = s.aa_id
      CROSS JOIN LATERAL (SELECT ST_MakeValid(COALESCE(a.geom_simplificada,
                                 ST_SimplifyPreserveTopology(a.geom, 0.005))) AS geom) sa
      JOIN tmp_sync_geo g ON g.geom && sa.geom
                         AND g.tramo = CASE WHEN s.level = 3 THEN 3 ELSE 1 END
      CROSS JOIN LATERAL (SELECT ST_Area(ST_Intersection(g.geom, sa.geom)) AS inter) x
     WHERE s.level <= 3
       AND NOT EXISTS (SELECT 1 FROM tmp_sync_ent t WHERE t.aa_id = s.aa_id)
       AND x.inter > 0.5 * LEAST(ST_Area(g.geom), ST_Area(sa.geom))
       -- Una division nunca es la misma entidad que su padre: la provincia de Ceuta
       -- (ADM2) dibuja lo mismo que la ciudad autonoma (ADM1), pero es otra fila.
       AND g.entidad_id IS DISTINCT FROM (
           SELECT k.entidad_id FROM world.admin_area p
             JOIN geo.entidad_codigo k ON k.esquema = p.source_id AND k.codigo = p.source_code
            WHERE p.id = s.parent_id LIMIT 1);

    INSERT INTO tmp_sync_ent (aa_id, entidad_id, nueva)
    SELECT DISTINCT ON (c.aa_id) c.aa_id, c.entidad_id, false
      FROM (SELECT c.*, max(iou) OVER (PARTITION BY aa_id) AS iou_max FROM tmp_sync_cand c) c
      LEFT JOIN (SELECT source_id, level, origen_modelo
                   FROM (SELECT source_id, level, origen_modelo,
                                row_number() OVER (PARTITION BY source_id, level ORDER BY count(*) DESC) AS rn
                           FROM (SELECT c.*, row_number() OVER (PARTITION BY aa_id ORDER BY iou DESC) AS rn,
                                        lead(iou) OVER (PARTITION BY aa_id ORDER BY iou DESC) AS iou2
                                   FROM tmp_sync_cand c) c
                          WHERE c.rn = 1 AND (c.iou2 IS NULL OR c.iou - c.iou2 > 0.05)
                          GROUP BY source_id, level, origen_modelo) m
                  WHERE rn = 1) m ON m.source_id = c.source_id AND m.level = c.level
     ORDER BY c.aa_id, (c.iou >= c.iou_max - 0.05) DESC, (c.origen_modelo = m.origen_modelo) DESC, c.iou DESC;
    SELECT count(*) INTO v_geo FROM tmp_sync_ent WHERE NOT nueva
       AND aa_id IN (SELECT aa_id FROM tmp_sync_cand);

    -- 3. Entidad nueva para el resto; nombre al dia para las que ya eran de admin_area.
    INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
    SELECT gen_random_uuid(), 'territorio', s.nombre, 'world.admin_area', s.aa_id::text
      FROM tmp_sync_aa s
     WHERE NOT EXISTS (SELECT 1 FROM tmp_sync_ent t WHERE t.aa_id = s.aa_id)
    ON CONFLICT (origen_modelo, codigo_legacy) DO UPDATE SET nombre = EXCLUDED.nombre, actualizado_en = now();
    GET DIAGNOSTICS v_nuevas = ROW_COUNT;

    INSERT INTO tmp_sync_ent (aa_id, entidad_id, nueva)
    SELECT s.aa_id, e.id, true
      FROM tmp_sync_aa s
      JOIN geo.entidad e ON e.origen_modelo = 'world.admin_area' AND e.codigo_legacy = s.aa_id::text
     WHERE NOT EXISTS (SELECT 1 FROM tmp_sync_ent t WHERE t.aa_id = s.aa_id);
    CREATE INDEX ON tmp_sync_ent (aa_id);

    UPDATE geo.entidad e SET nombre = s.nombre, actualizado_en = now()
      FROM tmp_sync_ent t JOIN tmp_sync_aa s ON s.aa_id = t.aa_id
     WHERE e.id = t.entidad_id AND e.origen_modelo = 'world.admin_area' AND e.nombre IS DISTINCT FROM s.nombre;

    -- 4. Codigos: el de la fuente (primario), el id de admin_area (para el mapa) y el
    --    ISO 3166-2 solo si nadie lo tiene ya (la exclusion GiST lo impone).
    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
    SELECT t.entidad_id, s.source_id, s.source_code, true
      FROM tmp_sync_aa s JOIN tmp_sync_ent t ON t.aa_id = s.aa_id
    UNION ALL
    SELECT t.entidad_id, 'world_admin_area', s.aa_id::text, false
      FROM tmp_sync_aa s JOIN tmp_sync_ent t ON t.aa_id = s.aa_id
    UNION ALL
    SELECT t.entidad_id, 'iso_3166_2', s.iso_3166_2, false
      FROM tmp_sync_aa s JOIN tmp_sync_ent t ON t.aa_id = s.aa_id
     WHERE s.iso_3166_2 IS NOT NULL AND btrim(s.iso_3166_2) <> ''
       AND s.iso_3166_2 IN (SELECT iso_3166_2 FROM world.admin_area GROUP BY 1 HAVING count(*) = 1)
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_codigo k WHERE k.esquema = 'iso_3166_2' AND k.codigo = s.iso_3166_2)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_cod = ROW_COUNT;

    -- 5. Jerarquia: el padre es la entidad de parent_id; sin parent_id, la del pais;
    --    sin ninguno, SIN arista. Si la fuente cambio el padre, la arista vieja cae.
    DROP TABLE IF EXISTS tmp_sync_padre;
    CREATE TEMP TABLE tmp_sync_padre AS
    SELECT t.entidad_id AS hijo_id, s.source_id,
           COALESCE(
               (SELECT k.entidad_id FROM world.admin_area p
                  JOIN geo.entidad_codigo k ON k.esquema = p.source_id AND k.codigo = p.source_code
                 WHERE p.id = s.parent_id LIMIT 1),
               (SELECT ce.id FROM geo.entidad ce
                 WHERE ce.origen_modelo = 'world.country' AND ce.codigo_legacy = s.country_id::text)
           ) AS padre_id
      FROM tmp_sync_aa s JOIN tmp_sync_ent t ON t.aa_id = s.aa_id;

    --    Solo para entidades nacidas de admin_area: una casada con geo.* (CCAA,
    --    provincia) tiene aristas propias de otras cartografias que no son de esta fila.
    DELETE FROM geo.entidad_jerarquia j
     USING tmp_sync_padre p, geo.entidad h
     WHERE j.hijo_id = p.hijo_id AND j.tipo = 'contiene' AND j.fuente_id = p.source_id
       AND h.id = p.hijo_id AND h.origen_modelo = 'world.admin_area'
       AND p.padre_id IS NOT NULL AND j.padre_id <> p.padre_id AND upper_inf(j.vigencia);

    INSERT INTO geo.entidad_jerarquia (padre_id, hijo_id, tipo, fuente_id)
    SELECT p.padre_id, p.hijo_id, 'contiene', p.source_id
      FROM tmp_sync_padre p
     WHERE p.padre_id IS NOT NULL AND p.padre_id <> p.hijo_id
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_ari = ROW_COUNT;

    -- 6. Frontera por fuente: alta o puesta al dia si la forma cambio (el trigger de la
    --    113 recalcula n_puntos y area_km2).
    INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, geom_simple, origen_modelo, origen_id)
    SELECT t.entidad_id, a.source_id, a.geom, a.geom_simplificada, 'world.admin_area', a.id::text
      FROM tmp_sync_ent t JOIN world.admin_area a ON a.id = t.aa_id
     WHERE a.geom IS NOT NULL
    ON CONFLICT (origen_modelo, origen_id) DO UPDATE
       SET entidad_id = EXCLUDED.entidad_id, fuente_id = EXCLUDED.fuente_id,
           geom = EXCLUDED.geom, geom_simple = EXCLUDED.geom_simple
     WHERE geo.entidad_frontera.entidad_id <> EXCLUDED.entidad_id
        OR geo.entidad_frontera.geom::bytea <> EXCLUDED.geom::bytea
        OR geo.entidad_frontera.geom_simple::bytea IS DISTINCT FROM EXCLUDED.geom_simple::bytea;
    GET DIAGNOSTICS v_fro = ROW_COUNT;

    -- 7. Nodos nuevos del grafo (la FK es diferida).
    INSERT INTO public.entities (id, entity_type)
    SELECT e.entity_id, e.tipo
      FROM tmp_sync_ent t JOIN geo.entidad e ON e.id = t.entidad_id
     WHERE t.nueva AND NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);

    -- 8. Etiqueta local del nivel bajo cada pais, por fuente, desde level_name de la
    --    unidad. CGAZ no trae nombres (es un fichero mundial), pero CGAZ *es* gbOpen
    --    clipado: hereda los de la unidad gbOpen del mismo pais y nivel. Una etiqueta
    --    ya existente (la curada de Espana, p. ej.) no se pisa.
    INSERT INTO geo.nivel_local (ambito_id, fuente_id, profundidad_rel, label_sing, label_plur)
    SELECT DISTINCT ce.id, x.fuente_id, u.level, u.level_name, u.level_name
      FROM world.dataset_unit u
      JOIN world.country c ON c.iso_a3 = u.iso3
      JOIN geo.entidad ce ON ce.origen_modelo = 'world.country' AND ce.codigo_legacy = c.id::text
      CROSS JOIN LATERAL (
          SELECT u.source_id AS fuente_id
          UNION ALL
          SELECT g.source_id FROM world.dataset_unit g
           WHERE g.iso3 IS NULL AND g.level = u.level AND u.source_id = 'geoboundaries_gbopen'
             AND g.source_id = 'geoboundaries_cgaz') x
     WHERE u.level_name IS NOT NULL AND u.level BETWEEN 1 AND 5
       AND (p_fuente IS NULL OR x.fuente_id = p_fuente)
       AND (p_iso3 IS NULL OR p_iso3 = '' OR u.iso3 = p_iso3)
       AND (p_nivel IS NULL OR u.level = p_nivel)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_eti = ROW_COUNT;

    DROP TABLE tmp_sync_aa, tmp_sync_ent, tmp_sync_geo, tmp_sync_cand, tmp_sync_padre;

    divisiones := v_div; entidades_nuevas := v_nuevas; casadas_geo := v_geo;
    codigos := v_cod; aristas := v_ari; fronteras := v_fro; etiquetas := v_eti;
    RETURN NEXT;
END $$;


--
-- Name: FUNCTION sincronizar_admin_area(p_fuente text, p_iso3 text, p_nivel integer); Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON FUNCTION geo.sincronizar_admin_area(p_fuente text, p_iso3 text, p_nivel integer) IS 'Lleva world.admin_area al modelo unico (entidad, codigos, arista por parent_id o pais, frontera, nivel_local). Idempotente; por fuente, pais (''''=sin pais) y nivel.';


--
-- Name: sincronizar_asentamientos_ign(); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.sincronizar_asentamientos_ign() RETURNS integer
    LANGUAGE plpgsql
    AS $$
DECLARE
    n integer;
BEGIN
    WITH hojas AS (
        SELECT left(codigo_ine, 9) AS p9
          FROM geo.entidad_poblacion
         WHERE tipo IN ('Capital de municipio', 'Otras entidades', 'Diseminado')
         GROUP BY 1
    ), src AS (
        SELECT e.id AS entidad_id,
               CASE ep.tipo
                   WHEN 'Capital de municipio' THEN 'capital_municipio'
                   WHEN 'Otras entidades'      THEN 'nucleo'
                   WHEN 'Entidad singular'     THEN 'nucleo'
                   WHEN 'Diseminado'           THEN 'diseminado'
                   ELSE 'agrupacion'
               END AS clase,
               ep.poblacion,
               (ep.tipo IN ('Capital de municipio', 'Otras entidades', 'Diseminado')
                OR (ep.tipo = 'Entidad singular' AND h.p9 IS NULL)) AS dibujable
          FROM geo.entidad_poblacion ep
          JOIN geo.entidad e
            ON e.origen_modelo = 'geo.entidad_poblacion' AND e.codigo_legacy = ep.id::text
          LEFT JOIN hojas h ON h.p9 = left(ep.codigo_ine, 9)
    )
    INSERT INTO geo.asentamiento AS a (entidad_id, clase, poblacion_ref, dibujable, fuente_id)
    SELECT entidad_id, clase, poblacion, dibujable, 'ign_cnig_nomenclator' FROM src
    ON CONFLICT (entidad_id) DO UPDATE
       SET clase = EXCLUDED.clase,
           poblacion_ref = EXCLUDED.poblacion_ref,
           dibujable = EXCLUDED.dibujable,
           actualizado_en = now()
     WHERE a.fuente_id = 'ign_cnig_nomenclator'
       AND (a.clase, a.poblacion_ref, a.dibujable)
           IS DISTINCT FROM (EXCLUDED.clase, EXCLUDED.poblacion_ref, EXCLUDED.dibujable);
    GET DIAGNOSTICS n = ROW_COUNT;

    -- Codigo canonico de los que aun no lo tienen.
    INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
    SELECT c.entidad_id, 'asentamiento', 'ine_entidad_poblacion:' || c.codigo, false
      FROM geo.entidad_codigo c
     WHERE c.esquema = 'ine_entidad_poblacion'
       AND NOT EXISTS (SELECT 1 FROM geo.entidad_codigo k
                        WHERE k.entidad_id = c.entidad_id AND k.esquema = 'asentamiento');
    RETURN n;
END;
$$;


--
-- Name: FUNCTION sincronizar_asentamientos_ign(); Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON FUNCTION geo.sincronizar_asentamientos_ign() IS 'Deriva geo.asentamiento y el codigo canonico de los asentamientos del Nomenclator del IGN ya volcados en geo.entidad. Idempotente; devuelve las filas tocadas.';


--
-- Name: sincronizar_hist_polity(); Type: FUNCTION; Schema: geo; Owner: -
--

CREATE FUNCTION geo.sincronizar_hist_polity() RETURNS TABLE(polities bigint, entidades_nuevas bigint, entidades_borradas bigint, entidades_retenidas bigint, codigos_borrados bigint, codigos_nuevos bigint, codigos_en_conflicto bigint, fronteras_escritas bigint, fronteras_borradas bigint)
    LANGUAGE plpgsql
    AS $_$
-- La misma decision que la 081, aplicable una y otra vez:
--   * la polity MAS RECIENTE con el alpha-3 de un pais de world.country ES ese pais:
--     comparte su geo.entidad (Espana del mapa historico = Espana de los indicadores);
--   * cualquier otra polity tiene su propia entidad (origen 'hist.polity');
--   * una polity fusionada (`hist.entity_code` scheme 'superseded_by', code = uuid de la
--     superviviente) ya no existe en hist.polity: su codigo hist_polity sigue
--     resolviendo, a la entidad de la superviviente (redireccion);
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
    -- 1. Pais actual <-> polity elegida (orden de la 081 y del verify; desempate estable).
    DROP TABLE IF EXISTS tmp_shp_pais;
    CREATE TEMP TABLE tmp_shp_pais AS
    SELECT DISTINCT ON (h.entity_id) c.id AS country_id, h.entity_id AS polity_id, ce.id AS entidad_id
      FROM world.country c
      JOIN LATERAL (
            SELECT p.entity_id, p.possible
              FROM hist.entity_code ec
              JOIN hist.polity p ON p.entity_id = ec.entity_id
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
      FROM hist.polity p
      LEFT JOIN LATERAL (
            SELECT n.name FROM hist.entity_name n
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
      FROM hist.polity p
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
      FROM hist.tie t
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
      FROM tmp_shp_dest d JOIN hist.entity_code ec ON ec.entity_id = d.polity_id
     WHERE ec.scheme IN ('wikidata', 'ohm_relation', 'iso_3166_3')
    UNION
    SELECT d.entidad_id, ec.scheme, ec.code,
           CASE WHEN d.possible IS NOT NULL AND NOT isempty(d.possible) THEN d.possible ELSE '(,)'::daterange END
      FROM tmp_shp_dest d JOIN hist.entity_code ec ON ec.entity_id = d.polity_id
     WHERE ec.scheme IN ('iso_3166_1_alpha2', 'iso_3166_1_alpha3') AND NOT d.es_pais;
    CREATE INDEX ON tmp_shp_cod (entidad_id, esquema, codigo);

    DROP TABLE IF EXISTS tmp_shp_codhist;
    CREATE TEMP TABLE tmp_shp_codhist AS
    SELECT DISTINCT ec.scheme, ec.code FROM hist.entity_code ec
      JOIN hist.polity p ON p.entity_id = ec.entity_id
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
      FROM hist.territory_shape s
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
       AND NOT EXISTS (SELECT 1 FROM hist.territory_shape s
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
            SELECT n.name FROM hist.entity_name n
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
$_$;


--
-- Name: FUNCTION sincronizar_hist_polity(); Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON FUNCTION geo.sincronizar_hist_polity() IS 'Re-ejecutable (134): cada hist.polity a su geo.entidad (la del pais actual si es la polity mas reciente con su alpha-3, si no la propia), codigos hist_polity/hist_territory/wikidata/ohm_relation/ISO, redirecciones de polities fusionadas (superseded_by) y una geo.entidad_frontera por linde de hist.territory_shape. La llama hist-ohm-sync.';


--
-- Name: lindes_en(date); Type: FUNCTION; Schema: hist; Owner: -
--

CREATE FUNCTION hist.lindes_en(p_fecha date) RETURNS TABLE(shape_id uuid, territory_id uuid, polity_id uuid, entidad_id bigint, alpha3 text, codigo text, nombre text, polity_kind text)
    LANGUAGE sql STABLE
    AS $$
    -- Copia fiel de `getGeomPaisesHist` (web/lib/queries.ts): si una regla cambia alli,
    -- cambia aqui, o el reparto no cuadrara con lo que se pinta.
    --   1. Una linde por territorio: la vigente ese dia, con precision conocida,
    --      prefiriendo la que lo es con CERTEZA y, entre varias, la de vigencia mas corta.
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
                  COALESCE(upper(sh.possible) - lower(sh.possible), 2147483647)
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
            FROM hist.tie t
            LEFT JOIN hist.polity p ON p.entity_id = t.subject_id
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


--
-- Name: FUNCTION lindes_en(p_fecha date); Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON FUNCTION hist.lindes_en(p_fecha date) IS 'Las lindes que el mapa historico pinta en una fecha (una por territorio, la cierta y mas ajustada), con su soberano, su geo.entidad y el codigo con que la web la identifica (ISO-3 o entidad:id:N). Misma regla que getGeomPaisesHist en la web; la usa hist-reparto para que el reparto cuadre con el dibujo (143).';


--
-- Name: principal_en(uuid, date); Type: FUNCTION; Schema: hist; Owner: -
--

CREATE FUNCTION hist.principal_en(p_entity uuid, p_fecha date) RETURNS TABLE(principal_id uuid, directo_id uuid, relation_type text, profundidad integer, cadena uuid[])
    LANGUAGE sql STABLE PARALLEL SAFE
    AS $$
    WITH RECURSIVE arista AS (
        SELECT v.subject_id, v.object_id, v.relation_type,
               (v.certain @> p_fecha) AS cierta,
               CASE v.confidence WHEN 'certain' THEN 0 WHEN 'probable' THEN 1
                                 WHEN 'possible' THEN 2 ELSE 3 END AS conf
          FROM hist.v_relation v
         WHERE v.direccion = 'directa'
           AND v.relation_type IN ('colony_of','dependency_of','protectorate_of','vassal_of','client_of')
           AND v.possible @> p_fecha
    ), sube AS (
        SELECT a.object_id AS cima, a.object_id AS directo, a.relation_type AS tipo, 1 AS prof,
               ARRAY[p_entity, a.object_id] AS cadena, a.cierta AS todo_cierto, a.conf AS peor_conf
          FROM arista a
         WHERE a.subject_id = p_entity
        UNION ALL
        SELECT a.object_id, s.directo, s.tipo, s.prof + 1, s.cadena || a.object_id,
               s.todo_cierto AND a.cierta, GREATEST(s.peor_conf, a.conf)
          FROM sube s
          JOIN arista a ON a.subject_id = s.cima
         WHERE s.prof < 8
           AND NOT a.object_id = ANY (s.cadena)
    )
    SELECT s.cima, s.directo, s.tipo, s.prof, s.cadena
      FROM sube s
     ORDER BY s.prof DESC, s.todo_cierto DESC, s.peor_conf, s.cima
     LIMIT 1
$$;


--
-- Name: FUNCTION principal_en(p_entity uuid, p_fecha date); Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON FUNCTION hist.principal_en(p_entity uuid, p_fecha date) IS 'El agente del que depende p_entity en p_fecha, subiendo la cadena colony_of / dependency_of / protectorate_of / vassal_of / client_of. NO sigue tributary_to, a proposito: pagar tributo no cambia quien es el soberano (Joseon, tributario de los Qing, sigue siendo su propio principal). Tampoco member_of, allied_with ni personal_union_with. directo_id es el primer escalon y relation_type el tipo de ese escalon; profundidad y cadena describen la subida (tope 8, guarda de ciclos). Sin filas = no depende de nadie en esa fecha.';


--
-- Name: rango(date, date); Type: FUNCTION; Schema: hist; Owner: -
--

CREATE FUNCTION hist.rango(a date, b date) RETURNS daterange
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    AS $$
    SELECT CASE
        WHEN a IS NOT NULL AND b IS NOT NULL AND a > b THEN 'empty'::daterange
        ELSE daterange(a, b, '[)')
    END
$$;


--
-- Name: FUNCTION rango(a date, b date); Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON FUNCTION hist.rango(a date, b date) IS 'daterange tolerante: devuelve empty en vez de fallar cuando el limite inferior supera al superior. NULL = infinito.';


--
-- Name: relation_valida(); Type: FUNCTION; Schema: hist; Owner: -
--

CREATE FUNCTION hist.relation_valida() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    v_sim boolean;
BEGIN
    SELECT simetrica INTO v_sim FROM hist.vocab WHERE kind = 'relation_type' AND key = NEW.relation_type;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'hist.relation: relation_type % no esta en hist.vocab', NEW.relation_type
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_sim AND NEW.subject_id > NEW.object_id THEN
        RAISE EXCEPTION 'hist.relation: % es simetrica y se guarda con subject_id < object_id', NEW.relation_type
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;


--
-- Name: FUNCTION relation_valida(); Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON FUNCTION hist.relation_valida() IS 'Clave foranea contra hist.vocab (kind=relation_type) y forma canonica de las simetricas. Un CHECK no puede leer otra tabla.';


--
-- Name: codigo_raiz(); Type: FUNCTION; Schema: indicadores; Owner: -
--

CREATE FUNCTION indicadores.codigo_raiz() RETURNS text
    LANGUAGE sql STABLE
    AS $$
    SELECT trim(codigo_iso) FROM geo.nacion WHERE deleted_at IS NULL ORDER BY id LIMIT 1
$$;


--
-- Name: FUNCTION codigo_raiz(); Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON FUNCTION indicadores.codigo_raiz() IS 'Codigo ISO-2 de la raiz de geo.* (hoy ES). Solo para traducir el NULL heredado de nivel nacional (105).';


--
-- Name: observacion_codigo_legado(); Type: FUNCTION; Schema: indicadores; Owner: -
--

CREATE FUNCTION indicadores.observacion_codigo_legado() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.codigo_ine IS NULL AND NEW.nivel = 'nacional' THEN
        NEW.codigo_ine := indicadores.codigo_raiz();
    END IF;
    RETURN NEW;
END $$;


--
-- Name: observacion_resolver_entidad(); Type: FUNCTION; Schema: indicadores; Owner: -
--

CREATE FUNCTION indicadores.observacion_resolver_entidad() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.entidad_id IS NULL THEN
        NEW.entidad_id := indicadores.resolver_entidad(NEW.nivel, NEW.codigo_ine);
    END IF;
    RETURN NEW;
END $$;


--
-- Name: catalogo_refresco; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.catalogo_refresco (
    id boolean DEFAULT true NOT NULL,
    refrescado_en timestamp with time zone DEFAULT now() NOT NULL,
    ms integer,
    n_variantes integer,
    n_serie_nivel integer,
    n_cobertura integer,
    CONSTRAINT catalogo_refresco_id_check CHECK (id)
);


--
-- Name: TABLE catalogo_refresco; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON TABLE indicadores.catalogo_refresco IS 'Una sola fila: cuando se refresco por ultima vez el catalogo materializado, cuanto tardo y cuantas filas dejo. Existe para que "el catalogo esta obsoleto" sea una consulta y no una sorpresa.';


--
-- Name: refrescar_catalogo(boolean); Type: FUNCTION; Schema: indicadores; Owner: -
--

CREATE FUNCTION indicadores.refrescar_catalogo(concurrente boolean DEFAULT true) RETURNS indicadores.catalogo_refresco
    LANGUAGE plpgsql
    SET work_mem TO '256MB'
    AS $$
DECLARE
    t0   timestamptz := clock_timestamp();
    modo text := CASE WHEN concurrente THEN 'CONCURRENTLY' ELSE '' END;
    fila indicadores.catalogo_refresco;
BEGIN
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_variante', modo);
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_serie_nivel', modo);
    -- 082: series por entidad, lo que el explorador de agentes pinta en cada fila.
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_entidad_serie', modo);
    -- 106: anyos por fuente, lo que la linea temporal y la eleccion de fuente leen.
    EXECUTE format('REFRESH MATERIALIZED VIEW %s indicadores.catalogo_cobertura', modo);

    -- `REFRESH` reescribe las filas pero NO recalcula las estadisticas, y el autovacuum no
    -- entra en las vistas materializadas.
    ANALYZE indicadores.catalogo_variante;
    ANALYZE indicadores.catalogo_serie_nivel;
    ANALYZE indicadores.catalogo_entidad_serie;
    ANALYZE indicadores.catalogo_cobertura;

    INSERT INTO indicadores.catalogo_refresco (id, refrescado_en, ms, n_variantes, n_serie_nivel, n_cobertura)
    VALUES (
        true,
        now(),
        (EXTRACT(EPOCH FROM clock_timestamp() - t0) * 1000)::int,
        (SELECT count(*) FROM indicadores.catalogo_variante),
        (SELECT count(*) FROM indicadores.catalogo_serie_nivel),
        (SELECT count(*) FROM indicadores.catalogo_cobertura)
    )
    ON CONFLICT (id) DO UPDATE
       SET refrescado_en = EXCLUDED.refrescado_en,
           ms            = EXCLUDED.ms,
           n_variantes   = EXCLUDED.n_variantes,
           n_serie_nivel = EXCLUDED.n_serie_nivel,
           n_cobertura   = EXCLUDED.n_cobertura
    RETURNING * INTO fila;

    RETURN fila;
END;
$$;


--
-- Name: FUNCTION refrescar_catalogo(concurrente boolean); Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON FUNCTION indicadores.refrescar_catalogo(concurrente boolean) IS 'Reconstruye el catalogo materializado y deja constancia en `indicadores.catalogo_refresco`. La llama la ingesta al terminar de publicar una fuente (`datamaps-ingest series-ingest`, y a mano con `catalogo-refrescar`).';


--
-- Name: resolver_entidad(text, text, date); Type: FUNCTION; Schema: indicadores; Owner: -
--

CREATE FUNCTION indicadores.resolver_entidad(p_nivel text, p_codigo text, p_fecha date DEFAULT NULL::date) RETURNS bigint
    LANGUAGE sql STABLE
    AS $_$
    SELECT COALESCE(
        CASE WHEN p_codigo ~ '^entidad:id:[0-9]{1,15}$'
             THEN geo.entidad_por_referencia(p_codigo, p_fecha) END,
        (SELECT COALESCE(ne.entidad_fija_id,
                         CASE WHEN p_codigo IS NULL THEN NULL
                              ELSE COALESCE(geo.entidad_por_codigo(ne.esquema, p_codigo, p_fecha),
                                            CASE WHEN ne.esquema_alterno IS NOT NULL
                                                 THEN geo.entidad_por_codigo(ne.esquema_alterno, p_codigo, p_fecha) END)
                         END)
           FROM indicadores.nivel_esquema ne
          WHERE ne.nivel = p_nivel))
$_$;


--
-- Name: validar_dimensiones(); Type: FUNCTION; Schema: indicadores; Owner: -
--

CREATE FUNCTION indicadores.validar_dimensiones() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE k text; v text; n int;
BEGIN
    IF NEW.dimensiones IS NULL OR NEW.dimensiones = '{}'::jsonb THEN
        RETURN NEW;
    END IF;
    IF jsonb_typeof(NEW.dimensiones) <> 'object' THEN
        RAISE EXCEPTION 'fuente_serie.dimensiones debe ser un objeto jsonb, es %',
              jsonb_typeof(NEW.dimensiones);
    END IF;

    -- 1. Vocabulario controlado: cada par (clave, valor) tiene que existir.
    FOR k, v IN SELECT * FROM jsonb_each_text(NEW.dimensiones) LOOP
        PERFORM 1 FROM indicadores.dimension_valor dv
          WHERE dv.dimension = k AND dv.valor = v;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'dimension desconocida %=% en la serie %/%',
                  k, v, NEW.source_id, NEW.serie_externa;
        END IF;
    END LOOP;

    -- 2. Pares acoplados: si estan las dos claves, el par tiene que estar admitido.
    --    Solo se exige cuando ambas estan presentes; una serie sin moneda (un
    --    indice) no entra aqui.
    IF NEW.dimensiones ? 'conversion' AND NEW.dimensiones ? 'moneda' THEN
        SELECT count(*) INTO n FROM indicadores.dimension_compat c
         WHERE c.dim_a = 'conversion' AND c.dim_b = 'moneda'
           AND c.val_a = NEW.dimensiones ->> 'conversion'
           AND c.val_b = NEW.dimensiones ->> 'moneda';
        IF n = 0 THEN
            RAISE EXCEPTION 'conversion=% incompatible con moneda=% en la serie %/%',
                  NEW.dimensiones ->> 'conversion', NEW.dimensiones ->> 'moneda',
                  NEW.source_id, NEW.serie_externa;
        END IF;
    END IF;

    -- 3. Precios y ano base van juntos o no van.
    IF NEW.dimensiones ->> 'precios' = 'corrientes' AND NEW.dimensiones ? 'anyo_base' THEN
        RAISE EXCEPTION 'precios=corrientes no admite anyo_base (serie %/%)',
              NEW.source_id, NEW.serie_externa;
    END IF;
    IF NEW.dimensiones ->> 'precios' = 'constantes' AND NOT NEW.dimensiones ? 'anyo_base' THEN
        RAISE EXCEPTION 'precios=constantes exige anyo_base (usa por_pais si varia por pais; serie %/%)',
              NEW.source_id, NEW.serie_externa;
    END IF;

    RETURN NEW;
END $$;


--
-- Name: validar_expresion_defecto(); Type: FUNCTION; Schema: indicadores; Owner: -
--

CREATE FUNCTION indicadores.validar_expresion_defecto() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE k text; v text;
BEGIN
    IF jsonb_typeof(NEW.expresion_defecto) <> 'object' THEN
        RAISE EXCEPTION 'indicador.expresion_defecto debe ser un objeto jsonb (indicador %)',
              NEW.codigo;
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each_text(NEW.expresion_defecto) LOOP
        -- `null` = el eje debe estar ausente: basta con que la dimension exista.
        IF v IS NULL THEN
            PERFORM 1 FROM indicadores.dimension d WHERE d.clave = k;
        ELSE
            PERFORM 1 FROM indicadores.dimension_valor dv
              WHERE dv.dimension = k AND dv.valor = v;
        END IF;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'dimension desconocida %=% en la expresion por defecto de %',
                  k, v, NEW.codigo;
        END IF;
    END LOOP;
    RETURN NEW;
END $$;


--
-- Name: registro_auto_register(); Type: FUNCTION; Schema: meta; Owner: -
--

CREATE FUNCTION meta.registro_auto_register() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE eid uuid; tipo text;
BEGIN
    IF NEW.entity_id IS NULL THEN
        SELECT clave INTO tipo FROM meta.objeto WHERE id = NEW.objeto_id;
        IF tipo IS NULL THEN
            RAISE EXCEPTION 'objeto_id % no existe en meta.objeto', NEW.objeto_id;
        END IF;
        INSERT INTO entities (entity_type) VALUES (tipo) RETURNING id INTO eid;
        NEW.entity_id := eid;
    END IF;
    RETURN NEW;
END;
$$;


--
-- Name: purgar(integer); Type: FUNCTION; Schema: ops; Owner: -
--

CREATE FUNCTION ops.purgar(dias integer DEFAULT 30) RETURNS bigint
    LANGUAGE plpgsql
    AS $$
DECLARE borrados bigint;
BEGIN
    -- job_log cae por CASCADE.
    WITH del AS (
        DELETE FROM ops.job
         WHERE estado IN ('succeeded','failed','cancelled','timeout')
           AND finalizado_en < now() - make_interval(days => dias)
        RETURNING 1
    )
    SELECT count(*) INTO borrados FROM del;
    RETURN borrados;
END;
$$;


--
-- Name: FUNCTION purgar(dias integer); Type: COMMENT; Schema: ops; Owner: -
--

COMMENT ON FUNCTION ops.purgar(dias integer) IS 'Borra jobs terminados con más de N días. Se invoca por el comando ops-purge, que está en la propia cola: el mantenimiento se agenda como un job más.';


--
-- Name: audit_log_trigger(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.audit_log_trigger() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    eid  uuid;
    op   char(1);
    orow jsonb;
    nrow jsonb;
BEGIN
    op := left(TG_OP, 1);

    IF TG_OP = 'DELETE' THEN
        orow := to_jsonb(OLD);
        nrow := NULL;
        BEGIN eid := OLD.entity_id; EXCEPTION WHEN undefined_column THEN eid := NULL; END;
    ELSIF TG_OP = 'INSERT' THEN
        orow := NULL;
        nrow := to_jsonb(NEW);
        BEGIN eid := NEW.entity_id; EXCEPTION WHEN undefined_column THEN eid := NULL; END;
    ELSE
        orow := to_jsonb(OLD);
        nrow := to_jsonb(NEW);
        BEGIN eid := NEW.entity_id; EXCEPTION WHEN undefined_column THEN eid := NULL; END;
    END IF;

    INSERT INTO audit_log (table_name, operation, entity_id, changed_by, old_data, new_data)
    VALUES (TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME, op, eid, current_user, orow, nrow);

    RETURN NULL;
END;
$$;


--
-- Name: entities_auto_register(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.entities_auto_register() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    eid uuid;
BEGIN
    IF NEW.entity_id IS NULL THEN
        INSERT INTO entities (entity_type) VALUES (TG_ARGV[0]) RETURNING id INTO eid;
        NEW.entity_id := eid;
    END IF;
    RETURN NEW;
END;
$$;


--
-- Name: partido_historia_track(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.partido_historia_track() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF OLD.nombre <> NEW.nombre OR OLD.color_hex <> NEW.color_hex THEN
        UPDATE elections.partido_historia
           SET valid_to = now()
         WHERE partido_id = OLD.id AND valid_to IS NULL;

        INSERT INTO elections.partido_historia (partido_id, nombre, color_hex)
        VALUES (NEW.id, NEW.nombre, NEW.color_hex);
    END IF;
    RETURN NEW;
END;
$$;


--
-- Name: inferir_flags_licencia(text); Type: FUNCTION; Schema: raw; Owner: -
--

CREATE FUNCTION raw.inferir_flags_licencia(lic text) RETURNS raw.flags_licencia
    LANGUAGE plpgsql IMMUTABLE
    AS $$
DECLARE
    t  text := coalesce(lic, '');
    nc boolean;
    nd boolean;
    sa boolean;
    permisiva boolean;
BEGIN
    IF btrim(t) = '' OR t ~* '\m(pendiente|unknown|desconocid\w*|sin licencia|sin terminos|a verificar|confirmar|por verificar|revisar terminos)\M' THEN
        RETURN (NULL, NULL, NULL, NULL)::raw.flags_licencia;
    END IF;
    nc := t ~* '(by[- ]nc|non[- ]?commercial|no comercial|not to be used for any commercial|fines no comerciales|uso no comercial)';
    nd := t ~* '(by[- ](nc[- ])?nd|no[- ]?derivative|sin obra derivada|no derivadas)';
    sa := t ~* '(by[- ]sa|by[- ]nc[- ]sa|share[- ]?alike|compartir[- ]?igual|odbl)';
    permisiva := t ~* '(cc0|public domain|dominio p.blico|cc[- ]?by|creative commons attribution|reconocimiento|\mrisp\M|rd 1495|real decreto 1495|ley 37/2007|2011/833|reutilizaci.n con atribuci.n|condiciones de reutilizaci.n)';
    IF nc THEN
        RETURN (true, NOT nd, false, sa AND NOT nd)::raw.flags_licencia;
    ELSIF nd THEN
        RETURN (true, false, true, false)::raw.flags_licencia;
    ELSIF sa THEN
        RETURN (true, true, true, true)::raw.flags_licencia;
    ELSIF permisiva THEN
        RETURN (true, true, true, false)::raw.flags_licencia;
    END IF;
    RETURN (NULL, NULL, NULL, NULL)::raw.flags_licencia;
END $$;


--
-- Name: FUNCTION inferir_flags_licencia(lic text); Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON FUNCTION raw.inferir_flags_licencia(lic text) IS 'Escalera de inferencia de los cuatro flags desde el texto libre de license. Es inferencia: se marca licencia_clasificacion=inferida y la evidencia citable manda.';


--
-- Name: license_class_de(boolean, boolean, boolean, boolean); Type: FUNCTION; Schema: raw; Owner: -
--

CREATE FUNCTION raw.license_class_de(redistribuible boolean, derivable boolean, comercial boolean, copyleft boolean) RETURNS text
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT CASE
        WHEN redistribuible IS NULL OR derivable IS NULL OR comercial IS NULL OR copyleft IS NULL
             THEN 'desconocida'
        WHEN copyleft            THEN 'share_alike'
        WHEN NOT comercial       THEN 'no_comercial'
        WHEN NOT redistribuible OR NOT derivable THEN 'desconocida'
        ELSE 'permisiva'
    END
$$;


--
-- Name: FUNCTION license_class_de(redistribuible boolean, derivable boolean, comercial boolean, copyleft boolean); Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON FUNCTION raw.license_class_de(redistribuible boolean, derivable boolean, comercial boolean, copyleft boolean) IS 'Proyecta los cuatro flags a permisiva|share_alike|no_comercial|desconocida (054). No es un almacen: la clase no expresa SA+comercial ni ND.';


--
-- Name: escenario; Type: TABLE; Schema: analysis; Owner: -
--

CREATE TABLE analysis.escenario (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    entity_id uuid NOT NULL,
    nombre text NOT NULL,
    descripcion text,
    version_actual integer DEFAULT 1 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT escenario_check CHECK (((deleted_at IS NULL) OR (deleted_at >= created_at))),
    CONSTRAINT escenario_version_actual_check CHECK ((version_actual >= 1))
);


--
-- Name: escenario_version; Type: TABLE; Schema: analysis; Owner: -
--

CREATE TABLE analysis.escenario_version (
    escenario_id uuid NOT NULL,
    numero integer NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT escenario_version_numero_check CHECK ((numero >= 1))
);


--
-- Name: saved_view; Type: TABLE; Schema: analysis; Owner: -
--

CREATE TABLE analysis.saved_view (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    entity_id uuid NOT NULL,
    kind text NOT NULL,
    label text NOT NULL,
    payload jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT saved_view_check CHECK (((deleted_at IS NULL) OR (deleted_at >= created_at))),
    CONSTRAINT saved_view_kind_check CHECK ((kind = ANY (ARRAY['query'::text, 'group'::text, 'metric'::text, 'frontera'::text])))
);


--
-- Name: bloque; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.bloque (
    id text NOT NULL,
    label text NOT NULL,
    color_hex character(7) NOT NULL,
    orden smallint NOT NULL
);


--
-- Name: candidatura; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.candidatura (
    id integer NOT NULL,
    eleccion_id text NOT NULL,
    partido_id integer NOT NULL,
    ambito_tipo text DEFAULT 'nacional'::text NOT NULL,
    ambito_ref_id integer,
    sigla_local text NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: TABLE candidatura; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON TABLE elections.candidatura IS 'Cómo se presenta un partido en una elección y ámbito; absorbe coaliciones y variantes locales.';


--
-- Name: candidatura_id_seq; Type: SEQUENCE; Schema: elections; Owner: -
--

CREATE SEQUENCE elections.candidatura_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: candidatura_id_seq; Type: SEQUENCE OWNED BY; Schema: elections; Owner: -
--

ALTER SEQUENCE elections.candidatura_id_seq OWNED BY elections.candidatura.id;


--
-- Name: censo_mesa; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.censo_mesa (
    eleccion_id text NOT NULL,
    mesa_id integer NOT NULL,
    censo integer NOT NULL,
    votantes integer NOT NULL,
    votos_validos integer NOT NULL,
    votos_blancos integer DEFAULT 0 NOT NULL,
    votos_nulos integer DEFAULT 0 NOT NULL,
    CONSTRAINT censo_mesa_censo_check CHECK ((censo >= 0)),
    CONSTRAINT censo_mesa_votantes_check CHECK ((votantes >= 0)),
    CONSTRAINT censo_mesa_votos_blancos_check CHECK ((votos_blancos >= 0)),
    CONSTRAINT censo_mesa_votos_nulos_check CHECK ((votos_nulos >= 0)),
    CONSTRAINT censo_mesa_votos_validos_check CHECK ((votos_validos >= 0))
)
PARTITION BY LIST (eleccion_id);


--
-- Name: censo_mesa_default; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.censo_mesa_default (
    eleccion_id text NOT NULL,
    mesa_id integer NOT NULL,
    censo integer NOT NULL,
    votantes integer NOT NULL,
    votos_validos integer NOT NULL,
    votos_blancos integer DEFAULT 0 NOT NULL,
    votos_nulos integer DEFAULT 0 NOT NULL,
    CONSTRAINT censo_mesa_censo_check CHECK ((censo >= 0)),
    CONSTRAINT censo_mesa_votantes_check CHECK ((votantes >= 0)),
    CONSTRAINT censo_mesa_votos_blancos_check CHECK ((votos_blancos >= 0)),
    CONSTRAINT censo_mesa_votos_nulos_check CHECK ((votos_nulos >= 0)),
    CONSTRAINT censo_mesa_votos_validos_check CHECK ((votos_validos >= 0))
);


--
-- Name: censo_participacion; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.censo_participacion (
    eleccion_id text NOT NULL,
    ambito_tipo text NOT NULL,
    ambito_ref_id integer NOT NULL,
    censo integer NOT NULL,
    votantes integer NOT NULL,
    votos_validos integer NOT NULL,
    votos_blancos integer DEFAULT 0 NOT NULL,
    votos_nulos integer DEFAULT 0 NOT NULL,
    provincia_id smallint,
    municipio_id integer,
    CONSTRAINT censo_participacion_censo_check CHECK ((censo >= 0)),
    CONSTRAINT censo_participacion_votantes_check CHECK ((votantes >= 0)),
    CONSTRAINT censo_participacion_votos_blancos_check CHECK ((votos_blancos >= 0)),
    CONSTRAINT censo_participacion_votos_nulos_check CHECK ((votos_nulos >= 0)),
    CONSTRAINT censo_participacion_votos_validos_check CHECK ((votos_validos >= 0)),
    CONSTRAINT ck_censo_ambito_exclusivo CHECK ((((provincia_id IS NOT NULL) AND (municipio_id IS NULL)) OR ((provincia_id IS NULL) AND (municipio_id IS NOT NULL))))
);


--
-- Name: circunscripcion; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.circunscripcion (
    eleccion_id text NOT NULL,
    entidad_id bigint NOT NULL,
    tier smallint DEFAULT 1 NOT NULL,
    escanos smallint,
    esquema text NOT NULL,
    CONSTRAINT circunscripcion_escanos_check CHECK ((escanos >= 0)),
    CONSTRAINT circunscripcion_tier_check CHECK ((tier = ANY (ARRAY[1, 2])))
);


--
-- Name: TABLE circunscripcion; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON TABLE elections.circunscripcion IS 'La circunscripcion deja de ser una provincia: es cualquier entidad con magnitud, por eleccion y tier. tier 1 = distrito que elige (Wahlkreis, circonscription, collegio uninominale, distrito, kraj); tier 2 = nivel de lista de los sistemas mixtos (Land, collegio plurinominale).';


--
-- Name: COLUMN circunscripcion.escanos; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.circunscripcion.escanos IS 'Magnitud. NULL cuando la fuente no la da (reparto de listas aleman anterior a 2021).';


--
-- Name: eleccion; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.eleccion (
    id text NOT NULL,
    tipo text NOT NULL,
    fecha date NOT NULL,
    denominacion text NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    entity_id uuid NOT NULL,
    deleted_at timestamp with time zone,
    source_id text,
    jurisdiccion_id text,
    escanos_totales smallint,
    vueltas smallint DEFAULT 1 NOT NULL,
    parlgov_election_id integer,
    CONSTRAINT eleccion_escanos_totales_check CHECK ((escanos_totales > 0)),
    CONSTRAINT eleccion_vueltas_check CHECK (((vueltas >= 1) AND (vueltas <= 2)))
);


--
-- Name: COLUMN eleccion.source_id; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.eleccion.source_id IS 'Dataset del que salieron los resultados de esta eleccion (raw.raw_sources). De aqui cuelgan licencia y atribucion de todo elections.* para esa eleccion.';


--
-- Name: COLUMN eleccion.jurisdiccion_id; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.eleccion.jurisdiccion_id IS 'Quien convoca. NULL solo en filas anteriores a la 117 que no sean generales espanolas.';


--
-- Name: COLUMN eleccion.escanos_totales; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.eleccion.escanos_totales IS 'Escanos que reparte la eleccion (350 Congreso, 630 Bundestag 2025, 577 Assemblee…).';


--
-- Name: COLUMN eleccion.vueltas; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.eleccion.vueltas IS 'Cuantas vueltas tiene el sistema (2 en Francia). `resultado.vuelta` se mueve en [1, vueltas].';


--
-- Name: COLUMN eleccion.parlgov_election_id; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.eleccion.parlgov_election_id IS 'election_id de ParlGov (elections.eleccion_mundo, solo en la BD dev) para contrastar escanos. Sin FK a proposito: esas tablas no estan en las migraciones.';


--
-- Name: escanos_circunscripcion; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.escanos_circunscripcion (
    provincia_id smallint NOT NULL,
    eleccion_tipo text DEFAULT 'generales'::text NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    escanos smallint NOT NULL,
    CONSTRAINT escanos_circunscripcion_check CHECK (((valid_to IS NULL) OR (valid_to > valid_from))),
    CONSTRAINT escanos_circunscripcion_escanos_check CHECK ((escanos > 0))
);


--
-- Name: provincia; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.provincia (
    id smallint NOT NULL,
    codigo_ine character(2) NOT NULL,
    nombre text NOT NULL,
    ca_id smallint NOT NULL,
    escanos_congreso smallint DEFAULT 0 NOT NULL,
    geom public.geometry(MultiPolygon,4326) NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    entity_id uuid NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: COLUMN provincia.escanos_congreso; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.provincia.escanos_congreso IS 'Escaños asignados a la circunscripción para Generales. Ceuta/Melilla = 1; resto según LOREG.';


--
-- Name: escanos_vigentes; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.escanos_vigentes AS
 SELECT p.id AS provincia_id,
    p.codigo_ine,
    p.nombre,
    ec.escanos,
    ec.valid_from,
    ec.valid_to
   FROM (geo.provincia p
     JOIN elections.escanos_circunscripcion ec ON (((ec.provincia_id = p.id) AND (ec.eleccion_tipo = 'generales'::text) AND (ec.valid_from <= CURRENT_DATE) AND ((ec.valid_to IS NULL) OR (ec.valid_to > CURRENT_DATE)))));


--
-- Name: espectro; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.espectro (
    familia text NOT NULL,
    bloque_id text NOT NULL,
    valid_from date DEFAULT '1900-01-01'::date NOT NULL,
    valid_to date,
    CONSTRAINT espectro_check CHECK (((valid_to IS NULL) OR (valid_to > valid_from)))
);


--
-- Name: jurisdiccion; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.jurisdiccion (
    id text NOT NULL,
    entidad_id bigint NOT NULL,
    camara text NOT NULL,
    sistema text NOT NULL,
    nombre_camara text NOT NULL,
    poliwave_jur text,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT jurisdiccion_camara_check CHECK ((camara = ANY (ARRAY['congreso'::text, 'senado'::text, 'parlamento'::text, 'municipal'::text]))),
    CONSTRAINT jurisdiccion_id_check CHECK ((id ~ '^[A-Z]{2}-[A-Z]{2,4}$'::text)),
    CONSTRAINT jurisdiccion_sistema_check CHECK ((sistema = ANY (ARRAY['lista_pr'::text, 'fptp'::text, 'irv'::text, 'stv'::text, 'mmp'::text, 'dos_vueltas'::text, 'mixto'::text])))
);


--
-- Name: TABLE jurisdiccion; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON TABLE elections.jurisdiccion IS 'Quien convoca una eleccion: una entidad (pais, region) + una camara + un sistema electoral. Es la clave que permite tener elecciones de varios paises en las mismas tablas.';


--
-- Name: COLUMN jurisdiccion.camara; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.jurisdiccion.camara IS 'congreso = camara baja; parlamento = unicameral; senado; municipal.';


--
-- Name: COLUMN jurisdiccion.sistema; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.jurisdiccion.sistema IS 'lista_pr | fptp | irv | stv | mmp | dos_vueltas | mixto. Orienta a la app sobre que tiers y vueltas esperar.';


--
-- Name: jurisdiccion_fuente; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.jurisdiccion_fuente (
    id bigint NOT NULL,
    jurisdiccion_codigo text NOT NULL,
    jurisdiccion_nombre text NOT NULL,
    n_elecciones smallint,
    anios text,
    sistema text,
    categoria text NOT NULL,
    url text NOT NULL,
    dominio text NOT NULL,
    citado_por smallint,
    anios_enlace text,
    etiqueta text,
    source_id text,
    indice_source_id text DEFAULT 'poliwave_sources_index'::text NOT NULL,
    jurisdiccion_id text,
    CONSTRAINT jurisdiccion_fuente_categoria_check CHECK ((categoria = ANY (ARRAY['Results & vote data'::text, 'Constituency / district'::text, 'Boundaries / shapefiles'::text, 'Cross-checks & misc'::text]))),
    CONSTRAINT jurisdiccion_fuente_url_check CHECK ((url ~* '^https?://'::text))
);


--
-- Name: TABLE jurisdiccion_fuente; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON TABLE elections.jurisdiccion_fuente IS 'Indice de procedencia: que fuente primaria tiene los resultados, circunscripciones y fronteras de cada jurisdiccion del mundo. Solo enlaces; los datos se ingieren desde las fuentes, no desde el indice.';


--
-- Name: COLUMN jurisdiccion_fuente.source_id; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.jurisdiccion_fuente.source_id IS 'raw_sources.source_id si este enlace se adopto como fuente propia; NULL si es solo referencia.';


--
-- Name: jurisdiccion_fuente_id_seq; Type: SEQUENCE; Schema: elections; Owner: -
--

CREATE SEQUENCE elections.jurisdiccion_fuente_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: jurisdiccion_fuente_id_seq; Type: SEQUENCE OWNED BY; Schema: elections; Owner: -
--

ALTER SEQUENCE elections.jurisdiccion_fuente_id_seq OWNED BY elections.jurisdiccion_fuente.id;


--
-- Name: partido; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.partido (
    id integer NOT NULL,
    sigla text NOT NULL,
    nombre text NOT NULL,
    color_hex character(7) DEFAULT '#888888'::bpchar NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    entity_id uuid NOT NULL,
    deleted_at timestamp with time zone,
    canonico_id integer NOT NULL,
    jurisdiccion_id text,
    parlgov_party_id integer,
    wikidata text,
    CONSTRAINT partido_wikidata_check CHECK ((wikidata ~ '^Q[0-9]+$'::text))
);


--
-- Name: COLUMN partido.jurisdiccion_id; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.partido.jurisdiccion_id IS 'Jurisdiccion cuyas siglas usa este partido. NULL = catalogo espanol anterior a la 117.';


--
-- Name: COLUMN partido.parlgov_party_id; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.partido.parlgov_party_id IS 'party_id de ParlGov (elections.partido_mundo, solo en la BD dev): familia e izquierda-derecha. Sin FK a proposito.';


--
-- Name: partido_alias; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.partido_alias AS
 SELECT p.id AS partido_id,
    p.sigla,
    p.nombre,
    p.canonico_id,
    can.sigla AS canonico_sigla,
    can.nombre AS canonico_nombre,
    (p.id = p.canonico_id) AS es_canonico
   FROM (elections.partido p
     JOIN elections.partido can ON ((can.id = p.canonico_id)));


--
-- Name: partido_historia; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.partido_historia (
    id bigint NOT NULL,
    partido_id integer NOT NULL,
    nombre text NOT NULL,
    color_hex character(7) NOT NULL,
    valid_from timestamp with time zone DEFAULT now() NOT NULL,
    valid_to timestamp with time zone,
    CONSTRAINT partido_historia_check CHECK (((valid_to IS NULL) OR (valid_to > valid_from)))
);


--
-- Name: partido_historia_id_seq; Type: SEQUENCE; Schema: elections; Owner: -
--

CREATE SEQUENCE elections.partido_historia_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: partido_historia_id_seq; Type: SEQUENCE OWNED BY; Schema: elections; Owner: -
--

ALTER SEQUENCE elections.partido_historia_id_seq OWNED BY elections.partido_historia.id;


--
-- Name: partido_id_seq; Type: SEQUENCE; Schema: elections; Owner: -
--

CREATE SEQUENCE elections.partido_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: partido_id_seq; Type: SEQUENCE OWNED BY; Schema: elections; Owner: -
--

ALTER SEQUENCE elections.partido_id_seq OWNED BY elections.partido.id;


--
-- Name: resultado; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.resultado (
    eleccion_id text NOT NULL,
    entidad_id bigint NOT NULL,
    candidatura_id integer NOT NULL,
    votos bigint NOT NULL,
    escanos smallint,
    vuelta smallint DEFAULT 1 NOT NULL,
    tier smallint DEFAULT 1 NOT NULL,
    preferencia smallint,
    CONSTRAINT resultado_escanos_check CHECK ((escanos >= 0)),
    CONSTRAINT resultado_preferencia_check CHECK ((preferencia >= 1)),
    CONSTRAINT resultado_tier_check CHECK ((tier = ANY (ARRAY[1, 2]))),
    CONSTRAINT resultado_votos_check CHECK ((votos >= 0)),
    CONSTRAINT resultado_vuelta_check CHECK ((vuelta = ANY (ARRAY[1, 2])))
)
PARTITION BY LIST (eleccion_id);


--
-- Name: TABLE resultado; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON TABLE elections.resultado IS 'Resultado de una candidatura en una circunscripcion (entidad), vuelta y tier. Una particion por eleccion (elections.add_resultado_partition). Espana NO esta aqui: sigue en resultado_provincia y entra en v_resultado_circunscripcion por vista.';


--
-- Name: COLUMN resultado.escanos; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.resultado.escanos IS 'NULL = la fuente no da escanos en este nivel (p. ej. Zweitstimme por Wahlkreis).';


--
-- Name: COLUMN resultado.preferencia; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON COLUMN elections.resultado.preferencia IS 'Ronda de preferencia en STV/IRV. NULL en los sistemas de una sola cuenta. Nadie la escribe aun.';


--
-- Name: resultado_default; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.resultado_default (
    eleccion_id text NOT NULL,
    entidad_id bigint NOT NULL,
    candidatura_id integer NOT NULL,
    votos bigint NOT NULL,
    escanos smallint,
    vuelta smallint DEFAULT 1 NOT NULL,
    tier smallint DEFAULT 1 NOT NULL,
    preferencia smallint,
    CONSTRAINT resultado_escanos_check CHECK ((escanos >= 0)),
    CONSTRAINT resultado_preferencia_check CHECK ((preferencia >= 1)),
    CONSTRAINT resultado_tier_check CHECK ((tier = ANY (ARRAY[1, 2]))),
    CONSTRAINT resultado_votos_check CHECK ((votos >= 0)),
    CONSTRAINT resultado_vuelta_check CHECK ((vuelta = ANY (ARRAY[1, 2])))
);


--
-- Name: resultado_mesa; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.resultado_mesa (
    eleccion_id text NOT NULL,
    mesa_id integer NOT NULL,
    candidatura_id integer NOT NULL,
    votos integer NOT NULL,
    CONSTRAINT resultado_mesa_votos_check CHECK ((votos >= 0))
)
PARTITION BY LIST (eleccion_id);


--
-- Name: resultado_mesa_default; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.resultado_mesa_default (
    eleccion_id text NOT NULL,
    mesa_id integer NOT NULL,
    candidatura_id integer NOT NULL,
    votos integer NOT NULL,
    CONSTRAINT resultado_mesa_votos_check CHECK ((votos >= 0))
);


--
-- Name: resultado_municipio; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.resultado_municipio (
    eleccion_id text NOT NULL,
    municipio_id integer NOT NULL,
    candidatura_id integer NOT NULL,
    votos integer NOT NULL,
    CONSTRAINT resultado_municipio_votos_check1 CHECK ((votos >= 0))
)
PARTITION BY LIST (eleccion_id);


--
-- Name: resultado_municipio_default; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.resultado_municipio_default (
    eleccion_id text NOT NULL,
    municipio_id integer NOT NULL,
    candidatura_id integer NOT NULL,
    votos integer NOT NULL,
    CONSTRAINT resultado_municipio_votos_check1 CHECK ((votos >= 0))
);


--
-- Name: resultado_municipio_generales_20230723; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.resultado_municipio_generales_20230723 (
    eleccion_id text NOT NULL,
    municipio_id integer NOT NULL,
    candidatura_id integer NOT NULL,
    votos integer NOT NULL,
    CONSTRAINT resultado_municipio_votos_check1 CHECK ((votos >= 0))
);


--
-- Name: resultado_provincia; Type: TABLE; Schema: elections; Owner: -
--

CREATE TABLE elections.resultado_provincia (
    eleccion_id text NOT NULL,
    provincia_id smallint NOT NULL,
    candidatura_id integer NOT NULL,
    votos integer NOT NULL,
    escanos smallint DEFAULT 0 NOT NULL,
    CONSTRAINT resultado_provincia_escanos_check CHECK ((escanos >= 0)),
    CONSTRAINT resultado_provincia_votos_check CHECK ((votos >= 0))
);


--
-- Name: mesa_electoral; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.mesa_electoral (
    id integer NOT NULL,
    codigo_ine text NOT NULL,
    nombre text,
    municipio_id integer NOT NULL,
    barrio_id integer,
    seccion_censal text,
    entity_id uuid,
    deleted_at timestamp with time zone,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    seccion_id integer
);


--
-- Name: v_censo_seccion; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.v_censo_seccion AS
 SELECT cm.eleccion_id,
    me.seccion_id,
    sum(cm.censo) AS censo,
    sum(cm.votantes) AS votantes,
    sum(cm.votos_validos) AS votos_validos,
    sum(cm.votos_blancos) AS votos_blancos,
    sum(cm.votos_nulos) AS votos_nulos
   FROM (elections.censo_mesa cm
     JOIN geo.mesa_electoral me ON (((me.id = cm.mesa_id) AND (me.seccion_id IS NOT NULL))))
  GROUP BY cm.eleccion_id, me.seccion_id;


--
-- Name: v_resultado; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.v_resultado AS
 SELECT r.eleccion_id,
    r.entidad_id,
    r.vuelta,
    r.tier,
    can.id AS partido_id,
    can.sigla,
    can.nombre,
    can.color_hex,
    sum(r.votos) AS votos,
    sum(r.escanos) AS escanos
   FROM (((elections.resultado r
     JOIN elections.candidatura c ON ((c.id = r.candidatura_id)))
     JOIN elections.partido p ON ((p.id = c.partido_id)))
     JOIN elections.partido can ON ((can.id = COALESCE(p.canonico_id, p.id))))
  GROUP BY r.eleccion_id, r.entidad_id, r.vuelta, r.tier, can.id, can.sigla, can.nombre, can.color_hex;


--
-- Name: VIEW v_resultado; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON VIEW elections.v_resultado IS 'Resultado generico por partido canonico. Sin Espana (ver v_resultado_circunscripcion).';


--
-- Name: v_eleccion_parlgov; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.v_eleccion_parlgov AS
 SELECT e.id AS eleccion_id,
    e.jurisdiccion_id,
    e.fecha,
    e.parlgov_election_id,
    v.sigla,
    sum(v.escanos) AS escanos
   FROM (elections.eleccion e
     JOIN elections.v_resultado v ON ((v.eleccion_id = e.id)))
  WHERE (e.parlgov_election_id IS NOT NULL)
  GROUP BY e.id, e.jurisdiccion_id, e.fecha, e.parlgov_election_id, v.sigla;


--
-- Name: VIEW v_eleccion_parlgov; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON VIEW elections.v_eleccion_parlgov IS 'Escanos por sigla de las elecciones enlazadas a ParlGov, para compararlos con resultado_mundo a mano.';


--
-- Name: v_resultado_provincia; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.v_resultado_provincia AS
 SELECT rp.eleccion_id,
    rp.provincia_id,
    can.id AS partido_id,
    can.sigla,
    can.nombre,
    can.color_hex,
    sum(rp.votos) AS votos,
    sum(rp.escanos) AS escanos
   FROM (((elections.resultado_provincia rp
     JOIN elections.candidatura c ON ((c.id = rp.candidatura_id)))
     JOIN elections.partido p ON ((p.id = c.partido_id)))
     JOIN elections.partido can ON ((can.id = p.canonico_id)))
  GROUP BY rp.eleccion_id, rp.provincia_id, can.id, can.sigla, can.nombre, can.color_hex;


--
-- Name: entidad_codigo; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.entidad_codigo (
    entidad_id bigint NOT NULL,
    esquema text NOT NULL,
    codigo text NOT NULL,
    primario boolean DEFAULT false NOT NULL,
    vigencia daterange DEFAULT '(,)'::daterange NOT NULL,
    CONSTRAINT entidad_codigo_vigencia_no_vacia CHECK ((NOT isempty(vigencia)))
);


--
-- Name: TABLE entidad_codigo; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.entidad_codigo IS 'Identificadores de una entidad por esquema: iso_3166_1_alpha3, iso_3166_2, ine_municipio, nuts, wikidata, ohm_relation, geoboundaries_cgaz, natural_earth, hist_polity, hist_territory, un_m49…';


--
-- Name: v_resultado_circunscripcion; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.v_resultado_circunscripcion AS
 SELECT v.eleccion_id,
    v.entidad_id,
    v.vuelta,
    v.tier,
    ci.esquema,
    cod.codigo,
    e.nombre,
    ci.escanos AS escanos_circunscripcion,
    v.partido_id,
    v.sigla,
    v.nombre AS partido,
    v.color_hex,
    v.votos,
    v.escanos
   FROM (((elections.v_resultado v
     JOIN elections.circunscripcion ci ON (((ci.eleccion_id = v.eleccion_id) AND (ci.entidad_id = v.entidad_id) AND (ci.tier = v.tier))))
     JOIN geo.entidad e ON ((e.id = v.entidad_id)))
     LEFT JOIN LATERAL ( SELECT c.codigo
           FROM geo.entidad_codigo c
          WHERE ((c.entidad_id = v.entidad_id) AND (c.esquema = ci.esquema))
          ORDER BY c.primario DESC, (upper_inf(c.vigencia)) DESC
         LIMIT 1) cod ON (true))
UNION ALL
 SELECT rp.eleccion_id,
    e.id AS entidad_id,
    1 AS vuelta,
    1 AS tier,
    'ine_provincia'::text AS esquema,
    p.codigo_ine AS codigo,
    p.nombre,
    p.escanos_congreso AS escanos_circunscripcion,
    rp.partido_id,
    rp.sigla,
    rp.nombre AS partido,
    rp.color_hex,
    rp.votos,
    rp.escanos
   FROM ((elections.v_resultado_provincia rp
     JOIN geo.provincia p ON ((p.id = rp.provincia_id)))
     JOIN geo.entidad e ON (((e.origen_modelo = 'geo.provincia'::text) AND (e.codigo_legacy = (p.id)::text))));


--
-- Name: VIEW v_resultado_circunscripcion; Type: COMMENT; Schema: elections; Owner: -
--

COMMENT ON VIEW elections.v_resultado_circunscripcion IS 'Resultados por circunscripcion para cualquier eleccion: la tabla generica mas Espana por vista. codigo = el codigo de la entidad en el esquema con que se cargo (circunscripcion.esquema).';


--
-- Name: v_resultado_mesa; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.v_resultado_mesa AS
 SELECT rm.eleccion_id,
    rm.mesa_id,
    can.id AS partido_id,
    can.sigla,
    can.nombre,
    can.color_hex,
    sum(rm.votos) AS votos
   FROM (((elections.resultado_mesa rm
     JOIN elections.candidatura c ON ((c.id = rm.candidatura_id)))
     JOIN elections.partido p ON ((p.id = c.partido_id)))
     JOIN elections.partido can ON ((can.id = p.canonico_id)))
  GROUP BY rm.eleccion_id, rm.mesa_id, can.id, can.sigla, can.nombre, can.color_hex;


--
-- Name: v_resultado_municipio; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.v_resultado_municipio AS
 SELECT rm.eleccion_id,
    rm.municipio_id,
    can.id AS partido_id,
    can.sigla,
    can.nombre,
    can.color_hex,
    sum(rm.votos) AS votos
   FROM (((elections.resultado_municipio rm
     JOIN elections.candidatura c ON ((c.id = rm.candidatura_id)))
     JOIN elections.partido p ON ((p.id = c.partido_id)))
     JOIN elections.partido can ON ((can.id = p.canonico_id)))
  GROUP BY rm.eleccion_id, rm.municipio_id, can.id, can.sigla, can.nombre, can.color_hex;


--
-- Name: v_resultado_seccion; Type: VIEW; Schema: elections; Owner: -
--

CREATE VIEW elections.v_resultado_seccion AS
 SELECT rm.eleccion_id,
    me.seccion_id,
    can.id AS partido_id,
    can.sigla,
    can.nombre,
    can.color_hex,
    sum(rm.votos) AS votos
   FROM ((((elections.resultado_mesa rm
     JOIN geo.mesa_electoral me ON (((me.id = rm.mesa_id) AND (me.seccion_id IS NOT NULL))))
     JOIN elections.candidatura c ON ((c.id = rm.candidatura_id)))
     JOIN elections.partido p ON ((p.id = c.partido_id)))
     JOIN elections.partido can ON ((can.id = p.canonico_id)))
  GROUP BY rm.eleccion_id, me.seccion_id, can.id, can.sigla, can.nombre, can.color_hex;


--
-- Name: asentamiento; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.asentamiento (
    entidad_id bigint NOT NULL,
    clase text NOT NULL,
    poblacion_ref integer,
    poblacion_anyo smallint,
    dibujable boolean DEFAULT true NOT NULL,
    vigencia_cierta daterange,
    certeza text,
    fuente_fechas text,
    fuente_id text NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT asentamiento_clase_check CHECK ((clase = ANY (ARRAY['capital_estado'::text, 'ciudad'::text, 'ciudad_historica'::text, 'capital_municipio'::text, 'nucleo'::text, 'diseminado'::text, 'agrupacion'::text, 'yacimiento'::text]))),
    CONSTRAINT asentamiento_poblacion_check CHECK ((poblacion_ref >= 0))
);


--
-- Name: TABLE asentamiento; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.asentamiento IS 'Atributos de las entidades de tipo asentamiento que el mapa de puntos necesita: clase, poblacion de referencia (decide a que zoom aparece), si se dibuja y la vigencia cierta. La existencia posible vive en geo.entidad.vigencia.';


--
-- Name: COLUMN asentamiento.dibujable; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.asentamiento.dibujable IS 'false = el lugar ya esta representado por otra fila (el NGMEP repite cada lugar como municipio, entidad singular y nucleo) o es una agrupacion sin punto propio.';


--
-- Name: comunidad_autonoma; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.comunidad_autonoma (
    id smallint NOT NULL,
    codigo character(2) NOT NULL,
    nombre text NOT NULL,
    geom public.geometry(MultiPolygon,4326) NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    entity_id uuid NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: entidad_frontera; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.entidad_frontera (
    id bigint NOT NULL,
    entidad_id bigint NOT NULL,
    fuente_id text NOT NULL,
    vigencia daterange DEFAULT '(,)'::daterange NOT NULL,
    vigencia_cierta daterange,
    certeza text,
    geom public.geometry(Geometry,4326) NOT NULL,
    geom_simple public.geometry(Geometry,4326),
    origen_modelo text,
    origen_id text,
    n_puntos integer,
    area_km2 double precision,
    CONSTRAINT frontera_tipo_geom CHECK ((public.geometrytype(geom) = ANY (ARRAY['MULTIPOLYGON'::text, 'POINT'::text]))),
    CONSTRAINT frontera_vigencia_no_vacia CHECK ((NOT isempty(vigencia)))
);


--
-- Name: TABLE entidad_frontera; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.entidad_frontera IS 'Una forma por (entidad, fuente, vigencia). Funde world.country_boundary, world.admin_area.geom, geo.*.geom y hist.territory_shape en una sola tabla con tiempo.';


--
-- Name: COLUMN entidad_frontera.n_puntos; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.entidad_frontera.n_puntos IS 'ST_NPoints(geom). Lo mantiene el trigger trg_entidad_frontera_medidas.';


--
-- Name: COLUMN entidad_frontera.area_km2; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.entidad_frontera.area_km2 IS 'ST_Area(COALESCE(geom_simple, geom)::geography) / 1e6, sin redondear (0 en puntos). Lo mantiene el trigger trg_entidad_frontera_medidas.';


--
-- Name: entidad_jerarquia; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.entidad_jerarquia (
    id bigint NOT NULL,
    padre_id bigint NOT NULL,
    hijo_id bigint NOT NULL,
    tipo text DEFAULT 'contiene'::text NOT NULL,
    fuente_id text NOT NULL,
    vigencia daterange DEFAULT '(,)'::daterange NOT NULL,
    CONSTRAINT jerarquia_sin_bucle CHECK ((padre_id <> hijo_id)),
    CONSTRAINT jerarquia_vigencia_no_vacia CHECK ((NOT isempty(vigencia)))
);


--
-- Name: TABLE entidad_jerarquia; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.entidad_jerarquia IS 'Relacion tipada padre->hijo con fuente y vigencia. La jerarquia depende de la fuente igual que las fronteras: CGAZ y Natural Earth dividen Espana distinto y las dos son ciertas.';


--
-- Name: municipio; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.municipio (
    id integer NOT NULL,
    codigo_ine character(5) NOT NULL,
    nombre text NOT NULL,
    provincia_id smallint NOT NULL,
    poblacion integer,
    geom public.geometry(MultiPolygon,4326) NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    entity_id uuid NOT NULL,
    deleted_at timestamp with time zone,
    entidad_capital_id integer
);


--
-- Name: COLUMN municipio.entidad_capital_id; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.municipio.entidad_capital_id IS 'Entidad "Capital de municipio" de MUNICIPIOS.COD_INE_CAPITAL (Nomenclátor IGN). No asumir que es la entidad de código "<codigo_ine>00101": no lo es en general.';


--
-- Name: asentamiento_mapa; Type: MATERIALIZED VIEW; Schema: geo; Owner: -
--

CREATE MATERIALIZED VIEW geo.asentamiento_mapa AS
 WITH punto AS (
         SELECT DISTINCT ON (f.entidad_id) f.entidad_id,
            f.geom,
            f.fuente_id
           FROM (geo.asentamiento a_1
             JOIN geo.entidad_frontera f ON ((f.entidad_id = a_1.entidad_id)))
          WHERE (a_1.dibujable AND (public.geometrytype(f.geom) = 'POINT'::text))
          ORDER BY f.entidad_id,
                CASE f.fuente_id
                    WHEN 'ign_cnig_nomenclator'::text THEN 1
                    WHEN 'wikidata_asentamientos'::text THEN 2
                    WHEN 'ohm_openhistoricalmap'::text THEN 3
                    WHEN 'openhistoricalmap'::text THEN 3
                    WHEN 'pleiades_places'::text THEN 4
                    ELSE 9
                END, (upper_inf(f.vigencia)) DESC, f.id
        ), fuentes AS (
         SELECT f.entidad_id,
            array_agg(DISTINCT f.fuente_id ORDER BY f.fuente_id) AS fuentes
           FROM (geo.asentamiento a_1
             JOIN geo.entidad_frontera f ON ((f.entidad_id = a_1.entidad_id)))
          WHERE (a_1.dibujable AND (public.geometrytype(f.geom) = 'POINT'::text))
          GROUP BY f.entidad_id
        ), municipio AS (
         SELECT DISTINCT ON (j.hijo_id) j.hijo_id AS entidad_id,
            btrim(c.codigo) AS codigo
           FROM (geo.entidad_jerarquia j
             JOIN geo.entidad_codigo c ON (((c.entidad_id = j.padre_id) AND (c.esquema = 'ine_municipio'::text))))
          WHERE (j.tipo = 'contiene'::text)
          ORDER BY j.hijo_id, (upper_inf(j.vigencia)) DESC, (upper_inf(c.vigencia)) DESC, j.id
        ), pais AS (
         SELECT DISTINCT ON (j.hijo_id) j.hijo_id AS entidad_id,
            btrim(c.codigo) AS codigo
           FROM (geo.entidad_jerarquia j
             JOIN geo.entidad_codigo c ON (((c.entidad_id = j.padre_id) AND (c.esquema = 'iso_3166_1_alpha3'::text))))
          WHERE (j.tipo = 'contiene'::text)
          ORDER BY j.hijo_id, (upper_inf(j.vigencia)) DESC, (upper_inf(c.vigencia)) DESC, j.id
        ), codigo AS (
         SELECT DISTINCT ON (k_1.entidad_id) k_1.entidad_id,
            k_1.codigo
           FROM geo.entidad_codigo k_1
          WHERE (k_1.esquema = 'asentamiento'::text)
          ORDER BY k_1.entidad_id, (upper_inf(k_1.vigencia)) DESC, k_1.codigo
        )
 SELECT e.id AS entidad_id,
    k.codigo,
    e.nombre,
    (p.geom)::public.geometry(Point,4326) AS geom,
    e.vigencia,
    (NOT lower_inf(e.vigencia)) AS inicio_conocido,
    a.vigencia_cierta,
    a.certeza,
    a.clase,
    a.poblacion_ref,
    geo.rango_asentamiento(a.clase, a.poblacion_ref) AS rango,
    mu.codigo AS a_municipio,
    btrim((pr.codigo_ine)::text) AS a_provincia,
    btrim((ca.codigo)::text) AS a_ccaa,
    COALESCE(pa.codigo,
        CASE
            WHEN (mu.codigo IS NOT NULL) THEN 'ESP'::text
            ELSE NULL::text
        END) AS a_pais,
    p.fuente_id,
    fu.fuentes
   FROM (((((((((geo.asentamiento a
     JOIN geo.entidad e ON (((e.id = a.entidad_id) AND (e.tipo = 'asentamiento'::text))))
     JOIN codigo k ON ((k.entidad_id = e.id)))
     JOIN punto p ON ((p.entidad_id = e.id)))
     JOIN fuentes fu ON ((fu.entidad_id = e.id)))
     LEFT JOIN municipio mu ON ((mu.entidad_id = e.id)))
     LEFT JOIN geo.municipio m ON (((btrim((m.codigo_ine)::text) = mu.codigo) AND (m.deleted_at IS NULL))))
     LEFT JOIN geo.provincia pr ON ((pr.id = m.provincia_id)))
     LEFT JOIN geo.comunidad_autonoma ca ON ((ca.id = pr.ca_id)))
     LEFT JOIN pais pa ON ((pa.entidad_id = e.id)))
  WHERE a.dibujable
  WITH NO DATA;


--
-- Name: MATERIALIZED VIEW asentamiento_mapa; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON MATERIALIZED VIEW geo.asentamiento_mapa IS 'Una fila por asentamiento dibujable, con su punto elegido entre fuentes, el zoom minimo al que aparece (rango) y los codigos de los territorios que lo contienen. Es lo unico que lee /api/asentamientos. Se refresca con geo.refrescar_asentamientos().';


--
-- Name: asentamiento_poblacion; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.asentamiento_poblacion (
    entidad_id bigint NOT NULL,
    anyo smallint NOT NULL,
    valor integer NOT NULL,
    fuente_id text NOT NULL,
    CONSTRAINT asentamiento_poblacion_valor_check CHECK ((valor >= 0))
);


--
-- Name: TABLE asentamiento_poblacion; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.asentamiento_poblacion IS 'Serie de población de un asentamiento: una cifra por año y fuente (130).';


--
-- Name: barrio; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.barrio (
    id integer NOT NULL,
    codigo_ine text NOT NULL,
    nombre text NOT NULL,
    municipio_id integer NOT NULL,
    geom public.geometry(MultiPolygon,4326),
    entity_id uuid,
    deleted_at timestamp with time zone,
    creado_en timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: barrio_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.barrio_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: barrio_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.barrio_id_seq OWNED BY geo.barrio.id;


--
-- Name: comunidad_autonoma_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.comunidad_autonoma_id_seq
    AS smallint
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: comunidad_autonoma_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.comunidad_autonoma_id_seq OWNED BY geo.comunidad_autonoma.id;


--
-- Name: entidad_cambio; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.entidad_cambio (
    id bigint NOT NULL,
    en timestamp with time zone DEFAULT now() NOT NULL,
    operacion text NOT NULL,
    entidad_id bigint,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    resultado jsonb,
    usuario text DEFAULT CURRENT_USER NOT NULL
);


--
-- Name: TABLE entidad_cambio; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.entidad_cambio IS 'Una fila por operacion de gestion manual (geo.gestion_*). max(id) es la version que usa la web para invalidar las geometrias cacheadas del mapa.';


--
-- Name: entidad_cambio_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.entidad_cambio_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: entidad_cambio_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.entidad_cambio_id_seq OWNED BY geo.entidad_cambio.id;


--
-- Name: entidad_frontera_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.entidad_frontera_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: entidad_frontera_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.entidad_frontera_id_seq OWNED BY geo.entidad_frontera.id;


--
-- Name: entidad_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.entidad_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: entidad_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.entidad_id_seq OWNED BY geo.entidad.id;


--
-- Name: entidad_jerarquia_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.entidad_jerarquia_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: entidad_jerarquia_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.entidad_jerarquia_id_seq OWNED BY geo.entidad_jerarquia.id;


--
-- Name: entidad_nombre; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.entidad_nombre (
    id bigint NOT NULL,
    entidad_id bigint NOT NULL,
    nombre text NOT NULL,
    lang text,
    primario boolean DEFAULT false NOT NULL,
    vigencia daterange DEFAULT '(,)'::daterange NOT NULL,
    fuente_id text NOT NULL,
    CONSTRAINT entidad_nombre_no_vacio CHECK ((btrim(nombre) <> ''::text)),
    CONSTRAINT entidad_nombre_vigencia_no_vacia CHECK ((NOT isempty(vigencia)))
);


--
-- Name: TABLE entidad_nombre; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.entidad_nombre IS 'Nombres de una entidad con idioma, vigencia y fuente. geo.entidad.nombre sigue siendo el nombre por defecto; esta tabla permite rotular con el nombre que el lugar tenia en la fecha del mapa.';


--
-- Name: entidad_nombre_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.entidad_nombre_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: entidad_nombre_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.entidad_nombre_id_seq OWNED BY geo.entidad_nombre.id;


--
-- Name: entidad_poblacion; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.entidad_poblacion (
    id integer NOT NULL,
    codigo_ine character(11) NOT NULL,
    nombre text NOT NULL,
    tipo text NOT NULL,
    municipio_id integer NOT NULL,
    poblacion integer,
    altitud integer,
    geom public.geometry(Point,4326) NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE entidad_poblacion; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.entidad_poblacion IS 'Toponimia y entidades de población del Nomenclátor IGN/CNIG (NGMEP). La capital de un municipio NO es la entidad "..000101": sale de MUNICIPIOS.COD_INE_CAPITAL (ver geo.municipio.entidad_capital_id).';


--
-- Name: COLUMN entidad_poblacion.tipo; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.entidad_poblacion.tipo IS 'Literal de ENTIDADES.csv (seis valores: Municipio, Capital de municipio, Entidad singular, Entidad colectiva, Diseminado, Otras entidades). Copiado tal cual: el layout del código rompe en 349 filas medidas.';


--
-- Name: entidad_poblacion_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.entidad_poblacion_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: entidad_poblacion_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.entidad_poblacion_id_seq OWNED BY geo.entidad_poblacion.id;


--
-- Name: mesa_electoral_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.mesa_electoral_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mesa_electoral_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.mesa_electoral_id_seq OWNED BY geo.mesa_electoral.id;


--
-- Name: municipio_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.municipio_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: municipio_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.municipio_id_seq OWNED BY geo.municipio.id;


--
-- Name: nacion; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.nacion (
    id smallint NOT NULL,
    codigo_iso character(2) NOT NULL,
    nombre text NOT NULL,
    geom public.geometry(MultiPolygon,4326),
    entity_id uuid,
    deleted_at timestamp with time zone,
    creado_en timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: nacion_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.nacion_id_seq
    AS smallint
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: nacion_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.nacion_id_seq OWNED BY geo.nacion.id;


--
-- Name: nivel; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.nivel (
    key text NOT NULL,
    depth smallint NOT NULL,
    entity_type text NOT NULL,
    label_sing text NOT NULL,
    label_plur text NOT NULL,
    activo boolean DEFAULT true NOT NULL,
    tiene_geom boolean DEFAULT true NOT NULL,
    geom_source_id text
);


--
-- Name: TABLE nivel; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.nivel IS 'Catálogo ordenado de niveles territoriales. depth crece hacia el detalle.';


--
-- Name: COLUMN nivel.activo; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.nivel.activo IS 'Si el nivel tiene datos y se expone al frontend. Niveles scaffolding = false hasta cargar datos.';


--
-- Name: COLUMN nivel.tiene_geom; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.nivel.tiene_geom IS 'Si el nivel tiene geometría propia que el mapa pinta/drillea. Niveles solo-dato (mesa) = false.';


--
-- Name: COLUMN nivel.geom_source_id; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.nivel.geom_source_id IS 'Dataset del que salen las geometrias de este nivel (raw.raw_sources). NULL = nivel sin geometria propia o sin fuente registrada. El nivel mundial no se sirve desde aqui: sus limites cuelgan de world.country_boundary.source_id.';


--
-- Name: nivel_local; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.nivel_local (
    ambito_id bigint NOT NULL,
    profundidad_rel smallint NOT NULL,
    label_sing text NOT NULL,
    label_plur text NOT NULL,
    fuente_id text DEFAULT ''::text NOT NULL,
    CONSTRAINT nivel_local_profundidad_rel_check CHECK ((profundidad_rel >= 1))
);


--
-- Name: TABLE nivel_local; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.nivel_local IS 'El nombre de un nivel es local a un ambito: (Espana, 1) = Comunidad autonoma, (Francia, 1) = Region. Sin fila se usa el generico "Division de nivel N".';


--
-- Name: nuts_region; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.nuts_region (
    nuts_code text NOT NULL,
    nivel text NOT NULL,
    codigo_ine text NOT NULL,
    CONSTRAINT nuts_region_codigo_ine_check CHECK ((btrim(codigo_ine) <> ''::text)),
    CONSTRAINT nuts_region_nivel_check CHECK ((nivel = ANY (ARRAY['ccaa'::text, 'provincia'::text]))),
    CONSTRAINT nuts_region_nuts_code_check CHECK ((btrim(nuts_code) <> ''::text))
);


--
-- Name: TABLE nuts_region; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON TABLE geo.nuts_region IS 'Traduccion de codigo NUTS de Eurostat a ubicacion del modelo (nivel + codigo INE). Muchos-a-uno: varios NUTS pueden caer en la misma ubicacion. Lo que NO este aqui se filtra en la ingesta (otros paises, NUTS 1, Extra-Regio, islas).';


--
-- Name: COLUMN nuts_region.codigo_ine; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON COLUMN geo.nuts_region.codigo_ine IS 'geo.comunidad_autonoma.codigo cuando nivel=ccaa; geo.provincia.codigo_ine cuando nivel=provincia.';


--
-- Name: provincia_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.provincia_id_seq
    AS smallint
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: provincia_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.provincia_id_seq OWNED BY geo.provincia.id;


--
-- Name: seccion_censal; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.seccion_censal (
    id integer NOT NULL,
    codigo_ine character(10) NOT NULL,
    nombre text,
    municipio_id integer NOT NULL,
    geom public.geometry(MultiPolygon,4326),
    entity_id uuid,
    deleted_at timestamp with time zone,
    creado_en timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: seccion_censal_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.seccion_censal_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: seccion_censal_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.seccion_censal_id_seq OWNED BY geo.seccion_censal.id;


--
-- Name: supranacional; Type: TABLE; Schema: geo; Owner: -
--

CREATE TABLE geo.supranacional (
    id smallint NOT NULL,
    codigo text NOT NULL,
    nombre text NOT NULL,
    geom public.geometry(MultiPolygon,4326),
    entity_id uuid,
    deleted_at timestamp with time zone,
    creado_en timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: supranacional_id_seq; Type: SEQUENCE; Schema: geo; Owner: -
--

CREATE SEQUENCE geo.supranacional_id_seq
    AS smallint
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: supranacional_id_seq; Type: SEQUENCE OWNED BY; Schema: geo; Owner: -
--

ALTER SEQUENCE geo.supranacional_id_seq OWNED BY geo.supranacional.id;


--
-- Name: assertion; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.assertion (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id uuid,
    locator text,
    evidence_kind text DEFAULT 'known'::text NOT NULL,
    confidence text DEFAULT 'probable'::text NOT NULL,
    confidence_num numeric,
    asserted_on date,
    note text DEFAULT ''::text NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    creado_por text DEFAULT CURRENT_USER NOT NULL,
    CONSTRAINT assertion_confidence_num_check CHECK (((confidence_num IS NULL) OR ((confidence_num >= (0)::numeric) AND (confidence_num <= (1)::numeric))))
);


--
-- Name: COLUMN assertion.source_id; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.assertion.source_id IS 'NULL = afirmacion editorial nuestra, no respaldada por una fuente externa. Es una respuesta valida y hay que poder distinguirla.';


--
-- Name: COLUMN assertion.evidence_kind; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.assertion.evidence_kind IS 'known | reconstructed | estimated | interpretation | contested. Mismo vocabulario que el eje `Calculo` de web/lib/core/linaje.ts, extendido: un vocabulario, no dos.';


--
-- Name: COLUMN assertion.asserted_on; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.assertion.asserted_on IS 'Cuando lo dice la fuente. Distinto de cuando ocurrio el hecho, y distinto de cuando lo cargamos.';


--
-- Name: interpretation; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.interpretation (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    description text DEFAULT ''::text NOT NULL,
    is_default boolean DEFAULT false NOT NULL,
    CONSTRAINT interpretation_key_check CHECK ((key ~ '^[a-z][a-z0-9_]*$'::text))
);


--
-- Name: TABLE interpretation; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.interpretation IS 'Un punto de vista coherente: el conjunto de afirmaciones que se aceptan a la vez. Es lo que hace consultable un modelo con contradicciones — las consultas normales van contra la interpretacion por defecto y ven un mundo consistente.';


--
-- Name: interpretation_assertion; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.interpretation_assertion (
    interpretation_id uuid NOT NULL,
    assertion_id uuid NOT NULL
);


--
-- Name: relation; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.relation (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    subject_id uuid NOT NULL,
    object_id uuid NOT NULL,
    relation_type text NOT NULL,
    attrs jsonb DEFAULT '{}'::jsonb NOT NULL,
    event_id uuid,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    certain daterange GENERATED ALWAYS AS (hist.rango(start_latest, end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    src_ref text,
    note text DEFAULT ''::text NOT NULL,
    assertion_id uuid NOT NULL,
    CONSTRAINT relation_attrs_objeto CHECK ((jsonb_typeof(attrs) = 'object'::text)),
    CONSTRAINT relation_no_reflexiva CHECK ((subject_id <> object_id))
);


--
-- Name: TABLE relation; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.relation IS 'Relacion politica entre dos agentes (polity, persona, organizacion), siempre subordinado -> principal. Sin exclusividad: dos fuentes que se contradicen son dos filas.';


--
-- Name: COLUMN relation.attrs; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.relation.attrs IS 'Detalle que depende del tipo y de la fuente: {"organizacion": <entity_id>} en allied_with, {"fechas": "inicio:calificador,fin:clase"} con el origen de cada extremo, {"recortada": true} cuando el principal esta partido en fragmentos y la fila dura lo que el suyo.';


--
-- Name: COLUMN relation.src_ref; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.relation.src_ref IS 'Identidad de la fila dentro de su afirmacion (enunciado de Wikidata, relacion de OHM, clave del CSV). Con assertion_id es lo que hace idempotente cada carga.';


--
-- Name: source; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.source (
    entity_id uuid NOT NULL,
    source_kind text DEFAULT 'dataset'::text NOT NULL,
    title text NOT NULL,
    author text,
    published_year integer,
    url text,
    license text NOT NULL,
    attribution text DEFAULT ''::text NOT NULL,
    raw_source_id text,
    note text DEFAULT ''::text NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT source_license_check CHECK (((btrim(license) <> ''::text) AND (license !~* 'pendiente|unknown|desconocid'::text)))
);


--
-- Name: COLUMN source.raw_source_id; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.source.raw_source_id IS 'Puente al linaje que ya existe. Cuando la fuente historica es un dataset ingerido, apunta a raw.raw_sources y hereda su licencia y su estado; no se duplica el registro de fuentes.';


--
-- Name: CONSTRAINT source_license_check ON source; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON CONSTRAINT source_license_check ON hist.source IS 'Misma puerta de licencia que raw.raw_sources: no se guarda geometria historica sin licencia trazable.';


--
-- Name: vocab; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.vocab (
    kind text NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    label_inversa text,
    descripcion text DEFAULT ''::text NOT NULL,
    orden integer DEFAULT 100 NOT NULL,
    activo boolean DEFAULT true NOT NULL,
    simetrica boolean DEFAULT false NOT NULL,
    CONSTRAINT vocab_key_check CHECK ((key ~ '^[a-z][a-z0-9_]*$'::text))
);


--
-- Name: TABLE vocab; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.vocab IS 'Vocabularios abiertos: polity_kind, tie_type, event_kind, succession_kind, tenure_role, source_kind.';


--
-- Name: COLUMN vocab.simetrica; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.vocab.simetrica IS 'Solo para relation_type: la relacion se lee igual desde los dos extremos y se guarda una vez con subject_id < object_id.';


--
-- Name: v_relation; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_relation AS
 WITH base AS (
         SELECT r.id,
            r.subject_id,
            r.object_id,
            r.relation_type,
            r.attrs,
            r.event_id,
            r.start_earliest,
            r.start_latest,
            r.end_earliest,
            r.end_latest,
            r."precision",
            r.certain,
            r.possible,
            r.src_ref,
            r.note,
            r.assertion_id,
            a.evidence_kind,
            a.confidence,
            COALESCE(s.title, 'Editorial'::text) AS fuente,
            COALESCE(s.license, 'editorial'::text) AS licencia,
            (a.source_id IS NULL) AS editorial
           FROM ((((hist.relation r
             JOIN hist.assertion a ON ((a.id = r.assertion_id)))
             JOIN hist.interpretation_assertion ia ON ((ia.assertion_id = a.id)))
             JOIN hist.interpretation i ON (((i.id = ia.interpretation_id) AND i.is_default)))
             LEFT JOIN hist.source s ON ((s.entity_id = a.source_id)))
        ), vigente AS (
         SELECT b.id,
            b.subject_id,
            b.object_id,
            b.relation_type,
            b.attrs,
            b.event_id,
            b.start_earliest,
            b.start_latest,
            b.end_earliest,
            b.end_latest,
            b."precision",
            b.certain,
            b.possible,
            b.src_ref,
            b.note,
            b.assertion_id,
            b.evidence_kind,
            b.confidence,
            b.fuente,
            b.licencia,
            b.editorial
           FROM base b
          WHERE (b.editorial OR (NOT (EXISTS ( SELECT 1
                   FROM base e
                  WHERE (e.editorial AND (e.subject_id = b.subject_id) AND (e.object_id = b.object_id) AND (e.relation_type = b.relation_type) AND (e.possible && b.possible))))))
        )
 SELECT b.id,
    b.subject_id,
    b.object_id,
    b.relation_type,
    'directa'::text AS direccion,
    b.attrs,
    b.event_id,
    b.start_earliest,
    b.start_latest,
    b.end_earliest,
    b.end_latest,
    b."precision",
    b.certain,
    b.possible,
    b.src_ref,
    b.note,
    b.assertion_id,
    b.evidence_kind,
    b.confidence,
    b.fuente,
    b.licencia
   FROM vigente b
UNION ALL
 SELECT b.id,
    b.object_id AS subject_id,
    b.subject_id AS object_id,
    b.relation_type,
    'inversa'::text AS direccion,
    b.attrs,
    b.event_id,
    b.start_earliest,
    b.start_latest,
    b.end_earliest,
    b.end_latest,
    b."precision",
    b.certain,
    b.possible,
    b.src_ref,
    b.note,
    b.assertion_id,
    b.evidence_kind,
    b.confidence,
    b.fuente,
    b.licencia
   FROM (vigente b
     JOIN hist.vocab v ON (((v.kind = 'relation_type'::text) AND (v.key = b.relation_type) AND v.simetrica)));


--
-- Name: VIEW v_relation; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON VIEW hist.v_relation IS 'hist.relation segun la interpretacion por defecto, con fuente y licencia. Las simetricas aparecen en los dos sentidos (direccion directa/inversa); las demas solo en el suyo (subordinado -> principal). Si una fila editorial dice el mismo hecho (sujeto, objeto, tipo, vigencia solapada) que una de fuente, solo se ve la editorial.';


--
-- Name: v_entidad_relacion; Type: VIEW; Schema: geo; Owner: -
--

CREATE VIEW geo.v_entidad_relacion AS
 WITH r AS (
         SELECT v.id,
            v.subject_id,
            v.object_id,
            v.relation_type,
            v.direccion,
            v.attrs,
            v.event_id,
            v.start_earliest,
            v.start_latest,
            v.end_earliest,
            v.end_latest,
            v."precision",
            v.certain,
            v.possible,
            v.src_ref,
            v.note,
            v.assertion_id,
            v.evidence_kind,
            v.confidence,
            v.fuente,
            v.licencia,
            x.label,
            x.label_inversa
           FROM (hist.v_relation v
             JOIN hist.vocab x ON (((x.kind = 'relation_type'::text) AND (x.key = v.relation_type))))
          WHERE (v.direccion = 'directa'::text)
        ), ext AS (
         SELECT r.id,
            r.subject_id,
            r.object_id,
            r.relation_type,
            r.direccion,
            r.attrs,
            r.event_id,
            r.start_earliest,
            r.start_latest,
            r.end_earliest,
            r.end_latest,
            r."precision",
            r.certain,
            r.possible,
            r.src_ref,
            r.note,
            r.assertion_id,
            r.evidence_kind,
            r.confidence,
            r.fuente,
            r.licencia,
            r.label,
            r.label_inversa,
            COALESCE(cs.entidad_id, es.id) AS sujeto_entidad,
            COALESCE(co.entidad_id, eo.id) AS objeto_entidad
           FROM ((((r
             LEFT JOIN geo.entidad_codigo cs ON (((cs.esquema = 'hist_polity'::text) AND (cs.codigo = (r.subject_id)::text))))
             LEFT JOIN geo.entidad es ON ((es.entity_id = r.subject_id)))
             LEFT JOIN geo.entidad_codigo co ON (((co.esquema = 'hist_polity'::text) AND (co.codigo = (r.object_id)::text))))
             LEFT JOIN geo.entidad eo ON ((eo.entity_id = r.object_id)))
        )
 SELECT ('h:'::text || (e.id)::text) AS id,
    e.id AS relation_id,
    e.sujeto_entidad AS entidad_id,
    e.objeto_entidad AS otra_entidad_id,
    e.relation_type AS tipo,
    e.label AS etiqueta,
    'saliente'::text AS direccion,
    o.nombre AS otro_nombre,
    ('entidad:id:'::text || o.id) AS otro_urn,
    o.tipo AS otro_clase,
    e.possible AS vigencia,
    e.certain AS vigencia_cierta,
    e."precision",
    e.confidence,
    e.evidence_kind,
    e.fuente,
    e.licencia,
    e.attrs,
    e.assertion_id
   FROM (ext e
     JOIN geo.entidad o ON ((o.id = e.objeto_entidad)))
  WHERE (e.sujeto_entidad IS NOT NULL)
UNION ALL
 SELECT ('h:'::text || (e.id)::text) AS id,
    e.id AS relation_id,
    e.objeto_entidad AS entidad_id,
    e.sujeto_entidad AS otra_entidad_id,
    e.relation_type AS tipo,
    e.label_inversa AS etiqueta,
    'entrante'::text AS direccion,
    o.nombre AS otro_nombre,
    ('entidad:id:'::text || o.id) AS otro_urn,
    o.tipo AS otro_clase,
    e.possible AS vigencia,
    e.certain AS vigencia_cierta,
    e."precision",
    e.confidence,
    e.evidence_kind,
    e.fuente,
    e.licencia,
    e.attrs,
    e.assertion_id
   FROM (ext e
     JOIN geo.entidad o ON ((o.id = e.sujeto_entidad)))
  WHERE (e.objeto_entidad IS NOT NULL);


--
-- Name: VIEW v_entidad_relacion; Type: COMMENT; Schema: geo; Owner: -
--

COMMENT ON VIEW geo.v_entidad_relacion IS 'Relaciones entre agentes (hist.relation, interpretacion por defecto) vistas desde cada geo.entidad: una fila por extremo. direccion saliente = la entidad es el sujeto (es colonia de...), entrante = es el objeto (tiene por colonia a...). etiqueta ya resuelta del vocabulario.';


--
-- Name: shape_tierra; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.shape_tierra (
    shape_id uuid NOT NULL,
    geom public.geometry(MultiPolygon,4326) NOT NULL
);


--
-- Name: TABLE shape_tierra; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.shape_tierra IS 'Cada linde histórica recortada a la tierra firme de hoy (CGAZ). Caché de cálculo de hist.cobertura_anual: unir los recortes es lo mismo que recortar la unión —(A∪B)∩T = (A∩T)∪(B∩T)— y no revienta la memoria. La llena el cargador de OHM por lotes.';


--
-- Name: territory_shape; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.territory_shape (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    territory_id uuid NOT NULL,
    geom_core public.geometry(MultiPolygon,4326) NOT NULL,
    geom_simple public.geometry(MultiPolygon,4326) GENERATED ALWAYS AS ((public.st_multi(public.st_simplifypreservetopology(geom_core, (0.05)::double precision)))::public.geometry(MultiPolygon,4326)) STORED,
    certainty text DEFAULT 'approximate'::text NOT NULL,
    boundary_kind text DEFAULT 'linear'::text NOT NULL,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    certain daterange GENERATED ALWAYS AS (hist.rango(start_latest, end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    src_ref text,
    assertion_id uuid NOT NULL,
    start_event_id uuid,
    end_event_id uuid
);


--
-- Name: COLUMN territory_shape.geom_simple; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.territory_shape.geom_simple IS 'Columna generada, mismo patron que world.country_boundary (migracion 031): simplificar en vivo costaba ~30 s por peticion.';


--
-- Name: COLUMN territory_shape.boundary_kind; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.territory_shape.boundary_kind IS 'linear | frontier_zone. Distingue la linde-linea (moderna) de la linde-franja (marca, desierto, zona tribal). Dibujarlo todo como poligono nitido pierde una distincion historiograficamente real.';


--
-- Name: COLUMN territory_shape.src_ref; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.territory_shape.src_ref IS 'Clave natural de la linde en su fuente, como `<esquema>:<codigo>`: ohm_relation:4567 para OpenHistoricalMap (hasta la 133 era ohm:relation/4567). Es lo que usa hist-ohm-sync para encontrarla.';


--
-- Name: country_boundary; Type: TABLE; Schema: world; Owner: -
--

CREATE TABLE world.country_boundary (
    country_id smallint NOT NULL,
    source_id text NOT NULL,
    source_code text,
    simplified boolean DEFAULT false NOT NULL,
    geom public.geometry(MultiPolygon,4326) NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    geom_simple public.geometry(MultiPolygon,4326) GENERATED ALWAYS AS ((public.st_multi(public.st_simplifypreservetopology(geom, (0.05)::double precision)))::public.geometry(MultiPolygon,4326)) STORED,
    dataset_unit_id integer
);


--
-- Name: COLUMN country_boundary.geom_simple; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON COLUMN world.country_boundary.geom_simple IS 'Frontera simplificada (tol. 0,05°) para la coropleta mundial. Generada; no editar a mano.';


--
-- Name: cobertura_anual; Type: MATERIALIZED VIEW; Schema: hist; Owner: -
--

CREATE MATERIALIZED VIEW hist.cobertura_anual AS
 WITH anios AS (
         SELECT generate_series('-3000'::integer, '-100'::integer, 100) AS anio
        UNION ALL
         SELECT 1
        UNION ALL
         SELECT generate_series(10, 1490, 10) AS generate_series
        UNION ALL
         SELECT generate_series(1500, (EXTRACT(year FROM CURRENT_DATE))::integer, 1) AS generate_series
        ), referencia AS MATERIALIZED (
         SELECT (public.st_area((public.st_union(country_boundary.geom_simple))::public.geography) / ('1000000'::numeric)::double precision) AS km2
           FROM world.country_boundary
          WHERE (country_boundary.source_id = 'geoboundaries_cgaz'::text)
        ), poranio AS (
         SELECT a.anio,
            COALESCE((public.st_area((public.st_union(t.geom) FILTER (WHERE (s."precision" <> 'unknown'::text)))::public.geography) / ('1000000'::numeric)::double precision), (0)::double precision) AS km2,
            count(DISTINCT s.territory_id) FILTER (WHERE (s."precision" <> 'unknown'::text)) AS n_lindes,
            count(s.id) FILTER (WHERE (s."precision" = 'unknown'::text)) AS n_sin_fecha
           FROM ((anios a
             LEFT JOIN hist.territory_shape s ON ((s.possible @> make_date(a.anio, 7, 1))))
             LEFT JOIN hist.shape_tierra t ON ((t.shape_id = s.id)))
          GROUP BY a.anio
        )
 SELECT p.anio,
    round((p.km2)::numeric, 0) AS km2,
    round((((p.km2 / r.km2) * (100)::double precision))::numeric, 1) AS pct_2020,
    (p.n_lindes)::integer AS n_lindes,
    (p.n_sin_fecha)::integer AS n_sin_fecha
   FROM (poranio p
     CROSS JOIN referencia r)
  ORDER BY p.anio
  WITH NO DATA;


--
-- Name: MATERIALIZED VIEW cobertura_anual; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON MATERIALIZED VIEW hist.cobertura_anual IS 'Cobertura del mapa histórico por año (desde el 3000 a. C., cada siglo hasta el 1, cada década hasta 1490, cada año después): km² de tierra firme de hoy con linde conocida y su % sobre 2020; n_lindes = territorios con linde ese día. La puebla hist-ohm-sync (shape_tierra primero); sin poblar, la app lo dice.';


--
-- Name: entity_code; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.entity_code (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    entity_id uuid NOT NULL,
    scheme text NOT NULL,
    code text NOT NULL,
    is_primary boolean DEFAULT false NOT NULL,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'unknown'::text NOT NULL,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    note text DEFAULT ''::text NOT NULL,
    assertion_id uuid NOT NULL,
    CONSTRAINT entity_code_code_check CHECK ((btrim(code) <> ''::text)),
    CONSTRAINT entity_code_scheme_check CHECK ((scheme ~ '^[a-z][a-z0-9_]*$'::text))
);


--
-- Name: TABLE entity_code; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.entity_code IS 'Codigos externos de una entidad historica, fechados y con fuente. Es el puente entre el modelo historico (QID de Wikidata) y los datos que ya existen (ISO-3 en indicadores.observacion, ISO-2 en world.country).';


--
-- Name: COLUMN entity_code.scheme; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.entity_code.scheme IS 'Sistema de codificacion. Abierto: wikidata | iso_3166_1_alpha3 | iso_3166_1_alpha2 | iso_3166_3 | ohm_relation | cow | gleditsch_ward | superseded_by (134: el code es el uuid de la polity o territorio que absorbio a esta). El codigo va sin prefijo (wikidata: Q123; ohm_relation: el numero de la relacion, 4567). Como texto, en notas o src_ref, el par se escribe `<scheme>:<code>` (133).';


--
-- Name: COLUMN entity_code.possible; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.entity_code.possible IS 'Vigencia del CODIGO, no de la entidad: un pais puede cambiar de codigo sin dejar de existir, y un codigo puede reasignarse a otra entidad.';


--
-- Name: entity_name; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.entity_name (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    entity_id uuid NOT NULL,
    name text NOT NULL,
    lang text,
    script text,
    name_kind text DEFAULT 'common'::text NOT NULL,
    is_primary boolean DEFAULT false NOT NULL,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    assertion_id uuid NOT NULL,
    CONSTRAINT entity_name_name_check CHECK ((btrim(name) <> ''::text))
);


--
-- Name: COLUMN entity_name.name_kind; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.entity_name.name_kind IS 'official | common | endonym | exonym | historiographic | regnal.';


--
-- Name: event; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.event (
    entity_id uuid NOT NULL,
    event_kind text NOT NULL,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    certain daterange GENERATED ALWAYS AS (hist.rango(start_latest, end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    place_id uuid,
    note text DEFAULT ''::text NOT NULL,
    assertion_id uuid NOT NULL
);


--
-- Name: TABLE event; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.event IS 'Un hecho puntual o acotado que causa o acompaña cambios: creacion, disolucion, conquista, tratado... Es la entidad que enlazan start_event_id/end_event_id de tie, tenure, succession y territory_shape.';


--
-- Name: COLUMN event.place_id; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.event.place_id IS 'Donde ocurrio, si se sabe y si tiene sentido (una disolucion puede no tener lugar).';


--
-- Name: event_participant; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.event_participant (
    event_id uuid NOT NULL,
    participant_id uuid NOT NULL,
    role text NOT NULL,
    note text DEFAULT ''::text NOT NULL
);


--
-- Name: TABLE event_participant; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.event_participant IS 'Quien tomo parte en un evento y con que papel: victor, derrotado, firmante, mediador, garante, beligerante, cedente, cesionario, sujeto.';


--
-- Name: ohm_relacion_informe; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.ohm_relacion_informe (
    relation_id bigint NOT NULL,
    estado text NOT NULL,
    motivo text DEFAULT ''::text NOT NULL,
    nombre text,
    tramos integer,
    abiertos integer,
    hueco_max_grados double precision,
    puentes integer,
    roles_corregidos integer,
    avisos_fecha text[] DEFAULT '{}'::text[] NOT NULL,
    grupo_ref text,
    polity_id uuid,
    union_heuristica boolean DEFAULT false NOT NULL,
    timestamp_osm_base timestamp with time zone,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ohm_relacion_informe_estado_check CHECK ((estado = ANY (ARRAY['cargada'::text, 'rechazada'::text, 'inverosimil'::text])))
);


--
-- Name: TABLE ohm_relacion_informe; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.ohm_relacion_informe IS 'Una fila por relacion admin_level=2 de OpenHistoricalMap en la ultima sincronizacion (hist-ohm-sync, 134): si su linde entro en hist.territory_shape y, si no, por que (contorno abierto y hueco mayor, sin ways outer, version inverosimil). grupo_ref es la identidad de la entidad (wikidata:Q… u ohm_relation:N) y union_heuristica dice si la version sin QID se unio a otra por nombre + fechas + solape.';


--
-- Name: person; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.person (
    entity_id uuid NOT NULL,
    birth_earliest date,
    birth_latest date,
    death_earliest date,
    death_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    assertion_id uuid NOT NULL
);


--
-- Name: TABLE person; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.person IS 'Persona. Separada de polity porque tiene atributos propios y participa de otro modo (gobierna, reclama, firma), pero las relaciones apuntan a entities.id para que un pretendiente pueda reclamar un territorio a titulo personal.';


--
-- Name: polity; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.polity (
    entity_id uuid NOT NULL,
    polity_kind text DEFAULT 'state'::text NOT NULL,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    certain daterange GENERATED ALWAYS AS (hist.rango(start_latest, end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    note text DEFAULT ''::text NOT NULL,
    assertion_id uuid NOT NULL
);


--
-- Name: TABLE polity; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.polity IS 'Entidad politica: reino, imperio, republica, dinastia, tribu, confederacion, potencia ocupante... Se unifican «entidad politica» y «agente» a proposito: separarlas obligaria a un UNION en cada consulta de «quien controlaba esto», y toda entidad politica es un agente. Lo que las distingue es polity_kind.';


--
-- Name: COLUMN polity.start_earliest; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.polity.start_earliest IS 'No pudo empezar antes de. Los cuatro puntos permiten decir «existe desde algun momento entre 718 y 722» sin obligar a elegir un año.';


--
-- Name: COLUMN polity.note; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.polity.note IS 'Procedencia en texto libre, NO identidad. Para las entidades de OpenHistoricalMap, la referencia `<esquema>:<codigo>` con la que se cargaron (wikidata:Q123 u ohm_relation:4567, migracion 133). La identidad se busca en hist.entity_code.';


--
-- Name: reparto_area; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.reparto_area (
    shape_id uuid NOT NULL,
    pais_entidad_id bigint NOT NULL,
    area_km2 double precision NOT NULL,
    CONSTRAINT reparto_area_area_km2_check CHECK ((area_km2 >= (0)::double precision))
);


--
-- Name: TABLE reparto_area; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.reparto_area IS 'km2 de cada linde historica (recortada a tierra firme, hist.shape_tierra) dentro de cada pais actual (CGAZ). Cache POR LINDE: la geometria no depende del año. Una linde sin fila aqui no se ha medido; la mide hist-reparto. Al reemplazar las lindes (hist-ohm-sync) las filas caen en cascada.';


--
-- Name: reparto_pais; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.reparto_pais (
    pais_entidad_id bigint NOT NULL,
    country_id smallint NOT NULL,
    area_km2 double precision NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT reparto_pais_area_km2_check CHECK ((area_km2 > (0)::double precision))
);


--
-- Name: TABLE reparto_pais; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.reparto_pais IS 'Area de tierra firme (CGAZ, geom_simple, geografica) de cada pais actual, por su geo.entidad (origen world.country). Denominador de peso_origen. La llena hist-reparto.';


--
-- Name: reparto_peso; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.reparto_peso (
    anio integer NOT NULL,
    origen_entidad_id bigint NOT NULL,
    destino_entidad_id bigint NOT NULL,
    metodo text NOT NULL,
    area_km2 double precision,
    peso_origen numeric NOT NULL,
    peso_destino numeric,
    assertion_id uuid,
    detalles jsonb DEFAULT '{}'::jsonb NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT reparto_peso_area_km2_check CHECK (((area_km2 IS NULL) OR (area_km2 >= (0)::double precision))),
    CONSTRAINT reparto_peso_check CHECK (((metodo <> 'manual'::text) OR (assertion_id IS NOT NULL))),
    CONSTRAINT reparto_peso_metodo_check CHECK ((metodo = ANY (ARRAY['area'::text, 'proxy'::text, 'manual'::text]))),
    CONSTRAINT reparto_peso_peso_destino_check CHECK (((peso_destino IS NULL) OR ((peso_destino >= (0)::numeric) AND (peso_destino <= (1)::numeric)))),
    CONSTRAINT reparto_peso_peso_origen_check CHECK (((peso_origen >= (0)::numeric) AND (peso_origen <= (1)::numeric)))
);


--
-- Name: TABLE reparto_peso; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.reparto_peso IS 'Peso con que el dato de un pais actual (origen, geo.entidad de world.country) se reparte a una polity (destino, geo.entidad) en un año, por metodo. `area`: area exclusiva de la linde de la polity dentro del pais / area del pais (1 de julio del año, lindes de hist.lindes_en, solapes resueltos a favor de la linde mas pequeña). `proxy`: en proporcion a otra serie (fase 2). `manual`: declarado, con afirmacion editorial. La suma de peso_origen por (año, origen) es <= 1: el resto es territorio sin agente conocido y NO se reparte. La lee hist.v_reparto_peso.';


--
-- Name: reparto_solape; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.reparto_solape (
    shape_a uuid NOT NULL,
    shape_b uuid NOT NULL,
    pais_entidad_id bigint NOT NULL,
    area_km2 double precision NOT NULL,
    CONSTRAINT reparto_solape_area_km2_check CHECK ((area_km2 >= (0)::double precision)),
    CONSTRAINT reparto_solape_check CHECK ((shape_a < shape_b))
);


--
-- Name: TABLE reparto_solape; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.reparto_solape IS 'km2 comunes a dos lindes historicas que pueden coexistir (vigencias que se cruzan) dentro de un pais actual. OHM dibuja el imperio Y sus constituyentes (Tawantinsuyu y sus suyos, España y Napoles); al repartir, la linde MAS PEQUEÑA se queda con el solape (la mas concreta sabe mas), y la grande lo pierde. Solo pares con shape_a < shape_b. Una fila de 0 km2 es la marca de «par medido, sin solape apreciable»: sin ella el par se volveria a medir en cada ejecucion.';


--
-- Name: succession; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.succession (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    predecessor_id uuid NOT NULL,
    successor_id uuid NOT NULL,
    succession_kind text NOT NULL,
    continuity text DEFAULT 'unknown'::text NOT NULL,
    share numeric,
    event_id uuid,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    certain daterange GENERATED ALWAYS AS (hist.rango(start_latest, end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    note text DEFAULT ''::text NOT NULL,
    assertion_id uuid NOT NULL
);


--
-- Name: TABLE succession; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.succession IS 'Discontinuidad de identidad entre dos entidades. Un split o un merger son varias filas que comparten event_id, no una estructura especial.';


--
-- Name: COLUMN succession.share; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.succession.share IS 'Reparto informativo en una particion (p. ej. 0.4), cuando la fuente lo cuantifica. NULL = no cuantificado.';


--
-- Name: tenure; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.tenure (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    person_id uuid NOT NULL,
    polity_id uuid NOT NULL,
    role text NOT NULL,
    title text,
    ordinal text,
    dynasty_id uuid,
    de_facto boolean,
    de_jure boolean,
    on_behalf_of uuid,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    certain daterange GENERATED ALWAYS AS (hist.rango(start_latest, end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    start_event_id uuid,
    end_event_id uuid,
    note text DEFAULT ''::text NOT NULL,
    assertion_id uuid NOT NULL
);


--
-- Name: TABLE tenure; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON TABLE hist.tenure IS 'Quien goberno que entidad politica, con que papel. Corregencias y regencias son filas con intervalos solapados: no hay EXCLUDE que lo impida, a proposito.';


--
-- Name: COLUMN tenure.de_facto; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.tenure.de_facto IS 'NULL = la fuente no se pronuncia. Wikidata (P35/P6) nunca lo dice: afirmar true o false seria hablar por ella.';


--
-- Name: COLUMN tenure.de_jure; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.tenure.de_jure IS 'NULL = la fuente no se pronuncia. Mismo motivo que de_facto.';


--
-- Name: territory; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.territory (
    entity_id uuid NOT NULL,
    territory_kind text DEFAULT 'region'::text NOT NULL,
    is_ad_hoc boolean DEFAULT false NOT NULL,
    modern_country_id smallint,
    note text DEFAULT ''::text NOT NULL
);


--
-- Name: COLUMN territory.is_ad_hoc; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.territory.is_ad_hoc IS 'Territorio sin nombre propio (la zona de ocupacion de un ejercito). Existe para que TODA relacion apunte siempre a un territorio y las consultas tengan una sola forma.';


--
-- Name: COLUMN territory.modern_country_id; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.territory.modern_country_id IS 'Ancla orientativa al pais actual, para navegar. NO es identidad ni continuidad: afirmar que un Estado moderno continua a una entidad historica es una fila de hist.succession con su fuente.';


--
-- Name: COLUMN territory.note; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.territory.note IS 'Procedencia en texto libre, NO identidad. Para los territorios de OpenHistoricalMap, la misma referencia `<esquema>:<codigo>` que la nota de su polity (migracion 133).';


--
-- Name: tie; Type: TABLE; Schema: hist; Owner: -
--

CREATE TABLE hist.tie (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    subject_id uuid NOT NULL,
    territory_id uuid NOT NULL,
    tie_type text NOT NULL,
    via_polity_id uuid,
    exclusive boolean DEFAULT false NOT NULL,
    start_earliest date,
    start_latest date,
    end_earliest date,
    end_latest date,
    "precision" text DEFAULT 'year'::text NOT NULL,
    certain daterange GENERATED ALWAYS AS (hist.rango(start_latest, end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    note text DEFAULT ''::text NOT NULL,
    assertion_id uuid NOT NULL,
    start_event_id uuid,
    end_event_id uuid
);


--
-- Name: COLUMN tie.via_polity_id; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.tie.via_polity_id IS 'El intermediario en un vasallaje o protectorado: quien administra en nombre de quien.';


--
-- Name: COLUMN tie.exclusive; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON COLUMN hist.tie.exclusive IS 'Lo AFIRMA la fuente, no lo impone el esquema. Sirve para detectar contradicciones por consulta, no para prohibir la coexistencia.';


--
-- Name: v_entity_code; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_entity_code AS
 SELECT c.id,
    c.entity_id,
    c.scheme,
    c.code,
    c.is_primary,
    c.start_earliest,
    c.start_latest,
    c.end_earliest,
    c.end_latest,
    c."precision",
    c.possible,
    c.note,
    c.assertion_id,
    a.evidence_kind,
    a.confidence,
    s.title AS fuente
   FROM ((((hist.entity_code c
     JOIN hist.assertion a ON ((a.id = c.assertion_id)))
     JOIN hist.interpretation_assertion ia ON ((ia.assertion_id = a.id)))
     JOIN hist.interpretation i ON (((i.id = ia.interpretation_id) AND i.is_default)))
     LEFT JOIN hist.source s ON ((s.entity_id = a.source_id)));


--
-- Name: v_event; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_event AS
 SELECT e.entity_id,
    e.event_kind,
    e.start_earliest,
    e.start_latest,
    e.end_earliest,
    e.end_latest,
    e."precision",
    e.certain,
    e.possible,
    e.place_id,
    e.note,
    e.assertion_id,
    a.evidence_kind,
    a.confidence,
    s.title AS fuente,
    s.license AS licencia
   FROM ((((hist.event e
     JOIN hist.assertion a ON ((a.id = e.assertion_id)))
     JOIN hist.interpretation_assertion ia ON ((ia.assertion_id = a.id)))
     JOIN hist.interpretation i ON (((i.id = ia.interpretation_id) AND i.is_default)))
     LEFT JOIN hist.source s ON ((s.entity_id = a.source_id)));


--
-- Name: v_name; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_name AS
 SELECT n.id,
    n.entity_id,
    n.name,
    n.lang,
    n.script,
    n.name_kind,
    n.is_primary,
    n.start_earliest,
    n.start_latest,
    n.end_earliest,
    n.end_latest,
    n."precision",
    n.possible,
    n.assertion_id,
    a.evidence_kind,
    a.confidence,
    s.title AS fuente
   FROM ((((hist.entity_name n
     JOIN hist.assertion a ON ((a.id = n.assertion_id)))
     JOIN hist.interpretation_assertion ia ON ((ia.assertion_id = a.id)))
     JOIN hist.interpretation i ON (((i.id = ia.interpretation_id) AND i.is_default)))
     LEFT JOIN hist.source s ON ((s.entity_id = a.source_id)));


--
-- Name: v_reparto_peso; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_reparto_peso AS
 WITH precedencia AS (
         SELECT reparto_peso.anio,
            reparto_peso.origen_entidad_id,
            min(
                CASE reparto_peso.metodo
                    WHEN 'manual'::text THEN 1
                    WHEN 'proxy'::text THEN 2
                    ELSE 3
                END) AS rango
           FROM hist.reparto_peso
          GROUP BY reparto_peso.anio, reparto_peso.origen_entidad_id
        )
 SELECT p.anio,
    p.origen_entidad_id,
    p.destino_entidad_id,
    p.metodo,
    p.area_km2,
    p.peso_origen,
    p.peso_destino,
    p.assertion_id,
    p.detalles
   FROM (hist.reparto_peso p
     JOIN precedencia r ON (((r.anio = p.anio) AND (r.origen_entidad_id = p.origen_entidad_id))))
  WHERE (
        CASE p.metodo
            WHEN 'manual'::text THEN 1
            WHEN 'proxy'::text THEN 2
            ELSE 3
        END = r.rango);


--
-- Name: VIEW v_reparto_peso; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON VIEW hist.v_reparto_peso IS 'Los pesos EFECTIVOS: por cada (año, origen) solo el metodo de mas precedencia que tenga filas (manual > proxy > area). Un conjunto manual sustituye entero al calculado, no se mezcla con el (si no, la suma pasaria de 1). Es lo que hist-reparto multiplica.';


--
-- Name: v_shape; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_shape AS
 SELECT sh.id,
    sh.territory_id,
    sh.geom_core,
    sh.geom_simple,
    sh.certainty,
    sh.boundary_kind,
    sh.start_earliest,
    sh.start_latest,
    sh.end_earliest,
    sh.end_latest,
    sh."precision",
    sh.certain,
    sh.possible,
    sh.src_ref,
    sh.assertion_id,
    a.evidence_kind,
    a.confidence,
    s.title AS fuente,
    s.license AS licencia
   FROM ((((hist.territory_shape sh
     JOIN hist.assertion a ON ((a.id = sh.assertion_id)))
     JOIN hist.interpretation_assertion ia ON ((ia.assertion_id = a.id)))
     JOIN hist.interpretation i ON (((i.id = ia.interpretation_id) AND i.is_default)))
     LEFT JOIN hist.source s ON ((s.entity_id = a.source_id)));


--
-- Name: v_succession; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_succession AS
 SELECT su.id,
    su.predecessor_id,
    su.successor_id,
    su.succession_kind,
    su.continuity,
    su.share,
    su.event_id,
    su.start_earliest,
    su.start_latest,
    su.end_earliest,
    su.end_latest,
    su."precision",
    su.certain,
    su.possible,
    su.note,
    su.assertion_id,
    a.evidence_kind,
    a.confidence,
    s.title AS fuente,
    s.license AS licencia
   FROM ((((hist.succession su
     JOIN hist.assertion a ON ((a.id = su.assertion_id)))
     JOIN hist.interpretation_assertion ia ON ((ia.assertion_id = a.id)))
     JOIN hist.interpretation i ON (((i.id = ia.interpretation_id) AND i.is_default)))
     LEFT JOIN hist.source s ON ((s.entity_id = a.source_id)));


--
-- Name: v_tenure; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_tenure AS
 SELECT t.id,
    t.person_id,
    t.polity_id,
    t.role,
    t.title,
    t.ordinal,
    t.dynasty_id,
    t.de_facto,
    t.de_jure,
    t.on_behalf_of,
    t.start_earliest,
    t.start_latest,
    t.end_earliest,
    t.end_latest,
    t."precision",
    t.certain,
    t.possible,
    t.start_event_id,
    t.end_event_id,
    t.note,
    t.assertion_id,
    a.evidence_kind,
    a.confidence,
    s.title AS fuente,
    s.license AS licencia
   FROM ((((hist.tenure t
     JOIN hist.assertion a ON ((a.id = t.assertion_id)))
     JOIN hist.interpretation_assertion ia ON ((ia.assertion_id = a.id)))
     JOIN hist.interpretation i ON (((i.id = ia.interpretation_id) AND i.is_default)))
     LEFT JOIN hist.source s ON ((s.entity_id = a.source_id)));


--
-- Name: v_tie; Type: VIEW; Schema: hist; Owner: -
--

CREATE VIEW hist.v_tie AS
 SELECT t.id,
    t.subject_id,
    t.territory_id,
    t.tie_type,
    t.via_polity_id,
    t.exclusive,
    t.start_earliest,
    t.start_latest,
    t.end_earliest,
    t.end_latest,
    t."precision",
    t.certain,
    t.possible,
    t.note,
    t.assertion_id,
    a.evidence_kind,
    a.confidence,
    s.title AS fuente,
    s.license AS licencia
   FROM ((((hist.tie t
     JOIN hist.assertion a ON ((a.id = t.assertion_id)))
     JOIN hist.interpretation_assertion ia ON ((ia.assertion_id = a.id)))
     JOIN hist.interpretation i ON (((i.id = ia.interpretation_id) AND i.is_default)))
     LEFT JOIN hist.source s ON ((s.entity_id = a.source_id)));


--
-- Name: fuente_serie; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.fuente_serie (
    id bigint NOT NULL,
    source_id text NOT NULL,
    serie_externa text NOT NULL,
    indicador text NOT NULL,
    nombre text NOT NULL,
    unidad text DEFAULT ''::text NOT NULL,
    periodicidad text DEFAULT ''::text NOT NULL,
    nivel text DEFAULT 'desconocido'::text NOT NULL,
    url text,
    licencia text NOT NULL,
    atribucion text,
    atribucion_requerida boolean DEFAULT true NOT NULL,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    calculo text DEFAULT 'observado'::text NOT NULL,
    derivacion jsonb DEFAULT '{}'::jsonb NOT NULL,
    redistribuible boolean,
    derivable boolean,
    comercial boolean,
    copyleft boolean,
    dimensiones jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT fuente_serie_calculo_check CHECK ((calculo = ANY (ARRAY['observado'::text, 'derivado'::text, 'estimado'::text, 'repartido'::text]))),
    CONSTRAINT fuente_serie_copyleft_check CHECK ((NOT ((copyleft IS TRUE) AND (derivable IS FALSE)))),
    CONSTRAINT fuente_serie_derivacion_check CHECK ((((calculo = ANY (ARRAY['observado'::text, 'estimado'::text])) AND (derivacion = '{}'::jsonb)) OR ((calculo = 'derivado'::text) AND (derivacion ? 'operacion'::text) AND (derivacion ? 'operandos'::text) AND (derivacion ? 'formula'::text) AND (jsonb_typeof((derivacion -> 'operandos'::text)) = 'array'::text) AND (jsonb_array_length((derivacion -> 'operandos'::text)) >= 2)) OR ((calculo = 'repartido'::text) AND ((derivacion ->> 'operacion'::text) = 'reparto'::text) AND (jsonb_typeof((derivacion -> 'origen'::text)) = 'object'::text) AND (jsonb_typeof((derivacion -> 'metodos'::text)) = 'array'::text) AND (derivacion ? 'formula'::text)))),
    CONSTRAINT fuente_serie_licencia_check CHECK (((btrim(licencia) <> ''::text) AND (licencia !~* 'pendiente|unknown|desconocid'::text))),
    CONSTRAINT fuente_serie_nivel_check CHECK ((nivel = ANY (ARRAY['nacional'::text, 'ccaa'::text, 'provincia'::text, 'municipio'::text, 'pais'::text, 'mundo'::text, 'desconocido'::text, 'adm1'::text, 'adm2'::text, 'adm3'::text, 'adm4'::text, 'adm5'::text]))),
    CONSTRAINT fuente_serie_serie_externa_check CHECK ((btrim(serie_externa) <> ''::text))
);


--
-- Name: TABLE fuente_serie; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON TABLE indicadores.fuente_serie IS 'Serie = fuente de cada dato. FK a raw.raw_sources + copia trazable de la licencia.';


--
-- Name: COLUMN fuente_serie.calculo; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.fuente_serie.calculo IS 'Como se obtuvo la serie: `observado` = la fuente la publica tal cual; `derivado` = la calculamos a partir de otras series de la MISMA captura (048); `estimado` = estimacion propia con incertidumbre (valor_sd/valor_ic_*); `repartido` = valores por pais actual prorrateados a las polities de cada año (143, hist-reparto). Determina lo que la ficha de procedencia puede decir.';


--
-- Name: COLUMN fuente_serie.derivacion; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.fuente_serie.derivacion IS 'Solo en las series derivadas: como se calculo. `operacion` (producto|cociente|suma), `operandos` (codigos de indicador, en orden), `formula` (texto legible para la ficha) y `factor` (constante de conversion de unidad ya aplicada al valor guardado). Vacio en las observadas.';


--
-- Name: COLUMN fuente_serie.redistribuible; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.fuente_serie.redistribuible IS 'EXCEPCION por serie; NULL = hereda de raw_sources. Efectivo = COALESCE(fs, rs).';


--
-- Name: COLUMN fuente_serie.derivable; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.fuente_serie.derivable IS 'EXCEPCION por serie; NULL = hereda de raw_sources. Efectivo = COALESCE(fs, rs).';


--
-- Name: COLUMN fuente_serie.comercial; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.fuente_serie.comercial IS 'EXCEPCION por serie; NULL = hereda de raw_sources. Efectivo = COALESCE(fs, rs).';


--
-- Name: COLUMN fuente_serie.copyleft; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.fuente_serie.copyleft IS 'EXCEPCION por serie; NULL = hereda de raw_sources. Efectivo = COALESCE(fs, rs).';


--
-- Name: COLUMN fuente_serie.dimensiones; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.fuente_serie.dimensiones IS 'Expresion CONTROLADA de la serie (normalizacion, conversion, precios, anyo_base, moneda). La escribe el catalogo, no la fuente. No confundir con `metadata`, que son las etiquetas crudas del proveedor y define la VARIANTE en la capa web.';


--
-- Name: observacion; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.observacion (
    id bigint NOT NULL,
    serie_id bigint NOT NULL,
    nivel text NOT NULL,
    codigo_ine text NOT NULL,
    periodo text NOT NULL,
    anyo smallint NOT NULL,
    periodo_codigo text DEFAULT ''::text NOT NULL,
    fecha date,
    valor double precision,
    tipo_dato text,
    snapshot_id uuid NOT NULL,
    run_id uuid,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    valor_sd double precision,
    valor_ic_bajo double precision,
    valor_ic_alto double precision,
    entidad_id bigint,
    CONSTRAINT observacion_codigo_ine_check CHECK (((codigo_ine IS NULL) OR (btrim(codigo_ine) <> ''::text))),
    CONSTRAINT observacion_ic_check CHECK (((valor_ic_bajo IS NULL) OR (valor_ic_alto IS NULL) OR (valor_ic_bajo <= valor_ic_alto))),
    CONSTRAINT observacion_nivel_check CHECK ((nivel = ANY (ARRAY['nacional'::text, 'ccaa'::text, 'provincia'::text, 'municipio'::text, 'pais'::text, 'mundo'::text, 'adm1'::text, 'adm2'::text, 'adm3'::text, 'adm4'::text, 'adm5'::text])))
);


--
-- Name: TABLE observacion; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON TABLE indicadores.observacion IS 'Cada dato individual; serie_id (fuente) NOT NULL y snapshot_id (raw) para trazabilidad.';


--
-- Name: COLUMN observacion.codigo_ine; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.observacion.codigo_ine IS 'Código del territorio: ISO 3166-1 alpha-2 para nacional (ES); INE 2/2/5 díg para ccaa/provincia/municipio; ISO 3166-1 alpha-3 para nivel pais (join a world.country.iso_a3); WLD para nivel mundo.';


--
-- Name: COLUMN observacion.valor_sd; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.observacion.valor_sd IS 'Desviacion tipica del valor, cuando la fuente publica una estimacion con incertidumbre (GMSD) en vez de una observacion directa. NULL si no aplica.';


--
-- Name: COLUMN observacion.valor_ic_bajo; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.observacion.valor_ic_bajo IS 'Limite inferior del intervalo de credibilidad/confianza. El nivel (95%, etc.) es propiedad de la SERIE: vive en fuente_serie.metadata (`ic`).';


--
-- Name: COLUMN observacion.valor_ic_alto; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.observacion.valor_ic_alto IS 'Limite superior del intervalo de credibilidad/confianza. Ver valor_ic_bajo.';


--
-- Name: catalogo_cobertura; Type: MATERIALIZED VIEW; Schema: indicadores; Owner: -
--

CREATE MATERIALIZED VIEW indicadores.catalogo_cobertura AS
 WITH obs AS (
         SELECT DISTINCT fs.indicador,
            fs.metadata,
            fs.dimensiones,
            o.nivel,
            fs.source_id,
            o.periodo,
            o.anyo
           FROM (indicadores.fuente_serie fs
             JOIN indicadores.observacion o ON ((o.serie_id = fs.id)))
          WHERE (o.valor IS NOT NULL)
        )
 SELECT indicador,
    metadata,
    dimensiones,
    nivel,
    source_id,
    array_agg(DISTINCT anyo ORDER BY anyo) AS anyos,
    array_agg(periodo ORDER BY anyo, periodo) AS periodos,
    min(anyo) AS anyo_desde,
    max(anyo) AS anyo_hasta
   FROM obs
  GROUP BY indicador, metadata, dimensiones, nivel, source_id
  WITH NO DATA;


--
-- Name: MATERIALIZED VIEW catalogo_cobertura; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON MATERIALIZED VIEW indicadores.catalogo_cobertura IS 'Anyos (y etiquetas de periodo) con dato de cada edicion (source_id) para cada (indicador, metadata, dimensiones, nivel). Es lo que permite elegir la fuente en funcion del anyo pedido y pintar la cobertura en la linea temporal.';


--
-- Name: catalogo_entidad_serie; Type: MATERIALIZED VIEW; Schema: indicadores; Owner: -
--

CREATE MATERIALIZED VIEW indicadores.catalogo_entidad_serie AS
 SELECT entidad_id,
    serie_id,
    (count(*))::integer AS n_obs,
    min(anyo) AS anyo_desde,
    max(anyo) AS anyo_hasta
   FROM indicadores.observacion o
  WHERE ((valor IS NOT NULL) AND (entidad_id IS NOT NULL))
  GROUP BY entidad_id, serie_id
  WITH NO DATA;


--
-- Name: catalogo_serie_nivel; Type: MATERIALIZED VIEW; Schema: indicadores; Owner: -
--

CREATE MATERIALIZED VIEW indicadores.catalogo_serie_nivel AS
 SELECT DISTINCT serie_id,
    nivel
   FROM indicadores.observacion o
  WHERE (valor IS NOT NULL)
  WITH NO DATA;


--
-- Name: MATERIALIZED VIEW catalogo_serie_nivel; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON MATERIALIZED VIEW indicadores.catalogo_serie_nivel IS 'Que niveles tiene con dato cada serie de `fuente_serie`. Sostiene la cobertura por fuente del catalogo. Se refresca con `indicadores.refrescar_catalogo()`.';


--
-- Name: catalogo_variante; Type: MATERIALIZED VIEW; Schema: indicadores; Owner: -
--

CREATE MATERIALIZED VIEW indicadores.catalogo_variante AS
 WITH obs AS (
         SELECT DISTINCT fs.indicador,
            fs.metadata,
            fs.dimensiones,
            o.nivel,
            o.periodo,
            o.anyo
           FROM (indicadores.fuente_serie fs
             JOIN indicadores.observacion o ON ((o.serie_id = fs.id)))
          WHERE (o.valor IS NOT NULL)
        )
 SELECT indicador,
    metadata,
    dimensiones,
    nivel,
    array_agg(periodo ORDER BY anyo, periodo) AS periodos
   FROM obs
  GROUP BY indicador, metadata, dimensiones, nivel
  WITH NO DATA;


--
-- Name: dataset; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.dataset (
    codigo text NOT NULL,
    nombre text NOT NULL,
    proveedor text NOT NULL,
    descripcion text DEFAULT ''::text NOT NULL,
    prioridad smallint DEFAULT 3 NOT NULL,
    CONSTRAINT dataset_codigo_check CHECK ((btrim(codigo) <> ''::text)),
    CONSTRAINT dataset_prioridad_check CHECK (((prioridad >= 1) AND (prioridad <= 5)))
);


--
-- Name: TABLE dataset; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON TABLE indicadores.dataset IS 'Conjunto de datos estable a traves de sus ediciones (vintages). Es lo que la interfaz muestra como "fuente" de un dato.';


--
-- Name: dataset_version; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.dataset_version (
    id bigint NOT NULL,
    dataset text NOT NULL,
    source_id text NOT NULL,
    vintage text NOT NULL,
    vigente_desde date,
    reemplaza_a bigint,
    estado text DEFAULT 'vigente'::text NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT dataset_version_check CHECK (((reemplaza_a IS NULL) OR (reemplaza_a <> id))),
    CONSTRAINT dataset_version_estado_check CHECK ((estado = ANY (ARRAY['vigente'::text, 'historico'::text, 'retirado'::text])))
);


--
-- Name: TABLE dataset_version; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON TABLE indicadores.dataset_version IS 'Edicion concreta de un dataset (vintage). Como maximo una vigente por dataset (ux_dataset_version_vigente). Las historicas se conservan: sus observaciones siguen siendo consultables fijando la edicion.';


--
-- Name: COLUMN dataset_version.estado; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.dataset_version.estado IS 'vigente = la que sirve el dato por defecto. historico = superada por otra edicion pero consultable. retirado = no debe servirse. NO es lo mismo que raw.raw_sources.ingestion_status, que es estado OPERATIVO de la ingesta: una edicion cerrada puede estar en paused y seguir siendo la vigente para servir.';


--
-- Name: dataset_version_id_seq; Type: SEQUENCE; Schema: indicadores; Owner: -
--

CREATE SEQUENCE indicadores.dataset_version_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: dataset_version_id_seq; Type: SEQUENCE OWNED BY; Schema: indicadores; Owner: -
--

ALTER SEQUENCE indicadores.dataset_version_id_seq OWNED BY indicadores.dataset_version.id;


--
-- Name: dimension; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.dimension (
    clave text NOT NULL,
    nombre text NOT NULL,
    descripcion text DEFAULT ''::text NOT NULL,
    ausencia text DEFAULT 'no aplica'::text NOT NULL,
    orden smallint DEFAULT 100 NOT NULL,
    CONSTRAINT dimension_clave_check CHECK ((clave ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT dimension_nombre_check CHECK ((btrim(nombre) <> ''::text))
);


--
-- Name: dimension_compat; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.dimension_compat (
    dim_a text NOT NULL,
    val_a text NOT NULL,
    dim_b text NOT NULL,
    val_b text NOT NULL
);


--
-- Name: dimension_valor; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.dimension_valor (
    dimension text NOT NULL,
    valor text NOT NULL,
    nombre text NOT NULL,
    abrev text DEFAULT ''::text NOT NULL,
    descripcion text DEFAULT ''::text NOT NULL,
    orden smallint DEFAULT 100 NOT NULL,
    CONSTRAINT dimension_valor_nombre_check CHECK ((btrim(nombre) <> ''::text)),
    CONSTRAINT dimension_valor_valor_check CHECK ((btrim(valor) <> ''::text))
);


--
-- Name: fuente_serie_id_seq; Type: SEQUENCE; Schema: indicadores; Owner: -
--

CREATE SEQUENCE indicadores.fuente_serie_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: fuente_serie_id_seq; Type: SEQUENCE OWNED BY; Schema: indicadores; Owner: -
--

ALTER SEQUENCE indicadores.fuente_serie_id_seq OWNED BY indicadores.fuente_serie.id;


--
-- Name: indicador; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.indicador (
    codigo text NOT NULL,
    nombre text NOT NULL,
    unidad_defecto text DEFAULT ''::text NOT NULL,
    descripcion text DEFAULT ''::text NOT NULL,
    expresion_defecto jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT indicador_codigo_check CHECK ((btrim(codigo) <> ''::text)),
    CONSTRAINT indicador_nombre_check CHECK ((btrim(nombre) <> ''::text))
);


--
-- Name: COLUMN indicador.expresion_defecto; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.indicador.expresion_defecto IS 'Valor que toma cada dimension que una peticion NO nombra (097). {} = sin defecto. La app lo aplica en condDimensiones; vocabulario validado contra dimension_valor.';


--
-- Name: indicador_alias; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.indicador_alias (
    codigo_viejo text NOT NULL,
    codigo text NOT NULL,
    dimensiones jsonb NOT NULL,
    desde date DEFAULT CURRENT_DATE NOT NULL,
    nota text DEFAULT ''::text NOT NULL
);


--
-- Name: nivel_esquema; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.nivel_esquema (
    nivel text NOT NULL,
    esquema text,
    entidad_fija_id bigint,
    prioridad smallint DEFAULT 100 NOT NULL,
    nota text,
    esquema_alterno text,
    CONSTRAINT nivel_esquema_resuelve CHECK (((esquema IS NOT NULL) OR (entidad_fija_id IS NOT NULL)))
);


--
-- Name: TABLE nivel_esquema; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON TABLE indicadores.nivel_esquema IS 'Traduce el nivel textual de una observacion al esquema de codigo con el que se resuelve su entidad, o a una entidad fija cuando el nivel no lleva codigo (nacional = la raiz de geo.*).';


--
-- Name: COLUMN nivel_esquema.esquema_alterno; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON COLUMN indicadores.nivel_esquema.esquema_alterno IS 'Segundo esquema de geo.entidad_codigo con el que resolver un codigo del nivel cuando el primario no lo conoce (136: adm1 -> iso_3166_2, la clave de los datos por division).';


--
-- Name: observacion_id_seq; Type: SEQUENCE; Schema: indicadores; Owner: -
--

CREATE SEQUENCE indicadores.observacion_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: observacion_id_seq; Type: SEQUENCE OWNED BY; Schema: indicadores; Owner: -
--

ALTER SEQUENCE indicadores.observacion_id_seq OWNED BY indicadores.observacion.id;


--
-- Name: observacion_reparto; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.observacion_reparto (
    observacion_id bigint NOT NULL,
    metodo text NOT NULL,
    cobertura numeric NOT NULL,
    n_origenes integer NOT NULL,
    origenes jsonb DEFAULT '[]'::jsonb NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT observacion_reparto_cobertura_check CHECK (((cobertura >= (0)::numeric) AND (cobertura <= (1)::numeric))),
    CONSTRAINT observacion_reparto_metodo_check CHECK ((metodo = ANY (ARRAY['area'::text, 'proxy'::text, 'manual'::text, 'mixto'::text]))),
    CONSTRAINT observacion_reparto_n_origenes_check CHECK ((n_origenes >= 1)),
    CONSTRAINT observacion_reparto_origenes_check CHECK ((jsonb_typeof(origenes) = 'array'::text))
);


--
-- Name: TABLE observacion_reparto; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON TABLE indicadores.observacion_reparto IS 'Por cada observacion de una serie repartida (fuente_serie.calculo = repartido): con que metodo se repartio, que fraccion del territorio de la polity cubren los paises actuales con dato ese año y de que origenes sale (codigo, peso, valor). La web lo pega como procedencia «repartido» para que el valor nunca parezca observado. La escribe hist-reparto.';


--
-- Name: preferencia_dato; Type: TABLE; Schema: indicadores; Owner: -
--

CREATE TABLE indicadores.preferencia_dato (
    indicador text NOT NULL,
    nivel text NOT NULL,
    prioridad smallint DEFAULT 1 NOT NULL,
    dataset text NOT NULL,
    variante jsonb DEFAULT '{}'::jsonb NOT NULL,
    fijar_version bigint,
    nota text DEFAULT ''::text NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    dimensiones jsonb DEFAULT '{}'::jsonb NOT NULL
);


--
-- Name: TABLE preferencia_dato; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON TABLE indicadores.preferencia_dato IS 'Politica por defecto del servidor: que dataset (y opcionalmente que edicion) sirve un indicador en un nivel. Se consulta indicador+nivel y, si no hay fila, indicador+"*"; si tampoco, gana dataset.prioridad.';


--
-- Name: raw_snapshots; Type: TABLE; Schema: raw; Owner: -
--

CREATE TABLE raw.raw_snapshots (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    document_id uuid NOT NULL,
    snapshot_hash character(64) NOT NULL,
    content_size_bytes bigint NOT NULL,
    storage_uri text NOT NULL,
    fetched_at timestamp with time zone DEFAULT now() NOT NULL,
    fetch_agent text NOT NULL,
    agent_kind text DEFAULT 'capturer'::text NOT NULL,
    model_name text,
    parser_version text,
    prompt_version text,
    http_status integer,
    headers jsonb DEFAULT '{}'::jsonb NOT NULL,
    content_sample text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT raw_snapshots_agent_kind_check CHECK ((agent_kind = ANY (ARRAY['capturer'::text, 'parser'::text, 'ai_interpreter'::text, 'publisher'::text]))),
    CONSTRAINT raw_snapshots_content_size_bytes_check CHECK ((content_size_bytes >= 0)),
    CONSTRAINT raw_snapshots_snapshot_hash_check CHECK ((snapshot_hash ~ '^[0-9a-f]{64}$'::text))
);


--
-- Name: raw_sources; Type: TABLE; Schema: raw; Owner: -
--

CREATE TABLE raw.raw_sources (
    source_id text NOT NULL,
    name text NOT NULL,
    entity_scope text NOT NULL,
    data_scope text NOT NULL,
    territorial_level text NOT NULL,
    provider text NOT NULL,
    official_url text NOT NULL,
    access_method text NOT NULL,
    license text NOT NULL,
    attribution_required boolean DEFAULT true NOT NULL,
    update_frequency text NOT NULL,
    raw_format text NOT NULL,
    priority smallint NOT NULL,
    notes text DEFAULT ''::text NOT NULL,
    ingestion_status text DEFAULT 'candidate'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    descarte_motivo text DEFAULT ''::text NOT NULL,
    redistribuible boolean,
    derivable boolean,
    comercial boolean,
    copyleft boolean,
    licencia_clasificacion text,
    licencia_evidencia_id bigint,
    CONSTRAINT raw_sources_check CHECK (((ingestion_status <> 'active'::text) OR ((btrim(license) <> ''::text) AND (license !~* 'pendiente|unknown|desconocid'::text)))),
    CONSTRAINT raw_sources_copyleft_check CHECK ((NOT ((copyleft IS TRUE) AND (derivable IS FALSE)))),
    CONSTRAINT raw_sources_descarte_check CHECK (((ingestion_status <> 'descartada'::text) OR (btrim(descarte_motivo) <> ''::text))),
    CONSTRAINT raw_sources_ingestion_status_check CHECK ((ingestion_status = ANY (ARRAY['candidate'::text, 'active'::text, 'paused'::text, 'retired'::text, 'descartada'::text]))),
    CONSTRAINT raw_sources_licencia_activa_check CHECK (((ingestion_status <> 'active'::text) OR ((redistribuible IS NOT NULL) AND (derivable IS NOT NULL) AND (comercial IS NOT NULL) AND (copyleft IS NOT NULL) AND (licencia_clasificacion IS NOT NULL)))),
    CONSTRAINT raw_sources_licencia_clasificacion_check CHECK (((licencia_clasificacion IS NULL) OR (licencia_clasificacion = ANY (ARRAY['evidencia'::text, 'inferida'::text, 'manual'::text])))),
    CONSTRAINT raw_sources_licencia_evidencia_check CHECK (((licencia_clasificacion IS DISTINCT FROM 'evidencia'::text) OR (licencia_evidencia_id IS NOT NULL))),
    CONSTRAINT raw_sources_license_check CHECK ((btrim(license) <> ''::text)),
    CONSTRAINT raw_sources_official_url_check CHECK ((official_url ~* '^https?://'::text)),
    CONSTRAINT raw_sources_priority_check CHECK (((priority >= 1) AND (priority <= 5))),
    CONSTRAINT raw_sources_source_id_check CHECK ((btrim(source_id) <> ''::text))
);


--
-- Name: TABLE raw_sources; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON TABLE raw.raw_sources IS 'Catalogo de fuentes con licencia, metodo de acceso y prioridad de Fase 1.';


--
-- Name: COLUMN raw_sources.priority; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.priority IS 'Prioridad de TRABAJO DE INGESTA (que traer antes). NO decide que fuente sirve un dato: eso es indicadores.dataset.prioridad + indicadores.preferencia_dato.';


--
-- Name: COLUMN raw_sources.ingestion_status; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.ingestion_status IS 'Estado OPERATIVO de la fuente, propiedad de la sección /ingesta de la app. candidate = catalogada pero no la ingerimos · active = en ingesta · paused = suspendida a propósito · retired = ya no se usa. catalog-load NO modifica ninguno de esos cuatro deliberadamente: el CSV describe la fuente, no decide si la queremos ahora. La excepción es descartada = evaluada y sin series que quepan en indicadores, que SÍ escribe catalog-load, porque eso describe a la fuente y no al calendario.';


--
-- Name: COLUMN raw_sources.descarte_motivo; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.descarte_motivo IS 'Por qué esta fuente quedó fuera, con la fecha de la verificación en vivo. Vacío salvo en las descartadas (lo garantiza raw_sources_descarte_check). Lo escribe catalog-load desde la columna homónima del CSV de fuentes.';


--
-- Name: COLUMN raw_sources.redistribuible; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.redistribuible IS 'Se puede republicar el dato (servirlo tal cual). NULL = no consta, y al servir NULL cierra.';


--
-- Name: COLUMN raw_sources.derivable; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.derivable IS 'Se pueden hacer obras derivadas: agregar, fusionar, formulas, rollup. NULL = no consta (cierra).';


--
-- Name: COLUMN raw_sources.comercial; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.comercial IS 'Se puede usar con fines comerciales. Solo corta cuando el sitio monetiza (DATAMAPS_MONETIZA). NULL cierra.';


--
-- Name: COLUMN raw_sources.copyleft; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.copyleft IS 'Las obras derivadas deben llevar la misma licencia (CC BY-SA, ODbL). Se MARCA, no se aisla.';


--
-- Name: COLUMN raw_sources.licencia_clasificacion; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.licencia_clasificacion IS 'De donde salen los cuatro flags: evidencia (texto citable en raw_license_evidence), inferida (escalera raw.inferir_flags_licencia sobre `license`) o manual. La app llama "por confirmar" a todo lo que no sea evidencia.';


--
-- Name: COLUMN raw_sources.licencia_evidencia_id; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON COLUMN raw.raw_sources.licencia_evidencia_id IS 'Evidencia citable que respalda la clasificacion, cuando es `evidencia`.';


--
-- Name: v_observacion; Type: VIEW; Schema: indicadores; Owner: -
--

CREATE VIEW indicadores.v_observacion AS
 SELECT o.id,
    fs.indicador,
    o.nivel,
    o.codigo_ine,
    o.periodo,
    o.anyo,
    o.fecha,
    o.valor,
    fs.unidad,
    o.tipo_dato,
    fs.id AS serie_id,
    fs.serie_externa,
    fs.nombre AS serie_nombre,
    fs.metadata AS serie_metadata,
    fs.source_id,
    fs.licencia,
    fs.atribucion,
    fs.atribucion_requerida,
    o.snapshot_id,
    fs.url AS serie_url,
    rs.name AS fuente_nombre,
    rs.provider AS proveedor,
    rs.official_url AS fuente_url,
    rs.ingestion_status AS fuente_estado,
    sn.fetched_at AS capturado_en,
    dv.dataset,
    d.nombre AS dataset_nombre,
    dv.id AS dataset_version_id,
    dv.vintage,
    dv.estado AS vintage_estado,
    dv.vigente_desde AS vintage_desde,
    fs.calculo AS serie_calculo,
    fs.derivacion AS serie_derivacion,
    o.valor_sd,
    o.valor_ic_bajo,
    o.valor_ic_alto,
    COALESCE(fs.redistribuible, rs.redistribuible) AS redistribuible_efectivo,
    COALESCE(fs.derivable, rs.derivable) AS derivable_efectivo,
    COALESCE(fs.comercial, rs.comercial) AS comercial_efectivo,
    COALESCE(fs.copyleft, rs.copyleft) AS copyleft_efectivo,
    rs.licencia_clasificacion,
    o.entidad_id,
    fs.dimensiones AS serie_dimensiones
   FROM (((((indicadores.observacion o
     JOIN indicadores.fuente_serie fs ON ((fs.id = o.serie_id)))
     LEFT JOIN raw.raw_sources rs ON ((rs.source_id = fs.source_id)))
     LEFT JOIN raw.raw_snapshots sn ON ((sn.id = o.snapshot_id)))
     LEFT JOIN indicadores.dataset_version dv ON ((dv.source_id = fs.source_id)))
     LEFT JOIN indicadores.dataset d ON ((d.codigo = dv.dataset)));


--
-- Name: VIEW v_observacion; Type: COMMENT; Schema: indicadores; Owner: -
--

COMMENT ON VIEW indicadores.v_observacion IS 'Cada dato con su serie, fuente, licencia, atribucion, captura, edicion del dataset, incertidumbre (074) y los cuatro flags de licencia efectivos (077) ya resueltos. Contrato unico con la capa web para la procedencia.';


--
-- Name: campo; Type: TABLE; Schema: meta; Owner: -
--

CREATE TABLE meta.campo (
    id bigint NOT NULL,
    objeto_id bigint NOT NULL,
    clave text NOT NULL,
    label text NOT NULL,
    tipo text NOT NULL,
    columna_fisica text,
    requerido boolean DEFAULT false NOT NULL,
    unico boolean DEFAULT false NOT NULL,
    indexado boolean DEFAULT false NOT NULL,
    solo_lectura boolean DEFAULT false NOT NULL,
    por_defecto jsonb,
    opciones jsonb DEFAULT '{}'::jsonb NOT NULL,
    ayuda text DEFAULT ''::text NOT NULL,
    orden integer DEFAULT 100 NOT NULL,
    en_listado boolean DEFAULT true NOT NULL,
    ancho_listado smallint,
    activo boolean DEFAULT true NOT NULL,
    CONSTRAINT campo_clave_check CHECK ((clave ~ '^[a-z_][a-z0-9_]*$'::text)),
    CONSTRAINT campo_columna_fisica_check CHECK ((columna_fisica ~ '^[a-z_][a-z0-9_]*$'::text)),
    CONSTRAINT campo_tipo_check CHECK ((tipo = ANY (ARRAY['texto'::text, 'texto_largo'::text, 'entero'::text, 'numero'::text, 'booleano'::text, 'fecha'::text, 'fecha_hora'::text, 'enum'::text, 'referencia'::text, 'json'::text, 'uuid'::text, 'geometria'::text])))
);


--
-- Name: COLUMN campo.tipo; Type: COMMENT; Schema: meta; Owner: -
--

COMMENT ON COLUMN meta.campo.tipo IS 'texto/texto_largo → text,varchar,char · entero → smallint,integer,bigint · numero → numeric,real,double · booleano → boolean · fecha → date · fecha_hora → timestamptz · enum → text con opciones.valores · referencia → uuid a entities.id o FK a la PK del objeto destino · json → jsonb · uuid → uuid · geometria → geometry (SOLO LECTURA en v1: editarla exige editor de mapa, SRID y validación PostGIS, y el dueño de las geometrías es el pipeline).';


--
-- Name: COLUMN campo.activo; Type: COMMENT; Schema: meta; Owner: -
--

COMMENT ON COLUMN meta.campo.activo IS 'meta-sync lo baja a false cuando la columna física desaparece. Nunca borra: perder la definición perdería también por qué existía.';


--
-- Name: campo_id_seq; Type: SEQUENCE; Schema: meta; Owner: -
--

CREATE SEQUENCE meta.campo_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: campo_id_seq; Type: SEQUENCE OWNED BY; Schema: meta; Owner: -
--

ALTER SEQUENCE meta.campo_id_seq OWNED BY meta.campo.id;


--
-- Name: faceta; Type: TABLE; Schema: meta; Owner: -
--

CREATE TABLE meta.faceta (
    id bigint NOT NULL,
    objeto_id bigint NOT NULL,
    clave text NOT NULL,
    tipo text NOT NULL,
    rol text,
    label text NOT NULL,
    descripcion text DEFAULT ''::text NOT NULL,
    orden integer DEFAULT 0 NOT NULL,
    activo boolean DEFAULT true NOT NULL,
    CONSTRAINT faceta_clave_check CHECK ((clave ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT faceta_rol_check CHECK ((rol = ANY (ARRAY['sujeto'::text, 'emisor'::text, 'definicion'::text]))),
    CONSTRAINT faceta_rol_solo_datos CHECK (((tipo = 'datos'::text) = (rol IS NOT NULL))),
    CONSTRAINT faceta_tipo_check CHECK ((tipo = ANY (ARRAY['ficha'::text, 'datos'::text, 'geometrias'::text, 'relaciones'::text, 'hijos'::text, 'cronologia'::text])))
);


--
-- Name: TABLE faceta; Type: COMMENT; Schema: meta; Owner: -
--

COMMENT ON TABLE meta.faceta IS 'Que preguntas sabe contestar cada tipo de agente. `datos` lleva rol: sujeto (Espana tiene PIB), emisor (el FMI publica series) o definicion (el PIB lo tienen 218 paises).';


--
-- Name: faceta_id_seq; Type: SEQUENCE; Schema: meta; Owner: -
--

CREATE SEQUENCE meta.faceta_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: faceta_id_seq; Type: SEQUENCE OWNED BY; Schema: meta; Owner: -
--

ALTER SEQUENCE meta.faceta_id_seq OWNED BY meta.faceta.id;


--
-- Name: objeto; Type: TABLE; Schema: meta; Owner: -
--

CREATE TABLE meta.objeto (
    id bigint NOT NULL,
    clave text NOT NULL,
    label_sing text NOT NULL,
    label_plur text NOT NULL,
    clase text NOT NULL,
    esquema_fisico text,
    tabla_fisica text,
    vista_lectura text,
    pk_fisica text[] DEFAULT '{}'::text[] NOT NULL,
    particionada_por text,
    filtro_obligatorio jsonb DEFAULT '[]'::jsonb NOT NULL,
    entity_type text,
    nivel_key text,
    campo_etiqueta text,
    campo_orden text,
    orden_desc boolean DEFAULT false NOT NULL,
    icono text,
    descripcion text DEFAULT ''::text NOT NULL,
    grupo text DEFAULT 'canonico'::text NOT NULL,
    gestionado_por text DEFAULT 'ingesta'::text NOT NULL,
    editable boolean DEFAULT false NOT NULL,
    borrable boolean DEFAULT false NOT NULL,
    soft_delete boolean DEFAULT true NOT NULL,
    filas_estimadas bigint,
    orden integer DEFAULT 100 NOT NULL,
    activo boolean DEFAULT true NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_objeto_mapeado_tiene_tabla CHECK (((clase = 'nativo'::text) OR ((esquema_fisico IS NOT NULL) AND (tabla_fisica IS NOT NULL)))),
    CONSTRAINT ck_objeto_nativo_sin_tabla CHECK (((clase = 'mapeado'::text) OR ((esquema_fisico IS NULL) AND (tabla_fisica IS NULL)))),
    CONSTRAINT objeto_clase_check CHECK ((clase = ANY (ARRAY['mapeado'::text, 'nativo'::text]))),
    CONSTRAINT objeto_clave_check CHECK ((clave ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT objeto_esquema_fisico_check CHECK ((esquema_fisico ~ '^[a-z_][a-z0-9_]*$'::text)),
    CONSTRAINT objeto_gestionado_por_check CHECK ((gestionado_por = ANY (ARRAY['ingesta'::text, 'web'::text, 'mixto'::text]))),
    CONSTRAINT objeto_grupo_check CHECK ((grupo = ANY (ARRAY['bruto'::text, 'canonico'::text, 'operacion'::text, 'nativo'::text]))),
    CONSTRAINT objeto_tabla_fisica_check CHECK ((tabla_fisica ~ '^[a-z_][a-z0-9_]*$'::text)),
    CONSTRAINT objeto_vista_lectura_check CHECK ((vista_lectura ~ '^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$'::text))
);


--
-- Name: COLUMN objeto.filtro_obligatorio; Type: COMMENT; Schema: meta; Owner: -
--

COMMENT ON COLUMN meta.objeto.filtro_obligatorio IS 'Campos que la UI exige antes de consultar. Impide barrer tablas de hechos.';


--
-- Name: COLUMN objeto.editable; Type: COMMENT; Schema: meta; Owner: -
--

COMMENT ON COLUMN meta.objeto.editable IS 'Si la app puede escribir en la tabla física. Se puede activar desde la UI, con aviso: en un objeto gestionado por la ingesta, el siguiente ingest-* puede pisar las ediciones manuales. raw.* y staging.* quedan fuera de esta palanca en el código (sqlBuilder): son evidencia y linaje.';


--
-- Name: objeto_id_seq; Type: SEQUENCE; Schema: meta; Owner: -
--

CREATE SEQUENCE meta.objeto_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: objeto_id_seq; Type: SEQUENCE OWNED BY; Schema: meta; Owner: -
--

ALTER SEQUENCE meta.objeto_id_seq OWNED BY meta.objeto.id;


--
-- Name: registro; Type: TABLE; Schema: meta; Owner: -
--

CREATE TABLE meta.registro (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    objeto_id bigint NOT NULL,
    entity_id uuid NOT NULL,
    clave_natural text,
    valores jsonb DEFAULT '{}'::jsonb NOT NULL,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT ck_registro_borrado CHECK (((deleted_at IS NULL) OR (deleted_at > creado_en)))
);


--
-- Name: tipo_relacion; Type: TABLE; Schema: meta; Owner: -
--

CREATE TABLE meta.tipo_relacion (
    id bigint NOT NULL,
    clave text NOT NULL,
    label text NOT NULL,
    label_inversa text NOT NULL,
    objeto_origen_id bigint,
    objeto_destino_id bigint,
    cardinalidad text DEFAULT 'n-1'::text NOT NULL,
    temporal boolean DEFAULT true NOT NULL,
    simetrica boolean DEFAULT false NOT NULL,
    metadata_schema jsonb DEFAULT '[]'::jsonb NOT NULL,
    descripcion text DEFAULT ''::text NOT NULL,
    activo boolean DEFAULT true NOT NULL,
    CONSTRAINT tipo_relacion_cardinalidad_check CHECK ((cardinalidad = ANY (ARRAY['1-1'::text, '1-n'::text, 'n-1'::text, 'n-n'::text]))),
    CONSTRAINT tipo_relacion_clave_check CHECK ((clave ~ '^[a-z][a-z0-9_]*$'::text))
);


--
-- Name: COLUMN tipo_relacion.objeto_origen_id; Type: COMMENT; Schema: meta; Owner: -
--

COMMENT ON COLUMN meta.tipo_relacion.objeto_origen_id IS 'NULL = cualquier objeto. Sirve para acotar el autocompletado de la UI.';


--
-- Name: tipo_relacion_id_seq; Type: SEQUENCE; Schema: meta; Owner: -
--

CREATE SEQUENCE meta.tipo_relacion_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: tipo_relacion_id_seq; Type: SEQUENCE OWNED BY; Schema: meta; Owner: -
--

ALTER SEQUENCE meta.tipo_relacion_id_seq OWNED BY meta.tipo_relacion.id;


--
-- Name: adaptador; Type: TABLE; Schema: ops; Owner: -
--

CREATE TABLE ops.adaptador (
    source_id text NOT NULL,
    modulo text NOT NULL,
    clase text NOT NULL,
    parser_version text NOT NULL,
    mapping_version text NOT NULL,
    soporta_descubrimiento boolean DEFAULT false NOT NULL,
    actualizado_en timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: comando; Type: TABLE; Schema: ops; Owner: -
--

CREATE TABLE ops.comando (
    clave text NOT NULL,
    label text NOT NULL,
    descripcion text DEFAULT ''::text NOT NULL,
    categoria text NOT NULL,
    params jsonb DEFAULT '[]'::jsonb NOT NULL,
    escribe boolean DEFAULT true NOT NULL,
    timeout_s integer DEFAULT 3600 NOT NULL,
    concurrente boolean DEFAULT false NOT NULL,
    orden integer DEFAULT 100 NOT NULL,
    activo boolean DEFAULT true NOT NULL,
    CONSTRAINT comando_categoria_check CHECK ((categoria = ANY (ARRAY['catalogo'::text, 'series'::text, 'geo'::text, 'elecciones'::text, 'mantenimiento'::text]))),
    CONSTRAINT comando_clave_check CHECK ((clave ~ '^[a-z][a-z0-9-]*$'::text)),
    CONSTRAINT comando_timeout_s_check CHECK (((timeout_s >= 10) AND (timeout_s <= 86400)))
);


--
-- Name: COLUMN comando.escribe; Type: COMMENT; Schema: ops; Owner: -
--

COMMENT ON COLUMN ops.comando.escribe IS 'Si toca la BD. Los de solo lectura la UI los lanza sin diálogo de confirmación.';


--
-- Name: COLUMN comando.concurrente; Type: COMMENT; Schema: ops; Owner: -
--

COMMENT ON COLUMN ops.comando.concurrente IS 'Si admite dos instancias a la vez. Los que escriben en la misma fuente, no.';


--
-- Name: job; Type: TABLE; Schema: ops; Owner: -
--

CREATE TABLE ops.job (
    id bigint NOT NULL,
    comando text NOT NULL,
    args jsonb DEFAULT '{}'::jsonb NOT NULL,
    estado text DEFAULT 'queued'::text NOT NULL,
    prioridad smallint DEFAULT 5 NOT NULL,
    origen text DEFAULT 'web'::text NOT NULL,
    solicitado_por text DEFAULT 'web'::text NOT NULL,
    dedupe_key text,
    worker_id text,
    pid integer,
    exit_code integer,
    error_resumen text,
    ultima_linea text,
    lineas_log integer DEFAULT 0 NOT NULL,
    intentos smallint DEFAULT 0 NOT NULL,
    max_intentos smallint DEFAULT 1 NOT NULL,
    timeout_s integer DEFAULT 3600 NOT NULL,
    cancel_solicitado boolean DEFAULT false NOT NULL,
    resumen jsonb,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    iniciado_en timestamp with time zone,
    heartbeat_en timestamp with time zone,
    finalizado_en timestamp with time zone,
    CONSTRAINT ck_job_finalizado CHECK (((estado <> ALL (ARRAY['succeeded'::text, 'failed'::text, 'cancelled'::text, 'timeout'::text])) OR (finalizado_en IS NOT NULL))),
    CONSTRAINT ck_job_iniciado CHECK (((estado <> ALL (ARRAY['claimed'::text, 'running'::text])) OR (iniciado_en IS NOT NULL))),
    CONSTRAINT job_estado_check CHECK ((estado = ANY (ARRAY['queued'::text, 'claimed'::text, 'running'::text, 'succeeded'::text, 'failed'::text, 'cancelled'::text, 'timeout'::text]))),
    CONSTRAINT job_origen_check CHECK ((origen = ANY (ARRAY['web'::text, 'cli'::text, 'worker'::text, 'cron'::text]))),
    CONSTRAINT job_prioridad_check CHECK (((prioridad >= 1) AND (prioridad <= 9)))
);


--
-- Name: TABLE job; Type: COMMENT; Schema: ops; Owner: -
--

COMMENT ON TABLE ops.job IS 'Una fila = una ejecución. Es la unidad que agrupa los N normalization_runs que produce un comando (staging.normalization_runs.job_id).';


--
-- Name: COLUMN job.args; Type: COMMENT; Schema: ops; Owner: -
--

COMMENT ON COLUMN ops.job.args IS 'Argumentos por nombre. NUNCA se interpola en una shell: worker.construir_argv los valida contra la lista blanca y construye el argv como lista.';


--
-- Name: COLUMN job.heartbeat_en; Type: COMMENT; Schema: ops; Owner: -
--

COMMENT ON COLUMN ops.job.heartbeat_en IS 'Lo refresca el worker mientras el hijo vive. Si se queda atrás, el reaper marca el job como failed: sin esto un docker restart deja zombis eternos.';


--
-- Name: job_id_seq; Type: SEQUENCE; Schema: ops; Owner: -
--

CREATE SEQUENCE ops.job_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: job_id_seq; Type: SEQUENCE OWNED BY; Schema: ops; Owner: -
--

ALTER SEQUENCE ops.job_id_seq OWNED BY ops.job.id;


--
-- Name: job_log; Type: TABLE; Schema: ops; Owner: -
--

CREATE TABLE ops.job_log (
    id bigint NOT NULL,
    job_id bigint NOT NULL,
    ts timestamp with time zone DEFAULT now() NOT NULL,
    stream text NOT NULL,
    linea text NOT NULL,
    CONSTRAINT job_log_stream_check CHECK ((stream = ANY (ARRAY['stdout'::text, 'stderr'::text, 'sys'::text])))
);


--
-- Name: job_log_id_seq; Type: SEQUENCE; Schema: ops; Owner: -
--

CREATE SEQUENCE ops.job_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: job_log_id_seq; Type: SEQUENCE OWNED BY; Schema: ops; Owner: -
--

ALTER SEQUENCE ops.job_log_id_seq OWNED BY ops.job_log.id;


--
-- Name: audit_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_log (
    id bigint NOT NULL,
    table_name text NOT NULL,
    operation character(1) NOT NULL,
    entity_id uuid,
    changed_by text,
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    old_data jsonb,
    new_data jsonb,
    CONSTRAINT audit_log_operation_check CHECK ((operation = ANY (ARRAY['I'::bpchar, 'U'::bpchar, 'D'::bpchar])))
)
PARTITION BY RANGE (changed_at);


--
-- Name: audit_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.audit_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: audit_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.audit_log_id_seq OWNED BY public.audit_log.id;


--
-- Name: audit_log_2024; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_log_2024 (
    id bigint DEFAULT nextval('public.audit_log_id_seq'::regclass) NOT NULL,
    table_name text NOT NULL,
    operation character(1) NOT NULL,
    entity_id uuid,
    changed_by text,
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    old_data jsonb,
    new_data jsonb,
    CONSTRAINT audit_log_operation_check CHECK ((operation = ANY (ARRAY['I'::bpchar, 'U'::bpchar, 'D'::bpchar])))
);


--
-- Name: audit_log_2025; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_log_2025 (
    id bigint DEFAULT nextval('public.audit_log_id_seq'::regclass) NOT NULL,
    table_name text NOT NULL,
    operation character(1) NOT NULL,
    entity_id uuid,
    changed_by text,
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    old_data jsonb,
    new_data jsonb,
    CONSTRAINT audit_log_operation_check CHECK ((operation = ANY (ARRAY['I'::bpchar, 'U'::bpchar, 'D'::bpchar])))
);


--
-- Name: audit_log_2026; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_log_2026 (
    id bigint DEFAULT nextval('public.audit_log_id_seq'::regclass) NOT NULL,
    table_name text NOT NULL,
    operation character(1) NOT NULL,
    entity_id uuid,
    changed_by text,
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    old_data jsonb,
    new_data jsonb,
    CONSTRAINT audit_log_operation_check CHECK ((operation = ANY (ARRAY['I'::bpchar, 'U'::bpchar, 'D'::bpchar])))
);


--
-- Name: audit_log_future; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_log_future (
    id bigint DEFAULT nextval('public.audit_log_id_seq'::regclass) NOT NULL,
    table_name text NOT NULL,
    operation character(1) NOT NULL,
    entity_id uuid,
    changed_by text,
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    old_data jsonb,
    new_data jsonb,
    CONSTRAINT audit_log_operation_check CHECK ((operation = ANY (ARRAY['I'::bpchar, 'U'::bpchar, 'D'::bpchar])))
);


--
-- Name: entities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.entities (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    entity_type text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT entities_check CHECK (((deleted_at IS NULL) OR (deleted_at > created_at)))
);


--
-- Name: relationships; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.relationships (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    from_entity_id uuid NOT NULL,
    to_entity_id uuid NOT NULL,
    rel_type text NOT NULL,
    valid_from date DEFAULT CURRENT_DATE NOT NULL,
    valid_to date,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT relationships_check CHECK (((valid_to IS NULL) OR (valid_to > valid_from)))
);


--
-- Name: partido; Type: TABLE; Schema: raw; Owner: -
--

CREATE TABLE raw.partido (
    id integer NOT NULL,
    sigla text,
    nombre text,
    color_hex character(7),
    creado_en timestamp with time zone,
    entity_id uuid,
    deleted_at timestamp with time zone
);


--
-- Name: TABLE partido; Type: COMMENT; Schema: raw; Owner: -
--

COMMENT ON TABLE raw.partido IS 'Catálogo de partidos tal cual se ingirió (bruto, inmutable).';


--
-- Name: raw_documents; Type: TABLE; Schema: raw; Owner: -
--

CREATE TABLE raw.raw_documents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id text NOT NULL,
    document_url text NOT NULL,
    title text DEFAULT ''::text NOT NULL,
    retrieved_at timestamp with time zone,
    access_method text NOT NULL,
    content_type text,
    license_at_retrieval text,
    attribution_text text,
    robots_policy text,
    terms_url text,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT raw_documents_document_url_check CHECK ((document_url ~* '^https?://'::text))
);


--
-- Name: raw_license_evidence; Type: TABLE; Schema: raw; Owner: -
--

CREATE TABLE raw.raw_license_evidence (
    id bigint NOT NULL,
    source_id text NOT NULL,
    document_id uuid,
    evidence_url text NOT NULL,
    observed_at timestamp with time zone DEFAULT now() NOT NULL,
    license_name text NOT NULL,
    license_text text NOT NULL,
    attribution_text text,
    captured_by text NOT NULL,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT raw_license_evidence_evidence_url_check CHECK ((evidence_url ~* '^https?://'::text)),
    CONSTRAINT raw_license_evidence_license_name_check CHECK ((btrim(license_name) <> ''::text)),
    CONSTRAINT raw_license_evidence_license_text_check CHECK ((btrim(license_text) <> ''::text))
);


--
-- Name: raw_license_evidence_id_seq; Type: SEQUENCE; Schema: raw; Owner: -
--

CREATE SEQUENCE raw.raw_license_evidence_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: raw_license_evidence_id_seq; Type: SEQUENCE OWNED BY; Schema: raw; Owner: -
--

ALTER SEQUENCE raw.raw_license_evidence_id_seq OWNED BY raw.raw_license_evidence.id;


--
-- Name: normalization_artifacts; Type: TABLE; Schema: staging; Owner: -
--

CREATE TABLE staging.normalization_artifacts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    run_id uuid NOT NULL,
    artifact_kind text NOT NULL,
    target_schema text,
    target_table text,
    artifact_version text NOT NULL,
    payload jsonb NOT NULL,
    payload_hash character(64) NOT NULL,
    confidence numeric(5,4),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT normalization_artifacts_artifact_kind_check CHECK ((artifact_kind = ANY (ARRAY['mapping'::text, 'schema_proposal'::text, 'parsed_rows'::text, 'validation_report'::text]))),
    CONSTRAINT normalization_artifacts_confidence_check CHECK (((confidence IS NULL) OR ((confidence >= (0)::numeric) AND (confidence <= (1)::numeric)))),
    CONSTRAINT normalization_artifacts_payload_hash_check CHECK ((payload_hash ~ '^[0-9a-f]{64}$'::text))
);


--
-- Name: normalization_runs; Type: TABLE; Schema: staging; Owner: -
--

CREATE TABLE staging.normalization_runs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id text NOT NULL,
    snapshot_id uuid NOT NULL,
    run_kind text NOT NULL,
    agent_name text NOT NULL,
    model_name text,
    prompt_version text,
    parser_version text,
    mapping_version text NOT NULL,
    input_hash character(64) NOT NULL,
    output_hash character(64),
    status text DEFAULT 'proposed'::text NOT NULL,
    decision_reason text,
    validations jsonb DEFAULT '{}'::jsonb NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    job_id bigint,
    CONSTRAINT normalization_runs_input_hash_check CHECK ((input_hash ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT normalization_runs_output_hash_check CHECK (((output_hash IS NULL) OR (output_hash ~ '^[0-9a-f]{64}$'::text))),
    CONSTRAINT normalization_runs_run_kind_check CHECK ((run_kind = ANY (ARRAY['parser'::text, 'ai_mapping'::text, 'manual_mapping'::text, 'publisher'::text]))),
    CONSTRAINT normalization_runs_status_check CHECK ((status = ANY (ARRAY['running'::text, 'proposed'::text, 'validated'::text, 'rejected'::text, 'published'::text, 'failed'::text])))
);


--
-- Name: COLUMN normalization_runs.status; Type: COMMENT; Schema: staging; Owner: -
--

COMMENT ON COLUMN staging.normalization_runs.status IS 'running = en vuelo · proposed = propuesta de mapeo pendiente de revisar (S4) · validated · rejected · published · failed (con el motivo en decision_reason).';


--
-- Name: COLUMN normalization_runs.job_id; Type: COMMENT; Schema: staging; Owner: -
--

COMMENT ON COLUMN staging.normalization_runs.job_id IS 'Ejecución que produjo este run. NULL en los runs anteriores a la cola. ON DELETE SET NULL: purgar jobs viejos no debe borrar el linaje del dato.';


--
-- Name: normalized_records; Type: TABLE; Schema: staging; Owner: -
--

CREATE TABLE staging.normalized_records (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id text NOT NULL,
    snapshot_id uuid NOT NULL,
    run_id uuid NOT NULL,
    artifact_id uuid,
    canonical_schema text NOT NULL,
    canonical_table text NOT NULL,
    canonical_key text NOT NULL,
    record_payload jsonb NOT NULL,
    source_pointer jsonb NOT NULL,
    validation_status text DEFAULT 'proposed'::text NOT NULL,
    validation_errors jsonb DEFAULT '[]'::jsonb NOT NULL,
    published_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT normalized_records_canonical_schema_check CHECK ((canonical_schema <> 'raw'::text)),
    CONSTRAINT normalized_records_canonical_schema_check1 CHECK ((canonical_schema <> 'staging'::text)),
    CONSTRAINT normalized_records_validation_status_check CHECK ((validation_status = ANY (ARRAY['proposed'::text, 'valid'::text, 'invalid'::text, 'published'::text])))
);


--
-- Name: TABLE normalized_records; Type: COMMENT; Schema: staging; Owner: -
--

COMMENT ON TABLE staging.normalized_records IS 'Registros normalizados propuestos; cada fila enlaza a fuente, snapshot raw y run.';


--
-- Name: unmapped_raw_records; Type: TABLE; Schema: staging; Owner: -
--

CREATE TABLE staging.unmapped_raw_records (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id text NOT NULL,
    snapshot_id uuid NOT NULL,
    run_id uuid,
    reason text NOT NULL,
    raw_pointer jsonb NOT NULL,
    sample_payload jsonb DEFAULT '{}'::jsonb NOT NULL,
    reviewed boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT unmapped_raw_records_reason_check CHECK ((btrim(reason) <> ''::text))
);


--
-- Name: admin_area; Type: TABLE; Schema: world; Owner: -
--

CREATE TABLE world.admin_area (
    id bigint NOT NULL,
    dataset_unit_id integer NOT NULL,
    source_id text NOT NULL,
    source_code text NOT NULL,
    level smallint NOT NULL,
    country_id smallint,
    parent_id bigint,
    name text NOT NULL,
    iso_3166_2 text,
    geom public.geometry(MultiPolygon,4326) NOT NULL,
    geom_simplificada public.geometry(MultiPolygon,4326),
    simplify_tolerance double precision,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_admin_area_level CHECK (((level >= 1) AND (level <= 5))),
    CONSTRAINT ck_admin_area_parent CHECK (((parent_id IS NULL) OR (parent_id <> id)))
);


--
-- Name: TABLE admin_area; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON TABLE world.admin_area IS 'Áreas administrativas de cualquier nivel (ADM1..ADM5) por fuente. Sustituye a world.region (ADM1) y world.subregion (ADM2). ADM0 sigue en world.country_boundary.';


--
-- Name: COLUMN admin_area.level; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON COLUMN world.admin_area.level IS 'Nivel administrativo 1..5. OJO: los niveles NO son comparables entre países (ADM2 es condado en EE. UU., provincia en España y distrito en India).';


--
-- Name: COLUMN admin_area.geom_simplificada; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON COLUMN world.admin_area.geom_simplificada IS 'Simplificación POR POLÍGONO para render web, materializada (migración 056) con la tolerancia que dice `simplify_tolerance` en esa misma fila. No es GENERATED como country_boundary.geom_simple porque la tolerancia útil depende del nivel (un municipio no se simplifica como un país) y una columna generada exige expresión fija. Quien ESCRIBA geom tiene que reescribir también esta y su tolerancia, o servirá una geometría vieja sin avisar: lo hace scripts/push_a_datamaps.sh de worldgeo. Además no preserva la topología ENTRE vecinos: para teselas, TopoJSON o tippecanoe → PMTiles.';


--
-- Name: COLUMN admin_area.simplify_tolerance; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON COLUMN world.admin_area.simplify_tolerance IS 'Grados con los que se simplificó `geom_simplificada` en ESTA fila. Es la que el consumidor compara con la tolerancia que le piden: si le piden MÁS detalle del que hay materializado, simplifica desde `geom` en vez de servir algo más basto de lo pedido.';


--
-- Name: admin_area_id_seq; Type: SEQUENCE; Schema: world; Owner: -
--

CREATE SEQUENCE world.admin_area_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: admin_area_id_seq; Type: SEQUENCE OWNED BY; Schema: world; Owner: -
--

ALTER SEQUENCE world.admin_area_id_seq OWNED BY world.admin_area.id;


--
-- Name: country; Type: TABLE; Schema: world; Owner: -
--

CREATE TABLE world.country (
    id smallint NOT NULL,
    iso_a2 character(2) NOT NULL,
    iso_a3 character(3) NOT NULL,
    iso_num character(3),
    name_en text NOT NULL,
    name_es text,
    name_official text,
    continent text,
    region_un text,
    subregion text,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    subregion_code character(3)
);


--
-- Name: TABLE country; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON TABLE world.country IS 'Países ADM0 canónicos por código ISO 3166-1 (sembrado desde pycountry).';


--
-- Name: country_id_seq; Type: SEQUENCE; Schema: world; Owner: -
--

CREATE SEQUENCE world.country_id_seq
    AS smallint
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: country_id_seq; Type: SEQUENCE OWNED BY; Schema: world; Owner: -
--

ALTER SEQUENCE world.country_id_seq OWNED BY world.country.id;


--
-- Name: dataset_unit; Type: TABLE; Schema: world; Owner: -
--

CREATE TABLE world.dataset_unit (
    id integer NOT NULL,
    source_id text NOT NULL,
    iso3 character(3),
    level smallint NOT NULL,
    license text NOT NULL,
    license_url text,
    license_class text DEFAULT 'desconocida'::text NOT NULL,
    attribution text NOT NULL,
    year_represented smallint,
    build_date date,
    download_url text,
    boundary_source text,
    status text DEFAULT 'pendiente'::text NOT NULL,
    status_detail text,
    file_sha256 text,
    file_bytes bigint,
    feature_count integer,
    retrieved_at timestamp with time zone,
    loaded_at timestamp with time zone,
    notes text,
    creado_en timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    level_name text,
    CONSTRAINT ck_dataset_unit_class CHECK ((license_class = ANY (ARRAY['permisiva'::text, 'share_alike'::text, 'no_comercial'::text, 'desconocida'::text]))),
    CONSTRAINT ck_dataset_unit_iso3 CHECK (((iso3 IS NULL) OR (iso3 ~ '^[A-Z]{3}$'::text))),
    CONSTRAINT ck_dataset_unit_level CHECK (((level >= 0) AND (level <= 5))),
    CONSTRAINT ck_dataset_unit_lic CHECK (((btrim(license) <> ''::text) AND (btrim(attribution) <> ''::text))),
    CONSTRAINT ck_dataset_unit_status CHECK ((status = ANY (ARRAY['pendiente'::text, 'descargado'::text, 'cargado'::text, 'excluido'::text, 'error'::text])))
);


--
-- Name: TABLE dataset_unit; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON TABLE world.dataset_unit IS 'Partición (fuente, país, nivel) hecha tabla: unidad de descarga, de licencia y de estado. iso3 NULL = unidad global (fichero mundial por nivel, p.ej. CGAZ o Natural Earth).';


--
-- Name: COLUMN dataset_unit.license_class; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON COLUMN world.dataset_unit.license_class IS 'Clasificación de la licencia para la puerta: permisiva | share_alike (ODbL, CC BY-SA) | no_comercial (bloqueada siempre) | desconocida (bloqueada siempre).';


--
-- Name: COLUMN dataset_unit.status; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON COLUMN world.dataset_unit.status IS 'pendiente → descargado → cargado; excluido = rechazada por la puerta de licencia; error.';


--
-- Name: COLUMN dataset_unit.level_name; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON COLUMN world.dataset_unit.level_name IS 'Nombre local del nivel segun la fuente (boundaryCanonical de geoBoundaries). NULL = no lo dice.';


--
-- Name: dataset_unit_id_seq; Type: SEQUENCE; Schema: world; Owner: -
--

CREATE SEQUENCE world.dataset_unit_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: dataset_unit_id_seq; Type: SEQUENCE OWNED BY; Schema: world; Owner: -
--

ALTER SEQUENCE world.dataset_unit_id_seq OWNED BY world.dataset_unit.id;


--
-- Name: source; Type: TABLE; Schema: world; Owner: -
--

CREATE TABLE world.source (
    source_id text NOT NULL,
    name text NOT NULL,
    provider text NOT NULL,
    license text NOT NULL,
    license_url text,
    attribution text NOT NULL,
    homepage_url text,
    version text,
    retrieved_at timestamp with time zone,
    raw_format text,
    notes text,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE source; Type: COMMENT; Schema: world; Owner: -
--

COMMENT ON TABLE world.source IS 'Fuentes de datos geográficos con su licencia y atribución (puerta de licencia).';


--
-- Name: subregion; Type: TABLE; Schema: world; Owner: -
--

CREATE TABLE world.subregion (
    code character(3) NOT NULL,
    name_en text NOT NULL,
    name_es text NOT NULL,
    region_code character(3) NOT NULL,
    region_en text NOT NULL,
    region_es text NOT NULL
);


--
-- Name: subregion_boundary; Type: MATERIALIZED VIEW; Schema: world; Owner: -
--

CREATE MATERIALIZED VIEW world.subregion_boundary AS
 SELECT c.subregion_code,
    cb.source_id,
    (public.st_multi(public.st_unaryunion(public.st_collect(cb.geom))))::public.geometry(MultiPolygon,4326) AS geom,
    (public.st_multi(public.st_unaryunion(public.st_collect(cb.geom_simple))))::public.geometry(MultiPolygon,4326) AS geom_simple,
    (count(*))::integer AS n_paises
   FROM (world.country c
     JOIN world.country_boundary cb ON ((cb.country_id = c.id)))
  WHERE (c.subregion_code IS NOT NULL)
  GROUP BY c.subregion_code, cb.source_id
  WITH NO DATA;


--
-- Name: censo_mesa_default; Type: TABLE ATTACH; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.censo_mesa ATTACH PARTITION elections.censo_mesa_default DEFAULT;


--
-- Name: resultado_default; Type: TABLE ATTACH; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado ATTACH PARTITION elections.resultado_default DEFAULT;


--
-- Name: resultado_mesa_default; Type: TABLE ATTACH; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_mesa ATTACH PARTITION elections.resultado_mesa_default DEFAULT;


--
-- Name: resultado_municipio_default; Type: TABLE ATTACH; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_municipio ATTACH PARTITION elections.resultado_municipio_default DEFAULT;


--
-- Name: resultado_municipio_generales_20230723; Type: TABLE ATTACH; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_municipio ATTACH PARTITION elections.resultado_municipio_generales_20230723 FOR VALUES IN ('generales-2023-07-23');


--
-- Name: audit_log_2024; Type: TABLE ATTACH; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log ATTACH PARTITION public.audit_log_2024 FOR VALUES FROM ('2024-01-01 00:00:00+01') TO ('2025-01-01 00:00:00+01');


--
-- Name: audit_log_2025; Type: TABLE ATTACH; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log ATTACH PARTITION public.audit_log_2025 FOR VALUES FROM ('2025-01-01 00:00:00+01') TO ('2026-01-01 00:00:00+01');


--
-- Name: audit_log_2026; Type: TABLE ATTACH; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log ATTACH PARTITION public.audit_log_2026 FOR VALUES FROM ('2026-01-01 00:00:00+01') TO ('2027-01-01 00:00:00+01');


--
-- Name: audit_log_future; Type: TABLE ATTACH; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log ATTACH PARTITION public.audit_log_future DEFAULT;


--
-- Name: candidatura id; Type: DEFAULT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.candidatura ALTER COLUMN id SET DEFAULT nextval('elections.candidatura_id_seq'::regclass);


--
-- Name: jurisdiccion_fuente id; Type: DEFAULT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.jurisdiccion_fuente ALTER COLUMN id SET DEFAULT nextval('elections.jurisdiccion_fuente_id_seq'::regclass);


--
-- Name: partido id; Type: DEFAULT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido ALTER COLUMN id SET DEFAULT nextval('elections.partido_id_seq'::regclass);


--
-- Name: partido_historia id; Type: DEFAULT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido_historia ALTER COLUMN id SET DEFAULT nextval('elections.partido_historia_id_seq'::regclass);


--
-- Name: barrio id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.barrio ALTER COLUMN id SET DEFAULT nextval('geo.barrio_id_seq'::regclass);


--
-- Name: comunidad_autonoma id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.comunidad_autonoma ALTER COLUMN id SET DEFAULT nextval('geo.comunidad_autonoma_id_seq'::regclass);


--
-- Name: entidad id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad ALTER COLUMN id SET DEFAULT nextval('geo.entidad_id_seq'::regclass);


--
-- Name: entidad_cambio id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_cambio ALTER COLUMN id SET DEFAULT nextval('geo.entidad_cambio_id_seq'::regclass);


--
-- Name: entidad_frontera id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_frontera ALTER COLUMN id SET DEFAULT nextval('geo.entidad_frontera_id_seq'::regclass);


--
-- Name: entidad_jerarquia id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_jerarquia ALTER COLUMN id SET DEFAULT nextval('geo.entidad_jerarquia_id_seq'::regclass);


--
-- Name: entidad_nombre id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_nombre ALTER COLUMN id SET DEFAULT nextval('geo.entidad_nombre_id_seq'::regclass);


--
-- Name: entidad_poblacion id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_poblacion ALTER COLUMN id SET DEFAULT nextval('geo.entidad_poblacion_id_seq'::regclass);


--
-- Name: mesa_electoral id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.mesa_electoral ALTER COLUMN id SET DEFAULT nextval('geo.mesa_electoral_id_seq'::regclass);


--
-- Name: municipio id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.municipio ALTER COLUMN id SET DEFAULT nextval('geo.municipio_id_seq'::regclass);


--
-- Name: nacion id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nacion ALTER COLUMN id SET DEFAULT nextval('geo.nacion_id_seq'::regclass);


--
-- Name: provincia id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.provincia ALTER COLUMN id SET DEFAULT nextval('geo.provincia_id_seq'::regclass);


--
-- Name: seccion_censal id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.seccion_censal ALTER COLUMN id SET DEFAULT nextval('geo.seccion_censal_id_seq'::regclass);


--
-- Name: supranacional id; Type: DEFAULT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.supranacional ALTER COLUMN id SET DEFAULT nextval('geo.supranacional_id_seq'::regclass);


--
-- Name: dataset_version id; Type: DEFAULT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dataset_version ALTER COLUMN id SET DEFAULT nextval('indicadores.dataset_version_id_seq'::regclass);


--
-- Name: fuente_serie id; Type: DEFAULT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.fuente_serie ALTER COLUMN id SET DEFAULT nextval('indicadores.fuente_serie_id_seq'::regclass);


--
-- Name: observacion id; Type: DEFAULT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion ALTER COLUMN id SET DEFAULT nextval('indicadores.observacion_id_seq'::regclass);


--
-- Name: campo id; Type: DEFAULT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.campo ALTER COLUMN id SET DEFAULT nextval('meta.campo_id_seq'::regclass);


--
-- Name: faceta id; Type: DEFAULT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.faceta ALTER COLUMN id SET DEFAULT nextval('meta.faceta_id_seq'::regclass);


--
-- Name: objeto id; Type: DEFAULT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.objeto ALTER COLUMN id SET DEFAULT nextval('meta.objeto_id_seq'::regclass);


--
-- Name: tipo_relacion id; Type: DEFAULT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.tipo_relacion ALTER COLUMN id SET DEFAULT nextval('meta.tipo_relacion_id_seq'::regclass);


--
-- Name: job id; Type: DEFAULT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.job ALTER COLUMN id SET DEFAULT nextval('ops.job_id_seq'::regclass);


--
-- Name: job_log id; Type: DEFAULT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.job_log ALTER COLUMN id SET DEFAULT nextval('ops.job_log_id_seq'::regclass);


--
-- Name: audit_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log ALTER COLUMN id SET DEFAULT nextval('public.audit_log_id_seq'::regclass);


--
-- Name: raw_license_evidence id; Type: DEFAULT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_license_evidence ALTER COLUMN id SET DEFAULT nextval('raw.raw_license_evidence_id_seq'::regclass);


--
-- Name: admin_area id; Type: DEFAULT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.admin_area ALTER COLUMN id SET DEFAULT nextval('world.admin_area_id_seq'::regclass);


--
-- Name: country id; Type: DEFAULT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country ALTER COLUMN id SET DEFAULT nextval('world.country_id_seq'::regclass);


--
-- Name: dataset_unit id; Type: DEFAULT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.dataset_unit ALTER COLUMN id SET DEFAULT nextval('world.dataset_unit_id_seq'::regclass);


--
-- Name: escenario escenario_entity_id_key; Type: CONSTRAINT; Schema: analysis; Owner: -
--

ALTER TABLE ONLY analysis.escenario
    ADD CONSTRAINT escenario_entity_id_key UNIQUE (entity_id);


--
-- Name: escenario escenario_pkey; Type: CONSTRAINT; Schema: analysis; Owner: -
--

ALTER TABLE ONLY analysis.escenario
    ADD CONSTRAINT escenario_pkey PRIMARY KEY (id);


--
-- Name: escenario_version escenario_version_pkey; Type: CONSTRAINT; Schema: analysis; Owner: -
--

ALTER TABLE ONLY analysis.escenario_version
    ADD CONSTRAINT escenario_version_pkey PRIMARY KEY (escenario_id, numero);


--
-- Name: saved_view saved_view_entity_id_key; Type: CONSTRAINT; Schema: analysis; Owner: -
--

ALTER TABLE ONLY analysis.saved_view
    ADD CONSTRAINT saved_view_entity_id_key UNIQUE (entity_id);


--
-- Name: saved_view saved_view_pkey; Type: CONSTRAINT; Schema: analysis; Owner: -
--

ALTER TABLE ONLY analysis.saved_view
    ADD CONSTRAINT saved_view_pkey PRIMARY KEY (id);


--
-- Name: bloque bloque_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.bloque
    ADD CONSTRAINT bloque_pkey PRIMARY KEY (id);


--
-- Name: candidatura candidatura_eleccion_id_partido_id_ambito_tipo_ambito_ref_i_key; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.candidatura
    ADD CONSTRAINT candidatura_eleccion_id_partido_id_ambito_tipo_ambito_ref_i_key UNIQUE (eleccion_id, partido_id, ambito_tipo, ambito_ref_id);


--
-- Name: candidatura candidatura_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.candidatura
    ADD CONSTRAINT candidatura_pkey PRIMARY KEY (id);


--
-- Name: censo_mesa censo_mesa_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.censo_mesa
    ADD CONSTRAINT censo_mesa_pkey PRIMARY KEY (eleccion_id, mesa_id);


--
-- Name: censo_mesa_default censo_mesa_default_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.censo_mesa_default
    ADD CONSTRAINT censo_mesa_default_pkey PRIMARY KEY (eleccion_id, mesa_id);


--
-- Name: censo_participacion censo_participacion_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.censo_participacion
    ADD CONSTRAINT censo_participacion_pkey PRIMARY KEY (eleccion_id, ambito_tipo, ambito_ref_id);


--
-- Name: circunscripcion circunscripcion_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.circunscripcion
    ADD CONSTRAINT circunscripcion_pkey PRIMARY KEY (eleccion_id, entidad_id, tier);


--
-- Name: eleccion eleccion_entity_id_key; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.eleccion
    ADD CONSTRAINT eleccion_entity_id_key UNIQUE (entity_id);


--
-- Name: eleccion eleccion_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.eleccion
    ADD CONSTRAINT eleccion_pkey PRIMARY KEY (id);


--
-- Name: escanos_circunscripcion escanos_circunscripcion_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.escanos_circunscripcion
    ADD CONSTRAINT escanos_circunscripcion_pkey PRIMARY KEY (provincia_id, eleccion_tipo, valid_from);


--
-- Name: espectro espectro_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.espectro
    ADD CONSTRAINT espectro_pkey PRIMARY KEY (familia, valid_from);


--
-- Name: jurisdiccion_fuente jurisdiccion_fuente_jurisdiccion_codigo_categoria_url_key; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.jurisdiccion_fuente
    ADD CONSTRAINT jurisdiccion_fuente_jurisdiccion_codigo_categoria_url_key UNIQUE (jurisdiccion_codigo, categoria, url);


--
-- Name: jurisdiccion_fuente jurisdiccion_fuente_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.jurisdiccion_fuente
    ADD CONSTRAINT jurisdiccion_fuente_pkey PRIMARY KEY (id);


--
-- Name: jurisdiccion jurisdiccion_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.jurisdiccion
    ADD CONSTRAINT jurisdiccion_pkey PRIMARY KEY (id);


--
-- Name: partido partido_entity_id_key; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido
    ADD CONSTRAINT partido_entity_id_key UNIQUE (entity_id);


--
-- Name: partido_historia partido_historia_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido_historia
    ADD CONSTRAINT partido_historia_pkey PRIMARY KEY (id);


--
-- Name: partido partido_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido
    ADD CONSTRAINT partido_pkey PRIMARY KEY (id);


--
-- Name: resultado resultado_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado
    ADD CONSTRAINT resultado_pkey PRIMARY KEY (eleccion_id, entidad_id, candidatura_id, vuelta, tier);


--
-- Name: resultado_default resultado_default_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_default
    ADD CONSTRAINT resultado_default_pkey PRIMARY KEY (eleccion_id, entidad_id, candidatura_id, vuelta, tier);


--
-- Name: resultado_mesa resultado_mesa_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_mesa
    ADD CONSTRAINT resultado_mesa_pkey PRIMARY KEY (eleccion_id, mesa_id, candidatura_id);


--
-- Name: resultado_mesa_default resultado_mesa_default_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_mesa_default
    ADD CONSTRAINT resultado_mesa_default_pkey PRIMARY KEY (eleccion_id, mesa_id, candidatura_id);


--
-- Name: resultado_municipio resultado_municipio_pkey1; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_municipio
    ADD CONSTRAINT resultado_municipio_pkey1 PRIMARY KEY (eleccion_id, municipio_id, candidatura_id);


--
-- Name: resultado_municipio_default resultado_municipio_default_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_municipio_default
    ADD CONSTRAINT resultado_municipio_default_pkey PRIMARY KEY (eleccion_id, municipio_id, candidatura_id);


--
-- Name: resultado_municipio_generales_20230723 resultado_municipio_generales_20230723_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_municipio_generales_20230723
    ADD CONSTRAINT resultado_municipio_generales_20230723_pkey PRIMARY KEY (eleccion_id, municipio_id, candidatura_id);


--
-- Name: resultado_provincia resultado_provincia_pkey; Type: CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_provincia
    ADD CONSTRAINT resultado_provincia_pkey PRIMARY KEY (eleccion_id, provincia_id, candidatura_id);


--
-- Name: asentamiento asentamiento_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.asentamiento
    ADD CONSTRAINT asentamiento_pkey PRIMARY KEY (entidad_id);


--
-- Name: asentamiento_poblacion asentamiento_poblacion_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.asentamiento_poblacion
    ADD CONSTRAINT asentamiento_poblacion_pkey PRIMARY KEY (entidad_id, anyo, fuente_id);


--
-- Name: barrio barrio_codigo_ine_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.barrio
    ADD CONSTRAINT barrio_codigo_ine_key UNIQUE (codigo_ine);


--
-- Name: barrio barrio_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.barrio
    ADD CONSTRAINT barrio_entity_id_key UNIQUE (entity_id);


--
-- Name: barrio barrio_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.barrio
    ADD CONSTRAINT barrio_pkey PRIMARY KEY (id);


--
-- Name: comunidad_autonoma comunidad_autonoma_codigo_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.comunidad_autonoma
    ADD CONSTRAINT comunidad_autonoma_codigo_key UNIQUE (codigo);


--
-- Name: comunidad_autonoma comunidad_autonoma_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.comunidad_autonoma
    ADD CONSTRAINT comunidad_autonoma_entity_id_key UNIQUE (entity_id);


--
-- Name: comunidad_autonoma comunidad_autonoma_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.comunidad_autonoma
    ADD CONSTRAINT comunidad_autonoma_pkey PRIMARY KEY (id);


--
-- Name: entidad_cambio entidad_cambio_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_cambio
    ADD CONSTRAINT entidad_cambio_pkey PRIMARY KEY (id);


--
-- Name: entidad_codigo entidad_codigo_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_codigo
    ADD CONSTRAINT entidad_codigo_pkey PRIMARY KEY (entidad_id, esquema, codigo);


--
-- Name: entidad_codigo entidad_codigo_unico_en_el_tiempo; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_codigo
    ADD CONSTRAINT entidad_codigo_unico_en_el_tiempo EXCLUDE USING gist (esquema WITH =, codigo WITH =, vigencia WITH &&);


--
-- Name: entidad entidad_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad
    ADD CONSTRAINT entidad_entity_id_key UNIQUE (entity_id);


--
-- Name: entidad_frontera entidad_frontera_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_frontera
    ADD CONSTRAINT entidad_frontera_pkey PRIMARY KEY (id);


--
-- Name: entidad_jerarquia entidad_jerarquia_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_jerarquia
    ADD CONSTRAINT entidad_jerarquia_pkey PRIMARY KEY (id);


--
-- Name: entidad_nombre entidad_nombre_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_nombre
    ADD CONSTRAINT entidad_nombre_pkey PRIMARY KEY (id);


--
-- Name: entidad_nombre entidad_nombre_unico; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_nombre
    ADD CONSTRAINT entidad_nombre_unico UNIQUE NULLS NOT DISTINCT (entidad_id, nombre, lang, fuente_id, vigencia);


--
-- Name: entidad entidad_origen_unico; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad
    ADD CONSTRAINT entidad_origen_unico UNIQUE (origen_modelo, codigo_legacy);


--
-- Name: entidad entidad_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad
    ADD CONSTRAINT entidad_pkey PRIMARY KEY (id);


--
-- Name: entidad_poblacion entidad_poblacion_codigo_ine_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_poblacion
    ADD CONSTRAINT entidad_poblacion_codigo_ine_key UNIQUE (codigo_ine);


--
-- Name: entidad_poblacion entidad_poblacion_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_poblacion
    ADD CONSTRAINT entidad_poblacion_pkey PRIMARY KEY (id);


--
-- Name: entidad_frontera frontera_origen_unico; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_frontera
    ADD CONSTRAINT frontera_origen_unico UNIQUE (origen_modelo, origen_id);


--
-- Name: entidad_jerarquia jerarquia_unica_en_el_tiempo; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_jerarquia
    ADD CONSTRAINT jerarquia_unica_en_el_tiempo EXCLUDE USING gist (padre_id WITH =, hijo_id WITH =, tipo WITH =, fuente_id WITH =, vigencia WITH &&);


--
-- Name: mesa_electoral mesa_electoral_codigo_ine_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.mesa_electoral
    ADD CONSTRAINT mesa_electoral_codigo_ine_key UNIQUE (codigo_ine);


--
-- Name: mesa_electoral mesa_electoral_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.mesa_electoral
    ADD CONSTRAINT mesa_electoral_entity_id_key UNIQUE (entity_id);


--
-- Name: mesa_electoral mesa_electoral_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.mesa_electoral
    ADD CONSTRAINT mesa_electoral_pkey PRIMARY KEY (id);


--
-- Name: municipio municipio_codigo_ine_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.municipio
    ADD CONSTRAINT municipio_codigo_ine_key UNIQUE (codigo_ine);


--
-- Name: municipio municipio_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.municipio
    ADD CONSTRAINT municipio_entity_id_key UNIQUE (entity_id);


--
-- Name: municipio municipio_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.municipio
    ADD CONSTRAINT municipio_pkey PRIMARY KEY (id);


--
-- Name: nacion nacion_codigo_iso_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nacion
    ADD CONSTRAINT nacion_codigo_iso_key UNIQUE (codigo_iso);


--
-- Name: nacion nacion_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nacion
    ADD CONSTRAINT nacion_entity_id_key UNIQUE (entity_id);


--
-- Name: nacion nacion_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nacion
    ADD CONSTRAINT nacion_pkey PRIMARY KEY (id);


--
-- Name: nivel nivel_depth_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nivel
    ADD CONSTRAINT nivel_depth_key UNIQUE (depth);


--
-- Name: nivel_local nivel_local_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nivel_local
    ADD CONSTRAINT nivel_local_pkey PRIMARY KEY (ambito_id, fuente_id, profundidad_rel);


--
-- Name: nivel nivel_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nivel
    ADD CONSTRAINT nivel_pkey PRIMARY KEY (key);


--
-- Name: nuts_region nuts_region_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nuts_region
    ADD CONSTRAINT nuts_region_pkey PRIMARY KEY (nuts_code);


--
-- Name: provincia provincia_codigo_ine_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.provincia
    ADD CONSTRAINT provincia_codigo_ine_key UNIQUE (codigo_ine);


--
-- Name: provincia provincia_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.provincia
    ADD CONSTRAINT provincia_entity_id_key UNIQUE (entity_id);


--
-- Name: provincia provincia_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.provincia
    ADD CONSTRAINT provincia_pkey PRIMARY KEY (id);


--
-- Name: seccion_censal seccion_censal_codigo_ine_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.seccion_censal
    ADD CONSTRAINT seccion_censal_codigo_ine_key UNIQUE (codigo_ine);


--
-- Name: seccion_censal seccion_censal_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.seccion_censal
    ADD CONSTRAINT seccion_censal_entity_id_key UNIQUE (entity_id);


--
-- Name: seccion_censal seccion_censal_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.seccion_censal
    ADD CONSTRAINT seccion_censal_pkey PRIMARY KEY (id);


--
-- Name: supranacional supranacional_codigo_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.supranacional
    ADD CONSTRAINT supranacional_codigo_key UNIQUE (codigo);


--
-- Name: supranacional supranacional_entity_id_key; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.supranacional
    ADD CONSTRAINT supranacional_entity_id_key UNIQUE (entity_id);


--
-- Name: supranacional supranacional_pkey; Type: CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.supranacional
    ADD CONSTRAINT supranacional_pkey PRIMARY KEY (id);


--
-- Name: assertion assertion_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.assertion
    ADD CONSTRAINT assertion_pkey PRIMARY KEY (id);


--
-- Name: entity_code entity_code_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.entity_code
    ADD CONSTRAINT entity_code_pkey PRIMARY KEY (id);


--
-- Name: entity_name entity_name_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.entity_name
    ADD CONSTRAINT entity_name_pkey PRIMARY KEY (id);


--
-- Name: event_participant event_participant_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.event_participant
    ADD CONSTRAINT event_participant_pkey PRIMARY KEY (event_id, participant_id, role);


--
-- Name: event event_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.event
    ADD CONSTRAINT event_pkey PRIMARY KEY (entity_id);


--
-- Name: interpretation_assertion interpretation_assertion_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.interpretation_assertion
    ADD CONSTRAINT interpretation_assertion_pkey PRIMARY KEY (interpretation_id, assertion_id);


--
-- Name: interpretation interpretation_key_key; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.interpretation
    ADD CONSTRAINT interpretation_key_key UNIQUE (key);


--
-- Name: interpretation interpretation_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.interpretation
    ADD CONSTRAINT interpretation_pkey PRIMARY KEY (id);


--
-- Name: ohm_relacion_informe ohm_relacion_informe_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.ohm_relacion_informe
    ADD CONSTRAINT ohm_relacion_informe_pkey PRIMARY KEY (relation_id);


--
-- Name: person person_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.person
    ADD CONSTRAINT person_pkey PRIMARY KEY (entity_id);


--
-- Name: polity polity_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.polity
    ADD CONSTRAINT polity_pkey PRIMARY KEY (entity_id);


--
-- Name: relation relation_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.relation
    ADD CONSTRAINT relation_pkey PRIMARY KEY (id);


--
-- Name: relation relation_src_ref_unica; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.relation
    ADD CONSTRAINT relation_src_ref_unica UNIQUE (assertion_id, src_ref);


--
-- Name: reparto_area reparto_area_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_area
    ADD CONSTRAINT reparto_area_pkey PRIMARY KEY (shape_id, pais_entidad_id);


--
-- Name: reparto_pais reparto_pais_country_id_key; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_pais
    ADD CONSTRAINT reparto_pais_country_id_key UNIQUE (country_id);


--
-- Name: reparto_pais reparto_pais_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_pais
    ADD CONSTRAINT reparto_pais_pkey PRIMARY KEY (pais_entidad_id);


--
-- Name: reparto_peso reparto_peso_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_peso
    ADD CONSTRAINT reparto_peso_pkey PRIMARY KEY (anio, origen_entidad_id, destino_entidad_id, metodo);


--
-- Name: reparto_solape reparto_solape_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_solape
    ADD CONSTRAINT reparto_solape_pkey PRIMARY KEY (shape_a, shape_b, pais_entidad_id);


--
-- Name: shape_tierra shape_tierra_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.shape_tierra
    ADD CONSTRAINT shape_tierra_pkey PRIMARY KEY (shape_id);


--
-- Name: source source_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.source
    ADD CONSTRAINT source_pkey PRIMARY KEY (entity_id);


--
-- Name: succession succession_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.succession
    ADD CONSTRAINT succession_pkey PRIMARY KEY (id);


--
-- Name: tenure tenure_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tenure
    ADD CONSTRAINT tenure_pkey PRIMARY KEY (id);


--
-- Name: territory territory_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.territory
    ADD CONSTRAINT territory_pkey PRIMARY KEY (entity_id);


--
-- Name: territory_shape territory_shape_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.territory_shape
    ADD CONSTRAINT territory_shape_pkey PRIMARY KEY (id);


--
-- Name: tie tie_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tie
    ADD CONSTRAINT tie_pkey PRIMARY KEY (id);


--
-- Name: vocab vocab_pkey; Type: CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.vocab
    ADD CONSTRAINT vocab_pkey PRIMARY KEY (kind, key);


--
-- Name: catalogo_refresco catalogo_refresco_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.catalogo_refresco
    ADD CONSTRAINT catalogo_refresco_pkey PRIMARY KEY (id);


--
-- Name: dataset dataset_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dataset
    ADD CONSTRAINT dataset_pkey PRIMARY KEY (codigo);


--
-- Name: dataset_version dataset_version_dataset_vintage_key; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dataset_version
    ADD CONSTRAINT dataset_version_dataset_vintage_key UNIQUE (dataset, vintage);


--
-- Name: dataset_version dataset_version_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dataset_version
    ADD CONSTRAINT dataset_version_pkey PRIMARY KEY (id);


--
-- Name: dataset_version dataset_version_source_id_key; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dataset_version
    ADD CONSTRAINT dataset_version_source_id_key UNIQUE (source_id);


--
-- Name: dimension_compat dimension_compat_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dimension_compat
    ADD CONSTRAINT dimension_compat_pkey PRIMARY KEY (dim_a, val_a, dim_b, val_b);


--
-- Name: dimension dimension_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dimension
    ADD CONSTRAINT dimension_pkey PRIMARY KEY (clave);


--
-- Name: dimension_valor dimension_valor_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dimension_valor
    ADD CONSTRAINT dimension_valor_pkey PRIMARY KEY (dimension, valor);


--
-- Name: fuente_serie fuente_serie_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_pkey PRIMARY KEY (id);


--
-- Name: fuente_serie fuente_serie_source_id_serie_externa_key; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_source_id_serie_externa_key UNIQUE (source_id, serie_externa);


--
-- Name: indicador_alias indicador_alias_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.indicador_alias
    ADD CONSTRAINT indicador_alias_pkey PRIMARY KEY (codigo_viejo);


--
-- Name: indicador indicador_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.indicador
    ADD CONSTRAINT indicador_pkey PRIMARY KEY (codigo);


--
-- Name: nivel_esquema nivel_esquema_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.nivel_esquema
    ADD CONSTRAINT nivel_esquema_pkey PRIMARY KEY (nivel);


--
-- Name: observacion observacion_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion
    ADD CONSTRAINT observacion_pkey PRIMARY KEY (id);


--
-- Name: observacion_reparto observacion_reparto_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion_reparto
    ADD CONSTRAINT observacion_reparto_pkey PRIMARY KEY (observacion_id);


--
-- Name: observacion observacion_serie_id_nivel_codigo_ine_periodo_key; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion
    ADD CONSTRAINT observacion_serie_id_nivel_codigo_ine_periodo_key UNIQUE NULLS NOT DISTINCT (serie_id, nivel, codigo_ine, periodo);


--
-- Name: preferencia_dato preferencia_dato_pkey; Type: CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.preferencia_dato
    ADD CONSTRAINT preferencia_dato_pkey PRIMARY KEY (indicador, nivel, dimensiones, prioridad);


--
-- Name: campo campo_objeto_id_clave_key; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.campo
    ADD CONSTRAINT campo_objeto_id_clave_key UNIQUE (objeto_id, clave);


--
-- Name: campo campo_pkey; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.campo
    ADD CONSTRAINT campo_pkey PRIMARY KEY (id);


--
-- Name: faceta faceta_objeto_id_clave_key; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.faceta
    ADD CONSTRAINT faceta_objeto_id_clave_key UNIQUE (objeto_id, clave);


--
-- Name: faceta faceta_pkey; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.faceta
    ADD CONSTRAINT faceta_pkey PRIMARY KEY (id);


--
-- Name: objeto objeto_clave_key; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.objeto
    ADD CONSTRAINT objeto_clave_key UNIQUE (clave);


--
-- Name: objeto objeto_pkey; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.objeto
    ADD CONSTRAINT objeto_pkey PRIMARY KEY (id);


--
-- Name: registro registro_entity_id_key; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.registro
    ADD CONSTRAINT registro_entity_id_key UNIQUE (entity_id);


--
-- Name: registro registro_pkey; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.registro
    ADD CONSTRAINT registro_pkey PRIMARY KEY (id);


--
-- Name: tipo_relacion tipo_relacion_clave_key; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.tipo_relacion
    ADD CONSTRAINT tipo_relacion_clave_key UNIQUE (clave);


--
-- Name: tipo_relacion tipo_relacion_pkey; Type: CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.tipo_relacion
    ADD CONSTRAINT tipo_relacion_pkey PRIMARY KEY (id);


--
-- Name: adaptador adaptador_pkey; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.adaptador
    ADD CONSTRAINT adaptador_pkey PRIMARY KEY (source_id);


--
-- Name: comando comando_pkey; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.comando
    ADD CONSTRAINT comando_pkey PRIMARY KEY (clave);


--
-- Name: job_log job_log_pkey; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.job_log
    ADD CONSTRAINT job_log_pkey PRIMARY KEY (id);


--
-- Name: job job_pkey; Type: CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.job
    ADD CONSTRAINT job_pkey PRIMARY KEY (id);


--
-- Name: audit_log audit_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log
    ADD CONSTRAINT audit_log_pkey PRIMARY KEY (id, changed_at);


--
-- Name: audit_log_2024 audit_log_2024_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log_2024
    ADD CONSTRAINT audit_log_2024_pkey PRIMARY KEY (id, changed_at);


--
-- Name: audit_log_2025 audit_log_2025_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log_2025
    ADD CONSTRAINT audit_log_2025_pkey PRIMARY KEY (id, changed_at);


--
-- Name: audit_log_2026 audit_log_2026_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log_2026
    ADD CONSTRAINT audit_log_2026_pkey PRIMARY KEY (id, changed_at);


--
-- Name: audit_log_future audit_log_future_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log_future
    ADD CONSTRAINT audit_log_future_pkey PRIMARY KEY (id, changed_at);


--
-- Name: entities entities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.entities
    ADD CONSTRAINT entities_pkey PRIMARY KEY (id);


--
-- Name: relationships relationships_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.relationships
    ADD CONSTRAINT relationships_pkey PRIMARY KEY (id);


--
-- Name: partido partido_pkey; Type: CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.partido
    ADD CONSTRAINT partido_pkey PRIMARY KEY (id);


--
-- Name: raw_documents raw_documents_pkey; Type: CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_documents
    ADD CONSTRAINT raw_documents_pkey PRIMARY KEY (id);


--
-- Name: raw_documents raw_documents_source_id_document_url_key; Type: CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_documents
    ADD CONSTRAINT raw_documents_source_id_document_url_key UNIQUE (source_id, document_url);


--
-- Name: raw_license_evidence raw_license_evidence_pkey; Type: CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_license_evidence
    ADD CONSTRAINT raw_license_evidence_pkey PRIMARY KEY (id);


--
-- Name: raw_snapshots raw_snapshots_document_id_snapshot_hash_key; Type: CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_snapshots
    ADD CONSTRAINT raw_snapshots_document_id_snapshot_hash_key UNIQUE (document_id, snapshot_hash);


--
-- Name: raw_snapshots raw_snapshots_pkey; Type: CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_snapshots
    ADD CONSTRAINT raw_snapshots_pkey PRIMARY KEY (id);


--
-- Name: raw_sources raw_sources_pkey; Type: CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_sources
    ADD CONSTRAINT raw_sources_pkey PRIMARY KEY (source_id);


--
-- Name: normalization_artifacts normalization_artifacts_pkey; Type: CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalization_artifacts
    ADD CONSTRAINT normalization_artifacts_pkey PRIMARY KEY (id);


--
-- Name: normalization_runs normalization_runs_pkey; Type: CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalization_runs
    ADD CONSTRAINT normalization_runs_pkey PRIMARY KEY (id);


--
-- Name: normalized_records normalized_records_pkey; Type: CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalized_records
    ADD CONSTRAINT normalized_records_pkey PRIMARY KEY (id);


--
-- Name: unmapped_raw_records unmapped_raw_records_pkey; Type: CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.unmapped_raw_records
    ADD CONSTRAINT unmapped_raw_records_pkey PRIMARY KEY (id);


--
-- Name: admin_area admin_area_pkey; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.admin_area
    ADD CONSTRAINT admin_area_pkey PRIMARY KEY (id);


--
-- Name: country_boundary country_boundary_pkey; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country_boundary
    ADD CONSTRAINT country_boundary_pkey PRIMARY KEY (country_id, source_id);


--
-- Name: country country_iso_a2_key; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country
    ADD CONSTRAINT country_iso_a2_key UNIQUE (iso_a2);


--
-- Name: country country_iso_a3_key; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country
    ADD CONSTRAINT country_iso_a3_key UNIQUE (iso_a3);


--
-- Name: country country_pkey; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country
    ADD CONSTRAINT country_pkey PRIMARY KEY (id);


--
-- Name: dataset_unit dataset_unit_pkey; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.dataset_unit
    ADD CONSTRAINT dataset_unit_pkey PRIMARY KEY (id);


--
-- Name: source source_pkey; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.source
    ADD CONSTRAINT source_pkey PRIMARY KEY (source_id);


--
-- Name: subregion subregion_pkey; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.subregion
    ADD CONSTRAINT subregion_pkey PRIMARY KEY (code);


--
-- Name: admin_area uq_admin_area_source; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.admin_area
    ADD CONSTRAINT uq_admin_area_source UNIQUE (source_id, source_code);


--
-- Name: dataset_unit uq_dataset_unit; Type: CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.dataset_unit
    ADD CONSTRAINT uq_dataset_unit UNIQUE NULLS NOT DISTINCT (source_id, iso3, level);


--
-- Name: ix_escenario_active; Type: INDEX; Schema: analysis; Owner: -
--

CREATE INDEX ix_escenario_active ON analysis.escenario USING btree (deleted_at) WHERE (deleted_at IS NULL);


--
-- Name: ix_saved_view_active; Type: INDEX; Schema: analysis; Owner: -
--

CREATE INDEX ix_saved_view_active ON analysis.saved_view USING btree (deleted_at) WHERE (deleted_at IS NULL);


--
-- Name: ix_saved_view_kind; Type: INDEX; Schema: analysis; Owner: -
--

CREATE INDEX ix_saved_view_kind ON analysis.saved_view USING btree (kind) WHERE (deleted_at IS NULL);


--
-- Name: circunscripcion_entidad_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX circunscripcion_entidad_idx ON elections.circunscripcion USING btree (entidad_id);


--
-- Name: eleccion_jurisdiccion_fecha_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX eleccion_jurisdiccion_fecha_idx ON elections.eleccion USING btree (jurisdiccion_id, fecha DESC);


--
-- Name: ix_candidatura_partido; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_candidatura_partido ON elections.candidatura USING btree (eleccion_id, partido_id);


--
-- Name: ix_censo_municipio; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_censo_municipio ON elections.censo_participacion USING btree (eleccion_id, municipio_id) WHERE (municipio_id IS NOT NULL);


--
-- Name: ix_censo_provincia; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_censo_provincia ON elections.censo_participacion USING btree (eleccion_id, provincia_id) WHERE (provincia_id IS NOT NULL);


--
-- Name: ix_eleccion_source; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_eleccion_source ON elections.eleccion USING btree (source_id);


--
-- Name: ix_esc_circ_tipo_fecha; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_esc_circ_tipo_fecha ON elections.escanos_circunscripcion USING btree (eleccion_tipo, valid_from, valid_to);


--
-- Name: ix_espectro_bloque; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_espectro_bloque ON elections.espectro USING btree (bloque_id);


--
-- Name: ix_espectro_vig; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_espectro_vig ON elections.espectro USING btree (valid_from, valid_to);


--
-- Name: ix_partido_canonico; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_partido_canonico ON elections.partido USING btree (canonico_id);


--
-- Name: ix_partido_hist_partido; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_partido_hist_partido ON elections.partido_historia USING btree (partido_id, valid_from DESC);


--
-- Name: ix_partido_hist_vigente; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_partido_hist_vigente ON elections.partido_historia USING btree (partido_id) WHERE (valid_to IS NULL);


--
-- Name: ix_resprov_candidatura; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX ix_resprov_candidatura ON elections.resultado_provincia USING btree (eleccion_id, candidatura_id);


--
-- Name: jurisdiccion_fuente_dominio_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX jurisdiccion_fuente_dominio_idx ON elections.jurisdiccion_fuente USING btree (dominio);


--
-- Name: jurisdiccion_fuente_jurisdiccion_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX jurisdiccion_fuente_jurisdiccion_idx ON elections.jurisdiccion_fuente USING btree (jurisdiccion_id);


--
-- Name: resultado_eleccion_id_candidatura_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_eleccion_id_candidatura_id_idx ON ONLY elections.resultado USING btree (eleccion_id, candidatura_id);


--
-- Name: resultado_default_eleccion_id_candidatura_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_default_eleccion_id_candidatura_id_idx ON elections.resultado_default USING btree (eleccion_id, candidatura_id);


--
-- Name: resultado_eleccion_id_entidad_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_eleccion_id_entidad_id_idx ON ONLY elections.resultado USING btree (eleccion_id, entidad_id);


--
-- Name: resultado_default_eleccion_id_entidad_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_default_eleccion_id_entidad_id_idx ON elections.resultado_default USING btree (eleccion_id, entidad_id);


--
-- Name: resultado_mesa_eleccion_id_candidatura_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_mesa_eleccion_id_candidatura_id_idx ON ONLY elections.resultado_mesa USING btree (eleccion_id, candidatura_id);


--
-- Name: resultado_mesa_default_eleccion_id_candidatura_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_mesa_default_eleccion_id_candidatura_id_idx ON elections.resultado_mesa_default USING btree (eleccion_id, candidatura_id);


--
-- Name: resultado_municipio_eleccion_id_candidatura_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_municipio_eleccion_id_candidatura_id_idx ON ONLY elections.resultado_municipio USING btree (eleccion_id, candidatura_id);


--
-- Name: resultado_municipio_default_eleccion_id_candidatura_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_municipio_default_eleccion_id_candidatura_id_idx ON elections.resultado_municipio_default USING btree (eleccion_id, candidatura_id);


--
-- Name: resultado_municipio_generales_20_eleccion_id_candidatura_id_idx; Type: INDEX; Schema: elections; Owner: -
--

CREATE INDEX resultado_municipio_generales_20_eleccion_id_candidatura_id_idx ON elections.resultado_municipio_generales_20230723 USING btree (eleccion_id, candidatura_id);


--
-- Name: uq_candidatura_nacional; Type: INDEX; Schema: elections; Owner: -
--

CREATE UNIQUE INDEX uq_candidatura_nacional ON elections.candidatura USING btree (eleccion_id, partido_id, ambito_tipo) WHERE (ambito_ref_id IS NULL);


--
-- Name: ux_partido_sigla_jurisdiccion; Type: INDEX; Schema: elections; Owner: -
--

CREATE UNIQUE INDEX ux_partido_sigla_jurisdiccion ON elections.partido USING btree (sigla, COALESCE(jurisdiccion_id, ''::text));


--
-- Name: asentamiento_mapa_codigo; Type: INDEX; Schema: geo; Owner: -
--

CREATE UNIQUE INDEX asentamiento_mapa_codigo ON geo.asentamiento_mapa USING btree (codigo);


--
-- Name: asentamiento_mapa_geom; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX asentamiento_mapa_geom ON geo.asentamiento_mapa USING gist (geom);


--
-- Name: asentamiento_mapa_pk; Type: INDEX; Schema: geo; Owner: -
--

CREATE UNIQUE INDEX asentamiento_mapa_pk ON geo.asentamiento_mapa USING btree (entidad_id);


--
-- Name: asentamiento_mapa_rango; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX asentamiento_mapa_rango ON geo.asentamiento_mapa USING btree (rango, poblacion_ref DESC NULLS LAST);


--
-- Name: asentamiento_mapa_vigencia; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX asentamiento_mapa_vigencia ON geo.asentamiento_mapa USING gist (vigencia);


--
-- Name: gix_seccion_geom; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX gix_seccion_geom ON geo.seccion_censal USING gist (geom);


--
-- Name: ix_asentamiento_dibujable; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_asentamiento_dibujable ON geo.asentamiento USING btree (entidad_id) WHERE dibujable;


--
-- Name: ix_ca_geom; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_ca_geom ON geo.comunidad_autonoma USING gist (geom);


--
-- Name: ix_entidad_cambio_entidad; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_cambio_entidad ON geo.entidad_cambio USING btree (entidad_id, id DESC);


--
-- Name: ix_entidad_codigo_lookup; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_codigo_lookup ON geo.entidad_codigo USING btree (esquema, codigo);


--
-- Name: ix_entidad_nombre_entidad; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_nombre_entidad ON geo.entidad_nombre USING btree (entidad_id);


--
-- Name: ix_entidad_nombre_nombre_trgm; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_nombre_nombre_trgm ON geo.entidad_nombre USING gin (geo.plegar(nombre) public.gin_trgm_ops);


--
-- Name: ix_entidad_nombre_plegado_trgm; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_nombre_plegado_trgm ON geo.entidad USING gin (geo.plegar(nombre) public.gin_trgm_ops);


--
-- Name: ix_entidad_nombre_trgm; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_nombre_trgm ON geo.entidad USING gin (nombre public.gin_trgm_ops);


--
-- Name: ix_entidad_nombre_vigencia; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_nombre_vigencia ON geo.entidad_nombre USING gist (vigencia);


--
-- Name: ix_entidad_poblacion_municipio; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_poblacion_municipio ON geo.entidad_poblacion USING btree (municipio_id);


--
-- Name: ix_entidad_poblacion_tipo; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_poblacion_tipo ON geo.entidad_poblacion USING btree (tipo);


--
-- Name: ix_entidad_tipo; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_tipo ON geo.entidad USING btree (tipo);


--
-- Name: ix_entidad_vigencia; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_entidad_vigencia ON geo.entidad USING gist (vigencia);


--
-- Name: ix_frontera_entidad; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_frontera_entidad ON geo.entidad_frontera USING btree (entidad_id, fuente_id);


--
-- Name: ix_frontera_vigencia; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_frontera_vigencia ON geo.entidad_frontera USING gist (vigencia);


--
-- Name: ix_jerarquia_hijo; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_jerarquia_hijo ON geo.entidad_jerarquia USING btree (hijo_id, tipo);


--
-- Name: ix_jerarquia_padre; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_jerarquia_padre ON geo.entidad_jerarquia USING btree (padre_id, tipo, fuente_id);


--
-- Name: ix_mesa_seccion; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_mesa_seccion ON geo.mesa_electoral USING btree (seccion_id);


--
-- Name: ix_municipio_geom; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_municipio_geom ON geo.municipio USING gist (geom);


--
-- Name: ix_municipio_nombre; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_municipio_nombre ON geo.municipio USING btree (lower(nombre));


--
-- Name: ix_municipio_provincia; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_municipio_provincia ON geo.municipio USING btree (provincia_id);


--
-- Name: ix_nuts_region_ubicacion; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_nuts_region_ubicacion ON geo.nuts_region USING btree (nivel, codigo_ine);


--
-- Name: ix_provincia_ca; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_provincia_ca ON geo.provincia USING btree (ca_id);


--
-- Name: ix_provincia_geom; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_provincia_geom ON geo.provincia USING gist (geom);


--
-- Name: ix_provincia_nombre; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_provincia_nombre ON geo.provincia USING btree (lower(nombre));


--
-- Name: ix_seccion_municipio; Type: INDEX; Schema: geo; Owner: -
--

CREATE INDEX ix_seccion_municipio ON geo.seccion_censal USING btree (municipio_id);


--
-- Name: ix_assertion_source; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_assertion_source ON hist.assertion USING btree (source_id);


--
-- Name: ix_cobertura_anual_anio; Type: INDEX; Schema: hist; Owner: -
--

CREATE UNIQUE INDEX ix_cobertura_anual_anio ON hist.cobertura_anual USING btree (anio);


--
-- Name: ix_entity_code_entity; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_entity_code_entity ON hist.entity_code USING btree (entity_id);


--
-- Name: ix_entity_code_lookup; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_entity_code_lookup ON hist.entity_code USING btree (scheme, code);


--
-- Name: ix_entity_code_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_entity_code_possible ON hist.entity_code USING gist (possible);


--
-- Name: ix_event_kind; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_event_kind ON hist.event USING btree (event_kind);


--
-- Name: ix_event_participant_rev; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_event_participant_rev ON hist.event_participant USING btree (participant_id);


--
-- Name: ix_event_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_event_possible ON hist.event USING gist (possible);


--
-- Name: ix_interp_assertion_rev; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_interp_assertion_rev ON hist.interpretation_assertion USING btree (assertion_id);


--
-- Name: ix_name_entity; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_name_entity ON hist.entity_name USING btree (entity_id);


--
-- Name: ix_name_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_name_possible ON hist.entity_name USING gist (possible);


--
-- Name: ix_name_trgm; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_name_trgm ON hist.entity_name USING gin (name public.gin_trgm_ops);


--
-- Name: ix_polity_kind; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_polity_kind ON hist.polity USING btree (polity_kind);


--
-- Name: ix_polity_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_polity_possible ON hist.polity USING gist (possible);


--
-- Name: ix_relation_object; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_relation_object ON hist.relation USING btree (object_id, relation_type);


--
-- Name: ix_relation_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_relation_possible ON hist.relation USING gist (possible);


--
-- Name: ix_relation_subject; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_relation_subject ON hist.relation USING btree (subject_id, relation_type);


--
-- Name: ix_reparto_area_pais; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_reparto_area_pais ON hist.reparto_area USING btree (pais_entidad_id);


--
-- Name: ix_reparto_peso_destino; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_reparto_peso_destino ON hist.reparto_peso USING btree (destino_entidad_id, anio);


--
-- Name: ix_reparto_solape_b; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_reparto_solape_b ON hist.reparto_solape USING btree (shape_b);


--
-- Name: ix_shape_geom; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_shape_geom ON hist.territory_shape USING gist (geom_core);


--
-- Name: ix_shape_geom_time; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_shape_geom_time ON hist.territory_shape USING gist (geom_core, possible);


--
-- Name: INDEX ix_shape_geom_time; Type: COMMENT; Schema: hist; Owner: -
--

COMMENT ON INDEX hist.ix_shape_geom_time IS 'Indice combinado espacio-tiempo para la consulta estrella: quien controlaba ESTE punto en TAL fecha.';


--
-- Name: ix_shape_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_shape_possible ON hist.territory_shape USING gist (possible);


--
-- Name: ix_shape_src_ref; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_shape_src_ref ON hist.territory_shape USING btree (src_ref);


--
-- Name: ix_shape_territory; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_shape_territory ON hist.territory_shape USING btree (territory_id);


--
-- Name: ix_succession_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_succession_possible ON hist.succession USING gist (possible);


--
-- Name: ix_succession_pred; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_succession_pred ON hist.succession USING btree (predecessor_id);


--
-- Name: ix_succession_succ; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_succession_succ ON hist.succession USING btree (successor_id);


--
-- Name: ix_tenure_person; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_tenure_person ON hist.tenure USING btree (person_id);


--
-- Name: ix_tenure_polity_role; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_tenure_polity_role ON hist.tenure USING btree (polity_id, role);


--
-- Name: ix_tenure_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_tenure_possible ON hist.tenure USING gist (possible);


--
-- Name: ix_tie_possible; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_tie_possible ON hist.tie USING gist (possible);


--
-- Name: ix_tie_subject; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_tie_subject ON hist.tie USING btree (subject_id, tie_type);


--
-- Name: ix_tie_terr_time; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_tie_terr_time ON hist.tie USING gist (territory_id, possible);


--
-- Name: ix_tie_territory; Type: INDEX; Schema: hist; Owner: -
--

CREATE INDEX ix_tie_territory ON hist.tie USING btree (territory_id, tie_type);


--
-- Name: ux_interpretation_default; Type: INDEX; Schema: hist; Owner: -
--

CREATE UNIQUE INDEX ux_interpretation_default ON hist.interpretation USING btree ((true)) WHERE is_default;


--
-- Name: catalogo_cobertura_ind_nivel; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX catalogo_cobertura_ind_nivel ON indicadores.catalogo_cobertura USING btree (indicador, nivel);


--
-- Name: catalogo_cobertura_pk; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE UNIQUE INDEX catalogo_cobertura_pk ON indicadores.catalogo_cobertura USING btree (indicador, metadata, dimensiones, nivel, source_id);


--
-- Name: catalogo_serie_nivel_pk; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE UNIQUE INDEX catalogo_serie_nivel_pk ON indicadores.catalogo_serie_nivel USING btree (serie_id, nivel);


--
-- Name: catalogo_variante_nivel; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX catalogo_variante_nivel ON indicadores.catalogo_variante USING btree (nivel);


--
-- Name: catalogo_variante_pk; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE UNIQUE INDEX catalogo_variante_pk ON indicadores.catalogo_variante USING btree (indicador, metadata, dimensiones, nivel);


--
-- Name: ix_catalogo_entidad_serie_serie; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_catalogo_entidad_serie_serie ON indicadores.catalogo_entidad_serie USING btree (serie_id);


--
-- Name: ix_dataset_version_dataset; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_dataset_version_dataset ON indicadores.dataset_version USING btree (dataset);


--
-- Name: ix_fuente_serie_dimensiones; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_fuente_serie_dimensiones ON indicadores.fuente_serie USING gin (dimensiones jsonb_path_ops);


--
-- Name: ix_fuente_serie_indicador_nivel; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_fuente_serie_indicador_nivel ON indicadores.fuente_serie USING btree (indicador, nivel);


--
-- Name: ix_fuente_serie_source; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_fuente_serie_source ON indicadores.fuente_serie USING btree (source_id);


--
-- Name: ix_observacion_entidad; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_observacion_entidad ON indicadores.observacion USING btree (entidad_id, serie_id, anyo);


--
-- Name: ix_observacion_serie_fecha; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_observacion_serie_fecha ON indicadores.observacion USING btree (serie_id, fecha);


--
-- Name: ix_observacion_snapshot; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_observacion_snapshot ON indicadores.observacion USING btree (snapshot_id);


--
-- Name: ix_observacion_territorio; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE INDEX ix_observacion_territorio ON indicadores.observacion USING btree (nivel, codigo_ine, periodo);


--
-- Name: ux_catalogo_entidad_serie; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE UNIQUE INDEX ux_catalogo_entidad_serie ON indicadores.catalogo_entidad_serie USING btree (entidad_id, serie_id);


--
-- Name: ux_dataset_version_vigente; Type: INDEX; Schema: indicadores; Owner: -
--

CREATE UNIQUE INDEX ux_dataset_version_vigente ON indicadores.dataset_version USING btree (dataset) WHERE (estado = 'vigente'::text);


--
-- Name: ix_campo_objeto; Type: INDEX; Schema: meta; Owner: -
--

CREATE INDEX ix_campo_objeto ON meta.campo USING btree (objeto_id, orden) WHERE activo;


--
-- Name: ix_objeto_grupo; Type: INDEX; Schema: meta; Owner: -
--

CREATE INDEX ix_objeto_grupo ON meta.objeto USING btree (grupo, orden) WHERE activo;


--
-- Name: ix_registro_objeto; Type: INDEX; Schema: meta; Owner: -
--

CREATE INDEX ix_registro_objeto ON meta.registro USING btree (objeto_id, id) WHERE (deleted_at IS NULL);


--
-- Name: ix_registro_valores; Type: INDEX; Schema: meta; Owner: -
--

CREATE INDEX ix_registro_valores ON meta.registro USING gin (valores jsonb_path_ops);


--
-- Name: ux_campo_columna; Type: INDEX; Schema: meta; Owner: -
--

CREATE UNIQUE INDEX ux_campo_columna ON meta.campo USING btree (objeto_id, columna_fisica) WHERE (columna_fisica IS NOT NULL);


--
-- Name: ux_objeto_entity_type; Type: INDEX; Schema: meta; Owner: -
--

CREATE UNIQUE INDEX ux_objeto_entity_type ON meta.objeto USING btree (entity_type) WHERE (entity_type IS NOT NULL);


--
-- Name: ux_objeto_tabla; Type: INDEX; Schema: meta; Owner: -
--

CREATE UNIQUE INDEX ux_objeto_tabla ON meta.objeto USING btree (esquema_fisico, tabla_fisica) WHERE (clase = 'mapeado'::text);


--
-- Name: ux_registro_clave; Type: INDEX; Schema: meta; Owner: -
--

CREATE UNIQUE INDEX ux_registro_clave ON meta.registro USING btree (objeto_id, clave_natural) WHERE ((clave_natural IS NOT NULL) AND (deleted_at IS NULL));


--
-- Name: ix_job_activos; Type: INDEX; Schema: ops; Owner: -
--

CREATE INDEX ix_job_activos ON ops.job USING btree (heartbeat_en) WHERE (estado = ANY (ARRAY['claimed'::text, 'running'::text]));


--
-- Name: ix_job_cola; Type: INDEX; Schema: ops; Owner: -
--

CREATE INDEX ix_job_cola ON ops.job USING btree (prioridad, creado_en) WHERE (estado = 'queued'::text);


--
-- Name: ix_job_comando; Type: INDEX; Schema: ops; Owner: -
--

CREATE INDEX ix_job_comando ON ops.job USING btree (comando, creado_en DESC);


--
-- Name: ix_job_log_cursor; Type: INDEX; Schema: ops; Owner: -
--

CREATE INDEX ix_job_log_cursor ON ops.job_log USING btree (job_id, id);


--
-- Name: ix_job_recientes; Type: INDEX; Schema: ops; Owner: -
--

CREATE INDEX ix_job_recientes ON ops.job USING btree (creado_en DESC);


--
-- Name: ux_job_dedupe; Type: INDEX; Schema: ops; Owner: -
--

CREATE UNIQUE INDEX ux_job_dedupe ON ops.job USING btree (dedupe_key) WHERE ((dedupe_key IS NOT NULL) AND (estado = ANY (ARRAY['queued'::text, 'claimed'::text, 'running'::text])));


--
-- Name: audit_log_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_changed_at_idx ON ONLY public.audit_log USING btree (changed_at DESC);


--
-- Name: audit_log_2024_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2024_changed_at_idx ON public.audit_log_2024 USING btree (changed_at DESC);


--
-- Name: audit_log_entity_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_entity_id_idx ON ONLY public.audit_log USING btree (entity_id) WHERE (entity_id IS NOT NULL);


--
-- Name: audit_log_2024_entity_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2024_entity_id_idx ON public.audit_log_2024 USING btree (entity_id) WHERE (entity_id IS NOT NULL);


--
-- Name: audit_log_table_name_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_table_name_changed_at_idx ON ONLY public.audit_log USING btree (table_name, changed_at DESC);


--
-- Name: audit_log_2024_table_name_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2024_table_name_changed_at_idx ON public.audit_log_2024 USING btree (table_name, changed_at DESC);


--
-- Name: audit_log_2025_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2025_changed_at_idx ON public.audit_log_2025 USING btree (changed_at DESC);


--
-- Name: audit_log_2025_entity_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2025_entity_id_idx ON public.audit_log_2025 USING btree (entity_id) WHERE (entity_id IS NOT NULL);


--
-- Name: audit_log_2025_table_name_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2025_table_name_changed_at_idx ON public.audit_log_2025 USING btree (table_name, changed_at DESC);


--
-- Name: audit_log_2026_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2026_changed_at_idx ON public.audit_log_2026 USING btree (changed_at DESC);


--
-- Name: audit_log_2026_entity_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2026_entity_id_idx ON public.audit_log_2026 USING btree (entity_id) WHERE (entity_id IS NOT NULL);


--
-- Name: audit_log_2026_table_name_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_2026_table_name_changed_at_idx ON public.audit_log_2026 USING btree (table_name, changed_at DESC);


--
-- Name: audit_log_future_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_future_changed_at_idx ON public.audit_log_future USING btree (changed_at DESC);


--
-- Name: audit_log_future_entity_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_future_entity_id_idx ON public.audit_log_future USING btree (entity_id) WHERE (entity_id IS NOT NULL);


--
-- Name: audit_log_future_table_name_changed_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX audit_log_future_table_name_changed_at_idx ON public.audit_log_future USING btree (table_name, changed_at DESC);


--
-- Name: ix_entities_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_entities_active ON public.entities USING btree (deleted_at) WHERE (deleted_at IS NULL);


--
-- Name: ix_entities_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_entities_type ON public.entities USING btree (entity_type);


--
-- Name: ix_rel_from; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_rel_from ON public.relationships USING btree (from_entity_id, rel_type);


--
-- Name: ix_rel_to; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_rel_to ON public.relationships USING btree (to_entity_id, rel_type);


--
-- Name: ix_rel_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_rel_type ON public.relationships USING btree (rel_type, valid_from, valid_to);


--
-- Name: ix_raw_documents_source; Type: INDEX; Schema: raw; Owner: -
--

CREATE INDEX ix_raw_documents_source ON raw.raw_documents USING btree (source_id, created_at DESC);


--
-- Name: ix_raw_license_evidence_source; Type: INDEX; Schema: raw; Owner: -
--

CREATE INDEX ix_raw_license_evidence_source ON raw.raw_license_evidence USING btree (source_id, observed_at DESC);


--
-- Name: ix_raw_snapshots_document_fetched; Type: INDEX; Schema: raw; Owner: -
--

CREATE INDEX ix_raw_snapshots_document_fetched ON raw.raw_snapshots USING btree (document_id, fetched_at DESC);


--
-- Name: ix_raw_snapshots_hash; Type: INDEX; Schema: raw; Owner: -
--

CREATE INDEX ix_raw_snapshots_hash ON raw.raw_snapshots USING btree (snapshot_hash);


--
-- Name: ix_raw_sources_estado; Type: INDEX; Schema: raw; Owner: -
--

CREATE INDEX ix_raw_sources_estado ON raw.raw_sources USING btree (ingestion_status, priority);


--
-- Name: ix_raw_sources_status_priority; Type: INDEX; Schema: raw; Owner: -
--

CREATE INDEX ix_raw_sources_status_priority ON raw.raw_sources USING btree (ingestion_status, priority, source_id);


--
-- Name: ix_normalization_artifacts_run; Type: INDEX; Schema: staging; Owner: -
--

CREATE INDEX ix_normalization_artifacts_run ON staging.normalization_artifacts USING btree (run_id, artifact_kind);


--
-- Name: ix_normalization_runs_snapshot; Type: INDEX; Schema: staging; Owner: -
--

CREATE INDEX ix_normalization_runs_snapshot ON staging.normalization_runs USING btree (snapshot_id, started_at DESC);


--
-- Name: ix_normalization_runs_status; Type: INDEX; Schema: staging; Owner: -
--

CREATE INDEX ix_normalization_runs_status ON staging.normalization_runs USING btree (status, started_at DESC);


--
-- Name: ix_normalized_records_target; Type: INDEX; Schema: staging; Owner: -
--

CREATE INDEX ix_normalized_records_target ON staging.normalized_records USING btree (canonical_schema, canonical_table, canonical_key);


--
-- Name: ix_normalized_records_trace; Type: INDEX; Schema: staging; Owner: -
--

CREATE INDEX ix_normalized_records_trace ON staging.normalized_records USING btree (source_id, snapshot_id, run_id);


--
-- Name: ix_runs_job; Type: INDEX; Schema: staging; Owner: -
--

CREATE INDEX ix_runs_job ON staging.normalization_runs USING btree (job_id) WHERE (job_id IS NOT NULL);


--
-- Name: ix_runs_source_started; Type: INDEX; Schema: staging; Owner: -
--

CREATE INDEX ix_runs_source_started ON staging.normalization_runs USING btree (source_id, started_at DESC);


--
-- Name: ix_unmapped_raw_records_review; Type: INDEX; Schema: staging; Owner: -
--

CREATE INDEX ix_unmapped_raw_records_review ON staging.unmapped_raw_records USING btree (reviewed, source_id, created_at DESC);


--
-- Name: ix_admin_area_country_lvl; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_admin_area_country_lvl ON world.admin_area USING btree (country_id, level);


--
-- Name: ix_admin_area_geom; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_admin_area_geom ON world.admin_area USING gist (geom);


--
-- Name: ix_admin_area_geom_simpl; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_admin_area_geom_simpl ON world.admin_area USING gist (geom_simplificada) WHERE (geom_simplificada IS NOT NULL);


--
-- Name: ix_admin_area_parent; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_admin_area_parent ON world.admin_area USING btree (parent_id);


--
-- Name: ix_admin_area_source_lvl; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_admin_area_source_lvl ON world.admin_area USING btree (source_id, level);


--
-- Name: ix_admin_area_unit; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_admin_area_unit ON world.admin_area USING btree (dataset_unit_id);


--
-- Name: ix_country_boundary_geom; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_country_boundary_geom ON world.country_boundary USING gist (geom);


--
-- Name: ix_country_boundary_source; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_country_boundary_source ON world.country_boundary USING btree (source_id);


--
-- Name: ix_country_boundary_unit; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_country_boundary_unit ON world.country_boundary USING btree (dataset_unit_id);


--
-- Name: ix_country_subregion; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_country_subregion ON world.country USING btree (subregion_code);


--
-- Name: ix_dataset_unit_class; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_dataset_unit_class ON world.dataset_unit USING btree (license_class);


--
-- Name: ix_dataset_unit_iso3; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_dataset_unit_iso3 ON world.dataset_unit USING btree (iso3);


--
-- Name: ix_dataset_unit_source; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_dataset_unit_source ON world.dataset_unit USING btree (source_id, level);


--
-- Name: ix_dataset_unit_status; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_dataset_unit_status ON world.dataset_unit USING btree (status);


--
-- Name: ix_subregion_boundary_geom; Type: INDEX; Schema: world; Owner: -
--

CREATE INDEX ix_subregion_boundary_geom ON world.subregion_boundary USING gist (geom_simple);


--
-- Name: uq_subregion_boundary; Type: INDEX; Schema: world; Owner: -
--

CREATE UNIQUE INDEX uq_subregion_boundary ON world.subregion_boundary USING btree (subregion_code, source_id);


--
-- Name: censo_mesa_default_pkey; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.censo_mesa_pkey ATTACH PARTITION elections.censo_mesa_default_pkey;


--
-- Name: resultado_default_eleccion_id_candidatura_id_idx; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_eleccion_id_candidatura_id_idx ATTACH PARTITION elections.resultado_default_eleccion_id_candidatura_id_idx;


--
-- Name: resultado_default_eleccion_id_entidad_id_idx; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_eleccion_id_entidad_id_idx ATTACH PARTITION elections.resultado_default_eleccion_id_entidad_id_idx;


--
-- Name: resultado_default_pkey; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_pkey ATTACH PARTITION elections.resultado_default_pkey;


--
-- Name: resultado_mesa_default_eleccion_id_candidatura_id_idx; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_mesa_eleccion_id_candidatura_id_idx ATTACH PARTITION elections.resultado_mesa_default_eleccion_id_candidatura_id_idx;


--
-- Name: resultado_mesa_default_pkey; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_mesa_pkey ATTACH PARTITION elections.resultado_mesa_default_pkey;


--
-- Name: resultado_municipio_default_eleccion_id_candidatura_id_idx; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_municipio_eleccion_id_candidatura_id_idx ATTACH PARTITION elections.resultado_municipio_default_eleccion_id_candidatura_id_idx;


--
-- Name: resultado_municipio_default_pkey; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_municipio_pkey1 ATTACH PARTITION elections.resultado_municipio_default_pkey;


--
-- Name: resultado_municipio_generales_20230723_pkey; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_municipio_pkey1 ATTACH PARTITION elections.resultado_municipio_generales_20230723_pkey;


--
-- Name: resultado_municipio_generales_20_eleccion_id_candidatura_id_idx; Type: INDEX ATTACH; Schema: elections; Owner: -
--

ALTER INDEX elections.resultado_municipio_eleccion_id_candidatura_id_idx ATTACH PARTITION elections.resultado_municipio_generales_20_eleccion_id_candidatura_id_idx;


--
-- Name: audit_log_2024_changed_at_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_changed_at_idx ATTACH PARTITION public.audit_log_2024_changed_at_idx;


--
-- Name: audit_log_2024_entity_id_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_entity_id_idx ATTACH PARTITION public.audit_log_2024_entity_id_idx;


--
-- Name: audit_log_2024_pkey; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_pkey ATTACH PARTITION public.audit_log_2024_pkey;


--
-- Name: audit_log_2024_table_name_changed_at_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_table_name_changed_at_idx ATTACH PARTITION public.audit_log_2024_table_name_changed_at_idx;


--
-- Name: audit_log_2025_changed_at_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_changed_at_idx ATTACH PARTITION public.audit_log_2025_changed_at_idx;


--
-- Name: audit_log_2025_entity_id_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_entity_id_idx ATTACH PARTITION public.audit_log_2025_entity_id_idx;


--
-- Name: audit_log_2025_pkey; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_pkey ATTACH PARTITION public.audit_log_2025_pkey;


--
-- Name: audit_log_2025_table_name_changed_at_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_table_name_changed_at_idx ATTACH PARTITION public.audit_log_2025_table_name_changed_at_idx;


--
-- Name: audit_log_2026_changed_at_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_changed_at_idx ATTACH PARTITION public.audit_log_2026_changed_at_idx;


--
-- Name: audit_log_2026_entity_id_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_entity_id_idx ATTACH PARTITION public.audit_log_2026_entity_id_idx;


--
-- Name: audit_log_2026_pkey; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_pkey ATTACH PARTITION public.audit_log_2026_pkey;


--
-- Name: audit_log_2026_table_name_changed_at_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_table_name_changed_at_idx ATTACH PARTITION public.audit_log_2026_table_name_changed_at_idx;


--
-- Name: audit_log_future_changed_at_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_changed_at_idx ATTACH PARTITION public.audit_log_future_changed_at_idx;


--
-- Name: audit_log_future_entity_id_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_entity_id_idx ATTACH PARTITION public.audit_log_future_entity_id_idx;


--
-- Name: audit_log_future_pkey; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_pkey ATTACH PARTITION public.audit_log_future_pkey;


--
-- Name: audit_log_future_table_name_changed_at_idx; Type: INDEX ATTACH; Schema: public; Owner: -
--

ALTER INDEX public.audit_log_table_name_changed_at_idx ATTACH PARTITION public.audit_log_future_table_name_changed_at_idx;


--
-- Name: escenario trg_escenario_entity; Type: TRIGGER; Schema: analysis; Owner: -
--

CREATE TRIGGER trg_escenario_entity BEFORE INSERT ON analysis.escenario FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('escenario');


--
-- Name: saved_view trg_saved_view_entity; Type: TRIGGER; Schema: analysis; Owner: -
--

CREATE TRIGGER trg_saved_view_entity BEFORE INSERT ON analysis.saved_view FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('saved_view');


--
-- Name: eleccion audit_eleccion; Type: TRIGGER; Schema: elections; Owner: -
--

CREATE TRIGGER audit_eleccion AFTER INSERT OR DELETE OR UPDATE ON elections.eleccion FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: partido audit_partido; Type: TRIGGER; Schema: elections; Owner: -
--

CREATE TRIGGER audit_partido AFTER INSERT OR DELETE OR UPDATE ON elections.partido FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: resultado_municipio audit_resultado_municipio; Type: TRIGGER; Schema: elections; Owner: -
--

CREATE TRIGGER audit_resultado_municipio AFTER DELETE ON elections.resultado_municipio FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: resultado_provincia audit_resultado_provincia; Type: TRIGGER; Schema: elections; Owner: -
--

CREATE TRIGGER audit_resultado_provincia AFTER DELETE ON elections.resultado_provincia FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: eleccion trg_eleccion_entity; Type: TRIGGER; Schema: elections; Owner: -
--

CREATE TRIGGER trg_eleccion_entity BEFORE INSERT ON elections.eleccion FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('eleccion');


--
-- Name: partido trg_partido_entity; Type: TRIGGER; Schema: elections; Owner: -
--

CREATE TRIGGER trg_partido_entity BEFORE INSERT ON elections.partido FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('partido');


--
-- Name: partido trg_partido_historia; Type: TRIGGER; Schema: elections; Owner: -
--

CREATE TRIGGER trg_partido_historia AFTER UPDATE OF nombre, color_hex ON elections.partido FOR EACH ROW EXECUTE FUNCTION public.partido_historia_track();


--
-- Name: comunidad_autonoma audit_geo_ca; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER audit_geo_ca AFTER INSERT OR DELETE OR UPDATE ON geo.comunidad_autonoma FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: provincia audit_geo_provincia; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER audit_geo_provincia AFTER INSERT OR DELETE OR UPDATE ON geo.provincia FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: barrio trg_barrio_entity; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_barrio_entity BEFORE INSERT ON geo.barrio FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('barrio');


--
-- Name: comunidad_autonoma trg_ca_entity; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_ca_entity BEFORE INSERT ON geo.comunidad_autonoma FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('ca');


--
-- Name: entidad_frontera trg_entidad_frontera_medidas; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_entidad_frontera_medidas BEFORE INSERT OR UPDATE OF geom, geom_simple ON geo.entidad_frontera FOR EACH ROW EXECUTE FUNCTION geo.entidad_frontera_medidas();


--
-- Name: mesa_electoral trg_mesa_entity; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_mesa_entity BEFORE INSERT ON geo.mesa_electoral FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('mesa');


--
-- Name: municipio trg_municipio_entity; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_municipio_entity BEFORE INSERT ON geo.municipio FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('municipio');


--
-- Name: nacion trg_nacion_entity; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_nacion_entity BEFORE INSERT ON geo.nacion FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('nacion');


--
-- Name: provincia trg_provincia_entity; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_provincia_entity BEFORE INSERT ON geo.provincia FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('provincia');


--
-- Name: seccion_censal trg_seccion_entity; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_seccion_entity BEFORE INSERT ON geo.seccion_censal FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('seccion');


--
-- Name: supranacional trg_supranacional_entity; Type: TRIGGER; Schema: geo; Owner: -
--

CREATE TRIGGER trg_supranacional_entity BEFORE INSERT ON geo.supranacional FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register('supranacional');


--
-- Name: relation tg_relation_valida; Type: TRIGGER; Schema: hist; Owner: -
--

CREATE TRIGGER tg_relation_valida BEFORE INSERT OR UPDATE OF relation_type, subject_id, object_id ON hist.relation FOR EACH ROW EXECUTE FUNCTION hist.relation_valida();


--
-- Name: fuente_serie trg_fuente_serie_dimensiones; Type: TRIGGER; Schema: indicadores; Owner: -
--

CREATE TRIGGER trg_fuente_serie_dimensiones BEFORE INSERT OR UPDATE OF dimensiones ON indicadores.fuente_serie FOR EACH ROW EXECUTE FUNCTION indicadores.validar_dimensiones();


--
-- Name: indicador trg_indicador_expresion_defecto; Type: TRIGGER; Schema: indicadores; Owner: -
--

CREATE TRIGGER trg_indicador_expresion_defecto BEFORE INSERT OR UPDATE OF expresion_defecto ON indicadores.indicador FOR EACH ROW EXECUTE FUNCTION indicadores.validar_expresion_defecto();


--
-- Name: observacion trg_observacion_codigo_legado; Type: TRIGGER; Schema: indicadores; Owner: -
--

CREATE TRIGGER trg_observacion_codigo_legado BEFORE INSERT OR UPDATE OF nivel, codigo_ine ON indicadores.observacion FOR EACH ROW EXECUTE FUNCTION indicadores.observacion_codigo_legado();


--
-- Name: observacion trg_observacion_entidad; Type: TRIGGER; Schema: indicadores; Owner: -
--

CREATE TRIGGER trg_observacion_entidad BEFORE INSERT OR UPDATE OF nivel, codigo_ine ON indicadores.observacion FOR EACH ROW EXECUTE FUNCTION indicadores.observacion_resolver_entidad();


--
-- Name: campo audit_meta_campo; Type: TRIGGER; Schema: meta; Owner: -
--

CREATE TRIGGER audit_meta_campo AFTER INSERT OR DELETE OR UPDATE ON meta.campo FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: objeto audit_meta_objeto; Type: TRIGGER; Schema: meta; Owner: -
--

CREATE TRIGGER audit_meta_objeto AFTER INSERT OR DELETE OR UPDATE ON meta.objeto FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: registro audit_meta_registro; Type: TRIGGER; Schema: meta; Owner: -
--

CREATE TRIGGER audit_meta_registro AFTER INSERT OR DELETE OR UPDATE ON meta.registro FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: tipo_relacion audit_meta_tipo_relacion; Type: TRIGGER; Schema: meta; Owner: -
--

CREATE TRIGGER audit_meta_tipo_relacion AFTER INSERT OR DELETE OR UPDATE ON meta.tipo_relacion FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: registro trg_registro_entity; Type: TRIGGER; Schema: meta; Owner: -
--

CREATE TRIGGER trg_registro_entity BEFORE INSERT ON meta.registro FOR EACH ROW EXECUTE FUNCTION meta.registro_auto_register();


--
-- Name: relationships audit_relationships; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER audit_relationships AFTER INSERT OR DELETE OR UPDATE ON public.relationships FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();


--
-- Name: escenario escenario_entity_id_fkey; Type: FK CONSTRAINT; Schema: analysis; Owner: -
--

ALTER TABLE ONLY analysis.escenario
    ADD CONSTRAINT escenario_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: escenario_version escenario_version_escenario_id_fkey; Type: FK CONSTRAINT; Schema: analysis; Owner: -
--

ALTER TABLE ONLY analysis.escenario_version
    ADD CONSTRAINT escenario_version_escenario_id_fkey FOREIGN KEY (escenario_id) REFERENCES analysis.escenario(id) ON DELETE CASCADE;


--
-- Name: saved_view saved_view_entity_id_fkey; Type: FK CONSTRAINT; Schema: analysis; Owner: -
--

ALTER TABLE ONLY analysis.saved_view
    ADD CONSTRAINT saved_view_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: candidatura candidatura_eleccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.candidatura
    ADD CONSTRAINT candidatura_eleccion_id_fkey FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE;


--
-- Name: candidatura candidatura_partido_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.candidatura
    ADD CONSTRAINT candidatura_partido_id_fkey FOREIGN KEY (partido_id) REFERENCES elections.partido(id);


--
-- Name: censo_mesa censo_mesa_eleccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.censo_mesa
    ADD CONSTRAINT censo_mesa_eleccion_id_fkey FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE;


--
-- Name: censo_mesa censo_mesa_mesa_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.censo_mesa
    ADD CONSTRAINT censo_mesa_mesa_id_fkey FOREIGN KEY (mesa_id) REFERENCES geo.mesa_electoral(id);


--
-- Name: censo_participacion censo_participacion_eleccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.censo_participacion
    ADD CONSTRAINT censo_participacion_eleccion_id_fkey FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE;


--
-- Name: censo_participacion censo_participacion_municipio_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.censo_participacion
    ADD CONSTRAINT censo_participacion_municipio_id_fkey FOREIGN KEY (municipio_id) REFERENCES geo.municipio(id);


--
-- Name: censo_participacion censo_participacion_provincia_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.censo_participacion
    ADD CONSTRAINT censo_participacion_provincia_id_fkey FOREIGN KEY (provincia_id) REFERENCES geo.provincia(id);


--
-- Name: circunscripcion circunscripcion_eleccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.circunscripcion
    ADD CONSTRAINT circunscripcion_eleccion_id_fkey FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE;


--
-- Name: circunscripcion circunscripcion_entidad_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.circunscripcion
    ADD CONSTRAINT circunscripcion_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id);


--
-- Name: eleccion eleccion_entity_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.eleccion
    ADD CONSTRAINT eleccion_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: eleccion eleccion_jurisdiccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.eleccion
    ADD CONSTRAINT eleccion_jurisdiccion_id_fkey FOREIGN KEY (jurisdiccion_id) REFERENCES elections.jurisdiccion(id);


--
-- Name: eleccion eleccion_source_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.eleccion
    ADD CONSTRAINT eleccion_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: escanos_circunscripcion escanos_circunscripcion_provincia_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.escanos_circunscripcion
    ADD CONSTRAINT escanos_circunscripcion_provincia_id_fkey FOREIGN KEY (provincia_id) REFERENCES geo.provincia(id);


--
-- Name: espectro espectro_bloque_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.espectro
    ADD CONSTRAINT espectro_bloque_id_fkey FOREIGN KEY (bloque_id) REFERENCES elections.bloque(id);


--
-- Name: jurisdiccion jurisdiccion_entidad_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.jurisdiccion
    ADD CONSTRAINT jurisdiccion_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id);


--
-- Name: jurisdiccion_fuente jurisdiccion_fuente_indice_source_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.jurisdiccion_fuente
    ADD CONSTRAINT jurisdiccion_fuente_indice_source_id_fkey FOREIGN KEY (indice_source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: jurisdiccion_fuente jurisdiccion_fuente_jurisdiccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.jurisdiccion_fuente
    ADD CONSTRAINT jurisdiccion_fuente_jurisdiccion_id_fkey FOREIGN KEY (jurisdiccion_id) REFERENCES elections.jurisdiccion(id);


--
-- Name: jurisdiccion_fuente jurisdiccion_fuente_source_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.jurisdiccion_fuente
    ADD CONSTRAINT jurisdiccion_fuente_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: partido partido_canonico_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido
    ADD CONSTRAINT partido_canonico_id_fkey FOREIGN KEY (canonico_id) REFERENCES elections.partido(id);


--
-- Name: partido partido_entity_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido
    ADD CONSTRAINT partido_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: partido_historia partido_historia_partido_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido_historia
    ADD CONSTRAINT partido_historia_partido_id_fkey FOREIGN KEY (partido_id) REFERENCES elections.partido(id);


--
-- Name: partido partido_jurisdiccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.partido
    ADD CONSTRAINT partido_jurisdiccion_id_fkey FOREIGN KEY (jurisdiccion_id) REFERENCES elections.jurisdiccion(id);


--
-- Name: resultado resultado_candidatura_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado
    ADD CONSTRAINT resultado_candidatura_id_fkey FOREIGN KEY (candidatura_id) REFERENCES elections.candidatura(id) ON DELETE CASCADE;


--
-- Name: resultado resultado_eleccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado
    ADD CONSTRAINT resultado_eleccion_id_fkey FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE;


--
-- Name: resultado resultado_entidad_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado
    ADD CONSTRAINT resultado_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id);


--
-- Name: resultado_mesa resultado_mesa_candidatura_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado_mesa
    ADD CONSTRAINT resultado_mesa_candidatura_id_fkey FOREIGN KEY (candidatura_id) REFERENCES elections.candidatura(id) ON DELETE CASCADE;


--
-- Name: resultado_mesa resultado_mesa_eleccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado_mesa
    ADD CONSTRAINT resultado_mesa_eleccion_id_fkey FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE;


--
-- Name: resultado_mesa resultado_mesa_mesa_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado_mesa
    ADD CONSTRAINT resultado_mesa_mesa_id_fkey FOREIGN KEY (mesa_id) REFERENCES geo.mesa_electoral(id);


--
-- Name: resultado_municipio resultado_municipio_candidatura_id_fkey1; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado_municipio
    ADD CONSTRAINT resultado_municipio_candidatura_id_fkey1 FOREIGN KEY (candidatura_id) REFERENCES elections.candidatura(id) ON DELETE CASCADE;


--
-- Name: resultado_municipio resultado_municipio_eleccion_id_fkey1; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado_municipio
    ADD CONSTRAINT resultado_municipio_eleccion_id_fkey1 FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE;


--
-- Name: resultado_municipio resultado_municipio_municipio_id_fkey1; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE elections.resultado_municipio
    ADD CONSTRAINT resultado_municipio_municipio_id_fkey1 FOREIGN KEY (municipio_id) REFERENCES geo.municipio(id);


--
-- Name: resultado_provincia resultado_provincia_candidatura_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_provincia
    ADD CONSTRAINT resultado_provincia_candidatura_id_fkey FOREIGN KEY (candidatura_id) REFERENCES elections.candidatura(id) ON DELETE CASCADE;


--
-- Name: resultado_provincia resultado_provincia_eleccion_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_provincia
    ADD CONSTRAINT resultado_provincia_eleccion_id_fkey FOREIGN KEY (eleccion_id) REFERENCES elections.eleccion(id) ON DELETE CASCADE;


--
-- Name: resultado_provincia resultado_provincia_provincia_id_fkey; Type: FK CONSTRAINT; Schema: elections; Owner: -
--

ALTER TABLE ONLY elections.resultado_provincia
    ADD CONSTRAINT resultado_provincia_provincia_id_fkey FOREIGN KEY (provincia_id) REFERENCES geo.provincia(id);


--
-- Name: asentamiento asentamiento_entidad_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.asentamiento
    ADD CONSTRAINT asentamiento_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: asentamiento_poblacion asentamiento_poblacion_entidad_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.asentamiento_poblacion
    ADD CONSTRAINT asentamiento_poblacion_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: barrio barrio_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.barrio
    ADD CONSTRAINT barrio_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: barrio barrio_municipio_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.barrio
    ADD CONSTRAINT barrio_municipio_id_fkey FOREIGN KEY (municipio_id) REFERENCES geo.municipio(id);


--
-- Name: comunidad_autonoma comunidad_autonoma_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.comunidad_autonoma
    ADD CONSTRAINT comunidad_autonoma_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: entidad_codigo entidad_codigo_entidad_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_codigo
    ADD CONSTRAINT entidad_codigo_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: entidad entidad_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad
    ADD CONSTRAINT entidad_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: entidad_frontera entidad_frontera_entidad_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_frontera
    ADD CONSTRAINT entidad_frontera_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: entidad_jerarquia entidad_jerarquia_hijo_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_jerarquia
    ADD CONSTRAINT entidad_jerarquia_hijo_id_fkey FOREIGN KEY (hijo_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: entidad_jerarquia entidad_jerarquia_padre_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_jerarquia
    ADD CONSTRAINT entidad_jerarquia_padre_id_fkey FOREIGN KEY (padre_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: entidad_nombre entidad_nombre_entidad_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_nombre
    ADD CONSTRAINT entidad_nombre_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: entidad_poblacion entidad_poblacion_municipio_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.entidad_poblacion
    ADD CONSTRAINT entidad_poblacion_municipio_id_fkey FOREIGN KEY (municipio_id) REFERENCES geo.municipio(id);


--
-- Name: mesa_electoral mesa_electoral_barrio_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.mesa_electoral
    ADD CONSTRAINT mesa_electoral_barrio_id_fkey FOREIGN KEY (barrio_id) REFERENCES geo.barrio(id);


--
-- Name: mesa_electoral mesa_electoral_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.mesa_electoral
    ADD CONSTRAINT mesa_electoral_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: mesa_electoral mesa_electoral_municipio_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.mesa_electoral
    ADD CONSTRAINT mesa_electoral_municipio_id_fkey FOREIGN KEY (municipio_id) REFERENCES geo.municipio(id);


--
-- Name: mesa_electoral mesa_electoral_seccion_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.mesa_electoral
    ADD CONSTRAINT mesa_electoral_seccion_id_fkey FOREIGN KEY (seccion_id) REFERENCES geo.seccion_censal(id);


--
-- Name: municipio municipio_entidad_capital_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.municipio
    ADD CONSTRAINT municipio_entidad_capital_id_fkey FOREIGN KEY (entidad_capital_id) REFERENCES geo.entidad_poblacion(id);


--
-- Name: municipio municipio_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.municipio
    ADD CONSTRAINT municipio_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: municipio municipio_provincia_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.municipio
    ADD CONSTRAINT municipio_provincia_id_fkey FOREIGN KEY (provincia_id) REFERENCES geo.provincia(id);


--
-- Name: nacion nacion_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nacion
    ADD CONSTRAINT nacion_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: nivel nivel_geom_source_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nivel
    ADD CONSTRAINT nivel_geom_source_id_fkey FOREIGN KEY (geom_source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: nivel_local nivel_local_ambito_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.nivel_local
    ADD CONSTRAINT nivel_local_ambito_id_fkey FOREIGN KEY (ambito_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: provincia provincia_ca_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.provincia
    ADD CONSTRAINT provincia_ca_id_fkey FOREIGN KEY (ca_id) REFERENCES geo.comunidad_autonoma(id);


--
-- Name: provincia provincia_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.provincia
    ADD CONSTRAINT provincia_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: seccion_censal seccion_censal_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.seccion_censal
    ADD CONSTRAINT seccion_censal_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: seccion_censal seccion_censal_municipio_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.seccion_censal
    ADD CONSTRAINT seccion_censal_municipio_id_fkey FOREIGN KEY (municipio_id) REFERENCES geo.municipio(id);


--
-- Name: supranacional supranacional_entity_id_fkey; Type: FK CONSTRAINT; Schema: geo; Owner: -
--

ALTER TABLE ONLY geo.supranacional
    ADD CONSTRAINT supranacional_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: assertion assertion_source_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.assertion
    ADD CONSTRAINT assertion_source_id_fkey FOREIGN KEY (source_id) REFERENCES hist.source(entity_id);


--
-- Name: entity_code entity_code_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.entity_code
    ADD CONSTRAINT entity_code_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: entity_code entity_code_entity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.entity_code
    ADD CONSTRAINT entity_code_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id) ON DELETE CASCADE;


--
-- Name: entity_name entity_name_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.entity_name
    ADD CONSTRAINT entity_name_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: entity_name entity_name_entity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.entity_name
    ADD CONSTRAINT entity_name_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id) ON DELETE CASCADE;


--
-- Name: event event_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.event
    ADD CONSTRAINT event_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: event event_entity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.event
    ADD CONSTRAINT event_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: event_participant event_participant_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.event_participant
    ADD CONSTRAINT event_participant_event_id_fkey FOREIGN KEY (event_id) REFERENCES hist.event(entity_id) ON DELETE CASCADE;


--
-- Name: event_participant event_participant_participant_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.event_participant
    ADD CONSTRAINT event_participant_participant_id_fkey FOREIGN KEY (participant_id) REFERENCES public.entities(id);


--
-- Name: event event_place_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.event
    ADD CONSTRAINT event_place_id_fkey FOREIGN KEY (place_id) REFERENCES hist.territory(entity_id);


--
-- Name: interpretation_assertion interpretation_assertion_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.interpretation_assertion
    ADD CONSTRAINT interpretation_assertion_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id) ON DELETE CASCADE;


--
-- Name: interpretation_assertion interpretation_assertion_interpretation_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.interpretation_assertion
    ADD CONSTRAINT interpretation_assertion_interpretation_id_fkey FOREIGN KEY (interpretation_id) REFERENCES hist.interpretation(id) ON DELETE CASCADE;


--
-- Name: person person_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.person
    ADD CONSTRAINT person_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: person person_entity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.person
    ADD CONSTRAINT person_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: polity polity_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.polity
    ADD CONSTRAINT polity_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: polity polity_entity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.polity
    ADD CONSTRAINT polity_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: relation relation_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.relation
    ADD CONSTRAINT relation_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: relation relation_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.relation
    ADD CONSTRAINT relation_event_id_fkey FOREIGN KEY (event_id) REFERENCES hist.event(entity_id);


--
-- Name: relation relation_object_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.relation
    ADD CONSTRAINT relation_object_id_fkey FOREIGN KEY (object_id) REFERENCES public.entities(id);


--
-- Name: relation relation_subject_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.relation
    ADD CONSTRAINT relation_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES public.entities(id);


--
-- Name: reparto_area reparto_area_pais_entidad_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_area
    ADD CONSTRAINT reparto_area_pais_entidad_id_fkey FOREIGN KEY (pais_entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: reparto_area reparto_area_shape_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_area
    ADD CONSTRAINT reparto_area_shape_id_fkey FOREIGN KEY (shape_id) REFERENCES hist.territory_shape(id) ON DELETE CASCADE;


--
-- Name: reparto_pais reparto_pais_country_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_pais
    ADD CONSTRAINT reparto_pais_country_id_fkey FOREIGN KEY (country_id) REFERENCES world.country(id) ON DELETE CASCADE;


--
-- Name: reparto_pais reparto_pais_pais_entidad_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_pais
    ADD CONSTRAINT reparto_pais_pais_entidad_id_fkey FOREIGN KEY (pais_entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: reparto_peso reparto_peso_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_peso
    ADD CONSTRAINT reparto_peso_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: reparto_peso reparto_peso_destino_entidad_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_peso
    ADD CONSTRAINT reparto_peso_destino_entidad_id_fkey FOREIGN KEY (destino_entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: reparto_peso reparto_peso_origen_entidad_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_peso
    ADD CONSTRAINT reparto_peso_origen_entidad_id_fkey FOREIGN KEY (origen_entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: reparto_solape reparto_solape_pais_entidad_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_solape
    ADD CONSTRAINT reparto_solape_pais_entidad_id_fkey FOREIGN KEY (pais_entidad_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: reparto_solape reparto_solape_shape_a_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_solape
    ADD CONSTRAINT reparto_solape_shape_a_fkey FOREIGN KEY (shape_a) REFERENCES hist.territory_shape(id) ON DELETE CASCADE;


--
-- Name: reparto_solape reparto_solape_shape_b_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.reparto_solape
    ADD CONSTRAINT reparto_solape_shape_b_fkey FOREIGN KEY (shape_b) REFERENCES hist.territory_shape(id) ON DELETE CASCADE;


--
-- Name: shape_tierra shape_tierra_shape_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.shape_tierra
    ADD CONSTRAINT shape_tierra_shape_id_fkey FOREIGN KEY (shape_id) REFERENCES hist.territory_shape(id) ON DELETE CASCADE;


--
-- Name: source source_entity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.source
    ADD CONSTRAINT source_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: source source_raw_source_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.source
    ADD CONSTRAINT source_raw_source_id_fkey FOREIGN KEY (raw_source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: succession succession_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.succession
    ADD CONSTRAINT succession_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: succession succession_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.succession
    ADD CONSTRAINT succession_event_id_fkey FOREIGN KEY (event_id) REFERENCES hist.event(entity_id);


--
-- Name: succession succession_predecessor_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.succession
    ADD CONSTRAINT succession_predecessor_id_fkey FOREIGN KEY (predecessor_id) REFERENCES public.entities(id);


--
-- Name: succession succession_successor_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.succession
    ADD CONSTRAINT succession_successor_id_fkey FOREIGN KEY (successor_id) REFERENCES public.entities(id);


--
-- Name: tenure tenure_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tenure
    ADD CONSTRAINT tenure_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: tenure tenure_dynasty_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tenure
    ADD CONSTRAINT tenure_dynasty_id_fkey FOREIGN KEY (dynasty_id) REFERENCES public.entities(id);


--
-- Name: tenure tenure_end_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tenure
    ADD CONSTRAINT tenure_end_event_id_fkey FOREIGN KEY (end_event_id) REFERENCES hist.event(entity_id);


--
-- Name: tenure tenure_on_behalf_of_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tenure
    ADD CONSTRAINT tenure_on_behalf_of_fkey FOREIGN KEY (on_behalf_of) REFERENCES public.entities(id);


--
-- Name: tenure tenure_person_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tenure
    ADD CONSTRAINT tenure_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.entities(id);


--
-- Name: tenure tenure_polity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tenure
    ADD CONSTRAINT tenure_polity_id_fkey FOREIGN KEY (polity_id) REFERENCES public.entities(id);


--
-- Name: tenure tenure_start_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tenure
    ADD CONSTRAINT tenure_start_event_id_fkey FOREIGN KEY (start_event_id) REFERENCES hist.event(entity_id);


--
-- Name: territory territory_entity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.territory
    ADD CONSTRAINT territory_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: territory territory_modern_country_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.territory
    ADD CONSTRAINT territory_modern_country_id_fkey FOREIGN KEY (modern_country_id) REFERENCES world.country(id);


--
-- Name: territory_shape territory_shape_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.territory_shape
    ADD CONSTRAINT territory_shape_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: territory_shape territory_shape_end_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.territory_shape
    ADD CONSTRAINT territory_shape_end_event_id_fkey FOREIGN KEY (end_event_id) REFERENCES hist.event(entity_id);


--
-- Name: territory_shape territory_shape_start_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.territory_shape
    ADD CONSTRAINT territory_shape_start_event_id_fkey FOREIGN KEY (start_event_id) REFERENCES hist.event(entity_id);


--
-- Name: territory_shape territory_shape_territory_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.territory_shape
    ADD CONSTRAINT territory_shape_territory_id_fkey FOREIGN KEY (territory_id) REFERENCES hist.territory(entity_id) ON DELETE CASCADE;


--
-- Name: tie tie_assertion_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tie
    ADD CONSTRAINT tie_assertion_id_fkey FOREIGN KEY (assertion_id) REFERENCES hist.assertion(id);


--
-- Name: tie tie_end_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tie
    ADD CONSTRAINT tie_end_event_id_fkey FOREIGN KEY (end_event_id) REFERENCES hist.event(entity_id);


--
-- Name: tie tie_start_event_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tie
    ADD CONSTRAINT tie_start_event_id_fkey FOREIGN KEY (start_event_id) REFERENCES hist.event(entity_id);


--
-- Name: tie tie_subject_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tie
    ADD CONSTRAINT tie_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES public.entities(id);


--
-- Name: tie tie_territory_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tie
    ADD CONSTRAINT tie_territory_id_fkey FOREIGN KEY (territory_id) REFERENCES hist.territory(entity_id) ON DELETE CASCADE;


--
-- Name: tie tie_via_polity_id_fkey; Type: FK CONSTRAINT; Schema: hist; Owner: -
--

ALTER TABLE ONLY hist.tie
    ADD CONSTRAINT tie_via_polity_id_fkey FOREIGN KEY (via_polity_id) REFERENCES public.entities(id);


--
-- Name: dataset_version dataset_version_dataset_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dataset_version
    ADD CONSTRAINT dataset_version_dataset_fkey FOREIGN KEY (dataset) REFERENCES indicadores.dataset(codigo) ON UPDATE CASCADE;


--
-- Name: dataset_version dataset_version_reemplaza_a_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dataset_version
    ADD CONSTRAINT dataset_version_reemplaza_a_fkey FOREIGN KEY (reemplaza_a) REFERENCES indicadores.dataset_version(id);


--
-- Name: dataset_version dataset_version_source_id_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dataset_version
    ADD CONSTRAINT dataset_version_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: dimension_compat dimension_compat_dim_a_val_a_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dimension_compat
    ADD CONSTRAINT dimension_compat_dim_a_val_a_fkey FOREIGN KEY (dim_a, val_a) REFERENCES indicadores.dimension_valor(dimension, valor) ON DELETE CASCADE;


--
-- Name: dimension_compat dimension_compat_dim_b_val_b_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dimension_compat
    ADD CONSTRAINT dimension_compat_dim_b_val_b_fkey FOREIGN KEY (dim_b, val_b) REFERENCES indicadores.dimension_valor(dimension, valor) ON DELETE CASCADE;


--
-- Name: dimension_valor dimension_valor_dimension_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.dimension_valor
    ADD CONSTRAINT dimension_valor_dimension_fkey FOREIGN KEY (dimension) REFERENCES indicadores.dimension(clave) ON UPDATE CASCADE ON DELETE CASCADE;


--
-- Name: fuente_serie fuente_serie_indicador_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_indicador_fkey FOREIGN KEY (indicador) REFERENCES indicadores.indicador(codigo);


--
-- Name: fuente_serie fuente_serie_source_id_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: indicador_alias indicador_alias_codigo_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.indicador_alias
    ADD CONSTRAINT indicador_alias_codigo_fkey FOREIGN KEY (codigo) REFERENCES indicadores.indicador(codigo) ON UPDATE CASCADE;


--
-- Name: nivel_esquema nivel_esquema_entidad_fija_id_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.nivel_esquema
    ADD CONSTRAINT nivel_esquema_entidad_fija_id_fkey FOREIGN KEY (entidad_fija_id) REFERENCES geo.entidad(id) ON DELETE CASCADE;


--
-- Name: observacion observacion_entidad_id_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion
    ADD CONSTRAINT observacion_entidad_id_fkey FOREIGN KEY (entidad_id) REFERENCES geo.entidad(id);


--
-- Name: observacion_reparto observacion_reparto_observacion_id_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion_reparto
    ADD CONSTRAINT observacion_reparto_observacion_id_fkey FOREIGN KEY (observacion_id) REFERENCES indicadores.observacion(id) ON DELETE CASCADE;


--
-- Name: observacion observacion_run_id_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion
    ADD CONSTRAINT observacion_run_id_fkey FOREIGN KEY (run_id) REFERENCES staging.normalization_runs(id);


--
-- Name: observacion observacion_serie_id_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion
    ADD CONSTRAINT observacion_serie_id_fkey FOREIGN KEY (serie_id) REFERENCES indicadores.fuente_serie(id) ON DELETE CASCADE;


--
-- Name: observacion observacion_snapshot_id_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.observacion
    ADD CONSTRAINT observacion_snapshot_id_fkey FOREIGN KEY (snapshot_id) REFERENCES raw.raw_snapshots(id);


--
-- Name: preferencia_dato preferencia_dato_dataset_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.preferencia_dato
    ADD CONSTRAINT preferencia_dato_dataset_fkey FOREIGN KEY (dataset) REFERENCES indicadores.dataset(codigo) ON UPDATE CASCADE;


--
-- Name: preferencia_dato preferencia_dato_fijar_version_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.preferencia_dato
    ADD CONSTRAINT preferencia_dato_fijar_version_fkey FOREIGN KEY (fijar_version) REFERENCES indicadores.dataset_version(id);


--
-- Name: preferencia_dato preferencia_dato_indicador_fkey; Type: FK CONSTRAINT; Schema: indicadores; Owner: -
--

ALTER TABLE ONLY indicadores.preferencia_dato
    ADD CONSTRAINT preferencia_dato_indicador_fkey FOREIGN KEY (indicador) REFERENCES indicadores.indicador(codigo);


--
-- Name: campo campo_objeto_id_fkey; Type: FK CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.campo
    ADD CONSTRAINT campo_objeto_id_fkey FOREIGN KEY (objeto_id) REFERENCES meta.objeto(id) ON DELETE CASCADE;


--
-- Name: faceta faceta_objeto_id_fkey; Type: FK CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.faceta
    ADD CONSTRAINT faceta_objeto_id_fkey FOREIGN KEY (objeto_id) REFERENCES meta.objeto(id) ON DELETE CASCADE;


--
-- Name: objeto objeto_nivel_key_fkey; Type: FK CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.objeto
    ADD CONSTRAINT objeto_nivel_key_fkey FOREIGN KEY (nivel_key) REFERENCES geo.nivel(key);


--
-- Name: registro registro_entity_id_fkey; Type: FK CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.registro
    ADD CONSTRAINT registro_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES public.entities(id);


--
-- Name: registro registro_objeto_id_fkey; Type: FK CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.registro
    ADD CONSTRAINT registro_objeto_id_fkey FOREIGN KEY (objeto_id) REFERENCES meta.objeto(id) ON DELETE RESTRICT;


--
-- Name: tipo_relacion tipo_relacion_objeto_destino_id_fkey; Type: FK CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.tipo_relacion
    ADD CONSTRAINT tipo_relacion_objeto_destino_id_fkey FOREIGN KEY (objeto_destino_id) REFERENCES meta.objeto(id);


--
-- Name: tipo_relacion tipo_relacion_objeto_origen_id_fkey; Type: FK CONSTRAINT; Schema: meta; Owner: -
--

ALTER TABLE ONLY meta.tipo_relacion
    ADD CONSTRAINT tipo_relacion_objeto_origen_id_fkey FOREIGN KEY (objeto_origen_id) REFERENCES meta.objeto(id);


--
-- Name: adaptador adaptador_source_id_fkey; Type: FK CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.adaptador
    ADD CONSTRAINT adaptador_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id) ON DELETE CASCADE;


--
-- Name: job job_comando_fkey; Type: FK CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.job
    ADD CONSTRAINT job_comando_fkey FOREIGN KEY (comando) REFERENCES ops.comando(clave);


--
-- Name: job_log job_log_job_id_fkey; Type: FK CONSTRAINT; Schema: ops; Owner: -
--

ALTER TABLE ONLY ops.job_log
    ADD CONSTRAINT job_log_job_id_fkey FOREIGN KEY (job_id) REFERENCES ops.job(id) ON DELETE CASCADE;


--
-- Name: relationships relationships_from_entity_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.relationships
    ADD CONSTRAINT relationships_from_entity_id_fkey FOREIGN KEY (from_entity_id) REFERENCES public.entities(id);


--
-- Name: relationships relationships_to_entity_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.relationships
    ADD CONSTRAINT relationships_to_entity_id_fkey FOREIGN KEY (to_entity_id) REFERENCES public.entities(id);


--
-- Name: raw_documents raw_documents_source_id_fkey; Type: FK CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_documents
    ADD CONSTRAINT raw_documents_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: raw_license_evidence raw_license_evidence_document_id_fkey; Type: FK CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_license_evidence
    ADD CONSTRAINT raw_license_evidence_document_id_fkey FOREIGN KEY (document_id) REFERENCES raw.raw_documents(id) ON DELETE SET NULL;


--
-- Name: raw_license_evidence raw_license_evidence_source_id_fkey; Type: FK CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_license_evidence
    ADD CONSTRAINT raw_license_evidence_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: raw_snapshots raw_snapshots_document_id_fkey; Type: FK CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_snapshots
    ADD CONSTRAINT raw_snapshots_document_id_fkey FOREIGN KEY (document_id) REFERENCES raw.raw_documents(id) ON DELETE CASCADE;


--
-- Name: raw_sources raw_sources_licencia_evidencia_id_fkey; Type: FK CONSTRAINT; Schema: raw; Owner: -
--

ALTER TABLE ONLY raw.raw_sources
    ADD CONSTRAINT raw_sources_licencia_evidencia_id_fkey FOREIGN KEY (licencia_evidencia_id) REFERENCES raw.raw_license_evidence(id) ON DELETE SET NULL;


--
-- Name: normalization_artifacts normalization_artifacts_run_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalization_artifacts
    ADD CONSTRAINT normalization_artifacts_run_id_fkey FOREIGN KEY (run_id) REFERENCES staging.normalization_runs(id) ON DELETE CASCADE;


--
-- Name: normalization_runs normalization_runs_job_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalization_runs
    ADD CONSTRAINT normalization_runs_job_id_fkey FOREIGN KEY (job_id) REFERENCES ops.job(id) ON DELETE SET NULL;


--
-- Name: normalization_runs normalization_runs_snapshot_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalization_runs
    ADD CONSTRAINT normalization_runs_snapshot_id_fkey FOREIGN KEY (snapshot_id) REFERENCES raw.raw_snapshots(id);


--
-- Name: normalization_runs normalization_runs_source_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalization_runs
    ADD CONSTRAINT normalization_runs_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: normalized_records normalized_records_artifact_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalized_records
    ADD CONSTRAINT normalized_records_artifact_id_fkey FOREIGN KEY (artifact_id) REFERENCES staging.normalization_artifacts(id) ON DELETE SET NULL;


--
-- Name: normalized_records normalized_records_run_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalized_records
    ADD CONSTRAINT normalized_records_run_id_fkey FOREIGN KEY (run_id) REFERENCES staging.normalization_runs(id) ON DELETE CASCADE;


--
-- Name: normalized_records normalized_records_snapshot_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalized_records
    ADD CONSTRAINT normalized_records_snapshot_id_fkey FOREIGN KEY (snapshot_id) REFERENCES raw.raw_snapshots(id);


--
-- Name: normalized_records normalized_records_source_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.normalized_records
    ADD CONSTRAINT normalized_records_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: unmapped_raw_records unmapped_raw_records_run_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.unmapped_raw_records
    ADD CONSTRAINT unmapped_raw_records_run_id_fkey FOREIGN KEY (run_id) REFERENCES staging.normalization_runs(id) ON DELETE SET NULL;


--
-- Name: unmapped_raw_records unmapped_raw_records_snapshot_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.unmapped_raw_records
    ADD CONSTRAINT unmapped_raw_records_snapshot_id_fkey FOREIGN KEY (snapshot_id) REFERENCES raw.raw_snapshots(id);


--
-- Name: unmapped_raw_records unmapped_raw_records_source_id_fkey; Type: FK CONSTRAINT; Schema: staging; Owner: -
--

ALTER TABLE ONLY staging.unmapped_raw_records
    ADD CONSTRAINT unmapped_raw_records_source_id_fkey FOREIGN KEY (source_id) REFERENCES raw.raw_sources(source_id);


--
-- Name: admin_area admin_area_country_id_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.admin_area
    ADD CONSTRAINT admin_area_country_id_fkey FOREIGN KEY (country_id) REFERENCES world.country(id) ON DELETE SET NULL;


--
-- Name: admin_area admin_area_dataset_unit_id_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.admin_area
    ADD CONSTRAINT admin_area_dataset_unit_id_fkey FOREIGN KEY (dataset_unit_id) REFERENCES world.dataset_unit(id) ON DELETE CASCADE;


--
-- Name: admin_area admin_area_parent_id_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.admin_area
    ADD CONSTRAINT admin_area_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES world.admin_area(id) ON DELETE SET NULL;


--
-- Name: admin_area admin_area_source_id_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.admin_area
    ADD CONSTRAINT admin_area_source_id_fkey FOREIGN KEY (source_id) REFERENCES world.source(source_id) ON DELETE CASCADE;


--
-- Name: country_boundary country_boundary_country_id_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country_boundary
    ADD CONSTRAINT country_boundary_country_id_fkey FOREIGN KEY (country_id) REFERENCES world.country(id) ON DELETE CASCADE;


--
-- Name: country_boundary country_boundary_dataset_unit_id_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country_boundary
    ADD CONSTRAINT country_boundary_dataset_unit_id_fkey FOREIGN KEY (dataset_unit_id) REFERENCES world.dataset_unit(id) ON DELETE SET NULL;


--
-- Name: country_boundary country_boundary_source_id_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country_boundary
    ADD CONSTRAINT country_boundary_source_id_fkey FOREIGN KEY (source_id) REFERENCES world.source(source_id) ON DELETE CASCADE;


--
-- Name: country country_subregion_code_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.country
    ADD CONSTRAINT country_subregion_code_fkey FOREIGN KEY (subregion_code) REFERENCES world.subregion(code);


--
-- Name: dataset_unit dataset_unit_source_id_fkey; Type: FK CONSTRAINT; Schema: world; Owner: -
--

ALTER TABLE ONLY world.dataset_unit
    ADD CONSTRAINT dataset_unit_source_id_fkey FOREIGN KEY (source_id) REFERENCES world.source(source_id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--

