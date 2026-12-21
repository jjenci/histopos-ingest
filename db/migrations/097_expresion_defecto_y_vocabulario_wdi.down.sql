-- Revierte la 097. Solo es seguro con la 098 y la 100 revertidas: el
-- vocabulario nuevo no puede irse mientras alguna serie lo use (el trigger de la
-- 084 ya no las aceptaria).

DROP TRIGGER IF EXISTS trg_indicador_expresion_defecto ON indicadores.indicador;
DROP FUNCTION IF EXISTS indicadores.validar_expresion_defecto();
ALTER TABLE indicadores.indicador DROP COLUMN IF EXISTS expresion_defecto;

DELETE FROM indicadores.dimension_valor WHERE dimension = 'normalizacion' AND valor = 'pct_de_poblacion';
DELETE FROM indicadores.dimension WHERE clave IN ('grupo_edad', 'zona', 'umbral_pobreza', 'sector');
