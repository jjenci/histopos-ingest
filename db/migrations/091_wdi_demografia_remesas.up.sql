-- Nueve series mas del Banco Mundial (WDI): estructura de edad, natalidad,
-- mortalidad, alfabetizacion, remesas y crecimiento real del PIB.
--
-- POR QUE. Primera ampliacion del catalogo de series por pais: series que faltan
-- de una fuente que YA se ingiere. La API del WDI es la de siempre
-- (`wb_wdi_2026_07` / dataset `wb_wdi`, alta en la 044): no hay adaptador nuevo,
-- solo las filas de `series_catalog.csv` y lo que sigue aqui.
--
-- LO QUE SE QUEDA FUERA, a proposito:
--   * `SP.DYN.LE00.FE.IN`/`.MA.IN` y `SP.POP.TOTL.FE.IN`/`.MA.IN` (por sexo): son
--     la MISMA magnitud que `esperanza_vida` y `poblacion` en otra expresion, y
--     `indicadores.dimension_valor` no tiene todavia una dimension `sexo`.
--     Darlas de alta como codigos sueltos repetiria el error de los nueve PIB
--     que la 088 tuvo que colapsar.
--   * `SH.STA.SUIC.P5` y `SH.XPD.GHED.GD.ZS` (origen OMS, licencia que prohibe el
--     uso ligado a empresa comercial), `ST.INT.ARVL` (origen UN Tourism, base de
--     pago) y `VC.IHR.PSRC.P5` (origen UNODC, terminos sin leer): el CC BY del
--     WDI no extingue las condiciones del origen, como ya paso con `MS.MIL.*`.
--   * `GC.TAX.TOTL.GD.ZS`: la API solo devuelve 2020-2024, no es una serie.

-- ── 1. Los codigos nuevos ────────────────────────────────────────────────────
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('poblacion_0_14_pct', 'Población de 0 a 14 años', '% de la población',
     'Porcentaje de la poblacion total con 0 a 14 años (Banco Mundial `SP.POP.0014.TO.ZS`). INTENSIVA: se pondera por poblacion al agregar. Con `poblacion_15_64_pct` y `poblacion_65_mas_pct` suma 100.'),
    ('poblacion_15_64_pct', 'Población de 15 a 64 años', '% de la población',
     'Porcentaje de la poblacion total con 15 a 64 años (Banco Mundial `SP.POP.1564.TO.ZS`). INTENSIVA: se pondera por poblacion al agregar.'),
    ('natalidad_bruta', 'Tasa bruta de natalidad', 'por 1.000 hab.',
     'Nacidos vivos por cada 1.000 habitantes a mitad de año (Banco Mundial `SP.DYN.CBRT.IN`). INTENSIVA: se pondera por poblacion al agregar.'),
    ('mortalidad_bruta', 'Tasa bruta de mortalidad', 'por 1.000 hab.',
     'Defunciones por cada 1.000 habitantes a mitad de año (Banco Mundial `SP.DYN.CDRT.IN`). INTENSIVA: se pondera por poblacion al agregar.'),
    ('alfabetizacion_adultos_pct', 'Tasa de alfabetización de adultos', '% de la población de 15 años o más',
     'Porcentaje de personas de 15 años o mas que saben leer y escribir (UNESCO UIS via Banco Mundial `SE.ADT.LITR.ZS`). Cobertura irregular: sale de censos y encuestas, y los paises ricos casi no la publican. INTENSIVA.'),
    ('alfabetizacion_jovenes_pct', 'Tasa de alfabetización de jóvenes', '% de la población de 15 a 24 años',
     'Porcentaje de personas de 15 a 24 años que saben leer y escribir (UNESCO UIS via Banco Mundial `SE.ADT.1524.LT.ZS`). Misma cobertura irregular que la de adultos. INTENSIVA.'),
    ('remesas_recibidas', 'Remesas recibidas', 'M US$',
     'Remesas personales recibidas, en millones de US$ corrientes: transferencias personales mas remuneracion de empleados (Banco Mundial `BX.TRF.PWKR.CD.DT`, balanza de pagos del FMI). EXTENSIVA: se suma al agregar territorios.'),
    ('remesas_enviadas', 'Remesas enviadas', 'M US$',
     'Remesas personales pagadas, en millones de US$ corrientes (Banco Mundial `BM.TRF.PWKR.CD.DT`). EXTENSIVA: se suma al agregar territorios.')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Politica de dato ──────────────────────────────────────────────────────
-- Los ocho nuevos tienen al WDI como unico proveedor a nivel `pais`.
-- `crecimiento_pib_real` ya existia y lo sirve el Fiscal Policy Panel del FMI
-- (prioridad 1, 151 paises): el WDI entra como SEGUNDA fuente para no cambiar el
-- numero que hoy ve el usuario, y queda disponible en el selector de fuente.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, 'pais', v.prioridad, 'wb_wdi', v.nota
  FROM (VALUES
        ('poblacion_0_14_pct',         1::smallint, 'Unico proveedor a nivel pais.'),
        ('poblacion_15_64_pct',        1::smallint, 'Unico proveedor a nivel pais.'),
        ('natalidad_bruta',            1::smallint, 'Unico proveedor a nivel pais.'),
        ('mortalidad_bruta',           1::smallint, 'Unico proveedor a nivel pais.'),
        ('alfabetizacion_adultos_pct', 1::smallint, 'Unico proveedor a nivel pais; origen UNESCO UIS.'),
        ('alfabetizacion_jovenes_pct', 1::smallint, 'Unico proveedor a nivel pais; origen UNESCO UIS.'),
        ('remesas_recibidas',          1::smallint, 'Unico proveedor a nivel pais.'),
        ('remesas_enviadas',           1::smallint, 'Unico proveedor a nivel pais.'),
        ('crecimiento_pib_real',       2::smallint, 'Segunda fuente: cubre mas paises y desde 1961, pero el FPP del FMI conserva la prioridad para no cambiar el dato servido.')
       ) AS v(indicador, prioridad, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = 'wb_wdi'
ON CONFLICT DO NOTHING;

-- ── 3. Comprobaciones ────────────────────────────────────────────────────────
DO $$
DECLARE
    cods text[] := ARRAY['poblacion_0_14_pct', 'poblacion_15_64_pct', 'natalidad_bruta',
                         'mortalidad_bruta', 'alfabetizacion_adultos_pct',
                         'alfabetizacion_jovenes_pct', 'remesas_recibidas', 'remesas_enviadas'];
    c text;
    n integer;
BEGIN
    FOREACH c IN ARRAY cods LOOP
        SELECT count(*) INTO n FROM indicadores.indicador WHERE codigo = c;
        IF n <> 1 THEN
            RAISE EXCEPTION 'Migracion 091: falta el codigo %', c;
        END IF;
        SELECT count(*) INTO n FROM indicadores.preferencia_dato
         WHERE indicador = c AND nivel = 'pais' AND dataset = 'wb_wdi' AND prioridad = 1;
        IF n <> 1 THEN
            RAISE EXCEPTION 'Migracion 091: falta la preferencia_dato de %/pais', c;
        END IF;
    END LOOP;

    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'crecimiento_pib_real' AND nivel = 'pais';
    IF n <> 2 THEN
        RAISE EXCEPTION 'Migracion 091: crecimiento_pib_real/pais debe tener 2 preferencias (FPP y WDI), tiene %', n;
    END IF;

    SELECT count(*) INTO n FROM indicadores.dataset_version
     WHERE dataset = 'wb_wdi' AND estado = 'vigente';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 091: wb_wdi debe tener exactamente 1 edicion vigente, tiene %', n;
    END IF;
END $$;
