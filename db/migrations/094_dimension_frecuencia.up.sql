-- Dimension `frecuencia` (094) y la tanda trimestral/semestral de Eurostat.
--
-- POR QUE. La deuda o el PIB trimestrales son el MISMO concepto que los anuales
-- con otra cadencia. Como codigos propios (el camino de `tasa_paro_mensual`)
-- partirian otra vez conceptos en codigos; dentro del mismo codigo SIN marcar,
-- el eje de tiempo de la app -- la union de los periodos de todas las series --
-- intercalaria '2024' con '2024-T1'. Decision del usuario (2026-10-02): la
-- frecuencia es una DIMENSION, como `sexo` (093).
--
-- LA AUSENCIA ES "LA FRECUENCIA PRINCIPAL DEL INDICADOR". Las series que ya
-- existen no se tocan: la deuda del FMI es anual, el IPC del INE es mensual, y
-- ninguna lleva la clave. Solo la llevan las expresiones SECUNDARIAS de un
-- indicador (la deuda trimestral de Eurostat junto a la anual). La app trata la
-- ausencia en la peticion como "solo series sin la clave" (`AUSENCIA_DIMENSION`
-- en web/lib/core/claveIndicador.ts), asi que el dato por defecto no cambia y
-- cada expresion tiene su propio eje de tiempo en `catalogo_variante`.
--
-- Un indicador NUEVO cuya unica frecuencia es semestral (salario minimo, precio
-- de la electricidad) va sin la clave: esa es su frecuencia principal.

INSERT INTO indicadores.dimension (clave, nombre, descripcion, ausencia, orden) VALUES
 ('frecuencia', 'Frecuencia',
  'Cadencia de la serie. Solo la llevan las expresiones secundarias de un '
  'indicador; cada expresion tiene su propio eje de tiempo.',
  'la frecuencia principal del indicador', 7)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('frecuencia', 'mensual',    'Mensual',    'mensual',    'Periodos AAAA-Mmm.', 1),
 ('frecuencia', 'trimestral', 'Trimestral', 'trimestral', 'Periodos AAAA-Tn, fechados el primer dia del trimestre.', 2),
 ('frecuencia', 'semestral',  'Semestral',  'semestral',  'Periodos AAAA-Sn, fechados el primer dia del semestre.', 3),
 ('frecuencia', 'anual',      'Anual',      'anual',      'Periodos AAAA.', 4)
ON CONFLICT (dimension, valor) DO NOTHING;

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('salario_minimo', 'Salario mínimo', '€ al mes',
     'Salario minimo legal mensual en euros, calculado sobre 12 pagas (Eurostat `earn_mw_cur`), semestral. Solo paises con salario minimo legal. INTENSIVA: se pondera por poblacion al agregar.'),
    ('precio_electricidad_hogares', 'Precio de la electricidad para hogares', '€/kWh',
     'Precio medio de la electricidad para consumidores domesticos de 2.500 a 4.999 kWh/año (banda DC), con todos los impuestos y gravamenes (Eurostat `nrg_pc_204`), semestral. INTENSIVA.'),
    ('precio_electricidad_hogares_sin_impuestos', 'Precio de la electricidad para hogares sin impuestos', '€/kWh',
     'Mismo precio que `precio_electricidad_hogares` sin impuestos ni gravamenes (Eurostat `nrg_pc_204`, `tax=X_TAX`). La diferencia con aquel es la carga fiscal. INTENSIVA.')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, 'pais', 1::smallint, 'eurostat_dissemination', 'Unico proveedor a nivel pais.'
  FROM (VALUES ('salario_minimo'), ('precio_electricidad_hogares'),
               ('precio_electricidad_hogares_sin_impuestos')) AS v(indicador)
ON CONFLICT DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.dimension_valor WHERE dimension = 'frecuencia';
    ASSERT n = 4, 'frecuencia debe tener 4 valores, tiene ' || n;
    SELECT count(*) INTO n FROM indicadores.fuente_serie WHERE dimensiones ? 'frecuencia';
    ASSERT n = 0, 'ninguna serie debe llevar frecuencia antes de esta migracion, hay ' || n;
    SELECT count(*) INTO n FROM indicadores.indicador
     WHERE codigo IN ('salario_minimo', 'precio_electricidad_hogares',
                      'precio_electricidad_hogares_sin_impuestos');
    ASSERT n = 3, 'faltan codigos nuevos de la 094: ' || n;
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador IN ('salario_minimo', 'precio_electricidad_hogares',
                         'precio_electricidad_hogares_sin_impuestos')
       AND nivel = 'pais' AND dataset = 'eurostat_dissemination' AND prioridad = 1;
    ASSERT n = 3, 'faltan preferencias de la 094: ' || n;
END $$;
