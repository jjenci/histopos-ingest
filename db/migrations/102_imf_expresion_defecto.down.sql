-- Deshace la 102: saldo_cuenta_corriente vuelve a no tener expresion por defecto.
UPDATE indicadores.indicador SET expresion_defecto = '{}'::jsonb WHERE codigo = 'saldo_cuenta_corriente';
