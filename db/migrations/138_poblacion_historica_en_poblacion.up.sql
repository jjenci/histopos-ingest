-- `poblacion_historica` pasa a ser una expresion de `poblacion` (138).
--
-- POR QUE. El selector ensenaba dos indicadores de poblacion, "Poblacion" y
-- "Poblacion (estimacion historica)", cuando es un solo concepto: personas que
-- viven en un territorio. Es el error que la 088 deshizo con el PIB y la 098 con
-- los codigos planos del WDI, y `poblacion_historica` era el ultimo que quedaba
-- fuera. Decision del usuario, 2026-10-18.
--
-- POR QUE SE PODIA Y EN LA 047 NO. La 047 lo dejo aparte porque el eje de tiempo
-- de un indicador era la union de los periodos de todas sus fuentes: meter
-- Maddison en `poblacion` llevaba su eje al ano 1 con el mapa vacio en casi todo
-- el. Desde las dimensiones (084-094) cada EXPRESION tiene su propio eje
-- (`catalogo_variante` va por indicador, dimensiones y nivel), asi que basta con
-- que la de Maddison sea una expresion distinta. Lo es por un eje nuevo, `metodo`:
-- la serie no se distingue de la oficial por lo que mide sino por como se obtuvo.
--
-- QUE NO CAMBIA. Ningun valor. `poblacion` a secas sigue siendo la estadistica
-- oficial (1960 en adelante): `expresion_defecto` exige que `metodo` falte. Y el
-- PIB per capita de Maddison se sigue ponderando por esta serie (ahora `poblacion`
-- con `metodo=estimacion_historica`; `web/lib/core/indicadores.ts`).
--
-- ORDEN, el de la 088 y la 098: vocabulario, etiquetar las series aun bajo el
-- codigo viejo, alias ANTES de retirar nada (el codigo viaja en escenarios
-- guardados y en URLs compartidas; `web/lib/core/aliasIndicadores.ts` es su
-- espejo), preferencias, mover series, retirar el codigo. EL CSV DE SERIES CAMBIA
-- EN EL MISMO COMMIT: `_upsert_serie` reescribe `indicador` y `dimensiones` en
-- cada carga y desharia esto en la siguiente ingesta.
--
-- La derivacion del PIB real de Maddison (048) sigue nombrando
-- `poblacion_historica` entre sus operandos, igual que sigue nombrando
-- `pib_per_capita_ppa_2011` desde la 088: es texto de procedencia, y el alias lo
-- resuelve.

-- ── 1. El eje nuevo ─────────────────────────────────────────────────────────
INSERT INTO indicadores.dimension (clave, nombre, descripcion, ausencia, orden) VALUES
 ('metodo', 'Metodo',
  'Como se obtuvo el dato cuando no es estadistica oficial contemporanea. Una '
  'estimacion historica (Maddison Project) es una reconstruccion para periodos sin '
  'censos ni registros: llega siglos atras pero es mas gruesa y no casa ano a ano '
  'con la oficial. Cada expresion tiene su propio eje de tiempo, asi que la '
  'historica no estira el de la oficial.',
  'estadistica oficial (censos, registros y estimaciones de los organismos)', 14)
ON CONFLICT (clave) DO NOTHING;

INSERT INTO indicadores.dimension_valor (dimension, valor, nombre, abrev, descripcion, orden) VALUES
 ('metodo', 'estimacion_historica', 'Estimacion historica', 'est. historica',
  'Reconstruccion de historia economica (Maddison Project Database, GGDC).', 1)
ON CONFLICT (dimension, valor) DO NOTHING;

-- ── 2. `poblacion` a secas no casa con la historica ─────────────────────────
-- Antes de mover nada: sin esto, en cuanto las series de Maddison estan bajo
-- `poblacion`, una peticion a secas a nivel pais tendria dos expresiones `total`.
UPDATE indicadores.indicador
   SET expresion_defecto = expresion_defecto || '{"metodo":null}'::jsonb
 WHERE codigo = 'poblacion';

-- ── 3. Etiquetar las series, aun bajo el codigo viejo ───────────────────────
UPDATE indicadores.fuente_serie
   SET dimensiones = dimensiones || '{"metodo":"estimacion_historica"}'::jsonb
 WHERE indicador = 'poblacion_historica';

-- ── 4. Alias, antes de retirar nada ─────────────────────────────────────────
INSERT INTO indicadores.indicador_alias (codigo_viejo, codigo, dimensiones, nota)
VALUES ('poblacion_historica', 'poblacion',
        '{"normalizacion":"total","metodo":"estimacion_historica"}',
        'Poblacion historica de Maddison (138)')
ON CONFLICT (codigo_viejo) DO NOTHING;

-- ── 5. Preferencias, con su celda ───────────────────────────────────────────
UPDATE indicadores.preferencia_dato p
   SET indicador = a.codigo, dimensiones = a.dimensiones
  FROM indicadores.indicador_alias a
 WHERE p.indicador = a.codigo_viejo AND a.codigo_viejo = 'poblacion_historica';

-- ── 6. Mover las series y retirar el codigo ─────────────────────────────────
UPDATE indicadores.fuente_serie SET indicador = 'poblacion'
 WHERE indicador = 'poblacion_historica';

DELETE FROM indicadores.indicador WHERE codigo = 'poblacion_historica';

UPDATE indicadores.indicador
   SET descripcion = 'Poblacion residente. Un solo indicador cuyas formas de expresion '
                     'son dimensiones: el total en personas (la de defecto), la densidad '
                     '(por km2 de superficie terrestre), las cuotas por tramo de edad '
                     'o por zona urbana (% de la poblacion) con sus recuentos, y la '
                     'estimacion historica de Maddison (metodo=estimacion_historica), '
                     'que llega hasta el ano 1 con su propio eje de tiempo.'
 WHERE codigo = 'poblacion';

SELECT indicadores.refrescar_catalogo(false);

-- ── Autocomprobacion ────────────────────────────────────────────────────────
DO $$
DECLARE n int; v double precision;
BEGIN
    PERFORM 1 FROM indicadores.indicador WHERE codigo = 'poblacion_historica';
    ASSERT NOT FOUND, 'poblacion_historica sigue en el catalogo';

    PERFORM 1 FROM indicadores.preferencia_dato p
     WHERE NOT EXISTS (SELECT 1 FROM indicadores.indicador i WHERE i.codigo = p.indicador);
    ASSERT NOT FOUND, 'hay preferencias colgando de un codigo retirado';

    -- La historica de Espana en 1900 sigue ahi, con su valor (unos 18,6 M).
    SELECT o.valor INTO v
      FROM indicadores.observacion o JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
     WHERE fs.indicador = 'poblacion' AND fs.dimensiones ->> 'metodo' = 'estimacion_historica'
       AND o.codigo_ine = 'ESP' AND o.periodo = '1900';
    ASSERT v IS NULL OR v BETWEEN 1.5e7 AND 2.2e7, 'poblacion historica de Espana 1900 fuera de escala: ' || v;

    -- `poblacion` a secas sigue siendo UNA serie por fuente y pais (la 098).
    SELECT count(*) INTO n FROM (
        SELECT fs.source_id, o.codigo_ine
          FROM indicadores.observacion o
          JOIN indicadores.fuente_serie fs ON fs.id = o.serie_id
          JOIN indicadores.indicador i ON i.codigo = fs.indicador
         WHERE fs.indicador = 'poblacion' AND o.nivel = 'pais' AND o.periodo = '2000'
           AND NOT fs.dimensiones ? 'sexo'
           AND NOT EXISTS (SELECT 1 FROM jsonb_each_text(i.expresion_defecto) d
                            WHERE (fs.dimensiones ->> d.key) IS DISTINCT FROM d.value)
         GROUP BY 1, 2 HAVING count(*) > 1) q;
    ASSERT n = 0, n || ' paises con mas de una serie de poblacion a secas';

    -- Y Maddison no cuela en ella: la expresion por defecto no la ve.
    PERFORM 1
      FROM indicadores.fuente_serie fs JOIN indicadores.indicador i ON i.codigo = fs.indicador
     WHERE fs.indicador = 'poblacion' AND fs.dimensiones ? 'metodo'
       AND NOT EXISTS (SELECT 1 FROM jsonb_each_text(i.expresion_defecto) d
                        WHERE (fs.dimensiones ->> d.key) IS DISTINCT FROM d.value);
    ASSERT NOT FOUND, 'la serie historica casa con poblacion a secas';

    SELECT count(*) INTO n FROM (
        SELECT 1 FROM indicadores.catalogo_variante WHERE indicador = 'poblacion'
         GROUP BY dimensiones, nivel, metadata HAVING count(*) > 1) q;
    ASSERT n = 0, n || ' celdas de poblacion duplicadas en el catalogo';
END $$;
