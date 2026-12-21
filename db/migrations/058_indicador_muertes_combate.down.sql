-- Revierte el alta de `muertes_combate` (VC.BTL.DETH, Banco Mundial WDI / UCDP).
--
-- DESTRUCTIVO, igual que la 044/046/047: `fuente_serie.indicador` tiene FK contra
-- `indicador.codigo`, asi que hay que retirar antes las series y observaciones
-- publicadas bajo el codigo.
--
-- El dataset `wb_wdi` y su fuente NO se tocan: los da de alta la migracion 044 y
-- los sigue usando el resto de series WDI del catalogo.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND fs.indicador = 'muertes_combate';

DELETE FROM indicadores.fuente_serie WHERE indicador = 'muertes_combate';

DELETE FROM indicadores.preferencia_dato WHERE indicador = 'muertes_combate';

DELETE FROM indicadores.indicador WHERE codigo = 'muertes_combate';
