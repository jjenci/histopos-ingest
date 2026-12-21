-- Deshace la 171: las cinco lecturas vuelven a las de la 169 (letra a letra), y se van el
-- trigger, la vista, la tabla de equivalencias, las funciones nuevas y geo.entidad.canonica_id
-- (con su FK, su CHECK y su índice). Las lecturas, primero: las de la 171 llaman a
-- geo.canonica y geo.equivalentes, que se van después.

-- ── Las lecturas de la 169, tal cual ───────────────────────────────────────────────
CREATE OR REPLACE FUNCTION geo.cartografia_de(p_ambito bigint, p_elegida text DEFAULT NULL) RETURNS text
LANGUAGE sql STABLE AS $$
    WITH camino AS (
        SELECT u.camino
          FROM geo.ubicacion_nivel u
         WHERE u.entidad_id = p_ambito
         ORDER BY (u.cartografia_id = p_elegida) DESC NULLS LAST,
                  upper_inf(u.vigencia) DESC, upper(u.vigencia) DESC NULLS FIRST,
                  u.cartografia_id
         LIMIT 1
    ), candidatos AS (
        SELECT p_ambito AS id, 0 AS distancia WHERE p_ambito IS NOT NULL
        UNION ALL
        SELECT x.id, (SELECT cardinality(c.camino) FROM camino c) - x.n + 1
          FROM camino c CROSS JOIN LATERAL unnest(c.camino) WITH ORDINALITY AS x(id, n)
    ), decide AS (
        SELECT k.id
          FROM candidatos k
         WHERE EXISTS (SELECT 1 FROM geo.ambito_cartografia a WHERE a.ambito_id = k.id)
         ORDER BY k.distancia
         LIMIT 1
    )
    SELECT coalesce(
        (SELECT CASE WHEN EXISTS (SELECT 1 FROM geo.ambito_cartografia a
                                   WHERE a.ambito_id = d.id AND a.cartografia_id = p_elegida)
                     THEN p_elegida
                     ELSE (SELECT a.cartografia_id
                             FROM geo.ambito_cartografia a
                             JOIN geo.cartografia c ON c.id = a.cartografia_id
                            WHERE a.ambito_id = d.id
                            ORDER BY a.defecto DESC, c.orden, c.id
                            LIMIT 1)
                END
           FROM decide d),
        (SELECT c.id FROM geo.cartografia c WHERE c.id = p_elegida),
        (SELECT c.id FROM geo.cartografia c WHERE c.defecto))
$$;

COMMENT ON FUNCTION geo.cartografia_de(bigint, text) IS
    'Cartografía con la que se subdivide un ámbito (169, plan § 0.3): la elegida si el ámbito '
    'la admite; si no, la de defecto del ámbito; si no, la de defecto global. Decide el ámbito '
    'más cercano (el propio o un antepasado) con filas en geo.ambito_cartografia. NULL = mundo.';

CREATE OR REPLACE FUNCTION geo.profundidad_de(p_ambito bigint, p_cartografia text, p_fecha date DEFAULT NULL)
RETURNS integer
LANGUAGE sql STABLE AS $$
    SELECT CASE
        WHEN p_ambito IS NULL
          OR (SELECT e.clase FROM geo.entidad e WHERE e.id = p_ambito) = 'mundo'
            THEN (SELECT least(coalesce(min(f.profundidad_desde), 0), 0) - 1
                    FROM geo.cartografia_fuente f)
        WHEN (SELECT e.clase FROM geo.entidad e WHERE e.id = p_ambito) = 'pais' THEN 0
        ELSE (SELECT u.profundidad
                FROM geo.ubicacion_nivel u
               WHERE u.cartografia_id = p_cartografia AND u.entidad_id = p_ambito
                 AND u.vigencia @> coalesce(p_fecha, current_date)
               LIMIT 1)
    END
$$;

COMMENT ON FUNCTION geo.profundidad_de(bigint, text, date) IS
    'Profundidad declarada de un ámbito en una cartografía (169): país 0; mundo (NULL o clase '
    'mundo) uno por encima de la fuente más alta (hoy -3); el resto, la de su fila de '
    'geo.ubicacion_nivel en la fecha. NULL = no está en esa cartografía.';

CREATE OR REPLACE FUNCTION geo.ubicacion_de(p_token text, p_fecha date DEFAULT NULL) RETURNS bigint
LANGUAGE sql STABLE AS $$
    WITH t AS (
        SELECT left(x, strpos(x, ':') - 1) AS prefijo, substr(x, strpos(x, ':') + 1) AS codigo
          FROM (SELECT btrim(p_token, E' \t\r\n') AS x) s
         WHERE strpos(x, ':') > 1 AND strpos(x, ':') < length(x)
    )
    SELECT CASE
        WHEN t.prefijo !~ '^[a-z][a-z0-9_]{0,31}$' OR t.codigo !~ '^[A-Za-z0-9_.:-]{1,64}$'
            THEN NULL
        WHEN t.prefijo = 'id'
            THEN (SELECT e.id FROM geo.entidad e
                   WHERE e.id = CASE WHEN t.codigo ~ '^[0-9]{1,15}$' THEN t.codigo::bigint END)
        WHEN EXISTS (SELECT 1 FROM indicadores.nivel_esquema ne WHERE ne.nivel = t.prefijo)
            THEN indicadores.resolver_entidad(t.prefijo, t.codigo, p_fecha)
        ELSE geo.entidad_por_codigo(t.prefijo, t.codigo, p_fecha)
    END
      FROM t
$$;

COMMENT ON FUNCTION geo.ubicacion_de(text, date) IS
    'Entidad de un token (169): id:N, nivel:codigo (indicadores.nivel_esquema, como '
    '/api/gobierno) o esquema:codigo (geo.entidad_codigo). Gramática de '
    'web/lib/core/peticionGobierno.ts: se parte por el primer «:». NULL = no resuelve.';

CREATE OR REPLACE FUNCTION geo.niveles_de(p_ambito bigint, p_cartografia text DEFAULT NULL,
                               p_fecha date DEFAULT NULL)
RETURNS TABLE (profundidad integer, cartografia_id text, label_sing text, label_plur text,
               n_unidades integer, con_frontera boolean, area_km2 double precision,
               zoom_min real, nivel_dato text)
LANGUAGE plpgsql STABLE AS $$
#variable_conflict use_column
DECLARE
    v_ambito bigint := p_ambito;
    v_c      text;
    v_f      date := coalesce(p_fecha, current_date);
    v_prof   integer;
    v_pais   bigint;
    v_mundo  bigint;
    v_dmundo integer := geo.profundidad_de(NULL, NULL);
    v_esq    text;
    v_ds     integer[];
    v_ns     integer[];
BEGIN
    -- El mundo, por sus filas de nivel_local (refrescar_niveles le pone las suyas): sin
    -- recorrer geo.entidad, que no tiene índice por clase.
    SELECT n.ambito_id INTO v_mundo
      FROM geo.nivel_local n JOIN geo.entidad e ON e.id = n.ambito_id
     WHERE n.profundidad_rel = 1 AND e.clase = 'mundo'
     LIMIT 1;
    IF v_ambito IS NOT NULL
       AND (SELECT e.clase FROM geo.entidad e WHERE e.id = v_ambito) = 'mundo' THEN
        v_ambito := NULL;
    END IF;
    v_c := geo.cartografia_de(v_ambito, p_cartografia);
    v_prof := geo.profundidad_de(v_ambito, v_c, v_f);
    IF v_c IS NULL OR v_prof IS NULL THEN
        RETURN;
    END IF;
    SELECT g.cartografia_id INTO v_esq
      FROM geo.cartografia_fuente g JOIN geo.cartografia k ON k.id = g.cartografia_id
     WHERE g.profundidad_hasta < 0 ORDER BY k.orden, k.id LIMIT 1;
    IF v_prof = 0 THEN
        v_pais := v_ambito;
    END IF;

    -- Sin fecha, el mundo, una región o un país leen el recuento que dejó refrescar_niveles
    -- (lo vigente al refrescar): contar al vuelo el mundo con CGAZ son ~1 M filas. Con fecha,
    -- o por debajo del país, se cuenta al vuelo.
    IF p_fecha IS NULL AND v_prof <= 0
       AND EXISTS (SELECT 1 FROM geo.nivel_local l
                    WHERE l.ambito_id = coalesce(v_ambito, v_mundo) AND l.cartografia_id = v_c
                      AND l.n_unidades IS NOT NULL) THEN
        SELECT array_agg(l.profundidad_rel + v_prof ORDER BY l.profundidad_rel),
               array_agg(l.n_unidades ORDER BY l.profundidad_rel) INTO v_ds, v_ns
          FROM geo.nivel_local l
         WHERE l.ambito_id = coalesce(v_ambito, v_mundo) AND l.cartografia_id = v_c
           AND l.n_unidades > 0;
    ELSIF v_ambito IS NULL THEN
        SELECT array_agg(x.d ORDER BY x.d), array_agg(x.n ORDER BY x.d) INTO v_ds, v_ns
          FROM (SELECT u.profundidad::integer AS d, count(*)::integer AS n
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.vigencia @> v_f
                 GROUP BY 1) x;
    ELSIF v_prof = 0 THEN
        SELECT array_agg(x.d ORDER BY x.d), array_agg(x.n ORDER BY x.d) INTO v_ds, v_ns
          FROM (SELECT u.profundidad::integer AS d, count(*)::integer AS n
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.pais_id = v_ambito
                   AND u.profundidad > 0 AND u.vigencia @> v_f
                 GROUP BY 1) x;
    ELSIF v_prof < 0 THEN
        -- Bajo una región: su esqueleto y, por debajo de los países, lo de cada país. Las
        -- condiciones literales (profundidad <= 0, > 0) dejan usar los índices también con el
        -- plan genérico de plpgsql.
        SELECT array_agg(x.d ORDER BY x.d), array_agg(x.n ORDER BY x.d) INTO v_ds, v_ns
          FROM (SELECT u.profundidad::integer AS d, count(*)::integer AS n
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.profundidad <= 0
                   AND u.profundidad > v_prof AND v_ambito = ANY (u.camino)
                   AND u.vigencia @> v_f
                 GROUP BY 1
                UNION ALL
                SELECT u.profundidad::integer, count(*)::integer
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.profundidad > 0 AND u.vigencia @> v_f
                   AND u.pais_id IN (SELECT p.entidad_id FROM geo.ubicacion_nivel p
                                      WHERE p.cartografia_id = v_c AND p.profundidad <= 0
                                        AND p.profundidad = 0 AND v_ambito = ANY (p.camino)
                                        AND p.vigencia @> v_f)
                 GROUP BY 1) x;
    ELSE
        SELECT u.pais_id INTO v_pais FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.entidad_id = v_ambito AND u.vigencia @> v_f LIMIT 1;
        SELECT array_agg(x.d ORDER BY x.d), array_agg(x.n ORDER BY x.d) INTO v_ds, v_ns
          FROM (SELECT u.profundidad::integer AS d, count(*)::integer AS n
                  FROM geo.ubicacion_nivel u
                 WHERE u.cartografia_id = v_c AND u.camino @> ARRAY[v_ambito]
                   AND u.vigencia @> v_f
                 GROUP BY 1) x;
    END IF;

    RETURN QUERY
    SELECT x.d, v_c,
           coalesce(propio.label_sing, delpais.label_sing, mundo.label_sing),
           coalesce(propio.label_plur, delpais.label_plur, mundo.label_plur),
           x.n,
           coalesce(propio_c.con_frontera, delpais_c.con_frontera),
           coalesce(propio_c.area_km2,
                    CASE WHEN v_prof > 0 THEN
                        (SELECT sum(f.area_km2) FROM geo.entidad_frontera f
                          WHERE f.entidad_id = v_ambito AND f.vigencia @> v_f
                            AND f.fuente_id IN (SELECT cf.fuente_id FROM geo.cartografia_fuente cf
                                                 WHERE cf.cartografia_id = v_c)) END),
           coalesce(propio.zoom_min, delpais.zoom_min, mundo.zoom_min),
           coalesce(propio.nivel_dato, delpais.nivel_dato, mundo.nivel_dato)
      FROM unnest(v_ds, v_ns) AS x(d, n)
      CROSS JOIN LATERAL (SELECT CASE WHEN x.d <= 0 THEN coalesce(v_esq, v_c) ELSE v_c END AS c) lc
      LEFT JOIN geo.nivel_local propio
             ON propio.ambito_id = coalesce(v_ambito, v_mundo) AND propio.cartografia_id = lc.c
            AND propio.profundidad_rel = x.d - v_prof
      LEFT JOIN geo.nivel_local propio_c
             ON propio_c.ambito_id = coalesce(v_ambito, v_mundo) AND propio_c.cartografia_id = v_c
            AND propio_c.profundidad_rel = x.d - v_prof
      LEFT JOIN geo.nivel_local delpais
             ON v_prof > 0 AND delpais.ambito_id = v_pais AND delpais.cartografia_id = lc.c
            AND delpais.profundidad_rel = x.d
      LEFT JOIN geo.nivel_local delpais_c
             ON v_prof > 0 AND delpais_c.ambito_id = v_pais AND delpais_c.cartografia_id = v_c
            AND delpais_c.profundidad_rel = x.d
      LEFT JOIN geo.nivel_local mundo
             ON mundo.ambito_id = v_mundo AND mundo.cartografia_id = lc.c
            AND mundo.profundidad_rel = x.d - v_dmundo
     WHERE x.d > v_prof
     ORDER BY x.d;
END $$;

COMMENT ON FUNCTION geo.niveles_de(bigint, text, date) IS
    'Niveles bajo un ámbito (NULL = mundo) con la cartografía que le toca (geo.cartografia_de) '
    'en una fecha (169): profundidad declarada, etiqueta (NULL = genérica), unidades, si se '
    'dibuja, área, zoom mínimo y nivel del dato (indicadores.nivel_esquema). Etiqueta, zoom y '
    'nivel del dato: del ámbito, de su país o del mundo, por ese orden. Sin fecha, en el mundo, '
    'una región o un país, el recuento es el de refrescar_niveles (lo vigente al refrescar).';

CREATE OR REPLACE FUNCTION geo.hijas_de(p_ambito bigint, p_cartografia text DEFAULT NULL,
                             p_profundidad integer DEFAULT NULL, p_fecha date DEFAULT NULL)
RETURNS TABLE (entidad_id bigint, nombre text, padre_id bigint, pais_id bigint,
               profundidad integer, cartografia_id text, n_hijos integer)
LANGUAGE plpgsql STABLE AS $$
#variable_conflict use_column
DECLARE
    v_ambito bigint := p_ambito;
    v_c      text;
    v_f      date := coalesce(p_fecha, current_date);
    v_prof   integer;
    v_obj    integer := p_profundidad;
BEGIN
    IF v_ambito IS NOT NULL
       AND (SELECT e.clase FROM geo.entidad e WHERE e.id = v_ambito) = 'mundo' THEN
        v_ambito := NULL;
    END IF;
    v_c := geo.cartografia_de(v_ambito, p_cartografia);
    v_prof := geo.profundidad_de(v_ambito, v_c, v_f);
    IF v_c IS NULL OR v_prof IS NULL THEN
        RETURN;
    END IF;
    IF v_obj IS NULL THEN
        v_obj := CASE
            WHEN v_ambito IS NULL THEN
                (SELECT min(u.profundidad) FROM geo.ubicacion_nivel u
                  WHERE u.cartografia_id = v_c AND u.profundidad <= 0 AND u.vigencia @> v_f)
            ELSE
                (SELECT min(u.profundidad) FROM geo.ubicacion_nivel u
                  WHERE u.cartografia_id = v_c AND u.padre_id = v_ambito AND u.vigencia @> v_f)
        END;
    END IF;
    IF v_obj IS NULL OR v_obj <= v_prof THEN
        RETURN;
    END IF;

    RETURN QUERY
    -- Una rama por caso; la que no toca se descarta sin leer (filtro de una vez). Las
    -- condiciones literales sobre la profundidad dejan usar el índice parcial del esqueleto
    -- también con el plan genérico de plpgsql.
    WITH sel AS (
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.profundidad <= 0 AND u.profundidad = v_obj
           AND u.vigencia @> v_f AND v_obj <= 0
           AND (v_ambito IS NULL OR v_ambito = ANY (u.camino))
        UNION ALL
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.profundidad = v_obj AND u.vigencia @> v_f
           AND v_obj > 0 AND v_prof < 0
           AND u.pais_id IN (SELECT p.entidad_id FROM geo.ubicacion_nivel p
                              WHERE p.cartografia_id = v_c AND p.profundidad <= 0
                                AND p.profundidad = 0 AND p.vigencia @> v_f
                                AND (v_ambito IS NULL OR v_ambito = ANY (p.camino)))
        UNION ALL
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.pais_id = v_ambito AND u.profundidad = v_obj
           AND u.vigencia @> v_f AND v_prof = 0
        UNION ALL
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.padre_id = v_ambito AND u.profundidad = v_obj
           AND u.vigencia @> v_f AND v_prof > 0 AND v_obj = v_prof + 1
        UNION ALL
        SELECT u.entidad_id, u.padre_id, u.pais_id, u.profundidad
          FROM geo.ubicacion_nivel u
         WHERE u.cartografia_id = v_c AND u.camino @> ARRAY[v_ambito] AND u.profundidad = v_obj
           AND u.vigencia @> v_f AND v_prof > 0 AND v_obj > v_prof + 1
    )
    SELECT s.entidad_id, e.nombre, s.padre_id, s.pais_id, s.profundidad::integer, v_c,
           (SELECT count(*)::integer FROM geo.ubicacion_nivel h
             WHERE h.cartografia_id = v_c AND h.padre_id = s.entidad_id AND h.vigencia @> v_f)
      FROM sel s
      JOIN geo.entidad e ON e.id = s.entidad_id
     ORDER BY e.nombre, s.entidad_id;
END $$;

COMMENT ON FUNCTION geo.hijas_de(bigint, text, integer, date) IS
    'Unidades de una profundidad declarada bajo un ámbito (NULL = mundo) con la cartografía que '
    'le toca, en una fecha (169). Sin profundidad, el siguiente nivel (en el mundo, las raíces: '
    'las regiones de un_m49). Con nombre, padre, país y número de hijas en la cartografía.';

-- ── Lo nuevo ───────────────────────────────────────────────────────────────────────
DROP VIEW IF EXISTS geo.v_entidad_equivalencia;
DROP TABLE IF EXISTS geo.entidad_equivalencia;
DROP FUNCTION IF EXISTS geo.entidad_equivalencia_aplicar();
DROP FUNCTION IF EXISTS geo.aceptar_equivalencias(text, bigint);
DROP FUNCTION IF EXISTS geo.calcular_equivalencias(text, bigint, double precision);
DROP FUNCTION IF EXISTS geo.paises_a_comparar();
DROP FUNCTION IF EXISTS geo.orden_canonica(bigint);
DROP FUNCTION IF EXISTS geo.entidad_en_cartografia(bigint, text, date);
DROP FUNCTION IF EXISTS geo.equivalentes(bigint);
DROP FUNCTION IF EXISTS geo.canonica(bigint);

-- geo.entidad: el trigger de canonica_id (depende de la columna), y la columna se lleva su FK y
-- su CHECK; el índice, también (solo catálogo).
DROP TRIGGER IF EXISTS trg_entidad_canonica ON geo.entidad;
DROP FUNCTION IF EXISTS geo.entidad_canonica_sin_cadena();
DROP INDEX IF EXISTS geo.ix_entidad_canonica;
ALTER TABLE geo.entidad DROP COLUMN IF EXISTS canonica_id;
