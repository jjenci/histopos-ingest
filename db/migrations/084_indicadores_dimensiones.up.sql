-- PIB unificado · fase 1 · el vocabulario de dimensiones de un indicador (084).
--
-- POR QUE. El PIB vive hoy en nueve codigos planos (`pib`, `pib_ppp`,
-- `pib_per_capita`, `pib_ppp_per_capita`, `pib_real_2011`, `pib_per_capita_ppa_2011`,
-- `pib_eur`, `pib_per_capita_eur`, `pib_indice`). La diferencia entre ocho de ellos
-- NO es el concepto medido -- todos son el producto interior bruto a precios de
-- mercado -- sino COMO SE EXPRESA el mismo numero: en que moneda, a precios de que
-- ano, convertido por tipo de cambio o por paridad de poder adquisitivo, y dividido
-- o no por la poblacion. Meter esa diferencia en el NOMBRE del codigo tiene tres
-- costes que ya se pagan: no se pueden combinar ejes (no existe "PIB per capita en
-- euros constantes" porque nadie ha acunado el codigo), la unidad que rotula la app
-- es una por codigo y por eso `pib.unidad_defecto` dice hoy 'M€' sobre el PIB en
-- dolares del FMI, y los pesos de agregacion (`PESO_PIB`/`PESO_PIB_EUR`) tienen que
-- elegir a mano su denominador segun el nivel.
--
-- El propio Banco Mundial ya modela esto bien: NY.GDP.{MKTP|PCAP}[.PP].{CD|KD|CN|KN}
-- son doce codigos que son UN concepto por TRES dimensiones.
--
-- QUE ANADE. Solo el vocabulario y donde colgarlo. Ninguna serie cambia aqui.
--   1. `indicadores.dimension`       -- los ejes (normalizacion, conversion, ...).
--   2. `indicadores.dimension_valor` -- los valores admitidos de cada eje.
--   3. `indicadores.dimension_compat`-- que pares (conversion x moneda) tienen sentido.
--   4. `fuente_serie.dimensiones`    -- la expresion CONTROLADA de la serie, + GIN.
--   5. Un trigger que valida las tres reglas.
--
-- POR QUE UNA COLUMNA NUEVA Y NO `fuente_serie.metadata`. En la capa web, "metadata
-- no vacio" es literalmente lo que define una VARIANTE, y ya costo un bug: el FMI
-- escribia {weo_subject, iso3} y cada pais salia como variante distinta. La regla
-- vigente es "metadata vacio salvo que de verdad haya variantes". Asi que `metadata`
-- se queda como procedencia CRUDA de la fuente (los 'Precios_SEC', 'Tipo de dato'
-- del INE) y `dimensiones` es vocabulario CONTROLADO que escribe el catalogo.
-- La regla, para que quede legible: metadata la escribe la FUENTE, dimensiones las
-- escribe el CATALOGO, y no se cruzan nunca.
--
-- POR QUE UN TRIGGER Y NO UN CHECK. Un CHECK no puede consultar `dimension_valor`
-- (no es inmutable), y cablear el vocabulario dentro del CHECK obliga a una
-- migracion por cada valor nuevo. Con tabla + trigger, anadir una moneda es una
-- fila. Validar solo en Python no basta: adminer y el constructor de SQL de la app
-- tambien escriben en `fuente_serie`.

CREATE TABLE indicadores.dimension (
    clave       text PRIMARY KEY CHECK (clave ~ '^[a-z][a-z0-9_]*$'),
    nombre      text NOT NULL CHECK (btrim(nombre) <> ''),
    descripcion text NOT NULL DEFAULT '',
    -- Que significa que la clave NO este en `fuente_serie.dimensiones`.
    ausencia    text NOT NULL DEFAULT 'no aplica',
    orden       smallint NOT NULL DEFAULT 100
);

CREATE TABLE indicadores.dimension_valor (
    dimension   text NOT NULL REFERENCES indicadores.dimension(clave) ON UPDATE CASCADE ON DELETE CASCADE,
    valor       text NOT NULL CHECK (btrim(valor) <> ''),
    nombre      text NOT NULL CHECK (btrim(nombre) <> ''),
    abrev       text NOT NULL DEFAULT '',
    descripcion text NOT NULL DEFAULT '',
    orden       smallint NOT NULL DEFAULT 100,
    PRIMARY KEY (dimension, valor)
);

-- Pares que SI tienen sentido juntos. Hoy solo acopla conversion x moneda: los
-- dolares internacionales solo existen por PPA, la moneda local no se convierte, y
-- el dolar puede venir por tipo de cambio de mercado o por el metodo Atlas.
CREATE TABLE indicadores.dimension_compat (
    dim_a text NOT NULL,
    val_a text NOT NULL,
    dim_b text NOT NULL,
    val_b text NOT NULL,
    PRIMARY KEY (dim_a, val_a, dim_b, val_b),
    FOREIGN KEY (dim_a, val_a) REFERENCES indicadores.dimension_valor(dimension, valor) ON DELETE CASCADE,
    FOREIGN KEY (dim_b, val_b) REFERENCES indicadores.dimension_valor(dimension, valor) ON DELETE CASCADE
);

ALTER TABLE indicadores.fuente_serie
    ADD COLUMN dimensiones jsonb NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON COLUMN indicadores.fuente_serie.dimensiones IS
    'Expresion CONTROLADA de la serie (normalizacion, conversion, precios, anyo_base, '
    'moneda). La escribe el catalogo, no la fuente. No confundir con `metadata`, que '
    'son las etiquetas crudas del proveedor y define la VARIANTE en la capa web.';

CREATE INDEX ix_fuente_serie_dimensiones
    ON indicadores.fuente_serie USING gin (dimensiones jsonb_path_ops);

-- ── El vocabulario ───────────────────────────────────────────────────────────

INSERT INTO indicadores.dimension (clave, nombre, descripcion, ausencia, orden) VALUES
 ('normalizacion', 'Normalizacion',
  'Por que se divide la magnitud. Eje de PLATAFORMA, no del PIB: la densidad es '
  'poblacion por km2 y un "% del PIB" es una magnitud normalizada por el PIB.',
  'se asume total', 1),
 ('conversion', 'Conversion',
  'Como se pasa de moneda local a algo comparable entre territorios.',
  'no aplica (magnitud no monetaria)', 2),
 ('precios', 'Precios',
  'A que precios se valoran las cantidades. Separa crecimiento real de inflacion.',
  'no aplica (magnitud no monetaria)', 3),
 ('anyo_base', 'Ano base',
  'Ano cuyos precios se han congelado. Solo con precios constantes o encadenados. '
  'Dos series reales con bases distintas NO son comparables.',
  'precios corrientes (no hay base)', 4),
 ('moneda', 'Moneda',
  'Unidad monetaria en la que queda expresado el dato.',
  'no aplica (magnitud no monetaria)', 5);

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('normalizacion', 'total',        'Total',              '',          'La magnitud agregada del territorio.', 1),
 ('normalizacion', 'per_capita',   'Per capita',         'per cap.',  'Dividido por la poblacion.', 2),
 ('normalizacion', 'por_km2',      'Por km2',            '/km2',      'Dividido por la superficie.', 3),
 ('normalizacion', 'pct_del_pib',  'Porcentaje del PIB', '% PIB',     'Dividido por el PIB del territorio.', 4),

 ('conversion', 'mercado', 'Tipo de cambio de mercado', 'mercado',
  'Se divide por el tipo de cambio. Mide lo que vale la economia en los mercados '
  'internacionales; es volatil e infravalora a los paises pobres.', 1),
 ('conversion', 'ppa', 'Paridad de poder adquisitivo', 'PPA',
  'Se divide por un factor que iguala el coste de la misma cesta de bienes en todas '
  'partes. Mide poder de compra real. Se estima en rondas del ICP (2011, 2017, 2021).', 2),
 ('conversion', 'atlas', 'Metodo Atlas', 'Atlas',
  'Tipo de cambio suavizado a tres anos del Banco Mundial.', 3),
 ('conversion', 'ninguna', 'Sin conversion', 'sin conv.',
  'El dato se queda en la moneda del territorio.', 4),

 ('precios', 'corrientes', 'Precios corrientes', 'corr.',
  'Cada ano valorado a los precios de ese mismo ano. Mezcla crecimiento real e inflacion.', 1),
 ('precios', 'constantes', 'Precios constantes', 'const.',
  'Cantidades valoradas a los precios de un ano base fijo. Quita la inflacion.', 2),
 ('precios', 'encadenados', 'Precios encadenados', 'encad.',
  'Cada ano a precios del anterior, encadenado (SEC 2010 / SNA 2008). Mejor medida de '
  'volumen, pero NO es aditiva: la suma de las partes no da el total.', 3),

 ('anyo_base', '2011',     'Ano base 2011', '2011', 'Ronda ICP 2011 (Maddison).', 1),
 ('anyo_base', '2015',     'Ano base 2015', '2015', 'Dolares constantes del Banco Mundial.', 2),
 ('anyo_base', '2017',     'Ano base 2017', '2017', 'Ronda ICP 2017.', 3),
 ('anyo_base', '2021',     'Ano base 2021', '2021', 'Dolares internacionales constantes del Banco Mundial.', 4),
 ('anyo_base', 'por_pais', 'Ano base segun el pais', 'segun pais',
  'La base la elige cada oficina estadistica nacional, asi que no hay un ano que sea '
  'cierto para toda la serie (NY.GDP.MKTP.KN). Se declara el desconocido en vez de '
  'inventarse uno: estas series no son comparables entre paises.', 5),

 ('moneda', 'USD',  'Dolar estadounidense',  'US$',   '', 1),
 ('moneda', 'EUR',  'Euro',                  'EUR',   '', 2),
 ('moneda', 'int$', 'Dolar internacional',   'int$',
  'Unidad de la PPA: por construccion equivale al dolar en Estados Unidos.', 3),
 ('moneda', 'LCU',  'Moneda local',          'LCU',
  'Cada territorio en la suya. NO se pueden sumar entre territorios.', 4);

INSERT INTO indicadores.dimension_compat (dim_a, val_a, dim_b, val_b) VALUES
 ('conversion', 'mercado', 'moneda', 'USD'),
 ('conversion', 'atlas',   'moneda', 'USD'),
 ('conversion', 'ppa',     'moneda', 'int$'),
 ('conversion', 'ninguna', 'moneda', 'EUR'),
 ('conversion', 'ninguna', 'moneda', 'LCU');

-- ── El validador ─────────────────────────────────────────────────────────────

CREATE FUNCTION indicadores.validar_dimensiones() RETURNS trigger
LANGUAGE plpgsql AS $fn$
DECLARE k text; v text; n int;
BEGIN
    IF NEW.dimensiones IS NULL OR NEW.dimensiones = '{}'::jsonb THEN
        RETURN NEW;
    END IF;
    IF jsonb_typeof(NEW.dimensiones) <> 'object' THEN
        RAISE EXCEPTION 'fuente_serie.dimensiones debe ser un objeto jsonb, es %',
              jsonb_typeof(NEW.dimensiones);
    END IF;

    -- 1. Vocabulario controlado: cada par (clave, valor) tiene que existir.
    FOR k, v IN SELECT * FROM jsonb_each_text(NEW.dimensiones) LOOP
        PERFORM 1 FROM indicadores.dimension_valor dv
          WHERE dv.dimension = k AND dv.valor = v;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'dimension desconocida %=% en la serie %/%',
                  k, v, NEW.source_id, NEW.serie_externa;
        END IF;
    END LOOP;

    -- 2. Pares acoplados: si estan las dos claves, el par tiene que estar admitido.
    --    Solo se exige cuando ambas estan presentes; una serie sin moneda (un
    --    indice) no entra aqui.
    IF NEW.dimensiones ? 'conversion' AND NEW.dimensiones ? 'moneda' THEN
        SELECT count(*) INTO n FROM indicadores.dimension_compat c
         WHERE c.dim_a = 'conversion' AND c.dim_b = 'moneda'
           AND c.val_a = NEW.dimensiones ->> 'conversion'
           AND c.val_b = NEW.dimensiones ->> 'moneda';
        IF n = 0 THEN
            RAISE EXCEPTION 'conversion=% incompatible con moneda=% en la serie %/%',
                  NEW.dimensiones ->> 'conversion', NEW.dimensiones ->> 'moneda',
                  NEW.source_id, NEW.serie_externa;
        END IF;
    END IF;

    -- 3. Precios y ano base van juntos o no van.
    IF NEW.dimensiones ->> 'precios' = 'corrientes' AND NEW.dimensiones ? 'anyo_base' THEN
        RAISE EXCEPTION 'precios=corrientes no admite anyo_base (serie %/%)',
              NEW.source_id, NEW.serie_externa;
    END IF;
    IF NEW.dimensiones ->> 'precios' = 'constantes' AND NOT NEW.dimensiones ? 'anyo_base' THEN
        RAISE EXCEPTION 'precios=constantes exige anyo_base (usa por_pais si varia por pais; serie %/%)',
              NEW.source_id, NEW.serie_externa;
    END IF;

    RETURN NEW;
END $fn$;

CREATE TRIGGER trg_fuente_serie_dimensiones
    BEFORE INSERT OR UPDATE OF dimensiones ON indicadores.fuente_serie
    FOR EACH ROW EXECUTE FUNCTION indicadores.validar_dimensiones();

-- ── Autocomprobacion ─────────────────────────────────────────────────────────
DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.dimension;
    ASSERT n = 5, 'se esperaban 5 dimensiones, hay ' || n;
    SELECT count(*) INTO n FROM indicadores.dimension_valor;
    ASSERT n = 20, 'se esperaban 20 valores, hay ' || n;
    SELECT count(*) INTO n FROM indicadores.dimension_compat;
    ASSERT n = 5, 'se esperaban 5 pares compatibles, hay ' || n;
    SELECT count(*) INTO n FROM indicadores.fuente_serie WHERE dimensiones <> '{}'::jsonb;
    ASSERT n = 0, 'la 084 no debe etiquetar ninguna serie, hay ' || n;
END $$;
