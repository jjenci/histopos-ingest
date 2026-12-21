-- Deshace la 141: las observaciones de nivel `mundo` vuelven a quedarse sin entidad.
UPDATE indicadores.observacion SET entidad_id = NULL WHERE nivel = 'mundo';
DELETE FROM indicadores.nivel_esquema WHERE nivel = 'mundo';
DELETE FROM public.entities x USING geo.entidad e
 WHERE x.id = e.entity_id AND e.origen_modelo = 'indicadores.nivel_mundo';
DELETE FROM geo.entidad WHERE origen_modelo = 'indicadores.nivel_mundo';
SELECT indicadores.refrescar_catalogo();
