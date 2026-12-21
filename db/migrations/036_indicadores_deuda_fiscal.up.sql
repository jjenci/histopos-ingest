-- Taxonomía de deuda y finanzas públicas (IMF Global Debt Database + Fiscal Monitor).
--
-- 17 códigos para las 18 series de esos dos datasets. Todos son magnitudes
-- INTENSIVAS (% del PIB): al agregar territorios se promedian ponderando, nunca
-- se suman. Ninguno es sumable.
--
-- Nota sobre `ingresos_publicos` / `gasto_publico`: NO reutilizan el código
-- `presupuesto` existente. Aquel está pensado para cifras absolutas (Hacienda, €)
-- y estos llegan en % del PIB; mezclarlos repetiría exactamente el choque de
-- magnitudes que la migración 035 acaba de deshacer en `pib`.
--
-- Nota sobre las variantes "_prestamos_valores": el GDD publica cada agregado de
-- deuda privada dos veces, con todos los instrumentos y solo con préstamos y
-- valores. Van como códigos propios en vez de como variante en `metadata` porque
-- el parser del FMI deja `metadata` vacío deliberadamente (un metadata no vacío
-- rompió el modelo de variante de la capa web y obligó a reingerir).

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    -- Deuda pública (GDD + Fiscal Monitor)
    ('deuda_publica_bruta', 'Deuda pública bruta', '% del PIB',
     'Stock de pasivos de deuda de las administraciones públicas. Servido por varias fuentes del FMI (GDD, Fiscal Monitor).'),
    ('deuda_publica_neta', 'Deuda pública neta', '% del PIB',
     'Deuda bruta menos activos financieros equivalentes. Magnitud distinta de la bruta.'),
    ('deuda_gobierno_central', 'Deuda del gobierno central', '% del PIB',
     'Subsector del gobierno central; perímetro menor que el de las AAPP.'),
    ('deuda_sector_publico', 'Deuda del sector público', '% del PIB',
     'Perímetro amplio: incluye empresas públicas además de las AAPP.'),
    ('deuda_sector_publico_no_financiero', 'Deuda del sector público no financiero', '% del PIB',
     'Perímetro intermedio entre AAPP y sector público total.'),
    -- Deuda privada (GDD)
    ('deuda_hogares', 'Deuda de los hogares', '% del PIB',
     'Todos los instrumentos de deuda emitidos por hogares.'),
    ('deuda_hogares_prestamos_valores', 'Deuda de los hogares (préstamos y valores)', '% del PIB',
     'Cobertura instrumental reducida de deuda_hogares: solo préstamos y valores representativos de deuda.'),
    ('deuda_empresas_no_financieras', 'Deuda de empresas no financieras', '% del PIB',
     'Todos los instrumentos de deuda emitidos por sociedades no financieras.'),
    ('deuda_empresas_no_financieras_prestamos_valores', 'Deuda de empresas no financieras (préstamos y valores)', '% del PIB',
     'Cobertura instrumental reducida de deuda_empresas_no_financieras.'),
    ('deuda_privada', 'Deuda privada', '% del PIB',
     'Hogares más sociedades no financieras. ES LA SUMA de deuda_hogares y deuda_empresas_no_financieras: no combinar los tres o se cuenta doble.'),
    ('deuda_privada_prestamos_valores', 'Deuda privada (préstamos y valores)', '% del PIB',
     'Cobertura instrumental reducida de deuda_privada.'),
    -- Finanzas públicas (Fiscal Monitor)
    ('ingresos_publicos', 'Ingresos públicos', '% del PIB',
     'Ingresos totales de las AAPP. Eje en % del PIB: no confundir con `presupuesto` (cifras absolutas).'),
    ('gasto_publico', 'Gasto público', '% del PIB',
     'Gasto total de las AAPP. Eje en % del PIB: no confundir con `presupuesto` (cifras absolutas).'),
    ('saldo_fiscal', 'Saldo fiscal', '% del PIB',
     'Capacidad (+) o necesidad (−) de financiación: ingresos menos gasto total (GFSM 2014).'),
    ('saldo_primario', 'Saldo primario', '% del PIB',
     'Saldo fiscal excluyendo el pago neto de intereses.'),
    ('saldo_ajustado_ciclo', 'Saldo ajustado al ciclo', '% del PIB potencial',
     'DENOMINADOR DISTINTO: se expresa sobre PIB potencial, no sobre PIB. No es comparable ni agregable con saldo_fiscal.'),
    ('saldo_primario_ajustado_ciclo', 'Saldo primario ajustado al ciclo', '% del PIB potencial',
     'Saldo ajustado al ciclo excluyendo intereses netos. También sobre PIB potencial.')
ON CONFLICT (codigo) DO NOTHING;
