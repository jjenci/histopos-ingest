-- Explorador de Agentes · fase 3 · el registro de tipos de agente y sus facetas (083).
--
-- POR QUE. Un Agente es un par (tipo, identidad) al que se le cuelgan hechos, y sus
-- FACETAS (ficha, datos, geometrias, relaciones, hijos, cronologia) son preguntas
-- que un tipo sabe o no sabe contestar. `meta.objeto` ya es el registro de tipos
-- (label, icono, tabla, pk, campo etiqueta): se extiende en vez de inventar un
-- registro paralelo. Lo que no existia es la nocion de faceta, y que `datos`
-- tiene un ROL: la misma faceta sirve para "PIB de Espana" (Espana es SUJETO),
-- "las series que publica el FMI" (el FMI es EMISOR) y "quien tiene PIB" (el PIB
-- es DEFINICION). Un solo motor, tres roles.
--
-- QUE ANADE.
--   1. `meta.faceta` (objeto, clave, tipo, rol, label, orden).
--   2. Objetos `entidad` (geo.entidad) y `dataset` (indicadores.dataset) en
--      meta.objeto, con sus campos curados; `raw_source` e `indicador` ya estaban.
--   3. Las facetas de los cuatro tipos de agente.
--   4. `geo.etiqueta_nivel(entidad, fuente)`: el nombre del nivel de una entidad
--      segun cada cartografia, subiendo por 'contiene' hasta el ambito mas cercano
--      con fila en nivel_local. Sin fila devuelve label NULL y la profundidad desde
--      la raiz, y la app pinta "Division de nivel N": un pais sin etiquetas entra
--      igual y nada se rompe.
--   5. `filas_estimadas` de meta.objeto se recalcula de pg_class (decia
--      observacion = 572.262 con 4,17 M reales).

CREATE TABLE meta.faceta (
    id          bigserial PRIMARY KEY,
    objeto_id   bigint NOT NULL REFERENCES meta.objeto(id) ON DELETE CASCADE,
    clave       text NOT NULL CHECK (clave ~ '^[a-z][a-z0-9_]*$'),
    tipo        text NOT NULL CHECK (tipo IN ('ficha', 'datos', 'geometrias', 'relaciones', 'hijos', 'cronologia')),
    -- Solo `datos` lleva rol: como se relaciona el agente con la observacion.
    rol         text CHECK (rol IN ('sujeto', 'emisor', 'definicion')),
    label       text NOT NULL,
    descripcion text NOT NULL DEFAULT '',
    orden       integer NOT NULL DEFAULT 0,
    activo      boolean NOT NULL DEFAULT true,
    UNIQUE (objeto_id, clave),
    CONSTRAINT faceta_rol_solo_datos CHECK ((tipo = 'datos') = (rol IS NOT NULL))
);
COMMENT ON TABLE meta.faceta IS
    'Que preguntas sabe contestar cada tipo de agente. `datos` lleva rol: sujeto (Espana tiene PIB), emisor (el FMI publica series) o definicion (el PIB lo tienen 218 paises).';

INSERT INTO meta.objeto (clave, label_sing, label_plur, clase, esquema_fisico, tabla_fisica, pk_fisica,
                         entity_type, campo_etiqueta, campo_orden, icono, descripcion, grupo,
                         gestionado_por, editable, borrable, soft_delete, orden)
VALUES
    ('entidad', 'Entidad', 'Entidades', 'mapeado', 'geo', 'entidad', '{id}',
     'entidad', 'nombre', 'nombre', 'Landmark',
     'Modelo unico de entidades: paises, divisiones, asentamientos y agrupaciones, con jerarquia y fronteras por fuente y tiempo.',
     'canonico', 'ingesta', false, false, false, 8),
    ('dataset', 'Dataset', 'Datasets', 'mapeado', 'indicadores', 'dataset', '{codigo}',
     NULL, 'nombre', 'codigo', 'Package',
     'Un conjunto de datos de un proveedor, con sus versiones (vintages).',
     'canonico', 'ingesta', false, false, false, 43)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO meta.campo (objeto_id, clave, label, tipo, columna_fisica, requerido, solo_lectura, orden, en_listado, opciones, ayuda)
SELECT o.id, c.clave, c.label, c.tipo, c.clave, c.requerido, c.solo_lectura, c.orden, c.en_listado, c.opciones::jsonb, c.ayuda
  FROM meta.objeto o
  CROSS JOIN (VALUES
      ('id',            'Id',             'entero',  true,  true,  10, false, '{}', ''),
      ('nombre',        'Nombre',         'texto',   true,  false, 20, true,  '{"max": 300}', ''),
      ('tipo',          'Tipo',           'enum',    true,  false, 30, true,
       '{"valores": [{"valor": "territorio", "label": "Territorio"}, {"valor": "asentamiento", "label": "Asentamiento"}, {"valor": "agrupacion", "label": "Agrupación"}]}',
       'territorio = organo estatal o division; asentamiento = entidad de poblacion; agrupacion = region estadistica.'),
      ('vigencia',      'Vigencia',       'texto',   true,  true,  40, true,  '{}', 'Rango de fechas de existencia (daterange).'),
      ('entity_id',     'Entity id',      'uuid',    true,  true,  50, false, '{}', 'El nodo del grafo.'),
      ('origen_modelo', 'Origen (modelo)','texto',   false, true,  60, true,  '{}', 'Transicion: tabla del modelo viejo de la que salio.'),
      ('codigo_legacy', 'Clave de origen','texto',   false, true,  70, false, '{}', '')
  ) AS c(clave, label, tipo, requerido, solo_lectura, orden, en_listado, opciones, ayuda)
 WHERE o.clave = 'entidad'
ON CONFLICT (objeto_id, clave) DO NOTHING;

INSERT INTO meta.campo (objeto_id, clave, label, tipo, columna_fisica, requerido, solo_lectura, orden, en_listado, opciones, ayuda)
SELECT o.id, c.clave, c.label, c.tipo, c.clave, c.requerido, c.solo_lectura, c.orden, c.en_listado, c.opciones::jsonb, ''
  FROM meta.objeto o
  CROSS JOIN (VALUES
      ('codigo',      'Código',      'texto',       true,  true,  10, true, '{"max": 60}'),
      ('nombre',      'Nombre',      'texto',       true,  false, 20, true, '{"max": 200}'),
      ('proveedor',   'Proveedor',   'texto',       false, false, 30, true, '{"max": 200}'),
      ('descripcion', 'Descripción', 'texto_largo', false, false, 40, false, '{}'),
      ('prioridad',   'Prioridad',   'entero',      false, false, 50, true, '{}')
  ) AS c(clave, label, tipo, requerido, solo_lectura, orden, en_listado, opciones)
 WHERE o.clave = 'dataset'
ON CONFLICT (objeto_id, clave) DO NOTHING;

INSERT INTO meta.faceta (objeto_id, clave, tipo, rol, label, descripcion, orden)
SELECT o.id, f.clave, f.tipo, f.rol, f.label, f.descripcion, f.orden
  FROM meta.objeto o
  JOIN (VALUES
      ('entidad',    'ficha',      'ficha',      NULL,         'Ficha',       'Nombre, tipo, vigencia y todos sus códigos.', 10),
      ('entidad',    'datos',      'datos',      'sujeto',     'Datos',       'Toda serie que mide a esta entidad: fuente, rango de años y licencia.', 20),
      ('entidad',    'geometrias', 'geometrias', NULL,         'Fronteras',   'Una forma por cartografía y vigencia.', 30),
      ('entidad',    'relaciones', 'relaciones', NULL,         'Relaciones',  'Aristas entrantes y salientes, tipadas y con vigencia.', 40),
      ('entidad',    'hijos',      'hijos',      NULL,         'Divisiones',  'Las entidades un nivel por debajo, según fuente y tiempo.', 50),
      ('entidad',    'cronologia', 'cronologia', NULL,         'Cronología',  'Sucesiones, mandatos y eventos del histórico.', 60),
      ('raw_source', 'ficha',      'ficha',      NULL,         'Ficha',       'Proveedor, licencia y estado de ingesta.', 10),
      ('raw_source', 'datos',      'datos',      'emisor',     'Series',      'Las series que publica esta fuente.', 20),
      ('indicador',  'ficha',      'ficha',      NULL,         'Ficha',       'Qué mide y en qué unidad.', 10),
      ('indicador',  'datos',      'datos',      'definicion', 'Quién lo tiene', 'Qué entidades tienen este indicador, desde cuándo y por qué fuentes.', 20),
      ('dataset',    'ficha',      'ficha',      NULL,         'Ficha',       'Proveedor y descripción.', 10),
      ('dataset',    'datos',      'datos',      'emisor',     'Series',      'Las series de las fuentes que publican este dataset.', 20)
  ) AS f(objeto, clave, tipo, rol, label, descripcion, orden) ON f.objeto = o.clave
ON CONFLICT (objeto_id, clave) DO NOTHING;

-- Estimaciones de filas al dia, de pg_class (nunca a mano).
UPDATE meta.objeto o
   SET filas_estimadas = NULLIF(c.reltuples, -1)::bigint
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE o.clase = 'mapeado' AND n.nspname = o.esquema_fisico AND c.relname = o.tabla_fisica
   AND c.reltuples >= 0;

-- nivel_local gana la fuente: (Espana, 1) es "Comunidad autonoma" para el IGN y para
-- CGAZ, pero Natural Earth cuelga las PROVINCIAS directamente del pais. La etiqueta
-- de un nivel depende de la cartografia igual que la jerarquia. '' = cualquier fuente
-- (el valor por defecto); una fila con fuente concreta manda sobre la generica.
ALTER TABLE geo.nivel_local ADD COLUMN IF NOT EXISTS fuente_id text NOT NULL DEFAULT '';
ALTER TABLE geo.nivel_local DROP CONSTRAINT IF EXISTS nivel_local_pkey;
ALTER TABLE geo.nivel_local ADD PRIMARY KEY (ambito_id, fuente_id, profundidad_rel);

-- Para cada cartografia que cuelga divisiones de la raiz de geo.*, la etiqueta de
-- profundidad 1 es la del nivel de geo.* del que salen esas divisiones (la mayoria):
-- meta.objeto traduce la tabla de origen a la clave de geo.nivel. Sin literales.
INSERT INTO geo.nivel_local (ambito_id, fuente_id, profundidad_rel, label_sing, label_plur)
SELECT DISTINCT ON (x.ambito_id, x.fuente_id)
       x.ambito_id, x.fuente_id, 1, x.label_sing, x.label_plur
  FROM (SELECT j.padre_id AS ambito_id, j.fuente_id, n.label_sing, n.label_plur, count(*) AS n
          FROM geo.nacion r
          JOIN geo.entidad re ON re.entity_id = r.entity_id
          JOIN geo.entidad_jerarquia j ON j.padre_id = re.id AND j.tipo = 'contiene'
          JOIN geo.entidad h ON h.id = j.hijo_id
          JOIN meta.objeto o ON o.clase = 'mapeado'
                            AND o.esquema_fisico || '.' || o.tabla_fisica = h.origen_modelo
          JOIN geo.nivel n ON n.key = o.nivel_key
         WHERE r.deleted_at IS NULL
         GROUP BY j.padre_id, j.fuente_id, n.label_sing, n.label_plur) x
 ORDER BY x.ambito_id, x.fuente_id, x.n DESC
ON CONFLICT DO NOTHING;

-- Bajo cada region M49 (agrupacion), la profundidad 1 es una subregion y la 2 un pais:
-- las etiquetas salen de geo.nivel (claves 'subregion' y 'nacion'), que ya las tenia.
INSERT INTO geo.nivel_local (ambito_id, fuente_id, profundidad_rel, label_sing, label_plur)
SELECT r.id, 'un_m49', v.prof, n.label_sing, n.label_plur
  FROM geo.entidad r
  CROSS JOIN (VALUES (1, 'subregion'), (2, 'nacion')) AS v(prof, clave)
  JOIN geo.nivel n ON n.key = v.clave
 WHERE r.origen_modelo = 'world.region'
ON CONFLICT DO NOTHING;

-- El nombre del nivel de una entidad, por cartografia. Sube por 'contiene' hasta
-- el ambito mas cercano con etiqueta para esa profundidad relativa (la fila de la
-- fuente concreta antes que la generica ''); si ninguno la tiene, devuelve label
-- NULL y la profundidad desde la raiz de esa cartografia.
CREATE OR REPLACE FUNCTION geo.etiqueta_nivel(p_entidad bigint, p_fuente text DEFAULT NULL)
RETURNS TABLE (fuente_id text, profundidad integer, ambito_id bigint, label_sing text, label_plur text)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE sube AS (
        SELECT j.fuente_id, j.padre_id AS actual, 1 AS prof, ARRAY[j.hijo_id, j.padre_id] AS camino
          FROM geo.entidad_jerarquia j
         WHERE j.hijo_id = p_entidad AND j.tipo = 'contiene'
           AND (p_fuente IS NULL OR j.fuente_id = p_fuente)
        UNION ALL
        SELECT s.fuente_id, j.padre_id, s.prof + 1, s.camino || j.padre_id
          FROM sube s
          JOIN geo.entidad_jerarquia j ON j.hijo_id = s.actual AND j.tipo = 'contiene' AND j.fuente_id = s.fuente_id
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

-- Busqueda sin acentos ni mayusculas sobre el nombre, con indice: `unaccent` no
-- esta instalado, asi que se pliega con translate() (inmutable, indexable).
CREATE OR REPLACE FUNCTION geo.plegar(t text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT AS $$
    SELECT translate(lower(t),
                     'áéíóúàèìòùäëïöüâêîôûãõñçļ',
                     'aeiouaeiouaeiouaeiouaoncl')
$$;
CREATE INDEX IF NOT EXISTS ix_entidad_nombre_plegado_trgm
    ON geo.entidad USING gin (geo.plegar(nombre) gin_trgm_ops);
