-- 171 · Una entidad por territorio (fase 3 de la generalización).
--
-- POR QUÉ. Un mismo territorio puede estar dos veces en geo.entidad, una por cartografía. Los
-- estados de EE. UU. son una entidad en geoBoundaries CGAZ (la que pinta el mapa por defecto) y
-- otra en Natural Earth, la que tiene su ISO 3166-2 y donde la ingesta cuelga el dato (54.097
-- observaciones adm1 sobre 52 entidades NE) y los gobernadores: una adm1 se resuelve dos veces y
-- el dato no casa con el polígono (API-99); el ISO llegó a CGAZ con una tabla literal en la 136
-- (ING-39). Lo mismo, 80 municipios de gbOpen que no se fundieron con los del IGN. La identidad
-- de una ubicación es la entidad CANÓNICA (plan de la fase 3, § 0.1): aquí se declara, sin fundir
-- ni reescribir nada.
--
-- QUÉ AÑADE.
--   geo.entidad.canonica_id          la canónica de la entidad; NULL = es la suya. FK a geo.entidad
--                                    (ON DELETE SET NULL) y CHECK <> id, NOT VALID (ver LOCKS).
--   geo.entidad_equivalencia         las candidatas: (entidad, canónica, criterio, medida,
--                                    aceptada). Solo cuentan las aceptadas: un trigger las copia a
--                                    canonica_id y no deja cadenas ni dos unidades de una clase en
--                                    una misma cartografía. Otro, en geo.entidad, no deja cadenas
--                                    ni ciclos a quien escriba canonica_id directamente.
--   geo.v_entidad_equivalencia       las candidatas con nombres, país y cartografías: para decidir.
--   geo.canonica(e)                  COALESCE(canonica_id, id).
--   geo.equivalentes(e)              la canónica de e y las que la tienen por canónica.
--   geo.entidad_en_cartografia(e,c,f)  la de esa clase que está en la cartografía c en la fecha f
--                                    (la propia, si está): geo.ubicacion_nivel sigue por entidad
--                                    cruda, una fila por la unidad de cada cartografía.
--   geo.orden_canonica(e)            el orden con que se elige la canónica de un par (abajo).
--   geo.paises_a_comparar()          los países con unidades de dos cartografías a una profundidad.
--   geo.calcular_equivalencias(criterio, país, umbral)  las candidatas (comando
--                                    equivalencias-calcular). Nunca acepta nada.
--   geo.aceptar_equivalencias(criterio, país)  la decisión: acepta las de un país (comando
--                                    equivalencias-aceptar).
-- Y cambian, con CREATE OR REPLACE (el down devuelve las de la 169 letra a letra):
--   geo.ubicacion_de                 devuelve la canónica (id:N de una equivalente, también).
--   geo.cartografia_de, geo.profundidad_de, geo.niveles_de, geo.hijas_de  aceptan una entidad
--                                    cuyas filas de ubicacion_nivel son de una equivalente (la
--                                    canónica de NE en CGAZ): leen las de la clase en la
--                                    cartografía. hijas_de devuelve entidad, padre y país
--                                    canónicos; el nombre, el de la unidad de esa cartografía.
--
-- LOS CRITERIOS. Dos entidades distintas que nunca están en una misma cartografía (si lo están,
-- la cartografía dice que son dos: Madrid comunidad y Madrid provincia en el IGN), en
-- cartografías sin fecha, por debajo del país, vigentes hoy, con contorno en su cartografía:
--   iso_3166_2  el mismo código ISO 3166-2, el de geo.entidad_codigo (lo tiene una sola entidad a
--               la vez) o el de world.admin_area.iso_3166_2 de una de sus unidades (las 56 de EE.
--               UU. en CGAZ, de la 136), con el punto en el polígono en los dos sentidos: el punto
--               interior de cada contorno cae dentro del otro (como comprobó la 136). Sin pedir la
--               misma profundidad ni el mismo país: Puerto Rico cuelga de EE. UU. en CGAZ y de
--               Puerto Rico en Natural Earth.
--   iou         la misma profundidad en el mismo país e intersección / unión >= umbral (0,95),
--               con áreas planas en grados (el cociente apenas nota la latitud). Antes de cortar
--               nada, el cociente de áreas (area_km2) y las cajas: IoU <= menor / mayor.
-- En los dos, `medida` es el IoU de los dos contornos (en iso_3166_2, informativo).
--
-- LA CANÓNICA de cada par, por dato (geo.orden_canonica): (1) la que tiene observaciones
-- (indicadores.observacion): así el entidad_id del dato ya es el canónico y no se reescribe
-- nada; (2) la que está en la cartografía de defecto de su país (geo.cartografia_de); (3) la de
-- id menor. En EE. UU. sale la de Natural Earth (las 52 con dato; el dato adm1 está en la ISO/NE,
-- verificación de S6); en el resto del mundo (Natural Earth frente a CGAZ, sin dato), la de CGAZ.
-- Los 80 «municipios» de gbOpen que no se fundieron con el IGN no tienen pareja: son
-- comunidades de villa y tierra, facerías y mancomunidades (IoU <= 0,033 con cualquier municipio).
--
-- LO QUE SE ACEPTA. La migración, nada. Solo EE. UU. (plan de la fase 3, enmienda 4): sus
-- candidatas por ISO 3166-2, las que la 136 ya comprobó contra Natural Earth, con
-- `equivalencias-aceptar --pais iso_3166_1_alpha3:USA --criterio iso_3166_2` tras
-- equivalencias-calcular (52: los 50 estados, DC y Puerto Rico). El resto queda sin aceptar para
-- el usuario (el mismo comando o un UPDATE de aceptada; el trigger pone canonica_id). Hasta
-- entonces nada cambia: sin equivalencias, cada entidad es su canónica.
-- indicadores.observacion.entidad_id no se toca, ni indicadores.resolver_entidad.
--
-- EL CÁLCULO VA FUERA. El IoU (CGAZ frente a Natural Earth en el primer nivel de cada país; gbOpen
-- frente al IGN en los municipios de España) corta contornos crudos país a país, y el ISO de todo
-- el mundo recorre world.admin_area (873 MB). Lo hace `datamaps_ingest.cli
-- equivalencias-calcular`, una transacción por país, después (en una copia de la BD del PC: 710
-- candidatas en 2 min, 0 fallos de GEOS). Aceptar las 52 de EE. UU. dispara 52 veces el trigger
-- y escribe 52 filas de geo.entidad: fuera de la migración solo bloquea esas filas.
--
-- LOCKS. golang-migrate manda el fichero como una transacción. Primero (secciones 1-5) lo que no
-- bloquea a la web: la tabla nueva, sin FK; las funciones plpgsql y la vista; el recuento de
-- geo.entidad para saber si cabe validar, que de paso la deja en caché para el índice de la
-- sección 6 (recién arrancada la BD, leerla de disco bajo el lock costaba 2 s); las FK de la
-- tabla (SHARE ROW EXCLUSIVE sobre geo.entidad: bloquean escrituras, no lecturas). Al final
-- (sección 6), el ACCESS EXCLUSIVE de geo.entidad (ADD COLUMN) hasta el COMMIT, con solo
-- catálogo y un índice (0,27-0,39 s en la BD del PC con la tabla en caché): la columna sin
-- defecto, la FK y el CHECK NOT VALID (no recorren la tabla), el índice parcial de canonica_id
-- (un recorrido de la tabla: la FK lo necesita para borrar entidades), el trigger y las
-- funciones SQL que nombran la columna (su cuerpo se comprueba al crearlas). Los VALIDATE
-- (SHARE UPDATE EXCLUSIVE: no bloquean) los hace equivalencias-calcular; con menos de 100.000
-- entidades (el baseline), esta migración. Después conviene ANALYZE geo.entidad: sin
-- estadísticas de canonica_id, un filtro `canonica_id IS NOT NULL` recorre la tabla (las
-- funciones de aquí no lo usan).
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío.

-- ── 1. Las candidatas ───────────────────────────────────────────────────────────────
CREATE TABLE geo.entidad_equivalencia (
    entidad_id    bigint NOT NULL,
    canonica_id   bigint NOT NULL,
    criterio      text NOT NULL,
    medida        double precision,
    aceptada      boolean NOT NULL DEFAULT false,
    calculada_en  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (entidad_id, canonica_id, criterio),
    CONSTRAINT entidad_equivalencia_distintas CHECK (entidad_id <> canonica_id),
    CONSTRAINT entidad_equivalencia_criterio CHECK (criterio IN ('iso_3166_2', 'iou', 'manual')),
    CONSTRAINT entidad_equivalencia_medida CHECK (medida BETWEEN 0 AND 1)
);

-- Un par, una fila por criterio, en el sentido que sea (el cálculo la actualiza).
CREATE UNIQUE INDEX ux_entidad_equivalencia_par ON geo.entidad_equivalencia
    (least(entidad_id, canonica_id), greatest(entidad_id, canonica_id), criterio);
-- Una entidad, a lo sumo una canónica aceptada.
CREATE UNIQUE INDEX ux_entidad_equivalencia_aceptada ON geo.entidad_equivalencia (entidad_id)
    WHERE aceptada;
CREATE INDEX ix_entidad_equivalencia_canonica ON geo.entidad_equivalencia (canonica_id);

COMMENT ON TABLE geo.entidad_equivalencia IS
    'Entidades que son el mismo territorio en dos cartografías (171): candidatas por criterio, '
    'con la canónica propuesta (geo.orden_canonica). Solo cuentan las aceptadas: el trigger las '
    'copia a geo.entidad.canonica_id. Las calcula geo.calcular_equivalencias '
    '(equivalencias-calcular), que nunca acepta nada; aceptar es un UPDATE de aceptada.';
COMMENT ON COLUMN geo.entidad_equivalencia.criterio IS
    'iso_3166_2 (mismo código y punto en el polígono en los dos sentidos), iou (misma '
    'profundidad y país, IoU >= umbral) o manual (a mano).';
COMMENT ON COLUMN geo.entidad_equivalencia.medida IS
    'IoU de los dos contornos (intersección / unión, áreas planas). NULL = no se pudo medir.';
COMMENT ON COLUMN geo.entidad_equivalencia.aceptada IS
    'Decisión: la entidad pasa a tener esta canónica (geo.entidad.canonica_id). Una por entidad.';

-- ── 2. El cálculo y la decisión ─────────────────────────────────────────────────────
-- El orden con que se elige la canónica de un par (menor = canónica): la que tiene dato, la de
-- la cartografía de defecto de su país, la de id menor.
CREATE FUNCTION geo.orden_canonica(p_entidad bigint) RETURNS bigint[]
LANGUAGE sql STABLE AS $$
    SELECT ARRAY[
        CASE WHEN EXISTS (SELECT 1 FROM indicadores.observacion o WHERE o.entidad_id = p_entidad)
             THEN 0 ELSE 1 END,
        CASE WHEN EXISTS (SELECT 1 FROM geo.ubicacion_nivel u
                           WHERE u.entidad_id = p_entidad AND u.pais_id IS NOT NULL
                             AND u.cartografia_id = geo.cartografia_de(u.pais_id))
             THEN 0 ELSE 1 END,
        p_entidad]
$$;

COMMENT ON FUNCTION geo.orden_canonica(bigint) IS
    'Orden para elegir la canónica de un par de equivalentes (171; menor = canónica): 0 si '
    'tiene observaciones, 0 si está en la cartografía de defecto de su país, y su id.';

-- Los países con unidades de dos o más cartografías sin fecha a una misma profundidad: donde
-- puede haber candidatas por IoU.
CREATE FUNCTION geo.paises_a_comparar() RETURNS SETOF bigint
LANGUAGE sql STABLE AS $$
    SELECT DISTINCT x.pais_id
      FROM (SELECT u.pais_id
              FROM geo.ubicacion_nivel u
              JOIN geo.cartografia c ON c.id = u.cartografia_id AND NOT c.con_fecha
             WHERE u.profundidad >= 1 AND u.pais_id IS NOT NULL AND u.vigencia @> current_date
             GROUP BY u.pais_id, u.profundidad
            HAVING count(DISTINCT u.cartografia_id) > 1) x
     ORDER BY 1
$$;

COMMENT ON FUNCTION geo.paises_a_comparar() IS
    'Países con unidades de dos o más cartografías sin fecha a una misma profundidad (171): '
    'donde geo.calcular_equivalencias busca candidatas por IoU.';

-- Las candidatas de un criterio, en un país (NULL = todos). Por diferencia: actualiza la medida
-- y el sentido de las que ya estaban (no el de una aceptada), da de alta las nuevas y borra las
-- no aceptadas que ya no salen, donde el alcance lo permite (iou: las del país; iso_3166_2: solo
-- sin país, porque un país no ve los códigos que solo tiene world.admin_area fuera de él). No
-- acepta nada. Un contorno que GEOS no sabe cortar cuenta como fallido y no da candidata.
CREATE FUNCTION geo.calcular_equivalencias(p_criterio text, p_pais bigint DEFAULT NULL,
                                           p_umbral double precision DEFAULT 0.95)
RETURNS TABLE (criterio text, pais_id bigint, pares bigint, candidatas bigint, altas bigint,
               bajas bigint, fallidas bigint)
LANGUAGE plpgsql AS $$
#variable_conflict use_column
DECLARE
    v_hoy     date := current_date;
    v_pais    bigint;
    r         record;
    v_iou     double precision;
    v_dentro  boolean;
    v_ok      boolean;
    n_pares bigint := 0; n_cand bigint := 0; n_altas bigint := 0; n_bajas bigint := 0;
    n_fallos bigint := 0;
BEGIN
    IF p_criterio IS NULL OR p_criterio NOT IN ('iso_3166_2', 'iou') THEN
        RAISE EXCEPTION 'criterio desconocido: % (iso_3166_2 o iou)', p_criterio;
    END IF;
    IF p_umbral IS NULL OR p_umbral <= 0 OR p_umbral > 1 THEN
        RAISE EXCEPTION 'umbral fuera de (0, 1]: %', p_umbral;
    END IF;
    -- El IoU de todos: país a país (en esta transacción; el comando da una a cada país).
    IF p_criterio = 'iou' AND p_pais IS NULL THEN
        FOR v_pais IN SELECT x FROM geo.paises_a_comparar() AS x LOOP
            RETURN QUERY SELECT * FROM geo.calcular_equivalencias('iou', v_pais, p_umbral);
        END LOOP;
        RETURN;
    END IF;

    -- Los pares, con la cartografía y la profundidad de cada lado.
    CREATE TEMP TABLE tmp_eq_par (a bigint, b bigint, ca text, cb text, pa smallint, pb smallint);

    IF p_criterio = 'iou' THEN
        -- Las unidades del país (por el índice (cartografia_id, pais_id, profundidad)) y, por cada
        -- una, las otras cartografías con unidades a su profundidad en las que no está.
        CREATE TEMP TABLE tmp_eq_unidad AS
        SELECT DISTINCT u.entidad_id, u.cartografia_id, u.profundidad
          FROM geo.cartografia c
          JOIN geo.ubicacion_nivel u ON u.cartografia_id = c.id AND u.pais_id = p_pais
                                    AND u.profundidad >= 1 AND u.vigencia @> v_hoy
         WHERE NOT c.con_fecha;
        CREATE TEMP TABLE tmp_eq_libre AS
        SELECT x.entidad_id, x.cartografia_id, x.profundidad, o.cartografia_id AS otra
          FROM tmp_eq_unidad x
          JOIN (SELECT DISTINCT profundidad, cartografia_id FROM tmp_eq_unidad) o
            ON o.profundidad = x.profundidad AND o.cartografia_id <> x.cartografia_id
         WHERE NOT EXISTS (SELECT 1 FROM geo.ubicacion_nivel v
                            WHERE v.entidad_id = x.entidad_id AND v.cartografia_id = o.cartografia_id);
        INSERT INTO tmp_eq_par
        SELECT x.entidad_id, y.entidad_id, x.cartografia_id, y.cartografia_id, x.profundidad,
               y.profundidad
          FROM tmp_eq_libre x
          JOIN tmp_eq_libre y ON y.cartografia_id = x.otra AND y.otra = x.cartografia_id
                             AND y.profundidad = x.profundidad
         WHERE x.cartografia_id < y.cartografia_id AND x.entidad_id <> y.entidad_id;
        DROP TABLE tmp_eq_unidad, tmp_eq_libre;
    ELSE
        -- Los códigos: los de geo.entidad_codigo y los de las unidades de world.admin_area de cada
        -- entidad (por su código en el esquema de su fuente, como geo.v_profundidad_fuente). Sin
        -- país, todos (recorre world.admin_area); con país, los de sus unidades y quien más tenga
        -- esos códigos en geo.entidad_codigo, por índices.
        IF p_pais IS NULL THEN
            CREATE TEMP TABLE tmp_eq_codigo AS
            SELECT k.entidad_id, k.codigo
              FROM geo.entidad_codigo k
             WHERE k.esquema = 'iso_3166_2' AND k.vigencia @> v_hoy
            UNION
            SELECT k.entidad_id, a.iso_3166_2
              FROM world.admin_area a
              JOIN geo.entidad_codigo k ON k.esquema = a.source_id AND k.codigo = a.source_code
                                       AND k.vigencia @> v_hoy
             WHERE a.iso_3166_2 IS NOT NULL;
        ELSE
            CREATE TEMP TABLE tmp_eq_codigo AS
            WITH alcance AS (
                SELECT DISTINCT u.entidad_id
                  FROM geo.cartografia c
                  JOIN geo.ubicacion_nivel u ON u.cartografia_id = c.id AND u.pais_id = p_pais
                                            AND u.profundidad >= 1 AND u.vigencia @> v_hoy
                 WHERE NOT c.con_fecha
            ), propios AS (
                SELECT k.entidad_id, k.codigo
                  FROM alcance x
                  JOIN geo.entidad_codigo k ON k.entidad_id = x.entidad_id
                                           AND k.esquema = 'iso_3166_2' AND k.vigencia @> v_hoy
                UNION
                SELECT x.entidad_id, a.iso_3166_2
                  FROM alcance x
                  JOIN geo.entidad_codigo k ON k.entidad_id = x.entidad_id AND k.vigencia @> v_hoy
                  JOIN world.admin_area a ON a.source_id = k.esquema AND a.source_code = k.codigo
                 WHERE a.iso_3166_2 IS NOT NULL
            )
            SELECT p.entidad_id, p.codigo FROM propios p
            UNION
            SELECT k.entidad_id, k.codigo
              FROM geo.entidad_codigo k
             WHERE k.esquema = 'iso_3166_2' AND k.vigencia @> v_hoy
               AND k.codigo IN (SELECT p.codigo FROM propios p);
        END IF;
        -- Cada lado, en su primera cartografía (por orden) sin fecha; fuera los que comparten
        -- alguna cartografía.
        INSERT INTO tmp_eq_par
        SELECT x.a, x.b, ua.cartografia_id, ub.cartografia_id, ua.profundidad, ub.profundidad
          FROM (SELECT DISTINCT y.entidad_id AS a, z.entidad_id AS b
                  FROM tmp_eq_codigo y
                  JOIN tmp_eq_codigo z ON z.codigo = y.codigo AND z.entidad_id > y.entidad_id) x
          CROSS JOIN LATERAL (
              SELECT u.cartografia_id, u.profundidad
                FROM geo.ubicacion_nivel u JOIN geo.cartografia c ON c.id = u.cartografia_id
               WHERE u.entidad_id = x.a AND NOT c.con_fecha AND u.profundidad >= 1
                 AND u.vigencia @> v_hoy
               ORDER BY c.orden, c.id LIMIT 1) ua
          CROSS JOIN LATERAL (
              SELECT u.cartografia_id, u.profundidad
                FROM geo.ubicacion_nivel u JOIN geo.cartografia c ON c.id = u.cartografia_id
               WHERE u.entidad_id = x.b AND NOT c.con_fecha AND u.profundidad >= 1
                 AND u.vigencia @> v_hoy
               ORDER BY c.orden, c.id LIMIT 1) ub
         WHERE NOT EXISTS (SELECT 1 FROM geo.ubicacion_nivel v
                             JOIN geo.ubicacion_nivel w ON w.cartografia_id = v.cartografia_id
                            WHERE v.entidad_id = x.a AND w.entidad_id = x.b);
        DROP TABLE tmp_eq_codigo;
    END IF;

    -- El contorno de cada lado en su cartografía: su frontera poligonal vigente en una fuente de
    -- la cartografía (antes la que aporta esa profundidad).
    CREATE TEMP TABLE tmp_eq_contorno AS
    SELECT DISTINCT ON (x.entidad_id, x.cartografia_id)
           x.entidad_id, x.cartografia_id, f.id AS frontera_id, f.area_km2
      FROM (SELECT a AS entidad_id, ca AS cartografia_id, pa AS profundidad FROM tmp_eq_par
            UNION
            SELECT b, cb, pb FROM tmp_eq_par) x
      JOIN geo.cartografia_fuente cf ON cf.cartografia_id = x.cartografia_id
      JOIN geo.entidad_frontera f ON f.entidad_id = x.entidad_id AND f.fuente_id = cf.fuente_id
     WHERE f.vigencia @> v_hoy AND f.area_km2 > 0
     ORDER BY x.entidad_id, x.cartografia_id,
              (x.profundidad BETWEEN cf.profundidad_desde AND cf.profundidad_hasta) DESC, f.id;
    CREATE INDEX ON tmp_eq_contorno (entidad_id, cartografia_id);
    ANALYZE tmp_eq_contorno;

    CREATE TEMP TABLE tmp_eq_res (a bigint, b bigint, medida double precision);
    -- Par a par. El bloque con EXCEPTION solo lee: un fallo de GEOS no aborta el resto (y la
    -- subtransacción no gasta xid).
    FOR r IN
        SELECT p.a, p.b, fa.geom AS ga, fb.geom AS gb
          FROM tmp_eq_par p
          JOIN tmp_eq_contorno ka ON ka.entidad_id = p.a AND ka.cartografia_id = p.ca
          JOIN tmp_eq_contorno kb ON kb.entidad_id = p.b AND kb.cartografia_id = p.cb
          JOIN geo.entidad_frontera fa ON fa.id = ka.frontera_id
          JOIN geo.entidad_frontera fb ON fb.id = kb.frontera_id
         WHERE (p_criterio <> 'iou'
                OR least(ka.area_km2, kb.area_km2) >= p_umbral * greatest(ka.area_km2, kb.area_km2))
           AND fa.geom && fb.geom
    LOOP
        n_pares := n_pares + 1;
        v_ok := true;
        BEGIN
            v_dentro := p_criterio <> 'iso_3166_2'
                        OR (ST_Intersects(r.gb, ST_PointOnSurface(r.ga))
                            AND ST_Intersects(r.ga, ST_PointOnSurface(r.gb)));
            v_iou := NULL;
            IF v_dentro THEN
                SELECT least(1.0, greatest(0.0, i.area / nullif(ST_Area(r.ga) + ST_Area(r.gb) - i.area, 0)))
                  INTO v_iou
                  FROM (SELECT ST_Area(ST_Intersection(r.ga, r.gb)) AS area) i;
            END IF;
        EXCEPTION WHEN OTHERS THEN
            v_ok := false;
        END;
        IF NOT v_ok THEN
            n_fallos := n_fallos + 1;
        ELSIF v_dentro AND (p_criterio = 'iso_3166_2' OR v_iou >= p_umbral) THEN
            INSERT INTO tmp_eq_res VALUES (r.a, r.b, v_iou);
        END IF;
    END LOOP;
    SELECT count(*) INTO n_cand FROM tmp_eq_res;

    -- Al catálogo, con la canónica de cada par.
    WITH nuevas AS (
        INSERT INTO geo.entidad_equivalencia AS q (entidad_id, canonica_id, criterio, medida)
        SELECT CASE WHEN k.oa < k.ob THEN x.b ELSE x.a END,
               CASE WHEN k.oa < k.ob THEN x.a ELSE x.b END, p_criterio, x.medida
          FROM tmp_eq_res x
          CROSS JOIN LATERAL (SELECT geo.orden_canonica(x.a) AS oa, geo.orden_canonica(x.b) AS ob) k
        ON CONFLICT ((least(entidad_id, canonica_id)), (greatest(entidad_id, canonica_id)), criterio)
        DO UPDATE SET entidad_id = CASE WHEN q.aceptada THEN q.entidad_id ELSE EXCLUDED.entidad_id END,
                      canonica_id = CASE WHEN q.aceptada THEN q.canonica_id ELSE EXCLUDED.canonica_id END,
                      medida = EXCLUDED.medida, calculada_en = now()
         WHERE (q.medida, q.entidad_id) IS DISTINCT FROM (EXCLUDED.medida, EXCLUDED.entidad_id)
        RETURNING (xmax = 0) AS alta
    )
    SELECT count(*) FILTER (WHERE alta) INTO n_altas FROM nuevas;

    -- Fuera las no aceptadas que ya no salen, si este alcance las ve todas.
    IF p_criterio = 'iou' THEN
        DELETE FROM geo.entidad_equivalencia q
         WHERE q.criterio = 'iou' AND NOT q.aceptada
           AND EXISTS (SELECT 1 FROM geo.ubicacion_nivel u
                        WHERE u.entidad_id IN (q.entidad_id, q.canonica_id) AND u.pais_id = p_pais)
           AND NOT EXISTS (SELECT 1 FROM tmp_eq_res x
                            WHERE least(x.a, x.b) = least(q.entidad_id, q.canonica_id)
                              AND greatest(x.a, x.b) = greatest(q.entidad_id, q.canonica_id));
        GET DIAGNOSTICS n_bajas = ROW_COUNT;
    ELSIF p_pais IS NULL THEN
        DELETE FROM geo.entidad_equivalencia q
         WHERE q.criterio = 'iso_3166_2' AND NOT q.aceptada
           AND NOT EXISTS (SELECT 1 FROM tmp_eq_res x
                            WHERE least(x.a, x.b) = least(q.entidad_id, q.canonica_id)
                              AND greatest(x.a, x.b) = greatest(q.entidad_id, q.canonica_id));
        GET DIAGNOSTICS n_bajas = ROW_COUNT;
    END IF;

    DROP TABLE tmp_eq_par, tmp_eq_contorno, tmp_eq_res;
    criterio := p_criterio; pais_id := p_pais; pares := n_pares; candidatas := n_cand;
    altas := n_altas; bajas := n_bajas; fallidas := n_fallos;
    RETURN NEXT;
END $$;

COMMENT ON FUNCTION geo.calcular_equivalencias(text, bigint, double precision) IS
    'Candidatas de geo.entidad_equivalencia de un criterio (iso_3166_2 o iou) en un país (NULL = '
    'todos) con un umbral de IoU (171). Por diferencia; nunca acepta. Devuelve los pares que '
    'llegaron a cortarse, las candidatas, las altas, las bajas y los fallos de GEOS. La llama '
    'equivalencias-calcular, un país por transacción.';

-- Aceptar las candidatas de un criterio en un país (las que tienen un lado por debajo de él):
-- la decisión, como dato y repetible (comando equivalencias-aceptar). De cada entidad, la de
-- mayor medida; nada si la entidad ya tiene una aceptada. Devuelve cuántas acepta.
CREATE FUNCTION geo.aceptar_equivalencias(p_criterio text, p_pais bigint) RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
    n integer;
BEGIN
    IF p_pais IS NULL THEN
        RAISE EXCEPTION 'aceptar equivalencias exige un país';
    END IF;
    UPDATE geo.entidad_equivalencia q SET aceptada = true
     WHERE (q.entidad_id, q.canonica_id) IN (
               SELECT DISTINCT ON (c.entidad_id) c.entidad_id, c.canonica_id
                 FROM geo.entidad_equivalencia c
                WHERE c.criterio = p_criterio AND NOT c.aceptada
                  AND NOT EXISTS (SELECT 1 FROM geo.entidad_equivalencia o
                                   WHERE o.entidad_id = c.entidad_id AND o.aceptada)
                  AND EXISTS (SELECT 1 FROM geo.ubicacion_nivel u
                               WHERE u.entidad_id IN (c.entidad_id, c.canonica_id)
                                 AND u.pais_id = p_pais AND u.profundidad >= 1)
                ORDER BY c.entidad_id, c.medida DESC NULLS LAST, c.canonica_id)
       AND q.criterio = p_criterio;
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END $$;

COMMENT ON FUNCTION geo.aceptar_equivalencias(text, bigint) IS
    'Acepta las candidatas de un criterio con un lado por debajo de un país (171): de cada '
    'entidad, la de mayor medida, si aún no tiene una aceptada. El trigger pone canonica_id. '
    'Lo llama equivalencias-aceptar: la decisión del usuario (EE. UU., la del plan).';

-- Las aceptadas, a canonica_id. Sin cadenas (una canónica no tiene canónica; una entidad que
-- es canónica de otras no puede tener canónica) y sin dos unidades de una clase en una misma
-- cartografía a la vez (lo dice geo.ubicacion_nivel al aceptar).
CREATE FUNCTION geo.entidad_equivalencia_aplicar() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_e     bigint;
    v_c     bigint;
    v_clase bigint[];
BEGIN
    FOR v_e IN
        SELECT DISTINCT x
          FROM unnest(ARRAY[CASE WHEN TG_OP IN ('UPDATE', 'DELETE') THEN OLD.entidad_id END,
                            CASE WHEN TG_OP IN ('UPDATE', 'INSERT') THEN NEW.entidad_id END]) AS x
         WHERE x IS NOT NULL
    LOOP
        SELECT q.canonica_id INTO v_c
          FROM geo.entidad_equivalencia q WHERE q.entidad_id = v_e AND q.aceptada;
        IF v_c IS NOT NULL THEN
            IF (SELECT e.canonica_id FROM geo.entidad e WHERE e.id = v_c) IS NOT NULL THEN
                RAISE EXCEPTION 'equivalencia %→%: % tiene a su vez canónica', v_e, v_c, v_c
                    USING ERRCODE = 'check_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM geo.entidad e
                        WHERE e.canonica_id = v_e AND e.canonica_id IS NOT NULL) THEN
                RAISE EXCEPTION 'equivalencia %→%: % es la canónica de otras', v_e, v_c, v_e
                    USING ERRCODE = 'check_violation';
            END IF;
            -- En un array: con la función en un IN, el plan recorre ubicacion_nivel entera.
            v_clase := ARRAY(SELECT x FROM geo.equivalentes(v_c) AS x WHERE x <> v_e);
            IF EXISTS (SELECT 1
                         FROM geo.ubicacion_nivel b
                         JOIN geo.ubicacion_nivel a ON a.entidad_id = v_e
                                                   AND a.cartografia_id = b.cartografia_id
                                                   AND a.vigencia && b.vigencia
                        WHERE b.entidad_id = ANY (v_clase)) THEN
                RAISE EXCEPTION 'equivalencia %→%: la clase tendría dos unidades en una cartografía',
                    v_e, v_c USING ERRCODE = 'check_violation';
            END IF;
        END IF;
        UPDATE geo.entidad e SET canonica_id = v_c
         WHERE e.id = v_e AND e.canonica_id IS DISTINCT FROM v_c;
    END LOOP;
    RETURN NULL;
END $$;

CREATE TRIGGER trg_entidad_equivalencia_alta
    AFTER INSERT ON geo.entidad_equivalencia
    FOR EACH ROW WHEN (NEW.aceptada) EXECUTE FUNCTION geo.entidad_equivalencia_aplicar();
CREATE TRIGGER trg_entidad_equivalencia_cambio
    AFTER UPDATE OF entidad_id, canonica_id, aceptada ON geo.entidad_equivalencia
    FOR EACH ROW WHEN (OLD.aceptada OR NEW.aceptada)
    EXECUTE FUNCTION geo.entidad_equivalencia_aplicar();
CREATE TRIGGER trg_entidad_equivalencia_baja
    AFTER DELETE ON geo.entidad_equivalencia
    FOR EACH ROW WHEN (OLD.aceptada) EXECUTE FUNCTION geo.entidad_equivalencia_aplicar();

-- Una escritura directa en geo.entidad.canonica_id (sin pasar por las equivalencias) tampoco
-- puede dejar cadenas ni ciclos (D→E y E→D): la canónica no tiene canónica y una entidad que es
-- canónica de otras no la tiene. Solo salta si se escribe canonica_id no nula (WHEN y UPDATE OF):
-- las cargas, que no la tocan, no la pagan. Las comprobaciones de la clase (dos unidades en una
-- cartografía) siguen en el trigger de geo.entidad_equivalencia.
CREATE FUNCTION geo.entidad_canonica_sin_cadena() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF (SELECT e.canonica_id FROM geo.entidad e WHERE e.id = NEW.canonica_id) IS NOT NULL THEN
        RAISE EXCEPTION 'canonica_id %→%: % tiene a su vez canónica', NEW.id, NEW.canonica_id,
            NEW.canonica_id USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM geo.entidad e
                WHERE e.canonica_id = NEW.id AND e.canonica_id IS NOT NULL AND e.id <> NEW.id) THEN
        RAISE EXCEPTION 'canonica_id %→%: % es la canónica de otras', NEW.id, NEW.canonica_id,
            NEW.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

-- ── 3. Las lecturas de la 169, por la clase (las plpgsql; las SQL, en la sección 6) ──
-- La de la 169 con el ámbito en la cartografía: su fila o la de una equivalente.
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
    -- Desde la 171: la unidad de esa cartografía (la propia o una equivalente).
    IF v_ambito IS NOT NULL THEN
        v_ambito := coalesce(geo.entidad_en_cartografia(v_ambito, v_c, v_f), v_ambito);
    END IF;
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
    'una región o un país, el recuento es el de refrescar_niveles (lo vigente al refrescar). '
    'Desde la 171, el ámbito puede ser una equivalente de la unidad de esa cartografía.';

-- La de la 169 con el ámbito en la cartografía (su fila o la de una equivalente) y las ids de
-- entidad, padre y país canónicas. El nombre es el de la unidad de esa cartografía.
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
    -- Desde la 171: la unidad de esa cartografía (la propia o una equivalente).
    IF v_ambito IS NOT NULL THEN
        v_ambito := coalesce(geo.entidad_en_cartografia(v_ambito, v_c, v_f), v_ambito);
    END IF;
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
    ), otra AS MATERIALIZED (
        -- Las que tienen canónica: las aceptadas (el trigger las copia a geo.entidad). De la
        -- tabla pequeña y no de geo.entidad, cuyo plan depende de que canonica_id tenga
        -- estadísticas: sin ellas, recorre 1,27 M filas (72 ms más por llamada).
        SELECT q.entidad_id AS id, q.canonica_id FROM geo.entidad_equivalencia q WHERE q.aceptada
    )
    SELECT coalesce(e.canonica_id, s.entidad_id), e.nombre, coalesce(op.canonica_id, s.padre_id),
           coalesce(oq.canonica_id, s.pais_id), s.profundidad::integer, v_c,
           (SELECT count(*)::integer FROM geo.ubicacion_nivel h
             WHERE h.cartografia_id = v_c AND h.padre_id = s.entidad_id AND h.vigencia @> v_f)
      FROM sel s
      JOIN geo.entidad e ON e.id = s.entidad_id
      LEFT JOIN otra op ON op.id = s.padre_id
      LEFT JOIN otra oq ON oq.id = s.pais_id
     ORDER BY e.nombre, s.entidad_id;
END $$;

COMMENT ON FUNCTION geo.hijas_de(bigint, text, integer, date) IS
    'Unidades de una profundidad declarada bajo un ámbito (NULL = mundo) con la cartografía que '
    'le toca, en una fecha (169). Sin profundidad, el siguiente nivel (en el mundo, las raíces: '
    'las regiones de un_m49). Con nombre, padre, país y número de hijas en la cartografía. Desde '
    'la 171, el ámbito puede ser una equivalente de la unidad de esa cartografía, y entidad, '
    'padre y país son canónicos (geo.canonica); el nombre, el de la unidad en la cartografía.';

-- ── 4. Para decidir ─────────────────────────────────────────────────────────────────
CREATE VIEW geo.v_entidad_equivalencia AS
SELECT q.entidad_id, e.nombre, q.canonica_id, c.nombre AS canonica_nombre, q.criterio, q.medida,
       q.aceptada, q.calculada_en,
       (SELECT k.codigo FROM geo.entidad_codigo k
         WHERE k.entidad_id = coalesce(ue.pais_id, uc.pais_id) AND k.esquema = 'iso_3166_1_alpha3'
         ORDER BY k.primario DESC, k.codigo LIMIT 1) AS pais_iso3,
       coalesce(ue.pais_id, uc.pais_id) AS pais_id,
       ue.cartografias AS cartografias_entidad, uc.cartografias AS cartografias_canonica
  FROM geo.entidad_equivalencia q
  JOIN geo.entidad e ON e.id = q.entidad_id
  JOIN geo.entidad c ON c.id = q.canonica_id
  LEFT JOIN LATERAL (
      SELECT min(u.pais_id) AS pais_id,
             string_agg(u.cartografia_id || ':' || u.profundidad, ' ' ORDER BY u.cartografia_id)
               AS cartografias
        FROM geo.ubicacion_nivel u
       WHERE u.entidad_id = q.entidad_id AND u.vigencia @> current_date) ue ON true
  LEFT JOIN LATERAL (
      SELECT min(u.pais_id) AS pais_id,
             string_agg(u.cartografia_id || ':' || u.profundidad, ' ' ORDER BY u.cartografia_id)
               AS cartografias
        FROM geo.ubicacion_nivel u
       WHERE u.entidad_id = q.canonica_id AND u.vigencia @> current_date) uc ON true;

COMMENT ON VIEW geo.v_entidad_equivalencia IS
    'Las candidatas de geo.entidad_equivalencia con nombres, país (ISO-3) y en qué cartografías '
    'y a qué profundidad está cada lado (171): lo que hace falta para aceptarlas o no.';

-- ── 5. Antes del lock: permisos, recuento y las FK de las candidatas ────────────────
-- Permisos de la web (148), explícitos como en la 169. La web lee las equivalencias (y llama a
-- las tres lecturas nuevas: su GRANT, en la sección 6, tras crearlas); el cálculo y los triggers
-- escriben y son de la ingesta.
GRANT SELECT ON geo.entidad_equivalencia, geo.v_entidad_equivalencia TO app_web;

-- ¿Cabe validar aquí? Se cuenta antes del ACCESS EXCLUSIVE y se guarda para la sección 6. Se
-- cuenta la tabla entera, y por una columna sin índice (lee el montón, no un índice): así
-- geo.entidad queda en caché para el índice parcial de la sección 6, que la recorre bajo el
-- lock. En la BD del PC recién arrancada, leerla de disco ahí costó 2 s de los 2,1 de la
-- ventana; aquí fuera solo toma ACCESS SHARE.
SELECT set_config('datamaps.m171_validar',
                  ((SELECT count(e.actualizado_en) FROM geo.entidad e) <= 100000)::text, true);

-- Las FK de las candidatas: SHARE ROW EXCLUSIVE sobre geo.entidad (no deja escribir en ella,
-- sí leer) desde aquí; en el CREATE TABLE, durante toda la migración.
ALTER TABLE geo.entidad_equivalencia
    ADD CONSTRAINT entidad_equivalencia_entidad_fkey FOREIGN KEY (entidad_id)
        REFERENCES geo.entidad(id) ON DELETE CASCADE,
    ADD CONSTRAINT entidad_equivalencia_canonica_fkey FOREIGN KEY (canonica_id)
        REFERENCES geo.entidad(id) ON DELETE CASCADE;

-- ── 6. Bajo el ACCESS EXCLUSIVE de geo.entidad: la columna y lo que la nombra ──────
-- Solo catálogo y el índice: la columna sin defecto, la FK y el CHECK NOT VALID, el índice
-- parcial (un recorrido de la tabla), el trigger y las funciones SQL que nombran
-- canonica_id o llaman a las que la nombran (el cuerpo de una SQL se comprueba al crearla).
ALTER TABLE geo.entidad
    ADD COLUMN canonica_id bigint,
    ADD CONSTRAINT entidad_canonica_fkey FOREIGN KEY (canonica_id)
        REFERENCES geo.entidad(id) ON DELETE SET NULL NOT VALID,
    ADD CONSTRAINT entidad_canonica_distinta CHECK (canonica_id <> id) NOT VALID;
-- Lo pide la FK (borrar una entidad busca quién la tiene por canónica) y geo.equivalentes.
CREATE INDEX ix_entidad_canonica ON geo.entidad (canonica_id) WHERE canonica_id IS NOT NULL;

COMMENT ON COLUMN geo.entidad.canonica_id IS
    'La entidad canónica de este territorio (171): NULL = es la suya. La pone el trigger de '
    'geo.entidad_equivalencia con las aceptadas; una canónica no tiene a su vez canónica.';

CREATE FUNCTION geo.canonica(p_entidad bigint) RETURNS bigint
LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT coalesce(e.canonica_id, e.id) FROM geo.entidad e WHERE e.id = p_entidad
$$;

COMMENT ON FUNCTION geo.canonica(bigint) IS
    'La entidad canónica (171): COALESCE(canonica_id, id). NULL si la entidad no existe. En una '
    'consulta de muchas filas, mejor coalesce(e.canonica_id, e.id) con geo.entidad ya unida.';

CREATE FUNCTION geo.equivalentes(p_entidad bigint) RETURNS SETOF bigint
LANGUAGE sql STABLE PARALLEL SAFE AS $$
    WITH c AS (SELECT geo.canonica(p_entidad) AS id)
    SELECT c.id FROM c WHERE c.id IS NOT NULL
    UNION ALL
    SELECT e.id FROM c JOIN geo.entidad e ON e.canonica_id = c.id AND e.canonica_id IS NOT NULL
$$;

COMMENT ON FUNCTION geo.equivalentes(bigint) IS
    'La clase de una entidad (171): su canónica y las que la tienen por canónica. Sin '
    'equivalencias, la propia entidad.';

CREATE FUNCTION geo.entidad_en_cartografia(p_entidad bigint, p_cartografia text,
                                           p_fecha date DEFAULT NULL) RETURNS bigint
LANGUAGE sql STABLE AS $$
    SELECT coalesce(
        (SELECT p_entidad
          WHERE EXISTS (SELECT 1 FROM geo.ubicacion_nivel u
                         WHERE u.cartografia_id = p_cartografia AND u.entidad_id = p_entidad
                           AND u.vigencia @> coalesce(p_fecha, current_date))),
        -- Miembro a miembro de la clase (pocos), con una subconsulta escalar por cada uno: con
        -- EXISTS o IN, el plan genérico de la función (cartografia_id = $2 estimado en ~1.000
        -- filas) hace un hash de toda la cartografía (950.000 filas, 0,3 s por llamada).
        (SELECT x
           FROM geo.equivalentes(p_entidad) AS x
          WHERE x <> p_entidad
            AND (SELECT true FROM geo.ubicacion_nivel u
                  WHERE u.cartografia_id = p_cartografia AND u.entidad_id = x
                    AND u.vigencia @> coalesce(p_fecha, current_date)
                  LIMIT 1)
          ORDER BY x
          LIMIT 1))
$$;

COMMENT ON FUNCTION geo.entidad_en_cartografia(bigint, text, date) IS
    'La entidad de la clase de p_entidad que está en la cartografía en la fecha (171): la '
    'propia si está; si no, una equivalente (la de id menor). NULL = ninguna. Es la fila de '
    'geo.ubicacion_nivel, que sigue por entidad cruda, de un territorio en esa cartografía.';

-- La de la 169 buscando el camino en las filas de la clase (antes, la de la elegida).
CREATE OR REPLACE FUNCTION geo.cartografia_de(p_ambito bigint, p_elegida text DEFAULT NULL) RETURNS text
LANGUAGE sql STABLE AS $$
    WITH camino AS (
        SELECT u.camino
          FROM geo.ubicacion_nivel u
         WHERE u.entidad_id IN (SELECT x FROM geo.equivalentes(p_ambito) AS x)
         ORDER BY (u.cartografia_id = p_elegida) DESC NULLS LAST, (u.entidad_id = p_ambito) DESC,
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
    'más cercano (el propio o un antepasado) con filas en geo.ambito_cartografia. NULL = mundo. '
    'Desde la 171, el camino se busca en las filas de su clase (geo.equivalentes).';

-- La de la 169 con la fila de la clase en la cartografía si la propia no está.
CREATE OR REPLACE FUNCTION geo.profundidad_de(p_ambito bigint, p_cartografia text, p_fecha date DEFAULT NULL)
RETURNS integer
LANGUAGE sql STABLE AS $$
    SELECT CASE
        WHEN p_ambito IS NULL
          OR (SELECT e.clase FROM geo.entidad e WHERE e.id = p_ambito) = 'mundo'
            THEN (SELECT least(coalesce(min(f.profundidad_desde), 0), 0) - 1
                    FROM geo.cartografia_fuente f)
        WHEN (SELECT e.clase FROM geo.entidad e WHERE e.id = p_ambito) = 'pais' THEN 0
        ELSE coalesce(
            (SELECT u.profundidad
               FROM geo.ubicacion_nivel u
              WHERE u.cartografia_id = p_cartografia AND u.entidad_id = p_ambito
                AND u.vigencia @> coalesce(p_fecha, current_date)
              LIMIT 1),
            (SELECT u.profundidad
               FROM geo.ubicacion_nivel u
              WHERE u.cartografia_id = p_cartografia
                AND u.entidad_id = geo.entidad_en_cartografia(p_ambito, p_cartografia, p_fecha)
                AND u.vigencia @> coalesce(p_fecha, current_date)
              LIMIT 1))
    END
$$;

COMMENT ON FUNCTION geo.profundidad_de(bigint, text, date) IS
    'Profundidad declarada de un ámbito en una cartografía (169): país 0; mundo (NULL o clase '
    'mundo) uno por encima de la fuente más alta (hoy -3); el resto, la de su fila de '
    'geo.ubicacion_nivel en la fecha (desde la 171, o la de una equivalente). NULL = no está en '
    'esa cartografía.';

-- La de la 169 con la canónica.
CREATE OR REPLACE FUNCTION geo.ubicacion_de(p_token text, p_fecha date DEFAULT NULL) RETURNS bigint
LANGUAGE sql STABLE AS $$
    WITH t AS (
        SELECT left(x, strpos(x, ':') - 1) AS prefijo, substr(x, strpos(x, ':') + 1) AS codigo
          FROM (SELECT btrim(p_token, E' \t\r\n') AS x) s
         WHERE strpos(x, ':') > 1 AND strpos(x, ':') < length(x)
    )
    SELECT geo.canonica(CASE
        WHEN t.prefijo !~ '^[a-z][a-z0-9_]{0,31}$' OR t.codigo !~ '^[A-Za-z0-9_.:-]{1,64}$'
            THEN NULL
        WHEN t.prefijo = 'id'
            THEN (SELECT e.id FROM geo.entidad e
                   WHERE e.id = CASE WHEN t.codigo ~ '^[0-9]{1,15}$' THEN t.codigo::bigint END)
        WHEN EXISTS (SELECT 1 FROM indicadores.nivel_esquema ne WHERE ne.nivel = t.prefijo)
            THEN indicadores.resolver_entidad(t.prefijo, t.codigo, p_fecha)
        ELSE geo.entidad_por_codigo(t.prefijo, t.codigo, p_fecha)
    END)
      FROM t
$$;

COMMENT ON FUNCTION geo.ubicacion_de(text, date) IS
    'Entidad canónica de un token (169; canónica desde la 171): id:N, nivel:codigo '
    '(indicadores.nivel_esquema, como /api/gobierno) o esquema:codigo (geo.entidad_codigo). '
    'Gramática de web/lib/core/peticionGobierno.ts: se parte por el primer «:». NULL = no resuelve.';

CREATE TRIGGER trg_entidad_canonica
    BEFORE INSERT OR UPDATE OF canonica_id ON geo.entidad
    FOR EACH ROW WHEN (NEW.canonica_id IS NOT NULL)
    EXECUTE FUNCTION geo.entidad_canonica_sin_cadena();

GRANT EXECUTE ON FUNCTION geo.canonica(bigint), geo.equivalentes(bigint),
                          geo.entidad_en_cartografia(bigint, text, date)
    TO app_web;

-- Con pocas entidades (el baseline vacío, una BD de tests) se validan ya la FK y el CHECK (el
-- recuento, de antes del lock); en una BD con datos lo hace equivalencias-calcular (ver la
-- cabecera).
DO $$
BEGIN
    IF current_setting('datamaps.m171_validar', true) = 'true' THEN
        ALTER TABLE geo.entidad VALIDATE CONSTRAINT entidad_canonica_fkey;
        ALTER TABLE geo.entidad VALIDATE CONSTRAINT entidad_canonica_distinta;
    END IF;
END $$;
