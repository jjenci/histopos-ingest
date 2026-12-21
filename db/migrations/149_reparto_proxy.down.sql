-- Deshace la 149: reparto por proxy.
--
-- Orden: la vista vuelve al texto literal de la 143 ANTES de borrar la funcion de la que
-- depende y la columna `proxy`. Las filas proxy de hist.reparto_peso se borran (la clave
-- primaria de la 143 no las distingue). Las observaciones repartidas NO se tocan: se
-- quedan con los valores que tenian, y el siguiente `hist-reparto` (por area) las rehace.

CREATE OR REPLACE VIEW hist.v_reparto_peso AS
WITH precedencia AS (
    SELECT anio, origen_entidad_id,
           min(CASE metodo WHEN 'manual' THEN 1 WHEN 'proxy' THEN 2 ELSE 3 END) AS rango
      FROM hist.reparto_peso
     GROUP BY anio, origen_entidad_id
)
SELECT p.anio, p.origen_entidad_id, p.destino_entidad_id, p.metodo,
       p.area_km2, p.peso_origen, p.peso_destino, p.assertion_id, p.detalles
  FROM hist.reparto_peso p
  JOIN precedencia r
    ON r.anio = p.anio AND r.origen_entidad_id = p.origen_entidad_id
 WHERE CASE p.metodo WHEN 'manual' THEN 1 WHEN 'proxy' THEN 2 ELSE 3 END = r.rango;

COMMENT ON VIEW hist.v_reparto_peso IS
'Los pesos EFECTIVOS: por cada (año, origen) solo el metodo de mas precedencia que tenga filas (manual > proxy > area). Un conjunto manual sustituye entero al calculado, no se mezcla con el (si no, la suma pasaria de 1). Es lo que hist-reparto multiplica.';

DROP FUNCTION IF EXISTS hist.reparto_peso_de(text);

DELETE FROM hist.reparto_peso WHERE proxy <> '';

ALTER TABLE hist.reparto_peso DROP CONSTRAINT reparto_peso_pkey;
ALTER TABLE hist.reparto_peso
    ADD CONSTRAINT reparto_peso_pkey
        PRIMARY KEY (anio, origen_entidad_id, destino_entidad_id, metodo);
ALTER TABLE hist.reparto_peso DROP CONSTRAINT IF EXISTS reparto_peso_proxy_check;
ALTER TABLE hist.reparto_peso DROP COLUMN IF EXISTS proxy;

ALTER TABLE indicadores.observacion_reparto DROP COLUMN IF EXISTS proxy;

DROP TABLE IF EXISTS hist.reparto_area_pieza;
DROP TABLE IF EXISTS hist.reparto_pieza;

-- Sin punto y coma dentro de las cadenas (ver la 143).
UPDATE ops.comando
   SET descripcion =
       'Mide cada linde historica dentro de los paises actuales (cache por linde), calcula '
       'los pesos por año y escribe las series repartidas (referencia = epoca, calculo = '
       'repartido) de un dataset. Lanzar despues de hist-ohm-sync. Con --dry-run hace todo '
       'y deshace. Con --sin-areas no vuelve a medir lindes. Con --rehacer-areas las mide '
       'todas de nuevo.',
       params =
       '[{"nombre":"dataset","flag":"--dataset","tipo":"str","requerido":false,"ayuda":"Dataset de origen (por defecto ggdc_mpd)"},'
        '{"nombre":"dry_run","flag":"--dry-run","tipo":"bool","requerido":false},'
        '{"nombre":"sin_areas","flag":"--sin-areas","tipo":"bool","requerido":false},'
        '{"nombre":"rehacer_areas","flag":"--rehacer-areas","tipo":"bool","requerido":false}]'
 WHERE clave = 'hist-reparto';
