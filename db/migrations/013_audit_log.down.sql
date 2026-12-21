DROP TRIGGER IF EXISTS audit_resultado_provincia  ON elections.resultado_provincia;
DROP TRIGGER IF EXISTS audit_resultado_municipio  ON elections.resultado_municipio;
DROP TRIGGER IF EXISTS audit_eleccion             ON elections.eleccion;
DROP TRIGGER IF EXISTS audit_partido              ON elections.partido;
DROP TRIGGER IF EXISTS audit_geo_provincia        ON geo.provincia;
DROP TRIGGER IF EXISTS audit_geo_ca               ON geo.comunidad_autonoma;

DROP FUNCTION IF EXISTS audit_log_trigger();

DROP TABLE IF EXISTS audit_log;
