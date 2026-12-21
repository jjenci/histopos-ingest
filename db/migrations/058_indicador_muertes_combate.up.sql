-- `VC.BTL.DETH` del Banco Mundial (WDI): muertes en combate, 1989-2024, ~136 paises.
--
-- POR QUE ESTA SERIE SI Y LAS `MS.MIL.*` NO. El origen de `VC.BTL.DETH` es UCDP
-- (Uppsala Conflict Data Program), publicado en CC BY 4.0 con redistribucion
-- explicita (ver [[Datos militares - evaluacion de fuentes]]): no hereda la
-- restriccion de SIPRI (fair use no comercial + tope del 10% del dataset) ni la
-- de Correlates of War (prohibicion explicita de uso comercial y de
-- redistribucion) que bloquean el resto de series `MS.MIL.*` del mismo
-- catalogo del Banco Mundial. La API del WDI es la misma de siempre
-- (`wb_wdi_2026_07` / dataset `wb_wdi`, dado de alta en la migracion 044): no
-- hace falta adaptador nuevo, solo la fila de catalogo (series_catalog.csv) y
-- lo que sigue aqui.
--
-- CODIGO NUEVO y no reutiliza ninguno existente: no hay un concepto de "bajas
-- en conflicto" en el catalogo previo.

-- ── 1. El codigo nuevo ───────────────────────────────────────────────────────
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('muertes_combate', 'Muertes en combate', 'personas',
     'Personas muertas en combate en conflictos armados estatales, no estatales y de violencia unilateral, segun la metodologia del UCDP (Uppsala Conflict Data Program), publicada por el Banco Mundial como `VC.BTL.DETH`. Cobertura 1989-2024. EXTENSIVA: es un recuento de personas, se suma al agregar territorios (como `poblacion_historica`).')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Politica de dato ──────────────────────────────────────────────────────
-- El WDI (dataset `wb_wdi`, ya dado de alta y vigente desde la migracion 044)
-- es hoy el UNICO proveedor de este codigo a nivel `pais`, y se declara para
-- que el ganador este DICHO si en el futuro se anade UCDP directamente o
-- alguna otra fuente que publique lo mismo.
INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('muertes_combate', 'pais', 1::smallint, 'wb_wdi',
         'Unico proveedor: el Banco Mundial republica la serie de bajas en combate del UCDP (CC BY 4.0), sin la restriccion de licencia de SIPRI/COW que bloquea el resto de series militares del mismo catalogo.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

-- ── 3. Comprobaciones ────────────────────────────────────────────────────────
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM indicadores.indicador WHERE codigo = 'muertes_combate';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 058: se esperaba el codigo muertes_combate, hay %', n;
    END IF;

    SELECT count(*) INTO n FROM indicadores.preferencia_dato
     WHERE indicador = 'muertes_combate' AND nivel = 'pais';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 058: se esperaba 1 fila de preferencia_dato para muertes_combate/pais, hay %', n;
    END IF;

    -- wb_wdi debe seguir teniendo exactamente 1 edicion vigente (invariante
    -- ya cubierto por la 044, se repite aqui porque esta migracion depende
    -- de que el dataset exista):
    SELECT count(*) INTO n
      FROM indicadores.dataset_version
     WHERE dataset = 'wb_wdi' AND estado = 'vigente';
    IF n <> 1 THEN
        RAISE EXCEPTION 'Migracion 058: wb_wdi debe tener exactamente 1 edicion vigente, tiene %', n;
    END IF;
END $$;
