-- `pib_indice` deja de ser un indicador aparte: es una expresion mas de `pib`.
--
-- POR QUE. El selector de datos ofrecia dos PIB, «PIB» y «PIB (indice de
-- volumen)», y para quien lo usa son el mismo concepto. La 088 dejo fuera el
-- indice porque no es un nivel monetario: no tiene moneda ni conversion y no se
-- suma. Pero eso es justo lo que el modelo de expresiones sabe decir sin un
-- codigo propio, igual que ya dice que el PIB en moneda local no se suma
-- (`moneda=LCU`): el indice es el PIB NORMALIZADO por su valor en el periodo de
-- referencia (= 100). Pasa a ser `pib` con
--
--     normalizacion=indice ; precios=encadenados ; frecuencia=trimestral
--
-- y la regla «no se agrega» sale de `normalizacion=indice`, no del codigo.
--
-- QUE NO CAMBIA. El indice sigue sin mezclarse con los niveles: ninguna
-- expresion por defecto ni ningun peso (`normalizacion=total`) lo alcanza, y su
-- celda tiene unidad propia ('índice'). La reserva de la 088 sigue en pie:
-- `precios=encadenados` CON `normalizacion=total` queda para un nivel encadenado
-- de verdad (el CVM del INE en M EUR).
--
-- El codigo viejo vive como alias, aqui y en `web/lib/core/aliasIndicadores.ts`.

-- 1. El vocabulario.
INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
    ('normalizacion', 'indice', 'Indice de volumen', 'indice',
     'Dividido por el valor del periodo de referencia (= 100). Mide evolucion, no '
     'nivel: no se suma ni se compara con los niveles monetarios.', 6);

-- 2. El alias, ANTES de retirar nada (ver la 088).
INSERT INTO indicadores.indicador_alias (codigo_viejo, codigo, dimensiones, nota) VALUES
    ('pib_indice', 'pib',
     '{"normalizacion": "indice", "precios": "encadenados", "frecuencia": "trimestral"}',
     'Indice de volumen del PIB como expresion de pib (137)');

-- 3. Preferencias (hoy no hay ninguna; la sentencia es la de la 088).
UPDATE indicadores.preferencia_dato p
   SET indicador   = a.codigo,
       dimensiones = a.dimensiones
  FROM indicadores.indicador_alias a
 WHERE p.indicador = a.codigo_viejo AND a.codigo_viejo = 'pib_indice';

-- 4. Mover la serie (CNTR4865 del INE) a su celda.
UPDATE indicadores.fuente_serie fs
   SET indicador      = a.codigo,
       dimensiones    = a.dimensiones,
       actualizado_en = now()
  FROM indicadores.indicador_alias a
 WHERE fs.indicador = a.codigo_viejo AND a.codigo_viejo = 'pib_indice';

-- 5. Retirar el codigo del catalogo. Sigue vivo como alias.
DELETE FROM indicadores.indicador WHERE codigo = 'pib_indice';

UPDATE indicadores.indicador
   SET descripcion = 'Producto interior bruto a precios de mercado. Un solo '
                     'indicador cuyas formas de expresion son dimensiones '
                     'explicitas: normalizacion (total, per capita o indice de '
                     'volumen), conversion (tipo de cambio de mercado o PPA), '
                     'precios (corrientes, constantes o encadenados), ano base y '
                     'moneda.'
 WHERE codigo = 'pib';

SELECT indicadores.refrescar_catalogo(false);

-- Autocomprobacion.
DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.indicador WHERE codigo LIKE 'pib%';
    ASSERT n = 1, 'debe quedar solo pib, hay ' || n;

    SELECT count(*) INTO n FROM indicadores.fuente_serie
     WHERE indicador = 'pib' AND dimensiones ->> 'normalizacion' = 'indice';
    ASSERT n >= 1, 'la serie del indice no esta bajo pib';

    -- Ninguna celda con dos unidades: el indice no se cuela en un nivel.
    SELECT count(*) INTO n FROM (
        SELECT indicador, dimensiones FROM indicadores.fuente_serie
         GROUP BY 1, 2 HAVING count(DISTINCT unidad) > 1) q;
    ASSERT n = 0, n || ' celdas con unidades en conflicto';
END $$;
