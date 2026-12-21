-- Prima de riesgo (101): primera serie DERIVADA de Eurostat.
--
-- Datosmacro publica la prima de riesgo diaria de ~30 paises frente a Alemania
-- (y frente a EE. UU.). El dato diario es de un proveedor de mercado, de pago; lo
-- que si es abierto es el rendimiento MENSUAL del bono a 10 años del criterio de
-- convergencia (Eurostat `irt_lt_mcby_m`, ya ingerido como `rendimiento_bono_10a`
-- en la 092). La prima es su diferencia contra Alemania en el mismo mes.
--
-- Se publica con `calculo='derivado'` y su formula (mecanismo de la 048): la
-- ficha de procedencia dice "calculado", no "observado". El parser la saca de la
-- MISMA captura (directiva `_diferencial=DE` en `serie_externa`, que no viaja a la
-- URL), asi que nunca resta dos meses distintos ni dos ediciones distintas.

INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('prima_riesgo', 'Prima de riesgo', 'pb',
     'Diferencial del rendimiento del bono publico a 10 años de cada pais frente al aleman, en puntos basicos, mensual. CALCULADO por DataMaps sobre Eurostat `irt_lt_mcby_m` (criterio de convergencia de la UEM). Alemania no tiene prima frente a si misma. INTENSIVA: se pondera por PIB, como el rendimiento.')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
VALUES ('prima_riesgo', 'pais', 1, 'eurostat_dissemination',
        'Unico proveedor: calculada sobre el rendimiento mensual de Eurostat.')
ON CONFLICT DO NOTHING;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'prima_riesgo' AND nivel = 'pais' AND dataset = 'eurostat_dissemination';
    ASSERT n = 1, 'falta la preferencia de prima_riesgo/pais';
END $$;
