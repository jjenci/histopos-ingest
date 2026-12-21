-- Revierte el backfill (081): vacia las cinco tablas del modelo unico y borra
-- del grafo los nodos que creo (los de tipo territorio/asentamiento/agrupacion,
-- que no existian antes; los uuid heredados de geo.* y hist.* se quedan donde
-- estaban).

DELETE FROM geo.nivel_local;
DELETE FROM geo.entidad_frontera;
DELETE FROM geo.entidad_jerarquia;
DELETE FROM geo.entidad_codigo;
DELETE FROM geo.entidad;

DELETE FROM public.entities x
 WHERE x.entity_type IN ('territorio', 'asentamiento', 'agrupacion')
   AND NOT EXISTS (SELECT 1 FROM public.relationships r
                    WHERE r.from_entity_id = x.id OR r.to_entity_id = x.id);
