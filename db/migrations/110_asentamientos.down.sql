-- Revierte la 110, parte a parte y en orden inverso.

-- PARTE FUENTES
-- Revierte la 110. El comando solo se borra si nunca se encoló (ops.job tiene FK);
-- las fuentes se quedan: el raw lake guarda snapshots que las referencian.
DELETE FROM ops.comando c
 WHERE c.clave = 'ingest-asentamientos'
   AND NOT EXISTS (SELECT 1 FROM ops.job j WHERE j.comando = c.clave);

-- PARTE MAPA
-- Revierte la 110: la matview que lee el mapa de puntos y sus funciones.
DROP FUNCTION IF EXISTS geo.refrescar_asentamientos(boolean);
DROP MATERIALIZED VIEW IF EXISTS geo.asentamiento_mapa;
DROP FUNCTION IF EXISTS geo.rango_asentamiento(text, integer);

-- PARTE MODELO
-- Revierte la 110. Borra lo derivado (atributos, codigo canonico, nombres); los
-- asentamientos de geo.entidad y sus puntos son de la 081 y no se tocan.
DELETE FROM indicadores.nivel_esquema WHERE nivel = 'asentamiento';
DELETE FROM geo.entidad_codigo WHERE esquema = 'asentamiento';
DROP FUNCTION IF EXISTS geo.sincronizar_asentamientos_ign();
DROP TABLE IF EXISTS geo.entidad_nombre;
DROP TABLE IF EXISTS geo.asentamiento;
