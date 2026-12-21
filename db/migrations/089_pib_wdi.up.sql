-- PIB unificado · fase 8 · las doce series NY.GDP.* del Banco Mundial (089).
--
-- POR QUE. Tras la fusion, `pib` tiene ocho expresiones, pero la matriz esta
-- coja: no hay precios constantes convertidos a tipo de cambio de mercado, ni
-- moneda local, ni mas ano base que el 2011 de Maddison. Con un solo valor real,
-- la dimension `anyo_base` seria de adorno. El WDI publica las doce
-- combinaciones y su pipeline ya funciona (catorce codigos ingeridos desde la
-- 044), asi que son doce filas de catalogo y ningun codigo nuevo.
--
-- QUE ANADE AQUI. Solo las PREFERENCIAS. Las series las trae el catalogo
-- (`series_catalog.csv`) y la carga normal del WDI.
--
-- CUATRO CELDAS CHOCAN A PROPOSITO. NY.GDP.MKTP.CD y NY.GDP.PCAP.CD caen en la
-- misma celda que NGDPD y NGDPDPC del FMI, y las dos PP.CD en la de PPPGDP y
-- PPPPC. Es exactamente para lo que existe `preferencia_dato`, y solo es seguro
-- porque la 088 llevo al FMI a millones: la misma celda con dos escalas seria el
-- error de x1000 servido en silencio. El FMI se queda de titular en las cuatro,
-- asi que el numero que sale hoy en el mapa NO cambia; el WDI queda de
-- alternativa seleccionable, que es lo que gana el usuario.
--
-- EL ANO BASE QUE VARIA POR PAIS. NY.GDP.MKTP.KN y NY.GDP.PCAP.KN son "constant
-- LCU" con la base elegida por cada oficina estadistica nacional: no hay un ano
-- que sea cierto para toda la serie. Se declara `anyo_base=por_pais` en vez de
-- inventarse uno. No puede ir en `fuente_serie.metadata` -- el WDI emite una
-- serie por (indicador, pais), asi que un valor por pais ahi convertiria cada
-- pais en una variante, que es el bug que la regla de la metadata vacia previene.
-- Y como llevan `moneda=LCU`, `indicadorAgg` las declara no agregables: sumar
-- euros con yenes no significa nada. Su uso honesto es la evolucion DENTRO de un
-- pais, que es lo que ya hace el cajon de series.

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota)
VALUES
  -- Las cuatro celdas compartidas: el FMI manda, el WDI es la alternativa.
  ('pib', 'pais', 1, 'imf_weo',
   '{"normalizacion":"total","conversion":"mercado","precios":"corrientes","moneda":"USD"}',
   'El WEO es la serie de referencia del PIB corriente en dolares; el WDI queda como alternativa.'),
  ('pib', 'pais', 2, 'wb_wdi',
   '{"normalizacion":"total","conversion":"mercado","precios":"corrientes","moneda":"USD"}',
   'Alternativa al WEO en la misma celda.'),
  ('pib', 'pais', 1, 'imf_weo',
   '{"normalizacion":"per_capita","conversion":"mercado","precios":"corrientes","moneda":"USD"}',
   'Idem per capita.'),
  ('pib', 'pais', 2, 'wb_wdi',
   '{"normalizacion":"per_capita","conversion":"mercado","precios":"corrientes","moneda":"USD"}',
   'Alternativa al WEO en la misma celda.'),
  ('pib', 'pais', 1, 'imf_weo',
   '{"normalizacion":"total","conversion":"ppa","precios":"corrientes","moneda":"int$"}',
   'Idem PPA.'),
  ('pib', 'pais', 2, 'wb_wdi',
   '{"normalizacion":"total","conversion":"ppa","precios":"corrientes","moneda":"int$"}',
   'Alternativa al WEO en la misma celda.'),
  ('pib', 'pais', 1, 'imf_weo',
   '{"normalizacion":"per_capita","conversion":"ppa","precios":"corrientes","moneda":"int$"}',
   'Idem PPA per capita.'),
  ('pib', 'pais', 2, 'wb_wdi',
   '{"normalizacion":"per_capita","conversion":"ppa","precios":"corrientes","moneda":"int$"}',
   'Alternativa al WEO en la misma celda.'),
  -- Las ocho celdas que solo sirve el WDI.
  ('pib', 'pais', 1, 'wb_wdi',
   '{"normalizacion":"total","conversion":"mercado","precios":"constantes","anyo_base":"2015","moneda":"USD"}',
   'Unico proveedor.'),
  ('pib', 'pais', 1, 'wb_wdi',
   '{"normalizacion":"per_capita","conversion":"mercado","precios":"constantes","anyo_base":"2015","moneda":"USD"}',
   'Unico proveedor.'),
  ('pib', 'pais', 1, 'wb_wdi',
   '{"normalizacion":"total","conversion":"ppa","precios":"constantes","anyo_base":"2021","moneda":"int$"}',
   'Unico proveedor.'),
  ('pib', 'pais', 1, 'wb_wdi',
   '{"normalizacion":"per_capita","conversion":"ppa","precios":"constantes","anyo_base":"2021","moneda":"int$"}',
   'Unico proveedor.'),
  ('pib', 'pais', 1, 'wb_wdi',
   '{"normalizacion":"total","conversion":"ninguna","precios":"corrientes","moneda":"LCU"}',
   'Unico proveedor. Moneda local: no agregable entre paises.'),
  ('pib', 'pais', 1, 'wb_wdi',
   '{"normalizacion":"per_capita","conversion":"ninguna","precios":"corrientes","moneda":"LCU"}',
   'Unico proveedor. Moneda local: no agregable entre paises.'),
  ('pib', 'pais', 1, 'wb_wdi',
   '{"normalizacion":"total","conversion":"ninguna","precios":"constantes","anyo_base":"por_pais","moneda":"LCU"}',
   'Unico proveedor. Ano base por pais: no comparable entre paises.'),
  ('pib', 'pais', 1, 'wb_wdi',
   '{"normalizacion":"per_capita","conversion":"ninguna","precios":"constantes","anyo_base":"por_pais","moneda":"LCU"}',
   'Unico proveedor. Ano base por pais: no comparable entre paises.')
ON CONFLICT (indicador, nivel, dimensiones, prioridad) DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'pib' AND nivel = 'pais';
    ASSERT n >= 18, 'se esperaban al menos 18 preferencias de pib/pais, hay ' || n;

    -- El FMI sigue siendo el titular de las cuatro celdas compartidas.
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'pib' AND nivel = 'pais' AND prioridad = 1 AND dataset = 'imf_weo';
    ASSERT n = 4, 'el FMI debe encabezar 4 celdas, encabeza ' || n;
END $$;
