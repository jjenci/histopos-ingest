-- Poblacion del FMI a la escala canonica: personas, no millones (085).
--
-- POR QUE. `indicador=poblacion` sirve HOY dos escalas a la vez en el mismo
-- nivel `pais`: el FMI publica 47,318 (millones) para Espana en 2019 y el Banco
-- Mundial 47.118.501 (personas). Un factor de un millon bajo un solo codigo.
-- `preferencia_dato` elige una fuente por (indicador, nivel), asi que el numero
-- que sale en el mapa depende de esa preferencia, y cualquier agregado que
-- mezcle las dos fuentes no significa nada.
--
-- El catalogo YA declara el arreglo: `series_catalog.csv` tiene la serie LP del
-- WEO con `unidad_canonica=personas` y `factor_canonico=1000000`, y
-- `_a_unidad_canonica()` lo aplicaria en la proxima carga. Pero las filas que
-- estan en la BD se ingirieron ANTES de esa correccion y nunca se han vuelto a
-- cargar, asi que siguen en millones. Esta migracion aplica a los datos ya
-- almacenados exactamente lo que el catalogo ya dice que hay que hacer.
--
-- COMO SE DESTAPO. Lo caza el assert de la 086, que exige que una celda
-- `(indicador, dimensiones)` tenga una sola unidad publicada. Es el mismo
-- invariante que impide el error de x1000 en el PIB, y ha resultado que ya
-- estaba roto en otro indicador.
--
-- ALCANCE. Solo las series del WEO cuya unidad sigue siendo 'millones de
-- personas'. Es idempotente por construccion: al terminar no queda ninguna, asi
-- que re-ejecutarla no multiplica dos veces.

UPDATE indicadores.observacion o
   SET valor         = o.valor         * 1000000,
       valor_sd      = o.valor_sd      * 1000000,
       valor_ic_bajo = o.valor_ic_bajo * 1000000,
       valor_ic_alto = o.valor_ic_alto * 1000000
  FROM indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador = 'poblacion'
   AND fs.unidad = 'millones de personas';

UPDATE indicadores.fuente_serie
   SET unidad = 'personas'
 WHERE indicador = 'poblacion' AND unidad = 'millones de personas';

DO $$
DECLARE n int; v double precision;
BEGIN
    SELECT count(*) INTO n FROM indicadores.fuente_serie
     WHERE indicador = 'poblacion' AND unidad <> 'personas';
    ASSERT n = 0, n || ' series de poblacion siguen sin estar en personas';

    SELECT o.valor INTO v
      FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     WHERE fs.indicador = 'poblacion' AND fs.source_id LIKE 'imf_weo%'
       AND o.codigo_ine = 'ESP' AND o.periodo = '2019';
    ASSERT v BETWEEN 4.0e7 AND 5.5e7,
           'poblacion de Espana 2019 fuera de rango tras reescalar: ' || v;
END $$;
