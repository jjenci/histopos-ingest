-- 175 · Orden de fuentes en la BD y preferencia por ámbito (fase 4 de la generalización, I1).
--
-- POR QUÉ. El orden de las fuentes de un dato (qué edición de qué dataset sirve el indicador a
-- un nivel y con una expresión) está escrito tres veces en la app: en SQL (`ctePreferencia` +
-- `ORDEN_FUENTE` de web/lib/queries.ts, que usan resolverFuente y candidatosFuente), en un sort
-- de TypeScript para la cobertura del catálogo (`datasetPreferido` de
-- web/lib/core/resolucionFuente.ts) y, encima, en el cliente (API-87). Las tres tienen que
-- coincidir o la leyenda acredita otra fuente que la servida. Aquí el orden pasa a la BD, una
-- vez, y la app solo lo lee (la nueva ruta de datos, fase 4 D2; el catálogo, D3).
-- Y la preferencia declarada (indicadores.preferencia_dato) solo sabía de nivel textual ('*' =
-- cualquiera): no podía decir «dentro de este ámbito manda este dataset» (ING-18; un dataset
-- regional no podía ganar solo en su región, y España no puede ser un país más con el INE
-- mandando dentro de España y WPP/BM en el mundo).
--
-- QUÉ AÑADE.
--   indicadores.preferencia_dato.ambito_entidad_id  (FK a geo.entidad, índice parcial) la
--       preferencia vale solo dentro de ese ámbito: cuando la entidad está en el camino del
--       ámbito pedido. NULL (todas las filas de hoy) = en cualquier ámbito, como hasta ahora.
--       La PK (indicador, nivel, dimensiones, prioridad) no cambia (el ON CONFLICT de la 090 y
--       de la ingesta la nombran): una preferencia por ámbito que repita la celda de otra
--       general lleva otra `prioridad`; la gana igual, porque el ámbito va primero.
--       PENDIENTE antes de la PRIMERA fila con ámbito (hoy no hay ninguna): preferencia_dato
--       viaja como semilla del baseline (db/baseline/tablas_semilla.txt) y una fila con ámbito
--       llevaría un id de geo.entidad que una BD desde cero no tiene (la FK rompería la carga
--       de semillas.sql al regenerar el baseline). Hará falta un token estable en vez del id o
--       dejar esas filas fuera de la semilla; anular la columna en la semilla NO vale (la fila
--       pasaría a valer en todo el mundo). Y geo.gestion_eliminar no mira
--       preferencia_dato.ambito_entidad_id: con la primera fila con ámbito, borrar esa entidad
--       daría un error de clave foránea sin el mensaje DM002; resolverlo entonces.
--   indicadores.orden_fuentes(p_indicador, p_nivel, p_dimensiones, p_camino)
--       las ediciones con dato del indicador a ese nivel y con esa expresión, en el orden en que
--       se sirven (orden 0 = la titular). Ver su comentario y el detalle abajo.
--   indicadores.nivel_esquema  region y subregion: los dos niveles M49 por encima de los
--       países (esquema un_m49; geo.ubicacion_nivel de la cartografía un_m49, profundidades -2
--       y -1). Con ellas las subregiones tienen nivel del dato (geo.nivel_local.nivel_dato, que
--       pone `niveles-load` desde ingest/catalogs/niveles_locales.csv, no esta migración) y se
--       pueden pedir y autocompletar desde los países como un nivel más. Uno por profundidad,
--       como adm1..adm5 con world_admin_area: el nivel del dato es el token con que se piden, y
--       tiene que decir cuál de las dos. Prioridad por detrás de mundo (80): el mundo lleva
--       también el M49 001 y su código de nivel sigue siendo el del Banco Mundial (WLD).
--
-- EL ORDEN (orden_fuentes), de la app de hoy sin cambiar nada con p_camino vacío:
--   candidatas  las ediciones (indicadores.dataset_version, no retiradas) con dato del
--               indicador en indicadores.catalogo_cobertura al nivel pedido o a uno que es otro
--               nombre de él (nivel_esquema.alias_de = p_nivel: con 'pais' entra 'nacional', la
--               España del INE, sin reescribir sus filas) y con la expresión EXACTA pedida (la
--               celda del catálogo; la expresión completa la resuelve quien llama: defecto del
--               indicador, ausencias). La metadata (variante) no cuenta: el orden no depende de
--               ella.
--               Las de un ALIAS solo como complemento (regla 1): entran si el nivel pedido tiene
--               ediciones propias no retiradas en la celda, o si la preferencia ganadora es una
--               CON ámbito (en p_camino) que nombra su dataset (y entonces solo las de ese
--               dataset). Sin ninguna propia y sin esa preferencia, ninguna fila, como hoy: el
--               mapa mundial de un indicador que solo publica 'nacional' (el INE o el Banco de
--               España: deuda_pde, epa_tasa_paro, ipc…; 19 celdas en el PC el 2026-11-27) sigue
--               diciendo «sin dato a este nivel» y no enseña solo España.
--   titular     la preferencia más específica que aplica (como ctePreferencia):
--                 1. con ámbito en el camino antes que sin él, y el ámbito más hondo antes;
--                 2. la del nivel pedido antes que la comodín '*';
--                 3. la que coincide en más ejes de la expresión pedida;
--                 4. menor `prioridad`;
--                 5. la más general (menos ejes);
--                 6. el código del dataset.
--               Aplica si es COMPATIBLE con la expresión: en los ejes que nombran las dos,
--               coinciden. Sin ámbito en el camino, una preferencia con ámbito no aplica: con
--               p_camino vacío el resultado no depende de la columna nueva.
--   orden       (como ORDEN_FUENTE) el dataset titular; la edición fijada (fijar_version); el
--               nivel pedido antes que sus alias (NUEVO: sin él, el INE de 'nacional' pasaría
--               por delante de WPP y del BM en el mapa mundial por la prioridad de su dataset);
--               la prioridad del dataset; la edición vigente; la más reciente (vigente_desde
--               DESC NULLS LAST); el source_id. Titular y edición fijada solo suben una edición
--               de un alias si la preferencia ganadora tiene ámbito (regla 2): ni la comodín
--               '*' ni una del nivel sin ámbito la suben (la '*' de poblacion,
--               ine_datos_abiertos, «dentro de España manda el INE», no hace al INE titular del
--               mapa mundial de 'pais' si falta la preferencia de 'pais'). Una edición de un alias
--               nunca va delante de una propia salvo por una preferencia con ámbito.
--
-- LEE indicadores.catalogo_cobertura por su nombre dentro de un cuerpo de texto (sin BEGIN
-- ATOMIC): pg_depend no la ata a la vista, así que la 177 puede renombrarla y crear la nueva con
-- el mismo nombre (enmienda E.1 del plan) y esta función lee la nueva sin tocarla. Hasta que la
-- vista se refresque, una edición recién cargada no está en el orden (como en el catálogo).
--
-- LOCKS. El ALTER de preferencia_dato toma ACCESS EXCLUSIVE sobre una tabla de 277 filas que la
-- web lee en el catálogo, hasta el COMMIT; la FK, SHARE ROW EXCLUSIVE sobre geo.entidad (no
-- frena lecturas) y recorre las 277 filas (todas NULL). El índice, sobre las mismas 277. El
-- INSERT en nivel_esquema, ROW EXCLUSIVE. Nada recorre observacion. Milisegundos.
--
-- No lee datos de la ingesta para decidir nada: pasa sobre el baseline vacío
-- (db/baseline/README.md).

-- ── 1. La preferencia por ámbito ───────────────────────────────────────────────────
ALTER TABLE indicadores.preferencia_dato
    ADD COLUMN ambito_entidad_id bigint REFERENCES geo.entidad (id);

-- Parcial: casi todas las filas no tienen ámbito. Sirve también al borrado de una entidad
-- (la comprobación de la FK).
CREATE INDEX preferencia_dato_ambito ON indicadores.preferencia_dato (ambito_entidad_id)
    WHERE ambito_entidad_id IS NOT NULL;

COMMENT ON COLUMN indicadores.preferencia_dato.ambito_entidad_id IS
    'Ámbito en el que vale la preferencia (175, ING-18): una entidad de geo.entidad (se compara '
    'su canónica) que tiene que estar en el camino del ámbito pedido (orden_fuentes, '
    'p_camino). NULL = en cualquier ámbito. Una preferencia con ámbito gana a una sin él.';

-- ── 2. Los niveles M49 ─────────────────────────────────────────────────────────────
INSERT INTO indicadores.nivel_esquema (nivel, esquema, prioridad, nota) VALUES
    ('region', 'un_m49', 85,
     'region M49 (UN M49 por encima de las subregiones: 002 Africa, 150 Europa...; '
     'profundidad -2 de la cartografia un_m49). Codigo M49 de tres cifras'),
    ('subregion', 'un_m49', 86,
     'subregion M49 (039 Europa Meridional, 021 America del Norte...; profundidad -1 de la '
     'cartografia un_m49). Codigo M49 de tres cifras')
ON CONFLICT (nivel) DO NOTHING;

-- ── 3. El orden ────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION indicadores.orden_fuentes(
    p_indicador   text,
    p_nivel       text,
    p_dimensiones jsonb DEFAULT '{}'::jsonb,
    p_camino      bigint[] DEFAULT '{}'::bigint[])
RETURNS TABLE (source_id text, dataset text, orden integer)
LANGUAGE sql STABLE
AS $$
    WITH pedido AS (
        SELECT coalesce(p_dimensiones, '{}'::jsonb) AS dims
    ), niveles AS (
        -- El nivel pedido y los que son otro nombre de él (172: nacional -> pais).
        SELECT p_nivel AS nivel, true AS propio
        UNION ALL
        SELECT ne.nivel, false
          FROM indicadores.nivel_esquema ne
         WHERE ne.alias_de = p_nivel
    ), camino AS (
        -- El camino del ámbito por su canónica (171); su posición, para el más hondo.
        SELECT coalesce(e.canonica_id, e.id) AS id, max(k.n) AS hondura
          FROM unnest(coalesce(p_camino, '{}'::bigint[])) WITH ORDINALITY AS k(id, n)
          JOIN geo.entidad e ON e.id = k.id
         GROUP BY 1
    ), pref AS (
        -- La preferencia ganadora (una fila o ninguna). La leen las candidatas y el orden.
        SELECT p.dataset, p.fijar_version, (p.ambito_entidad_id IS NOT NULL) AS con_ambito
          FROM indicadores.preferencia_dato p
          CROSS JOIN pedido q
          LEFT JOIN geo.entidad pa ON pa.id = p.ambito_entidad_id
          LEFT JOIN camino c ON c.id = coalesce(pa.canonica_id, pa.id)
         WHERE p.indicador = p_indicador
           AND (p.nivel = p_nivel OR p.nivel = '*')
           AND (p.ambito_entidad_id IS NULL OR c.id IS NOT NULL)
           -- COMPATIBLE: en los ejes que nombran las dos, coinciden.
           AND NOT EXISTS (SELECT 1 FROM jsonb_each_text(p.dimensiones) pd
                            WHERE (q.dims ->> pd.key) IS NOT NULL
                              AND (q.dims ->> pd.key) <> pd.value)
         ORDER BY (p.ambito_entidad_id IS NOT NULL) DESC,
                  c.hondura DESC NULLS LAST,
                  (p.nivel <> '*') DESC,
                  (SELECT count(*) FROM jsonb_each_text(p.dimensiones) pd
                    WHERE (q.dims ->> pd.key) = pd.value) DESC,
                  p.prioridad ASC,
                  (SELECT count(*) FROM jsonb_object_keys(p.dimensiones)) ASC,
                  p.dataset ASC
         LIMIT 1
    ), fuente AS (
        -- Una fila por edición no retirada con dato en la celda: si publica a la vez en el
        -- nivel y en un alias, cuenta como del nivel (propia). Una propia retirada no cuenta.
        SELECT c.source_id, v.dataset, bool_or(n.propio) AS propio
          FROM indicadores.catalogo_cobertura c
          JOIN niveles n ON n.nivel = c.nivel
          JOIN indicadores.dataset_version v ON v.source_id = c.source_id
          CROSS JOIN pedido q
         WHERE c.indicador = p_indicador
           AND c.dimensiones = q.dims
           AND v.estado <> 'retirado'
         GROUP BY c.source_id, v.dataset
    ), candidata AS (
        -- Regla 1: las de un alias entran solo si el nivel tiene alguna propia en la celda, o
        -- si la preferencia ganadora tiene ámbito (en p_camino) y nombra su dataset.
        -- Regla 2, `sube`: el titular y la edición fijada solo suben una propia, o una de un
        -- alias si la preferencia ganadora tiene ámbito (nunca por una sin ámbito, ni '*').
        SELECT f.source_id, f.propio,
               (f.propio OR coalesce(pref.con_ambito, false)) AS sube
          FROM fuente f
          LEFT JOIN pref ON true
         WHERE f.propio
            OR EXISTS (SELECT 1 FROM fuente g WHERE g.propio)
            OR (coalesce(pref.con_ambito, false) AND f.dataset = pref.dataset)
    )
    SELECT dv.source_id, dv.dataset,
           (row_number() OVER (
                ORDER BY (pref.dataset IS NOT NULL AND dv.dataset = pref.dataset AND f.sube) DESC,
                         (pref.fijar_version IS NOT NULL AND dv.id = pref.fijar_version
                          AND f.sube) DESC,
                         f.propio DESC,
                         d.prioridad ASC,
                         (dv.estado = 'vigente') DESC,
                         dv.vigente_desde DESC NULLS LAST,
                         dv.source_id ASC) - 1)::integer AS orden
      FROM candidata f
      JOIN indicadores.dataset_version dv ON dv.source_id = f.source_id
      JOIN indicadores.dataset d ON d.codigo = dv.dataset
      LEFT JOIN pref ON true
     ORDER BY orden
$$;

COMMENT ON FUNCTION indicadores.orden_fuentes(text, text, jsonb, bigint[]) IS
    'Orden de servicio de las ediciones con dato de un indicador (175, API-87/ING-18): las de '
    'indicadores.catalogo_cobertura al nivel p_nivel con la expresión exacta p_dimensiones, no '
    'retiradas, y detrás las de un alias suyo (nivel_esquema.alias_de) SOLO si el nivel tiene '
    'ediciones propias en esa celda o si la preferencia ganadora tiene ámbito y nombra su '
    'dataset. Orden: la preferencia más específica (ámbito en p_camino y el más hondo, nivel, '
    'ejes coincidentes, prioridad, menos ejes, dataset; a una edición de un alias solo la sube '
    'una preferencia con ámbito), la edición fijada, el nivel antes que sus alias, la prioridad '
    'del dataset, la vigente, la más reciente y el source_id. orden 0 = la titular. '
    'p_camino: ids de geo.entidad DE LA RAÍZ AL ÁMBITO, CON EL PROPIO ÁMBITO DENTRO (el Mundo '
    'primero si cuenta; geo.ubicacion_nivel.camino no trae ni el ámbito ni el Mundo: '
    'ARRAY[mundo] || camino || ámbito); se comparan por su canónica y gana el ámbito más '
    'hondo (el último), así que al revés gana el equivocado. Vacío = sin preferencias por '
    'ámbito, el orden de antes de la 175. Sin ediciones propias a ese nivel (ni preferencia con '
    'ámbito que nombre una del alias), ninguna fila.';

-- ── 4. Permisos de la web (148) ────────────────────────────────────────────────────
-- Explícito, como la 169 y la 171 (las DEFAULT PRIVILEGES valen solo si migra el mismo rol).
-- SECURITY INVOKER: app_web ya lee las tablas y la vista que nombra.
GRANT EXECUTE ON FUNCTION indicadores.orden_fuentes(text, text, jsonb, bigint[]) TO app_web;
