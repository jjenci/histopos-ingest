-- 170 · Geometría a varias resoluciones con índice espacial (fase 3 de la generalización).
--
-- POR QUÉ. La app sirve hoy cada nivel desde su tabla (geo.municipio, geo.seccion_censal,
-- world.country_boundary, world.admin_area…), simplificando en vivo o leyendo una columna
-- precalculada cuya tolerancia es una constante en dos sitios (TOLERANCIA_GEOM_SIMPLE_PAIS en
-- web/lib/queries.ts frente a la columna generada de la 031: API-67; el CASE por origen de la
-- 132: ING-36). Leer lo mismo del modelo único, geo.entidad_frontera (4,6 GB, una fila por
-- entidad, fuente y vigencia, sin índice espacial), empata en caliente pero pierde 3-27 veces
-- en frío (plan de la fase 3, § 1): las filas de un nivel están dispersas entre 1,1 M y cada
-- una trae su geometría cruda. Aquí va una tabla compacta con la geometría ya simplificada a
-- cada tolerancia del catálogo, ordenada por (fuente, resolución, entidad) y con índice
-- espacial: la que leerá /api/geom general (S3) y la que acaba con las constantes.
--
-- QUÉ AÑADE.
--   geo.resolucion                  el catálogo de tolerancias (grados), como dato.
--   geo.frontera_resolucion         una fila por (frontera, resolución): la geometría
--                                   simplificada, sus puntos, y la entidad, fuente y vigencia de
--                                   la frontera (copiadas, para leer sin volver a
--                                   geo.entidad_frontera). PK (fuente, resolución, entidad,
--                                   frontera) con n_puntos incluido; GiST por fuente,
--                                   resolución y geometría.
--   geo.calcular_resoluciones(ids)  (re)calcula las filas de unas fronteras.
--   geo.lote_resoluciones(f, d, p)  el siguiente lote de fronteras pendientes de una fuente.
--   geo.refrescar_resoluciones(f, d, p)  un lote: elige y calcula; devuelve hasta dónde llegó.
--   geo.fuentes_resoluciones()      las fuentes que se materializan por defecto.
--   geo.resolucion_de(t)            la resolución del catálogo para una tolerancia pedida.
--   geo.geometria_resolucion(…)     LA lectura: geometría de unas entidades (o de un bbox) a una
--                                   tolerancia, en dos pasos (exacta y, si falta, la nativa).
--   geo.puntos_resolucion(…)        lo que pesaría servirlas a cada tolerancia (unidades y
--                                   vértices), sin leer geometría: el presupuesto de § B.3.
--   geo.geos_con_fallo()            si la GEOS del servidor tumba backends al simplificar.
--   geo.sincronizar_subregion_boundary()  copia world.subregion_boundary a geo.entidad_frontera.
--   un trigger en geo.entidad_frontera que mantiene al día lo ya calculado.
--
-- LAS RESOLUCIONES. Las del plan (0,05 · 0,02 · 0,01 · 0,005 · 0,003 · 0,002 · 0,0008 · 0,0006 ·
-- 0,0002) más tres que la app también usa: 0,0025, 0,00125 y 0,000625, las de ADM3, ADM4 y
-- ADM5 (`simplifyDivisiones` en web/lib/core/tolerancias.ts: 0,01 / 2^(p-1)). Lo que pide hoy
-- cada nivel (`politicaGeom`, `/api/geom`): país y subregión 0,05; nación 0,02; CCAA, ADM1 y
-- municipios de España 0,01; provincia y ADM2 0,005; municipios de una CCAA 0,003;
-- circunscripciones 0,002 (0,01 las municipales); municipios de una provincia 0,0008;
-- secciones de una provincia o de un bbox inclinado 0,0006; secciones de un municipio o de un
-- bbox de pantalla 0,0002. `/api/geom/efectiva` usa la del nivel del padre.
--
-- PARIDAD. Cada fila es ST_Multi(ST_SimplifyPreserveTopology(geom, tolerancia)) sobre la geom
-- de la frontera, la misma operación que hace hoy la app en vivo, y la misma que generó las
-- columnas precalculadas que sirve (031: country_boundary.geom_simple a 0,05; 056 y
-- sincronizar_admin_area: admin_area.geom_simplificada a su simplify_tolerance). Se guarda sin
-- redondear: el redondeo a 6 decimales es del lector (ST_AsGeoJSON(geom, 6)), como hoy.
--
-- LA NATIVA. Solo polígonos, y de cada frontera solo las resoluciones a partir de su
-- nativa: se calcula de la más gruesa a la más fina y se para en la primera que ya no quita
-- ningún punto (su n_puntos es el de la cruda: es la cruda). Esa fila lleva `nativa`, y vale
-- para cualquier tolerancia más fina: una frontera de 40 puntos no se guarda doce veces. Si
-- ninguna llega a la cruda, la nativa es la más fina del catálogo. Quien lee una tolerancia t
-- toma, de cada frontera, la fila de t o, si no la tiene, su nativa (la única de tolerancia
-- mayor que t con `nativa`). Como lo que simplifica a t sin quitar nada tampoco quita nada a
-- una tolerancia menor, el resultado es el mismo que simplificar en vivo a t.
--
-- SUBREGIONES. world.subregion_boundary (055) une por fuente las fronteras de país y la app
-- sirve de ella `geom_simple` (la unión de los países a 0,05) simplificada a la tolerancia
-- pedida. Sus 23 subregiones (por cada fuente que tenga países) pasan a geo.entidad_frontera
-- con origen world.subregion_boundary, con esa misma geometría como `geom`, para que su
-- resolución sea la que se sirve hoy. La unión de las crudas (sb.geom) no la lee nadie y no se
-- copia. La copia la rehace geo.sincronizar_subregion_boundary(), que ahora llama también
-- world.refrescar_subregiones() (la app la pide tras cambiar contornos de país, 148).
--
-- AL DÍA. Triggers en geo.entidad_frontera. Por fila (BEFORE): si cambia la geometría de un
-- polígono (antes o después), va a geo.frontera_resolucion_cola (pendiente; hasta recalcularla se
-- sirve la anterior), esté calculada o no: un resoluciones-refrescar puede estar calculándola con
-- la geometría vieja sin haber confirmado, y sus filas no se ven todavía. Si cambian entidad,
-- fuente o vigencia, se copian a sus filas; si no había ninguna que copiar, también a la cola
-- (por lo mismo: las que se están calculando no se ven). Las fronteras encoladas o dadas de alta
-- se apuntan en una variable de la transacción. Por sentencia: si son 50 o menos, la GEOS es
-- buena y no hay un resoluciones-refrescar en marcha (el mismo candado consultivo), calcula en
-- el acto las pendientes de las fuentes por defecto:
-- la gestión de contornos y los cargadores que escriben fila a fila (elecciones) quedan al día al
-- confirmar. Una sentencia mayor (sincronizar_admin_area, una recarga del mundo) no simplifica
-- ni borra nada: calcular cuesta ~19 ms por frontera (una recarga de gbOpen pasaría de ~8 min a
-- ~4,7 h) y borrar sus filas, su TOAST; lo pendiente lo recoge resoluciones-refrescar. Borrar
-- una frontera borra sus filas (ON DELETE CASCADE, por el índice de frontera_id); la que deja
-- de ser polígono pierde las suyas en el siguiente cálculo (sale de la cola).
--
-- LA LECTURA. geo.geometria_resolucion(fuente, tolerancia, entidades | bbox, fecha) resuelve la
-- tolerancia a una resolución del catálogo (la más gruesa que no pase de la pedida) como smallint
-- (con un entero, btree_gist no usa el GiST) y lee en dos pasos: la fila de esa resolución y,
-- aparte, la nativa más gruesa de las que no la tienen. No hace falta antijoin: una frontera
-- tiene fila en r si y solo si su nativa es de r o más fina, así que las que faltan son las de
-- nativa más gruesa (un índice parcial WHERE nativa, btree y GiST). Leerlo en una consulta con
-- `OR nativa` trae las filas de todas las resoluciones más gruesas y llegó a 38-109 s en frío con
-- las secciones de una provincia. geo.puntos_resolucion da, para cada tolerancia del catálogo,
-- cuántas unidades y vértices saldrían con la misma regla, solo con índices.
-- POR BBOX, como la app: entra la frontera cuya CRUDA toca el bbox. La simplificada a t es un
-- subconjunto de sus vértices (su caja cabe en la de la cruda) y la cruda no se aparta más de t
-- de ella; así que entra seguro la simplificada que toca el bbox, y de las que no, solo puede
-- entrar la que toca el bbox ampliado en t: de esas (la franja del borde) se mira la caja de la
-- cruda (&& lee solo la cabecera). Con la simplificada sola, a 0,05 se perdían las unidades del
-- borde. La nativa de una resolución más gruesa ya es la cruda.
--
-- EL RELLENO VA FUERA. golang-migrate ejecuta el fichero como una transacción; calcular aquí
-- ~60 M puntos a doce tolerancias tendría la migración abierta muchos minutos. Así que en una
-- BD grande la migración solo crea el esquema y copia las subregiones, y `datamaps_ingest.cli
-- resoluciones-refrescar` (geo.refrescar_resoluciones por lotes de ~2 M puntos, un COMMIT por
-- lote) lo llena después. Mientras, la tabla está vacía y la app de main no la lee. Con menos
-- de 20.000 fronteras (el baseline, una BD de tests) se llena aquí.
--
-- GEOS 3.12.0-3.12.2 lee un segmento ya liberado al quitar extremos de anillo en
-- ST_SimplifyPreserveTopology (GH-1107; corregido en 3.12.3 por GH-1110): algunas fronteras
-- simplifican distinto según la memoria del backend y a veces el backend muere con señal 11, lo
-- que reinicia Postgres entero (en una copia de la BD del PC con 16-3.4-alpine, GEOS 3.12.2, el
-- relleno tumbó el backend más de veinte veces). datamaps-db pasó a postgis/postgis:16-3.5-alpine
-- (GEOS 3.14.1) el 2026-11-11; otra BD puede seguir en 3.12.x. Con esas versiones
-- (geo.geos_con_fallo()) nada de lo automático simplifica: el trigger deja la frontera pendiente
-- y el relleno de una BD pequeña no se hace aquí; resoluciones-refrescar no arranca (salvo
-- --geos-con-fallo, para una copia desechable).
--
-- QUÉ FUENTES. Por defecto, las de las cartografías sin fecha de geo.cartografia_fuente: las
-- cartografías con fecha (OpenHistoricalMap y las cuatro de la 160) las sirven las funciones
-- históricas (plan § A.2) y sus lindes (1,6 GB, 106 M puntos) no se materializan salvo que se
-- pida su fuente a mano. Los polígonos de OpenHistoricalMap son la fuente `openhistoricalmap`
-- (de hist.territory_shape); `ohm_openhistoricalmap` son puntos (la jerarquía de la
-- sincronización con OHM) y no entran nunca.
--
-- SIN GiST EN geo.entidad_frontera.geom, a propósito: un índice espacial sobre 4,6 GB de
-- crudas cuesta lo mismo de mantener y no lo usaría nadie. Lo espacial se pregunta a
-- geo.frontera_resolucion (queda dicho en el comentario de la columna).
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío. Locks hasta el
-- COMMIT (segundos): SHARE (el índice ix_frontera_fuente, que se construye leyendo la tabla) y
-- SHARE ROW EXCLUSIVE (las FK y los triggers nuevos) sobre geo.entidad_frontera: bloquean
-- escrituras, no lecturas; ROW EXCLUSIVE por las 46 filas de subregiones, y SHARE UPDATE
-- EXCLUSIVE por el comentario.

-- ── 1. El catálogo de resoluciones ───────────────────────────────────────────────────
CREATE TABLE geo.resolucion (
    id          smallint PRIMARY KEY,
    tolerancia  double precision NOT NULL UNIQUE CHECK (tolerancia > 0 AND tolerancia < 1)
);

COMMENT ON TABLE geo.resolucion IS
    'Tolerancias de simplificación (grados) a las que se materializa la geometría (170). El id '
    'no ordena: ordena la tolerancia. Incluye todas las que pide la app (paridad exacta).';

INSERT INTO geo.resolucion (id, tolerancia) VALUES
    (1, 0.05), (2, 0.02), (3, 0.01), (4, 0.005), (5, 0.003), (6, 0.0025), (7, 0.002),
    (8, 0.00125), (9, 0.0008), (10, 0.000625), (11, 0.0006), (12, 0.0002);

-- ── 2. La geometría a cada resolución ───────────────────────────────────────────────
-- Sin FK a geo.entidad: es copia de la de la frontera (que sí la tiene) y comprobarla
-- bloquearía filas de geo.entidad en cada lote.
CREATE TABLE geo.frontera_resolucion (
    frontera_id    bigint NOT NULL
                   REFERENCES geo.entidad_frontera(id) ON DELETE CASCADE,
    resolucion_id  smallint NOT NULL
                   REFERENCES geo.resolucion(id) ON UPDATE CASCADE ON DELETE CASCADE,
    entidad_id     bigint NOT NULL,
    fuente_id      text NOT NULL,
    vigencia       daterange NOT NULL,
    nativa         boolean NOT NULL DEFAULT false,
    n_puntos       integer NOT NULL CHECK (n_puntos > 0),
    geom           geometry(MultiPolygon, 4326) NOT NULL,
    CONSTRAINT frontera_resolucion_pkey
        PRIMARY KEY (fuente_id, resolucion_id, entidad_id, frontera_id) INCLUDE (n_puntos, vigencia)
);

-- Para el CASCADE y el trigger (sin él, borrar una frontera recorrería la tabla).
CREATE INDEX ix_frontera_resolucion_frontera ON geo.frontera_resolucion (frontera_id);
-- Espacial: por fuente y resolución delante (btree_gist), para que un bbox de secciones no
-- recorra las otras once resoluciones ni las fronteras de los países de alrededor.
CREATE INDEX gix_frontera_resolucion_geom
    ON geo.frontera_resolucion USING gist (fuente_id, resolucion_id, geom);
-- Las nativas (una por frontera): lo pendiente (geo.lote_resoluciones, un antijoin por
-- (fuente, entidad, frontera)) y el segundo paso de la lectura, por entidad o por bbox. Con
-- n_puntos y vigencia incluidos, geo.puntos_resolucion no toca el heap.
CREATE INDEX ix_frontera_resolucion_nativa
    ON geo.frontera_resolucion (fuente_id, entidad_id, resolucion_id, frontera_id)
    INCLUDE (n_puntos, vigencia) WHERE nativa;
CREATE INDEX gix_frontera_resolucion_nativa
    ON geo.frontera_resolucion USING gist (fuente_id, resolucion_id, geom) WHERE nativa;

-- Fronteras poligonales cuya geometría cambió (o su entidad, fuente o vigencia, sin filas a las
-- que copiarlas) y no se han recalculado: pendientes. Sus filas siguen (se sirve la geometría
-- anterior hasta el refresco): borrarlas en el acto obliga a borrar su TOAST (en una copia de la
-- BD del PC, 5.162 ADM1/ADM2 de CGAZ: +528 s).
CREATE TABLE geo.frontera_resolucion_cola (
    frontera_id  bigint PRIMARY KEY REFERENCES geo.entidad_frontera(id) ON DELETE CASCADE,
    desde        timestamptz NOT NULL DEFAULT now()
);

-- Las fronteras de una fuente en orden de entidad sin leer el heap de geo.entidad_frontera: lo
-- pendiente de geo.lote_resoluciones (antijoin con las nativas). Sin él, una pasada sin trabajo
-- lee las filas de la fuente una a una (CGAZ en frío: 364 MB y 47 s en una copia de la BD del
-- PC). Un btree pequeño; el índice espacial sigue sin hacerse (ver el comentario de geom).
CREATE INDEX ix_frontera_fuente
    ON geo.entidad_frontera (fuente_id, entidad_id, id) INCLUDE (n_puntos);

COMMENT ON TABLE geo.frontera_resolucion_cola IS
    'Fronteras poligonales cambiadas que aún no se han recalculado (170): pendientes para '
    'geo.lote_resoluciones; mientras, se sirve su geometría anterior.';

COMMENT ON TABLE geo.frontera_resolucion IS
    'Geometría de cada frontera poligonal de geo.entidad_frontera simplificada a las '
    'tolerancias de geo.resolucion (170): ST_Multi(ST_SimplifyPreserveTopology(geom, t)), lo '
    'mismo que la app hacía en vivo. De cada frontera, de la más gruesa hasta su nativa. La '
    'llenan resoluciones-refrescar (geo.refrescar_resoluciones) y el trigger de '
    'geo.entidad_frontera. La lee /api/geom general (fase 3, S3).';
COMMENT ON COLUMN geo.frontera_resolucion.nativa IS
    'La más fina guardada de la frontera: igual a la cruda (simplificar ya no quitaba puntos) '
    'o la más fina del catálogo. Vale para cualquier tolerancia más fina que la suya.';
COMMENT ON COLUMN geo.frontera_resolucion.n_puntos IS
    'ST_NPoints(geom): los vértices que pesa servirla (presupuesto de /api/geom, plan § B.3).';
COMMENT ON COLUMN geo.frontera_resolucion.vigencia IS
    'La de la frontera (copia; la mantiene el trigger de geo.entidad_frontera).';
COMMENT ON COLUMN geo.entidad_frontera.geom IS
    'La forma cruda. Sin índice espacial a propósito (170): lo espacial se pregunta a '
    'geo.frontera_resolucion, que la tiene simplificada y con GiST.';

-- ── 3. El cálculo ───────────────────────────────────────────────────────────────────
-- ¿La GEOS del servidor (o la que se pase) es de las que tumban backends al simplificar? La
-- quita de extremos de anillo llegó en la 3.12.0 (GH-784) y la arregló la 3.12.3 (GH-1110).
-- La misma regla que datamaps_ingest.resoluciones.geos_con_fallo.
CREATE FUNCTION geo.geos_con_fallo(p_version text DEFAULT NULL) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT v >= ARRAY[3, 12, 0] AND v < ARRAY[3, 12, 3]
      FROM (SELECT (ARRAY(
                SELECT coalesce(nullif(regexp_replace(x.n, '[^0-9].*$', ''), ''), '0')::integer
                  FROM unnest((string_to_array(split_part(
                           coalesce(p_version, postgis_geos_version()), '-', 1), '.'))[1:3])
                       WITH ORDINALITY AS x(n, i)
                 ORDER BY x.i) || ARRAY[0, 0, 0])[1:3] AS v) s
$$;

COMMENT ON FUNCTION geo.geos_con_fallo(text) IS
    'Si la GEOS (la del servidor sin argumento) es 3.12.0-3.12.2, que tumba backends en '
    'ST_SimplifyPreserveTopology (GH-1107, arreglado en 3.12.3) (170). Con ella el trigger de '
    'geo.entidad_frontera no simplifica y la migración no rellena.';

-- De unas fronteras: fuera sus filas y, si son polígonos, de la tolerancia más gruesa a la más
-- fina hasta la nativa. Cada pasada inserta en orden (fuente, entidad, frontera): con la
-- resolución por fuera, la tabla queda casi en el orden de la PK sin CLUSTER.
CREATE FUNCTION geo.calcular_resoluciones(p_fronteras bigint[])
RETURNS TABLE (fronteras integer, filas integer, puntos bigint)
LANGUAGE plpgsql AS $$
#variable_conflict use_column
DECLARE
    v_activas bigint[];
    v_r       record;
    v_fina    smallint := (SELECT r.id FROM geo.resolucion r ORDER BY r.tolerancia LIMIT 1);
    n_filas   integer := 0;
    n_puntos  bigint := 0;
    n         integer;
    p         bigint;
BEGIN
    DELETE FROM geo.frontera_resolucion x WHERE x.frontera_id = ANY (p_fronteras);
    DELETE FROM geo.frontera_resolucion_cola c WHERE c.frontera_id = ANY (p_fronteras);
    v_activas := ARRAY(SELECT f.id FROM geo.entidad_frontera f
                        WHERE f.id = ANY (p_fronteras)
                          AND GeometryType(f.geom) = 'MULTIPOLYGON' AND NOT ST_IsEmpty(f.geom));
    fronteras := cardinality(v_activas);
    FOR v_r IN SELECT r.id, r.tolerancia FROM geo.resolucion r ORDER BY r.tolerancia DESC LOOP
        EXIT WHEN cardinality(v_activas) = 0;
        WITH nuevas AS (
            INSERT INTO geo.frontera_resolucion AS x
                   (frontera_id, resolucion_id, entidad_id, fuente_id, vigencia, nativa,
                    n_puntos, geom)
            SELECT s.id, v_r.id, s.entidad_id, s.fuente_id, s.vigencia,
                   ST_NPoints(s.g) >= s.n_cruda OR v_r.id = v_fina, ST_NPoints(s.g), s.g
              FROM (SELECT f.id, f.entidad_id, f.fuente_id, f.vigencia,
                           coalesce(f.n_puntos, ST_NPoints(f.geom)) AS n_cruda,
                           ST_Multi(ST_SimplifyPreserveTopology(f.geom, v_r.tolerancia))
                               ::geometry(MultiPolygon, 4326) AS g
                      FROM geo.entidad_frontera f
                     WHERE f.id = ANY (v_activas)
                     ORDER BY f.fuente_id, f.entidad_id, f.id) s
            RETURNING x.frontera_id, x.nativa, x.n_puntos
        )
        SELECT count(*)::integer, coalesce(sum(w.n_puntos), 0),
               coalesce(array_agg(w.frontera_id) FILTER (WHERE NOT w.nativa), '{}')
          INTO n, p, v_activas
          FROM nuevas w;
        n_filas := n_filas + n;
        n_puntos := n_puntos + p;
    END LOOP;
    filas := n_filas;
    puntos := n_puntos;
    RETURN NEXT;
END $$;

COMMENT ON FUNCTION geo.calcular_resoluciones(bigint[]) IS
    'Rehace las filas de geo.frontera_resolucion de unas fronteras (170): borra las suyas y, si '
    'son polígonos, simplifica la cruda a cada tolerancia de geo.resolucion, de la más gruesa a '
    'la nativa. Devuelve fronteras poligonales, filas y puntos escritos.';

-- El siguiente lote de una fuente: sus fronteras pendientes (poligonales sin fila nativa, o en la
-- cola porque cambiaron) con
-- entidad_id > p_desde, en orden de entidad, hasta sumar p_puntos puntos crudos (NULL = sin
-- tope) y siempre con todas las fronteras de la última entidad. `hasta` = la última entidad del
-- lote (NULL = no queda nada después). Con p_rehacer, también las ya calculadas (tras cambiar el
-- catálogo de resoluciones). Por conjuntos: un antijoin con el índice de nativas y sin leer
-- geometría (polígono no vacío = n_puntos >= 4: los puntos tienen 1 y las vacías 0); el tipo
-- exacto lo vuelve a mirar geo.calcular_resoluciones. Las de la cola entran aunque ya no sean
-- polígonos: calcularlas borra sus filas y las saca de la cola (si no, se quedarían en ella).
CREATE FUNCTION geo.lote_resoluciones(p_fuente text, p_desde bigint DEFAULT NULL,
                                      p_puntos bigint DEFAULT 2000000,
                                      p_rehacer boolean DEFAULT false)
RETURNS TABLE (fronteras bigint[], hasta bigint)
LANGUAGE sql STABLE AS $$
    WITH pendientes AS (
        SELECT f.id, f.entidad_id, coalesce(f.n_puntos, 4)::bigint AS n
          FROM geo.entidad_frontera f
         WHERE f.fuente_id = p_fuente
           AND f.entidad_id > coalesce(p_desde, -9223372036854775808)
           AND ((coalesce(f.n_puntos, 4) >= 4
                 AND (p_rehacer
                      OR NOT EXISTS (SELECT 1 FROM geo.frontera_resolucion x
                                      WHERE x.fuente_id = f.fuente_id
                                        AND x.entidad_id = f.entidad_id
                                        AND x.frontera_id = f.id AND x.nativa)))
                OR EXISTS (SELECT 1 FROM geo.frontera_resolucion_cola c
                            WHERE c.frontera_id = f.id))
    ), acumulado AS (
        -- Puntos de las entidades anteriores: una entidad entra si empieza antes del tope.
        SELECT p.id, p.entidad_id,
               sum(p.n) OVER (ORDER BY p.entidad_id RANGE UNBOUNDED PRECEDING)
                 - sum(p.n) OVER (PARTITION BY p.entidad_id) AS antes
          FROM pendientes p
    )
    SELECT coalesce(array_agg(a.id ORDER BY a.entidad_id, a.id)
                        FILTER (WHERE p_puntos IS NULL OR a.antes < p_puntos), '{}'),
           CASE WHEN p_puntos IS NOT NULL AND bool_or(a.antes >= p_puntos)
                THEN max(a.entidad_id) FILTER (WHERE a.antes < p_puntos) END
      FROM acumulado a
$$;

COMMENT ON FUNCTION geo.lote_resoluciones(text, bigint, bigint, boolean) IS
    'Siguiente lote de fronteras pendientes de una fuente (170): entidad_id > '
    'p_desde, hasta ~p_puntos puntos crudos. hasta = última entidad recorrida; NULL = fin.';

CREATE FUNCTION geo.refrescar_resoluciones(p_fuente text, p_desde bigint DEFAULT NULL,
                                           p_puntos bigint DEFAULT 2000000,
                                           p_rehacer boolean DEFAULT false)
RETURNS TABLE (hasta bigint, fronteras integer, filas integer, puntos bigint)
LANGUAGE plpgsql AS $$
#variable_conflict use_column
DECLARE
    v_ids bigint[];
    v_hasta bigint;
BEGIN
    SELECT l.fronteras, l.hasta INTO v_ids, v_hasta
      FROM geo.lote_resoluciones(p_fuente, p_desde, p_puntos, p_rehacer) l;
    hasta := v_hasta;
    SELECT c.fronteras, c.filas, c.puntos INTO fronteras, filas, puntos
      FROM geo.calcular_resoluciones(v_ids) c;
    RETURN NEXT;
END $$;

COMMENT ON FUNCTION geo.refrescar_resoluciones(text, bigint, bigint, boolean) IS
    'Un lote de geo.frontera_resolucion de una fuente (170): elige las pendientes '
    '(geo.lote_resoluciones) y las calcula. Se llama otra vez con p_desde = hasta hasta que '
    'hasta sea NULL, con un COMMIT entre lotes (lo hace resoluciones-refrescar).';

-- Las fuentes que se materializan por defecto: las de las cartografías sin fecha.
CREATE FUNCTION geo.fuentes_resoluciones() RETURNS SETOF text
LANGUAGE sql STABLE AS $$
    SELECT DISTINCT cf.fuente_id
      FROM geo.cartografia_fuente cf
      JOIN geo.cartografia c ON c.id = cf.cartografia_id
     WHERE NOT c.con_fecha
     ORDER BY 1
$$;

COMMENT ON FUNCTION geo.fuentes_resoluciones() IS
    'Fuentes cuyas fronteras se materializan por defecto en geo.frontera_resolucion (170): las '
    'de las cartografías sin fecha. Las históricas las sirven sus funciones (plan § A.2).';

-- ── 4. Al día con geo.entidad_frontera ──────────────────────────────────────────────
-- Las fronteras que una sentencia encola o da de alta se apuntan en una variable de la
-- transacción (set_config local), cada una una vez y hasta 100 apuntes; al 101, 'muchas' y no
-- se apunta más. Sin tabla de transición: con ella, cada UPDATE masivo guardaría las filas nuevas
-- con la geometría entera (155 MB en temporales con 5.162 ADM1 de CGAZ). 100 apuntes para 50
-- fronteras: en un INSERT … ON CONFLICT DO UPDATE cada fila pasa por el trigger de altas con el id
-- que le dio la secuencia (no llega a existir) y por el de cambios con el suyo, dos apuntes por
-- frontera (sincronizar_subregion_boundary: 46 filas, 92 apuntes). El de sentencia se queda con
-- las que existen.
CREATE FUNCTION geo.frontera_resolucion_apuntar(p_id bigint) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v     text := coalesce(current_setting('geo.resolucion_pendientes', true), '');
    v_ids text[];
BEGIN
    IF v = 'muchas' THEN
        RETURN;
    END IF;
    v_ids := string_to_array(v, ',');
    IF p_id::text = ANY (v_ids) THEN
        RETURN;
    ELSIF cardinality(v_ids) >= 100 THEN
        PERFORM set_config('geo.resolucion_pendientes', 'muchas', true);
    ELSE
        PERFORM set_config('geo.resolucion_pendientes',
                           array_to_string(v_ids || p_id::text, ','), true);
    END IF;
END $$;

-- Por fila. Nunca simplifica (ver AL DÍA en la cabecera).
--   * Entidad, fuente o vigencia: se copian a sus filas. Si no había ninguna (no calculada, o la
--     está calculando un resoluciones-refrescar sin confirmar: su UPDATE espera a ese COMMIT y
--     no ve las filas nuevas), a la cola.
--   * La geometría de un polígono (el de antes o el de ahora): a la cola, esté o no calculada.
--     Con «solo si tiene filas», una frontera que el refresco está calculando con la geometría
--     vieja no se encolaba (sus filas aún no se ven) y quedaba vieja para siempre. No se
--     bloquea la frontera al calcularla (FOR SHARE): la gestión esperaría al lote entero (hasta
--     minutos) y el lote escribiría en cada fila de geo.entidad_frontera que toca. Solo espera
--     al lote la que ya estaba en la cola y el lote está calculando (su DELETE de la cola).
-- BEFORE y no AFTER: un trigger AFTER por fila hace que, al acabar la sentencia, se vuelva a leer
-- cada fila vieja del disco (en una copia de la BD del PC, 5.162 ADM2 pequeñas: +295 s; así,
-- nada). n_puntos ya es el de la geometría nueva: el trigger de medidas (113) va antes por nombre.
CREATE FUNCTION geo.frontera_resolucion_al_dia() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_copiadas integer := 0;
    v_encolar  boolean := false;
BEGIN
    IF (NEW.entidad_id, NEW.fuente_id, NEW.vigencia)
       IS DISTINCT FROM (OLD.entidad_id, OLD.fuente_id, OLD.vigencia) THEN
        UPDATE geo.frontera_resolucion x
           SET entidad_id = NEW.entidad_id, fuente_id = NEW.fuente_id, vigencia = NEW.vigencia
         WHERE x.frontera_id = NEW.id;
        GET DIAGNOSTICS v_copiadas = ROW_COUNT;
        v_encolar := v_copiadas = 0 AND coalesce(NEW.n_puntos, 0) >= 4;
    END IF;
    IF NOT v_encolar
       AND (coalesce(NEW.n_puntos, 0) >= 4 OR coalesce(OLD.n_puntos, 0) >= 4)
       AND NEW.geom::bytea IS DISTINCT FROM OLD.geom::bytea THEN
        v_encolar := true;
    END IF;
    IF v_encolar THEN
        INSERT INTO geo.frontera_resolucion_cola (frontera_id) VALUES (NEW.id)
        ON CONFLICT DO NOTHING;
        PERFORM geo.frontera_resolucion_apuntar(NEW.id);
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_frontera_resolucion_al_dia
    BEFORE UPDATE OF geom, entidad_id, fuente_id, vigencia ON geo.entidad_frontera
    FOR EACH ROW EXECUTE FUNCTION geo.frontera_resolucion_al_dia();

-- Por fila, las altas poligonales: se apuntan. BEFORE, tras el de medidas (113, que pone
-- n_puntos: los triggers van por orden de nombre); un alta que acaba en ON CONFLICT apunta un id
-- que no llega a existir, y el de sentencia lo descarta.
CREATE FUNCTION geo.frontera_resolucion_alta() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM geo.frontera_resolucion_apuntar(NEW.id);
    RETURN NEW;
END $$;

-- Por sentencia: de lo apuntado, las fronteras que existen; si son 50 o menos (la gestión, un
-- cargador fila a fila), calcula en el acto las pendientes (en la cola, o poligonales sin nativa)
-- de las fuentes por defecto. No con una GEOS de geo.geos_con_fallo(), ni si hay un
-- resoluciones-refrescar en marcha (su candado consultivo, 1700001: si no, los dos calcularían la
-- misma frontera y uno chocaría en la PK). Vacía la variable siempre.
CREATE FUNCTION geo.frontera_resolucion_en_el_acto() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v     text := coalesce(current_setting('geo.resolucion_pendientes', true), '');
    v_ids bigint[];
BEGIN
    IF v = '' THEN
        RETURN NULL;
    END IF;
    PERFORM set_config('geo.resolucion_pendientes', '', true);
    IF v = 'muchas' OR geo.geos_con_fallo() THEN
        RETURN NULL;
    END IF;
    v_ids := ARRAY(SELECT f.id FROM geo.entidad_frontera f
                    WHERE f.id = ANY (string_to_array(v, ',')::bigint[]));
    IF cardinality(v_ids) > 50 OR NOT pg_try_advisory_xact_lock(1700001) THEN
        RETURN NULL;
    END IF;
    v_ids := ARRAY(SELECT f.id FROM geo.entidad_frontera f
                    WHERE f.id = ANY (v_ids)
                      AND f.fuente_id IN (SELECT geo.fuentes_resoluciones())
                      AND (EXISTS (SELECT 1 FROM geo.frontera_resolucion_cola c
                                    WHERE c.frontera_id = f.id)
                           OR (coalesce(f.n_puntos, 4) >= 4
                               AND NOT EXISTS (SELECT 1 FROM geo.frontera_resolucion x
                                                WHERE x.fuente_id = f.fuente_id
                                                  AND x.entidad_id = f.entidad_id
                                                  AND x.frontera_id = f.id AND x.nativa))));
    IF cardinality(v_ids) > 0 THEN
        PERFORM geo.calcular_resoluciones(v_ids);
    END IF;
    RETURN NULL;
END $$;

-- Sus triggers (el de altas por fila y los dos por sentencia) se crean tras copiar las
-- subregiones (§ 5): la migración no simplifica nada.

-- ── 4b. La lectura ──────────────────────────────────────────────────────────────────
-- La resolución del catálogo para una tolerancia: la más gruesa que no pase de la pedida (nunca
-- menos detalle del pedido); por debajo de la más fina, la más fina. Con un margen relativo de
-- 1e-6 (a 0,0006°, 0,07 mm), para que una tolerancia que llega con ruido de redondeo
-- (0,00059999999, un 1,7e-8 por debajo) no caiga a la siguiente más fina (0,0002): las del
-- catálogo se separan un 4 % o más. Sin tolerancia (NULL), NULL.
CREATE FUNCTION geo.resolucion_de(p_tolerancia double precision) RETURNS smallint
LANGUAGE sql STABLE STRICT AS $$
    SELECT coalesce(
        (SELECT r.id FROM geo.resolucion r WHERE r.tolerancia <= p_tolerancia * (1 + 1e-6)
          ORDER BY r.tolerancia DESC LIMIT 1),
        (SELECT r.id FROM geo.resolucion r ORDER BY r.tolerancia LIMIT 1))
$$;

COMMENT ON FUNCTION geo.resolucion_de(double precision) IS
    'Resolución del catálogo (smallint) para una tolerancia pedida (170): la más gruesa que no '
    'pase de ella (con un margen relativo de 1e-6); por debajo de la más fina, la más fina; '
    'NULL sin tolerancia.';

-- La geometría de unas entidades (o de un bbox) de una fuente a una tolerancia, vigente en una
-- fecha (NULL = hoy). Dos pasos: la fila de la resolución y la nativa más gruesa de las que no
-- la tienen (ver LA LECTURA). Ramas separadas por entidades y por bbox, para que el plan
-- genérico de plpgsql no pierda los índices. Devuelve también la tolerancia de cada fila.
CREATE FUNCTION geo.geometria_resolucion(p_fuente text, p_tolerancia double precision,
                                         p_entidades bigint[] DEFAULT NULL,
                                         p_bbox geometry DEFAULT NULL,
                                         p_fecha date DEFAULT NULL)
RETURNS TABLE (entidad_id bigint, frontera_id bigint, tolerancia double precision,
               n_puntos integer, geom geometry)
LANGUAGE plpgsql STABLE AS $$
#variable_conflict use_column
DECLARE
    v_r        smallint := geo.resolucion_de(p_tolerancia);
    v_t        double precision := (SELECT r.tolerancia FROM geo.resolucion r WHERE r.id = v_r);
    v_gruesas  smallint[] := ARRAY(SELECT r.id FROM geo.resolucion r WHERE r.tolerancia > v_t);
    v_f        date := coalesce(p_fecha, current_date);
    v_caja     geometry := ST_Expand(p_bbox, v_t);
BEGIN
    IF p_tolerancia IS NULL THEN
        RAISE EXCEPTION 'geo.geometria_resolucion: falta la tolerancia';
    END IF;
    -- El bbox, sobre la cruda (ver POR BBOX en la cabecera): la simplificada que lo toca, o la
    -- que toca el ampliado en v_t y cuya cruda lo toca.
    IF p_entidades IS NOT NULL THEN
        RETURN QUERY
        SELECT x.entidad_id, x.frontera_id, v_t, x.n_puntos, x.geom
          FROM geo.frontera_resolucion x
         WHERE x.fuente_id = p_fuente AND x.resolucion_id = v_r
           AND x.entidad_id = ANY (p_entidades) AND x.vigencia @> v_f
           AND (p_bbox IS NULL OR x.geom && p_bbox
                OR (x.geom && v_caja
                    AND EXISTS (SELECT 1 FROM geo.entidad_frontera f
                                 WHERE f.id = x.frontera_id AND f.geom && p_bbox)));
        RETURN QUERY
        SELECT x.entidad_id, x.frontera_id, r.tolerancia, x.n_puntos, x.geom
          FROM geo.frontera_resolucion x
          JOIN geo.resolucion r ON r.id = x.resolucion_id
         WHERE x.nativa AND x.fuente_id = p_fuente
           AND x.entidad_id = ANY (p_entidades) AND x.resolucion_id = ANY (v_gruesas)
           AND x.vigencia @> v_f
           AND (p_bbox IS NULL OR x.geom && p_bbox);
    ELSIF p_bbox IS NOT NULL THEN
        RETURN QUERY
        SELECT x.entidad_id, x.frontera_id, v_t, x.n_puntos, x.geom
          FROM geo.frontera_resolucion x
         WHERE x.fuente_id = p_fuente AND x.resolucion_id = v_r AND x.geom && v_caja
           AND x.vigencia @> v_f
           AND (x.geom && p_bbox
                OR EXISTS (SELECT 1 FROM geo.entidad_frontera f
                            WHERE f.id = x.frontera_id AND f.geom && p_bbox));
        RETURN QUERY
        SELECT x.entidad_id, x.frontera_id, g.tolerancia, x.n_puntos, x.geom
          FROM (SELECT r.id, r.tolerancia FROM geo.resolucion r WHERE r.id = ANY (v_gruesas)) g
          CROSS JOIN LATERAL (
              SELECT y.* FROM geo.frontera_resolucion y
               WHERE y.nativa AND y.fuente_id = p_fuente AND y.resolucion_id = g.id
                 AND y.geom && p_bbox AND y.vigencia @> v_f) x;
    ELSE
        RAISE EXCEPTION 'geo.geometria_resolucion: hacen falta entidades o un bbox';
    END IF;
END $$;

COMMENT ON FUNCTION geo.geometria_resolucion(text, double precision, bigint[], geometry, date) IS
    'Geometría de unas entidades (o de un bbox) de una fuente a una tolerancia, vigente en una '
    'fecha (170): la fila de esa resolución (geo.resolucion_de) y, de las que no la tienen, la '
    'nativa más gruesa; dos pasos con índices. La lectura de /api/geom general (S3).';

-- Lo que pesaría servir unas entidades (o un bbox) a cada tolerancia del catálogo, con la misma
-- regla que geo.geometria_resolucion: unidades y vértices. Solo índices (PK y nativas, con
-- n_puntos y vigencia incluidos) si se da la lista de entidades; por bbox, además, la cabecera de
-- la cruda de las de la franja del borde.
CREATE FUNCTION geo.puntos_resolucion(p_fuente text, p_entidades bigint[] DEFAULT NULL,
                                      p_bbox geometry DEFAULT NULL, p_fecha date DEFAULT NULL)
RETURNS TABLE (tolerancia double precision, unidades bigint, puntos bigint)
LANGUAGE plpgsql STABLE AS $$
#variable_conflict use_column
DECLARE
    v_f   date := coalesce(p_fecha, current_date);
    v_ex  double precision[];
    v_exn bigint[];
    v_exp bigint[];
    v_na  double precision[];
    v_nan bigint[];
    v_nap bigint[];
BEGIN
    -- Por resolución: las filas de esa resolución y las nativas (cada una, de la suya).
    IF p_entidades IS NOT NULL THEN
        SELECT array_agg(r.tolerancia), array_agg(s.n), array_agg(s.p)
          INTO v_ex, v_exn, v_exp
          FROM geo.resolucion r
          CROSS JOIN LATERAL (
              SELECT count(*) AS n, coalesce(sum(x.n_puntos), 0) AS p
                FROM geo.frontera_resolucion x
               WHERE x.fuente_id = p_fuente AND x.resolucion_id = r.id
                 AND x.entidad_id = ANY (p_entidades) AND x.vigencia @> v_f) s;
        SELECT array_agg(r.tolerancia), array_agg(s.n), array_agg(s.p)
          INTO v_na, v_nan, v_nap
          FROM geo.resolucion r
          CROSS JOIN LATERAL (
              SELECT count(*) AS n, coalesce(sum(x.n_puntos), 0) AS p
                FROM geo.frontera_resolucion x
               WHERE x.nativa AND x.fuente_id = p_fuente AND x.resolucion_id = r.id
                 AND x.entidad_id = ANY (p_entidades) AND x.vigencia @> v_f) s;
    ELSIF p_bbox IS NOT NULL THEN
        SELECT array_agg(r.tolerancia), array_agg(s.n), array_agg(s.p)
          INTO v_ex, v_exn, v_exp
          FROM geo.resolucion r
          CROSS JOIN LATERAL (
              SELECT count(*) AS n, coalesce(sum(x.n_puntos), 0) AS p
                FROM geo.frontera_resolucion x
               WHERE x.fuente_id = p_fuente AND x.resolucion_id = r.id
                 AND x.geom && ST_Expand(p_bbox, r.tolerancia) AND x.vigencia @> v_f
                 AND (x.geom && p_bbox
                      OR EXISTS (SELECT 1 FROM geo.entidad_frontera f
                                  WHERE f.id = x.frontera_id AND f.geom && p_bbox))) s;
        SELECT array_agg(r.tolerancia), array_agg(s.n), array_agg(s.p)
          INTO v_na, v_nan, v_nap
          FROM geo.resolucion r
          CROSS JOIN LATERAL (
              SELECT count(*) AS n, coalesce(sum(x.n_puntos), 0) AS p
                FROM geo.frontera_resolucion x
               WHERE x.nativa AND x.fuente_id = p_fuente AND x.resolucion_id = r.id
                 AND x.geom && p_bbox AND x.vigencia @> v_f) s;
    ELSE
        RAISE EXCEPTION 'geo.puntos_resolucion: hacen falta entidades o un bbox';
    END IF;
    -- A cada tolerancia, sus filas más las nativas más gruesas (las que no la tienen).
    RETURN QUERY
    SELECT e.t,
           e.n + coalesce((SELECT sum(v.n) FROM unnest(v_na, v_nan) AS v(t, n) WHERE v.t > e.t), 0)::bigint,
           e.p + coalesce((SELECT sum(v.p) FROM unnest(v_na, v_nap) AS v(t, p) WHERE v.t > e.t), 0)::bigint
      FROM unnest(v_ex, v_exn, v_exp) AS e(t, n, p)
     ORDER BY e.t DESC;
END $$;

COMMENT ON FUNCTION geo.puntos_resolucion(text, bigint[], geometry, date) IS
    'Unidades y vértices que saldrían de geo.geometria_resolucion a cada tolerancia del catálogo '
    '(170), sin leer geometría: el presupuesto de vértices de /api/geom (plan § B.3).';

-- ── 5. Las subregiones ──────────────────────────────────────────────────────────────
-- La entidad de cada subregión es la de origen world.subregion (081), por su código.
CREATE FUNCTION geo.sincronizar_subregion_boundary() RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
    n_alta integer;
    n_baja integer;
BEGIN
    INSERT INTO geo.entidad_frontera (entidad_id, fuente_id, geom, origen_modelo, origen_id)
    SELECT e.id, sb.source_id, sb.geom_simple, 'world.subregion_boundary',
           sb.source_id || ':' || btrim(sb.subregion_code)
      FROM world.subregion_boundary sb
      JOIN geo.entidad e ON e.origen_modelo = 'world.subregion'
                        AND e.codigo_legacy = btrim(sb.subregion_code)
     WHERE sb.geom_simple IS NOT NULL AND NOT ST_IsEmpty(sb.geom_simple)
    ON CONFLICT (origen_modelo, origen_id) DO UPDATE
       SET entidad_id = EXCLUDED.entidad_id, fuente_id = EXCLUDED.fuente_id, geom = EXCLUDED.geom
     WHERE geo.entidad_frontera.entidad_id <> EXCLUDED.entidad_id
        OR geo.entidad_frontera.fuente_id <> EXCLUDED.fuente_id
        OR geo.entidad_frontera.geom::bytea <> EXCLUDED.geom::bytea;
    GET DIAGNOSTICS n_alta = ROW_COUNT;
    DELETE FROM geo.entidad_frontera f
     WHERE f.origen_modelo = 'world.subregion_boundary'
       AND NOT EXISTS (SELECT 1 FROM world.subregion_boundary sb
                        WHERE sb.source_id || ':' || btrim(sb.subregion_code) = f.origen_id
                          AND sb.geom_simple IS NOT NULL AND NOT ST_IsEmpty(sb.geom_simple));
    GET DIAGNOSTICS n_baja = ROW_COUNT;
    RETURN n_alta + n_baja;
END $$;

COMMENT ON FUNCTION geo.sincronizar_subregion_boundary() IS
    'Copia world.subregion_boundary a geo.entidad_frontera (170): una frontera por subregión y '
    'fuente, origen world.subregion_boundary, con la geometría que sirve la app (geom_simple, '
    'la unión de los países a 0,05). Por diferencia; devuelve filas tocadas.';

-- La de la 148 y, después, la copia: la app la llama tras cambiar contornos de país.
CREATE OR REPLACE FUNCTION world.refrescar_subregiones() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = world, public, pg_temp AS $$
BEGIN
    IF (SELECT ispopulated FROM pg_catalog.pg_matviews
         WHERE schemaname = 'world' AND matviewname = 'subregion_boundary') THEN
        REFRESH MATERIALIZED VIEW CONCURRENTLY world.subregion_boundary;
    ELSE
        REFRESH MATERIALIZED VIEW world.subregion_boundary;
    END IF;
    PERFORM geo.sincronizar_subregion_boundary();
END $$;

-- Una matview sin poblar (BD recién creada desde el baseline) no se puede leer.
DO $$
BEGIN
    IF (SELECT ispopulated FROM pg_catalog.pg_matviews
         WHERE schemaname = 'world' AND matviewname = 'subregion_boundary') THEN
        PERFORM geo.sincronizar_subregion_boundary();
    END IF;
END $$;

-- Ahora, y no antes: con el trigger de sentencia, la copia de arriba (46 filas) se habría
-- calculado dentro de la migración.
CREATE TRIGGER trg_frontera_resolucion_alta
    BEFORE INSERT ON geo.entidad_frontera
    FOR EACH ROW WHEN (NEW.n_puntos >= 4) EXECUTE FUNCTION geo.frontera_resolucion_alta();
CREATE TRIGGER trg_frontera_resolucion_en_el_acto_upd
    AFTER UPDATE OF geom, entidad_id, fuente_id, vigencia ON geo.entidad_frontera
    FOR EACH STATEMENT EXECUTE FUNCTION geo.frontera_resolucion_en_el_acto();
CREATE TRIGGER trg_frontera_resolucion_en_el_acto_ins
    AFTER INSERT ON geo.entidad_frontera
    FOR EACH STATEMENT EXECUTE FUNCTION geo.frontera_resolucion_en_el_acto();

-- ── 6. Permisos de la web (148) ─────────────────────────────────────────────────────
-- Explícitos, como la 159, la 167 y la 169. El cálculo escribe y es de la ingesta.
GRANT SELECT ON geo.resolucion, geo.frontera_resolucion TO app_web;
GRANT EXECUTE ON FUNCTION geo.resolucion_de(double precision),
                          geo.geometria_resolucion(text, double precision, bigint[], geometry, date),
                          geo.puntos_resolucion(text, bigint[], geometry, date)
    TO app_web;

-- ── 7. Si cabe, aquí mismo ──────────────────────────────────────────────────────────
-- Con pocas fronteras (el baseline vacío, una BD de tests) se llena ya, de una vez por fuente;
-- en una BD con datos lo hace resoluciones-refrescar después (ver la cabecera), y con una GEOS
-- de geo.geos_con_fallo() no se simplifica nada. Contar hasta 20.001 fronteras lee como mucho
-- esas.
DO $$
DECLARE
    v_f text;
BEGIN
    IF NOT geo.geos_con_fallo()
       AND (SELECT count(*) FROM (SELECT 1 FROM geo.entidad_frontera LIMIT 20001) x) <= 20000 THEN
        FOR v_f IN SELECT geo.fuentes_resoluciones() LOOP
            PERFORM geo.refrescar_resoluciones(v_f, NULL, NULL);
        END LOOP;
    END IF;
END $$;
