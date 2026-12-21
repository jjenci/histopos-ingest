-- Deshace la 163: deja el catálogo como en la 162. Las destacadas se recuperan del CSV con
-- `destacadas-load` al subir otra vez. Las filas de meta.traduccion del ámbito
-- `expresion_destacada` no se tocan (son de `traduccion-load`): sin su tabla, nadie las pide.

DROP TABLE IF EXISTS indicadores.expresion_destacada;
DROP FUNCTION IF EXISTS indicadores.validar_expresion_destacada();

ALTER TABLE indicadores.indicador
    DROP COLUMN IF EXISTS orden_destacado;
