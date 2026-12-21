-- Reparto por proxy (149): fase 2 de la referencia territorial (143).
--
-- EL PROBLEMA. La 143 reparte el dato de un pais actual a las polities de cada año
-- solo por AREA: Castilla, Aragon y Navarra reciben la poblacion de ESP en 1500 en
-- proporcion a sus km2, como si la gente se repartiera por igual por la meseta y por
-- el valle del Ebro. La 143 ya dejo sitio para `metodo = 'proxy'` (prorratear en
-- proporcion a OTRA serie que si tiene dato por destino), pero tal como esta no cabe:
--   · la vista `hist.v_reparto_peso` aplica manual > proxy > area a TODAS las series
--     del catalogo: un peso proxy escrito con la poblacion se aplicaria tambien al PIB
--     o a cualquier otra serie repartida que no lo haya pedido;
--   · la clave primaria (anio, origen, destino, metodo) no admite dos proxies.
--
-- QUE TRAE.
--   1. `hist.reparto_peso.proxy`: la clave del proxy (catalogs/hist_reparto_proxies.csv)
--      que produjo la fila; '' en las de area y manual. Entra en la clave primaria.
--   2. `hist.reparto_peso_de(p_proxy)`: los pesos EFECTIVOS para una serie que declara
--      ese proxy. Por (año, origen): manual si hay; si no, las filas de ESE proxy MAS
--      las de area de los destinos que el proxy no cubre (el relleno: un destino sin
--      dato de proxy conserva su peso de area); si no, area. `hist.v_reparto_peso`
--      pasa a ser `reparto_peso_de('')`: las mismas columnas y la semantica de siempre
--      para quien no declara proxy.
--   3. `hist.reparto_pieza` y `hist.reparto_area_pieza`: el proxy puede venir de PIEZAS
--      subnacionales con geometria (la poblacion de Eurostat por provincia) en vez de
--      una serie por polity, que no existe. Area de cada pieza y area de cada linde
--      historica dentro de cada pieza: cache POR LINDE como `hist.reparto_area`, que
--      `hist-ohm-sync` invalida en cascada. Una fila de 0 km2 marca «linde medida, sin
--      interseccion con ninguna pieza de ese nivel».
--   4. `indicadores.observacion_reparto.proxy`: que proxy intervino en el valor
--      ({clave, rotulo, periodo, source_id}); NULL si ninguno. La ficha lo enseña
--      («≈ repartido por poblacion de 2014 (Eurostat)»).
--   5. `--metodo` en la semilla de `hist-reparto` (`ops.comando`; su par es
--      worker.COMANDOS).
--
-- QUE NO HACE. No carga datos: las piezas, sus areas, los pesos proxy y las series los
-- escribe `datamaps-ingest hist-reparto`. Ningun aserto sobre datos ingeridos: sobre una
-- BD vacia solo crea columnas, tablas y una funcion.
--
-- Numeracion: la 148 es de la tarea 18 (rol app_web) y la 150 queda LIBRE.

-- ── 1. La clave del proxy en los pesos ───────────────────────────────────────

ALTER TABLE hist.reparto_peso ADD COLUMN IF NOT EXISTS proxy text NOT NULL DEFAULT '';
ALTER TABLE hist.reparto_peso
    ADD CONSTRAINT reparto_peso_proxy_check CHECK ((metodo = 'proxy') = (proxy <> ''));
ALTER TABLE hist.reparto_peso DROP CONSTRAINT reparto_peso_pkey;
ALTER TABLE hist.reparto_peso
    ADD CONSTRAINT reparto_peso_pkey
        PRIMARY KEY (anio, origen_entidad_id, destino_entidad_id, metodo, proxy);

COMMENT ON COLUMN hist.reparto_peso.proxy IS
'Clave del proxy (catalogs/hist_reparto_proxies.csv) que produjo la fila cuando metodo = proxy; vacio en area y manual. Una serie solo multiplica por los pesos del proxy que declara (hist.reparto_peso_de). 149.';

-- ── 2. Los pesos efectivos de una serie ──────────────────────────────────────

CREATE OR REPLACE FUNCTION hist.reparto_peso_de(p_proxy text DEFAULT '')
RETURNS TABLE (
    anio               integer,
    origen_entidad_id  bigint,
    destino_entidad_id bigint,
    metodo             text,
    area_km2           double precision,
    peso_origen        numeric,
    peso_destino       numeric,
    assertion_id       uuid,
    detalles           jsonb
)
LANGUAGE sql STABLE AS $$
    WITH base AS (
        SELECT p.anio, p.origen_entidad_id, p.destino_entidad_id, p.metodo, p.area_km2,
               p.peso_origen, p.peso_destino, p.assertion_id, p.detalles
          FROM hist.reparto_peso p
         WHERE p.proxy IN ('', COALESCE(p_proxy, ''))
    ), rango AS (
        SELECT b.anio, b.origen_entidad_id,
               min(CASE b.metodo WHEN 'manual' THEN 1 WHEN 'proxy' THEN 2 ELSE 3 END) AS r
          FROM base b
         GROUP BY b.anio, b.origen_entidad_id
    )
    SELECT b.anio, b.origen_entidad_id, b.destino_entidad_id, b.metodo, b.area_km2,
           b.peso_origen, b.peso_destino, b.assertion_id, b.detalles
      FROM base b
      JOIN rango r ON r.anio = b.anio AND r.origen_entidad_id = b.origen_entidad_id
     WHERE (r.r = 1 AND b.metodo = 'manual')
        OR (r.r = 3 AND b.metodo = 'area')
        OR (r.r = 2 AND b.metodo = 'proxy')
        -- El relleno: con proxy, los destinos que el proxy no cubre siguen por area.
        OR (r.r = 2 AND b.metodo = 'area'
            AND NOT EXISTS (SELECT 1 FROM base x
                             WHERE x.anio = b.anio
                               AND x.origen_entidad_id = b.origen_entidad_id
                               AND x.destino_entidad_id = b.destino_entidad_id
                               AND x.metodo = 'proxy'))
$$;

COMMENT ON FUNCTION hist.reparto_peso_de(text) IS
'Pesos EFECTIVOS para una serie repartida que declara el proxy p_proxy ('''' = ninguno). Por (año, origen): el conjunto manual si existe; si no, las filas de ese proxy y, para los destinos sin fila proxy, su peso de area (relleno); si no, las de area. Los pesos de otros proxies no se ven. 149.';

-- Mismas columnas y misma semantica que la 143 para las series sin proxy.
CREATE OR REPLACE VIEW hist.v_reparto_peso AS
SELECT * FROM hist.reparto_peso_de('');

COMMENT ON VIEW hist.v_reparto_peso IS
'Los pesos EFECTIVOS de las series sin proxy: por cada (año, origen) solo el metodo de mas precedencia que tenga filas (manual > area). Un conjunto manual sustituye entero al calculado. Desde la 149 es hist.reparto_peso_de(''''); las series con proxy leen hist.reparto_peso_de(<clave>).';

-- ── 3. Piezas subnacionales para los proxies con geometria ───────────────────

CREATE TABLE IF NOT EXISTS hist.reparto_pieza (
    nivel           text   NOT NULL CHECK (nivel <> ''),
    pieza           text   NOT NULL CHECK (pieza <> ''),
    pais_entidad_id bigint NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    area_km2        double precision NOT NULL CHECK (area_km2 > 0),
    actualizado_en  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (nivel, pieza)
);
CREATE INDEX IF NOT EXISTS ix_reparto_pieza_pais ON hist.reparto_pieza (pais_entidad_id);
COMMENT ON TABLE hist.reparto_pieza IS
'Piezas subnacionales con geometria (nivel provincia: geo.provincia, clave codigo_ine) que sirven de proxy al repartir: el dato del proxy se cuelga de la pieza y se lleva a cada polity por el area de la pieza que cae en ella. pais_entidad_id = el pais actual (geo.entidad de world.country) al que pertenece. La llena hist-reparto. 149.';

CREATE TABLE IF NOT EXISTS hist.reparto_area_pieza (
    shape_id uuid NOT NULL REFERENCES hist.territory_shape(id) ON DELETE CASCADE,
    nivel    text NOT NULL,
    pieza    text NOT NULL,
    area_km2 double precision NOT NULL CHECK (area_km2 >= 0),
    PRIMARY KEY (shape_id, nivel, pieza),
    FOREIGN KEY (nivel, pieza) REFERENCES hist.reparto_pieza(nivel, pieza) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_reparto_area_pieza_pieza ON hist.reparto_area_pieza (nivel, pieza);
COMMENT ON TABLE hist.reparto_area_pieza IS
'km2 de cada linde historica (hist.shape_tierra) dentro de cada pieza de un nivel. Cache POR LINDE, como hist.reparto_area: la invalida en cascada hist-ohm-sync. Una linde medida que no toca ninguna pieza del nivel deja UNA fila de 0 km2 (en la pieza de codigo menor) para no volver a medirse. 149.';

-- ── 4. Que proxy intervino en cada valor repartido ───────────────────────────

ALTER TABLE indicadores.observacion_reparto
    ADD COLUMN IF NOT EXISTS proxy jsonb
        CONSTRAINT observacion_reparto_proxy_check
        CHECK (proxy IS NULL OR jsonb_typeof(proxy) = 'object');

COMMENT ON COLUMN indicadores.observacion_reparto.proxy IS
'El proxy que intervino en el valor: {clave, rotulo, periodo, source_id} (rotulo es lo que ensena la ficha: «≈ repartido por <rotulo>»). NULL si todos los origenes se repartieron por area o manual. 149.';

-- ── 5. `--metodo` en el comando de la cola ───────────────────────────────────
-- Sin punto y coma dentro de las cadenas: tests/test_worker.py corta la semilla por el
-- primero.

UPDATE ops.comando
   SET descripcion =
       'Mide cada linde historica dentro de los paises actuales (cache por linde), calcula '
       'los pesos por año (por area y, para las series que declaran un proxy, por proxy) y '
       'escribe las series repartidas (referencia = epoca, calculo = repartido) de un '
       'dataset, con el per capita como cociente de las repartidas. Lanzar despues de '
       'hist-ohm-sync. Con --dry-run hace todo y deshace. Con --sin-areas no vuelve a medir '
       'lindes. Con --rehacer-areas las mide todas de nuevo. Con --metodo proxy solo '
       'recalcula los pesos proxy y las series que los usan.',
       params =
       '[{"nombre":"dataset","flag":"--dataset","tipo":"str","requerido":false,"ayuda":"Dataset de origen (por defecto ggdc_mpd)"},'
        '{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false},'
        '{"nombre":"sin_areas","flag":"--sin-areas","tipo":"bool","requerido":false},'
        '{"nombre":"rehacer_areas","flag":"--rehacer-areas","tipo":"bool","requerido":false},'
        '{"nombre":"metodo","flag":"--metodo","tipo":"str","requerido":false,"ayuda":"todos (por defecto), area o proxy"}]'
 WHERE clave = 'hist-reparto';
