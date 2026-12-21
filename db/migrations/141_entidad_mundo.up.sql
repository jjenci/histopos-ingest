-- Entidad «Mundo» (141): el sujeto de las observaciones de nivel `mundo`.
--
-- POR QUE. La 096 abrio el nivel `mundo` (codigo `WLD`) para los precios de materias
-- primas del WEO, pero no le dio entidad: `indicadores.nivel_esquema` no tenia fila
-- 'mundo', `resolver_entidad` devolvia NULL y las 3.820 observaciones del FMI se
-- quedaron con `entidad_id` NULL. `scripts/verify_modelo_entidad.sql` lo marcaba.
--
-- FORMA. Una entidad de tipo `territorio` llamada «Mundo», con dos codigos:
--   * `un_m49` 001 (primario): el codigo M49 de la ONU para el mundo. Las regiones y
--     subregiones (002 Africa, 150 Europa...) ya estan en ese esquema.
--   * `agregado_bm` WLD: el codigo de agregado del Banco Mundial, que tambien usa el
--     FMI y es el que lleva `observacion.codigo_ine`. Otros agregados (EUU, OED) caben
--     en el mismo esquema cuando entren.
-- El nivel se resuelve por ESQUEMA, no con `entidad_fija_id`, para que una futura
-- ubicacion supranacional quepa en el mismo nivel con su codigo (como pedia la 096).
--
-- NO se cuelgan las regiones de la ONU debajo de «Mundo»: eso cambia las raices del
-- explorador y es otra decision.
--
-- IDEMPOTENTE: se aplico a mano el 2026-10-18 con la BD en 136 y las 137-140 de otras
-- ramas sin aplicar; al pasar por `migrate` no debe fallar ni duplicar nada.

INSERT INTO geo.entidad (entity_id, tipo, nombre, origen_modelo, codigo_legacy)
VALUES (gen_random_uuid(), 'territorio', 'Mundo', 'indicadores.nivel_mundo', 'un_m49:001')
ON CONFLICT (origen_modelo, codigo_legacy) DO NOTHING;

INSERT INTO public.entities (id, entity_type)
SELECT e.entity_id, e.tipo FROM geo.entidad e
 WHERE e.origen_modelo = 'indicadores.nivel_mundo' AND e.codigo_legacy = 'un_m49:001'
   AND NOT EXISTS (SELECT 1 FROM public.entities x WHERE x.id = e.entity_id);

INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario)
SELECT e.id, c.esquema, c.codigo, c.primario
  FROM geo.entidad e
 CROSS JOIN (VALUES ('un_m49', '001', true), ('agregado_bm', 'WLD', false)) AS c(esquema, codigo, primario)
 WHERE e.origen_modelo = 'indicadores.nivel_mundo' AND e.codigo_legacy = 'un_m49:001'
   AND NOT EXISTS (SELECT 1 FROM geo.entidad_codigo k
                    WHERE k.esquema = c.esquema AND k.codigo = c.codigo);

INSERT INTO indicadores.nivel_esquema (nivel, esquema, prioridad, nota)
VALUES ('mundo', 'agregado_bm', 80,
        'codigo de agregado del Banco Mundial (WLD = Mundo); la entidad lleva ademas el M49 001')
ON CONFLICT (nivel) DO NOTHING;

-- Backfill: el trigger solo resuelve al insertar o al cambiar nivel/codigo.
UPDATE indicadores.observacion o
   SET entidad_id = indicadores.resolver_entidad(o.nivel, o.codigo_ine)
 WHERE o.nivel = 'mundo' AND o.entidad_id IS NULL;

-- `catalogo_entidad_serie` cuenta pares (entidad, serie): sin refrescar, el explorador
-- no veria las series de «Mundo» y el verificador lo marca como desfasado.
SELECT indicadores.refrescar_catalogo();
