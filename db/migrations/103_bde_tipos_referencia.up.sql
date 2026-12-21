-- Tipos de referencia oficiales y tipos legales del Banco de Espana (103).
--
-- POR QUE. Ampliacion del catalogo de series: los tipos de referencia de hipotecas (IRPH,
-- IRS, MIBOR) salen de la tabla BE 19.1 del Boletin Estadistico (`be1901`), que
-- `bde_estadisticas` no ingeria. La tabla mezcla tres origenes (EMMI, BCE y BdE);
-- el parser (`bde.parse_tipos_referencia`) solo publica las columnas del BdE,
-- elegidas por codigo de serie, y rechaza cualquiera que declare `FUENTE` ajena.
-- El Euribor queda fuera: es de EMMI, cuyos terminos prohiben la redistribucion
-- comercial sin licencia.
--
-- UN CODIGO POR CONCEPTO, Y LO QUE DISTINGUE A LAS HERMANAS VA EN `metadata`
-- (variante): el plazo del IRS, el ambito del IRPH. No se repite el patron de
-- `tipo_interes` (137 series del BdE con metadata vacia bajo un mismo codigo, de
-- las que la app sirve UNA sin poder elegir: deuda anotada aparte).
--
-- Todos son nivel `nacional` (Espana) y no se agregan entre territorios.

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('irph', 'IRPH', '%',
     'Indice de referencia de prestamos hipotecarios: tipo medio de los prestamos para adquisicion de vivienda libre a mas de 3 años, conjunto de entidades de credito de España (BdE, BE 19.1), mensual desde 1990. Variante: conjunto de entidades de la UEM a 1-5 años, desde 2012.'),
    ('irs', 'IRS', '%',
     'Tipo de permuta de intereses (Interest Rate Swap) de referencia oficial (BdE, BE 19.1), mensual. El plazo es la variante, de 1 a 30 años; el de 5 años es el oficial del mercado hipotecario.'),
    ('mibor_1a', 'MIBOR a 1 año', '%',
     'Tipo interbancario a un año del mercado de Madrid (BdE, BE 19.1), mensual desde 1977. Tipo de referencia oficial del mercado hipotecario.'),
    ('rendimiento_deuda_2_6a', 'Rendimiento de la deuda pública de 2 a 6 años', '%',
     'Rendimiento interno en el mercado secundario de la deuda publica de 2 a 6 años (BdE, BE 19.1), mensual desde 1989. Tipo de referencia oficial del mercado hipotecario.'),
    ('interes_legal_dinero', 'Interés legal del dinero', '%',
     'Interes legal del dinero fijado por la Ley de Presupuestos (BdE, BE 19.1), mensual desde 1973.'),
    ('interes_demora_tributario', 'Interés de demora tributario', '%',
     'Interes de demora a efectos tributarios fijado por la Ley de Presupuestos (BdE, BE 19.1), mensual desde 1973.'),
    ('interes_demora_comercial', 'Interés de demora en operaciones comerciales', '%',
     'Interes de demora de la Ley 3/2004 contra la morosidad en operaciones comerciales (BdE, BE 19.1), mensual desde 2002.')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, 'nacional', 1::smallint, 'bde_estadisticas',
       'Unico proveedor: tabla BE 19.1 del Boletin Estadistico.'
  FROM (VALUES ('irph'), ('irs'), ('mibor_1a'), ('rendimiento_deuda_2_6a'),
               ('interes_legal_dinero'), ('interes_demora_tributario'),
               ('interes_demora_comercial')) AS v(indicador)
ON CONFLICT DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE dataset = 'bde_estadisticas' AND nivel = 'nacional'
       AND indicador IN ('irph', 'irs', 'mibor_1a', 'rendimiento_deuda_2_6a',
                         'interes_legal_dinero', 'interes_demora_tributario',
                         'interes_demora_comercial');
    ASSERT n = 7, 'faltan preferencias de la 103: ' || n;
END $$;
