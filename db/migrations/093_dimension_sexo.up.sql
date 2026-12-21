-- Dimension `sexo` (093): el desglose por sexo como EXPRESION de un indicador,
-- no como codigos sueltos.
--
-- POR QUE. La ampliacion del catalogo de series trae la esperanza de vida y la
-- poblacion por sexo (WDI `SP.DYN.LE00.FE/MA.IN`, `SP.POP.TOTL.FE/MA.IN`), y
-- detras vienen la EPA y el paro de Eurostat. Darlas de alta como
-- `esperanza_vida_mujeres` repetiria el error que la 088 tuvo que deshacer con
-- los nueve PIB: el mismo concepto partido en codigos por COMO se expresa. Es
-- decision del usuario (2026-10-02).
--
-- LA AUSENCIA ES "AMBOS SEXOS", Y ES LA UNICA FORMA DE DECIRLO. No hay valor
-- `total`: si existiera, "ambos sexos" se podria escribir de dos maneras (sin la
-- clave y con `sexo=total`) y cada filtro tendria que conocer las dos. Asi, las
-- miles de series que ya existen no se tocan -- son todas de ambos sexos -- y
-- solo llevan la clave las que de verdad estan desglosadas.
--
-- LO QUE ESTO EXIGE A LA APP (web/lib/queries.ts). Los filtros son por
-- contencion (`dimensiones @> pedido`) y `{} @> {}` es cierto para todo: una
-- peticion sin sexo casaria TAMBIEN con la serie de mujeres, y el
-- `DISTINCT ON ... ORDER BY fs.id` elegiria por antiguedad de la fila. La app
-- trata la ausencia de `sexo` en la peticion (o `sexo=total`) como "solo series
-- sin la clave". Por eso esta dimension se declara aqui con `ausencia` explicita.
--
-- NO CAMBIA NINGUN DATO SERVIDO: hoy ninguna serie lleva la clave.

INSERT INTO indicadores.dimension (clave, nombre, descripcion, ausencia, orden) VALUES
 ('sexo', 'Sexo',
  'Desglose por sexo de la poblacion medida. Solo lo llevan las series que de '
  'verdad estan desglosadas.',
  'ambos sexos (total)', 6)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('sexo', 'mujeres', 'Mujeres', 'mujeres', '', 1),
 ('sexo', 'hombres', 'Hombres', 'hombres', '', 2)
ON CONFLICT (dimension, valor) DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.dimension_valor WHERE dimension = 'sexo';
    ASSERT n = 2, 'sexo debe tener exactamente dos valores (mujeres, hombres), tiene ' || n;
    PERFORM 1 FROM indicadores.dimension_valor WHERE dimension = 'sexo' AND valor = 'total';
    ASSERT NOT FOUND, 'sexo=total no debe existir: ambos sexos es la AUSENCIA de la clave';
    SELECT count(*) INTO n FROM indicadores.fuente_serie WHERE dimensiones ? 'sexo';
    ASSERT n = 0, 'ninguna serie debe llevar sexo antes de esta migracion, hay ' || n;
END $$;
