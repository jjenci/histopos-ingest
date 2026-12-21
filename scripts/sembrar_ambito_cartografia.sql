-- Siembra geo.ambito_cartografia en una BD reconstruida desde el baseline.
--
-- La migración 167 resuelve España por su código ISO con geo.entidad_por_codigo, y en una BD
-- recién levantada desde el baseline aún no hay países: la fila no entra. Ejecútalo DESPUÉS
-- de worldgeo/scripts/push_a_datamaps.sh (como scripts/sembrar_jurisdicciones.sql). Es el
-- INSERT de la 167 tal cual, idempotente (ON CONFLICT).
--
-- Desde la 169, `niveles-refrescar` (geo.refrescar_niveles) también la deduce: una cartografía
-- que solo subdivide un país pasa a ser la de defecto de ese país si el país no tiene filas.
--
--   docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -f - < scripts/sembrar_ambito_cartografia.sql

INSERT INTO geo.ambito_cartografia (ambito_id, cartografia_id, defecto)
SELECT geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP'), 'ign_es', true
 WHERE geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP') IS NOT NULL
ON CONFLICT (ambito_id, cartografia_id) DO NOTHING;

-- Sin España es que el mundo no está cargado: se avisa en vez de seguir a ciegas.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM geo.ambito_cartografia a
                    WHERE a.ambito_id = geo.entidad_por_codigo('iso_3166_1_alpha3', 'ESP')
                      AND a.cartografia_id = 'ign_es') THEN
        RAISE EXCEPTION 'geo.ambito_cartografia: no hay entidad pais (iso_3166_1_alpha3) para ESP';
    END IF;
END $$;
