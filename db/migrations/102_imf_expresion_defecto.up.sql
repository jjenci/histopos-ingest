-- Expresion por defecto de los codigos del FMI con varias formas (102).
--
-- POR QUE. La 097 declaro `indicador.expresion_defecto` para que una peticion sin
-- dimensiones no case con todas (`{} @> {}`) y gane, pais a pais, la serie mas
-- antigua. La 095 (FMI) se escribio antes y creo `saldo_cuenta_corriente` con dos
-- formas: el total en M US$ y el % del PIB. Sin defecto, el mapa a secas mezclaria
-- millones de dolares de un pais con porcentajes de otro.
--
-- El % del PIB es el defecto porque es la forma comparable entre paises (la que
-- tiene sentido colorear); el total sigue a un clic con `normalizacion=total`.
--
-- NO CAMBIA NINGUN DATO: solo como se resuelve la peticion que no nombra la forma.

UPDATE indicadores.indicador
   SET expresion_defecto = '{"normalizacion": "pct_del_pib"}'::jsonb
 WHERE codigo = 'saldo_cuenta_corriente';

DO $$
BEGIN
    PERFORM 1 FROM indicadores.indicador
     WHERE codigo = 'saldo_cuenta_corriente'
       AND expresion_defecto = '{"normalizacion": "pct_del_pib"}'::jsonb;
    ASSERT FOUND, 'Migracion 102: saldo_cuenta_corriente debe servir el % del PIB por defecto';
END $$;
