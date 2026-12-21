-- Verify de la regla de agregación y el tipo de magnitud (161-162). Se corre ANTES de la
-- 164 (NOT NULL) en cada BD (PC, VPS): la 162 rellena los indicadores que conoce, pero un
-- alta desde /admin anterior al paso A5 puede haberse quedado sin regla.
--
-- Uso:  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 \
--         < scripts/verify_agregacion.sql
-- Solo lee (no abre transacción ni escribe): se puede encadenar tras la 162 dentro de un
-- BEGIN … ROLLBACK. Imprime el recuento por regla y los indicadores sin regla, y sale con
-- error si alguna comprobación falla; en verde imprime "OK".
--
-- Qué comprueba:
--   1. ningún indicador sin `agregacion` o sin `magnitud` (los lista antes de fallar);
--   2. todo peso (de un indicador, de un valor de eje o de una regla por expresión) es un
--      indicador que se SUMA: ponderar por algo que no se suma no tiene denominador;
--   3. coherencia de magnitud y regla: suma ⇒ extensiva (en indicador y eje);
--   4. las 7 reglas de eje y las 5 por expresión de la 162 siguen en su sitio.

\set ON_ERROR_STOP on

\echo '== Recuento por regla y magnitud =='
SELECT coalesce(agregacion, '(sin regla)') AS agregacion,
       coalesce(magnitud, '(sin magnitud)') AS magnitud,
       coalesce(peso_indicador, '-') AS peso,
       count(*) AS indicadores
  FROM indicadores.indicador
 GROUP BY 1, 2, 3
 ORDER BY 1, 2, 3;

\echo '== Indicadores sin regla o sin magnitud (tiene que salir vacío) =='
SELECT codigo, nombre, agregacion, magnitud
  FROM indicadores.indicador
 WHERE agregacion IS NULL OR magnitud IS NULL
 ORDER BY codigo;

\echo '== Reglas por valor de eje =='
SELECT dimension, valor, coalesce(magnitud, '-') AS magnitud, agregacion,
       coalesce(peso_indicador, '-') AS peso, peso_dimensiones, peso_hereda
  FROM indicadores.dimension_valor
 WHERE agregacion IS NOT NULL OR magnitud IS NOT NULL
 ORDER BY dimension, valor;

\echo '== Reglas por expresión =='
SELECT indicador, orden, cuando, agregacion, coalesce(peso_indicador, '-') AS peso,
       peso_dimensiones, peso_hereda
  FROM indicadores.regla_agregacion_expresion
 ORDER BY indicador, orden;

DO $verify$
DECLARE
    faltan text;
    n int;
BEGIN
    -- 1. Todo indicador con regla y magnitud.
    SELECT string_agg(codigo, ', ' ORDER BY codigo) INTO faltan
      FROM indicadores.indicador
     WHERE agregacion IS NULL OR magnitud IS NULL;
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION 'indicadores sin regla de agregación o sin magnitud: %', faltan;
    END IF;

    -- 2. Todo peso se suma.
    SELECT string_agg(DISTINCT quien || ' → ' || p.peso_indicador
                      || ' (' || coalesce(i.agregacion, 'sin regla') || ')', '; ') INTO faltan
      FROM (SELECT 'indicador ' || codigo AS quien, peso_indicador
              FROM indicadores.indicador WHERE peso_indicador IS NOT NULL
            UNION ALL
            SELECT 'valor ' || dimension || '=' || valor, peso_indicador
              FROM indicadores.dimension_valor WHERE peso_indicador IS NOT NULL
            UNION ALL
            SELECT 'regla de ' || indicador || ' orden ' || orden, peso_indicador
              FROM indicadores.regla_agregacion_expresion WHERE peso_indicador IS NOT NULL) p
      LEFT JOIN indicadores.indicador i ON i.codigo = p.peso_indicador
     WHERE i.agregacion IS DISTINCT FROM 'suma';
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION 'pesos que no se suman: %', faltan;
    END IF;

    -- 3. Lo que suma es extensivo (media ponderada ⇒ intensiva e índice ⇒ no agregable ya
    --    los exigen los CHECK de la 161).
    SELECT string_agg(x, ', ' ORDER BY x) INTO faltan
      FROM (SELECT codigo AS x FROM indicadores.indicador
             WHERE agregacion = 'suma' AND magnitud <> 'extensiva'
            UNION ALL
            SELECT dimension || '=' || valor FROM indicadores.dimension_valor
             WHERE agregacion = 'suma' AND magnitud IS DISTINCT FROM 'extensiva') s;
    IF faltan IS NOT NULL THEN
        RAISE EXCEPTION 'suman sin ser extensivos: %', faltan;
    END IF;

    -- 4. Las reglas de eje y por expresión de la 162.
    SELECT count(*) INTO n FROM indicadores.dimension_valor WHERE agregacion IS NOT NULL;
    IF n < 7 THEN
        RAISE EXCEPTION 'solo % valores de eje con regla (la 162 pone 7)', n;
    END IF;
    SELECT count(*) INTO n FROM indicadores.regla_agregacion_expresion;
    IF n < 5 THEN
        RAISE EXCEPTION 'solo % reglas por expresión (la 162 pone 5)', n;
    END IF;
END
$verify$;

\echo OK
