-- Expresion por defecto de cada indicador + vocabulario para normalizar el WDI (097).
--
-- POR QUE (1): EXPRESION POR DEFECTO. Desde la 088 un indicador puede tener varias
-- expresiones (`pib` tiene 16), y una peticion que no nombra dimensiones casa con
-- todas: `{} @> {}` es cierto para cualquier serie y `getObservaciones` hace
-- `DISTINCT ON (codigo_ine) ... ORDER BY fs.id`, asi que dentro de la fuente
-- elegida gana, pais a pais, la serie MAS ANTIGUA. Hoy eso ya pasa con `pib` a
-- secas (el WEO tiene cuatro expresiones), y en cuanto la densidad y las cuotas
-- por edad sean expresiones de `poblacion` (098) una peticion "poblacion" mezclaria
-- personas con hab./km2. La AUSENCIA_DIMENSION de la app solo aparta los ejes de
-- desglose (`sexo`, ...); `normalizacion` no puede ir ahi porque las series de
-- total ya llevan la clave escrita.
--
-- La regla queda declarada en el dato: `indicador.expresion_defecto` dice que
-- valor toma cada eje que la peticion NO nombra, y un `null` dice que el eje tiene
-- que estar AUSENTE de la serie (`poblacion` a secas no es la de 0-14 anos). La app lo aplica en un solo
-- sitio (`condDimensiones`, web/lib/queries.ts), asi que lo heredan la eleccion de
-- fuente, los periodos, la procedencia, la licencia y el rollup. `{}` = sin
-- defecto (el comportamiento de siempre para los indicadores de una expresion).
--
-- POR QUE (2): VOCABULARIO. El WDI publica como codigos sueltos lo que son
-- expresiones de un mismo concepto (`SP.POP.0014.TO.ZS` = cuota de poblacion de
-- 0 a 14 anos; `SI.POV.DDAY/LMIC/UMIC` = pobreza a tres umbrales; `NV.*.ZS` =
-- valor anadido por sector). La 098 los colapsa y la 100 trae la tanda A; aqui
-- solo se declara el vocabulario que necesitan. Decision del usuario 2026-10-02.
--
--   grupo_edad      ausencia = todas las edades. No va a la AUSENCIA_DIMENSION de
--                   la app como `sexo`: la alfabetizacion no tiene "todas las
--                   edades" (su titular es 15+, y lo nombra). Cada indicador dice
--                   en su `expresion_defecto` que tramo sirve a secas.
--   zona            ausencia = toda la poblacion (urbana + rural).
--   umbral_pobreza  sin ausencia: cada serie de pobreza nombra su umbral, y el
--                   indicador declara el de 3,00 $ como defecto.
--   sector          sin ausencia: cada serie de valor anadido nombra su sector.
--   normalizacion   + `pct_de_poblacion` (cuota sobre la poblacion de referencia).
--
-- NO CAMBIA NINGUN DATO SERVIDO salvo `pib` sin expresion, que deja de depender del
-- orden de insercion y pasa a ser siempre el preset "PIB" de la app.

-- ── 1. Expresion por defecto ────────────────────────────────────────────────
ALTER TABLE indicadores.indicador
    ADD COLUMN IF NOT EXISTS expresion_defecto jsonb NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON COLUMN indicadores.indicador.expresion_defecto IS
    'Valor que toma cada dimension que una peticion NO nombra (097). {} = sin defecto. '
    'La app lo aplica en condDimensiones; vocabulario validado contra dimension_valor.';

CREATE OR REPLACE FUNCTION indicadores.validar_expresion_defecto() RETURNS trigger
LANGUAGE plpgsql AS $fn$
DECLARE k text; v text;
BEGIN
    IF jsonb_typeof(NEW.expresion_defecto) <> 'object' THEN
        RAISE EXCEPTION 'indicador.expresion_defecto debe ser un objeto jsonb (indicador %)',
              NEW.codigo;
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each_text(NEW.expresion_defecto) LOOP
        -- `null` = el eje debe estar ausente: basta con que la dimension exista.
        IF v IS NULL THEN
            PERFORM 1 FROM indicadores.dimension d WHERE d.clave = k;
        ELSE
            PERFORM 1 FROM indicadores.dimension_valor dv
              WHERE dv.dimension = k AND dv.valor = v;
        END IF;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'dimension desconocida %=% en la expresion por defecto de %',
                  k, v, NEW.codigo;
        END IF;
    END LOOP;
    RETURN NEW;
END $fn$;

DROP TRIGGER IF EXISTS trg_indicador_expresion_defecto ON indicadores.indicador;
CREATE TRIGGER trg_indicador_expresion_defecto
    BEFORE INSERT OR UPDATE OF expresion_defecto ON indicadores.indicador
    FOR EACH ROW EXECUTE FUNCTION indicadores.validar_expresion_defecto();

-- ── 2. Vocabulario ──────────────────────────────────────────────────────────
INSERT INTO indicadores.dimension (clave, nombre, descripcion, ausencia, orden) VALUES
 ('grupo_edad', 'Grupo de edad',
  'Tramo de edad de la poblacion medida. Solo lo llevan las series acotadas a un tramo.',
  'todas las edades', 8),
 ('zona', 'Zona',
  'Poblacion urbana o rural, segun la definicion nacional que recoge el WDI.',
  'toda la poblacion (urbana y rural)', 9),
 ('umbral_pobreza', 'Umbral de pobreza',
  'Linea de pobreza con la que se cuenta a la poblacion pobre. Las internacionales '
  'del Banco Mundial van en dolares diarios de PPA de 2021.',
  'no aplica: cada serie de pobreza nombra su umbral', 10),
 ('sector', 'Sector',
  'Rama de actividad (clasificacion CIIU) cuyo valor anadido se mide. La manufactura '
  'es parte de la industria.',
  'no aplica: cada serie de valor anadido nombra su sector', 11)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('normalizacion', 'pct_de_poblacion', 'Porcentaje de la poblacion', '% pobl.',
  'Cuota sobre la poblacion de referencia del indicador.', 5),
 ('grupo_edad', '0_14',   'De 0 a 14 anos',   '0-14',  '', 1),
 ('grupo_edad', '15_24',  'De 15 a 24 anos',  '15-24', '', 2),
 ('grupo_edad', '15_64',  'De 15 a 64 anos',  '15-64', '', 3),
 ('grupo_edad', '15_mas', '15 anos o mas',    '15+',   '', 4),
 ('grupo_edad', '65_mas', '65 anos o mas',    '65+',   '', 5),
 ('zona', 'urbana', 'Urbana', 'urbana', '', 1),
 ('zona', 'rural',  'Rural',  'rural',  '', 2),
 ('umbral_pobreza', '3_00_ppa2021', '3,00 $ diarios (PPA 2021)', '3,00 $', 'Linea de pobreza extrema internacional.', 1),
 ('umbral_pobreza', '4_20_ppa2021', '4,20 $ diarios (PPA 2021)', '4,20 $', 'Linea de los paises de renta media-baja.', 2),
 ('umbral_pobreza', '8_30_ppa2021', '8,30 $ diarios (PPA 2021)', '8,30 $', 'Linea de los paises de renta media-alta.', 3),
 ('umbral_pobreza', 'nacional',     'Lineas nacionales',          'nacional', 'Linea de pobreza oficial de cada pais: no comparable entre paises.', 4),
 ('sector', 'agricultura', 'Agricultura, silvicultura y pesca', 'agricultura', '', 1),
 ('sector', 'industria',   'Industria (incluida construccion)', 'industria',   '', 2),
 ('sector', 'manufactura', 'Manufactura',                       'manufactura', '', 3),
 ('sector', 'servicios',   'Servicios',                         'servicios',   '', 4)
ON CONFLICT (dimension, valor) DO NOTHING;

-- ── 3. Defectos de los indicadores multi-expresion que ya existen ───────────
-- `pib`: el preset "PIB" de la app (web/lib/core/presetsIndicador.ts).
UPDATE indicadores.indicador
   SET expresion_defecto = '{"normalizacion":"total","conversion":"mercado","precios":"corrientes","moneda":"USD"}'
 WHERE codigo = 'pib';
-- `poblacion`: personas, de todas las edades y de toda zona (las cuotas por edad
-- y la densidad llegan en la 098; el null las aparta ya).
UPDATE indicadores.indicador
   SET expresion_defecto = '{"normalizacion":"total","grupo_edad":null,"zona":null}'
 WHERE codigo = 'poblacion';

-- ── Autocomprobacion ────────────────────────────────────────────────────────
DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.dimension_valor
     WHERE dimension IN ('grupo_edad', 'zona', 'umbral_pobreza', 'sector');
    ASSERT n = 15, 'se esperaban 15 valores nuevos, hay ' || n;
    PERFORM 1 FROM indicadores.dimension_valor WHERE dimension IN ('grupo_edad', 'zona') AND valor = 'total';
    ASSERT NOT FOUND, 'grupo_edad/zona no llevan valor total: el total es la AUSENCIA de la clave';
    SELECT count(*) INTO n FROM indicadores.indicador WHERE expresion_defecto <> '{}'::jsonb;
    ASSERT n = 2, 'solo pib y poblacion deben tener expresion por defecto, hay ' || n;
    -- Cada defecto tiene que poder servirse: alguna serie lo satisface (los
    -- valores y, para los `null`, la ausencia de la clave).
    PERFORM 1 FROM indicadores.indicador i
     WHERE i.expresion_defecto <> '{}'::jsonb
       AND NOT EXISTS (
           SELECT 1 FROM indicadores.fuente_serie fs
            WHERE fs.indicador = i.codigo
              AND fs.dimensiones @> jsonb_strip_nulls(i.expresion_defecto)
              AND NOT EXISTS (SELECT 1 FROM jsonb_each(i.expresion_defecto) d
                               WHERE d.value = 'null'::jsonb AND fs.dimensiones ? d.key));
    ASSERT NOT FOUND, 'hay una expresion por defecto que ninguna serie satisface';
END $$;
