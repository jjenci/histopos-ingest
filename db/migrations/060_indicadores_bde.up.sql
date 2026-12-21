-- Banco de España — crédito de entidades de depósito a AAPP y OSR, por
-- provincia, CCAA y total nacional (tablas 4.28/4.29 del Boletín Estadístico).
--
-- POR QUÉ ESTA MIGRACIÓN EXISTE Y QUÉ VERIFICÓ EN VIVO EL 2026-09-10. El
-- catálogo traía `bde_estadisticas` como candidata desde el principio con una
-- licencia sin evidencia citable («Terminos de uso estadisticas Banco de
-- Espana con atribucion», sin URL ni texto comprobado). Verificado en vivo:
--
--   · El API JSON documentado (`app.bde.es/bierest/resources/srdatosapp/`)
--     funciona (HTTP 200, sin clave) pero exige conocer de antemano el código
--     interno de cada serie (`D_BFDE0001`…) y no publica un listado navegable:
--     catalogar 122 series a mano habría sido adivinar códigos.
--   · La descarga CSV masiva por tabla del Boletín Estadístico
--     (`.../estadisticas/compartido/datos/csv/{tabla}.csv`, enlazada desde
--     `.../estadisticas/recursos/descargas-completas.html`) SÍ funciona sin
--     clave y trae de una vez todas las columnas de la tabla con su propio
--     código de serie — es la vía que usa `sources/bde.py`.
--   · La licencia NO es CC-BY con nombre: es la política de reutilización
--     propia del Banco de España
--     (`terminos-de-uso.html`, verificada en vivo el 2026-09-10), reutilización
--     libre con atribución obligatoria. El texto exacto queda como evidencia
--     citable en `raw.raw_license_evidence` (punto 1 de abajo), que hasta esta
--     migración ninguna fuente del proyecto poblaba.
--
-- QUÉ APORTA LA FUENTE: un solo concepto («Créditos. A AAPP y OSR», miles de
-- euros, trimestral) publicado EXACTO en los tres niveles territoriales de una
-- vez — no son series distintas: las provincias de una CCAA y las CCAA de
-- España suman al total nacional de la propia tabla del BdE. Es la primera
-- fuente del catálogo que observa directamente `nacional`, `ccaa` y
-- `provincia` para el mismo indicador.

-- ── 1. Evidencia de licencia, citable ───────────────────────────────────────
-- Hasta ahora ninguna fuente poblaba `raw.raw_license_evidence` (la tabla
-- existe desde la migración 007 pero ningún adaptador ni migración la usaba).
-- Esta fuente es la primera en la que la tarea exige explícitamente evidencia
-- verificable, así que aquí se deja el rastro: se capturó a mano con WebFetch
-- el 2026-09-10, no con `PoliteSession` (no es una captura del pipeline, es la
-- verificación previa a escribir código), por eso `document_id` queda NULL.
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES (
    'bde_estadisticas',
    'Estadisticas Banco de Espana',
    'economia instituciones financieras',
    'credito de entidades de deposito a AAPP y OSR por provincia CCAA y total nacional',
    'nacional ccaa provincia',
    'Banco de Espana',
    'https://www.bde.es/webbe/es/estadisticas/recursos/descargas-completas.html',
    'download',
    'Politica de reutilizacion del Banco de Espana (terminos-de-uso.html) con atribucion obligatoria; no es CC-BY con nombre; evidencia citable en raw_license_evidence',
    true,
    'trimestral',
    'CSV descarga masiva por tabla del Boletin Estadistico',
    2,
    'Sembrada por la migracion 060 para poder dar de alta el dataset. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
-- `raw_license_evidence` NO tiene constraint unico (solo la PK sobre `id`), asi que
-- un `ON CONFLICT DO NOTHING` aqui NUNCA dispara y cada re-ejecucion duplicaba la
-- evidencia (medidas 2 filas identicas en la BD dev el 2026-09-10). El guardia real
-- es un WHERE NOT EXISTS sobre (source_id, evidence_url).
SELECT 
    'bde_estadisticas',
    'https://www.bde.es/wbe/es/estadisticas/recursos/terminos/terminos-de-uso.html',
    'Términos de uso de las estadísticas del Banco de España',
    'La información estadística publicada en el sitio web del Banco de España se pone a disposición del público de forma gratuita, con libre acceso y uso, conforme a los principios de transparencia y reutilización de la información pública. No obstante, esta política no implica un derecho a acceder a datos confidenciales ni se aplica a datos de terceros.

La reutilización de la información estadística está permitida bajo las siguientes condiciones:

1. Integridad de la información: No se podrá alterar el contenido de la información ni sus metadatos. No se podrá desnaturalizar el sentido de la información.
2. Citación de la fuente: Debe citarse siempre el Banco de España como fuente, de alguna de las siguientes formas: En caso de no realizar tratamiento de los datos: «Fuente: Sitio web del Banco de España (www.bde.es)». En caso de realizar tratamiento de los datos: «Fuente: Elaboración propia con datos extraídos del sitio web del Banco de España (www.bde.es)».
3. Fecha de actualización: Debe mencionarse la fecha de la última actualización de la información reutilizada, siempre que esté disponible en el original.
4. Datos personales: Cuando la información contenga datos de carácter personal, se deberá respetar la finalidad concreta para la que se permite su reutilización. Se deberá mantener la confidencialidad de los datos personales y queda prohibido realizar procesos orientados a la reidentificación de sus titulares.
5. Responsabilidad del usuario: El uso de los datos se realiza bajo la exclusiva responsabilidad del usuario. El Banco de España no será responsable de ningún tipo de daño o perjuicio que pueda derivarse directa o indirectamente del uso de la información reutilizada.
6. Neutralidad institucional: No se podrá indicar, insinuar o sugerir que el Banco de España participa, patrocina o apoya la reutilización que se lleve a cabo con la información.

Limitaciones y advertencias: Cuando la información se incorpore a documentos u otros medios que vayan a ser vendidos o cedidos de forma no gratuita, deberá anunciarse que dicha información puede obtenerse libre de cargo a través del sitio web del Banco de España.

[Transcripción literal de https://www.bde.es/wbe/es/estadisticas/recursos/terminos/terminos-de-uso.html, verificada en vivo (HTTP 200) el 2026-09-10. No hay restriccion de uso comercial.]',
    'Fuente: Elaboración propia con datos extraídos del sitio web del Banco de España (www.bde.es)',
    'agente-dev/verificacion-2026-09-10',
    '{"metodo": "WebFetch en vivo", "url_datos_verificada": "https://www.bde.es/webbe/es/estadisticas/recursos/descargas-completas.html", "tablas": ["be0428", "be0429"]}'::jsonb

WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'bde_estadisticas'
      AND evidence_url = 'https://www.bde.es/wbe/es/estadisticas/recursos/terminos/terminos-de-uso.html'
);

-- ── 2. El codigo nuevo ───────────────────────────────────────────────────────
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('credito_aapp_osr_bde', 'Crédito a AAPP y OSR (BdE)', 'euros',
     'Crédito concedido por entidades de depósito a Administraciones Públicas y Otros Sectores Residentes (AAPP y OSR), según las tablas 4.28 (provincia) y 4.29 (CCAA) del Boletín Estadístico del Banco de España. Trimestral. INTENSIVA: es un saldo vivo, no se suma sin más al agregar territorios de forma ingenua salvo que la propia fuente lo confirme (el total nacional se publica ya calculado por el BdE, no se deriva sumando provincias/CCAA).')
ON CONFLICT (codigo) DO NOTHING;

-- ── 3. Alta en el Gestor de datos activos ───────────────────────────────────
-- VA ANTES QUE LA POLITICA DE DATO (punto 4): `preferencia_dato.dataset` tiene
-- FK contra `indicadores.dataset`. Mismo orden que la 044/045/049.
INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad)
VALUES (
    'bde_estadisticas',
    'Banco de España — crédito a AAPP y OSR',
    'Banco de España',
    'Crédito de entidades de depósito a Administraciones Públicas y Otros Sectores Residentes, por provincia, CCAA y total nacional. Tablas 4.28/4.29 del Boletín Estadístico, trimestral, en miles de euros. Es la primera fuente del catálogo que observa directamente los tres niveles territoriales españoles para el mismo concepto: el total nacional lo publica el propio BdE (columna "Total nacional" de la tabla 4.28), no es una suma nuestra.',
    2
)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado)
VALUES ('bde_estadisticas', 'bde_estadisticas', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.dataset_version
     WHERE dataset = 'bde_estadisticas' AND estado = 'vigente';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 060: bde_estadisticas debe tener exactamente 1 edicion vigente, tiene %', n;
    END IF;
END $$;

-- ── 4. Politica de dato: unico proveedor, en los tres niveles ──────────────
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('credito_aapp_osr_bde', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: columna "Total nacional" de la tabla 4.28, publicada por el propio BdE.'),
        ('credito_aapp_osr_bde', 'ccaa', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: tabla 4.29 del Boletin Estadistico.'),
        ('credito_aapp_osr_bde', 'provincia', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: tabla 4.28 del Boletin Estadistico.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.preferencia_dato
     WHERE indicador = 'credito_aapp_osr_bde';
    IF n <> 3 THEN
        RAISE EXCEPTION 'Migracion 060: se esperaban 3 filas de preferencia_dato para credito_aapp_osr_bde (nacional/ccaa/provincia), hay %', n;
    END IF;
END $$;
