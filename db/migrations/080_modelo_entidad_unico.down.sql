-- Revierte el modelo unico de entidades (080). Las cinco tablas nacen sin
-- lectores, asi que borrarlas no rompe nada; los datos que la 081 haya cargado
-- caen con ellas (la 081 down ya habra limpiado public.entities).

DROP FUNCTION IF EXISTS geo.entidad_por_codigo(text, text, date);
DROP TABLE IF EXISTS geo.nivel_local;
DROP TABLE IF EXISTS geo.entidad_frontera;
DROP TABLE IF EXISTS geo.entidad_jerarquia;
DROP TABLE IF EXISTS geo.entidad_codigo;
DROP TABLE IF EXISTS geo.entidad;
