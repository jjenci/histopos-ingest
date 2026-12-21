-- 179 · Resultado y participación por entidad (fase 5 de la generalización, I2).
--
-- POR QUÉ. La app pide «el valor de una medida en unas ubicaciones» identificando cada ubicación
-- por su entidad (geo.entidad.id; /api/datos). Lo electoral vive en tablas por nivel con claves
-- distintas: la genérica por circunscripción (`resultado`, `participacion`; el Congreso también
-- desde la 178), `resultado_provincia`, `resultado_municipio` y `censo_participacion` por id de
-- provincia o municipio, `resultado_mesa` y `censo_mesa` por mesa (y la sección, agregando sus
-- mesas). Hoy la app tiene una consulta a medida por nivel (ING-47, ING-48). Esto da la misma
-- respuesta por entidad, sea cual sea su nivel; las tablas por nivel se quedan (volumen,
-- particiones, cargadores).
--
-- QUÉ CREA (solo objetos nuevos; no cambia ni borra ningún dato ni objeto que exista).
--   elections.v_resultado_entidad      votos y escaños por (elección, entidad, vuelta, tier,
--       candidatura), con el partido canónico; `origen` = la tabla de la que sale.
--   elections.v_participacion_entidad  censo, votantes, válidos, blancos y nulos por (elección,
--       entidad, vuelta, tier); `origen` igual.
--   elections.v_eleccion_niveles       qué niveles tiene cada elección, con el nombre de nivel del
--       catálogo (indicadores.nivel_esquema) y de qué tabla sale cada uno.
--   elections.resultado_de(eleccion, entidades, vuelta, tier)     el camino rápido: las filas de
--   elections.participacion_de(eleccion, entidades, vuelta, tier) las dos vistas para una lista de
--       entidades. SQL de una sentencia, STABLE y sin STRICT: el planificador la despliega dentro
--       de la consulta que la llama, con la elección y la lista como constantes (poda de
--       particiones e índices como si la consulta se hubiera escrito a mano).
--   GRANT a app_web (SELECT de las vistas, EXECUTE de las funciones).
--
-- CÓMO REPARTE (las mismas reglas en las dos vistas; las funciones solo filtran):
--   1. La tabla genérica manda: una entidad con filas en `resultado` (o `participacion`) para esa
--      elección, vuelta y tier sale de ahí. Son las circunscripciones (las provincias del Congreso,
--      las de fuera, los municipios de las municipales…), con sus escaños.
--   2. Si no, la tabla española de su clase, solo en vuelta 1 y tier 1 (no tienen más):
--        provincia  resultado_provincia (con sus escaños) y censo_participacion por provincia_id;
--        municipio  resultado_municipio y censo_participacion por municipio_id (sin escaños);
--        sección    resultado_mesa y censo_mesa sumados sobre sus mesas (sin escaños), como
--                   v_resultado_seccion y v_censo_seccion;
--        mesa       resultado_mesa y censo_mesa (sin escaños).
--      La entidad de una fila de esas tablas es la de su territorio: geo.entidad con el mismo
--      `entity_id` (uuid) que la fila de geo.provincia, geo.municipio, geo.seccion_censal o
--      geo.mesa_electoral (la sincronización del modelo único las crea así; es la misma que
--      origen_modelo + codigo_legacy, comprobado en la BD del PC: 52, 8.132, 36.446 y 87.478 de
--      87.507 mesas, las 29 restantes sin entidad). Por el uuid se cruza con índice único en los
--      dos sentidos y sin convertir codigo_legacy a número.
--   partido_id = COALESCE(canonico_id, id) (el canónico; hoy las 457 filas de partido lo tienen).
--   Escaños: los de la tabla (circunscripción y resultado_provincia); NULL donde no existen.
--   Sin literales de país, jurisdicción ni nivel: el nivel se lee de indicadores.nivel_esquema
--   (por el esquema de la circunscripción o el del código primario de una entidad de esa tabla;
--   si no casa, 'circunscripcion').
--
-- SIN ORDEN. Ni las vistas ni las funciones ordenan: quien las lea ordena (y desempata).
--
-- LOCKS. Crear vistas y funciones nuevas toma AccessShareLock de las tablas que leen (no frena
-- lecturas ni escrituras) y nada más. No añade índices (presupuestos medidos en la BD del PC con
-- los que hay; ver tests/test_resultado_por_entidad.py).

-- ── 1. Resultado por entidad ──────────────────────────────────────────────────────────
CREATE VIEW elections.v_resultado_entidad AS
-- La genérica: circunscripciones (vuelta y tier propios, con escaños).
SELECT r.eleccion_id,
       r.entidad_id,
       r.vuelta,
       r.tier,
       r.candidatura_id,
       COALESCE(pa.canonico_id, pa.id) AS partido_id,
       r.votos,
       r.escanos::integer              AS escanos,
       'elections.resultado'::text     AS origen
  FROM elections.resultado r
  JOIN elections.candidatura c ON c.id = r.candidatura_id
  JOIN elections.partido pa    ON pa.id = c.partido_id
UNION ALL
-- Provincia que no es circunscripción de la elección (Senado con islas, europeas…).
SELECT rp.eleccion_id,
       e.id,
       1::smallint,
       1::smallint,
       rp.candidatura_id,
       COALESCE(pa.canonico_id, pa.id),
       rp.votos::bigint,
       rp.escanos::integer,
       'elections.resultado_provincia'::text
  FROM elections.resultado_provincia rp
  JOIN geo.provincia t         ON t.id = rp.provincia_id
  JOIN geo.entidad e           ON e.entity_id = t.entity_id
  JOIN elections.candidatura c ON c.id = rp.candidatura_id
  JOIN elections.partido pa    ON pa.id = c.partido_id
 WHERE NOT EXISTS (SELECT 1 FROM elections.resultado g
                    WHERE g.eleccion_id = rp.eleccion_id AND g.entidad_id = e.id
                      AND g.vuelta = 1 AND g.tier = 1)
UNION ALL
-- Municipio.
SELECT rm.eleccion_id,
       e.id,
       1::smallint,
       1::smallint,
       rm.candidatura_id,
       COALESCE(pa.canonico_id, pa.id),
       rm.votos::bigint,
       NULL::integer,
       'elections.resultado_municipio'::text
  FROM elections.resultado_municipio rm
  JOIN geo.municipio t         ON t.id = rm.municipio_id
  JOIN geo.entidad e           ON e.entity_id = t.entity_id
  JOIN elections.candidatura c ON c.id = rm.candidatura_id
  JOIN elections.partido pa    ON pa.id = c.partido_id
 WHERE NOT EXISTS (SELECT 1 FROM elections.resultado g
                    WHERE g.eleccion_id = rm.eleccion_id AND g.entidad_id = e.id
                      AND g.vuelta = 1 AND g.tier = 1)
UNION ALL
-- Sección: la suma de sus mesas (las mesas sin sección no cuentan, como en v_resultado_seccion).
SELECT s.eleccion_id,
       s.entidad_id,
       1::smallint,
       1::smallint,
       s.candidatura_id,
       COALESCE(pa.canonico_id, pa.id),
       s.votos,
       NULL::integer,
       'elections.resultado_mesa'::text
  FROM (SELECT rm.eleccion_id, e.id AS entidad_id, rm.candidatura_id,
               sum(rm.votos)::bigint AS votos
          FROM elections.resultado_mesa rm
          JOIN geo.mesa_electoral me ON me.id = rm.mesa_id
          JOIN geo.seccion_censal t  ON t.id = me.seccion_id
          JOIN geo.entidad e         ON e.entity_id = t.entity_id
         WHERE NOT EXISTS (SELECT 1 FROM elections.resultado g
                            WHERE g.eleccion_id = rm.eleccion_id AND g.entidad_id = e.id
                              AND g.vuelta = 1 AND g.tier = 1)
         GROUP BY rm.eleccion_id, e.id, rm.candidatura_id) s
  JOIN elections.candidatura c ON c.id = s.candidatura_id
  JOIN elections.partido pa    ON pa.id = c.partido_id
UNION ALL
-- Mesa.
SELECT rm.eleccion_id,
       e.id,
       1::smallint,
       1::smallint,
       rm.candidatura_id,
       COALESCE(pa.canonico_id, pa.id),
       rm.votos::bigint,
       NULL::integer,
       'elections.resultado_mesa'::text
  FROM elections.resultado_mesa rm
  JOIN geo.mesa_electoral t    ON t.id = rm.mesa_id
  JOIN geo.entidad e           ON e.entity_id = t.entity_id
  JOIN elections.candidatura c ON c.id = rm.candidatura_id
  JOIN elections.partido pa    ON pa.id = c.partido_id
 WHERE NOT EXISTS (SELECT 1 FROM elections.resultado g
                    WHERE g.eleccion_id = rm.eleccion_id AND g.entidad_id = e.id
                      AND g.vuelta = 1 AND g.tier = 1);

COMMENT ON VIEW elections.v_resultado_entidad IS
    'Votos y escanos por (eleccion, entidad, vuelta, tier, candidatura) de cualquier nivel (179). '
    'La generica (resultado) manda; si la entidad no tiene filas ahi, la tabla espanola de su '
    'clase (provincia, municipio, seccion = suma de sus mesas, mesa) en vuelta 1 y tier 1. '
    'partido_id = el canonico. escanos NULL donde la tabla no los tiene. origen = la tabla. '
    'Para una lista de entidades, elections.resultado_de. Sin orden.';

-- ── 2. Participación por entidad ──────────────────────────────────────────────────────
CREATE VIEW elections.v_participacion_entidad AS
SELECT p.eleccion_id,
       p.entidad_id,
       p.vuelta,
       p.tier,
       p.censo,
       p.votantes,
       p.votos_validos,
       p.votos_blancos,
       p.votos_nulos,
       'elections.participacion'::text AS origen
  FROM elections.participacion p
UNION ALL
SELECT cp.eleccion_id,
       e.id,
       1::smallint,
       1::smallint,
       cp.censo::bigint,
       cp.votantes::bigint,
       cp.votos_validos::bigint,
       cp.votos_blancos::bigint,
       cp.votos_nulos::bigint,
       'elections.censo_participacion'::text
  FROM elections.censo_participacion cp
  JOIN geo.provincia t ON t.id = cp.provincia_id
  JOIN geo.entidad e   ON e.entity_id = t.entity_id
 WHERE NOT EXISTS (SELECT 1 FROM elections.participacion g
                    WHERE g.eleccion_id = cp.eleccion_id AND g.entidad_id = e.id
                      AND g.vuelta = 1 AND g.tier = 1)
UNION ALL
SELECT cp.eleccion_id,
       e.id,
       1::smallint,
       1::smallint,
       cp.censo::bigint,
       cp.votantes::bigint,
       cp.votos_validos::bigint,
       cp.votos_blancos::bigint,
       cp.votos_nulos::bigint,
       'elections.censo_participacion'::text
  FROM elections.censo_participacion cp
  JOIN geo.municipio t ON t.id = cp.municipio_id
  JOIN geo.entidad e   ON e.entity_id = t.entity_id
 WHERE NOT EXISTS (SELECT 1 FROM elections.participacion g
                    WHERE g.eleccion_id = cp.eleccion_id AND g.entidad_id = e.id
                      AND g.vuelta = 1 AND g.tier = 1)
UNION ALL
SELECT cm.eleccion_id,
       e.id,
       1::smallint,
       1::smallint,
       sum(cm.censo)::bigint,
       sum(cm.votantes)::bigint,
       sum(cm.votos_validos)::bigint,
       sum(cm.votos_blancos)::bigint,
       sum(cm.votos_nulos)::bigint,
       'elections.censo_mesa'::text
  FROM elections.censo_mesa cm
  JOIN geo.mesa_electoral me ON me.id = cm.mesa_id
  JOIN geo.seccion_censal t  ON t.id = me.seccion_id
  JOIN geo.entidad e         ON e.entity_id = t.entity_id
 WHERE NOT EXISTS (SELECT 1 FROM elections.participacion g
                    WHERE g.eleccion_id = cm.eleccion_id AND g.entidad_id = e.id
                      AND g.vuelta = 1 AND g.tier = 1)
 GROUP BY cm.eleccion_id, e.id
UNION ALL
SELECT cm.eleccion_id,
       e.id,
       1::smallint,
       1::smallint,
       cm.censo::bigint,
       cm.votantes::bigint,
       cm.votos_validos::bigint,
       cm.votos_blancos::bigint,
       cm.votos_nulos::bigint,
       'elections.censo_mesa'::text
  FROM elections.censo_mesa cm
  JOIN geo.mesa_electoral t ON t.id = cm.mesa_id
  JOIN geo.entidad e        ON e.entity_id = t.entity_id
 WHERE NOT EXISTS (SELECT 1 FROM elections.participacion g
                    WHERE g.eleccion_id = cm.eleccion_id AND g.entidad_id = e.id
                      AND g.vuelta = 1 AND g.tier = 1);

COMMENT ON VIEW elections.v_participacion_entidad IS
    'Censo, votantes, validos, blancos y nulos por (eleccion, entidad, vuelta, tier) de cualquier '
    'nivel (179). La generica (participacion) manda; si no, censo_participacion (provincia, '
    'municipio) o censo_mesa (seccion = suma de sus mesas, mesa) en vuelta 1 y tier 1. '
    'origen = la tabla. Para una lista de entidades, elections.participacion_de. Sin orden.';

-- ── 3. Los niveles de cada elección ───────────────────────────────────────────────────
CREATE VIEW elections.v_eleccion_niveles AS
WITH circ AS (
    SELECT DISTINCT ci.eleccion_id, ci.esquema, ci.tier
      FROM elections.circunscripcion ci
), con_circ AS (
    SELECT c.eleccion_id,
           COALESCE(n.nivel, 'circunscripcion') AS nivel,
           c.esquema,
           c.tier,
           true                                 AS circunscripcion,
           'elections.resultado'::text          AS origen,
           false                                AS agregada,
           n.prioridad
      FROM circ c
      LEFT JOIN LATERAL (
            SELECT ne.nivel, ne.prioridad
              FROM indicadores.nivel_esquema ne
             WHERE ne.esquema = c.esquema AND ne.alias_de IS NULL
             ORDER BY ne.prioridad, ne.nivel
             LIMIT 1
           ) n ON true
), desglose AS (
    -- El nivel de cada tabla española: el del código primario (que case en nivel_esquema) de la
    -- primera entidad suya que lo tenga. Sin ORDER BY fuera: se para en la primera.
    (SELECT 'elections.resultado_provincia'::text AS origen, false AS agregada, n.*
       FROM geo.provincia t JOIN geo.entidad e ON e.entity_id = t.entity_id
       CROSS JOIN LATERAL (
             SELECT ne.nivel, ne.esquema, ne.prioridad
               FROM geo.entidad_codigo ec
               JOIN indicadores.nivel_esquema ne ON ne.esquema = ec.esquema AND ne.alias_de IS NULL
              WHERE ec.entidad_id = e.id AND ec.primario
              ORDER BY ne.prioridad, ne.nivel LIMIT 1) n
      LIMIT 1)
    UNION ALL
    (SELECT 'elections.resultado_municipio'::text, false, n.*
       FROM geo.municipio t JOIN geo.entidad e ON e.entity_id = t.entity_id
       CROSS JOIN LATERAL (
             SELECT ne.nivel, ne.esquema, ne.prioridad
               FROM geo.entidad_codigo ec
               JOIN indicadores.nivel_esquema ne ON ne.esquema = ec.esquema AND ne.alias_de IS NULL
              WHERE ec.entidad_id = e.id AND ec.primario
              ORDER BY ne.prioridad, ne.nivel LIMIT 1) n
      LIMIT 1)
    UNION ALL
    (SELECT 'elections.resultado_mesa'::text, true, n.*
       FROM geo.seccion_censal t JOIN geo.entidad e ON e.entity_id = t.entity_id
       CROSS JOIN LATERAL (
             SELECT ne.nivel, ne.esquema, ne.prioridad
               FROM geo.entidad_codigo ec
               JOIN indicadores.nivel_esquema ne ON ne.esquema = ec.esquema AND ne.alias_de IS NULL
              WHERE ec.entidad_id = e.id AND ec.primario
              ORDER BY ne.prioridad, ne.nivel LIMIT 1) n
      LIMIT 1)
    UNION ALL
    (SELECT 'elections.resultado_mesa'::text, false, n.*
       FROM geo.mesa_electoral t JOIN geo.entidad e ON e.entity_id = t.entity_id
       CROSS JOIN LATERAL (
             SELECT ne.nivel, ne.esquema, ne.prioridad
               FROM geo.entidad_codigo ec
               JOIN indicadores.nivel_esquema ne ON ne.esquema = ec.esquema AND ne.alias_de IS NULL
              WHERE ec.entidad_id = e.id AND ec.primario
              ORDER BY ne.prioridad, ne.nivel LIMIT 1) n
      LIMIT 1)
), sin_circ AS (
    SELECT el.id AS eleccion_id, d.nivel, d.esquema, 1::smallint AS tier,
           false AS circunscripcion, d.origen, d.agregada, d.prioridad
      FROM elections.eleccion el
      CROSS JOIN LATERAL (
            SELECT EXISTS (SELECT 1 FROM elections.resultado_provincia x WHERE x.eleccion_id = el.id) AS prov,
                   EXISTS (SELECT 1 FROM elections.resultado_municipio x WHERE x.eleccion_id = el.id) AS muni,
                   EXISTS (SELECT 1 FROM elections.resultado_mesa x WHERE x.eleccion_id = el.id) AS mesa
           ) h
      JOIN desglose d
        ON (d.origen = 'elections.resultado_provincia' AND h.prov)
        OR (d.origen = 'elections.resultado_municipio' AND h.muni)
        OR (d.origen = 'elections.resultado_mesa' AND h.mesa)
     -- Un nivel que ya es circunscripción de la elección sale una vez, como circunscripción (el
     -- Congreso: sus provincias); las entidades que no lo sean caen en la tabla (resultado_de).
     WHERE NOT EXISTS (SELECT 1 FROM con_circ cc
                        WHERE cc.eleccion_id = el.id AND cc.nivel = d.nivel AND cc.tier = 1)
)
SELECT eleccion_id, nivel, esquema, tier, circunscripcion, origen, agregada, prioridad
  FROM con_circ
UNION ALL
SELECT eleccion_id, nivel, esquema, tier, circunscripcion, origen, agregada, prioridad
  FROM sin_circ;

COMMENT ON VIEW elections.v_eleccion_niveles IS
    'Niveles con resultado de cada eleccion (179): las circunscripciones (por esquema y tier) y el '
    'desglose de las tablas espanolas (provincia, municipio, seccion agregada desde sus mesas, mesa; '
    'vuelta 1 y tier 1). nivel = el del catalogo (indicadores.nivel_esquema por el esquema; '
    '''circunscripcion'' si no casa). circunscripcion = reparte escanos. origen = la tabla; agregada = '
    'suma de un nivel inferior. prioridad = la del nivel en nivel_esquema (orden de arriba abajo). Sin orden.';

-- ── 4. El camino rápido: una lista de entidades ──────────────────────────────────────
-- Una sentencia SQL, STABLE, sin STRICT ni SET: se despliega dentro de la consulta que la llama.
CREATE FUNCTION elections.resultado_de(p_eleccion text, p_entidades bigint[],
                                       p_vuelta integer DEFAULT 1, p_tier integer DEFAULT 1)
RETURNS TABLE (entidad_id bigint, candidatura_id integer, partido_id integer, votos bigint,
               escanos integer)
LANGUAGE sql STABLE PARALLEL SAFE
AS $$
    SELECT v.entidad_id, v.candidatura_id, v.partido_id, v.votos, v.escanos
      FROM elections.v_resultado_entidad v
     WHERE v.eleccion_id = p_eleccion
       AND v.entidad_id = ANY (p_entidades)
       AND v.vuelta = p_vuelta
       AND v.tier = p_tier
$$;

COMMENT ON FUNCTION elections.resultado_de(text, bigint[], integer, integer) IS
    'Votos y escanos de una eleccion (vuelta y tier) en una lista de entidades de cualquier nivel, '
    'por candidatura y con el partido canonico (179). Las filas de v_resultado_entidad; sin orden. '
    'Una entidad sin datos no sale.';

CREATE FUNCTION elections.participacion_de(p_eleccion text, p_entidades bigint[],
                                           p_vuelta integer DEFAULT 1, p_tier integer DEFAULT 1)
RETURNS TABLE (entidad_id bigint, censo bigint, votantes bigint, votos_validos bigint,
               votos_blancos bigint, votos_nulos bigint)
LANGUAGE sql STABLE PARALLEL SAFE
AS $$
    SELECT v.entidad_id, v.censo, v.votantes, v.votos_validos, v.votos_blancos, v.votos_nulos
      FROM elections.v_participacion_entidad v
     WHERE v.eleccion_id = p_eleccion
       AND v.entidad_id = ANY (p_entidades)
       AND v.vuelta = p_vuelta
       AND v.tier = p_tier
$$;

COMMENT ON FUNCTION elections.participacion_de(text, bigint[], integer, integer) IS
    'Censo, votantes, validos, blancos y nulos de una eleccion (vuelta y tier) en una lista de '
    'entidades de cualquier nivel (179). Las filas de v_participacion_entidad; sin orden. Una '
    'entidad sin datos no sale.';

-- ── 5. Permisos ───────────────────────────────────────────────────────────────────────
GRANT SELECT ON elections.v_resultado_entidad, elections.v_participacion_entidad,
                elections.v_eleccion_niveles TO app_web;
GRANT EXECUTE ON FUNCTION elections.resultado_de(text, bigint[], integer, integer),
                          elections.participacion_de(text, bigint[], integer, integer) TO app_web;
