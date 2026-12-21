-- Deshace la 143: referencia territorial y reparto por polity.
--
-- Las series repartidas (calculo = 'repartido') no pueden quedarse con el CHECK
-- antiguo, asi que se borran ANTES de restaurarlo (sus observaciones caen en
-- cascada, y con ellas indicadores.observacion_reparto). `valor_sd`/`valor_ic_*`
-- NO se quitan: ya existian en la BD viva antes de la 143 (ninguna migracion las
-- creo) y la 143 solo las formalizo.

DROP TABLE IF EXISTS indicadores.observacion_reparto;

DELETE FROM indicadores.fuente_serie WHERE calculo = 'repartido';

ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT IF EXISTS fuente_serie_derivacion_check;
ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT IF EXISTS fuente_serie_calculo_check;
ALTER TABLE indicadores.fuente_serie
    ADD CONSTRAINT fuente_serie_calculo_check
        CHECK (calculo IN ('observado', 'derivado', 'estimado')),
    ADD CONSTRAINT fuente_serie_derivacion_check
        CHECK (
            (calculo IN ('observado', 'estimado') AND derivacion = '{}'::jsonb)
            OR (
                calculo = 'derivado'
                AND derivacion ? 'operacion'
                AND derivacion ? 'operandos'
                AND derivacion ? 'formula'
                AND jsonb_typeof(derivacion -> 'operandos') = 'array'
                AND jsonb_array_length(derivacion -> 'operandos') >= 2
            )
        );

DROP VIEW IF EXISTS hist.v_reparto_peso;
DROP TABLE IF EXISTS hist.reparto_peso;
DROP TABLE IF EXISTS hist.reparto_solape;
DROP TABLE IF EXISTS hist.reparto_area;
DROP TABLE IF EXISTS hist.reparto_pais;
DROP FUNCTION IF EXISTS hist.lindes_en(date);

DELETE FROM ops.comando WHERE clave = 'hist-reparto';

-- El eje `referencia` solo se retira si ninguna serie lo usa (las repartidas ya no
-- existen; una serie observada etiquetada a mano con `referencia` lo conservaria).
DELETE FROM indicadores.dimension_valor dv
 WHERE dv.dimension = 'referencia'
   AND NOT EXISTS (SELECT 1 FROM indicadores.fuente_serie fs WHERE fs.dimensiones ? 'referencia');
DELETE FROM indicadores.dimension d
 WHERE d.clave = 'referencia'
   AND NOT EXISTS (SELECT 1 FROM indicadores.fuente_serie fs WHERE fs.dimensiones ? 'referencia');

SELECT indicadores.refrescar_catalogo(false);
