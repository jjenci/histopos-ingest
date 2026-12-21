-- Presupuestos municipales (Hacienda / CONPREL): alta de la fuente en el
-- Gestor de datos activos y politica de dato del indicador que llena.
--
-- PRESUPUESTO YA EXISTIA desde la taxonomia inicial, ya clasificado como
-- `suma` en la app y con CERO observaciones: era el hueco documentado, los
-- presupuestos "vendrian de Hacienda". Esta migracion dice de donde salen.
--
-- QUE APORTA LA FUENTE, medido el 2026-09-10 sobre ficheros reales de CONPREL:
-- gasto total municipal (creditos iniciales, en euros) de 2010 a 2025, para
-- las 17 comunidades autonomas peninsulares e insulares (Ceuta y Melilla no
-- publican detalle por entidad y no se catalogan). Es la primera fuente de
-- FINANZAS PUBLICAS del catalogo, y la unica magnitud fiscal a nivel
-- `municipio`: llena provincia, ccaa y nacional solo por rollup de abajo a
-- arriba, sin ingerir un solo dato a esos niveles (son EXTENSIVOS, se suman).

-- ── 1. Alta en el Gestor de datos activos ───────────────────────────────────
-- Mismo patron que la 049 (SEPE): el alta va ANTES que la politica de dato
-- porque `preferencia_dato.dataset` tiene FK contra `indicadores.dataset`.

-- 1.a Gancho de la fuente. `dataset_version.source_id` tiene FK contra
-- `raw.raw_sources`, que puebla `cli catalog-load` desde el CSV y no una
-- migracion: se siembra una fila MINIMA con ON CONFLICT DO NOTHING para que
-- el alta funcione se aplique la migracion antes o despues del catalog-load.
-- El CSV manda (`catalogs/phase1_spain_sources.csv`, fila
-- `hacienda_central_informacion`).
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES (
    'hacienda_central_informacion',
    'Central de Informacion Economico-Financiera',
    'administraciones publicas',
    'presupuestos liquidaciones deuda estabilidad',
    'municipio',
    'Ministerio de Hacienda',
    'https://www.hacienda.gob.es/es-ES/CDI',
    'download',
    'RISP sector publico estatal / condiciones Ministerio de Hacienda',
    true,
    'mensual trimestral anual',
    'XLS',
    1,
    'Sembrada por la migracion 057 para poder dar de alta el dataset. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;

-- 1.b El dataset y su edicion. SIN vintage en el source_id, y por tanto
-- vintage 'continuo': CONPREL republica cada ejercicio sin fecha de edicion
-- propia, es un flujo continuo como el SEPE y Eurostat, no una serie de
-- informes fechados.
INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad)
VALUES (
    'hacienda_central_informacion',
    'Hacienda — presupuestos municipales (CONPREL)',
    'Ministerio de Hacienda',
    'Gasto total municipal (creditos iniciales, en euros) de los presupuestos definitivos publicados en CONPREL, de 2010 a 2025 y para las 17 CCAA con detalle por entidad. Se descartan las diputaciones, mancomunidades y demas entidades que no son ayuntamientos (columna Tip != A00/A), y las filas con Estado Inf.=''N'', que son ceros FALSOS: la entidad aun no habia informado ese presupuesto, no es que fuera cero (643 casos en 2024, entre ellos Vitoria-Gasteiz). Empieza en 2010 y no en 2005 por una ruptura metodologica de la propia fuente. No se ingieren los agregados de CCAA/nacional que tambien publica CONPREL: vienen elevados por poblacion, no observados.',
    1
)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado)
VALUES ('hacienda_central_informacion', 'hacienda_central_informacion', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- 1.c El invariante "una sola edicion vigente por dataset" se comprueba
-- contando: un indice unico parcial no se lee, y esto ademas verifica que el
-- alta OCURRIO (el ON CONFLICT podria haberla saltado en silencio).
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.dataset_version
     WHERE dataset = 'hacienda_central_informacion' AND estado = 'vigente';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 057: hacienda_central_informacion debe tener exactamente 1 edicion vigente, tiene %', n;
    END IF;
END $$;

-- ── 2. Que dataset sirve `presupuesto`, dicho explicitamente ───────────────
-- Se fija a mano, como en la 049: hoy Hacienda es el UNICO proveedor de este
-- indicador a cualquier nivel, y se declara igualmente para que el ganador
-- este DICHO el dia que entre otra fuente de finanzas publicas locales.
--
-- Se declara solo el nivel `municipio`, que es el unico que la fuente
-- OBSERVA. Provincia, CCAA y nacional NO se declaran a proposito: esos
-- valores los calcula el rollup de abajo a arriba, marcados como
-- RECONSTRUIDOS. Escribir aqui una regla de nivel superior sugeriria que hay
-- un dato observado ahi, y no lo hay.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('presupuesto', 'municipio', 1::smallint, 'hacienda_central_informacion',
         'Unico proveedor: el gasto municipal es un dato administrativo que solo publica Hacienda (CONPREL), con detalle por ayuntamiento. Los niveles superiores se agregan desde aqui y salen marcados como reconstruidos.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

-- El JOIN de arriba saltaria la fila en silencio si faltara el indicador o el
-- dataset, y el sintoma seria que la aplicacion elige fuente por
-- `dataset.prioridad` en vez de por lo que dice aqui.
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.preferencia_dato
     WHERE indicador = 'presupuesto' AND nivel = 'municipio';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 057: se esperaba 1 fila de preferencia_dato para presupuesto/municipio, hay %', n;
    END IF;
END $$;

-- ── 3. La descripcion del indicador, que era generica ───────────────────────
-- `presupuesto` existia como codigo sin una sola observacion; su descripcion
-- no decia que magnitud concreta iba a publicarse. Ahora que va a tener dato
-- importa dejar dicho que es GASTO total (no ingresos: los dos difieren, un
-- ayuntamiento puede cerrar en deficit o superavit) y que es EXTENSIVO.
UPDATE indicadores.indicador
   SET descripcion = 'Gasto total municipal (creditos iniciales del presupuesto definitivo, en euros), segun la clasificacion economica que publica Hacienda en CONPREL. NO es la recaudacion ni los ingresos totales -las dos magnitudes difieren cuando el presupuesto cierra en deficit o superavit-, sino el gasto que el ayuntamiento tiene autorizado ejecutar ese ejercicio. EXTENSIVO: es una cifra de credito presupuestario, se suma al agregar territorios.'
 WHERE codigo = 'presupuesto';
