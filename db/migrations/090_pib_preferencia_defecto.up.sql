-- PIB unificado · la expresion por defecto de `pib` (090).
--
-- POR QUE. `pib` tiene dieciseis expresiones y la app siempre pide una (el
-- selector ofrece la mas canonica primero). Pero una peticion SIN expresion
-- -- `?indicador=pib&nivel=pais` a secas, que es lo que escribe cualquiera
-- probando la API -- no tenia un ganador definido: todas las preferencias son
-- compatibles con "nada pedido", todas empatan a cero ejes coincidentes y a
-- prioridad 1, y el desempate caia en el orden de los datasets. Devolvia el PIB
-- per capita real de Maddison en dolares de 2011, que es una respuesta muy rara
-- a la pregunta "el PIB".
--
-- QUE HACE. Una fila COMODIN (`dimensiones = '{}'`) que dice cual es el PIB por
-- defecto: el del FMI, total, a precios corrientes y a tipo de cambio de
-- mercado. Es lo que alguien espera al pedir "el PIB" sin mas.
--
-- Va acompanada en la app de un desempate explicito en `resolverFuente`: a
-- igualdad de ejes coincidentes y de prioridad, gana la preferencia que declara
-- MENOS ejes, es decir la mas general. Sin eso, el comodin empataria con las
-- especificas y volveriamos al orden arbitrario.

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, dimensiones, nota)
VALUES
  ('pib', 'pais', 1, 'imf_weo', '{}',
   'Comodin: el PIB "a secas" es el total corriente en dolares del FMI. Solo '
   'decide cuando la peticion no trae expresion; con expresion mandan las filas '
   'especificas.')
ON CONFLICT (indicador, nivel, dimensiones, prioridad) DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'pib' AND nivel = 'pais' AND dimensiones = '{}'::jsonb;
    ASSERT n = 1, 'debe haber exactamente un comodin para pib/pais, hay ' || n;
END $$;
