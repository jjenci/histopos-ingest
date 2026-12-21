-- Deshace la 165: `analysis.escenario` vuelve a ser como en la 164. Antes de quitar la
-- columna, las vistas recuperan la marca `descripcion = 'datamaps:vista'`, que es como las
-- reconoce la app de antes de E19 (la 165 no la borra, pero una vista guardada por la app
-- nueva no la lleva). Sin ella, esa vista pasaría por escenario. Una descripción propia de
-- una vista se pierde: el modelo de antes no tenía sitio para ella. El CHECK se va con la
-- columna.

UPDATE analysis.escenario SET descripcion = 'datamaps:vista'
 WHERE tipo = 'vista' AND descripcion IS DISTINCT FROM 'datamaps:vista';

DROP INDEX IF EXISTS analysis.ix_escenario_tipo;

ALTER TABLE analysis.escenario
    DROP COLUMN IF EXISTS tipo;
