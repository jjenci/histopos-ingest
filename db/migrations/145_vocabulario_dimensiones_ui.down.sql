-- Deshace la 145: quita la columna nueva. Los textos con acentos se quedan: son
-- inocuos y la app de antes no los leía.
ALTER TABLE indicadores.dimension DROP COLUMN IF EXISTS ausencia_abrev;
