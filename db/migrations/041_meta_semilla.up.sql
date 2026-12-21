-- Semilla del metamodelo: híbrida, y con motivo.
--
-- Los OBJETOS van a mano porque llevan información que ninguna introspección
-- puede adivinar: cómo se llaman en singular y plural, qué campo es la etiqueta
-- visible, quién los gestiona, si están particionados, qué filtro exige la UI
-- antes de consultarlos. Nada de eso está en `information_schema`.
--
-- Los CAMPOS del núcleo también van a mano, para que un `migrate up` a secas
-- deje una UI utilizable sin tener que ejecutar Python. El resto los rellena
-- `cli meta-sync` por introspección, y `meta-sync --dry-run` sirve de lint de
-- deriva cuando una migración futura añada columnas.
--
-- Alternativas descartadas: una semilla 100 % a mano son ~200 filas de SQL que
-- se pudren en la siguiente migración; una 100 % por introspección hace que
-- `migrate up` no baste para tener nada.

-- ── Objetos del grafo (los 12 entity_type con trigger) ───────────────────────

INSERT INTO meta.objeto
    (clave, label_sing, label_plur, clase, esquema_fisico, tabla_fisica, pk_fisica,
     entity_type, nivel_key, campo_etiqueta, campo_orden, icono, grupo,
     gestionado_por, editable, descripcion, orden)
VALUES
    ('nacion', 'Nación', 'Naciones', 'mapeado', 'geo', 'nacion', '{id}',
     'nacion', 'nacion', 'nombre', 'nombre', 'Globe', 'canonico', 'ingesta', false,
     'Raíz de la jerarquía territorial.', 10),
    ('ccaa', 'Comunidad autónoma', 'Comunidades autónomas', 'mapeado', 'geo', 'comunidad_autonoma', '{id}',
     'ca', 'ccaa', 'nombre', 'nombre', 'Map', 'canonico', 'mixto', true,
     '19 comunidades y ciudades autónomas.', 11),
    ('provincia', 'Provincia', 'Provincias', 'mapeado', 'geo', 'provincia', '{id}',
     'provincia', 'provincia', 'nombre', 'nombre', 'Map', 'canonico', 'mixto', true,
     '52 provincias, con sus escaños al Congreso.', 12),
    ('municipio', 'Municipio', 'Municipios', 'mapeado', 'geo', 'municipio', '{id}',
     'municipio', 'municipio', 'nombre', 'nombre', 'MapPin', 'canonico', 'mixto', true,
     '~8.100 municipios.', 13),
    ('seccion', 'Sección censal', 'Secciones censales', 'mapeado', 'geo', 'seccion_censal', '{id}',
     'seccion', 'seccion', 'nombre', 'codigo_ine', 'Grid2x2', 'canonico', 'ingesta', false,
     '~36.000 secciones. La geometría puede faltar.', 14),
    ('mesa', 'Mesa electoral', 'Mesas electorales', 'mapeado', 'geo', 'mesa_electoral', '{id}',
     'mesa', 'mesa', 'nombre', 'codigo_ine', 'Vote', 'canonico', 'ingesta', false,
     '~60.000 mesas. Sin geometría propia.', 15),
    ('barrio', 'Barrio', 'Barrios', 'mapeado', 'geo', 'barrio', '{id}',
     'barrio', 'barrio', 'nombre', 'nombre', 'Home', 'canonico', 'ingesta', false,
     'Nivel declarado, sin datos todavía.', 16),
    ('supranacional', 'Supranacional', 'Supranacionales', 'mapeado', 'geo', 'supranacional', '{id}',
     'supranacional', 'supranacional', 'nombre', 'nombre', 'Globe2', 'canonico', 'ingesta', false,
     'Nivel declarado, sin datos todavía.', 9),
    ('partido', 'Partido', 'Partidos', 'mapeado', 'elections', 'partido', '{id}',
     'partido', NULL, 'nombre', 'nombre', 'Flag', 'canonico', 'web', true,
     'Catálogo de partidos, con su forma canónica y sus alias.', 20),
    ('eleccion', 'Elección', 'Elecciones', 'mapeado', 'elections', 'eleccion', '{id}',
     'eleccion', NULL, 'denominacion', 'fecha', 'CalendarDays', 'canonico', 'web', true,
     'Convocatorias electorales.', 21),
    ('saved_view', 'Vista guardada', 'Vistas guardadas', 'mapeado', 'analysis', 'saved_view', '{id}',
     'saved_view', NULL, 'label', 'created_at', 'Bookmark', 'canonico', 'web', false,
     'Consultas, grupos, métricas y fronteras del usuario.', 30),
    ('escenario', 'Escenario', 'Escenarios', 'mapeado', 'analysis', 'escenario', '{id}',
     'escenario', NULL, 'nombre', 'nombre', 'Layers', 'canonico', 'web', false,
     'Workspace versionable del explorador.', 31);

-- ── Objetos de indicadores ───────────────────────────────────────────────────

INSERT INTO meta.objeto
    (clave, label_sing, label_plur, clase, esquema_fisico, tabla_fisica, pk_fisica,
     campo_etiqueta, campo_orden, icono, grupo, gestionado_por, editable,
     vista_lectura, filtro_obligatorio, descripcion, orden)
VALUES
    ('indicador', 'Indicador', 'Indicadores', 'mapeado', 'indicadores', 'indicador', '{codigo}',
     'nombre', 'codigo', 'Ruler', 'canonico', 'web', true,
     NULL, '[]', 'Taxonomía de qué se mide. La edita /admin.', 40),
    ('fuente_serie', 'Serie', 'Series', 'mapeado', 'indicadores', 'fuente_serie', '{id}',
     'nombre', 'nombre', 'LineChart', 'canonico', 'ingesta', false,
     NULL, '[]', 'Una serie de un proveedor, con su licencia y atribución.', 41),
    ('observacion', 'Observación', 'Observaciones', 'mapeado', 'indicadores', 'observacion', '{id}',
     'periodo', 'periodo', 'Sigma', 'canonico', 'ingesta', false,
     -- Se lee por la vista, que ya resuelve serie, licencia y atribución.
     'indicadores.v_observacion',
     -- Millones de filas: sin un filtro que acote, el grid barrería la tabla.
     '["serie_id"]',
     'El dato. Millones de filas: la UI exige filtrar por serie.', 42);

-- ── Objetos del raw lake y staging (solo lectura, siempre) ───────────────────

INSERT INTO meta.objeto
    (clave, label_sing, label_plur, clase, esquema_fisico, tabla_fisica, pk_fisica,
     campo_etiqueta, campo_orden, orden_desc, icono, grupo, gestionado_por,
     editable, soft_delete, descripcion, orden)
VALUES
    ('raw_source', 'Fuente', 'Fuentes', 'mapeado', 'raw', 'raw_sources', '{source_id}',
     'name', 'source_id', false, 'Database', 'bruto', 'ingesta', false, false,
     'Catálogo de fuentes externas, con su licencia.', 50),
    ('raw_document', 'Documento', 'Documentos', 'mapeado', 'raw', 'raw_documents', '{id}',
     'document_url', 'retrieved_at', true, 'FileText', 'bruto', 'ingesta', false, false,
     'Un recurso concreto de una fuente.', 51),
    ('raw_snapshot', 'Snapshot', 'Snapshots', 'mapeado', 'raw', 'raw_snapshots', '{id}',
     'snapshot_hash', 'fetched_at', true, 'Camera', 'bruto', 'ingesta', false, false,
     'Evidencia inmutable: los bytes tal cual llegaron.', 52),
    ('normalization_run', 'Ejecución de normalización', 'Ejecuciones de normalización',
     'mapeado', 'staging', 'normalization_runs', '{id}',
     'source_id', 'started_at', true, 'Cog', 'bruto', 'ingesta', false, false,
     'Un intento de interpretar un snapshot.', 53),
    ('unmapped_record', 'Registro sin mapear', 'Registros sin mapear',
     'mapeado', 'staging', 'unmapped_raw_records', '{id}',
     'reason', 'created_at', true, 'HelpCircle', 'bruto', 'ingesta', false, false,
     'Lo que deberíamos saber colocar y no supimos.', 54);

-- ── Campos del núcleo ────────────────────────────────────────────────────────
--
-- Solo los objetos que se editan de verdad hoy. El resto los trae meta-sync.

INSERT INTO meta.campo (objeto_id, clave, label, tipo, columna_fisica, requerido, unico, solo_lectura, opciones, orden, en_listado, ayuda)
SELECT o.id, c.clave, c.label, c.tipo, c.columna, c.requerido, c.unico, c.solo_lectura, c.opciones::jsonb, c.orden, c.en_listado, c.ayuda
  FROM meta.objeto o
  JOIN (VALUES
    -- indicadores.indicador
    ('indicador', 'codigo',         'Código',          'texto',       'codigo',         true,  true,  true,  '{"patron":"^[a-z0-9_]+$"}', 10, true,  'Identificador estable. No se cambia: hay series colgando.'),
    ('indicador', 'nombre',         'Nombre',          'texto',       'nombre',         true,  false, false, '{"max":120}',               20, true,  ''),
    ('indicador', 'unidad_defecto', 'Unidad',          'texto',       'unidad_defecto', false, false, false, '{"max":40}',                30, true,  'Unidad canónica en la que se publica.'),
    ('indicador', 'descripcion',    'Descripción',     'texto_largo', 'descripcion',    false, false, false, '{}',                        40, false, ''),

    -- elections.partido
    ('partido', 'id',          'Id',        'entero',  'id',          true,  true,  true,  '{}',                        10, false, ''),
    ('partido', 'sigla',       'Sigla',     'texto',   'sigla',       true,  true,  false, '{"max":40}',                20, true,  ''),
    ('partido', 'nombre',      'Nombre',    'texto',   'nombre',      true,  false, false, '{"max":200}',               30, true,  ''),
    ('partido', 'color_hex',   'Color',     'texto',   'color_hex',   false, false, false, '{"patron":"^#[0-9a-fA-F]{6}$"}', 40, true, 'Color con el que se pinta en mapa y gráficos.'),
    ('partido', 'canonico_id', 'Canónico',  'entero',  'canonico_id', true,  false, false, '{}',                        50, true,  'Partido canónico del que este es alias.'),
    ('partido', 'deleted_at',  'Borrado',   'fecha_hora', 'deleted_at', false, false, true, '{}',                       90, false, ''),

    -- elections.eleccion
    ('eleccion', 'id',           'Id',           'texto', 'id',           true,  true,  true,  '{"patron":"^[a-z0-9-]+$"}', 10, true,  'Slug estable, p. ej. generales-2023-07-23.'),
    ('eleccion', 'tipo',         'Tipo',         'texto', 'tipo',         true,  false, false, '{"max":40}',                20, true,  ''),
    ('eleccion', 'fecha',        'Fecha',        'fecha', 'fecha',        true,  false, false, '{}',                        30, true,  ''),
    ('eleccion', 'denominacion', 'Denominación', 'texto', 'denominacion', true,  false, false, '{"max":200}',               40, true,  ''),

    -- geo.municipio
    ('municipio', 'id',           'Id',         'entero',    'id',           true,  true,  true,  '{}',            10, false, ''),
    ('municipio', 'codigo_ine',   'Código INE', 'texto',     'codigo_ine',   true,  true,  true,  '{"max":5}',     20, true,  'Cinco dígitos: provincia + municipio.'),
    ('municipio', 'nombre',       'Nombre',     'texto',     'nombre',       true,  false, false, '{"max":200}',   30, true,  ''),
    ('municipio', 'provincia_id', 'Provincia',  'referencia','provincia_id', true,  false, false, '{"objeto":"provincia"}', 40, true, ''),
    ('municipio', 'poblacion',    'Población',  'entero',    'poblacion',    false, false, false, '{"min":0}',     50, true,  ''),
    ('municipio', 'geom',         'Geometría',  'geometria', 'geom',         false, false, true,  '{}',            60, false, 'Solo lectura: la mantiene el pipeline.'),

    -- indicadores.fuente_serie
    ('fuente_serie', 'id',            'Id',           'entero', 'id',            true,  true,  true, '{}',          10, false, ''),
    ('fuente_serie', 'source_id',     'Fuente',       'texto',  'source_id',     true,  false, true, '{}',          20, true,  ''),
    ('fuente_serie', 'serie_externa', 'Id en origen', 'texto',  'serie_externa', true,  false, true, '{}',          30, true,  ''),
    ('fuente_serie', 'indicador',     'Indicador',    'referencia','indicador',  true,  false, true, '{"objeto":"indicador"}', 40, true, ''),
    ('fuente_serie', 'nombre',        'Nombre',       'texto',  'nombre',        true,  false, true, '{}',          50, true,  ''),
    ('fuente_serie', 'unidad',        'Unidad',       'texto',  'unidad',        true,  false, true, '{}',          60, true,  ''),
    ('fuente_serie', 'nivel',         'Nivel',        'texto',  'nivel',         true,  false, true, '{}',          70, true,  ''),
    ('fuente_serie', 'licencia',      'Licencia',     'texto',  'licencia',      true,  false, true, '{}',          80, true,  'Obligatoria: ninguna serie existe sin ella.')
  ) AS c(objeto, clave, label, tipo, columna, requerido, unico, solo_lectura, opciones, orden, en_listado, ayuda)
    ON c.objeto = o.clave;

-- ── Tipos de relación ────────────────────────────────────────────────────────

INSERT INTO meta.tipo_relacion (clave, label, label_inversa, cardinalidad, temporal, descripcion, activo) VALUES
    ('belongs_to', 'pertenece a', 'contiene', 'n-1', true,
     'Jerarquía territorial: municipio→provincia→CCAA→nación. El único tipo con datos hoy.', true),
    ('sucede_a', 'sucede a', 'precede a', 'n-1', true,
     'Continuidad histórica entre entidades (un partido que se refunda).', false),
    ('fusion_con', 'se fusiona con', 'se fusiona con', 'n-n', true,
     'Fusión de entidades. Simétrica.', false),
    ('alias_de', 'es alias de', 'tiene como alias', 'n-1', false,
     'Nombre alternativo. En partidos ya lo cubre canonico_id.', false);

UPDATE meta.tipo_relacion SET simetrica = true WHERE clave = 'fusion_con';

-- Refresca la estimación de filas para que el navegador de datos no tenga que
-- contar. Se vuelve a refrescar en cada meta-sync.
UPDATE meta.objeto o
   -- reltuples = -1 en tablas nunca analizadas: NULL, no 0.
   SET filas_estimadas = CASE WHEN c.reltuples < 0 THEN NULL ELSE c.reltuples::bigint END
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE o.clase = 'mapeado'
   AND n.nspname = o.esquema_fisico
   AND c.relname = o.tabla_fisica;
