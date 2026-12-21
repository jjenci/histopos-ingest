-- Esquema `meta`: el catálogo que describe qué Objetos existen, qué Campos
-- tienen y cómo se relacionan.
--
-- Hasta ahora el "grafo genérico" eran dos tablas (`public.entities` y
-- `public.relationships`) con `entity_type` y `rel_type` en TEXTO LIBRE, sin
-- catálogo de tipos ni nada que dijera qué atributos tiene un municipio. La UI
-- no podía generar un formulario porque no había de dónde leerlo.
--
-- Dos clases de Objeto, y la distinción es la clave del diseño:
--
--   · MAPEADO — describe una tabla física que ya existe (`geo.municipio`,
--     `elections.partido`). Sus registros son las filas de esa tabla; el
--     metamodelo solo dice cómo leerlas, presentarlas y validarlas.
--   · NATIVO  — creado desde la UI, sin tabla propia. Sus registros viven en
--     `meta.registro` como un documento jsonb.
--
-- Por qué jsonb y no EAV para los nativos: ver docs/adr-001-registros-nativos-jsonb.md.
-- Resumen: un registro es UNA fila, así que soft delete, entity_id, auditoría,
-- paginación keyset y clave natural única salen gratis; en EAV cada una de esas
-- cosas es un join pivotante. El coste aceptado es que Postgres no puede imponer
-- integridad por campo dentro del jsonb, y se compensa validando en la API con
-- el zod derivado de `meta.campo`.

CREATE SCHEMA meta;

COMMENT ON SCHEMA meta IS
    'Metamodelo: catálogo de Objetos, Campos y tipos de Relación, más los '
    'registros de los objetos nativos. Lo edita la sección /ingesta de la app.';

-- ── Objetos ──────────────────────────────────────────────────────────────────

CREATE TABLE meta.objeto (
    id             bigserial PRIMARY KEY,
    clave          text UNIQUE NOT NULL CHECK (clave ~ '^[a-z][a-z0-9_]*$'),
    label_sing     text NOT NULL,
    label_plur     text NOT NULL,
    clase          text NOT NULL CHECK (clase IN ('mapeado','nativo')),

    -- Solo para 'mapeado'. Los identificadores se validan con un patrón porque
    -- acaban interpolados como identificadores SQL en el constructor de
    -- consultas; que solo puedan venir de aquí y solo con esta forma es parte de
    -- la defensa.
    esquema_fisico text CHECK (esquema_fisico ~ '^[a-z_][a-z0-9_]*$'),
    tabla_fisica   text CHECK (tabla_fisica   ~ '^[a-z_][a-z0-9_]*$'),
    -- Vista por la que se LEE cuando leer la tabla cruda sería peor
    -- (`indicadores.v_observacion` ya resuelve serie, licencia y atribución).
    vista_lectura  text CHECK (vista_lectura ~ '^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$'),
    pk_fisica      text[] NOT NULL DEFAULT '{}',

    -- Tablas particionadas por LIST: sin este filtro, un grid escanearía los
    -- ~2 M de filas por elección de resultado_mesa. La UI lo exige antes de
    -- consultar nada.
    particionada_por   text,
    filtro_obligatorio jsonb NOT NULL DEFAULT '[]',

    -- Puentes con lo que ya existe.
    entity_type    text,
    nivel_key      text REFERENCES geo.nivel(key),

    -- Presentación.
    campo_etiqueta text,
    campo_orden    text,
    orden_desc     boolean NOT NULL DEFAULT false,
    icono          text,
    descripcion    text NOT NULL DEFAULT '',
    grupo          text NOT NULL DEFAULT 'canonico'
                   CHECK (grupo IN ('bruto','canonico','operacion','nativo')),

    -- Gobierno de la escritura.
    gestionado_por text NOT NULL DEFAULT 'ingesta'
                   CHECK (gestionado_por IN ('ingesta','web','mixto')),
    editable       boolean NOT NULL DEFAULT false,
    borrable       boolean NOT NULL DEFAULT false,
    soft_delete    boolean NOT NULL DEFAULT true,

    filas_estimadas bigint,
    orden          integer NOT NULL DEFAULT 100,
    activo         boolean NOT NULL DEFAULT true,
    creado_en      timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT ck_objeto_mapeado_tiene_tabla
        CHECK (clase = 'nativo' OR (esquema_fisico IS NOT NULL AND tabla_fisica IS NOT NULL)),
    CONSTRAINT ck_objeto_nativo_sin_tabla
        CHECK (clase = 'mapeado' OR (esquema_fisico IS NULL AND tabla_fisica IS NULL))
);

COMMENT ON COLUMN meta.objeto.editable IS
    'Si la app puede escribir en la tabla física. Se puede activar desde la UI, '
    'con aviso: en un objeto gestionado por la ingesta, el siguiente ingest-* '
    'puede pisar las ediciones manuales. raw.* y staging.* quedan fuera de esta '
    'palanca en el código (sqlBuilder): son evidencia y linaje.';
COMMENT ON COLUMN meta.objeto.filtro_obligatorio IS
    'Campos que la UI exige antes de consultar. Impide barrer tablas de hechos.';

CREATE UNIQUE INDEX ux_objeto_tabla ON meta.objeto (esquema_fisico, tabla_fisica)
    WHERE clase = 'mapeado';
CREATE UNIQUE INDEX ux_objeto_entity_type ON meta.objeto (entity_type)
    WHERE entity_type IS NOT NULL;
CREATE INDEX ix_objeto_grupo ON meta.objeto (grupo, orden) WHERE activo;

-- ── Campos ───────────────────────────────────────────────────────────────────

CREATE TABLE meta.campo (
    id             bigserial PRIMARY KEY,
    objeto_id      bigint NOT NULL REFERENCES meta.objeto(id) ON DELETE CASCADE,
    clave          text NOT NULL CHECK (clave ~ '^[a-z_][a-z0-9_]*$'),
    label          text NOT NULL,
    tipo           text NOT NULL CHECK (tipo IN
                   ('texto','texto_largo','entero','numero','booleano','fecha',
                    'fecha_hora','enum','referencia','json','uuid','geometria')),
    columna_fisica text CHECK (columna_fisica ~ '^[a-z_][a-z0-9_]*$'),
    requerido      boolean NOT NULL DEFAULT false,
    unico          boolean NOT NULL DEFAULT false,
    indexado       boolean NOT NULL DEFAULT false,
    solo_lectura   boolean NOT NULL DEFAULT false,
    por_defecto    jsonb,
    opciones       jsonb NOT NULL DEFAULT '{}',
    ayuda          text NOT NULL DEFAULT '',
    orden          integer NOT NULL DEFAULT 100,
    en_listado     boolean NOT NULL DEFAULT true,
    ancho_listado  smallint,
    activo         boolean NOT NULL DEFAULT true,
    UNIQUE (objeto_id, clave)
);

COMMENT ON COLUMN meta.campo.tipo IS
    'texto/texto_largo → text,varchar,char · entero → smallint,integer,bigint · '
    'numero → numeric,real,double · booleano → boolean · fecha → date · '
    'fecha_hora → timestamptz · enum → text con opciones.valores · '
    'referencia → uuid a entities.id o FK a la PK del objeto destino · '
    'json → jsonb · uuid → uuid · geometria → geometry (SOLO LECTURA en v1: '
    'editarla exige editor de mapa, SRID y validación PostGIS, y el dueño de las '
    'geometrías es el pipeline).';
COMMENT ON COLUMN meta.campo.activo IS
    'meta-sync lo baja a false cuando la columna física desaparece. Nunca borra: '
    'perder la definición perdería también por qué existía.';

CREATE UNIQUE INDEX ux_campo_columna ON meta.campo (objeto_id, columna_fisica)
    WHERE columna_fisica IS NOT NULL;
CREATE INDEX ix_campo_objeto ON meta.campo (objeto_id, orden) WHERE activo;

-- ── Tipos de relación ────────────────────────────────────────────────────────
--
-- Da de alta los `rel_type` que hoy son texto libre en `public.relationships`, y
-- sus reglas. `relationships` sigue siendo la ÚNICA tabla de relaciones del
-- sistema: un registro nativo puede relacionarse con un municipio sin maquinaria
-- extra porque ambos extremos son `entities.id`.

CREATE TABLE meta.tipo_relacion (
    id                bigserial PRIMARY KEY,
    clave             text UNIQUE NOT NULL CHECK (clave ~ '^[a-z][a-z0-9_]*$'),
    label             text NOT NULL,
    label_inversa     text NOT NULL,
    objeto_origen_id  bigint REFERENCES meta.objeto(id),
    objeto_destino_id bigint REFERENCES meta.objeto(id),
    cardinalidad      text NOT NULL DEFAULT 'n-1'
                      CHECK (cardinalidad IN ('1-1','1-n','n-1','n-n')),
    temporal          boolean NOT NULL DEFAULT true,
    simetrica         boolean NOT NULL DEFAULT false,
    metadata_schema   jsonb NOT NULL DEFAULT '[]',
    descripcion       text NOT NULL DEFAULT '',
    activo            boolean NOT NULL DEFAULT true
);

COMMENT ON COLUMN meta.tipo_relacion.objeto_origen_id IS
    'NULL = cualquier objeto. Sirve para acotar el autocompletado de la UI.';

-- ── Registros de objetos nativos ─────────────────────────────────────────────

CREATE TABLE meta.registro (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    objeto_id      bigint NOT NULL REFERENCES meta.objeto(id) ON DELETE RESTRICT,
    entity_id      uuid UNIQUE NOT NULL REFERENCES public.entities(id),
    clave_natural  text,
    valores        jsonb NOT NULL DEFAULT '{}',
    creado_en      timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    deleted_at     timestamptz,
    CONSTRAINT ck_registro_borrado CHECK (deleted_at IS NULL OR deleted_at > creado_en)
);

CREATE INDEX ix_registro_objeto ON meta.registro (objeto_id, id) WHERE deleted_at IS NULL;
CREATE INDEX ix_registro_valores ON meta.registro USING gin (valores jsonb_path_ops);
CREATE UNIQUE INDEX ux_registro_clave ON meta.registro (objeto_id, clave_natural)
    WHERE clave_natural IS NOT NULL AND deleted_at IS NULL;

-- Alta automática en el grafo. Hace falta una función propia porque la existente
-- `public.entities_auto_register()` recibe el entity_type como constante en
-- TG_ARGV, y aquí depende de la fila.
CREATE FUNCTION meta.registro_auto_register() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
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

CREATE TRIGGER trg_registro_entity BEFORE INSERT ON meta.registro
    FOR EACH ROW EXECUTE FUNCTION meta.registro_auto_register();

-- ── Auditoría ────────────────────────────────────────────────────────────────
--
-- Selectiva y a conciencia: estas tablas son de edición humana y bajo volumen, y
-- son exactamente lo que se querrá reconstruir el día que algo "deje de salir en
-- el mapa". `ops.job`/`ops.job_log` NO se auditan: ya son append-only y la fila
-- del job es su propio registro de auditoría.

CREATE TRIGGER audit_meta_objeto AFTER INSERT OR UPDATE OR DELETE ON meta.objeto
    FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();
CREATE TRIGGER audit_meta_campo AFTER INSERT OR UPDATE OR DELETE ON meta.campo
    FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();
CREATE TRIGGER audit_meta_tipo_relacion AFTER INSERT OR UPDATE OR DELETE ON meta.tipo_relacion
    FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();
CREATE TRIGGER audit_meta_registro AFTER INSERT OR UPDATE OR DELETE ON meta.registro
    FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();
CREATE TRIGGER audit_relationships AFTER INSERT OR UPDATE OR DELETE ON public.relationships
    FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();

-- El comando que mantiene `meta.campo` al día por introspección.
INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('meta-sync', 'Sincronizar metamodelo',
     'Actualiza meta.campo por introspección del esquema. Nunca borra: desactiva.',
     'mantenimiento',
     '[{"nombre":"objeto","flag":"--objeto","tipo":"str","requerido":false,"ayuda":"Limitar a un objeto"},{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false}]',
     true, 300, false, 62);
