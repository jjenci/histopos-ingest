-- Deuda viva de los ayuntamientos (104): Hacienda, Central de Informacion.
--
-- POR QUE. Ampliacion del catalogo de series, deuda de los municipios: la
-- deuda viva a 31 de diciembre de cada ayuntamiento, 2010-2025, que publica la
-- Secretaria General de Financiacion Autonomica y Local (un libro por ejercicio,
-- `DeudaViva.aspx`). Misma fuente y licencia que el presupuesto municipal
-- (CONPREL, migracion 057: `hacienda_central_informacion`, RISP con atribucion
-- "Origen de los datos: Ministerio de Hacienda").
--
-- CODIGO PROPIO y no `deuda_pde`: aquella es la deuda segun el Protocolo de
-- Deficit Excesivo del Banco de Espana y solo existe para 13 ayuntamientos
-- capitales; esta cubre ~8.100 municipios con la definicion de deuda viva de
-- Hacienda (calculada sobre la CIRBE). Son magnitudes distintas.
--
-- EXTENSIVA (euros, `normalizacion=total`): la suma de los municipios de una
-- provincia es la deuda viva de sus ayuntamientos, y la propia fuente publica
-- esos subtotales. Un 0 es "sin deuda viva", un dato real.

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('deuda_viva_municipal', 'Deuda viva municipal', 'euros',
     'Deuda viva del ayuntamiento a 31 de diciembre, en euros (Ministerio de Hacienda, Central de Informacion; la publica en miles). 2010-2025, ~8.100 municipios. No es la deuda PDE del Banco de España (`deuda_pde`), que solo cubre 13 capitales. EXTENSIVA: se suma al agregar.')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
VALUES ('deuda_viva_municipal', 'municipio', 1, 'hacienda_central_informacion',
        'Unico proveedor: deuda viva de las entidades locales de la Central de Informacion.')
ON CONFLICT DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'deuda_viva_municipal' AND nivel = 'municipio'
       AND dataset = 'hacienda_central_informacion';
    ASSERT n = 1, 'falta la preferencia de deuda_viva_municipal/municipio';
END $$;
