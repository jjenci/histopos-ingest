-- Paro registrado por municipio (SEPE): alta de la fuente en el Gestor de datos
-- activos y politica de dato del indicador que llena.
--
-- POR QUE ESTA MIGRACION ES CORTA. Al reves que la 045, aqui NO hay mapeo
-- territorial ni codigos nuevos que crear:
--
--   · La clave territorial de la fuente ES la nuestra: el fichero trae el codigo
--     INE de municipio, que es directamente `geo.municipio.codigo_ine` (solo hay
--     que rellenarlo a 5 digitos, y eso es parseo, no identidad; vive en
--     `sources/sepe.py`). No hace falta una tabla de traduccion como
--     `geo.nuts_region`.
--   · El indicador `paro_registrado` YA EXISTE desde la taxonomia inicial, ya
--     esta clasificado como `suma` en INDICADOR_AGG (web/lib/core/indicadores.ts)
--     y tenia CERO observaciones. La aplicacion llevaba tiempo esperando este
--     dato; esta migracion solo dice de donde sale.
--
-- QUE APORTA LA FUENTE, medido el 2026-08-19 sobre los ficheros reales: 8.135
-- municipios y 245 meses de 2006-01 a 2026-06. Es lo primero que llena el nivel
-- `municipio` mas alla de `renta` (Atlas del INE), y lo primero MENSUAL fuera de
-- `nacional` (hasta ahora, solo el IPC).

-- ── 1. Alta en el Gestor de datos activos ───────────────────────────────────
-- VA ANTES QUE LA POLITICA DE DATO (punto 2): `preferencia_dato.dataset` tiene FK
-- contra `indicadores.dataset`. Mismo patron y mismo motivo que en la 044 y la
-- 045: la 043 sembro `dataset`/`dataset_version` como backfill de una sola vez y
-- ningun codigo las crea despues, asi que una fuente que no se de de alta aqui
-- ingiere y publica pero no aparece en el Gestor, y sus observaciones salen de
-- `v_observacion` con `dataset` a NULL.

-- 1.a Gancho de la fuente. `dataset_version.source_id` tiene FK contra
-- `raw.raw_sources`, que puebla `cli catalog-load` desde el CSV y no una
-- migracion: se siembra una fila MINIMA con ON CONFLICT DO NOTHING para que el
-- alta funcione se aplique la migracion antes o despues del catalog-load. El CSV
-- manda.
INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes
) VALUES (
    'sepe_paro_municipios',
    'Paro registrado por municipios',
    'territorios mercado laboral',
    'paro registrado por municipio sexo edad sector',
    'municipio',
    'Servicio Publico de Empleo Estatal',
    'https://sede.sepe.gob.es/es/portaltrabaja/resources/sede/datos_abiertos/datos',
    'download',
    'RISP SEPE / Ley 37/2007 y RD 1495/2011 con atribucion',
    true,
    'mensual',
    'CSV cp1252 delimitado por ; y XLS legacy (BIFF)',
    1,
    'Sembrada por la migracion 049 para poder dar de alta el dataset. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;

-- 1.b El dataset y su edicion. SIN vintage en el source_id, y por tanto vintage
-- 'continuo', por el mismo motivo que Eurostat: el SEPE no publica ediciones
-- fechadas. Reescribe el fichero del anio en curso cada mes y republica los
-- anteriores sin renombrarlos, asi que es un flujo continuo (como la API del INE)
-- y no una serie de informes con vintage. La trazabilidad de cada captura no se
-- pierde: vive en su snapshot.
INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad)
VALUES (
    'sepe_paro_municipios',
    'SEPE — paro registrado por municipio',
    'Servicio Publico de Empleo Estatal',
    'Paro registrado mensual por municipio, de 2006 a hoy, del portal de datos abiertos de la sede electronica del SEPE (un fichero por anio). Es la unica fuente del proyecto con detalle municipal y frecuencia mensual. OJO a dos huecos de la propia fuente: diciembre de 2020 no se publica en ningun formato, y el CSV de 2013 solo trae enero-abril (mayo-diciembre entran por los dos ficheros XLS semestrales). Desde 2022 los recuentos menores que 5 llegan censurados como "<5" y se publican como valor nulo con tipo_dato = "<5", nunca como cero.',
    1
)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado)
VALUES ('sepe_paro_municipios', 'sepe_paro_municipios', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

-- 1.c El invariante "una sola edicion vigente por dataset"
-- (ux_dataset_version_vigente) es estructural, pero un indice unico PARCIAL no se
-- comprueba leyendolo: se comprueba contando. Esto verifica ademas que el alta
-- OCURRIO (el ON CONFLICT podria haberla saltado en silencio).
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.dataset_version
     WHERE dataset = 'sepe_paro_municipios' AND estado = 'vigente';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 049: sepe_paro_municipios debe tener exactamente 1 edicion vigente, tiene %', n;
    END IF;
END $$;

-- ── 2. Que dataset sirve `paro_registrado`, dicho explicitamente ────────────
-- Se fija a mano en vez de dejar que lo decida `dataset.prioridad` o el orden de
-- las filas, que es el patron que fijo la 043. Hoy el SEPE es el UNICO proveedor
-- de este indicador a cualquier nivel, asi que la fila podria parecer redundante;
-- se escribe igualmente para que el ganador este DICHO el dia que entre otra
-- fuente de paro registrado (Hacienda, los servicios autonomicos de empleo).
--
-- Se declara solo el nivel `municipio`, que es el unico que la fuente OBSERVA.
-- Provincia, CCAA y nacional NO se declaran a proposito: esos valores los calcula
-- el rollup de abajo a arriba, que los marca como RECONSTRUIDOS
-- (web/lib/core/procedencia.ts). Escribir aqui una regla de nivel superior
-- sugeriria que hay un dato observado a ese nivel, y no lo hay.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('paro_registrado', 'municipio', 1::smallint, 'sepe_paro_municipios',
         'Unico proveedor: el paro registrado es un dato administrativo del SEPE, y solo el lo publica por municipio. Los niveles superiores se agregan desde aqui y salen marcados como reconstruidos.')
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
     WHERE indicador = 'paro_registrado' AND nivel = 'municipio';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 049: se esperaba 1 fila de preferencia_dato para paro_registrado/municipio, hay %', n;
    END IF;
END $$;

-- ── 3. La descripcion del indicador, que estaba vacia de contenido util ─────
-- `paro_registrado` existia como codigo sin una sola observacion, asi que nadie
-- habia tenido que explicar QUE mide. Ahora que va a pintarse en el mapa importa,
-- y sobre todo importa que no se confunda con las otras dos medidas de paro que
-- ya sirve la aplicacion.
UPDATE indicadores.indicador
   SET descripcion = 'Personas demandantes de empleo no ocupadas inscritas en los servicios publicos de empleo el ultimo dia del mes. Es un registro ADMINISTRATIVO, no una encuesta: NO es `epa_tasa_paro` (Encuesta de Poblacion Activa del INE, trimestral, definicion OIT) ni `tasa_paro_oit`. Un parado registrado puede no ser parado OIT y al reves, y la diferencia entre ambas medidas es grande y conocida. EXTENSIVA: es un conteo de personas, se suma al agregar territorios.'
 WHERE codigo = 'paro_registrado';
