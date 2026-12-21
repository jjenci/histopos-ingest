-- PIB unificado · fase 7 · LA FUSION (088).  PUNTO DE NO RETORNO
--
-- POR QUE. Ocho codigos planos que son el MISMO indicador expresado distinto se
-- convierten en uno solo, `pib`, cuya forma la dicen sus dimensiones. Es lo que
-- permite pedir combinaciones que nadie acuno nunca -- "PIB per capita en euros
-- constantes" -- sin una migracion por combinacion.
--
-- QUE NO ENTRA. `pib_indice` se queda fuera: es un numero indice encadenado, no
-- un nivel monetario. No tiene moneda ni conversion, no se suma (ya esta marcado
-- `no_agregable`) y la migracion 035 lo separo de `pib` a proposito. Se reserva
-- `precios=encadenados` bajo `pib` para el dia que se ingiera un NIVEL
-- encadenado de verdad (el CVM del INE en M EUR), que si seria `pib`.
--
-- POR QUE ES EL PUNTO DE NO RETORNO. La `down` deshace mecanicamente los seis
-- pasos: el x1000 es exactamente invertible y `indicador_alias` sabe reconstruir
-- los siete codigos. Lo que no se deshace es el tiempo. Un escenario guardado
-- entre esta migracion y una vuelta atras lleva `schema: 10` con `codigo: pib` y
-- dimensiones, y un build revertido no tiene esa celda: el mapa sale EN BLANCO,
-- no equivocado. Sus grupos, fusiones y simulaciones sobreviven; se pierde solo
-- el dato activo.
--
-- ORDEN DE DESPLIEGUE. La app va PRIMERO, con los alias ya puestos: asi no hay
-- ventana en la que un enlace viejo pida un codigo que ya no existe.

-- 1. El FMI, a la escala canonica de los totales monetarios: MILLONES.
-- `pib` se publica en "miles de millones US$" (1403,651 para Espana en 2019)
-- mientras Maddison va en millones (1.647.042,66). Bajo un solo codigo esa
-- diferencia son tres ordenes de magnitud servidos sin aviso. Se eligen millones
-- porque dejan intactos a Eurostat (M EUR) y a Maddison (M int$ de 2011) y solo
-- mueven al FMI.
UPDATE indicadores.observacion o
   SET valor         = o.valor         * 1000,
       valor_sd      = o.valor_sd      * 1000,
       valor_ic_bajo = o.valor_ic_bajo * 1000,
       valor_ic_alto = o.valor_ic_alto * 1000
  FROM indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador IN ('pib', 'pib_ppp')
   AND fs.unidad LIKE 'miles de millones%';

UPDATE indicadores.fuente_serie SET unidad = 'M US$'
 WHERE indicador = 'pib'     AND unidad = 'miles de millones US$';
UPDATE indicadores.fuente_serie SET unidad = 'M int$'
 WHERE indicador = 'pib_ppp' AND unidad = 'miles de millones int$';

-- 2. Los alias, ANTES de retirar nada.
-- La identidad de un indicador es su codigo pelado, y viaja en escenarios
-- guardados Y en enlaces compartidos (`?d=ind:pib_ppp`). Los primeros se pueden
-- contar; los segundos no se pueden enumerar. Asi que ningun codigo se renombra:
-- se traduce, aqui y en `web/lib/core/aliasIndicadores.ts`.
CREATE TABLE indicadores.indicador_alias (
    codigo_viejo text PRIMARY KEY,
    codigo       text NOT NULL REFERENCES indicadores.indicador(codigo) ON UPDATE CASCADE,
    dimensiones  jsonb NOT NULL,
    desde        date NOT NULL DEFAULT current_date,
    nota         text NOT NULL DEFAULT ''
);

INSERT INTO indicadores.indicador_alias (codigo_viejo, codigo, dimensiones, nota)
SELECT fs.indicador, 'pib', fs.dimensiones, 'Fusion del PIB (088)'
  FROM indicadores.fuente_serie fs
 WHERE fs.indicador IN ('pib_ppp', 'pib_per_capita', 'pib_ppp_per_capita',
                        'pib_real_2011', 'pib_per_capita_ppa_2011',
                        'pib_eur', 'pib_per_capita_eur')
 GROUP BY fs.indicador, fs.dimensiones;

-- 3. `preferencia_dato` pasa a resolver tambien por expresion.
-- Varios datasets sirven legitimamente `pib` en el mismo nivel para dimensiones
-- distintas (el WEO corriente, Maddison constante de 2011). Con la clave vieja,
-- `pib_eur`/ccaa/1 y `pib_per_capita_eur`/ccaa/1 colisionarian al unificar el
-- codigo. `{}` es el comodin, como lo es `nivel = '*'`.
ALTER TABLE indicadores.preferencia_dato
    ADD COLUMN dimensiones jsonb NOT NULL DEFAULT '{}'::jsonb;

-- La clave vieja se suelta ANTES de reetiquetar: en cuanto `pib_eur` y
-- `pib_per_capita_eur` pasan a llamarse los dos `pib`, la fila (pib, ccaa, 1)
-- estaria duplicada mientras dure el UPDATE.
ALTER TABLE indicadores.preferencia_dato DROP CONSTRAINT preferencia_dato_pkey;

UPDATE indicadores.preferencia_dato p
   SET indicador   = a.codigo,
       dimensiones = a.dimensiones
  FROM indicadores.indicador_alias a
 WHERE p.indicador = a.codigo_viejo;

ALTER TABLE indicadores.preferencia_dato
    ADD CONSTRAINT preferencia_dato_pkey PRIMARY KEY (indicador, nivel, dimensiones, prioridad);

-- 4. Mover las series. La celda ya esta declarada desde la 086.
UPDATE indicadores.fuente_serie SET indicador = 'pib'
 WHERE indicador IN ('pib_ppp', 'pib_per_capita', 'pib_ppp_per_capita',
                     'pib_real_2011', 'pib_per_capita_ppa_2011',
                     'pib_eur', 'pib_per_capita_eur');

-- 5. Retirar los codigos del catalogo. Siguen vivos como alias.
DELETE FROM indicadores.indicador
 WHERE codigo IN ('pib_ppp', 'pib_per_capita', 'pib_ppp_per_capita',
                  'pib_real_2011', 'pib_per_capita_ppa_2011',
                  'pib_eur', 'pib_per_capita_eur');

-- 6. `pib` deja de mentir sobre su unidad.
-- `unidad_defecto` decia 'M€' sobre el PIB en dolares del FMI: una por codigo, y
-- el codigo se habia reutilizado. Con varias monedas bajo `pib` deja de ser
-- impreciso y pasa a ser imposible, asi que se vacia y la unidad la rotula
-- `fuente_serie.unidad`, que es la de la serie que de verdad se sirve. Un sitio
-- que siga leyendo `unidad_defecto` pinta vacio -- un fallo visible -- en vez de
-- una mentira.
UPDATE indicadores.indicador
   SET nombre         = 'PIB',
       unidad_defecto = '',
       descripcion    = 'Producto interior bruto a precios de mercado. Un solo '
                        'indicador cuyas formas de expresion son dimensiones '
                        'explicitas: normalizacion (total o per capita), conversion '
                        '(tipo de cambio de mercado o PPA), precios (corrientes o '
                        'constantes), ano base y moneda.'
 WHERE codigo = 'pib';

SELECT indicadores.refrescar_catalogo(false);

-- Autocomprobacion.
DO $$
DECLARE n int; v double precision;
BEGIN
    SELECT count(*) INTO n FROM indicadores.indicador WHERE codigo LIKE 'pib%';
    ASSERT n = 2, 'deben quedar pib y pib_indice, hay ' || n;

    SELECT count(*) INTO n FROM indicadores.indicador_alias;
    ASSERT n = 7, 'se esperaban 7 alias, hay ' || n;

    SELECT count(DISTINCT dimensiones) INTO n FROM indicadores.fuente_serie
     WHERE indicador = 'pib';
    ASSERT n = 8, 'se esperaban 8 expresiones bajo pib, hay ' || n;

    -- La trampa de la escala, cerrada: Espana 2019 en millones de dolares.
    SELECT o.valor INTO v
      FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     WHERE fs.indicador = 'pib'
       AND fs.dimensiones ->> 'conversion' = 'mercado'
       AND fs.dimensiones ->> 'precios' = 'corrientes'
       AND fs.dimensiones ->> 'normalizacion' = 'total'
       AND o.codigo_ine = 'ESP' AND o.periodo = '2019';
    ASSERT v BETWEEN 1.3e6 AND 1.5e6, 'PIB de Espana 2019 fuera de escala (M US$): ' || v;

    -- Y ninguna celda del catalogo esta duplicada.
    SELECT count(*) INTO n FROM (
        SELECT dimensiones, nivel FROM indicadores.catalogo_variante
         WHERE indicador = 'pib' GROUP BY 1, 2 HAVING count(*) > 1) q;
    ASSERT n = 0, n || ' celdas de PIB duplicadas en el catalogo';
END $$;
